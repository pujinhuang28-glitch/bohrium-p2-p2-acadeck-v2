# acadeck

生成并编辑**可核验、模板保留、可回退**的学术演示稿：论文 + 真实 PowerPoint 模板（可选初稿）→ 可编辑 `.pptx`、逐页讲稿、页级证据映射、原生数据绑定图表、版本历史与逐页 diff、真实 PDF/PNG 预览和 `result.json`。

- 版本：2.0.0（脚本 `--version`）
- 入口：`SKILL.md`
- 运行方式：离线，不调用外部 API
- 平台路径：`/input` → `/app/work` → `/app/output`；Skill 安装在 `/skills/weekly-skill`

## 解决什么问题

学术汇报稿的常见失败集中在“生成容易、改坏也容易”：

- 把论文段落整段贴进文本框，页面被压满，主线丢失；
- 关键数字抄错、单位/精度改变，图注编号和图上标注对不上；
- 图表位置放占位图或凭空画一条曲线；
- 套模板时覆盖母版字体、配色、页脚；
- 改一页时顺手改坏母版和后面所有页；
- 多轮修改后回不到上一版，也说不清哪版是交付版；
- 导出 PDF 后字体被替换、文字溢出、图片被裁。

`acadeck` 把“生成 → 逐页编辑 → 版本/回退 → 模板与证据审计 → 导出回读”做成可复跑的命令行流程。每一步都落盘证据，失败不会被静默吞掉。

## 目录

```text
SKILL.md                  Agent 入口与默认路径（< 8 KB）
README.md                 本文件
SUBMISSION.md             本次提交说明（好任务/好作品/好效果 + 评分维度 + 基线对照）
references/
  plan.md                 plan 字段表、图/表/图表写法、自动规划规则与手改检查单
  ops.md                  ops 表、自动指令解析格式、版本/回退/逐页 diff
examples/
  README.md               合成示例的跑法与示意输出
  sample_plan.json        8 页示例 plan（合成数据，example: true）
  sample_edits.json       一轮示例 ops（合成数据，example: true）
scripts/
  acadeck.py              主 CLI：prepare / plan / build / edit / rollback / history / diff / finalize
  plan_quality.py         交付质量 plan 自动规划：主张标题、短要点、选图、讲稿、来源
  edit_auto.py            从 task.md/case.json 生成 ops；保守兜底与 limitations
  paper_ingest.py         输入发现、PDF 文本/图/表抽取、模板盘点、初稿盘点
  deck_build.py           套模板生成：占位符、原生表格/图表、讲稿、证据映射、构建清单
  chart_util.py           原生图表、数据文件绑定、图表数据审计
  deck_edit.py            逐页编辑、ZIP 级保留合并、版本/回退/逐页 diff、隔离校验
  render_check.py         LibreOffice 渲染、PDF 回读、审计、result.json
  skill_common.py         公共工具、可选依赖探测
  make_demo.py            三组合成案例生成器（不是正式案例答案）
```

## 依赖

| 依赖 | 级别 | 用途 | 缺失时 |
|---|---|---|---|
| Python 3.10+ | 必需 | 运行全部脚本 | 无法运行 |
| `python-pptx` | 生成/编辑必需 | 打开模板/初稿、写占位符、生成/修改 `.pptx`、读回图表 | `build`/`edit` 报错退出 1，不写假稿；`plan` 仍可运行 |
| `PyMuPDF`（`pymupdf`/`fitz`） | 推荐 | PDF 版式、图裁剪、表格、PDF 渲染回读 | 回退 `pypdf`/`pdftotext`；图/表/版式能力下降，`status=partial` |
| `pypdf` | 可选 | 无 PyMuPDF 时的文本回退 | 再回退 `pdftotext` |
| `pdftotext` | 可选 | 文本兜底 | 与上同 |
| `Pillow` | 推荐 | 文字测量、字号适配、PNG 缩略图 | 字号适配退化为 `_best_fit_font_size`；预览仍可生成 |
| LibreOffice（`soffice`/`libreoffice`） | 推荐 | `.pptx` → PDF 真实渲染 | 不生成 PDF，`status=partial`，不伪造预览 |
| `pdftoppm` | 可选 | 无 PyMuPDF 时 PDF → PNG | 只有 PDF，`status=partial` |
| `fc-list` | 可选 | 字体可用性核对 | 仅依据 PDF 嵌入字体判断替换 |
| `openpyxl` | 可选 | 读取 `.xlsx` 数据文件作图表数据源 | 该数据文件不可用，图表跳过并警告 |
| `reportlab`、`matplotlib`、`Pillow` | 仅示例 | `make_demo.py` 生成合成论文/图 | 示例生成跳过，不影响主流程 |

本地验证环境：Windows 11、Python 3.11.16、python-pptx 1.0.2、Pillow 12.3.0、PyMuPDF 1.28.2、LibreOffice 26.8.1.1。Linux/评测容器未实测，见 `SUBMISSION.md` 的边界说明。

安装（有网时可选）：`python -m pip install python-pptx pymupdf pillow pypdf openpyxl reportlab matplotlib`。

## 快速开始

生成模式（论文 + 模板）：默认一条命令走完 `prepare → 质量 plan → build → finalize`：

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /input --work /app/work --out /app/output
```

修改模式（输入里有 `starting_deck.pptx` 且任务要求修改）：`build --input` 会把初稿登记为 `v0` 并先 finalize；再用一条 `edit` 读取 `/input` 的修改指令、应用并重新 finalize：

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /input --work /app/work --out /app/output
python /skills/weekly-skill/scripts/acadeck.py edit --work /app/work --out /app/output
```

仍支持显式 plan/ops 的高级路径（例如需要手改 plan 或指定 ops 文件）：

```bash
python /skills/weekly-skill/scripts/acadeck.py plan --work /app/work
python /skills/weekly-skill/scripts/acadeck.py build --plan /app/work/deck.plan.json --work /app/work --out /app/output
python /skills/weekly-skill/scripts/acadeck.py edit --ops /app/work/edits.r1.json --work /app/work --out /app/output --finalize
python /skills/weekly-skill/scripts/acadeck.py finalize --work /app/work --out /app/output
```

完成后先看 `/app/output/result.json` 的 `status`、`qa.issues`、`limitations` 与（自动 ops 时）`edit_generation`，再看 `qa_report.json`、`page_specs.json`、`evidence_map.csv`、`preview.pdf` 与 `preview/slide-*.png`。

## 输入发现规则

`prepare` 读取 `/input/case.json`、`task.md` 及输入树里的所有文件：

1. **论文**：`case.json` 中 paper/pdf 字段 → 最大 PDF → 名为 paper/article/manuscript 的文本。页码是物理 PDF 页码（从 1 开始）。
2. **模板**：`case.json` 中 template/pptx 字段 → 文件名含 template/模板 → 现有幻灯片最少或空白的 `.pptx/.potx`；多个候选写入 `work/inputs.json.template_candidates`。
3. **初稿**：`case.json` 的 starting/draft/input_deck 字段 → 文件名含 start/draft/deck 的 `.pptx` → 排除模板后的第二个演示文件。初稿写入 `work/start_deck.json`，并在 `output` 里登记为 `v0`。`mode=edit` 的条件是：有初稿且任务含修改/修订/压缩/替换等意图，或初稿是唯一演示文件。
4. **数据文件**：`.csv/.tsv/.xlsx/.xlsm/.json`（排除 case.json/resources.json），列入 `work/inputs.json.data_files`，供 `chart.data_file` 绑定。
5. **约束**：`slide_count`/`max_slides`/`min_slides`、`duration_min`、`audience`、`language`，以及 `task.md` 中的 “exactly N slides / at most N slides”、时长、听众、语言。
6. **模板基线**：生成模式以输入模板的 `slideMasters/slideLayouts/theme` 哈希为基线；修改模式以初稿自身的母版/版式/主题为基线（初稿就是模板的实例）。`work/template_baseline.json` 记录该基线。

如果自动发现不对，用 `build --template path` 或 `plan.meta.template` 显式指定。

## 输入契约

### 论文

- 首选真实 PDF；也支持名为 paper/article/manuscript 的 `.md`/`.txt`（无版式/图裁剪，`partial`）。
- 扫描件、加密 PDF、无文本层不编造；`extract.json` 标 `status=failed/partial` 与 `extraction_limitations`。
- 图/表来自 PDF 的 caption 检测与裁剪；复杂表/跨页图需人工复核。

### 模板

- `.pptx`/`.potx`，真实 master/layout/placeholder 结构。
- 生成模式默认清掉模板自带示例幻灯片（`--keep-existing` 保留）；修改模式不重建模板。
- 不修改 `slideMasters` / `slideLayouts` / `theme` / 既有 `notesMasters`。修改模式还会把未改动页的 slide XML、rels、notes 逐字节保留。

### plan

完整字段表、自动规划规则与手改检查单见 `references/plan.md`。补充：

- `figure.path` 相对 `work`，支持 `work/figures/...` 的 PDF 裁剪图。
- `table.headers/rows` 生成原生可编辑表格；不适合表格的复杂数据不要硬塞。
- `chart` 支持 `data_file`（CSV/TSV/JSON/XLSX，`x` 列 + `y` 列）或内联 `categories`+`series`；`series[].raw_values` 保留小数位；`number_format` 不写时按原始小数位推断。
- 图表数值不是有限数值、数据文件缺失、列缺失、长度不一致 → 图表跳过并写入 `build_manifest.issues`，不画假图。
- 修改模式里初稿自带的图表可用 `work/chart_bindings.json` 补充 `source`/`unit`/`caption`/`data_file`/`x`/`y` 绑定；`plan_from_deck` 与 `finalize` 会读取。

### ops

完整 op 表、自动指令解析格式与版本模型见 `references/ops.md`。要点：

- `slide` 为 1-based 当前顺序，或 `slide_id`（`slide3.xml` / `ppt/slides/slide3.xml`）。
- 每条 op 支持 `reason`；进入 `change_log.md` 和版本 `meta.ops`。
- 整轮原子：任一 op 失败/隔离校验失败 → 不新增版本、不改当前 deck；失败写入 `work/edit_attempts.jsonl`。

## 版本模型与隔离校验

```text
output/
  deck.pptx                        当前版；finalize 后 = 交付版
  versions/
    index.json                     current / deliverable / 每版 parent/action/message/sha256
    v0/deck.pptx, meta.json       初稿（仅修改模式）
    v1/deck.pptx, meta.json, slide_state.json, diff.json, diff.md, ops.json
    v2/...
  deliverable.json                 交付版号、快照路径、sha256
  version_history.json             同 index.json
  change_log.md                    人读的逐轮变更记录
  latest_diff.json / latest_diff.md
```

- `build` → 新版本；`edit` → 新版本（parent=当前）；`rollback --to vX` → **新建**一个版本，内容复制自 vX；`finalize --deliverable vY` 指定交付版并把 `output/deck.pptx` 复制为交付版。
- `edit` 用 ZIP 级合并：只有本轮内容/备注/图表/媒体变化涉及的 slide part 允许取自己编辑后的包；同位置未变的 slide XML/rels/notes 逐字节取自基线；母版/版式/主题/既有 notesMaster 一律取基线；新增 notes/chart/media/theme 部件允许追加。随后独立校验：
  - `template_parts_unchanged`：母版/版式/主题哈希与基线一致；
  - `untouched_slides_unchanged`：同位置未改动页逐字节一致；
  - `untouched_notes_unchanged`：未改动页讲稿逐字节一致；
  - `footer_preserved`：改动页的页脚/页码/日期占位符文字不变。
  任一失败 → 整轮失败，不提交版本。
- 逐页 diff（`diff.json`/`diff.md`）按“内容指纹 + 位置”匹配，能识别 `moved`/`added`/`removed`/`changed`/`unchanged`，并给出标题/要点/文本形状/讲稿/图表/图片/表格的前后对比。

## 审计（真实测量，不靠声明）

`finalize` 会：

1. 用 LibreOffice 把交付版 `.pptx` 导出 `preview.pdf`，再用 PyMuPDF（缺则 `pdftoppm`）生成 `preview/slide-XX.png`。
2. 打开导出的 PDF 回读：
   - 每页应有文字是否都出现（`rendered_text_missing`）；
   - 逐 span 的渲染框是否越出幻灯片/预设文本框（`text_overflow`、`text_outside_slide`）；中文行末标点轻微悬挂（≤0.36 in）按排版特性忽略；
   - 图片是否被裁切、长宽比是否变形、是否越界（`image_cropped`/`image_distorted`/`image_outside_slide`）；
   - 字体是否被替换（`font_substitution`；已知度量兼容替代如 Calibri→Carlito 标为 `info`）；
   - PDF 页数、PNG 数是否等于幻灯页数；
   - 滑动文本框是否重叠（`target_overlap`，warning）。
3. 结构审计：
   - 模板母版/版式/主题逐字节比对；
   - 占位符使用与直接格式检查（只调字号的适配标 `info`，字体/颜色/加粗覆盖标 warning）；
   - 来源定位：页码在范围内、图/表编号在抽取的 caption 集合中；
   - 讲稿：缺失/过短/与页面文字过度重复；
   - 数字：页面标题/要点/图注/表注/表格/图表 caption 中的每个数字，在论文抽取文本与表格中查找；
   - 图表：原生形状、数据文件/论文值一致、图注可见、单位可见、数据标签开启、label 对应 caption；
   - 图片：crop/宽高比/边界。
4. 写 `qa_report.json`、`render_report.json`、`result.json`、`page_specs.json/.md`、`evidence_map.*`、`speaker_notes.md`、`chart_manifest.json`、`source_manifest.json`、`run_log.jsonl`。

`status`：`complete`（无硬错误且抽取完整）/ `partial`（有硬错误或抽取不完整，但产物已生成）/ `failed`（无可用任务产物）。硬错误包括缺来源、页码越界、讲稿缺失、页数不符、模板部件被改、文本溢出、渲染缺失、图表数据不在来源中、模板缺失（fallback）等。

## result.json

`result.json` 保留：

- `case_id`、`status`、`summary`、`title`、`slide_count`、`meta`、`constraints`
- `deck_path`、`speaker_notes_path`、`evidence_map_path`、`preview_pdf`、`preview_png`、`preview_png_dir`
- `versioning`（`current`、`deliverable`、`version_count`、`rollback_supported`、逐版记录）
- `deliverable_version`、`change_log_path`、`version_history`、`latest_diff`、`page_specs_path`、`chart_manifest_path`、`run_log_path`、`source_manifest_path`、`versions_dir`
- `slides`（逐页主张/来源/图表/布局）、`sources`、`qa`、`checks`、`render`
- `limitations`、`uncertainty`、`changes`、`version`（论文/模板/交付版哈希）、`environment`
- `edit_generation`（仅自动 ops）：来源、解析到的指令、生成 op 数、limitations
- `output_contract` 原文；并把 `output_contract` 的每个字段提升到顶层，别名映射记在 `contract_fill`，无法识别的字段记在 `contract_unresolved`。

## 降级与异常

| 情况 | 行为 |
|---|---|
| 无模板 | 生成模式用内置 4:3 兜底版式，`template.fallback=true`，`status=partial`；修改模式仍保留初稿母版 |
| PDF 无文本层/加密/扫描件 | 不编造；`extract.status=failed/partial`，`limitations` 写明 |
| 图表数据文件缺失/非数值/列缺失/长度不一致 | 跳过该图表，写 `chart_data_invalid` 等 warning；不画假曲线 |
| 图片文件缺失/裁剪失败 | 跳过该图，写 `missing_figure`/`picture_insert_failed`；不伪造图 |
| 文本溢出 | 只下调字号（有下限）；仍溢出则审计 `text_overflow`，需删短或拆页后重跑 |
| 字体缺失 | 渲染 PDF 中如实报告 `font_substitution`；不改模板字体 |
| 无 LibreOffice | `render.status=unavailable`，无 PDF/PNG，`status=partial` |
| 无 `python-pptx` | `build`/`edit` 明确报错并退出 1，不写假稿 |
| 编辑 op 失败/隔离失败 | 整轮不提交，当前版本不变，记录失败原因 |
| 交付版快照缺失 | `finalize` 报错，`result.json` 不伪装完成 |

## 示例与自检

```bash
# 生成三组合成示例输入（常规 16:9 / 中文初稿修改 4:3 / 无模板异常）
python /skills/weekly-skill/scripts/make_demo.py --out /app/work/demo_cases --variant all

# 每个脚本自检
python /skills/weekly-skill/scripts/acadeck.py --self-test
python /skills/weekly-skill/scripts/skill_common.py --self-test
python /skills/weekly-skill/scripts/paper_ingest.py --self-test
python /skills/weekly-skill/scripts/deck_build.py --self-test
python /skills/weekly-skill/scripts/chart_util.py --self-test
python /skills/weekly-skill/scripts/deck_edit.py --self-test
python /skills/weekly-skill/scripts/render_check.py --self-test
python /skills/weekly-skill/scripts/make_demo.py --self-test
```

示例的完整调用与示意结果见 `examples/README.md`；示例均为合成数据，不是官方案例，也不是预置答案。

## 已知限制

- 论文抽取依赖 PDF 文本层/版式启发式：扫描件不 OCR；多栏、跨页图、图注在上方的图、合并单元格表格可能需要人工修正 plan。
- 不解析图片型公式；不重绘复杂数据图（只引用原图）；原生图表支持柱/条/折线/饼/环/面积/散点，不支持 Sankey/网络图/热图。
- 字体替换只能按渲染 PDF 实际嵌入字体判定；渲染机缺模板字体时不能保证与源机器逐像素一致。
- LibreOffice 渲染与 PowerPoint 桌面版可能有细微版式差异；本提交未在 Microsoft PowerPoint 桌面版做逐像素验证，也未在 Linux 评测容器实测。
- 修改模式的“未改动页逐字节保留”按同位置未变页判定；被移动但内容未变的页会整体取编辑后的包（内容一致，XML 序列化可能不同），`diff` 标为 `moved`。
- 复制含原生图表的页时图表部件与源页共享；修改副本图表数据会影响源页，建议在副本上删除图表后重新 `add_chart`，或对源页也做同步修改。
- 逐页 diff 的页匹配以内容指纹 + 位置启发式；大幅改写且同时移动的页可能标为 `changed` 而非 `moved`。
- `finalize --no-render` 仅用于诊断；会按 `render_unavailable` 标 `partial`。正常交付不要用。
