"""Dependency graph structure and hints."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import db as _db
import depgraph


def sensor(sid, transport="i2c", iv=60, enabled=True, derived=()):
    items = [{"key": k, "code": c} for k, c in derived]
    return {"id": sid, "name": sid.upper(), "enabled": enabled, "hardware": {"transport": transport},
            "sampling": {"interval_s": iv, "default_s": iv},
            "readings": [{"key": "t", "label": "T"}, {"key": "h", "label": "H"}],
            "derived": [{"key": k, "label": k} for k, _ in derived], "derived_items": items}


def comp(key, body, sched=None):
    return {"key": key, "tier": "computed", "expr": "def compute(sensors):\n    return " + body,
            "schedule": sched or {"mode": "on_change"}}


DER = [("d", 'def derive(raw):\n    return raw["t"] * 2')]
SENSORS = [sensor("loc", derived=DER), sensor("rem", "mqtt"), sensor("slow", iv=900), sensor("off", enabled=False)]


def graph(*metrics, **kw):
    return depgraph.build([{"id": "p", "title": "P", "metrics": list(metrics)}], sensors=SENSORS, **kw)


def codes(g):
    return {(h["node"].split(":", 1)[1], h["code"]) for h in g["hints"]}


class TestDepGraph(unittest.TestCase):
    def test_structure_and_modes(self):
        g = graph(comp("b", 'sensors["a"] + 1'), comp("a", 'sensors["loc.d"]', {"mode": "interval", "interval_s": 600}),
                  comp("c", 'sensors["loc.h"]', {"mode": "daily", "times": ["04:00"]}),
                  {"key": "x", "tier": "raw", "source": "loc.t", "label": "Room"})
        n = {x["id"]: x for x in g["nodes"]}
        self.assertEqual(set(n), {"s:loc.t", "s:loc.h", "s:loc.d", "c:p.a", "c:p.b", "c:p.c"})
        self.assertIn({"from": "s:loc.t", "to": "s:loc.d"}, g["edges"])
        self.assertNotIn({"from": "s:loc.h", "to": "s:loc.d"}, g["edges"])
        self.assertEqual([n[k]["depth"] for k in ("s:loc.t", "s:loc.d", "c:p.a", "c:p.b")], [0, 1, 2, 3])
        self.assertEqual(n["c:p.a"]["mode"], "every 10 min")
        self.assertEqual(n["c:p.b"]["mode"], "on change")
        self.assertEqual(n["c:p.c"]["mode"], "daily 04:00")
        self.assertEqual(n["s:loc.t"]["label"], "Room")
        self.assertEqual(g["hints"], [])

    def test_remote_hint_only_for_on_change(self):
        body = 'sensors["loc.t"] - sensors["rem.t"]'
        g = graph(comp("x", body), comp("y", body, {"mode": "interval", "interval_s": 300}), comp("z", 'sensors["y"]'))
        self.assertEqual(codes(g), {("p.x", "remote_on_change")})
        self.assertTrue(next(n for n in g["nodes"] if n["id"] == "s:rem.t")["remote"])

    def test_legacy_expression(self):
        g = graph({"key": "x", "tier": "computed", "expr": "loc.t - rem.t"})
        self.assertIn(("p.x", "remote_on_change"), codes(g))

    def test_errors(self):
        g = graph(comp("a", 'sensors["gone.t"]'), comp("b", 'sensors["loc.zz"]'), comp("c", 'sensors["nope"]'),
                  comp("d", 'sensors["e"]'), comp("e", 'sensors["d"]'), comp("f", "("))
        c = codes(g)
        for want in (("gone.t", "missing_sensor"), ("loc.zz", "missing_ref"), ("p.nope", "missing_ref"),
                     ("p.d", "cycle"), ("p.f", "invalid_expr")):
            self.assertIn(want, c)

    def test_other_hints(self):
        c = codes(graph(comp("a", 'sensors["loc.t"] + sensors["slow.t"]'),
                        comp("b", 'n_triggers_since("loc.t")'),
                        comp("c", 'sensors["off.t"]'),
                        comp("d", 'sensors["slow.t"]', {"mode": "interval", "interval_s": 60}),
                        comp("e", 'sensors["slow.t"]'), comp("f", 'sensors["e"] + sensors["loc.t"]')))
        for want in (("p.a", "mixed_rates"), ("p.b", "period_on_change"), ("off.t", "disabled"),
                     ("p.d", "oversampled"), ("p.f", "stale_input")):
            self.assertIn(want, c)

    def test_data_state(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "h.db")
            with _db.open_rw(p) as conn:
                _db.migrate_history_db(conn)
                conn.execute("INSERT INTO readings VALUES (10000, 'loc.t', 1)")
                conn.execute("INSERT INTO readings VALUES (20000, 'loc.h', 1)")
            g = graph(comp("a", 'sensors["loc.t"] + sensors["loc.h"]'), db_path=p, now=20030)
            self.assertEqual(codes(g), {("loc.t", "no_recent_data")})

    def test_editor_has_entry(self):
        with open(os.path.join(ROOT, "static", "page-editor.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn('id="peGraphBtn"', html)
        self.assertIn('src="depgraph.js"', html)


if __name__ == "__main__":
    unittest.main()
