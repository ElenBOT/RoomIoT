"""Unit tests for NTP/wall-clock scheduled computed metrics."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import db as _db
import page_schema
import rollups

TAIPEI = timezone(timedelta(hours=8))


def _ts_taipei(y, m, d, hh, mm=0, ss=0):
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=TAIPEI).timestamp())


def _base_page(metrics):
    return {
        "id": "sched_test",
        "title": "Schedule Test",
        "icon": "T",
        "description": "",
        "nav": {"visible": True, "order": 10},
        "metrics": metrics,
        "charts": [],
        "layouts": [],
        "default_layout": "",
        "detectors": [],
        "highlights": [],
    }


def _mem_db():
    conn = sqlite3.connect(":memory:")
    _db.migrate_history_db(conn)
    return conn


class TestScheduleSchema(unittest.TestCase):
    def test_defaults_to_on_change(self):
        self.assertEqual(page_schema.normalize_schedule(None), {"mode": "on_change"})
        self.assertEqual(page_schema.normalize_schedule({}), {"mode": "on_change"})
        self.assertEqual(page_schema.normalize_schedule({"mode": "on_change"}), {"mode": "on_change"})

    def test_interval_valid_and_invalid(self):
        self.assertEqual(
            page_schema.normalize_schedule({"mode": "interval", "interval_s": 60}),
            {"mode": "interval", "interval_s": 60},
        )
        self.assertEqual(
            page_schema.normalize_schedule({"mode": "interval", "interval_s": "300"}),
            {"mode": "interval", "interval_s": 300},
        )
        for bad in (
            {"mode": "interval", "interval_s": 0},
            {"mode": "interval", "interval_s": 5},
            {"mode": "interval", "interval_s": -60},
            {"mode": "interval", "interval_s": True},
            {"mode": "interval", "interval_s": 12.5},
            {"mode": "interval"},
        ):
            with self.assertRaises(page_schema.PageError):
                page_schema.normalize_schedule(bad, "m1")

    def test_daily_multi_time_2400_dedup_sort(self):
        res = page_schema.normalize_schedule(
            {"mode": "daily", "times": ["18:00", "6:00", "24:00", "12:00", "00:00", "06:00"]}
        )
        self.assertEqual(res, {"mode": "daily", "times": ["00:00", "06:00", "12:00", "18:00"]})

    def test_daily_invalid_rejected(self):
        for bad in (
            {"mode": "daily", "times": []},
            {"mode": "daily", "times": ["25:00"]},
            {"mode": "daily", "times": ["24:01"]},
            {"mode": "daily", "times": ["12:60"]},
            {"mode": "daily", "times": ["noon"]},
            {"mode": "daily", "times": [400]},
            {"mode": "unknown"},
            "daily",
        ):
            with self.assertRaises(page_schema.PageError):
                page_schema.normalize_schedule(bad, "m2")

    def test_validate_page_roundtrip_and_non_computed_omits_schedule(self):
        pg = _base_page([
            {
                "key": "temp",
                "tier": "raw",
                "source": "aht20.temp",
                "label": "Temp",
                "schedule": {"mode": "daily", "times": ["04:00"]},
            },
            {
                "key": "daily_c",
                "tier": "computed",
                "expr": 'def compute(sensors):\n    return sensors["aht20.temp"]',
                "label": "Daily C",
                "schedule": {"mode": "daily", "times": ["24:00", "04:00"]},
            },
            {
                "key": "default_c",
                "tier": "computed",
                "expr": 'def compute(sensors):\n    return sensors["aht20.temp"] + 1',
                "label": "Default C",
            },
        ])
        v = page_schema.validate_page(pg)
        by_k = {m["key"]: m for m in v["metrics"]}
        self.assertNotIn("schedule", by_k["temp"])
        self.assertEqual(by_k["daily_c"]["schedule"], {"mode": "daily", "times": ["00:00", "04:00"]})
        self.assertEqual(by_k["default_c"]["schedule"], {"mode": "on_change"})


class TestWallClockMath(unittest.TestCase):
    def test_interval_latest_due_and_grid(self):
        sched = {"mode": "interval", "interval_s": 60}
        self.assertEqual(rollups.latest_due_ts(sched, 1700000039), 1700000000 // 60 * 60)
        t0 = 1700000040  # divisible by 60? 1700000040 % 60 == 0
        self.assertEqual(t0 % 60, 0)
        self.assertEqual(rollups.latest_due_ts(sched, t0), t0)
        self.assertEqual(rollups.latest_due_ts(sched, t0 + 59), t0)
        self.assertEqual(rollups.latest_due_ts(sched, t0 + 60), t0 + 60)
        self.assertEqual(rollups.schedule_grid_ts(sched, t0 + 1, t0 + 185), [t0 + 60, t0 + 120, t0 + 180])

    def test_daily_taipei_midnight_crossing(self):
        sched = {"mode": "daily", "times": ["04:00"]}
        # 2026-12-28 03:59:59 UTC+8 -> due is 2026-12-27 04:00:00 UTC+8
        t_before = _ts_taipei(2026, 12, 28, 3, 59, 59)
        self.assertEqual(rollups.latest_due_ts(sched, t_before), _ts_taipei(2026, 12, 27, 4, 0, 0))
        # 2026-12-28 04:00:00 UTC+8 -> due is 2026-12-28 04:00:00 UTC+8
        t_at = _ts_taipei(2026, 12, 28, 4, 0, 0)
        self.assertEqual(rollups.latest_due_ts(sched, t_at), t_at)

    def test_daily_multi_time_grid(self):
        sched = {"mode": "daily", "times": ["00:00", "06:00", "12:00", "18:00"]}
        t_start = _ts_taipei(2026, 12, 27, 5, 0, 0)
        t_end = _ts_taipei(2026, 12, 28, 12, 0, 0)
        grid = rollups.schedule_grid_ts(sched, t_start, t_end)
        self.assertEqual(grid, [
            _ts_taipei(2026, 12, 27, 6, 0, 0),
            _ts_taipei(2026, 12, 27, 12, 0, 0),
            _ts_taipei(2026, 12, 27, 18, 0, 0),
            _ts_taipei(2026, 12, 28, 0, 0, 0),
            _ts_taipei(2026, 12, 28, 6, 0, 0),
            _ts_taipei(2026, 12, 28, 12, 0, 0),
        ])


class TestFormulaHash(unittest.TestCase):
    def test_on_change_hash_backwards_compatible(self):
        code = 'def compute(sensors):\n    return sensors["aht20.temp"]'
        h_none = rollups.formula_hash(code)
        h_oc = rollups.formula_hash(code, {"mode": "on_change"})
        h_iv60 = rollups.formula_hash(code, {"mode": "interval", "interval_s": 60})
        h_iv300 = rollups.formula_hash(code, {"mode": "interval", "interval_s": 300})
        h_daily = rollups.formula_hash(code, {"mode": "daily", "times": ["04:00"]})
        h_daily2 = rollups.formula_hash(code, {"mode": "daily", "times": ["04:00", "16:00"]})
        self.assertEqual(h_none, h_oc)
        self.assertEqual(len({h_none, h_iv60, h_iv300, h_daily, h_daily2}), 5)


class TestScheduledExecution(unittest.TestCase):
    def setUp(self):
        rollups.invalidate_schedule_cache()

    def test_on_new_samples_skips_scheduled_and_runner_fires_once_with_cascade(self):
        db = _mem_db()
        page = _base_page([
            {
                "key": "sched_m",
                "tier": "computed",
                "expr": 'def compute(sensors):\n    return sensors["s1.v"] * 2',
                "schedule": {"mode": "interval", "interval_s": 60},
            },
            {
                "key": "downstream_m",
                "tier": "computed",
                "expr": 'def compute(sensors):\n    return sensors["sched_m"] + 1',
                "schedule": {"mode": "on_change"},
            },
            {
                "key": "live_m",
                "tier": "computed",
                "expr": 'def compute(sensors):\n    return sensors["s1.v"] + 10',
                "schedule": {"mode": "on_change"},
            },
        ])
        t0 = 1700000040  # aligned to 60s
        # Raw sample arrives at t0 - 5
        db.execute("INSERT INTO readings (ts, ref, value) VALUES (?, ?, ?)", (t0 - 5, "s1.v", 5.0))
        rollups.on_new_samples(db, [(t0 - 5, "s1.v", 5.0)], [], pages_list=[page])

        # live_m updated by on_new_samples; sched_m and downstream_m NOT touched
        live_rows = db.execute("SELECT ts, value FROM computed_readings WHERE ref = 'page:sched_test.live_m'").fetchall()
        sched_rows = db.execute("SELECT ts, value FROM computed_readings WHERE ref = 'page:sched_test.sched_m'").fetchall()
        self.assertEqual(live_rows, [(t0 - 5, 15.0)])
        self.assertEqual(sched_rows, [])

        # Run scheduler at t0 + 2 -> evaluates sched_m at t0 and cascades to downstream_m at t0
        w1 = rollups.run_scheduled_computed(db, now=t0 + 2, pages_list=[page])
        self.assertEqual(w1, 2)
        sched_rows = db.execute("SELECT ts, value FROM computed_readings WHERE ref = 'page:sched_test.sched_m'").fetchall()
        down_rows = db.execute("SELECT ts, value FROM computed_readings WHERE ref = 'page:sched_test.downstream_m'").fetchall()
        self.assertEqual(sched_rows, [(t0, 10.0)])
        self.assertEqual(down_rows, [(t0, 11.0)])

        # Running again before next due tick (t0 + 30) writes 0
        w2 = rollups.run_scheduled_computed(db, now=t0 + 30, pages_list=[page])
        self.assertEqual(w2, 0)

        # Simulate restart (clear in-memory cache) at t0 + 40: DB already has t0, so still writes 0
        rollups.invalidate_schedule_cache()
        w3 = rollups.run_scheduled_computed(db, now=t0 + 40, pages_list=[page])
        self.assertEqual(w3, 0)

        # Next tick arrives (t0 + 60), catch-up after restart at t0 + 85 writes at t0 + 60
        db.execute("INSERT INTO readings (ts, ref, value) VALUES (?, ?, ?)", (t0 + 55, "s1.v", 7.0))
        rollups.invalidate_schedule_cache()
        w4 = rollups.run_scheduled_computed(db, now=t0 + 85, pages_list=[page])
        self.assertEqual(w4, 2)
        sched_rows = db.execute("SELECT ts, value FROM computed_readings WHERE ref = 'page:sched_test.sched_m' ORDER BY ts").fetchall()
        self.assertEqual(sched_rows, [(t0, 10.0), (t0 + 60, 14.0)])

    def test_recompute_evaluates_only_scheduled_points(self):
        db = _mem_db()
        # Insert 3 days of 1-minute raw samples (4320 rows)
        t_start = _ts_taipei(2026, 12, 25, 0, 0, 0)
        t_end = _ts_taipei(2026, 12, 27, 23, 59, 0)
        rows = [(t, "s1.v", float((t - t_start) // 60)) for t in range(t_start, t_end + 1, 60)]
        db.executemany("INSERT INTO readings (ts, ref, value) VALUES (?, ?, ?)", rows)
        db.commit()

        metric = {
            "key": "daily_snap",
            "tier": "computed",
            "expr": 'def compute(sensors):\n    return sensors["s1.v"]',
            "schedule": {"mode": "daily", "times": ["04:00"]},
        }
        calls = []
        orig_eval = rollups._eval_computed_at
        def counting_eval(*args, **kwargs):
            calls.append(args[2])
            return orig_eval(*args, **kwargs)
        rollups._eval_computed_at = counting_eval
        try:
            written = rollups.recompute_computed_metric(db, "sched_test", metric, intervals_map={"s1": 60})
        finally:
            rollups._eval_computed_at = orig_eval

        expected_ts = [
            _ts_taipei(2026, 12, 25, 4, 0, 0),
            _ts_taipei(2026, 12, 26, 4, 0, 0),
            _ts_taipei(2026, 12, 27, 4, 0, 0),
        ]
        self.assertEqual(calls, expected_ts)
        self.assertEqual(written, 3)
        stored = [r[0] for r in db.execute("SELECT ts FROM computed_readings WHERE ref = 'page:sched_test.daily_snap' ORDER BY ts").fetchall()]
        self.assertEqual(stored, expected_ts)
        # Verify formula hash includes schedule
        self.assertEqual(
            rollups.get_formula_hash(db, "page:sched_test.daily_snap"),
            rollups.formula_hash(metric["expr"], schedule=metric["schedule"]),
        )


if __name__ == "__main__":
    unittest.main()
