#!/usr/bin/env python3
"""acadeck command line entry point.

Default paths
-------------
Generate from a paper + template in one command:
    python acadeck.py build --input /input --work /app/work --out /app/output
    # prepare -> quality plan -> build -> render/audit -> result.json

Apply the edit instructions found in /input (task.md / case.json) in one command:
    python acadeck.py edit --work /app/work --out /app/output
    # auto ops -> ZIP-preserving edit -> render/audit -> result.json

Explicit plans and ops still work:
    python acadeck.py plan --work /app/work
    python acadeck.py build --plan /app/work/deck.plan.json --work /app/work --out /app/output
    python acadeck.py edit --ops /app/work/edits.r1.json --work /app/work --out /app/output
    python acadeck.py finalize --work /app/work --out /app/output

Everything runs offline.  Optional PDF/PPTX/rendering libraries are probed and
reported; no external API or network call is used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

from plan_quality import draft_plan_quality
from skill_common import (
    TOOL_NAME,
    VERSION,
    clip_text,
    ensure_dir,
    first_sentence,
    is_cjk,
    load_json,
    norm_match,
    norm_space,
    now_iso,
    relpath,
    save_json,
    sha256_file,
    split_sentences,
    write_text,
)

try:
    from paper_ingest import prepare, extract_constraints  # type: ignore
    from deck_build import build_deck, _write_notes_and_map  # type: ignore
    from render_check import render_deck, audit_deck  # type: ignore
    from deck_edit import (  # type: ignore
        EditError,
        _load_index,
        _version_dir,
        commit_version,
        diff_decks,
        diff_markdown,
        edit_deck,
        inspect_deck,
        load_index,
        manifest_from_deck,
        plan_from_deck,
        rollback_to,
        set_deliverable,
        version_deck_path,
    )
    from chart_util import extract_deck_charts, chart_shape_to_dict  # type: ignore
    HAS_DEPS = True
except Exception as exc:  # pragma: no cover
    HAS_DEPS = False
    IMPORT_ERROR = exc


# ---------------------------------------------------------------------------
# draft plan helpers
# ---------------------------------------------------------------------------

def _entity_regex(label, kind="figure"):
    s = norm_space(label)
    m = re.search(r"([A-Z]?\d+[a-z]?)\s*$", s)
    num = re.escape(m.group(1)) if m else re.escape(s)
    if s.startswith("图"):
        return r"图\s*" + num
    if s.startswith("表"):
        return r"表\s*" + num
    if kind == "table":
        return r"(?:Table|Tab\.?)\s*" + num + r"(?!\d)"
    return r"(?:Figure|Fig\.?)\s*" + num + r"(?!\d)"


def _records(extract):
    out = []
    caption_corpus = " ".join(norm_match(c.get("caption", "")) for c in (extract or {}).get("captions", []))
    for sec in (extract or {}).get("sections", []):
        title = sec.get("title", "")
        if title.strip().lower() == "preamble":
            continue
        if re.search(r"references|bibliography|acknowledg|参考文献|致谢", title, re.I):
            continue
        for seg in sec.get("segments", []):
            for sent in split_sentences(seg.get("text", "")):
                s = norm_space(sent)
                if len(s) < (12 if is_cjk(s) else 24):
                    continue
                ns = norm_match(s)
                # caption fragments are evidence for figure/table pages, not
                # standalone result claims; including them creates weak pages.
                if re.match(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?|Table|图|表)\b", s, re.I):
                    continue
                if ns and ns in caption_corpus:
                    continue
                letters = len(re.findall(r"[A-Za-z\u3400-\u9fff]", s))
                if letters < 8 or letters < 0.22 * len(s):
                    continue
                words = s.split()
                if len(words) >= 5:
                    numericish = sum(1 for w in words if re.search(r"\d", w) or w.lower().endswith("-layer") or w.lower() in ("layer", "layers", "output", "size", "input")) / float(len(words))
                    if numericish > 0.35:
                        continue
                out.append({"text": s, "page": int(seg.get("page", 1)), "section": title})
    return out


def _sentence_records_from_abstract(extract):
    abs_text = extract.get("abstract", "")
    pieces = split_sentences(abs_text)
    return [{"text": norm_space(s), "page": 1, "section": "Abstract"} for s in pieces if len(norm_space(s)) >= (12 if is_cjk(s) else 24)]


def _filter_records(records, include=(), exclude=(), keywords=None):
    inc = [x.lower() for x in include]
    exc = [x.lower() for x in exclude]
    out = []
    for r in records:
        sec = r["section"].lower()
        if inc and not any(x in sec for x in inc):
            continue
        if any(x in sec for x in exc):
            continue
        if keywords:
            score = sum(1 for k in keywords if k.lower() in r["text"].lower())
            if score == 0:
                continue
            out.append((score, r))
        else:
            out.append((0, r))
    if keywords:
        out.sort(key=lambda x: -x[0])
        return [r for _, r in out]
    return [r for _, r in out]


def _dedupe_records(records):
    seen = set()
    out = []
    for r in records:
        k = norm_space(r["text"]).lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def _short(text, limit=210):
    s = norm_space(text)
    if len(s) <= limit:
        return s
    # prefer a clause boundary without changing any numbers
    for sep in ("; ", " — ", " – ", ": "):
        idx = s.find(sep, 40, limit)
        if idx > 0:
            return s[:idx].rstrip(" ,;:.") + "..."
    return clip_text(s, limit)


def _locator(records, lang="en", label=None):
    pages = []
    for r in records:
        try:
            p = int(r.get("page", 0))
        except Exception:
            continue
        if p > 0 and p not in pages:
            pages.append(p)
    pages.sort()
    page_part = ""
    if pages:
        if len(pages) == 1:
            page_part = "第 %d 页" % pages[0] if lang == "zh" else "p. %d" % pages[0]
        elif pages == list(range(pages[0], pages[-1] + 1)) and len(pages) <= 3:
            page_part = ("第 %d-%d 页" % (pages[0], pages[-1])) if lang == "zh" else ("pp. %d-%d" % (pages[0], pages[-1]))
        elif lang == "zh":
            page_part = "、".join("第 %d 页" % p for p in pages)
        else:
            page_part = ", ".join("p. %d" % p for p in pages)
    if label:
        return (page_part + "，" if lang == "zh" else page_part + ", ") + label
    return page_part or ("第 1 页" if lang == "zh" else "p. 1")


def _notes_base(kind, lang, source, next_title=None, fig_label=None, limitation=False):
    if lang == "zh":
        if kind == "title":
            return "开场先给出论文要回答的问题，再说明为什么值得听。标题页只作定位，不要逐字念题目。\n\n证据定位：%s" % source
        if kind == "question":
            return "先指出已有研究的缺口，再落到本研究的问题；让听众能用一句话复述这个问题。\n\n证据定位：%s\n\n转场：作者用什么办法来回答它？" % source
        if kind == "method":
            return "把方法讲成一组关键选择：比较对象、控制条件和评价指标，不要逐条念试剂或参数。\n\n证据定位：%s" % source
        if kind == "result":
            note = "先让听众看图，再指向坐标轴、比较对象和效应大小；不要照读图注。"
            if limitation:
                note += "如果被问到，先说明这张图能支持到哪一步。"
            return note + ("\n\n证据定位：%s" % source) + ("\n\n转场：下一页看证据的边界。" if next_title else "")
        if kind == "limitation":
            return "在给结论之前先划清边界：哪些结论有数据支持，哪些只是作者的解释或未来工作。\n\n证据定位：%s\n\n转场：回到开场的问题。" % source
        if kind == "conclusion":
            return "用一句话回答开场的问题，并把它落回证据；不要在这一页引入新的数字或新主张。\n\n证据定位：%s" % source
        return "说明本页主张与证据的关系，并给下一页留一个明确的转场。\n\n证据定位：%s" % source
    if kind == "title":
        return "Open with the question the paper answers, not with a recital of the title. Say why the result matters.\n\nEvidence: %s" % source
    if kind == "question":
        return "State the gap first, then the question. Keep it to one sentence the audience can repeat.\n\nEvidence: %s\n\nTransition: what did the authors do to answer it?" % source
    if kind == "method":
        return "Explain the approach as a sequence of choices: comparison, control, and endpoint. Do not read the reagent list.\n\nEvidence: %s" % source
    if kind == "result":
        note = "Let the audience look at the figure before speaking. Point to the axis, the comparison, and the size of the effect; do not read the caption aloud."
        if limitation:
            note += " If asked, state what this panel can and cannot support."
        return note + ("\n\nEvidence: %s" % source) + ("\n\nTransition: the next page marks the boundary of the claim." if next_title else "")
    if kind == "limitation":
        return "Mark the boundary before stating the conclusion: which claims are supported, which are interpretation, and what remains open.\n\nEvidence: %s\n\nTransition: return to the opening question." % source
    if kind == "conclusion":
        return "Answer the opening question in one sentence and tie it back to the evidence. Do not introduce a new number here.\n\nEvidence: %s" % source
    return "Explain how this page's claim follows from the evidence, then give one clear bridge to the next page.\n\nEvidence: %s" % source


def _best(records, keywords, max_n=1, exclude=()):
    scored = []
    for r in records:
        text = r["text"].lower()
        score = sum(2 for k in keywords if k.lower() in text)
        if r["page"] and r.get("section", "").lower() in ("abstract", "introduction", "background"):
            score += 0.2
        scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    out = []
    for score, r in scored:
        if score <= 0:
            continue
        if norm_space(r["text"]).lower() in exclude:
            continue
        out.append(r)
        if len(out) >= max_n:
            break
    return out


def _result_slides(extract, template_info, lang, needed, used, work):
    results = []
    figures = [f for f in (extract.get("figures") or []) if f.get("path")]
    unique_figures = []
    seen_labels = set()
    for f in figures:
        key = norm_space(f.get("label", "")).lower()
        if key and key in seen_labels:
            continue
        seen_labels.add(key)
        unique_figures.append(f)
    figures = unique_figures
    # Only use tables that were extracted as one complete object.  Complex
    # multi-column tables are sometimes returned as several fragments with the
    # same caption label; drafting a fragment as the whole table would be wrong.
    table_all = [t for t in (extract.get("tables") or []) if t.get("headers") and t.get("rows")]
    table_counts = {}
    for t in table_all:
        label = t.get("label") or ""
        table_counts[label] = table_counts.get(label, 0) + 1
    tables = [t for t in table_all
              if t.get("confidence") == "high"
              and table_counts.get(t.get("label") or "", 0) == 1
              and len(t.get("rows", [])) >= 2
              and all(len(str(c)) <= 160 for row in (t.get("rows") or []) for c in row)
              and (t.get("caption_distance_pt") is None or t.get("caption_distance_pt") <= 80)]
    # route clear schematics to a method-like slide but preserve an explicit non-data flag
    cands = []
    # Data figures first, then compact tables, then schematic/architecture
    # figures.  A schematic is still explicitly labelled if the slide budget
    # needs it, but it is never allowed to masquerade as a result figure.
    data_figs = [f for f in figures if not f.get("schematic")]
    schematic_figs = [f for f in figures if f.get("schematic")]
    for f in data_figs:
        if f.get("confidence") == "low" and len(figures) > 2:
            continue
        cands.append(("figure", f, int(f.get("page", 1))))
    for t in tables:
        if len(t.get("rows", [])) > 8 or len(t.get("headers", [])) > 6:
            continue
        cands.append(("table", t, int(t.get("page", 1))))
    for f in schematic_figs:
        if f.get("confidence") == "low" and len(figures) > 3:
            continue
        cands.append(("figure", f, int(f.get("page", 1))))
    result_records = _filter_records(_records(extract), include=("result", "finding", "experiment", "结果"), exclude=("reference",))
    if not result_records:
        result_records = _records(extract)
    result_records = _dedupe_records(result_records)

    def add_figure(f):
        label = f.get("label") or ""
        caption = norm_space(f.get("caption") or label)
        rest = re.sub(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?)\s*[A-Z]?\d+[a-z]?\s*[.:|｜—–-]?\s*", "", caption, flags=re.I)
        title_text = _short(first_sentence(rest or caption, 86), 86)
        claim_text = _short(caption, 220)
        keyword = _entity_regex(label, "figure") if label else ""
        title_record = None
        if keyword and not f.get("schematic"):
            for r in result_records:
                if re.search(keyword, r["text"], re.I) and norm_space(r["text"]).lower() not in used:
                    title_record = r
                    break
        if title_record is not None:
            title_text = _short(title_record["text"], 86)
            claim_text = _short(title_record["text"], 220)
            used.add(norm_space(title_record["text"]).lower())
        elif f.get("schematic") and not re.search(r"schematic|示意|workflow", title_text, re.I):
            title_text = ("示意图（非数据）：" if lang == "zh" else "Schematic (not data): ") + title_text
        bullets = []
        if keyword:
            for r in result_records:
                if r is title_record:
                    continue
                if re.search(keyword, r["text"], re.I) and norm_space(r["text"]).lower() not in used:
                    bullets.append(r)
                    if len(bullets) >= 2:
                        break
        # Do not fill the page with arbitrary same-page sentences.  If no
        # result sentence names this figure, the labelled figure plus caption
        # is a complete, honest page on its own.
        for b in bullets:
            used.add(norm_space(b["text"]).lower())
        source = _locator([{"page": f.get("page", 1)}], lang, label)
        slide = {
            "id": "r%d" % (len(results) + 1),
            "kind": "result",
            "title": title_text,
            "claim": claim_text,
            "bullets": [{"text": _short(b["text"], 210), "evidence": "p. %d" % b["page"]} for b in bullets[:2]],
            "figure": {
                "path": relpath(f["path"], work),
                "label": label,
                "caption": _short(caption, 220),
                "source": source,
                "type": "schematic" if f.get("schematic") else "data",
                "provenance": f.get("provenance_hint") or "this_paper",
            },
            "source": source,
            "notes": _notes_base("result", lang, source, limitation=bool(f.get("schematic"))),
        }
        if not bullets:
            slide["bullets"] = []
        return slide

    def add_table(t):
        label = t.get("label") or ""
        caption = norm_space(t.get("caption") or label)
        rest = re.sub(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?Table\s*[A-Z]?\d+[a-z]?\s*[.:|｜—–-]?\s*", "", caption, flags=re.I)
        source = _locator([{"page": t.get("page", 1)}], lang, label)
        title_text = _short(first_sentence(rest or caption, 86), 86)
        claim_text = _short(caption, 220)
        return {
            "id": "r%d" % (len(results) + 1),
            "kind": "table",
            "title": title_text,
            "claim": claim_text,
            "bullets": [],
            "table": {
                "label": label,
                "caption": _short(caption, 220),
                "source": source,
                "headers": t.get("headers", []),
                "rows": t.get("rows", []),
            },
            "source": source,
            "notes": _notes_base("result", lang, source),
        }

    used_figs = set()
    for typ, obj, page in cands:
        if len(results) >= needed:
            break
        if typ == "figure":
            results.append(add_figure(obj))
            used_figs.add(obj.get("label"))
        elif typ == "table":
            results.append(add_table(obj))
    # add text-only result slides from remaining result sentences.
    # One sentence per page keeps the page count predictable; the drafting agent
    # can merge or add supporting sentences after reading the paper.
    for r in result_records:
        if len(results) >= needed:
            break
        key = norm_space(r["text"]).lower()
        if key in used:
            continue
        used.add(key)
        source = _locator([r], lang)
        results.append({
            "id": "r%d" % (len(results) + 1),
            "kind": "result",
            "title": _short(r["text"], 86),
            "claim": _short(r["text"], 220),
            "bullets": [],
            "source": source,
            "notes": _notes_base("result", lang, source),
        })
    return results[:needed]


def _conclusion_slide(records, abstract_records, lang, include_limitations=False, limitation_records=None, layout=None):
    recs = _filter_records(records, include=("conclusion", "结论", "总结"))
    if not recs:
        recs = _filter_records(records, include=("discussion", "summary", "讨论", "小结"))
    if not recs:
        # Papers without a Conclusion section usually close the abstract with
        # their take-home sentence; prefer that over the opening paragraph.
        recs = _dedupe_records((abstract_records or [])[-1:] + (records[-2:] if records else []))
    if not recs:
        recs = limitation_records or []
    if not recs:
        source = "p. 1"
        return {
            "id": "c1", "kind": "conclusion", "layout": layout, "title": "Take-home message",
            "claim": "The extracted text did not yield a separate conclusion sentence; verify the Discussion before presenting.",
            "bullets": [{"text": "Read the Discussion section to confirm the authors' final claim.", "evidence": "not extracted"}],
            "source": source,
            "notes": _notes_base("conclusion", lang, source),
        }
    first = recs[0]
    bullets = []
    for r in recs[1:3]:
        if norm_space(r["text"]).lower() != norm_space(first["text"]).lower():
            bullets.append({"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]})
    if include_limitations and limitation_records:
        for r in limitation_records[:2]:
            bullets.append({"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]})
    source_records = [first] + recs[1:2] + ((limitation_records or [])[:2] if include_limitations else [])
    source = _locator(source_records, lang)
    slide = {
        "id": "c1",
        "kind": "conclusion",
        "layout": layout,
        "title": _short(first["text"], 86),
        "claim": _short(first["text"], 220),
        "bullets": bullets,
        "source": source,
        "notes": _notes_base("conclusion", lang, source),
    }
    if include_limitations:
        slide["kind"] = "conclusion"
    return slide


def _failed_plan(extract, prepared, constraints, lang, target):
    title = "Source paper could not be extracted"
    limitation = "; ".join((extract or {}).get("extraction_limitations") or ["No extractable paper text was available."])
    slides = [
        {
            "id": "s1",
            "kind": "title",
            "title": title,
            "subtitle": "No readable paper content",
            "claim": "The paper source could not be read, so no scientific claim is made here.",
            "source": "not available",
            "notes": "Report the extraction failure and ask for a text-layer PDF or a readable copy. Do not invent paper content.",
        }
    ]
    return {
        "schema": "acadeck-plan/1.0",
        "meta": {
            "title": title,
            "subtitle": "No readable paper content",
            "audience": (constraints or {}).get("audience") or "",
            "duration_min": (constraints or {}).get("duration_min"),
            "language": lang,
            "slide_count": len(slides),
            "case_id": (prepared or {}).get("case_id") or "unspecified",
            "template": (prepared.get("template") or {}).get("path") or "",
            "paper": (prepared.get("paper") or {}).get("path") or "",
            "uncertainty": [limitation],
            "limitations": [limitation],
        },
        "slides": slides,
    }


def draft_plan(work, slide_count_override=None):
    """Draft a delivery-quality plan from the extracted paper.

    The actual planning logic lives in plan_quality.py; the legacy extractive
    helpers above are kept only for the parts of the module that still use
    them (plan enrichment and the failed-plan path).
    """
    return draft_plan_quality(work, slide_count_override)


# ---------------------------------------------------------------------------
# helpers for versioned output
# ---------------------------------------------------------------------------

def _log_run(work, out, argv, status, detail=""):
    entry = {
        "created_at": now_iso(),
        "tool": TOOL_NAME,
        "version": VERSION,
        "argv": [str(a) for a in (argv or [])],
        "command": (argv or ["?"])[0] if argv else "?",
        "status": status,
        "detail": clip_text(str(detail or ""), 600),
    }
    targets = []
    if work:
        targets.append(Path(work))
    if out:
        targets.append(Path(out))
    for base in targets:
        try:
            ensure_dir(base)
            with (base / "run_log.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            pass


def _invalidate_outputs(out, include_generated=False):
    out = ensure_dir(out)
    names = ["result.json", "qa_report.json", "render_report.json", "page_specs.json", "page_specs.md",
             "latest_diff.json", "latest_diff.md", "chart_manifest.json", "source_manifest.json", "preview.pdf"]
    if include_generated:
        names += ["build_manifest.json", "outline.json", "evidence_map.csv", "evidence_map.md",
                  "evidence_map.json", "speaker_notes.md"]
    for name in names:
        p = out / name
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
    pdir = out / "preview"
    if pdir.exists():
        for pat in ("slide-*.png", "contact-sheet.*"):
            for f in pdir.glob(pat):
                try:
                    f.unlink()
                except Exception:
                    pass


def _refresh_deliverable(out, index):
    out = Path(out)
    index = index or _load_index(out)
    dv = index.get("deliverable")
    if not dv:
        return
    d = version_deck_path(out, dv)
    if not d.exists():
        return
    deck_field = "deck.pptx" if index.get("current") == dv else "versions/%s/deck.pptx" % dv
    save_json(out / "deliverable.json", {
        "version": dv,
        "deck": deck_field,
        "sha256": sha256_file(d),
        "designated_at": now_iso(),
        "note": "root deck.pptx = current version; the deliverable snapshot is versions/<version>/deck.pptx",
    })


def _ensure_starting_version(work, out):
    work = Path(work)
    out = ensure_dir(out)
    prepared = load_json(work / "prepared.json", {}) or {}
    start = prepared.get("starting_deck")
    index = load_index(out)
    if index.get("versions"):
        return index
    if not start or not Path(start).exists():
        return None
    import shutil
    shutil.copyfile(str(start), str(out / "deck.pptx"))
    commit_version(out, out / "deck.pptx", action="base", message="starting deck registered as v0", parent=None,
                   isolation={"status": "not_applicable", "note": "immutable copy of the supplied starting deck"})
    return load_index(out)


def _baseline_for_finalize(work, out, index, prepared):
    build_manifest = load_json(out / "build_manifest.json", {}) or {}
    if (build_manifest.get("template") or {}).get("input_part_hashes"):
        t = build_manifest["template"]
        return {"source": "build_manifest", "path": t.get("path"), "sha256": t.get("sha256"), "hashes": t.get("input_part_hashes")}
    for v in reversed(index.get("versions", [])):
        meta = load_json(_version_dir(out, v["version"]) / "meta.json", {}) or {}
        tb = meta.get("template_baseline") or {}
        if tb.get("hashes"):
            return tb
    baseline = load_json(Path(work) / "template_baseline.json", {}) or {}
    if baseline.get("hashes"):
        return baseline
    for p in (prepared.get("starting_deck"), (prepared.get("template") or {}).get("path")):
        if p and Path(p).exists():
            from paper_ingest import _template_part_hashes
            return {"source": "fallback", "path": p, "sha256": sha256_file(p), "hashes": _template_part_hashes(p)}
    return {"source": "none", "path": None, "sha256": None, "hashes": {}}


def _enrich_plan_from_plan(plan, ref_plan):
    if not isinstance(ref_plan, dict):
        return plan
    ref_meta = ref_plan.get("meta") if isinstance(ref_plan.get("meta"), dict) else {}
    for k in ("audience", "duration_min", "language", "title", "subtitle", "uncertainty", "limitations"):
        if not (plan.get("meta") or {}).get(k) and ref_meta.get(k):
            plan.setdefault("meta", {})[k] = ref_meta[k]
    ref_slides = ref_plan.get("slides") or []
    for i, s in enumerate(plan.get("slides", [])):
        if i >= len(ref_slides):
            break
        r = ref_slides[i]
        if not isinstance(r, dict):
            continue
        if (not s.get("claim") or s.get("claim") == s.get("title")) and r.get("claim"):
            s["claim"] = r["claim"]
        ref_evidence = {}
        for b in r.get("bullets") or []:
            if isinstance(b, dict) and b.get("text"):
                ref_evidence[norm_space(b["text"])] = b.get("evidence", "")
        for b in s.get("bullets") or []:
            if isinstance(b, dict) and not b.get("evidence"):
                b["evidence"] = ref_evidence.get(norm_space(b.get("text", "")), "")
        if s.get("figure") and isinstance(r.get("figure"), dict):
            rf = r["figure"]
            for k in ("type", "provenance", "label", "source", "caption"):
                if not s["figure"].get(k) and rf.get(k):
                    s["figure"][k] = rf[k]
        if s.get("table") and isinstance(r.get("table"), dict):
            for k in ("label", "caption", "source"):
                if not s["table"].get(k) and r["table"].get(k):
                    s["table"][k] = r["table"][k]
        if s.get("chart") and isinstance(r.get("chart"), dict):
            rc = r["chart"]
            cur = s["chart"]
            for k in ("type", "label", "caption", "source", "unit", "title", "data_source",
                      "data_file", "x", "y", "number_format", "show_values", "provenance"):
                if rc.get(k) not in (None, ""):
                    cur[k] = rc[k]
            if cur.get("series") and rc.get("series"):
                for cs, rs in zip(cur["series"], rc["series"]):
                    if isinstance(rs, dict) and isinstance(rs.get("raw_values"), list) and len(rs["raw_values"]) == len(cs.get("values", [])):
                        cs["raw_values"] = rs["raw_values"]
    return plan


def _build_chart_manifest(deck_path, plan):
    charts = extract_deck_charts(deck_path)
    plan_charts = {}
    for i, s in enumerate(plan.get("slides", []), 1):
        if isinstance(s.get("chart"), dict):
            plan_charts[i] = s["chart"]
    for ch in charts:
        slide = ch.get("slide")
        spec = plan_charts.get(slide)
        if spec:
            ch["spec"] = dict(spec)
            spec_series = spec.get("series") or []
            for cs, ss in zip(ch.get("series", []), spec_series):
                if isinstance(ss, dict) and isinstance(ss.get("raw_values"), list) and len(ss["raw_values"]) == len(cs.get("values", [])):
                    try:
                        if [float(x) for x in ss.get("values", [])] == [float(v) for v in cs.get("values", [])]:
                            cs["raw_values"] = ss["raw_values"]
                    except Exception:
                        pass
        else:
            ch["spec"] = {
                "label": "",
                "caption": "",
                "source": "",
                "unit": ch.get("axis_title") or "",
                "show_values": ch.get("show_values"),
            }
        ch["shape_kind"] = "chart"
    return {"schema": "acadeck-charts/1.0", "created_at": now_iso(), "charts": charts}


def _write_page_specs(out, plan, manifest, qa=None):
    out = ensure_dir(out)
    qa = qa or {}
    checks = qa.get("checks") or {}
    numeric_rows = {r.get("slide"): r for r in (checks.get("numeric") or [])}
    source_rows = {r.get("slide"): r for r in (checks.get("sources") or [])}
    by_num = {s.get("index"): s for s in manifest.get("slides", [])}
    slides = []
    for i, s in enumerate(plan.get("slides", []), 1):
        b = by_num.get(i, {})
        evidence = []
        for bullet in s.get("bullets") or []:
            if isinstance(bullet, dict) and bullet.get("evidence"):
                evidence.append({"type": "text", "quote": clip_text(bullet.get("text", ""), 220), "evidence": bullet.get("evidence")})
        if s.get("figure"):
            f = s["figure"]
            evidence.append({"type": "figure", "label": f.get("label"), "caption": f.get("caption"), "source": f.get("source"), "figure_type": f.get("type"), "provenance": f.get("provenance")})
        if s.get("table"):
            t = s["table"]
            evidence.append({"type": "table", "label": t.get("label"), "caption": t.get("caption"), "source": t.get("source")})
        if s.get("chart"):
            c = s["chart"]
            evidence.append({"type": "chart", "label": c.get("label"), "caption": c.get("caption"), "source": c.get("source"), "unit": c.get("unit"),
                             "data_source": c.get("data_source"),
                             "series": [{"name": x.get("name"), "raw_values": x.get("raw_values") or x.get("values")} for x in (c.get("series") or [])]})
        numbers = numeric_rows.get(i, {}).get("numbers", [])
        src = source_rows.get(i, {})
        page_checks = {
            "title_present": bool(s.get("title")),
            "source_locator": s.get("source"),
            "source_pages_in_range": src.get("pages_in_range"),
            "source_entities_verified": bool(src.get("figures_verified", True) and src.get("tables_verified", True)),
            "notes_present": bool(s.get("notes")),
            "numbers_supported": all(t.get("found_in_paper") for t in numbers) if numbers else None,
            "figure_present": b.get("has_figure_shape"),
            "table_present": b.get("has_table_shape"),
            "chart_present": b.get("has_chart_shape"),
            "layout": b.get("layout"),
        }
        slides.append({
            "page": i,
            "slide_id": b.get("slide_id"),
            "role": s.get("kind"),
            "title": s.get("title"),
            "claim": s.get("claim"),
            "source_locator": s.get("source"),
            "expected_bullets": [x.get("text") for x in (s.get("bullets") or []) if isinstance(x, dict)],
            "evidence": evidence,
            "notes": {"present": bool(s.get("notes")), "chars": len(s.get("notes") or ""), "notes": s.get("notes") or ""},
            "visuals": {
                "figure": (s.get("figure") or {}).get("label"),
                "table": (s.get("table") or {}).get("label"),
                "chart": (s.get("chart") or {}).get("label"),
            },
            "numbers": numbers,
            "checks": page_checks,
            "status": "checked" if qa else "pending_audit",
        })
    doc = {
        "schema": "acadeck-page-specs/1.0",
        "created_at": now_iso(),
        "case_id": (plan.get("meta") or {}).get("case_id") or manifest.get("case_id"),
        "slide_count": len(slides),
        "note": "Page-level gold standard: per-page claim, evidence locators, numbers, visuals and notes used to verify the deliverable.",
        "slides": slides,
    }
    save_json(out / "page_specs.json", doc)
    lines = ["# Page-level gold standard", "", "| Page | Role | Title | Source locator | Figure | Table | Chart | Notes | Numbers supported |", "|---:|---|---|---|---|---|---|---|---|---|"]
    for s in slides:
        def esc(x):
            return str(x or "").replace("|", "\\|").replace("\n", " ")[:160]
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            s["page"], esc(s["role"]), esc(s["title"]), esc(s["source_locator"]),
            esc(s["visuals"].get("figure")), esc(s["visuals"].get("table")), esc(s["visuals"].get("chart")),
            "yes" if s["notes"]["present"] else "no",
            s["checks"].get("numbers_supported")))
    lines.append("")
    lines.append("The JSON beside this table records bullet-level evidence, chart data values, numeric checks and per-page verification status.")
    write_text(out / "page_specs.md", "\n".join(lines))


def _copy_source_artifacts(out, work):
    out = ensure_dir(out)
    work = Path(work)
    src_dir = ensure_dir(out / "sources")
    import shutil
    for name in ("paper.md", "extract.json", "template.json", "inputs.json", "prepared.json",
                 "start_deck.json", "start_deck.plan.json", "task.md", "template_baseline.json",
                 "input_template.json", "chart_bindings.json"):
        p = work / name
        if p.exists():
            try:
                shutil.copyfile(str(p), str(src_dir / name))
            except Exception:
                pass
    return src_dir


def _write_source_manifest(out, work, deliverable_version):
    out = ensure_dir(out)
    work = Path(work)
    prepared = load_json(work / "prepared.json", {}) or {}
    inputs = load_json(work / "inputs.json", {}) or {}
    files = []
    input_dir_value = prepared.get("input_dir") or inputs.get("input_dir")
    if input_dir_value and Path(input_dir_value).exists():
        input_dir = Path(input_dir_value)
        for p in sorted(input_dir.rglob("*")):
            if p.is_file():
                try:
                    files.append({"path": relpath(p, input_dir), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
                except Exception:
                    pass
    outputs = []
    for name in ("deck.pptx", "preview.pdf", "result.json", "qa_report.json", "change_log.md", "version_history.json",
                 "page_specs.json", "chart_manifest.json", "evidence_map.csv", "speaker_notes.md", "render_report.json"):
        p = out / name
        if p.exists():
            outputs.append({"path": name, "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    src_dir = out / "sources"
    if src_dir.exists():
        for p in sorted(src_dir.iterdir()):
            if p.is_file():
                outputs.append({"path": "sources/%s" % p.name, "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    doc = {
        "schema": "acadeck-source-manifest/1.0",
        "created_at": now_iso(),
        "case_id": prepared.get("case_id"),
        "deliverable_version": deliverable_version,
        "input_dir": str(input_dir_value) if input_dir_value else None,
        "inputs": files,
        "paper": prepared.get("paper"),
        "template": prepared.get("template"),
        "starting_deck": prepared.get("starting_deck"),
        "template_baseline": load_json(work / "template_baseline.json", {}),
        "data_files": prepared.get("data_files"),
        "sources_dir": "sources",
        "outputs": outputs,
    }
    save_json(out / "source_manifest.json", doc)


def _versioning_payload(out, index):
    out = Path(out)
    versions = []
    for v in index.get("versions", []):
        versions.append({
            "version": v.get("version"),
            "parent": v.get("parent"),
            "action": v.get("action"),
            "message": v.get("message", ""),
            "created_at": v.get("created_at"),
            "slide_count": v.get("slide_count"),
            "deck_sha256": v.get("deck_sha256"),
            "deliverable": bool(v.get("deliverable")),
            "diff": v.get("diff"),
        })
    latest_diff = out / "latest_diff.json"
    return {
        "schema": "acadeck-versioning/1.0",
        "current": index.get("current"),
        "deliverable": index.get("deliverable"),
        "version_count": len(versions),
        "rollback_supported": True,
        "versions": versions,
        "latest_diff": str(latest_diff.resolve()) if latest_diff.exists() else None,
        "change_log": str((out / "change_log.md").resolve()) if (out / "change_log.md").exists() else None,
        "version_history": str((out / "version_history.json").resolve()) if (out / "version_history.json").exists() else None,
    }


def _copy_latest_diff(out, index):
    out = Path(out)
    chosen = None
    for v in reversed(index.get("versions", [])):
        if v.get("diff"):
            d = _version_dir(out, v["version"]) / "diff.json"
            if d.exists():
                chosen = (v["version"], d)
                break
    if chosen:
        import shutil
        shutil.copyfile(str(chosen[1]), str(out / "latest_diff.json"))
        md = _version_dir(out, chosen[0]) / "diff.md"
        if md.exists():
            shutil.copyfile(str(md), str(out / "latest_diff.md"))
    return chosen[0] if chosen else None


def _write_page_specs_path(out):
    p = Path(out) / "page_specs.json"
    return str(p.resolve()) if p.exists() else None


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

def _run_finalize(work, out, deliverable=None, no_render=False):
    import types
    return _cmd_finalize(types.SimpleNamespace(work=str(work), out=str(out),
                                               deliverable=deliverable, no_render=no_render))


def _annotate_next_action(out, mode, input_dir):
    try:
        result = load_json(Path(out) / "result.json")
        if not isinstance(result, dict):
            return
        result["mode"] = mode
        task = ""
        try:
            p = Path(input_dir) / "task.md"
            if p.exists():
                task = p.read_text(encoding="utf-8-sig")
        except Exception:
            pass
        if mode == "edit" or re.search(
            r"edit round|revision|revise|modified|modify|修改|编辑|修订|迭代|version history",
            task, re.I,
        ):
            result["next_action"] = "edit"
        save_json(Path(out) / "result.json", result)
    except Exception:
        pass


def _cmd_prepare(args):
    res = prepare(args.input, args.work)
    if not res.get("ok"):
        print("prepare failed: %s" % (res.get("inputs", {}) or {}).get("error"))
        return 1
    prep = res["prepared"]
    print("Prepared: %s" % prep["work_dir"])
    print("  case_id: %s" % prep["case_id"])
    print("  mode: %s (starting deck: %s)" % (prep.get("mode"), prep.get("starting_deck")))
    print("  paper: %s (%s pages, status=%s)" % (prep["paper"]["path"], prep["paper"]["page_count"], prep["paper"]["status"]))
    print("  template: %s (%s layouts, status=%s)" % (prep["template"]["path"], prep["template"]["layout_count"], prep["template"]["status"]))
    print("  constraints: %s" % json.dumps(prep.get("constraints") or {}, ensure_ascii=False))
    if prep.get("data_files"):
        print("  data files: %s" % ", ".join(x.get("path", "") for x in prep["data_files"][:10]))
    if prep.get("starting_deck"):
        print("  starting deck: %s (%s slides)" % (prep["starting_deck"], (prep.get("starting_deck_info") or {}).get("slide_count")))
    for n in prep.get("notes") or []:
        print("  note: %s" % n)
    if args.out:
        idx = _ensure_starting_version(args.work, args.out)
        if idx and idx.get("current"):
            print("  version: %s copied to %s/deck.pptx" % (idx.get("current"), Path(args.out)))
    if prep.get("mode") == "edit":
        print("Next: run edit --work %s --out %s (it reads edit instructions from /input and finalizes)." % (args.work, args.out or "<out>"))
    else:
        print("Next: run build --input %s --work %s --out %s (prepare + quality plan + build + audit in one command)." % (args.input, args.work, args.out or "<out>"))
    return 0


def _cmd_plan(args):
    work = Path(args.work)
    plan = draft_plan(work, args.slides)
    out = Path(args.out) if args.out else work / "deck.plan.json"
    if out.exists() and not args.force:
        alt = work / "deck.plan.generated.json"
        save_json(alt, plan)
        print("Plan already exists at %s; wrote a fresh draft to %s. Edit the plan and use build." % (out, alt))
    else:
        save_json(out, plan)
        print("Wrote draft plan: %s (%d slides)" % (out, len(plan["slides"])))
    prepared = load_json(work / "prepared.json", {}) or {}
    start = prepared.get("starting_deck")
    if start and Path(start).exists():
        try:
            sp = plan_from_deck(start, work)
            save_json(work / "start_deck.plan.json", sp)
            print("Wrote starting-deck view: %s" % (work / "start_deck.plan.json"))
        except Exception as exc:
            print("Could not draft a plan from the starting deck: %s" % exc)
    print("Plan ready: claim titles, short bullets, auto-matched visuals, 2-4 sentence notes and source locators are already filled in. Build can use it directly.")
    return 0


def _cmd_build(args):
    work = Path(args.work)
    out = ensure_dir(args.out)
    input_dir = getattr(args, "input", None)
    plan_path = None
    if input_dir:
        prep_res = prepare(input_dir, args.work)
        if not prep_res.get("ok"):
            print("prepare failed: %s" % ((prep_res.get("inputs") or {}).get("error")))
            return 1
        prep = prep_res["prepared"]
        print("Prepared: %s (case_id=%s, mode=%s)" % (work, prep.get("case_id"), prep.get("mode")))
        if prep.get("mode") == "edit" or prep.get("starting_deck"):
            idx = _ensure_starting_version(args.work, args.out)
            if idx and idx.get("current"):
                print("Starting deck registered as %s in %s" % (idx.get("current"), out))
            print("Next: run edit --work %s --out %s to apply the edit instructions from /input." % (args.work, args.out))
            if not getattr(args, "no_finalize", False):
                rc = _run_finalize(args.work, args.out)
                if rc == 0:
                    _annotate_next_action(args.out, "edit", input_dir)
                return rc
            return 0
        plan_path = work / "deck.plan.json"
        try:
            if plan_path.exists():
                import shutil
                shutil.copyfile(str(plan_path), str(work / "deck.plan.prev.json"))
        except Exception:
            pass
        plan = draft_plan(work)
        save_json(plan_path, plan)
        print("Plan: %s (%d slides, auto quality)" % (plan_path, len(plan.get("slides", []))))
    else:
        plan_path = Path(args.plan)
    if not plan_path.exists():
        print("Plan not found: %s" % plan_path)
        return 1
    _invalidate_outputs(out, include_generated=False)
    try:
        manifest = build_deck(plan_path, work, out, template_path=args.template, keep_existing=args.keep_existing)
    except Exception as exc:
        print("BUILD FAILED: %s" % exc)
        try:
            prep = load_json(work / "prepared.json", {}) or {}
            save_json(out / "result.json", {
                "schema": "acadeck-result/1.0",
                "case_id": prep.get("case_id") or "unspecified",
                "status": "failed",
                "error": str(exc),
                "generated_at": now_iso(),
                "outputs": {"result_json": str((out / "result.json").resolve())},
            })
        except Exception:
            pass
        return 1
    print("Built: %s (%d slides)" % (manifest["deck_path"], manifest["slide_count"]))
    index = load_index(out)
    parent = index.get("current")
    t = manifest.get("template") or {}
    baseline = {"source": "build_manifest", "path": t.get("path"), "sha256": t.get("sha256"), "hashes": t.get("input_part_hashes") or {}}
    try:
        built_deck = Path(manifest.get("deck_path") or (out / "deck.pptx"))
        res = commit_version(out, built_deck, action="build", message=args.message or "build from plan",
                             parent=parent, artifacts={"plan.json": str(plan_path)},
                             extra={"template_baseline": baseline, "template_used": bool(t.get("used"))})
    except Exception as exc:
        print("VERSION COMMIT FAILED: %s" % exc)
        return 1
    try:
        import shutil
        if (out / "build_manifest.json").exists():
            shutil.copyfile(str(out / "build_manifest.json"), str(_version_dir(out, res["version"]) / "build_manifest.json"))
    except Exception:
        pass
    print("Version: %s (parent: %s)" % (res["version"], parent or "none"))
    if getattr(args, "no_finalize", False):
        print("Next: run finalize, or another edit round.")
        return 0
    rc = _run_finalize(args.work, args.out)
    if rc == 0:
        _annotate_next_action(args.out, "generate", input_dir)
    return rc


def _record_edit_failure(work, message):
    try:
        p = Path(work) / "edit_attempts.jsonl"
        ensure_dir(p.parent)
        with p.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"created_at": now_iso(), "status": "failed", "error": clip_text(message, 800)}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _cmd_edit(args):
    work = Path(args.work)
    out = ensure_dir(args.out)
    if not (out / "deck.pptx").exists():
        idx = _ensure_starting_version(work, out)
        if idx is None:
            print("No current deck found. Run build first, or prepare with a starting deck.")
            return 1
    auto = False
    ops_path = getattr(args, "ops", None)
    if not ops_path:
        from edit_auto import build_ops
        try:
            auto_res = build_ops(work, out, message=args.message)
        except Exception as exc:
            print("EDIT PLAN FAILED: %s: %s" % (type(exc).__name__, exc))
            _record_edit_failure(work, "%s: %s" % (type(exc).__name__, exc))
            return 1
        ops_path = auto_res["ops_path"]
        auto = True
        rep = auto_res["report"]
        print("Auto ops: %s (source=%s, ops=%d, limitations=%d)" % (
            ops_path, rep.get("source"), rep.get("ops_generated", 0), len(rep.get("limitations") or [])))
        for line in rep.get("limitations") or []:
            print("  limitation: %s" % line)
    try:
        res = edit_deck(ops_path, work, out, base_version=args.base_version, message=args.message)
    except EditError as exc:
        print("EDIT FAILED: %s" % exc)
        _record_edit_failure(work, str(exc))
        return 1
    except Exception as exc:
        print("EDIT FAILED: %s: %s" % (type(exc).__name__, exc))
        _record_edit_failure(work, "%s: %s" % (type(exc).__name__, exc))
        return 1
    _invalidate_outputs(out, include_generated=True)
    index = load_index(out)
    _refresh_deliverable(out, index)
    meta = res.get("meta") or {}
    ds = meta.get("diff_summary") or {}
    print("Edited: version %s (parent: %s)" % (res["version"], meta.get("parent")))
    print("  diff: %s changed, %s unchanged, %s added, %s removed, %s moved" % (
        ds.get("changed"), ds.get("unchanged"), ds.get("added"), ds.get("removed"), ds.get("moved")))
    iso = res.get("isolation") or {}
    print("  isolation: %s (untouched slides unchanged: %s, template parts unchanged: %s)" % (
        iso.get("status"), iso.get("untouched_slides_unchanged"), iso.get("template_parts_unchanged")))
    do_finalize = bool(getattr(args, "finalize", False)) or (auto and not getattr(args, "no_finalize", False))
    if getattr(args, "no_finalize", False):
        do_finalize = False
    if do_finalize:
        return _run_finalize(args.work, args.out)
    print("Next: run finalize (or another edit round).")
    return 0


def _cmd_rollback(args):
    work = Path(args.work)
    out = ensure_dir(args.out)
    try:
        res = rollback_to(out, args.to, message=args.message or ("rollback to %s" % args.to))
    except EditError as exc:
        print("ROLLBACK FAILED: %s" % exc)
        return 1
    _invalidate_outputs(out, include_generated=True)
    index = load_index(out)
    _refresh_deliverable(out, index)
    print("Rolled back: new version %s copies %s (parent: %s)" % (res["version"], args.to, (res.get("meta") or {}).get("parent")))
    print("Next: run finalize to designate the deliverable version.")
    return 0


def _cmd_history(args):
    out = ensure_dir(args.out)
    index = load_index(out)
    if args.json:
        print(json.dumps(index, ensure_ascii=False, indent=2))
        return 0
    if not index.get("versions"):
        print("No versions recorded in %s" % out)
        return 0
    print("Version  Action    Parent  Slides  Deliverable  Message")
    for v in index["versions"]:
        print("%-8s %-9s %-7s %-7s %-12s %s" % (
            v.get("version"), v.get("action"), v.get("parent") or "-", v.get("slide_count"),
            "yes" if v.get("deliverable") else "no", clip_text(v.get("message", ""), 80)))
    print("Current: %s; deliverable: %s" % (index.get("current"), index.get("deliverable") or "not designated"))
    return 0


def _cmd_diff(args):
    out = ensure_dir(args.out)
    index = load_index(out)
    to_v = args.to or index.get("current")
    from_v = args.from_version
    if not from_v or not to_v:
        print("diff requires --from and a target version (or a current version).")
        return 1
    old = version_deck_path(out, from_v)
    new = version_deck_path(out, to_v)
    if not old.exists() or not new.exists():
        print("Version snapshot not found: %s or %s" % (from_v, to_v))
        return 1
    diff = diff_decks(old, new)
    md = diff_markdown(diff)
    if args.out_file:
        write_text(args.out_file, md)
        print("Wrote diff: %s" % args.out_file)
    print(md)
    return 0


def _cmd_finalize(args):
    work = Path(args.work)
    out = ensure_dir(args.out)
    index = load_index(out)
    if not index.get("versions"):
        if (out / "deck.pptx").exists():
            commit_version(out, out / "deck.pptx", action="base", message="deck registered at finalize", parent=None)
            index = load_index(out)
        else:
            print("No deck or version found in %s; build or edit first." % out)
            return 1
    target = args.deliverable or index.get("current")
    if not any(v.get("version") == target for v in index.get("versions", [])):
        print("Deliverable version %s does not exist." % target)
        return 1
    try:
        set_deliverable(out, target)
    except EditError as exc:
        print("FINALIZE FAILED: %s" % exc)
        return 1
    index = load_index(out)
    deck = out / "deck.pptx"
    prepared = load_json(work / "prepared.json", {}) or {}
    baseline = _baseline_for_finalize(work, out, index, prepared)
    build_manifest = load_json(out / "build_manifest.json")
    plan = None
    from_build_plan = False
    if isinstance(build_manifest, dict) and build_manifest.get("normalized_plan"):
        bm_deck = build_manifest.get("deck_path")
        if bm_deck and Path(bm_deck).exists() and sha256_file(bm_deck) == sha256_file(deck):
            plan = build_manifest["normalized_plan"]
            from_build_plan = True
    if plan is None:
        plan = plan_from_deck(deck, work)
        ref = load_json(work / "deck.plan.json")
        if not isinstance(ref, dict):
            ref = (build_manifest or {}).get("normalized_plan") if isinstance(build_manifest, dict) else None
        plan = _enrich_plan_from_plan(plan, ref)
    manifest = manifest_from_deck(deck, work, plan=plan, baseline=baseline, edit_mode=not from_build_plan)
    # keep build-time warnings/errors (missing figures, rejected charts, ...)
    prior_issues = []
    seen_issues = set()
    candidates = [load_json(out / "build_manifest.json")]
    for v in index.get("versions", []):
        candidates.append(load_json(_version_dir(out, v["version"]) / "build_manifest.json"))
    for cand in candidates:
        for bi in (cand or {}).get("issues", []) if isinstance(cand, dict) else []:
            key = (bi.get("code"), bi.get("slide"), bi.get("message"))
            if key not in seen_issues:
                prior_issues.append(bi)
                seen_issues.add(key)
    manifest["issues"] = prior_issues + list(manifest.get("issues", []))
    save_json(work / "final.plan.json", plan)
    save_json(out / "build_manifest.json", manifest)
    save_json(out / "outline.json", plan)
    try:
        _write_notes_and_map(out, manifest, plan)
    except Exception as exc:
        print("Warning: speaker notes / evidence map could not be written: %s" % exc)
    chart_manifest = _build_chart_manifest(deck, plan)
    save_json(out / "chart_manifest.json", chart_manifest)
    _write_page_specs(out, plan, manifest, qa=None)
    _copy_latest_diff(out, index)
    versioning = _versioning_payload(out, index)
    latest_v = index.get("versions", [])[-1] if index.get("versions") else {}
    latest_meta = load_json(_version_dir(out, latest_v.get("version")) / "meta.json", {}) if latest_v else {}
    version_issues = []
    if target != index.get("deliverable"):
        version_issues.append({"code": "deliverable_missing", "severity": "error", "message": "No deliverable version is designated."})
    if latest_v.get("action") == "edit" and (latest_meta.get("isolation") or {}).get("status") != "verified":
        version_issues.append({"code": "edit_isolation_failed", "severity": "error", "message": "The last edit round did not pass the isolation check."})
    missing_snapshots = [v.get("version") for v in index.get("versions", []) if not version_deck_path(out, v.get("version")).exists()]
    if missing_snapshots:
        version_issues.append({"code": "version_snapshot_missing", "severity": "error", "message": "Missing version snapshots: %s" % ", ".join(missing_snapshots)})
    else:
        version_issues.append({"code": "rollback_ready", "severity": "info", "message": "All %d version snapshots are present; rollback is available." % len(index.get("versions", []))})
    if len(index.get("versions", [])) < 2:
        version_issues.append({"code": "single_version", "severity": "warning", "message": "Only one version exists; the task expects visible edit iteration. Add an edit round before final delivery if the task requires it."})
    if latest_v.get("version") != target:
        version_issues.append({"code": "deliverable_not_latest", "severity": "warning", "message": "The deliverable %s is not the latest version %s." % (target, latest_v.get("version"))})
    src_dir = _copy_source_artifacts(out, work)
    _write_source_manifest(out, work, target)
    extras = {
        "versioning": versioning,
        "deliverable_version": target,
        "change_log_path": str((out / "change_log.md").resolve()) if (out / "change_log.md").exists() else None,
        "version_history": versioning["versions"],
        "latest_diff": versioning.get("latest_diff"),
        "page_specs_path": str((out / "page_specs.json").resolve()) if (out / "page_specs.json").exists() else None,
        "page_specs": str((out / "page_specs.json").resolve()) if (out / "page_specs.json").exists() else None,
        "chart_manifest": chart_manifest,
        "chart_manifest_path": str((out / "chart_manifest.json").resolve()) if (out / "chart_manifest.json").exists() else None,
        "source_manifest_path": str((out / "source_manifest.json").resolve()) if (out / "source_manifest.json").exists() else None,
    }
    # make sure a run log exists before audit assembles the result
    if not (out / "run_log.jsonl").exists():
        try:
            if (work / "run_log.jsonl").exists():
                import shutil
                shutil.copyfile(str(work / "run_log.jsonl"), str(out / "run_log.jsonl"))
            else:
                with (out / "run_log.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps({"created_at": now_iso(), "command": "finalize", "status": "started", "detail": "finalize began"}, ensure_ascii=False) + "\n")
        except Exception:
            pass
    if args.no_render:
        render = load_json(out / "render_report.json", {}) or {}
    else:
        render = render_deck(deck, out)
        print("Render: %s (PDF pages=%s, PNG=%s)" % (render.get("status"), render.get("pdf_page_count"), render.get("png_count")))
    try:
        qa = audit_deck(work / "final.plan.json", deck, work, out, template_path=baseline.get("path"),
                        render_report=render, extras=extras, extra_issues=version_issues,
                        chart_entries=chart_manifest.get("charts"))
    except Exception as exc:
        print("FINALIZE AUDIT FAILED: %s: %s" % (type(exc).__name__, exc))
        try:
            prep = prepared or {}
            save_json(out / "result.json", {
                "schema": "acadeck-result/1.0",
                "case_id": prep.get("case_id") or "unspecified",
                "status": "failed",
                "error": "%s: %s" % (type(exc).__name__, exc),
                "generated_at": now_iso(),
                "outputs": {"result_json": str((out / "result.json").resolve())},
            })
        except Exception:
            pass
        return 1
    try:
        _write_page_specs(out, plan, manifest, qa=qa)
        _write_source_manifest(out, work, target)
        result = load_json(out / "result.json")
        if isinstance(result, dict):
            result["build_issues"] = result.get("changes")
            auto_report = load_json(work / "auto_edit_report.json")
            if isinstance(auto_report, dict) and auto_report.get("ops_generated") is not None:
                keys = ("schema", "created_at", "source", "input_dir", "instruction_lines",
                        "parsed_instructions", "explicit_ops", "ops_generated", "ops_file", "limitations")
                slim = {k: auto_report.get(k) for k in keys if k in auto_report}
                result["edit_generation"] = slim
                extra_lim = auto_report.get("limitations") or []
                if extra_lim:
                    result["limitations"] = list(dict.fromkeys((result.get("limitations") or []) + extra_lim))
                    result["uncertainty"] = list(dict.fromkeys((result.get("uncertainty") or []) + extra_lim))
            result.update({
                "versioning": versioning,
                "changes": [{"version": v.get("version"), "action": v.get("action"), "message": v.get("message"), "parent": v.get("parent")} for v in versioning["versions"]],
                "deliverable_version": target,
                "version_history": versioning["versions"],
                "latest_diff": versioning.get("latest_diff"),
                "change_log_path": extras.get("change_log_path"),
                "page_specs_path": extras.get("page_specs_path"),
                "chart_manifest_path": extras.get("chart_manifest_path"),
                "source_manifest_path": extras.get("source_manifest_path"),
                "run_log_path": str((out / "run_log.jsonl").resolve()) if (out / "run_log.jsonl").exists() else None,
                "versions_dir": str((out / "versions").resolve()) if (out / "versions").exists() else None,
            })
            save_json(out / "result.json", result)
    except Exception as exc:
        print("Warning: post-audit refresh failed: %s" % exc)
    print("Deliverable: %s (root deck.pptx)" % target)
    print("Audit: %s (errors=%s, warnings=%s, slides=%s)" % (qa.get("status"), qa.get("hard_issue_count"), qa.get("warning_count"), manifest.get("slide_count")))
    print("Result: %s" % (out / "result.json"))
    for issue in qa.get("issues", []):
        if issue.get("severity") in ("error", "warning"):
            print("  [%s] %s" % (issue.get("severity"), issue.get("message")))
    return 0


def selftest_main() -> int:
    checks = []

    def check(name, fn):
        try:
            fn()
            checks.append((name, True, ""))
        except Exception as exc:
            checks.append((name, False, "%s: %s" % (type(exc).__name__, exc)))

    def t_draft():
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            work = ensure_dir(d / "work")
            extract = {
                "status": "complete", "language": "en", "title": "A synthetic title", "authors": "A. Author", "doi": "",
                "abstract": "We ask whether the signal rises with dose. Here we show that it does. The response is measured at three doses.",
                "page_count": 4,
                "sections": [
                    {"title": "Abstract", "page": 1, "segments": [{"page": 1, "text": "We ask whether the signal rises with dose. Here we show that it does."}]},
                    {"title": "Introduction", "page": 1, "segments": [{"page": 1, "text": "Whether the signal rises with dose remains unclear. Here we investigate this question. Previous work used a single dose."}]},
                    {"title": "Methods", "page": 2, "segments": [{"page": 2, "text": "We used a controlled assay. We measured the response at three doses. We compared treated and control samples."}]},
                    {"title": "Results", "page": 2, "segments": [{"page": 2, "text": "The signal increased by 12.5% at the middle dose. This effect was replicated in the independent cohort. The highest dose showed a plateau."}]},
                    {"title": "Limitations", "page": 3, "segments": [{"page": 3, "text": "This study is limited to one cell line. Future work should test other models."}]},
                    {"title": "Conclusion", "page": 4, "segments": [{"page": 4, "text": "The signal rises with dose in this model. The finding supports further testing."}]},
                ],
                "figures": [], "tables": [], "extraction_limitations": [],
            }
            save_json(work / "extract.json", extract)
            save_json(work / "prepared.json", {"case_id": "self", "constraints": {"slide_count": 8}, "template": {}, "paper": {}})
            save_json(work / "inputs.json", {"constraints": {"slide_count": 8}})
            save_json(work / "template.json", {"recommended": {}})
            plan = draft_plan(work)
            assert len(plan["slides"]) == 8, len(plan["slides"])
            assert all(s.get("notes") for s in plan["slides"])
            assert all(s.get("source") for s in plan["slides"])
            for s in plan["slides"]:
                assert len(s.get("title", "")) <= 90, s.get("title")
                assert len(s.get("bullets") or []) <= 4, s.get("title")
                for b in s.get("bullets") or []:
                    assert len(str(b.get("text", "")).split()) <= 16, b
                from skill_common import split_sentences
                ns = len(split_sentences(s.get("notes", "")))
                assert 2 <= ns <= 4, (ns, s.get("notes"))
            joined = " ".join(s.get("claim", "") for s in plan["slides"])
            assert "12.5" in joined

    def t_locator():
        r = [{"page": 2}, {"page": 3}, {"page": 3}]
        assert _locator(r, "en") == "pp. 2-3", _locator(r, "en")
        assert _locator([{"page": 2}], "zh", "图 1") == "第 2 页，图 1"

    def t_enrich():
        plan = {"meta": {}, "slides": [{"title": "T", "claim": "T", "bullets": [{"text": "A"}], "chart": {"series": [{"name": "s", "values": [1.0, 2.0]}]}}]}
        ref = {"slides": [{"claim": "C", "bullets": [{"text": "A", "evidence": "p. 2"}], "chart": {"label": "Figure 1", "source": "p. 2", "series": [{"name": "s", "values": [1, 2], "raw_values": ["1.0", "2.0"]}]}}]}
        out = _enrich_plan_from_plan(plan, ref)
        assert out["slides"][0]["claim"] == "C"
        assert out["slides"][0]["bullets"][0]["evidence"] == "p. 2"
        assert out["slides"][0]["chart"]["label"] == "Figure 1"
        assert out["slides"][0]["chart"]["series"][0]["raw_values"] == ["1.0", "2.0"]

    def t_parser():
        parser = build_parser()
        sub = parser._subparsers._group_actions[0]
        for cmd in ("prepare", "plan", "build", "edit", "rollback", "history", "diff", "finalize"):
            assert cmd in sub.choices
        build_opts = {o for a in sub.choices["build"]._actions for o in a.option_strings}
        edit_opts = {o for a in sub.choices["edit"]._actions for o in a.option_strings}
        for flag in ("--input", "--plan", "--work", "--out", "--no-finalize"):
            assert flag in build_opts, flag
        for flag in ("--ops", "--work", "--out", "--base-version", "--finalize", "--no-finalize"):
            assert flag in edit_opts, flag

    for name, fn in [("draft generation", t_draft), ("source locator", t_locator), ("plan enrichment", t_enrich), ("command registration", t_parser)]:
        check(name, fn)
    failed = [c for c in checks if not c[1]]
    for name, ok, detail in checks:
        print(("PASS " if ok else "FAIL ") + name + ((" :: " + detail) if detail else ""))
    print("acadeck self-test: %d passed, %d failed" % (len(checks) - len(failed), len(failed)))
    return 1 if failed else 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="acadeck: generate an editable, evidence-mapped academic deck from a paper and a real template; edit it page by page with version history, rollback and export checks.",
    )
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("--self-test", action="store_true", help="run built-in checks and exit")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("prepare", help="discover paper/template/starting deck/data, extract text, inspect the template, register v0 for a starting deck")
    p.add_argument("--input", required=True, help="input directory (for example /input)")
    p.add_argument("--work", required=True, help="work directory (for example /app/work)")
    p.add_argument("--out", help="output directory to register the starting deck as version v0")
    p.set_defaults(func=_cmd_prepare)

    p = sub.add_parser("plan", help="write a delivery-quality page-plan draft from the extracted paper")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--slides", type=int, help="override the target number of slides")
    p.add_argument("--out", help="optional output plan path")
    p.add_argument("--force", action="store_true", help="overwrite an existing plan")
    p.set_defaults(func=_cmd_plan)

    p = sub.add_parser("build", help="one-command build: prepare + quality plan + build + audit (or build an explicit plan)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--input", help="input directory (for example /input); runs prepare + quality plan + build")
    g.add_argument("--plan", help="deck plan JSON (advanced: build an explicit plan)")
    p.add_argument("--work", required=True, help="work directory (for example /app/work)")
    p.add_argument("--out", required=True, help="output directory (for example /app/output)")
    p.add_argument("--template", help="optional explicit template path")
    p.add_argument("--keep-existing", action="store_true", help="keep slides already present in the template")
    p.add_argument("--message", help="version message")
    p.add_argument("--no-finalize", action="store_true", help="skip rendering/auditing as part of build (diagnostic use)")
    p.set_defaults(func=_cmd_build)

    p = sub.add_parser("edit", help="apply an ops round (or auto-generate ops from /input instructions), preserve every other part byte-for-byte, and commit a new version")
    p.add_argument("--ops", help="ops JSON file (schema acadeck-edits/1.0); omit to generate ops from /input task.md/case.json instructions")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--out", required=True, help="output directory with the current deck and versions")
    p.add_argument("--base-version", help="edit an older version snapshot instead of the current deck")
    p.add_argument("--message", help="version message describing the round")
    p.add_argument("--finalize", action="store_true", help="run finalize (render + audit + result.json) after this edit; default when --ops is omitted")
    p.add_argument("--no-finalize", action="store_true", help="skip finalize after an auto-generated edit")
    p.set_defaults(func=_cmd_edit)

    p = sub.add_parser("rollback", help="restore an earlier snapshot as a new immutable version")
    p.add_argument("--to", required=True, help="target version id (for example v1)")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--message", help="rollback message")
    p.set_defaults(func=_cmd_rollback)

    p = sub.add_parser("history", help="list versions, current version and deliverable version")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--json", action="store_true", help="print the full version index as JSON")
    p.set_defaults(func=_cmd_history)

    p = sub.add_parser("diff", help="compute a per-slide diff between two versions")
    p.add_argument("--from", dest="from_version", required=True, help="older version id")
    p.add_argument("--to", help="newer version id (defaults to current)")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--out-file", help="optional path to write the Markdown diff")
    p.set_defaults(func=_cmd_diff)

    p = sub.add_parser("finalize", help="designate the deliverable, render previews, audit everything and write result.json")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--deliverable", help="version id to deliver (defaults to current)")
    p.add_argument("--no-render", action="store_true", help="skip PDF/PNG rendering (diagnostic use; audit will report it as unavailable)")
    p.set_defaults(func=_cmd_finalize)
    return parser


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print("%s %s" % (TOOL_NAME, VERSION))
        return 0
    if args.self_test:
        return selftest_main()
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    if not HAS_DEPS:
        print("Required local modules could not be imported: %s" % IMPORT_ERROR)
        return 1
    work = getattr(args, "work", None)
    out = getattr(args, "out", None)
    try:
        rc = args.func(args)
    except BrokenPipeError:
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        _log_run(work, out, argv, "failed", "%s: %s" % (type(exc).__name__, exc))
        return 1
    _log_run(work, out, argv, "ok" if rc == 0 else "failed", "exit=%s" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
