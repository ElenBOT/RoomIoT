"""Lightweight threshold & offline alerting engine for RoomIoT (Phase 3).

Rules and recent alert history (last 50 events) are stored in data/alerts.json
(overridable via the ROOMIOT_ALERTS environment variable for test isolation).
Evaluated automatically on incoming samples in sensorpipe.py, with hysteresis,
per-rule cooldown, and non-blocking HTTP webhook POST delivery.
"""
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import paths

VALID_OPS = (">", ">=", "<", "<=", "==", "!=", "offline")
MAX_HISTORY = 50
WEBHOOK_TIMEOUT_S = 5.0
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_lock = threading.RLock()
_cache_path = None
_rules = []
_history = []
_runtime = {}  # (path, rule_id) -> {"active": bool, "last_fired_at": float | None}


def alerts_path():
    p = os.environ.get("ROOMIOT_ALERTS")
    return p if p else os.path.join(paths.ROOT, "data", "alerts.json")


def _ensure_loaded():
    global _cache_path, _rules, _history
    p = alerts_path()
    if _cache_path == p:
        return p
    _cache_path = p
    _rules = []
    _history = []
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                if isinstance(data.get("rules"), list):
                    _rules = [r for r in data["rules"] if isinstance(r, dict)]
                if isinstance(data.get("history"), list):
                    _history = [h for h in data["history"] if isinstance(h, dict)][-MAX_HISTORY:]
        except (OSError, ValueError):
            pass
    return p


def _save(p):
    parent = os.path.dirname(os.path.abspath(p))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = p + ".tmp"
    doc = {"version": 1, "rules": _rules, "history": _history[-MAX_HISTORY:]}
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, p)


def reset_runtime():
    """Clear in-memory hysteresis/cooldown state (primarily for tests)."""
    with _lock:
        _runtime.clear()


def _finite_num(v, field):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("%s must be a finite number" % field)
    return float(v)


def validate_rule(raw, existing_id=None):
    if not isinstance(raw, dict):
        raise ValueError("rule must be a JSON object")
    if existing_id is not None:
        rid = existing_id
    else:
        rid = raw.get("id")
        if rid is None or rid == "":
            rid = "alert-" + uuid.uuid4().hex[:8]
        elif not isinstance(rid, str) or not _ID_RE.match(rid):
            raise ValueError("id must match ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name is required")
    name = name.strip()[:100]

    enabled = bool(raw.get("enabled", True))

    metric_ref = raw.get("metric_ref")
    if not isinstance(metric_ref, str) or not metric_ref.strip():
        raise ValueError("metric_ref is required")
    metric_ref = metric_ref.strip()[:120]

    op = raw.get("op")
    if op not in VALID_OPS:
        raise ValueError("op must be one of %s" % ", ".join(VALID_OPS))

    if op == "offline":
        threshold = None
    else:
        if "threshold" not in raw or raw["threshold"] is None:
            raise ValueError("threshold is required for op %r" % op)
        threshold = _finite_num(raw["threshold"], "threshold")

    hyst_raw = raw.get("hysteresis", 0)
    hysteresis = 0.0 if hyst_raw is None else _finite_num(hyst_raw, "hysteresis")
    if hysteresis < 0:
        raise ValueError("hysteresis must be >= 0")

    cd_raw = raw.get("cooldown_s", 1800)
    if isinstance(cd_raw, bool) or not isinstance(cd_raw, (int, float)) or not math.isfinite(cd_raw):
        raise ValueError("cooldown_s must be an integer >= 0")
    cooldown_s = int(cd_raw)
    if cooldown_s < 0 or cooldown_s > 86400 * 7:
        raise ValueError("cooldown_s must be between 0 and 604800")

    webhook_url = raw.get("webhook_url") or ""
    if not isinstance(webhook_url, str):
        raise ValueError("webhook_url must be a string")
    webhook_url = webhook_url.strip()[:500]
    if webhook_url and not (webhook_url.startswith("http://") or webhook_url.startswith("https://")):
        raise ValueError("webhook_url must start with http:// or https://")

    message_tpl = raw.get("message_tpl") or ""
    if not isinstance(message_tpl, str):
        raise ValueError("message_tpl must be a string")
    message_tpl = message_tpl.strip()[:300]

    return {
        "id": rid,
        "name": name,
        "enabled": enabled,
        "metric_ref": metric_ref,
        "op": op,
        "threshold": threshold,
        "hysteresis": hysteresis,
        "cooldown_s": cooldown_s,
        "webhook_url": webhook_url,
        "message_tpl": message_tpl,
    }


def _compare(val, op, threshold):
    if op == ">":
        return val > threshold
    if op == ">=":
        return val >= threshold
    if op == "<":
        return val < threshold
    if op == "<=":
        return val <= threshold
    if op == "==":
        return val == threshold
    if op == "!=":
        return val != threshold
    return False


def _recovered(val, op, threshold, hysteresis):
    if op in (">", ">="):
        if hysteresis > 0:
            return val <= threshold - hysteresis
        return not _compare(val, op, threshold)
    if op in ("<", "<="):
        if hysteresis > 0:
            return val >= threshold + hysteresis
        return not _compare(val, op, threshold)
    return not _compare(val, op, threshold)


def _format_message(rule, value):
    tpl = rule.get("message_tpl") or ""
    if tpl:
        try:
            return tpl.format(
                name=rule["name"],
                metric_ref=rule["metric_ref"],
                value=value,
                threshold=rule["threshold"],
                op=rule["op"],
            )
        except Exception:  # noqa: BLE001
            pass
    if rule["op"] == "offline":
        return "%s: %s is offline" % (rule["name"], rule["metric_ref"])
    return "%s: %s %s %s (value=%s)" % (
        rule["name"], rule["metric_ref"], rule["op"], rule["threshold"], value
    )


def _send_webhook(url, payload, timeout=WEBHOOK_TIMEOUT_S):
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "RoomIoT-Alerts/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return 200 <= int(status) < 300, int(status), ""
    except urllib.error.HTTPError as e:
        return False, int(e.code), str(e)[:200]
    except Exception as e:  # noqa: BLE001
        return False, 0, str(e)[:200]


def list_all():
    with _lock:
        _ensure_loaded()
        return [dict(r) for r in _rules], [dict(h) for h in _history]


def create_rule(raw):
    with _lock:
        p = _ensure_loaded()
        rule = validate_rule(raw)
        if any(r["id"] == rule["id"] for r in _rules):
            raise ValueError("alert rule %r already exists" % rule["id"])
        _rules.append(rule)
        _save(p)
        return dict(rule)


def update_rule(rid, raw):
    with _lock:
        p = _ensure_loaded()
        for i, r in enumerate(_rules):
            if r["id"] == rid:
                merged = dict(r)
                if isinstance(raw, dict):
                    merged.update(raw)
                updated = validate_rule(merged, existing_id=rid)
                _rules[i] = updated
                _runtime.pop((p, rid), None)
                _save(p)
                return dict(updated)
        return None


def delete_rule(rid):
    with _lock:
        p = _ensure_loaded()
        for i, r in enumerate(_rules):
            if r["id"] == rid:
                _rules.pop(i)
                _runtime.pop((p, rid), None)
                _save(p)
                return True
        return False


def test_rule(rid):
    with _lock:
        _ensure_loaded()
        rule = next((dict(r) for r in _rules if r["id"] == rid), None)
    if rule is None:
        return None
    now = int(time.time())
    sample_val = "offline" if rule["op"] == "offline" else rule["threshold"]
    msg = "[TEST] " + _format_message(rule, sample_val)
    payload = {
        "rule_id": rule["id"],
        "name": rule["name"],
        "metric_ref": rule["metric_ref"],
        "value": sample_val,
        "threshold": rule["threshold"],
        "op": rule["op"],
        "ts": now,
        "message": msg,
        "test": True,
    }
    url = rule.get("webhook_url") or ""
    if not url:
        return {"ok": True, "dry_run": True, "delivered": False, "status": 0, "error": "", "payload": payload}
    ok, status, err = _send_webhook(url, payload)
    return {"ok": True, "dry_run": False, "delivered": ok, "status": status, "error": err, "payload": payload}


def evaluate(samples, docs=None, now=None, async_webhook=True):
    """Evaluate all enabled rules against incoming samples and optional sensor ctx docs.
    Returns a list of alert event payloads that fired in this pass.
    """
    now = float(now) if now is not None else time.time()
    samples = samples or {}
    docs = docs or {}
    fired = []
    pending_webhooks = []

    with _lock:
        p = _ensure_loaded()
        if not _rules:
            return []
        dirty = False
        for rule in _rules:
            if not rule.get("enabled"):
                continue
            rid = rule["id"]
            op = rule["op"]
            ref = rule["metric_ref"]
            rt = _runtime.setdefault((p, rid), {"active": False, "last_fired_at": None})

            triggered = False
            val = None
            if op == "offline":
                sid = ref.split(".", 1)[0]
                doc = docs.get(sid)
                if not isinstance(doc, dict):
                    continue
                st = doc.get("status")
                if not rt["active"]:
                    if st == "error":
                        triggered = True
                        val = "offline"
                else:
                    if st == "ready":
                        rt["active"] = False
            else:
                if ref not in samples:
                    continue
                entry = samples[ref]
                raw_v = entry.get("value") if isinstance(entry, dict) else entry
                if isinstance(raw_v, bool) or not isinstance(raw_v, (int, float)) or not math.isfinite(raw_v):
                    continue
                val = float(raw_v)
                thr = float(rule["threshold"])
                hyst = float(rule.get("hysteresis") or 0.0)
                if not rt["active"]:
                    if _compare(val, op, thr):
                        triggered = True
                else:
                    if _recovered(val, op, thr, hyst):
                        rt["active"] = False

            if not triggered:
                continue

            rt["active"] = True
            last = rt["last_fired_at"]
            cd = int(rule.get("cooldown_s") or 0)
            if last is not None and (now - last) < cd:
                continue

            rt["last_fired_at"] = now
            msg = _format_message(rule, val)
            payload = {
                "rule_id": rid,
                "name": rule["name"],
                "metric_ref": ref,
                "value": val,
                "threshold": rule["threshold"],
                "op": op,
                "ts": int(now),
                "message": msg,
            }
            ev = dict(payload)
            ev["webhook_ok"] = None if rule.get("webhook_url") else True
            ev["webhook_error"] = ""
            _history.append(ev)
            if len(_history) > MAX_HISTORY:
                del _history[:-MAX_HISTORY]
            dirty = True
            fired.append(payload)
            if rule.get("webhook_url"):
                pending_webhooks.append((p, ev, rule["webhook_url"], payload))
        if dirty:
            _save(p)

    for p, ev, url, payload in pending_webhooks:
        def _deliver(_p=p, _ev=ev, _url=url, _pl=payload):
            ok, _status, err = _send_webhook(_url, _pl)
            with _lock:
                _ev["webhook_ok"] = ok
                _ev["webhook_error"] = err
                if _cache_path == _p:
                    try:
                        _save(_p)
                    except OSError:
                        pass
        if async_webhook:
            threading.Thread(target=_deliver, name="alert-webhook", daemon=True).start()
        else:
            _deliver()

    return fired


def handle(method, path, body_bytes=b""):
    """Handle /hub/alerts REST endpoints. Returns (status_code, json_obj)."""
    parts = [urllib.parse.unquote(x) for x in path.split("?", 1)[0].strip("/").split("/")]
    # parts: ["hub", "alerts"] or ["hub", "alerts", "<id>"] or ["hub", "alerts", "<id>", "test"]
    if len(parts) == 2:
        if method == "GET":
            rules, history = list_all()
            return 200, {"ok": True, "rules": rules, "history": history}
        if method == "POST":
            try:
                raw = json.loads(body_bytes.decode("utf-8") if body_bytes else "{}")
                rule = create_rule(raw)
                return 201, {"ok": True, "rule": rule}
            except (ValueError, UnicodeDecodeError) as e:
                return 400, {"ok": False, "error": str(e)}
        return 405, {"ok": False, "error": "method not allowed"}

    if len(parts) == 3:
        rid = parts[2]
        if method == "PUT":
            try:
                raw = json.loads(body_bytes.decode("utf-8") if body_bytes else "{}")
                rule = update_rule(rid, raw)
                if rule is None:
                    return 404, {"ok": False, "error": "alert rule not found"}
                return 200, {"ok": True, "rule": rule}
            except (ValueError, UnicodeDecodeError) as e:
                return 400, {"ok": False, "error": str(e)}
        if method == "DELETE":
            if not delete_rule(rid):
                return 404, {"ok": False, "error": "alert rule not found"}
            return 200, {"ok": True, "deleted": rid}
        return 405, {"ok": False, "error": "method not allowed"}

    if len(parts) == 4 and parts[3] == "test" and method == "POST":
        res = test_rule(parts[2])
        if res is None:
            return 404, {"ok": False, "error": "alert rule not found"}
        return 200, res

    return 404, {"ok": False, "error": "not found"}
