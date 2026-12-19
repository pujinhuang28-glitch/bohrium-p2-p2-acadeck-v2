#!/usr/bin/env python3
"""Delivery-quality plan drafting for acadeck.

The planner turns the extracted paper into a page plan that is ready to build
without a hand-editing pass:

* claim-style titles (<= 90 characters) with boilerplate stripped;
* at most four short bullets (<= 16 English words / 30 CJK characters) that
  keep the paper's numbers and units;
* one visual per page, chosen by lexical overlap between the claim and the
  figure/table caption, with high-confidence figures preferred;
* table pages carry the native table, method pages may carry a labelled
  schematic;
* speaker notes with 2-4 sentences (framing, numbers, evidence, transition);
* a visible source locator on every slide.

Everything is derived from ``extract.json`` and the template inventory; no
network or external API is used.  Every string still comes from the paper
(captions, sections, table cells), so the audit can trace it back.
"""
from __future__ import annotations

import re
from pathlib import Path

from skill_common import (
    clip_text,
    is_cjk,
    load_json,
    norm_match,
    norm_space,
    relpath,
    split_sentences,
)

CJK_RE = re.compile(r"[\u3400-\u9fff]")
NUM_RE = re.compile(
    r"[-+]?\d+(?:\.\d+)?(?:\s*(?:%|‰|µM|μM|nM|pM|mM|M|fold|×|x\b|h\b|hr|hours?|min|minutes?|"
    r"s\b|sec|days?|weeks?|months?|years?|mg|µg|μg|kg|g\b|mL|µL|μL|mm|cm|µm|μm|nm|"
    r"°C|K\b|Da|kDa|ppm|ppb|倍|小时|分钟|天|周|月|年|毫克|微克|毫升|纳克|纳升))?"
)
RESULT_RE = re.compile(
    r"increas|decreas|higher|lower|reduc|improv|reach|elevat|replicat|observ|detect|"
    r"associat|correlat|support|demonstrat|show|found|find|effect|response|rise|fall|"
    r"trend|significant|respond|reproduc|monotonic|dose-dependent|倍|升高|降低|上升|下降|增加|减少|提高|达到|复制|一致|支持|显示|表明|发现|效应|响应|趋势",
    re.I,
)
METHOD_RE = re.compile(
    r"\bwe (use|used|measure|measured|compare|compared|report|reported|perform|performed|"
    r"analy[sz]e|analy[sz]ed|develop|developed|design|designed|collect|collected|recruit|recruited)\b|"
    r"here we (investigate|asked|ask|tested|test|measured|measure|compared|compare)|"
    r"\b(this study|the present study|in this work)\b|"
    r"我们(使用|采用|测量|比较|报告|开展|分析|设计)|本文(研究|比较|测量|检验|分析|使用)",
    re.I,
)
META_RE = re.compile(
    r"\b(summarized|shown|listed|presented|reported)\s+in\s+(?:Table|Figure|Fig\.?)\b|"
    r"^(?:figure|fig\.?|table|图|表)\s*\d+|"
    r"see (?:Table|Figure|Fig\.?)|"
    r"(?:详见|见|如)(?:图|表)\s*\d+",
    re.I,
)
QUESTION_RE = re.compile(
    r"\?|whether|是否|为什么|如何|aim|objective|question|gap|unclear|unresolved|unknown|"
    r"remains? (?:unclear|unknown|unresolved|open)|缺少|尚缺|缺口|不清楚|有待",
    re.I,
)
LIMIT_RE = re.compile(
    r"limitation|limited|caveat|future work|remains? (?:unclear|unknown|open)|"
    r"did not test|cannot|can't|small sample|only tested|not establish|further testing|"
    r"局限|不足|仅|尚未|未测试|不能直接|有待|进一步测试|样本量",
    re.I,
)
BOILER_PREFIX = re.compile(
    r"^(?:here,?\s+)?we\s+(?:investigate|investigated|examine|examined|test|tested|"
    r"compare|compared|evaluate|evaluated|measure|measured|use|used|develop|developed|"
    r"show|showed|demonstrate|demonstrated|report|reported|find|found|ask|asked|"
    r"hypothesi[sz]e|hypothesi[sz]ed)\s+(?:whether\s+)?|"
    r"^(?:in this study|in this work|in the present study|in this paper|here)[,:]?\s+|"
    r"^(?:the|these|our)\s+(?:results?|data|findings?)\s+(?:show|shows|showed|demonstrate|"
    r"demonstrates|demonstrated|suggest|suggests|suggested|indicate|indicates|indicated|"
    r"reveal|reveals|revealed)\s+(?:that\s+)?|"
    r"^(?:we|the authors?)\s+(?:found|find|show|shows|showed|observed|observe)\s+(?:that\s+)?|"
    r"^(?:overall|taken together|in summary|together)[,:]?\s+",
    re.I,
)
STOP_EN = set(
    "a an the and or but of to in on for with by from as at is are was were be been being "
    "that this these those it its their they them we our us i you your he she his her "
    "which who whom whose what when where why how not no can could may might should would "
    "will shall do does did done have has had than then also more most such other into over "
    "under between among per each every some any all both either neither only just very much "
    "many few little".split()
)
CJK_STOP = set("的 了 和 与 及 在 是 为 对 将 把 被 由 从 到 及 其 这 那 一个 一种 进行 我们 本文 研究 结果 方法 中".split())

SECTION_RESULT = re.compile(r"result|finding|experiment|结果|发现", re.I)
SECTION_METHOD = re.compile(
    r"method|methodolog|experimental|materials|protocol|assay|setup|implementation|"
    r"方法|材料|实验|步骤|模型",
    re.I,
)
SECTION_INTRO = re.compile(r"introduction|background|related|引言|前言|背景", re.I)
SECTION_LIMIT = re.compile(r"limitation|limitations|caveat|局限|不足", re.I)
SECTION_CONC = re.compile(r"conclusion|conclusions|discussion|summary|结论|总结|讨论", re.I)
CONF_RANK = {"high": 3.0, "medium": 1.2, "low": -4.0}


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------

def clean_sentence(text, lang="en"):
    s = norm_space(text)
    s = re.sub(r"^(?:[-•*]|\d+[.)])\s+", "", s)
    s = re.sub(
        r"\(\s*(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?|Table)\s*"
        r"[A-Z]?\d+[a-z]?(?:\s*(?:and|&|,|–|-)\s*[A-Z]?\d+[a-z]?)*\s*\)",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(r"（\s*(?:图|表)\s*\d+[^）]*）", "", s)
    s = re.sub(
        r",?\s+as (?:shown|summarized|reported|listed) in (?:Figure|Fig\.?|Table)\s*[A-Z]?\d+[a-z]?",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(r"[，,]\s*(?:详见|见|如)(?:图|表)\s*\d+", "", s)
    s = re.sub(r"\s+([.,;:!?])", r"\1", s)
    return norm_space(s).strip(" ,;，；")


def strip_boilerplate(text, lang="en"):
    s = clean_sentence(text, lang)
    if lang == "zh":
        s = re.sub(r"^(?:总体而言|综上|总的来说)[，,]?\s*", "", s)
        s = re.sub(r"^(?:我们|本研究|本文)\s*(?:使用|采用|利用)", "", s)
        s = re.sub(
            r"^(?:我们|本研究|本文)\s*(?:比较了|比较|测量了|测量|检验了|检验|研究了|研究|"
            r"调查了|调查|评估了|评估|考察了|考察|分析了|分析|报告了|报告)",
            "",
            s,
        )
        s = re.sub(r"^(?:在此|在这里)?(?:我们|本文)\s*(?:调查|询问|探讨|检验了?)\s*是否", "是否", s)
        return norm_space(s).strip("，,；; ")
    s = BOILER_PREFIX.sub("", s, count=1)
    s = re.sub(
        r"^(?:we|the authors?)\s+(?:used|use|measured|measure|compared|compare|reported|report|"
        r"performed|perform|analy[sz]ed|analy[sz]e|developed|develop|designed|design)\s+(?:the\s+)?",
        "",
        s,
        flags=re.I,
    )
    return norm_space(s).strip(" ,;:")


def _stem(w):
    if len(w) > 4 and w.isalpha():
        for suf in ("ies", "ing", "ion", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                if suf == "ies":
                    return w[:-3] + "y"
                return w[:-len(suf)]
    return w


def tokens(text):
    text = str(text or "").lower()
    out = set()
    for w in re.findall(r"[a-z][a-z0-9\-]{1,}|[0-9]+(?:\.[0-9]+)?", text):
        if w in STOP_EN or len(w) < 2:
            continue
        if w.isalpha():
            w = _stem(w)
        out.add(w)
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        if len(run) == 1:
            out.add(run)
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg not in CJK_STOP:
                out.add(bg)
    return out


def overlap_score(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    shared = ta & tb
    if not shared:
        return 0.0
    return 2.0 * len(shared) + 1.5 * (len(shared) / float(min(len(ta), len(tb))))


def near_dup(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / float(min(len(ta), len(tb))) >= 0.58


_STOP_MAP_TO_BASE = {
    "stays": "stay", "rises": "rise", "increases": "increase", "decreases": "decrease",
    "reduces": "reduce", "improves": "improve", "remains": "remain", "correlates": "correlate",
    "varies": "vary", "differs": "differ", "depends": "depend", "affects": "affect",
    "requires": "require", "shows": "show", "suggests": "suggest", "indicates": "indicate",
    "predicts": "predict", "replicates": "replicate", "persists": "persist", "holds": "hold",
    "occurs": "occur", "changes": "change", "drives": "drive", "is": "be", "are": "be",
}


def _to_question(clause, lang="en"):
    clause = norm_space(clause).strip(" .?!")
    if not clause:
        return clause
    if lang == "zh":
        clause = re.sub(r"[，,；;]?\s*(?:仍|还)?(?:缺少|尚缺|尚不清楚|不清楚|有待|仍属|仍是).{0,14}$", "", clause)
        clause = clause.strip("，,；; ")
        if clause.startswith("是否"):
            clause = "是否" + clause[2:]
        return clause + "？"
    clause = re.sub(
        r"\s+(?:remains?|is)\s+(?:unclear|unknown|unresolved|open|not (?:clear|known)|to be (?:determined|tested|shown)).*$",
        "",
        clause,
        flags=re.I,
    )
    clause = re.sub(r"\s+and whether\s+.*$", "", clause, flags=re.I)
    clause = clause.strip(" ,;.")
    m = re.match(r"^(.*?)\b(is|are|was|were|can|could|do|does|did|will|would|should|has|have|had)\b\s+(.*)$", clause, re.I)
    if m and m.group(1).strip():
        subj = m.group(1).strip()
        return ("%s %s %s?" % (m.group(2).capitalize(), subj, m.group(3))).strip()
    m = re.match(
        r"^(.*?)\b(stays|rises|increases|decreases|reduces|improves|remains|correlates|varies|"
        r"differs|depends|affects|requires|shows|suggests|indicates|predicts|replicates|"
        r"persists|holds|occurs|changes|drives)\b\s*(.*)$",
        clause,
        re.I,
    )
    if m and m.group(1).strip():
        subj = m.group(1).strip()
        base = _STOP_MAP_TO_BASE.get(m.group(2).lower(), m.group(2).lower())
        plural = bool(re.search(r"\b(?:cells|results|data|samples|circuits|backgrounds|replicates|"
                                r"these|those|multiple|several|many|and)\b", subj, re.I))
        aux = "Do" if plural else "Does"
        return ("%s %s %s %s?" % (aux, subj, base, m.group(3))).strip()
    if clause.lower().startswith("whether "):
        clause = clause[8:]
    return "Question: " + clause + "?"


def to_question_title(text, lang="en"):
    s = clean_sentence(text, lang)
    question = ""
    if lang == "zh":
        if "是否" in s:
            clause = re.split(r"[。！？?]", s)[0]
            question = _to_question(clause, lang)
    else:
        m = re.search(r"whether\s+(.+?)(?:[.?!]|$)", s, re.I)
        if m:
            question = _to_question(m.group(1), lang)
        elif "?" in s:
            question = s if s.endswith("?") else s[:s.index("?") + 1]
        elif re.search(r"\b(is|are|does|do|can|could|why|how|what)\b", s, re.I) and len(s) < 140:
            question = s.rstrip(".") + "?"
    if not question:
        return claim_title(text, lang)
    question = norm_space(question)
    if len(question) > 90:
        question = clip_text(question, 90, "…")
    return question


def _fit_clip(text, limit=90):
    s = norm_space(text)
    if len(s) <= limit:
        return s
    cut = s[: limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(" ,;:.-–—")
    if not cut.endswith((".", "?", "!", "…", "。", "！", "？")):
        cut += "…"
    return cut


def claim_title(text, lang="en", limit=90):
    s = clean_sentence(text, lang)
    if not s:
        return s
    m = re.match(r"^whether\s+(.+?)\s+(?:remains?|is)\s+(?:unclear|unknown|unresolved|open|not (?:clear|known))"
                 r"(?:\s+.*)?$", s, re.I)
    if m:
        s = m.group(1)
        s = _to_question(s, lang)
    elif lang == "zh" and re.match(r"^.*是否.*(?:缺少|尚缺|不清楚|有待|仍是|未解决)", s):
        s = to_question_title(s, lang)
    else:
        s = strip_boilerplate(s, lang)
        s = re.sub(r"^(?:the|these|this|our)\s+(?=[A-Za-z])", "", s, flags=re.I)
    s = s.strip(" .;。；")
    if lang == "zh":
        s = re.sub(r"^(?:在本文中|在本文|本研究|本文)\s*", "", s) if len(s) > limit else s
    if len(s) > limit:
        for phrase in (" under the reported conditions", " in the tested cell backgrounds",
                       " in this model", " in the present study", " in this work",
                       " under these conditions", " 在报道条件下", " 在本文模型中", " 在当前模型下"):
            s = re.sub(re.escape(phrase), "", s, flags=re.I)
    if len(s) > limit:
        parts = re.split(r";\s*|,\s+(?=(?:while|whereas|but|although|however|而|但|同时)\b|而|但|同时)|，(?=但|而|同时)", s)
        if len(parts) > 1:
            scored = sorted(
                range(len(parts)),
                key=lambda i: (-len(NUM_RE.findall(parts[i])), len(parts[i])),
            )
            picks = []
            for i in scored:
                cand = parts[i].strip(" ,;，；")
                if not cand:
                    continue
                picks.append((i, cand))
                if len("; ".join(x[1] for x in picks)) <= limit:
                    continue
                picks.pop()
            if picks:
                picks.sort()
                joined = "; ".join(c for _, c in picks)
                if len(joined) <= limit:
                    s = joined
    if len(s) > limit:
        for sep in (" compared with ", " compared to ", " relative to ", "，相比", "，与", " compared "):
            idx = s.find(sep)
            if idx >= 20 and len(s[:idx]) <= limit:
                s = s[:idx]
                break
    if len(s) > limit:
        s = _fit_clip(s, limit)
    s = norm_space(s).strip(" ,;:，；：")
    if lang == "en" and s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def _clauses_en(s):
    return [c.strip(" ,;") for c in re.split(
        r";\s*|,\s+(?=(?:but|while|whereas|although|however|with|which|where|because|not)\b)|"
        r"\s+and\s+(?=(?:report|show|use|measure|compare|include|reach|remain|support|suggest|"
        r"indicate|demonstrate|observe|find|was|were|is|are|reached|rose|fell|increased|decreased|reduced|improved)\b)",
        s,
        flags=re.I,
    ) if c.strip(" ,;")]


def _clauses_zh(s):
    return [c.strip("，,；; ") for c in re.split(r"[，,；;]\s*", s) if c.strip("，,；; ")]


def bullet_text(text, lang="en"):
    s = strip_boilerplate(text, lang)
    s = re.sub(r"\([^()]{0,80}\)", "", s)
    s = re.sub(r"^(?:the|these|this|our)\s+(?=[A-Za-z])", "", s, flags=re.I)
    s = norm_space(s).strip(" .;。；")
    if not s:
        return ""
    if lang == "zh":
        limit = 30
        if len(s) > limit:
            clauses = _clauses_zh(s)
            if len(clauses) > 1:
                picked, total = [], 0
                for i in sorted(range(len(clauses)), key=lambda i: (-len(NUM_RE.findall(clauses[i])), i)):
                    cand = clauses[i]
                    if total + len(cand) <= limit:
                        picked.append((i, cand))
                        total += len(cand) + 1
                if picked:
                    picked.sort()
                    s = "；".join(c for _, c in picked)
            if len(s) > limit:
                cut = s[:limit - 1].rstrip("，,；; ")
                s = cut + "…"
        return s
    words = s.split()
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    if len(words) <= 16:
        return s
    clauses = _clauses_en(s)
    if len(clauses) > 1:
        picked, count = [], 0
        for i in sorted(range(len(clauses)), key=lambda i: (-len(NUM_RE.findall(clauses[i])), i)):
            cand = re.sub(r"^(?:report|show|use|measure|compare|include)\s+", "", clauses[i], flags=re.I)
            n = len(cand.split())
            if count + n <= 16:
                picked.append((i, cand))
                count += n + 1
        if picked:
            picked.sort()
            s = "; ".join(c for _, c in picked)
            words = s.split()
    if len(words) > 16:
        for phrase in (" relative to vehicle", " relative to control", " compared with vehicle",
                       " compared with control", " compared to vehicle", " compared to control",
                       " over baseline", " from baseline", " at baseline", " in this model",
                       " under the reported conditions"):
            s = re.sub(re.escape(phrase), "", s, flags=re.I)
        words = s.split()
    if len(words) > 16:
        # Keep the densest 16-word window, preferring the sentence start.
        best = None
        for start in range(0, max(1, len(words) - 15)):
            window = words[start:start + 16]
            score = len(NUM_RE.findall(" ".join(window)))
            if best is None or score > best[0]:
                best = (score, window)
        s = " ".join(best[1] if best else words[:16])
    s = s.strip(" ,;:.")
    if len(s.split()) > 16:
        s = " ".join(s.split()[:16]).rstrip(" ,;:.-–—")
    tail_stop = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "by",
                 "from", "at", "as", "that", "which", "is", "are", "was", "were", "but", "under", "using",
                 "side", "by"}
    words = s.split()
    while len(words) > 3 and words[-1].strip(".,;:-–—").lower() in tail_stop:
        words.pop()
    s = " ".join(words)
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def number_tokens(text):
    out = []
    for m in NUM_RE.finditer(str(text or "")):
        raw = norm_space(m.group(0))
        if raw and raw not in out:
            out.append(raw)
    return out


def _fmt_numbers(texts, limit=4):
    found = []
    for t in texts or []:
        for raw in number_tokens(t):
            if raw not in found:
                found.append(raw)
            if len(found) >= limit:
                return found
    return found


def _join_numbers(nums):
    return ", ".join(nums)


def note_source(source):
    """Short evidence pointer for notes (section/figure/table, without p. N)."""
    out = []
    for part in re.split(r"[;；]", str(source or "")):
        q = re.sub(r"^(?:来源|Source)\s*[:：]\s*", "", part.strip(), flags=re.I)
        q = re.sub(r"^(?:pp?\.\s*\d+(?:-\d+)?|第\s*\d+(?:-\d+)?\s*页)\s*[，,]?\s*", "", q)
        q = q.strip(" ,;，；")
        if q:
            out.append(q)
    sep = "；" if any(CJK_RE.search(x) for x in out) else "; "
    fallback = "论文原文" if CJK_RE.search(str(source or "")) else "the paper"
    return sep.join(out) or fallback


def make_notes(kind, lang, source, next_kind=None, numbers=None, entity=None, has_visual=False):
    """Return 2-4 sentences: framing, numbers, evidence, transition."""
    source = note_source(source)
    nums = [x for x in (numbers or []) if x][:4]
    num_str = _join_numbers(nums)
    transition = {
        "question": "what remains unresolved" if lang != "zh" else "还有哪些没解决",
        "method": "how the authors measured it" if lang != "zh" else "作者如何检验",
        "result": "the first result" if lang != "zh" else "第一页结果",
        "table": "the table that summarises the values" if lang != "zh" else "汇总数值的表格",
        "limitation": "the boundary of the claim" if lang != "zh" else "主张的边界",
        "conclusion": "the take-home answer" if lang != "zh" else "回到开场的答案",
    }.get(next_kind, "the next slide" if lang != "zh" else "下一页")
    if lang == "zh":
        if kind == "title":
            parts = ["开场先给出论文要回答的问题，不要把题目逐字念一遍。"]
            if num_str:
                parts.append("先抛出最关键的数字（%s），并说明它们来自哪个体系。" % num_str)
            parts.append("证据：%s。" % source)
            parts.append("转场：%s。" % transition)
            return "".join(parts)
        if kind == "question":
            parts = ["先用一句话交代已有研究的缺口，再让听众记住页面上的问题。",
                     "把缺口落到 %s 这条证据上，不要提前预告结果。" % source]
            parts.append("转场：%s。" % transition)
            return "".join(parts)
        if kind == "method":
            parts = ["把方法讲成一组选择：比较对象、对照和终点指标，不要逐条念流程。"]
            if num_str:
                parts.append("保留页面上的关键设计数字（%s），说明每个数字控制了什么。" % num_str)
            parts.append("证据：%s。" % source)
            parts.append("转场：%s。" % transition)
            return "".join(parts)
        if kind == "result":
            target = entity or ("这张图" if has_visual else "页面上的比较")
            parts = ["先让听众看图，再指向 %s。" % target if has_visual
                     else "先把页面主张说清楚，再用数字支撑它。"]
            if num_str:
                parts.append("读出关键数值（%s），说明它们相对哪个基线或对照。" % num_str)
            parts.append("证据：%s。" % source)
            parts.append("转场：%s。" % transition)
            return "".join(parts)
        if kind == "table":
            parts = ["只讲承载主张的那一行，不要逐个单元格念。"]
            if num_str:
                parts.append("读出关键数值（%s），并说明它们来自哪一列。" % num_str)
            parts.append("证据：%s。" % source)
            parts.append("转场：%s。" % transition)
            return "".join(parts)
        if kind == "limitation":
            parts = ["在结论前划清边界：哪些没有测试，哪些限制了外推。"]
            if num_str:
                parts.append("把边界说具体（%s）。" % num_str)
            parts.append("证据：%s。" % source)
            parts.append("转场：回到开场的问题。")
            return "".join(parts)
        if kind == "conclusion":
            parts = ["用一句话回答开场的问题。"]
            if num_str:
                parts.append("收束到确切数字（%s），不要引入新数据。" % num_str)
            parts.append("再用一句话说明边界，然后停下，不要引入新的数字或新主张。")
            parts.append("证据：%s" % source)
            return "".join(parts)
        return "说明本页主张与证据的关系。证据：%s。" % source
    if kind == "title":
        parts = ["Open with the question the paper answers, not a recital of the title."]
        if num_str:
            parts.append("Anchor the talk on the headline numbers (%s) and name the system they came from." % num_str)
        parts.append("Evidence: %s." % source)
        parts.append("Transition: %s." % transition)
        return " ".join(parts)
    if kind == "question":
        parts = ["Lay out the gap in one sentence, then ask the audience to hold the question on the slide.",
                 "Point to %s as the evidence that the gap is real, without previewing the result." % source]
        parts.append("Transition: %s." % transition)
        return " ".join(parts)
    if kind == "method":
        parts = ["Explain the design as choices: comparison, control, and endpoint, not a protocol recital."]
        if num_str:
            parts.append("Keep the design numbers on the slide (%s) and say what each one controls for." % num_str)
        parts.append("Evidence: %s." % source)
        parts.append("Transition: %s." % transition)
        return " ".join(parts)
    if kind == "result":
        if has_visual:
            parts = ["Let the audience read %s before speaking, then point to the comparison it encodes." % (entity or "the figure")]
        else:
            parts = ["State the claim first, then use the numbers on the slide to support it."]
        if num_str:
            parts.append("Read the key values (%s) and explain what baseline or comparison they are relative to." % num_str)
        parts.append("Evidence: %s." % source)
        parts.append("Transition: %s." % transition)
        return " ".join(parts)
    if kind == "table":
        parts = ["Walk through the row that carries the claim, not every cell."]
        if num_str:
            parts.append("Read the key values (%s) and name the column they come from." % num_str)
        parts.append("Evidence: %s." % source)
        parts.append("Transition: %s." % transition)
        return " ".join(parts)
    if kind == "limitation":
        parts = ["Bound the claim before concluding: name what was not tested or what limits generalization."]
        if num_str:
            parts.append("Keep the boundary concrete (%s)." % num_str)
        parts.append("Evidence: %s." % source)
        parts.append("Transition: return to the opening question.")
        return " ".join(parts)
    if kind == "conclusion":
        parts = ["Answer the opening question in one sentence."]
        if num_str:
            parts.append("Close on the exact numbers (%s) without introducing new data." % num_str)
        parts.append("State the boundary in one sentence, then stop without adding new numbers or claims.")
        parts.append("Evidence: %s" % source)
        return " ".join(parts)
    return "Explain how the claim follows from the evidence. Evidence: %s." % source


# ---------------------------------------------------------------------------
# extraction records
# ---------------------------------------------------------------------------

def locator(records, lang="en", label=None):
    pages = []
    for r in records or []:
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
        elif len(pages) == 2 and pages[1] == pages[0] + 1:
            page_part = "第 %d-%d 页" % (pages[0], pages[1]) if lang == "zh" else "pp. %d-%d" % (pages[0], pages[1])
        elif lang == "zh":
            page_part = "、".join("第 %d 页" % p for p in pages)
        else:
            page_part = ", ".join("p. %d" % p for p in pages)
    if label:
        return (page_part + "，" if lang == "zh" else page_part + ", ") + label
    return page_part or ("第 1 页" if lang == "zh" else "p. 1")


def section_name(rec, lang="en"):
    sec = norm_space((rec or {}).get("section", ""))
    if not sec or sec.lower() == "preamble":
        return ""
    if sec.lower() == "abstract":
        return "摘要" if lang == "zh" else "Abstract"
    return sec


def source_for(records, lang="en", entity=None, entity_kind="figure", entity_page=None):
    parts = []
    for r in records or []:
        page = r.get("page", 1)
        sec = section_name(r, lang)
        text = locator([{"page": page}], lang)
        if sec:
            text += "，" + sec if lang == "zh" else ", " + sec
        if text not in parts:
            parts.append(text)
    if entity:
        page = entity_page or (records[0].get("page", 1) if records else 1)
        text = locator([{"page": page}], lang, entity)
        if text not in parts:
            parts.append(text)
    return ("；" if lang == "zh" else "; ").join(parts) if parts else locator([{"page": 1}], lang)


def entity_regex(label, kind="figure"):
    s = norm_space(label)
    if not s:
        return ""
    m = re.search(r"([A-Z]?\d+[a-z]?)\s*$", s)
    num = re.escape(m.group(1)) if m else re.escape(s)
    if s.startswith("图"):
        return r"图\s*" + num
    if s.startswith("表"):
        return r"表\s*" + num
    if kind == "table":
        return r"(?:Table|Tab\.?)\s*" + num + r"(?!\d)"
    return r"(?:Figure|Fig\.?)\s*" + num + r"(?!\d)"


def records_from_extract(extract):
    out = []
    caption_corpus = " ".join(norm_match(c.get("caption", "")) for c in (extract or {}).get("captions", []))
    for sec in (extract or {}).get("sections", []):
        title = sec.get("title", "")
        if title.strip().lower() == "preamble":
            continue
        if re.search(r"references|bibliography|acknowledg|参考文献|致谢", title, re.I):
            continue
        for seg in sec.get("segments", []):
            page = int(seg.get("page", sec.get("page", 1)) or 1)
            for sent in split_sentences(seg.get("text", "")):
                s = norm_space(sent)
                if len(s) < (12 if is_cjk(s) else 24):
                    continue
                ns = norm_match(s)
                if re.match(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?|Table|图|表)\b", s, re.I):
                    continue
                if ns and ns in caption_corpus:
                    continue
                letters = len(re.findall(r"[A-Za-z\u3400-\u9fff]", s))
                if letters < 8 or letters < 0.22 * len(s):
                    continue
                words = s.split()
                if len(words) >= 5 and not is_cjk(s):
                    numericish = sum(1 for w in words if re.search(r"\d", w)) / float(len(words))
                    if numericish > 0.35:
                        continue
                out.append({"text": s, "page": page, "section": title})
    return out


def dedupe(records):
    seen = set()
    out = []
    for r in records:
        k = norm_space(r.get("text", "")).lower()
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def abstract_records(extract):
    text = (extract or {}).get("abstract", "")
    out = []
    for s in split_sentences(text):
        s = norm_space(s)
        if len(s) >= (12 if is_cjk(s) else 24):
            out.append({"text": s, "page": 1, "section": "Abstract"})
    return dedupe(out)


def in_section(records, regex):
    return [r for r in records if regex.search(norm_space(r.get("section", "")))]


def claim_score(rec, question=False):
    text = clean_sentence(rec.get("text", ""))
    if not text:
        return -99.0
    words = text.split()
    score = 0.0
    nums = len(NUM_RE.findall(text))
    score += 2.2 * min(nums, 4)
    result_hits = len(RESULT_RE.findall(text))
    score += min(result_hits, 4) * 0.8
    sec = norm_space(rec.get("section", ""))
    if METHOD_RE.search(text) and not nums and not (SECTION_RESULT.search(sec) or SECTION_CONC.search(sec)):
        score -= 3.0
    if META_RE.search(text):
        score -= 4.0
    if re.search(r"^(?:here,?\s+)?we\s+(?:ask|investigate|examine|test|compare|measure)", text, re.I):
        score -= 2.5
    if question:
        if QUESTION_RE.search(text):
            score += 3.0
        if text.endswith("?"):
            score += 1.5
    sec = norm_space(rec.get("section", ""))
    if SECTION_RESULT.search(sec):
        score += 2.0
    elif SECTION_CONC.search(sec):
        score += 1.0
    elif SECTION_INTRO.search(sec):
        score -= 0.2
    elif SECTION_METHOD.search(sec):
        score -= 1.5
    if len(text) > 260:
        score -= 1.2
    if len(text) < 35:
        score -= 1.0
    for w in words[:8]:
        if w.lower() in ("however", "therefore", "moreover", "furthermore", "meanwhile"):
            score -= 0.4
    return score


def pick_bullets(pool, claim_text, exclude_texts, visual_text="", max_n=4, lang="en", table_bullets=None,
                 avoid_texts=()):
    used = set(norm_space(x).lower() for x in exclude_texts if x)
    avoid = [x for x in (avoid_texts or []) if x]
    scored = []
    for r in pool:
        t = norm_space(r.get("text", ""))
        key = t.lower()
        if key in used or not t:
            continue
        if norm_match(t) == norm_match(claim_text):
            continue
        claim_ov = overlap_score(claim_text, t)
        vis_ov = overlap_score(visual_text, t) if visual_text else 0.0
        ov = claim_ov * 2.0 + vis_ov * 0.5
        sec = norm_space(r.get("section", ""))
        if SECTION_RESULT.search(sec) or SECTION_CONC.search(sec):
            ov += 0.4
        if META_RE.search(t):
            ov -= 2.0
        if ov <= 0.2:
            continue
        scored.append((ov, r))
    scored.sort(key=lambda x: (-x[0], x[1].get("page", 1)))
    out = []
    for b in (table_bullets or []):
        if b and all(norm_match(b) != norm_match(x["text"]) for x in out) and len(out) < max_n:
            out.append({"text": b, "evidence": ""})
    for _, r in scored:
        if len(out) >= max_n:
            break
        b = bullet_text(r.get("text", ""), lang)
        if not b:
            continue
        if any(norm_match(b) == norm_match(x["text"]) for x in out):
            continue
        if norm_match(b) in norm_match(claim_text) or norm_match(b) == norm_match(claim_text):
            continue
        if near_dup(b, claim_text) or any(near_dup(b, x["text"]) for x in out):
            continue
        if any(near_dup(b, x) for x in avoid):
            continue
        out.append({"text": b, "evidence": locator([r], lang), "_record": r})
    return out[:max_n]


# ---------------------------------------------------------------------------
# visuals
# ---------------------------------------------------------------------------

def visual_text(v, kind):
    return norm_space(" ".join([
        v.get("label", ""), v.get("caption", ""), v.get("caption_rest", ""),
        " ".join(v.get("headers", []) or []),
        " ".join(" ".join(str(c) for c in row) for row in (v.get("rows", []) or [])),
    ]))


def match_visual(claim_text, v, kind):
    ref = entity_regex(v.get("label", ""), kind)
    ref_bonus = 5.0 if ref and re.search(ref, claim_text, re.I) else 0.0
    cap = norm_space(" ".join([v.get("caption", ""), v.get("caption_rest", "")]))
    ov = overlap_score(claim_text, cap)
    conf = CONF_RANK.get(str(v.get("confidence", "medium")).lower(), 0.5)
    return ref_bonus + ov + conf


def collect_visuals(extract, work):
    figs, schematics = [], []
    seen = set()
    for f in (extract or {}).get("figures", []) or []:
        path = f.get("path")
        if not path:
            continue
        label = norm_space(f.get("label", ""))
        key = (label.lower(), f.get("page"))
        if key in seen:
            continue
        seen.add(key)
        item = dict(f)
        item["kind"] = "figure"
        item["label"] = label or "Figure"
        item["caption"] = norm_space(f.get("caption") or item["label"])
        rest = re.sub(
            r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?)\s*[A-Z]?\d+[a-z]?\s*[.:|｜—–-]?\s*",
            "",
            item["caption"],
            flags=re.I,
        )
        item["caption_rest"] = rest
        if f.get("schematic"):
            schematics.append(item)
        elif str(f.get("confidence", "high")).lower() != "low":
            figs.append(item)
    tabs = []
    counts = {}
    table_all = [t for t in (extract or {}).get("tables", []) or [] if t.get("headers") and t.get("rows")]
    for t in table_all:
        lbl = t.get("label") or ""
        counts[lbl] = counts.get(lbl, 0) + 1
    for t in table_all:
        if counts.get(t.get("label") or "", 0) != 1:
            continue
        if str(t.get("confidence", "high")).lower() != "high":
            continue
        if len(t.get("rows", [])) < 2 or len(t.get("rows", [])) > 8:
            continue
        if len(t.get("headers", [])) > 6:
            continue
        if any(len(str(c)) > 160 for row in t.get("rows", []) for c in row):
            continue
        item = dict(t)
        item["kind"] = "table"
        item["kind_label"] = "table"
        item["label"] = norm_space(t.get("label") or "Table")
        item["caption"] = norm_space(t.get("caption") or item["label"])
        tabs.append(item)
    for f in figs:
        f["kind_label"] = "figure"
    return figs, tabs, schematics


def visual_page_order(v):
    return (int(v.get("page", 1) or 1), 0 if v.get("kind_label") == "figure" else 1, v.get("label", ""))


def table_summary_bullets(t, lang="en"):
    headers = [norm_space(h) for h in (t.get("headers") or [])]
    rows = [list(r) for r in (t.get("rows") or [])]
    if not headers or not rows:
        return []
    # choose the most informative numeric column (prefer mean/signal/relative/value)
    best_col, best_score = None, -1.0
    for ci, h in enumerate(headers):
        if ci == 0:
            continue
        vals = [str(r[ci]) if ci < len(r) else "" for r in rows]
        numeric = sum(1 for v in vals if re.search(r"\d", v))
        hscore = numeric + (1.5 if re.search(r"mean|signal|relative|value|response|浓度|信号|均值|相对", h, re.I) else 0.0)
        if hscore > best_score:
            best_col, best_score = ci, hscore
    if best_col is None:
        return []
    picked = []
    for r in rows[:4]:
        x = norm_space(str(r[0])) if r else ""
        y = norm_space(str(r[best_col])) if best_col < len(r) else ""
        if x and y:
            picked.append(("%s %s" % (x, y)).strip())
    out = []
    if picked:
        text = "; ".join(picked)
        if lang == "en" and text[0].islower():
            text = text[0].upper() + text[1:]
        out.append(text)
    cap = clean_sentence(t.get("caption", ""), lang)
    cap = re.sub(
        r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Table)\s*[A-Z]?\d+[a-z]?\s*[.:|｜—–-]?\s*",
        "",
        cap,
        flags=re.I,
    )
    if cap:
        b = bullet_text(cap, lang)
        if b:
            out.append(b)
    return out[:2]


# ---------------------------------------------------------------------------
# page builders
# ---------------------------------------------------------------------------

def _source_records(records, claim_rec=None, bullets=None):
    recs = []
    if claim_rec:
        recs.append(claim_rec)
    for b in bullets or []:
        if isinstance(b, dict) and b.get("_record"):
            recs.append(b["_record"])
    return recs


def make_title_slide(extract, lang, layout, subtitle):
    title = extract.get("title") or ("学术汇报" if lang == "zh" else "Academic presentation")
    nums = _fmt_numbers([title, extract.get("abstract", "")])
    source = "第 1 页，标题页" if lang == "zh" else "p. 1, title page"
    return {
        "id": "s1", "kind": "title", "layout": layout, "title": title,
        "subtitle": subtitle, "claim": title, "bullets": [],
        "source": source,
        "notes": make_notes("title", lang, source, next_kind="question", numbers=nums),
    }


def make_question_slide(records, abstract, lang, layout, next_kind="method"):
    intro = in_section(records, SECTION_INTRO)
    pool = dedupe(intro + [r for r in abstract if QUESTION_RE.search(r.get("text", ""))]) or dedupe(abstract + records[:3])
    if not pool:
        return None

    def qscore(r):
        t = clean_sentence(r.get("text", ""), lang)
        sc = claim_score(r, question=True)
        sc -= 2.0 * min(len(NUM_RE.findall(t)), 3)
        if re.search(r"\b(ask|whether|question|gap|aim|objective)\b|是否|问题|缺口", t, re.I):
            sc += 2.5
        if re.search(r"\b(here,?\s+)?we (ask|investigate|test|examine)\b|本文(研究|检验|比较)", t, re.I):
            sc += 1.0
        if SECTION_RESULT.search(norm_space(r.get("section", ""))):
            sc -= 4.0
        return sc

    ranked = sorted(pool, key=lambda r: -qscore(r))
    top = ranked[0]
    claim = clean_sentence(top["text"], lang)
    qtitle = to_question_title(claim, lang)
    if not qtitle:
        qtitle = claim_title(claim, lang)
    used_txt = [top["text"]]
    gap_pool = [r for r in (intro or dedupe(abstract + records[:3]))
                if not QUESTION_RE.search(r.get("text", ""))
                and not METHOD_RE.search(r.get("text", ""))]
    bullets = pick_bullets(gap_pool or dedupe(intro + abstract),
                           claim, used_txt, max_n=3, lang=lang)
    for b in bullets:
        used_txt.append(b.get("text", ""))
        b.setdefault("evidence", locator([b.get("_record", top)], lang))
    recs = [top] + [b.get("_record") for b in bullets if b.get("_record")]
    source = source_for(recs, lang)
    nums = _fmt_numbers([claim] + [b["text"] for b in bullets])
    return {
        "id": "q1", "kind": "question", "layout": layout,
        "title": qtitle, "claim": claim,
        "bullets": [{k: v for k, v in b.items() if not k.startswith("_")} for b in bullets],
        "source": source,
        "notes": make_notes("question", lang, source, next_kind=next_kind, numbers=nums),
    }


def make_method_slide(records, abstract, lang, layout, schematics, work, next_kind="result"):
    pool = in_section(records, SECTION_METHOD)
    if not pool:
        pool = [r for r in records if METHOD_RE.search(r.get("text", ""))]
    if not pool:
        pool = abstract[:3] or records[:3]
    if not pool:
        return None, None
    def mscore(r):
        t = clean_sentence(r.get("text", ""))
        s = claim_score(r) * 0.3
        s += min(len(NUM_RE.findall(t)), 3) * 1.5
        if re.search(r"dose|sample|control|vehicle|two-sided|mean|assay|method|measure|dose|剂量|样本|对照|重复|测量|实验", t, re.I):
            s += 2.0
        return s
    ranked = sorted(pool, key=lambda r: -mscore(r))
    top = ranked[0]
    claim = clean_sentence(top["text"], lang)
    title = claim_title(claim, lang)
    bullets = pick_bullets(pool, claim, [top["text"]], max_n=4, lang=lang)
    for b in bullets:
        b["evidence"] = locator([b.get("_record", top)], lang)
    # optional schematic from the paper, explicitly labelled
    schematic = None
    if schematics:
        best = sorted(schematics, key=lambda f: -(
            (5.0 if re.search(entity_regex(f.get("label", ""), "figure"), claim, re.I) else 0.0)
            + overlap_score(claim + " " + " ".join(b["text"] for b in bullets), visual_text(f, "figure"))
            + CONF_RANK.get(str(f.get("confidence", "high")).lower(), 0.5)
        ))[0]
        if overlap_score(claim, visual_text(best, "figure")) > 0.4 or str(best.get("confidence", "")).lower() == "high":
            cap = best.get("caption") or best.get("label")
            src = locator([{"page": best.get("page", 1)}], lang, best.get("label", "Figure"))
            schematic = {
                "path": relpath(best.get("path"), work),
                "label": best.get("label", "Figure"),
                "caption": clip_text(cap, 220),
                "source": src,
                "type": "schematic",
                "provenance": best.get("provenance_hint") or "this_paper",
            }
    recs = [top] + [b.get("_record") for b in bullets if b.get("_record")]
    source = source_for(recs, lang, entity=schematic["label"] if schematic else None,
                        entity_kind="figure", entity_page=(best.get("page") if schematic else None))
    nums = _fmt_numbers([claim] + [b["text"] for b in bullets])
    slide = {
        "id": "m1", "kind": "method", "layout": layout,
        "title": title, "claim": claim,
        "bullets": [{k: v for k, v in b.items() if not k.startswith("_")} for b in bullets],
        "source": source,
        "notes": make_notes("method", lang, source, next_kind=next_kind, numbers=nums,
                            entity=schematic["label"] if schematic else None, has_visual=bool(schematic)),
    }
    if schematic:
        slide["figure"] = schematic
    return slide, schematic


def _result_claim_pool(records, abstract, conclusion):
    res = in_section(records, SECTION_RESULT)
    abs_keep = []
    for r in abstract:
        if not any(near_dup(r.get("text", ""), x.get("text", "")) for x in res):
            abs_keep.append(r)
    pool = dedupe(res + abs_keep +
                  [r for r in in_section(records, SECTION_CONC) if NUM_RE.search(r.get("text", ""))])
    pool = [r for r in pool if not META_RE.search(clean_sentence(r.get("text", "")))]
    pool = [r for r in pool if not (METHOD_RE.search(clean_sentence(r.get("text", "")))
                                    and not NUM_RE.search(clean_sentence(r.get("text", ""))))]
    if not pool:
        pool = dedupe(records + abstract)
    return sorted(pool, key=lambda r: -claim_score(r))


def _proximity_boost(records, visual):
    ref = entity_regex(visual.get("label", ""), visual.get("kind_label", "figure"))
    out = {}
    if not ref:
        return out
    for i, r in enumerate(records):
        if re.search(ref, r.get("text", ""), re.I):
            if i + 1 < len(records):
                out[id(records[i + 1])] = out.get(id(records[i + 1]), 0.0) + 2.5
            if i - 1 >= 0:
                out[id(records[i - 1])] = out.get(id(records[i - 1]), 0.0) + 1.0
    return out


def make_result_slides(extract, records, abstract, conclusion, lang, content_layout, two_layout,
                       fig_layout, needed, work, used_texts):
    if needed <= 0:
        return []
    figs, tabs, _ = collect_visuals(extract, work)
    for v in figs:
        v["kind_label"] = "figure"
    for v in tabs:
        v["kind_label"] = "table"
    visuals = sorted(figs + tabs, key=lambda v: (-CONF_RANK.get(str(v.get("confidence", "high")).lower(), 0.5),
                                                  visual_page_order(v)))
    pool = _result_claim_pool(records, abstract, conclusion)
    pool = [r for r in pool if norm_space(r["text"]).lower() not in used_texts]
    bullet_pool = dedupe(in_section(records, SECTION_RESULT) +
                         [r for r in abstract if NUM_RE.search(r.get("text", ""))])
    if not bullet_pool:
        bullet_pool = pool
    if not pool:
        return []
    # 1) reserve pages for high/medium confidence visuals, best matching claim each
    assignments = []
    used_claims = set()
    used_visuals = set()
    for v in visuals:
        if len(assignments) >= needed:
            break
        best = None
        prox = _proximity_boost(records, v)
        for r in pool:
            if norm_space(r["text"]).lower() in used_claims:
                continue
            sc = match_visual(r["text"], v, v.get("kind_label")) + prox.get(id(r), 0.0)
            if sc > 0.5 and (best is None or sc > best[0]):
                best = (sc, r)
        if best:
            assignments.append({"claim": best[1], "visual": v})
            used_claims.add(norm_space(best[1]["text"]).lower())
            used_visuals.add(id(v))
    # 2) fill remaining slots with the highest scoring claims; attach the best
    #    unused visual only when the overlap is real.
    for r in pool:
        if len(assignments) >= needed:
            break
        key = norm_space(r["text"]).lower()
        if key in used_claims:
            continue
        best_v, best_s = None, 0.0
        for v in visuals:
            if id(v) in used_visuals:
                continue
            sc = match_visual(r["text"], v, v.get("kind_label")) + _proximity_boost(records, v).get(id(r), 0.0)
            if sc > best_s and sc >= 2.0:
                best_v, best_s = v, sc
        if best_v:
            used_visuals.add(id(best_v))
        assignments.append({"claim": r, "visual": best_v})
        used_claims.add(key)
    if not assignments:
        return []
    # order result pages by the page they refer to (paper reading order)
    def order_key(a):
        v = a.get("visual")
        return (
            int((v or a["claim"]).get("page", 1) or 1),
            visual_page_order(v) if v else (99, 9, ""),
            int(a["claim"].get("page", 1) or 1),
        )
    assignments.sort(key=order_key)
    selected_claims = [clean_sentence(a["claim"]["text"], lang) for a in assignments]
    used_bullets = []
    slides = []
    for i, a in enumerate(assignments, 1):
        claim_rec = a["claim"]
        v = a.get("visual")
        claim = clean_sentence(claim_rec["text"], lang)
        title = claim_title(claim, lang)
        if not title:
            title = claim
        visual_caption = visual_text(v, v.get("kind_label")) if v else ""
        table_bullets = []
        if v and v.get("kind_label") == "table":
            table_bullets = table_summary_bullets(v, lang)
        bullets = pick_bullets(bullet_pool, claim, [claim_rec["text"]], visual_text=visual_caption,
                               max_n=3, lang=lang, table_bullets=table_bullets,
                               avoid_texts=[x for x in selected_claims if norm_match(x) != norm_match(claim)] + used_bullets)
        # avoid repeating used claims/bullets across pages where possible
        for b in bullets:
            rec = b.get("_record")
            if rec:
                used_texts.add(norm_space(rec["text"]).lower())
            else:
                used_texts.add(norm_space(b["text"]).lower())
            used_bullets.append(b.get("text", ""))
        used_texts.add(norm_space(claim_rec["text"]).lower())
        entity = v.get("label") if v else None
        entity_kind = v.get("kind_label") if v else "figure"
        entity_page = v.get("page") if v else None
        recs = [claim_rec] + [b.get("_record") for b in bullets if b.get("_record")]
        source = source_for(recs, lang, entity=entity, entity_kind=entity_kind, entity_page=entity_page)
        for b in bullets:
            if not b.get("evidence"):
                b["evidence"] = locator([{"page": entity_page or 1}], lang, entity) if entity else source
        nums = _fmt_numbers([claim] + [b["text"] for b in bullets])
        kind = "table" if (v and v.get("kind_label") == "table") else "result"
        slide = {
            "id": "r%d" % i, "kind": kind, "layout": two_layout if (v and bullets) else fig_layout if v else content_layout,
            "title": title, "claim": claim,
            "bullets": [{k: val for k, val in b.items() if not k.startswith("_")} for b in bullets],
            "source": source,
            "notes": make_notes(kind, lang, source, next_kind="result", numbers=nums,
                                entity=entity, has_visual=bool(v)),
        }
        if v and v.get("kind_label") == "figure":
            slide["figure"] = {
                "path": relpath(v.get("path"), work),
                "label": v.get("label", "Figure"),
                "caption": clip_text(v.get("caption") or v.get("label"), 220),
                "source": locator([{"page": v.get("page", 1)}], lang, v.get("label", "Figure")),
                "type": "data",
                "provenance": v.get("provenance_hint") or "this_paper",
            }
        elif v and v.get("kind_label") == "table":
            slide["table"] = {
                "label": v.get("label", "Table"),
                "caption": clip_text(v.get("caption") or v.get("label"), 220),
                "source": locator([{"page": v.get("page", 1)}], lang, v.get("label", "Table")),
                "headers": [norm_space(h) for h in v.get("headers", [])],
                "rows": [[norm_space(str(c)) for c in row] for row in v.get("rows", [])],
            }
        slides.append(slide)
    return slides


def make_limitation_slide(records, lang, layout, next_kind="conclusion"):
    pool = in_section(records, SECTION_LIMIT)
    if not pool:
        pool = [r for r in records if LIMIT_RE.search(r.get("text", ""))]
    if not pool:
        return None
    pool = dedupe(pool)
    ranked = sorted(pool, key=lambda r: -(min(len(LIMIT_RE.findall(r["text"])), 3) +
                                         (1.5 if re.search(r"limit|limited|局限|不足", r["text"], re.I) else 0) -
                                         (1.0 if len(r["text"]) > 320 else 0)))
    top = ranked[0]
    claim = clean_sentence(top["text"], lang)
    bullets = pick_bullets(pool, claim, [top["text"]], max_n=3, lang=lang)
    for b in bullets:
        b["evidence"] = locator([b.get("_record", top)], lang)
    recs = [top] + [b.get("_record") for b in bullets if b.get("_record")]
    source = source_for(recs, lang)
    nums = _fmt_numbers([claim] + [b["text"] for b in bullets])
    return {
        "id": "l1", "kind": "limitation", "layout": layout,
        "title": claim_title(claim, lang), "claim": claim,
        "bullets": [{k: v for k, v in b.items() if not k.startswith("_")} for b in bullets],
        "source": source,
        "notes": make_notes("limitation", lang, source, next_kind=next_kind, numbers=nums),
    }


def make_conclusion_slide(records, abstract, lang, layout):
    pool = in_section(records, SECTION_CONC)
    if not pool:
        pool = abstract[-1:] + records[-2:]
    pool = dedupe([r for r in pool if r])
    if not pool:
        source = locator([{"page": 1}], lang)
        return {
            "id": "c1", "kind": "conclusion", "layout": layout,
            "title": "Take-home message" if lang != "zh" else "带走的信息",
            "claim": "Read the Discussion section to confirm the authors' final claim.",
            "bullets": [], "source": source,
            "notes": make_notes("conclusion", lang, source),
        }
    fit = [r for r in pool if not claim_title(clean_sentence(r["text"], lang), lang).endswith("…")
           and len(claim_title(clean_sentence(r["text"], lang), lang)) <= 90]
    ranked = sorted(fit or pool, key=lambda r: -claim_score(r))
    top = ranked[0]
    claim = clean_sentence(top["text"], lang)
    bullets = pick_bullets(pool, claim, [top["text"]], max_n=3, lang=lang)
    for b in bullets:
        b["evidence"] = locator([b.get("_record", top)], lang)
    recs = [top] + [b.get("_record") for b in bullets if b.get("_record")]
    source = source_for(recs, lang)
    nums = _fmt_numbers([claim] + [b["text"] for b in bullets])
    return {
        "id": "c1", "kind": "conclusion", "layout": layout,
        "title": claim_title(claim, lang), "claim": claim,
        "bullets": [{k: v for k, v in b.items() if not k.startswith("_")} for b in bullets],
        "source": source,
        "notes": make_notes("conclusion", lang, source, numbers=nums),
    }


def _failed_plan(extract, prepared, constraints, lang):
    title = "Source paper could not be extracted"
    limitation = "; ".join((extract or {}).get("extraction_limitations") or
                           ["No extractable paper text was available."])
    slides = [{
        "id": "s1", "kind": "title", "title": title,
        "subtitle": "No readable paper content",
        "claim": "The paper source could not be read, so no scientific claim is made here.",
        "source": "not available",
        "notes": "Report the extraction failure and ask for a text-layer PDF or a readable copy. Do not invent paper content.",
    }]
    return {
        "schema": "acadeck-plan/1.0",
        "meta": {
            "title": title, "subtitle": "No readable paper content",
            "audience": (constraints or {}).get("audience") or "",
            "duration_min": (constraints or {}).get("duration_min"),
            "language": lang, "slide_count": len(slides),
            "case_id": (prepared or {}).get("case_id") or "unspecified",
            "template": (prepared.get("template") or {}).get("path") or "",
            "paper": (prepared.get("paper") or {}).get("path") or "",
            "uncertainty": [limitation], "limitations": [limitation],
        },
        "slides": slides,
    }


def _extra_slide(rec, lang, layout, work, pool, used_texts, visual=None):
    claim = clean_sentence(rec["text"], lang)
    kind = "result"
    bullets = pick_bullets(pool, claim, [rec["text"]], max_n=3, lang=lang)
    for b in bullets:
        if b.get("_record"):
            used_texts.add(norm_space(b["_record"]["text"]).lower())
    used_texts.add(norm_space(rec["text"]).lower())
    recs = [rec] + [b.get("_record") for b in bullets if b.get("_record")]
    entity = visual.get("label") if visual else None
    entity_kind = visual.get("kind_label") if visual else "figure"
    source = source_for(recs, lang, entity=entity, entity_kind=entity_kind,
                        entity_page=(visual or {}).get("page"))
    nums = _fmt_numbers([claim] + [b["text"] for b in bullets])
    slide = {
        "id": "x", "kind": kind, "layout": layout,
        "title": claim_title(claim, lang), "claim": claim,
        "bullets": [{k: v for k, v in b.items() if not k.startswith("_")} for b in bullets],
        "source": source,
        "notes": make_notes(kind, lang, source, numbers=nums, entity=entity, has_visual=bool(visual)),
    }
    if visual and visual.get("kind_label") == "figure":
        slide["figure"] = {
            "path": relpath(visual.get("path"), work),
            "label": visual.get("label", "Figure"),
            "caption": clip_text(visual.get("caption") or visual.get("label"), 220),
            "source": locator([{"page": visual.get("page", 1)}], lang, visual.get("label", "Figure")),
            "type": "data",
            "provenance": visual.get("provenance_hint") or "this_paper",
        }
    elif visual and visual.get("kind_label") == "table":
        slide["kind"] = "table"
        slide["table"] = {
            "label": visual.get("label", "Table"),
            "caption": clip_text(visual.get("caption") or visual.get("label"), 220),
            "source": locator([{"page": visual.get("page", 1)}], lang, visual.get("label", "Table")),
            "headers": [norm_space(h) for h in visual.get("headers", [])],
            "rows": [[norm_space(str(c)) for c in row] for row in visual.get("rows", [])],
        }
    return slide


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def draft_plan_quality(work, slide_count_override=None):
    work = Path(work)
    prepared = load_json(work / "prepared.json", {}) or {}
    extract = load_json(work / "extract.json", {}) or {}
    template_info = load_json(work / "template.json", {}) or {}
    inputs = load_json(work / "inputs.json", {}) or {}
    constraints = (prepared.get("constraints") or inputs.get("constraints") or {})
    lang = extract.get("language") or "en"
    if lang not in ("zh", "en"):
        lang = "zh" if is_cjk(extract.get("title", "") + " " + extract.get("abstract", "")) else "en"
    if slide_count_override is not None:
        target = int(slide_count_override)
    else:
        target = constraints.get("slide_count")
        if target is None:
            mx = constraints.get("max_slides")
            if mx is not None:
                target = min(int(mx), 10)
            elif constraints.get("target_slides") is not None:
                target = int(constraints.get("target_slides"))
            else:
                target = 8
    target = max(1, min(int(target), 24))
    if extract.get("status") == "failed" or not (extract.get("sections") or extract.get("abstract") or extract.get("title")):
        return _failed_plan(extract, prepared, constraints, lang)
    all_records = dedupe(records_from_extract(extract))
    abstract = abstract_records(extract)
    if not all_records:
        all_records = abstract
    if not all_records:
        return _failed_plan(extract, prepared, constraints, lang)
    intro = in_section(all_records, SECTION_INTRO)
    methods = in_section(all_records, SECTION_METHOD)
    results = in_section(all_records, SECTION_RESULT)
    lims = in_section(all_records, SECTION_LIMIT)
    concls = in_section(all_records, SECTION_CONC)
    if not methods:
        methods = [r for r in all_records if METHOD_RE.search(r["text"])]
    if not intro:
        intro = abstract or all_records[:4]
    if not concls:
        concls = abstract[-2:] + all_records[-2:]
    rec_layout = (template_info.get("recommended") or {}) if isinstance(template_info.get("recommended"), dict) else {}
    title_layout = rec_layout.get("title")
    content_layout = rec_layout.get("content")
    two_layout = rec_layout.get("two_content") or content_layout
    fig_layout = content_layout

    subtitle_bits = []
    if extract.get("authors"):
        subtitle_bits.append(extract["authors"])
    if extract.get("doi"):
        subtitle_bits.append("DOI: " + extract["doi"])
    subtitle = " | ".join(subtitle_bits) if subtitle_bits else ("论文汇报" if lang == "zh" else "Paper presentation")

    slides = [make_title_slide(extract, lang, title_layout, subtitle)]
    used_texts = set()

    qslide = None
    if target >= 3:
        qslide = make_question_slide(all_records, abstract, lang, content_layout)
        if qslide:
            slides.append(qslide)
            for r in [qslide] + []:
                used_texts.add(norm_space(r.get("claim", "")).lower())
            for b in qslide.get("bullets", []):
                used_texts.add(norm_space(b.get("text", "")).lower())

    mslide = None
    schematics = collect_visuals(extract, work)[2]
    if target >= 5:
        mslide, _ = make_method_slide(all_records, abstract, lang, content_layout, schematics, work)
        if mslide:
            slides.append(mslide)
            used_texts.add(norm_space(mslide["claim"]).lower())
            for b in mslide.get("bullets", []):
                used_texts.add(norm_space(b.get("text", "")).lower())

    if target >= 6:
        results_needed = max(0, target - 5)
    elif target in (4, 5):
        results_needed = 1
    else:
        results_needed = 0
    result_slides = make_result_slides(
        extract, all_records, abstract, concls, lang, content_layout, two_layout, fig_layout,
        results_needed, work, used_texts,
    ) if results_needed else []

    lim_slide = None
    if lims:
        lim_slide = make_limitation_slide(all_records, lang, content_layout)
    if target >= 6 and lim_slide:
        pass  # inserted later in canonical order

    # canonical order: title, question, method, results, limitation, conclusion
    body = list(slides) + list(result_slides)
    if target >= 6 and lim_slide:
        body.append(lim_slide)
    concl_slide = None
    if target >= 3:
        concl_slide = make_conclusion_slide(all_records, abstract, lang, content_layout)
        body.append(concl_slide)

    # hard selection for small targets
    if target == 1:
        body = [slides[0]]
    elif target == 2:
        body = [slides[0], concl_slide or slides[0]]
    elif target == 3:
        body = [slides[0], qslide or slides[0], concl_slide or slides[-1]]
    elif target == 4:
        res = result_slides[:1] if result_slides else []
        body = [slides[0], qslide or slides[0]] + res + [concl_slide or slides[-1]]
    elif target == 5:
        res = result_slides[:1] if result_slides else []
        body = [slides[0], qslide or slides[0], mslide or slides[0]] + res + [concl_slide or slides[-1]]

    # trim results if over budget for target >= 6
    if len(body) > target:
        keep_kinds = ("title", "question", "method", "limitation", "conclusion")
        keep = [s for s in body if s.get("kind") in keep_kinds]
        res = [s for s in body if s.get("kind") not in keep_kinds]
        take = max(0, target - len(keep))
        if take < 0:
            # extremely small target path already handled, but guard anyway
            order = ["title", "question", "method", "limitation", "conclusion"]
            keep = sorted(keep, key=lambda s: order.index(s.get("kind")) if s.get("kind") in order else 9)[:target]
        body = keep + res[:take]
        if len(body) > target:
            body = body[:target]

    # fill if under budget with unused result records, then discussion/background
    if len(body) < target:
        result_pool = _result_claim_pool(all_records, abstract, concls)
        remaining = [r for r in result_pool if norm_space(r["text"]).lower() not in used_texts]
        remaining += [r for r in all_records if norm_space(r["text"]).lower() not in used_texts and r not in remaining]
        figs, tabs, _ = collect_visuals(extract, work)
        visuals = sorted(figs + tabs, key=lambda v: (-CONF_RANK.get(str(v.get("confidence", "high")).lower(), 0.5),
                                                      visual_page_order(v)))
        used_visuals = set()
        for s in body:
            if s.get("figure"):
                used_visuals.add(s["figure"].get("label"))
            if s.get("table"):
                used_visuals.add(s["table"].get("label"))
        extras = []
        for r in remaining:
            if len(body) + len(extras) >= target:
                break
            v = None
            for cand in visuals:
                if cand.get("label") in used_visuals:
                    continue
                if match_visual(clean_sentence(r["text"], lang), cand, cand.get("kind_label")) >= 2.5:
                    v = cand
                    used_visuals.add(cand.get("label"))
                    break
            extras.append(_extra_slide(r, lang, content_layout, work, result_pool, used_texts, visual=v))
        # insert extras before limitation/conclusion
        insert_at = len(body)
        for i, s in enumerate(body):
            if s.get("kind") in ("limitation", "conclusion"):
                insert_at = i
                break
        while len(body) < target and extras:
            body.insert(insert_at, extras.pop(0))
            insert_at += 1

    # final safety: if still short, split unused records (never invent text)
    if len(body) < target:
        result_pool = _result_claim_pool(all_records, abstract, concls)
        for r in result_pool:
            if len(body) >= target:
                break
            key = norm_space(r["text"]).lower()
            if key in used_texts:
                continue
            slide = _extra_slide(r, lang, content_layout, work, result_pool, used_texts)
            insert_at = len(body)
            for i, s in enumerate(body):
                if s.get("kind") in ("limitation", "conclusion"):
                    insert_at = i
                    break
            body.insert(insert_at, slide)

    if len(body) > target:
        body = body[:target]

    for i, s in enumerate(body, 1):
        s["id"] = "s%d" % i
        s.setdefault("notes", "")

    # Rewrite notes once the page order is fixed so each transition points at
    # the actual next page rather than a placeholder.
    for i, s in enumerate(body):
        kind = s.get("kind", "result")
        next_kind = body[i + 1].get("kind") if i + 1 < len(body) else None
        vis = s.get("figure") or s.get("table")
        entity = (vis or {}).get("label")
        nums = _fmt_numbers([s.get("title", ""), s.get("claim", "")] +
                            [b.get("text", "") for b in s.get("bullets", [])])
        nk = {"table": "table", "schematic": "result"}.get(next_kind, next_kind)
        s["notes"] = make_notes(kind, lang, s.get("source", ""), next_kind=nk, numbers=nums,
                                entity=entity, has_visual=bool(vis))
    meta = {
        "title": extract.get("title") or "Academic presentation",
        "subtitle": subtitle,
        "audience": constraints.get("audience") or "",
        "duration_min": constraints.get("duration_min"),
        "language": lang,
        "slide_count": len(body),
        "case_id": prepared.get("case_id") or inputs.get("case_id") or "unspecified",
        "template": (prepared.get("template") or {}).get("path") or "",
        "paper": (prepared.get("paper") or {}).get("path") or "",
        "uncertainty": list(dict.fromkeys(extract.get("extraction_limitations") or [])),
        "limitations": list(dict.fromkeys(extract.get("extraction_limitations") or [])),
    }
    return {"schema": "acadeck-plan/1.0", "meta": meta, "slides": body}
