#!/usr/bin/env python3
"""Inventory actual case files and extract inspection evidence without inventing content."""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from common import dump_json, file_record, load_json, sha256_file


def inspect_table(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        sample = handle.read(8192)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
        except csv.Error:
            dialect = csv.excel_tab if path.suffix.lower() == ".tsv" else csv.excel
        reader = csv.DictReader(handle, dialect=dialect)
        headers = reader.fieldnames or []
        rows = 0
        nonempty = {key: 0 for key in headers}
        numeric: dict[str, list[float]] = {key: [] for key in headers}
        nonnumeric = {key: 0 for key in headers}
        preview: list[dict[str, Any]] = []
        for row in reader:
            rows += 1
            if rows <= 8:
                preview.append(dict(row))
            for key in headers:
                value = (row.get(key) or "").strip()
                if not value:
                    continue
                nonempty[key] += 1
                try:
                    numeric[key].append(float(value))
                except ValueError:
                    nonnumeric[key] += 1
    columns = []
    for key in headers:
        values = numeric[key]
        columns.append({
            "name": key, "nonempty_rows": nonempty[key], "missing_rows": rows - nonempty[key],
            "numeric_rows": len(values), "nonnumeric_rows": nonnumeric[key],
            "numeric_min": min(values) if values else None, "numeric_max": max(values) if values else None,
        })
    return {"row_count": rows, "columns": columns, "preview_first_rows": preview}


def inspect_svg(path: Path) -> dict[str, Any]:
    root = ET.parse(path).getroot()
    ids = [item.get("id") for item in root.iter() if item.get("id")]
    texts = ["".join(item.itertext()) for item in root.iter() if item.tag.rsplit("}", 1)[-1] == "text"]
    return {"root_tag": root.tag, "viewBox": root.get("viewBox"), "width": root.get("width"),
            "height": root.get("height"), "ids": ids, "text_values": texts,
            "embedded_image_count": sum(item.tag.rsplit("}", 1)[-1] == "image" for item in root.iter())}


def inspect_pdf(path: Path, work: Path, relative: Path) -> dict[str, Any]:
    result: dict[str, Any] = {}
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        info = subprocess.run([pdfinfo, str(path)], capture_output=True, text=True, timeout=30, check=False)
        result["pdfinfo_returncode"] = info.returncode
        result["metadata"] = dict(
            (line.split(":", 1)[0].strip(), line.split(":", 1)[1].strip())
            for line in info.stdout.splitlines() if ":" in line
        )
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        output = work / "text" / relative.parent / (relative.name + ".txt")
        output.parent.mkdir(parents=True, exist_ok=True)
        extraction = subprocess.run([pdftotext, "-layout", str(path), str(output)], capture_output=True, text=True, timeout=90, check=False)
        result["pdftotext_returncode"] = extraction.returncode
        result["pdftotext_stderr"] = extraction.stderr[-2000:]
        if output.is_file():
            result["text_output"] = str(output)
            result["text_size_bytes"] = output.stat().st_size
    else:
        result["text_extraction"] = "pdftotext unavailable"
    return result


def inspect_file(path: Path, input_root: Path, work: Path) -> dict[str, Any]:
    relative = path.relative_to(input_root)
    record = file_record(path, input_root)
    suffix = path.suffix.lower()
    try:
        if suffix in {".csv", ".tsv"}:
            record["table"] = inspect_table(path)
        elif suffix == ".svg":
            record["svg"] = inspect_svg(path)
        elif suffix == ".pdf":
            record["pdf"] = inspect_pdf(path, work, relative)
        elif suffix == ".png":
            with open(path, "rb") as handle:
                header = handle.read(24)
            if header[:8] == b"\x89PNG\r\n\x1a\n":
                record["pixel_size"] = struct.unpack(">II", header[16:24])
        elif suffix in {".pptx", ".docx", ".xlsx"}:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
            record["office"] = {
                "valid_zip": True,
                "slide_count": sum(name.startswith("ppt/slides/slide") and name.endswith(".xml") for name in names),
                "media_count": sum("/media/" in name for name in names),
            }
        elif suffix == ".json":
            value = load_json(path)
            record["json_top_level_keys"] = sorted(value) if isinstance(value, dict) else None
    except Exception as exc:
        record["inspection_error"] = str(exc)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    input_root, work = Path(args.input).resolve(), Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in input_root.rglob("*") if path.is_file())
    inventory = {
        "input_root": str(input_root), "file_count": len(files),
        "files": [inspect_file(path, input_root, work) for path in files],
    }
    case_path = input_root / "case.json"
    if case_path.is_file():
        case = load_json(case_path)
        inventory["case_id"] = case.get("case_id") or case.get("id")
        inventory["output_contract"] = case.get("output_contract")
    dump_json(work / "source_inventory.json", inventory)
    print(json.dumps({"inventory": str(work / 'source_inventory.json'), "files": len(files),
                      "inspection_errors": sum("inspection_error" in item for item in inventory["files"])}, ensure_ascii=False, indent=2))
    return 3 if any("inspection_error" in item for item in inventory["files"]) else 0


if __name__ == "__main__":
    sys.exit(main())
