"""MQTT subscriber: data topic, retained /meta descriptor, offline timeout, Off state, sensord skip.
Run: python3 tests/test_mqtt.py (isolated temporary prefs and ctx; uses the local broker on 127.0.0.1:1883
for one end-to-end check when it is reachable)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="mqtt-")
sys.path.insert(0, str(ROOT / "roomiot"))

import drivers as D          # noqa: E402
import driverapi             # noqa: E402
import mqtt311               # noqa: E402
import mqttsub               # noqa: E402
import sensorbuild as SB     # noqa: E402
import sensorpipe            # noqa: E402


def ctx(sid):
    with open(os.path.join(TMP, "ctx", sid + ".json")) as f:
        return json.load(f)


class Mqtt(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        D.PREFS = cls._prev_prefs
        for k, v in cls._prev_env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

    @classmethod
    def setUpClass(cls):
        cls._prev_env = {k: os.environ.get(k) for k in ('ROOMIOT_PREFS', 'SENSORD_DATA', 'SENSOR_CTX_DIR',)}
        cls._prev_prefs = D.PREFS
        os.environ['ROOMIOT_PREFS'] = os.path.join(TMP, 'sensor_prefs.json')
        D.PREFS = os.environ['ROOMIOT_PREFS']
        os.environ['SENSORD_DATA'] = os.path.join(TMP, 'sensord')
        os.environ['SENSOR_CTX_DIR'] = os.path.join(TMP, 'ctx')
        D.create_instance({"driver_id": "dht11", "id": "dht11"})
        D.update_prefs("dht11", {"enabled": True, "sampling": {"timeout_s": 30}, "hardware": {"topic": "roomiot/test/gb61"}})

    def setUp(self):
        mqttsub._state.clear()
        mqttsub._status["subs"] = set()
        mqttsub.reload_config()

    def test_defaults(self):
        e = D.effective("dht11")
        self.assertEqual(e["hardware"], {"transport": "mqtt", "topic": "roomiot/test/gb61"})
        self.assertEqual(e["sampling"]["timeout_s"], 30)
        D.update_prefs("dht11", {"sampling": {"timeout_s": None}})
        self.assertEqual(D.effective("dht11")["sampling"]["timeout_s"], 180)
        D.update_prefs("dht11", {"sampling": {"timeout_s": 30}})
        for bad in (4, 86401, "abc", 1.5):
            with self.assertRaises(D.DriverError):
                D.update_prefs("dht11", {"sampling": {"timeout_s": bad}})
        self.assertEqual(D.effective("dht11")["sampling"]["interval_s"], 60)   # timeout patch keeps interval

    def test_sensord_conf_skips_mqtt(self):
        SB.write_conf(D.all_defs())
        conf = open(SB.paths()["conf"]).read()  # plugins may be unbuilt in the temp dir
        ids = [l.split()[0] for l in conf.splitlines() if l and not l.startswith("#")]
        self.assertNotIn("dht11", ids)

    def test_meta_data_interval_and_history(self):
        mqttsub.check_timeouts()
        self.assertEqual(ctx("dht11")["status"], "waiting")      # enabled, no packet yet: Waiting, not Disconnected
        v = driverapi.view(D.effective("dht11"))
        self.assertEqual(v["status"], "waiting")
        meta = {"schema_version": 1, "sensor_id": "dht11", "driver_id": "dht11", "model": "DHT11",
                "name": "DHT11 (node)", "transport": "mqtt", "sampling_interval_s": 60, "readings": ["temp", "hum"],
                "node": "sensor-host.example"}
        self.assertEqual(mqttsub.on_message("roomiot/test/gb61/meta", json.dumps(meta).encode()), "dht11")
        self.assertEqual(ctx("dht11")["meta"]["node"], "sensor-host.example")
        t0 = time.time()
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.7, "hum": 47.0}', now=t0)
        d = ctx("dht11")
        self.assertEqual((d["status"], d["values"], d["error"]), ("ready", {"temp": 21.7, "hum": 47.0}, ""))
        self.assertIsNone(d["last_interval_s"])
        self.assertEqual(d["meta"]["sampling_interval_s"], 60)
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.8, "hum": 47.0}', now=t0 + 60.1)
        self.assertEqual(ctx("dht11")["last_interval_s"], 60.1)
        v = driverapi.view(D.effective("dht11"))
        self.assertEqual(v["status"], "working")
        si = v["sampling_info"]
        self.assertEqual((si["interval_s"], si["interval_source"], si["interval_editable"]), (60, "node", False))
        self.assertEqual((si["timeout_s"], si["timeout_editable"], si["last_interval_s"]), (30, True, 60.1))
        # same pipeline as sensord: the pipe stores the ctx sample in history.db
        pipe = sensorpipe.Pipe(lambda: [], history_path=os.path.join(TMP, "history.db"))
        pipe.poll()
        rows = pipe.history("dht11.temp", 0, time.time() + 3600)
        self.assertTrue(rows and rows[-1][1] == 21.8, rows)

    def test_timeout_and_recovery(self):
        t0 = time.time()
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.7, "hum": 47}', now=t0)
        mqttsub.check_timeouts(t0 + 20)
        self.assertEqual(ctx("dht11")["status"], "ready")
        mqttsub.check_timeouts(t0 + 31)
        d = ctx("dht11")
        self.assertEqual(d["status"], "error")
        self.assertEqual(d["error"], "No MQTT message for 31 s (timeout 30 s)")
        self.assertNotIn("temp", d["values"])
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "disconnected")
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.9, "hum": 46}', now=t0 + 40)
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "working")

    def test_bad_payload(self):
        mqttsub.on_message("roomiot/test/gb61", b"not json")
        self.assertEqual(ctx("dht11")["status"], "error")
        mqttsub.on_message("roomiot/test/gb61", b'{"temperature": 20}')
        self.assertIn("none of the readings", ctx("dht11")["error"])

    def test_off_ignores_messages(self):
        D.update_prefs("dht11", {"enabled": False})
        try:
            mqttsub.reload_config()
            self.assertIsNone(mqttsub.on_message("roomiot/test/gb61", b'{"temp": 1, "hum": 2}'))
            self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "disabled")
            sub, _ = mqttsub.reload_config()
            self.assertNotIn("roomiot/test/gb61", mqttsub._status["subs"])
        finally:
            D.update_prefs("dht11", {"enabled": True})

    def test_waiting_then_timeout_and_reenable(self):
        t0 = mqttsub._state["dht11"]["enabled_since"]
        mqttsub.check_timeouts(t0 + 10)
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "waiting")
        mqttsub.check_timeouts(t0 + 31)
        self.assertEqual(ctx("dht11")["status"], "error")
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "disconnected")
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.7, "hum": 47}', now=t0 + 40)
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "working")
        # turned off and on again: the old reading must not count as Working
        D.update_prefs("dht11", {"enabled": False})
        mqttsub.reload_config()
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "disabled")
        D.update_prefs("dht11", {"enabled": True})
        mqttsub.reload_config()
        self.assertEqual(ctx("dht11")["status"], "waiting")
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "waiting")
        t1 = mqttsub._state["dht11"]["enabled_since"]
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.0, "hum": 40, "ts": %r}' % (t1 - 100))
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "waiting")   # stamped before enable
        mqttsub.on_message("roomiot/test/gb61", b'{"temp": 21.8, "hum": 47}')
        self.assertEqual(driverapi.view(D.effective("dht11"))["status"], "working")

    def test_wired_sampling_info(self):
        si = driverapi.view(D.effective("aht20"))["sampling_info"]
        self.assertTrue(si["interval_editable"])
        self.assertFalse(si["timeout_editable"])
        self.assertEqual(si["timeout_s"], 3 * D.effective("aht20")["sampling"]["interval_s"])
        self.assertIn("last_interval_s", si)

    def test_broker_roundtrip(self):
        try:
            socket.create_connection(("127.0.0.1", 1883), timeout=2).close()
        except OSError:
            self.skipTest("no local broker")
        mqttsub.start()
        pub = mqtt311.Client("test-mqtt-pub")
        pub.connect("127.0.0.1", 1883)
        try:
            pub.publish("roomiot/test/gb61/meta", json.dumps({"node": "sensor-host.example", "sampling_interval_s": 60}), retain=True)
            deadline = time.time() + 10
            while time.time() < deadline and not (mqttsub.info("dht11").get("meta") or {}).get("node"):
                time.sleep(0.2)
            self.assertEqual((mqttsub.info("dht11").get("meta") or {}).get("node"), "sensor-host.example")
            pub.publish("roomiot/test/gb61", '{"temp": 22.1, "hum": 48.0}')
            deadline = time.time() + 10
            while time.time() < deadline and ctx("dht11").get("status") != "ready":
                time.sleep(0.2)
            self.assertEqual(ctx("dht11")["values"], {"temp": 22.1, "hum": 48.0})
        finally:
            pub.publish("roomiot/test/gb61/meta", b"", retain=True)   # clear retained test descriptor
            pub.close()
            mqttsub.stop()


if __name__ == "__main__":
    unittest.main()
