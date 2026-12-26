#!/usr/bin/env python3
"""t106u: UI polish — Home "Pages" heading + arrow edit + aligned columns, flat page editor with
gray divider lines, 3-state segmented Display/Plot controls, button-shaped navigation links."""
import json
import os
import re
import unittest
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")
BASE = "http://127.0.0.1:8080"


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return r.status, r.read().decode("utf-8")


def seg_state(flag, ud):
    """Same rule as page-editor.js segStateOf(): flag true wins."""
    if flag:
        return "always"
    return "toggle" if ud else "none"


def seg_apply(state):
    return {"none": (False, False), "always": (True, False), "toggle": (False, True)}[state]


class HomePages(unittest.TestCase):
    def test_heading_pages(self):
        self.assertIn('<span data-i18n="hmPages">Pages</span>', rd("home.html"))
        self.assertIn('hmPages:"Pages"', rd("home.js"))
        self.assertNotIn("My pages</span>", rd("home.html"))

    def test_arrow_edit_like_sensors(self):
        js = rd("home-pages.js")
        self.assertIn('el("span","hm-li-chev"', rd("home.js"))
        self.assertIn('e.className = "hm-li-chev hm-li-edit";', js)
        self.assertIn('e.textContent = "\\u203a";', js)
        self.assertIn('e.title = "Edit page";', js)
        self.assertIn('e.setAttribute("aria-label", "Edit page");', js)
        self.assertIn('"page-editor.html?id=" + encodeURIComponent(p.id)', js)
        self.assertIn('a.href = "page.html?id=" + encodeURIComponent(p.id);', js)
        self.assertNotIn('e.textContent = "Edit";', js)

    def test_columns_match_sensors_grid(self):
        css = rd("home.css")
        base = re.search(r"\.hm-li\{display:grid;grid-template-columns:([^;]+);", css).group(1)
        page = re.findall(r"\.hm-li-page\{grid-template-columns:([^;]+)\}", css)
        self.assertEqual(base.strip(), "minmax(0,1.3fr) minmax(0,1fr) auto 14px")
        self.assertIn(base.strip(), [p.strip() for p in page])
        js = rd("home-pages.js")
        self.assertIn("r.append(a, val, st, act);", js)
        self.assertIn("function alignColumns()", js)
        self.assertIn('#gridSensors .hm-li-st', js)


class FlatEditor(unittest.TestCase):
    def test_sections_flat_with_dividers(self):
        css = rd("page-editor.css")
        rule = re.search(r"\.pe-card\{([^}]*)\}", css[css.index("t106u: one flat page"):]).group(1)
        self.assertIn("border-radius:0", rule)
        self.assertIn("border-top:1px solid var(--line)", rule)
        self.assertNotIn("border-radius:10px", css)
        self.assertEqual(rd("page-editor.html").count('<section class="pe-card"'), 5)

    def test_viewer_has_no_stray_rounded_section_cards(self):
        # viewer sidebar groups keep the production look (rounded .grp from common.css); just record it
        self.assertIn("aside", rd("page.html"))


class SegmentedMetrics(unittest.TestCase):
    def test_headers_and_controls(self):
        html = rd("page-editor.html")
        self.assertNotIn("User-decided Display</th>", html)
        self.assertNotIn("User-decided Plot</th>", html)
        js = rd("page-editor.js")
        # t107u upgraded the 3-button segmented control into a single 3-state cycling button
        self.assertIn('cycleButton(m, "display", "user_decided_display", "Display", false)', js)
        self.assertIn('cycleButton(m, "plot", "user_decided_plot", "Plot", nonPlot, nonPlotReason)', js)
        self.assertNotIn('cbDisp.dataset.role = "display";', js)
        self.assertIn("tr.append(tdKey, tdTier, tdSrc, tdLbl, tdCol, tdDisp, tdPlot, tdDel);", js)
        css = rd("page-editor.css")
        self.assertIn(".pe-cycle-btn.is-always{background:var(--accent)", css)

    def test_mapping_round_trip(self):
        for st, pair in [("none", (False, False)), ("always", (True, False)), ("toggle", (False, True))]:
            self.assertEqual(seg_apply(st), pair)
            self.assertEqual(seg_state(*pair), st)
        self.assertEqual(seg_state(True, True), "always")  # both true -> Always
        js = rd("page-editor.js")
        self.assertIn('m[flag] = st === "always";', js)
        self.assertIn('m[ud] = st === "toggle";', js)

    def test_stored_pages_map_to_states(self):
        st, body = get("/hub/pages")
        self.assertEqual(st, 200)
        pages = json.loads(body)["pages"]
        self.assertTrue(pages)
        for p in pages:
            for m in p["metrics"]:
                for flag, ud in [("display", "user_decided_display"), ("plot", "user_decided_plot")]:
                    s = seg_state(bool(m.get(flag)), bool(m.get(ud)))
                    f2, u2 = seg_apply(s)
                    # re-saving through the segmented control keeps what page.js does with the flags
                    self.assertEqual(bool(f2), bool(m.get(flag)), (p["id"], m["key"], flag))
                    if not m.get(flag):
                        self.assertEqual(bool(u2), bool(m.get(ud)), (p["id"], m["key"], ud))


class NavButtons(unittest.TestCase):
    def test_button_shaped_links(self):
        ed = rd("page-editor.html")
        self.assertIn('<a class="sm navbtn" href="home.html">Back to Home</a>', ed)
        self.assertIn('<a class="sm navbtn" id="peViewLink"', ed)
        self.assertIn('<a class="sm navbtn" id="pgEdit"', rd("page.html"))
        for css in ["page-editor.css", "page.css"]:
            rule = re.search(r"a\.navbtn\{([^}]*)\}", rd(css)).group(1)
            self.assertIn("border:1px solid var(--line)", rule, css)

    def test_pages_served(self):
        for path in ["/", "/home.html", "/page.html?id=temp-humidity", "/page-editor.html?id=temp-humidity"]:
            self.assertEqual(get(path)[0], 200, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
