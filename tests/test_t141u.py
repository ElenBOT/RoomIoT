"""t141u: rollups (5m/1h/6h), 730d retention, computed materialization + recompute,
sensor order + export, Overview removed -> Home redirects, delete APIs still blocked."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sqlite3
import tempfile
import time
import unittest
import urllib.error
import urllib.request

import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
import server as devserver
import drivers
import pages
import rollups
import sensorpipe


class TestRollupsAndRetention(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dbp = os.path.join(self.tmp.name, "history.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_retention_730_days(self):
        self.assertEqual(sensorpipe.HISTORY_DAYS, 730)
        self.assertEqual(rollups.HISTORY_DAYS, 730)
        now = 1800000000
        old_ts = now - 731 * 86400
        keep_ts = now - 700 * 86400
        with sqlite3.connect(self.dbp) as db:
            rollups.ensure_tables(db)
            db.execute("INSERT INTO readings VALUES (?, 'aht20.temp', 20.0)", (old_ts,))
            db.execute("INSERT INTO readings VALUES (?, 'aht20.temp', 25.0)", (keep_ts,))
            db.execute("INSERT INTO computed_readings VALUES (?, 'page:p.m', 1.0)", (old_ts,))
            db.execute("INSERT INTO computed_readings VALUES (?, 'page:p.m', 2.0)", (keep_ts,))
            rollups.rebuild_rollups_for_ref(db, "aht20.temp")
            rollups.prune_old(db, now_ts=now, days=730)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM computed_readings").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rollups_5m").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rollups_1h").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rollups_6h").fetchone()[0], 1)

    def test_tier_selection(self):
        t0 = 1700000000
        self.assertEqual(rollups.choose_tier(t0, t0 + 86400, 1000), (None, None))           # 1d -> raw
        self.assertEqual(rollups.choose_tier(t0, t0 + 7 * 86400, 1000), (300, "rollups_5m"))
        self.assertEqual(rollups.choose_tier(t0, t0 + 30 * 86400, 1000), (300, "rollups_5m"))
        self.assertEqual(rollups.choose_tier(t0, t0 + 180 * 86400, 1000), (3600, "rollups_1h"))
        self.assertEqual(rollups.choose_tier(t0, t0 + 365 * 86400, 1000), (21600, "rollups_6h"))
        self.assertEqual(rollups.choose_tier(t0, t0 + 730 * 86400, 1000), (21600, "rollups_6h"))

    def test_rollup_accuracy_incremental_and_rebuild(self):
        base = 1700000000 - (1700000000 % 21600)
        vals = [20.0 + (i % 10) * 0.5 for i in range(60)]  # 1 hour of 60s samples
        with sqlite3.connect(self.dbp) as db:
            rollups.ensure_tables(db)
            for i, v in enumerate(vals):
                ts = base + i * 60
                db.execute("INSERT OR REPLACE INTO readings VALUES (?, 'aht20.temp', ?)", (ts, v))
                rollups.on_new_samples(db, [(ts, "aht20.temp", v)], [], pages_list=[])
            r5 = db.execute("SELECT bucket, avg, min, max, count FROM rollups_5m WHERE ref='aht20.temp' ORDER BY bucket").fetchall()
            r1h = db.execute("SELECT bucket, avg, min, max, count FROM rollups_1h WHERE ref='aht20.temp'").fetchone()
            r6h = db.execute("SELECT bucket, avg, min, max, count FROM rollups_6h WHERE ref='aht20.temp'").fetchone()
            self.assertEqual(len(r5), 12)
            self.assertAlmostEqual(r1h[1], sum(vals) / len(vals), places=6)
            self.assertAlmostEqual(r1h[2], min(vals), places=6)
            self.assertAlmostEqual(r1h[3], max(vals), places=6)
            self.assertEqual(r1h[4], 60)
            self.assertAlmostEqual(r6h[1], sum(vals) / len(vals), places=6)
            self.assertEqual(r6h[4], 60)

            # Rebuild produces identical numbers
            rollups.rebuild_rollups_for_ref(db, "aht20.temp")
            r1h_b = db.execute("SELECT bucket, avg, min, max, count FROM rollups_1h WHERE ref='aht20.temp'").fetchone()
            self.assertAlmostEqual(r1h_b[1], r1h[1], places=6)
            self.assertEqual(r1h_b[4], 60)

    def test_computed_materialization_and_recompute(self):
        base = 1700000000 - (1700000000 % 3600)
        page = {
            "id": "test_p",
            "title": "Test",
            "metrics": [
                {"key": "t1", "tier": "raw", "source": "aht20.temp", "type": "number", "digits": 1},
                {"key": "t2", "tier": "raw", "source": "aht21.temp", "type": "number", "digits": 1},
                {"key": "diff", "tier": "computed", "expr": "aht21.temp - aht20.temp", "type": "number", "digits": 2},
            ],
            "charts": [],
            "layouts": [],
        }
        with sqlite3.connect(self.dbp) as db:
            rollups.ensure_tables(db)
            for i in range(20):
                ts = base + i * 60
                rows = [(ts, "aht20.temp", 20.0 + i * 0.1), (ts, "aht21.temp", 21.5 + i * 0.1)]
                db.executemany("INSERT OR REPLACE INTO readings VALUES (?, ?, ?)", rows)
                rollups.on_new_samples(db, rows, [], pages_list=[page])
            db.commit()
            cnt = db.execute("SELECT COUNT(*) FROM computed_readings WHERE ref='page:test_p.diff'").fetchone()[0]
            self.assertEqual(cnt, 20)
            avg_v = db.execute("SELECT AVG(value) FROM computed_readings WHERE ref='page:test_p.diff'").fetchone()[0]
            self.assertAlmostEqual(avg_v, 1.5, places=5)

            # Change formula and recompute
            page["metrics"][2]["expr"] = "(aht21.temp - aht20.temp) * 2"
            w = rollups.recompute_computed_metric(db, "test_p", page["metrics"][2], intervals_map={"aht20": 60, "aht21": 60})
            self.assertEqual(w, 20)
            avg_v2 = db.execute("SELECT AVG(value) FROM computed_readings WHERE ref='page:test_p.diff'").fetchone()[0]
            self.assertAlmostEqual(avg_v2, 3.0, places=5)

        # query_page_data reads materialized computed metric
        res = pages.query_page_data(page, frm=base, to=base + 1200, max_pts=1000, db_path=self.dbp)
        self.assertEqual(len(res["series"]["diff"]), 20)
        self.assertAlmostEqual(res["stats"]["diff"]["avg"], 3.0, places=2)

    def test_sensor_export_csv_and_txt(self):
        base = 1700000000
        with sqlite3.connect(self.dbp) as db:
            rollups.ensure_tables(db)
            db.execute("INSERT INTO readings VALUES (?, 'aht20.temp', 24.5)", (base,))
            db.execute("INSERT INTO readings VALUES (?, 'aht20.hum', 55.2)", (base,))
            db.execute("INSERT INTO readings VALUES (?, 'aht20.feels_like', 25.1)", (base,))
        eff = drivers.effective("aht20")
        csv_out = pages.export_sensor_csv(eff, frm=base - 60, to=base + 60, keys=["temp", "feels_like"], db_path=self.dbp)
        self.assertIn("ts,time_taipei,temp,feels_like", csv_out)
        self.assertIn("24.5,25.1", csv_out)
        txt_out = pages.export_sensor_txt(eff, frm=base - 60, to=base + 60, keys=["temp"], db_path=self.dbp)
        self.assertIn("time_taipei", txt_out)
        self.assertIn("24.5", txt_out)

    def test_overview_removed_from_nav(self):
        hrefs = [h for h, _ in devserver.top_nav_items()]
        self.assertNotIn("overview.html", hrefs)
        self.assertIn("home.html", hrefs)


class TestLiveHttpEndpoints(unittest.TestCase):
    BASE = "http://127.0.0.1:8080"

    def _req(self, path, method="GET"):
        req = urllib.request.Request(self.BASE + path, method=method)
        class NoRedir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        op = urllib.request.build_opener(NoRedir)
        try:
            with op.open(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode("utf-8", errors="replace")

    def test_overview_and_settings_redirect_to_home(self):
        for p in ("/overview.html", "/settings.html"):
            st, hdrs, _ = self._req(p)
            self.assertEqual(st, 302)
            self.assertEqual(hdrs.get("Location"), "/home.html")

    def test_delete_apis_still_blocked(self):
        st_post, _, _ = self._req("/api/delete", method="POST")
        st_get, _, _ = self._req("/api/delete", method="GET")
        self.assertEqual(st_post, 405)
        self.assertEqual(st_get, 403)

    def test_sensor_export_endpoint(self):
        st, hdrs, body = self._req("/hub/drivers/aht20/export?from=0&to=1&keys=temp&format=csv")
        self.assertEqual(st, 200)
        self.assertIn("text/csv", hdrs.get("Content-Type", ""))
        self.assertTrue(body.startswith("ts,time_taipei,temp"))


if __name__ == "__main__":
    unittest.main()
