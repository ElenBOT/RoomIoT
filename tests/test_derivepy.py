"""t93u: derivepy - def derive(raw) -> dict, restricted Python. Run: python3 tests/test_derivepy.py"""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "roomiot"))
import derivepy as D  # noqa: E402

RAW = {"temp": 30.48, "hum": 59.58}


class T(unittest.TestCase):
    def test_numbers_and_strings(self):
        code = ('def derive(raw):\n'
                '    fl = apparent_temp(raw["temp"], raw["hum"])\n'
                '    return {"feels_like": round(fl, 2), "dew": round(dew_point(raw["temp"], raw["hum"]), 1),\n'
                '            "comfort": "Hot" if fl > 30 else "OK", "k": round(math.sqrt(16)), "c": clamp(150, 0, 100)}\n')
        out = D.run(code, RAW)
        self.assertEqual(out["comfort"], "Hot")
        self.assertEqual((out["k"], out["c"]), (4, 100))
        self.assertTrue(34 < out["feels_like"] < 36, out)

    def test_inline_formula_default(self):
        import drivers as DR
        for sid in ("aht20", "aht21"):
            src = DR.effective(sid)["derived_py"]
            self.assertIn("math.exp", src)
            out = DR.run_default(sid, src, RAW, list(RAW), DR.manifest(sid).get('derived_meta'))   # t118u: single-value default
            t, rh = RAW["temp"], RAW["hum"]
            import math
            e = rh / 100 * 6.105 * math.exp(17.27 * t / (237.7 + t))
            self.assertEqual(out, {"feels_like": round(t + 0.33 * e - 4.0, 2)})
            self.assertEqual(D.run(src, {"temp": None, "hum": 50}), {})
            self.assertEqual(D.run(src, {"temp": 20, "hum": None}), {})

    def test_missing_inputs_are_none_not_errors(self):
        out = D.run('def derive(raw):\n    return {"feels_like": round(apparent_temp(raw["temp"], raw["hum"]), 2)}\n', {"temp": None, "hum": 50})
        self.assertEqual(out, {"feels_like": None})

    def test_blocked(self):
        for code in ('import os\ndef derive(raw): return {}', 'def derive(raw): return {"a": __import__("os")}',
                     'def derive(raw): return {"a": open("/etc/passwd")}', 'def derive(raw): return {"a": eval("1")}',
                     'def derive(raw): return {"a": exec("1")}', 'def derive(raw): return {"a": raw.__class__}',
                     'def derive(raw): return {"a": getattr(raw, "get")}', 'def derive(raw): return {"a": math.__dict__}',
                     'def derive(raw):\n    while True: pass', 'def derive(raw): return {"a": 2 ** 1000}',
                     'def derive(raw): return {"a": "x" * 100000}', 'def derive(raw): return {"a": type(raw)}',
                     'def derive(raw):\n    global x\n    return {}', 'def derive(raw): return {"a": (lambda: 1)()}',
                     'class X: pass\ndef derive(raw): return {}', 'def derive(raw, b): return {}', 'x = open\ndef derive(raw): return {}'):
            with self.assertRaises(D.DeriveError, msg=code):
                D.run(code, RAW)

    def test_runaway_loop_is_stopped(self):
        with self.assertRaises(D.DeriveError) as c:
            D.run('def derive(raw):\n    n = 0\n    for i in range(10000000):\n        n += i\n    return {"n": n}\n', RAW)
        self.assertIn("too many steps", str(c.exception))

    def test_output_rules_and_line_numbers(self):
        for code, msg in (('def derive(raw): return [1]', "must return a dict"), ('def derive(raw): return {"temp": 1}', "raw reading"),
                          ('def derive(raw): return {"Bad Key": 1}', "a-z"), ('def derive(raw): return {"a": [1]}', "number, a string"),
                          ('def derive(raw): return {"a": "x\\ny"}', "one line"),
                          ('def derive(raw):\n    a = 1\n    return {"x": a / 0}', "line 3: ZeroDivisionError")):
            with self.assertRaises(D.DeriveError, msg=code) as c:
                D.run(code, RAW)
            self.assertIn(msg, str(c.exception))
        self.assertEqual(D.run('def derive(raw): return {"x": float("inf"), "ok": True}', RAW), {"x": None, "ok": 1})


if __name__ == "__main__":
    unittest.main()
