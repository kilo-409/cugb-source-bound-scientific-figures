# Source-bound Scientific Figures Skill

Version 1.0.0. A runtime Skill for experimental apparatus diagrams, process/material-flow figures, technical roadmaps, source-preserving SVG edits, and charts generated from actual source tables.

## What it provides

- A required evidence ledger linking scientific nodes, edges, annotations, and chart series to inspected files and precise locators.
- A JSON intermediate representation (IR) separating scientific content from layout.
- Mechanical checks for missing references, invalid endpoints, unintended cycles, inconsistent legends, node overlap, text/canvas overflow, and incomplete result contracts.
- Deterministic layered SVG generation with stable IDs, editable text, scientific apparatus glyphs, directed edges, and separate Inkscape-compatible layers.
- Exact-match SVG editing that refuses ambiguous targets, preserves unrelated objects, and records each operation.
- CSV/TSV line, scatter, and bar charts with explicit column mappings, row-level skip reports, editable SVG text, vector PDF, and 300 dpi PNG defaults.
- Real export discovery and verification using CairoSVG, Inkscape, rsvg-convert, MuPDF, or LibreOffice + ImageMagick.

## Installation in the evaluation runtime

Install this directory as `/skills/weekly-skill`. `SKILL.md` contains the agent workflow. Core validation, SVG construction/editing, inspection, and result checks require only Python 3.10+ standard-library modules. Chart generation requires Matplotlib. PNG/PDF export uses one of the renderers listed above; `pdfinfo`/`pdffonts` and `fc-match` provide additional checks when available.

No network service, private file, pre-extracted answer layer, or prepared official-case output is required.

## Minimal synthetic invocation

```bash
python3 /skills/weekly-skill/scripts/ir_validate.py \
  /skills/weekly-skill/examples/minimal/figure_ir.json
python3 /skills/weekly-skill/scripts/svg_build.py \
  /skills/weekly-skill/examples/minimal/figure_ir.json \
  --output /app/work/example.svg
python3 /skills/weekly-skill/scripts/export_svg.py \
  /app/work/example.svg --out-dir /app/work --basename example
```

The example is explicitly synthetic and demonstrates only the interface. It is not an official test case or result.

## Files

- `SKILL.md`: trigger conditions, evidence rules, production paths, exceptions, and final-output procedure.
- `references/ir-schema.md`: figure IR fields and layout semantics.
- `references/chart-spec.md`: source-table chart interface.
- `references/quality-checklist.md`: independent scientific/export review checklist.
- `scripts/inspect_sources.py`: source inventory, fingerprints, PDF text extraction, table and SVG inspection.
- `scripts/ir_validate.py`, `layout.py`, `svg_build.py`: IR validation and editable SVG construction.
- `scripts/svg_edit.py`: source-preserving SVG edits and audit records.
- `scripts/chart_build.py`: actual-data charts and mapping reports.
- `scripts/export_svg.py`: renderer fallback and mechanical export checks.
- `scripts/check_result.py`: original output-contract and artifact checks.
- `tests/test_tools.py`: nineteen synthetic regression tests covering scientific, editing, export, and contract failures.

## Self-test

```bash
python3 -m unittest discover -s /skills/weekly-skill/tests -v
```

Tests use temporary synthetic inputs. They do not contain or reproduce hidden cases.

## Scope and limitations

The Skill does not judge whether an experimental design is scientifically reasonable, fit numerical models, infer missing values, or guarantee scientific correctness from a successful file export. Native/agent visual comparison remains required. PDF or bitmap input alone is not treated as an editable vector original. When evidence is missing, ambiguous, or conflicting, the correct output is a partial figure with explicit uncertainty rather than an invented completion. Scientific and visual claims must remain at the strength supported by the supplied material.

No benchmark score or official comparison result is claimed in this repository.
