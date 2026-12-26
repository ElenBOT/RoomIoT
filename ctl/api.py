"""HTTP handlers for /ctl/* on the 8081 dev server."""
from __future__ import annotations

import json
import re
import time
import traceback
import urllib.parse
from typing import Any

from . import scheduler, sensors, store
from .ir import BRANDS, clamp_state, get_brand, get_sender, list_brands, summarize
from .rules import (
    EXAMPLES, Rule, RuleError, Safety, default_state, merge_action, Action,
    parse_rules, render_rule, render_rules, simulate, validate_text,
)

MAX_BODY = 64 * 1024
MAX_RULE_TEXT = 16 * 1024


def _read_body(handler) -> dict:
    try:
        n = int(handler.headers.get("Content-Length", "0") or 0)
    except ValueError:
        n = 0
    if n > MAX_BODY:
        raise ValueError("body too large")
    raw = handler.rfile.read(n) if n else b"{}"
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("bad json") from e
    if not isinstance(data, dict):
        raise ValueError("json object required")
    return data


def _q(handler) -> dict:
    return urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)


def _send_json(handler, code: int, obj: Any):
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    handler._send(code, body, "application/json; charset=utf-8")


def _state_payload(include_brands: bool = True) -> dict:
    brand = store.get_config("brand") or "generic"
    try:
        b = get_brand(brand)
    except KeyError:
        brand, b = "generic", get_brand("generic")
    last = store.get_config("last_state") or default_state()
    last = clamp_state(brand, last)
    safety = Safety.from_json(store.get_config("safety") or {})
    last_send = store.get_config("eval_state") or {}
    snap = store.get_config("last_snapshot") or {}
    pending = store.get_config("pending_state") or last
    out = {
        "ok": True,
        "brand": brand,
        "brand_info": b,
        "last_state": last,
        "pending_state": clamp_state(brand, pending),
        "last_send_ts": last_send.get("last_send_ts"),
        "last_power_change_ts": last_send.get("last_power_change_ts"),
        "safety": safety.to_json(),
        "snapshot": snap,
        "sender": {"name": get_sender().name, "dry_run": True, "gpio_enabled": False},
        "scheduler": scheduler.status(),
        "now": int(time.time()),
        "tz": "Asia/Taipei",
        "note": "IR is one-way; last-sent state may differ from the real AC.",
        "loading": not bool(snap),
    }
    if include_brands:
        out["brands"] = list_brands()
    return out


def _handle_state(handler, method: str):
    if method == "GET":
        # Never block this request on /api/current or /api/ac — those are
        # refreshed by the 60s scheduler (and optionally ?refresh=1).
        # A stale or missing snapshot is returned as-is with loading=true.
        q = _q(handler)
        if (q.get("refresh") or ["0"])[0] in ("1", "true", "yes"):
            try:
                store.set_config("last_snapshot", _slim_snap(sensors.snapshot()))
            except Exception as e:  # noqa: BLE001
                store.set_config("last_snapshot_error", str(e))
        return _send_json(handler, 200, _state_payload())
    if method != "POST":
        return _send_json(handler, 405, {"error": "method not allowed"})
    body = _read_body(handler)
    if "brand" in body:
        bid = str(body["brand"]).strip().lower()
        if bid not in BRANDS:
            return _send_json(handler, 400, {"error": "unknown brand", "brand": bid})
        store.set_config("brand", bid)
        last = clamp_state(bid, store.get_config("last_state") or default_state())
        store.set_config("last_state", last)
        pend = clamp_state(bid, store.get_config("pending_state") or last)
        store.set_config("pending_state", pend)
    if "safety" in body and isinstance(body["safety"], dict):
        store.set_config("safety", Safety.from_json(body["safety"]).to_json())
    if "pending_state" in body and isinstance(body["pending_state"], dict):
        brand = store.get_config("brand") or "generic"
        store.set_config("pending_state", clamp_state(brand, body["pending_state"]))
    return _send_json(handler, 200, _state_payload())


def _slim_snap(s: dict) -> dict:
    keys = ("ts", "temp", "hum", "ac_on", "tvoc", "eco2", "aqi", "lux",
            "sources", "age_s", "errors")
    return {k: s.get(k) for k in keys}


def _handle_send(handler, method: str):
    if method != "POST":
        return _send_json(handler, 405, {"error": "method not allowed"})
    body = _read_body(handler)
    brand = str(body.get("brand") or store.get_config("brand") or "generic").lower()
    if brand not in BRANDS:
        return _send_json(handler, 400, {"error": "unknown brand"})
    base = store.get_config("pending_state") or store.get_config("last_state") or default_state()
    patch = body.get("state") or body
    # allow either a full state or action-like patch
    allowed = {"power", "mode", "set", "fan", "swing", "sleep"}
    action_dict = {k: patch[k] for k in allowed if k in patch and patch[k] is not None}
    if not action_dict and body.get("use_pending"):
        action_dict = {k: base[k] for k in allowed if k in base}
    if not action_dict:
        return _send_json(handler, 400, {"error": "nothing to send"})
    prev_state = store.get_config("last_state") or default_state()
    new_state = clamp_state(brand, merge_action(base, Action.from_json(action_dict)))
    # Manual sends still respect compressor / cooldown guards. Pass force=true
    # from the UI only after the user confirms they want to override.
    force = bool(body.get("force"))
    evs = store.get_config("eval_state") or {}
    now = int(time.time())
    if not force:
        from .rules import safety_block
        safety = Safety.from_json(store.get_config("safety") or {})
        blocked, remain_s = safety_block(
            safety, prev_state, evs.get("last_send_ts"), evs.get("last_power_change_ts"),
            new_state, now,
        )
        if blocked:
            return _send_json(handler, 409, {
                "ok": False, "error": "safety", "detail": blocked,
                "wait_s": remain_s,
                "safety": safety.to_json(), "last_state": prev_state, "proposed": new_state,
            })
    result = get_sender().send(brand, new_state)
    store.set_config("brand", brand)
    store.set_config("last_state", new_state)
    store.set_config("pending_state", new_state)
    evs = dict(evs)
    evs["last_send_ts"] = now
    if new_state.get("power") != (prev_state.get("power") if prev_state else None):
        evs["last_power_change_ts"] = now
    evs["last_state"] = new_state
    store.set_config("eval_state", evs)
    source = str(body.get("source") or "manual")
    if source not in ("manual", "rule", "schedule", "test"):
        source = "manual"
    store.add_log(
        source=source,
        payload={"result": result, "state": new_state},
        dry_run=True,
        brand=brand,
        summary=result.get("summary") or summarize(brand, new_state),
        result="dry-run",
        ts=now,
    )
    out = _state_payload(include_brands=False)
    out["send"] = result
    return _send_json(handler, 200, out)


def _handle_brands(handler, method: str):
    return _send_json(handler, 200, {"ok": True, "brands": list_brands()})


def _handle_sensors(handler, method: str):
    q = _q(handler)
    refresh = (q.get("refresh", ["1"])[0] != "0")
    if refresh:
        try:
            snap = _slim_snap(sensors.snapshot())
            store.set_config("last_snapshot", snap)
        except Exception as e:  # noqa: BLE001
            return _send_json(handler, 502, {"error": str(e)})
    else:
        snap = store.get_config("last_snapshot") or {}
    return _send_json(handler, 200, {
        "ok": True,
        "snapshot": snap,
        "demo_sensors": list(sensors.DEMO_SENSORS),
        "real_sensors": list(sensors.REAL_SENSORS),
        "note": "tvoc, eco2, aqi, lux are demo values until those sensors are wired.",
    })


def _handle_rules(handler, method: str, rid: int | None = None, action: str | None = None):
    if action == "validate" and method == "POST":
        body = _read_body(handler)
        text = body.get("text")
        if not isinstance(text, str):
            return _send_json(handler, 400, {"error": "text required"})
        if len(text) > MAX_RULE_TEXT:
            return _send_json(handler, 400, {"error": "text too long"})
        return _send_json(handler, 200, validate_text(text))

    if action == "simulate" and method == "POST":
        return _simulate(handler)

    if action == "examples" and method == "GET":
        return _send_json(handler, 200, {"ok": True, "text": EXAMPLES})

    if rid is None and method == "GET":
        return _send_json(handler, 200, {"ok": True, "rules": store.list_rules()})

    if rid is None and method == "POST":
        body = _read_body(handler)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return _send_json(handler, 400, {"error": "text required"})
        if len(text) > MAX_RULE_TEXT:
            return _send_json(handler, 400, {"error": "text too long"})
        try:
            rules = parse_rules(text)
        except RuleError as e:
            return _send_json(handler, 400, {"error": e.message, "line": e.line})
        if not rules:
            return _send_json(handler, 400, {"error": "no rules in text"})
        # POST with multiple rules: create each (used by "load examples")
        created = []
        if len(rules) == 1:
            created.append(store.upsert_rule(render_rule(rules[0]), enabled=rules[0].enabled))
        else:
            for r in rules:
                created.append(store.upsert_rule(render_rule(r), enabled=r.enabled))
        return _send_json(handler, 200, {"ok": True, "rules": created})

    if rid is not None and method == "GET":
        item = store.get_rule(rid)
        if not item:
            return _send_json(handler, 404, {"error": "not found"})
        return _send_json(handler, 200, {"ok": True, "rule": item})

    if rid is not None and method in ("POST", "PUT"):
        body = _read_body(handler)
        if action == "enable":
            en = body.get("enabled")
            if en is None:
                return _send_json(handler, 400, {"error": "enabled required"})
            try:
                item = store.set_rule_enabled(rid, bool(en))
            except KeyError:
                return _send_json(handler, 404, {"error": "not found"})
            return _send_json(handler, 200, {"ok": True, "rule": item})
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return _send_json(handler, 400, {"error": "text required"})
        if len(text) > MAX_RULE_TEXT:
            return _send_json(handler, 400, {"error": "text too long"})
        try:
            item = store.upsert_rule(text, rid=rid, enabled=body.get("enabled"))
        except KeyError:
            return _send_json(handler, 404, {"error": "not found"})
        except RuleError as e:
            return _send_json(handler, 400, {"error": e.message, "line": e.line})
        return _send_json(handler, 200, {"ok": True, "rule": item})

    if rid is not None and method == "DELETE":
        if not store.delete_rule(rid):
            return _send_json(handler, 404, {"error": "not found"})
        return _send_json(handler, 200, {"ok": True, "deleted": rid})

    return _send_json(handler, 405, {"error": "method not allowed"})


def _simulate(handler):
    body = _read_body(handler)
    now = int(time.time())
    try:
        frm = int(body.get("from") or (now - 7 * 86400))
        to = int(body.get("to") or now)
    except (TypeError, ValueError):
        return _send_json(handler, 400, {"error": "bad from/to"})
    if to <= frm:
        return _send_json(handler, 400, {"error": "to must be after from"})
    if to - frm > 31 * 86400:
        return _send_json(handler, 400, {"error": "window too long (max 31 days)"})
    if "text" in body and isinstance(body["text"], str):
        try:
            rules = parse_rules(body["text"])
        except RuleError as e:
            return _send_json(handler, 400, {"error": e.message, "line": e.line})
    else:
        ids = body.get("ids")
        rows = store.list_rules()
        if ids is not None:
            want = {int(x) for x in ids}
            rows = [r for r in rows if r["id"] in want]
        # For simulation, honor the text as stored and include disabled unless asked
        include_disabled = bool(body.get("include_disabled", True))
        rules = []
        for row in rows:
            r = Rule.from_json(row.get("parsed") or {})
            r.name = row["name"]
            r.priority = int(row["priority"])
            r.enabled = True if include_disabled else bool(row["enabled"])
            rules.append(r)
    if not rules:
        return _send_json(handler, 400, {"error": "no rules to simulate"})
    safety = Safety.from_json(body.get("safety") or store.get_config("safety") or {})
    initial = body.get("initial_state") or default_state()
    # 1-minute buckets (the store interval). Skip /api/ac unless a rule reads ac_on.
    span = to - frm
    max_points = min(12000, max(200, span // 60 + 2))
    need_ac = any(
        c.sensor == "ac_on"
        for r in rules
        for c in r.conditions
    )
    t0 = time.time()
    series = sensors.history_with_demo(
        frm, to, max_points=max_points, include_ac=need_ac,
    )
    t_hist = time.time()
    result = simulate(rules, series, safety=safety, initial_state=initial, start_ts=frm, end_ts=to)
    t_end = time.time()
    result["from"] = frm
    result["to"] = to
    result["rules"] = [r.to_json() for r in rules]
    result["timing"] = {
        "history_ms": int((t_hist - t0) * 1000),
        "eval_ms": int((t_end - t_hist) * 1000),
        "total_ms": int((t_end - t0) * 1000),
        "include_ac": need_ac,
    }
    return _send_json(handler, 200, result)


def _handle_log(handler, method: str):
    q = _q(handler)
    try:
        limit = int((q.get("limit") or ["80"])[0])
    except ValueError:
        limit = 80
    before = None
    if q.get("before"):
        try:
            before = int(q["before"][0])
        except ValueError:
            before = None
    return _send_json(handler, 200, {"ok": True, "log": store.list_log(limit, before)})


def _handle_health(handler, method: str):
    return _send_json(handler, 200, {
        "ok": True,
        "service": "ir-ctl",
        "dry_run": True,
        "gpio_enabled": False,
        "db": store.db_path(),
        "scheduler": scheduler.status(),
        "now": int(time.time()),
    })


_ROUTE = re.compile(
    r"^/ctl/(state|send|brands|sensors|log|health|rules)"
    r"(?:/(\d+))?"
    r"(?:/(validate|simulate|examples|enable))?/?$"
)


def handle(handler, method: str) -> None:
    path = urllib.parse.urlparse(handler.path).path.rstrip("/") or "/"
    # allow trailing-less
    m = _ROUTE.match(path) or _ROUTE.match(path + "/")
    if not m:
        return _send_json(handler, 404, {"error": "not found", "path": path})
    name, rid, action = m.group(1), m.group(2), m.group(3)
    rid_i = int(rid) if rid else None
    try:
        if name == "state":
            return _handle_state(handler, method)
        if name == "send":
            return _handle_send(handler, method)
        if name == "brands":
            return _handle_brands(handler, method)
        if name == "sensors":
            return _handle_sensors(handler, method)
        if name == "log":
            return _handle_log(handler, method)
        if name == "health":
            return _handle_health(handler, method)
        if name == "rules":
            # /ctl/rules/validate etc. have no id
            if action in ("validate", "simulate", "examples") and rid_i is None:
                return _handle_rules(handler, method, None, action)
            if action == "enable" and rid_i is not None:
                return _handle_rules(handler, method, rid_i, "enable")
            if action:
                return _send_json(handler, 404, {"error": "not found"})
            return _handle_rules(handler, method, rid_i, None)
        return _send_json(handler, 404, {"error": "not found"})
    except ValueError as e:
        return _send_json(handler, 400, {"error": str(e)})
    except Exception as e:  # noqa: BLE001
        return _send_json(handler, 500, {"error": str(e), "trace": traceback.format_exc()[-800:]})
