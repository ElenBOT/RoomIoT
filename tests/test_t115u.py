"""t115u: Charts editor single-row UI (indented axes, gear ticks settings + axis text color,
'+' add-metric popover), red delete hover, and in-page delete confirmation for metric/chart/axis/layout."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import copy
import json
import re
import shutil
import subprocess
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
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def css_rules(css, selector):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sels = [x.strip() for x in m.group(1).split(",")]
        if selector in sels:
            out.append(m.group(2))
    return out


class TestT115uStatic(unittest.TestCase):
    def test_1_axis_indentation_no_accent_stripe(self):
        css = (rd("page-editor.css") + rd("metrics-table.css") + rd("common.css"))   # t133u: pill rules shared via common.css   # t118u: shared table CSS
        self.assertNotIn("border-left:3px solid var(--accent)", css)
        rules = css_rules(css, ".pe-axis-box")
        self.assertTrue(any("border-left:0" in r for r in rules))
        self.assertTrue(any("background:transparent" in r for r in rules))
        lst = css_rules(css, ".pe-axes-list")
        self.assertTrue(any(re.search(r"margin-left:\s*(1[2-9]|2\d)px", r) for r in lst), lst)

    def test_2_chart_header_always_single_row_actions_right(self):
        css = (rd("page-editor.css") + rd("metrics-table.css") + rd("common.css"))   # t133u: pill rules shared via common.css   # t118u: shared table CSS
        js = rd("page-editor.js")
        top = [r for r in css_rules(css, ".pe-chart-top") if "nowrap" in r]
        self.assertTrue(top, "chart header must use flex-wrap: nowrap")
        self.assertIn("flex-wrap:nowrap", top[-1])
        acts = css_rules(css, ".pe-chart-actions")
        self.assertTrue(any("margin-left:auto" in r and "flex:0 0 auto" in r for r in acts))
        self.assertIn('chActs.className = "pe-chart-actions";', js)
        self.assertIn("chActs.append(btnAddAx, btnDelCh);", js)
        self.assertIn("top.append(lId, lTitle, chActs);", js)
        self.assertRegex(css, r"\.pe-chart-top label input\{min-width:0\}")

    def test_3_axis_single_row_order(self):
        css = (rd("page-editor.css") + rd("metrics-table.css") + rd("common.css"))   # t133u: pill rules shared via common.css   # t118u: shared table CSS
        js = rd("page-editor.js")
        row = css_rules(css, ".pe-axis-row")
        self.assertTrue(any("flex-wrap:nowrap" in r and "align-items:center" in r for r in row))
        self.assertIn("atop.append(lNm, mWrap, axActs);", js)
        self.assertIn("axActs.append(btnGear, btnDelAx);", js)
        self.assertIn('btnGear.setAttribute("aria-label", "Ticks settings");', js)
        self.assertIn('btnGear.title = "Ticks settings";', js)
        self.assertIn("btnGear.innerHTML = GEAR_SVG;", js)
        acts = css_rules(css, ".pe-axis-actions")
        self.assertTrue(any("margin-left:auto" in r for r in acts))
        self.assertNotIn('selTk.dataset.field = "axis-ticks";', js)
        self.assertNotIn('lTk.textContent = "Ticks";', js)

    def test_4_metric_truncation_and_plus_popover(self):
        css = (rd("page-editor.css") + rd("metrics-table.css") + rd("common.css"))   # t133u: pill rules shared via common.css   # t118u: shared table CSS
        js = rd("page-editor.js")
        html = rd("page-editor.html")
        chip = css_rules(css, ".pe-mchip-id")
        self.assertTrue(any("text-overflow:ellipsis" in r and "overflow:hidden" in r and "white-space:nowrap" in r for r in chip))
        mid = css_rules(css, ".pe-axis-row .pe-axis-metrics")
        self.assertTrue(any("min-width:0" in r and "flex-wrap:nowrap" in r for r in mid))
        self.assertIn('axisAddMetricBtn.className = "sm pe-axis-add-btn";', js)
        self.assertIn('axisAddMetricBtn.textContent = "+";', js)
        self.assertIn("openMetricMenu(axisAddMetricBtn, ax, avail);", js)
        self.assertNotIn('selM.setAttribute("aria-label", "Add metric to axis");', js)
        self.assertIn('id="peMetricMenu"', html)
        self.assertIn('chip.title = mk + (m ? " — " + m.label', js)

    def test_5_ticks_settings_modal_and_axis_color(self):
        html = rd("page-editor.html")
        js = rd("page-editor.js")
        pjs = rd("page.js")
        self.assertIn('id="peAxisModal"', html)
        for t in ("left", "right", "none"):
            self.assertIn('data-ticks="%s"' % t, html)
        self.assertIn('id="peAxisYMin"', html)
        self.assertIn('id="peAxisYMax"', html)
        self.assertIn('id="peAxisColor"', html)
        self.assertIn('id="peAxisColorReset"', html)
        self.assertIn("function openAxisModal(ci, ai)", js)
        self.assertIn('ax.color = AXIS_COLOR_RE.test(v) ? v : "";', js)
        self.assertIn("t115u: explicit axis text color", pjs)
        self.assertIn("return custom;", pjs)

    def test_6_red_delete_hover_and_confirm_modal(self):
        css = (rd("page-editor.css") + rd("metrics-table.css") + rd("common.css"))   # t133u: pill rules shared via common.css   # t118u: shared table CSS
        js = rd("page-editor.js")
        html = rd("page-editor.html")
        self.assertRegex(css, r"\.pe-del-btn:hover:not\(:disabled\)[^{]*\{[^}]*#dc2626")
        self.assertIn('id="peConfirmModal"', html)
        self.assertIn('id="peConfirmCancel"', html)
        self.assertIn('id="peConfirmOk"', html)
        for kind in ("metric", "plot", "axis", "layout"):
            self.assertIn('confirmDelete("%s"' % kind, js)
        self.assertGreaterEqual(js.count("pe-del-btn"), 4)
        self.assertNotIn("confirm('Delete detector", js)


class TestT115uBackend(unittest.TestCase):
    def setUp(self):
        import sys
        sys.path.insert(0, str(ROOT / "roomiot"))
        import pages
        self.pages = pages
        data = json.loads((ROOT / "data" / "pages.json").read_text(encoding="utf-8"))["pages"]
        self.page = [p for p in data if p["id"] == "temp-humidity"][0]

    def color_of(self, c):
        q = copy.deepcopy(self.page)
        if c is ...:
            q["charts"][0]["axes"][0].pop("color", None)
        else:
            q["charts"][0]["axes"][0]["color"] = c
        return self.pages.validate_page(q)["charts"][0]["axes"][0]["color"]

    def test_axis_color_validation(self):
        self.assertEqual(self.color_of(...), "")
        self.assertEqual(self.color_of(None), "")
        self.assertEqual(self.color_of(""), "")
        self.assertEqual(self.color_of("#Ab12Cd"), "#ab12cd")
        for bad in ("red", "#abc", "#1234567", "123456"):
            with self.assertRaises(self.pages.PageError):
                self.color_of(bad)

    def test_live_api_and_delete_guards(self):
        st, body = get("/hub/pages/temp-humidity")
        self.assertEqual(st, 200)
        for c in json.loads(body)["page"]["charts"]:
            for ax in c["axes"]:
                self.assertIn("color", ax)
        self.assertEqual(get("/api/delete", "POST")[0], 405)
        self.assertEqual(get("/api/delete", "GET")[0], 403)
        self.assertEqual(get("/page-editor.html?id=temp-humidity")[0], 200)


JSDOM_SCRIPT = r"""
const {JSDOM} = require('jsdom');
const fs = require('fs'), path = require('path');
const S = process.argv[2];
function load(page, id, fixture){
  let html = fs.readFileSync(path.join(S, page), 'utf8');
  html = html.replace(/<link[^>]*rel="stylesheet"[^>]*>/g, '');
  html = html.replace(/<script src="([^"]+)"[^>]*><\/script>/g, (m, src) => {
    const f = path.join(S, src.split('?')[0]);
    return fs.existsSync(f) ? '<script>' + fs.readFileSync(f, 'utf8').split('</script').join('<\\/script') + '</script>' : '';
  });
  return new Promise((resolve) => {
    const dom = new JSDOM(html, {url: 'http://roomiot.local/' + page + '?id=' + id, runScripts: 'dangerously', pretendToBeVisual: true,
      beforeParse(w){
        w.fetch = async (u, opt) => {
          u = String(u);
          let status = 200, body = '{"ok":false}';
          const m = u.indexOf('/hub/pages/') === 0 ? [u, u.slice(11).split('?')[0]] : null;
          if (m && (!opt || !opt.method || opt.method === 'GET')) body = fixture;
          else if (u.indexOf('/detectors') >= 0) body = '{"ok":true,"detectors":[]}';
          else status = 404;
          return {ok: status === 200, status, json: async () => JSON.parse(body), text: async () => body};
        };
      }});
    setTimeout(() => resolve(dom), 800);
  });
}
const tick = () => new Promise(r => setTimeout(r, 30));
function assert(c, msg){ if (!c) { console.log('FAIL: ' + msg); process.exitCode = 1; } else console.log('ok: ' + msg); }
(async () => {
  const page = JSON.parse(process.argv[3]);
  const fixture = JSON.stringify({ok: true, page: page, catalog: []});
  const dom = await load('page-editor.html', page.id, fixture);
  const w = dom.window, d = w.document;
  const st = w.RoomPageEditor.state;
  const chart = (id) => [...d.querySelectorAll('.pe-chart-box')].find(b => b.dataset.chartId === id);

  const box = chart('merged');
  const topKids = [...box.querySelector('.pe-chart-top').children].map(e => e.className || e.tagName);
  assert(topKids[topKids.length - 1] === 'pe-chart-actions', 'chart header ends with right-aligned actions');
  const acts = box.querySelector('.pe-chart-actions');
  assert(acts.children[0].textContent === '+ Add Axis' && acts.children[1].classList.contains('pe-del-btn'), 'Add Axis then delete in actions');
  const row = box.querySelector('.pe-axis-row');
  const kids = [...row.children];
  assert(kids.length === 3 && kids[0].classList.contains('pe-axis-name') && kids[1].classList.contains('pe-axis-metrics') && kids[2].classList.contains('pe-axis-actions'), 'axis row order: name, metrics, actions');
  assert(kids[2].children[0].classList.contains('pe-gear-btn') && kids[2].children[0].querySelector('svg') && kids[2].children[1].classList.contains('pe-del-btn'), 'gear then x');
  assert(row.querySelectorAll('select').length === 0, 'no inline select on axis row');
  assert(kids[1].lastElementChild.classList.contains('pe-axis-add-btn') && kids[1].lastElementChild.textContent === '+', 'metrics end with + button');

  box.querySelector('.pe-axis-box .pe-mchip-x').click(); await tick();
  const box2 = chart('merged');
  const before = JSON.stringify(st.page.charts.find(c => c.id === 'merged').axes[0].metrics);
  box2.querySelector('.pe-axis-add-btn').click(); await tick();
  const menu = d.getElementById('peMetricMenu');
  assert(!menu.hidden && menu.querySelectorAll('.pe-pop-item').length >= 1, 'clicking + opens metric menu');
  const item = menu.querySelector('.pe-pop-item');
  const key = item.dataset.metricKey;
  item.click(); await tick();
  const after = st.page.charts.find(c => c.id === 'merged').axes[0].metrics;
  assert(menu.hidden && after.includes(key) && before !== JSON.stringify(after), 'choosing a menu item adds the metric and closes');
  const plus = chart('merged').querySelector('.pe-axis-add-btn');
  if (!plus.disabled) { plus.click(); await tick(); }
  d.dispatchEvent(new w.KeyboardEvent('keydown', {key: 'Escape'})); await tick();
  assert(menu.hidden, 'Escape closes metric menu');

  const gear = chart('temp').querySelector('.pe-gear-btn');
  gear.click(); await tick();
  const am = d.getElementById('peAxisModal');
  assert(!am.hidden, 'gear opens ticks settings modal');
  am.querySelector('[data-ticks="none"]').click();
  const mn = d.getElementById('peAxisYMin'); mn.value = '7'; mn.dispatchEvent(new w.Event('input'));
  const col = d.getElementById('peAxisColor'); col.value = '#FF0000'; col.dispatchEvent(new w.Event('input'));
  let a = st.page.charts.find(c => c.id === 'temp').axes[0];
  assert(a.ticks === 'none' && a.y_min === 7 && a.color === '#ff0000', 'modal edits ticks, y min and color: ' + JSON.stringify(a));
  d.getElementById('peAxisColorReset').click();
  assert(a.color === '', 'Default resets axis color');
  col.value = '#00ff00'; col.dispatchEvent(new w.Event('input'));
  d.getElementById('peAxisModalDone').click(); await tick();
  assert(am.hidden && chart('temp').querySelector('.pe-gear-btn').classList.contains('has-color'), 'Done closes modal, gear marks custom color');

  const cm = d.getElementById('peConfirmModal');
  async function del(btnSel, root, kind, listFn){
    const n = listFn().length;
    root.querySelector(btnSel).click(); await tick();
    assert(!cm.hidden && d.getElementById('peConfirmTitle').textContent === 'Delete ' + kind + '?', kind + ' delete opens confirm');
    d.getElementById('peConfirmCancel').click(); await tick();
    assert(cm.hidden && listFn().length === n, kind + ' cancel keeps item');
    root.querySelector(btnSel).click(); await tick();
    d.getElementById('peConfirmOk').click(); await tick();
    assert(listFn().length === n - 1, kind + ' confirm deletes item (' + n + ' -> ' + listFn().length + ')');
  }
  await del('.pe-axis-actions .pe-del-btn', chart('merged'), 'axis', () => st.page.charts.find(c => c.id === 'merged').axes);
  await del('.pe-chart-actions .pe-del-btn', chart('hum'), 'chart', () => st.page.charts);
  await del('.pe-del-btn', d.querySelector('.pe-layout-box'), 'layout', () => st.page.layouts);
  await del('td:last-child button', d.querySelector('#peMetricsBody tr'), 'metric', () => st.page.metrics);
  dom.window.close();
  console.log(process.exitCode ? 'JSDOM FAILED' : 'JSDOM PASSED');
})().catch(e => { console.log('ERROR', e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "node not available")
class TestT115uJsdom(unittest.TestCase):
    def test_editor_interactions(self):
        import os
        import tempfile
        data = json.loads((ROOT / "data" / "pages.json").read_text(encoding="utf-8"))["pages"]
        page = [p for p in data if p["id"] == "temp-humidity"][0]
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(JSDOM_SCRIPT)
            name = f.name
        env = dict(os.environ)
        env.setdefault("NODE_PATH", "/workspace/roomiot-t79u/node_modules")
        try:
            r = subprocess.run(["node", name, str(S), json.dumps(page)], capture_output=True, text=True, timeout=120, env=env)
        finally:
            os.unlink(name)
        self.assertIn("JSDOM PASSED", r.stdout, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
