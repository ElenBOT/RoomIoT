#!/usr/bin/env python3
"""Dashboard time-series querying, reactive compute, and storage/dependency analytics."""
import copy
import math
import os
import sqlite3
import sys
import time

import computepy
import db as _db
import drivers
import mathexpr
import rollups

from page_schema import (
    DATA_FILE,
    HISTORY_DB,
    HERE,
    PageError,
    _rewrite_expr,
    load_all,
)


def _resolve_history_db(db_path=None):
    if db_path is not None:
        return db_path
    _pm = sys.modules.get("pages")
    if _pm is not None and hasattr(_pm, "HISTORY_DB"):
        return _pm.HISTORY_DB
    return HISTORY_DB


def metric_catalog():
    """All available raw and derived sensor fields from active drivers."""
    out = []
    for d in drivers.effective_all():
        sid = d["id"]
        sname = d.get("name") or sid
        interval = (d.get("sampling") or {}).get("interval_s", 60)
        for r in d.get("readings") or []:
            out.append({
                "key": "%s.%s" % (sid, r["key"]),
                "sensor_id": sid,
                "sensor_name": sname,
                "interval_s": interval,
                "tier": "raw",
                "source": "%s.%s" % (sid, r["key"]),
                "label": r.get("label") or r["key"],
                "unit": r.get("unit") or "",
                "digits": r.get("digits", 1),
                "type": "number",
                "color": r.get("color") or "#0e7490",
            })
        for r in d.get("derived") or []:
            out.append({
                "key": "%s.%s" % (sid, r["key"]),
                "sensor_id": sid,
                "sensor_name": sname,
                "interval_s": interval,
                "tier": "derived",
                "source": "%s.%s" % (sid, r["key"]),
                "label": r.get("label") or r["key"],
                "unit": r.get("unit") or "",
                "digits": r.get("digits", 1),
                "type": r.get("type") or "number",
                "color": r.get("color") or "#0f766e",
            })
    return out


def _downsample(pts, max_pts):
    return rollups._downsample_raw_avg_band(pts, max_pts)


def _sensor_intervals():
    res = {}
    try:
        for d in drivers.effective_all():
            res[d["id"]] = int((d.get("sampling") or {}).get("interval_s") or 60)
    except Exception:
        pass
    return res


def _query_ref_series_table(conn, ref, frm, to, table, col):
    try:
        cur = conn.execute(
            "SELECT ts, %s FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % (col, table),
            (ref, int(frm), int(to)),
        )
        return [[int(r[0]), r[1]] for r in cur.fetchall()]
    except sqlite3.OperationalError:
        return []


def _query_ref_series(conn, ref, frm, to, is_text=False):
    table = "readings_text" if is_text else "readings"
    col = "text" if is_text else "value"
    try:
        cur = conn.execute(
            "SELECT ts, %s FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % (col, table),
            (ref, int(frm), int(to)),
        )
        return [[int(r[0]), r[1]] for r in cur.fetchall()]
    except sqlite3.OperationalError:
        return []


def _query_ref_latest(conn, ref, is_text=False):
    table = "readings_text" if is_text else "readings"
    col = "text" if is_text else "value"
    try:
        row = conn.execute(
            "SELECT ts, %s FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % (col, table),
            (ref,),
        ).fetchone()
        if row:
            return {"ts": int(row[0]), "value": row[1], "type": "text" if is_text else "number"}
    except sqlite3.OperationalError:
        pass
    return None


def compute_reactive_series(expr, ref_series_map, intervals_map, history_loader=None, page_id=None, rle_refs=None):
    """Evaluate a cross-sensor computed metric reactively with staleness protection.

    Supports both Python def compute(sensors): functions and legacy math expressions.
    Whenever ANY referenced sensor has a sample at timestamp t, compute expr(t)
    using the latest sample <= t from each referenced sensor, ONLY IF:
      - every continuous (non-RLE) referenced sensor has a sample <= t with (t - ts_i) <= max_skew, AND
      - max(ts_i) - min(ts_i) <= max_skew across continuous refs
    where max_skew = max(180, 2 * largest_sampling_interval).
    RLE text references hold their latest state indefinitely across quiet spans.
    """
    is_py = computepy.is_python_compute(expr)
    if is_py:
        py_fn, refs = computepy.compile_compute(expr)
        ident_to_ref = None
        compiled = None
    else:
        norm_expr, ident_to_ref = _rewrite_expr(expr)
        compiled = mathexpr.compile_expr(norm_expr)
        refs = list(ident_to_ref.values())
        py_fn = None
    if not refs:
        return []

    ref_intervals = [int(intervals_map.get(r.split(".", 1)[0], 60)) for r in refs]
    max_skew = max(180, 2 * max(ref_intervals))

    clean_series = {}
    all_ts = set()
    for r in refs:
        pts = [p for p in (ref_series_map.get(r) or []) if p[1] is not None]
        pts.sort(key=lambda x: x[0])
        clean_series[r] = pts
        for p in pts:
            all_ts.add(p[0])

    if not all_ts:
        return []

    rle_set = set(rle_refs or ())
    sorted_ts = sorted(all_ts)
    ptrs = {r: 0 for r in refs}
    last_pt = {r: None for r in refs}
    out = []

    for t in sorted_ts:
        for r in refs:
            pts = clean_series[r]
            idx = ptrs[r]
            while idx < len(pts) and pts[idx][0] <= t:
                last_pt[r] = pts[idx]
                idx += 1
            ptrs[r] = idx

        ts_list = []
        vals = {}
        ok = True
        if is_py:
            for r in refs:
                lp = last_pt[r]
                if lp is None:
                    ok = False
                    break
                is_rle = (r in rle_set) or isinstance(lp[1], str)
                if not is_rle:
                    if (t - lp[0]) > max_skew:
                        ok = False
                        break
                    ts_list.append(lp[0])
                vals[r] = lp[1]
        else:
            for ident, r in ident_to_ref.items():
                lp = last_pt[r]
                if lp is None or (t - lp[0]) > max_skew:
                    ok = False
                    break
                ts_list.append(lp[0])
                vals[ident] = float(lp[1])
        if not ok:
            continue
        if ts_list and (max(ts_list) - min(ts_list)) > max_skew:
            continue
        try:
            if is_py:
                with computepy.history_scope(t, history_loader or computepy.map_history_loader(ref_series_map, page_id), page_id):
                    v = py_fn(vals)
            else:
                v = compiled.eval(vals)
            if v is None:
                continue
            if isinstance(v, bool):
                out.append([t, v])
            elif isinstance(v, (int, float)):
                if math.isfinite(v):
                    out.append([t, float(v)])
            elif isinstance(v, str):
                out.append([t, v])
        except Exception:
            continue

    return out


def _query_computed_latest(conn, cref, is_bool=False):
    try:
        row = conn.execute(
            "SELECT ts, value FROM computed_readings WHERE ref = ? ORDER BY ts DESC LIMIT 1",
            (cref,),
        ).fetchone()
        if row:
            v = bool(row[1] >= 0.5) if is_bool else float(row[1])
            return {"ts": int(row[0]), "value": v, "type": "bool" if is_bool else "number"}
    except sqlite3.OperationalError:
        pass
    try:
        row = conn.execute(
            "SELECT ts, text FROM computed_text WHERE ref = ? ORDER BY ts DESC LIMIT 1",
            (cref,),
        ).fetchone()
        if row:
            return {"ts": int(row[0]), "value": row[1], "type": "text"}
    except sqlite3.OperationalError:
        pass
    return None


def query_page_data(page, frm=None, to=None, max_pts=1000, db_path=None, downsample=True):
    dbp = db_path or HISTORY_DB
    now = int(time.time())
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts
    max_pts = max(50, min(6000, int(max_pts or 1000)))

    intervals = _sensor_intervals()
    for _m in page.get("metrics") or []:
        if _m.get("tier") == "computed":
            _eff_iv = rollups.schedule_effective_interval_s(_m)
            if _eff_iv is not None:
                intervals[_m["key"]] = _eff_iv
    series_out = {}
    latest = {}
    stats = {}
    tiers_used = {}
    linked_sids = set()

    needed_num_refs = set()
    needed_txt_refs = set()
    computed_metrics = []
    comp_refs = []
    cat_types = None
    for m in page.get("metrics") or []:
        if m["tier"] in ("raw", "derived"):
            src = m["source"]
            linked_sids.add(src.split(".", 1)[0])
            if m.get("type") == "text":
                needed_txt_refs.add(src)
            else:
                needed_num_refs.add(src)
        elif m["tier"] == "computed":
            if cat_types is None:
                cat_types = {c["key"]: c.get("type", "number") for c in metric_catalog()}
            computed_metrics.append(m)
            comp_refs.append(rollups.computed_ref(page["id"], m["key"]))
            for r in computepy.expr_refs(m["expr"]):
                if "." in r:
                    linked_sids.add(r.split(".", 1)[0])

    first_ts = None
    last_ts = None
    metric_latest = {}
    fallback_computed = []
    fallback_num_refs = set()
    fallback_txt_refs = set()

    import sensorpipe as _sp
    _sp.flush_if_buffered(dbp)
    if os.path.isfile(dbp):
        with _db.open_ro(dbp, timeout=5.0) as conn:
            all_refs = list(needed_num_refs | needed_txt_refs)
            # Include computed input refs for bounds/sensor status
            comp_input_refs = set()
            for m in computed_metrics:
                for r in computepy.expr_refs(m["expr"]):
                    comp_input_refs.add(r)
            first_ts, last_ts = rollups.query_bounds(conn, list(set(all_refs) | comp_input_refs), comp_refs)

            # Latest for all linked refs (fast O(log N) per ref)
            for ref in (needed_num_refs | comp_input_refs):
                if ref not in latest:
                    is_t = (cat_types or {}).get(ref) == "text"
                    latest[ref] = _query_ref_latest(conn, ref, is_text=is_t)
            for ref in needed_txt_refs:
                if ref not in latest:
                    latest[ref] = _query_ref_latest(conn, ref, is_text=True)

            # Direct raw / derived metrics via rollups
            for m in page.get("metrics") or []:
                if m["tier"] not in ("raw", "derived"):
                    continue
                key = m["key"]
                src = m["source"]
                lat = latest.get(src)
                metric_latest[key] = lat
                if m.get("type") == "text":
                    pts, cnt = rollups.query_text_series(conn, src, frm_ts, to_ts, max_pts=max_pts, downsample=downsample)
                    series_out[key] = pts
                    stats[key] = {"count": cnt, "latest": lat["value"] if lat else None}
                    tiers_used[key] = "raw_text"
                else:
                    pts, st, tier = rollups.query_numeric_series(
                        conn, src, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="readings"
                    )
                    dig = m.get("digits", 1) + 1
                    if st["count"]:
                        stats[key] = {
                            "min": round(st["min"], dig),
                            "max": round(st["max"], dig),
                            "avg": round(st["avg"], dig),
                            "count": st["count"],
                            "latest": lat["value"] if (lat and lat.get("value") is not None) else st["latest"],
                        }
                    else:
                        stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": lat["value"] if lat else None}
                    series_out[key] = pts
                    tiers_used[key] = tier

            # Computed metrics: prefer materialized computed_readings / rollups, fall back to reactive if unmaterialized
            for m in computed_metrics:
                key = m["key"]
                cref = rollups.computed_ref(page["id"], key)
                mat = rollups.has_materialized_computed(conn, cref)
                if mat is None:
                    fallback_computed.append(m)
                    for r in computepy.expr_refs(m["expr"]):
                        if (cat_types or {}).get(r) == "text":
                            fallback_txt_refs.add(r)
                        else:
                            fallback_num_refs.add(r)
                    continue

                is_bool_metric = (m.get("type") == "bool" or m.get("unit") == "bool")
                lat = _query_computed_latest(conn, cref, is_bool=is_bool_metric)
                if mat == "text":
                    pts, cnt = rollups.query_text_series(
                        conn, cref, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="computed_text"
                    )
                    series_out[key] = pts
                    stats[key] = {"count": cnt, "latest": lat["value"] if lat else None}
                    metric_latest[key] = lat
                    tiers_used[key] = "computed_text"
                elif is_bool_metric:
                    pts, st, tier = rollups.query_numeric_series(
                        conn, cref, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="computed_readings"
                    )
                    bool_pts = [[p[0], bool(p[1] >= 0.5)] for p in pts]
                    tc = int(round((st["avg"] or 0.0) * st["count"])) if st["count"] else 0
                    stats[key] = {
                        "count": st["count"],
                        "latest": lat["value"] if lat else (bool_pts[-1][1] if bool_pts else None),
                        "true_count": tc,
                    }
                    metric_latest[key] = lat or ({"ts": bool_pts[-1][0], "value": bool_pts[-1][1], "type": "bool"} if bool_pts else None)
                    series_out[key] = bool_pts
                    tiers_used[key] = tier
                else:
                    pts, st, tier = rollups.query_numeric_series(
                        conn, cref, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="computed_readings"
                    )
                    dig = m.get("digits", 1) + 1
                    if st["count"]:
                        stats[key] = {
                            "min": round(st["min"], dig),
                            "max": round(st["max"], dig),
                            "avg": round(st["avg"], dig),
                            "count": st["count"],
                            "latest": lat["value"] if (lat and lat.get("value") is not None) else st["latest"],
                        }
                    else:
                        stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": lat["value"] if lat else None}
                    metric_latest[key] = lat
                    series_out[key] = pts
                    tiers_used[key] = tier

            # Reactive fallback for any unmaterialized computed metric (e.g. ad-hoc test DBs)
            if fallback_computed:
                fb_raw = {}
                fb_rle = set()
                for r in fallback_num_refs:
                    if "." not in r:
                        # t171u: same-dashboard computed metric
                        cin = rollups.computed_ref(page["id"], r)
                        mat_in = rollups.has_materialized_computed(conn, cin)
                        if mat_in == "text":
                            pts_c, _ = rollups.query_text_series(conn, cin, frm_ts, to_ts, downsample=False, source_table="computed_text", carry_in=True)
                            fb_rle.add(r)
                        else:
                            pts_c = _query_ref_series_table(conn, cin, frm_ts, to_ts, "computed_readings", "value")
                            if not pts_c:
                                pts_c, _ = rollups.query_text_series(conn, cin, frm_ts, to_ts, downsample=False, source_table="computed_text", carry_in=True)
                                if pts_c:
                                    fb_rle.add(r)
                        fb_raw[r] = pts_c
                        continue
                    fb_raw[r] = _query_ref_series(conn, r, frm_ts, to_ts, is_text=False)
                for r in fallback_txt_refs:
                    pts_t, _ = rollups.query_text_series(conn, r, frm_ts, to_ts, downsample=False, source_table="readings_text", carry_in=True)
                    fb_raw[r] = pts_t
                    fb_rle.add(r)
                for m in fallback_computed:
                    key = m["key"]
                    pts = compute_reactive_series(
                        m["expr"], fb_raw, intervals,
                        history_loader=computepy.db_history_loader(conn, page["id"]),
                        page_id=page["id"], rle_refs=fb_rle,
                    )
                    is_bool_metric = (m.get("type") == "bool" or m.get("unit") == "bool" or (pts and isinstance(pts[-1][1], bool)))
                    tiers_used[key] = "reactive"
                    if is_bool_metric:
                        bool_pts = [[p[0], bool(p[1])] for p in pts if p[1] is not None]
                        if bool_pts:
                            stats[key] = {"count": len(bool_pts), "latest": bool_pts[-1][1], "true_count": sum(1 for p in bool_pts if p[1])}
                            metric_latest[key] = {"ts": bool_pts[-1][0], "value": bool_pts[-1][1], "type": "bool"}
                        else:
                            stats[key] = {"count": 0, "latest": None, "true_count": 0}
                            metric_latest[key] = None
                        series_out[key] = bool_pts[-max_pts:] if downsample else bool_pts
                    elif pts and isinstance(pts[-1][1], str):
                        stats[key] = {"count": len(pts), "latest": pts[-1][1]}
                        metric_latest[key] = {"ts": pts[-1][0], "value": pts[-1][1], "type": "text"}
                        series_out[key] = pts[-max_pts:] if downsample else pts
                    elif pts:
                        num_pts = [[p[0], float(p[1])] for p in pts if isinstance(p[1], (int, float)) and not isinstance(p[1], bool)]
                        vals = [p[1] for p in num_pts]
                        dig = m.get("digits", 1) + 1
                        stats[key] = {
                            "min": round(min(vals), dig),
                            "max": round(max(vals), dig),
                            "avg": round(sum(vals) / len(vals), dig),
                            "count": len(vals),
                            "latest": num_pts[-1][1],
                        }
                        metric_latest[key] = {"ts": num_pts[-1][0], "value": num_pts[-1][1], "type": "number"}
                        series_out[key] = _downsample(num_pts, max_pts) if downsample else num_pts
                    else:
                        stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": None}
                        metric_latest[key] = None
                        series_out[key] = []
    else:
        for m in page.get("metrics") or []:
            key = m["key"]
            series_out[key] = []
            metric_latest[key] = None
            stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": None}

    sensors_info = []
    eff_by_id = {d["id"]: d for d in drivers.effective_all()}
    for sid in sorted(linked_sids):
        d = eff_by_id.get(sid)
        interval_s = int((d.get("sampling") or {}).get("interval_s") or 60) if d else 60
        s_ts = None
        for r, lv in latest.items():
            if r.startswith(sid + ".") and lv and lv.get("ts"):
                if s_ts is None or lv["ts"] > s_ts:
                    s_ts = lv["ts"]
        age_s = (now - s_ts) if s_ts else None
        status = "live" if (age_s is not None and age_s <= max(180, 3 * interval_s)) else ("stale" if s_ts else "no_data")
        sensors_info.append({
            "id": sid,
            "name": d.get("name") if d else sid,
            "model": d.get("model") if d else sid,
            "interval_s": interval_s,
            "enabled": bool(d.get("enabled", True)) if d else False,
            "last_ts": s_ts,
            "age_s": age_s,
            "status": status,
            "link": "sensors.html?id=%s" % sid,
        })

    return {
        "ok": True,
        "page": page,
        "range": {"from": frm_ts, "to": to_ts, "first_ts": first_ts, "last_ts": last_ts},
        "series": series_out,
        "latest": metric_latest,
        "stats": stats,
        "tiers": tiers_used,
        "sensors": sensors_info,
    }

def export_scope_keys(page, chart=None, axis=None):
    """t130u: columns for a page download. chart=None -> every metric of the page (as before);
    chart=<chart id> -> the metrics on that chart; + axis=<index> -> only that axis of the chart.
    Returns (keys, suffix) or raises ValueError for an unknown chart / axis."""
    metrics = page.get("metrics") or []
    all_keys = [m["key"] for m in metrics]
    if chart is None:
        if axis is not None:
            raise ValueError("axis needs a chart")
        return all_keys, ""
    ch = next((c for c in page.get("charts") or [] if c.get("id") == chart), None)
    if ch is None:
        raise ValueError("unknown chart: %s" % chart)
    axes = ch.get("axes") or []
    if axis is None:
        picked = [k for a in axes for k in (a.get("metrics") or [])]
        suffix = "-" + chart
    else:
        if axis < 0 or axis >= len(axes):
            raise ValueError("chart %s has no axis %d" % (chart, axis))
        picked = list(axes[axis].get("metrics") or [])
        suffix = "-%s-axis%d" % (chart, axis + 1)
    keys = [k for k in all_keys if k in picked]          # page metric order, no duplicates
    return keys, suffix



def _isnum(c):
    try:
        float(c)
        return True
    except (TypeError, ValueError):
        return c in ("True", "False")


# ---------------------------------------------------------------- t136u: sensor dependency + storage estimate
def _dbstat_bytes(conn):
    """{object name: bytes} from dbstat, or None when SQLite was built without dbstat."""
    try:
        return {n: int(b) for n, b in conn.execute("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name")}
    except sqlite3.Error:
        return None


def storage_stats(db_path=None):
    """Measured bytes per stored row, including the PRIMARY KEY index, separately for the numeric
    table (readings) and the text table (readings_text). Falls back to file size / rows."""
    dbp = db_path or HISTORY_DB
    out = {"db_bytes": 0, "rows_num": 0, "rows_text": 0, "bytes_per_row_num": 60.0, "bytes_per_row_text": 74.0,
           "method": "fallback", "retention_days": None, "refs": {}}
    try:
        import sensorpipe
        out["retention_days"] = getattr(sensorpipe, "HISTORY_DAYS", None)
    except Exception:
        pass
    import sensorpipe as _sp
    _sp.flush_if_buffered(dbp)
    if not os.path.isfile(dbp):
        return out
    out["db_bytes"] = os.path.getsize(dbp)
    with _db.open_ro(dbp, timeout=5.0) as conn:
        tabs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        staged = {}
        if getattr(conn, "overlay", False):
            for kind, ref, n in conn.execute(
                    "SELECT kind, ref, COUNT(*) FROM main.history_recent WHERE kind IN (0, 1) GROUP BY kind, ref"):
                staged.setdefault(kind, {})[ref] = n

        def _counts(tab, kind):
            # GROUP BY on the main table stays an index scan; staged rows are added here
            per = dict(conn.execute("SELECT ref, COUNT(*) FROM main.%s GROUP BY ref" % tab).fetchall())
            for ref, n in staged.get(kind, {}).items():
                per[ref] = per.get(ref, 0) + n
            return per
        if "readings" in tabs:
            per = _counts("readings", 0)
            out["rows_num"] = sum(per.values())
            for ref, n in per.items():
                out["refs"][ref] = {"rows": n, "table": "num"}
        if "readings_text" in tabs:
            per = _counts("readings_text", 1)
            out["rows_text"] = sum(per.values())
            for ref, n in per.items():
                out["refs"][ref] = {"rows": n, "table": "text"}
        st = _dbstat_bytes(conn)
        if st:
            if out["rows_num"]:
                out["bytes_per_row_num"] = (st.get("readings", 0) + st.get("sqlite_autoindex_readings_1", 0)) / out["rows_num"]
            if out["rows_text"]:
                out["bytes_per_row_text"] = (st.get("readings_text", 0) + st.get("sqlite_autoindex_readings_text_1", 0)) / out["rows_text"]
            out["method"] = "dbstat (table + primary-key index pages) / rows"
        else:
            tot = out["rows_num"] + out["rows_text"]
            if tot:
                out["bytes_per_row_num"] = out["bytes_per_row_text"] = out["db_bytes"] / tot
            out["method"] = "db file size / rows"
    for k in ("bytes_per_row_num", "bytes_per_row_text"):
        out[k] = round(out[k], 2)
    return out


def _sensor_stored_refs(d):
    """Refs sensord's pipeline stores for one sensor on every sample: all raw readings + all derived."""
    sid = d["id"]
    refs = [{"ref": "%s.%s" % (sid, r["key"]), "tier": "raw", "kind": "text" if r.get("type") == "text" else "num"}
            for r in d.get("readings") or []]
    refs += [{"ref": "%s.%s" % (sid, r["key"]), "tier": "derived", "kind": "text" if r.get("type") == "text" else "num"}
             for r in d.get("derived") or []]
    return refs


def _metric_refs(m):
    if m.get("tier") == "computed":
        try:
            return list(computepy.expr_refs(m.get("expr") or ""))
        except Exception:
            return []
    src = str(m.get("source") or "")
    return [src] if src else []


def page_sensor_deps(page, pages=None, db_path=None):
    """t136u: sensors a page depends on. Walks every metric: raw/derived -> its source ref,
    computed -> the refs in its expression; derived sensor readings are followed to the raw
    readings of the same sensor. Storage is per sensor: every sample stores all raw + derived
    readings of that sensor, whatever the page shows."""
    pages = pages if pages is not None else load_all()
    eff = {d["id"]: d for d in drivers.effective_all()}
    st = storage_stats(db_path)
    titles = {p["id"]: p.get("title") or p["id"] for p in pages}

    def sensors_of(p):
        found = {}
        for m in p.get("metrics") or []:
            for ref in _metric_refs(m):
                sid = ref.split(".", 1)[0]
                if sid in eff:
                    found.setdefault(sid, [])
                    if m["key"] not in found[sid]:
                        found[sid].append(m["key"])
        return found

    usage = {}
    for p in pages:
        for sid in sensors_of(p):
            usage.setdefault(sid, []).append(p["id"])

    def cost(sid):
        d = eff[sid]
        smp = d.get("sampling") or {}
        interval = int(smp.get("interval_s") or 60)
        refs = _sensor_stored_refs(d)
        per_sample = 0.0
        for r in refs:
            per_sample += st["bytes_per_row_text"] if r["kind"] == "text" else st["bytes_per_row_num"]
        spd = 86400.0 / max(1, interval)
        bpd = spd * per_sample
        return refs, interval, smp, spd, bpd

    mine = sensors_of(page)
    sensors = []
    for sid, keys in mine.items():
        d = eff[sid]
        refs, interval, smp, spd, bpd = cost(sid)
        used_refs = set()
        for m in page.get("metrics") or []:
            if m["key"] in keys:
                used_refs.update(r for r in _metric_refs(m) if r.split(".", 1)[0] == sid)
        sensors.append({
            "id": sid,
            "name": d.get("name") or sid,
            "model": d.get("model") or sid,
            "enabled": bool(d.get("enabled", True)),
            "interval_s": interval,
            "min_s": int(smp.get("min_s") or 1),
            "max_s": int(smp.get("max_s") or 3600),
            "page_metrics": keys,
            "used_refs": sorted(used_refs),
            "stored_refs": refs,
            "stored_rows_per_sample": len(refs),
            "samples_per_day": round(spd, 2),
            "rows_per_day": round(spd * len(refs), 2),
            "bytes_per_day": round(bpd, 1),
            "kb_per_day": round(bpd / 1024, 2),
            "mb_per_month": round(bpd * 30 / (1024 * 1024), 3),
            "other_pages": [{"id": q, "title": titles.get(q, q)} for q in usage.get(sid, []) if q != page["id"]],
        })
    # t141u: include materialized computed metrics storage for this page
    computed_storage = []
    for m in page.get("metrics") or []:
        if m.get("tier") != "computed" or not m.get("expr"):
            continue
        mrefs = _metric_refs(m)
        sids_m = [r.split(".", 1)[0] for r in mrefs if r.split(".", 1)[0] in eff]
        iv_m = min([max(1, int((eff[s].get("sampling") or {}).get("interval_s") or 60)) for s in sids_m] or [60])
        spd_m = 86400.0 / iv_m
        is_txt_m = m.get("type") == "text"
        bpd_m = spd_m * (st["bytes_per_row_text"] if is_txt_m else st["bytes_per_row_num"] * ROLLUP_OVERHEAD)
        computed_storage.append({
            "key": m["key"],
            "label": m.get("label") or m["key"],
            "interval_s": iv_m,
            "bytes_per_day": round(bpd_m, 1),
            "kb_per_day": round(bpd_m / 1024.0, 2),
            "mb_per_month": round(bpd_m * 30.0 / (1024.0 * 1024.0), 3),
        })
    comp_bpd = sum(x["bytes_per_day"] for x in computed_storage)
    page_bpd = sum(x["bytes_per_day"] for x in sensors) + comp_bpd
    all_bpd = 0.0
    db_total = []
    for sid, d in sorted(eff.items()):
        if not d.get("enabled", True):
            continue
        refs, interval, smp, spd, bpd = cost(sid)
        all_bpd += bpd
        db_total.append({"id": sid, "interval_s": interval, "kb_per_day": round(bpd / 1024, 2)})
    return {
        "ok": True,
        "page_id": page["id"],
        "sensors": sensors,
        "computed_metrics": computed_storage,
        "page_total": {"kb_per_day": round(page_bpd / 1024, 2), "mb_per_month": round(page_bpd * 30 / (1024 * 1024), 3)},
        "db_total": {"kb_per_day": round(all_bpd / 1024, 2), "mb_per_month": round(all_bpd * 30 / (1024 * 1024), 3),
                     "sensors": db_total},
        "storage": {k: st[k] for k in ("db_bytes", "rows_num", "rows_text", "bytes_per_row_num", "bytes_per_row_text",
                                       "method", "retention_days")},
        "month_days": 30,
    }


# ---------------------------------------------------------------- t141u: sensor storage + full-res sensor export
ROLLUP_OVERHEAD = 1.30   # 5m (~27%) + 1h (~2.2%) + 6h (~0.4%)


def sensor_storage_estimate(d, st=None, db_path=None):
    """Estimated KB/day and MB/month for one sensor (raw + derived + numeric rollups)."""
    st = st or storage_stats(db_path)
    refs = _sensor_stored_refs(d)
    smp = d.get("sampling") or {}
    interval = max(1, int(smp.get("interval_s") or 60))
    spd = 86400.0 / interval
    bpd = spd * sum(
        (st["bytes_per_row_text"] if r["kind"] == "text" else st["bytes_per_row_num"] * ROLLUP_OVERHEAD)
        for r in refs
    )
    return {
        "interval_s": interval,
        "stored_rows_per_sample": len(refs),
        "bytes_per_day": round(bpd, 1),
        "kb_per_day": round(bpd / 1024.0, 2),
        "mb_per_month": round(bpd * 30.0 / (1024.0 * 1024.0), 3),
    }

