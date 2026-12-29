#!/usr/bin/env python3
"""t125u: Stock market style (OHLC candlesticks) toggle beside Desktop preview."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATIC = os.path.join(ROOT, "static")
NODE_PATH = os.environ.get("NODE_PATH") or "/workspace/t117u/jstools/node_modules"
if not os.path.isdir(NODE_PATH):
    NODE_PATH = "/workspace/roomiot-t79u/node_modules"


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class Markup(unittest.TestCase):
    def test_checkbox_beside_desktop_preview(self):
        html = rd("page.html")
        row = re.search(r'<div class="r checks" id="desktopPreviewRow">(.*?)</div>', html, re.S).group(1)
        self.assertIn('id="desktopPreviewChk"', row)
        self.assertIn('id="stockMarketChk"', row)
        self.assertLess(row.index('id="desktopPreviewChk"'), row.index('id="stockMarketChk"'))
        self.assertIn("<span>Stock market style</span>", row)
        disp = re.search(r'<section class="grp gp-display".*?</section>', html, re.S).group(0)
        self.assertIn('id="stockMarketChk"', disp)
        self.assertIn('id="stockBarRow"', disp)
        bar = re.search(r'<div class="r sms-bar-row" id="stockBarRow"([^>]*)>(.*?)</select>', html, re.S)
        self.assertIn("hidden", bar.group(1))
        opts = re.findall(r'<option value="([^"]+)">([^<]+)</option>', bar.group(2))
        self.assertEqual(opts, [("auto", "Auto"), ("300", "5m"), ("900", "15m"), ("1800", "30m"),
                                ("3600", "1h"), ("7200", "2h"), ("14400", "4h"), ("86400", "1d")])
        self.assertIn(">Bar<", bar.group(2))

    def test_english_only(self):
        for name in ("page.html", "page.js", "page.css"):
            self.assertIsNone(re.search(r"[\u3400-\u9fff]", rd(name)), name)

    def test_js_wiring(self):
        js = rd("page.js")
        for needle in ('localStorage.getItem("stockMarketStyle")', 'localStorage.setItem("stockMarketStyle"',
                       'localStorage.getItem("stockBarInterval")', 'localStorage.setItem("stockBarInterval"',
                       "function stockOHLC(", "function stockAutoBar(", "#16a34a", "#dc2626"):
            self.assertIn(needle, js)
        css = rd("page.css")
        self.assertIn("#stockBarRow.r[hidden]{display:none}", css)
        self.assertNotRegex(css, r"sms-label[^{]*\{[^}]*display:\s*none")


AGG_JS = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const a = src.indexOf("  const STOCK_AUTO_BARS");
const b = src.indexOf("  function loadStockPrefs");
eval(src.slice(a, b) + "\nglobal.S = { stockOHLC, stockAutoBar, stockBucketS, stockBarLabel };");
const S = global.S;
const fails = []; const chk = (c, m) => { if (!c) fails.push(m); };
const t0 = 1800000000 - (1800000000 % 900);
const pts = [[t0 + 600, 5], [t0 + 0, 2], [t0 + 300, 7], [t0 + 120, 1],
             [t0 + 900, 4], [t0 + 1000, 3],
             [t0 + 2700, 9],
             [t0 + 1800, null], [t0 + 1850, NaN]];
const c = S.stockOHLC(pts, 900, null, null);
chk(JSON.stringify(c) === JSON.stringify([[t0, 2, 7, 1, 5, 4], [t0 + 900, 4, 4, 3, 3, 2], [t0 + 2700, 9, 9, 9, 9, 1]]), "ohlc " + JSON.stringify(c));
chk(S.stockOHLC([[t0 + 901, 1]], 900)[0][0] === t0 + 900, "align");
const H = 3600, D = 86400;
const want = { [H]: 300, [6 * H]: 900, [D]: 1800, [7 * D]: 14400, [30 * D]: 86400 };
const got = {};
for (const k of Object.keys(want)) {
  const span = Number(k), bs = S.stockAutoBar(span);
  got[k] = bs;
  chk(bs === want[k], "auto " + span + " -> " + bs + " want " + want[k]);
}
for (const span of [H, 2 * H, 6 * H, 12 * H, D, 3 * D, 7 * D, 14 * D, 30 * D, 90 * D, 365 * D]) {
  const bs = S.stockAutoBar(span);
  const n = Math.ceil(span / bs) + 1;
  chk(n <= 60, "bars " + span + " -> " + n);
}
chk(S.stockBucketS(D, "300") === 300 && S.stockBucketS(D, "auto") === 1800, "manual choice");
chk(S.stockBarLabel(900) === "15m" && S.stockBarLabel(14400) === "4h" && S.stockBarLabel(86400) === "1d", "labels");
if (fails.length) { console.log("AGG FAILED: " + fails.join("; ")); process.exit(1); }
console.log("AGG PASSED " + JSON.stringify(got));
"""

JSDOM = r"""
const { JSDOM, VirtualConsole } = require("jsdom");
const fs = require("fs");
const path = require("path");
const ROOT = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const fails = []; const chk = (c, m) => { if (!c) fails.push(m); };
  const vc = new VirtualConsole(); const errs = [];
  vc.on("jsdomError", e => { const s = String(e.message || e); if (!/getContext|Could not load/.test(s)) errs.push(s); });
  let calls = [];
  const html = fs.readFileSync(path.join(ROOT, "static", "page.html"), "utf8");
  const dom = new JSDOM(html, { url: "http://roomiot.test/page.html?id=temp-humidity", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) { w.matchMedia = q => ({ matches: false, media: q, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
      const P = w.HTMLCanvasElement.prototype;
      P.getBoundingClientRect = function(){ return { width: 600, height: 260, left: 0, top: 0 }; };
      P.getContext = function(){ const self = this; const c = {};
        for (const m of ["scale","clearRect","fillText","fillRect","strokeRect","beginPath","rect","clip","save","restore","moveTo","lineTo","stroke","fill","arc","setLineDash"]) c[m] = (...a) => calls.push([self.id, m, c.fillStyle, c.strokeStyle, ...a]);
        c.measureText = (t) => ({ width: String(t).length * 6 }); return c; }; } });
  const w = dom.window, d = w.document;
  w.fetch = () => Promise.reject(new Error("offline"));
  for (const f of ["i18n.js", "fonts.js", "page.js"]) {
    try { w.eval(fs.readFileSync(path.join(ROOT, "static", f), "utf8")); } catch (e) { errs.push(f + ": " + e.message); }
  }
  await sleep(300);
  const chkEl = d.getElementById("stockMarketChk");
  chk(chkEl && chkEl.closest("#desktopPreviewRow") && chkEl.closest("#desktopPreviewRow").querySelector("#desktopPreviewChk"), "checkbox beside Desktop preview");
  chk(chkEl && !chkEl.checked, "default off");
  chk(d.getElementById("stockBarRow").hidden, "bar row hidden by default");
  chk(w.RoomPage && typeof w.RoomPage.stockOHLC === "function", "RoomPage exports");

  const now = Math.floor(Date.now() / 1000), from = now - 21600;
  const mk = (f) => { const a = []; for (let t = from; t <= now; t += 60) a.push([t, f(t)]); return a; };
  const st = w.RoomPage.state;
  st.page = { id: "temp-humidity", title: "T", metrics: [
      { key: "temp", label: "Temp", unit: "C", plot: true, type: "number", color: "#e0663d" },
      { key: "feels_like", label: "Feels", unit: "C", plot: true, type: "number", color: "#3d85c6" }],
    charts: [{ id: "temp", title: "Temperature", axes: [{ name: "Temperature", ticks: "left", metrics: ["temp", "feels_like"] }] }],
    layouts: [{ id: "ud", cols: 1, rows: 1, cells: ["temp"] }] };
  w.RoomPage.seriesBuffer.detail = { temp: mk(t => 24 + 2 * Math.sin(t / 1800)), feels_like: mk(t => 25 + 2 * Math.cos(t / 1500)) };
  st.data = { series: { temp: mk(t => 24 + 2 * Math.sin(t / 1800)), feels_like: mk(t => 25 + 2 * Math.cos(t / 1500)) }, range: { from, to: now } };
  st.from = from; st.to = now; st.viewStart = from; st.viewEnd = now; st.layout = "ud";
  w.RoomPage.renderCharts();
  const cv = d.querySelector("#pgCharts canvas");
  chk(cv, "canvas created");
  const candleBodies = () => calls.filter(c => (c[1] === "fillRect" && ["#16a34a", "#dc2626"].includes(c[2])) || (c[1] === "strokeRect" && ["#22c55e", "#ef4444"].includes(c[3]))).length;
  calls = []; w.RoomPage.renderCharts();
  const lineStrokes = calls.filter(c => c[1] === "stroke").length;
  chk(candleBodies() === 0, "line mode has no candles");
  chk(d.querySelectorAll(".accap-sms").length === 0, "no candle caption in line mode");

  chkEl.checked = true; chkEl.dispatchEvent(new w.Event("change"));
  await sleep(50);
  chk(!d.getElementById("stockBarRow").hidden, "bar row shown when checked");
  chk(w.localStorage.getItem("stockMarketStyle") === "1", "persisted on");
  calls = []; w.RoomPage.renderCharts();
  const filled = calls.filter(c => c[1] === "fillRect" && ["#16a34a", "#dc2626"].includes(c[2])).length;
  const hollow = calls.filter(c => c[1] === "strokeRect" && ["#22c55e", "#ef4444"].includes(c[3])).length;
  chk(filled > 0 && hollow > 0, "candles drawn for both series filled=" + filled + " hollow=" + hollow);
  chk(Math.abs(filled - hollow) <= 1, "one candle per series per bucket " + filled + "/" + hollow);
  chk(filled <= 56, "not crowded " + filled);
  const cap = d.querySelector(".accap-sms");
  chk(cap && /candles Auto \(15m\)/.test(cap.textContent), "caption shows auto bar " + (cap && cap.textContent));
  chk(d.querySelector('#stockBarSel option[value="auto"]').textContent === "Auto (15m)", "selector shows Auto (15m)");

  st.hoverTime = from + 10800 + 123;
  calls = []; w.RoomPage.renderCharts();
  const hov = calls.filter(c => c[1] === "fillText").map(c => String(c[4]));
  chk(hov.some(t => /bar$/.test(t)), "tooltip time range " + hov.join("|"));
  chk(hov.filter(t => /O .*H .*L .*C /.test(t)).length === 2, "tooltip OHLC per series " + hov.join("|"));
  st.hoverTime = null;

  const sel = d.getElementById("stockBarSel");
  sel.value = "3600"; sel.dispatchEvent(new w.Event("change"));
  await sleep(50);
  chk(w.localStorage.getItem("stockBarInterval") === "3600", "bar persisted");
  chk(/candles 1h/.test(d.querySelector(".accap-sms").textContent), "manual 1h caption");
  calls = []; w.RoomPage.renderCharts();
  const n1h = calls.filter(c => c[1] === "fillRect" && ["#16a34a", "#dc2626"].includes(c[2])).length;
  chk(n1h >= 5 && n1h <= 8, "1h bars over 6h " + n1h);

  chkEl.checked = false; chkEl.dispatchEvent(new w.Event("change"));
  await sleep(50);
  chk(d.getElementById("stockBarRow").hidden, "bar row hidden again");
  chk(w.localStorage.getItem("stockMarketStyle") === "0", "persisted off");
  calls = []; w.RoomPage.renderCharts();
  chk(candleBodies() === 0 && calls.filter(c => c[1] === "stroke").length >= lineStrokes, "back to line chart");
  chk(d.querySelectorAll(".accap-sms").length === 0, "caption cleared");
  chk(errs.length === 0, "js errors " + errs.join(" | "));
  if (fails.length) { console.log("JSDOM FAILED: " + fails.join("; ")); process.exit(1); }
  console.log("JSDOM PASSED filled=" + filled + " hollow=" + hollow);
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


def run_node(code, *args):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(code)
        name = f.name
    env = dict(os.environ, NODE_PATH=NODE_PATH)
    try:
        return subprocess.run(["node", name, *args], capture_output=True, text=True, timeout=120, env=env)
    finally:
        os.unlink(name)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class NodeChecks(unittest.TestCase):
    def test_ohlc_and_auto_bars(self):
        r = run_node(AGG_JS, os.path.join(STATIC, "page.js"))
        self.assertIn("AGG PASSED", r.stdout, r.stdout + r.stderr)

    def test_jsdom_toggle(self):
        r = run_node(JSDOM, ROOT)
        if "Cannot find module 'jsdom'" in r.stderr:
            self.skipTest("jsdom not installed here")
        self.assertIn("JSDOM PASSED", r.stdout, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
