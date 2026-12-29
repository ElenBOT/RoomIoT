#!/usr/bin/env python3
from __future__ import annotations
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "roomiot"))

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["CTL_DATA"] = self.tmp.name
        from ctl import store
        store.set_db_path(os.path.join(self.tmp.name, "ctl.db"))
        store.init()
        self.store = store

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_rule_crud_and_log_cap(self):
        s = self.store
        item = s.upsert_rule('rule "熱" if temp >= 28 then power on, set 26')
        self.assertTrue(item["id"])
        self.assertEqual(item["name"], "熱")
        self.assertTrue(item["enabled"])
        item2 = s.set_rule_enabled(item["id"], False)
        self.assertFalse(item2["enabled"])
        # text should mention enabled no after toggle
        self.assertIn("enabled no", item2["text"])
        got = s.get_rule(item["id"])
        self.assertEqual(got["name"], "熱")
        self.assertTrue(s.delete_rule(item["id"]))
        self.assertIsNone(s.get_rule(item["id"]))
        for i in range(12):
            s.add_log("manual", {"i": i}, summary=f"cmd {i}", cap=10)
        log = s.list_log(limit=50)
        self.assertEqual(len(log), 10)
        self.assertEqual(log[0]["summary"], "cmd 11")  # newest first

    def test_migrate_template_rule_names(self):
        s = self.store
        s.upsert_rule('rule "太熱就開" if temp >= 28 for 10 min then power on, mode cool, set 26', enabled=False)
        s.upsert_rule('rule "夠涼就關" if temp <= 25 for 15 min then power off', enabled=False)
        s.upsert_rule('rule "平日夜間關閉" if time in 23:00-07:00 and day in mon-fri then power off', enabled=False)
        s.upsert_rule('rule "Custom keep me" if temp >= 30 then power off', enabled=True)
        s.set_config("migrated_rule_names", "")
        s.migrate_template_rule_names()
        names = {r["name"] for r in s.list_rules()}
        self.assertEqual(
            names,
            {"Too hot: turn on", "Cool enough: turn off", "Weeknight off", "Custom keep me"},
        )
        for r in s.list_rules():
            if r["name"] in ("Too hot: turn on", "Cool enough: turn off", "Weeknight off"):
                self.assertIn(f'rule "{r["name"]}"', r["text"])
                self.assertFalse(r["enabled"])
        self.assertEqual(s.get_config("migrated_rule_names"), "t25u")
        # second run is a no-op
        s.migrate_template_rule_names()
        self.assertEqual({r["name"] for r in s.list_rules()}, names)

    def test_config_roundtrip(self):
        s = self.store
        s.set_config("brand", "daikin")
        s.set_config("safety", {"min_on_s": 1200})
        self.assertEqual(s.get_config("brand"), "daikin")
        self.assertEqual(s.get_config("safety")["min_on_s"], 1200)

if __name__ == "__main__":
    unittest.main()
