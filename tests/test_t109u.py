#!/usr/bin/env python3
"""t109u: remove Nav order / Show in nav from Edit Page, red error highlights (fields + expression
line), rounded General/Charts inputs matching Metrics, verbatim Python errors from validate-compute."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import re
import unittest
import urllib.error
import urllib.request

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import computepy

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
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


class NavControlsRemoved(unittest.TestCase):
    def test_controls_gone(self):
        html = rd("page-editor.html")
        js = rd("page-editor.js")
        self.assertNotIn("peOrder", html)
        self.assertNotIn("peNavVisible", html)
        self.assertNotIn("Nav Order", html)
        self.assertNotIn("Show in top navigation bar", html)
        self.assertNotIn("peOrder", js)
        self.assertNotIn("peNavVisible", js)
        self.assertIn('id="peId"', html)
        self.assertIn('id="peTitle"', html)
        self.assertIn('id="peDesc"', html)

    def test_save_preserves_nav_values(self):
        pid = "t109u-nav-tmp"
        req("/hub/pages/" + pid, "DELETE")
        try:
            st, j = req("/hub/pages", "POST", {
                "id": pid, "title": "Nav Keep", "nav": {"visible": False, "order": 7},
                "charts": [{"id": "c1", "title": "Temp", "unit": "°C"}],
                "metrics": [{"key": "aht20.temp", "tier": "raw", "source": "aht20.temp", "label": "T", "unit": "°C"}],
            })
            self.assertEqual(st, 201, j)
            # what the editor now sends: the stored nav object unchanged
            page = j["page"]
            page["title"] = "Nav Keep 2"
            st, j2 = req("/hub/pages/" + pid, "PUT", page)
            self.assertEqual(st, 200, j2)
            self.assertEqual(j2["page"]["nav"], {"visible": False, "order": 7})
        finally:
            req("/hub/pages/" + pid, "DELETE")
        js = rd("page-editor.js")
        self.assertIn("visible: navIn.visible !== false", js)
        self.assertIn("(state.isNew ? 50 : 10)", js)


class RedErrorHighlights(unittest.TestCase):
    def test_css_and_js_hooks(self):
        css = (rd("page-editor.css") + rd("metrics-table.css"))   # t118u: shared table CSS
        js = rd("page-editor.js")
        html = rd("page-editor.html")
        rule = re.search(r"\.pe-err-field\{([^}]*)\}", css).group(1)
        self.assertIn("#dc2626", rule)
        self.assertIn("rgba(220,38,38,0.08)", rule)
        for fn in ["function validateEditorForm(", "function highlightServerError(", "function highlightCodeLine(",
                   "function clearCodeError(", "function positionCodeLineHighlight(", "function wireErrorClearing("]:
            self.assertIn(fn, js, fn)
        self.assertIn('markError($("peId"))', js)
        self.assertIn('markError($("peTitle"))', js)
        self.assertIn("Y min must be smaller than Y max.", js)
        self.assertIn("marked.push(markError(srcBtn));", js)
        self.assertIn('id="peComputeLineHi"', html)
        self.assertIn('id="peCodeWrap"', html)
        self.assertIn(".pe-code-hi{", css)
        self.assertIn("highlightCodeLine(res.data.lineno);", js)
        self.assertIn('ta.addEventListener("input", clearCodeError);', js)
        self.assertIn('ta.addEventListener("scroll", positionCodeLineHighlight);', js)


class RoundedInputs(unittest.TestCase):
    def test_general_and_charts_match_metrics(self):
        css = (rd("page-editor.css") + rd("metrics-table.css"))   # t118u: shared table CSS
        metrics = re.search(r"\.pe-table input\[type=\"text\"\], \.pe-table select \{([^}]*)\}", css).group(1)
        radius = re.search(r"border-radius:\s*(\d+px)", metrics).group(1)
        tail = css
        self.assertIn("border-radius: %s" % radius, re.search(r"\.pe-grid input, \.pe-full input \{([^}]*)\}", tail).group(1))
        self.assertIn("border-radius:%s" % radius, re.search(r"\.pe-chart-top input\{([^}]*)\}", tail).group(1))
        # flat section dividers kept
        self.assertIn("border-top:1px solid var(--line)", css)


class VerbatimPythonErrors(unittest.TestCase):
    def test_syntax_error_verbatim(self):
        st, j = req("/hub/pages/validate-compute", "POST", {"code": 'def compute(sensors):\n    return sensors["aht20.temp"] +\n'})
        self.assertEqual(st, 400, j)
        self.assertIn("SyntaxError: invalid syntax", j["error"])
        self.assertIn('return sensors["aht20.temp"] +', j["error"])
        self.assertIn("^", j["error"])
        self.assertEqual(j["lineno"], 2)
        self.assertIsNotNone(j["offset"])

    def test_runtime_errors_verbatim(self):
        cases = [
            ('def compute(sensors):\n    x = sensors["aht20.temp"]\n    return x / 0\n', "ZeroDivisionError: float division by zero", 3),
            ('def compute(sensors):\n    x = sensors["aht20.temp"]\n    return {}["nope"]\n', "KeyError: 'nope'", 3),
            ('def compute(sensors):\n    x = sensors["aht20.temp"]\n    return x + "a"\n', "TypeError: unsupported operand type(s) for +: 'float' and 'str'", 3),
            ('def compute(sensors):\n    x = sensors["aht20.temp"]\n    return missing_name\n', "NameError: name 'missing_name' is not defined", 3),
            ('def compute(sensors):\n    x = sensors["aht20.temp"]\n    return int("abc")\n', "ValueError: invalid literal for int()", 3),
        ]
        for code, needle, line in cases:
            st, j = req("/hub/pages/validate-compute", "POST", {"code": code})
            self.assertEqual(st, 400, (code, j))
            self.assertIn(needle, j["error"], code)
            self.assertTrue(j["error"].startswith("Line %d: " % line), j["error"])
            self.assertEqual(j["lineno"], line)
            self.assertNotIn("runtime error:", j["error"])

    def test_sandbox_violation_has_lineno(self):
        st, j = req("/hub/pages/validate-compute", "POST", {"code": 'def compute(sensors):\n    import os\n    return sensors["aht20.temp"]\n'})
        self.assertEqual(st, 400)
        self.assertIn("import is not allowed", j["error"])
        self.assertEqual(j["lineno"], 2)

    def test_valid_bool(self):
        st, j = req("/hub/pages/validate-compute", "POST", {"code": 'def compute(sensors):\n    return sensors["aht20.temp"] > -100\n'})
        self.assertEqual(st, 200, j)
        self.assertEqual(j["formatted_result"], "True")


if __name__ == "__main__":
    unittest.main(verbosity=2)

