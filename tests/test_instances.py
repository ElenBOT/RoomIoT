"""Multi-instance sensors: driver pool vs instances, virtual driver, conflict warning, create/remove.
Run: python3 tests/test_instances.py (isolated temporary prefs)."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="inst-")
sys.path.insert(0, str(ROOT / "roomiot"))

import drivers as D
import driverapi
import hardware as H

ORIG = {"aht20", "aht21", "bh1750", "ens160"}


class Handler:
    def __init__(self, body=None):
        self.body = body
        self.result = None

    def _body(self, n):
        return copy.deepcopy(self.body)

    def _j(self, code, data):
        self.result = (code, data)
        return True


class Instances(unittest.TestCase):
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
        D._MANIFEST_CACHE["sig"] = None

    def ids(self):
        return sorted(e["id"] for e in D.effective_all())

    def test_pool_and_legacy_bootstrap(self):
        ms, w = D.manifests()
        self.assertEqual(w, [])
        self.assertIn("virtual", ms)
        self.assertEqual(set(self.ids()), ORIG)          # virtual stays in the pool only
        self.assertEqual({e["driver_id"] for e in D.effective_all()}, ORIG)
        pool = {x["driver_id"]: x for x in D.driver_pool()[0]}
        self.assertFalse(pool["virtual"]["auto_instance"])
        self.assertEqual(pool["virtual"]["transport"], "virtual")

    def test_legacy_without_prefs_file(self):
        self.assertFalse(os.path.exists(D.PREFS))
        self.assertEqual(set(self.ids()), ORIG)

    def test_create_virtual_instances_start_off(self):
        e, restored = D.create_instance({"driver_id": "virtual", "id": "virtual_a", "name": "Sine", "color": "#123456"})
        self.assertFalse(restored)
        self.assertFalse(e["enabled"])
        self.assertEqual(e["driver_id"], "virtual")
        self.assertEqual(e["color"], "#123456")
        self.assertEqual(e["hardware"]["transport"], "virtual")
        self.assertEqual(e["hardware"]["mode"], "sine")
        D.create_instance({"driver_id": "virtual", "id": "Virtual_B"})
        self.assertIn("virtual_a", self.ids())
        self.assertIn("Virtual_B", self.ids())
        defs = {d["id"]: d for d in D.all_defs()}
        self.assertEqual(defs["virtual_a"]["driver_id"], "virtual")
        self.assertFalse(defs["virtual_a"]["enabled"])
        for bad in ({"driver_id": "virtual", "id": "virtual_a"}, {"driver_id": "nope", "id": "x1"},
                    {"driver_id": "virtual", "id": "1bad"}, {"driver_id": "virtual", "id": "a-b"},
                    {"driver_id": "virtual", "id": "a" * 40}):
            with self.assertRaises(D.DriverError):
                D.create_instance(bad)

    def test_remove_instance_keeps_driver_and_restores(self):
        D.create_instance({"driver_id": "bh1750", "id": "bh1750_test"})
        D.update_prefs("bh1750_test", {"hardware": {"addr": "0x5c"}, "enabled": False})
        D.remove_driver("bh1750_test")
        self.assertNotIn("bh1750_test", self.ids())
        self.assertTrue((ROOT / "drivers" / "bh1750" / "manifest.json").is_file())
        self.assertIn("bh1750", self.ids())
        e, restored = D.create_instance({"driver_id": "bh1750", "id": "bh1750_test"})
        self.assertTrue(restored)
        self.assertEqual(e["hardware"]["addr"], "0x5c")
        self.assertFalse(e["enabled"])

    def test_remove_original_does_not_move_driver(self):
        D.remove_driver("aht20")
        self.assertNotIn("aht20", self.ids())
        self.assertTrue((ROOT / "drivers" / "aht20" / "manifest.json").is_file())
        self.assertFalse((ROOT / "drivers" / "_removed").exists() and any("aht20" in n for n in os.listdir(ROOT / "drivers" / "_removed")))
        D.create_instance({"driver_id": "aht20", "id": "aht20"})
        self.assertIn("aht20", self.ids())

    def test_remove_blocked_by_dependency(self):
        with self.assertRaises(D.DriverError):
            D.remove_driver("aht21")
        D.create_instance({"driver_id": "aht21", "id": "aht21_b"})
        D.update_prefs("ens160", {"hardware": {"comp_source": "aht21_b"}})
        self.assertEqual(D.effective("ens160")["depends_on"], ["aht21_b"])
        D.remove_driver("aht21")                      # no longer the compensation source
        with self.assertRaises(D.DriverError):
            D.remove_driver("aht21_b")

    def test_conflict_warning_and_color(self):
        D.create_instance({"driver_id": "bh1750", "id": "bh1750_test", "color": "#ff0000"})
        w = driverapi.hardware_view(D.effective("bh1750_test"))["warnings"]
        self.assertTrue(any("Same I2C bus and address as bh1750;" in x for x in w), w)
        D.update_prefs("bh1750_test", {"hardware": {"addr": "0x5c"}})
        w = driverapi.hardware_view(D.effective("bh1750_test"))["warnings"]
        self.assertFalse(any("Same I2C bus" in x for x in w), w)
        self.assertEqual(D.effective("bh1750_test")["color"], "#ff0000")
        D.update_prefs("bh1750_test", {"color": None})
        self.assertEqual(D.effective("bh1750_test")["color"], D.manifest("bh1750")["color"])
        vw = driverapi.hardware_view(D.effective("bh1750"))["warnings"]
        self.assertFalse(any("virtual" in x for x in vw))

    def test_api_routes(self):
        from unittest import mock
        with mock.patch.object(driverapi, "_apply_sensord", return_value={"reloaded": True}), \
             mock.patch("sensordapi.build_drivers", return_value=[]):
            h = Handler()
            driverapi.handle(h, "/hub/driver-pool", "GET")
            self.assertEqual(h.result[0], 200)
            self.assertIn("virtual", [x["driver_id"] for x in h.result[1]["pool"]])
            h = Handler({"driver_id": "virtual", "id": "virtual_a"})
            driverapi.handle(h, "/hub/drivers", "POST")
            self.assertEqual(h.result[0], 201, h.result)
            self.assertFalse(h.result[1]["driver"]["enabled"])
            h = Handler({"driver_id": "virtual", "id": "virtual_a"})
            driverapi.handle(h, "/hub/drivers", "POST")
            self.assertEqual(h.result[0], 400)
            h = Handler()
            driverapi.handle(h, "/hub/drivers/virtual_a", "GET")
            self.assertEqual(h.result[0], 200)
            self.assertEqual(h.result[1]["driver"]["driver_id"], "virtual")
            h = Handler()
            driverapi.handle(h, "/hub/drivers/virtual_a/remove", "POST")
            self.assertEqual(h.result[0], 200)
            h = Handler()
            driverapi.handle(h, "/hub/drivers/virtual_a", "GET")
            self.assertEqual(h.result[0], 404)
        self.assertTrue((ROOT / "drivers" / "virtual" / "manifest.json").is_file())

    def test_shared_build_per_driver(self):
        import sensorbuild as SB
        D.create_instance({"driver_id": "bh1750", "id": "bh1750_test"})
        import sensordapi
        sensordapi.build_drivers(print)
        defs = [d for d in D.all_defs() if d.get("source") == "driver"]
        SB.write_conf(defs)
        lines = [l.split() for l in Path(SB.paths()["conf"]).read_text().splitlines() if l and not l.startswith(("#", "@"))]
        by = {l[0]: l[7] for l in lines}
        self.assertEqual(by["bh1750_test"], by["bh1750"])
        self.assertIn("/build/bh1750/", by["bh1750"])
        self.assertNotIn("virtual", by)


    def test_auto_id_and_dht11_pool(self):
        pool = {x["driver_id"]: x for x in D.driver_pool()[0]}
        self.assertIn("dht11", pool)
        self.assertEqual(pool["dht11"]["category"], "temp_hum")
        self.assertFalse(pool["dht11"]["auto_instance"])
        self.assertEqual(pool["dht11"]["transport"], "mqtt")
        self.assertEqual(pool["virtual"]["category"], "virtual")
        self.assertNotIn("dht11", self.ids())
        e, _ = D.create_instance({"driver_id": "dht11"})
        self.assertEqual(e["id"], "dht11")
        self.assertFalse(e["enabled"])
        self.assertEqual(e["hardware"]["transport"], "mqtt")
        self.assertEqual(e["hardware"]["topic"], "roomiot/sensors/dht11")
        self.assertEqual([p["signal"] for p in e["pins"]], ["VCC", "DATA", "GND"])
        e2, _ = D.create_instance({"driver_id": "dht11"})
        self.assertEqual(e2["id"], "dht11_2")
        e3, _ = D.create_instance({"driver_id": "bh1750"})
        self.assertEqual(e3["id"], "bh1750_2")

    def test_protocol_switch(self):
        D.update_prefs("bh1750", {"enabled": False})
        D.update_prefs("bh1750", {"hardware": {"transport": "mqtt"}})
        hw = D.effective("bh1750")["hardware"]
        self.assertEqual(hw["transport"], "mqtt")
        self.assertEqual(hw["topic"], "roomiot/sensors/bh1750")
        self.assertNotIn("bus", hw)
        w = driverapi.hardware_view(D.effective("bh1750"))["warnings"]
        self.assertFalse(any("natively supports" in x for x in w), w)   # every driver supports MQTT
        D.update_prefs("bh1750", {"hardware": {"topic": "roomiot/custom/bh1750"}})
        self.assertEqual(D.effective("bh1750")["hardware"]["topic"], "roomiot/custom/bh1750")
        for bad in ("a/+/b", "a/#", "/lead", "trail/", "a//b"):
            with self.assertRaises(D.DriverError):
                D.update_prefs("bh1750", {"hardware": {"topic": bad}})
        with self.assertRaises(D.DriverError):
            D.update_prefs("bh1750", {"hardware": {"transport": "wifi"}})
        D.update_prefs("bh1750", {"hardware": {"transport": "i2c"}})
        hw = D.effective("bh1750")["hardware"]
        self.assertEqual(hw["transport"], "i2c")
        self.assertEqual(hw["bus"], 0)
        self.assertEqual(hw["addr"], "0x23")
        D.update_prefs("bh1750", {"hardware": None})
        self.assertEqual(D.effective("bh1750")["hardware"]["transport"], "i2c")

if __name__ == "__main__":
    unittest.main()
