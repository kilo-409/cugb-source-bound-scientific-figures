#!/usr/bin/env python3
"""Evidence-ledger checks shared by IR and chart builders."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from common import sha256_file, valid_id


def default_source_root(owner_path: str | Path) -> Path:
    runtime_input = Path("/input")
    return runtime_input.resolve() if runtime_input.is_dir() else Path(owner_path).resolve().parent


def validate_ledger(sources: Any, source_root: str | Path, verify_files: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return verified source records and structured errors."""
    errors: list[dict[str, Any]] = []
    verified: list[dict[str, Any]] = []
    if not isinstance(sources, list) or not sources:
        return verified, [{"code": "source_ledger", "message": "A nonempty sources array is required."}]
    root = Path(source_root).resolve()
    seen: set[str] = set()
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            errors.append({"code": "source_type", "message": f"sources[{index}] must be an object."})
            continue
        source_id = source.get("id")
        if not valid_id(source_id):
            errors.append({"code": "source_id", "message": f"sources[{index}] has an invalid ID."})
            continue
        if source_id in seen:
            errors.append({"code": "duplicate_source", "message": f"Duplicate source ID {source_id}."})
        seen.add(source_id)
        if not isinstance(source.get("file"), str) or not source.get("file", "").strip():
            errors.append({"code": "source_file", "message": f"Source {source_id} requires file.", "target_ids": [source_id]})
            continue
        if not isinstance(source.get("locator"), str) or not source.get("locator", "").strip():
            errors.append({"code": "source_locator", "message": f"Source {source_id} requires a precise locator.", "target_ids": [source_id]})
        resolved = Path(source["file"])
        if not resolved.is_absolute():
            resolved = root / resolved
        resolved = resolved.resolve()
        try:
            within_root = resolved.is_relative_to(root)
        except AttributeError:
            within_root = str(resolved).startswith(str(root))
        record = dict(source)
        record["resolved_path"] = str(resolved)
        if verify_files:
            if not within_root:
                errors.append({"code": "source_outside_root", "message": f"Source {source_id} is outside declared source root {root}.", "target_ids": [source_id]})
            elif not resolved.is_file():
                errors.append({"code": "source_not_found", "message": f"Source {source_id} file not found under {root}: {source['file']}", "target_ids": [source_id]})
            else:
                record["sha256"] = sha256_file(resolved)
                record["size_bytes"] = resolved.stat().st_size
        verified.append(record)
    return verified, errors


def validate_references(item: dict[str, Any], declared_ids: set[str], required: bool = True) -> list[dict[str, Any]]:
    item_id = str(item.get("id", "unknown"))
    refs = item.get("source_ids")
    if refs is None and not required:
        return []
    if not isinstance(refs, list) or not refs or not all(isinstance(ref, str) and ref for ref in refs):
        return [{"code": "missing_source", "message": "source_ids must be a nonempty array of strings.", "target_ids": [item_id]}]
    return [
        {"code": "unknown_source", "message": f"Unknown source ID {ref}.", "target_ids": [item_id, ref]}
        for ref in refs if ref not in declared_ids
    ]


def targeted_uncertainties(ir_or_spec: dict[str, Any]) -> set[str]:
    return {
        target
        for uncertainty in ir_or_spec.get("uncertainties", [])
        if isinstance(uncertainty, dict)
        for target in uncertainty.get("affected_ids", [])
        if isinstance(target, str)
    }
