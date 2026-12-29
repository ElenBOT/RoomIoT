#!/usr/bin/env python3
"""t127u: Stock market style - 2h bar option + visible high/low wicks on every candle."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATIC = os.path.join(ROOT, "static")
NODE_PATH = os.environ.get("NODE_PATH") or "/workspace/t117u/jstools/node_modules"
if not os.path.isdir(NODE_PATH):
    NODE_PATH = "/workspace/roomiot-t79u/node_modules"
BASE = os.environ.get("ROOMIOT_BASE", "http://127.0.0.1:8080")


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class Markup(unittest.TestCase):
    def test_2h_option(self):
        html = rd("page.html")
        bar = re.search(r'<select id="stockBarSel"[^>]*>(.*?)</select>', html, re.S).group(1)
        opts = re.findall(r'<option value="([^"]+)">([^<]+)</option>', bar)
        self.assertEqual(opts, [("auto", "Auto"), ("300", "5m"), ("900", "15m"), ("1800", "30m"),
                                ("3600", "1h"), ("7200", "2h"), ("14400", "4h"), ("86400", "1d")])
        js = rd("page.js")
        self.assertIn('const STOCK_BAR_CHOICES = ["auto", "300", "900", "1800", "3600", "7200", "14400", "86400"];', js)
        auto = re.search(r"const STOCK_AUTO_BARS = \[([^\]]+)\]", js).group(1)
        self.assertIn("7200", [x.strip() for x in auto.split(",")])

    def test_wick_code_fixed(self):
        js = rd("page.js")
        self.assertNotIn("Math.min(top, yH)", js)
        self.assertNotIn("Math.max(bot, yL)", js)
        self.assertIn("g.lineWidth = 1.25; g.lineCap", js)

    def test_english_only(self):
        for name in ("page.html", "page.js"):
            self.assertIsNone(re.search(r"[\u3400-\u9fff]", rd(name)), name)


AGG_JS = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
eval(src.slice(src.indexOf("  const STOCK_AUTO_BARS"), src.indexOf("  function loadStockPrefs")) + "\nglobal.S = { stockOHLC, stockAutoBar, stockBucketS, stockBarLabel };");
const S = global.S;
const fails = []; const chk = (c, m) => { if (!c) fails.push(m); };
chk(S.stockBucketS(86400, "7200") === 7200, "manual 2h");
chk(S.stockBarLabel(7200) === "2h", "label 2h");
// spans where Auto must land on 2h: 55 * 1h = 55h < span <= 55 * 2h = 110h
for (const span of [56 * 3600, 72 * 3600, 96 * 3600, 110 * 3600]) chk(S.stockAutoBar(span) === 7200, "auto " + span + " -> " + S.stockAutoBar(span));
chk(S.stockAutoBar(55 * 3600) === 3600, "auto 55h stays 1h");
chk(S.stockAutoBar(111 * 3600) === 14400, "auto 111h -> 4h");
const t0 = 1800000000 - (1800000000 % 7200);
const pts = [[t0 + 0, 20], [t0 + 1800, 23], [t0 + 3600, 19], [t0 + 5400, 21], [t0 + 7199, 20.5]];
const c = S.stockOHLC(pts, 7200, null, null);
chk(JSON.stringify(c) === JSON.stringify([[t0, 20, 23, 19, 20.5, 5]]), "2h ohlc " + JSON.stringify(c));
if (fails.length) { console.log("AGG FAILED: " + fails.join("; ")); process.exit(1); }
console.log("AGG PASSED");
process.exit(0);
"""

VERIFY_JS = r"""

const { JSDOM, VirtualConsole } = require("jsdom");
const fs = require("fs"), path = require("path");
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const fails = []; const chk = (c, m) => { if (!c) fails.push(m); };
  const vc = new VirtualConsole(); const errs = [];
  vc.on("jsdomError", e => { const s = String(e.message || e); if (!/getContext|Could not load/.test(s)) errs.push(s); });
  let calls = [], canvases = [];
  const html = fs.readFileSync("static/page.html", "utf8");
  const dom = new JSDOM(html, { url: "http://roomiot.test/page.html?id=x", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) { w.matchMedia = q => ({ matches: false, media: q, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
      const P = w.HTMLCanvasElement.prototype;
      P.getBoundingClientRect = function(){ return { width: 900, height: 300, left: 0, top: 0 }; };
      P.getContext = function(){ const self = this; if (!canvases.includes(self)) canvases.push(self); const c = {}; let pth = [];
        for (const m of ["scale","clearRect","fillText","strokeRect","clip","save","restore","fill","arc","setLineDash"]) c[m] = (...a) => calls.push({ cv: self, m, fill: c.fillStyle, stroke: c.strokeStyle, lw: c.lineWidth, a });
        c.rect = (...a) => calls.push({ cv: self, m: "rect", a });
        c.fillRect = (...a) => calls.push({ cv: self, m: "fillRect", fill: c.fillStyle, stroke: c.strokeStyle, lw: c.lineWidth, a });
        c.strokeRect = (...a) => calls.push({ cv: self, m: "strokeRect", fill: c.fillStyle, stroke: c.strokeStyle, lw: c.lineWidth, a });
        c.beginPath = () => { pth = []; };
        c.moveTo = (x, y) => pth.push(["M", x, y]); c.lineTo = (x, y) => pth.push(["L", x, y]);
        c.stroke = () => calls.push({ cv: self, m: "stroke", fill: c.fillStyle, stroke: c.strokeStyle, lw: c.lineWidth, p: pth.slice() });
        c.measureText = (t) => ({ width: String(t).length * 6 }); return c; }; } });
  const w = dom.window, d = w.document;
  w.fetch = () => Promise.reject(new Error("offline"));
  for (const f of ["i18n.js", "fonts.js", "page.js"]) { try { w.eval(fs.readFileSync(path.join("static", f), "utf8")); } catch (e) { errs.push(f + ": " + e.message); } }
  await sleep(300);
  const FILES = process.argv.slice(2);
  const UP = ["#16a34a", "#22c55e"], DN = ["#dc2626", "#ef4444"], ALL = UP.concat(DN);
  const opts = [...d.querySelectorAll("#stockBarSel option")].map(o => o.value + ":" + o.textContent);
  console.log("options", opts.join(" "));
  const chkEl = d.getElementById("stockMarketChk"); chkEl.checked = true; chkEl.dispatchEvent(new w.Event("change"));
  const results = [];
  for (const file of FILES) {
    const j = JSON.parse(fs.readFileSync(file, "utf8"));
    const st = w.RoomPage.state;
    for (const autoY of [false, true]) {
      st.page = j.page; st.autoY = autoY;
      w.RoomPage.seriesBuffer.detail = {}; w.RoomPage.seriesBuffer.overview = null;
      for (const k of Object.keys(j.series)) w.RoomPage.seriesBuffer.detail[k] = j.series[k];
      st.data = j; st.from = j.range.from; st.to = j.range.to; st.viewStart = j.range.from || j.range.first_ts; st.viewEnd = j.range.to;
      st.layout = process.env.LAYOUT || j.page.default_layout || j.page.layouts[0].id;
      for (const bar of (process.env.BARS ? process.env.BARS.split(",") : ["auto", "900", "3600", "7200", "14400"])) {
        st.stockBar = bar;
        calls = []; canvases = []; w.RoomPage.renderCharts();
        const bs = w.RoomPage.stockBucketS(st.viewEnd - st.viewStart, bar);
        let candles = 0, wickCandles = 0, expWick = 0, bad = 0, extended = 0, hollowCross = 0, segsTotal = 0;
        const examples = [];
        for (const cv of canvases) {
          const mine = calls.filter(c => c.cv === cv);
          const chartId = cv.id.replace(/^chart_/, "").replace(/_\d+$/, "");
          const chart = (j.page.charts || []).find(c => c.id === chartId);
          if (!chart) continue;
          const geo = cv._hoverGeom, yr = cv._yRanges; if (!geo || !yr) continue;
          const clip = mine.find(c => c.m === "rect"); if (!clip) continue;
          const [, mT, , ph] = clip.a;
          // series order as drawn: axes then metrics
          const seriesList = [];
          (chart.axes || []).forEach((ax, ai) => (ax.metrics || []).forEach(mk => { const m = j.page.metrics.find(q => q.key === mk); if (m && m.plot !== false && m.type !== "bool" && m.type !== "text") seriesList.push({ m, ai }); }));
          const K = Math.max(1, seriesList.length);
          const xs = geo.xs, xe = geo.xe, pw = geo.pw, mL = geo.mL;
          const X = t => mL + (t - xs) / ((xe - xs) || 1) * pw;
          const slotW = bs / ((xe - xs) || 1) * pw, subW = slotW / K;
          const bodies = mine.filter(c => (c.m === "fillRect" && ["#16a34a", "#dc2626", "#22c55e", "#ef4444"].includes(c.fill)) || (c.m === "strokeRect" && ["#22c55e", "#ef4444"].includes(c.stroke)));
          const wickStrokes = mine.filter(c => c.m === "stroke" && ALL.includes(c.stroke) && c.p.length && c.p.every(q => Math.abs(q[1] - c.p[0][1]) < 1e-6));
          seriesList.forEach((s, si) => {
            const pts = (j.series[s.m.key] || []).filter(p => typeof p[1] === "number");
            const cs = w.RoomPage.stockOHLC(pts, bs, xs, xe);
            const [ymin, ymax] = yr[s.ai];
            const Y = v => mT + (ymax - v) / ((ymax - ymin) || 1) * ph;
            const hollow = si % 2 === 1;
            cs.forEach(c => {
              if (!(c[0] + bs > xs && c[0] <= xe)) return;
              const cx = X(c[0]) + subW * (si + 0.5), xw = Math.round(cx) + 0.5;
              // find body by x center
              const body = bodies.find(b => Math.abs((b.a[0] + b.a[2] / 2) - cx) < (b.m === "strokeRect" ? 1.1 : 0.6));
              candles++;
              const top = body.a[1], bot = body.a[1] + body.a[3];
              const yH = Y(c[2]), yL = Y(c[3]);
              const ws = wickStrokes.filter(q => Math.abs(q.p[0][1] - xw) < 1e-6 && q.p.some(pt => pt[2] >= top - 1.01 && pt[2] <= bot + 1.01));
              const segs = []; ws.forEach(q => { for (let i = 0; i + 1 < q.p.length; i += 2) segs.push([q.p[i][2], q.p[i + 1][2], q.lw, q.stroke]); });
              segsTotal += segs.length;
              const wantUp = c[2] > Math.max(c[1], c[4]) + 1e-12 && yH < top - 0.01;
              const wantLo = c[3] < Math.min(c[1], c[4]) - 1e-12 && yL > bot + 0.01;
              if (wantUp || wantLo) expWick++;
              let ok = true;
              const up = segs.find(g => Math.max(g[0], g[1]) <= top + 1e-6);
              const lo = segs.find(g => Math.min(g[0], g[1]) >= bot - 1e-6);
              if (wantUp) { if (!up) ok = false; else { const e = Math.min(up[0], up[1]); if (Math.abs(e - yH) > 1e-6) { if (Math.abs(e - (top - 1)) < 1e-6 && top - yH < 1) extended++; else ok = false; } if (Math.abs(Math.max(up[0], up[1]) - top) > 1e-6) ok = false; } }
              else if (up) ok = false;
              if (wantLo) { if (!lo) ok = false; else { const e = Math.max(lo[0], lo[1]); if (Math.abs(e - yL) > 1e-6) { if (Math.abs(e - (bot + 1)) < 1e-6 && yL - bot < 1) extended++; else ok = false; } if (Math.abs(Math.min(lo[0], lo[1]) - bot) > 1e-6) ok = false; } }
              else if (lo) ok = false;
              segs.forEach(g => { if (g[2] < 1 || g[2] > 1.5) ok = false; const a = Math.min(g[0], g[1]), b = Math.max(g[0], g[1]); if (a > top + 1e-6 && b < bot - 1e-6) hollowCross++; });
              if (segs.length) wickCandles++;
              if (!ok) { bad++; if (bad < 4) console.log("BAD", file, chartId, s.m.key, bar, JSON.stringify({ c, top, bot, yH, yL, segs, hollow })); }
              else if (examples.length < 2 && wantUp && wantLo && top - yH >= 1) examples.push({ key: s.m.key, o: c[1], h: c[2], l: c[3], c: c[4], top: +top.toFixed(2), bot: +bot.toFixed(2), yH: +yH.toFixed(2), yL: +yL.toFixed(2), segs: segs.map(g => [+g[0].toFixed(2), +g[1].toFixed(2), g[2]]) });
            });
          });
        }
        const line = [file, autoY ? "autoY" : "fixedY", "bar=" + bar, "bs=" + bs, "candles=" + candles, "candlesWithWickSegs=" + wickCandles, "expectWick=" + expWick, "min1pxExtended=" + extended, "bad=" + bad, "hollowCross=" + hollowCross].join(" ");
        console.log(line);
        examples.forEach(e => console.log("   ex", JSON.stringify(e)));
        if (bad) fails.push(line);
      }
    }
  }
  chk(errs.length === 0, "js errors " + errs.join(" | "));
  console.log(fails.length ? "VERIFY FAILED " + fails.length : "VERIFY PASSED");
  dom.window.close(); process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });


"""


def run_node(code, *args, env_extra=None):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(code)
        name = f.name
    env = dict(os.environ, NODE_PATH=NODE_PATH)
    if env_extra:
        env.update(env_extra)
    try:
        return subprocess.run(["node", name, *args], capture_output=True, text=True, timeout=180, env=env, cwd=ROOT)
    finally:
        os.unlink(name)


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class NodeChecks(unittest.TestCase):
    def test_auto_and_2h(self):
        r = run_node(AGG_JS, os.path.join(STATIC, "page.js"))
        self.assertIn("AGG PASSED", r.stdout, r.stdout + r.stderr)

    def _real(self, page, layout=None):
        now = int(time.time())
        try:
            j = fetch_json("%s/hub/pages/%s/data?from=%d&to=%d&max_pts=6000" % (BASE, page, now - 2 * 86400, now + 3600))
        except Exception as e:  # server not running here
            self.skipTest("live server unavailable: %s" % e)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(j, f)
            name = f.name
        try:
            r = run_node(VERIFY_JS, name, env_extra={"LAYOUT": layout} if layout else None)
        finally:
            os.unlink(name)
        if "Cannot find module 'jsdom'" in r.stderr:
            self.skipTest("jsdom not installed here")
        self.assertIn("VERIFY PASSED", r.stdout, r.stdout[-3000:] + r.stderr)
        self.assertIn("7200:2h", r.stdout)
        return r.stdout

    def test_wicks_temp_humidity_real_data(self):
        self._real("temp-humidity")

    def test_wicks_light_real_data(self):
        self._real("light")

    def test_wicks_air_quality_real_data(self):
        self._real("air-quality")

    def test_wicks_merged_hollow_real_data(self):
        self._real("temp-humidity", "merged")


if __name__ == "__main__":
    unittest.main()
