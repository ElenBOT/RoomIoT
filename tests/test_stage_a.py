"""Stage A tests: flush_if_buffered, sd_notify, Prometheus /metrics, and /hub/drivers/<id>/series."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import db as _db
import driverapi
import drivers
import events as _events
import pages as _pages
import metrics as _metrics
import rollups
import sdnotify
import sensorpipe


class _FakeHandler:
    def __init__(self, path, method="GET", body=None):
        self.path = path
        self.command = method
        self._raw = json.dumps(body).encode("utf-8") if body is not None else b""
        self.headers = {}
        self.result = None

    def _j(self, code, obj):
        self.result = (code, obj)
        return self.result

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        self.result = (code, body, ctype, extra)
        return self.result

    def _body(self, limit=65536):
        return json.loads(self._raw.decode("utf-8")) if self._raw else {}


class TestFlushIfBuffered(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="roomiot_stagea_")
        self.db_path = os.path.join(self.tmp, "history.db")
        self.prev_pipe = sensorpipe.active_pipe()
        sensorpipe.register_active_pipe(None)

    def tearDown(self):
        sensorpipe.register_active_pipe(self.prev_pipe)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_noop_without_active_pipe(self):
        self.assertEqual(sensorpipe.flush_if_buffered(), 0)
        self.assertEqual(sensorpipe.flush_if_buffered(self.db_path), 0)

    def test_flushes_buffered_rows_before_reads(self):
        pipe = sensorpipe.Pipe(history_path=self.db_path, flush_interval=600.0)
        sensorpipe.register_active_pipe(pipe)
        now = int(time.time())
        pipe._history({
            "aht20.temp": {"ts": now - 10, "value": 24.5, "text": None},
            "aht20.hum": {"ts": now - 10, "value": 55.0, "text": None},
        })
        self.assertTrue(pipe.has_buffered())
        self.assertFalse(os.path.exists(self.db_path))

        self.assertEqual(sensorpipe.flush_if_buffered(os.path.join(self.tmp, "other.db")), 0)
        self.assertTrue(pipe.has_buffered())

        st = _pages.storage_stats(db_path=self.db_path)
        self.assertFalse(pipe.has_buffered())
        self.assertEqual(pipe.flushes, 1)
        self.assertEqual(st["rows_num"], 2)

        pipe._history({"aht20.temp": {"ts": now, "value": 25.25, "text": None}})
        self.assertTrue(pipe.has_buffered())
        eff = drivers.effective("aht20")
        csv_text = _pages.export_sensor_csv(eff, frm=now - 60, to=now + 60, db_path=self.db_path)
        self.assertFalse(pipe.has_buffered())
        self.assertEqual(pipe.flushes, 2)
        self.assertIn("25.25", csv_text)

    def test_concurrent_buffer_and_flush_no_deadlock(self):
        pipe = sensorpipe.Pipe(history_path=self.db_path, flush_interval=600.0)
        sensorpipe.register_active_pipe(pipe)
        errors = []
        base_ts = int(time.time()) - 1000

        def writer():
            try:
                for i in range(40):
                    pipe._history({"aht20.temp": {"ts": base_ts + i, "value": 20.0 + i * 0.1, "text": None}})
                    time.sleep(0.002)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        def reader():
            try:
                for _ in range(40):
                    sensorpipe.flush_if_buffered(self.db_path)
                    time.sleep(0.002)
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        t1 = threading.Thread(target=writer)
        t2 = threading.Thread(target=reader)
        t3 = threading.Thread(target=reader)
        for t in (t1, t2, t3):
            t.start()
        for t in (t1, t2, t3):
            t.join(timeout=10.0)
            self.assertFalse(t.is_alive(), "deadlock detected")
        self.assertEqual(errors, [])
        sensorpipe.flush_if_buffered(self.db_path)
        with _db.open_ro(self.db_path) as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM readings WHERE ref = 'aht20.temp'").fetchone()[0]
        self.assertEqual(cnt, 40)


class TestDriverSeriesEndpoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="roomiot_series_")
        self.db_path = os.path.join(self.tmp, "history.db")
        self.prev_pipe = sensorpipe.active_pipe()
        self.pipe = sensorpipe.Pipe(history_path=self.db_path, flush_interval=600.0)
        sensorpipe.register_active_pipe(self.pipe)

    def tearDown(self):
        sensorpipe.register_active_pipe(self.prev_pipe)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_series_flushes_and_returns_buckets(self):
        now = int(time.time())
        t0 = (now - 120) - ((now - 120) % 60)
        self.pipe._history({
            "aht20.temp": {"ts": t0, "value": 22.0, "text": None},
            "aht20.hum": {"ts": t0, "value": 50.0, "text": None},
        })
        h = _FakeHandler("/hub/drivers/aht20/series?from=%d&to=%d&step=60" % (t0 - 60, t0 + 60))
        code, body = driverapi.handle(h, "/hub/drivers/aht20/series", "GET")
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("temp", body["keys"])
        self.assertIn("hum", body["keys"])
        self.assertEqual(len(body["rows"]), 1)
        ti = body["keys"].index("temp") + 1
        hi = body["keys"].index("hum") + 1
        self.assertAlmostEqual(body["rows"][0][ti], 22.0)
        self.assertAlmostEqual(body["rows"][0][hi], 50.0)


class TestSdNotify(unittest.TestCase):
    def setUp(self):
        self.prev = {k: os.environ.get(k) for k in ("NOTIFY_SOCKET", "WATCHDOG_USEC", "WATCHDOG_PID")}
        for k in self.prev:
            os.environ.pop(k, None)
        self.tmp = tempfile.mkdtemp(prefix="roomiot_sd_")

    def tearDown(self):
        for k, v in self.prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_noop_when_unset(self):
        self.assertFalse(sdnotify.notify("READY=1"))
        self.assertIsNone(sdnotify.watchdog_interval_s())
        t, ev = sdnotify.start_watchdog()
        self.assertIsNone(t)

    def test_unix_dgram_notify_and_watchdog(self):
        sock_path = os.path.join(self.tmp, "notify.sock")
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        srv.bind(sock_path)
        srv.settimeout(3.0)
        try:
            os.environ["NOTIFY_SOCKET"] = sock_path
            os.environ["WATCHDOG_USEC"] = "1000000"
            self.assertEqual(sdnotify.watchdog_interval_s(), 0.5)
            self.assertTrue(sdnotify.notify("READY=1"))
            self.assertEqual(srv.recv(64), b"READY=1")

            stop_ev = threading.Event()
            t, _ = sdnotify.start_watchdog(stop_ev)
            self.assertIsNotNone(t)
            try:
                msg = srv.recv(64)
                self.assertEqual(msg, b"WATCHDOG=1")
            finally:
                stop_ev.set()
                t.join(timeout=2.0)

            self.assertTrue(sdnotify.notify("STOPPING=1"))
            self.assertEqual(srv.recv(64), b"STOPPING=1")
        finally:
            srv.close()


class TestMetricsEndpoint(unittest.TestCase):
    def test_render_metrics_contains_all_expected_series(self):
        text = _metrics.render_metrics()
        for name in (
            "roomiot_up",
            "roomiot_process_uptime_seconds",
            "roomiot_db_size_bytes",
            "roomiot_pipe_buffered_rows",
            "roomiot_pipe_flushes_total",
            "roomiot_pipe_flush_errors_total",
            "roomiot_sse_clients",
            "roomiot_mqtt_connected",
            "roomiot_alert_rules_total",
            "roomiot_alert_events_total",
            'roomiot_sensors_total{status="working"}',
            'roomiot_sensors_total{status="error"}',
            'roomiot_sensors_total{status="other"}',
        ):
            self.assertIn(name, text, "missing metric " + name)
        self.assertIn("# HELP roomiot_up", text)
        self.assertIn("# TYPE roomiot_up gauge", text)
        self.assertIn("roomiot_up 1", text)

    def test_http_metrics_route(self):
        import http.server
        import socketserver
        import server as _srv

        class _TestServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        httpd = _TestServer(("127.0.0.1", 0), _srv.H)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/metrics" % port, timeout=5) as r:
                self.assertEqual(r.status, 200)
                ctype = r.headers.get("Content-Type", "")
                self.assertIn("text/plain", ctype)
                self.assertIn("version=0.0.4", ctype)
                self.assertIn("no-store", r.headers.get("Cache-Control", ""))
                body = r.read().decode("utf-8")
                self.assertIn("roomiot_up 1", body)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
