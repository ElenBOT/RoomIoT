"""t45u: runs tests/test_filters.js with node (skipped where node is absent)."""
import shutil, subprocess, unittest
from pathlib import Path

class FiltersJs(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_filters_js(self):
        here = Path(__file__).resolve().parent
        r = subprocess.run(["node", str(here / "test_filters.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("filter tests passed", r.stdout)

if __name__ == "__main__":
    unittest.main()


class ExprJs(unittest.TestCase):
    """t49u: runs tests/test_expr.js (expression parser/interpreter + migration)."""
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_expr_js(self):
        here = Path(__file__).resolve().parent
        r = subprocess.run(["node", str(here / "test_expr.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("expr tests passed", r.stdout)
