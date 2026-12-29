#!/usr/bin/env python3
from __future__ import annotations
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "roomiot"))
from ctl.ir import BRANDS, BRAND_ORDER, clamp_state, get_brand, get_sender, list_brands, summarize

class BrandTests(unittest.TestCase):
    def test_catalog_complete(self):
        self.assertEqual(set(BRANDS), set(BRAND_ORDER))
        self.assertIn("heran", BRANDS)
        self.assertIn("daikin", BRANDS)
        self.assertIn("kolin", BRANDS)
        self.assertIn("sampo", BRANDS)
        self.assertIn("tatung", BRANDS)
        for b in list_brands():
            self.assertGreaterEqual(b["temp_max"], b["temp_min"])
            self.assertIn("cool", b["modes"])
            self.assertTrue(b["protocol"])

    def test_clamp_temp_and_unknown_mode(self):
        st = clamp_state("daikin", {"power": "on", "mode": "turbo", "set": 10, "fan": "super"})
        self.assertEqual(st["set"], 18)  # daikin min 18
        self.assertEqual(st["mode"], "cool")
        self.assertEqual(st["fan"], "auto")
        st2 = clamp_state("daikin", {"set": 40})
        self.assertEqual(st2["set"], 32)

    def test_unknown_brand(self):
        with self.assertRaises(KeyError):
            get_brand("no-such")

    def test_dry_run_sender_no_gpio(self):
        s = get_sender()
        self.assertTrue(s.dry_run)
        r = s.send("panasonic", {"power": "on", "mode": "cool", "set": 26, "fan": "low"})
        self.assertTrue(r["ok"] and r["dry_run"])
        self.assertEqual(r["protocol"], "PANASONIC_AC")
        self.assertIn("POWER=ON", r["summary"])
        self.assertIn("TEMP=26", r["summary"])
        self.assertIn("GPIO", r["timing_hint"].upper() or "gpio")

    def test_summarize(self):
        s = summarize("lg", {"power": "off", "mode": "fan", "set": 24, "fan": "high",
                             "swing": "on", "sleep": "off"})
        self.assertIn("LG", s)
        self.assertIn("POWER=OFF", s)
        self.assertIn("FAN=HIGH", s)

if __name__ == "__main__":
    unittest.main()
