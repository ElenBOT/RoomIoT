"""Phase 3 unit tests: MQTT hardening (auth/QoS 1/LWT), alerting engine, ROOMIOT_TOKEN write-guard, and UX polish."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import http.server
import json
import os
import pathlib
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "roomiot"))
sys.path.insert(0, str(ROOT / "clients" / "python"))

import alerts
import mqtt311
import mqttsub
import sensorbuild
import server as srv
from roomiot_pub import RoomIoTPublisher


def _read_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("socket closed")
        buf.extend(chunk)
    return bytes(buf)


def _read_mqtt_packet(sock):
    b0 = _read_exact(sock, 1)[0]
    mult, n = 1, 0
    while True:
        b = _read_exact(sock, 1)[0]
        n += (b & 0x7F) * mult
        if not (b & 0x80):
            break
        mult *= 128
    body = _read_exact(sock, n) if n else b""
    return b0 >> 4, b0 & 0x0F, body


class TestMqttHardening(unittest.TestCase):
    def test_connect_packet_auth_and_lwt(self):
        c = mqtt311.Client(
            client_id="node-1",
            keepalive=45,
            username="alice",
            password="secret",
            will_topic="roomiot/sensors/dht11/availability",
            will_payload="offline",
            will_retain=True,
            will_qos=1,
        )
        pkt = c.build_connect_packet()
        self.assertEqual(pkt[0], 0x10)
        # Parse remaining length (1 byte here since < 128)
        body = pkt[2:]
        # Variable header: len(4)+"MQTT"+level(4)+flags+keepalive(2) = 10 bytes
        self.assertEqual(body[:6], b"\x00\x04MQTT")
        self.assertEqual(body[6], 4)
        flags = body[7]
        # clean(0x02) | will(0x04) | will_qos=1(0x08) | will_retain(0x20) | pass(0x40) | user(0x80) = 0xEE
        self.assertEqual(flags, 0xEE)
        ka = struct.unpack("!H", body[8:10])[0]
        self.assertEqual(ka, 45)
        # Payload order: client_id, will_topic, will_payload, username, password
        rest = body[10:]
        fields = []
        while rest:
            ln = struct.unpack("!H", rest[:2])[0]
            fields.append(rest[2:2 + ln])
            rest = rest[2 + ln:]
        self.assertEqual(fields, [
            b"node-1",
            b"roomiot/sensors/dht11/availability",
            b"offline",
            b"alice",
            b"secret",
        ])

    def test_password_without_username_rejected(self):
        with self.assertRaises(ValueError):
            mqtt311.Client("c1", password="secret")

    def test_qos1_publish_and_auto_puback(self):
        s_cli, s_brk = socket.socketpair()
        try:
            s_cli.settimeout(2.0)
            s_brk.settimeout(2.0)
            c = mqtt311.Client("test-qos1")
            c.sock = s_cli

            # 1. Subscriber receives QoS 1 PUBLISH -> must auto-send PUBACK with matching pid
            topic = b"roomiot/sensors/dht11/meta"
            pid = 42
            payload = b'{"node":"esp32"}'
            body = struct.pack("!H", len(topic)) + topic + struct.pack("!H", pid) + payload
            s_brk.sendall(bytes([0x33]) + mqtt311._rl(len(body)) + body)

            pkt = c.read(1.0)
            self.assertEqual(pkt, ("publish", "roomiot/sensors/dht11/meta", payload, True))
            ack = _read_exact(s_brk, 4)
            self.assertEqual(ack, b"\x40\x02" + struct.pack("!H", pid))

            # 2. Publisher sends QoS 1 PUBLISH -> broker replies PUBACK
            def _broker_ack():
                ptype, flags, pbody = _read_mqtt_packet(s_brk)
                self.assertEqual(ptype, 3)
                self.assertEqual((flags >> 1) & 3, 1)
                tl = struct.unpack("!H", pbody[:2])[0]
                recv_pid = struct.unpack("!H", pbody[2 + tl:4 + tl])[0]
                s_brk.sendall(b"\x40\x02" + struct.pack("!H", recv_pid))

            t = threading.Thread(target=_broker_ack, daemon=True)
            t.start()
            sent_pid = c.publish("roomiot/sensors/dht11/meta", b'{"ok":1}', retain=True, qos=1)
            t.join(timeout=2.0)
            self.assertFalse(t.is_alive())
            self.assertIsInstance(sent_pid, int)
        finally:
            s_cli.close()
            s_brk.close()

    def test_mqttsub_lwt_instant_offline_and_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            old_ctx = os.environ.get("ROOMIOT_CTX_DIR")
            os.environ["ROOMIOT_CTX_DIR"] = td
            try:
                sid = "lwt_test_sensor"
                topic = "roomiot/sensors/" + sid
                with mqttsub._lock:
                    old_state = dict(mqttsub._state)
                    mqttsub._state[sid] = {
                        "seq": 0, "last_ts": None, "last_interval_s": None, "meta": None,
                        "topic": topic, "enabled": True, "timeout_s": 180,
                        "keys": ["temp"], "started": 1000.0, "awaiting": False,
                        "last_rx": 1000.0, "lwt_offline": False,
                    }
                try:
                    # First a normal reading -> ready
                    mqttsub.on_message(topic, b'{"temp": 23.5}', now=1010.0)
                    doc = mqttsub._read_ctx(sid)
                    self.assertEqual(doc["status"], "ready")

                    # Broker delivers LWT "offline" -> IMMEDIATELY Disconnected (error) without waiting 180s
                    mqttsub.on_message(topic + "/availability", b"offline", now=1012.0)
                    doc = mqttsub._read_ctx(sid)
                    self.assertEqual(doc["status"], "error")
                    self.assertIn("LWT", doc["error"])
                    self.assertEqual(mqttsub.info(sid)["availability"], "offline")

                    # check_timeouts preserves LWT reason
                    mqttsub.check_timeouts(now=1020.0)
                    doc2 = mqttsub._read_ctx(sid)
                    self.assertEqual(doc2["error"], doc["error"])

                    # Node reconnects ("online") -> transitions to waiting
                    mqttsub.on_message(topic + "/availability", b"online", now=1025.0)
                    doc3 = mqttsub._read_ctx(sid)
                    self.assertEqual(doc3["status"], "waiting")

                    # Fresh reading -> ready again
                    mqttsub.on_message(topic, b'{"temp": 24.0}', now=1026.0)
                    doc4 = mqttsub._read_ctx(sid)
                    self.assertEqual(doc4["status"], "ready")
                    self.assertEqual(mqttsub.info(sid)["availability"], "online")
                finally:
                    with mqttsub._lock:
                        mqttsub._state.clear()
                        mqttsub._state.update(old_state)
            finally:
                if old_ctx is None:
                    os.environ.pop("ROOMIOT_CTX_DIR", None)
                else:
                    os.environ["ROOMIOT_CTX_DIR"] = old_ctx

    def test_python_sdk_lwt_qos1_and_auth_handshake(self):
        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv_sock.bind(("127.0.0.1", 0))
        port = srv_sock.getsockname()[1]
        srv_sock.listen(1)
        received = []

        def _mock_broker():
            conn, _ = srv_sock.accept()
            conn.settimeout(3.0)
            try:
                # 1. CONNECT
                ptype, flags, body = _read_mqtt_packet(conn)
                received.append(("connect", flags, body))
                conn.sendall(b"\x20\x02\x00\x00")  # CONNACK OK
                # 2. /meta (QoS 1)
                ptype, flags, body = _read_mqtt_packet(conn)
                tl = struct.unpack("!H", body[:2])[0]
                t1 = body[2:2 + tl].decode()
                pid1 = struct.unpack("!H", body[2 + tl:4 + tl])[0]
                received.append(("pub", t1, (flags >> 1) & 3, bool(flags & 1), body[4 + tl:]))
                conn.sendall(b"\x40\x02" + struct.pack("!H", pid1))
                # 3. /availability "online" (QoS 1)
                ptype, flags, body = _read_mqtt_packet(conn)
                tl = struct.unpack("!H", body[:2])[0]
                t2 = body[2:2 + tl].decode()
                pid2 = struct.unpack("!H", body[2 + tl:4 + tl])[0]
                received.append(("pub", t2, (flags >> 1) & 3, bool(flags & 1), body[4 + tl:]))
                conn.sendall(b"\x40\x02" + struct.pack("!H", pid2))
            finally:
                conn.close()
                srv_sock.close()

        t = threading.Thread(target=_mock_broker, daemon=True)
        t.start()
        pub = RoomIoTPublisher(
            "127.0.0.1", "roomiot/sensors/dht11", port=port,
            sampling_interval_s=60, node="test-node", username="u1", password="p1",
        )
        pub.begin()
        pub.close()
        t.join(timeout=3.0)
        self.assertEqual(len(received), 3)
        # CONNECT flags must include clean(0x02) + will(0x04) + will_retain(0x20) + user(0x80) + pass(0x40) = 0xE6
        self.assertEqual(received[0][1], 0)
        self.assertEqual(received[0][2][7], 0xE6)
        self.assertEqual(received[1][1], "roomiot/sensors/dht11/meta")
        self.assertEqual(received[1][2], 1)     # QoS 1
        self.assertTrue(received[1][3])         # retained
        self.assertEqual(received[2][1], "roomiot/sensors/dht11/availability")
        self.assertEqual(received[2][4], b"online")
        self.assertTrue(received[2][3])         # retained

    def test_arduino_header_lwt_symbols(self):
        hdr = (ROOT / "clients" / "arduino" / "RoomIoTPublisher" / "RoomIoTPublisher.h").read_text(encoding="utf-8")
        for sym in ("availabilityTopic(", "setLwt(", '"/availability"', '"offline"', '"online"'):
            self.assertIn(sym, hdr)


class TestAlertingEngine(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("ROOMIOT_ALERTS")
        os.environ["ROOMIOT_ALERTS"] = os.path.join(self._td.name, "alerts.json")
        alerts.reset_runtime()

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("ROOMIOT_ALERTS", None)
        else:
            os.environ["ROOMIOT_ALERTS"] = self._old_env
        alerts.reset_runtime()
        self._td.cleanup()

    def test_validation(self):
        with self.assertRaises(ValueError):
            alerts.create_rule({"name": "", "metric_ref": "aht20.temp", "op": ">", "threshold": 30})
        with self.assertRaises(ValueError):
            alerts.create_rule({"name": "Bad op", "metric_ref": "aht20.temp", "op": "~=", "threshold": 30})
        with self.assertRaises(ValueError):
            alerts.create_rule({"name": "Bad url", "metric_ref": "aht20.temp", "op": ">", "threshold": 30, "webhook_url": "ftp://x"})
        r = alerts.create_rule({"name": "DHT offline", "metric_ref": "dht11", "op": "offline"})
        self.assertIsNone(r["threshold"])
        saved = os.environ.pop("ROOMIOT_ALERTS", None)
        try:
            self.assertTrue(alerts.alerts_path().endswith(os.path.join("data", "alerts.json")))
        finally:
            if saved is not None: os.environ["ROOMIOT_ALERTS"] = saved

    def test_hysteresis_cooldown_and_webhook(self):
        got = []
        done = threading.Event()

        class _HookHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or "0")
                got.append(json.loads(self.rfile.read(n).decode("utf-8")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
                done.set()

            def log_message(self, *a):
                pass

        hs = http.server.HTTPServer(("127.0.0.1", 0), _HookHandler)
        port = hs.server_address[1]
        ht = threading.Thread(target=hs.serve_forever, daemon=True)
        ht.start()
        try:
            rule = alerts.create_rule({
                "id": "high_temp",
                "name": "High Temp",
                "metric_ref": "aht20.temp",
                "op": ">",
                "threshold": 30.0,
                "hysteresis": 2.0,
                "cooldown_s": 600,
                "webhook_url": "http://127.0.0.1:%d/hook" % port,
            })
            # Below threshold -> no fire
            self.assertEqual(alerts.evaluate({"aht20.temp": {"value": 29.0}}, now=1000), [])
            # Crosses threshold -> fires & delivers webhook
            f1 = alerts.evaluate({"aht20.temp": {"value": 31.5}}, now=1010, async_webhook=True)
            self.assertEqual(len(f1), 1)
            self.assertTrue(done.wait(timeout=3.0))
            self.assertEqual(got[0]["rule_id"], rule["id"])
            self.assertEqual(got[0]["value"], 31.5)

            # Drops to 29.0 (still above threshold - hysteresis = 28.0) -> remains latched, does NOT re-fire
            self.assertEqual(alerts.evaluate({"aht20.temp": {"value": 29.0}}, now=1700, async_webhook=False), [])
            self.assertEqual(alerts.evaluate({"aht20.temp": {"value": 31.0}}, now=1710, async_webhook=False), [])

            # Drops to 27.5 (<= 28.0) -> recovers; spikes again within cooldown (1010 + 600 = 1610, let's test cooldown)
            # First test recovery at t=1720, then re-fire at t=1730 (>= 1010 + 600)
            self.assertEqual(alerts.evaluate({"aht20.temp": {"value": 27.5}}, now=1720, async_webhook=False), [])
            f2 = alerts.evaluate({"aht20.temp": {"value": 32.0}}, now=1730, async_webhook=False)
            self.assertEqual(len(f2), 1)

            # Recover at t=1740, spike at t=1800 (within 600s cooldown of 1730) -> suppressed by cooldown
            self.assertEqual(alerts.evaluate({"aht20.temp": {"value": 25.0}}, now=1740, async_webhook=False), [])
            self.assertEqual(alerts.evaluate({"aht20.temp": {"value": 33.0}}, now=1800, async_webhook=False), [])

            # Test dry-run & real webhook test endpoint
            st, tr = alerts.handle("POST", "/hub/alerts/high_temp/test")
            self.assertEqual(st, 200)
            self.assertTrue(tr["delivered"])
        finally:
            hs.shutdown()
            hs.server_close()

    def test_offline_rule(self):
        alerts.create_rule({"id": "dht_off", "name": "DHT Offline", "metric_ref": "dht11", "op": "offline", "cooldown_s": 0})
        self.assertEqual(alerts.evaluate({}, docs={"dht11": {"status": "ready"}}, now=100), [])
        f = alerts.evaluate({}, docs={"dht11": {"status": "error"}}, now=110)
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["value"], "offline")
        # Stays latched while still error
        self.assertEqual(alerts.evaluate({}, docs={"dht11": {"status": "error"}}, now=120), [])
        # Recovers on ready, can fire again on next error
        self.assertEqual(alerts.evaluate({}, docs={"dht11": {"status": "ready"}}, now=130), [])
        f2 = alerts.evaluate({}, docs={"dht11": {"status": "error"}}, now=140)
        self.assertEqual(len(f2), 1)


class TestTokenGuardAndAlertsHttp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._old_alerts = os.environ.get("ROOMIOT_ALERTS")
        self._old_tok = os.environ.get("ROOMIOT_TOKEN")
        os.environ["ROOMIOT_ALERTS"] = os.path.join(self._td.name, "alerts.json")
        os.environ.pop("ROOMIOT_TOKEN", None)
        alerts.reset_runtime()
        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.H)
        self._port = self._srv.server_address[1]
        self._t = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._t.start()

    def tearDown(self):
        self._srv.shutdown()
        self._srv.server_close()
        if self._old_alerts is None:
            os.environ.pop("ROOMIOT_ALERTS", None)
        else:
            os.environ["ROOMIOT_ALERTS"] = self._old_alerts
        if self._old_tok is None:
            os.environ.pop("ROOMIOT_TOKEN", None)
        else:
            os.environ["ROOMIOT_TOKEN"] = self._old_tok
        alerts.reset_runtime()
        self._td.cleanup()

    def _req(self, method, path, body=None, headers=None):
        url = "http://127.0.0.1:%d%s" % (self._port, path)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def test_alerts_crud_and_token_guard(self):
        # 1. Token unset -> mutations allowed; /api/delete still blocked
        st, _ = self._req("GET", "/api/delete")
        self.assertEqual(st, 403)
        st, _ = self._req("POST", "/api/delete")
        self.assertEqual(st, 405)

        st, raw = self._req("POST", "/hub/alerts", {"id": "r1", "name": "Temp", "metric_ref": "aht20.temp", "op": ">", "threshold": 30})
        self.assertEqual(st, 201)
        self.assertTrue(json.loads(raw)["ok"])

        st, raw = self._req("GET", "/hub/alerts")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(raw)["rules"]), 1)

        # 2. Set ROOMIOT_TOKEN -> GET still 200, writes require Bearer or X-RoomIoT-Token
        os.environ["ROOMIOT_TOKEN"] = "s3cr3t-token"
        st, _ = self._req("GET", "/hub/alerts")
        self.assertEqual(st, 200)

        st, raw = self._req("POST", "/hub/alerts", {"id": "r2", "name": "Hum", "metric_ref": "aht20.hum", "op": ">", "threshold": 80})
        self.assertEqual(st, 401)
        self.assertEqual(json.loads(raw)["error"], "unauthorized")

        st, _ = self._req("PUT", "/hub/alerts/r1", {"threshold": 32}, headers={"Authorization": "Bearer wrong"})
        self.assertEqual(st, 401)

        st, raw = self._req("PUT", "/hub/alerts/r1", {"threshold": 32}, headers={"Authorization": "Bearer s3cr3t-token"})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["rule"]["threshold"], 32.0)

        st, raw = self._req("DELETE", "/hub/alerts/r1", headers={"X-RoomIoT-Token": "s3cr3t-token"})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["deleted"], "r1")

        # /api/delete remains blocked even with valid token
        st, _ = self._req("POST", "/api/delete", headers={"Authorization": "Bearer s3cr3t-token"})
        self.assertEqual(st, 405)


class TestUxPolish(unittest.TestCase):
    def test_toast_and_shortcuts_present(self):
        dom_js = (ROOT / "static" / "dom.js").read_text(encoding="utf-8")
        self.assertIn("function toast(", dom_js)
        self.assertIn("roomiot-toast-stack", dom_js)
        self.assertIn("apiJson, toast", dom_js)

        common_css = (ROOT / "static" / "common.css").read_text(encoding="utf-8")
        self.assertIn("#roomiot-toast-stack", common_css)
        self.assertIn(".ri-toast-ok", common_css)
        self.assertIn(".ri-toast-err", common_css)

        pe_js = (ROOT / "static" / "page-editor.js").read_text(encoding="utf-8")
        self.assertIn('e.key === "s" || e.key === "S"', pe_js)
        self.assertIn("closeMetricModal()", pe_js)
        self.assertIn("RoomIoTDom.toast", pe_js)

        sens_js = (ROOT / "static" / "sensors.js").read_text(encoding="utf-8")
        self.assertIn('e.key==="s"||e.key==="S"', sens_js)
        self.assertIn("closeAdd()", sens_js)
        self.assertIn("RoomIoTDom.toast", sens_js)


if __name__ == "__main__":
    unittest.main()
