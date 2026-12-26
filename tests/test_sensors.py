"""t59u: sensor definitions (sensordefs), the script sandbox (sensorbox) and /hub/sensors*."""
import copy
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "roomiot"))
os.environ.setdefault("HUB_SENSORS", tempfile.mkdtemp(prefix="t59u-sensors-"))
os.environ.setdefault("ROOMIOT_PREFS", os.path.join(tempfile.mkdtemp(prefix="t92u-prefs-"), "sensor_prefs.json"))  # t92u: never touch data/sensor_prefs.json
import sensorbox  # noqa: E402
import sensordefs as S  # noqa: E402
import sensordefs_builtin as B  # noqa: E402
import devreg  # noqa: E402

LATEST = {"ts": 1_800_000_000, "temp_c": 26.4, "humidity_pct": 61.0}


class TmpDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = S.DIR
        S.DIR = os.path.join(self.tmp, "sensors")
        S.sim_cache_clear()

    def tearDown(self):
        S.DIR = self.old
        shutil.rmtree(self.tmp)


def tpl(name):
    return copy.deepcopy(next(t["def"] for t in B.TEMPLATES if t["template"] == name))


class Validation(TmpDir):
    def test_builtins_and_templates_are_valid(self):
        for d in B.BUILTINS:
            c = S.validate(copy.deepcopy(d))
            self.assertEqual(c["schema_version"], 1)
            self.assertTrue(c["builtin"])
        for t in B.TEMPLATES:
            self.assertFalse(S.validate(copy.deepcopy(t["def"]))["builtin"], t["template"])

    def test_gpio_numbers(self):
        self.assertEqual(S.gpio_num("PA5"), 5)
        self.assertEqual(S.gpio_num("PG7"), 6 * 32 + 7)
        self.assertIsNone(S.gpio_num("PZ1"))
        self.assertIsNone(S.gpio_num("PA40"))
        d = tpl("dht11")
        d["pins"][0].update(gpio="pa6", num=None)
        self.assertEqual(S.validate(d)["pins"][0], {"role": "data", "gpio": "PA6", "num": 6, "dir": "inout", "pull": "up"})

    def test_rejects(self):
        def bad(mut, field_part):
            d = tpl("bh1750")
            mut(d)
            with self.assertRaises(S.DefError) as cm:
                S.validate(d)
            self.assertIn(field_part, (cm.exception.field or "") + " " + str(cm.exception))
        bad(lambda d: d.update(schema_version=2), "schema_version")
        bad(lambda d: d.update(id="Bad Id"), "id")
        bad(lambda d: d.update(id="export"), "reserved")
        bad(lambda d: d.update(name=""), "name")
        bad(lambda d: d.update(mode="real"), "mode")                      # no hardware backend
        bad(lambda d: d["protocol"].update(type="can"), "protocol.type")
        bad(lambda d: d["protocol"].update(address=0x90), "protocol.address")
        bad(lambda d: d["protocol"].update(bus=9), "protocol.bus")
        bad(lambda d: d.update(protocol={"type": "uart", "baud": 1234}), "protocol.baud")
        bad(lambda d: d.update(protocol={"type": "spi", "mode": 4}), "protocol.mode")
        bad(lambda d: d.update(pins=[{"role": "x", "gpio": "PA5", "num": 6}]), "num")
        bad(lambda d: d.update(pins=[{"role": "x", "gpio": "PQ1"}]), "gpio")
        bad(lambda d: d.update(pins=[{"role": "x", "gpio": "PA1"}, {"role": "x", "gpio": "PA2"}]), "twice")
        bad(lambda d: d.update(pins=[{"role": "x", "gpio": "PA1", "pull": "sideways"}]), "pull")
        bad(lambda d: d.update(sampling={"interval_s": 5, "min_s": 30, "max_s": 60}), "interval_s")
        bad(lambda d: d.update(sampling={"min_s": 90, "max_s": 60}), "min_s")
        bad(lambda d: d.update(values=[]), "values")
        bad(lambda d: d.update(values=[{"key": "Lux"}]), "key")
        bad(lambda d: d.update(values=[{"key": "a"}, {"key": "a"}]), "twice")
        bad(lambda d: d.update(values=[{"key": "a", "color": "red"}]), "color")
        bad(lambda d: d.update(values=[{"key": "a", "min": 5, "max": 1}]), "min")
        bad(lambda d: d.update(script="import os\ndef read(ctx):\n    return {}"), "script")
        bad(lambda d: d.update(script=None), "script")
        bad(lambda d: d["test"].update(mock="x"), "test.mock")
        d = tpl("dht11")
        d["pins"] = []
        with self.assertRaises(S.DefError):
            S.validate(d)                                                  # gpio-1wire needs a data pin

    def test_builtin_identity_is_locked(self):
        d = S.builtin("dht11")
        d.update(mode="simulated", model="AHT21", pins=[{"role": "data", "gpio": "PA6"}])
        c = S.validate(d)
        self.assertEqual((c["mode"], c["model"], c["pins"][0]["gpio"]), ("real", "DHT11", "PA5"))
        d = S.builtin("bh1750")
        d["values"] = [dict(d["values"][0], key="light")]
        with self.assertRaises(S.DefError):
            S.validate(d)                                                  # pages need 'lux'
        d = S.builtin("bh1750")
        d["values"][0]["label"] = "亮度"
        d["notes"] = "edited"
        self.assertEqual(S.validate(d)["values"][0]["label"], "亮度")

    def test_script_errors_have_lines(self):
        d = tpl("sim")
        d["script"] = "def read(ctx):\n    x = 1\n    return ().__class__\n"
        with self.assertRaises(S.DefError) as cm:
            S.validate(d)
        self.assertEqual(cm.exception.line, 3)


class Sandbox(unittest.TestCase):
    def run_s(self, src, keys=("a",), **kw):
        job = {"script": src, "keys": list(keys), "t": 1_800_000_000}
        job.update(kw)
        return sensorbox.run(job)

    def test_static_check_blocks_escapes(self):
        cases = {
            "import os": "import",
            "from os import path": "import",
            "def read(ctx):\n    return open('/etc/passwd')": "open",
            "def read(ctx):\n    return eval('1')": "eval",
            "def read(ctx):\n    return getattr(ctx, 'x')": "getattr",
            "def read(ctx):\n    return ().__class__.__bases__": "_",
            "def read(ctx):\n    return __import__('os')": "_",
            "def read(ctx):\n    return '{0.__class__}'.format(1)": "format",
            "def read(ctx):\n    return gpio.nope()": "does not exist",
            "def read(ctx):\n    return (lambda: 1)()": "lambda",
            "def read(ctx):\n    try:\n        pass\n    except Exception:\n        pass": "try",
            "def read(ctx):\n    with x as y:\n        pass": "with",
            "class A:\n    pass\ndef read(ctx):\n    return {}": "class",
            "def read(ctx):\n    global g\n    return {}": "global",
            "def read(ctx):\n    math = 1\n    return {}": "reassigned",
            "x = gpio.read(5)\ndef read(ctx):\n    return {}": "constants",
            "def other(ctx):\n    return {}": "define read",
            "def read(ctx):\n    return b'x'": "bytes",
            "def read(ctx, extra):\n    return {}": "one argument",
            "def read(ctx):\n  return {": "syntax",
            "": "empty",
        }
        for src, frag in cases.items():
            errs = sensorbox.check(src)
            self.assertTrue(errs, src)
            self.assertIn(frag, errs[0]["message"] + " ".join(e["message"] for e in errs), src)
            self.assertIsNotNone(errs[0]["line"], src)
        self.assertEqual(sensorbox.check("A = 3\ndef read(ctx):\n    xs = [1, 2]\n    xs.append(A)\n    return {'a': sum(xs)}"), [])

    def test_runs_and_returns_values(self):
        r = self.run_s("def read(ctx):\n    log('t', ctx['t'])\n    return {'a': rnd(2.5)}")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["values"], {"a": 3})            # JS-style half-up rounding
        self.assertEqual(r["log"], ["t 1800000000.0"])

    def test_timeout_and_limits(self):
        t = time.time()
        r = self.run_s("def read(ctx):\n    while True:\n        pass")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["kind"], "timeout")
        self.assertLess(time.time() - t, sensorbox.TIMEOUT_S + 3)
        r = self.run_s("def read(ctx):\n    x = [0] * (10 ** 9)\n    return {}")
        self.assertFalse(r["ok"])
        self.assertIn(r["error"]["kind"], ("runtime", "crash"))
        r = self.run_s("def f(n):\n    return f(n + 1)\ndef read(ctx):\n    return {'a': f(0)}")
        self.assertFalse(r["ok"])

    def test_runtime_errors_point_at_the_line(self):
        r = self.run_s("def read(ctx):\n    x = 1\n    return {'a': x / 0}")
        self.assertEqual((r["ok"], r["error"]["line"]), (False, 3))
        r = self.run_s("def read(ctx):\n    fail('no sensor')")
        self.assertEqual((r["error"]["kind"], r["error"]["message"], r["error"]["line"]), ("sensor", "no sensor", 2))
        r = self.run_s("def read(ctx):\n    return 5")
        self.assertIn("must return a dict", r["error"]["message"])
        r = self.run_s("def read(ctx):\n    return {'a': 'x'}")
        self.assertIn("finite number", r["error"]["message"])
        r = self.run_s("def read(ctx):\n    return {'a': 1, 'zz': 2}")
        self.assertTrue(r["ok"])
        self.assertTrue(r["warnings"])

    def test_no_os_file_or_network_reach(self):
        for src in ("def read(ctx):\n    return {'a': len(str(sim))}",
                    "def read(ctx):\n    m = math\n    return {'a': 1}"):
            r = self.run_s(src)
            self.assertTrue(r["ok"], r)
        # the child runs with no file-size budget: even a bug in a helper cannot write files
        r = self.run_s("def read(ctx):\n    return {'a': len(ctx.keys())}")
        self.assertTrue(r["ok"], r)

    def test_mock_buses(self):
        r = self.run_s("def read(ctx):\n    i2c.write(0x40, [1, 2])\n    return {'a': u16be(i2c.read(0x40, 0, 2))}",
                       mock={"i2c": {"0x40": {"0x00": [1, 2]}}})
        self.assertEqual(r["values"], {"a": 258})
        self.assertEqual(r["writes"], [{"bus": "i2c", "addr": "0x40", "data": [1, 2]}])
        r = self.run_s("def read(ctx):\n    return {'a': i2c.read(0x41, 0, 1)[0]}")
        self.assertIn("no device", r["error"]["message"])
        r = self.run_s("def read(ctx):\n    sleep_ms(6000)\n    return {}", keys=())
        self.assertIn("5 s", r["error"]["message"])


class Templates(TmpDir):
    EXPECT = {"dht11": {"temp": 25.3, "hum": 61}, "dht22": {"temp": 25.1, "hum": 58.8}, "bh1750": {"lux": 250},
              "ens160": {"eco2": 600, "tvoc": 150, "aqi": 2}, "aht21": {"temp": 24.6, "hum": 58.2},
              "i2c-reg": {"value": 24.58}, "uart": {"co2": 600}, "analog": {"moisture": 69}}

    def test_every_template_test_reads(self):
        for t in B.TEMPLATES:
            r = S.test_read(copy.deepcopy(t["def"]))
            self.assertTrue(r["ok"], (t["template"], r))
            for k, v in self.EXPECT.get(t["template"], {}).items():
                self.assertEqual(r["values"][k], v, t["template"])
        r = S.test_read(tpl("sim"), t=1_800_000_000)
        self.assertTrue(0 <= r["values"]["value"] <= 100)

    def test_builtin_test_reads(self):
        r = S.test_read(S.builtin("dht11"), latest=LATEST)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["values"]["temp"], r["values"]["hum"]), (26.4, 61))
        self.assertIn("/dev/mem not touched", r["note"])
        self.assertEqual(r["reading_ts"], LATEST["ts"])
        r = S.test_read(S.builtin("dht11"), latest=None, latest_err="down")
        self.assertFalse(r["ok"])
        self.assertIn("no reading", r["error"])
        for did in ("bh1750", "ens160", "ir-led", "rf433"):
            self.assertTrue(S.test_read(S.builtin(did))["ok"], did)

    def test_test_read_reports_script_errors_with_line(self):
        d = tpl("sim")
        d["script"] = "def read(ctx):\n    x = 1\n    y = nope\n    return {}"
        r = S.test_read(d)
        self.assertFalse(r["ok"])
        self.assertEqual(r["line"], 3)
        d["script"] = "def read(ctx):\n    import os"
        r = S.test_read(d)
        self.assertEqual((r["stage"], r["line"]), ("check", 2))

    def test_out_of_range_warns(self):
        d = tpl("sim")
        d["script"] = "def read(ctx):\n    return {'value': 500}"
        r = S.test_read(d)
        self.assertTrue(r["ok"])
        self.assertIn("outside", " ".join(r["warnings"]))


class StoreMigrateFallback(TmpDir):
    @unittest.skip("t92u: built-in sensors are driver manifests (tests/test_drivers.py)")
    def test_missing_folder_uses_builtins(self):
        st = S.load_all()
        self.assertEqual([d["id"] for d in st["defs"]], S.BUILTIN_IDS)
        self.assertTrue(all(d["source"] == "builtin" for d in st["defs"]))
        self.assertIn("missing", st["warnings"][0])

    @unittest.skip("t92u: migrate() skips driver ids")

    def test_migrate_writes_once_and_never_overwrites(self):
        self.assertEqual(S.migrate(), S.BUILTIN_IDS)
        p = Path(S.DIR, "bh1750.json")
        doc = json.loads(p.read_text())
        self.assertEqual(doc["model"], "BH1750")
        self.assertNotIn("builtin", doc)
        doc["notes"] = "mine"
        p.write_text(json.dumps(doc))
        self.assertEqual(S.migrate(), [])
        self.assertEqual(S.get("bh1750")["notes"], "mine")
        self.assertEqual(S.get("bh1750")["source"], "file")

    @unittest.skip("t92u: built-in sensors are driver manifests; sensors/*.json migration no longer applies to them")

    def test_migrate_english_renames_only_the_old_defaults(self):
        S.migrate()
        p = Path(S.DIR, "bh1750.json")
        doc = json.loads(p.read_text())
        old_name, old_label = "BH1750 \u5149\u5f37\u5ea6", "\u7167\u5ea6"          # what t59u wrote
        doc["name"], doc["values"][0]["label"] = old_name, old_label
        doc["notes"] = "\u6211\u81ea\u5df1\u5beb\u7684\u5099\u8a3b"                # user-authored: must stay
        p.write_text(json.dumps(doc, ensure_ascii=False))
        self.assertEqual(S.migrate_english(), ["bh1750"])
        new = json.loads(p.read_text())
        self.assertEqual((new["name"], new["values"][0]["label"]), ("BH1750 light", "Illuminance"))
        self.assertEqual(new["notes"], doc["notes"])
        self.assertEqual(json.loads(Path(S.DIR, "bh1750.json.pre-t60u").read_text())["name"], old_name)   # backup kept
        self.assertEqual(S.migrate_english(), [])                                                        # idempotent
        self.assertEqual(S.get("bh1750")["name"], "BH1750 light")

    @unittest.skip("t92u: built-in sensors are driver manifests, not sensors/*.json files")

    def test_corrupt_files_fall_back(self):
        S.migrate()
        Path(S.DIR, "ens160.json").write_text("{broken")
        Path(S.DIR, "dht11.json").write_text(json.dumps({"schema_version": 1, "id": "dht11"}))
        Path(S.DIR, "mine.json").write_text("[]")
        st = S.load_all()
        by = {d["id"]: d for d in st["defs"]}
        self.assertEqual(by["ens160"]["source"], "builtin-fallback")
        self.assertEqual(by["dht11"]["source"], "builtin-fallback")
        self.assertNotIn("mine", by)
        self.assertEqual(len(st["warnings"]), 3)
        # the registry still works and still says DHT11 / ENS160
        reg = devreg.validate(devreg.defaults())
        self.assertEqual([d["source"]["model"] for d in reg["devices"]][:4], ["DHT11", "IR LED (dry-run)", "BH1750", "ENS160"])

    def test_save_create_bak_archive(self):
        d = tpl("aht21")
        with self.assertRaises(S.DefError):
            S.save(d)                                    # PUT needs an existing id
        c, confl = S.save(d, create=True)
        self.assertEqual(c["source"], "file")
        with self.assertRaises(S.DefError):
            S.save(d, create=True)                       # POST refuses an existing id
        d["notes"] = "v2"
        S.save(d)
        self.assertTrue(Path(S.DIR, "aht21.json.bak").exists())
        self.assertEqual(json.loads(Path(S.DIR, "aht21.json.bak").read_text())["notes"], "")
        where = S.archive("aht21")
        self.assertTrue(Path(S.DIR, where).exists())
        self.assertIsNone(S.get("aht21"))
        with self.assertRaises(S.DefError):
            S.archive("dht11")

    @unittest.skip("t92u: built-in models come from drivers/<id>/manifest.json (tests/test_drivers.py)")

    def test_registry_reads_models_from_definitions(self):
        S.migrate()
        d = S.get("bh1750")
        d["model"] = "BH1750FVI"
        S.save(d)
        reg = devreg.validate(devreg.defaults())
        self.assertEqual(next(x for x in reg["devices"] if x["id"] == "light")["source"]["model"], "BH1750FVI")
        self.assertEqual(next(x for x in reg["devices"] if x["id"] == "light")["sensor"], "bh1750")
        # a user device linked to a definition takes its model / kind
        S.save(tpl("bh1750"), create=True)
        r = devreg.defaults()
        r["devices"].append({"id": "lux2", "type": "light", "name": "2F", "page": "light.html?dev=lux2",
                             "nav": {"visible": True, "order": 9}, "sensor": "bh1750-2", "source": {"kind": "simulated"}})
        x = next(x for x in devreg.validate(r)["devices"] if x["id"] == "lux2")
        self.assertEqual((x["sensor"], x["source"]["kind"]), ("bh1750-2", "not_wired"))
        r["devices"][-1]["sensor"] = "dht11"
        with self.assertRaises(devreg.RegistryError):
            devreg.validate(r)                           # a temp_hum definition on a light device

    def test_user_sim_values_extend_the_catalog(self):
        d = tpl("sim")
        d["id"] = "desk"
        S.save(d, create=True)
        cat = devreg.values_catalog()
        self.assertIn("desk.value", cat)
        self.assertEqual(cat["desk.value"]["src"], "desk")
        lay = {"values": ["temp", "desk.value"], "tiles": ["desk.value"], "charts": []}
        self.assertEqual(devreg.validate_layout(lay, "p", cat)["values"], ["temp", "desk.value"])


class Conflicts(TmpDir):
    def test_pins_and_addresses(self):
        defs = [S.builtin(i) for i in S.BUILTIN_IDS]
        self.assertEqual([c for c in S.conflicts(defs) if c["severity"] != "info"], [])
        d = tpl("dht11")
        d["pins"][0].update(gpio="PA5", num=5)
        c = S.conflicts(defs + [S.validate(d)])
        self.assertTrue(any(x["severity"] == "error" and x["pin"] == "PA5" for x in c), c)   # DHT11 is real on PA5
        with self.assertRaises(S.DefError) as cm:
            S.save(d, create=True)
        self.assertTrue(cm.exception.as_dict()["error"].startswith("pin conflict"))
        u = tpl("uart")
        u["protocol"]["port"] = "ttyS0"                    # UART0 RX = PA5
        self.assertTrue(any(x["severity"] == "error" for x in S.conflicts(defs + [S.validate(u)])))
        b = tpl("bh1750")                                  # same address as the simulated BH1750
        c = S.conflicts(defs + [S.validate(b)])
        self.assertTrue(any("address 0x23" in x["message"] and x["severity"] == "warning" for x in c), c)
        e = tpl("ens160")
        e["protocol"]["address"] = 0x52
        self.assertFalse([x for x in S.conflicts(defs + [S.validate(e)]) if x["severity"] in ("error", "warning")])
        g = tpl("i2c-reg")
        g["pins"] = [{"role": "int", "gpio": "PA12"}]      # I2C0 SDA used as a plain GPIO
        self.assertTrue(any(x["pin"] == "PA12" for x in S.conflicts(defs + [S.validate(g)])))
        r = tpl("sim")
        r["pins"] = [{"role": "led", "gpio": "PA17", "dir": "out"}]
        self.assertTrue(any("reserved" in x["message"] for x in S.conflicts([S.validate(r)])))


class ExportImport(TmpDir):
    @unittest.skip("t92u: sensor export/import was removed")
    def test_round_trip(self):
        S.migrate()
        S.save(tpl("aht21"), create=True)
        bundle = S.export_bundle(S.load_all()["defs"])
        self.assertEqual((bundle["format"], bundle["schema_version"]), ("roomiot-sensors", 1))
        self.assertEqual(len(bundle["sensors"]), len(S.BUILTIN_IDS) + 1)
        self.assertNotIn("source", bundle["sensors"][0])
        txt = json.dumps(bundle, ensure_ascii=False)
        before = {d["id"]: S.export_one(d) for d in S.load_all()["defs"]}
        shutil.rmtree(S.DIR)
        res = S.import_defs(json.loads(txt), dry=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["written"], [])
        self.assertFalse(os.path.exists(os.path.join(S.DIR, "aht21.json")))
        res = S.import_defs(json.loads(txt))
        self.assertTrue(res["ok"], res)
        after = {d["id"]: S.export_one(d) for d in S.load_all()["defs"]}
        self.assertEqual(before, after)
        # again without overwrite: refused, nothing written
        res = S.import_defs(json.loads(txt))
        self.assertFalse(res["ok"])
        self.assertTrue(all("already exists" in (r.get("error") or "") for r in res["results"]))
        self.assertTrue(S.import_defs(json.loads(txt), overwrite=True)["ok"])

    def test_single_and_all_or_nothing(self):
        one = tpl("uart")
        self.assertEqual(S.import_defs(one)["written"], ["mhz19"])
        bad = {"format": "roomiot-sensors", "schema_version": 1, "sensors": [tpl("analog"), dict(tpl("sim"), id="Bad")]}
        res = S.import_defs(bad)
        self.assertFalse(res["ok"])
        self.assertIsNone(S.get("soil"))                  # the good one was not written either
        with self.assertRaises(S.DefError):
            S.import_defs({"format": "roomiot-sensors", "schema_version": 9, "sensors": [one]})
        with self.assertRaises(S.DefError):
            S.import_defs([1, 2])


class SimSeries(TmpDir):
    def test_series_cached_and_aligned(self):
        d = S.builtin("bh1750")
        keys, rows = S.series(d, 1_800_000_010, 1_800_003_600, 60, 480)
        self.assertEqual(keys, ["lux"])
        self.assertEqual(rows[0][0], 1_800_000_060)
        self.assertEqual(len(rows), 60)
        t = time.time()
        keys, rows2 = S.series(d, 1_800_000_010, 1_800_003_600, 60, 480)
        self.assertLess(time.time() - t, 0.05)            # cached: no sandbox run
        self.assertEqual(rows, rows2)
        with self.assertRaises(S.DefError):
            S.series(d, 0, 10 ** 9, 1, 0)
        v = S.values_now([S.builtin("bh1750"), S.builtin("ens160"), S.builtin("dht11")], 480, now=1_800_000_030)
        self.assertEqual(set(v), {"bh1750", "ens160"})
        self.assertEqual(v["bh1750"]["t"], 1_800_000_000)

    def test_same_numbers_as_the_old_browser_demo(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        now = 1_796_500_000 - 1_796_500_000 % 60
        frm = now - 3 * 86400
        js = json.loads(subprocess.run(["node", str(HERE / "sim_parity.js"), str(frm), str(now), "60"],
                                       capture_output=True, text=True, check=True,
                                       env=dict(os.environ, TZ="Asia/Taipei")).stdout)
        _, lux = S.series(S.builtin("bh1750"), frm, now, 60, 480)
        _, air = S.series(S.builtin("ens160"), frm, now, 60, 480)
        self.assertEqual(len(js), len(lux))
        bad = [(j, l, a) for j, l, a in zip(js, lux, air) if j[1] != l[1] or j[2:] != a[1:]]
        self.assertEqual(bad, [])


class _Up(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/current"):
            o = {"reading": {"ts": int(time.time()) - 10, "temp": 27.2, "hum": 55.0}, "error": None}
        elif self.path.startswith("/api/config"):
            o = {"sample_interval_s": 60, "store_interval_s": 60}
        elif self.path.startswith("/api/stats"):
            o = {"count": 1, "first_ts": 0, "db_bytes": 1}
        else:
            self.send_response(404)
            self.end_headers()
            return
        b = json.dumps(o).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ.setdefault("CTL_DATA", cls.tmp)
        import server as devserver
        cls.ds = devserver
        cls.old = (S.DIR, devserver.UPSTREAM, devreg.PATH, devreg.SETTINGS_PATH)
        S.DIR = os.path.join(cls.tmp, "sensors")
        devreg.PATH = os.path.join(cls.tmp, "devices.json")
        devreg.SETTINGS_PATH = os.path.join(cls.tmp, "dev_settings.json")
        cls.up = socketserver.TCPServer(("127.0.0.1", 0), _Up)
        threading.Thread(target=cls.up.serve_forever, daemon=True).start()
        devserver.UPSTREAM = "http://127.0.0.1:%d" % cls.up.server_address[1]

        class S4(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
        cls.srv = S4(("127.0.0.1", 0), devserver.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.up.shutdown()
        S.DIR, cls.ds.UPSTREAM, devreg.PATH, devreg.SETTINGS_PATH = cls.old
        shutil.rmtree(cls.tmp)

    def req(self, path, method="GET", body=None):
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        r = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=40) as f:
                return f.status, f.read(), dict(f.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def j(self, *a, **kw):
        code, b, _ = self.req(*a, **kw)
        return code, json.loads(b)

    @unittest.skip("t92u: /hub/sensors/conflicts was removed (410); pins live in drivers/<id>/manifest.json")

    def test_conflicts_endpoint(self):
        code, j = self.j("/hub/sensors/templates/dht11")
        d = j["def"]
        d["pins"][0] = {"role": "data", "gpio": "PA5", "dir": "in", "pull": "up"}
        code, j = self.j("/hub/sensors/conflicts", "POST", {"def": d})
        self.assertEqual(code, 200, j)
        hard = [c for c in j["conflicts"] if c["severity"] == "error"]
        self.assertTrue(hard and hard[0]["pin"] == "PA5" and "dht11" in hard[0]["defs"], j)
        code, j = self.j("/hub/sensors", "POST", d)                     # saving it is refused
        self.assertEqual(code, 400)
        self.assertIn("pin conflict", j.get("error", ""))
        d["pins"][0]["gpio"] = "PA6"
        code, j = self.j("/hub/sensors/conflicts", "POST", {"def": d})
        self.assertEqual([c["severity"] for c in j["conflicts"]], ["info"])   # 26-pin header not soldered
        code, j = self.j("/hub/sensors/conflicts", "POST", {"def": {"id": "Bad Id"}})
        self.assertEqual((code, j["ok"], j["field"]), (200, False, "id"))   # editor shows the field error

    def test_list_get_create_put_archive(self):
        code, j = self.j("/hub/sensors")
        self.assertEqual(code, 200)
        self.assertEqual([d["id"] for d in j["defs"]][:len(S.BUILTIN_IDS)], S.BUILTIN_IDS)
        self.assertIn("i2c", j["protocols"])
        self.assertIn("PA5", [p["gpio"] for p in j["board"]["pins"]])
        self.assertIn("sim", j["api"]["namespaces"])
        self.assertEqual(len(j["templates"]), len(B.TEMPLATES))
        code, j = self.j("/hub/sensors/templates/aht21")
        self.assertEqual((code, j["def"]["model"]), (200, "AHT21"))
        d = j["def"]
        code, j = self.j("/hub/sensors", "POST", d)
        self.assertEqual(code, 200, j)
        code, j = self.j("/hub/sensors", "POST", d)
        self.assertEqual(code, 400)
        d["notes"] = "edited"
        code, j = self.j("/hub/sensors/aht21", "PUT", d)
        self.assertEqual((code, j["def"]["notes"]), (200, "edited"))
        code, j = self.j("/hub/sensors/other", "PUT", d)
        self.assertEqual(code, 400)
        code, j = self.j("/hub/sensors/aht21")
        self.assertEqual(j["def"]["notes"], "edited")
        code, j = self.j("/hub/sensors/aht21/archive", "POST", {})
        self.assertEqual(code, 200, j)
        self.assertEqual(self.j("/hub/sensors/aht21")[0], 404)
        self.assertEqual(self.j("/hub/sensors/dht11/archive", "POST", {})[0], 400)
        self.assertEqual(self.req("/hub/sensors/dht11", "DELETE")[0], 405)
        self.assertEqual(self.req("/hub/sensors", "PUT", {})[0], 405)
        code, j = self.j("/hub/sensors", "POST", b"{bad")
        self.assertEqual(code, 400)

    def test_test_read_and_check(self):
        code, j = self.j("/hub/sensors/test", "POST", {"def": S.builtin("dht11")})
        self.assertEqual(code, 200)
        self.assertTrue(j["ok"], j)
        self.assertEqual((j["values"]["temp"], j["values"]["hum"]), (27.2, 55))   # from the fake /api/current
        code, j = self.j("/hub/sensors/test", "POST", {"def": tpl("ens160")})
        self.assertEqual(j["values"], {"eco2": 600, "tvoc": 150, "aqi": 2})
        bad = tpl("sim")
        bad["script"] = "def read(ctx):\n    while True:\n        pass"
        code, j = self.j("/hub/sensors/test", "POST", {"def": bad})
        self.assertEqual((j["ok"], j["error_kind"]), (False, "timeout"))
        code, j = self.j("/hub/sensors/check", "POST", {"script": "def read(ctx):\n    import os"})
        self.assertEqual((j["ok"], j["errors"][0]["line"]), (False, 2))

    @unittest.skip("t92u: sensor export/import was removed (410)")

    def test_export_import_routes(self):
        code, b, h = self.req("/hub/sensors/export")
        self.assertEqual(code, 200)
        self.assertIn("attachment", h.get("Content-Disposition", ""))
        bundle = json.loads(b)
        self.assertEqual(bundle["format"], "roomiot-sensors")
        code, b, h = self.req("/hub/sensors/bh1750/export")
        self.assertIn('bh1750.json', h.get("Content-Disposition", ""))
        one = json.loads(b)
        one["id"] = "bh-copy"
        one["protocol"]["address"] = 0x5c
        code, j = self.j("/hub/sensors/import?dry=1", "POST", one)
        self.assertEqual((code, j["ok"], j["written"]), (200, True, []))
        code, j = self.j("/hub/sensors/import", "POST", one)
        self.assertEqual(j["written"], ["bh-copy"])
        code, j = self.j("/hub/sensors/import", "POST", bundle)
        self.assertEqual(code, 200, j)                    # built-ins had no file yet: written
        code, j = self.j("/hub/sensors/import", "POST", bundle)
        self.assertEqual(code, 400)                       # now they exist, no overwrite
        code, j = self.j("/hub/sensors/import?overwrite=1", "POST", bundle)
        self.assertEqual(code, 200, j)
        self.j("/hub/sensors/bh-copy/archive", "POST", {})

    def test_series_and_values(self):
        now = int(time.time())
        code, j = self.j("/hub/sensors/bh1750/series?from=%d&to=%d&step=60&tz=480" % (now - 3600, now))
        self.assertEqual(code, 200, j)
        self.assertEqual(j["keys"], ["lux"])
        self.assertTrue(55 <= len(j["rows"]) <= 61)
        self.assertEqual(self.j("/hub/sensors/dht11/series")[0], 400)   # real: use /api/history
        code, j = self.j("/hub/sensors/values?tz=480")
        self.assertEqual(set(j["values"]), {"bh1750", "ens160"})

    def test_settings_rate_lands_in_definition(self):
        code, j = self.j("/hub/settings", "PUT", {"sampling": {"light": {"interval_s": 90}}})
        self.assertEqual(code, 200, j)
        self.assertEqual(self.j("/hub/sensors/bh1750")[1]["def"]["sampling"]["interval_s"], 90)
        code, j = self.j("/hub/settings")
        self.assertEqual(j["sensors"]["light"]["model"], "BH1750")
        self.assertEqual(j["settings"]["sampling"]["light"]["interval_s"], 90)
        self.j("/hub/settings", "PUT", {"sampling": {"light": {"interval_s": 60}}})

    def test_api_delete_still_blocked(self):
        self.assertEqual(self.req("/api/delete", "POST", {})[0], 405)
        self.assertEqual(self.req("/api/delete?x=1")[0], 403)


if __name__ == "__main__":
    unittest.main()
