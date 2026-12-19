---
name: acadeck
description: "生成并编辑可核验的学术演示稿（.pptx）：论文 PDF/研究材料 + 真实 PowerPoint 模板（可选择稿 starting deck）→ 可编辑 .pptx、逐页讲稿、页级证据映射、原生数据绑定图表、不可变版本历史与回退、逐页 diff、版本化交付版、真实 PDF/PNG 预览和 result.json。触发条件：任务给出论文 PDF、模板 .pptx/.potx、task.md/case.json，或给出需要修改的 starting deck，要求产出可编辑 PPT、讲稿/备注、来源定位、图表插入、编辑迭代、版本/回退、导出检查或 result.json；也适用于“论文转学术 PPT / 学术汇报 / 修改 PPT / 编辑幻灯片 / 模板保留 / 图表数据绑定 / 版本对比 / 回退上一版 / 导出 PDF 检查”等说法。不适用于论文精读综述、科研绘图美化、纯 HTML 幻灯片或 PowerPoint 软件本身开发。"
---

# acadeck：学术 PPT 生成 + 模板保留的逐页编辑

触发条件：任务给出论文 PDF/文本、模板 `.pptx/.potx`、`task.md`/`case.json`（可带 `starting_deck.pptx`），要求产出或修改学术汇报 PPT、讲稿/备注、来源定位、图表、版本/回退、导出检查或 `result.json`。

论文 + 模板（+ 初稿）→ 能打开、能编辑、每页可回查、改一页不碰坏其他页的学术汇报稿：
`.pptx` + 讲稿 + 证据映射 + 原生图表 + 版本/回退/逐页 diff + PDF/PNG 预览 + `result.json`。全程离线。

## 默认路径（两条命令）

```bash
# 1) 生成：prepare + 质量 plan + build + 渲染/审计 + result.json，一条命令
python /skills/weekly-skill/scripts/acadeck.py build --input /input --work /app/work --out /app/output

# 2) 有编辑任务（starting deck，或 task.md/case.json 给了修改指令）时：
python /skills/weekly-skill/scripts/acadeck.py edit --work /app/work --out /app/output
```

- `build --input` 自动判断 `mode`：`generate` 走“论文→质量 plan→build→finalize”；若发现 `starting_deck`（`mode=edit`），把初稿登记为 `v0` 并 `finalize`，不重建初稿。接着用 `edit` 一条命令应用 `/input` 里的修改指令，并自动 `finalize`。
- `edit` 不传 `--ops` 时会从 `/input/task.md`、`/input/case.json` 读取修改指令（结构化 ops/逐页字段/中英文自然语言），生成 ops 并执行；识别不出就用保守 ops（补来源/讲稿、改通用标题、修数字、压缩要点、换图），把局限写进 `result.json.edit_generation.limitations`。
- 已有显式 ops 时仍可用：`edit --ops /app/work/edits.r1.json --work /app/work --out /app/output --finalize`。

## 看什么（先看这三处）

1. **`/app/output/result.json` 的 `status`**：`complete` 可交付；`partial` 有显式限制（看 `limitations` 与 `qa.issues`）；`failed` 没有可用产物。同时看 `deliverable_version`、`versioning`、`edit_generation`。
2. **`/app/output/qa_report.json`**：`qa.checks` 覆盖 `numeric`（数字是否在论文/引用页）、`sources`（来源页码/图表编号）、`notes`、`charts`、`images`、`fonts`、`spatial`（溢出）、`template`（母版/版式/主题哈希）；`qa.issues` 列出每条 error/warning。
3. **`limitations` / `uncertainty`**：缺模板、缺图、图表跳过、字体替换、渲染不可用、自动 ops 无法解析的指令都在这里；不要手改 `result.json` 隐藏问题。

## 质量 plan 默认值（评测 Agent 无需手改）

- 标题 = 主张句，≤ 90 字符，去掉 “Here we investigate… / We compared … using …” 等套话；
- 每条 bullet ≤ 4 条、英文 ≤ 16 词 / 中文 ≤ 30 字，保留数字与单位；
- 按 claim 与图注/正文词汇重叠自动选图（high confidence 优先；每页 ≤ 1 图；表格页用 `table`；方法页可用 `schematic` 并标注“示意图（非数据）”）；选不中就不放图；
- 讲稿每页 2–4 句：说什么、数字怎么解释、指哪条证据、如何转场；不复述标题；
- 每页 `source` 可见且可回查（例如 `p. 2, Results; p. 1, Figure 1` / `第 1 页，结果`）。

字段表、图表/表格/图片写法见 `references/plan.md`。

## 编辑 ops 与版本

- 完整 op 表、`slide`/`slide_id` 规则、自动指令解析格式见 `references/ops.md`。
- 每轮原子提交：任一 op 或隔离校验失败，当前 `deck.pptx` 与版本不变；失败写入 `work/edit_attempts.jsonl`。
- 每次 `build`/`edit`/`rollback` 写不可变快照 `output/versions/<v>/`（含 `deck.pptx`、`meta.json`、`diff.json/.md`）；`versions/index.json` 记录 `current`/`deliverable`/`parent`/`sha256`。
- 编辑隔离：同位置未改动页的 slide XML/rels/notes 与母版/版式/主题逐字节取自基线；改动页页脚不变；结果在 `meta.isolation` 与 `change_log.md`。
- 回退：`rollback --to v1 --work /app/work --out /app/output` **新建**一个版本复制 v1；之后重新 `finalize` 指定交付版。

常用可选命令（全部 flag 与 `--help` 一致）：

```bash
python /skills/weekly-skill/scripts/acadeck.py history --out /app/output
python /skills/weekly-skill/scripts/acadeck.py diff --from v1 --to v2 --out /app/output --out-file /app/work/diff_v1_v2.md
python /skills/weekly-skill/scripts/acadeck.py rollback --to v1 --work /app/work --out /app/output
python /skills/weekly-skill/scripts/acadeck.py finalize --work /app/work --out /app/output --deliverable v2
python /skills/weekly-skill/scripts/acadeck.py prepare --input /input --work /app/work --out /app/output
python /skills/weekly-skill/scripts/acadeck.py plan --work /app/work --slides 8 --out /app/work/deck.plan.json --force
python /skills/weekly-skill/scripts/acadeck.py build --plan /app/work/deck.plan.json --work /app/work --out /app/output
```

## `finalize` 产出

`deck.pptx`、`preview.pdf`、`preview/slide-*.png`、`result.json`、`qa_report.json`、`render_report.json`、`speaker_notes.md`、`evidence_map.csv/.md/.json`、`page_specs.json/.md`、`outline.json`、`build_manifest.json`、`chart_manifest.json`、`source_manifest.json`、`version_history.json`、`change_log.md`、`deliverable.json`、`run_log.jsonl`、`versions/`。

## 硬规则

- **模板**：只读母版/版式/主题/页脚；构建和编辑后逐字节审计。不要手改 `.pptx` XML 绕开工具。
- **证据**：数字/单位与论文原值一致；图注编号与图中编号一致；表格逐格来自论文；图片只能来自论文裁剪或输入图片文件；缺图/缺数据就跳过并报告，不放占位图、不画假曲线。
- **图表**：只用原生可编辑图表，数值必须来自 `data_file` 或论文表格原值；`chart_checks` 会核对数据文件/论文、图注、单位、数据标签。
- **字体**：不覆盖模板字族/颜色；文字放不下时只下调字号并记录；字体缺失导致替换只在 `qa`/`limitations` 如实说明。
- **导出**：`finalize` 用 LibreOffice 导出 PDF 并回读检查文字完整、溢出、图片裁切/变形、字体替换；没有 LibreOffice 不伪造 PDF（`status=partial`）。

## 依赖与降级

- 必需：Python 3.10+、`python-pptx`（缺失时 `build`/`edit` 明确报错退出 1）。
- 推荐：`PyMuPDF`、`Pillow`、`pypdf`/`pdftotext`、`LibreOffice`、`pdftoppm`、`fc-list`。
- 无模板：使用明确标记的兜底版式并 `status=partial`；无 LibreOffice：不生成 PDF/PNG，`status=partial`；坏数据/缺图：跳过并写入 warning/limitations。

## 自检

```bash
python /skills/weekly-skill/scripts/acadeck.py --self-test
python /skills/weekly-skill/scripts/skill_common.py --self-test
python /skills/weekly-skill/scripts/paper_ingest.py --self-test
python /skills/weekly-skill/scripts/deck_build.py --self-test
python /skills/weekly-skill/scripts/chart_util.py --self-test
python /skills/weekly-skill/scripts/deck_edit.py --self-test
python /skills/weekly-skill/scripts/render_check.py --self-test
python /skills/weekly-skill/scripts/make_demo.py --self-test
```

示例与接口示例见 `examples/README.md`、`examples/sample_plan.json`、`examples/sample_edits.json`；环境与限制见 `README.md`。
