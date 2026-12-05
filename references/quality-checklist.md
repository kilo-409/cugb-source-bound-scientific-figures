# Scientific figure quality checklist

## Evidence and scientific content

- [ ] Every entity and numeric annotation is present in, or explicitly marked as inferred from, identified input material.
- [ ] Names, abbreviations, counts, units, significant figures, and condition labels match the sources.
- [ ] Each arrow has the correct start/end entity and direction; split, merge, recycle, waste, and termination paths are complete.
- [ ] Main sequence, parallel branches, dependencies, loops, and stage numbers match the methods text.
- [ ] Apparatus ports and spatial relationships are not inferred from visual convenience.
- [ ] Biological source panels, organism/cell/molecule labels, scale information, and subpanel relationships are preserved when relevant.
- [ ] Chart points/bars come from actual source rows; axes, series, error bars, and legends map to declared columns.
- [ ] Missing, ambiguous, conflicting, and inferred content is visibly or structurally identified and explained.

## Layout and readability

- [ ] The figure answers the requested task rather than merely listing entities.
- [ ] Reading order is clear; unrelated arrows do not cross nodes; labels do not overlap or clip.
- [ ] Shapes and line styles have consistent meanings; every used flow kind appears in the legend and vice versa.
- [ ] Text remains legible at intended display size; color is not the only carrier of critical meaning.
- [ ] Colors have adequate contrast and are consistent between glyphs, arrows, and legend entries.

## Editable source and export

- [ ] SVG contains real text and grouped vector objects with stable IDs, not a bitmap screenshot.
- [ ] Existing-source edits preserve all unrelated IDs/layers and record each operation.
- [ ] PNG was rendered from the final SVG at the requested resolution and was visually inspected.
- [ ] PDF is a real export, opens with the intended page count/size, and uses available fonts without missing glyphs.
- [ ] IR/edit operations, source data, and scripts are sufficient to regenerate the same figure.
- [ ] Export reports state actual tools, versions, checks, failures, and remaining warnings.

## Result contract

- [ ] `case_id` and every original `output_contract` field are present in `result.json`.
- [ ] All declared artifacts exist under `/app/output`; paths are correct and roles are identified.
- [ ] Status is `complete`, `partial`, or `failed` according to actual completion.
- [ ] Sources, uncertainties, changes, and verification results are recorded without invented confirmation or scores.
