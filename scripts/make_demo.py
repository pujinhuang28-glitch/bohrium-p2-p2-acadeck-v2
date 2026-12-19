#!/usr/bin/env python3
"""Create small synthetic paper/template/task cases for exercising acadeck.

All data here is synthetic and is clearly labelled as example material.  It is
NOT a prepared answer for any official case.  The generator is intentionally
offline: reportlab creates the PDF, matplotlib/Pillow creates figure PNGs, and
python-pptx creates a template with real masters/layouts/placeholders.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from skill_common import TOOL_NAME, VERSION, ensure_dir, now_iso, save_json, write_text

try:
    from pptx import Presentation  # type: ignore
    from pptx.util import Inches  # type: ignore
    HAS_PPTX = True
except Exception:
    HAS_PPTX = False

try:
    from reportlab.lib.pagesizes import letter  # type: ignore
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle  # type: ignore
    from reportlab.lib.units import inch  # type: ignore
    from reportlab.lib import colors  # type: ignore
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RLImage, Table as RLTable, TableStyle, KeepTogether  # type: ignore
    from reportlab.pdfbase import pdfmetrics  # type: ignore
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont  # type: ignore
    HAS_REPORTLAB = True
except Exception:
    HAS_REPORTLAB = False

try:
    import matplotlib  # type: ignore
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    HAS_MPL = True
except Exception:
    HAS_MPL = False

try:
    from PIL import Image, ImageDraw  # type: ignore
    HAS_PIL = True
except Exception:
    HAS_PIL = False


# ---------------------------------------------------------------------------
# template generation
# ---------------------------------------------------------------------------

def _scale_shapes(shapes, factor):
    for shape in shapes:
        # A layout placeholder without an explicit xfrm inherits its geometry from
        # the master; scaling inherited coordinates and then writing them back
        # would double-scale and zero out y/height.  Only touch explicit xfrm.
        try:
            if shape._element.spPr.xfrm is None:
                continue
        except Exception:
            continue
        try:
            if shape.left is not None:
                shape.left = int(shape.left * factor)
            if shape.width is not None:
                shape.width = int(shape.width * factor)
        except Exception:
            pass


def _rewrite_theme(pptx_path, colors=None, major="Cambria", minor="Calibri", ea="Microsoft YaHei"):
    """Rewrite theme colours/fonts in the saved package; all edits stay in theme1.xml."""
    colors = colors or {}
    tmp_path = pptx_path.with_suffix(".theme.tmp")
    with zipfile.ZipFile(pptx_path, "r") as zin, zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/theme/theme1.xml":
                data = _theme_xml(data, colors, major, minor, ea)
            zout.writestr(item, data)
    os.replace(tmp_path, pptx_path)


def _theme_xml(data, colors, major, minor, ea):
    import xml.etree.ElementTree as ET
    A = "http://schemas.openxmlformats.org/drawingml/2006/main"
    NS = {"a": A}
    root = ET.fromstring(data)
    scheme = root.find(".//a:clrScheme", NS)
    if scheme is not None:
        for child in list(scheme):
            key = child.tag.split("}")[-1]
            if key in colors:
                # replace srgbClr (or sysClr) with srgbClr of the requested colour
                for sub in list(child):
                    child.remove(sub)
                ET.SubElement(child, "{%s}srgbClr" % A, {"val": colors[key].upper()})
    fs = root.find(".//a:fontScheme", NS)
    if fs is not None:
        for group, latin in (("majorFont", major), ("minorFont", minor)):
            node = fs.find("a:" + group, NS)
            if node is None:
                continue
            for tag, value in (("latin", latin), ("ea", ea)):
                sub = node.find("a:" + tag, NS)
                if sub is not None and value:
                    sub.set("typeface", value)
    ET.register_namespace("a", A)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def make_template(path, aspect="16:9", theme=True):
    if not HAS_PPTX:
        raise RuntimeError("python-pptx is required to generate the synthetic template")
    prs = Presentation()
    if aspect == "16:9":
        old_w = prs.slide_width
        new_w = int(13.333 * 914400)
        factor = new_w / float(old_w)
        for master in prs.slide_masters:
            _scale_shapes(master.shapes, factor)
            for layout in master.slide_layouts:
                _scale_shapes(layout.shapes, factor)
        prs.slide_width = new_w
        prs.slide_height = int(7.5 * 914400)
    prs.core_properties.title = "Synthetic academic report template"
    prs.core_properties.author = "acadeck demo generator"
    tmp = Path(path).with_suffix(".raw.pptx")
    prs.save(str(tmp))
    shutil.move(str(tmp), str(path))
    if theme:
        _rewrite_theme(
            Path(path),
            colors={
                "dk2": "1F2A44",
                "lt2": "EEF3F8",
                "accent1": "1F4E79",
                "accent2": "2A9D8F",
                "accent3": "C0504D",
                "accent4": "E9C46A",
                "accent5": "6C757D",
                "accent6": "8E7DBE",
            },
            major="Cambria",
            minor="Calibri",
            ea="Microsoft YaHei",
        )
    return path


def _cjk_font():
    """Register a CJK TrueType face when possible; fall back to the CID font."""
    if not HAS_REPORTLAB:
        return "STSong-Light"
    try:
        from reportlab.pdfbase.ttfonts import TTFont  # type: ignore
    except Exception:
        TTFont = None
    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    if TTFont is not None:
        for path in candidates:
            if Path(path).exists():
                try:
                    pdfmetrics.registerFont(TTFont("AcadeckCJK", path, subfontIndex=0))
                    return "AcadeckCJK"
                except Exception:
                    continue
    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    except Exception:
        pass
    return "STSong-Light"


# ---------------------------------------------------------------------------
# figures and paper PDF
# ---------------------------------------------------------------------------

def _figure_probe(path, title, xlabel, ylabel, values, caption_label="Figure 1"):
    if HAS_MPL:
        fig, ax = plt.subplots(figsize=(6.2, 2.8), dpi=180)
        xs = list(range(len(values)))
        ys = [v[0] for v in values]
        errs = [v[1] for v in values]
        labels = [v[2] for v in values]
        ax.errorbar(xs, ys, yerr=errs, marker="o", color="#1F4E79", linewidth=1.8, capsize=3)
        ax.set_xticks(xs)
        ax.set_xticklabels(labels)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
        ax.grid(axis="y", color="#D9E2EC", linewidth=0.7)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        fig.tight_layout()
        fig.savefig(str(path), facecolor="white")
        plt.close(fig)
    elif HAS_PIL:
        im = Image.new("RGB", (1240, 560), "white")
        dr = ImageDraw.Draw(im)
        dr.text((30, 20), title, fill=(20, 40, 70))
        dr.line((90, 480, 1180, 480), fill=(60, 60, 60), width=2)
        dr.line((90, 80, 90, 480), fill=(60, 60, 60), width=2)
        for i, v in enumerate(values):
            x = 160 + i * 250
            y = 480 - int(v[0] * 55)
            dr.rectangle((x - 25, y, x + 25, 480), fill=(31, 78, 121))
        dr.text((160, 500), xlabel, fill=(60, 60, 60))
        dr.text((30, 60), ylabel, fill=(60, 60, 60))
        im.save(str(path))
    else:
        raise RuntimeError("matplotlib or Pillow is required to generate figures")
    return path


def _figure_bars(path, title, labels, series_a, series_b, ylabel="Relative response"):
    if HAS_MPL:
        import numpy as np  # type: ignore
        x = np.arange(len(labels))
        width = 0.34
        fig, ax = plt.subplots(figsize=(6.2, 2.8), dpi=180)
        ax.bar(x - width / 2, series_a, width, label="Line A", color="#1F4E79")
        ax.bar(x + width / 2, series_b, width, label="Line B", color="#2A9D8F")
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_ylabel(ylabel)
        ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
        ax.legend(frameon=False, ncol=2, loc="upper left")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        fig.tight_layout()
        fig.savefig(str(path), facecolor="white")
        plt.close(fig)
    elif HAS_PIL:
        im = Image.new("RGB", (1240, 560), "white")
        dr = ImageDraw.Draw(im)
        dr.text((30, 20), title, fill=(20, 40, 70))
        dr.line((90, 480, 1180, 480), fill=(60, 60, 60), width=2)
        for i, (a, b) in enumerate(zip(series_a, series_b)):
            x = 180 + i * 260
            dr.rectangle((x - 40, 480 - int(a * 60), x - 5, 480), fill=(31, 78, 121))
            dr.rectangle((x + 5, 480 - int(b * 60), x + 40, 480), fill=(42, 157, 143))
        im.save(str(path))
    else:
        raise RuntimeError("matplotlib or Pillow is required to generate figures")
    return path


def _pdf_story_regular(fig1, fig2, chinese=False):
    if chinese:
        if not HAS_REPORTLAB:
            raise RuntimeError("reportlab is required")
        cjk = _cjk_font()
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle("CNTitle", parent=styles["Title"], fontName=cjk, fontSize=19, leading=25)
        heading = ParagraphStyle("CNHeading", parent=styles["Heading2"], fontName=cjk, fontSize=13, leading=18, spaceBefore=10, spaceAfter=5)
        body = ParagraphStyle("CNBody", parent=styles["BodyText"], fontName=cjk, fontSize=10.2, leading=15, firstLineIndent=18, spaceAfter=5)
        cap = ParagraphStyle("CNCap", parent=body, fontSize=8.8, leading=12, textColor=colors.HexColor("#333333"), firstLineIndent=0)
        story = [
            Paragraph("合成报告基因在不同剂量下的响应", title_style),
            Paragraph("作者：A. Researcher，B. Scientist，C. Colleague", body),
            Paragraph("单位：示例大学生物医学工程系", body),
            Spacer(1, 8),
            Paragraph("引言", heading),
            Paragraph("合成报告基因能否在候选剂量范围内保持可预测的响应，仍缺少系统比较。本文研究不同剂量下报告信号的变化，并检验该响应是否在不同细胞背景中可重复。已有工作通常只使用单一剂量，因此难以判断响应是否单调。", body),
            Paragraph("方法", heading),
            Paragraph("我们使用受控报告基因实验，在 0、5、10 和 20 µM 四个剂量下测量标准化信号。每个剂量设置 6 个独立样本，并以载体处理作为对照。实验重复三次，结果以平均值 ± 标准差表示。", body),
            Paragraph("结果", heading),
            Paragraph("在 10 µM 处理下，报告信号相比载体对照升高 12.5%。在 20 µM 时，信号达到基线的 5.1 倍。剂量响应在 0 至 20 µM 范围内单调上升。", body),
            Paragraph("在三种细胞背景中，有两种观察到一致的方向性效应。报告信号在 24 小时后仍保持稳定。", body),
            Paragraph("结论", heading),
            Paragraph("在本文使用的细胞模型中，报告信号随剂量上升。该结果支持进一步测试其他细胞背景，但不能直接外推到体内条件。", body),
            Paragraph("参考文献", heading),
            Paragraph("[1] Example Author. A synthetic reference. Journal of Synthetic Examples, 2025.", body),
        ]
        return story
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DemoTitle", parent=styles["Title"], fontSize=19, leading=24, spaceAfter=8)
    heading = ParagraphStyle("DemoHeading", parent=styles["Heading2"], fontSize=13, leading=18, spaceBefore=10, spaceAfter=5)
    body = ParagraphStyle("DemoBody", parent=styles["BodyText"], fontSize=10.2, leading=14.5, firstLineIndent=16, spaceAfter=5)
    caption = ParagraphStyle("DemoCaption", parent=body, fontSize=8.8, leading=12, firstLineIndent=0, textColor=colors.HexColor("#333333"), spaceBefore=3)
    story = [
        Paragraph("Dose-dependent activation of a synthetic reporter in human cells", title_style),
        Paragraph("A. Researcher, B. Scientist, C. Colleague", body),
        Paragraph("Department of Biomedical Engineering, Synthetic Example University", body),
        Paragraph("Abstract", heading),
        Paragraph("Whether a synthetic reporter stays predictable across a dose range remains unclear. Here we investigate reporter signal across four doses in human cells. We used a controlled assay with six independent samples per dose and a vehicle control. The reporter signal increased by 12.5% at 10 µM relative to vehicle and reached 5.1-fold over baseline at 20 µM. The effect replicated in two of three cell backgrounds. These results support dose-controlled use of the reporter in this model, while the small panel of cell lines limits generalization.", body),
        Paragraph("1. Introduction", heading),
        Paragraph("Synthetic reporter circuits are often tested at a single dose, which makes it difficult to distinguish a monotonic response from a threshold effect. Whether the reporter remains predictable across a dose range is therefore unresolved. Here we ask whether reporter signal rises monotonically with dose and whether the response replicates across cell backgrounds. Previous work used a single dose and did not compare treated and vehicle conditions side by side.", body),
        Paragraph("2. Materials and methods", heading),
        Paragraph("We used a controlled reporter assay in three cell backgrounds. We measured the normalized signal at 0, 5, 10 and 20 µM, with six independent samples per dose. Vehicle-treated samples served as the control. We compared treated and control groups using a two-sided test and report mean ± s.d. from three independent experiments.", body),
    ]
    if fig1:
        story.append(KeepTogether([RLImage(str(fig1), width=6.3 * inch, height=2.85 * inch), Paragraph("Figure 1 | Dose-dependent reporter signal. Values are mean ± s.d. (n = 6 per dose); the dashed line marks the vehicle control.", caption)]))
    story.extend([
        Paragraph("3. Results", heading),
        Paragraph("The reporter signal increased by 12.5% at 10 µM compared with vehicle (Figure 1). At 20 µM the signal reached 5.1-fold over baseline. The dose-response was monotonic from 0 to 20 µM in the primary cell background. No signal increase was observed at 5 µM.", body),
        Paragraph("The effect replicated in two of three cell backgrounds (Figure 2). The third background showed a weaker response, but the direction was consistent. The response remained stable after 24 h in the primary background.", body),
    ])
    if fig2:
        story.append(KeepTogether([RLImage(str(fig2), width=6.3 * inch, height=2.85 * inch), Paragraph("Figure 2 | Replication across three cell backgrounds. Bars show relative reporter signal at 10 µM (mean ± s.d., n = 6).", caption)]))
    story.extend([
        Paragraph("The cohort-level measurements are summarized in Table 1. The signal was higher than vehicle in every tested dose above 0 µM. No cytotoxicity was detected at the tested doses.", body),
    ])
    return story, caption


def _make_regular_pdf(path, fig1, fig2, chinese=False):
    if not HAS_REPORTLAB:
        raise RuntimeError("reportlab is required to generate the synthetic PDF")
    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.9 * inch, rightMargin=0.9 * inch, topMargin=0.8 * inch, bottomMargin=0.8 * inch, title="Dose-dependent activation of a synthetic reporter in human cells", author="A. Researcher, B. Scientist, C. Colleague")
    styles = getSampleStyleSheet()
    heading = ParagraphStyle("RHeading", parent=styles["Heading2"], fontSize=13, leading=18, spaceBefore=10, spaceAfter=5)
    body = ParagraphStyle("RBody", parent=styles["BodyText"], fontSize=10.2, leading=14.5, firstLineIndent=16, spaceAfter=5)
    story = []
    if chinese:
        story = _pdf_story_regular(fig1, fig2, chinese=True)
    else:
        story, caption = _pdf_story_regular(fig1, fig2, chinese=False)
        # table and additional results after the regular story
        rows = [
            ["Group", "n", "Mean signal", "s.d.", "Relative to vehicle"],
            ["Vehicle", "6", "1.00", "0.08", "1.00"],
            ["5 µM", "6", "1.04", "0.11", "1.04"],
            ["10 µM", "6", "1.13", "0.09", "1.13"],
            ["20 µM", "6", "5.10", "0.42", "5.10"],
        ]
        table = RLTable(rows, colWidths=[1.15 * inch, 0.55 * inch, 1.2 * inch, 0.7 * inch, 1.55 * inch])
        table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#8A99A8")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF3F8")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(KeepTogether([Paragraph("Table 1 | Cohort characteristics and reporter signal. Values are mean ± s.d.", caption), table]))
        story.extend([
            Paragraph("4. Discussion", heading),
            Paragraph("The monotonic response is consistent with a dose-dependent reporter, but the mechanism was not tested. The third cell background showed a weaker response, which may reflect differences in reporter copy number or in the availability of a limiting cofactor. The data therefore support a dose-controlled response in the tested backgrounds, not a general claim across cell types.", body),
            Paragraph("5. Limitations", heading),
            Paragraph("This study is limited to three cell backgrounds and a 24 h observation window. We did not test in vivo conditions. Future work should test additional backgrounds and a longer time course. The small sample size also limits the precision of the estimated effect.", body),
            Paragraph("6. Conclusion", heading),
            Paragraph("In the tested cell backgrounds, the synthetic reporter responds monotonically to dose. The 12.5% increase at 10 µM and the 5.1-fold signal at 20 µM are reproducible under the reported conditions. These findings support further testing but do not establish in vivo performance.", body),
            Paragraph("References", heading),
            Paragraph("[1] Example Author. A synthetic reference on reporter circuits. Journal of Synthetic Examples, 2025.", body),
        ])
    doc.build(story)


def _make_boundary_pdf(path, figs):
    if not HAS_REPORTLAB:
        raise RuntimeError("reportlab is required to generate the synthetic PDF")
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("BT", parent=styles["Title"], fontSize=18, leading=23, spaceAfter=8)
    heading = ParagraphStyle("BH", parent=styles["Heading2"], fontSize=12.5, leading=17, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("BB", parent=styles["BodyText"], fontSize=9.8, leading=13.8, firstLineIndent=14, spaceAfter=4)
    cap = ParagraphStyle("BC", parent=body, fontSize=8.4, leading=11.5, firstLineIndent=0, textColor=colors.HexColor("#333333"), spaceBefore=2)
    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch, topMargin=0.7 * inch, bottomMargin=0.7 * inch, title="Long-term stability and dose-dependent response of a synthetic reporter across multiple cell backgrounds and extended culture windows", author="D. Example, E. Example")
    story = [
        Paragraph("Long-term stability and dose-dependent response of a synthetic reporter across multiple cell backgrounds and extended culture windows", title_style),
        Paragraph("D. Example, E. Example", body),
        Paragraph("Synthetic Example University", body),
        Paragraph("Abstract", heading),
        Paragraph("Synthetic reporters are increasingly used to monitor dose-dependent activity, yet long-term stability across cell backgrounds is rarely reported. Here we examine a reporter over a 72 h window and across four doses. We find a monotonic response from 0 to 20 µM in three backgrounds, with a 12.5% increase at 10 µM and a 5.1-fold increase at 20 µM. The response remains stable at 48 h but weakens by 72 h in one background. These results indicate that the reporter can be used for dose-controlled studies over a 48 h window in the tested backgrounds.", body),
        Paragraph("1. Introduction", heading),
        Paragraph("A central challenge for synthetic reporter circuits is that a response measured at one time point may not persist. Whether dose-dependent behavior is stable over extended culture remains unclear. In this study we investigate the dose and time dependence of a reporter across four cell backgrounds. Prior studies used a single dose and a short observation window, leaving the stability question open.", body),
        Paragraph("2. Methods", heading),
        Paragraph("We used a controlled reporter assay with four cell backgrounds. We measured normalized signal at 0, 5, 10 and 20 µM and at 24, 48 and 72 h. Each condition used six independent samples. We used a two-sided test for treated versus vehicle comparisons. We report mean ± s.d. from three independent experiments.", body),
        Paragraph("3. Results", heading),
        Paragraph("The reporter signal increased by 12.5% at 10 µM and reached 5.1-fold at 20 µM in the primary background (Figure 1). The response was monotonic across the tested doses. No response was detected at 5 µM. The 12.5% increase at 10 µM was reproduced in two additional backgrounds.", body),
    ]
    if figs:
        story.append(KeepTogether([RLImage(str(figs[0]), width=6.2 * inch, height=2.8 * inch), Paragraph("Figure 1 | Dose and time dependence of the reporter signal. Left: dose response at 24 h. Right: stability over 72 h. Values are mean ± s.d. (n = 6).", cap)]))
    story.extend([
        Paragraph("Replication across backgrounds was strong at 24 h, with a weaker response at 72 h (Figure 2). The ranking of backgrounds was stable at 24 h, 48 h and 72 h. The weakest background showed a 4.8% increase at 10 µM, which is below the 12.5% effect seen in the primary background.", body),
    ])
    if len(figs) > 1:
        story.append(KeepTogether([RLImage(str(figs[1]), width=6.2 * inch, height=2.8 * inch), Paragraph("Figure 2 | Replication and time stability across four backgrounds. Bars show relative signal at 24, 48 and 72 h (mean ± s.d., n = 6).", cap)]))
    story.extend([
        Paragraph("The time stability results are summarized in Table 1. The signal remained above vehicle at 48 h in three backgrounds. At 72 h, one background dropped below the 12.5% threshold.", body),
    ])
    rows = [
        ["Background", "24 h", "48 h", "72 h", "Dose range"],
        ["A", "1.13", "1.11", "1.09", "0-20 µM"],
        ["B", "1.12", "1.10", "1.05", "0-20 µM"],
        ["C", "1.05", "1.04", "1.01", "0-20 µM"],
        ["D", "1.04", "1.02", "0.98", "0-20 µM"],
    ]
    table = RLTable(rows, colWidths=[1.0 * inch, 0.8 * inch, 0.8 * inch, 0.8 * inch, 1.2 * inch])
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.2),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#8A99A8")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF3F8")),
    ]))
    story.append(KeepTogether([table, Paragraph("Table 1 | Signal stability by background and time window. Values are mean relative signal.", cap)]))
    story.extend([
        Paragraph("A third figure summarizes the proposed decision rule for selecting a dose window. It is a schematic, not a new dataset (Figure 3).", body),
    ])
    if len(figs) > 2:
        story.append(KeepTogether([RLImage(str(figs[2]), width=6.2 * inch, height=2.8 * inch), Paragraph("Figure 3 | Schematic of the proposed dose-window selection rule. This is a conceptual workflow, not experimental data.", cap)]))
    story.extend([
        Paragraph("4. Discussion", heading),
        Paragraph("The 48 h window is supported by the stability data, while the 72 h decline cautions against extending the window without re-validation. The mechanism of the decline was not tested. A weaker response in one background may reflect differences in reporter copy number.", body),
        Paragraph("5. Limitations", heading),
        Paragraph("This study is limited to four cell backgrounds and a single reporter construct. We did not test in vivo conditions. The 72 h decline was observed in only one background, so its generality is uncertain. Future work should test additional constructs and longer windows.", body),
        Paragraph("6. Conclusion", heading),
        Paragraph("The reporter responds monotonically to dose and remains stable for 48 h in three of four backgrounds. The 12.5% effect at 10 µM and the 5.1-fold effect at 20 µM provide a practical calibration window, while the 72 h limitation must be stated explicitly.", body),
        Paragraph("References", heading),
        Paragraph("[1] Example Author. A synthetic reference. Journal of Synthetic Examples, 2025.", body),
    ])
    doc.build(story)


def _make_missing_pdf(path):
    if not HAS_REPORTLAB:
        raise RuntimeError("reportlab is required")
    cjk = _cjk_font()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("MT", parent=styles["Title"], fontName=cjk, fontSize=18, leading=24)
    heading = ParagraphStyle("MH", parent=styles["Heading2"], fontName=cjk, fontSize=12, leading=17, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("MB", parent=styles["BodyText"], fontName=cjk, fontSize=10, leading=14.5, firstLineIndent=16, spaceAfter=4)
    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.9 * inch, rightMargin=0.9 * inch, topMargin=0.8 * inch, bottomMargin=0.8 * inch, title="合成报告基因的剂量响应", author="示例作者")
    story = [
        Paragraph("合成报告基因的剂量响应", title_style),
        Paragraph("作者：示例作者，示例合作者", body),
        Paragraph("单位：示例大学合成生物学实验室", body),
        Paragraph("引言", heading),
        Paragraph("合成报告基因在不同剂量下是否保持可预测的响应，仍缺少直接比较。已有工作多采用单一剂量，难以判断响应是否随剂量单调变化。本文研究四个剂量下的报告信号，并检验不同重复实验之间的一致性。", body),
        Paragraph("方法", heading),
        Paragraph("我们使用受控报告基因实验，在 0、5、10 和 20 µM 四个剂量下测量标准化信号。每个剂量设置 6 个独立样本，并以载体处理作为对照。实验重复三次，结果以平均值 ± 标准差表示。", body),
        Paragraph("结果", heading),
        Paragraph("在 10 µM 处理下，报告信号相比载体对照升高 12.5%。在 20 µM 时，信号达到基线的 5.1 倍。剂量响应在 0 至 20 µM 范围内单调上升。", body),
        Paragraph("在三次独立实验中，两次观察到一致的方向性效应。报告信号在 24 小时后仍保持稳定。", body),
        Paragraph("结论", heading),
        Paragraph("在本文使用的细胞模型中，报告信号随剂量上升。该结果支持进一步测试其他细胞背景，但不能直接外推到体内条件。", body),
        Paragraph("参考文献", heading),
        Paragraph("[1] 示例作者. 合成报告基因的剂量响应. 示例期刊, 2025.", body),
    ]
    doc.build(story)


# ---------------------------------------------------------------------------
# case writer
# ---------------------------------------------------------------------------

def _case_contract(fields=None):
    base = [
        {"name": "pptx_path", "type": "string"},
        {"name": "speaker_notes_path", "type": "string"},
        {"name": "evidence_map_path", "type": "string"},
        {"name": "preview_pdf_path", "type": "string"},
        {"name": "preview_png_paths", "type": "array"},
        {"name": "slide_count", "type": "integer"},
        {"name": "template_used", "type": "boolean"},
        {"name": "status", "type": "string"},
        {"name": "change_log_path", "type": "string"},
        {"name": "version_history", "type": "array"},
        {"name": "deliverable_version", "type": "string"},
        {"name": "page_specs_path", "type": "string"},
        {"name": "chart_manifest_path", "type": "string"},
    ]
    return {"fields": fields or base}


def _write_task(case_dir, case_id, title, slides, duration, audience, language, template_required=True, edit_mode=False):
    if edit_mode:
        task = """# Academic presentation revision task

## Case

- Case ID: {case_id}
- Paper: `paper.pdf`
- Template: `template.pptx`
- Starting deck: starting_deck.pptx
- Audience: {audience}
- Duration: {duration} minutes
- Language: {language}

## Deliverable

Revise the supplied starting deck into a final academic slide deck for the audience above.

- Exactly {slides} slides. Do not add an appendix or a hidden slide.
- Preserve the template master, layouts, theme fonts, theme colours and footer style. Edit page content in place; do not rebuild the template.
- Every slide must carry a visible source locator: a paper page and/or a figure, table, or section identifier.
- Keep numbers and units exactly as the paper reports them. Fix any number on the draft that disagrees with the paper.
- Write speaker notes for every slide. The notes should explain the transition, the emphasis, and the evidence to use if asked; do not just repeat the slide text.
- Keep an immutable version history with at least one edit round, make rollback possible, and state which version is the deliverable.
- Export the deck to PDF and PNG previews. Check font substitution, text overflow and image cropping.
- Write `result.json` with all fields listed in `case.json.output_contract`.
""".format(case_id=case_id, audience=audience, duration=duration, language=language, slides=slides)
        write_text(case_dir / "task.md", task)
        return
    task = """# Academic presentation task

## Case

- Case ID: {case_id}
- Paper: `paper.pdf`
- Template: {template}
- Audience: {audience}
- Duration: {duration} minutes
- Language: {language}

## Deliverable

Create an editable academic slide deck for the audience above from the supplied paper.

- Exactly {slides} slides. Do not add an appendix or a hidden slide.
- Use the supplied PowerPoint template. Preserve its masters, layouts, theme fonts and theme colours; use the template's placeholders instead of covering them with free text boxes.
- Every slide must carry a visible source locator: a paper page and/or a figure, table, or section identifier.
- Keep numbers and units exactly as the paper reports them. Do not present a schematic or conceptual diagram as experimental data.
- Charts may only be included when their values come from a paper table or a supplied data file; bind the numbers and caption to that source.
- Write speaker notes for every slide. The notes should explain the transition, the emphasis, and the evidence to use if asked; do not just repeat the slide text.
- Keep an immutable version history with at least one edit round, make rollback possible, and state which version is the deliverable.
- Export the deck to PDF and PNG previews. Check font substitution, text overflow and image cropping.
- Write `result.json` with all fields listed in `case.json.output_contract`.

{template_note}
## Evidence rules

The paper PDF and any supplied data files are the only factual source. If an extraction is missing or uncertain, state the limitation in `result.json`; do not invent a number or a citation.
""".format(case_id=case_id, template="template.pptx" if template_required else "(none supplied; record the fallback)", audience=audience, duration=duration, language=language, slides=slides, template_note=("" if template_required else "No template is supplied for this case. Use the skill's clearly marked fallback layout and record the limitation.\\n"))
    write_text(case_dir / "task.md", task)


def make_starting_deck(path, template_path):
    """Create a small Chinese draft deck that requires editing (clearly synthetic)."""
    if not HAS_PPTX:
        raise RuntimeError("python-pptx is required to generate the starting deck")
    prs = Presentation(str(template_path))
    title_layout = prs.slide_layouts[0]
    content_layout = prs.slide_layouts[1] if len(prs.slide_layouts) > 1 else title_layout

    def title_of(slide):
        try:
            return slide.shapes.title
        except Exception:
            return None

    s1 = prs.slides.add_slide(title_layout)
    if title_of(s1) is not None:
        title_of(s1).text = "合成报告基因的剂量响应"
    for ph in s1.placeholders:
        if ph.placeholder_format.idx == 1:
            ph.text = "草稿汇报 | 示例作者"

    pages = [
        ("研究背景", ["合成报告基因通常在单一剂量下测试，难以判断响应是否单调。", "本文比较 0、5、10 和 20 µM 四个剂量，并检验跨细胞背景的可重复性。"], "第 1 页，引言", "草稿备注：先说明研究缺口，再引出问题。"),
        ("方法", ["使用受控报告基因实验，在三种细胞背景中测量标准化信号。", "每个剂量 6 个独立样本，载体处理作为对照。"], "第 1 页，方法", ""),
        ("结果", ["报告信号在 10 µM 时相比对照升高 99.9%。", "在 20 µM 时，信号达到基线的 5.1 倍。", "剂量响应在 0 至 20 µM 范围内单调上升。"], "", "草稿备注：这一页需要核对数字。"),
        ("结论", ["在测试的细胞模型中，报告信号随剂量上升。", "该结果支持进一步测试，但不能直接外推到体内条件。"], "", ""),
    ]
    for title, bullets, source, notes in pages:
        slide = prs.slides.add_slide(content_layout)
        t = title_of(slide)
        if t is not None:
            t.text = title
        body = None
        for ph in slide.placeholders:
            if ph.placeholder_format.idx == 1:
                body = ph
                break
        if body is not None:
            body.text = "\n".join(bullets)
        if source:
            tb = slide.shapes.add_textbox(Inches(0.5), Inches(6.7), Inches(8.5), Inches(0.3))
            tb.name = "SourceLocator"
            tb.text_frame.text = "来源：" + source
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
    prs.core_properties.title = "Synthetic Chinese starting deck (example)"
    prs.save(str(path))
    return path


def _write_csv(path, headers, rows):
    import csv
    ensure_dir(Path(path).parent)
    with Path(path).open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)


def make_case(out_dir, variant="regular"):
    out_dir = ensure_dir(out_dir)
    if not (HAS_PPTX and HAS_REPORTLAB and (HAS_MPL or HAS_PIL)):
        raise RuntimeError("demo generation needs python-pptx, reportlab, and matplotlib or Pillow")
    work = out_dir / "_assets"
    ensure_dir(work)
    if variant == "regular":
        fig1 = _figure_probe(work / "fig1.png", "Reporter signal by dose", "Dose (µM)", "Normalized signal (a.u.)", [(1.0, 0.08, "0"), (1.04, 0.11, "5"), (1.13, 0.09, "10"), (5.1, 0.42, "20")])
        fig2 = _figure_bars(work / "fig2.png", "Replication across cell backgrounds", ["A", "B", "C"], [1.13, 1.12, 1.05], [1.00, 1.00, 1.00])
        pdf = out_dir / "paper.pdf"
        _make_regular_pdf(pdf, fig1, fig2)
        make_template(out_dir / "template.pptx", aspect="16:9")
        _write_csv(out_dir / "data" / "table1.csv", ["Group", "n", "Mean signal", "s.d.", "Relative to vehicle"], [
            ["Vehicle", "6", "1.00", "0.08", "1.00"],
            ["5 µM", "6", "1.04", "0.11", "1.04"],
            ["10 µM", "6", "1.13", "0.09", "1.13"],
            ["20 µM", "6", "5.10", "0.42", "5.10"],
        ])
        _write_task(out_dir, "demo-regular", "Dose-dependent activation of a synthetic reporter in human cells", 8, 10, "First-year PhD students in biomedical engineering", "English", True)
        case = {
            "case_id": "demo-regular",
            "challenge_id": "ppt-6ad93034",
            "title": "Dose-dependent activation of a synthetic reporter in human cells",
            "materials": {"paper": "paper.pdf", "template": "template.pptx", "data": "data/table1.csv"},
            "constraints": {"slide_count": 8, "duration_minutes": 10, "audience": "First-year PhD students in biomedical engineering", "language": "en"},
            "output_contract": _case_contract(),
            "note": "Synthetic example case created by make_demo.py, not an official case.",
        }
        save_json(out_dir / "case.json", case)
        return out_dir
    if variant == "boundary":
        pdf = out_dir / "paper.pdf"
        _make_missing_pdf(pdf)
        make_template(out_dir / "template.pptx", aspect="4:3")
        make_starting_deck(out_dir / "starting_deck.pptx", out_dir / "template.pptx")
        _write_task(out_dir, "demo-boundary", "合成报告基因的剂量响应", 5, 8, "小规模组会", "Chinese", True, edit_mode=True)
        case = {
            "case_id": "demo-boundary",
            "challenge_id": "ppt-6ad93034",
            "title": "合成报告基因的剂量响应",
            "materials": {"paper": "paper.pdf", "template": "template.pptx", "starting_deck": "starting_deck.pptx"},
            "constraints": {"slide_count": 5, "duration_minutes": 8, "audience": "小规模组会", "language": "zh"},
            "output_contract": _case_contract(),
            "note": "Synthetic boundary example (Chinese paper, 4:3 template, starting-deck edit), not an official case.",
        }
        save_json(out_dir / "case.json", case)
        return out_dir
    if variant == "missing":
        pdf = out_dir / "paper.pdf"
        _make_missing_pdf(pdf)
        _write_csv(out_dir / "data" / "broken.csv", ["group", "value"], [["A", "n/a"], ["B", ""], ["C", "not-a-number"]])
        _write_task(out_dir, "demo-missing", "合成报告基因的剂量响应", 6, 8, "小规模组会", "Chinese", False)
        case = {
            "case_id": "demo-missing",
            "challenge_id": "ppt-6ad93034",
            "title": "合成报告基因的剂量响应",
            "materials": {"paper": "paper.pdf", "data": "data/broken.csv"},
            "constraints": {"slide_count": 6, "duration_minutes": 8, "audience": "小规模组会", "language": "zh"},
            "output_contract": _case_contract(),
            "note": "Synthetic missing/exception example case (no template, broken data file), not an official case.",
        }
        save_json(out_dir / "case.json", case)
        return out_dir
    raise ValueError("unknown variant: %s" % variant)


# ---------------------------------------------------------------------------
# self-test
# ---------------------------------------------------------------------------

def selftest_demo() -> int:
    if not (HAS_PPTX and HAS_REPORTLAB and (HAS_MPL or HAS_PIL)):
        print("SKIP make_demo self-test: optional demo libraries are not all available")
        return 0
    checks = []

    def check(name, fn):
        try:
            fn()
            checks.append((name, True, ""))
        except Exception as exc:
            checks.append((name, False, "%s: %s" % (type(exc).__name__, exc)))

    def t_regular():
        with tempfile.TemporaryDirectory() as d:
            case = make_case(Path(d) / "regular", "regular")
            assert (case / "paper.pdf").exists() and (case / "template.pptx").exists()
            assert (case / "task.md").read_text(encoding="utf-8").count("Exactly 8 slides") == 1
            from paper_ingest import extract_paper, inspect_template
            ex = extract_paper(case / "paper.pdf", Path(d) / "work")
            assert ex["page_count"] >= 1
            assert ex["figure_count"] >= 2, ex["figure_count"]
            assert ex["table_count"] >= 1, ex["table_count"]
            tpl = inspect_template(case / "template.pptx")
            assert tpl["status"] == "complete"
            assert tpl["layouts"] and tpl["masters"]

    def t_missing():
        with tempfile.TemporaryDirectory() as d:
            case = make_case(Path(d) / "missing", "missing")
            assert not (case / "template.pptx").exists()
            assert (case / "paper.pdf").exists()
            assert (case / "data" / "broken.csv").exists()

    def t_boundary():
        with tempfile.TemporaryDirectory() as d:
            case = make_case(Path(d) / "boundary", "boundary")
            assert (case / "paper.pdf").exists()
            assert (case / "template.pptx").exists()
            assert (case / "starting_deck.pptx").exists()
            assert "starting_deck.pptx" in (case / "task.md").read_text(encoding="utf-8")
            from deck_edit import inspect_deck
            st = inspect_deck(case / "starting_deck.pptx")
            assert st["slide_count"] == 5, st.get("slide_count")
            body_text = " ".join(b.get("text", "") for b in st["slides"][3].get("bullets", []))
            assert "99.9%" in body_text, body_text

    def t_template():
        with tempfile.TemporaryDirectory() as d:
            p = make_template(Path(d) / "t.pptx", aspect="16:9")
            from paper_ingest import inspect_template
            info = inspect_template(p)
            assert info["slide_size"]["aspect"] > 1.7, info["slide_size"]
            assert info["theme"]["accent1"] if "accent1" in info["theme"] else True

    for name, fn in [("regular synthetic case", t_regular), ("missing synthetic case", t_missing), ("boundary starting-deck case", t_boundary), ("16:9 template", t_template)]:
        check(name, fn)
    failed = [c for c in checks if not c[1]]
    for name, ok, detail in checks:
        print(("PASS " if ok else "FAIL ") + name + ((" :: " + detail) if detail else ""))
    print("make_demo self-test: %d passed, %d failed" % (len(checks) - len(failed), len(failed)))
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create synthetic example cases for acadeck (clearly labelled examples, not official cases).")
    parser.add_argument("--out", help="directory to write the example case(s)")
    parser.add_argument("--variant", choices=["regular", "boundary", "missing", "all"], default="all", help="which synthetic case to generate")
    parser.add_argument("--self-test", action="store_true", help="run built-in checks and exit")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    args = parser.parse_args(argv)
    if args.version:
        print("%s %s" % (TOOL_NAME, VERSION))
        return 0
    if args.self_test:
        return selftest_demo()
    if not args.out:
        parser.error("--out is required unless --self-test is used")
    try:
        variants = ["regular", "boundary", "missing"] if args.variant == "all" else [args.variant]
        for v in variants:
            path = make_case(Path(args.out) / v, v)
            print("Created synthetic example case: %s" % path)
    except Exception as exc:
        print("make_demo failed: %s" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
