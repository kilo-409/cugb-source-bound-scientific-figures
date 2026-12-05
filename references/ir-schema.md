# Figure IR schema (version 1.0)

The IR is UTF-8 JSON. Coordinates are SVG user units. All IDs must match `[A-Za-z_][A-Za-z0-9_.-]*`. Use stable IDs because they become SVG element IDs and evidence anchors.

## Top-level object

- `schema_version` (string): use `"1.0"`.
- `case_id` (string): copy from the actual case.
- `title` (string): visible figure title; omit or use an empty string if the task requires no title.
- `canvas` (object): `width` and `height` are positive numbers; optional `background` (default `#FFFFFF`) and `font_family`.
- `sources` (array of Source): evidence ledger. Required for source-bound work.
- `nodes` (array of Node): scientific entities, stages, inputs, outputs, and annotations that need connections.
- `edges` (array of Edge): directed relations.
- `groups` (optional array of Group): stage containers or spatial regions.
- `legends` (optional array): entries with `kind`, `label`, and optional `color`; each kind must match an actual edge kind.
- `annotations` (optional array): text notes with `id`, `text`, `x`, `y`, optional `font_size`, `source_ids`, and `status`.
- `uncertainties` (optional array): `id`, `description`, optional `affected_ids`, and `status` (`missing`, `ambiguous`, `conflict`, `inferred`, or `unresolved`).
- `changes` (optional array): `description`, optional `target_ids`, `source_ids`, and `reason`.

## Source

```json
{
  "id": "S1",
  "file": "paper.pdf",
  "locator": "p. 4, Methods, paragraph 2",
  "quote": "Short source excerpt when useful",
  "version": "source version, DOI, or SHA-256 when available",
  "kind": "paper|text|table|figure|data|svg|other"
}
```

`file` and `locator` must identify actual supplied material. The file must exist under `/input` (or an explicitly supplied `--source-root`); validation records its SHA-256. Do not cite a source that was not inspected. A quotation is optional and must be verbatim.

## Node

Required: `id`, `label`, `kind`, and `source_ids` for scientific entities.

Optional layout fields:

- `x`, `y`, `w`, `h`: top-left coordinates and dimensions. Supply `x` and `y` together; `w` and `h` are optional together and default to `190` and `88`.
- `rank`: nonnegative integer for deterministic left-to-right layered layout. Nodes without rank are topologically ranked; true back edges should be `loop: true` so they do not create a false cycle.
- `group`: parent group ID. Group bounds may be computed from member nodes.
- `shape`: `round_rect` (default), `rect`, `ellipse`, `diamond`, `cylinder`, `reactor`, `flask`, `beaker`, `pump`, `valve`, `sensor`, `filter`, or `document`.
- `sublabel`: secondary line such as a condition or quantity. Keep units in the text.
- `status`: `observed` (default), `inferred`, `missing`, `ambiguous`, or `conflict`.
- `fill`, `stroke`, `text_color`, `font_size`: optional style overrides. Use accessible contrast and keep semantic color use consistent.

`kind` examples: `apparatus`, `process`, `input`, `output`, `decision`, `milestone`, `data`, `organism`, `molecule`, `cell`, or `annotation`. `kind` is semantic; `shape` controls the glyph.

## Edge

```json
{
  "id": "E1",
  "from": "pump",
  "to": "reactor",
  "kind": "material",
  "label": "feed",
  "source_ids": ["S1"],
  "route": "orthogonal",
  "loop": false,
  "bidirectional": false,
  "status": "observed"
}
```

- `from` and `to` are node IDs; self-loops are allowed only when explicitly present in evidence.
- `kind`: `material`, `energy`, `information`, `sequence`, or `waste`.
- `route`: `orthogonal` (default), `straight`, or `polyline`.
- `points`: optional intermediate `[x, y]` points for `polyline`, or for manually constrained orthogonal routes.
- `loop: true` marks a real recycle/back relation and excludes it from topological ranking.
- `bidirectional: true` adds arrowheads at both ends only when supported by evidence.

Every edge is directed. Do not encode an undirected association as two guessed arrows; use a labelled straight edge only if the task and source support the relation, and document the interpretation. Every non-observed node, edge, or annotation must be listed in the `affected_ids` of a specific uncertainty entry. Scientific annotations also require `source_ids`.

## Group

Required: `id`, `label`, `kind` (usually `stage` or `region`). Optional explicit `x`, `y`, `w`, `h`; otherwise bounds are computed from nodes whose `group` matches. Optional `source_ids`, `fill`, and `stroke`. Groups must not be used to imply a sequence that contradicts edge ranks.

## Layout defaults

The builder uses a 1600 × 900 canvas unless specified, 90 px outer margins, 120 px title clearance, and 95 px bottom clearance for legends/notes. Explicit positions are preserved. Automatic layout ranks nodes left to right and centers same-rank nodes vertically. Use explicit `rank` for parallel branches and milestones. The validator reports out-of-canvas objects, likely node overlaps, invalid references, missing source files, unsupported loops, legends without matching edges, and text overflow. Complete labels are never silently truncated; an overfull label is an error requiring a layout/canvas correction or an explicitly task-authorized text change.
