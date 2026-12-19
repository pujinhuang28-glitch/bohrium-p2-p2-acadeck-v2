# Examples (synthetic, clearly marked)

These examples are **synthetic** and are not official cases, hidden tests, or prepared answers. They show the input interface and the complete workflow. The binaries (`.pptx`, `.pdf`, `.png`) are generated at runtime and are **not** part of the submission package.

## 0. Generate the three synthetic inputs

Requires `python-pptx`, `reportlab`, and `matplotlib` or `Pillow`:

```bash
python /skills/weekly-skill/scripts/make_demo.py --out /app/work/demo_cases --variant all
```

It creates:

| Variant | What it exercises | Input files |
|---|---|---|
| `regular` | English paper + 16:9 template + data CSV; generate 8 slides with figures and a table, then one edit round | `case.json`, `task.md`, `paper.pdf`, `template.pptx`, `data/table1.csv` |
| `boundary` | Chinese paper + 4:3 template + 5-slide starting deck; edit mode (fix 99.9% → 12.5%, add sources/notes) | `case.json`, `task.md`, `paper.pdf`, `template.pptx`, `starting_deck.pptx` |
| `missing` | No template + malformed data CSV; graceful degradation | `case.json`, `task.md`, `paper.pdf`, `data/broken.csv` |

All data (12.5%, 5.1-fold, Table 1 values) are synthetic and are used only to test extraction, numeric checks, binding and editing.

## 1. Regular (one-command generate + edit)

`examples/sample_plan.json` is still available as a ready-to-review 8-page plan for the `regular` demo (marked `"example": true`), but the default path does not require it:

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /app/work/demo_cases/regular --work /app/work/reg_work --out /app/output/reg
python /skills/weekly-skill/scripts/acadeck.py edit --work /app/work/reg_work --out /app/output/reg
```

`build --input` runs prepare + quality plan + build + finalize. `edit` reads `/input` instructions (none in this synthetic case) and applies a conservative one-page notes polish, then finalizes.

Example run result (synthetic data, our local run):

- versions `v1` (build) → `v2` (edit); `deliverable_version = v2`
- 8 slides, template master/layout/theme parts 13/13 unchanged
- auto-selected visuals: Figure 1, Figure 2, Table 1 (one per page)
- `preview.pdf` has 8 pages, `preview/slide-01.png` … `slide-08.png` exist
- `status = complete`, 0 errors, 0 warnings
- `qa_report.json` checks: sources/pages, notes, numeric values, tables, images, rendered text, spatial fit, fonts

Explicit plan path remains available:

```bash
python /skills/weekly-skill/scripts/acadeck.py plan --work /app/work/reg_work
python /skills/weekly-skill/scripts/acadeck.py build --plan /app/work/reg_work/deck.plan.json --work /app/work/reg_work --out /app/output/reg
python /skills/weekly-skill/scripts/acadeck.py edit --ops /skills/weekly-skill/examples/sample_edits.json --work /app/work/reg_work --out /app/output/reg --finalize
```

## 2. Boundary (edit the supplied starting deck, Chinese, 4:3)

No plan and no hand-written ops are needed. `build --input` registers the starting deck as `v0` and finalizes it; `edit` reads the task.md/case.json instructions, fixes the number, fills missing sources/notes/titles, and finalizes:

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /app/work/demo_cases/boundary --work /app/work/bnd_work --out /app/output/bnd
python /skills/weekly-skill/scripts/acadeck.py edit --work /app/work/bnd_work --out /app/output/bnd
```

If you want an explicit round, `edit --ops /app/work/bnd_work/edits.r1.json --work /app/work/bnd_work --out /app/output/bnd --finalize` is still supported; the op schema is in `references/ops.md`.

Example run result (synthetic data, our local run):

- versions `v0` (starting deck) → `v1` (auto edit); `deliverable_version = v1`
- 5 slides, 4:3 preserved; template parts 14/14 unchanged; `status = complete`, 0 errors, 0 warnings
- auto ops 13: 4 titles, 1 number replacement (99.9% → 12.5%), 5 notes, 3 sources
- `preview.pdf` 5 pages, 5 PNGs; notes 5/5; sources 5/5; numbers 23/23

## 3. Missing / abnormal (degraded path)

```bash
python /skills/weekly-skill/scripts/acadeck.py build --input /app/work/demo_cases/missing --work /app/work/mis_work --out /app/output/mis
python /skills/weekly-skill/scripts/acadeck.py edit --work /app/work/mis_work --out /app/output/mis
```

Example run result (synthetic data, our local run):

- 6 slides; no template → built-in fallback layout; `template_used = false`
- malformed CSV is not auto-charted; no fabricated curve or placeholder
- `status = partial`; `template_fallback` and other limitations are visible in `result.json.qa` / `limitations`
- to exercise the chart/figure rejection paths, put a `chart` with `data_file: "data/broken.csv"` or a missing `figure.path` into the plan; build skips it and writes `chart_data_invalid` / `missing_figure` (covered by `chart_util.py --self-test` and `deck_build.py --self-test`)
- `preview.pdf` 6 pages and 6 PNGs are still produced; `result.json` contract fields are complete

## Files in this folder

- `sample_plan.json`: 8-page example plan for the `regular` demo; `"example": true`.
- `sample_edits.json`: one example edit round for the `regular` demo; `"example": true`.
- `README.md`: this file.

No `.pptx`, `.pdf`, `.png` or other binary is shipped in the submission. The `examples/` files are text only.
