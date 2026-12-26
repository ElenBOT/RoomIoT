"""Single background thread: evaluate enabled rules about every 60 seconds.

Lives inside the 8081 devserver process. That process is started with nohup
and is not installed as a systemd unit, so the scheduler stops on reboot
until 8081 is started again. It never talks to GPIO and never writes the
production readings DB.
"""
from __future__ import annotations

import threading
import time
import traceback
from typing import Any

INTERVAL_S = 60

_stop = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()
_status: dict[str, Any] = {
    "running": False,
    "last_tick_ts": None,
    "last_ok": None,
    "last_error": None,
    "last_event": None,
    "ticks": 0,
    "fires": 0,
    "interval_s": INTERVAL_S,
}


def status() -> dict:
    with _lock:
        return dict(_status)


def _set(**kw):
    with _lock:
        _status.update(kw)


def tick(now: int | None = None) -> dict | None:
    """Run one evaluation cycle. Returns a fire/deferred event or None."""
    from . import store
    from . import sensors
    from .ir import get_sender, clamp_state, summarize
    from .rules import (
        Rule, Safety, evaluate_tick, needed_lookback_s, Action, merge_action,
        default_state,
    )

    now = int(now if now is not None else time.time())
    rows = store.list_rules()
    rules = []
    for row in rows:
        try:
            r = Rule.from_json(row.get("parsed") or {})
            r.name = row["name"]
            r.enabled = bool(row["enabled"])
            r.priority = int(row["priority"])
            r.source = row.get("text") or ""
            rules.append(r)
        except Exception:
            continue

    safety = Safety.from_json(store.get_config("safety") or {})
    brand = store.get_config("brand") or "generic"
    evs = store.get_config("eval_state") or {}
    last_state = store.get_config("last_state") or evs.get("last_state") or default_state()

    snap = sensors.snapshot(now)
    look = needed_lookback_s(rules)
    history = []
    if look > 0 and any(r.enabled for r in rules):
        need_ac = any(c.sensor == "ac_on" for r in rules if r.enabled for c in r.conditions)
        try:
            history = sensors.history_with_demo(
                now - look, now,
                max_points=min(2500, look // 30 + 10),
                include_ac=need_ac,
            )
        except Exception as e:  # noqa: BLE001
            history = []
            snap.setdefault("errors", {})["history"] = str(e)

    evs, proposed, event = evaluate_tick(rules, now, snap, history, last_state, evs, safety)
    store.set_config("eval_state", evs)
    store.set_config("last_snapshot", {
        "ts": snap.get("ts"), "temp": snap.get("temp"), "hum": snap.get("hum"),
        "ac_on": snap.get("ac_on"), "tvoc": snap.get("tvoc"), "eco2": snap.get("eco2"),
        "aqi": snap.get("aqi"), "lux": snap.get("lux"), "sources": snap.get("sources"),
        "age_s": snap.get("age_s"),
    })

    if event and event.reason == "fire":
        state = clamp_state(brand, proposed)
        result = get_sender().send(brand, state)
        store.set_config("last_state", state)
        evs["last_state"] = state
        evs["last_send_ts"] = now
        store.set_config("eval_state", evs)
        store.add_log(
            source="rule",
            payload={"event": event.to_json(), "result": result, "snapshot": {
                k: snap.get(k) for k in ("ts", "temp", "hum", "tvoc", "eco2", "aqi", "lux", "ac_on")
            }},
            dry_run=True,
            brand=brand,
            summary=result.get("summary") or summarize(brand, state),
            result="dry-run",
            ts=now,
        )
        _set(last_event=event.to_json(), last_ok=now)
        with _lock:
            _status["fires"] = int(_status.get("fires") or 0) + 1
        return event.to_json()

    if event and event.reason == "deferred":
        # log deferred only if it's been >5 min since last deferred log of same reason
        last_def = store.get_config("last_deferred") or {}
        if (last_def.get("detail") != event.detail) or (now - int(last_def.get("ts") or 0) >= 300):
            store.add_log(
                source="rule",
                payload={"event": event.to_json()},
                dry_run=True,
                brand=brand,
                summary=f"deferred: {event.detail} ({event.rule})",
                result="deferred",
                ts=now,
            )
            store.set_config("last_deferred", {"ts": now, "detail": event.detail})
        _set(last_event=event.to_json(), last_ok=now)
        return event.to_json()

    _set(last_ok=now, last_event=(event.to_json() if event else None))
    return event.to_json() if event else None


def _loop(interval: int):
    # Align to wall-clock minute when possible, but don't burst at start.
    time.sleep(2)
    while not _stop.is_set():
        t0 = time.time()
        try:
            tick()
            _set(last_tick_ts=int(t0), last_error=None)
        except Exception as e:  # noqa: BLE001
            _set(last_tick_ts=int(t0), last_error=repr(e), last_ok=None)
            try:
                from . import store
                store.add_log(
                    source="scheduler",
                    payload={"error": repr(e), "trace": traceback.format_exc()[-1500:]},
                    dry_run=True,
                    summary="scheduler error",
                    result="error",
                )
            except Exception:
                pass
        with _lock:
            _status["ticks"] = int(_status.get("ticks") or 0) + 1
        elapsed = time.time() - t0
        _stop.wait(max(5, interval - elapsed))


def _warmup_snapshot():
    """Fill last_snapshot quickly after process start, without blocking listen."""
    try:
        from . import store, sensors
        keys = ("ts", "temp", "hum", "ac_on", "tvoc", "eco2", "aqi", "lux",
                "sources", "age_s", "errors")
        snap = sensors.snapshot()
        store.set_config("last_snapshot", {k: snap.get(k) for k in keys})
    except Exception:
        pass


def start(interval: int = INTERVAL_S) -> None:
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        _status["running"] = True
        _status["interval_s"] = interval
        _thread = threading.Thread(target=_loop, args=(interval,), name="ir-ctl-sched", daemon=True)
        _thread.start()
        threading.Thread(target=_warmup_snapshot, name="ir-ctl-warmup", daemon=True).start()


def stop(timeout: float = 2.0) -> None:
    _stop.set()
    t = _thread
    if t and t.is_alive():
        t.join(timeout=timeout)
    _set(running=False)
