"""t126u: page /data and ac_on were slow because computepy installed sys.settrace
for every compute() call (a per-line Python callback for every thread), and legacy
math expressions were evaluated by a recursive AST interpreter.

These tests pin the fix: no trace hook is installed while computed metrics run,
runaway loops are still stopped by the execution budget, results are unchanged,
and the reactive evaluation stays fast (linear) on long series."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import math
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "roomiot"))

import computepy  # noqa: E402
import mathexpr  # noqa: E402
import pages  # noqa: E402


class NoTraceHookTest(unittest.TestCase):
    def test_compute_does_not_install_trace(self):
        seen = []
        fn, refs = computepy.compile_compute('def compute(sensors):\n    return sensors["a.b"] * 2')
        # probe from outside: a trace hook installed by computepy would replace ours while fn runs.
        def probe(frame, event, arg):
            seen.append(event)
            return probe
        old = sys.gettrace()
        sys.settrace(probe)
        try:
            before = sys.gettrace()
            out = fn({"a.b": 3})
            after = sys.gettrace()
        finally:
            sys.settrace(old)
        self.assertEqual(out, 6.0)
        self.assertIs(before, probe)
        self.assertIs(after, probe, "compute() must not swap the thread trace function")

    def test_source_has_no_settrace(self):
        with open(os.path.join(os.path.dirname(HERE), "roomiot", "computepy.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("sys.settrace(", src)


class BudgetTest(unittest.TestCase):
    def _run(self, code):
        fn, _ = computepy.compile_compute(code)
        t = time.perf_counter()
        try:
            return fn({"a.b": 1.0}), time.perf_counter() - t
        except computepy.ComputeError as e:
            return e, time.perf_counter() - t

    def test_runaway_for_loop_stopped(self):
        r, dt = self._run("def compute(sensors):\n    n = 0\n    for i in range(10**8):\n        n += i\n    return n")
        self.assertIsInstance(r, computepy.ComputeError)
        self.assertIn("exceeded execution limit", str(r))
        self.assertLess(dt, 5.0)

    def test_runaway_comprehension_stopped(self):
        r, dt = self._run("def compute(sensors):\n    return sum([i for i in range(10**8)])")
        self.assertIsInstance(r, computepy.ComputeError)
        self.assertIn("exceeded execution limit", str(r))

    def test_runaway_recursion_stopped(self):
        r, dt = self._run("def f(x):\n    return f(x)\ndef compute(sensors):\n    return f(sensors['a.b'])")
        self.assertIsInstance(r, computepy.ComputeError)

    def test_normal_loops_still_work(self):
        r, _ = self._run("def g(s):\n    return s * 2\ndef compute(sensors):\n"
                         "    xs = [g(i) for i in range(4) if i > 0]\n    t = 0\n"
                         "    for x in xs:\n        t += x\n    return t + sensors['a.b']")
        self.assertEqual(r, 13.0)

    def test_error_line_preserved(self):
        fn, _ = computepy.compile_compute("def compute(sensors):\n    x = 1\n    return x / 0 + sensors['a.b']")
        with self.assertRaises(computepy.ComputeError) as c:
            fn({"a.b": 1})
        self.assertEqual(c.exception.line, 3)


class MathExprFastPathTest(unittest.TestCase):
    CASES = ["a - b", "round(a * 2, 1)", "apparent_temp(a, b)", "min(a, b, 3)", "-a + +b",
             "a / (b - b)", "clamp(a, 0, 1)", "log(a - 100)", "sqrt(a)", "dew_point(a, b)", "abs(a - b) * 1.5"]

    @staticmethod
    def _ref(e, vals):
        try:
            v = e._ev(e.tree.body, vals)
        except (ZeroDivisionError, ValueError, OverflowError, TypeError):
            return None
        if v is None or not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            return None
        return float(v)

    def test_same_results_as_interpreter(self):
        vals_list = [{"a": 23.456, "b": 55.0}, {"a": -3.0, "b": 0.0}, {"a": None, "b": 1.0},
                     {"a": True, "b": 2.0}, {"a": float("nan"), "b": 3.0}, {"a": 150.0, "b": 0.0}, {}]
        for c in self.CASES:
            e = mathexpr.compile_expr(c)
            self.assertIsNot(e._compile_fast(), False, c)
            for vals in vals_list:
                self.assertEqual(e.eval(dict(vals)), self._ref(e, vals), (c, vals))


class ReactivePerformanceTest(unittest.TestCase):
    def test_long_series_is_fast_and_linear(self):
        expr = 'def compute(sensors):\n    return sensors["a.x"] >= 31.5'
        def series(n):
            a = [[1000 + 60 * i, 20.0 + (i % 50) / 4.0] for i in range(n)]
            b = [[1000 + 60 * i + 1, 25.0 + (i % 30) / 3.0] for i in range(n)]
            return {"a.x": a, "a.y": b}
        iv = {"a": 60}
        pages.compute_reactive_series(expr, series(100), iv)  # warm
        t = time.perf_counter()
        out1 = pages.compute_reactive_series(expr, series(10000), iv)
        d1 = time.perf_counter() - t
        t = time.perf_counter()
        out2 = pages.compute_reactive_series(expr, series(20000), iv)
        d2 = time.perf_counter() - t
        self.assertEqual(len(out1), 10000)
        self.assertEqual(len(out2), 20000)
        # semantics: union of timestamps, latest value <= t from each ref
        self.assertEqual(out1[0], [1000, False])
        # generous bounds for the slow board / a loaded CI box; the old settrace path
        # needed ~4 s for ~10k points on the board, the fixed path ~0.2 s.
        self.assertLess(d1, 3.0, "10k-point reactive compute took %.2fs" % d1)
        self.assertLess(d2, max(0.05, d1) * 3.5, "scaling looks super-linear: %.2fs -> %.2fs" % (d1, d2))

    def test_legacy_expression_series_fast(self):
        a = [[1000 + 60 * i, 20.0 + (i % 50) / 4.0] for i in range(10000)]
        b = [[1000 + 60 * i, 25.0 + (i % 30) / 3.0] for i in range(10000)]
        t = time.perf_counter()
        out = pages.compute_reactive_series("a.x - a.y", {"a.x": a, "a.y": b}, {"a": 60})
        dt = time.perf_counter() - t
        self.assertEqual(len(out), 10000)
        self.assertAlmostEqual(out[5][1], round(a[5][1] - b[5][1], 10), places=9)
        self.assertLess(dt, 3.0, "legacy expression series took %.2fs" % dt)


if __name__ == "__main__":
    unittest.main()
