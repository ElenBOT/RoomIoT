"""t113u: metrics alignment, Metric ID label, unit width, strict IDs + migration, compact editors, tight Y min/max."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import pages

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"


def rd(n):
    return (S / n).read_text(encoding="utf-8")


class TestT113u(unittest.TestCase):
    def test_1_alignment_and_metric_id_label_and_unit_width(self):
        css = (rd("page-editor.css") + rd("metrics-table.css"))   # t118u: shared table CSS
        self.assertIn(".pe-table th:nth-child(5)", css)
        self.assertIn("text-align:center", css)
        html = rd("page-editor.html")
        self.assertIn("<th>Metric ID</th>", html)
        self.assertNotIn("<th>Key</th>", html)
        self.assertIn("pe-unit-inp", rd("page-editor.js"))
        self.assertIn("min-width:76px", css)

    def test_2_strict_identifier_rule(self):
        base = {
            "id": "t113-ids", "title": "IDs",
            "metrics": [{"key": "temp", "tier": "raw", "source": "aht20.temp", "label": "T", "unit": "°C"}],
            "charts": [{"id": "Temp_1", "title": "T", "axes": [{"name": "T", "ticks": "left", "metrics": ["temp"]}]}],
            "layouts": [{"id": "main", "name": "Main", "icon": "single", "cols": 1, "rows": 1, "cells": ["Temp_1"]}],
        }
        v = pages.validate_page(json.loads(json.dumps(base)))
        self.assertEqual(v["charts"][0]["id"], "Temp_1")  # uppercase allowed, case kept
        # legacy dotted / hyphenated ids are migrated (see test_3); anything else invalid is rejected
        for bad in ["1temp", "a b", "a/b"]:
            b = json.loads(json.dumps(base))
            b["metrics"][0]["key"] = bad
            b["charts"][0]["axes"][0]["metrics"] = []
            with self.assertRaises(pages.PageError, msg=bad):
                pages.validate_page(b)
            b = json.loads(json.dumps(base))
            b["charts"][0]["id"] = bad
            b["layouts"][0]["cells"] = [""]
            with self.assertRaises(pages.PageError, msg=bad):
                pages.validate_page(b)
            b = json.loads(json.dumps(base))
            b["layouts"][0]["id"] = bad
            with self.assertRaises(pages.PageError, msg=bad):
                pages.validate_page(b)
        b = json.loads(json.dumps(base))
        b["charts"][0]["id"] = "a-b"
        b["layouts"][0]["cells"] = ["a-b"]
        v2 = pages.validate_page(b)
        self.assertEqual(v2["charts"][0]["id"], "a_b")
        self.assertEqual(v2["layouts"][0]["cells"], ["a_b"])
        # page ids keep hyphens
        b = json.loads(json.dumps(base))
        b["id"] = "temp-humidity-2"
        self.assertEqual(pages.validate_page(b)["id"], "temp-humidity-2")

    def test_3_legacy_migration(self):
        legacy = {
            "id": "legacy-x", "title": "L",
            "metrics": [
                {"key": "aht21.temp", "tier": "raw", "source": "aht21.temp"},
                {"key": "aht20.temp", "tier": "raw", "source": "aht20.temp"},
                {"key": "aht21.hum", "tier": "raw", "source": "aht21.hum"},
            ],
            "charts": [{"id": "combo-temp", "title": "C", "axes": [
                {"name": "T", "ticks": "left", "metrics": ["aht21.temp", "aht20.temp"]},
                {"name": "H", "ticks": "right", "metrics": ["aht21.hum"]}]}],
            "layouts": [{"id": "side-by", "name": "S", "icon": "auto", "cols": 1, "rows": 1, "cells": ["combo-temp"]}],
            "default_layout": "side-by",
        }
        v = pages.validate_page(legacy)
        self.assertEqual([m["key"] for m in v["metrics"]], ["aht21_temp", "aht20_temp", "hum"])
        self.assertEqual([m["source"] for m in v["metrics"]], ["aht21.temp", "aht20.temp", "aht21.hum"])
        self.assertEqual(v["charts"][0]["id"], "combo_temp")
        self.assertEqual(v["charts"][0]["axes"][0]["metrics"], ["aht21_temp", "aht20_temp"])
        self.assertEqual(v["layouts"][0]["id"], "side_by")
        self.assertEqual(v["layouts"][0]["cells"], ["combo_temp"])
        self.assertEqual(v["default_layout"], "side_by")

    def test_4_live_pages_migrated(self):
        live = {p["id"]: p for p in pages.load_all()}
        self.assertEqual([m["key"] for m in live["temp-humidity"]["metrics"]][:3], ["temp", "feels_like", "hum"])
        self.assertEqual([m["key"] for m in live["air-quality"]["metrics"]], ["tvoc", "eco2", "aqi", "air_quality"])
        self.assertEqual([m["key"] for m in live["light"]["metrics"]], ["lux"])
        self.assertEqual([m["key"] for m in live["aht21-combo"]["metrics"]],
                         ["aht21_temp", "aht20_temp", "hum", "feels_like", "dtemp", "dhum"])
        self.assertEqual([c["id"] for c in live["aht21-combo"]["charts"]], ["combo_temp", "combo_diff"])
        ident = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
        for p in live.values():
            keys = {m["key"] for m in p["metrics"]}
            ids = {c["id"] for c in p["charts"]}
            for k in keys | ids | {l["id"] for l in p["layouts"]}:
                self.assertRegex(k, ident)
            for c in p["charts"]:
                for ax in c["axes"]:
                    for mk in ax["metrics"]:
                        self.assertIn(mk, keys)
            for l in p["layouts"]:
                for cell in l["cells"]:
                    self.assertTrue(cell == "" or cell in ids)

    def test_5_editor_references_ids_defaults_and_compact_layout(self):
        js = rd("page-editor.js")
        self.assertIn("function defaultMetricId(", js)
        self.assertIn("m.key = defaultMetricId(item, activeRowIdx);", js)
        self.assertIn('lbl.textContent = mk + (m ? "" : " (missing)");', js)
        self.assertIn("o.textContent = m.key;", js)
        # t136u: layout cells show chart titles instead of chart IDs
        self.assertIn("o.textContent = ch.title || ch.id;", js)
        # t136u: the Layouts section no longer shows layout IDs
        self.assertNotIn('inpLayId.dataset.field = "layout-id"', js)
        self.assertIn('data-field="layout-cols"', js)
        # t115u supersedes: axis Y min/max pair moved from the axis row into the Ticks settings modal (HTML)
        self.assertIn("pe-y-pair", rd("page-editor.html"))
        self.assertIn('id="peAxisYMin"', rd("page-editor.html"))
        self.assertIn("/^[A-Za-z_][A-Za-z0-9_]*$/", js)
        css = (rd("page-editor.css") + rd("metrics-table.css"))   # t118u: shared table CSS
        self.assertIn("flex-direction:row", css)
        self.assertIn('opt.textContent = m.key;', rd("page.js"))
        self.assertIn("yb-pair", rd("page.js"))
        self.assertIn("yb-pair", rd("page.css"))


if __name__ == "__main__":
    unittest.main()
