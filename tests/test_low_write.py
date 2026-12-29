"""Low-write staging: staged rows read exactly like directly written ones."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import random
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import db as _db
import drivers
import events
import pages  # noqa: F401  (before export)
import export
import page_query
import rollups
import sensorpipe

PAGE = {
    "id": "lw", "title": "LW", "charts": [], "layouts": [],
    "metrics": [
        {"key": "a", "tier": "raw", "source": "s1.a"},
        {"key": "mode", "tier": "derived", "source": "s1.m", "type": "text"},
        {"key": "twice", "tier": "computed", "expr": 'def compute(sensors):\n    return sensors["s1.a"] * 2'},
        {"key": "plus", "tier": "computed", "expr": 'def compute(sensors):\n    return sensors["twice"] + 1'},
        {"key": "sched", "tier": "computed", "expr": 'def compute(sensors):\n    return sensors["s1.a"]',
         "schedule": {"mode": "interval", "interval_s": 300}},
    ],
}
TABLES = ("readings", "readings_text", "computed_readings", "computed_text",
          "rollups_5m", "rollups_1h", "rollups_6h")


def raw(path, sql):
    c = sqlite3.connect(path)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


class TestLowWrite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a = os.path.join(self.tmp.name, "direct.db")
        self.b = os.path.join(self.tmp.name, "staged.db")
        self.base = (int(time.time()) - 86400) // 21600 * 21600 + 21600 - 1500
        self.pa = sensorpipe.Pipe(history_path=self.a, flush_interval=1000)
        self.pb = sensorpipe.Pipe(history_path=self.b, flush_interval=1000, merge_interval=3600)
        self.pa.runs = self.pb.runs = 7
        self.patch = mock.patch.object(rollups, "_load_pages_cached", return_value=[PAGE])
        self.patch.start()
        rollups.invalidate_schedule_cache()

    def tearDown(self):
        self.patch.stop()
        if self.pb.writer.conn is not None:
            self.pb.writer.close()
        self.tmp.cleanup()

    def feed(self, n, start=0, seed=3, pipes=None):
        rnd = random.Random(seed)
        for i in range(start, start + n):
            t = self.base + i * 60
            res = {"s1.a": {"ts": t, "value": rnd.uniform(10, 30)},
                   "s1.m": {"ts": t, "value": None, "text": "on" if (i // 7) % 2 else "off"}}
            for p in pipes or (self.pa, self.pb):
                p._history(res)
                p.flush()
                with p._write() as c:
                    rollups.run_scheduled_computed(c, now=t + 5, pages_list=[PAGE])

    def staged(self):
        return raw(self.b, "SELECT COUNT(*) FROM history_recent")[0][0]

    def view(self, path):
        end = self.base + 7200
        out = {}
        with _db.open_ro(path) as c:
            for t in ("readings", "readings_text", "computed_readings", "computed_text"):
                out[t] = c.execute("SELECT * FROM %s ORDER BY ref, ts" % t).fetchall()
            for src, ref in (("readings", "s1.a"), ("computed_readings", "page:lw.plus"),
                             ("computed_readings", "page:lw.sched")):
                out[ref] = [rollups.query_numeric_series(c, ref, end - span, end, max_pts=50, source_table=src)
                            for span in (1200, 6 * 3600, 3 * 86400, 20 * 86400)]
                out[ref + "x"] = [export._query_bucketed_numeric(c, src, ref, end - 8000, end, s) for s in (300, 3600)]
            out["bounds"] = rollups.query_bounds(c, ["s1.a", "s1.m"], ["page:lw.twice"])
            out["txt"] = rollups.query_text_series(c, "s1.m", self.base + 700, end)
        st = page_query.storage_stats(db_path=path)
        out["stats"] = (st["rows_num"], st["rows_text"], st["refs"])
        out["csv"] = export.export_page_csv(PAGE, frm=self.base - 60, to=end, db_path=path)
        data = page_query.query_page_data(PAGE, frm=end - 6 * 3600, to=end, max_pts=50, db_path=path)
        data.pop("generated_at", None)
        for s in data.get("sensors") or []:
            s.pop("age_s", None)    # depends on the wall clock
        out["page"] = data
        return out

    def assertSameTables(self):
        for t in TABLES:
            q = "SELECT * FROM %s ORDER BY ref, 1" % t
            self.assertEqual(raw(self.a, q), raw(self.b, q), t)

    def test_reads_match_direct_writes(self):
        self.feed(20)
        with self.pb.writer.transaction(direct=True):
            pass
        self.feed(40, start=20, seed=4)
        self.assertGreater(self.staged(), 40)
        self.view(self.b)       # warm caches
        self.feed(3, start=60, seed=5)
        self.assertEqual(self.view(self.a), self.view(self.b))
        self.assertEqual(self.pa.history("s1.a", 0, 2 ** 40), self.pb.history("s1.a", 0, 2 ** 40))
        self.pb.stop()
        self.assertEqual(self.staged(), 0)
        self.assertSameTables()
        self.assertEqual(self.view(self.a), self.view(self.b))

    def test_brand_new_ref(self):
        self.feed(5)
        self.assertEqual(raw(self.b, "SELECT COUNT(*) FROM readings")[0][0], 0)
        self.assertEqual(self.view(self.a), self.view(self.b))

    def test_commit_touches_few_pages(self):
        self.feed(2, pipes=[self.pb])
        before = os.path.getsize(self.b + "-wal")
        self.pb._history({"s1.a": {"ts": self.base + 500, "value": 1.0}})
        with mock.patch.object(events.BUS, "publish") as pub:
            self.pb.flush()
        self.assertEqual(pub.call_args[0][0], "sample")
        self.assertLessEqual(os.path.getsize(self.b + "-wal") - before, 3 * 4120)

    def test_duplicate_and_late_rows(self):
        self.feed(10)
        self.feed(2, start=4, seed=9)
        self.feed(3, start=10)
        self.assertEqual(self.view(self.a), self.view(self.b))
        self.pb.stop()
        self.assertSameTables()

    def test_other_writers_and_backup_see_everything(self):
        self.feed(6)
        bak = os.path.join(self.tmp.name, "bak.db")
        _db.backup_sqlite(self.b, bak)
        self.assertEqual(raw(bak, "SELECT COUNT(*) FROM readings")[0][0], 6)
        with _db.open_rw(self.b) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 6)
            c.commit()
            self.feed(2, start=6)
            self.assertEqual(self.staged(), 0)   # direct while another writer is open
        self.assertSameTables()
        self.feed(2, start=8, pipes=[self.pb])
        self.assertGreater(self.staged(), 0)
        rollups.rename_computed_page("lw", "lw2", db_path=self.b)
        self.assertEqual(raw(self.b, "SELECT COUNT(*) FROM computed_readings WHERE ref='page:lw2.twice'")[0][0], 10)
        self.feed(1, start=10, pipes=[self.pb])
        drivers._rename_history_refs("s1", "s2", db_path=self.b)
        self.assertEqual(raw(self.b, "SELECT COUNT(*) FROM readings WHERE ref='s2.a'")[0][0], 11)

    def test_rollback_crash_and_due_merge(self):
        self.feed(4, pipes=[self.pb])
        n = self.staged()
        with self.assertRaises(RuntimeError):
            with self.pb.writer.transaction() as c:
                self.assertFalse(_db.stage_numeric(c, "readings", self.base, "s1.a", 0.0))
                raise RuntimeError("boom")
        self.assertEqual(self.staged(), n)
        # a crash: drop the connection without merging
        self.pb.writer._close_conn()
        with _db.open_ro(self.b) as c:
            self.assertEqual(len(c.execute("SELECT * FROM readings").fetchall()), 4)
        self.feed(2, start=4, pipes=[self.pb])
        self.assertGreater(self.staged(), n)
        self.pb.writer.since -= 4000
        self.assertEqual(self.pb.writer.merge_if_due(), 1)
        self.assertEqual(self.staged(), 0)
        self.pb.writer.max_rows = 3
        self.feed(3, start=6, pipes=[self.pb])
        self.assertLess(raw(self.b, "SELECT COUNT(*) FROM history_recent")[0][0], 12)
        self.assertGreater(raw(self.b, "SELECT COUNT(*) FROM readings")[0][0], 6)

    def test_reader_stays_read_only(self):
        self.feed(2, pipes=[self.pb])
        with _db.open_ro(self.b) as c:
            m1 = _db.data_marker(c)
            with self.assertRaises(sqlite3.Error):
                c.execute("INSERT INTO main.readings VALUES (1, 'x.y', 1)")
        self.feed(1, start=2, pipes=[self.pb])
        with _db.open_ro(self.b) as c:
            self.assertNotEqual(m1, _db.data_marker(c))


if __name__ == "__main__":
    unittest.main()
