#!/usr/bin/env python3
"""t105u: auto-scale Y as in pre-t99u applyY()/rangeOfCols(): visible window only, plotted series only,
pad = max(span * frac, minPad) (temperature 14% / 0.4, humidity 12% / 1)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import re
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "http://127.0.0.1:8080"


def rd(name):
    with open(os.path.join(HERE, "static", name), encoding="utf-8") as f:
        return f.read()


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.load(r)


def pre_range(vals, frac, min_pad):
    """pre-t99u rangeOfCols()."""
    if not vals:
        return None
    lo, hi = min(vals), max(vals)
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    pad = max((hi - lo) * frac, min_pad)
    return [lo - pad, hi + pad]


class AutoScaleY(unittest.TestCase):
    def test_source_uses_visible_window_only(self):
        js = rd("page.js")
        self.assertIn("const inView = (p) => p[0] >= xs && p[0] <= xe;", js)
        self.assertIn("s.pts.forEach((p) => { if (inView(p)) {", js)
        self.assertNotIn("s.pts.forEach((p) => { if (p[1] < lo) lo = p[1]; if (p[1] > hi) hi = p[1]; } }));\n      if (!Number.isFinite(lo)) { lo = 0;", js)
        self.assertIn("Math.max((hi - lo) * pf[0], pf[1])", js)
        self.assertIn("return [0.12, 1];", js)   # humidity, pre-t99u 0.12 / 1
        self.assertIn("return [0.14, 0.4];", js)  # temperature, pre-t99u 0.14 / 0.4
        # only plotted series reach the chart (assigned filters by effectivePlot)
        self.assertIn("effectivePlot(m)", js)
        # manual bounds only when auto-scale is off
        self.assertIn("const fixed = !state.autoY &&", js)

    def test_visible_range_is_tighter_than_buffer(self):
        now = int(time.time())
        span = 6 * 3600
        pad = min(14 * 86400, max(2 * span, 2 * 3600))
        buf = get("/hub/pages/temp-humidity/data?from=%d&to=%d&max_pts=5000" % (now - span - pad, now + pad))
        f, t = now - span, now
        for key, frac, mp in [("temp", 0.14, 0.4), ("hum", 0.12, 1)]:
            pts = [p for p in buf["series"][key] if p[1] is not None]
            vis = [p[1] for p in pts if f <= p[0] <= t]
            allv = [p[1] for p in pts]
            yv, ya = pre_range(vis, frac, mp), pre_range(allv, frac, mp)
            self.assertLessEqual(yv[1] - yv[0], ya[1] - ya[0] + 1e-9, key)
            self.assertAlmostEqual(yv[0], min(vis) - max((max(vis) - min(vis)) * frac, mp), places=6)
            print("  %s visible %s -> pre-t99u Y %s | buffered-all %s -> %s"
                  % (key, [round(min(vis), 2), round(max(vis), 2)], [round(x, 2) for x in yv],
                     [round(min(allv), 2), round(max(allv), 2)], [round(x, 2) for x in ya]))

    def test_page_served(self):
        with urllib.request.urlopen(BASE + "/page.html?id=temp-humidity", timeout=30) as r:
            self.assertEqual(r.status, 200)
        self.assertIn("t105u: auto-scale Y", rd("page.js"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
