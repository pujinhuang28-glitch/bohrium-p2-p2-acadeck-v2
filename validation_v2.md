# v2 本地验证记录（合成案例，非官方分数）

环境：Windows 11、Python 3.11.16、python-pptx 1.0.2、PyMuPDF 1.28.2、LibreOffice 26.8.1.1。
运行目录：`work/P2/runs_v2/`；二进制产物未放入提交包，下列数字均来自本地实际回读的 `result.json` 与 ZIP 比较。

## 命令

```bash
# 常规（英文论文 + 16:9 模板，8 页）
python submission/scripts/acadeck.py build --input selftest_data/regular --work runs_v2/regular/work --out runs_v2/regular/output
python submission/scripts/acadeck.py edit --work runs_v2/regular/work --out runs_v2/regular/output

# 边界（中文论文 + 4:3 模板 + 5 页初稿）
python submission/scripts/acadeck.py build --input selftest_data/boundary --work runs_v2/boundary/work --out runs_v2/boundary/output
python submission/scripts/acadeck.py edit --work runs_v2/boundary/work --out runs_v2/boundary/output

# 异常（无模板 + 坏 CSV）
python submission/scripts/acadeck.py build --input selftest_data/missing --work runs_v2/missing/work --out runs_v2/missing/output
python submission/scripts/acadeck.py edit --work runs_v2/missing/work --out runs_v2/missing/output

# 显式隔离轮（只改第 2 页标题 + 讲稿）
python submission/scripts/acadeck.py build --input selftest_data/regular --work runs_v2/regular_iso/work --out runs_v2/regular_iso/output --no-finalize
python submission/scripts/acadeck.py edit --ops baseline/isolation_ops.json --work runs_v2/regular_iso/work --out runs_v2/regular_iso/output --finalize
```

## 结果

| 案例 | status | 页数 | error/warning | 模板部件 | 来源 | 数字 | 溢出 | 讲稿 | 版本 |
|---|---|---:|---|---:|---:|---:|---:|---|---|
| regular | complete | 8 | 0 / 0 | 13/13 | 8/8 | 62/62 | 0 | 8/8（3–4 句，155–297 字符） | v1 build → v2 edit |
| boundary | complete | 5 | 0 / 0 | 14/14 | 5/5 | 23/23 | 0 | 5/5（3–4 句，41–88 字符） | v0 → v1（13 个自动 ops） |
| missing | partial（预期） | 6 | 1 / 0（`template_fallback`） | 0/0（无模板） | 6/6 | 24/24 | 0 | 6/6 | v1 → v2 |
| regular_iso | complete | 8 | 0 / 0 | 26/26（编辑后） | 8/8 | 62/62 | 0 | 8/8 | v1 → v2（1 changed, 7 unchanged） |

- regular 自动选中 Figure 1、Figure 2、Table 1；`preview.pdf` 8 页、PNG 8。
- boundary 自动把草稿 99.9% 修正为论文 12.5%；`preview.pdf` 5 页、PNG 5。
- missing 无模板使用兜底版式并 `partial`；未伪造图表/图片；`preview.pdf` 6 页、PNG 6。
- regular_iso 的其它 7 页 28/28 个 slide XML/rels/notes 部件逐字节一致，模板 26/26 部件逐字节一致，`isolation.status=verified`。

## 基线对照（同论文 `selftest_data/regular/paper.pdf` + 同模板 `template.pptx`）

- 基线：`baseline/make_baseline.py` 不加载 Skill，直接用 PyMuPDF + python-pptx 写 8 页；`baseline/measure_metrics.py` 用同一套审计回读。
- 页数 8 vs 8；来源覆盖率 100% vs 100%；数字一致率 100% vs 100%；溢出 0 vs 0；
- 讲稿覆盖率（≥2 句且 ≥40 字符）0/8 (0%) vs 8/8 (100%)（基线每页 64 字符、1 句通用话；本 Skill 3–4 句、155–297 字符）；
- 改第 2 页标题+讲稿后其它页字节一致率 28/28 (100%) vs 28/28 (100%)；模板部件 26/26 (100%) vs 26/26 (100%)；
- 版本数 1 vs 2；最终状态 `complete` vs `complete`。基线在硬指标上并不差；本 Skill 的增益在自动证据/审计、讲稿质量、不可变版本与回退、显式 limitations 与可验证的隔离报告。

## 自检

- 8 个脚本 `--self-test`：4+5+5+3+5+5+5+4 = 36 项全过，0 failed。
- `kit/selfcheck.py submission`：13 项检查，0 ERROR / 0 WARN；无 `__pycache__`、无二进制。
