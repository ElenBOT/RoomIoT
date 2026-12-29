"""t133u: download modal copies the page sidebar's time selection exactly (same markup/classes, rounded
corners, shared CSS) and shows each axis's metrics as the Page Editor's colored pills (.pe-mchip).
test_t114u fallback-nav check is order-independent (top-bar order is user-editable)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import re
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def get(path, method="GET"):
    req = urllib.request.Request(BASE + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def rules(css, selector):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if selector in [x.strip() for x in m.group(1).split(",")]:
            out.append(m.group(2))
    return out


class TestT133u(unittest.TestCase):
    def test_sidebar_markup_classes_reused(self):
        js = rd("download-modal.js")
        self.assertIn('el("div", "rangebox")', js)
        self.assertIn('el("div", "r quick")', js)
        self.assertNotIn("dlm-quick", js)
        self.assertNotIn("dlm-rangebox", js)
        page = rd("page.html")
        self.assertIn('<div class="rangebox" id="rangeBox">', page)
        self.assertIn('<div class="r quick" id="quick">', page)

    def test_sidebar_css_shared_not_duplicated(self):
        common = rd("common.css")
        for sel in (".rangebox .r label", ".rangebox input.dt-date", ".rangebox input.dt-t", ".rangebox .dash",
                    ".quick", ".quick button", ".quick button.on"):
            self.assertTrue(rules(common, sel), sel)
        self.assertTrue(rules(rd("fonts.css"), ".rangebox .r label"))
        dlm = rd("download-modal.css")
        for bad in ("grid-template-columns", "border:1.5px", "dlm-quick", "dlm-rangebox"):
            self.assertNotIn(bad, dlm, bad)
        self.assertIn("border-radius:8px", "".join(rules(common, ".rangebox")))

    def test_metric_pill_css_shared(self):
        common = rd("common.css")
        self.assertIn("border-radius:12px", "".join(rules(common, ".pe-mchip")))
        self.assertTrue(rules(common, ".pe-mchip-dot"))
        self.assertTrue(rules(common, ".pe-mchip-id"))
        for page in ("home.html", "page.html", "page-editor.html"):
            self.assertIn('href="common.css"', rd(page), page)
        js = rd("download-modal.js")
        for need in ('"pe-mchip"', '"pe-mchip-dot"', '"pe-mchip-id"', "m.color"):
            self.assertIn(need, js, need)
        ed = rd("page-editor.js")
        self.assertIn('dot.style.background = (m && m.color) || "#0e7490";', ed)

    def test_pages_expose_metric_colors(self):
        st, body = get("/hub/pages/temp-humidity")
        self.assertEqual(st, 200)
        p = json.loads(body)
        p = p.get("page", p)
        self.assertTrue(all(m.get("color") for m in p["metrics"]), [m.get("color") for m in p["metrics"]])

    def test_t114u_is_order_independent(self):
        t = (ROOT / "tests" / "test_t114u.py").read_text(encoding="utf-8")
        self.assertIn("test_4_static_fallback_markup_has_same_items", t)
        self.assertNotIn("self.assertEqual([l[\"href\"] for l in links], want, f)", t)

    def test_sidebar_export_csv_kept(self):
        self.assertIn('id="exportCsvBtn"', get("/page.html?id=light")[1])

    def test_delete_still_blocked(self):
        self.assertEqual(get("/api/delete", "POST")[0], 405)
        self.assertEqual(get("/api/delete", "GET")[0], 403)


if __name__ == "__main__":
    unittest.main()
