"""t79u (op0-roomiot): the read-only /api/* that the temperature page and Home use, served
locally from the sensord pipeline instead of proxying a production server.

    AHT20 (C plugin in sensord, I2C1) -> /dev/shm/sensor_ctx/aht20.json -> get() (sensorpipe)
        -> data/sensord/history.db  (ref "aht20.temp", "aht20.hum")  -> these routes

Same JSON shapes as the old production server (/api/current, /recent, /history, /stats,
/config, /export, /ac) so temp.js / home.js work unchanged. Nothing here writes or deletes;
POST /api/* stays 405 and any path containing delete/clear/reset/remove/wipe is 403.
"""
import csv
import io
import os
import db as _db
import time
from dataclasses import asdict

import drivers
import sensorpipe

try:
    import ac_detect as _det
except Exception:  # noqa: BLE001
    _det = None

TEMP_SENSOR = drivers.DEVICE_SENSOR.get("temp", "aht20")


def _refs():
    return TEMP_SENSOR + ".temp", TEMP_SENSOR + ".hum"


def _db_path():
    p = sensorpipe.active_pipe()
    return p.history_path if p is not None else None


def _q(sql, args=()):
    p = _db_path()
    if not p:
        return []
    sensorpipe.flush_if_buffered(p)
    if not os.path.exists(p):
        return []
    with _db.open_ro(p, timeout=5) as db:
        return db.execute(sql, args).fetchall()


def _interval():
    try:
        e = drivers.effective(TEMP_SENSOR)
        return int(e["sampling"]["interval_s"]) if e else 60
    except Exception:  # noqa: BLE001
        return 60


def ac_params_public():
    if _det is None:
        return {}
    p = getattr(_det, "DEFAULTS", None) or _det.ACParams()
    d = asdict(p)
    out = {"min_run_min": round(d["min_run_s"] / 60, 1), "short_run_min": round(d["short_run_s"] / 60, 1),
           "merge_gap_min": round(d["merge_gap_s"] / 60, 1)}
    for k in ("dT_fast", "dT_very_fast", "dAH_fast", "osc_on", "prom_min", "min_span", "min_span_nosaw"):
        if k in d:
            out[k] = d[k]
    out["raw"] = d
    return out


def get_config():
    s = _interval()
    return {"sample_interval_s": s, "store_interval_s": s, "ac_params": ac_params_public(),
            "source": "sensord", "sensor": TEMP_SENSOR, "read_only": True}


def current():
    e = drivers.effective(TEMP_SENSOR)
    p = sensorpipe.active_pipe()
    live = {}
    if e and p is not None:
        period = int(e["sampling"]["interval_s"])
        for k in ("temp", "hum"):
            val, info = p.value("%s.%s" % (TEMP_SENSOR, k), period)
            if info is not None:
                live[k] = (val, info)
    now = int(time.time())
    r, err = None, None
    if live.get("temp") and live.get("hum") and live["temp"][0] is not None and live["hum"][0] is not None:
        info = live["temp"][1]
        ts = int(info.get("ctx_ts") or now)
        r = {"ts": ts, "temp": live["temp"][0], "hum": live["hum"][0], "age_s": max(0, now - ts), "source": "sensord"}
    else:
        err = "no fresh %s reading from sensord" % TEMP_SENSOR
        rows = _q("SELECT ts, value FROM readings WHERE ref = ? ORDER BY ts DESC LIMIT 1", (_refs()[0],))
        if rows:
            err += " (last stored %d s ago)" % (now - rows[0][0])
    return {"reading": r, "error": err, "config": get_config(), "server_time": now, "source": "sensord"}


def _pairs(frm, to, bucket=None, limit=None):
    rt, rh = _refs()
    if bucket:
        sql = ("SELECT (ts/?)*? b, AVG(CASE WHEN ref=? THEN value END), AVG(CASE WHEN ref=? THEN value END) "
               "FROM readings WHERE ref IN (?, ?) AND ts BETWEEN ? AND ? GROUP BY b ORDER BY b")
        args = (bucket, bucket, rt, rh, rt, rh, int(frm), int(to))
    else:
        sql = ("SELECT ts, MAX(CASE WHEN ref=? THEN value END), MAX(CASE WHEN ref=? THEN value END) "
               "FROM readings WHERE ref IN (?, ?) AND ts BETWEEN ? AND ? GROUP BY ts ORDER BY ts")
        args = (rt, rh, rt, rh, int(frm), int(to))
    if limit:
        sql += " LIMIT %d" % int(limit)
    return [(int(a), b, c) for a, b, c in _q(sql, args) if b is not None and c is not None]


def recent(since):
    now = int(time.time())
    frm = max(int(since) + 1, now - 6 * 3600)
    return {"points": [[t, round(a, 2), round(b, 2)] for t, a, b in _pairs(frm, now)], "server_time": now}


def history(frm, to, max_points):
    frm, to = int(frm), int(to)
    if to <= frm:
        return {"from": frm, "to": to, "bucket_s": 1, "points": []}
    bucket = max(1, -(-(to - frm) // max(1, max_points)))
    return {"from": frm, "to": to, "bucket_s": bucket,
            "points": [[t, round(a, 2), round(b, 2)] for t, a, b in _pairs(frm, to, bucket)]}


def stats(sel=None):
    rt = _refs()[0]
    rows = _q("SELECT COUNT(*), MIN(ts), MAX(ts) FROM readings WHERE ref = ?", (rt,))
    cnt, tmin, tmax = rows[0] if rows else (0, None, None)
    p = _db_path()
    db_bytes = 0
    for ext in ("", "-wal", "-shm"):
        try:
            db_bytes += os.path.getsize(p + ext)
        except (OSError, TypeError):
            pass
    bpr, store_s = 45.0, _interval()
    per_day = bpr * 86400.0 / store_s
    out = {"count": cnt or 0, "first_ts": tmin, "last_ts": tmax, "db_bytes": db_bytes, "data_bytes": round((cnt or 0) * bpr),
           "bytes_per_row": bpr, "est_bytes_per_sec": round(bpr / store_s, 4), "est_bytes_per_day": round(per_day),
           "est_bytes_per_month": round(per_day * 30), "source": "sensord"}
    if sel:
        r = _q("SELECT COUNT(*) FROM readings WHERE ref = ? AND ts BETWEEN ? AND ?", (rt, int(sel[0]), int(sel[1])))
        out["sel_count"] = r[0][0] if r else 0
        out["sel_bytes_est"] = round(out["sel_count"] * bpr)
    return out


def export_text(frm, to, fmt):
    rows = _pairs(frm, to)
    buf = io.StringIO()
    if fmt == "csv":
        w = csv.writer(buf)
        w.writerow(["timestamp_utc", "epoch_s", "temp_c", "humidity_pct"])
        for ts, t, h in rows:
            w.writerow([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)), ts, t, h])
    else:
        buf.write("# timestamp_utc        epoch_s     temp_C  hum_%\n")
        for ts, t, h in rows:
            buf.write("%s  %10d  %6.2f  %5.2f\n" % (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts)), ts, t, h))
    return buf.getvalue(), len(rows)


def handle(h, qs):
    """GET /api/* → (status, body str|bytes, ctype, extra headers) or None for 404."""
    import json
    import urllib.parse
    u = urllib.parse.urlparse(h.path)
    p, q = u.path, urllib.parse.parse_qs(u.query)
    g = lambda k, d: (q.get(k) or [d])[0]  # noqa: E731
    now = time.time()
    J = lambda o: (200, json.dumps(o, separators=(",", ":")), "application/json", None)  # noqa: E731
    if p == "/api/current":
        return J(current())
    if p == "/api/recent":
        return J(recent(float(g("since", "0"))))
    if p == "/api/history":
        to = float(g("to", now))
        frm = float(g("from", to - 3600))
        mx = min(6000, max(50, int(float(g("max", "1500")))))
        return J(history(frm, to, mx))
    if p == "/api/stats":
        sel = (float(q["from"][0]), float(q["to"][0])) if "from" in q and "to" in q else None
        return J(stats(sel))
    if p == "/api/config":
        return J(get_config())
    if p == "/api/export":
        to = float(g("to", now))
        frm = float(g("from", to - 86400))
        fmt = g("format", "csv").lower()
        fmt = fmt if fmt in ("csv", "txt") else "csv"
        text, n = export_text(frm, to, fmt)
        fn = "%s_%d_%d.%s" % (TEMP_SENSOR, int(frm), int(to), fmt)
        return (200, text, ("text/csv" if fmt == "csv" else "text/plain") + "; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="%s"' % fn, "X-Row-Count": str(n)})
    if p == "/api/time":
        return J({"server_time": int(now)})
    return None
