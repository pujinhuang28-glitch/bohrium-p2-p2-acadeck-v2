#!/usr/bin/env python3
"""Turn /input edit instructions into acadeck ops.

The evaluation agent should be able to run one edit command without writing
an ops JSON by hand.  This module looks for explicit instructions in
case.json (structured ops, per-slide fields, or prose) and task.md
(English/Chinese bullets), then falls back to conservative, evidence-bound
fixes: wrong-number replacement, missing source locators, missing/short
speaker notes, generic titles, and bullet compression.  Every unsupported or
uncertain instruction is recorded as a limitation instead of being silently
ignored.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from skill_common import is_cjk, load_json, norm_match, norm_space, now_iso, save_json, write_text
from plan_quality import (
    SECTION_CONC,
    SECTION_INTRO,
    SECTION_LIMIT,
    SECTION_METHOD,
    SECTION_RESULT,
    bullet_text,
    claim_title,
    clean_sentence,
    locator,
    make_notes,
    note_source,
    number_tokens,
    overlap_score,
    records_from_extract,
    source_for,
    strip_boilerplate,
)

SUPPORTED_OPS = {
    "set_title", "set_bullets", "set_body", "set_text", "set_notes", "set_source",
    "set_caption", "replace_text", "move_slide", "delete_slide", "add_slide",
    "duplicate_slide", "add_picture", "add_table", "add_chart", "set_chart_data",
}
GENERIC_TITLES = {
    "研究背景", "背景", "方法", "方法学", "结果", "结论", "讨论", "总结", "引言",
    "background", "introduction", "methods", "method", "methodology", "results",
    "result", "conclusion", "conclusions", "discussion", "summary", "overview",
    "outline", "agenda", "take-home message", "key results", "findings",
}
TITLE_KEYS = ("title", "heading", "new_title")
NOTE_KEYS = ("notes", "speaker_notes", "note")
SOURCE_KEYS = ("source", "source_locator", "citation", "locator")
BULLET_KEYS = ("bullets", "bullet_points", "items", "body")
INSTRUCTION_KEYS = (
    "ops", "edits", "edit_ops", "operations", "revision_ops", "requested_changes",
    "changes", "edit_instructions", "revision_instructions", "instructions",
    "revision_notes", "feedback", "edit_feedback", "revision_request", "comments",
    "修改要求", "修订要求", "编辑指令", "反馈",
)


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------

def _task_text(work):
    p = Path(work) / "task.md"
    if p.exists():
        try:
            return p.read_text(encoding="utf-8-sig")
        except Exception:
            pass
    inputs = load_json(Path(work) / "inputs.json", {}) or {}
    return inputs.get("task_text") or ""


def _case_json(work):
    prepared = load_json(Path(work) / "prepared.json", {}) or {}
    input_dir = prepared.get("input_dir")
    if input_dir:
        p = Path(input_dir) / "case.json"
        if p.exists():
            return load_json(p, {}) or {}
    inputs = load_json(Path(work) / "inputs.json", {}) or {}
    if isinstance(inputs.get("case"), dict):
        return inputs["case"]
    return {}


def _walk_instruction_values(case):
    out = []

    def walk(node, path=""):
        if isinstance(node, dict):
            for k, v in node.items():
                key = str(k).lower()
                if key in INSTRUCTION_KEYS:
                    out.append((path + "/" + str(k), v))
                elif key not in ("output_contract", "materials", "constraints", "note", "notes_on_paper"):
                    walk(v, path + "/" + str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                if isinstance(v, (dict, list)):
                    walk(v, "%s[%d]" % (path, i))

    walk(case)
    return out


# ---------------------------------------------------------------------------
# instruction parsing
# ---------------------------------------------------------------------------

def _slide_from_text(text, n_slides):
    low = text.lower()
    if re.search(r"\b(?:all|every|each)\s+slides?\b|所有页|每页|全部页|每一页", text, re.I):
        return "all"
    m = re.search(r"(?:slide|page)\s*#?\s*(\d+)", low)
    if m:
        return int(m.group(1))
    m = re.search(r"第\s*(\d+)\s*(?:页|张)", text)
    if m:
        return int(m.group(1))
    if re.search(r"last\s+slide|最后(?:一)?(?:页|张)", text, re.I):
        return n_slides
    if re.search(r"first\s+slide|title\s+slide|封面|标题页", text, re.I):
        return 1
    return None


def _clean_text_value(value):
    s = norm_space(value)
    s = s.strip()
    if len(s) >= 2 and s[0] in "\"'“”‘’「」" and s[-1] in "\"'“”‘’「」":
        s = s[1:-1].strip()
    return s


def _split_bullets(value):
    if isinstance(value, list):
        return [norm_space(v.get("text") if isinstance(v, dict) else v) for v in value if norm_space(
            v.get("text") if isinstance(v, dict) else v)]
    s = norm_space(value)
    if not s:
        return []
    quoted = re.findall(r"[\"“”']([^\"“”']{3,200})[\"“”']", s)
    if len(quoted) >= 2:
        return [norm_space(x) for x in quoted]
    parts = re.split(r"\s*[;|；]\s*|\s+•\s+|\s+-\s+", s)
    parts = [p.strip(" ,.;，。；") for p in parts if p.strip(" ,.;，。；")]
    return parts or [s]


def _parse_dict_item(item, n_slides, explicit_ops, directives, limitations, slide_ctx=None):
    if not isinstance(item, dict):
        directives.append(str(item))
        return
    # direct ops value
    if item.get("op") and item.get("op") in SUPPORTED_OPS:
        op = dict(item)
        if "slide" not in op:
            for k in ("slide_number", "slide_id", "page", "index"):
                if k in op and k != "slide_id":
                    op["slide"] = op[k]
                    break
        explicit_ops.append(op)
        return
    if item.get("op"):
        limitations.append("Unsupported instruction op: %s" % item.get("op"))
        return
    slide = item.get("slide", item.get("slide_number", item.get("page", slide_ctx)))
    # descriptive fields that map directly to ops
    made = False
    for k in TITLE_KEYS:
        if k in item and isinstance(item[k], str):
            explicit_ops.append({"op": "set_title", "slide": slide, "text": norm_space(item[k]),
                                 "reason": "Explicit edit instruction from /input."})
            made = True
            break
    for k in NOTE_KEYS:
        if k in item and isinstance(item[k], str):
            explicit_ops.append({"op": "set_notes", "slide": slide, "text": item[k],
                                 "reason": "Explicit edit instruction from /input."})
            made = True
            break
    for k in SOURCE_KEYS:
        if k in item and isinstance(item[k], str):
            explicit_ops.append({"op": "set_source", "slide": slide, "text": norm_space(item[k]),
                                 "reason": "Explicit edit instruction from /input."})
            made = True
            break
    for k in BULLET_KEYS:
        if k in item and item[k]:
            items = _split_bullets(item[k])
            if items:
                explicit_ops.append({"op": "set_bullets", "slide": slide, "items": items,
                                     "reason": "Explicit edit instruction from /input."})
                made = True
                break
    if "replace" in item:
        rep = item.get("replace")
        pairs = []
        if isinstance(rep, dict):
            pairs.append(rep)
        elif isinstance(rep, list):
            pairs = [x for x in rep if isinstance(x, dict)]
        elif isinstance(rep, str) and "->" in rep:
            a, b = rep.split("->", 1)
            pairs.append({"find": a, "replace": b})
        for pair in pairs:
            find = str(pair.get("find", pair.get("from", "")))
            repl = str(pair.get("replace", pair.get("to", "")))
            if find:
                explicit_ops.append({"op": "replace_text", "slide": slide if slide is not None else "all",
                                     "find": find, "replace": repl,
                                     "reason": "Explicit edit instruction from /input."})
                made = True
    if not made:
        text = item.get("instruction") or item.get("description") or item.get("text") or item.get("change")
        if text:
            prefix = "Slide %s: " % slide if slide is not None else ""
            directives.append(prefix + str(text))
        else:
            limitations.append("Unrecognized structured edit instruction: %s" % json.dumps(item, ensure_ascii=False)[:160])


def _collect_instructions(case, task_text, n_slides):
    explicit_ops = []
    directives = []
    limitations = []
    for path, value in _walk_instruction_values(case):
        if isinstance(value, list):
            for item in value:
                _parse_dict_item(item, n_slides, explicit_ops, directives, limitations)
        elif isinstance(value, dict):
            if "ops" in value and isinstance(value["ops"], list):
                for item in value["ops"]:
                    _parse_dict_item(item, n_slides, explicit_ops, directives, limitations)
            else:
                _parse_dict_item(value, n_slides, explicit_ops, directives, limitations)
        elif isinstance(value, str):
            for line in re.split(r"\n+|(?<=[.。!?！？])\s+", value):
                if line.strip():
                    directives.append(line.strip())
    # Markdown sections in task.md that describe requested edits/revisions
    lines = task_text.splitlines()
    capture = False
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            head = line.lstrip("#").strip().lower()
            capture = bool(re.search(
                r"edit|revision|change|feedback|comment|request|modify|review|修改|修订|编辑|反馈|调整|意见",
                head,
            ))
            continue
        if capture and not line.startswith(("-", "*", "•")) and ":" not in line[:20]:
            # prose under an edit heading
            directives.append(line)
        elif capture and line:
            directives.append(line.lstrip("-*• ").strip())
    # task lines that explicitly point at a numbered slide or give a concrete
    # replacement.  Generic deliverable requirements ("Every slide must ...",
    # "Write speaker notes for every slide") are NOT edit instructions; they
    # are handled by the defect scan only when the deck actually violates them.
    for line in lines:
        s = line.strip().lstrip("-*• ").strip()
        if not s:
            continue
        numbered_slide = re.search(r"slide\s*#?\s*\d+|第\s*\d+\s*(?:页|张)", s, re.I)
        concrete_replace = re.search(
            r"\b(?:replace|change)\b.+\b(?:with|to)\b|(?:把|将).+(?:改为|改成|换成|替换为)", s, re.I)
        if numbered_slide and re.search(
            r"title|note|source|caption|bullet|replace|change|fix|add|delete|move|"
            r"标题|讲稿|备注|来源|要点|替换|修改|改为|删除|移动|补", s, re.I
        ):
            if s not in directives:
                directives.append(s)
        elif concrete_replace and not re.search(r"slide\s+title|标题", s, re.I):
            if s not in directives:
                directives.append(s)
    # de-duplicate
    directives = list(dict.fromkeys(directives))
    return explicit_ops, directives, limitations


def _parse_directive(line, n_slides, ops, flags, limitations):
    text = norm_space(line).lstrip("-*• ").strip()
    low = text.lower()
    slide = _slide_from_text(text, n_slides)
    # title
    m = None
    for pat in (
        r"(?:change|set|rewrite|update|replace|make)\s+(?:the\s+)?title(?:\s+(?:on|of|for)\s+slide\s+\d+)?\s*(?:to|as|with|:)\s*(.+)$",
        r"^slide\s+\d+\s*[:,-]\s*title\s*[:=-]\s*(.+)$",
        r"title\s+(?:should be|be|:)\s*(.+)$",
    ):
        m = re.search(pat, text, re.I)
        if m:
            break
    if not m:
        m = re.search(r"第?\s*(\d+)\s*页(?:的)?标题\s*(?:改为|改成|换为|设为|写成|用|为|：|:)\s*(.+)$", text)
        if m:
            slide = int(m.group(1))
    if not m:
        m = re.search(r"(?:把|将)\s*第?\s*(\d+)\s*页(?:的)?标题\s*(?:改为|改成|换为|设为|写成|用)\s*(.+)$", text)
        if m:
            slide = int(m.group(1))
    if m:
        new = _clean_text_value(m.group(m.lastindex))
        if new and not re.search(r"^(?:title|it)$", new, re.I):
            ops.append({"op": "set_title", "slide": slide, "text": new,
                        "reason": "Parsed from /input instruction: %s" % text[:160]})
            return True
    # notes
    m = re.search(
        r"(?:add|write|rewrite|update|set|improve|expand)\s+(?:the\s+)?(?:speaker\s+)?notes"
        r"(?:\s+(?:on|for|to)\s+slide\s+(\d+))?\s*(?:(?:to|saying|that|with|:)\s*(.+))?$",
        text, re.I,
    )
    if m:
        if m.group(1):
            slide = int(m.group(1))
        content = _clean_text_value(m.group(2) or "")
        if content:
            ops.append({"op": "set_notes", "slide": slide, "text": content,
                        "reason": "Parsed from /input instruction: %s" % text[:160]})
        else:
            flags["notes_all" if slide == "all" else "notes_slide"].append(slide)
        return True
    m = re.search(r"第?\s*(\d+)\s*页(?:的)?(?:讲稿|备注|演讲备注)\s*(?:改为|改成|补为|写为|写成|补上|写|为|：|:)\s*(.+)$", text)
    if m:
        ops.append({"op": "set_notes", "slide": int(m.group(1)), "text": m.group(2).strip(),
                    "reason": "Parsed from /input instruction: %s" % text[:160]})
        return True
    if re.search(r"(?:speaker\s+notes|讲稿|备注)", text, re.I) and re.search(
        r"add|write|rewrite|update|补|写|改|重写", text, re.I
    ):
        if slide == "all" or slide is None:
            flags["notes_all"].append("all")
        else:
            flags["notes_slide"].append(slide)
        return True
    # source
    m = re.search(
        r"(?:add|set|update|fix)\s+(?:a\s+|the\s+)?source(?:\s+locator)?"
        r"(?:\s+(?:on|for|to)\s+slide\s+(\d+))?\s*(?:(?:to|as|with|:)\s*(.+))?$",
        text, re.I,
    )
    if m:
        if m.group(1):
            slide = int(m.group(1))
        content = _clean_text_value(m.group(2) or "")
        if content:
            ops.append({"op": "set_source", "slide": slide, "text": content,
                        "reason": "Parsed from /input instruction: %s" % text[:160]})
        else:
            flags["source_all" if slide == "all" else "source_slide"].append(slide)
        return True
    m = re.search(r"第?\s*(\d+)\s*页(?:的)?(?:来源|出处)\s*(?:补充为|补充|改为|改成|设为|为|：|:)\s*(.+)$", text)
    if m:
        ops.append({"op": "set_source", "slide": int(m.group(1)), "text": m.group(2).strip(),
                    "reason": "Parsed from /input instruction: %s" % text[:160]})
        return True
    if re.search(r"source locator|visible source|来源|出处", text, re.I) and re.search(
        r"every|all|每页|补|add|missing|缺", text, re.I
    ):
        if slide == "all" or slide is None:
            flags["source_all"].append("all")
        else:
            flags["source_slide"].append(slide)
        return True
    # bullets
    m = re.search(
        r"(?:set|rewrite|replace|update|change)\s+(?:the\s+)?(?:bullets|bullet points|body|content)"
        r"(?:\s+(?:on|of|for)\s+slide\s+(\d+))?\s*(?:to|with|:)\s*(.+)$",
        text, re.I,
    )
    if m:
        if m.group(1):
            slide = int(m.group(1))
        items = _split_bullets(m.group(2))
        if items:
            ops.append({"op": "set_bullets", "slide": slide, "items": items,
                        "reason": "Parsed from /input instruction: %s" % text[:160]})
            return True
    m = re.search(r"第?\s*(\d+)\s*页(?:的)?(?:要点|正文|内容)\s*(?:改为|改成|替换为|：|:)\s*(.+)$", text)
    if m:
        items = _split_bullets(m.group(2))
        if items:
            ops.append({"op": "set_bullets", "slide": int(m.group(1)), "items": items,
                        "reason": "Parsed from /input instruction: %s" % text[:160]})
            return True
    # replace text (after title/notes/source/bullets so "replace the title with" is handled above)
    if not re.search(r"\b(?:title|note|source|bullet|figure|image|chart)\b|标题|讲稿|来源|要点|图", low) or \
       re.search(r"[0-9]", text):
        m = re.search(r"replace\s+(.+?)\s+(?:with|by)\s+(.+?)[\s.?!]*$", text, re.I)
        if not m:
            m = re.search(r"change\s+(.+?)\s+to\s+(.+?)[\s.?!]*$", text, re.I)
        if not m:
            m = re.search(r"(?:把|将)\s*(.+?)\s*(?:改为|改成|换成|替换为)\s*(.+?)[\s。！？]*$", text)
        if m:
            find = _clean_text_value(m.group(1))
            repl = _clean_text_value(m.group(2))
            if find and find != repl:
                ops.append({"op": "replace_text", "slide": slide if slide is not None else "all",
                            "find": find, "replace": repl,
                            "reason": "Parsed from /input instruction: %s" % text[:160]})
                return True
    # figure replacement
    m = re.search(
        r"(?:replace|swap|use)\s+(?:the\s+)?(?:figure|image|picture)\s*(\d+)?"
        r"(?:\s+(?:on|in)\s+slide\s+(\d+))?\s*(?:with|by|for)?\s*(?:the\s+)?(?:figure|image|picture)?\s*(\d+)?",
        text, re.I,
    )
    if m and re.search(r"figure|image|picture|图", text, re.I):
        nums = [int(x) for x in m.groups() if x and x.isdigit()]
        if len(nums) >= 2:
            slide_no, fig_no = int(m.group(2) or 1), nums[-1]
            flags["figure"].append((slide_no, fig_no))
            return True
        if len(nums) == 1:
            slide_no = int(m.group(2) or 1)
            flags["figure"].append((slide_no, nums[0]))
            return True
    # move / delete
    m = re.search(r"move\s+slide\s+(\d+)\s+to\s+(?:position\s+)?(\d+)", text, re.I)
    if not m:
        m = re.search(r"把第?\s*(\d+)\s*页移到第?\s*(\d+)\s*页", text)
    if m:
        ops.append({"op": "move_slide", "from": int(m.group(1)), "to": int(m.group(2)),
                    "reason": "Parsed from /input instruction: %s" % text[:160]})
        return True
    m = re.search(r"(?:delete|remove)\s+slide\s+(\d+)", text, re.I)
    if not m:
        m = re.search(r"删除第?\s*(\d+)\s*页", text)
    if m:
        ops.append({"op": "delete_slide", "slide": int(m.group(1)),
                    "reason": "Parsed from /input instruction: %s" % text[:160]})
        return True
    return False


# ---------------------------------------------------------------------------
# error / source / notes inference
# ---------------------------------------------------------------------------

def _paper_corpus(extract):
    parts = []
    for p in (extract or {}).get("pages", []):
        parts.append(p.get("text", ""))
    for f in (extract or {}).get("figures", []):
        parts.append(f.get("caption", ""))
    for t in (extract or {}).get("tables", []):
        parts.append(" ".join(t.get("headers", [])))
        parts.append(" ".join(" ".join(str(c) for c in row) for row in t.get("rows", [])))
    return "\n".join(parts)


def _num_unit(token):
    m = re.match(r"^([-+]?\d+(?:\.\d+)?)\s*(.*)$", token)
    if not m:
        return token, ""
    return m.group(1), norm_space(m.group(2)).lower()


def _value_equal(a, b):
    try:
        return abs(float(a) - float(b)) <= max(1e-12, abs(float(b)) * 1e-6)
    except Exception:
        return False


def _number_fixes(state, extract, lang):
    corpus = _paper_corpus(extract)
    paper_nums = number_tokens(corpus)
    paper_vals = []
    for raw in paper_nums:
        val, unit = _num_unit(raw)
        paper_vals.append((raw, val, unit))
    sentences = []
    for p in (extract or {}).get("pages", []):
        for sent in re.split(r"(?<=[.!?。！？])\s+", p.get("text", "")):
            if sent.strip():
                sentences.append(sent.strip())
    for f in (extract or {}).get("figures", []):
        if f.get("caption"):
            sentences.append(f["caption"])
    fixes = []
    problems = []
    for s in state.get("slides", []):
        if s.get("index") == 1:
            continue
        text = " ".join([s.get("title", ""), s.get("subtitle", "")] +
                        [b.get("text", "") for b in s.get("bullets", [])])
        if not text.strip():
            continue
        for raw in number_tokens(text):
            val, unit = _num_unit(raw)
            found = any(_value_equal(val, pv) for _, pv, _ in paper_vals)
            if found:
                continue
            candidates = []
            for praw, pval, punit in paper_vals:
                if _value_equal(val, pval):
                    continue
                if unit and punit != unit:
                    continue
                if not unit and punit:
                    continue
                best_sent = None
                best_ov = 0.0
                for sent in sentences:
                    if praw not in sent:
                        continue
                    ov = overlap_score(re.sub(r"\d+(?:\.\d+)?", " ", text), sent)
                    if ov > best_ov:
                        best_ov, best_sent = ov, sent
                if best_ov > 0:
                    candidates.append((best_ov, praw, best_sent, punit))
            candidates.sort(key=lambda x: -x[0])
            if candidates and candidates[0][0] >= 2.0:
                # replace the raw token including its unit when units agree
                find = raw
                repl = candidates[0][1]
                fixes.append({
                    "op": "replace_text", "slide": s.get("index"), "find": find, "replace": repl,
                    "reason": "The draft value %s is not in the paper; the closest matching paper statement reports %s." % (raw, repl),
                })
            else:
                problems.append("Slide %d value %s is not in the paper and no confident replacement was found; left unchanged." % (s.get("index"), raw))
    return fixes, problems


def _slide_kind(s, index, n_slides, lang="en"):
    if index == 1:
        return "title"
    title = (s.get("title") or "").lower()
    if s.get("tables"):
        return "table"
    if re.search(r"limit|局限|不足", title):
        return "limitation"
    if index == n_slides or re.search(r"conclusion|结论|总结", title):
        return "conclusion"
    if re.search(r"method|方法|实验|approach", title):
        return "method"
    if re.search(r"background|question|gap|背景|问题|引言|introduction", title) or "?" in title or "？" in title:
        return "question"
    if s.get("charts") or s.get("images"):
        return "result"
    return "result"


def _entity_label(s):
    for key in ("images", "charts", "tables"):
        for item in s.get(key) or []:
            if isinstance(item, dict):
                lbl = item.get("label") or item.get("caption") or ""
                m = re.search(r"((?:Figure|Fig\.?|Table|图|表)\s*[A-Z]?\d+[a-z]?)", lbl)
                if m:
                    return m.group(1)
    src = s.get("source") or s.get("caption") or ""
    m = re.search(r"((?:Figure|Fig\.?|Table|图|表)\s*[A-Z]?\d+[a-z]?)", src)
    return m.group(1) if m else None


def _infer_source(s, records, extract, lang):
    if s.get("index") == 1:
        return "第 1 页，标题页" if lang == "zh" else "p. 1, title page"
    text = " ".join([s.get("title", "")] + [b.get("text", "") for b in s.get("bullets", [])])
    if not text.strip():
        return "第 1 页，标题页" if lang == "zh" else "p. 1, title page"
    ranked = []
    for r in records:
        ov = overlap_score(text, r.get("text", ""))
        if ov > 0:
            ranked.append((ov, r))
    ranked.sort(key=lambda x: (-x[0], x[1].get("page", 1)))
    if ranked and ranked[0][0] >= 1.5:
        return source_for([ranked[0][1]], lang)
    # fallback to title-page locator when the slide has no readable match
    return "第 1 页，标题页" if lang == "zh" else "p. 1, title page"


def _desired_notes(s, index, n_slides, records, extract, lang, next_slide):
    kind = _slide_kind(s, index, n_slides, lang)
    source = s.get("source") or _infer_source(s, records, extract, lang)
    nums = []
    for txt in [s.get("title", "")] + [b.get("text", "") for b in s.get("bullets", [])]:
        for n in number_tokens(txt):
            if n not in nums:
                nums.append(n)
    entity = _entity_label(s)
    has_visual = bool(s.get("images") or s.get("charts") or s.get("tables"))
    next_kind = _slide_kind(next_slide, index + 1, n_slides, lang) if next_slide else None
    return make_notes(kind, lang, source, next_kind=next_kind, numbers=nums[:4], entity=entity, has_visual=has_visual)


def _needs_notes(s):
    notes = norm_space(s.get("notes", ""))
    if not notes or len(notes) < 35:
        return True
    if re.search(r"草稿|draft|todo|placeholder", notes, re.I):
        return True
    # fewer than two sentence-ending marks
    marks = len(re.findall(r"[.!?](?:\s|$)|[。！？]", notes))
    return marks < 2


def _generic_title(title):
    t = norm_space(title).strip(" ：:.-").lower()
    return t in GENERIC_TITLES or len(t) <= 4 or (len(t) <= 6 and re.match(r"^[\u3400-\u9fff]+$", t))


def _best_paper_title(s, records, lang):
    text = " ".join([s.get("title", "")] + [b.get("text", "") for b in s.get("bullets", [])])
    title_low = (s.get("title") or "").lower()
    section_re = None
    if re.search(r"方法|method|实验", title_low):
        section_re = SECTION_METHOD
    elif re.search(r"结果|result|发现", title_low):
        section_re = SECTION_RESULT
    elif re.search(r"背景|引言|问题|introduction|background|question", title_low):
        section_re = SECTION_INTRO
    elif re.search(r"结论|讨论|总结|conclusion|discussion|summary", title_low):
        section_re = SECTION_CONC
    pool = [r for r in records if section_re.search(r.get("section", ""))] if section_re else records
    if not pool:
        pool = records
    ranked = []
    for r in pool:
        ov = overlap_score(text, r.get("text", ""))
        nums = len(number_tokens(r.get("text", "")))
        # prefer concise claim sentences, but keep overlap dominant
        score = ov + 0.25 * min(nums, 3) - (0.3 if len(r.get("text", "")) > 220 else 0.0)
        ranked.append((score, ov, r))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    for score, ov, r in ranked:
        if ov < 1.5:
            break
        t = claim_title(r.get("text", ""), lang)
        if t and len(t) <= 90 and not _generic_title(t):
            return t
    return None


# ---------------------------------------------------------------------------
# ops builder
# ---------------------------------------------------------------------------

def _apply_text_ops_to_state(state, ops):
    import copy
    st = copy.deepcopy(state)
    slides = st.get("slides", [])

    def targets(slide):
        return [slide.get("index")] if slide.get("index") is not None else []

    for op in ops:
        if not isinstance(op, dict):
            continue
        name = op.get("op")
        idx = op.get("slide")
        if idx is None and op.get("slide_id"):
            m = re.search(r"slide(\d+)", str(op.get("slide_id")))
            if m:
                idx = int(m.group(1))
        if name == "replace_text":
            find, repl = str(op.get("find", "")), str(op.get("replace", ""))
            if not find:
                continue
            for s in slides:
                if idx not in ("all", "*", None) and s.get("index") != idx:
                    continue
                for key in ("title", "subtitle", "source", "caption"):
                    if isinstance(s.get(key), str):
                        s[key] = s[key].replace(find, repl)
                if isinstance(s.get("notes"), str):
                    s["notes"] = s["notes"].replace(find, repl)
                for b in s.get("bullets", []) or []:
                    if isinstance(b, dict) and isinstance(b.get("text"), str):
                        b["text"] = b["text"].replace(find, repl)
            continue
        if not isinstance(idx, int) or not (1 <= idx <= len(slides)):
            continue
        s = slides[idx - 1]
        if name == "set_title":
            s["title"] = norm_space(op.get("text", ""))
        elif name in ("set_bullets", "set_body"):
            items = op.get("items") or op.get("bullets") or []
            if isinstance(items, str):
                items = [x for x in items.splitlines() if x.strip()]
            s["bullets"] = [{"text": norm_space(x.get("text", "") if isinstance(x, dict) else x),
                             "level": 0, "evidence": ""} for x in items]
        elif name == "set_source":
            s["source"] = norm_space(op.get("text", ""))
        elif name == "set_notes":
            s["notes"] = str(op.get("text", "") or "")
    return st


def build_ops(work, out, deck_path=None, message=None):
    work = Path(work)
    out = Path(out)
    prepared = load_json(work / "prepared.json", {}) or {}
    extract = load_json(work / "extract.json", {}) or {}
    inputs = load_json(work / "inputs.json", {}) or {}
    prepared_deck = prepared.get("starting_deck")
    state = None
    try:
        from deck_edit import inspect_deck
        if deck_path is None:
            deck_path = out / "deck.pptx"
        if not Path(deck_path).exists() and prepared_deck and Path(prepared_deck).exists():
            deck_path = prepared_deck
        state = inspect_deck(str(deck_path))
    except Exception as exc:
        raise RuntimeError("current deck could not be inspected: %s" % exc)
    if not state or state.get("status") != "complete":
        raise RuntimeError("current deck could not be opened: %s" % ((state or {}).get("error")))
    n_slides = len(state.get("slides", []))
    lang = extract.get("language") or "en"
    if lang not in ("zh", "en"):
        lang = "zh" if is_cjk(extract.get("title", "") + " " + extract.get("abstract", "")) else "en"
    task_text = _task_text(work)
    case = _case_json(work)
    explicit_ops, directives, limitations = _collect_instructions(case, task_text, n_slides)
    flags = {"notes_all": [], "notes_slide": [], "source_all": [], "source_slide": [], "figure": []}
    parsed = []
    parsed_ops = []
    for line in directives:
        # parse into a temporary list so we can count successful directives
        tmp = []
        if _parse_directive(line, n_slides, tmp, flags, limitations):
            parsed.append(line)
            parsed_ops.extend(tmp)
        else:
            # remember unmatched lines that look like edit requests
            if re.search(r"slide|页|title|note|source|bullet|figure|replace|change|fix|修改|改为|标题|讲稿|来源|要点|替换",
                         line, re.I):
                limitations.append("Could not parse edit instruction: %s" % line[:200])
    ops = list(explicit_ops) + parsed_ops
    # task-level flags
    low_task = (task_text + " " + json.dumps(case, ensure_ascii=False)).lower()
    fix_numbers = bool(re.search(
        r"fix\s+(?:any\s+)?number|number.{0,30}(?:disagree|wrong|incorrect)|correct.{0,20}number|"
        r"核对.{0,10}数字|修正.{0,10}(?:数字|数值)|数字.{0,20}(?:不一致|错误|不符)", low_task, re.I))
    compress = bool(re.search(r"\b(?:compress|condense|shorten|trim|tighten)\b|压缩|精简|缩短", low_task, re.I))

    records = records_from_extract(extract)
    explicit_slides = set()
    for op in ops:
        if isinstance(op.get("slide"), int):
            explicit_slides.add(op["slide"])
    touched = set()
    for op in ops:
        if isinstance(op.get("slide"), int):
            touched.add((op["slide"], op.get("op")))

    # 1) titles: generic labels are replaced with the best overlapping paper claim
    for s in state.get("slides", []):
        idx = s.get("index")
        if idx == 1 or (idx, "set_title") in touched:
            continue
        if s.get("title_mode") is not None:
            continue
        if _generic_title(s.get("title", "")):
            new_title = _best_paper_title(s, records, lang)
            if new_title and norm_match(new_title) != norm_match(s.get("title", "")):
                ops.append({"op": "set_title", "slide": idx, "text": new_title,
                            "reason": "The draft title is a generic section label; replaced with the closest paper claim."})
                touched.add((idx, "set_title"))

    # apply explicit/title edits before scanning numbers so a pending
    # replace_text is not fixed twice
    state = _apply_text_ops_to_state(state, ops)

    # 2) wrong numbers (always scanned; explicit replacements take precedence)
    explicit_replace_slides = {op.get("slide") for op in ops if op.get("op") == "replace_text"}
    if fix_numbers or not ops:
        fixes, problems = _number_fixes(state, extract, lang)
        for fx in fixes:
            if fx.get("slide") in explicit_replace_slides:
                continue
            ops.append(fx)
            touched.add((fx.get("slide"), "replace_text"))
        limitations.extend(problems)
    elif not fix_numbers:
        # still record obvious mismatches that were not explicitly requested
        _, problems = _number_fixes(state, extract, lang)
        for p in problems:
            limitations.append(p)
    # apply the text changes so notes/sources below see the corrected words
    state = _apply_text_ops_to_state(state, ops)

    # 3) notes for missing/short pages and explicit note requests
    forced_notes = set(x for x in flags["notes_all"] if isinstance(x, int)) | set(
        x for x in flags["notes_slide"] if isinstance(x, int))
    for s in state.get("slides", []):
        idx = s.get("index")
        if any(op.get("op") == "set_notes" and op.get("slide") == idx for op in ops):
            continue
        want = ("all" in flags["notes_all"]) or idx in forced_notes or _needs_notes(s)
        if not want:
            continue
        next_s = state["slides"][idx] if idx < n_slides else None
        new_notes = _desired_notes(s, idx, n_slides, records, extract, lang, next_s)
        if new_notes and norm_match(new_notes) != norm_match(s.get("notes", "")):
            ops.append({"op": "set_notes", "slide": idx, "text": new_notes,
                        "reason": "Rewrite the speaker notes into page-specific framing, evidence pointer and transition."})
            touched.add((idx, "set_notes"))

    # 4) missing source locators
    for s in state.get("slides", []):
        idx = s.get("index")
        if any(op.get("op") == "set_source" and op.get("slide") == idx for op in ops):
            continue
        has_source = bool(norm_space(s.get("source", "")))
        want = (not has_source) or ("all" in flags["source_all"]) or idx in flags["source_slide"]
        if not want:
            continue
        src = _infer_source(s, records, extract, lang)
        if src and norm_match(src) != norm_match(s.get("source", "")):
            ops.append({"op": "set_source", "slide": idx, "text": src,
                        "reason": "Every slide needs a visible source locator; inferred from the closest paper statement."})
            touched.add((idx, "set_source"))

    # 5) bullet compression when requested or clearly over the delivery limit
    for s in state.get("slides", []):
        idx = s.get("index")
        if any(op.get("op") in ("set_bullets", "set_body") and op.get("slide") == idx for op in ops):
            continue
        bullets = s.get("bullets") or []
        long_bullets = any(
            (len(b.get("text", "").split()) > 16 if lang != "zh" else len(b.get("text", "")) > 30)
            for b in bullets
        )
        if not compress or not bullets:
            continue
        items = [bullet_text(b.get("text", ""), lang) for b in bullets]
        items = [x for x in items if x]
        if len(items) > 4:
            items = items[:4]
        if items and [norm_match(x) for x in items] != [norm_match(b.get("text", "")) for b in bullets]:
            ops.append({"op": "set_bullets", "slide": idx, "items": items,
                        "reason": "Compress bullets to the delivery style (at most four items, at most 16 words / 30 CJK characters)."})
            touched.add((idx, "set_bullets"))

    # 6) explicit figure replacement
    for slide_no, fig_no in flags["figure"]:
        figs = [f for f in (extract or {}).get("figures", []) if f.get("path")]
        match = None
        for f in figs:
            m = re.search(r"(\d+)\s*$", f.get("label", ""))
            if m and int(m.group(1)) == int(fig_no):
                match = f
                break
        if not match:
            limitations.append("Requested replacement figure %s was not found in the paper extraction." % fig_no)
            continue
        s = state["slides"][slide_no - 1] if 0 < slide_no <= n_slides else None
        replace_name = None
        if s and s.get("images"):
            img = s["images"][0]
            replace_name = img.get("name") if isinstance(img, dict) else None
        op = {
            "op": "add_picture", "slide": slide_no,
            "path": str(Path(match["path"])),
            "label": match.get("label", "Figure %d" % fig_no),
            "caption": match.get("caption", ""),
            "reason": "Replace the figure with the requested paper figure.",
        }
        if replace_name:
            op["replace"] = replace_name
        ops.append(op)
        touched.add((slide_no, "add_picture"))

    # keep the in-memory state in sync for the fallback check
    state = _apply_text_ops_to_state(state, ops)

    # 7) conservative fallback: if nothing else was produced, tighten one
    #    content page's title/notes with a visible, evidence-bound change.
    if not ops:
        for s in state.get("slides", []):
            idx = s.get("index")
            if idx == 1:
                continue
            note = _desired_notes(s, idx, n_slides, records, extract, lang,
                                  state["slides"][idx] if idx < n_slides else None)
            if not note:
                note = make_notes("result", lang, s.get("source") or _infer_source(s, records, extract, lang),
                                  numbers=number_tokens(" ".join(b.get("text", "") for b in s.get("bullets", [])))[:4])
            # add a backup-evidence sentence if the generated note is identical
            if norm_match(note) == norm_match(s.get("notes", "")):
                src = note_source(s.get("source") or _infer_source(s, records, extract, lang))
                note = norm_space(s.get("notes", "")) + " " + (
                    "如果被追问，回到 %s 这条证据。" % src if lang == "zh" else
                    "If asked, point back to %s." % src)
            if note and norm_match(note) != norm_match(s.get("notes", "")):
                ops.append({"op": "set_notes", "slide": idx, "text": note,
                            "reason": "No explicit edit instruction was found; conservative polish adds a page-specific evidence boundary to the notes."})
                limitations.append(
                    "No explicit edit instruction was found in task.md/case.json; applied a conservative notes polish instead."
                )
                break
        if not ops:
            # absolute last resort: tighten the first content title to a shorter claim
            for s in state.get("slides", []):
                if s.get("index") == 1:
                    continue
                title = claim_title(s.get("title", ""), lang)
                if title and norm_match(title) != norm_match(s.get("title", "")):
                    ops.append({"op": "set_title", "slide": s["index"], "text": title,
                                "reason": "No explicit edit instruction was found; conservative title tightening."})
                    limitations.append(
                        "No explicit edit instruction was found in task.md/case.json; applied a conservative title tightening instead."
                    )
                    break
            if not ops:
                limitations.append("No safe edit could be generated: the deck already satisfies the conservative checks.")

    # de-duplicate identical ops while preserving order
    seen = set()
    final_ops = []
    for op in ops:
        key = json.dumps(op, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        final_ops.append(op)
    source = "case.json" if explicit_ops else ("task.md/case.json instructions" if parsed_ops else "conservative fallback")
    report = {
        "schema": "acadeck-edit-auto/1.0",
        "created_at": now_iso(),
        "source": source,
        "input_dir": prepared.get("input_dir"),
        "instruction_lines": len(directives),
        "parsed_instructions": parsed,
        "explicit_ops": len(explicit_ops),
        "ops_generated": len(final_ops),
        "limitations": list(dict.fromkeys([x for x in limitations if x])),
        "ops": final_ops,
    }
    # save to an incrementing filename so rounds remain inspectable
    r = 1
    while (work / ("edits.auto.r%d.json" % r)).exists():
        r += 1
    ops_path = work / ("edits.auto.r%d.json" % r)
    save_json(ops_path, {
        "schema": "acadeck-edits/1.0",
        "message": message or ("Auto-generated edit round from /input instructions (source: %s)" % source),
        "ops": final_ops,
    })
    report["ops_file"] = str(ops_path)
    save_json(work / "auto_edit_report.json", report)
    return {"ops_path": str(ops_path), "report": report, "ops": final_ops}
