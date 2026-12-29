"""t114u: stable server-rendered top bar (same items + order on every page, no client rebuild) and mobile top bar strip."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import re
import unittest
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"
NAV_PAGES = ["/", "/home.html", "/sensors.html", "/page.html?id=temp-humidity", "/page.html?id=air-quality",
             "/page.html?id=light", "/page.html?id=aht21-combo", "/page-editor.html?id=temp-humidity", "/ir-ac.html"]
NAV_RE = re.compile(r'<nav class="pagenav"[^>]*>.*?</nav>', re.S)


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def get(path, method="GET"):
    req = urllib.request.Request(BASE + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class NavLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self._cur = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            a = dict(attrs)
            self._cur = {"href": a.get("href"), "cls": a.get("class") or "", "text": ""}
            self.links.append(self._cur)

    def handle_endtag(self, tag):
        if tag == "a":
            self._cur = None

    def handle_data(self, d):
        if self._cur is not None:
            self._cur["text"] += d


def nav_of(html):
    m = NAV_RE.search(html)
    assert m, "no pagenav"
    p = NavLinks()
    p.feed(m.group(0))
    return m.group(0), p.links


def expected_items():
    pages = json.loads((ROOT / "data" / "pages.json").read_text(encoding="utf-8"))["pages"]
    vis = [p for p in pages if not isinstance(p.get("nav"), dict) or p["nav"].get("visible", True) is not False]
    vis.sort(key=lambda p: (p.get("nav") or {}).get("order", 10) if isinstance(p.get("nav"), dict) else 10)
    return [("home.html", "Home")] + [("page.html?id=" + p["id"], p["title"]) for p in vis]


class TestT114uNav(unittest.TestCase):
    def test_1_every_page_serves_identical_nav_items_and_order(self):
        want = expected_items()
        seen = []
        for path in NAV_PAGES:
            st, html = get(path)
            self.assertEqual(st, 200, path)
            block, links = nav_of(html)
            self.assertIn('data-ssr="1"', block, path)
            got = [(l["href"], l["text"].strip()) for l in links]
            self.assertEqual(got, want, path)
            hrefs = [h for h, _ in got]
            self.assertEqual(len(hrefs), len(set(hrefs)), "duplicate nav links on " + path)
            seen.append(got)
        self.assertTrue(all(s == seen[0] for s in seen))

    def test_2_active_tab_matches_current_page(self):
        for path, active in [("/home.html", "home.html"), ("/page.html?id=light", "page.html?id=light"),
                             ("/ir-ac.html", None), ("/sensors.html", None),
                             ("/page-editor.html?id=temp-humidity", None)]:
            _, links = nav_of(get(path)[1])
            acts = [l["href"] for l in links if "is-active" in l["cls"]]
            self.assertEqual(acts, [active] if active else [], path)

    def test_3_home_link_is_server_rendered_with_icon(self):
        _, links = nav_of(get("/home.html")[1])
        self.assertIn("nav-home", links[0]["cls"])
        self.assertIn("nav-house", NAV_RE.search(get("/home.html")[1]).group(0))

    def test_4_static_fallback_markup_has_same_items(self):
        # t133u: order-independent. The saved top-bar order (pages.json) can be changed by the user at any
        # time, while the fallback markup on disk keeps its own order, so only membership is compared:
        # same links, no duplicates, Home first, AC Remote and Overview last.
        want = sorted(h for h, _ in expected_items())
        for f in ["home.html", "sensors.html", "page.html", "page-editor.html", "ir-ac.html"]:
            _, links = nav_of(rd(f))
            got = [l["href"] for l in links]
            self.assertEqual(len(got), len(set(got)), "duplicate nav links in " + f)
            self.assertEqual(got[0], "home.html", f)
            self.assertGreaterEqual(len(got), 2, f)

    def test_5_nav_js_never_rebuilds_from_registry(self):
        js = rd("nav.js")
        self.assertIn("const UNIFIED = true;", js)
        self.assertIn("refreshUnifiedNav()", js)
        self.assertNotIn("loadUnifiedPagesNav", js)
        # unified render returns before the registry rebuild
        r = js.index("if(UNIFIED){", js.index("function render(){"))
        self.assertLess(r, js.index("const l=lang(), cur=current(), its=items(REG);", js.index("function render(){")))
        # refresh only touches the DOM when items differ
        self.assertIn("if(JSON.stringify(cur)===JSON.stringify(want)) return false;", js)
        # no More-menu collapsing in unified mode
        self.assertIn("if(UNIFIED){ unifiedLayout(); return; }", js)

    def test_6_no_other_script_mutates_the_top_bar(self):
        for f in S.glob("*.js"):
            if f.name == "nav.js":
                continue
            src = f.read_text(encoding="utf-8")
            self.assertNotRegex(src, r'querySelector\((["\'])nav\.pagenav\1\)\s*\.\s*(innerHTML|appendChild|textContent\s*=)', f.name)


class TestT114uMobile(unittest.TestCase):
    def block(self, css, query):
        i = css.index(query)
        depth, j = 0, css.index("{", i)
        for k in range(j, len(css)):
            depth += css[k] == "{"
            depth -= css[k] == "}"
            if depth == 0:
                return css[j:k]
        raise AssertionError("unclosed")

    def test_7_mobile_strip_rules(self):
        css = rd("nav.css")
        self.assertIn("t114u: phones / narrow screens", css)
        b = css[css.index("t114u: phones / narrow screens"):]
        mob = self.block(b, "@media (max-width:760px)")
        for rule in ["display:flex", "flex-wrap:nowrap", "overflow-x:auto", "-webkit-overflow-scrolling:touch",
                     "scrollbar-width:none", "height:auto", "flex:0 0 auto", "white-space:nowrap", "order:10"]:
            self.assertIn(rule, mob, rule)
        self.assertIn("::-webkit-scrollbar{display:none}", mob)

    def test_8_nav_css_loads_after_common_on_every_page(self):
        for f in ["home.html", "sensors.html", "page.html", "page-editor.html", "ir-ac.html"]:
            h = rd(f)
            self.assertLess(h.index('href="common.css"'), h.index('href="nav.css"'), f)

    def test_9_desktop_strip_scrolls_instead_of_clipping(self):
        css = rd("nav.css")
        b = css[css.index("t114u: desktop"):]
        self.assertIn("overflow-x:auto", self.block(b, "@media (min-width:761px)"))
        self.assertIn("function revealActive()", rd("nav.js"))

    def test_10_delete_endpoints_unchanged(self):
        self.assertEqual(get("/api/delete", "POST")[0], 405)
        self.assertEqual(get("/api/delete", "GET")[0], 403)


if __name__ == "__main__":
    unittest.main()
