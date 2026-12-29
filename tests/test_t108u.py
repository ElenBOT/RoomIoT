#!/usr/bin/env python3
"""t108u: single '+' add-metric button + unified Sensor/Expression modal + 'editing' tier,
Validate button + scrollable 'return: ...' output, 2 dropdowns + '+' in Expression tab,
Label & Unit inside Expression tab, empty unit + 'bool' first-class unit,
and Bool-Metric Highlight Rules (min duration, max gap, label, color, shading, chips)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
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


class SingleAddAndUnifiedModal(unittest.TestCase):
    def test_single_plus_button_and_editing_tier(self):
        html = rd("page-editor.html")
        js = rd("page-editor.js")
        css = rd("page-editor.css")
        self.assertIn('id="peAddMetricBtn"', html)
        self.assertNotIn("peAddSensorMetricBtn", html)
        self.assertNotIn("peAddComputedBtn", html)
        self.assertIn('id="peMetricModal"', html)
        self.assertIn('id="peTabSensor"', html)
        self.assertIn('id="peTabExpr"', html)
        self.assertIn('tier: "editing"', js)
        self.assertIn(".pe-tier-editing", css + rd("common.css"))   # t116u: shared in common.css


class ValidateAndExpressionControls(unittest.TestCase):
    def test_validate_button_and_scrollable_box(self):
        html = rd("page-editor.html")
        css = rd("page-editor.css")
        js = rd("page-editor.js")
        self.assertIn(">Validate</button>", html)
        self.assertNotIn("Validate &amp; Test", html)
        self.assertIn("pe-validate-out", html)
        self.assertIn("overflow-y:auto", css)
        self.assertIn("min-height:72px", css)
        self.assertIn('"return: " + formatReturnValue(res.data)', js)

    def test_two_dropdowns_plus_and_label_unit_in_expr_tab(self):
        html = rd("page-editor.html")
        self.assertIn('id="peExprSensorSel"', html)
        self.assertIn('id="peExprMetricSel"', html)
        self.assertIn('id="peExprInsertBtn"', html)
        self.assertIn('id="peExprLabel"', html)
        self.assertIn('id="peExprUnit"', html)
        self.assertIn('id="peUnitSuggestions"', html)
        self.assertIn('<option value="bool"></option>', html)


class EmptyUnitAndBoolFirstClass(unittest.TestCase):
    def test_computepy_preserves_bool_not_float(self):
        code = 'def compute(sensors):\n    return sensors["aht20.temp"] > 20.0\n'
        fn, refs = computepy.compile_compute(code)
        self.assertEqual(refs, ["aht20.temp"])
        v_true = fn({"aht20.temp": 25.0})
        v_false = fn({"aht20.temp": 15.0})
        self.assertIs(v_true, True)
        self.assertIs(v_false, False)

    def test_validate_compute_returns_formatted_bool(self):
        st, body = req("/hub/pages/validate-compute", "POST", {
            "code": 'def compute(sensors):\n    return sensors["aht20.temp"] > -100.0\n',
        })
        self.assertEqual(st, 200, body)
        j = json.loads(body)
        self.assertIs(j["sample_result"], True)
        self.assertEqual(j["formatted_result"], "True")

    def test_empty_unit_and_hidden_bool_series_returned_by_data_api(self):
        pid = "t108u-bool-tmp"
        req("/hub/pages/" + pid, "DELETE")
        try:
            st, body = req("/hub/pages", "POST", {
                "id": pid,
                "title": "Bool & Empty Unit Test",
                "charts": [{"id": "c1", "title": "Temp", "unit": ""}],
                "metrics": [
                    {
                        "key": "aht20.temp", "tier": "raw", "source": "aht20.temp",
                        "label": "Temp", "unit": "", "display": True, "plot": True, "chart_id": "c1",
                    },
                    {
                        "key": "is_warm", "tier": "computed",
                        "expr": 'def compute(sensors):\n    return sensors["aht20.temp"] > 20.0\n',
                        "label": "Warm", "unit": "bool",
                        "display": False, "plot": False,
                    },
                ],
            })
            self.assertEqual(st, 201, body)
            pg = json.loads(body)["page"]
            self.assertTrue(len(pg["charts"][0]["axes"]) >= 1)
            self.assertEqual(pg["metrics"][0]["unit"], "")
            self.assertEqual(pg["metrics"][1]["unit"], "bool")
            self.assertEqual(pg["metrics"][1]["type"], "bool")
            self.assertFalse(pg["metrics"][1]["plot"])

            st_d, body_d = req("/hub/pages/" + pid + "/data")
            self.assertEqual(st_d, 200, body_d)
            jd = json.loads(body_d)
            self.assertIn("is_warm", jd["series"])
            pts = jd["series"]["is_warm"]
            self.assertTrue(len(pts) > 0, "bool series should have points from history.db")
            self.assertIsInstance(pts[-1][1], bool)
            self.assertIsInstance(jd["latest"]["is_warm"]["value"], bool)
        finally:
            req("/hub/pages/" + pid, "DELETE")


class BoolHighlightRules(unittest.TestCase):
    def test_highlight_modal_and_migration(self):
        html = rd("page.html")
        js = rd("page.js")
        ed_js = rd("page-editor.js")
        self.assertIn('id="hlModal"', html)
        self.assertIn('id="hlNoBool"', html)
        self.assertNotIn('src="filters.js"', html)
        self.assertNotIn('src="expr.js"', html)
        self.assertIn("function computeBoolHighlightIntervals(", js)
        self.assertIn("highlights_v1_", js)
        self.assertIn('"highlights_v1_"', ed_js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
