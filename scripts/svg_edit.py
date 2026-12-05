#!/usr/bin/env python3
"""Apply unique, auditable edits while preserving the original SVG document tree."""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator
from xml.dom import Node, minidom

from common import dump_json, load_json, sha256_file, valid_id
from evidence import validate_ledger

SVG_NS = "http://www.w3.org/2000/svg"
CONTENT_OPERATIONS = {"replace_text", "remove", "add_text", "add_rect", "add_circle", "add_path", "add_arrow"}


class EditError(ValueError):
    def __init__(self, message: str, report: dict[str, Any]):
        super().__init__(message)
        self.report = report


def elements(root: Any) -> Iterator[minidom.Element]:
    if root.nodeType == Node.ELEMENT_NODE:
        yield root
    for child in root.childNodes:
        if child.nodeType == Node.ELEMENT_NODE:
            yield from elements(child)


def full_text(item: Any) -> str:
    return "".join(
        child.data for child in item.childNodes
        if child.nodeType in {Node.TEXT_NODE, Node.CDATA_SECTION_NODE}
    ) if item.localName == "tspan" else "".join(
        descendant.data for descendant in item.getElementsByTagNameNS("*", "tspan")
    ) or "".join(child.data for child in item.childNodes if child.nodeType in {Node.TEXT_NODE, Node.CDATA_SECTION_NODE})


def text_content(item: Any) -> str:
    values: list[str] = []
    def visit(node: Any) -> None:
        if node.nodeType in {Node.TEXT_NODE, Node.CDATA_SECTION_NODE}:
            values.append(node.data)
        for child in node.childNodes:
            visit(child)
    visit(item)
    return "".join(values)


def find_target(root: minidom.Element, operation: dict[str, Any]) -> minidom.Element:
    target, match_text = operation.get("target"), operation.get("match_text")
    if target and match_text:
        raise ValueError("Use target or match_text, not both")
    if target:
        matches = [item for item in elements(root) if item.getAttribute("id") == target]
    elif match_text is not None:
        matches = [item for item in elements(root) if item.localName in {"text", "tspan"} and text_content(item) == match_text]
    else:
        raise ValueError("Operation requires target ID or exact match_text")
    if len(matches) != 1:
        raise ValueError(f"Target must match exactly one element; found {len(matches)} for {target or match_text!r}")
    return matches[0]


def require_new_id(root: minidom.Element, item_id: Any) -> str:
    if not valid_id(item_id):
        raise ValueError("Added element requires a valid unique id")
    if any(item.getAttribute("id") == item_id for item in elements(root)):
        raise ValueError(f"ID already exists: {item_id}")
    return item_id


def number(operation: dict[str, Any], key: str, positive: bool = False) -> float:
    value = operation.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{operation.get('op')} requires finite numeric {key}")
    if positive and value <= 0:
        raise ValueError(f"{key} must be positive")
    return value


def set_attributes(item: minidom.Element, attributes: dict[str, Any]) -> None:
    for key, value in attributes.items():
        if value is not None:
            item.setAttribute(key, str(value))


def new_element(document: minidom.Document, parent: minidom.Element, name: str, attributes: dict[str, Any]) -> minidom.Element:
    namespace = parent.namespaceURI or SVG_NS
    item = document.createElementNS(namespace, name)
    set_attributes(item, attributes)
    parent.appendChild(item)
    return item


def require_provenance(operation: dict[str, Any], declared: set[str]) -> None:
    refs = operation.get("source_ids")
    if not isinstance(refs, list) or not refs or not all(isinstance(ref, str) and ref in declared for ref in refs):
        raise ValueError(f"{operation.get('op')} requires source_ids resolved in the operations source ledger")


def replace_text(document: minidom.Document, target: minidom.Element, operation: dict[str, Any]) -> None:
    if target.localName in {"text", "tspan"}:
        text_item = target
    else:
        descendants = [item for item in elements(target) if item.localName == "text" and item is not target]
        if len(descendants) != 1:
            raise ValueError(f"Text target {target.getAttribute('id')} must contain exactly one text element; found {len(descendants)}")
        text_item = descendants[0]
    previous = text_content(text_item)
    if "old" in operation and previous != operation["old"]:
        raise ValueError(f"Existing text {previous!r} does not match required old value {operation['old']!r}")
    if not isinstance(operation.get("new"), str) or not operation["new"]:
        raise ValueError("replace_text requires a nonempty new string")
    for child in list(text_item.childNodes):
        text_item.removeChild(child)
    text_item.appendChild(document.createTextNode(operation["new"]))


def add_arrow(document: minidom.Document, root: minidom.Element, parent: minidom.Element, operation: dict[str, Any]) -> None:
    item_id = require_new_id(root, operation.get("id"))
    coordinates = {key: number(operation, key) for key in ("x1", "y1", "x2", "y2")}
    color = operation.get("color", "#0072B2")
    definitions = [item for item in elements(root) if item.localName == "defs"]
    defs = definitions[0] if definitions else new_element(document, root, "defs", {"id": require_new_id(root, "edit-defs")})
    marker_id = f"arrow-{item_id}"
    marker = new_element(document, defs, "marker", {
        "id": marker_id, "viewBox": "0 0 12 12", "refX": 11, "refY": 6,
        "markerWidth": 14, "markerHeight": 14, "markerUnits": "userSpaceOnUse", "orient": "auto-start-reverse",
    })
    new_element(document, marker, "path", {"d": "M 0 1 L 11 6 L 0 11 z", "fill": color})
    group = new_element(document, parent, "g", {
        "id": item_id, "data-source-ids": " ".join(operation["source_ids"]), "data-edit-reason": operation["reason"],
    })
    new_element(document, group, "line", {
        **coordinates, "stroke": color, "stroke-width": operation.get("stroke_width", 2.5),
        "stroke-dasharray": operation.get("dash"), "marker-end": f"url(#{marker_id})",
    })
    if operation.get("label"):
        text = new_element(document, group, "text", {
            "x": (coordinates["x1"] + coordinates["x2"]) / 2,
            "y": (coordinates["y1"] + coordinates["y2"]) / 2 - 10,
            "text-anchor": "middle", "font-size": number(operation, "font_size", True) if "font_size" in operation else 16,
            "font-family": operation.get("font_family", "Arial, sans-serif"), "fill": color,
        })
        text.appendChild(document.createTextNode(str(operation["label"])))


def valid_path_data(value: str) -> bool:
    """Validate SVG path command arity and numeric tokens before accepting geometry."""
    token_pattern = re.compile(r"[MmZzLlHhVvCcSsQqTtAa]|[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?|[\s,]+")
    position = 0
    tokens: list[str] = []
    while position < len(value):
        match = token_pattern.match(value, position)
        if not match:
            return False
        token = match.group(0)
        position = match.end()
        if not token.isspace() and not re.fullmatch(r"[\s,]+", token):
            tokens.append(token)
    if not tokens or tokens[0] not in {"M", "m"}:
        return False
    arity = {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}
    command = None
    numbers: list[float] = []
    def group_valid(active: str | None, values: list[float]) -> bool:
        if active is None:
            return not values
        size = arity[active.upper()]
        if size == 0:
            return not values
        if not values or len(values) % size:
            return False
        if active.upper() == "A":
            for offset in range(0, len(values), 7):
                group = values[offset:offset + 7]
                if group[0] < 0 or group[1] < 0 or group[3] not in {0, 1} or group[4] not in {0, 1}:
                    return False
        return True
    for token in tokens:
        if re.fullmatch(r"[A-Za-z]", token):
            if not group_valid(command, numbers):
                return False
            command, numbers = token, []
        else:
            try:
                value_number = float(token)
            except ValueError:
                return False
            if not math.isfinite(value_number) or command is None:
                return False
            numbers.append(value_number)
    return group_valid(command, numbers)


def apply_operation(document: minidom.Document, operation: dict[str, Any], declared: set[str]) -> None:
    if not isinstance(operation, dict) or not operation.get("op"):
        raise ValueError("Each operation requires op")
    if not operation.get("reason"):
        raise ValueError("Each operation requires an audit reason")
    op = operation["op"]
    if op in CONTENT_OPERATIONS:
        require_provenance(operation, declared)
    if op in {"add_text", "add_rect", "add_circle", "add_path", "add_arrow"}:
        parent = find_target(document.documentElement, {"target": operation["parent"]}) if operation.get("parent") else document.documentElement
        item_id = require_new_id(document.documentElement, operation.get("id"))
        if op == "add_arrow":
            add_arrow(document, document.documentElement, parent, operation)
            return
        attributes: dict[str, Any] = {
            "id": item_id, "data-source-ids": " ".join(operation["source_ids"]), "data-edit-reason": operation["reason"],
        }
        if op == "add_text":
            attributes.update({
                "x": number(operation, "x"), "y": number(operation, "y"),
                "font-size": number(operation, "font_size", True) if "font_size" in operation else 18,
                "font-family": operation.get("font_family", "Arial, sans-serif"),
                "fill": operation.get("fill", "#17232D"), "text-anchor": operation.get("anchor", "start"),
            })
            if not isinstance(operation.get("text"), str) or not operation["text"]:
                raise ValueError("add_text requires nonempty text")
            item = new_element(document, parent, "text", attributes)
            item.appendChild(document.createTextNode(operation["text"]))
        elif op == "add_rect":
            attributes.update({
                "x": number(operation, "x"), "y": number(operation, "y"),
                "width": number(operation, "width", True), "height": number(operation, "height", True),
                "rx": number(operation, "rx", True) if "rx" in operation else None,
                "fill": operation.get("fill", "none"), "stroke": operation.get("stroke", "#17232D"),
                "stroke-width": number(operation, "stroke_width", True) if "stroke_width" in operation else 2,
                "stroke-dasharray": operation.get("dash"),
            })
            new_element(document, parent, "rect", attributes)
        elif op == "add_circle":
            attributes.update({
                "cx": number(operation, "cx"), "cy": number(operation, "cy"), "r": number(operation, "r", True),
                "fill": operation.get("fill", "none"), "stroke": operation.get("stroke", "#17232D"),
                "stroke-width": number(operation, "stroke_width", True) if "stroke_width" in operation else 2,
            })
            new_element(document, parent, "circle", attributes)
        else:
            if not isinstance(operation.get("d"), str) or not valid_path_data(operation["d"]):
                raise ValueError("add_path requires syntactically valid SVG path data with a moveto and correct command arity")
            attributes.update({
                "d": operation["d"], "fill": operation.get("fill", "none"), "stroke": operation.get("stroke", "#17232D"),
                "stroke-width": number(operation, "stroke_width", True) if "stroke_width" in operation else 2,
                "stroke-dasharray": operation.get("dash"),
            })
            new_element(document, parent, "path", attributes)
        return
    target = find_target(document.documentElement, operation)
    if op == "replace_text":
        replace_text(document, target, operation)
        target.setAttribute("data-source-ids", " ".join(operation["source_ids"]))
        target.setAttribute("data-edit-reason", str(operation["reason"]))
    elif op == "set_attribute":
        name = operation.get("name")
        if not name or name == "id" or "value" not in operation:
            raise ValueError("set_attribute requires name/value; id edits are forbidden")
        if not operation.get("cosmetic", False):
            require_provenance(operation, declared)
        if "expected" in operation and target.getAttribute(name) != str(operation["expected"]):
            raise ValueError(f"Attribute {name} does not match expected value")
        target.setAttribute(name, str(operation["value"]))
    elif op == "move":
        dx, dy = operation.get("dx", 0), operation.get("dy", 0)
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in (dx, dy)):
            raise ValueError("move requires finite numeric dx/dy")
        transform = target.getAttribute("transform")
        target.setAttribute("transform", (transform + f" translate({dx} {dy})").strip())
    elif op == "remove":
        if not target.parentNode:
            raise ValueError("Cannot remove SVG root")
        target.parentNode.removeChild(target)
    else:
        raise ValueError(f"Unsupported operation {op}")


def edit_svg(input_path: Path, output_path: Path, specification: dict[str, Any] | list[dict[str, Any]],
             source_root: str | Path | None = None, verify_files: bool = True) -> dict[str, Any]:
    base_report: dict[str, Any] = {
        "status": "failed", "input": str(input_path), "output": str(output_path),
        "input_sha256": sha256_file(input_path), "operations": [],
    }
    try:
        if isinstance(specification, dict):
            operations = specification.get("operations")
            sources = specification.get("sources")
        else:
            operations, sources = specification, None
        if not isinstance(operations, list) or not operations:
            raise ValueError("Operations must be a nonempty array")
        scientific = any(isinstance(operation, dict) and (operation.get("op") in CONTENT_OPERATIONS or (operation.get("op") == "set_attribute" and not operation.get("cosmetic"))) for operation in operations)
        if scientific and not sources:
            raise ValueError("Scientific edits require a nonempty sources ledger in the operations JSON")
        verified_sources, ledger_errors = validate_ledger(sources, source_root or input_path.parent, verify_files=verify_files) if sources else ([], [])
        if ledger_errors:
            raise ValueError(json.dumps(ledger_errors, ensure_ascii=False))
        base_report["sources"] = verified_sources
        declared = {source["id"] for source in verified_sources}
        document = minidom.parse(str(input_path))
        root = document.documentElement
        original_nodes = {item.getAttribute("id"): item for item in elements(root) if item.getAttribute("id")}
        if len(original_nodes) != len([item for item in elements(root) if item.getAttribute("id")]):
            raise ValueError("Input SVG has duplicate IDs; resolve ambiguity before editing")
        original_serialization = {item_id: item.toxml() for item_id, item in original_nodes.items()}
        for index, operation in enumerate(operations):
            try:
                apply_operation(document, operation, declared)
                base_report["operations"].append({"index": index, "status": "applied", "operation": copy.deepcopy(operation)})
            except Exception as exc:
                base_report["operations"].append({"index": index, "status": "failed", "operation": copy.deepcopy(operation), "error": str(exc)})
                raise ValueError(f"Operation {index} failed; no new output written: {exc}") from exc
        final_nodes = {item.getAttribute("id"): item for item in elements(root) if item.getAttribute("id")}
        if len(final_nodes) != len([item for item in elements(root) if item.getAttribute("id")]):
            raise ValueError("Edited SVG would contain duplicate IDs")
        final_serialization = {item_id: item.toxml() for item_id, item in final_nodes.items()}
        original_ids, final_ids = set(original_nodes), set(final_nodes)
        untouched = sorted(item_id for item_id in original_ids & final_ids if original_serialization[item_id] == final_serialization[item_id])
        modified = sorted(item_id for item_id in original_ids & final_ids if original_serialization[item_id] != final_serialization[item_id])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=output_path.name + ".", suffix=".tmp", dir=output_path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                document.writexml(handle, encoding="utf-8")
            os.replace(temporary_name, output_path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
        base_report.update({
            "status": "complete", "output_sha256": sha256_file(output_path),
            "original_id_count": len(original_ids), "final_id_count": len(final_ids),
            "untouched_original_ids": untouched, "untouched_original_id_count": len(untouched),
            "modified_original_ids": modified, "removed_original_ids": sorted(original_ids - final_ids),
            "added_ids": sorted(final_ids - original_ids),
            "document_constructs": {
                "doctype_preserved": bool(document.doctype), "processing_instructions": sum(node.nodeType == Node.PROCESSING_INSTRUCTION_NODE for node in document.childNodes),
                "comments_preserved": sum(node.nodeType == Node.COMMENT_NODE for node in document.childNodes),
                "pretty_print_added": False,
            },
            "preservation_note": "DOM editing retains unrelated elements, mixed whitespace, comments, CDATA, doctype and processing instructions; XML attribute serialization may be normalized. Untouched IDs require byte-equivalent subtree serialization before and after editing.",
        })
        return base_report
    except Exception as exc:
        base_report["error"] = str(exc)
        raise EditError(str(exc), base_report) from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Original editable SVG")
    parser.add_argument("--operations", required=True, help="JSON {sources: [...], operations: [...]}; a list is allowed only for cosmetic-only edits")
    parser.add_argument("--output", required=True, help="Edited SVG; must differ from input")
    parser.add_argument("--report", required=True, help="Audit report JSON")
    parser.add_argument("--source-root", help="Evidence root; default is original SVG directory")
    parser.add_argument("--no-verify-files", action="store_true", help="Schema-only check; not valid for final source verification")
    args = parser.parse_args()
    input_path, output_path = Path(args.input).resolve(), Path(args.output).resolve()
    report: dict[str, Any] = {"status": "failed", "input": str(input_path), "output": str(output_path), "operations": []}
    try:
        if input_path == output_path:
            raise ValueError("Refusing to overwrite original SVG; choose a separate output path")
        specification = load_json(args.operations)
        report["operations_sha256"] = sha256_file(args.operations)
        report = edit_svg(input_path, output_path, specification, source_root=args.source_root, verify_files=not args.no_verify_files)
        report["operations_sha256"] = sha256_file(args.operations)
    except EditError as exc:
        report = exc.report
        report["operations_sha256"] = sha256_file(args.operations)
    except Exception as exc:
        report["error"] = str(exc)
    dump_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
