"""Stage B tests: Sensors Alerts panel, browser write-token helper, alerts CRUD + token guard."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import http.server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import alerts
import server as srv

STATIC = os.path.join(ROOT, "static")
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002702-\U000027B0\U0001F1E6-\U0001F1FF]"
)


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class TestAlertsPanelStatic(unittest.TestCase):
    def test_sensors_html_alerts_section(self):
        html = _read("sensors.html")
        self.assertIn('id="sdAlerts"', html)
        self.assertIn(">Alerts</h2>", html)
        self.assertIn('id="alAddBtn"', html)
        self.assertIn("+ Rule", html)
        self.assertIn('id="alList"', html)
        self.assertIn('id="alEvents"', html)
        self.assertIn('id="alModal"', html)
        self.assertIn('id="alConfirmModal"', html)
        self.assertIn("Recent events", html)
        self.assertLess(html.find('id="sdSplit"'), html.find('id="sdAlerts"'))
        self.assertLess(html.find('id="sdAlerts"'), html.find("</main>"))
        for op in (">", ">=", "<", "<=", "==", "!=", "offline"):
            self.assertIn('value="%s"' % op, html)
        section = html[html.find('id="sdAlerts"'):html.find('</main>')]
        section += html[html.find('id="alModal"'):html.find('id="sdAboutModal"')]
        self.assertIsNone(EMOJI_RE.search(section))

    def test_sensors_js_alerts_wiring(self):
        js = _read("sensors.js")
        for needle in (
            "/hub/alerts",
            "function renderAlerts",
            "function saveAlertRule",
            "function testAlert",
            "function deleteAlert",
            "function toggleAlert",
            "No alert events yet.",
            "confirmAlertDelete",
            "authFetch",
            "saveAlertRule()",
            "closeAlertModal()",
        ):
            self.assertIn(needle, js)
        self.assertNotIn("eval(", js)
        self.assertIsNone(EMOJI_RE.search(js))
        alert_src = js[js.find("Stage B: compact Alerts panel"):]
        self.assertNotIn("innerHTML", alert_src)

    def test_alerts_css_delete_hover(self):
        css = _read("sensors.css")
        self.assertIn(".sd-alerts", css)
        self.assertIn("button.al-del:hover", css)
        self.assertIn("#dc2626", css)


class TestDomTokenHelper(unittest.TestCase):
    def test_dom_js_token_helpers(self):
        js = _read("dom.js")
        for needle in (
            "roomiot_token",
            "function getToken",
            "function setToken",
            "async function authFetch",
            "X-RoomIoT-Token",
            "sessionStorage",
            "Save & Retry",
            "await authFetch(url",
        ):
            self.assertIn(needle, js)
        self.assertNotIn("eval(", js)
        self.assertIsNone(EMOJI_RE.search(js))
        css = _read("common.css")
        self.assertIn(".ri-token-modal", css)

    def test_write_callers_use_auth_fetch(self):
        for name in ("sensors.js", "page-editor.js", "home.js"):
            js = _read(name)
            self.assertTrue(
                "authFetch" in js or "roomFetch" in js,
                name + " should route writes through authFetch",
            )
        pe = _read("page-editor.js")
        self.assertIn("roomFetch(url", pe)
        self.assertNotRegex(pe, r'await fetch\([^\n]*method: "DELETE"')

    def test_architecture_mentions_browser_token(self):
        with open(os.path.join(ROOT, "docs", "architecture.md"), encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("sessionStorage", doc)
        self.assertIn("authFetch", doc)
        self.assertIn("Authorization: Bearer", doc)
        self.assertIn("X-RoomIoT-Token", doc)


class TestAlertsHttpStageB(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._old_alerts = os.environ.get("ROOMIOT_ALERTS")
        self._old_tok = os.environ.get("ROOMIOT_TOKEN")
        os.environ["ROOMIOT_ALERTS"] = os.path.join(self._td.name, "alerts.json")
        os.environ.pop("ROOMIOT_TOKEN", None)
        alerts.reset_runtime()
        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.H)
        self._port = self._srv.server_address[1]
        self._t = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._t.start()

    def tearDown(self):
        self._srv.shutdown()
        self._srv.server_close()
        if self._old_alerts is None:
            os.environ.pop("ROOMIOT_ALERTS", None)
        else:
            os.environ["ROOMIOT_ALERTS"] = self._old_alerts
        if self._old_tok is None:
            os.environ.pop("ROOMIOT_TOKEN", None)
        else:
            os.environ["ROOMIOT_TOKEN"] = self._old_tok
        alerts.reset_runtime()
        self._td.cleanup()

    def _req(self, method, path, body=None, headers=None):
        url = "http://127.0.0.1:%d%s" % (self._port, path)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def test_alerts_crud_test_and_token(self):
        st, raw = self._req("POST", "/hub/alerts", {
            "id": "hot",
            "name": "Hot room",
            "metric_ref": "aht20.temp",
            "op": ">",
            "threshold": 30,
            "hysteresis": 1,
            "cooldown_s": 60,
        })
        self.assertEqual(st, 201, raw)
        rule = json.loads(raw)["rule"]
        self.assertEqual(rule["id"], "hot")

        st, raw = self._req("POST", "/hub/alerts", {
            "id": "off",
            "name": "DHT offline",
            "metric_ref": "dht11",
            "op": "offline",
        })
        self.assertEqual(st, 201, raw)

        st, raw = self._req("GET", "/hub/alerts")
        self.assertEqual(st, 200)
        doc = json.loads(raw)
        self.assertEqual(len(doc["rules"]), 2)
        self.assertIn("history", doc)

        st, raw = self._req("PUT", "/hub/alerts/hot", {"enabled": False})
        self.assertEqual(st, 200, raw)
        self.assertFalse(json.loads(raw)["rule"]["enabled"])

        st, raw = self._req("PUT", "/hub/alerts/hot", {"name": "Too hot", "threshold": 31})
        self.assertEqual(st, 200, raw)
        updated = json.loads(raw)["rule"]
        self.assertEqual(updated["name"], "Too hot")
        self.assertEqual(updated["threshold"], 31.0)
        self.assertFalse(updated["enabled"])

        st, raw = self._req("POST", "/hub/alerts/hot/test", {})
        self.assertEqual(st, 200, raw)
        tested = json.loads(raw)
        self.assertTrue(tested["ok"])
        self.assertTrue(tested["dry_run"])

        os.environ["ROOMIOT_TOKEN"] = "stage-b-token"
        st, _ = self._req("GET", "/hub/alerts")
        self.assertEqual(st, 200)
        st, raw = self._req("POST", "/hub/alerts", {"name": "X", "metric_ref": "aht20.hum", "op": ">", "threshold": 1})
        self.assertEqual(st, 401)
        st, _ = self._req("DELETE", "/hub/alerts/off")
        self.assertEqual(st, 401)
        st, raw = self._req("PUT", "/hub/alerts/hot", {"enabled": True}, headers={"X-RoomIoT-Token": "stage-b-token"})
        self.assertEqual(st, 200, raw)
        self.assertTrue(json.loads(raw)["rule"]["enabled"])
        st, raw = self._req("DELETE", "/hub/alerts/off", headers={"Authorization": "Bearer stage-b-token"})
        self.assertEqual(st, 200, raw)

        st, _ = self._req("GET", "/api/delete")
        self.assertEqual(st, 403)
        st, _ = self._req("POST", "/api/delete")
        self.assertEqual(st, 405)

        st, raw = self._req("GET", "/sensors.html")
        self.assertEqual(st, 200)
        self.assertIn("sdAlerts", raw)
        st, raw = self._req("GET", "/dom.js")
        self.assertEqual(st, 200)
        self.assertIn("authFetch", raw)


class TestDomAuthFetchNode(unittest.TestCase):
    def test_auth_fetch_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = os.path.join(ROOT, "tests", "test_stage_b.js")
        r = subprocess.run([node, script], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)


if __name__ == "__main__":
    unittest.main()
