#!/usr/bin/env python3
"""t107u: Home Pages order + lowercase working + Pages dependency status, editable Page ID with
rename & 409 collision, Charts Title+Unit+explanation, single 3-state cycling Display/Plot button,
+ Sensor metric 2-pane picker, + Computed metric Python AST sandbox with no-nesting enforcement."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
def _det_root():  # detectors live in the private test server copy once a request started it
    return os.environ.get("ROOMIOT_TEST_SERVER_DIR") or os.path.dirname(HERE)
import json
import os
import re
import unittest
import urllib.error
import urllib.request

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import computepy
import pages

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(HERE, "static")
BASE = "http://127.0.0.1:8080"


def rd(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def req(path, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


class HomeOrderAndStatus(unittest.TestCase):
    def test_pages_directly_below_sensors(self):
        html = rd("home.html")
        i_sens = html.index('id="secSensors"')
        i_pages = html.index('id="secPages"')
        i_ctl = html.index('id="secCtl"')
        self.assertLess(i_sens, i_pages)
        self.assertLess(i_pages, i_ctl)

    def test_lowercase_sensor_statuses(self):
        js = rd("home.js")
        self.assertIn('st_working:"working"', js)
        self.assertNotIn('st_working:"Working"', js)
        self.assertIn('st_disconnected:"disconnected"', js)

    def test_pages_dependency_status_logic_and_styles(self):
        js = rd("home-pages.js")
        css = rd("home.css")
        self.assertIn('text: "ready"', js)
        self.assertIn('text: "sensor issue"', js)
        self.assertIn('text: "no sensors"', js)
        self.assertIn('fetch("/hub/status"', js)
        self.assertIn(".hm-badge.st-ready{color:var(--good)}", css)
        self.assertIn(".hm-badge.st-issue{color:var(--bad)}", css)
        self.assertIn(".hm-badge.st-none{color:var(--muted)}", css)


class EditablePageId(unittest.TestCase):
    def test_editor_id_input_editable(self):
        js = rd("page-editor.js")
        self.assertIn('$("peId").disabled = false;', js)
        self.assertIn("migrateLocalStorage", js)
        self.assertIn("history.replaceState", js)

    def test_rename_api_detector_move_and_409_collision(self):
        old_id = "t107u-rename-a"
        new_id = "t107u-rename-b"
        # Clean up any leftovers first
        req("/hub/pages/" + old_id, "DELETE")
        req("/hub/pages/" + new_id, "DELETE")
        try:
            st, body = req("/hub/pages", "POST", {
                "id": old_id,
                "title": "Rename Test A",
                "charts": [{"title": "Temperature", "unit": "°C", "y_min": 18, "y_max": 35}],
                "metrics": [{
                    "key": "aht20.temp", "tier": "raw", "source": "aht20.temp",
                    "label": "Temp", "unit": "°C", "display": True, "plot": True, "chart_id": "temperature",
                }],
            })
            self.assertEqual(st, 201, body)

            # Upload a page-scoped detector to old_id
            det_code = (
                'META = {"name": "Tmp Det", "description": "test", "required_metrics": ["aht20.temp"]}\n'
                'def detect(data, params=None):\n'
                '    return {"intervals": [], "summary": "ok"}\n'
            )
            st, body = req("/hub/pages/" + old_id + "/detectors", "POST", {
                "id": "tmp_det", "code": det_code, "enable": True,
            })
            self.assertEqual(st, 201, body)
            self.assertTrue(os.path.isdir(os.path.join(_det_root(), "data", "detectors", old_id)))

            # Invalid new ID -> 400
            st, _ = req("/hub/pages/" + old_id, "PUT", {
                "id": "Bad ID!", "title": "Rename Test A", "charts": [], "metrics": [],
            })
            self.assertEqual(st, 400)

            # Collision with existing page -> 409
            st, _ = req("/hub/pages/" + old_id, "PUT", {
                "id": "temp-humidity", "title": "Rename Test A", "charts": [], "metrics": [],
            })
            self.assertEqual(st, 409)

            # Valid rename -> 200 + renamed_from + detector dir moved
            st, body = req("/hub/pages/" + old_id, "PUT", {
                "id": new_id,
                "title": "Rename Test B",
                "charts": [{"title": "Temperature", "unit": "°C", "y_min": 18, "y_max": 35}],
                "metrics": [{
                    "key": "aht20.temp", "tier": "raw", "source": "aht20.temp",
                    "label": "Temp", "unit": "°C", "display": True, "plot": True, "chart_id": "temperature",
                }],
                "detectors": ["tmp_det"],
            })
            self.assertEqual(st, 200, body)
            j = json.loads(body)
            self.assertEqual(j["page"]["id"], new_id)
            self.assertEqual(j["renamed_from"], old_id)
            self.assertEqual(req("/hub/pages/" + old_id)[0], 404)
            self.assertEqual(req("/hub/pages/" + new_id)[0], 200)
            self.assertFalse(os.path.isdir(os.path.join(_det_root(), "data", "detectors", old_id)))
            self.assertTrue(os.path.isdir(os.path.join(_det_root(), "data", "detectors", new_id)))
            st_d, body_d = req("/hub/pages/" + new_id + "/detectors")
            self.assertEqual(st_d, 200)
            det_ids = [d["id"] for d in json.loads(body_d)["detectors"]]
            self.assertIn("tmp_det", det_ids)
        finally:
            req("/hub/pages/" + old_id, "DELETE")
            req("/hub/pages/" + new_id, "DELETE")


class ChartsSimplified(unittest.TestCase):
    def test_charts_ui_and_explanation(self):
        html = rd("page-editor.html")
        self.assertIn("<h2>3. Plots</h2>", html)
        self.assertNotIn("Plot Zones", html)
        self.assertIn("+ Add Plot", html)
        self.assertIn("peChartsList", html)
        self.assertNotIn("<th>Chart</th>", html)
        self.assertNotIn("<th>Plot Zone</th>", html)

    def test_chart_title_unit_split_and_auto_id(self):
        cp = pages.validate_page({
            "id": "chart-unit-test",
            "title": "Chart Unit Test",
            "charts": [
                {"id": "temp", "title": "Temperature (°C)", "y_min": 15, "y_max": 35},
                {"title": "Pressure", "unit": "hPa", "y_min": 980, "y_max": 1030},
            ],
            "metrics": [],
        })
        self.assertEqual(cp["charts"][0]["title"], "Temperature")
        self.assertEqual(cp["charts"][0]["axes"][0]["ticks"], "left")
        self.assertEqual(cp["charts"][1]["id"], "Pressure")  # t113u: IDs keep case
        self.assertEqual(cp["charts"][1]["title"], "Pressure")
        self.assertEqual(cp["charts"][1]["axes"][0]["ticks"], "left")

    def test_live_temp_humidity_chart_has_unit(self):
        st, body = req("/hub/pages/temp-humidity")
        self.assertEqual(st, 200)
        ch0 = json.loads(body)["page"]["charts"][0]
        self.assertEqual(ch0["title"], "Temperature")
        self.assertEqual(ch0["axes"][0]["name"], "Temperature")


class SingleCyclingButton(unittest.TestCase):
    def test_cycle_button_markup_and_css(self):
        js = rd("page-editor.js")
        css = rd("page-editor.css")
        self.assertIn("function cycleButton(", js)
        self.assertIn('cycleButton(m, "display", "user_decided_display", "Display", false)', js)
        self.assertIn('cycleButton(m, "plot", "user_decided_plot", "Plot", nonPlot, nonPlotReason)', js)
        self.assertIn(".pe-cycle-btn.is-none", css)
        self.assertIn(".pe-cycle-btn.is-always", css)
        self.assertIn(".pe-cycle-btn.is-toggle", css)


class TwoButtonsModalsAndPythonCompute(unittest.TestCase):
    def test_two_buttons_and_modals_markup(self):
        # t108u unified the two add buttons and modals into one '+' button and one tabbed #peMetricModal
        html = rd("page-editor.html")
        js = rd("page-editor.js")
        self.assertNotIn("peCatalogSel", html)
        self.assertIn('id="peAddMetricBtn"', html)
        self.assertIn('id="peMetricModal"', html)
        self.assertIn('id="pePickerSensors"', html)
        self.assertIn('id="pePickerMetrics"', html)
        self.assertIn('id="peComputeCode"', html)
        self.assertIn('btnSrc.textContent = hasExpr ? "Expression" : "Configure…";', js)

    def test_computepy_sandbox_and_no_nesting(self):
        allowed = {"aht20.temp", "aht21.temp", "aht20.hum"}
        code_ok = 'def compute(sensors):\n    return round(sensors["aht21.temp"] - sensors["aht20.temp"], 2)\n'
        refs = computepy.validate_expr(code_ok, allowed_refs=allowed, computed_keys={"dtemp"})
        self.assertEqual(refs, ["aht21.temp", "aht20.temp"])

        # Reactive series evaluation with staleness protection
        series = {
            "aht20.temp": [[1000, 22.0], [1060, 23.0], [2000, 24.0]],
            "aht21.temp": [[1010, 23.5], [1070, 24.2]],
        }
        pts = pages.compute_reactive_series(code_ok, series, {"aht20": 60, "aht21": 60})
        self.assertTrue(len(pts) >= 2)
        self.assertAlmostEqual(pts[0][1], 1.5, places=2)
        # t=2000 is stale for aht21 (2000 - 1070 = 930 > 180) so must NOT be emitted
        self.assertTrue(all(p[0] < 2000 for p in pts))

        # Forbidden AST: import
        with self.assertRaises(computepy.ComputeError):
            computepy.validate_expr('import os\ndef compute(sensors): return sensors["aht20.temp"]', allowed_refs=allowed)

        # Forbidden AST: while loop
        with self.assertRaises(computepy.ComputeError):
            computepy.validate_expr('def compute(sensors):\n    while True: pass\n    return sensors["aht20.temp"]', allowed_refs=allowed)

        # Forbidden nesting: referencing another computed metric
        refs_chain = computepy.validate_expr("def compute(sensors):\n    return sensors[\"dtemp\"] + 1\n", allowed_refs=allowed, computed_keys={"dtemp"})
        self.assertEqual(refs_chain, ["dtemp"])

        # Unknown sensor metric
        with self.assertRaises(computepy.ComputeError):
            computepy.validate_expr(
                'def compute(sensors):\n    return sensors["unknown.val"]\n',
                allowed_refs=allowed,
            )

    def test_validate_compute_endpoint(self):
        # Valid
        st, body = req("/hub/pages/validate-compute", "POST", {
            "code": 'def compute(sensors):\n    return round(sensors["aht21.temp"] - sensors["aht20.temp"], 2)\n',
            "computed_keys": ["dtemp"],
        })
        self.assertEqual(st, 200, body)
        j = json.loads(body)
        self.assertTrue(j["ok"])
        self.assertEqual(j["refs"], ["aht21.temp", "aht20.temp"])

        # t171u: same-dashboard computed chaining accepted
        st, body = req("/hub/pages/validate-compute", "POST", {"code": "def compute(sensors):\n    return sensors[\"dtemp\"] + 1\n", "computed_keys": ["dtemp"]})
        self.assertEqual(st, 200, body)

        # Sandbox violation rejected
        st, body = req("/hub/pages/validate-compute", "POST", {
            "code": 'def compute(sensors):\n    return open("/etc/passwd")\n',
        })
        self.assertEqual(st, 400, body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
