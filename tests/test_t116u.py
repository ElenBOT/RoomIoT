"""t116u: unify Sensors and Pages UI/UX.
1. Sensors Readings table columns Reading ID | Tier | Value | Label & Unit | Updated, tier badges shared with Page Editor Metrics.
2. '+ Derived' rows (editing tier) + Python modal with raw-only rule and live POST /hub/drivers/<id>/validate-derive.
3. Home 'Manage pages' + 2-pane page-editor (pages list left / editor right, stacked on mobile)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import shutil
import re
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"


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


def js(path):
    return json.loads(req(path)[1])


class SensorsReadingsTable(unittest.TestCase):
    def test_column_order_and_shared_tier_badges(self):
        sjs = rd("sensors.js")
        self.assertIn('["Reading ID","Tier","Value","Label & Unit","Updated",""]', sjs)
        self.assertIn("sdLiveSec", sjs)
        self.assertIn('el("span","pe-tier-pill pe-tier-"+r.kind, r.kind)', sjs)
        common = rd("common.css")
        for cls in (".pe-tier-pill", ".pe-tier-raw", ".pe-tier-derived", ".pe-tier-editing"):
            self.assertIn(cls, common)
        self.assertIn('href="common.css"', rd("sensors.html"))
        self.assertIn('href="common.css"', rd("page-editor.html"))
        self.assertNotIn(".pe-tier-raw {", rd("page-editor.css"))   # defined once, in common.css

    def test_live_derived_items_exposed(self):
        d = js("/hub/drivers/aht20")["driver"]
        keys = [x["key"] for x in d["derived_items"]]
        self.assertIn("feels_like", keys)
        self.assertIn("def derive(raw)", d["derived_items"][0]["code"])
        e = js("/hub/drivers/ens160")["driver"]
        self.assertEqual([x["key"] for x in e["derived_items"]], ["air_quality"])


class DerivedModalAndValidate(unittest.TestCase):
    def test_add_derived_button_and_modal(self):
        sjs, html = rd("sensors.js"), rd("sensors.html")
        self.assertIn('add.id="sdAddDerived"', sjs)
        self.assertIn('"+ Derived"', sjs)
        self.assertIn('kind:"editing"', sjs)
        for i in ("sdDerModal", "sdDerId", "sdDerLabel", "sdDerUnit", "sdDerRawSel", "sdDerInsertBtn",
                  "sdDerCode", "sdDerLineHi", "sdDerOutMsg", "sdDerValidateBtn", "sdConfirmModal"):
            self.assertIn('id="%s"' % i, html)
        self.assertIn("""'raw["'+k+'"]'""", sjs)
        self.assertIn('"/validate-derive"', sjs)
        self.assertIn("derived_items", sjs)   # t146u: derived readings are saved with the page (Save changes)
        self.assertIn("confirmDelete(", sjs)
        self.assertIn("/^[A-Za-z_][A-Za-z0-9_]*$/", sjs)
        self.assertIn(".pe-del-btn:hover", rd("metrics-table.css"))

    def test_validate_live_ok(self):
        st, b = req("/hub/drivers/aht20/validate-derive", "POST",
                    {"code": 'def derive(raw):\n    return round(raw["temp"] + raw["hum"] / 100, 2)\n', "key": "x"})
        j = json.loads(b)
        self.assertEqual(st, 200, b)
        self.assertTrue(j["ok"])
        self.assertEqual(sorted(j["raw"]), ["hum", "temp"])
        if j["raw"]["temp"] is not None:
            self.assertAlmostEqual(j["result"], round(j["raw"]["temp"] + j["raw"]["hum"] / 100, 2), places=6)

    def test_validate_legacy_dict_code(self):
        d = js("/hub/drivers/aht20")["driver"]
        code = [x for x in d["derived_items"] if x["key"] == "feels_like"][0]["code"]
        st, b = req("/hub/drivers/aht20/validate-derive", "POST", {"code": code, "key": "feels_like"})
        self.assertEqual(st, 200, b)
        self.assertIsInstance(json.loads(b)["result"], (int, float))

    def test_validate_syntax_error_verbatim(self):
        st, b = req("/hub/drivers/aht20/validate-derive", "POST",
                    {"code": 'def derive(raw):\n    return raw["temp"] +\n', "key": "x"})
        j = json.loads(b)
        self.assertEqual(st, 400)
        self.assertIn("SyntaxError", j["error"])
        self.assertIn("^", j["error"])
        self.assertEqual(j["lineno"], 2)

    def test_validate_runtime_error_verbatim(self):
        st, b = req("/hub/drivers/aht20/validate-derive", "POST", {"code": "def derive(raw):\n    return 1 / 0\n", "key": "x"})
        j = json.loads(b)
        self.assertEqual(st, 400)
        self.assertIn("Line 2: ZeroDivisionError: division by zero", j["error"])
        self.assertEqual(j["lineno"], 2)

    def test_raw_only_no_nesting(self):
        for code in ('def derive(raw):\n    return raw["feels_like"]\n',
                     'def derive(raw):\n    return raw.get("feels_like")\n'):
            st, b = req("/hub/drivers/aht20/validate-derive", "POST", {"code": code, "key": "x"})
            self.assertEqual(st, 400, b)
            self.assertIn("raw reading", json.loads(b)["error"])
        import sys
        sys.path.insert(0, str(ROOT / "roomiot"))
        import derivepy
        with self.assertRaises(derivepy.DeriveError):
            derivepy.run_reading('def derive(raw):\n    k = "feels_like"\n    return raw[k]\n',
                                 {"temp": 20.0, "hum": 50.0}, ["temp", "hum"], "x", ["feels_like"])

    def test_bad_reading_id(self):
        st, b = req("/hub/drivers/aht20/validate-derive", "POST", {"code": "def derive(raw):\n    return 1\n", "key": "1bad"})
        self.assertEqual(st, 400)
        st, b = req("/hub/drivers/aht20/validate-derive", "POST", {"code": "def derive(raw):\n    return 1\n", "key": "temp"})
        self.assertEqual(st, 400)
        self.assertEqual(req("/hub/drivers/aht20/validate-derive")[0], 405)

    def test_save_derived_items_roundtrip_bh1750(self):
        before = js("/hub/drivers/bh1750")["driver"]["prefs"]
        try:
            items = [{"key": "lux_x2", "label": "Double lux", "unit": "lx", "code": 'def derive(raw):\n    return raw["lux"] * 2\n'}]
            st, b = req("/hub/drivers/bh1750/prefs", "PUT", {"derived_items": items})
            self.assertEqual(st, 200, b)
            d = js("/hub/drivers/bh1750")["driver"]
            self.assertEqual([x["key"] for x in d["derived_items"]], ["lux_x2"])
            self.assertEqual([x["key"] for x in d["derived"]], ["lux_x2"])
            st, b = req("/hub/drivers/bh1750/prefs", "PUT", {"derived_items": [dict(items[0], key="lux")]})
            self.assertEqual(st, 400)
            st, b = req("/hub/drivers/bh1750/prefs", "PUT",
                        {"derived_items": [dict(items[0], code='def derive(raw):\n    return raw["lux_x2"]\n')]})
            self.assertEqual(st, 400, b)
        finally:
            req("/hub/drivers/bh1750/prefs", "PUT", {"derived_items": before.get("derived_items")})
        self.assertEqual(js("/hub/drivers/bh1750")["driver"]["prefs"].get("derived_items"), before.get("derived_items"))


class ManagePages(unittest.TestCase):
    def test_home_manage_pages(self):
        self.assertIn(">Manage dashboards</button>", rd("home.html"))
        self.assertNotIn("+ New Page", rd("home.html"))

    def test_two_pane_editor(self):
        html, css, j = rd("page-editor.html"), rd("page-editor.css"), rd("page-editor.js")
        for i in ("peSplit", "peSide", "pePageList", "peAddPageBtn", "peDetail"):
            self.assertIn('id="%s"' % i, html)
        self.assertLess(html.index('id="peSide"'), html.index('id="peDetail"'))
        self.assertIn('href="home.css"', html)
        self.assertIn("grid-template-columns:minmax(240px,340px) minmax(0,1fr)", css)
        self.assertRegex(css, r"@media \(max-width:760px\)\{\s*body\[data-page=\"page-editor\"\] \.pe-main\.pe-manager\{overflow-y:auto")
        self.assertIn(".pe-detail{overflow:visible", css)
        self.assertIn(".pe-detail{min-width:0;min-height:0;overflow-y:auto", css)
        self.assertIn('const IS_NEW = qs.get("new") === "1";', j)
        self.assertIn("history.replaceState(null, \"\", \"page-editor.html\" + q)", j)

    def test_pages_and_guards(self):
        for p in ("/home.html", "/sensors.html?id=aht20", "/page-editor.html", "/page-editor.html?id=temp-humidity", "/page-editor.html?new=1"):
            self.assertEqual(req(p)[0], 200, p)
        self.assertEqual(req("/api/delete", "POST")[0], 405)
        self.assertEqual(req("/api/delete")[0], 403)


JSDOM = r"""
const { JSDOM, VirtualConsole } = require("jsdom");
const B = process.env.ROOMIOT_TEST_BASE || "http://127.0.0.1:9";
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function load(path) {
  const vc = new VirtualConsole(); const errs = [];
  vc.on("jsdomError", e => errs.push(String(e.message || e)));
  const dom = await JSDOM.fromURL(B + path, { runScripts: "dangerously", resources: "usable", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) { w.matchMedia = q => ({ matches: false, media: q, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }); } });
  dom.window.fetch = (u, o) => fetch(new URL(u, B + path), o);
  await sleep(3000);
  return { d: dom.window.document, w: dom.window, errs };
}
(async () => {
  const fails = []; const chk = (c, m) => { if (!c) fails.push(m); };
  let { d, errs } = await load("/sensors.html?id=aht20");
  const heads = [...d.querySelectorAll("#sdLive thead th")].map(x => x.textContent);
  chk(JSON.stringify(heads.slice(0, 5)) === JSON.stringify(["Reading ID", "Tier", "Value", "Label & Unit", "Updated"]), "columns " + heads);
  chk(!!d.querySelector("#sdLive .pe-tier-raw") && !!d.querySelector("#sdLive .pe-tier-derived"), "tier pills");
  d.getElementById("sdAddDerived").click(); await sleep(50);
  const ed = d.querySelector("#sdLive tr[data-tier='editing']");
  chk(ed && ed.querySelector(".pe-tier-editing"), "editing row");
  ed.querySelector(".pe-derived-btn").click(); await sleep(50);
  chk(!d.getElementById("sdDerModal").hidden, "modal opens for editing row");
  d.getElementById("sdDerCancelBtn").click();
  ed.querySelector(".pe-del-btn").click(); await sleep(50);
  chk(!d.getElementById("sdConfirmModal").hidden, "confirm shown");
  d.getElementById("sdConfirmCancel").click(); await sleep(50);
  chk(!!d.querySelector("#sdLive tr[data-tier='editing']"), "cancel keeps row");
  d.querySelector("#sdLive tr[data-tier='editing'] .pe-del-btn").click(); await sleep(50);
  d.getElementById("sdConfirmOk").click(); await sleep(50);
  chk(!d.querySelector("#sdLive tr[data-tier='editing']"), "confirm deletes row");
  const dv = d.querySelector("#sdLive tr[data-tier='derived'] .pe-derived-btn");
  chk(dv && /\d/.test(dv.textContent), "existing derived shows live value");
  dv.click(); await sleep(50);
  chk(d.getElementById("sdDerId").value === "feels_like", "existing derived opens in modal");
  chk(errs.length === 0, "sensors errors " + errs);
  ({ d, errs } = await load("/home.html"));
  chk(d.getElementById("addPageBtn").textContent.trim() === "Manage dashboards", "home Manage pages");
  let w;
  ({ d, w, errs } = await load("/page-editor.html?id=air-quality"));
  chk(!!d.querySelector('#pePageList .pe-pli.on[data-page-id="air-quality"]'), "direct url selects page");
  const th = d.querySelector('#pePageList .pe-pli[data-page-id="temp-humidity"]');
  th.click(); await sleep(1000);
  chk(w.location.search === "?id=temp-humidity", "switch updates url " + w.location.search);
  chk(!!d.querySelector('#pePageList .pe-pli.on[data-page-id="temp-humidity"]'), "switch highlights");
  chk(d.querySelectorAll("#peMetricsBody tr").length > 0, "editor loaded");
  d.getElementById("peAddPageBtn").click(); await sleep(800);
  chk(w.location.search === "?new=1" && !!d.querySelector("#pePageList .pe-pli-draft.on"), "+ Add page draft");
  chk(errs.length === 0, "editor errors " + errs);
  ({ d, w } = await load("/page-editor.html"));
  const first = d.querySelector("#pePageList .pe-pli");
  chk(first && first.classList.contains("on"), "no id selects first");
  if (fails.length) { console.log("JSDOM FAILED: " + fails.join("; ")); process.exit(1); }
  console.log("JSDOM PASSED");
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


class JsdomInteractions(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_jsdom(self):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(JSDOM)
            name = f.name
        env = dict(os.environ)
        env.setdefault("NODE_PATH", "/workspace/roomiot-t79u/node_modules")
        try:
            r = subprocess.run(["node", name], capture_output=True, text=True, timeout=120, env=env)
        finally:
            os.unlink(name)
        if "Cannot find module 'jsdom'" in r.stderr:
            self.skipTest("jsdom not installed here")
        self.assertIn("JSDOM PASSED", r.stdout, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
