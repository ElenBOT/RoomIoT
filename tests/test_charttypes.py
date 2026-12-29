"""Per-plot types: schema, backward compatibility and browser-side helpers."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import page_schema as ps


def rd(name):
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as f:
        return f.read()


def base():
    return copy.deepcopy(ps.default_pages()["pages"][0])


def with_chart(**kw):
    p = ps.validate_page(base())
    keys = [m["key"] for m in p["metrics"]][:2]
    c = {"id": "extra", "title": "Extra", "axes": [{"name": "A", "y_min": 5, "y_max": 9, "metrics": keys}]}
    c.update(kw)
    p["charts"].append(c)
    return p, keys


def clean(**kw):
    return ps.validate_page(with_chart(**kw)[0])["charts"][-1]


class Schema(unittest.TestCase):
    def test_defaults_keep_old_shape(self):
        for p in ps.default_pages()["pages"]:
            for c in ps.validate_page(p)["charts"]:
                self.assertEqual(set(c), {"id", "title", "axes"})
        p, k = with_chart(type="line", style={"dash": "solid", "width": 1.7, "fill": False, "opacity": 1},
                          series_style={"zz": {"width": 3}})
        p["charts"][-1]["series_style"][k[0]] = {"marker": "none"}
        self.assertEqual(set(ps.validate_page(p)["charts"][-1]), {"id", "title", "axes"})

    def test_metrics_untouched(self):
        before = ps.validate_page(base())["metrics"]
        p, _ = with_chart(type="pie", style={"agg": "time"})
        self.assertEqual(ps.validate_page(p)["metrics"], before)

    def test_roundtrip(self):
        _, k = with_chart()
        for kw in ({"style": {"dash": "dotted", "width": 3}, "series_style": {k[0]: {"dash": "solid", "marker": "cross", "fill": True}}},
                   {"type": "bar", "style": {"bucket": 3600, "agg": "max", "layout": "stack", "zero": False}},
                   {"type": "candle", "style": {"bucket": 900}},
                   {"type": "pie", "style": {"hole": 0.6, "labels": "pct", "opacity": 0.5}},
                   {"type": "text", "style": {"text": "# Hi\n{{x}}", "size": "xl", "align": "center", "color": "#AABBCC", "hide_title": True}}):
            p = ps.validate_page(with_chart(**kw)[0])
            self.assertEqual(ps.validate_page(json.loads(json.dumps(p))), p)
            self.assertIn("style", p["charts"][-1])

    def test_panels_use_one_axis(self):
        _, k = with_chart()
        c = clean(type="pie", title="Share (est)", axes=[{"metrics": [k[0]]}, {"metrics": k}])
        self.assertEqual(c["title"], "Share (est)")
        self.assertEqual([a["metrics"] for a in c["axes"]], [k])
        self.assertEqual(clean(type="pie", style={"agg": "time"})["axes"][0]["metrics"], k[:1])
        c = clean(type="text", style={"text": "a\r\nb", "color": "#AABBCC"})
        self.assertEqual(c["style"], {"text": "a\nb", "color": "#aabbcc"})
        self.assertEqual(c["axes"][0]["metrics"], [])
        self.assertIsNone(c["axes"][0]["y_min"])

    def test_clamps_and_ignores_foreign_keys(self):
        self.assertEqual(clean(style={"width": 99, "opacity": 0})["style"], {"width": 8.0, "opacity": 0.1})
        self.assertNotIn("style", clean(type="candle", style={"width": 3}))

    def test_rejects(self):
        for kw in ({"type": "radar"}, {"style": "x"}, {"style": {"dash": "wavy"}}, {"style": {"width": "abc"}},
                   {"style": {"fill": 1}}, {"type": "bar", "style": {"bucket": 7}}, {"series_style": []},
                   {"type": "text", "style": {"text": "x" * 4001}}, {"type": "text", "style": {"color": "red"}},
                   {"type": "text", "style": {"text": 5}}):
            with self.assertRaises(ps.PageError, msg=str(kw)):
                clean(**kw)


class Front(unittest.TestCase):
    def test_wiring(self):
        for page in ("page.html", "page-editor.html"):
            self.assertIn("charttypes.js", rd(page))
            self.assertIn("charttypes.css", rd(page))
        self.assertIn("charttypes-editor.js", rd("page-editor.html"))
        self.assertNotIn("innerHTML", rd("charttypes.js"))
        self.assertIsNone(re.search(r"\bstTxt\b", rd("page.js")))

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_helpers_and_defaults_match(self):
        r = subprocess.run(["node", os.path.join(ROOT, "tests", "test_charttypes.js"),
                            os.path.join(ROOT, "static", "charttypes.js")], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, TZ="Asia/Taipei"))
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        self.assertEqual(tuple(js["BUCKETS"]), ps.CHART_BUCKETS)
        self.assertEqual(set(js["DEFAULTS"]), set(ps.CHART_TYPES))
        for t, spec in ps.CHART_TYPES.items():
            for key, (dflt, *_rest) in spec.items():
                self.assertEqual(js["DEFAULTS"][t][key], dflt, (t, key))


if __name__ == "__main__":
    unittest.main()
