"""t110u: Multi-Axis Charts, Reordered Page Editor, Unit Warnings, Legend, and N x M Grid Layouts."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
from pathlib import Path
import json
import re
import tempfile
import unittest

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import pages

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


class TestT110u(unittest.TestCase):
    def test_1_multi_axis_schema_duplicate_metric_and_legacy_migration(self):
        # Multi-axis page with same metric appearing in both 'temp' and 'merged'
        raw = {
            "id": "demo-multi",
            "title": "Demo Multi",
            "metrics": [
                {"key": "t", "tier": "raw", "source": "aht20.temp", "label": "Temp", "unit": "°C", "display": True, "plot": True},
                {"key": "fl", "tier": "derived", "source": "aht20.feels_like", "label": "Feels", "unit": "°C", "display": True, "plot": True},
                {"key": "h", "tier": "raw", "source": "aht20.hum", "label": "Hum", "unit": "%RH", "display": True, "plot": True},
            ],
            "charts": [
                {"id": "temp", "title": "Temperature", "axes": [{"name": "Temperature", "ticks": "left", "y_min": 18, "y_max": 36, "metrics": ["t", "fl"]}]},
                {"id": "merged", "title": "Merged", "axes": [
                    {"name": "Temperature", "ticks": "left", "y_min": 18, "y_max": 36, "metrics": ["t", "fl"]},
                    {"name": "Humidity", "ticks": "right", "y_min": 30, "y_max": 90, "metrics": ["h"]},
                ]},
            ],
            "layouts": [
                {"id": "ud", "name": "Stacked", "icon": "rows-2", "cols": 1, "rows": 2, "cells": ["temp", "merged"]},
            ],
            "default_layout": "ud",
        }
        v = pages.validate_page(raw)
        self.assertEqual(len(v["charts"]), 2)
        self.assertEqual(v["charts"][0]["axes"][0]["metrics"], ["t", "fl"])
        self.assertEqual(v["charts"][1]["axes"][0]["metrics"], ["t", "fl"])
        self.assertEqual(v["charts"][1]["axes"][1]["ticks"], "right")
        self.assertNotIn("chart_id", v["metrics"][0])

        # Invalid y_min >= y_max raises
        bad_y = json.loads(json.dumps(raw))
        bad_y["charts"][0]["axes"][0]["y_min"] = 40
        bad_y["charts"][0]["axes"][0]["y_max"] = 20
        with self.assertRaises(pages.PageError):
            pages.validate_page(bad_y)

        # Invalid ticks value raises
        bad_ticks = json.loads(json.dumps(raw))
        bad_ticks["charts"][0]["axes"][0]["ticks"] = "top"
        with self.assertRaises(pages.PageError):
            pages.validate_page(bad_ticks)

        # Legacy migration: charts without axes + metrics with chart_id
        legacy = {
            "id": "legacy-pg",
            "title": "Legacy",
            "metrics": [
                {"key": "aht20.temp", "tier": "raw", "source": "aht20.temp", "label": "Temp", "unit": "°C", "chart_id": "c1", "display": True, "plot": True},
                {"key": "aht20.hum", "tier": "raw", "source": "aht20.hum", "label": "Hum", "unit": "%RH", "chart_id": "c2", "display": True, "plot": True},
            ],
            "charts": [
                {"id": "c1", "title": "Temp", "unit": "°C", "y_min": 15, "y_max": 35},
                {"id": "c2", "title": "Hum", "unit": "%RH", "y_min": 20, "y_max": 90},
            ],
        }
        migrated = pages.validate_page(legacy)
        self.assertEqual(migrated["charts"][0]["axes"][0]["metrics"], ["temp"])
        self.assertEqual(migrated["charts"][0]["axes"][0]["ticks"], "left")
        self.assertEqual(migrated["charts"][0]["axes"][0]["y_min"], 15.0)
        self.assertEqual(migrated["charts"][1]["axes"][0]["metrics"], ["hum"])
        self.assertNotIn("chart_id", migrated["metrics"][0])
        self.assertTrue(len(migrated["layouts"]) >= 2)

    def test_2_editor_section_order_and_no_chart_column_in_metrics(self):
        html = (STATIC / "page-editor.html").read_text(encoding="utf-8")
        headings = re.findall(r"<h2>([^<]+)</h2>", html)
        self.assertEqual(
            headings,
            [
                "1. General",
                "2. Metrics",
                "3. Plots",
                "4. Layouts",
                "5. Detectors (Python .py) for this dashboard",
            ],
        )
        # Metrics table header must NOT have a Chart column
        m = re.search(r'<table[^>]+id="peMetricsTable".*?<thead>(.*?)</thead>', html, re.S)
        self.assertIsNotNone(m)
        ths = [t.strip() for t in re.findall(r"<th>(.*?)</th>", m.group(1))]
        self.assertNotIn("Chart", ths)
        self.assertIn("Metric ID", ths)
        self.assertIn("Display", ths)
        self.assertIn("Plot", ths)

    def test_3_unit_mismatch_warning_and_legend_checkbox(self):
        ed_js = (STATIC / "page-editor.js").read_text(encoding="utf-8")
        self.assertIn("axisMixedUnits", ed_js)
        self.assertIn("pe-unit-warn", ed_js)
        self.assertIn("Mixed units on this axis", ed_js)

        pg_html = (STATIC / "page.html").read_text(encoding="utf-8")
        self.assertIn('id="showLegendChk"', pg_html)
        # Default unchecked (no checked attribute on showLegendChk)
        self.assertNotRegex(pg_html, r'id="showLegendChk"[^>]*checked')

        pg_js = (STATIC / "page.js").read_text(encoding="utf-8")
        self.assertIn("showLegend: false", pg_js)
        self.assertIn("pg-legend", pg_js)
        self.assertIn('ticks === "left"', pg_js)
        self.assertIn('ticks === "right"', pg_js)

    def test_4_live_temp_humidity_schema_charts_and_layouts(self):
        p = pages.get_page("temp-humidity", filepath=_iso_os.environ.get("ROOMIOT_TEST_PAGES") or ROOT / "data" / "pages.json")
        self.assertIsNotNone(p)
        charts = {c["id"]: c for c in p["charts"]}
        self.assertEqual(list(charts.keys()), ["temp", "hum", "merged"])
        self.assertEqual(charts["temp"]["axes"][0]["metrics"], ["temp", "feels_like"])
        self.assertEqual(charts["hum"]["axes"][0]["metrics"], ["hum"])
        self.assertEqual(len(charts["merged"]["axes"]), 2)
        self.assertEqual(charts["merged"]["axes"][0]["ticks"], "left")
        self.assertEqual(charts["merged"]["axes"][0]["metrics"], ["temp", "feels_like"])
        self.assertEqual(charts["merged"]["axes"][1]["ticks"], "right")
        self.assertEqual(charts["merged"]["axes"][1]["metrics"], ["hum"])

        layouts = {l["id"]: l for l in p["layouts"]}
        self.assertEqual(list(layouts.keys()), ["lr", "ud", "merged"])
        self.assertEqual((layouts["lr"]["cols"], layouts["lr"]["rows"]), (2, 1))
        self.assertEqual((layouts["ud"]["cols"], layouts["ud"]["rows"]), (1, 2))
        self.assertEqual((layouts["merged"]["cols"], layouts["merged"]["rows"]), (1, 1))
        self.assertEqual(p["default_layout"], "ud")

    def test_5_custom_2x3_grid_layout_with_empty_bottom_left_cell(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "pages.json"
            pass
            payload = {
                "id": "grid2x3",
                "title": "Grid 2x3",
                "metrics": [
                    {"key": "t", "tier": "raw", "source": "aht20.temp", "label": "Temp", "unit": "°C", "display": True, "plot": True},
                    {"key": "h", "tier": "raw", "source": "aht20.hum", "label": "Hum", "unit": "%RH", "display": True, "plot": True},
                ],
                "charts": [
                    {"id": "c1", "title": "C1", "axes": [{"name": "T", "ticks": "left", "metrics": ["t"]}]},
                    {"id": "c2", "title": "C2", "axes": [{"name": "H", "ticks": "right", "metrics": ["h"]}]},
                    {"id": "c3", "title": "C3", "axes": [{"name": "None", "ticks": "none", "metrics": ["t"]}]},
                ],
                "layouts": [
                    {
                        "id": "custom2x3",
                        "name": "2x3 Custom",
                        "icon": "grid-2x3",
                        "cols": 2,
                        "rows": 3,
                        "cells": ["c1", "c2", "c3", "c1", "", "c2"],
                    }
                ],
                "default_layout": "custom2x3",
            }
            saved = pages.upsert_page(payload, filepath=str(sp), create_only=True)
            reloaded = pages.get_page("grid2x3", filepath=str(sp))
            self.assertEqual(reloaded["layouts"][0]["cols"], 2)
            self.assertEqual(reloaded["layouts"][0]["rows"], 3)
            self.assertEqual(len(reloaded["layouts"][0]["cells"]), 6)
            self.assertEqual(reloaded["layouts"][0]["cells"][4], "")  # bottom-left intentionally empty!
            self.assertEqual(saved["charts"][2]["axes"][0]["ticks"], "none")

        pg_css = (STATIC / "page.css").read_text(encoding="utf-8")
        self.assertIn(".pg-cell-empty", pg_css)
        self.assertIn(".plots.pg-grid", pg_css)


if __name__ == "__main__":
    unittest.main()
