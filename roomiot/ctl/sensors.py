"""Pluggable sensor sources for rule evaluation.

Real values today: room temp / humidity from production GET /api/current
and /api/history (read-only; we never write the production DB), plus AC
on/off detection from /api/ac.

Not wired yet: TVOC, eCO2, AQI, lux. Those come from a deterministic
demo generator and are labelled source=demo so the UI can flag them.
"""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.request
from typing import Any, Callable

UPSTREAM = "http://127.0.0.1:8080"
TIMEOUT = 8

_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, Any]] = {}
CURRENT_TTL = 15
AC_TTL = 180
HISTORY_TTL = 60


def _cached(key: str, ttl: float, fn: Callable[[], Any]):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _cache_lock:
        _cache[key] = (now, val)
    return val

# Sensors that are not on the board yet.
DEMO_SENSORS = ("tvoc", "eco2", "aqi", "lux")
REAL_SENSORS = ("temp", "hum", "ac_on")


def demo_values(ts: int) -> dict[str, float]:
    """Reproducible indoor-ish demo series (Asia/Taipei hour used for lux)."""
    from .rules import _taipei_parts
    minutes, wd, day = _taipei_parts(ts)
    hour = minutes / 60.0
    # lux: dark night, modest indoor daylight (same idea as the Light page)
    if 6 <= hour < 7:
        lux = 8 + 25 * (hour - 6)
    elif 7 <= hour < 18:
        # interior, not windowsill: peaks ~60 lx
        lux = 30 + 30 * math.sin(max(0, (hour - 7) / 11) * math.pi)
    elif 18 <= hour < 20:
        lux = 20 - 15 * (hour - 18) / 2
    else:
        lux = 1.0
    # evening lamp bump so TVOC-style rules have something to look at? leave lux indoor.
    # tvoc / eco2: gentle daily + weekly wobble, typical indoor
    phase = (ts % 86400) / 86400 * 2 * math.pi
    tvoc = 140 + 40 * math.sin(phase) + 15 * math.sin(day / 3.0)
    eco2 = 620 + 80 * math.sin(phase + 0.4) + 30 * math.sin(day / 2.0)
    aqi = 2 if tvoc > 180 or eco2 > 700 else 1
    return {
        "tvoc": round(max(50, tvoc), 1),
        "eco2": round(max(400, eco2), 1),
        "aqi": float(int(aqi)),
        "lux": round(max(0.0, lux), 1),
    }


def _get_json(path: str) -> dict:
    url = UPSTREAM + path
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_current() -> dict:
    """Return {ts, temp, hum, age_s, error} from production /api/current."""
    return _cached("current", CURRENT_TTL, _fetch_current_uncached)


def _fetch_current_uncached() -> dict:
    data = _get_json("/api/current")
    reading = data.get("reading") or {}
    return {
        "ts": int(reading.get("ts") or time.time()),
        "temp": reading.get("temp"),
        "hum": reading.get("hum"),
        "age_s": reading.get("age_s"),
        "error": data.get("error"),
    }


def fetch_history(frm: int, to: int, max_points: int = 2500) -> list[dict]:
    frm, to = int(frm), int(to)
    if to <= frm:
        return []
    mx = max(50, min(6000, int(max_points)))
    # Bucket cache key to 60s so nearby windows reuse the same fetch.
    key = f"hist:{frm//60}:{to//60}:{mx}"
    return _cached(key, HISTORY_TTL, lambda: _fetch_history_uncached(frm, to, mx))


def _fetch_history_uncached(frm: int, to: int, mx: int) -> list[dict]:
    data = _get_json(f"/api/history?from={frm}&to={to}&max={mx}")
    out = []
    for p in data.get("points") or []:
        if not isinstance(p, (list, tuple)) or len(p) < 3:
            continue
        out.append({"ts": int(p[0]), "temp": float(p[1]), "hum": float(p[2])})
    return out


def fetch_ac_on(frm: int, to: int) -> tuple[bool | None, list[list[int]]]:
    """Current AC-on? plus clipped intervals. None if the API fails."""
    frm, to = int(frm), int(to)
    key = f"ac:{frm//60}:{to//60}"
    return _cached(key, AC_TTL, lambda: _fetch_ac_on_uncached(frm, to))


def _fetch_ac_on_uncached(frm: int, to: int) -> tuple[bool | None, list[list[int]]]:
    try:
        data = _get_json(f"/api/ac?from={frm}&to={to}")
    except Exception:
        return None, []
    intervals = []
    for pair in data.get("intervals") or []:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            intervals.append([int(pair[0]), int(pair[1])])
    now = int(to)
    on = False
    for s, e in intervals:
        if s <= now <= e:
            on = True
            break
    # if the last interval ended recently and computed_through is the latest reading,
    # "now" may be after the last closed interval — that's off, which is correct.
    return on, intervals


def ac_on_at(ts: int, intervals: list[list[int]]) -> bool:
    for s, e in intervals:
        if s <= ts <= e:
            return True
    return False


def snapshot(now: int | None = None, ac_lookback_s: int = 86400) -> dict:
    """Combined snapshot with per-key source tags."""
    now = int(now if now is not None else time.time())
    out: dict[str, Any] = {
        "ts": now,
        "temp": None, "hum": None, "ac_on": None,
        "tvoc": None, "eco2": None, "aqi": None, "lux": None,
        "sources": {},
        "errors": {},
        "age_s": None,
    }
    try:
        cur = fetch_current()
        out["ts"] = int(cur.get("ts") or now)
        out["temp"] = cur.get("temp")
        out["hum"] = cur.get("hum")
        out["age_s"] = cur.get("age_s")
        out["sources"]["temp"] = "real"
        out["sources"]["hum"] = "real"
        if cur.get("error"):
            out["errors"]["current"] = str(cur["error"])
    except Exception as e:  # noqa: BLE001
        out["errors"]["current"] = str(e)
        out["sources"]["temp"] = "unavailable"
        out["sources"]["hum"] = "unavailable"

    try:
        on, _intervals = fetch_ac_on(now - ac_lookback_s, now + 60)
        out["ac_on"] = None if on is None else (1 if on else 0)
        out["sources"]["ac_on"] = "real" if on is not None else "unavailable"
    except Exception as e:  # noqa: BLE001
        out["errors"]["ac"] = str(e)
        out["sources"]["ac_on"] = "unavailable"

    demo = demo_values(out["ts"])
    for k, v in demo.items():
        out[k] = v
        out["sources"][k] = "demo"
    return out


def history_with_demo(frm: int, to: int, max_points: int = 2500,
                      intervals: list[list[int]] | None = None,
                      include_ac: bool = True) -> list[dict]:
    """Real temp/hum series, with demo air/lux (and ac_on if requested)."""
    try:
        pts = fetch_history(frm, to, max_points)
    except Exception:
        pts = []
    # If production history is empty (tests / offline), synthesize a 60s grid of demo-only points.
    if not pts:
        t = int(frm)
        step = 60
        while t <= int(to):
            pts.append({"ts": t, "temp": None, "hum": None})
            t += step
            if len(pts) >= max_points:
                break
    if not include_ac:
        intervals = []
    elif intervals is None:
        try:
            _on, intervals = fetch_ac_on(int(frm), int(to))
        except Exception:
            intervals = []
    out = []
    for p in pts:
        ts = int(p["ts"])
        row = dict(p)
        row.update(demo_values(ts))
        row["ac_on"] = 1 if ac_on_at(ts, intervals or []) else 0
        out.append(row)
    return out
