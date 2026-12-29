#!/usr/bin/env python3
"""AC detector v3 regression (t44u): real sensor data from the 8081 history."""
from __future__ import annotations
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "roomiot"))
import ac_detect as det


def load(name):
    with open(os.path.join(HERE, "fixtures", name)) as f:
        return [tuple(r) for r in json.load(f)]


class AcDetectV3(unittest.TestCase):
    def test_natural_night_not_flagged(self):
        # 2026-12-02 evening -> 12-03 morning: 27.0 -> 23.6 °C over ~7 h with
        # humidity rising 59 -> 65 %. v2 flagged this whole night as AC.
        rows = load("natural_night_20261202.json")
        runs, _, _ = det.detect(rows)
        self.assertEqual(runs, [])

    def test_natural_night_was_flagged_without_gate(self):
        # proves the gate is what removes it (guards against a fixture that
        # is trivially never detected)
        rows = load("natural_night_20261202.json")
        p = det.ACParams(pd_gate=False)
        runs, _, _ = det.detect(rows, p)
        self.assertEqual(len(runs), 1)
        self.assertGreater(runs[0][1] - runs[0][0], 5 * 3600)

    def test_real_ac_still_detected(self):
        # 2026-09-13 evening real AC: 31.9 -> 25.9 °C, RH 64 -> 40 %.
        rows = load("real_ac_20260913.json")
        runs, _, _ = det.detect(rows)
        self.assertGreaterEqual(len(runs), 1)
        s, e = runs[0]
        self.assertGreater(e - s, 4 * 3600)
        # identical to v2 on this event
        runs2, _, _ = det.detect(rows, det.ACParams(pd_gate=False))
        self.assertEqual(runs, runs2)

    def test_default_thresholds(self):
        p = det.ACParams()
        self.assertTrue(p.pd_gate)
        self.assertEqual((p.pd_drop15, p.pd_drop60, p.pd_ah60), (1.2, 2.0, 2.5))


if __name__ == "__main__":
    unittest.main()
