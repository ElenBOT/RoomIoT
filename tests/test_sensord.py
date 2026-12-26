"""t65u: sensord pipeline — get() dependency graph + cycles, get() checks, gcc diagnostics parsing,
C definition validation + migration, build/test/activate/rollback, the daemon itself, and C sim parity."""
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "roomiot"))
os.environ.setdefault("HUB_SENSORS", tempfile.mkdtemp(prefix="t65u-sensors-"))
SD_TMP = tempfile.mkdtemp(prefix="t65u-sd-")
os.environ["SENSORD_DATA"] = SD_TMP           # never the real data/sensord (sensorbuild reads this per call)
os.environ["SENSOR_CTX_DIR"] = tempfile.mkdtemp(prefix="t65u-ctx-")
os.environ.setdefault("ROOMIOT_PREFS", os.path.join(tempfile.mkdtemp(prefix="t92u-prefs-"), "sensor_prefs.json"))  # t92u: never touch data/sensor_prefs.json
import sensorbox  # noqa: E402
import sensorbuild as SB  # noqa: E402
import sensorpipe as P  # noqa: E402
import sensordefs as S  # noqa: E402

GCC = shutil.which("gcc") is not None
assert SB.paths()["data"] == SD_TMP and SB.paths()["sock"].startswith(SD_TMP), "test would touch the real sensord"


def sdef(did, gets, kind="sensor"):
    return {"id": did, "kind": kind, "values": [{"key": k, "get": g} for k, g in gets.items()]}


class GetGraph(unittest.TestCase):
    def test_deps(self):
        s, r = P.deps('def get():\n    return ctx["dht11"]["temp"] + 0.1*ctx["dht11"]["hum"] + value("bh1750.lux")\n')
        self.assertEqual(s, {"dht11"})
        self.assertEqual(r, {"bh1750.lux"})

    def test_order_and_cycle(self):
        a = sdef("a", {"x": 'def get():\n    return value("b.y") + 1\n'})
        b = sdef("b", {"y": 'def get():\n    return ctx["b"]["y"]\n'})
        seq = P.order(P.graph([a, b]))
        self.assertLess(seq.index("b.y"), seq.index("a.x"))
        b2 = sdef("b", {"y": 'def get():\n    return value("a.x")\n'})
        with self.assertRaises(P.PipeError) as cm:
            P.check_defs([a, b2])
        self.assertIn("cycle", str(cm.exception))
        with self.assertRaises(P.PipeError):
            P.check_defs([sdef("c", {"z": 'def get():\n    return value("nope.k")\n'})])

    def test_affected(self):
        a = sdef("a", {"x": 'def get():\n    return value("b.y") * 2\n'})
        b = sdef("b", {"y": 'def get():\n    return ctx["dht11"]["temp"]\n'})
        c = sdef("c", {"z": 'def get():\n    return ctx["c"]["z"]\n'})
        self.assertEqual(P.affected(P.graph([a, b, c]), ["dht11"]), {"a.x", "b.y"})

    def test_evaluate(self):
        d = sdef("dht11", {"temp": P.default_get("dht11", "temp"), "hum": P.default_get("dht11", "hum"),
                           "mix": 'def get():\n    return ctx["dht11"]["temp"] + 0.1*ctx["dht11"]["hum"]\n'})
        e = sdef("e", {"twice": 'def get():\n    return value("dht11.mix") * 2\n'})
        docs = {"dht11": {"ts": 100.0, "status": "ready", "values": {"temp": 25.0, "hum": 60.0}}}
        r = P.evaluate([d, e], docs)
        self.assertAlmostEqual(r["dht11.mix"]["value"], 31.0)
        self.assertAlmostEqual(r["e.twice"]["value"], 62.0)
        self.assertEqual(r["e.twice"]["ts"], 100.0)
        r = P.evaluate([d], {})
        self.assertIsNone(r["dht11.temp"]["value"])
        self.assertIn("ctx has no", r["dht11.temp"]["error"])

    def test_fresh(self):
        self.assertTrue(P.fresh({"ts": 1000, "status": "ready"}, 60, now=1100))
        self.assertFalse(P.fresh({"ts": 1000, "status": "ready"}, 60, now=1000 + 3 * 60 + 16))
        self.assertFalse(P.fresh({"ts": 1000, "status": "error"}, 60, now=1001))


class GetCheck(unittest.TestCase):
    def test_entry_get(self):
        self.assertEqual(sensorbox.check('def get():\n    return ctx["a"]["b"]\n', "get"), [])
        errs = sensorbox.check('def get():\n    return i2c.read(1)\n', "get")
        self.assertTrue(errs and errs[0]["line"] == 2 and "acquire" in errs[0]["message"])
        self.assertTrue(sensorbox.check('def get(x):\n    return 1\n', "get"))
        self.assertTrue(sensorbox.check('def read(ctx):\n    return 1\n', "get"))


class Diagnostics(unittest.TestCase):
    SAMPLE = """plugin.c: In function 'acquire':
acquire.c:12:5: error: implicit declaration of function 'ctx_sett'; did you mean 'ctx_set'? [-Wimplicit-function-declaration]
acquire.c:14:20: warning: unused variable 'q' [-Wunused-variable]
startup.c:3:1: error: expected ';' before '}' token
/tmp/x/sensor_api.h:40:8: note: declared here
/usr/bin/ld: /tmp/ccA.o: in function `acquire':
plugin.c:(.text+0x1c): undefined reference to `frobnicate'
collect2: error: ld returned 1 exit status
"""

    def test_parse(self):
        d = SB.parse_diagnostics(self.SAMPLE)
        by = [(x["area"], x["line"], x["severity"]) for x in d]
        self.assertIn(("acquire", 12, "error"), by)
        self.assertIn(("acquire", 14, "warning"), by)
        self.assertIn(("startup", 3, "error"), by)
        self.assertIn(("api", 40, "note"), by)
        link = [x for x in d if x["area"] == "link"]
        self.assertTrue(link and "frobnicate" in link[0]["message"])


class ValidateMigrate(unittest.TestCase):
    def test_validate(self):
        ok = SB.validate_c({"source": "custom", "startup": "", "acquire": "", "libs": "-lm", "enabled": True}, "x")
        self.assertEqual(ok["libs"], "-lm")
        for bad in ({"source": "root"}, {"libs": "-L/tmp -lfoo"}, {"libs": "; rm"}, {"acquire": "x" * 40000}):
            with self.assertRaises(ValueError):
                SB.validate_c(dict({"source": "custom", "startup": "", "acquire": ""}, **bad), "x")

    def test_default_templates(self):
        for did, name in SB.DEFAULT_TEMPLATE.items():
            self.assertIsNotNone(SB.template(name), name)
        self.assertTrue(SB.template("dht11_bitbang").get("disabled"))
        self.assertNotIn("PA5", SB.template("dht11_bitbang")["acquire"].replace("NOT PA5", ""))

    def test_migrate_c_idempotent(self):
        S.migrate()                                      # writes the built-in definition files
        S.migrate_readings()
        for f in Path(S.DIR).glob("*.json"):           # simulate pre-t65u files
            j = json.loads(f.read_text())
            j.pop("c", None)
            for v in j.get("values") or []:
                v.pop("get", None)
            f.write_text(json.dumps(j))
        made = S.migrate_c()
        self.assertIn("bh1750", made)
        self.assertTrue((Path(S.DIR) / "bh1750.json.pre-t65u").exists())
        self.assertEqual(S.migrate_c(), [])
        d = S.get("bh1750")
        self.assertEqual(d["c"]["template"], "bh1750_sim")
        self.assertTrue(d["values"][0]["get"].startswith("def get():"))


@unittest.skipUnless(GCC, "gcc not installed")
class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = SB.ensure_runtime()
        assert r["ok"], r.get("log")

    def test_c_unit_tests(self):
        out = tempfile.mkdtemp()
        r = subprocess.run(["sh", os.path.join(SB.SRC, "build.sh"), "test", out], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_compile_errors_and_cycle(self):
        t = SB.template("sim")
        bad = dict(SB.default_c({"id": "tb", "kind": "sensor", "mode": "simulated"}), acquire=t["acquire"] + "\nint broken( {\n")
        info = SB.compile_c("tb", SB.validate_c(bad, "tb"))
        self.assertFalse(info["ok"])
        self.assertTrue(any(e["area"] == "acquire" for e in info["errors"]))
        good = SB.validate_c(dict(bad, acquire=t["acquire"]), "tb")
        info = SB.compile_c("tb", good)
        self.assertTrue(info["ok"], info)
        r = SB.test_run("tb", 60, now=1_800_000_000)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["ctx"]["status"], "ready")
        self.assertTrue(SB.activate("tb")["ok"])
        self.assertTrue(SB.compile_c("tb", good)["ok"])
        self.assertTrue(SB.activate("tb")["ok"])
        self.assertTrue(SB.rollback("tb")["ok"])
        self.assertEqual(SB.build_c("tb")["template"], "sim")

    def test_sim_parity(self):
        """The C sims write the same numbers as the Python sims the pages use."""
        S.migrate()
        S.migrate_readings()
        for did in ("bh1750", "ens160"):
            d = S.get(did)
            c = SB.validate_c(SB.default_c(d), did)
            self.assertTrue(SB.compile_c(did, c)["ok"])
            st = d["sampling"]["interval_s"]
            for t in (1_800_000_000, 1_800_030_000, 1_800_077_777):
                ta = t - t % st
                r = SB.test_run(did, st, now=ta)
                keys, rows = S.series(d, ta, ta, st, 480)
                self.assertEqual(r["ctx"]["values"], dict(zip(keys, rows[0][1:])), (did, ta))

    def test_daemon(self):
        """sensord: ready state, ctx file per sensor, acquire gating, period command, stop."""
        did = "td"
        c = SB.validate_c(dict(SB.default_c({"id": did, "kind": "sensor", "mode": "simulated"}), enabled=True), did)
        self.assertTrue(SB.compile_c(did, c)["ok"])
        self.assertTrue(SB.activate(did)["ok"])
        d = {"id": did, "kind": "sensor", "mode": "simulated", "sampling": {"interval_s": 60, "min_interval_s": 30}, "c": c}
        SB.write_conf([d])
        SB.sensord_cmd("stop")
        st = SB.sensord_start()
        self.assertTrue(st.get("ok"), st)
        try:
            ctxf = Path(SB.ctx_dir()) / (did + ".json")
            for _ in range(50):
                if ctxf.exists():
                    break
                time.sleep(0.1)
            doc = json.loads(ctxf.read_text())
            self.assertEqual(doc["status"], "ready")
            self.assertIn("value", doc["values"])
            s = SB.sensord_cmd("status")
            me = [x for x in s["sensors"] if x["id"] == did][0]
            self.assertEqual(me["state"], "ready")
            self.assertIn("too soon", SB.sensord_cmd("acquire " + did).get("error", ""))
            self.assertFalse(SB.sensord_cmd("period %s 10" % did).get("ok"))
            self.assertTrue(SB.sensord_cmd("period %s 5000" % did).get("ok"))
        finally:
            SB.sensord_cmd("stop")


if __name__ == "__main__":
    unittest.main()
