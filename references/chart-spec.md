# Chart specification

Use `chart_build.py SPEC.json --out-dir OUTPUT_DIR`. The builder reads actual CSV/TSV data with the standard-library CSV module and uses Matplotlib without parsing numeric values through an LLM. It does not impute missing observations.

## Example (synthetic interface illustration only)

```json
{
  "schema_version": "1.0",
  "case_id": "synthetic-example",
  "data": "/input/source_table.csv",
  "delimiter": ",",
  "chart_type": "line",
  "title": "Source-bound response",
  "x_label": "Time (min)",
  "y_label": "Response (a.u.)",
  "series": [
    {
      "id": "series1",
      "label": "Condition A",
      "x_column": "time_min",
      "y_column": "response_au",
      "color": "#0072B2",
      "marker": "o",
      "source_ids": ["S1"]
    }
  ],
  "sources": [
    {
      "id": "S1",
      "file": "source_table.csv",
      "locator": "columns time_min and response_au; all complete rows",
      "version": "SHA-256 recorded by inspection"
    }
  ],
  "width_in": 7.2,
  "height_in": 4.8,
  "dpi": 300,
  "font_family": "DejaVu Sans",
  "output_basename": "chart"
}
```

## Fields

- `chart_type`: `line`, `scatter`, or `bar`.
- `data`: actual readable CSV/TSV path. `delimiter` defaults to comma; use `\t` for TSV.
- `series`: one or more series. Each needs `id`, `label`, `x_column`, `y_column`, and `source_ids`. Optional `color`, `marker`, `linestyle`, and `y_error_column`.
- For a bar chart, `x_column` may contain categorical strings. Line and scatter x values must be numeric. Preserve source row order unless `sort_x: true` is explicitly set.
- Optional `x_label`, `y_label`, `title`, `x_unit`, `y_unit`, `width_in`, `height_in`, `dpi`, `font_family`, `legend` (Boolean), `y_log` (Boolean), and `output_basename`.
- Optional `sources`: evidence ledger copied into the mapping report.
- Optional `changes` and `uncertainties`: retained in the mapping report.

The output includes `chart.svg`, `chart.pdf`, `chart.png`, and `chart_mapping.json`. The mapping report contains SHA-256 and row counts for the data, exact source columns, used/skipped row numbers, numeric ranges, axis mapping, renderer/font settings, output sizes, uncertainties, and changes. Inspect the actual PNG and check every axis/legend/value mapping against the source table.

Never convert nonnumeric entries to zero. Rows missing required x/y values are skipped individually and reported with their original row numbers; any skipped row makes the chart status `partial` and the CLI returns 3. If no complete rows remain, the script fails. Duplicate categories within a bar series are rejected rather than overplotted. Error bars require a real source column; do not derive uncertainties from visual estimates. All series `source_ids` must resolve to a nonempty source ledger whose files exist under the declared source root. Each series must cite the exact fingerprinted data file being plotted; citing only a different table or paper does not satisfy the data mapping.
