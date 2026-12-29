"""Phase 1 infrastructure tests: WAL, schema versioning, online backup, RAM batching, ETag/304, SSE."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import http.client
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import db as _db
import events as _events
import rollups
import sensorpipe
import server


class TestSqliteWalAndBackup(unittest.TestCase):
    def test_open_rw_wal_and_open_ro_readonly(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "test.db")
            with _db.open_rw(p) as conn:
                jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
                sync = conn.execute("PRAGMA synchronous").fetchone()[0]
                bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                self.assertEqual(jm.lower(), "wal")
                self.assertEqual(sync, 1)  # NORMAL
                self.assertGreaterEqual(bt, 5000)
                _db.migrate_history_db(conn)
                conn.execute("INSERT INTO readings VALUES (1000, 'aht20.temp', 23.5)")

            with _db.open_ro(p) as ro:
                qo = ro.execute("PRAGMA query_only").fetchone()[0]
                self.assertEqual(qo, 1)
                row = ro.execute("SELECT value FROM readings WHERE ref = 'aht20.temp'").fetchone()
                self.assertEqual(row[0], 23.5)
                with self.assertRaises(sqlite3.OperationalError):
                    ro.execute("INSERT INTO readings VALUES (1001, 'aht20.temp', 24.0)")

    def test_schema_version_migration_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "ver.db")
            with _db.open_rw(p) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
                v1 = _db.migrate_history_db(conn)
                self.assertEqual(v1, _db.SCHEMA_VERSION)
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], _db.SCHEMA_VERSION)
                v2 = _db.migrate_history_db(conn)
                self.assertEqual(v2, _db.SCHEMA_VERSION)
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for expected in ("readings", "readings_text", "rollups_5m", "rollups_1h", "rollups_6h",
                                 "computed_readings", "computed_text", "formula_hashes", "rollup_meta"):
                    self.assertIn(expected, tables)

    def test_backup_sqlite_online_under_wal(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.db")
            dst = os.path.join(td, "backups", "snap.db")
            # Keep an active WAL writer open while taking the backup
            writer = sqlite3.connect(src)
            try:
                _db.configure_rw(writer)
                _db.migrate_history_db(writer)
                with writer:
                    writer.executemany(
                        "INSERT INTO readings VALUES (?, ?, ?)",
                        [(1000 + i, "aht20.temp", 20.0 + i * 0.1) for i in range(50)],
                    )
                res = _db.backup_sqlite(src, dst)
                self.assertTrue(res["ok"])
                self.assertTrue(os.path.isfile(dst))
                self.assertGreater(res["bytes"], 0)
            finally:
                writer.close()

            with _db.open_ro(dst) as check:
                self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(check.execute("PRAGMA user_version").fetchone()[0], _db.SCHEMA_VERSION)
                cnt = check.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
                self.assertEqual(cnt, 50)


class TestRamWriteBatching(unittest.TestCase):
    def test_buffers_and_flushes_on_stop(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = os.path.join(td, "history.db")
            pipe = sensorpipe.Pipe(lambda: [], interval=0.5, history_path=dbp, flush_interval=60.0)
            cid, q = _events.BUS.subscribe()
            try:
                sample = {
                    "aht20.temp": {"value": 24.5, "ts": 1700000100, "kind": "raw"},
                    "aht20.hum": {"value": 55.0, "ts": 1700000100, "kind": "raw"},
                    "light.state": {"value": None, "text": "on", "ts": 1700000100, "kind": "derived"},
                }
                pipe._history(sample)
                # Buffered in RAM, not yet flushed to SQLite
                self.assertEqual(pipe.status()["buffered_rows"], 3)
                self.assertFalse(os.path.exists(dbp))

                # stop() must flush all buffered rows cleanly
                flushed = pipe.stop()
                self.assertEqual(flushed, 3)
                self.assertEqual(pipe.status()["buffered_rows"], 0)
                self.assertTrue(os.path.exists(dbp))

                with _db.open_ro(dbp) as conn:
                    nums = conn.execute("SELECT ts, ref, value FROM readings ORDER BY ref").fetchall()
                    txts = conn.execute("SELECT ts, ref, text FROM readings_text").fetchall()
                self.assertEqual(nums, [(1700000100, "aht20.hum", 55.0), (1700000100, "aht20.temp", 24.5)])
                self.assertEqual(txts, [(1700000100, "light.state", "on")])

                # SSE sample event published on flush
                frame = q.get(timeout=1.0).decode("utf-8")
                self.assertIn("event: sample", frame)
                self.assertIn("aht20", frame)
            finally:
                _events.BUS.unsubscribe(cid)

    def test_zero_flush_interval_writes_immediately(self):
        with tempfile.TemporaryDirectory() as td:
            dbp = os.path.join(td, "imm.db")
            pipe = sensorpipe.Pipe(lambda: [], interval=0.5, history_path=dbp, flush_interval=0.0)
            pipe._history({"aht20.temp": {"value": 21.0, "ts": 1700000200, "kind": "raw"}})
            self.assertEqual(pipe.status()["buffered_rows"], 0)
            with _db.open_ro(dbp) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0], 1)


class TestEventBusUnit(unittest.TestCase):
    def test_backpressure_drops_oldest_and_enforces_max_clients(self):
        bus = _events.EventBus(max_clients=2, max_queue=3)
        c1, q1 = bus.subscribe()
        c2, _q2 = bus.subscribe()
        self.assertIsNone(bus.subscribe())  # capacity reached

        for i in range(5):
            bus.publish("sample", {"i": i})

        # Queue held 3 items; oldest 0 and 1 dropped, 2, 3, 4 kept
        got = [json.loads(q1.get_nowait().decode().split("data: ", 1)[1])["i"] for _ in range(3)]
        self.assertEqual(got, [2, 3, 4])

        bus.unsubscribe(c1)
        bus.unsubscribe(c2)
        self.assertEqual(bus.client_count(), 0)


class TestHttpEtagAndSse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class S4(server.socketserver.ThreadingMixIn, server.http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True
        cls.httpd = S4(("127.0.0.1", 0), server.H)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        _events.BUS.close_all()
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _req(self, method, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read()
            return resp.status, dict(resp.getheaders()), body
        finally:
            conn.close()

    def test_static_js_etag_and_304(self):
        st, hdrs, body = self._req("GET", "/live-events.js")
        self.assertEqual(st, 200)
        self.assertIn("ETag", hdrs)
        self.assertEqual(hdrs.get("Cache-Control"), "no-cache")
        self.assertGreater(len(body), 100)

        st2, hdrs2, body2 = self._req("GET", "/live-events.js", {"If-None-Match": hdrs["ETag"]})
        self.assertEqual(st2, 304)
        self.assertEqual(body2, b"")
        self.assertEqual(hdrs2.get("ETag"), hdrs["ETag"])

    def test_ssr_html_etag_invalidates_on_nav_change(self):
        with mock.patch.object(server, "top_nav_items", return_value=[("home.html", "Home"), ("page.html?id=a", "Alpha")]):
            st1, h1, _ = self._req("GET", "/home.html")
            self.assertEqual(st1, 200)
            etag1 = h1["ETag"]
            st_hit, _, _ = self._req("GET", "/home.html", {"If-None-Match": etag1})
            self.assertEqual(st_hit, 304)

        with mock.patch.object(server, "top_nav_items", return_value=[("home.html", "Home"), ("page.html?id=b", "Beta")]):
            st2, h2, body2 = self._req("GET", "/home.html", {"If-None-Match": etag1})
            self.assertEqual(st2, 200)
            self.assertNotEqual(h2["ETag"], etag1)
            self.assertIn(b"Beta", body2)

    def test_api_keeps_no_store_and_delete_blocked(self):
        st, hdrs, _ = self._req("GET", "/hub/status")
        self.assertIn(st, (200, 503))
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")

        st_get_del, _, _ = self._req("GET", "/api/delete")
        self.assertEqual(st_get_del, 403)
        st_post_del, _, _ = self._req("POST", "/api/delete")
        self.assertEqual(st_post_del, 405)

    def test_sse_hub_events_stream(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/hub/events")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.getheader("Content-Type", ""))
            self.assertEqual(resp.getheader("Cache-Control"), "no-cache")
            self.assertEqual(resp.getheader("X-Accel-Buffering"), "no")

            line1 = resp.fp.readline().decode("utf-8")
            self.assertTrue(line1.startswith(": connected"))
            resp.fp.readline()  # blank line

            _events.BUS.publish("sample", {"ts": 12345, "sensors": ["aht20"], "count": 2})
            ev_line = resp.fp.readline().decode("utf-8").strip()
            data_line = resp.fp.readline().decode("utf-8").strip()
            self.assertEqual(ev_line, "event: sample")
            self.assertEqual(json.loads(data_line.split("data: ", 1)[1])["ts"], 12345)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
