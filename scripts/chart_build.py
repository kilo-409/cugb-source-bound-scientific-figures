#!/usr/bin/env python3
"""Render editable SVG/vector PDF/PNG charts from actual delimited source data."""
from __future__ import annotations

import argparse
import csv
import importlib
import json
import math
import sys
from pathlib import Path
from typing import Any

from common import dump_json, file_record, load_json, sha256_file, valid_id
from evidence import default_source_root, targeted_uncertainties, validate_ledger

PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000"]


def finite_number(value: Any) -> float:
    number = float(str(value).strip())
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return number


def read_rows(path: Path, delimiter: str) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        if not reader.fieldnames:
            raise ValueError("Source table has no header")
        return list(reader.fieldnames), [dict(row) for row in reader]


def extract_series(series: dict[str, Any], rows: list[dict[str, str]], headers: list[str], chart_type: str) -> dict[str, Any]:
    for key in ("id", "label", "x_column", "y_column"):
        if not series.get(key):
            raise ValueError(f"Series requires {key}")
    if not valid_id(series["id"]):
        raise ValueError(f"Invalid series ID {series['id']}")
    for key in ("x_column", "y_column", "y_error_column"):
        if series.get(key) and series[key] not in headers:
            raise ValueError(f"Series {series['id']}: source column not found: {series[key]}")
    if not isinstance(series.get("source_ids"), list) or not series["source_ids"] or not all(isinstance(ref, str) and ref for ref in series["source_ids"]):
        raise ValueError(f"Series {series['id']} requires a nonempty source_ids array")
    x_values: list[Any] = []
    y_values: list[float] = []
    errors: list[float] = []
    used_rows: list[int] = []
    skipped: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=2):
        try:
            x_raw, y_raw = row.get(series["x_column"]), row.get(series["y_column"])
            if x_raw is None or y_raw is None or not str(x_raw).strip() or not str(y_raw).strip():
                raise ValueError("missing required x/y")
            x: Any = str(x_raw).strip() if chart_type == "bar" else finite_number(x_raw)
            y = finite_number(y_raw)
            if series.get("y_error_column"):
                error = finite_number(row.get(series["y_error_column"]))
                if error < 0:
                    raise ValueError("negative error bar")
            else:
                error = None
        except (ValueError, TypeError) as exc:
            skipped.append({"source_row": index, "reason": str(exc)})
            continue
        x_values.append(x)
        y_values.append(y)
        if error is not None:
            errors.append(error)
        used_rows.append(index)
    if not used_rows:
        raise ValueError(f"Series {series['id']} has no complete numeric rows")
    combined = list(zip(x_values, y_values, errors if errors else [None] * len(y_values), used_rows))
    if series.get("sort_x"):
        combined.sort(key=lambda item: item[0])
    return {
        **series, "x": [item[0] for item in combined], "y": [item[1] for item in combined],
        "yerr": [item[2] for item in combined] if errors else None,
        "used_rows": [item[3] for item in combined], "skipped_rows": skipped,
        "x_range": [min(x_values), max(x_values)] if chart_type != "bar" else None,
        "y_range": [min(y_values), max(y_values)],
    }


def render(spec: dict[str, Any], out_dir: Path, source_root: str | Path | None = None) -> dict[str, Any]:
    if spec.get("schema_version") != "1.0":
        raise ValueError("chart schema_version must be '1.0'")
    if not isinstance(spec.get("case_id"), str) or not spec.get("case_id"):
        raise ValueError("chart case_id is required")
    chart_type = spec.get("chart_type")
    if chart_type not in {"line", "scatter", "bar"}:
        raise ValueError("chart_type must be line, scatter, or bar")
    raw_data_path = Path(spec["data"])
    if raw_data_path.is_absolute():
        data_path = raw_data_path.resolve()
        inferred_root = data_path.parent
    else:
        inferred_root = Path(source_root).resolve() if source_root else (Path("/input").resolve() if Path("/input").is_dir() else Path.cwd().resolve())
        data_path = (inferred_root / raw_data_path).resolve()
    ledger_root = Path(source_root).resolve() if source_root else inferred_root
    verified_sources, ledger_errors = validate_ledger(spec.get("sources"), ledger_root, verify_files=True)
    if ledger_errors:
        raise ValueError(json.dumps(ledger_errors, ensure_ascii=False))
    declared_sources = {source["id"] for source in verified_sources}
    data_source_ids = {source["id"] for source in verified_sources if Path(source["resolved_path"]) == data_path}
    if not data_source_ids:
        raise ValueError(f"The plotted data file {data_path} must be fingerprinted as at least one source ledger entry")
    uncertainty_targets = targeted_uncertainties(spec)
    delimiter = spec.get("delimiter", "\t" if data_path.suffix.lower() == ".tsv" else ",")
    headers, rows = read_rows(data_path, delimiter)
    raw_series = spec.get("series")
    if not isinstance(raw_series, list) or not raw_series:
        raise ValueError("At least one chart series is required")
    series = [extract_series(item, rows, headers, chart_type) for item in raw_series]
    if len({item["id"] for item in series}) != len(series):
        raise ValueError("Series IDs must be unique")
    for item in series:
        unknown = set(item["source_ids"]) - declared_sources
        if unknown:
            raise ValueError(f"Series {item['id']} has undeclared source IDs: {sorted(unknown)}")
        if not set(item["source_ids"]).intersection(data_source_ids):
            raise ValueError(f"Series {item['id']} must cite the actual plotted data file, not only a different source")
        if item.get("status", "observed") != "observed" and item["id"] not in uncertainty_targets:
            raise ValueError(f"Non-observed series {item['id']} requires a targeted uncertainty")
    if chart_type == "bar":
        for item in series:
            duplicates = sorted({value for value in item["x"] if item["x"].count(value) > 1})
            if duplicates:
                raise ValueError(f"Bar series {item['id']} has duplicate categories {duplicates}; replicates/aggregation must be explicitly redesigned, never overplotted")
    if spec.get("y_log") and any(value <= 0 for item in series for value in item["y"]):
        raise ValueError("Logarithmic y axis requires positive source values")
    matplotlib = importlib.import_module("matplotlib")
    matplotlib.use("Agg")
    pyplot = importlib.import_module("matplotlib.pyplot")
    matplotlib.rcParams.update({
        "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42,
        "font.family": spec.get("font_family", "DejaVu Sans"),
        "axes.linewidth": 0.9, "font.size": spec.get("font_size", 10),
        "axes.titlesize": spec.get("title_size", 12), "axes.labelsize": spec.get("axis_label_size", 11),
        "savefig.facecolor": "white", "figure.facecolor": "white",
    })
    figure, axis = pyplot.subplots(
        figsize=(float(spec.get("width_in", 7.2)), float(spec.get("height_in", 4.8))),
        constrained_layout=True,
    )
    categories: list[str] = []
    if chart_type == "bar":
        for item in series:
            for value in item["x"]:
                if value not in categories:
                    categories.append(value)
        if not categories:
            raise ValueError("Bar chart has no categories")
    bar_width = 0.8 / len(series)
    for index, item in enumerate(series):
        color = item.get("color", PALETTE[index % len(PALETTE)])
        marker = item.get("marker", "o")
        if chart_type == "bar":
            positions = [categories.index(value) + (index - (len(series) - 1) / 2) * bar_width for value in item["x"]]
            axis.bar(positions, item["y"], width=bar_width * 0.92, label=item["label"], color=color,
                     yerr=item["yerr"], capsize=3 if item["yerr"] else 0, edgecolor="none")
        elif chart_type == "line":
            axis.errorbar(item["x"], item["y"], yerr=item["yerr"], label=item["label"], color=color,
                          marker=marker, linewidth=1.7, markersize=4.5, capsize=3 if item["yerr"] else 0,
                          linestyle=item.get("linestyle", "-"))
        else:
            if item["yerr"]:
                axis.errorbar(item["x"], item["y"], yerr=item["yerr"], color=color, linestyle="none",
                              marker=marker, markersize=5, capsize=3, label=item["label"], alpha=0.9)
            else:
                axis.scatter(item["x"], item["y"], label=item["label"], color=color, marker=marker, s=34, alpha=0.9)
    if chart_type == "bar":
        axis.set_xticks(range(len(categories)), categories)
    def axis_label(label_key: str, unit_key: str) -> str:
        label, unit = str(spec.get(label_key, "")), str(spec.get(unit_key, ""))
        return f"{label} ({unit})" if label and unit and unit not in label else label
    axis.set_xlabel(axis_label("x_label", "x_unit"))
    axis.set_ylabel(axis_label("y_label", "y_unit"))
    if spec.get("title"):
        axis.set_title(str(spec["title"]), fontweight="semibold")
    if spec.get("y_log"):
        axis.set_yscale("log")
    axis.grid(axis="y", color="#D9DEE3", linewidth=0.7, alpha=0.8)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    if spec.get("legend", True) and (len(series) > 1 or any(item["label"] for item in series)):
        axis.legend(frameon=False, fontsize=spec.get("legend_size", 9))
    out_dir.mkdir(parents=True, exist_ok=True)
    basename = spec.get("output_basename", "chart")
    if not valid_id(basename):
        raise ValueError("output_basename must be a valid identifier")
    svg, pdf, png = (out_dir / f"{basename}.{suffix}" for suffix in ("svg", "pdf", "png"))
    figure.savefig(svg, format="svg", metadata={"Title": str(spec.get("title", basename)), "Description": "Editable SVG; data mapping in accompanying JSON"})
    figure.savefig(pdf, format="pdf", metadata={"Title": str(spec.get("title", basename)), "Subject": "Source-data chart"})
    figure.savefig(png, format="png", dpi=int(spec.get("dpi", 300)))
    pyplot.close(figure)
    skipped_total = sum(len(item["skipped_rows"]) for item in series)
    mapping = {
        "status": "partial" if skipped_total else "complete", "case_id": spec.get("case_id"), "schema_version": "1.0",
        "data": {"path": str(data_path), "sha256": sha256_file(data_path), "headers": headers, "data_row_count": len(rows)},
        "chart_type": chart_type, "x_label": axis_label("x_label", "x_unit"), "y_label": axis_label("y_label", "y_unit"),
        "series": [
            {key: value for key, value in item.items() if key not in {"x", "y", "yerr"}}
            | {"plotted_row_count": len(item["used_rows"]), "skipped_row_count": len(item["skipped_rows"])}
            for item in series
        ],
        "sources": verified_sources, "uncertainties": spec.get("uncertainties", []), "changes": spec.get("changes", []),
        "limitations": ([f"{skipped_total} source rows were not plotted; inspect every skipped-row reason before use."] if skipped_total else []),
        "rendering": {"library": "Matplotlib", "version": matplotlib.__version__, "svg_fonttype": "none", "pdf_fonttype": 42,
                      "dpi": int(spec.get("dpi", 300)), "figure_inches": [float(spec.get("width_in", 7.2)), float(spec.get("height_in", 4.8))]},
        "artifacts": [file_record(svg), file_record(pdf), file_record(png)],
        "scientific_verification": "Pending native visual/source inspection; successful export alone does not verify scientific correctness.",
    }
    dump_json(out_dir / f"{basename}_mapping.json", mapping)
    dump_json(out_dir / f"{basename}_spec.json", spec)
    return mapping


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", help="Chart specification JSON")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--source-root", help="Root containing data and evidence files; default /input or spec directory")
    args = parser.parse_args()
    try:
        mapping = render(load_json(args.spec), Path(args.out_dir).resolve(), source_root=args.source_root or default_source_root(args.spec))
        print(json.dumps({"status": mapping["status"], "out_dir": args.out_dir,
                          "series": [{"id": item["id"], "rows": item["plotted_row_count"], "skipped": item["skipped_row_count"]} for item in mapping["series"]]}, ensure_ascii=False, indent=2))
        return 3 if mapping["status"] == "partial" else 0
    except Exception as exc:
        report = {"status": "failed", "error": str(exc), "spec": str(Path(args.spec).resolve())}
        output = Path(args.out_dir).resolve() / "chart_mapping.json"
        dump_json(output, report)
        print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
