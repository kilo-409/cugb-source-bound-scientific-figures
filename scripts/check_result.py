#!/usr/bin/env python3
"""Check case ID, original output-contract fields, artifact paths, and audit records."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from common import dump_json, load_json

ARTIFACT_SUFFIXES = {".svg", ".pdf", ".png", ".pptx", ".docx", ".xlsx", ".json", ".csv", ".tsv"}


def required_fields(contract: Any) -> list[str]:
    """Enumerate every declared contract field, not only a JSON-Schema required subset."""
    fields: list[str] = []
    def add(values) -> None:
        for value in values:
            if value and value not in fields:
                fields.append(str(value))
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                add([item])
            elif isinstance(item, dict):
                add([item.get("name") or item.get("key") or item.get("field")])
        return fields
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get("required"), list):
        add(contract["required"])
    for container in ("fields", "properties"):
        values = contract.get(container)
        if isinstance(values, list):
            add(required_fields(values))
        elif isinstance(values, dict):
            add(values.keys())
    if fields:
        return fields
    metadata = {"description", "version", "title", "notes", "type", "$schema"}
    return [str(key) for key in contract if key not in metadata]


def check_json_schema(value: Any, schema: dict[str, Any], path: str, errors: list[str], check_required: bool = True) -> None:
    expected = schema.get("type")
    type_map = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "integer": int}
    if expected in type_map:
        matched = isinstance(value, type_map[expected])
        if expected in {"number", "integer"} and isinstance(value, bool):
            matched = False
        if expected == "integer" and isinstance(value, float):
            matched = value.is_integer()
        if not matched:
            errors.append(f"{path or 'result'} must have contract type {expected}")
            return
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if check_required:
            for field in required_fields(schema):
                if field not in value:
                    errors.append(f"Missing nested contract field: {path}.{field}" if path else f"Missing contract field: {field}")
        for field, child_schema in properties.items():
            if field in value and isinstance(child_schema, dict):
                check_json_schema(value[field], child_schema, f"{path}.{field}" if path else field, errors)


def walk(value: Any, path: str = ""):
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            yield child, item
            yield from walk(item, child)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from walk(item, f"{path}[{index}]")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    errors: list[str] = []
    warnings: list[str] = []
    checked_artifacts: list[dict[str, Any]] = []
    try:
        case, result = load_json(args.case), load_json(args.result)
        output_dir = Path(args.output_dir).resolve()
        if not isinstance(result, dict):
            raise ValueError("result.json root must be an object")
        expected_case = case.get("case_id") or case.get("id")
        if expected_case and result.get("case_id") != expected_case:
            errors.append(f"case_id must equal {expected_case!r}")
        if result.get("status") not in {"complete", "partial", "failed"}:
            errors.append("status must be complete, partial, or failed")
        contract = case.get("output_contract")
        fields = required_fields(contract)
        if not isinstance(contract, (dict, list)) or not fields:
            errors.append("Missing, empty, or unsupported output_contract; cannot verify required fields")
        for field in fields:
            if field not in result:
                errors.append(f"Missing original output_contract field: {field}")
        if isinstance(contract, dict) and (contract.get("properties") or contract.get("type")):
            check_json_schema(result, contract, "", errors, check_required=False)
        for path, value in walk(result):
            candidate = None
            source_context = any(segment in path.lower() for segment in ("sources[", "sources.", "source_inventory", "evidence[", "provenance["))
            if isinstance(value, str) and Path(value).suffix.lower() in ARTIFACT_SUFFIXES and not source_context:
                if any(token in path.lower() for token in ("artifact", "output", "file", "figure", "export", "editable", "preview", "result_path", "deliverable")):
                    candidate = value
            if candidate:
                resolved = Path(candidate) if Path(candidate).is_absolute() else output_dir / candidate
                try:
                    inside_output = resolved.resolve().is_relative_to(output_dir)
                except AttributeError:
                    inside_output = str(resolved.resolve()).startswith(str(output_dir))
                exists = resolved.is_file()
                checked_artifacts.append({"field": path, "path": candidate, "exists": exists, "under_output": inside_output})
                if not exists:
                    errors.append(f"Declared artifact does not exist: {candidate} ({path})")
                elif not inside_output:
                    warnings.append(f"Declared artifact is outside output directory: {candidate}")
        if not checked_artifacts and result.get("status") != "failed":
            errors.append("No verifiable artifact paths found in result.json")
        keys = {path.rsplit(".", 1)[-1].lower() for path, _ in walk(result)}
        for label, alternatives in {
            "sources": {"sources", "source_inventory", "evidence", "provenance"},
            "uncertainties": {"uncertainties", "uncertainty", "limitations"},
            "changes": {"changes", "change_records", "modifications"},
            "verification": {"verification", "validation", "export_report", "checks"},
        }.items():
            if not keys.intersection(alternatives):
                warnings.append(f"No recognizable {label} field; ensure the original contract still carries this evidence")
        output_files = [str(path.relative_to(output_dir)) for path in output_dir.rglob("*") if path.is_file()]
        if result.get("status") == "complete" and any(word in " ".join(errors).lower() for word in ("missing", "does not exist")):
            errors.append("Complete status is inconsistent with missing fields/artifacts")
    except Exception as exc:
        errors.append(str(exc))
        output_files = []
    report = {"valid": not errors, "errors": errors, "warnings": warnings,
              "checked_artifacts": checked_artifacts, "output_file_count": len(output_files), "output_files": output_files}
    dump_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    sys.exit(main())
