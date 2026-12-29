"""t118u: Sensors Readings shares the Page Editor Metrics table HTML/CSS, single-value
def derive(raw), and Home 'Manage dashboards' is no longer overwritten by home.js."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import re
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"
import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
sys.path.insert(0, str(ROOT))


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def req(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class SharedTable(unittest.TestCase):
    def test_shared_stylesheet_loaded_by_both(self):
        for page in ("page-editor.html", "sensors.html"):
            self.assertIn('href="metrics-table.css"', rd(page), page)
        shared = rd("metrics-table.css")
        for sel in (".pe-table-wrap { overflow-x: auto; }", ".pe-table {", '.pe-table input[type="text"]',
                    ".pe-table input.pe-unit-inp", ".pe-lu{", ".pe-src-btn{", ".pe-x-btn{"):
            self.assertIn(sel, shared, sel)
        # no parallel copies left in the page stylesheets
        self.assertNotIn(".pe-src-btn{display", rd("page-editor.css"))
        self.assertNotIn(".sd-vbtn", rd("sensors.css"))
        self.assertNotIn(".sd-rid-inp", rd("sensors.css"))

    def test_same_dom_structure(self):
        js = rd("sensors.js")
        self.assertIn('el("div","pe-table-wrap sd-live-wrap")', js)
        self.assertIn('el("table","pe-table sd-live sd-readings")', js)
        self.assertIn('el("div","pe-lu")', js)
        self.assertIn('el("input","pe-unit-inp")', js)
        self.assertIn('"pe-src-btn pe-derived-btn"', js)
        self.assertIn('"sm pe-x-btn pe-del-btn"', js)
        self.assertIn('lblWrap.className = "pe-lu";', rd("page-editor.js"))
        self.assertIn('class="pe-table-wrap"', rd("page-editor.html"))


class SingleValueDerive(unittest.TestCase):
    def test_items_are_single_value(self):
        for sid, key in (("aht20", "feels_like"), ("ens160", "air_quality")):
            d = json.loads(req("/hub/drivers/" + sid)[1])["driver"]
            it = [x for x in d["derived_items"] if x["key"] == key][0]
            self.assertNotIn("return {", it["code"], sid)
            self.assertNotIn("apparent_temp(", it["code"])
            vals = {k: v["value"] for k, v in d["computed"].items()}
            self.assertIsNotNone(vals.get(key), (sid, vals))
        a = [x for x in json.loads(req("/hub/drivers/aht20")[1])["driver"]["derived_items"] if x["key"] == "feels_like"][0]
        self.assertIn("e = (rh / 100.0) * 6.105 * math.exp(17.27 * t / (237.7 + t))", a["code"])
        self.assertIn("return round(t + 0.33 * e - 4.0, 2)", a["code"])

    def test_validate_scalar_ok_dict_rejected(self):
        st, b = req("/hub/drivers/aht20/validate-derive", "POST",
                    {"code": 'def derive(raw):\n    return round(raw["temp"] + 1, 2)\n', "key": "x"})
        self.assertEqual(st, 200, b)
        st, b = req("/hub/drivers/aht20/validate-derive", "POST",
                    {"code": 'def derive(raw):\n    return {"x": raw["temp"]}\n', "key": "x"})
        self.assertEqual(st, 400, b)
        self.assertIn("single value", json.loads(b)["error"])

    def test_template(self):
        js = rd("sensors.js")
        self.assertIn("function newCodeFor(d)", js)
        self.assertIn("code:newCodeFor(d)", js)

    def test_legacy_dict_default_still_runs(self):
        import drivers
        self.assertTrue(hasattr(drivers, "run_default"))


class ManagePages(unittest.TestCase):
    def test_home_says_manage_pages(self):
        self.assertIn(">Manage dashboards</button>", rd("home.html"))
        hjs = rd("home.js")
        self.assertNotIn('"+ "+tr("hmAddPage")', hjs)
        self.assertNotIn('hmAddPage:"Add page"', hjs)
        self.assertIn('hmAddPage:"Manage dashboards"', hjs)
        self.assertIn('location.href="page-editor.html"', hjs)
        for f in S.glob("*.html"):
            self.assertNotIn(">Add page<", f.read_text(encoding="utf-8"), f.name)

    def test_guards(self):
        for p in ("/home.html", "/sensors.html?id=aht20", "/page-editor.html?id=temp-humidity", "/metrics-table.css"):
            self.assertEqual(req(p)[0], 200, p)
        self.assertEqual(req("/api/delete", "POST")[0], 405)
        self.assertEqual(req("/api/delete")[0], 403)


if __name__ == "__main__":
    unittest.main()
