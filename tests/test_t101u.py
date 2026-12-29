#!/usr/bin/env python3
"""t101u: unified page matches the production op0-dht:8080 look."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class ProductionLook(unittest.TestCase):
    def test_kpi_tiles_have_no_min_max_avg(self):
        js = rd("page.js")
        tiles = js[js.index("function renderTiles()"):js.index("function viewWindow()")]
        self.assertNotIn('"sub"', tiles)
        self.assertNotIn("statsVisible", tiles)
        self.assertNotRegex(tiles, r'"(min|max|avg|now) "')
        self.assertIn('"div"', tiles)
        self.assertNotIn(".sub{", rd("page.css"))

    def test_stats_live_in_additional_info(self):
        html = rd("page.html")
        ai = html[html.index('data-section="additional-info"'):html.index('data-section="display"')]
        self.assertNotIn('id="statLines"', ai)  # t102u: stats moved to chart captions
        self.assertIn('id="statChecks"', ai)
        js = rd("page.js")
        charts = js[js.index("function renderCharts()"):js.index("async function runDetector")]
        self.assertIn("pgCharts", charts)

    def test_sidebar_sections_in_order(self):
        html = rd("page.html")
        heads = re.findall(r'<section class="grp[^"]*" data-section="([^"]+)"', html)
        self.assertEqual(heads, ["view-settings", "plot-settings", "additional-info", "display", "data-sensor"])

    def test_css_matches_production_tokens_and_sizes(self):
        css = rd("page.css")
        for rule in ["--muted:#6b7280", ".nowbar{display:flex", ".nowbar .div{display:block",
                     ".now .lbl{font-size:var(--fs-label,11px)", "letter-spacing:.05em", ".now .big{font-size:var(--fs-big,34px)",
                     ".now .big .ago{", ".card .ct{font-size:var(--fs-card,11px)", ".grp>h3{font-size:calc(var(--fs-side,12px)*0.833)",
                     ".r label{font-size:var(--fs-side,12px)", "grid-template-columns:1fr 340px"]:
            self.assertIn(rule, css, rule)

    def test_default_font_and_no_role_font_overrides(self):
        html = rd("page.html")
        self.assertIn("fonts.css", html)  # t104u: original pre-t99u text-size controls restored
        self.assertIn("fonts.js", html)  # t104u
        js = rd("page.js")
        self.assertNotIn("document.body.style.zoom", js)  # t104u: fonts.js scales per role, no zoom
        
        self.assertIn('id="fontPresets"', html)  # t112u: preset buttons replace the select; M stays the default

    def test_first_load_defaults_match_production(self):
        js = rd("page.js")
        self.assertIn("rangeSec: 21600", js)
        self.assertIn('layout: "ud"', js)
        self.assertIn("autoY: false", js)
        html = rd("page.html")
        self.assertIn('<body data-page="custom" data-layout="ud">', html)
        self.assertIn('class="sm on" data-sec="21600"', html)
        self.assertIn('<input type="checkbox" id="autoY">', html)
        self.assertIn('data-sec="2592000">1mon<', html)

    def test_chart_rendering_matches_production(self):
        js = rd("page.js")
        for s in ['"600 " + axisPx() + "px system-ui,sans-serif"', "g.lineWidth = 1.7", "const mL = hasLeft", "mB = dateLine ? 28 : 18",
                  "[1, 5, 15, 30, 60, 300, 900, 1800, 3600", "return [0.12, 1]", 'g.fillText("no data"']:
            self.assertIn(s, js, s)
        self.assertNotIn("pgTooltip", rd("page.html"))


if __name__ == "__main__":
    unittest.main()
