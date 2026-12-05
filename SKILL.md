---
name: source-bound-scientific-figures
description: Build or edit evidence-traceable experimental apparatus diagrams, process/material-flow diagrams, technical roadmaps, and data charts from papers and source files. Use when a task requires an editable scientific figure plus SVG/PNG/PDF exports, source-preserving SVG edits, provenance, uncertainty, and reproducible validation.
---

# Source-bound scientific figures

Convert the **actual input material** into a usable figure and an editable source, not into a textual description or a decorative approximation. Preserve scientific entities, connections, direction, sequence, quantities, and source mappings. Never complete missing apparatus, biological mechanisms, values, or connections from domain convention.

## 1. Read the runtime contract first

1. Read `/input/task.md`, `/input/case.json`, and every file referenced or supplied with the case. Use `case_id` and **all fields in the original `output_contract` verbatim** in the final `/app/output/result.json`; do not replace that contract with the example schema below.
2. Read `/input/**/environment/resources.yaml` or `/app/**/environment/resources.yaml` if present. Discover actual files and tools; do not infer their availability from resource labels.
3. Work only under `/app/work`; put final artifacts under `/app/output`. Keep intermediates out of the final output unless they are required evidence.
4. Within the first work steps, save an honest partial `result.json` with `case_id`, the required contract fields, current status, completed artifacts, uncertainties, and change records. Improve it incrementally. Do not wait until the end to save deliverables.
5. Inventory and fingerprint the sources:

```bash
python3 /skills/weekly-skill/scripts/inspect_sources.py \
  --input /input --work /app/work/source_inspection
```

For PDFs, inspect both extracted text and rendered pages containing the relevant method/figure. Text extraction alone misses arrow direction, spatial relations, labels embedded in images, and subpanel structure. Useful available commands are normally `pdftotext -layout`, `pdftoppm -png -r 160`, and `pdfinfo`; verify them before use. Record page numbers and subpanel labels. For CSV/TSV, inspect headers, units, row counts, missing values, and actual numeric ranges. For SVG, inspect object IDs, groups, text nodes, viewBox, and embedded images.

## 2. Establish evidence before drawing

Create `/app/work/figure_ir.json` using `references/ir-schema.md`. The intermediate representation (IR) is the single source for nodes, edges, groups, legends, and source mappings.

Every scientifically consequential node, edge, chart series, and inserted annotation must have one or more `source_ids`. Each source needs a real filename and a precise locator (page/section/paragraph, table/row/column, SVG element ID, or data filename plus columns). Short quotations are evidence, not substitutes for inspecting the original context.

Apply these rules:

- **Observed:** explicitly stated or visible in the source; cite it and draw normally.
- **Inferred:** necessary interpretation of source evidence; mark `status: inferred`, explain the basis, and use a dashed outline or an explicit note where appropriate.
- **Missing:** required information absent from the material; do not invent it. Use a neutral placeholder only if the task permits, label it `not specified`, and record an uncertainty.
- **Ambiguous:** two or more readings remain possible; choose no silent resolution. Record alternatives and, if a drawing is still possible, use a question mark/dashed relation tied to the uncertainty.
- **Conflict:** sources disagree; retain both locators and values, state which task-authorized source takes precedence, and flag the conflict. Never average conflicting values.
- Preserve singular/plural counts, replicate numbering, input/output ports, split/merge/recycle/waste paths, loops, branch dependencies, and termination conditions. A visually convenient extra connection is an error.
- Use the source's terminology and numerical precision. Keep values with units; do not silently convert or round them.

## 3. Choose the least destructive production path

### A. Existing editable SVG: preserve and edit

If an original SVG is supplied and the task asks for an edit, **do not redraw it from scratch or rasterize it**. Copy it to the output and apply only authorized operations:

```bash
python3 /skills/weekly-skill/scripts/svg_edit.py \
  --input /path/to/original.svg \
  --operations /app/work/edits.json --source-root /input \
  --output /app/output/figure_edited.svg \
  --report /app/output/edit_report.json
```

Use stable element IDs where possible. Keep untouched layers, groups, paths, gradients, masks, and embedded images. The operations JSON must contain `sources` (the same verified evidence ledger used by IR) and `operations`; scientific edits require resolved `source_ids` and a reason. Pure `move` operations or `set_attribute` with `cosmetic: true` are allowed for layout only. Pass `--source-root /input` when evidence resides there. The edit report records original IDs, complete operations, source IDs, reasons, failures, and subtree-level modified/removed/added/genuinely untouched IDs. An operation that cannot be matched uniquely must fail rather than modify a similar-looking object. Do not truncate a requested label to make an edit fit.

### B. New apparatus, flow, or roadmap: build from IR

```bash
python3 /skills/weekly-skill/scripts/ir_validate.py \
  /app/work/figure_ir.json --source-root /input --report /app/work/ir_validation.json
python3 /skills/weekly-skill/scripts/svg_build.py \
  /app/work/figure_ir.json --source-root /input --output /app/output/figure.svg
python3 /skills/weekly-skill/scripts/export_svg.py \
  /app/output/figure.svg --out-dir /app/output --basename figure \
  --png-width 4800 --report /app/output/export_report.json
```

`svg_build.py` retains explicit coordinates or computes a deterministic layered layout when positions are omitted. Use node `rank` and `group` to control stage order; mark true recycle/back edges as `loop: true`. Use `kind: material`, `energy`, `information`, `sequence`, or `waste` consistently in edges and legends. Prefer apparatus glyphs (`reactor`, `flask`, `beaker`, `pump`, `valve`, `sensor`, `cylinder`, `filter`) only when they match the source; otherwise use neutral shapes.

The SVG contains separate group/edge/node/annotation layers, stable IDs, editable text, and the IR in `<metadata>`. It is the editable master. Do not submit a PNG as the source.

### C. Chart from actual source data

Use the source table directly. Prepare a chart specification following `references/chart-spec.md`, then run:

```bash
python3 /skills/weekly-skill/scripts/chart_build.py \
  /app/work/chart_spec.json --source-root /input --out-dir /app/output/chart
```

This produces an editable SVG (text remains text), vector PDF, PNG, and a data-mapping/export report. It supports line, scatter, and bar charts, multiple series, and source-column mapping. It never fabricates missing rows, overplots duplicate bar categories, or silently imputes values. Skipped rows make chart status `partial` and produce exit code 3; inspect each skipped source row and carry the limitation into `result.json` unless the task explicitly authorizes the omission. If a supplied chart must be edited rather than regenerated, prefer path A when its SVG source exists; otherwise explain why source-preserving editing was impossible and rebuild only from actual data.

### D. PDF, raster, or non-SVG source only

A PDF or bitmap is not an editable vector source. Inspect it, then create a new evidence-bound SVG and state that the original was used as visual evidence rather than claiming a source-preserving edit. If an editable Office document is requested, use the available Office tooling and also render a real PDF/PNG preview; verify that the output opens. Do not label a format conversion as scientific verification.

## 4. Validate science and rendering separately

Scientific validation and export validation answer different questions; both are required.

1. Run `ir_validate.py` for new IR figures. Resolve all errors. Warnings that remain must be explained in `result.json`.
2. Compare the output visually with the source page/artifact at a readable zoom. Check every label, count, connection endpoint, arrowhead, branch, loop, sequence number, legend entry, and numerical annotation against its evidence. Do not claim a pixel-identical match unless it was actually measured.
3. Run `export_svg.py` after every SVG creation/edit. It discovers CairoSVG, Inkscape, `rsvg-convert`, MuPDF, or LibreOffice + ImageMagick; records the renderer actually used; checks XML, dimensions, blank PNG, PDF page count, font substitution/embedding where tools permit, and PDF text extraction. These are mechanical checks, not proof of scientific correctness or glyph coverage. Fresh temporary outputs prevent stale files from being counted as successful exports. A fallback failure is reported, not concealed.
4. Use a font available through `fc-match`, with CJK fallback when Chinese text occurs. Requested default: 1600 × 900 SVG canvas for landscape apparatus/route figures unless the task specifies otherwise; PNG width 4800 px (approximately 300 dpi at 16 inches); vector PDF. Follow explicit task dimensions over these defaults.
5. Inspect the final PNG, not only the SVG. Look for clipping, overlap, empty labels, missing glyphs, tiny text, arrows crossing unrelated nodes, legend/color mismatch, and canvas overflow. Iterate on the IR or edit operations and regenerate.

## 5. Final output and result.json

At minimum, retain the requested editable master(s), real PNG/PDF export(s), `export_report.json`, source/evidence mapping, uncertainties, and change records. For IR figures, copy the final IR to `/app/output/figure_ir.json`; for chart figures, retain the chart spec and data-mapping report; for edits, retain the operations and edit report. Name additional files clearly and reference them from `result.json`.

Before finishing:

```bash
python3 /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --report /app/work/result_check.json
```

The final `result.json` must use the original output-contract fields and include, directly or within the contract's permitted fields:

- `case_id` and an honest `status` (`complete`, `partial`, or `failed`);
- main artifact paths and editable/export roles;
- source inventory and element-level source mappings or a path to them;
- verification performed and its actual results, including renderer and versions when available;
- uncertainties, missing/ambiguous/conflicting evidence, and any unverified visual judgement;
- changes made, including source-preserving edit operations and unresolved warnings.

`complete` means every required figure/edit/export was produced and checked. Use `partial` when a usable artifact exists but evidence or exports remain unresolved. Use `failed` when no usable requested artifact exists. Never invent benchmark scores, human confirmation, software state, or comparison results.

## 6. Failure handling and efficiency

- If a file is missing, report exactly which required file is absent; do not substitute a same-named memory reconstruction.
- If PDF text is empty or garbled, render and OCR/inspect the relevant page. Record OCR-derived text as less certain until checked against the page image.
- If a font or renderer is unavailable, discover an installed alternative and record it. Keep the editable SVG even if PDF export fails.
- If the canvas overflows or labels collide, adjust ranks, canvas, or layout coordinates without changing scientific content. The builder never shortens scientific labels with ellipses; fit the complete text or return a layout error.
- If the same export strategy fails twice, stop repeating it; use a different installed renderer and preserve the error in the report.
- Prefer deterministic scripts over manual coordinate tweaking. Reuse one IR and regenerate all exports after corrections.

## Minimal synthetic example (not an official case)

`examples/minimal/` contains a two-step synthetic apparatus IR and source text. It demonstrates the interface only; it is not a prepared answer or an official result.

```bash
python3 /skills/weekly-skill/scripts/ir_validate.py \
  /skills/weekly-skill/examples/minimal/figure_ir.json
python3 /skills/weekly-skill/scripts/svg_build.py \
  /skills/weekly-skill/examples/minimal/figure_ir.json \
  --output /app/work/example.svg
```

See `references/ir-schema.md`, `references/chart-spec.md`, and `references/quality-checklist.md` for field definitions and review criteria. Maintenance version: 1.0.0. Core build/edit/validation scripts use the Python standard library; charting requires Matplotlib, and PDF/PNG export uses an installed renderer discovered at runtime.
