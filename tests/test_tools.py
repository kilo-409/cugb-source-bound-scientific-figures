#!/usr/bin/env python3
"""Self-tests using synthetic data only; no official case content."""
from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from chart_build import render  # noqa: E402
from check_result import required_fields  # noqa: E402
from common import load_json  # noqa: E402
from ir_validate import validate  # noqa: E402
from layout import compute_layout  # noqa: E402
from svg_build import build_svg  # noqa: E402
from svg_edit import EditError, edit_svg  # noqa: E402


class FigureToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ir = load_json(ROOT / "examples/minimal/figure_ir.json")
        self.source_root = ROOT / "examples/minimal"

    def test_minimal_ir_is_valid(self) -> None:
        report = validate(self.ir, source_root=self.source_root)
        self.assertTrue(report["valid"], report)

    def test_unknown_endpoint_and_source_fail(self) -> None:
        changed = copy.deepcopy(self.ir)
        changed["edges"][0]["to"] = "nonexistent"
        changed["nodes"][0]["source_ids"] = ["unknown"]
        report = validate(changed, source_root=self.source_root)
        codes = {item["code"] for item in report["errors"]}
        self.assertIn("edge_endpoint", codes)
        self.assertIn("unknown_source", codes)

    def test_unmarked_cycle_fails(self) -> None:
        changed = copy.deepcopy(self.ir)
        changed["edges"].append({"id": "false_recycle", "from": "product", "to": "feed", "kind": "material", "source_ids": ["SYN1"]})
        report = validate(changed, source_root=self.source_root)
        self.assertFalse(report["valid"])
        self.assertIn("layout_cycle", {item["code"] for item in report["errors"]})

    def test_svg_is_layered_and_editable(self) -> None:
        tree, _ = build_svg(self.ir)
        root = tree.getroot()
        ids = {item.get("id") for item in root.iter()}
        self.assertIn("layer-nodes", ids)
        self.assertIn("node-reactor", ids)
        self.assertIn("edge-water1", ids)
        text = "".join(root.itertext())
        self.assertIn("Feed reservoir", text)
        self.assertIn("Synthetic apparatus", text)

    def test_source_preserving_edit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "original.svg"
            output = base / "edited.svg"
            source.write_text("""<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 400 200'><g id='layer1'><text id='label1' x='10' y='30'>Old</text><path id='path1' d='M0 0 L10 10'/></g></svg>""", encoding="utf-8")
            operations = [
                {"op": "replace_text", "target": "label1", "old": "Old", "new": "New", "source_ids": ["S1"], "reason": "source correction"},
                {"op": "move", "target": "path1", "dx": 4, "dy": 2, "reason": "layout only"},
                {"op": "add_arrow", "id": "arrow1", "x1": 20, "y1": 50, "x2": 100, "y2": 50, "source_ids": ["S1"], "reason": "documented relation"},
            ]
            specification = {
                "sources": [{"id": "S1", "file": "original.svg", "locator": "elements label1/path1"}],
                "operations": operations,
            }
            report = edit_svg(source, output, specification)
            self.assertEqual(report["status"], "complete")
            self.assertIn("Old", source.read_text(encoding="utf-8"))
            edited = output.read_text(encoding="utf-8")
            self.assertIn("New", edited)
            self.assertIn("path1", edited)
            self.assertIn("arrow1", edited)

    def test_chart_uses_actual_rows_and_reports_skips(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            table = base / "synthetic.csv"
            table.write_text("time,value\n0,1.0\n1,2.0\n2,\n3,4.0\n", encoding="utf-8")
            spec = {
                "schema_version": "1.0", "case_id": "synthetic-chart", "data": str(table),
                "chart_type": "line", "x_label": "Time", "y_label": "Value",
                "series": [{"id": "s1", "label": "Synthetic", "x_column": "time", "y_column": "value", "source_ids": ["SYN1"]}],
                "sources": [{"id": "SYN1", "file": "synthetic.csv", "locator": "all rows"}],
                "output_basename": "chart",
            }
            report = render(spec, base / "out")
            self.assertEqual(report["status"], "partial")
            self.assertEqual(report["series"][0]["plotted_row_count"], 3)
            self.assertEqual(report["series"][0]["skipped_rows"], [{"source_row": 4, "reason": "missing required x/y"}])
            self.assertTrue((base / "out/chart.svg").is_file())
            self.assertTrue((base / "out/chart.pdf").is_file())
            self.assertTrue((base / "out/chart.png").is_file())
            self.assertIn("Synthetic", (base / "out/chart.svg").read_text(encoding="utf-8"))

    def test_long_scientific_label_is_not_truncated(self) -> None:
        changed = copy.deepcopy(self.ir)
        label = "temperature 123.456789 kelvin with a chemical condition that must remain complete"
        changed["edges"][0]["label"] = label
        report = validate(changed, source_root=self.source_root)
        self.assertIn("edge_label_overflow", {item["code"] for item in report["errors"]})
        tree, _ = build_svg(changed)
        rendered_text = ["".join(item.itertext()) for item in tree.getroot().iter() if item.tag.endswith("text")]
        self.assertTrue(any("chemical" in value for value in rendered_text))
        self.assertFalse(any("…" in value for value in rendered_text))

    def test_evidence_and_targeted_uncertainty_are_enforced(self) -> None:
        changed = copy.deepcopy(self.ir)
        changed["sources"][0]["file"] = "definitely-not-present.pdf"
        changed["annotations"] = [{"id": "unsupported", "text": "unsupported scientific claim", "x": 20, "y": 20}]
        changed["edges"][0]["status"] = "inferred"
        report = validate(changed, source_root=self.source_root)
        codes = {item["code"] for item in report["errors"]}
        self.assertIn("source_not_found", codes)
        self.assertIn("missing_source", codes)
        self.assertIn("unexplained_status", codes)

    def test_unknown_chart_source_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "data.csv").write_text("x,y\n1,2\n", encoding="utf-8")
            spec = {
                "schema_version": "1.0", "case_id": "synthetic", "data": str(base / "data.csv"),
                "chart_type": "line", "sources": [],
                "series": [{"id": "s1", "label": "S", "x_column": "x", "y_column": "y", "source_ids": ["NOT_DECLARED"]}],
            }
            with self.assertRaises(ValueError):
                render(spec, base / "out")

    def test_doctype_pi_and_unrelated_subtrees_survive_edit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source, output = base / "original.svg", base / "edited.svg"
            original = """<?xml version='1.0'?><!DOCTYPE svg [<!ENTITY label 'Old'>]><?work instruction?><svg xmlns='http://www.w3.org/2000/svg'><!--keep--><g id='remove'><text id='child'>Remove</text></g><g id='keep'><text id='label1'>&label;</text></g></svg>"""
            source.write_text(original, encoding="utf-8")
            specification = {
                "sources": [{"id": "S1", "file": "original.svg", "locator": "group remove"}],
                "operations": [{"op": "remove", "target": "remove", "source_ids": ["S1"], "reason": "authorized removal"}],
            }
            report = edit_svg(source, output, specification)
            edited = output.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE svg", edited)
            self.assertIn("<?work instruction?>", edited)
            self.assertIn("<!--keep-->", edited)
            self.assertNotIn("child", report["untouched_original_ids"])
            self.assertIn("child", report["removed_original_ids"])
            self.assertIn("label1", report["untouched_original_ids"])

    def test_malformed_geometry_and_duplicate_bars_fail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "original.svg"
            source.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            specification = {
                "sources": [{"id": "S1", "file": "original.svg", "locator": "root"}],
                "operations": [{"op": "add_rect", "id": "bad", "source_ids": ["S1"], "reason": "probe"}],
            }
            with self.assertRaises(EditError):
                edit_svg(source, base / "bad.svg", specification)
            self.assertFalse((base / "bad.svg").exists())
            (base / "data.csv").write_text("category,value\nA,1\nA,2\n", encoding="utf-8")
            chart = {
                "schema_version": "1.0", "case_id": "synthetic", "data": str(base / "data.csv"), "chart_type": "bar",
                "sources": [{"id": "S1", "file": "data.csv", "locator": "both rows"}],
                "series": [{"id": "s1", "label": "S", "x_column": "category", "y_column": "value", "source_ids": ["S1"]}],
            }
            with self.assertRaisesRegex(ValueError, "duplicate categories"):
                render(chart, base / "chart")

    def test_contract_enumerates_all_properties(self) -> None:
        contract = {"required": ["a"], "properties": {"a": {"type": "string"}, "b": {"type": "string"}}}
        self.assertEqual(required_fields(contract), ["a", "b"])

    def test_missing_export_input_writes_failure_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            report = base / "failure.json"
            process = subprocess.run([
                sys.executable, str(ROOT / "scripts/export_svg.py"), str(base / "missing.svg"),
                "--out-dir", str(base), "--report", str(report),
            ], capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(process.returncode, 2)
            self.assertTrue(report.is_file())
            value = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(value["status"], "failed")
            self.assertFalse(value["outputs_committed"])

    def test_automatic_topological_ranks(self) -> None:
        changed = copy.deepcopy(self.ir)
        for node in changed["nodes"]:
            node.pop("rank", None)
        self.assertTrue(validate(changed, source_root=self.source_root)["valid"])
        positioned, _ = compute_layout(changed)
        ranks = {node["id"]: node["rank"] for node in positioned["nodes"]}
        self.assertEqual(ranks, {"feed": 0, "pump": 1, "reactor": 2, "product": 3, "sensor": 3})
        self.assertEqual(len({node["x"] for node in positioned["nodes"]}), 4)

    def test_tspan_edit_and_invalid_path_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "original.svg"
            source.write_text("<svg xmlns='http://www.w3.org/2000/svg'><text id='label'><tspan id='part'>Old</tspan></text></svg>", encoding="utf-8")
            sources = [{"id": "S1", "file": "original.svg", "locator": "tspan part"}]
            edited = base / "edited.svg"
            edit_svg(source, edited, {"sources": sources, "operations": [{"op": "replace_text", "target": "part", "new": "New", "source_ids": ["S1"], "reason": "correction"}]})
            self.assertIn("New", edited.read_text(encoding="utf-8"))
            with self.assertRaises(EditError):
                edit_svg(source, base / "invalid.svg", {"sources": sources, "operations": [{"op": "add_path", "id": "bad", "d": "this is not a path", "source_ids": ["S1"], "reason": "probe"}]})

    def test_unbroken_long_label_is_wrapped_or_rejected(self) -> None:
        changed = copy.deepcopy(self.ir)
        changed["nodes"][0]["label"] = "A" * 200
        report = validate(changed, source_root=self.source_root)
        self.assertFalse(report["valid"])
        self.assertTrue({"text_overflow", "text_width_overflow"}.intersection(item["code"] for item in report["errors"]))

    def test_chart_must_cite_actual_data_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "actual.csv").write_text("x,y\n1,2\n", encoding="utf-8")
            (base / "declared.csv").write_text("x,y\n9,9\n", encoding="utf-8")
            spec = {
                "schema_version": "1.0", "case_id": "synthetic", "data": str(base / "actual.csv"), "chart_type": "line",
                "sources": [{"id": "S1", "file": "declared.csv", "locator": "all rows"}],
                "series": [{"id": "s1", "label": "S", "x_column": "x", "y_column": "y", "source_ids": ["S1"]}],
            }
            with self.assertRaisesRegex(ValueError, "plotted data file"):
                render(spec, base / "out")

    def test_artifact_outside_output_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            output = base / "output"
            output.mkdir()
            external = base / "external.svg"
            external.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            case = base / "case.json"
            result = base / "result.json"
            case.write_text(json.dumps({"case_id": "c1", "output_contract": {"properties": {"main_result": {"type": "string"}}}}), encoding="utf-8")
            result.write_text(json.dumps({"case_id": "c1", "status": "complete", "main_result": str(external), "sources": [], "uncertainties": [], "changes": [], "verification": {}}), encoding="utf-8")
            process = subprocess.run([sys.executable, str(ROOT / "scripts/check_result.py"), "--case", str(case), "--result", str(result), "--output-dir", str(output), "--report", str(base / "check.json")], capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(process.returncode, 2)
            self.assertIn("outside output", json.loads((base / "check.json").read_text(encoding="utf-8"))["errors"][0])

    @unittest.skipUnless(importlib.util.find_spec("cairosvg"), "CairoSVG renderer not installed")
    def test_transparent_blank_export_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            empty = base / "empty.svg"
            empty.write_text("<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100' viewBox='0 0 100 100'/>", encoding="utf-8")
            report = base / "blank.json"
            process = subprocess.run([sys.executable, str(ROOT / "scripts/export_svg.py"), str(empty), "--out-dir", str(base), "--png-width", "100", "--report", str(report)], capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(process.returncode, 2)
            self.assertTrue(any("blank" in error for error in json.loads(report.read_text(encoding="utf-8"))["errors"]))


if __name__ == "__main__":
    unittest.main()
