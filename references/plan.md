# plan 字段表与自动规划规则

`plan` 命令已经生成可直接交付的 plan；只有在任务有特殊要求或抽取不确定时才需要手改。本文件是 `work/deck.plan.json` 的字段参考。

## 最小结构

```json
{
  "schema": "acadeck-plan/1.0",
  "meta": {
    "title": "Paper title",
    "subtitle": "Authors | venue",
    "audience": "First-year PhD students",
    "duration_min": 10,
    "language": "en",
    "slide_count": 8,
    "case_id": "from case.json",
    "template": "",
    "paper": "",
    "uncertainty": [],
    "limitations": []
  },
  "slides": [
    {
      "id": "s1",
      "kind": "title",
      "layout": "Title Slide",
      "title": "Paper title",
      "subtitle": "Authors | venue",
      "claim": "One-sentence take-home claim",
      "bullets": [],
      "source": "p. 1, title page",
      "notes": "Opening and evidence pointer."
    },
    {
      "id": "s4",
      "kind": "result",
      "layout": "Two Content",
      "title": "Reporter signal rises 12.5% at 10 µM",
      "claim": "Relative to vehicle, the reporter signal increased by 12.5% at 10 µM.",
      "bullets": [
        {"text": "At 20 µM the signal reached 5.1-fold over baseline.", "evidence": "p. 2, Results"}
      ],
      "figure": {
        "path": "figures/fig-01-Figure-1-p1.png",
        "label": "Figure 1",
        "caption": "Figure 1 | Exact caption from the paper.",
        "source": "p. 1, Figure 1",
        "type": "data",
        "provenance": "this_paper"
      },
      "source": "p. 2, Results; p. 1, Figure 1",
      "notes": "Point to 10 µM (12.5% versus vehicle) and 20 µM (5.1-fold over baseline). Evidence: Results; Figure 1. Transition: does the effect replicate?"
    }
  ]
}
```

## 字段说明

| 字段 | 必填 | 说明 |
|---|---|---|
| `meta.slide_count` | 是 | 必须等于 `slides` 长度，且与任务约束一致。 |
| `meta.language` | 建议 | `en` / `zh`；影响来源格式、讲稿与默认字体适配。 |
| `meta.audience` / `duration_min` | 建议 | 来自 `task.md`/`case.json`；讲稿详略据此调整。 |
| `slides[].kind` | 建议 | `title`、`question`、`method`、`result`、`table`、`chart`、`limitation`、`conclusion`、`background`、`discussion`；也可自定义。 |
| `slides[].layout` | 可选 | 用 `work/template.json` 的真实版式名；缺省由 build 自动选。 |
| `slides[].title` | 是 | 主张句；自动规划限制 ≤ 90 字符；不要写 “Here we investigate…” 这类套话。 |
| `slides[].claim` | 建议 | 完整判断句；可为标题的扩展版，数字与单位保持原样。 |
| `slides[].subtitle` | 标题页 | 作者/单位/会议。 |
| `slides[].bullets` | 可选 | 最多 4 条；支持字符串或 `{text, level, evidence}`；自动规划限制英文 ≤ 16 词 / 中文 ≤ 30 字，保留数字与单位。 |
| `slides[].source` | 是 | 可见来源定位：物理页码 + 图/表/章节，例如 `p. 2, Results; p. 2, Table 1` / `第 1 页，结果`。标题页也要有。 |
| `slides[].notes` | 是 | 2–4 句：说什么、指哪条证据、数字怎么解释、如何转场；不要复述标题。 |
| `slides[].figure` | 可选 | 一页最多一个主视觉；字段见下。 |
| `slides[].table` | 可选 | 原生可编辑表格；字段见下。 |
| `slides[].chart` | 可选 | 原生数据绑定图表；字段见下。 |
| `slides[].placeholders` | 可选 | 需要显式指定占位符映射时使用。 |

## 图、表、图表

- **figure**：`path` 相对 `work`（如 `figures/fig-01-Figure-1-p1.png`）或绝对路径；`label`、`caption`、`source` 与论文一致；`type` 取 `data` / `schematic`（示意图会在图注前自动加“示意图（非数据）”）；`provenance` 取 `this_paper` / `cited`（引用图会加“引自其他研究”）。
- **table**：`headers` + `rows`（原生表格）；可带 `label`、`caption`、`source`。自动规划只在表格抽取为单一完整对象、confidence=high、≤ 8 行、≤ 6 列时自动放表。
- **chart**：`type` 取 `column`/`bar`/`bar_horizontal`/`line`/`pie`/`doughnut`/`area`/`scatter`；数值来自 `data_file`（CSV/TSV/JSON/XLSX，`x` 列 + `y` 列）或内联 `categories` + `series`；至少写 `label`、`caption`、`source`、`unit`，推荐 `show_values: true`；`series[].raw_values` 可保留原始小数位。
- 数据文件缺失、列缺失、非有限数值、长度不一致时，build 跳过该图表并写入 `chart_data_invalid` 等 warning，不画假曲线。
- 一页只放一个主视觉最稳：`figure` / `table` / `chart` 不要同时堆叠。

## 自动规划器实际规则

1. **页序**：标题 → 问题/缺口 → 方法 → 结果（视觉页优先：`Figure`/`Table` 按 confidence high 优先 + 图注/正文词汇重叠匹配 claim）→ 局限（有独立 Limitations 章节时）→ 结论；固定页数下按标题/问题/方法/局限/结论保留，其余给结果页。
2. **标题**：从摘要/结果/结论句按“数字 + 结果动词 + 章节”打分，去掉 `Here we`、`We compared…using`、`The results show that` 等前缀；`Whether … remains unclear` / `是否…仍缺少` 转为问句；超长时按数字/分句裁剪到 ≤ 90 字符。
3. **图/表匹配**：claim 与 `label + caption + 表头/表格值` 的词项重叠 + 实体引用加分 + confidence 加分；没有可信重叠就不放图；表格页用 `table`；方法页只使用 `schematic` 并标注。
4. **讲稿**：每页 3–4 个完整句（框架、数字解释、证据、转场），讲稿里的证据指针省略 `p. N` 以保持句子计数稳定；标题页也会提到论文的关键数字。
5. **来源**：合并 claim、bullet、图/表所在页与章节；同一页多个来源去重后仍保留 `p. N, Section` / `p. N, Figure M`。
6. **局限/缺失**：抽取失败时只产出“无法提取”的 1 页 plan；无图/无表会在 `meta.uncertainty` 保留抽取限制，不伪造视觉。

## 手改检查单（仅必要时）

1. 页数严格等于 `constraints.slide_count`，不要用附录凑页。
2. 每页只保留一个主张；标题是判断句，不是章节名。
3. 数字、单位、精度与论文一致；不要四舍五入后改单位。
4. 每页有可见 `source`；每条 bullet 可带 `evidence`。
5. 图表数据必须来自论文表格或输入数据文件。
6. 讲稿写“指哪张图/哪个数、被问到怎么答、如何转场”，不要照读页面文字。
