#!/usr/bin/env python3
"""Unit tests for the IR-AC rule language and schedule / safety logic."""
from __future__ import annotations

import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "roomiot"))

from ctl.rules import (  # noqa: E402
    Action, Rule, RuleError, Safety, condition_holds, default_state,
    evaluate_tick, merge_action, needed_lookback_s, parse_one, parse_rules,
    render_rule, safety_block, simulate, validate_text, _taipei_parts,
    _in_time_window,
)


def ts_taipei(y, mo, d, h, mi=0, s=0):
    """Unix timestamp for a civil time in Asia/Taipei (no DST)."""
    # 1970-01-01 08:00 Taipei == 0
    import datetime
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.datetime(y, mo, d, h, mi, s, tzinfo=ZoneInfo("Asia/Taipei"))
        return int(dt.timestamp())
    except Exception:
        dt = datetime.datetime(y, mo, d, h, mi, s)
        return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp()) - 8 * 3600


class ParseTests(unittest.TestCase):
    def test_basic_roundtrip(self):
        text = '''rule "太熱就開"
pri 20
if temp >= 28 for 10 min
then power on, mode cool, set 26, fan auto
hysteresis 1
min-on 20 min
min-off 15 min
'''
        r = parse_one(text)
        self.assertEqual(r.name, "太熱就開")
        self.assertEqual(r.priority, 20)
        self.assertTrue(r.enabled)
        self.assertEqual(len(r.conditions), 1)
        c = r.conditions[0]
        self.assertEqual(c.sensor, "temp")
        self.assertEqual(c.op, ">=")
        self.assertEqual(c.value, 28)
        self.assertEqual(c.for_s, 600)
        self.assertEqual(r.action.power, "on")
        self.assertEqual(r.action.mode, "cool")
        self.assertEqual(r.action.set, 26)
        self.assertEqual(r.action.fan, "auto")
        self.assertEqual(r.hysteresis, 1)
        self.assertEqual(r.min_on_s, 1200)
        self.assertEqual(r.min_off_s, 900)
        again = parse_one(render_rule(r))
        self.assertEqual(again.to_json(), r.to_json())

    def test_time_and_days(self):
        r = parse_one(
            'rule "夜間" pri 40 if time in 23:00-07:00 and day in mon-fri then power off'
        )
        kinds = {c.kind for c in r.conditions}
        self.assertEqual(kinds, {"time", "day"})
        day = next(c for c in r.conditions if c.kind == "day")
        self.assertEqual(day.days, [0, 1, 2, 3, 4])
        t = next(c for c in r.conditions if c.kind == "time")
        self.assertEqual(t.t0, 23 * 60)
        self.assertEqual(t.t1, 7 * 60)

    def test_day_list_and_weekend(self):
        r = parse_one('rule "週末" if day in sat,sun then power off')
        day = r.conditions[0]
        self.assertEqual(day.days, [5, 6])

    def test_ac_on_and_demo_sensors(self):
        r = parse_one('rule "x" if ac_on == on and tvoc >= 400 for 5 min then power on')
        self.assertEqual(r.conditions[0].sensor, "ac_on")
        self.assertEqual(r.conditions[0].value, 1.0)
        self.assertEqual(r.conditions[1].sensor, "tvoc")
        self.assertEqual(r.conditions[1].for_s, 300)

    def test_enabled_no(self):
        r = parse_one('rule "x" enabled no if temp > 30 then power off')
        self.assertFalse(r.enabled)

    def test_duration_units(self):
        r = parse_one('rule "x" if temp >= 28 for 90s then power on min-on 1 h min-off 30m')
        self.assertEqual(r.conditions[0].for_s, 90)
        self.assertEqual(r.min_on_s, 3600)
        self.assertEqual(r.min_off_s, 1800)

    def test_examples_parse(self):
        from ctl.rules import EXAMPLES
        rules = parse_rules(EXAMPLES)
        self.assertGreaterEqual(len(rules), 3)
        self.assertTrue(all(not r.enabled for r in rules))

    def test_duplicate_name(self):
        with self.assertRaises(RuleError):
            parse_rules('rule "a" if temp > 1 then power off\nrule "a" if temp > 2 then power on')

    def test_errors(self):
        with self.assertRaises(RuleError):
            parse_one("if temp >= 28 then power on")
        with self.assertRaises(RuleError):
            parse_one('rule "x" if foo >= 1 then power on')
        with self.assertRaises(RuleError):
            parse_one('rule "x" if temp >= 28')
        with self.assertRaises(RuleError):
            parse_one('rule "x" if temp >= 28 then power maybe')
        with self.assertRaises(RuleError):
            parse_one('rule "x" if temp >= 28 then set 99')
        v = validate_text('rule "x" if temp >= 28 then power maybe')
        self.assertFalse(v["ok"])
        self.assertIsNotNone(v["line"])

    def test_empty(self):
        self.assertEqual(parse_rules(""), [])
        self.assertEqual(parse_rules("  \n# only comments\n"), [])

    def test_swing_sleep(self):
        r = parse_one('rule "x" if temp >= 29 then power on, swing on, sleep off, fan high')
        self.assertEqual(r.action.swing, "on")
        self.assertEqual(r.action.sleep, "off")
        self.assertEqual(r.action.fan, "high")


class TimeWindowTests(unittest.TestCase):
    def test_same_day(self):
        self.assertTrue(_in_time_window(10 * 60, 9 * 60, 18 * 60))
        self.assertFalse(_in_time_window(8 * 60, 9 * 60, 18 * 60))
        self.assertFalse(_in_time_window(18 * 60, 9 * 60, 18 * 60))  # exclusive end

    def test_wrap_midnight(self):
        self.assertTrue(_in_time_window(23 * 60 + 30, 23 * 60, 7 * 60))
        self.assertTrue(_in_time_window(2 * 60, 23 * 60, 7 * 60))
        self.assertFalse(_in_time_window(12 * 60, 23 * 60, 7 * 60))

    def test_taipei_not_utc(self):
        # 2026-11-30 22:00 Taipei = 2026-11-30 14:00 UTC
        t = ts_taipei(2026, 11, 30, 22, 0)
        minutes, wd, _ = _taipei_parts(t)
        self.assertEqual(minutes, 22 * 60)
        self.assertEqual(wd, 0)  # Monday


class EvalTests(unittest.TestCase):
    def test_for_n_min(self):
        r = parse_one('rule "hot" if temp >= 28 for 10 min then power on')
        # 9 minutes of 28 is not enough
        hist = [{"ts": 1_000_000 + 60 * i, "temp": 28} for i in range(10)]
        now = 1_000_000 + 60 * 9
        self.assertFalse(rule_ok(r, now, {"temp": 28}, hist, False))
        # 10 minutes: first sample at now-600
        hist = [{"ts": 1_000_000 + 60 * i, "temp": 28} for i in range(11)]
        now = 1_000_000 + 60 * 10
        self.assertTrue(rule_ok(r, now, {"temp": 28}, hist, False))
        # a dip in the middle fails
        hist[5]["temp"] = 27
        self.assertFalse(rule_ok(r, now, {"temp": 28}, hist, False))

    def test_hysteresis_hold(self):
        r = parse_one('rule "hot" if temp >= 28 then power on hysteresis 1')
        self.assertTrue(rule_ok(r, 100, {"temp": 28}, [], False))
        self.assertFalse(rule_ok(r, 100, {"temp": 27.5}, [], False))
        # once true, 27.5 still holds (>= 28-1)
        self.assertTrue(rule_ok(r, 100, {"temp": 27.5}, [], True))
        self.assertFalse(rule_ok(r, 100, {"temp": 26.9}, [], True))

    def test_hysteresis_leq(self):
        r = parse_one('rule "cool" if temp <= 25 then power off hysteresis 1')
        self.assertTrue(rule_ok(r, 100, {"temp": 25}, [], False))
        self.assertFalse(rule_ok(r, 100, {"temp": 25.5}, [], False))
        self.assertTrue(rule_ok(r, 100, {"temp": 25.5}, [], True))
        self.assertFalse(rule_ok(r, 100, {"temp": 26.1}, [], True))

    def test_priority(self):
        rules = parse_rules(
            'rule "low" pri 1 if temp >= 20 then power on, set 26\n'
            'rule "high" pri 50 if temp >= 20 then power off'
        )
        initial = merge_action(default_state(), Action(power="on", set=26))
        evs, state, ev = evaluate_tick(
            rules, 100, {"temp": 25}, [], initial, {"last_state": initial},
            Safety(min_on_s=0, min_off_s=0, cooldown_s=0),
        )
        self.assertIsNotNone(ev)
        self.assertEqual(ev.reason, "fire")
        self.assertEqual(ev.rule, "high")
        self.assertEqual(state["power"], "off")

    def test_skip_same(self):
        rules = parse_rules('rule "off" if temp >= 1 then power off')
        last = merge_action(default_state(), Action(power="off"))
        evs, state, ev = evaluate_tick(
            rules, 100, {"temp": 25}, [], last, {"last_state": last},
            Safety(min_on_s=0, min_off_s=0, cooldown_s=0),
        )
        self.assertEqual(ev.reason, "skip-same")
        self.assertEqual(state["power"], "off")

    def test_night_schedule_monday(self):
        r = parse_one('rule "night" if time in 23:00-07:00 and day in mon-fri then power off')
        mon_night = ts_taipei(2026, 11, 30, 23, 30)  # Monday
        mon_noon = ts_taipei(2026, 11, 30, 12, 0)
        sat_night = ts_taipei(2026, 11, 28, 23, 30)  # Saturday
        self.assertTrue(rule_ok(r, mon_night, {}, [], False))
        self.assertFalse(rule_ok(r, mon_noon, {}, [], False))
        self.assertFalse(rule_ok(r, sat_night, {}, [], False))
        # Tuesday 2am still in the window, weekday ok
        tue_am = ts_taipei(2026, 12, 1, 2, 0)
        self.assertTrue(rule_ok(r, tue_am, {}, [], False))

    def test_needed_lookback(self):
        rules = parse_rules('rule "a" if temp >= 28 for 10 min then power on')
        self.assertGreaterEqual(needed_lookback_s(rules), 600)


def rule_ok(rule, ts, snap, hist, was):
    return all(
        condition_holds(c, ts, snap, hist, was, rule.hysteresis)
        for c in rule.conditions
    )


class SafetyTests(unittest.TestCase):
    def test_min_off_blocks_on(self):
        safety = Safety(min_on_s=20 * 60, min_off_s=15 * 60, cooldown_s=60)
        last = {"power": "off"}
        new = {"power": "on"}
        # turned off 5 min ago
        now = 10_000
        reason, remain = safety_block(safety, last, now - 300, now - 300, new, now)
        self.assertEqual(reason, "min-off")
        self.assertEqual(remain, 15 * 60 - 300)
        self.assertEqual(
            safety_block(safety, last, now - 20 * 60, now - 20 * 60, new, now),
            (None, 0),
        )

    def test_min_on_blocks_off(self):
        safety = Safety(min_on_s=20 * 60, min_off_s=15 * 60, cooldown_s=0)
        now = 10_000
        reason, remain = safety_block(safety, {"power": "on"}, now - 60, now - 60, {"power": "off"}, now)
        self.assertEqual(reason, "min-on")
        self.assertEqual(remain, 20 * 60 - 60)

    def test_cooldown_blocks_any(self):
        safety = Safety(min_on_s=0, min_off_s=0, cooldown_s=60)
        now = 10_000
        reason, remain = safety_block(
            safety, {"power": "on", "set": 26}, now - 10, now - 100,
            {"power": "on", "set": 25}, now)
        self.assertEqual(reason, "cooldown")
        self.assertEqual(remain, 50)

    def test_evaluate_deferred(self):
        rules = parse_rules('rule "on" if temp >= 28 then power on')
        last = merge_action(default_state(), Action(power="off"))
        evs = {"last_state": last, "last_send_ts": 10_000, "last_power_change_ts": 10_000}
        _, _, ev = evaluate_tick(
            rules, 10_000 + 60, {"temp": 29}, [], last, evs,
            Safety(min_on_s=0, min_off_s=15 * 60, cooldown_s=0),
        )
        self.assertEqual(ev.reason, "deferred")
        self.assertEqual(ev.detail, "min-off")


class SimulateTests(unittest.TestCase):
    def test_fires_once_when_hot(self):
        rules = parse_rules(
            'rule "hot" if temp >= 28 for 3 min then power on, mode cool, set 26\n'
            'hysteresis 1 min-on 5 min min-off 0 min'
        )
        # 20 minutes at 26, then rise to 29 and stay
        t0 = ts_taipei(2026, 7, 1, 12, 0)
        series = []
        for i in range(30):
            temp = 26 if i < 10 else 29
            series.append({"ts": t0 + 60 * i, "temp": temp, "hum": 60})
        out = simulate(
            rules, series,
            safety=Safety(min_on_s=0, min_off_s=0, cooldown_s=0),
            initial_state={"power": "off", "mode": "cool", "set": 26, "fan": "auto",
                           "swing": "off", "sleep": "off"},
        )
        self.assertGreaterEqual(out["fire_count"], 1)
        first = out["fires"][0]
        # first eligible tick is i=10 (first 29) + 3 min = i=13
        self.assertGreaterEqual(first["ts"], t0 + 60 * 13)
        self.assertEqual(first["state"]["power"], "on")
        # hysteresis / skip-same should prevent a storm of fires
        self.assertEqual(out["fire_count"], 1)

    def test_off_rule_after_cool(self):
        text = '''
rule "on" pri 10
if temp >= 28 for 2 min
then power on, set 26
hysteresis 1

rule "off" pri 5
if temp <= 25 for 2 min
then power off
hysteresis 1
'''
        rules = parse_rules(text)
        t0 = 2_000_000
        series = []
        temps = [24]*5 + [29]*8 + [24]*8
        for i, temp in enumerate(temps):
            series.append({"ts": t0 + 60 * i, "temp": temp})
        out = simulate(
            rules, series,
            safety=Safety(min_on_s=0, min_off_s=0, cooldown_s=0),
            initial_state={"power": "off", "mode": "cool", "set": 26, "fan": "auto",
                           "swing": "off", "sleep": "off"},
        )
        powers = [f["state"]["power"] for f in out["fires"]]
        self.assertIn("on", powers)
        self.assertIn("off", powers)
        self.assertEqual(powers[0], "on")
        self.assertEqual(powers[-1], "off")


class MergeTests(unittest.TestCase):
    def test_partial_action_keeps_mode(self):
        st = merge_action({"power": "on", "mode": "cool", "set": 26, "fan": "low",
                           "swing": "off", "sleep": "off"}, Action(power="off"))
        self.assertEqual(st["power"], "off")
        self.assertEqual(st["mode"], "cool")
        self.assertEqual(st["set"], 26)


if __name__ == "__main__":
    unittest.main()
