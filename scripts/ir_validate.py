#!/usr/bin/env python3
"""Validate scientific figure IR semantics, evidence references, and layout."""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from common import display_width, dump_json, load_json, valid_id, wrap_text
from evidence import default_source_root, targeted_uncertainties, validate_ledger, validate_references
from layout import compute_layout

NODE_SHAPES = {
    "round_rect", "rect", "ellipse", "diamond", "cylinder", "reactor", "flask",
    "beaker", "pump", "valve", "sensor", "filter", "document",
}
EDGE_KINDS = {"material", "energy", "information", "sequence", "waste"}
STATUSES = {"observed", "inferred", "missing", "ambiguous", "conflict", "unresolved"}


class Findings:
    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []

    def error(self, code: str, message: str, *targets: str) -> None:
        self.errors.append({"code": code, "message": message, "target_ids": list(targets)})

    def warn(self, code: str, message: str, *targets: str) -> None:
        self.warnings.append({"code": code, "message": message, "target_ids": list(targets)})


def _unique_ids(items: Any, label: str, findings: Findings) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(items, list):
        findings.error("type", f"{label} must be an array.")
        return result
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            findings.error("type", f"{label}[{index}] must be an object.")
            continue
        item_id = item.get("id")
        if not valid_id(item_id):
            findings.error("id", f"{label}[{index}] has an invalid or missing ID.")
            continue
        if item_id in result:
            findings.error("duplicate_id", f"Duplicate ID {item_id}.", item_id)
        result[item_id] = item
    return result


def _source_refs(item: dict[str, Any], sources: dict[str, Any], findings: Findings, required: bool = True) -> None:
    for finding in validate_references(item, set(sources), required=required):
        findings.errors.append(finding)


def validate(ir: dict[str, Any], source_root: str | Path | None = None, verify_files: bool = True) -> dict[str, Any]:
    findings = Findings()
    if not isinstance(ir, dict):
        return {"valid": False, "errors": [{"code": "type", "message": "IR root must be an object."}], "warnings": []}
    if str(ir.get("schema_version", "")) != "1.0":
        findings.error("schema_version", "schema_version must be '1.0'.")
    if not isinstance(ir.get("case_id"), str) or not ir.get("case_id"):
        findings.error("case_id", "case_id is required.")
    canvas = ir.get("canvas", {})
    if not isinstance(canvas, dict):
        findings.error("canvas", "canvas must be an object.")
        canvas = {}
    width, height = canvas.get("width", 1600), canvas.get("height", 900)
    for name, value in (("width", width), ("height", height)):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            findings.error("canvas", f"Canvas {name} must be a positive number.")
    sources = _unique_ids(ir.get("sources"), "sources", findings)
    ledger_root = Path(source_root).resolve() if source_root else (Path("/input").resolve() if Path("/input").is_dir() else Path.cwd().resolve())
    verified_sources, ledger_errors = validate_ledger(ir.get("sources"), ledger_root, verify_files=verify_files)
    findings.errors.extend(ledger_errors)
    uncertainty_targets = targeted_uncertainties(ir)
    nodes = _unique_ids(ir.get("nodes"), "nodes", findings)
    edges = _unique_ids(ir.get("edges"), "edges", findings)
    groups = _unique_ids(ir.get("groups", []), "groups", findings)
    annotations = _unique_ids(ir.get("annotations", []), "annotations", findings)
    if not nodes:
        findings.error("empty_figure", "At least one node is required.")
    for node_id, node in nodes.items():
        _source_refs(node, sources, findings, required=node.get("kind") != "annotation")
        if not str(node.get("label", "")).strip():
            findings.error("label", "Node label cannot be empty.", node_id)
        if node.get("shape", "round_rect") not in NODE_SHAPES:
            findings.error("shape", f"Unsupported shape {node.get('shape')}.", node_id)
        if node.get("status", "observed") not in STATUSES:
            findings.error("status", f"Unsupported status {node.get('status')}.", node_id)
        coordinates = [key in node for key in ("x", "y")]
        dimensions = [key in node for key in ("w", "h")]
        if any(coordinates) and not all(coordinates):
            findings.error("position", "x and y must be supplied together.", node_id)
        if any(dimensions) and not all(dimensions):
            findings.error("dimensions", "w and h must be supplied together.", node_id)
        for key in ("w", "h"):
            value = node.get(key, 190 if key == "w" else 88)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                findings.error("dimensions", f"{key} must be positive.", node_id)
        if "rank" in node and (not isinstance(node["rank"], int) or isinstance(node["rank"], bool) or node["rank"] < 0):
            findings.error("rank", "rank must be a nonnegative integer.", node_id)
        if node.get("group") and node["group"] not in groups:
            findings.error("unknown_group", f"Unknown group {node.get('group')}.", node_id)
        if node.get("status", "observed") != "observed" and node_id not in uncertainty_targets:
            findings.error("unexplained_status", "Non-observed node needs a targeted uncertainty entry.", node_id)
    for edge_id, edge in edges.items():
        _source_refs(edge, sources, findings)
        if edge.get("from") not in nodes or edge.get("to") not in nodes:
            findings.error("edge_endpoint", "Edge endpoint does not reference a node.", edge_id)
        if edge.get("from") == edge.get("to") and not edge.get("loop"):
            findings.error("self_loop", "Self-loop must be explicitly marked loop: true.", edge_id)
        if edge.get("kind") not in EDGE_KINDS:
            findings.error("edge_kind", f"Edge kind must be one of {sorted(EDGE_KINDS)}.", edge_id)
        if edge.get("status", "observed") not in STATUSES:
            findings.error("status", f"Unsupported status {edge.get('status')}.", edge_id)
        if edge.get("status", "observed") != "observed" and edge_id not in uncertainty_targets:
            findings.error("unexplained_status", "Non-observed edge needs a targeted uncertainty entry.", edge_id)
        points = edge.get("points", [])
        if points and (not isinstance(points, list) or any(not isinstance(point, list) or len(point) != 2 for point in points)):
            findings.error("points", "Edge points must be [x, y] pairs.", edge_id)
    for group_id, group in groups.items():
        _source_refs(group, sources, findings, required=False)
        if not group.get("label"):
            findings.warn("group_label", "Group has no visible label.", group_id)
    for annotation_id, annotation in annotations.items():
        _source_refs(annotation, sources, findings, required=True)
        if not annotation.get("text"):
            findings.error("annotation", "Annotation text is required.", annotation_id)
        if not all(isinstance(annotation.get(key), (int, float)) and not isinstance(annotation.get(key), bool) for key in ("x", "y")):
            findings.error("annotation_position", "Annotation requires numeric x and y.", annotation_id)
        if annotation.get("status", "observed") != "observed" and annotation_id not in uncertainty_targets:
            findings.error("unexplained_status", "Non-observed annotation needs a targeted uncertainty entry.", annotation_id)
    used_kinds = {edge.get("kind") for edge in edges.values()}
    legends = ir.get("legends", [])
    if not isinstance(legends, list):
        findings.error("legends", "legends must be an array.")
        legends = []
    legend_kinds: list[str] = []
    for index, entry in enumerate(legends):
        if not isinstance(entry, dict) or not entry.get("label") or entry.get("kind") not in EDGE_KINDS:
            findings.error("legend", f"Invalid legend entry at index {index}.")
            continue
        legend_kinds.append(entry["kind"])
        if entry["kind"] not in used_kinds:
            findings.warn("unused_legend", "Legend kind has no matching edge.", entry["kind"])
    for kind in sorted(used_kinds - set(legend_kinds)):
        findings.warn("missing_legend", f"Edge kind {kind} has no legend entry.", kind)
    for duplicate, count in Counter(legend_kinds).items():
        if count > 1:
            findings.warn("duplicate_legend", f"Legend kind {duplicate} occurs {count} times.", duplicate)
    all_ids = set(sources) | set(nodes) | set(edges) | set(groups) | set(annotations)
    for index, uncertainty in enumerate(ir.get("uncertainties", [])):
        if not isinstance(uncertainty, dict) or not uncertainty.get("description"):
            findings.error("uncertainty", f"Uncertainty {index} needs a description.")
            continue
        if uncertainty.get("status") not in STATUSES:
            findings.warn("uncertainty_status", "Uncertainty has unrecognized status.", str(uncertainty.get("id", index)))
        for target in uncertainty.get("affected_ids", []):
            if target not in all_ids:
                findings.error("uncertainty_target", f"Unknown affected ID {target}.", str(uncertainty.get("id", index)))
    positioned, layout_warnings = compute_layout(ir)
    for finding in layout_warnings:
        if finding["code"] == "layout_cycle":
            findings.errors.append(finding)
        else:
            findings.warnings.append(finding)
    if isinstance(width, (int, float)) and isinstance(height, (int, float)):
        if ir.get("title") and len(wrap_text(str(ir["title"]), (width - 120) / 32)) > 2:
            findings.error("title_overflow", "Title exceeds the reserved two-line header; enlarge the canvas or revise only as authorized.")
        for edge_id, edge in edges.items():
            if edge.get("label") and len(wrap_text(str(edge["label"]), 210 / 17)) > 3:
                findings.error("edge_label_overflow", "Edge label exceeds three lines; no text may be truncated.", edge_id)
            for point in edge.get("points", []):
                if isinstance(point, list) and len(point) == 2 and all(isinstance(value, (int, float)) for value in point):
                    if not (0 <= point[0] <= width and 0 <= point[1] <= height):
                        findings.error("edge_overflow", "Explicit edge point lies outside canvas.", edge_id)
        for group in positioned.get("groups", []):
            if all(isinstance(group.get(key), (int, float)) for key in ("x", "y", "w", "h")):
                if group["x"] < 0 or group["y"] < 0 or group["x"] + group["w"] > width or group["y"] + group["h"] > height:
                    findings.error("group_overflow", "Group extends outside canvas.", str(group.get("id")))
                if len(wrap_text(str(group.get("label", "")), max(1, (group["w"] - 32) / 18))) > 1:
                    findings.error("group_label_overflow", "Group label exceeds reserved header line; enlarge group or canvas.", str(group.get("id")))
        for annotation_id, annotation in annotations.items():
            if all(isinstance(annotation.get(key), (int, float)) for key in ("x", "y")):
                if not (0 <= annotation["x"] <= width and 0 <= annotation["y"] <= height):
                    findings.error("annotation_overflow", "Annotation anchor lies outside canvas.", annotation_id)
        for node in positioned.get("nodes", []):
            node_id = str(node.get("id"))
            if not all(isinstance(node.get(key), (int, float)) for key in ("x", "y", "w", "h")):
                continue
            x, y, w, h = (float(node[key]) for key in ("x", "y", "w", "h"))
            if x < 0 or y < 0 or x + w > width or y + h > height:
                findings.error("canvas_overflow", "Node extends outside canvas.", node_id)
            font_size = float(node.get("font_size", 22))
            apparatus_shape = node.get("shape") in {"cylinder", "reactor", "flask", "beaker", "pump", "valve", "sensor", "filter"}
            text_width = w - (16 if apparatus_shape else 24)
            available_height = h * 0.34 if apparatus_shape else h - 16
            while True:
                lines = wrap_text(str(node.get("label", "")), max(1, text_width / font_size))
                sublines = wrap_text(str(node.get("sublabel", "")), max(1, text_width / (font_size * 0.78))) if node.get("sublabel") else []
                needed = len(lines) * font_size * 1.18 + len(sublines) * font_size * 0.95
                if needed <= available_height or font_size <= 12:
                    break
                font_size -= 1
            if any(display_width(line) * font_size > text_width + 1 for line in lines + sublines):
                findings.error("text_width_overflow", "A rendered text line exceeds the available node width.", node_id)
            if needed > available_height + 1:
                findings.error("text_overflow", "Complete label/sublabel cannot fit at the 12-unit legibility bound; enlarge node or canvas.", node_id)
            if font_size < 12:
                findings.warn("small_text", "Node font size is below 12 SVG units.", node_id)
        node_list = [node for node in positioned.get("nodes", []) if all(key in node for key in ("x", "y", "w", "h"))]
        for index, first in enumerate(node_list):
            for second in node_list[index + 1:]:
                overlap_x = min(float(first["x"]) + float(first["w"]), float(second["x"]) + float(second["w"])) - max(float(first["x"]), float(second["x"]))
                overlap_y = min(float(first["y"]) + float(first["h"]), float(second["y"]) + float(second["h"])) - max(float(first["y"]), float(second["y"]))
                if overlap_x > 2 and overlap_y > 2:
                    findings.error("node_overlap", "Nodes overlap; adjust layout without changing content.", str(first.get("id")), str(second.get("id")))
    return {
        "valid": not findings.errors,
        "error_count": len(findings.errors),
        "warning_count": len(findings.warnings),
        "errors": findings.errors,
        "warnings": findings.warnings,
        "source_root": str(ledger_root),
        "verified_sources": verified_sources,
        "summary": {
            "sources": len(sources), "nodes": len(nodes), "edges": len(edges),
            "groups": len(groups), "annotations": len(annotations),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ir", help="UTF-8 figure IR JSON")
    parser.add_argument("--report", help="Write validation report JSON")
    parser.add_argument("--source-root", help="Root containing declared evidence files; default /input or IR directory")
    parser.add_argument("--no-verify-files", action="store_true", help="Schema-only check; not valid for final source verification")
    args = parser.parse_args()
    try:
        report = validate(load_json(args.ir), source_root=args.source_root or default_source_root(args.ir), verify_files=not args.no_verify_files)
    except Exception as exc:
        report = {"valid": False, "errors": [{"code": "read_failure", "message": str(exc)}], "warnings": []}
    if args.report:
        dump_json(args.report, report)
    import json
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("valid") else 2


if __name__ == "__main__":
    sys.exit(main())
