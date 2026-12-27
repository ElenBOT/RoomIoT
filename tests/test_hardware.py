"""Two-layer hardware configuration: validation, warnings, persistence and runtime reload.
Run: python3 tests/test_hardware.py (isolated temporary files and a separate sensord)."""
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
os.environ["ROOMIOT_PREFS"] = os.path.join(TMP, "sensor_prefs.json")
os.environ["SENSORD_DATA"] = os.path.join(TMP, "sensord")
os.environ["SENSOR_CTX_DIR"] = os.path.join(TMP, "ctx")
sys.path.insert(0, str(ROOT / "roomiot"))

import drivers as D
import driverapi
import hardware as H
import sensorbuild as SB
import sensordefs as S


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
        self.assertEqual((e["hardware"]["bus"], e["hardware"]["addr"], e["hardware"]["wiring_note"]), (1, "0x5c", "desk"))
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
        D.update_prefs("aht20", {"name": "Room"})
        before = Path(D.PREFS).read_bytes()
        bad = [{"bus": v} for v in (-1, 32, 1.5, 1.0, True, "", "abc", "-1", "1.2", [], {})]
        bad += [{"addr": v} for v in ("", "38", "0x", "0xGG", "0x02", "0x78", "0xff", 56, True)]
        bad += [{"unknown": "x"}, {"transport": "mqtt"}, {"wiring_note": "x" * 201}, "bad"]
        for hw in bad:
            h = Handler({"name": "Changed", "hardware": hw})
            with mock.patch.object(driverapi, "_apply_sensord") as apply:
                driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
                self.assertEqual(h.result[0], 400, hw)
                self.assertTrue(h.result[1]["error"])
                apply.assert_not_called()
            self.assertEqual(Path(D.PREFS).read_bytes(), before)

    def test_warnings_and_reload(self):
        with mock.patch.object(driverapi, "_apply_sensord", return_value={"reloaded": True}) as apply:
            h = Handler({"hardware": {"bus": 0}})
            driverapi.handle(h, "/hub/drivers/aht20/prefs", "PUT")
            self.assertEqual(h.result[0], 200)
            apply.assert_called_once()
            self.assertTrue(any("Conflict" in w and "aht21" in w for w in h.result[1]["warnings"]))
        D.update_prefs("aht21", {"enabled": False})
        self.assertFalse(any("Conflict" in w for w in driverapi.hardware_view(D.effective("aht20"))["warnings"]))
        D.update_prefs("aht20", {"hardware": {"bus": 31, "addr": "0x39"}})
        w = driverapi.hardware_view(D.effective("aht20"))["warnings"]
        self.assertTrue(any("fixed address" in x for x in w))
        self.assertTrue(any("/dev/i2c-31 does not exist" in x for x in w))
        D.update_prefs("bh1750", {"hardware": {"addr": "0x24"}})
        self.assertTrue(any("not a supported address" in x for x in driverapi.hardware_view(D.effective("bh1750"))["warnings"]))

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
