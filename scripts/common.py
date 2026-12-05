#!/usr/bin/env python3
"""Shared, dependency-free helpers for the source-bound figure tools."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any, Iterable

ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def load_json(path: str | os.PathLike[str]) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def dump_json(path: str | os.PathLike[str], value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(target)


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(ID_RE.fullmatch(value))


def display_width(text: str) -> float:
    """Approximate text width in font-size units, including CJK glyphs."""
    width = 0.0
    for character in text:
        if character == "\t":
            width += 2.0
        elif unicodedata.east_asian_width(character) in {"W", "F"}:
            width += 1.0
        elif character.isspace():
            width += 0.33
        elif character in "iljItf.,:;'!|()[]{}":
            width += 0.32
        elif character in "mwMW@#%":
            width += 0.88
        else:
            width += 0.56
    return width


def wrap_text(text: str, max_units: float) -> list[str]:
    """Wrap Latin text at spaces and CJK text between characters."""
    text = str(text or "")
    if not text:
        return []
    lines: list[str] = []
    for paragraph in text.splitlines() or [text]:
        if display_width(paragraph) <= max_units:
            lines.append(paragraph)
            continue
        current = ""
        tokens = re.findall(r"[A-Za-z0-9_+./%×=<>-]+\s*|\s+|.", paragraph)
        for token in tokens:
            if display_width(token.rstrip()) > max_units:
                if current.strip():
                    lines.append(current.rstrip())
                current = ""
                piece = ""
                for character in token:
                    if piece and display_width(piece + character) > max_units:
                        lines.append(piece.rstrip())
                        piece = character.lstrip()
                    else:
                        piece += character
                current = piece
                continue
            candidate = current + token
            if current and display_width(candidate.rstrip()) > max_units:
                lines.append(current.rstrip())
                current = token.lstrip()
            else:
                current = candidate
        if current or not lines:
            lines.append(current.rstrip())
    return lines


def command_version(command: str, args: Iterable[str] = ("--version",)) -> str | None:
    executable = shutil.which(command)
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable, *args], capture_output=True, text=True, timeout=20, check=False
        )
        output = (result.stdout or result.stderr).strip().splitlines()
        return output[0] if output else f"{command} available"
    except (OSError, subprocess.SubprocessError):
        return f"{command} available; version query failed"


def file_record(path: str | os.PathLike[str], base: Path | None = None) -> dict[str, Any]:
    item = Path(path).resolve()
    try:
        name = str(item.relative_to(base.resolve())) if base else item.name
    except ValueError:
        name = str(item)
    return {
        "path": name,
        "size_bytes": item.stat().st_size,
        "sha256": sha256_file(item),
    }


def relative_or_absolute(path: str | os.PathLike[str], base: str | os.PathLike[str]) -> str:
    item = Path(path).resolve()
    try:
        return str(item.relative_to(Path(base).resolve()))
    except ValueError:
        return str(item)
