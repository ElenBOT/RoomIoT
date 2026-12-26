"""t61u: pinout map, pin labels, per-reading scripts + reading APIs, value() references with
cycle detection, migration of single read() definitions."""
import copy
import http.server
import json
import os
import shutil
import socketserver
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "roomiot"))
os.environ.setdefault("HUB_SENSORS", tempfile.mkdtemp(prefix="t61u-sensors-"))
os.environ.setdefault("ROOMIOT_PREFS", os.path.join(tempfile.mkdtemp(prefix="t92u-prefs-"), "sensor_prefs.json"))  # t92u: never touch data/sensor_prefs.json
import sensordefs as S  # noqa: E402
import devreg  # noqa: E402
from test_sensors import _Up  # noqa: E402

LATEST = {"ts": 1_800_000_000, "temp_c": 26.4, "humidity_pct": 61.0}


def sim(did, script_val="21.5", extra=None):
    d = S.template("sim")
    d = copy.deepcopy(d)
    d["id"], d["name"] = did, did
    d["values"] = [{"key": "value", "label": "Value", "unit": "", "decimals": 1,
                    "script": "def read(ctx):\n    return %s\n" % script_val}]
    if extra:
        d.update(extra)
    return d


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (S.DIR, S.REAL_LATEST, S.REAL_SERIES)
        S.DIR = os.path.join(self.tmp, "sensors")
        S.REAL_LATEST = lambda: dict(LATEST)
        S.REAL_SERIES = lambda frm, to: [(t, 25.0, 60.0) for t in range(int(frm) - int(frm) % 60, int(to) + 1, 60)]
        S.sim_cache_clear()
        S.migrate()

    def tearDown(self):
        S.DIR, S.REAL_LATEST, S.REAL_SERIES = self.old
        S.sim_cache_clear()
        shutil.rmtree(self.tmp)


class PinMap(Tmp):
    def test_headers_and_owners(self):
        pm = S.pinmap()
        heads = {h["id"]: h for h in pm["headers"]}
        h26 = heads["26-pin"]["pins"]
        self.assertEqual([p["pos"] for p in h26], list(range(1, 27)))
        self.assertEqual((h26[0]["name"], h26[0]["kind"]), ("3.3V", "power"))
        self.assertEqual((h26[5]["name"], h26[5]["kind"]), ("GND", "ground"))
        self.assertEqual((h26[2]["name"], h26[4]["name"], h26[25]["name"]), ("PA12", "PA11", "PA10"))
        self.assertEqual(heads["debug"]["pins"][1]["name"], "PA5")
        self.assertTrue(heads["debug"]["populated"])
        self.assertFalse(heads["26-pin"]["populated"])
        own = pm["owners"]["PA5"]
        self.assertEqual(own[0]["sensor"], "dht11")
        self.assertRegex(own[0]["color"], r"^#[0-9a-f]{6}$")
        dh = next(x for x in pm["sensors"] if x["id"] == "dht11")
        self.assertEqual(dh["pins"], ["PA5"])
        self.assertIn("PA5", pm["note"])

    def test_i2c_claims_bus_pins_and_label_is_kept(self):
        d = S.template("aht21")
        d["id"] = "aht"
        S.save(d, create=True)
        pm = S.pinmap()
        self.assertIn("aht", [o["sensor"] for o in pm["owners"]["PA11"]])
        self.assertTrue(all(o["shared"] == "i2c0" for o in pm["owners"]["PA11"]))
        d = S.get("dht11")
        d["pins"][0]["label"] = "DAT"
        S.save(d)
        self.assertEqual(S.get("dht11")["pins"][0]["label"], "DAT")
        self.assertEqual(S.pinmap()["owners"]["PA5"][0]["label"], "DAT")
        d["pins"][0]["label"] = "X" * 13
        with self.assertRaises(S.DefError):
            S.validate(d)


class Readings(Tmp):
    def test_per_reading_script_and_shared(self):
        d = sim("calc")
        d["script"] = 'def read(ctx):\n    return {"value": 1, "other": 7}\n'
        d["values"].append({"key": "other", "label": "Other", "decimals": 0})   # no own script -> shared
        S.save(d, create=True)
        r = S.reading_api("calc", tz_min=480)
        vals = {x["key"]: x["value"] for x in r["readings"]}
        self.assertEqual(vals, {"value": 21.5, "other": 7}, r)
        self.assertEqual(r["readings"][0]["api"], "/hub/sensors/calc/readings/value")
        self.assertEqual(S.reading_api("calc", "other")["value"], 7)

    def test_value_reference_to_real_and_sim(self):
        S.save(sim("base", "10"), create=True)
        S.save(sim("diff", 'value("dht11.temp") - value("base.value")'), create=True)
        r = S.reading_api("diff", "value")              # simulated: uses the stored history at its step
        self.assertAlmostEqual(r["value"], 15.0, places=1)
        S.save(sim("now1", 'value("dht11.temp") - value("base.value")', {"mode": "dry_run"}), create=True)
        self.assertAlmostEqual(S.reading_api("now1", "value")["value"], 16.4, places=1)   # one read: latest reading
        keys, rows = S.series(S.get("diff"), 1_800_000_000, 1_800_000_000 + 600, 60)
        self.assertTrue(all(abs(x[1] - 15.0) < 1e-6 for x in rows), rows)       # 25.0 (history) - 10

    def test_cycle_and_bad_refs_are_refused(self):
        S.save(sim("a1", "1"), create=True)
        S.save(sim("b1", 'value("a1.value") + 1'), create=True)
        with self.assertRaises(S.DefError) as e:
            S.save(sim("a1", 'value("b1.value") + 1'))
        self.assertIn("cycle", str(e.exception))
        with self.assertRaises(S.DefError):
            S.save(sim("c1", 'value("nope.value")'), create=True)
        with self.assertRaises(S.DefError):
            S.validate(sim("c1", 'value("a1." + "value")'))
        self.assertIsNone(S.ref_cycle(S.load_all()["defs"]))
        self.assertEqual(S.ref_cycle([sim("x", 'value("y.value")'), sim("y", 'value("x.value")')]), ["x", "y", "x"])

    def test_test_read_reports_reading_script_errors(self):
        d = sim("bad", "1")
        d["values"][0]["script"] = "def read(ctx):\n    import os\n"
        r = S.test_read(d)
        self.assertFalse(r["ok"])
        self.assertEqual(r.get("line"), 2, r)


class Migration(Tmp):
    def test_single_read_becomes_per_reading(self):
        path = os.path.join(S.DIR, "dht11.json")
        with open(path) as f:
            before = json.load(f)
        self.assertTrue(all("script" not in v for v in before["values"]))
        done = S.migrate_readings()
        self.assertIn("dht11", done)
        self.assertTrue(os.path.exists(path + ".pre-t61u"))
        d = S.get("dht11")
        self.assertTrue(all(v.get("script") for v in d["values"]))
        r = S.test_read(d, LATEST)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["values"]["temp"], 26.4)
        self.assertEqual(S.migrate_readings(), [])         # idempotent


class DerivedLayout(unittest.TestCase):
    """t61u: derived page readings + chart type / range in devreg.validate_layout."""
    BASE = {"values": ["temp", "lux"], "tiles": ["=diff"],
            "derived": [{"key": "=diff", "label": "Diff", "unit": "C", "expr": "dht11.temp - lux / 100", "color": "#112233"}],
            "charts": [{"title": "", "type": "area", "range": "1d", "series": [{"value": "=diff", "color": "#112233"}]}]}

    def lay(self, **kw):
        x = copy.deepcopy(self.BASE)
        x["values"] = x["values"] + ["=diff"]
        x.update(kw)
        return x

    def test_valid(self):
        out = devreg.validate_layout(self.lay())
        self.assertEqual(out["derived"][0]["refs"], ["temp", "lux"])
        self.assertEqual(out["charts"][0]["type"], "area")
        self.assertEqual(out["charts"][0]["range"], "1d")
        plain = devreg.validate_layout({"values": ["temp"], "tiles": ["temp"], "charts": [{"series": [{"value": "temp", "color": "#000000"}]}]})
        self.assertEqual(plain["charts"][0]["type"], "line")      # old layouts keep working
        self.assertNotIn("derived", plain)

    def test_bad(self):
        for expr in ["temp +", "3 * 4", "nosuch.x - temp", "temp ** 2", "__import__('os')", "temp; 1", ""]:
            d = copy.deepcopy(self.BASE["derived"])
            d[0]["expr"] = expr
            with self.assertRaises(devreg.RegistryError, msg=expr):
                devreg.validate_layout(self.lay(derived=d))
        with self.assertRaises(devreg.RegistryError):
            devreg.validate_layout(self.lay(derived=[dict(self.BASE["derived"][0], key="diff")]))
        with self.assertRaises(devreg.RegistryError):
            devreg.validate_layout(self.lay(charts=[{"type": "pie", "series": [{"value": "temp", "color": "#000000"}]}]))
        with self.assertRaises(devreg.RegistryError):
            devreg.validate_layout(self.lay(charts=[{"range": "2y", "series": [{"value": "temp", "color": "#000000"}]}]))
        with self.assertRaises(devreg.RegistryError):  # unknown derived value
            devreg.validate_layout(self.lay(values=["temp", "=other"], tiles=["temp"], charts=[]))

    def test_same_grammar_as_js(self):
        self.assertEqual(devreg.expr_refs("-(dht11.temp-hum)/2 + my-sim.v"), ["temp", "hum", "my-sim.v"])


class Http(unittest.TestCase):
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
        S.migrate()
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

    def j(self, path):
        with urllib.request.urlopen(self.base + path, timeout=40) as f:
            return json.loads(f.read())

    def test_pinmap_and_reading_routes(self):
        pm = self.j("/hub/sensors/pinmap")
        self.assertEqual(pm["owners"]["PA5"][0]["sensor"], "dht11")
        r = self.j("/hub/sensors/dht11/readings")
        self.assertEqual([x["key"] for x in r["readings"]], ["temp", "hum", "feels_like"])
        one = self.j("/hub/sensors/dht11/readings/temp")
        self.assertEqual(one["ref"], "dht11.temp")
        self.assertIn("value", one)
        lux = self.j("/hub/sensors/bh1750/readings/lux")
        self.assertIsInstance(lux["value"], (int, float))


if __name__ == "__main__":
    unittest.main()
