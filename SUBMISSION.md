# P2 学术 PPT 生成与编辑 · acadeck

## 好任务

学术汇报不是“把论文摘要贴进幻灯片”。科研人员把同一份材料反复改写成不同听众、时长、模板的汇报稿时，真正费时的是取舍、页序、证据定位和返工：数字抄错、图注与图上标注对不上、图表放占位图或凭空画曲线、套模板时覆盖字体配色页脚、改一页改坏母版和后续页、多轮修改后回不到上一版、导出 PDF 后字体被替换或文字溢出。

本题把这套真实流程拆成可核验的交付：固定论文/研究材料 + 真实 PowerPoint 模板 + 任务约束（听众、时长、页数、语言）→ 可编辑 `.pptx`、逐页讲稿、页级证据映射、图表数据绑定、版本与逐页 diff、真实 PDF/PNG 预览、`result.json`。它值得做，因为“页面生成”容易，难的是**改得安全、数字可回查、模板不被破坏、每轮修改可对比可回退**；这些恰好是 Agent 在学术汇报场景里最容易失手的地方，也是评审能独立复核的地方。

本作品的边界：不负责论文精读与文献综述，不负责科研绘图算法本身，不负责学术写作润色，也不开发 PowerPoint 软件；聚焦“从论文与模板生成、按指令逐页编辑、保持模板与证据、导出复核”。

## 好作品

`acadeck` 是一个离线可跑的命令行 Skill（Python 标准库 + 运行时探测的可选库）。入口 `SKILL.md` 只有两条默认命令：

**生成模式（论文 + 模板，一条命令走完 `prepare → 质量 plan → build → finalize`）**

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /input --work /app/work --out /app/output
```

**初稿修改模式（输入带 `starting_deck.pptx` 或给了修改指令）**

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /input --work /app/work --out /app/output
python /skills/weekly-skill/scripts/acadeck.py edit --work /app/work --out /app/output
```

`edit` 不带 `--ops` 时从 `/input/task.md` 与 `/input/case.json` 读取修改指令（结构化 ops、逐页字段、中英文自然语言）自动生成 ops；识别不出就用保守 ops（补来源/讲稿、改通用标题、修数字、压缩要点、换图），并把局限写入 `result.json.edit_generation.limitations`。显式 `--ops`、`plan`、`prepare`、`finalize --deliverable`、`rollback`、`diff` 仍作为高级入口保留。

**关键流程**

1. **发现与抽取**：`prepare` 读 `case.json`/`task.md`/论文/模板/初稿/数据文件，抽取按页文本、章节、图注与图裁剪、表格 headers/rows，盘点模板母版/版式/占位符/主题；识别 `mode=generate|edit`，把初稿登记为 `v0`，保存模板基线哈希与初稿逐页清单。
2. **页级规划**：`plan_quality.py` 直接把论文抽成可交付 plan：主张句标题 ≤ 90 字符（去 “Here we investigate… / We compared … using …” 等套话）、bullet ≤ 4 条且英文 ≤ 16 词/中文 ≤ 30 字、按 claim 与图注/正文词汇重叠自动选图（high confidence 优先、每页 ≤ 1 图、表格页用 `table`、方法页可用 `schematic` 并标注）、每页 2–4 句讲稿（说什么、数字怎么解释、指哪条证据、如何转场）与可回查 source。不再要求评测 Agent 手改 plan。
3. **套模板生成**：`build` 只读模板母版/版式/主题，用真实占位符写标题/正文/图注；图片来自论文裁剪（不重绘、不占位）；表格为原生可编辑表格；图表为原生 OOXML 图表，数值来自 `data_file`（CSV/TSV/JSON/XLSX）或论文表格原值；每页有来源行与备注；构建清单记录每个文本框的矩形、占位符清单、字体适配（只调字号）。`build --input` 把 `prepare`、`plan`、`build`、`finalize` 合成一条命令，直接产出可交付 deck 与 `result.json`。
4. **逐页编辑**：`edit` 支持 JSON ops（`set_title`/`set_bullets`/`set_text`/`set_notes`/`set_source`/`set_caption`/`replace_text`/`move_slide`/`delete_slide`/`add_slide`/`duplicate_slide`/`add_picture`/`add_table`/`add_chart`/`set_chart_data`），也支持不带 `--ops` 时从 `/input` 自动生成 ops（`edit_auto.py`）；自动模式默认重新 `finalize`。生成 ops 的顺序：case.json 结构化 ops/逐页字段 → task.md/case.json 中英文修改指令 → 保守兜底（修数字/补来源/补讲稿/改通用标题/压缩/换图），无法解析的指令写入 `result.json.edit_generation.limitations`。随后做 **ZIP 级保留合并**：只有本轮内容/备注/图表/媒体变化涉及的 slide part 取编辑后的包；同位置未变页的 slide XML/rels/notes 逐字节取自基线；母版/版式/主题/既有 notesMaster 一律取基线。再独立校验模板部件、未改动页、未改动讲稿和改动页页脚；任一失败整轮不提交（当前 deck 不变）。文字变长时只下调字号（不改字族/颜色），并记录适配。
5. **版本与回退**：每次 `build`/`edit`/`rollback` 写不可变快照 `versions/<v>/deck.pptx`、`meta.json`、`slide_state.json`、逐页 `diff.json/.md`；`versions/index.json` 记录 parent/action/message/sha256/交付标记。`rollback --to vX` 新建一个版本复制旧快照，不改写历史；`finalize --deliverable vY` 指定交付版并让 `output/deck.pptx` = 交付版。
6. **导出与独立审计**：`finalize` 用 LibreOffice 导出 `preview.pdf`，再用 PyMuPDF（缺则 `pdftoppm`）生成逐页 PNG；回读 PDF 检查全文是否出现、逐 span 是否越界/溢出、图片是否裁切/变形、字体是否替换；结构审计检查模板部件哈希、占位符、来源锚点、讲稿、数字是否在论文/表格中、图表数据与数据文件/论文是否一致、图注/单位/数据标签、页数约束。所有问题写入 `qa_report.json`；`result.json` 汇总状态、限制、证据、版本与合同字段。
7. **页级金标准与复核材料**：`page_specs.json/.md` 记录每页主张、来源、证据（含图表数据值）、数字核对与可视化绑定；`evidence_map.csv/.md/.json`、`speaker_notes.md`、`source_manifest.json`（输入/输出哈希）、`chart_manifest.json`、`run_log.jsonl` 共同支撑他人复跑与复核。

**新增能力（相对“基础 Agent 直接写 PPT”）**

- **一条命令交付**：`build --input` = prepare + 质量 plan + build + finalize；`edit` 无 `--ops` = 自动读 `/input` 修改指令 + 应用 + finalize。评测 Agent 不需要先改 plan 或手写 ops。
- **可交付质量 plan**：主张句标题（≤ 90 字符）、短要点（英文 ≤ 16 词）、按词汇重叠选图（high confidence 优先）、表格页用原生表、方法页可用标注为“示意图（非数据）”的 schematic、2–4 句讲稿、每页 source；8 页常规案例自动规划最大标题 78 字符、最长 bullet 15 词、3 个视觉页（Figure 1/Figure 2/Table 1）、讲稿 3–4 句且最短 128 字符。
- **模板与局部编辑的字节级保护**：ZIP 级合并 + 隔离报告，保证改一页不影响母版/后续页，并能验证；失败自动回滚（不提交版本）。
- **证据绑定数字审计**：页面标题/要点/图注/表注/表格/图表 caption 的数字逐个回查论文；图表数值再与数据文件核对；不通过就显式报错，不静默放过。
- **原生图表数据绑定**：从 CSV/TSV/JSON/XLSX 或论文表格原值生成原生可编辑图表，记录数据值、单位、图注、数据标签；数据非法/缺失时跳过并说明，不画假曲线。
- **可回退的版本模型 + 逐页 diff**：v0 初稿、v1 生成、v2… 编辑；逐页 `unchanged/changed/moved/added/removed` 对比；`rollback` 作为新版本保留历史；`deliverable_version` 明确交付版。
- **页级金标准**：每页的 claim、证据定位、数字/图表绑定、检查状态都有 JSON/Markdown；配合运行日志和输入/输出哈希，可独立复跑。
- **降级而不是崩**：无模板用明确标记的兜底版式并 `partial`；无图/坏数据跳过并报告；无 LibreOffice 不伪造 PDF；无 `python-pptx` 明确报错退出。

**适用条件**：论文有可抽取文本层（PDF/文本），模板是真实 `.pptx/.potx`，任务给出 `case.json`/`task.md` 与页数/听众/时长/语言约束。扫描件、图片型公式、复杂跨页表需要人工补 plan；原生图表只支持柱/条/折线/饼/环/面积/散点。

**输入输出**：输入 `/input/case.json`、`task.md`、论文、模板（可选初稿、数据文件）；输出 `/app/output` 下 `deck.pptx`、`preview.pdf`、`preview/slide-*.png`、`result.json`、`qa_report.json`、`render_report.json`、`speaker_notes.md`、`evidence_map.*`、`page_specs.*`、`change_log.md`、`version_history.json`、`deliverable.json`、`chart_manifest.json`、`source_manifest.json`、`versions/`、`run_log.jsonl`。`result.json` 保留 `case_id` 并自动补齐 `output_contract` 每个字段，别名映射记在 `contract_fill`，无法识别的字段记在 `contract_unresolved`。

## 好效果

以下都是本地实际跑过的检查，不含官方隐藏案例分数，也没有编造基础 Agent/白板对照。命令与原始数字摘要见 `validation_v2.md`。

**1. 脚本自检（全部退出码 0）**

| 脚本 | 自检结果 |
|---|---|
| `skill_common.py --self-test` | 5 passed, 0 failed |
| `paper_ingest.py --self-test` | 5 passed, 0 failed |
| `deck_build.py --self-test` | 3 passed, 0 failed |
| `chart_util.py --self-test` | 5 passed, 0 failed |
| `deck_edit.py --self-test` | 5 passed, 0 failed（含 notes-only、重排、原生图表改数据、回退、失败不提交） |
| `render_check.py --self-test` | 5 passed, 0 failed |
| `acadeck.py --self-test` | 4 passed, 0 failed |
| `make_demo.py --self-test` | 4 passed, 0 failed |

**2. 三组合成数据全流程（`make_demo.py` 生成，均非官方案例）**

| 数据 | 流程 | 结果 |
|---|---|---|
| 常规：英文 PDF + 16:9 模板 + Table 1 CSV，8 页 | `build --input`（自动 plan+build+finalize）→ `edit`（自动 ops，1 页） | `complete`；0 error / 0 warning；8 页；模板 13/13 部件未改；自动选中 Figure 1、Figure 2、Table 1（每页 1 个视觉）；讲稿 8/8（3–4 句，155–297 字符）；来源 8/8；数字 100% 命中；溢出 0；`preview.pdf` 8 页、PNG 8；版本 v1(build) → v2(edit)；`deliverable_version=v2` |
| 边界：中文 PDF + 4:3 模板 + 5 页初稿 | `build --input`（登记 v0 + finalize）→ `edit`（自动 13 ops）→ finalize | `complete`；0 error / 0 warning；5 页；母版/版式/主题 14/14 部件未改；草稿 99.9% 修正为论文 12.5%；标题/来源/讲稿全部补齐；来源 5/5；数字 23/23；溢出 0；v0→v1；`deliverable_version=v1`；`preview.pdf` 5 页、PNG 5 |
| 异常：无模板 + 坏 CSV 数据文件 | `build --input` → `edit`（自动 ops）→ finalize | `partial`（符合预期）；6 页；`template_used=false`；无伪造图表/图片；来源 6/6；数字 24/24；溢出 0；`preview.pdf` 6 页、PNG 6；`result.json` 合同字段齐全；错误/警告/限制全部可见 |

**3. 编辑安全与回退实测**

- 显式隔离实测：只改第 2 页标题/讲稿，`diff` 报 `1 changed, 7 unchanged`；v1→v2 的其它 7 页 28/28 个 slide XML/rels/notes 部件逐字节一致，模板 26/26 个母版/版式/主题部件逐字节一致，`isolation.status=verified`。
- 自动兜底编辑实测：常规案例 `edit` 只改 1 页讲稿（`1 changed, 7 unchanged`），把“未找到显式修改指令”写入 `edit_generation.limitations`；边界案例自动生成 13 个 ops（4 个标题、1 个数字替换、5 个讲稿、3 个来源），`isolation.status=verified`。
- 不支持的 op（例如故意写 `set_header`）会让整轮失败，当前版本不变，`work/edit_attempts.jsonl` 留记录；修正后同一轮可重新提交。
- 重排 3 页的实测：`diff` 报 `moved=3`，新顺序内容与源页一致，模板部件未改；`rollback` 恢复旧内容并生成新版本；回退后 `finalize` 能重新指定交付版。

**4. 自检脚本**

`kit/selfcheck.py work/P2/submission`：**0 ERROR / 0 WARN**，13 项检查全过。包内 20 个文本文件，最大单文件 105 KB，总体积 0.70 MB，无 `.pptx/.pdf/.png`、无软链接、无 `__pycache__`/`.git`。

**5. 没有做的事（边界声明）**

- 未在平台 3 个官方固定隐藏案例上运行；未做基础 Agent 与加载 Skill 的受控对照/白板比较——这些由平台运行和生成。
- 已手工验证两项降级：无 `python-pptx` 时 `build` 明确失败并写 `status=failed` 的 `result.json`；无 LibreOffice 时 `finalize` 不生成 PDF、`status=partial`，不伪造预览。
- 未在 Linux 评测容器实测（本机 Windows 11、Python 3.11.16、python-pptx 1.0.2、PyMuPDF 1.28.2、LibreOffice 26.8.1.1）；未在 Microsoft PowerPoint 桌面版做逐像素/放映验证。
- 未做扫描版 PDF 的 OCR；未测试 `.potx` 全量特性、复杂 SmartArt/动画、无 `python-pptx` 的完整端到端流程；这些在 `README.md` 与 `SKILL.md` 中按“降级/限制”说明，不声称已验证。已用 openpyxl 生成的小 `.xlsx` 验证过图表数据文件绑定与原生图表回读。
- 未写入任何分数；本地结果只是合成数据的实际运行记录，不代表官方评分。

## 与评分维度的对应

**实际效果**

- 常规案例一条命令 `build --input` 产出 8 页 `complete` deck（`runs_v2/regular/output/result.json`）：0 error / 0 warning、来源 8/8、数字 100% 命中论文与引用页、文本溢出 0、讲稿 8/8（3–4 句，155–297 字符）、模板 13/13 部件未改、`preview.pdf` 8 页/PNG 8；自动选图 Figure 1、Figure 2、Table 1 共 3 个视觉页。
- 边界案例（中文 PDF + 4:3 模板 + 5 页初稿）`build --input → edit` 产出 5 页 `complete` deck（`runs_v2/boundary/output/result.json`）：0 error / 0 warning、来源 5/5、数字 23/23、溢出 0、模板 14/14 部件未改；自动把草稿中的 99.9% 修正为论文的 12.5% 并补齐标题/来源/讲稿。
- 无模板异常案例（`runs_v2/missing/output/result.json`）6 页、`status=partial`，`template_used=false` 且 `template_fallback` 显式写入 `qa.issues`/`limitations`，没有伪造模板或图表。

**使用增益**

- 入口成本：`SKILL.md` 从 v1 的 18.8 KB / 253 行压到 8.0 KB / 94 行（`submission_v1/SKILL.md` 对照 `submission/SKILL.md`）；默认路径从 3–5 条命令变成 1 条 `build --input` + 1 条 `edit`，`references/plan.md` 与 `references/ops.md` 承载细节。
- 评测 Agent 不需要手改 plan：`runs_v2/regular/work/deck.plan.json` 中 8/8 标题 ≤ 90 字符（最大 78）、17 条 bullet 最长 15 词、8/8 页有 source、讲稿 8/8 为 3–4 句、视觉 3 页且每页 ≤ 1 个。
- 编辑无需手写 ops：`edit --work --out` 自动读取 `/input` 指令；边界案例自动产生 13 个 ops 并完成交付；识别不出时自动兜底并把限制写进 `result.json.edit_generation.limitations`。

**创新增益**

- 交付级自动规划（`scripts/plan_quality.py`）：claim 与图注/正文词汇重叠 + confidence high 优先选图（常规案例自动命中 Figure 1 / Figure 2 / Table 1），表格页用原生 `table`，方法页只允许标注为 schematic 的示意图；标题/要点压缩保留数字与单位。
- ZIP 级局部编辑 + 独立隔离校验（`scripts/deck_edit.py`）：显式改 1 页标题/讲稿后 28/28 个其它页 slide 部件、26/26 个模板部件逐字节一致（`runs_v2/regular_iso/output/versions/v1` 对 `v2`），失败整轮不提交。
- 可回退版本模型与逐页 diff：常规案例 v1 build → v2 edit；边界案例 v0 初稿 → v1 编辑；`rollback` 新建版本复制旧快照，`diff` 输出 changed/unchanged/moved/added/removed。

**可靠体验**

- `result.json` / `qa_report.json` 用真实检查说话：数字回查论文与引用页、来源页码/图表编号、讲稿、图表数据文件、图片裁切/变形、字体替换、PDF 回读溢出、模板哈希；`status=complete/partial/failed` 与 `limitations` 不隐藏问题。
- 自动编辑的每个限制都落盘：`edit_generation.source/ops_generated/limitations` 写入 `result.json`；保守兜底在常规案例留下“未找到显式修改指令”的说明，边界案例 0 limitation。
- 自检与包检：8 个脚本 `--self-test` 合计 36 项全过（0 failed）；`kit/selfcheck.py` 对 `submission` 为 0 ERROR；无 `__pycache__`、无二进制产物。

**生态贡献**

- 参考文档拆分：`references/plan.md`（字段表、图/表/图表规则、自动规划规则）、`references/ops.md`（16 个 op 表、自动指令解析、版本/回退协议）；`SKILL.md` 保持短入口，便于其他 Agent 直接加载。
- 可复用的输入/输出契约：`result.json` 自动补齐 `output_contract` 字段；`examples/sample_plan.json`、`examples/sample_edits.json` 与 `examples/README.md` 提供合成示例；`scripts/make_demo.py` 可重建三组测试输入。
- 完全离线、仅标准库 + 运行时探测可选依赖；不联网、不调外部 API、不依赖作者本机路径；一条命令可复跑自检与三组案例。

## 与基线对照

**对照方法**：同一篇常规论文（`selftest_data/regular/paper.pdf`）+ 同一个模板（`template.pptx`）。基线脚本 `baseline/make_baseline.py` 不导入任何 Skill 模块：用 PyMuPDF 读论文、用 `python-pptx` 直接打开模板，写 8 页（章节式标题、论文原句要点、`Source: p. N` 文本框、每页一句通用讲稿），再同样加载原 deck 修改第 2 页标题+讲稿并保存。本 Skill 用 `build --input` 自动规划生成，再用 `edit` 改第 2 页标题+讲稿。两边都用同一套审计回读（`baseline/measure_metrics.py`）。

| 指标 | 基线：不加载 Skill，直接写 python-pptx | 本 Skill：`build --input` | 说明 |
|---|---:|---:|---|
| 页数 | 8 | 8 | 都来自同一模板与 8 页约束 |
| 来源覆盖率 | 8/8 (100%) | 8/8 (100%) | `qa.checks.source_locators.visible` |
| 数字一致率 | 100% | 100% | `qa.checks.numeric.found_in_paper`；两边都直接引用论文原句 |
| 文本溢出数 | 0 | 0 | `qa.checks.spatial.rows[].overflow` |
| 讲稿覆盖率（≥2 句且 ≥40 字符） | 0/8 (0%) | 8/8 (100%) | 基线每页 64 字符、1 句通用话；本 Skill 3–4 句、155–297 字符 |
| 只改 1 页时其它页字节一致率 | 28/28 (100%) | 28/28 (100%) | 两边都是加载原 deck 改第 2 页后保存；`python-pptx` 本身在同会话内也会保留未改页字节 |
| 模板部件字节一致率（编辑后） | 26/26 (100%) | 26/26 (100%) | 同上；本 Skill 额外在 `meta.isolation` 中独立验证并写出报告 |
| 版本数（生成→编辑） | 1（仅一份文件） | 2（v1 build → v2 edit） | 本 Skill 有不可变快照、逐页 diff、回退；基线没有版本模型 |
| 最终状态 | `complete` | `complete` | 基线在基础检查上达标；差异集中在讲稿质量、可核验证据链与版本/回退 |

结论按实测数字写：基线在“页数/来源/数字/溢出/字节保留”这些硬指标上并不差（它也是用同一模板、直接引用论文原句，且编辑是在原文件上加载修改）；本 Skill 的增益主要在**可交付的讲稿质量（0%→100%）、自动证据映射/审计、不可变版本与回退、显式 limitations、模板保护的可验证性**，以及把原先需要 3–5 条命令和手改 plan 的流程收敛成 1 条 `build` + 1 条 `edit`。基线没有在这些指标上被故意写差；未测到的项目不写成优势。
