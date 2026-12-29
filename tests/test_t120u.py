#!/usr/bin/env python3
"""t120u: the built-in page detector ac_on runs the original ac_detect.py v3."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "roomiot"))

import ac_detect as v3  # noqa: E402
import detectors  # noqa: E402
import pageapi  # noqa: E402
import pages  # noqa: E402


def load(name):
    with open(os.path.join(HERE, "fixtures", name)) as f:
        return [tuple(r) for r in json.load(f)]


def page_data(rows, frm=None, to=None, tkey="temp", hkey="hum"):
    d = {
        "series": {tkey: [[r[0], r[1]] for r in rows], hkey: [[r[0], r[2]] for r in rows]},
        "by_source": {"aht20.temp": tkey, "aht20.hum": hkey},
    }
    if frm is not None:
        d["window_from"] = frm
        d["window_to"] = to
    return d


def slow_natural_cooling():
    """Overnight natural cooling: ~0.45 C/h, humidity rising. The t99u simplified
    detector (drop >= 0.8 C for >= 10 min) flags this; v3 does not."""
    t0 = 1796000000 - (1796000000 % 60)
    rows = []
    for i in range(14 * 60):
        t = 27.5 - 0.45 * (i / 60.0) + (0.03 if i % 2 else -0.03)
        h = 60.0 + 0.4 * (i / 60.0)
        rows.append((t0 + i * 60, round(t, 2), round(h, 2)))
    return rows


class AcOnIsV3(unittest.TestCase):
    def run_ac_on(self, data, params=None):
        with tempfile.TemporaryDirectory() as td:
            return detectors.run_page_detector("temp-humidity", "ac_on", data, params=params, dirpath=td)

    def test_real_ac_fixture_matches_v3(self):
        rows = load("real_ac_20260913.json")
        runs, _, _ = v3.detect(rows)
        self.assertGreaterEqual(len(runs), 1)
        res = self.run_ac_on(page_data(rows))
        self.assertEqual([[i["start"], i["end"]] for i in res["intervals"]], [list(r) for r in runs])
        for iv in res["intervals"]:
            self.assertEqual(iv["color"], "rgba(14, 165, 233, 0.18)")
            self.assertTrue(iv["label"].startswith("AC On ("))

    def test_natural_night_fixture_matches_v3(self):
        rows = load("natural_night_20261202.json")
        runs, _, _ = v3.detect(rows)
        self.assertEqual(runs, [])
        res = self.run_ac_on(page_data(rows))
        self.assertEqual(res["intervals"], [])

    def test_slow_natural_cooling_not_flagged(self):
        rows = slow_natural_cooling()
        runs, _, _ = v3.detect(rows)
        self.assertEqual(runs, [])
        res = self.run_ac_on(page_data(rows))
        self.assertEqual(res["count"], 0)
        # the old simplified algorithm did flag it
        old = detectors.execute_code(OLD_SIMPLIFIED, page_data(rows))
        self.assertGreaterEqual(old["count"], 1)

    def test_slightly_offset_humidity_timestamps(self):
        rows = load("real_ac_20260913.json")
        runs, _, _ = v3.detect(rows)
        d = page_data(rows)
        d["series"]["hum"] = [[ts + 3, h] for ts, h in d["series"]["hum"]]
        res = self.run_ac_on(d)
        self.assertEqual([[i["start"], i["end"]] for i in res["intervals"]], [list(r) for r in runs])

    def test_window_clipping_like_api_ac(self):
        rows = load("real_ac_20260913.json")
        runs, _, _ = v3.detect(rows)
        s, e = runs[0]
        frm, to = s + 1800, e - 1800
        res = self.run_ac_on(page_data(rows, frm, to))
        self.assertEqual([[i["start"], i["end"]] for i in res["intervals"]], [[frm, to]])

    def test_param_override_maps_to_acparams(self):
        rows = load("natural_night_20261202.json")
        runs, _, _ = v3.detect(rows, v3.ACParams(pd_gate=False))
        self.assertEqual(len(runs), 1)
        res = self.run_ac_on(page_data(rows), params={"pd_gate": False})
        self.assertEqual([[i["start"], i["end"]] for i in res["intervals"]], [list(r) for r in runs])

    def test_stale_simplified_disk_copy_is_refreshed(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "ac_on.py")
            with open(path, "w") as f:
                f.write(OLD_SIMPLIFIED)
            det = detectors.get_detector("ac_on", dirpath=td)
            self.assertEqual(det["code"], detectors.BUILTIN_AC_ON_PY)
            with open(path) as f:
                self.assertEqual(f.read(), detectors.BUILTIN_AC_ON_PY)
            rows = slow_natural_cooling()
            res = detectors.run_detector("ac_on", page_data(rows), dirpath=td)
            self.assertEqual(res["count"], 0)

    def test_builtin_source_is_sandbox_valid(self):
        detectors.check_code(detectors.BUILTIN_AC_ON_PY)
        self.assertIn("ac_v3_detect", detectors.BUILTIN_AC_ON_PY)


class DetectorInput(unittest.TestCase):
    def test_ac_on_input_is_full_resolution_with_window(self):
        p = {"id": "temp-humidity", "metrics": [
            {"key": "temp", "source": "aht20.temp"}, {"key": "hum", "source": "aht20.hum"}]}
        calls = []
        orig = pages.query_page_data

        def fake(page, frm=None, to=None, max_pts=1000, db_path=None, downsample=True):
            calls.append((frm, to, downsample))
            return {"series": {}, "range": {"from": frm, "to": to}}

        pages.query_page_data = fake
        try:
            d = pageapi._detector_input(p, 1000, 2000, did="ac_on")
            self.assertEqual(d["window_from"], 1000)
            self.assertEqual(d["window_to"], 2000)
            self.assertEqual(calls[-1][0], 0)
            self.assertFalse(calls[-1][2])
            pageapi._detector_input(p, 1000, 2000, did="other")
            self.assertEqual(calls[-1], (1000, 2000, True))
        finally:
            pages.query_page_data = orig


with open(os.path.join(HERE, "fixtures", "ac_on_simplified_t99u.py.txt")) as _f:
    OLD_SIMPLIFIED = _f.read()


if __name__ == "__main__":
    unittest.main()
