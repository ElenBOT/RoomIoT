"""Two-layer hardware configuration: validation, warnings, persistence and runtime reload.
Run: python3 tests/test_hardware.py (isolated temporary files and a separate sensord)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="hw-")
sys.path.insert(0, str(ROOT / "roomiot"))

import drivers as D
import driverapi
import hardware as H
import sensorbuild as SB


def env_of(pid):
    raw = Path("/proc/%d/environ" % pid).read_bytes().split(b"\0")
    return dict(x.decode().split("=", 1) for x in raw if b"=" in x)


class Handler:
    def __init__(self, body=None):
        self.body = body
        self.result = None

    def _body(self, n):
        return copy.deepcopy(self.body)

    def _j(self, code, data):
        self.result = (code, data)
        return True


class Hardware(unittest.TestCase):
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

    def setUp(self):
        for suffix in ("", ".bak"):
            try:
                os.remove(D.PREFS + suffix)
            except OSError:
                pass

    def test_defaults_and_packages(self):
        expected = {"aht20": (1, "0x38"), "aht21": (0, "0x38"), "bh1750": (0, "0x23"), "ens160": (0, "0x52")}
        for sid, (bus, addr) in expected.items():
            e = D.effective(sid)
            self.assertEqual((e["hardware"]["bus"], e["hardware"]["addr"]), (bus, addr))
            self.assertEqual(e["manifest"]["driver"]["plugin_c"], "drivers/%s/driver.c" % sid)
            self.assertTrue(os.path.isfile(D.plugin_path(e["manifest"])))

    def test_override_and_reset(self):
        before = (ROOT / "drivers/bh1750/manifest.json").read_bytes()
        D.update_prefs("bh1750", {"name": "Light", "hardware": {"bus": "1", "addr": "0X5C", "wiring_note": "desk"}})
        e = D.effective("bh1750")
        self.assertEqual((e["hardware"]["bus"], e["hardware"]["addr"]), (1, "0x5c"))
        self.assertNotIn("wiring_note", e["hardware"])
        self.assertNotIn("wiring_note", e["prefs"]["hardware"])
        self.assertEqual(D.to_def(e)["protocol"]["address"], 0x5C)
        self.assertNotIn("wiring_note", D.to_def(e)["hardware"])
        D.update_prefs("bh1750", {"hardware": {"bus": None}})
        self.assertEqual(D.effective("bh1750")["hardware"]["bus"], 0)
        D.update_prefs("bh1750", {"hardware": None})
        e = D.effective("bh1750")
        self.assertNotIn("hardware", e["prefs"])
        self.assertEqual(e["name"], "Light")
        self.assertEqual(before, (ROOT / "drivers/bh1750/manifest.json").read_bytes())

    def test_invalid_values_do_not_save(self):
        D.update_prefs("aht20", {"name": "Room", "enabled": False})
        before = Path(D.PREFS).read_bytes()
        bad = [{"bus": v} for v in (-1, 32, 1.5, 1.0, True, "", "abc", "-1", "1.2", [], {})]
        bad += [{"addr": v} for v in ("", "38", "0x", "0xGG", "0x02", "0x78", "0xff", 56, True)]
        bad += [{"unknown": "x"}, {"transport": "wifi"}, {"transport": "ble"}, "bad"]
        for hw in bad:
            h = Handler({"name": "Changed", "hardware": hw})
            with mock.patch.object(driverapi, "_apply_sensord") as apply:
                driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
                self.assertEqual(h.result[0], 400, hw)
                self.assertTrue(h.result[1]["error"])
                apply.assert_not_called()
            self.assertEqual(Path(D.PREFS).read_bytes(), before)

    def test_warnings_and_reload(self):
        D.update_prefs("aht20", {"enabled": False})
        with mock.patch.object(driverapi, "_apply_sensord", return_value={"reloaded": True}) as apply:
            h = Handler({"hardware": {"bus": 0}})
            driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
            self.assertEqual(h.result[0], 200)
            apply.assert_called_once()
            self.assertTrue(any("Same I2C bus and address as aht21" in w for w in h.result[1]["warnings"]))
        D.update_prefs("aht20", {"enabled": True})
        D.update_prefs("aht21", {"enabled": False})
        self.assertTrue(any("Same I2C bus and address as aht21" in w for w in driverapi.hardware_view(D.effective("aht20"))["warnings"]))  # disabled instances count too
        D.update_prefs("aht20", {"hardware": {"bus": 31, "addr": "0x39"}})
        w = driverapi.hardware_view(D.effective("aht20"))["warnings"]
        self.assertTrue(any("fixed address" in x for x in w))
        self.assertTrue(any("/dev/i2c-31 does not exist" in x for x in w))
        D.update_prefs("bh1750", {"hardware": {"addr": "0x24"}})
        self.assertTrue(any("not a supported address" in x for x in driverapi.hardware_view(D.effective("bh1750"))["warnings"]))

    def test_pins_save_reset_and_legacy_note(self):
        default = copy.deepcopy(D.manifest("aht20")["pins"])
        self.assertEqual(D.effective("aht20")["pins"], default)
        defs = lambda: [D.to_def(e) for e in D.effective_all()]
        for e in D.effective_all():
            p = SB.paths(e["id"])["current"]
            os.makedirs(p, exist_ok=True)
            Path(p, "plugin").touch()
        D.update_prefs("aht20", {"enabled": False})
        before_conf = Path(SB.write_conf(defs())).read_text()

        pins = copy.deepcopy(default)
        pins[2].update(header_pin=5, gpio="PA11", bus_fn="SCL")
        pins.append({"header_pin": None, "gpio": None, "signal": "INT", "wire": "not connected"})
        h = Handler({"pins": pins})
        with mock.patch.object(driverapi, "_apply_sensord") as apply:
            driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
            self.assertEqual(h.result[0], 200, h.result)
            apply.assert_not_called()
        self.assertEqual(h.result[1]["pins"], pins)
        self.assertEqual(h.result[1]["pins_defaults"], default)
        self.assertEqual(json.loads(Path(D.PREFS).read_text())["sensors"]["aht20"]["pins"], pins)
        self.assertEqual(D.manifest("aht20")["pins"], default)
        self.assertEqual(Path(SB.write_conf(defs())).read_text(), before_conf)

        saved = Path(D.PREFS).read_bytes()
        for bad in ("bad", [None], [{"header_pin": 0, "signal": "SCL"}], [{"header_pin": True, "signal": "SCL"}],
                    [{"header_pin": 1.5, "signal": "SCL"}], [{"header_pin": 1, "signal": ""}],
                    [{"header_pin": 1, "gpio": "PA 18", "signal": "SCL"}],
                    [{"header_pin": 1, "signal": "SCL", "wire": "x" * 201}],
                    [{"header_pin": 1, "signal": "SCL"}] * 41):
            h = Handler({"hardware": {"bus": 2}, "pins": bad})
            driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
            self.assertEqual(h.result[0], 400, bad)
            self.assertEqual(Path(D.PREFS).read_bytes(), saved)

        D.update_prefs("aht20", {"pins": []})
        self.assertEqual(D.effective("aht20")["pins"], [])
        D.update_prefs("aht20", {"hardware": {"bus": 2}, "pins": pins})
        with mock.patch.object(driverapi, "_apply_sensord", return_value={"reloaded": True}):
            h = Handler({"hardware": None, "pins": None})
            driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
        self.assertEqual(h.result[0], 200)
        e = D.effective("aht20")
        self.assertEqual(e["pins"], default)
        self.assertEqual(e["hardware"]["bus"], 1)
        self.assertNotIn("pins", e["prefs"])

        p = D.load_prefs()
        p["sensors"]["aht20"] = {"hardware": {"bus": 2, "wiring_note": "old note"}}
        Path(D.PREFS).write_text(json.dumps(p))
        e = D.effective("aht20")
        self.assertEqual(e["hardware"]["bus"], 2)
        self.assertNotIn("wiring_note", e["hardware"])
        self.assertNotIn("wiring_note", H.schema(e["manifest"])["fields"])
        D.update_prefs("aht20", {"name": "Room"})
        self.assertEqual(D.load_prefs()["sensors"]["aht20"]["hardware"], {"bus": 2})

    def test_api_requires_disabled_sensor(self):
        D.update_prefs("bh1750", {"enabled": True})
        before = Path(D.PREFS).read_bytes()
        with mock.patch.object(driverapi, "_apply_sensord", return_value={"reloaded": True}) as apply:
            for body in ({"hardware": {"bus": 1}}, {"hardware": None}, {"pins": []}, {"pins": None},
                         {"enabled": False, "hardware": {"addr": "0x5c"}}):
                h = Handler(body)
                driverapi.handle(h, "/hub/drivers/bh1750/prefs", "PUT")
                self.assertEqual(h.result[0], 409, body)
                self.assertEqual(Path(D.PREFS).read_bytes(), before)
            apply.assert_not_called()
            h = Handler({"hardware": {"wiring_note": "legacy"}})
            driverapi.handle(h, "/hub/drivers/bh1750/prefs", "PUT")
            self.assertEqual(h.result[0], 200)
            D.update_prefs("bh1750", {"enabled": False})
            h = Handler({"hardware": {"addr": "0x5c"}})
            driverapi.handle(h, "/hub/drivers/bh1750/prefs", "PUT")
            self.assertEqual(h.result[0], 200)

    def test_connection_status(self):
        e = D.effective("bh1750")
        fresh = {"status": "working", "reason": "fresh", "age_s": 1}
        good = {"status": "ready", "error": None}
        ok = {"state": "ready", "last_rc": 0, "last_msg": "ok", "acquired": True}
        status = lambda base=fresh, live=good, rt=ok, running=True: driverapi.connection_status(e, base, live, rt, running)
        self.assertEqual(status()["status"], "working")
        failures = [
            (good, dict(ok, state="error", last_rc=-1, last_msg="BH1750 did not ACK at 0x5c"), "BH1750 did not ACK at 0x5c"),
            (good, dict(ok, state="error", last_rc=-1, last_msg="cannot open /dev/i2c-31"), "cannot open /dev/i2c-31"),
            (good, dict(ok, last_rc=-5, last_msg="read failed"), "read failed"),
            (good, dict(ok, state="starting", last_rc=-1, last_msg="BH1750 did not ACK at 0x5c"), "BH1750 did not ACK at 0x5c"),
            (good, dict(ok, state="error", last_msg="plugin exited (signal 11)"), "plugin exited (signal 11)"),
            ({"status": "error", "error": "read failed", "age_s": 900}, ok, "read failed"),
            ({"status": "ready", "error": "I/O error"}, ok, "I/O error"),
        ]
        for live, rt, reason in failures:
            with self.subTest(reason=reason):
                s = status(live=live, rt=rt)
                self.assertEqual((s["status"], s["sensor_error"]), ("disconnected", reason))
        self.assertEqual(status(running=False)["status"], "disconnected")
        stale = status(base={"status": "disconnected", "reason": "stale", "age_s": 400})
        self.assertEqual(stale["status"], "disconnected")
        self.assertIn("No recent reading", stale["sensor_error"])
        self.assertEqual(status(rt=dict(ok, state="starting", acquired=False))["status"], "starting")
        self.assertEqual(status(rt=dict(ok, acquired=False))["status"], "starting")
        self.assertEqual(status(live={"status": "error", "error": "old"}, rt=dict(ok, acquired=False))["status"], "starting")
        e["enabled"] = False
        self.assertEqual(status(rt=dict(ok, state="error", last_rc=-1))["status"], "disabled")

    def test_ui_jsdom(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        r = subprocess.run([node, "-e", "require.resolve('jsdom')"], cwd=str(ROOT), capture_output=True)
        if r.returncode:
            self.skipTest("jsdom is not installed")
        views = []
        effs = D.effective_all()
        for e in effs:
            v = {k: val for k, val in e.items() if k != "manifest"}
            v.update(manifest=e["manifest"], status="working", live=None, computed={})
            v.update(driverapi.hardware_view(e, effs))
            views.append(v)
        payload = os.path.join(TMP, "ui.json")
        Path(payload).write_text(json.dumps({"ok": True, "drivers": views, "available_i2c_buses": [0, 1],
                                            "sensord": {"running": True, "pid": 1}, "warnings": []}))
        r = subprocess.run([node, str(ROOT / "tests/test_hardware_ui.js"), payload], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_generic_transport(self):
        m = copy.deepcopy(D.manifest("aht20"))
        m["protocol"] = "mqtt"
        m["hardware"] = {"transport": "mqtt", "broker": "localhost", "topic": "room/temp"}
        m["hardware_schema"] = {"fields": {"broker": {"type": "string"}, "topic": {"type": "string"}}}
        D.validate_manifest(m, "aht20")
        ov = H.apply_patch(m, {}, {"topic": "home/my room"}, D.DriverError)
        hw = H.effective(m, {"hardware": ov})
        self.assertEqual(H.environment(hw)["SENSOR_CFG_TOPIC"], "home/my room")
        self.assertIn("topic=home%2Fmy%20room", H.encode(hw, m))


@unittest.skipUnless(shutil.which("gcc"), "gcc required")
class Runtime(unittest.TestCase):
    def test_reload_changes_environment_without_rebuilding(self):
        out = os.path.join(TMP, "bin")
        subprocess.run(["sh", str(ROOT / "sensord/build.sh"), out], check=True, capture_output=True)
        src = os.path.join(TMP, "probe.c")
        exe = os.path.join(TMP, "probe")
        Path(src).write_text(
            '#include "sensor_api.h"\n'
            'int startup(void) { ctx_set("bus", cfg_int("bus", -9)); return 0; }\n'
            'int acquire(void) { ctx_set("bus", cfg_int("bus", -9)); ctx_set("addr", cfg_int("addr", -9));'
            ' ctx_set_raw("%s", cfg_str("topic", "none")); return 0; }\n')
        subprocess.run(["gcc", "-I", str(ROOT / "sensord"), "-o", exe, src, os.path.join(out, "libsensorrt.a"), "-lm"],
                       check=True, capture_output=True)
        for sid in ("aht20", "aht21", "bh1750", "ens160"):
            c = D.c_part(D.effective(sid))
            p = os.path.join(TMP, sid + ".c")
            Path(p).write_text(SB.compose(c["startup"], c["acquire"]))
            subprocess.run(["gcc", "-Wall", "-I", str(ROOT / "sensord"), "-o", os.path.join(TMP, sid), p,
                            os.path.join(out, "libsensorrt.a"), "-lm"], check=True, capture_output=True)

        conf = os.path.join(TMP, "probe.conf")
        sock = os.path.join(TMP, "probe.sock")
        ctx = os.path.join(TMP, "probe-ctx")

        def write(hw):
            lines = ["@ctx_dir " + ctx, "@log_dir " + TMP,
                     "one 1 1000 0 5000 5000 0 %s %s" % (exe, H.encode(hw)),
                     "two 1 1000 0 5000 5000 0 %s bus=0 addr=0x23" % exe]
            Path(conf + ".tmp").write_text("\n".join(lines) + "\n")
            os.replace(conf + ".tmp", conf)

        def cmd(c):
            import socket
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(sock)
                s.sendall((c + "\n").encode())
                data = b""
                while True:
                    b = s.recv(65536)
                    if not b:
                        break
                    data += b
            return json.loads(data)

        def wait(fn):
            end = time.time() + 8
            last = None
            while time.time() < end:
                try:
                    last = fn()
                    if last:
                        return last
                except (OSError, ValueError, KeyError):
                    pass
                time.sleep(0.1)
            self.fail("timed out; last=%r" % (last,))

        write({"transport": "i2c", "bus": 1, "addr": "0x38", "topic": "room/a b"})
        env = dict(os.environ, SENSOR_CFG_INHERITED="remove-me")
        proc = subprocess.Popen([os.path.join(out, "sensord"), "-c", conf, "-s", sock], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait(lambda: os.path.exists(sock))
            def reading(name):
                return json.loads(Path(ctx, name + ".json").read_text())
            first = wait(lambda: reading("one"))
            self.assertEqual(first["values"], {"bus": 1, "addr": 56})
            self.assertEqual(first["raw"], "room/a b")
            st = {x["id"]: x for x in cmd("status")["sensors"]}
            self.assertNotIn("SENSOR_CFG_INHERITED", env_of(st["one"]["pid"]))
            inode = os.stat(exe).st_ino

            write({"transport": "i2c", "bus": 2, "addr": "0x53", "topic": "changed"})
            self.assertTrue(cmd("reload")["ok"])
            wait(lambda: reading("one")["values"] == {"bus": 2, "addr": 83})
            st2 = {x["id"]: x for x in cmd("status")["sensors"]}
            self.assertNotEqual(st["one"]["pid"], st2["one"]["pid"])
            self.assertEqual(st["two"]["pid"], st2["two"]["pid"])
            self.assertEqual(inode, os.stat(exe).st_ino)
            self.assertEqual(env_of(st2["one"]["pid"])["SENSOR_CFG_ADDR"], "0x53")

            write({"transport": "i2c"})
            cmd("reload")
            wait(lambda: reading("one")["values"] == {"bus": -9, "addr": -9})
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
