#!/usr/bin/env python3
"""Build a layered, editable SVG from source-bound figure IR (stdlib only)."""
from __future__ import annotations

import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

from common import dump_json, load_json, wrap_text
from evidence import default_source_root
from ir_validate import validate
from layout import compute_layout

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)

NODE_FILLS = {
    "input": "#E8F4F8", "output": "#EAF4E2", "process": "#E8EEFA",
    "apparatus": "#E6F2F2", "decision": "#FFF2CC", "milestone": "#F3E8FF",
    "data": "#F2F2F2", "organism": "#EDF6E8", "molecule": "#FFF0E6",
    "cell": "#FDEEF3", "annotation": "#FFFFFF",
}
EDGE_STYLES = {
    "material": {"color": "#0072B2", "dash": None},
    "sequence": {"color": "#3F4A56", "dash": None},
    "energy": {"color": "#D55E00", "dash": "10 6"},
    "information": {"color": "#9C4F96", "dash": "2 5"},
    "waste": {"color": "#6B6B6B", "dash": "8 5"},
}


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def element(parent: ET.Element, tag: str, **attrs: Any) -> ET.Element:
    clean = {key.rstrip("_").replace("_", "-"): str(value) for key, value in attrs.items() if value is not None}
    return ET.SubElement(parent, q(tag), clean)


def fmt(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def add_multiline(parent: ET.Element, text: str, x: float, y: float, max_width: float,
                  font_size: float, font_family: str, color: str = "#17232D",
                  anchor: str = "middle") -> list[str]:
    # Scientific labels are never silently shortened. Validation rejects layouts
    # where the complete text exceeds its declared region.
    lines = wrap_text(text, max(1.0, max_width / font_size))
    line_height = font_size * 1.22
    start_y = y - (len(lines) - 1) * line_height / 2
    for index, line in enumerate(lines):
        item = element(parent, "text", x=fmt(x), y=fmt(start_y + index * line_height),
                       text_anchor=anchor, font_size=fmt(font_size), font_family=font_family,
                       fill=color, dominant_baseline="middle")
        item.text = line
    return lines


def rect_node(group: ET.Element, node: dict[str, Any], font_family: str) -> None:
    x, y, w, h = (float(node[key]) for key in ("x", "y", "w", "h"))
    shape = node.get("shape", "round_rect")
    fill = node.get("fill", NODE_FILLS.get(node.get("kind"), "#F5F7FA"))
    stroke = node.get("stroke", "#334E5C")
    if node.get("status") == "missing":
        fill, stroke = "#FFFFFF", "#7A7A7A"
    elif node.get("status") == "conflict":
        stroke = "#B2182B"
    dash = "7 5" if node.get("status") in {"inferred", "missing", "ambiguous", "conflict", "unresolved"} else None
    common = {"fill": fill, "stroke": stroke, "stroke_width": 2.2, "stroke_dasharray": dash}
    if shape in {"round_rect", "rect"}:
        element(group, "rect", x=fmt(x), y=fmt(y), width=fmt(w), height=fmt(h),
                rx=fmt(min(16, h / 5)) if shape == "round_rect" else 0, **common)
        add_node_label(group, node, x + w / 2, y + h / 2, w - 24, h - 12, font_family)
    elif shape == "ellipse":
        element(group, "ellipse", cx=fmt(x + w / 2), cy=fmt(y + h / 2), rx=fmt(w / 2), ry=fmt(h / 2), **common)
        add_node_label(group, node, x + w / 2, y + h / 2, w * 0.76, h - 12, font_family)
    elif shape == "diamond":
        points = [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
        element(group, "polygon", points=" ".join(f"{fmt(a)},{fmt(b)}" for a, b in points), **common)
        add_node_label(group, node, x + w / 2, y + h / 2, w * 0.62, h * 0.65, font_family)
    elif shape == "document":
        path = f"M {fmt(x)} {fmt(y)} H {fmt(x+w-18)} L {fmt(x+w)} {fmt(y+18)} V {fmt(y+h)} H {fmt(x)} Z M {fmt(x+w-18)} {fmt(y)} V {fmt(y+18)} H {fmt(x+w)}"
        element(group, "path", d=path, **common)
        add_node_label(group, node, x + w / 2, y + h / 2 + 5, w - 24, h - 20, font_family)
    else:
        draw_apparatus(group, node, common, font_family)


def add_node_label(group: ET.Element, node: dict[str, Any], cx: float, cy: float,
                   max_width: float, max_height: float, font_family: str) -> None:
    font_size = float(node.get("font_size", 22))
    label = str(node.get("label", ""))
    sublabel = str(node.get("sublabel", ""))
    lines = wrap_text(label, max(1.0, max_width / font_size))
    sublines = wrap_text(sublabel, max(1.0, max_width / (font_size * 0.78))) if sublabel else []
    while len(lines) + 0.8 * len(sublines) > max(1.0, (max_height - 8) / (font_size * 1.2)) and font_size > 12:
        font_size -= 1
        lines = wrap_text(label, max(1.0, max_width / font_size))
        sublines = wrap_text(sublabel, max(1.0, max_width / (font_size * 0.78))) if sublabel else []
    total_height = len(lines) * font_size * 1.18 + len(sublines) * font_size * 0.95
    cursor = cy - total_height / 2 + font_size * 0.58
    for line in lines:
        item = element(group, "text", x=fmt(cx), y=fmt(cursor), text_anchor="middle",
                       dominant_baseline="middle", font_size=fmt(font_size),
                       font_family=font_family, fill=node.get("text_color", "#17232D"),
                       font_weight="600")
        item.text = line
        cursor += font_size * 1.18
    for line in sublines:
        item = element(group, "text", x=fmt(cx), y=fmt(cursor), text_anchor="middle",
                       dominant_baseline="middle", font_size=fmt(font_size * 0.78),
                       font_family=font_family, fill="#405361")
        item.text = line
        cursor += font_size * 0.95


def draw_apparatus(group: ET.Element, node: dict[str, Any], common: dict[str, Any], font_family: str) -> None:
    x, y, w, h = (float(node[key]) for key in ("x", "y", "w", "h"))
    shape = node.get("shape")
    icon_h = h * 0.58
    cx, cy = x + w / 2, y + icon_h / 2 + 3
    iw, ih = w * 0.58, icon_h * 0.82
    left, top = cx - iw / 2, cy - ih / 2
    if shape == "cylinder":
        element(group, "rect", x=fmt(left), y=fmt(top), width=fmt(iw), height=fmt(ih), **common)
        element(group, "ellipse", cx=fmt(cx), cy=fmt(top), rx=fmt(iw / 2), ry=fmt(ih * 0.12), **common)
        element(group, "path", d=f"M {fmt(left)} {fmt(top+ih)} A {fmt(iw/2)} {fmt(ih*.12)} 0 0 0 {fmt(left+iw)} {fmt(top+ih)}", fill="none", stroke=common["stroke"], stroke_width=2.2)
    elif shape == "reactor":
        element(group, "path", d=f"M {fmt(left+iw*.12)} {fmt(top)} H {fmt(left+iw*.88)} V {fmt(top+ih*.18)} Q {fmt(left+iw)} {fmt(top+ih*.28)} {fmt(left+iw)} {fmt(top+ih*.5)} V {fmt(top+ih*.8)} Q {fmt(left+iw)} {fmt(top+ih)} {fmt(cx)} {fmt(top+ih)} Q {fmt(left)} {fmt(top+ih)} {fmt(left)} {fmt(top+ih*.8)} V {fmt(top+ih*.5)} Q {fmt(left)} {fmt(top+ih*.28)} {fmt(left+iw*.12)} {fmt(top+ih*.18)} Z", **common)
        element(group, "line", x1=fmt(cx), y1=fmt(top-7), x2=fmt(cx), y2=fmt(top+ih*.62), stroke=common["stroke"], stroke_width=2)
        element(group, "line", x1=fmt(cx-iw*.2), y1=fmt(top+ih*.52), x2=fmt(cx+iw*.2), y2=fmt(top+ih*.64), stroke=common["stroke"], stroke_width=2)
    elif shape == "flask":
        d = f"M {fmt(cx-iw*.12)} {fmt(top)} H {fmt(cx+iw*.12)} V {fmt(top+ih*.36)} L {fmt(left+iw*.92)} {fmt(top+ih*.9)} Q {fmt(cx)} {fmt(top+ih*1.05)} {fmt(left+iw*.08)} {fmt(top+ih*.9)} L {fmt(cx-iw*.12)} {fmt(top+ih*.36)} Z"
        element(group, "path", d=d, **common)
        element(group, "line", x1=fmt(left+iw*.22), y1=fmt(top+ih*.7), x2=fmt(left+iw*.78), y2=fmt(top+ih*.7), stroke="#56B4E9", stroke_width=3)
    elif shape == "beaker":
        element(group, "path", d=f"M {fmt(left)} {fmt(top)} V {fmt(top+ih*.9)} Q {fmt(cx)} {fmt(top+ih)} {fmt(left+iw)} {fmt(top+ih*.9)} V {fmt(top)}", fill="none", stroke=common["stroke"], stroke_width=2.4)
        element(group, "path", d=f"M {fmt(left+iw*.06)} {fmt(top+ih*.55)} H {fmt(left+iw*.94)} V {fmt(top+ih*.88)} Q {fmt(cx)} {fmt(top+ih*.96)} {fmt(left+iw*.06)} {fmt(top+ih*.88)} Z", fill=common["fill"], stroke="none")
    elif shape == "pump":
        element(group, "circle", cx=fmt(cx), cy=fmt(cy), r=fmt(min(iw, ih)*.42), **common)
        element(group, "path", d=f"M {fmt(cx-iw*.14)} {fmt(cy+ih*.22)} L {fmt(cx-iw*.14)} {fmt(cy-ih*.22)} L {fmt(cx+iw*.22)} {fmt(cy)} Z", fill=common["stroke"], stroke="none")
    elif shape == "valve":
        element(group, "path", d=f"M {fmt(left)} {fmt(cy-ih*.3)} L {fmt(left)} {fmt(cy+ih*.3)} L {fmt(cx)} {fmt(cy)} Z M {fmt(left+iw)} {fmt(cy-ih*.3)} L {fmt(left+iw)} {fmt(cy+ih*.3)} L {fmt(cx)} {fmt(cy)} Z", **common)
        element(group, "line", x1=fmt(cx), y1=fmt(cy), x2=fmt(cx), y2=fmt(top), stroke=common["stroke"], stroke_width=2)
    elif shape == "sensor":
        element(group, "circle", cx=fmt(cx), cy=fmt(cy), r=fmt(min(iw, ih)*.43), **common)
        element(group, "path", d=f"M {fmt(left+iw*.12)} {fmt(cy)} L {fmt(cx-iw*.12)} {fmt(cy)} L {fmt(cx)} {fmt(cy-ih*.2)} L {fmt(cx+iw*.12)} {fmt(cy+ih*.2)} L {fmt(left+iw*.88)} {fmt(cy+ih*.2)}", fill="none", stroke=common["stroke"], stroke_width=2)
    elif shape == "filter":
        element(group, "rect", x=fmt(left), y=fmt(top), width=fmt(iw), height=fmt(ih), rx=4, **common)
        for offset in (0.25, 0.5, 0.75):
            element(group, "line", x1=fmt(left+iw*(offset-.15)), y1=fmt(top+ih*.9), x2=fmt(left+iw*(offset+.15)), y2=fmt(top+ih*.1), stroke=common["stroke"], stroke_width=1.4)
    else:
        element(group, "rect", x=fmt(x), y=fmt(y), width=fmt(w), height=fmt(h), rx=10, **common)
    add_node_label(group, node, x + w / 2, y + h * 0.79, w - 16, h * 0.34, font_family)


def center(node: dict[str, Any]) -> tuple[float, float]:
    return float(node["x"]) + float(node["w"]) / 2, float(node["y"]) + float(node["h"]) / 2


def boundary(node: dict[str, Any], toward: tuple[float, float]) -> tuple[float, float]:
    cx, cy = center(node)
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) + abs(dy) < 1e-9:
        return cx, cy
    w, h = float(node["w"]), float(node["h"])
    if node.get("shape") == "ellipse":
        scale = 1 / math.sqrt((dx / (w / 2)) ** 2 + (dy / (h / 2)) ** 2)
        return cx + dx * scale, cy + dy * scale
    if node.get("shape") == "diamond":
        scale = 1 / (abs(dx) / (w / 2) + abs(dy) / (h / 2))
        return cx + dx * scale, cy + dy * scale
    scale_x = (w / 2) / abs(dx) if dx else float("inf")
    scale_y = (h / 2) / abs(dy) if dy else float("inf")
    scale = min(scale_x, scale_y)
    return cx + dx * scale, cy + dy * scale


def edge_points(edge: dict[str, Any], nodes: dict[str, dict[str, Any]], canvas: dict[str, Any], index: int, branch: float = 0) -> list[tuple[float, float]]:
    source, target = nodes[edge["from"]], nodes[edge["to"]]
    sx, sy, sw, sh = (float(source[key]) for key in ("x", "y", "w", "h"))
    tx, ty, tw, th = (float(target[key]) for key in ("x", "y", "w", "h"))
    sc, tc = center(source), center(target)
    explicit = [(float(point[0]), float(point[1])) for point in edge.get("points", [])]
    if edge.get("route") == "straight":
        points = explicit
        return [boundary(source, points[0] if points else tc), *points, boundary(target, points[-1] if points else sc)]
    if edge.get("route") == "polyline" or explicit:
        points = explicit
        return [boundary(source, points[0] if points else tc), *points, boundary(target, points[-1] if points else sc)]
    if source["id"] == target["id"]:
        width, height = float(canvas.get("width", 1600)), float(canvas.get("height", 900))
        side = 1 if sx + sw + 42 <= width else -1
        edge_x = sx + sw + 42 if side == 1 else sx - 42
        if sy - 34 >= 0:
            start, end = ((sx + sw, sy + sh * .35) if side == 1 else (sx, sy + sh * .35)), (sx + sw * .65, sy)
            return [start, (edge_x, sy + sh * .35), (edge_x, sy - 34), end]
        start, end = ((sx + sw, sy + sh * .65) if side == 1 else (sx, sy + sh * .65)), (sx + sw * .65, sy + sh)
        lower_y = min(height, sy + sh + 34)
        return [start, (edge_x, sy + sh * .65), (edge_x, lower_y), end]
    if edge.get("loop") or tc[0] < sc[0] - 5:
        start = (sc[0], sy + sh)
        end = (tc[0], ty + th)
        reserved = 125 if canvas.get("legend_reserved") else 32
        loop_y = min(float(canvas.get("height", 900)) - reserved, max(sy + sh, ty + th) + 34 + (index % 4) * 13)
        return [start, (start[0], loop_y), (end[0], loop_y), end]
    if abs(tc[0] - sc[0]) < 8:
        if tc[1] >= sc[1]:
            start, end = (sc[0], sy + sh), (tc[0], ty)
        else:
            start, end = (sc[0], sy), (tc[0], ty + th)
        mid_y = (start[1] + end[1]) / 2
        return [start, (start[0], mid_y), (end[0], mid_y), end]
    start, end = (sx + sw, sc[1] + branch * 12), (tx, tc[1] + branch * 8)
    mid_x = (start[0] + end[0]) / 2 + branch * 24
    return [start, (mid_x, start[1]), (mid_x, end[1]), end]


def midpoint(points: list[tuple[float, float]]) -> tuple[float, float]:
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    half = sum(lengths) / 2
    for (x1, y1), (x2, y2), length in zip(points, points[1:], lengths):
        if half <= length and length:
            ratio = half / length
            return x1 + (x2 - x1) * ratio, y1 + (y2 - y1) * ratio
        half -= length
    return points[len(points) // 2]


def build_svg(ir: dict[str, Any]) -> tuple[ET.ElementTree, dict[str, Any]]:
    positioned, layout_warnings = compute_layout(ir)
    canvas = positioned.get("canvas", {})
    width, height = float(canvas.get("width", 1600)), float(canvas.get("height", 900))
    canvas["legend_reserved"] = bool(positioned.get("legends"))
    font_family = canvas.get("font_family", "Noto Sans CJK SC, Source Han Sans SC, Microsoft YaHei, Arial, sans-serif")
    root = ET.Element(q("svg"), {
        "version": "1.1", "width": fmt(width), "height": fmt(height),
        "viewBox": f"0 0 {fmt(width)} {fmt(height)}", "role": "img",
        "aria-label": str(positioned.get("title", "Scientific figure")),
    })
    metadata = element(root, "metadata", id="figure-ir", data_schema_version="1.0")
    metadata.text = json.dumps(ir, ensure_ascii=False)
    description = element(root, "desc", id="figure-description")
    description.text = "Editable source-bound scientific figure. Element data-source-ids refer to the embedded figure IR evidence ledger."
    defs = element(root, "defs")
    all_edges = positioned.get("edges", [])
    for edge in all_edges:
        style = EDGE_STYLES.get(edge.get("kind"), EDGE_STYLES["sequence"])
        color = edge.get("color", style["color"])
        marker = element(defs, "marker", id=f"arrow-{edge['id']}", viewBox="0 0 12 12",
                         refX="11", refY="6", markerWidth="14", markerHeight="14",
                         markerUnits="userSpaceOnUse", orient="auto-start-reverse")
        element(marker, "path", d="M 0 1 L 11 6 L 0 11 z", fill=color)
    element(root, "rect", id="canvas-background", x="0", y="0", width=fmt(width), height=fmt(height), fill=canvas.get("background", "#FFFFFF"))
    if positioned.get("title"):
        add_multiline(root, str(positioned["title"]), width / 2, 48, width - 120, 32,
                      font_family, color="#152C3A")
    group_layer = element(root, "g", id="layer-groups")
    edge_layer = element(root, "g", id="layer-edges")
    node_layer = element(root, "g", id="layer-nodes")
    annotation_layer = element(root, "g", id="layer-annotations")
    for layer, label in ((group_layer, "Groups"), (edge_layer, "Edges"), (node_layer, "Nodes"), (annotation_layer, "Annotations and legend")):
        layer.set(f"{{{INKSCAPE_NS}}}groupmode", "layer")
        layer.set(f"{{{INKSCAPE_NS}}}label", label)
    for group in positioned.get("groups", []):
        if not all(key in group for key in ("x", "y", "w", "h")):
            continue
        item = element(group_layer, "g", id=f"group-{group['id']}", data_source_ids=" ".join(group.get("source_ids", [])))
        element(item, "rect", x=fmt(group["x"]), y=fmt(group["y"]), width=fmt(group["w"]), height=fmt(group["h"]),
                rx=12, fill=group.get("fill", "#F7F9FB"), stroke=group.get("stroke", "#AAB8C2"),
                stroke_width=1.5, stroke_dasharray="5 4")
        add_multiline(item, str(group.get("label", "")), float(group["x"]) + 16, float(group["y"]) + 17,
                      float(group["w"]) - 32, 18, font_family, color="#435B6B", anchor="start")
    nodes = {node["id"]: node for node in positioned.get("nodes", [])}
    outgoing: dict[str, list[dict[str, Any]]] = {}
    for edge in all_edges:
        outgoing.setdefault(edge.get("from"), []).append(edge)
    branch_offsets = {
        edge["id"]: branch_index - (len(group) - 1) / 2
        for group in outgoing.values()
        for branch_index, edge in enumerate(group)
    }
    for index, edge in enumerate(all_edges):
        if edge.get("from") not in nodes or edge.get("to") not in nodes:
            continue
        style = EDGE_STYLES.get(edge.get("kind"), EDGE_STYLES["sequence"])
        color = edge.get("color", style["color"])
        points = edge_points(edge, nodes, canvas, index, branch_offsets.get(edge["id"], 0))
        path_data = "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in points)
        item = element(edge_layer, "g", id=f"edge-{edge['id']}", data_source_ids=" ".join(edge.get("source_ids", [])),
                       data_from=edge["from"], data_to=edge["to"], data_kind=edge.get("kind"))
        dash = edge.get("dash", style["dash"])
        if edge.get("status", "observed") != "observed":
            dash = "6 5"
        element(item, "path", id=f"path-{edge['id']}", d=path_data, fill="none", stroke=color,
                stroke_width=edge.get("stroke_width", 2.8), stroke_dasharray=dash,
                stroke_linejoin="round", stroke_linecap="round",
                marker_end=f"url(#arrow-{edge['id']})",
                marker_start=f"url(#arrow-{edge['id']})" if edge.get("bidirectional") else None)
        if edge.get("label"):
            lx, ly = midpoint(points)
            add_multiline(item, str(edge["label"]), lx, ly - 12, 210, 17, font_family,
                          color=color)
    for node in positioned.get("nodes", []):
        item = element(node_layer, "g", id=f"node-{node['id']}", data_source_ids=" ".join(node.get("source_ids", [])),
                       data_kind=node.get("kind"), data_status=node.get("status", "observed"))
        rect_node(item, node, font_family)
    for annotation in positioned.get("annotations", []):
        item = element(annotation_layer, "g", id=f"annotation-{annotation['id']}",
                       data_source_ids=" ".join(annotation.get("source_ids", [])))
        text = element(item, "text", x=fmt(annotation["x"]), y=fmt(annotation["y"]),
                       font_size=annotation.get("font_size", 17), font_family=font_family,
                       fill=annotation.get("color", "#4A5965"), text_anchor=annotation.get("anchor", "start"))
        text.text = str(annotation.get("text", ""))
    legends = positioned.get("legends", [])
    if legends:
        legend = element(annotation_layer, "g", id="legend-flow-types")
        x, y = 90.0, height - 42
        for entry in legends:
            kind = entry.get("kind", "sequence")
            style = EDGE_STYLES.get(kind, EDGE_STYLES["sequence"])
            color = entry.get("color", style["color"])
            element(legend, "line", x1=fmt(x), y1=fmt(y), x2=fmt(x + 42), y2=fmt(y),
                    stroke=color, stroke_width=2.8, stroke_dasharray=style["dash"])
            element(legend, "path", d=f"M {fmt(x+42)} {fmt(y)} l -9 -5 v 10 z", fill=color)
            label = element(legend, "text", x=fmt(x + 53), y=fmt(y + 1), dominant_baseline="middle",
                            font_size=16, font_family=font_family, fill="#35434D")
            label.text = str(entry.get("label", kind))
            x += 75 + min(260, len(str(entry.get("label", kind))) * 17)
    return ET.ElementTree(root), {"layout_warnings": layout_warnings, "width": width, "height": height}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ir", help="Figure IR JSON")
    parser.add_argument("--output", required=True, help="Output SVG")
    parser.add_argument("--allow-warnings", action="store_true", help="Accepted for compatibility; warnings never block")
    parser.add_argument("--skip-validation", action="store_true", help="Build despite validation errors (not for final delivery)")
    parser.add_argument("--source-root", help="Root containing declared evidence files; default /input or IR directory")
    args = parser.parse_args()
    ir = load_json(args.ir)
    report = validate(ir, source_root=args.source_root or default_source_root(args.ir))
    if not report["valid"] and not args.skip_validation:
        print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    tree, info = build_svg(ir)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(tree, space="  ")
    tree.write(output, encoding="utf-8", xml_declaration=True)
    report_path = output.with_suffix(".build_report.json")
    dump_json(report_path, {
        "source_ir": str(Path(args.ir).resolve()), "output_svg": str(output.resolve()),
        "canvas": {"width": info["width"], "height": info["height"]},
        "validation": report, "layout_warnings": info["layout_warnings"],
        "editable": True, "text_as_paths": False,
    })
    print(json.dumps({"output": str(output), "valid": report["valid"], "warnings": report["warning_count"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
