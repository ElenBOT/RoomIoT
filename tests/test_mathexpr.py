"""t92u: mathexpr (safe formulas) — valid formulas and rejected unsafe input. Run: python3 tests/test_mathexpr.py"""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "roomiot"))
import mathexpr as M  # noqa: E402


class T(unittest.TestCase):
    def test_valid(self):
        v = {"temp": 30.0, "hum": 60.0}
        self.assertAlmostEqual(M.evaluate("apparent_temp(temp, hum)", v), 34.3729, places=3)
        self.assertEqual(M.evaluate("round(dew_point(temp, hum), 1)", v), 21.4)
        self.assertAlmostEqual(M.evaluate("magnus_rh(hum, 35.12, 29.68)", {"hum": 46.01}), 62.544, places=2)
        self.assertEqual(M.evaluate("clamp(x, 0, 10) + min(1, 2, 3) - max(1, 5) + abs(-2) + sqrt(4)", {"x": 42}), 10)
        self.assertEqual(M.evaluate("round(2.5) + round(-2.5)", {}), 0)       # half away from zero (same as derive.js)
        self.assertEqual(M.evaluate("-(temp - 1.5) * 2 / 4", v), -14.25)
        self.assertAlmostEqual(M.evaluate("exp(log(temp))", v), 30.0)
        self.assertEqual(M.compile_expr("dew_point(temp, hum) - temp", ["temp", "hum"]).names, ["temp", "hum"])

    def test_no_value(self):
        self.assertIsNone(M.evaluate("temp / 0", {"temp": 1}))
        self.assertIsNone(M.evaluate("log(-1)", {}))
        self.assertIsNone(M.evaluate("sqrt(0 - 4)", {}))
        self.assertIsNone(M.evaluate("temp + 1", {"temp": None}))
        self.assertIsNone(M.evaluate("temp + 1", {}))
        self.assertIsNone(M.evaluate("exp(1000)", {}))

    def test_rejects_unsafe(self):
        bad = ["__import__('os').system('id')", "temp.__class__", "(1).real", "temp.real", "[1][0]", "temp[0]",
               "{'a': 1}", "lambda: 1", "x if 1 else 2", "'abc'", "temp ** 2", "temp // 2", "temp % 2", "temp < 1",
               "not temp", "open('/etc/passwd')", "eval('1')", "getattr(temp, 'x')", "round(temp, ndigits=1)",
               "min(*[1, 2])", "[x for x in (1,)]", "True + 1", "foo(1)", "round", "x := 1", "", "  ", "a" * 300]
        for src in bad:
            with self.assertRaises(M.ExprError, msg=src):
                M.compile_expr(src, ["temp", "hum", "x"])

    def test_allowed_names(self):
        with self.assertRaises(M.ExprError):
            M.compile_expr("lux * 2", ["temp", "hum"])
        with self.assertRaises(M.ExprError):
            M.compile_expr("round(temp, 1, 2)", ["temp"])

    def test_page_refs(self):
        self.assertEqual(M.page_refs("aht21.temp - temp"), ["aht21.temp", "temp"])
        self.assertEqual(M.page_refs("dew_point(aht21.temp, aht21.hum) - dew_point(temp, hum)"),
                         ["aht21.temp", "aht21.hum", "temp", "hum"])
        self.assertEqual(M.page_refs("temp-aht21.temp"), ["temp", "aht21.temp"])
        for bad in ["3", "aht21.temp.x", "aht21.__class__", "foo(aht21.temp)"]:
            with self.assertRaises(M.ExprError, msg=bad):
                M.page_refs(bad)


if __name__ == "__main__":
    unittest.main()
