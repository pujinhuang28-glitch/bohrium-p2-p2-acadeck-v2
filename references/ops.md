# 编辑 ops、自动指令解析与版本模型

## 显式 ops JSON

```json
{
  "schema": "acadeck-edits/1.0",
  "message": "Round 1: fix the result number, compress methods, add sources and notes",
  "ops": [
    {"op": "set_title", "slide": 4, "text": "Reporter signal rises 12.5% at 10 µM", "reason": "Use the paper number in the title."},
    {"op": "replace_text", "slide": 4, "find": "99.9%", "replace": "12.5%", "reason": "The paper reports 12.5%."},
    {"op": "set_bullets", "slide": 3, "items": [
      "Controlled reporter assay in three cell backgrounds.",
      "Six samples per dose at 0, 5, 10 and 20 µM; two-sided test versus vehicle."
    ], "reason": "Compress methods for an 8-minute talk."},
    {"op": "set_notes", "slide": 4, "text": "Point to 12.5% at 10 µM versus vehicle, then 5.1-fold at 20 µM. Evidence: Results; Figure 1. Transition: does the effect replicate?", "reason": "Make the page speakable."},
    {"op": "set_source", "slide": 4, "text": "p. 2, Results; p. 1, Figure 1", "reason": "Every page needs a visible source locator."}
  ]
}
```

- `slide` 是应用时的 1-based 顺序；也可写稳定的 `slide_id`（如 `slide3.xml` 或 `ppt/slides/slide3.xml`）。有增删/移动后，后续 op 的 `slide` 以当前顺序为准。
- 每条 op 尽量写 `reason`（进入 `change_log.md` 与版本 meta）；`replace_text` 找不到时整轮失败，除非加 `"optional": true`。
- **整轮原子提交**：任何一条 op 失败或隔离校验失败，整轮不生效、不新增版本、当前 `deck.pptx` 不变；失败原因写入 `work/edit_attempts.jsonl`。
- 不允许“空编辑”：整轮必须产生可见变化。

| op | 必填 | 作用 |
|---|---|---|
| `set_title` | `text` | 改标题（占位符或标题形状），只做字号适配 |
| `set_bullets` / `set_body` | `items`（或 `text`） | 改正文要点；`shape` 可指定形状名/`body`/`title`/`caption`/`source` |
| `set_text` | `shape`, `text`/`paragraphs` | 改任意一个文本框，保留原段落/run 样式 |
| `set_notes` | `text` | 写/改讲稿备注（没有 notes slide 会创建） |
| `set_source` | `text` | 替换已有来源行；没有则在底部加 `SourceLocator` |
| `set_caption` | `text` | 替换/添加图注（`Figure N | ...` / `Table N | ...`） |
| `replace_text` | `find`, `replace` | 只改匹配文本，保留 run 格式；`slide: "all"` 可全稿替换 |
| `move_slide` | `from`, `to` | 移动页序（1-based） |
| `delete_slide` | `slide` | 删除一页（不能删空整稿） |
| `add_slide` | `layout`, `title`… | 新增一页；`after`/`to` 定位置，可带 `bullets`/`source`/`notes` |
| `duplicate_slide` | `slide` | 复制一页；`after`/`to` 定位置 |
| `add_picture` | `path` | 插入图片；`rect`: `[x,y,w,h]`（英寸），可用 `replace` 替换旧图 |
| `add_table` | `headers`, `rows` | 插入原生可编辑表格，可带 `caption`/`rect` |
| `add_chart` | `type`, `categories`, `series`（或 `data_file`） | 插入原生图表；可带 `label`/`caption`/`source`/`unit`/`rect` |
| `set_chart_data` | `categories`, `series`（或 `data_file`） | 原地替换已有图表数据（`chart`: 0-based 索引），保留图表样式与位置 |

版式规则：`add_picture`/`add_table`/`add_chart` 默认使用版式的第二个内容占位符；只有一个正文占位符时自动把正文缩到左半、视觉放右半。标题/正文改长后只做**只调字号**的适配（不换字体、不改颜色）。

## 自动生成 ops（`edit` 不带 `--ops`）

`edit --work /app/work --out /app/output` 按以下顺序查找并生成 ops：

1. **case.json 结构化指令**：`ops`/`edits`/`edit_ops`/`operations`/`revision_ops`/`requested_changes` 等字段里的 op 对象；也支持逐页字段 `{slide, title}`、`{slide, notes}`、`{slide, source}`、`{slide, bullets/items}`、`{slide, replace}`（`find`/`replace` 或 `A -> B`）、`{slide, figure}`；以及 `instruction`/`description`/`text`/`change` 自然语言字段。
2. **task.md / case.json 的修改说明**：编辑/修订/反馈类标题下的条目，或带 `slide N` / `第 N 页` 的指令。支持中英文：改标题、写讲稿、补来源、替换文本、改要点、换图、移动/删除页。
3. **保守兜底（没有显式指令，或指令解析不出可执行的 op）**：
   - 修数字：草稿中不在论文里的数字，若论文里有同单位、词汇重叠高的候选，生成 `replace_text`；找不到可信候选就保留原值并写 limitation；
   - 通用章节标题（如“结果/方法/Background/Results”）替换成与页面正文最重叠的论文主张句；
   - 缺来源/来源为空 → 用正文匹配的论文页码与章节生成 `set_source`；
   - 缺讲稿、讲稿过短（< 35 字符）或少于 2 句、或含“草稿” → 生成 2–4 句 page-specific 讲稿；
   - 任务明确要求压缩/精简时压缩超长要点；
   - 显式要求换图时按图号从 `extract.json` 找图并 `add_picture`（有旧图则 `replace`）；
   - 上面都无改动时，对第一个内容页做保守打磨（在讲稿末尾补一句证据边界），确保产生可见编辑。
4. **记录**：`work/auto_edit_report.json` 记录 `source`、`parsed_instructions`、`ops_generated`、`ops_file`、`limitations`；`finalize` 会把它写入 `result.json.edit_generation`，并把 limitations 合并到 `result.json.limitations`/`uncertainty`。生成的 ops 文件保存为 `work/edits.auto.rN.json`，可直接复用或改写。

## 版本、回退、逐页 diff

- 每次 `build`/`edit`/`rollback` 在 `output/versions/<version>/` 写不可变快照（`deck.pptx`、`meta.json`、`slide_state.json`、`diff.json`、`diff.md`、`ops.json`）。
- `output/versions/index.json` 记录 `current`、`deliverable`、每个版本的 `parent`/`action`/`message`/`sha256`。`v0` 只用于初稿；没有初稿时第一次 `build` 是 `v1`。
- 每次 `edit` 独立校验：同位置未改动页的 slide XML/rels/notes 与母版/版式/主题逐字节不变；改动页页脚文字不变；结果在 `meta.isolation` 与 `change_log.md`。
- 常用命令：

```bash
python /skills/weekly-skill/scripts/acadeck.py history --out /app/output
python /skills/weekly-skill/scripts/acadeck.py diff --from v1 --to v2 --out /app/output --out-file /app/work/diff_v1_v2.md
python /skills/weekly-skill/scripts/acadeck.py rollback --to v1 --work /app/work --out /app/output
python /skills/weekly-skill/scripts/acadeck.py finalize --work /app/work --out /app/output --deliverable v2
```

- `rollback` 会**新建**一个版本（复制目标快照），不改写历史；回退后重新 `finalize` 指定交付版。
- `finalize` 默认把最新版设为交付版：`output/deck.pptx` = 交付版；`deliverable.json`、`version_history.json`、`change_log.md` 都标明版本号。
- 需要从旧版本分叉时用 `edit --base-version v1`；一般不要用。

## 编辑失败/隔离失败时

- 先看 `work/edit_attempts.jsonl` 的最后一条 error。
- 常见原因：`replace_text` 的 `find` 不在当前页；`set_text` 的 `shape` 名不存在；`add_picture` 路径相对 `work` 找不到；`add_slide` 的 `layout` 名不在模板；隔离校验失败（不要手改 pptx 绕过，回退后重跑）。
- 修正 ops 后重新 `edit`；上一轮失败不会留下半成品版本。
