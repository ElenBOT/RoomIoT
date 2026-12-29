"""t111u: editor scroll, axis contrast, metrics terminology, single-axis title dedup, single add-metric control."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"


def rd(name):
    return (S / name).read_text(encoding="utf-8")


class TestT111u(unittest.TestCase):
    def test_1_editor_scrolls(self):
        css = rd("page-editor.css")
        rule = css[css.index('body[data-page="page-editor"] .pe-main{'):]
        rule = rule[: rule.index("}")]
        self.assertIn("overflow-y:auto", rule)
        self.assertIn("min-height:0", rule)
        self.assertIn("flex:1 1 auto", rule)
        self.assertIn('data-page="page-editor"', rd("page-editor.html"))
        # shared lock stays in place for the dashboard pages
        self.assertIn("overflow:hidden", rd("common.css"))

    def test_2_axis_box_not_white(self):
        css = rd("page-editor.css")
        rule = css[css.index(".pe-axis-box{"):]
        rule = rule[: rule.index("}")]
        self.assertIn("background:transparent", rule)
        self.assertNotIn("background:var(--panel)", rule)
        # t115u supersedes: axis nesting is shown by indentation, no accent stripe
        self.assertNotIn("border-left:3px solid var(--accent)", rule)

    def test_3_home_uses_metrics(self):
        js = rd("home-pages.js")
        self.assertIn('mc + " metric" + (mc === 1 ? "" : "s")', js)
        self.assertNotIn('mc + " value"', js)
        self.assertIn("<h2>2. Metrics</h2>", rd("page-editor.html"))

    def test_4_single_axis_title_dedup(self):
        js = rd("page.js")
        self.assertIn("function mergedSingleAxisUnit(ch)", js)
        self.assertIn("if (axes.length !== 1) return null;", js)
        self.assertIn("t !== n", js)
        self.assertIn("const hideAxisName = mergedSingleAxisUnit(chart) !== null;", js)
        self.assertIn('baseTitle + " (" + mergedUnit + ")"', js)

    def test_5_single_add_metric_control(self):
        js = rd("page-editor.js")
        self.assertNotIn("btnAddM", js)
        self.assertNotIn('"+ Metric"', js)
        # t115u supersedes: "+ Add metric…" select became a "+" button opening a popover menu
        self.assertNotIn('"+ Add metric', js)
        self.assertIn('axisAddMetricBtn.textContent = "+";', js)
        self.assertIn("openMetricMenu(axisAddMetricBtn, ax, avail);", js)


if __name__ == "__main__":
    unittest.main()
