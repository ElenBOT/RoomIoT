#!/usr/bin/env python3
"""Unit & integration tests for the Unified Custom Page Framework (t99u)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sqlite3
import tempfile
import unittest

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import detectors
import pages


class PageFrameworkTests(unittest.TestCase):
    def test_default_pages_and_aht20_only(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "pages.json")
            plist = pages.load_all(fp)
            ids = [p["id"] for p in plist]
            self.assertEqual(ids, ["temp-humidity", "air-quality", "light", "aht21-combo"])

            th = pages.get_page("temp-humidity", fp)
            self.assertEqual(len(th["charts"]), 3)
            self.assertEqual([c["id"] for c in th["charts"]], ["temp", "hum", "merged"])
            for m in th["metrics"]:
                self.assertTrue(m["source"].startswith("aht20."), "temp-humidity must use ONLY aht20")
            fl = next(m for m in th["metrics"] if m["key"] == "feels_like")
            self.assertFalse(fl["display"])
            self.assertFalse(fl["plot"])
            self.assertTrue(fl["user_decided_display"])
            self.assertTrue(fl["user_decided_plot"])
            self.assertIn("feels_like", th["charts"][0]["axes"][0]["metrics"])
            self.assertIn("ac_on", th["detectors"])

    def test_visibility_normalization(self):
        p = pages.validate_page({
            "id": "norm-test",
            "title": "Norm Test",
            "charts": [{"id": "c1", "title": "Chart 1"}],
            "metrics": [
                {
                    "key": "aht20.temp", "tier": "raw", "source": "aht20.temp",
                    "display": True, "user_decided_display": True,
                    "plot": True, "user_decided_plot": True, "chart_id": "c1",
                },
                {
                    "key": "aht20.feels_like", "tier": "derived", "source": "aht20.feels_like",
                    "display": False, "user_decided_display": True,
                    "plot": False, "user_decided_plot": True, "chart_id": "c1",
                },
            ],
        })
        m0, m1 = p["metrics"]
        self.assertFalse(m0["user_decided_display"])
        self.assertFalse(m0["user_decided_plot"])
        self.assertTrue(m1["user_decided_display"])
        self.assertTrue(m1["user_decided_plot"])

    def test_reactive_computed_with_staleness_protection(self):
        # Sensor A updates at t=1000, 1060, 1500; Sensor B updates at t=1020, 1080
        # Intervals both 60s -> max_skew = max(180, 120) = 180s
        # At t=1000: B missing -> skipped
        # At t=1020: A@1000 (age 20), B@1020 (age 0), skew=20 <= 180 -> 30 - 20 = 10
        # At t=1060: A@1060 (age 0), B@1020 (age 40), skew=40 <= 180 -> 32 - 20 = 12 (reactive!)
        # At t=1080: A@1060 (age 20), B@1080 (age 0), skew=20 <= 180 -> 32 - 21 = 11 (reactive!)
        # At t=1500: A@1500 (age 0), B@1080 (age 420 > 180) -> skipped (stale!)
        ref_map = {
            "aht21.temp": [[1000, 30.0], [1060, 32.0], [1500, 35.0]],
            "aht20.temp": [[1020, 20.0], [1080, 21.0]],
        }
        out = pages.compute_reactive_series("aht21.temp - aht20.temp", ref_map, {"aht21": 60, "aht20": 60})
        self.assertEqual(out, [[1020, 10.0], [1060, 12.0], [1080, 11.0]])

    def test_page_crud_and_3tier_query_from_sqlite(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "pages.json")
            dbp = os.path.join(td, "history.db")
            conn = sqlite3.connect(dbp)
            conn.execute("CREATE TABLE readings (ts INTEGER, ref TEXT, value REAL)")
            conn.execute("CREATE TABLE readings_text (ts INTEGER, ref TEXT, text TEXT)")
            conn.executemany("INSERT INTO readings VALUES (?, ?, ?)", [
                (1000, "aht20.temp", 24.0), (1060, "aht20.temp", 25.0),
                (1000, "aht21.temp", 30.0), (1060, "aht21.temp", 31.5),
            ])
            conn.execute("INSERT INTO readings_text VALUES (1060, 'ens160.air_quality', 'Good')")
            conn.commit()
            conn.close()

            created = pages.upsert_page({
                "id": "custom-room",
                "title": "Custom Room",
                "charts": [{"id": "c1", "title": "Temps"}],
                "metrics": [
                    {"key": "aht20.temp", "tier": "raw", "source": "aht20.temp", "display": True, "plot": True, "chart_id": "c1"},
                    {"key": "ens160.air_quality", "tier": "derived", "source": "ens160.air_quality", "type": "text", "display": True, "plot": False},
                    {"key": "diff", "tier": "computed", "expr": "aht21.temp - aht20.temp", "display": True, "plot": True, "chart_id": "c1"},
                ],
            }, filepath=fp, create_only=True)
            self.assertEqual(created["id"], "custom-room")

            data = pages.query_page_data(created, frm=900, to=1200, db_path=dbp)
            self.assertEqual(len(data["series"]["temp"]), 2)
            self.assertEqual(data["latest"]["air_quality"]["value"], "Good")
            self.assertEqual(data["series"]["diff"], [[1000, 6.0], [1060, 6.5]])

            pages.delete_page("custom-room", filepath=fp)
            self.assertIsNone(pages.get_page("custom-room", filepath=fp))

    def test_detector_sandbox_upload_and_ac_on(self):
        with tempfile.TemporaryDirectory() as td:
            # Built-in ac_on auto-seeded
            dets = detectors.list_detectors(dirpath=td)
            self.assertIn("ac_on", [d["id"] for d in dets])

            # t120u: built-in ac_on runs ac_detect.py v3, so use the real AC
            # fixture (2026-09-13 evening) instead of a 13-point synthetic spell.
            import json
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "real_ac_20260913.json")) as f:
                rows = json.load(f)
            pts = [[r[0], r[1]] for r in rows]
            res = detectors.run_detector("ac_on", {"series": {"aht20.temp": pts, "aht20.hum": [[r[0], r[2]] for r in rows]}}, dirpath=td)
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["count"], 1)

            # Upload valid custom detector
            custom_code = (
                "META = {'name': 'High Temp Alert', 'description': 'Finds > 27C'}\n"
                "def detect(data, params=None):\n"
                "    pts = data.get('series', {}).get('aht20.temp', [])\n"
                "    hot = [p[0] for p in pts if p[1] > 27.0]\n"
                "    if not hot: return {'intervals': [], 'summary': 'None'}\n"
                "    return {'intervals': [{'start': hot[0], 'end': hot[-1], 'label': 'Hot'}], 'summary': '1 hot spell'}\n"
            )
            saved = detectors.save_detector(custom_code, filename="high_temp.py", dirpath=td)
            self.assertEqual(saved["id"], "high_temp")
            r2 = detectors.run_detector("high_temp", {"series": {"aht20.temp": pts}}, dirpath=td)
            self.assertEqual(r2["count"], 1)

            # Reject unsafe imports & builtins
            for bad in [
                "import os\ndef detect(data, params=None): return {'intervals': []}",
                "def detect(data, params=None): return eval('1+1')",
                "def detect(data, params=None): return open('/etc/passwd')",
                "def detect(data, params=None): return data.__class__",
            ]:
                with self.assertRaises(detectors.DetectorError):
                    detectors.check_code(bad)

            # Built-in cannot be deleted; custom can
            with self.assertRaises(detectors.DetectorError):
                detectors.delete_detector("ac_on", dirpath=td)
            self.assertTrue(detectors.delete_detector("high_temp", dirpath=td))


if __name__ == "__main__":
    unittest.main()
