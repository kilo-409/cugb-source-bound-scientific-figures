#!/usr/bin/env python3
"""Export SVG to real PNG/PDF and record mechanical rendering checks."""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import command_version, dump_json, file_record, sha256_file


def run(command: list[str], timeout: int = 120) -> dict[str, Any]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "command": command, "returncode": result.returncode,
            "stdout": result.stdout[-4000:], "stderr": result.stderr[-4000:],
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"command": command, "returncode": 127, "stdout": "", "stderr": str(exc)}


def png_size(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as handle:
            header = handle.read(24)
        if header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
            return struct.unpack(">II", header[16:24])
    except OSError:
        pass
    return None


def inspect_svg(path: Path) -> dict[str, Any]:
    root = ET.parse(path).getroot()
    tags = lambda name: root.findall(f".//{{http://www.w3.org/2000/svg}}{name}")
    text_values = ["".join(item.itertext()).strip() for item in tags("text")]
    ids = [item.attrib["id"] for item in root.iter() if "id" in item.attrib]
    view_box = root.attrib.get("viewBox")
    width, height = root.attrib.get("width"), root.attrib.get("height")
    if view_box:
        match = re.fullmatch(r"\s*[-+\d.eE]+\s+[-+\d.eE]+\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*", view_box)
        if match:
            width, height = match.groups()
    font_families = sorted({item.attrib["font-family"] for item in root.iter() if "font-family" in item.attrib})
    return {
        "xml_parse": "ok", "width": width, "height": height, "viewBox": view_box,
        "text_element_count": len(text_values), "empty_text_elements": sum(not value for value in text_values),
        "path_count": len(tags("path")), "image_count": len(tags("image")),
        "id_count": len(ids), "duplicate_ids": sorted({item for item in ids if ids.count(item) > 1}),
        "font_families": font_families,
        "has_embedded_ir": any(item.attrib.get("id") == "figure-ir" for item in tags("metadata")),
        "text_values": text_values,
    }


def inspect_pdf(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"exists": path.is_file()}
    if not path.is_file():
        return result
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        info = run([pdfinfo, str(path)])
        result["pdfinfo_returncode"] = info["returncode"]
        for line in info["stdout"].splitlines():
            if line.startswith(("Pages:", "Page size:", "PDF version:", "Tagged:")):
                key, value = line.split(":", 1)
                result[key.strip().lower().replace(" ", "_")] = value.strip()
    pdffonts = shutil.which("pdffonts")
    if pdffonts:
        fonts = run([pdffonts, str(path)])
        result["pdffonts_returncode"] = fonts["returncode"]
        lines = [line for line in fonts["stdout"].splitlines() if line.strip()]
        result["font_rows"] = lines[2:] if len(lines) > 2 else []
        result["all_listed_fonts_embedded"] = all(
            re.search(r"\syes\s+(yes|no)\s+(yes|no)\s+", line) for line in result["font_rows"]
        ) if result["font_rows"] else None
    return result


def export_with_cairosvg(svg: Path, pdf: Path, png: Path, width: int) -> dict[str, Any]:
    module = importlib.import_module("cairosvg")
    version = getattr(module, "__version__", "unknown")
    module.svg2pdf(url=str(svg), write_to=str(pdf))
    module.svg2png(url=str(svg), write_to=str(png), output_width=width)
    return {"renderer": "CairoSVG", "version": version, "vector_pdf": True}


def export(svg: Path, pdf: Path, png: Path, width: int) -> dict[str, Any]:
    attempts: list[dict[str, Any]] = []
    try:
        if importlib.util.find_spec("cairosvg"):
            for item in (pdf, png):
                item.unlink(missing_ok=True)
            return export_with_cairosvg(svg, pdf, png, width)
    except Exception as exc:
        attempts.append({"renderer": "CairoSVG", "error": str(exc)})
    inkscape = shutil.which("inkscape")
    if inkscape:
        for item in (pdf, png):
            item.unlink(missing_ok=True)
        pdf_run = run([inkscape, str(svg), "--export-type=pdf", f"--export-filename={pdf}"])
        png_run = run([inkscape, str(svg), "--export-type=png", f"--export-filename={png}", f"--export-width={width}"])
        attempts.extend([{"renderer": "Inkscape PDF", **pdf_run}, {"renderer": "Inkscape PNG", **png_run}])
        if pdf_run["returncode"] == 0 and png_run["returncode"] == 0 and pdf.is_file() and png.is_file():
            return {"renderer": "Inkscape", "version": command_version("inkscape"), "vector_pdf": True, "attempts": attempts}
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        for item in (pdf, png):
            item.unlink(missing_ok=True)
        pdf_run = run([rsvg, "-f", "pdf", "-o", str(pdf), str(svg)])
        png_run = run([rsvg, "-f", "png", "-w", str(width), "-o", str(png), str(svg)])
        attempts.extend([{"renderer": "rsvg-convert PDF", **pdf_run}, {"renderer": "rsvg-convert PNG", **png_run}])
        if pdf_run["returncode"] == 0 and png_run["returncode"] == 0 and pdf.is_file() and png.is_file():
            return {"renderer": "rsvg-convert", "version": command_version("rsvg-convert"), "vector_pdf": True, "attempts": attempts}
    mutool = shutil.which("mutool")
    if mutool:
        for item in (pdf, png):
            item.unlink(missing_ok=True)
        pdf_run = run([mutool, "convert", "-o", str(pdf), str(svg)])
        png_run = run([mutool, "draw", "-q", "-o", str(png), "-w", str(width), str(svg)])
        attempts.extend([{"renderer": "MuPDF PDF", **pdf_run}, {"renderer": "MuPDF PNG", **png_run}])
        if pdf_run["returncode"] == 0 and png_run["returncode"] == 0 and pdf.is_file() and png.is_file():
            return {"renderer": "MuPDF", "version": command_version("mutool", ("-v",)), "vector_pdf": True, "attempts": attempts}
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    convert = shutil.which("magick") or shutil.which("convert")
    if soffice and convert:
        for item in (pdf, png):
            item.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory(prefix="figure-export-") as directory:
            temp_dir = Path(directory)
            pdf_run = run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(temp_dir), str(svg)])
            generated_pdf = temp_dir / f"{svg.stem}.pdf"
            if generated_pdf.is_file():
                shutil.copyfile(generated_pdf, pdf)
            png_run = run([convert, "-background", "white", "-density", "300", str(svg), "-resize", f"{width}x", str(png)])
            attempts.extend([{"renderer": "LibreOffice PDF", **pdf_run}, {"renderer": "ImageMagick PNG", **png_run}])
            if pdf_run["returncode"] == 0 and png_run["returncode"] == 0 and pdf.is_file() and png.is_file():
                return {"renderer": "LibreOffice + ImageMagick", "version": command_version("soffice"), "vector_pdf": None, "attempts": attempts}
    raise RuntimeError("No successful SVG renderer. Provide CairoSVG, Inkscape, rsvg-convert, MuPDF, or LibreOffice + ImageMagick. " + json.dumps(attempts, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", help="Input SVG")
    parser.add_argument("--out-dir", help="Export directory; default is SVG parent")
    parser.add_argument("--basename", help="Output basename; default is SVG stem")
    parser.add_argument("--png-width", type=int, default=4800, help="PNG pixel width")
    parser.add_argument("--report", help="Export report JSON")
    args = parser.parse_args()
    svg = Path(args.svg).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else svg.parent
    basename = args.basename or svg.stem
    pdf, png = out_dir / f"{basename}.pdf", out_dir / f"{basename}.png"
    report_path = Path(args.report) if args.report else out_dir / f"{basename}_export_report.json"
    report: dict[str, Any] = {
        "input_svg": str(svg), "requested_png_width": args.png_width,
        "status": "failed", "outputs_committed": False, "artifacts": [],
    }
    try:
        if args.png_width < 1:
            raise ValueError("png-width must be positive")
        if not svg.is_file():
            raise FileNotFoundError(f"Input SVG does not exist: {svg}")
        out_dir.mkdir(parents=True, exist_ok=True)
        report["input_sha256"] = sha256_file(svg)
        report["svg_checks"] = inspect_svg(svg)
        errors: list[str] = []
        warnings: list[str] = []
        with tempfile.TemporaryDirectory(prefix=".fresh-export-", dir=out_dir) as directory:
            fresh_pdf, fresh_png = Path(directory) / pdf.name, Path(directory) / png.name
            report["export"] = export(svg, fresh_pdf, fresh_png, args.png_width)
            for item in (fresh_pdf, fresh_png):
                if not item.is_file() or item.stat().st_size == 0:
                    raise RuntimeError(f"Renderer did not create a nonempty output: {item.name}")
            report["png"] = {"exists": fresh_png.is_file(), "pixel_size": png_size(fresh_png)}
            report["pdf"] = inspect_pdf(fresh_pdf)
            if not report["png"]["pixel_size"]:
                errors.append("PNG missing or unreadable")
            elif report["png"]["pixel_size"][0] != args.png_width:
                errors.append(f"PNG width is {report['png']['pixel_size'][0]}, expected {args.png_width}")
            if report["pdf"].get("pdfinfo_returncode") not in (None, 0):
                errors.append("PDF missing or unreadable")
            if report["svg_checks"]["duplicate_ids"]:
                errors.append("SVG contains duplicate IDs")
            if report["svg_checks"]["empty_text_elements"]:
                warnings.append("SVG contains empty text elements")
            if report["svg_checks"]["text_element_count"] == 0:
                warnings.append("SVG contains no editable text elements")
            if report["pdf"].get("all_listed_fonts_embedded") is False:
                warnings.append("pdffonts reports at least one non-embedded font")
            for family in report["svg_checks"]["font_families"]:
                first = family.split(",")[0].strip(" '\"")
                match = shutil.which("fc-match")
                if match and first and "sans-serif" not in first and first != "serif":
                    found = run([match, "-f", "%{family}\n", first])
                    resolved = found["stdout"].strip()
                    report.setdefault("font_matches", {})[first] = resolved
                    if first.casefold() not in resolved.casefold():
                        warnings.append(f"Requested font {first!r} resolved to {resolved!r}; inspect glyph coverage")
            try:
                from PIL import Image, ImageChops
                with Image.open(fresh_png) as image:
                    if "A" in image.getbands() or "transparency" in image.info:
                        rgba = image.convert("RGBA")
                        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                        rgb = Image.alpha_composite(background, rgba).convert("RGB")
                    else:
                        rgb = image.convert("RGB")
                    background = Image.new("RGB", rgb.size, "white")
                    if ImageChops.difference(rgb, background).getbbox() is None:
                        errors.append("PNG is blank after alpha compositing on white")
            except ImportError:
                report["blank_png_check"] = "Pillow unavailable; visual inspection required"
            pdftotext = shutil.which("pdftotext")
            if pdftotext:
                extracted = run([pdftotext, str(fresh_pdf), "-"])
                normalized_pdf = re.sub(r"\s+", "", extracted["stdout"])
                svg_text = [re.sub(r"\s+", "", value) for value in report["svg_checks"]["text_values"] if value.strip()]
                missing = [value for value in svg_text if value and value not in normalized_pdf]
                report["pdf_text_check"] = {"svg_text_count": len(svg_text), "not_extracted_count": len(missing), "examples": missing[:10]}
                if missing:
                    warnings.append("Some SVG strings were not extractable as complete PDF text; inspect glyphs and clipping manually")
            report["errors"], report["warnings"] = errors, warnings
            report["status"] = "complete" if not errors else "failed"
            if not errors:
                os.replace(fresh_pdf, pdf)
                os.replace(fresh_png, png)
                report["outputs_committed"] = True
                report["artifacts"] = [file_record(pdf), file_record(png)]
        report["verification_scope"] = "Mechanical XML/file/dimension/font-discovery/PDF checks only; scientific correctness and missing-glyph review require final visual inspection."
    except Exception as exc:
        report["errors"] = [str(exc)]
        report["warnings"] = []
        report["status"] = "failed"
    dump_json(report_path, report)
    print(json.dumps({"status": report["status"], "outputs_committed": report["outputs_committed"],
                      "png": str(png), "pdf": str(pdf), "errors": report.get("errors", []),
                      "warnings": report.get("warnings", []), "report": str(report_path)}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
