#!/usr/bin/env python3
"""t100u: page-scoped detectors + classic-style markup checks."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import tempfile
import unittest

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import detectors

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")

CODE = ('META = {"name": "Count"}\n'
        'def detect(data, params=None):\n'
        '    keys = sorted(data.get("series", {}).keys())\n'
        '    return {"intervals": [], "summary": ",".join(keys)}\n')


class PageScopedDetectors(unittest.TestCase):
    def test_upload_is_scoped_to_one_page(self):
        with tempfile.TemporaryDirectory() as td:
            a = detectors.save_page_detector("temp-humidity", CODE, filename="counter.py", dirpath=td)
            self.assertEqual(a["id"], "counter")
            self.assertEqual(a["page_id"], "temp-humidity")
            self.assertTrue(os.path.isfile(os.path.join(td, "temp-humidity", "counter.py")))
            ids_th = [d["id"] for d in detectors.list_page_detectors("temp-humidity", dirpath=td)]
            ids_light = [d["id"] for d in detectors.list_page_detectors("light", dirpath=td)]
            self.assertIn("counter", ids_th)
            self.assertNotIn("counter", ids_light)
            self.assertIn("ac_on", ids_th)
            self.assertIn("ac_on", ids_light)
            self.assertIsNone(detectors.get_page_detector("light", "counter", dirpath=td))
            self.assertTrue(detectors.get_page_detector("temp-humidity", "ac_on", dirpath=td)["builtin"])

    def test_builtin_protected_and_delete(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(detectors.DetectorError):
                detectors.save_page_detector("light", CODE, did="ac_on", dirpath=td)
            with self.assertRaises(detectors.DetectorError):
                detectors.delete_page_detector("light", "ac_on", dirpath=td)
            detectors.save_page_detector("light", CODE, did="x1", dirpath=td)
            self.assertTrue(detectors.delete_page_detector("light", "x1", dirpath=td))
            with self.assertRaises(detectors.DetectorError):
                detectors.run_page_detector("light", "x1", {"series": {}}, dirpath=td)

    def test_runs_on_page_metric_keys(self):
        with tempfile.TemporaryDirectory() as td:
            detectors.save_page_detector("air-quality", CODE, did="keys", dirpath=td)
            r = detectors.run_page_detector("air-quality", "keys",
                                            {"series": {"ens160.tvoc": [], "ens160.eco2": []}}, dirpath=td)
            self.assertEqual(r["summary"], "ens160.eco2,ens160.tvoc")

    def test_sandbox_still_rejects_unsafe(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(detectors.DetectorError):
                detectors.save_page_detector("light", "import os\ndef detect(data, params=None): return {}", did="bad", dirpath=td)

    def test_builtin_ac_on_uses_by_source(self):
        with tempfile.TemporaryDirectory() as td:
            # t120u: ac_on = ac_detect.py v3; real AC fixture mapped through by_source
            import json
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "real_ac_20260913.json")) as f:
                rows = json.load(f)
            r = detectors.run_page_detector("temp-humidity", "ac_on",
                                            {"series": {"room_t": [[x[0], x[1]] for x in rows],
                                                        "room_h": [[x[0], x[2]] for x in rows]},
                                             "by_source": {"aht20.temp": "room_t", "aht20.hum": "room_h"}}, dirpath=td)
            self.assertGreaterEqual(r["count"], 1)


class Markup(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(STATIC, name), encoding="utf-8") as f:
            return f.read()

    def test_home_has_no_detector_section_and_loads_unified_pages(self):
        h = self.read("home.html")
        self.assertNotIn("secDetectors", h)
        self.assertNotIn("detUploadBtn", h)
        self.assertIn("home-pages.js", h)
        self.assertIn("/hub/pages", self.read("home-pages.js"))

    def test_page_uses_classic_structure(self):
        h = self.read("page.html")
        for cls in ['<div class="main">', '<div class="nowbar', '<div class="plots"', '<aside class="panel">', 'class="grp gp-viewset"']:
            self.assertIn(cls, h)
        self.assertNotIn("pg-head", h)
        self.assertNotIn("pgTitle", h)
        self.assertIn('href="temp.css"', h)
        order = [h.index('data-section="%s"' % s) for s in
                 ("view-settings", "plot-settings", "additional-info", "display", "data-sensor")]
        self.assertEqual(order, sorted(order))

    def test_editor_has_page_detector_upload(self):
        h = self.read("page-editor.html")
        self.assertIn('id="peDetFile"', h)
        self.assertIn('id="peMountedKeys"', h)
        self.assertNotIn("home.html#secDetectors", h)
        self.assertNotIn('id="peIcon"', h)


if __name__ == "__main__":
    unittest.main()
