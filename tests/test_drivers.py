"""t92u/t93u: drivers (manifests + prefs), per-sensor derive(raw) readings stored with the sample's ts.
Run: python3 tests/test_drivers.py (uses temporary prefs / history files, never the live ones)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="t92u-")
import os as _os, sys as _sys  # backend modules live in roomiot/
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
sys.path.insert(0, os.path.join(HERE, ".."))
import drivers as D  # noqa: E402
import sensorpipe as P  # noqa: E402


class T(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        D.PREFS = cls._prev_prefs
        for k, v in cls._prev_env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

    @classmethod
    def setUpClass(cls):
        cls._prev_env = {k: os.environ.get(k) for k in ('ROOMIOT_PREFS', 'SENSOR_CTX_DIR',)}
        cls._prev_prefs = D.PREFS
        os.environ['ROOMIOT_PREFS'] = os.path.join(TMP, 'sensor_prefs.json')
        D.PREFS = os.environ['ROOMIOT_PREFS']
        os.environ['SENSOR_CTX_DIR'] = os.path.join(TMP, 'ctx')

    def setUp(self):
        for f in ("sensor_prefs.json", "sensor_prefs.json.bak"):
            try:
                os.remove(os.path.join(TMP, f))
            except OSError:
                pass

    def test_manifests(self):
        ms, warns = D.manifests()
        self.assertEqual(sorted(ms), ["aht20", "aht21", "bh1750", "dht11", "ens160", "virtual"])
        self.assertEqual(warns, [])
        self.assertEqual(ms["aht20"]["bus"], "/dev/i2c-1")
        self.assertEqual(ms["aht20"]["address"], "0x38")
        self.assertEqual({p["gpio"] for p in ms["aht20"]["pins"] if p["gpio"]}, {"PA18", "PA19"})
        self.assertEqual(ms["ens160"]["driver"]["depends_on"], ["aht21"])
        for sid, m in ms.items():
            self.assertTrue(os.path.isfile(D.plugin_path(m)), sid)
            self.assertNotIn("feels_like", [r["key"] for r in m["readings"]])    # raw outputs only

    def test_merge_and_prefs(self):
        e = D.effective("aht20")
        self.assertEqual(e["name"], "AHT20 room sensor")
        self.assertEqual([d["key"] for d in e["derived"]], ["feels_like"])
        self.assertEqual(e["derived_source"], "manifest_default")
        self.assertIn("math.exp", e["derived_py"])
        self.assertNotIn("apparent_temp", e["derived_py"])
        e = D.update_prefs("aht20", {"name": "Room", "sampling": {"interval_s": 30}, "enabled": True})
        self.assertEqual((e["name"], e["sampling"]["interval_s"]), ("Room", 30))
        code = 'def derive(raw):\n    return {"feels_like": round(apparent_temp(raw["temp"], raw["hum"]), 2),\n            "dew_point": round(dew_point(raw["temp"], raw["hum"]), 1)}\n'
        e = D.update_prefs("aht20", {"derived_py": code})
        self.assertEqual((e["derived_py"], e["derived_source"]), (code, "prefs"))
        self.assertEqual(e["name"], "Room")                       # other prefs kept
        with open(os.environ["ROOMIOT_PREFS"]) as f:
            self.assertNotIn("bus", json.dumps(json.load(f)))     # hardware never lands in prefs
        e = D.update_prefs("aht20", {"derived_py": None})
        self.assertEqual(e["derived_source"], "manifest_default")
        for bad in ({"sampling": {"interval_s": 1}}, {"sampling": {"interval_s": 99999}}, {"address": "0x39"},
                    {"enabled": "yes"}, {"derived": [{"key": "x", "expr": "temp"}]},
                    {"derived_py": "import os\ndef derive(raw): return {}"},
                    {"derived_py": "def derive(raw): return {'a': __import__('os')}"},
                    {"derived_py": "def derive(raw): return {'a': raw.__class__}"},
                    {"derived_py": "def derive(raw):\n    while True: pass"}, {"derived_py": "def nope(raw): return {}"}):
            with self.assertRaises(D.DriverError, msg=bad):
                D.update_prefs("aht20", bad)

    def test_same_timestamp_history_numbers_and_strings(self):
        D.update_prefs("ens160", {"derived_py": 'def derive(raw):\n    q = raw["aqi"]\n    return {"air_quality": "Good" if q is not None and q <= 2 else "Poor", "eco2_k": round(raw["eco2"] / 1000, 3)}\n'})
        doc = {"id": "ens160", "ts": 1797149854.0, "seq": 7, "status": "ready", "values": {"eco2": 596, "tvoc": 129, "aqi": 2, "validity": 0}}
        res = P.sample_readings(D.effective("ens160"), doc)
        self.assertEqual({r["ts"] for r in res.values()}, {1797149854})
        self.assertEqual(res["ens160.eco2_k"]["value"], 0.596)
        self.assertEqual((res["ens160.air_quality"]["value"], res["ens160.air_quality"]["text"]), (None, "Good"))
        self.assertEqual(res["ens160.air_quality"]["kind"], "derived")
        e = D.effective("ens160")                                   # keys + types learnt from the output
        self.assertEqual({d["key"]: d["type"] for d in e["derived"]}, {"air_quality": "text", "eco2_k": "number"})
        pipe = P.Pipe(lambda: [], history_path=os.path.join(TMP, "history.db"))
        pipe._history(res)
        pipe.flush()
        with sqlite3.connect(pipe.history_path) as db:
            rows = db.execute("SELECT ref, ts, value FROM readings ORDER BY ref").fetchall()
            trows = db.execute("SELECT ref, ts, text FROM readings_text").fetchall()
            avg = db.execute("SELECT AVG(value) FROM readings WHERE ref LIKE 'ens160.%'").fetchone()[0]
        self.assertEqual([r[0] for r in rows], ["ens160.aqi", "ens160.eco2", "ens160.eco2_k", "ens160.tvoc", "ens160.validity"])
        self.assertEqual({r[1] for r in rows}, {1797149854})
        self.assertEqual(trows, [("ens160.air_quality", 1797149854, "Good")])
        self.assertIsInstance(avg, float)                              # numeric queries never see a string
        self.assertEqual(pipe.history("ens160.air_quality", 0, 2e9), [(1797149854, "Good")])
        self.assertEqual(pipe.history("ens160.eco2", 0, 2e9), [(1797149854, 596.0)])
        bad = P.sample_readings(D.effective("ens160"), dict(doc, status="error", error="read failed"))
        self.assertTrue(all(r["value"] is None for r in bad.values()))   # an error sample stores nothing

    def test_derive_error_keeps_raw(self):
        D.update_prefs("aht20", {"derived_py": 'def derive(raw):\n    return {"x": raw["temp"] / (raw["hum"] - raw["hum"])}\n'})
        res = P.sample_readings(D.effective("aht20"), {"id": "aht20", "ts": 5.0, "status": "ready", "values": {"temp": 30, "hum": 60}})
        self.assertEqual(res["aht20.temp"]["value"], 30.0)
        r = D.preview("aht20", 'def derive(raw):\n    return {"x": 1 / 0}', {"temp": 1, "hum": 2})
        self.assertEqual((r["ok"], r["line"]), (False, 2))
        r = D.preview("aht20", 'def derive(raw):\n    return {"feels_like": round(apparent_temp(raw["temp"], raw["hum"]), 2), "label": "Hot"}', {"temp": 30.48, "hum": 59.58})
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["label"], "Hot")
        self.assertEqual(r["types"], {"feels_like": "number", "label": "text"})

    def test_to_def_shape(self):
        d = D.to_def(D.effective("ens160"))
        self.assertEqual((d["kind"], d["mode"], d["protocol"]["bus"], d["protocol"]["address"]), ("sensor", "real", 0, 0x52))
        self.assertEqual(d["c"]["template"], "ens160_i2c")
        self.assertIn("feed_compensation", d["c"]["acquire"])       # still reads aht21.json from the shared pool


if __name__ == "__main__":
    unittest.main()
