#!/usr/bin/env python3
"""t102u: header updated-ago + clock, chart pan/zoom, stats in chart captions, per-sensor sampling rate."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class T102(unittest.TestCase):
    def test_no_per_tile_age_or_stats(self):
        js = rd("page.js")
        tiles = js[js.index("function renderTiles()"):js.index("function viewWindow()")]
        self.assertNotIn('"ago"', tiles)
        self.assertNotIn("statsVisible", tiles)
        self.assertNotIn("statText", tiles)

    def test_header_has_updated_chip_and_live_clock(self):
        self.assertIn('id="clock"', rd("page.html"))
        js = rd("page.js")
        self.assertIn('chip.id = "updatedChip"', js)
        self.assertIn('"updated " + fmtRel(', js)
        self.assertIn("setInterval(tickHeader, 1000)", js)
        self.assertIn("clock.textContent = fmtClock(new Date())", js)

    def test_stats_in_chart_caption_not_sidebar(self):
        html = rd("page.html")
        self.assertNotIn("statLines", html)
        self.assertIn('id="statChecks"', html)
        js = rd("page.js")
        self.assertNotIn("statLines", js)
        self.assertIn('sp1.className = "accap-stats"', js)
        self.assertIn("chartStatsText(assigned)", js)

    def test_pan_zoom_handlers(self):
        js = rd("page.js")
        for s in ['"pointerdown"', '"pointermove"', '"pointerup"', '"wheel"', '"dblclick"',
                  "function setViewWindow", "function selectRange", "function resetView",
                  "e.shiftKey", "pinch"]:
            self.assertIn(s, js, s)

    def test_sampling_rate_controls(self):
        js = rd("page.js")
        self.assertIn('"/prefs"', js)
        self.assertIn('method: "PUT"', js)
        self.assertIn("sampling: { interval_s: n }", js)
        # t141u-b/c: the sidebar interval control has no Apply button any more: stopwatch icon,
        # Enter applies (PUT /hub/drivers/<id>/prefs), compact KB/d estimate
        self.assertNotIn("ds-rate-apply", js)
        self.assertNotIn('btn.textContent = "Apply"', js)
        self.assertIn("ds-sw-ic", js)
        self.assertIn('inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); apply(); } });', js)
        self.assertIn("ds-rate-est", js)

    def test_sidebar_sections_in_order(self):
        heads = re.findall(r'<section class="grp[^"]*" data-section="([^"]+)"', rd("page.html"))
        self.assertEqual(heads, ["view-settings", "plot-settings", "additional-info", "display", "data-sensor"])

    def test_t101u_visual_rules_kept(self):
        css = rd("page.css")
        for rule in ["--muted:#6b7280", ".nowbar{display:flex", ".now .lbl{font-size:var(--fs-label,11px)",
                     ".now .big{font-size:var(--fs-big,34px)", ".grp>h3{font-size:calc(var(--fs-side,12px)*0.833)", ".r label{font-size:var(--fs-side,12px)"]:
            self.assertIn(rule, css, rule)
        self.assertIn("fonts.css", rd("page.html"))


if __name__ == "__main__":
    unittest.main()
