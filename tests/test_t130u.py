"""t130u: ENS160 waits for the same-cycle AHT21 sample; flatter, one-line Settings rows with a
"Show" checkbox label; Download readings left Settings for a per-page Download menu
(whole page / one chart / one axis) backed by /hub/pages/<id>/export?chart=&axis=."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import csv
import io
import json
import os
import re
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
sys.path.insert(0, str(ROOT))
BASE = "http://127.0.0.1:8080"


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def get(path, method="GET"):
    req = urllib.request.Request(BASE + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def csv_cols(text):
    return next(csv.reader(io.StringIO(text)))


class TestT130uEns160(unittest.TestCase):
    def test_plugin_waits_for_same_cycle_aht21(self):
        src = (ROOT / "drivers" / "ens160" / "driver.c").read_text(encoding="utf-8")
        self.assertIn("AHT_WAIT_MS", src)
        self.assertIn("sleep_ms(AHT_POLL_MS)", src)
        self.assertIn("now_s() - ts < fresh_s", src)
        self.assertIn("feed_compensation();", src)
        built = ROOT / "data" / "sensord" / "build" / "ens160" / "current" / "plugin.c"
        if built.exists():
            self.assertIn("AHT_WAIT_MS", built.read_text(encoding="utf-8"), "running build lacks the t130u wait")

    def test_wait_is_bounded(self):
        src = (ROOT / "drivers" / "ens160" / "driver.c").read_text(encoding="utf-8")
        m = re.search(r"#define AHT_WAIT_MS (\d+)", src)
        self.assertTrue(m)
        self.assertLessEqual(int(m.group(1)), 5000)      # well below the 10 s acquire timeout
        self.assertIn("timeout: last AHT21 value", src)



if __name__ == "__main__":
    unittest.main()
