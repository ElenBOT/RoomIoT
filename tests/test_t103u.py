#!/usr/bin/env python3
"""t103u/t104u: original pre-t99u pan buffer, Highlight rules module and text-size controls."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")
BASE = "http://127.0.0.1:8080"


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class BufferedPan(unittest.TestCase):
    def test_buffer_engine_ported(self):
        js = rd("page.js")
        for s in ["function mergeDetail(", "function stitchSeries(", "function ensureOverview(",
                  "function fetchWindowFor(", "function maybePrefetch(", "function detailCovers(",
                  "Math.min(14 * 86400, Math.max(2 * d, 2 * 3600))", "seriesOf(m.key)"]:
            self.assertIn(s, js, s)
        self.assertNotIn("state.data = j;\n      if (keepLatest)", js)

    def test_backend_returns_buffered_window(self):
        now = int(time.time())
        f, t = now - 6 * 3600 - 4 * 3600, now + 4 * 3600
        with urllib.request.urlopen("%s/hub/pages/temp-humidity/data?from=%d&to=%d&max_pts=5000" % (BASE, f, t), timeout=20) as r:
            j = json.load(r)
        self.assertTrue(j["ok"])
        self.assertEqual(j["range"]["from"], f)
        pts = j["series"]["temp"]
        self.assertTrue(pts)
        # points exist well before the visible 6 h window (left buffer)
        self.assertLess(pts[0][0], now - 6 * 3600 - 3600)


class OriginalHighlight(unittest.TestCase):
    def test_highlight_replaced_by_t108u_bool_rules(self):
        # t108u replaced the old expression-based filters.js modal on page.html with Bool-Metric Highlight Rules
        html = rd("page.html")
        js = rd("page.js")
        self.assertIn('id="flOpen"', html)
        self.assertIn('id="hlModal"', html)
        self.assertIn("flBandsByChart[chart.id]", js)


class OriginalFontControls(unittest.TestCase):
    def test_fonts_module_loaded(self):
        html = rd("page.html")
        self.assertIn('src="fonts.js"', html)
        self.assertIn('href="fonts.css"', html)
        self.assertNotIn("document.body.style.zoom", rd("page.js"))
        css = rd("page.css")
        self.assertIn("--fs-big,34px", css)
        self.assertIn("--fs-label,11px", css)


if __name__ == "__main__":
    unittest.main()
