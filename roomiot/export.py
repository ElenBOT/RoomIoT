"""CSV and TXT data export for dashboards and sensors (extracted from pages.py).

Supports Raw (with live RLE Forward-Fill expansion) and aligned time-bucket
intervals (1m, 5m, 1h), reusing pre-aggregated rollup tables for 5m and 1h.
"""
import csv
import datetime
import io
import math
import os
import re
import sqlite3
import time

import db as _db
import drivers
import pages as _pages
import rollups

EXPORT_ALIGNS = {
    "raw": (None, "Raw (RLE expanded)"),
    "1m": (60, "1 min (aligned)"),
    "5m": (300, "5 min (aligned)"),
    "1h": (3600, "1 hour (aligned)"),
}

def _parse_align(align):
    norm = (align or "raw").strip().lower()
    if norm not in EXPORT_ALIGNS:
        raise ValueError("align must be one of: raw, 1m, 5m, 1h")
    step, label = EXPORT_ALIGNS[norm]
    return norm, step, label

def _query_rle_with_seed(conn, table, ref, frm_ts, to_ts):
    """Return (seed_val_before_frm, [[ts, text], ...]) for an RLE text ref in [frm_ts, to_ts]."""
    try:
        prev = conn.execute(
            "SELECT text FROM %s WHERE ref = ? AND ts < ? ORDER BY ts DESC LIMIT 1" % table,
            (ref, int(frm_ts)),
        ).fetchone()
        seed = prev[0] if prev is not None else None
        rows = conn.execute(
            "SELECT ts, text FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % table,
            (ref, int(frm_ts), int(to_ts)),
        ).fetchall()
        return seed, [[int(r[0]), r[1]] for r in rows if r[1] is not None]
    except sqlite3.OperationalError:
        return None, []

def _query_bucketed_numeric(conn, source_table, ref, frm_ts, to_ts, step, is_bool=False):
    """Return {bucket_ts: avg_or_bool} for [frm_ts, to_ts], using rollups_5m/rollups_1h when populated."""
    frm_i, to_i, st_i = int(frm_ts), int(to_ts), int(step)
    if st_i in (300, 3600):
        rtbl = "rollups_5m" if st_i == 300 else "rollups_1h"
        b_lo = (frm_i // st_i) * st_i
        b_hi = (to_i // st_i) * st_i
        try:
            pending = _db.recent_rollups(conn, rtbl, ref)
            has_any = pending or conn.execute("SELECT 1 FROM %s WHERE ref = ? LIMIT 1" % rtbl, (ref,)).fetchone()
            if has_any:
                rows = conn.execute(
                    "SELECT bucket, avg FROM %s WHERE ref = ? AND bucket >= ? AND bucket <= ? ORDER BY bucket ASC" % rtbl,
                    (ref, b_lo, b_hi),
                ).fetchall()
                if pending:
                    rows = _db.apply_recent_rollups(
                        rows, {b: (b, r[1]) for b, r in pending.items() if b_lo <= b <= b_hi})
                return {int(b): (bool(v >= 0.5) if is_bool else float(v)) for b, v in rows if v is not None}
        except sqlite3.OperationalError:
            pass
    try:
        rows = conn.execute(
            "SELECT (ts / ?) * ? AS b, AVG(value) FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? GROUP BY b ORDER BY b ASC" % source_table,
            (st_i, st_i, ref, frm_i, to_i),
        ).fetchall()
        return {int(b): (bool(v >= 0.5) if is_bool else float(v)) for b, v in rows if v is not None}
    except sqlite3.OperationalError:
        return {}

def _build_aligned_matrix(num_cols, rle_cols, frm_ts, to_ts, step):
    """Assemble (sorted_ts_list, ts_map) with on-the-fly RLE forward-fill (raw or bucketed)."""
    ts_map = {}
    if step is None:
        all_ts = set()
        for k, m in num_cols.items():
            for ts, v in m.items():
                all_ts.add(ts)
                ts_map.setdefault(ts, {})[k] = v
        for k, (_, pts) in rle_cols.items():
            for ts, _ in pts:
                all_ts.add(ts)
        if not all_ts and any(seed is not None for seed, _ in rle_cols.values()):
            all_ts.add(int(frm_ts) if int(frm_ts) > 0 else int(to_ts))
        ts_list = sorted(all_ts)
        for ts in ts_list:
            ts_map.setdefault(ts, {})
        for k, (seed, pts) in rle_cols.items():
            cur, idx, n = seed, 0, len(pts)
            for ts in ts_list:
                while idx < n and pts[idx][0] <= ts:
                    cur = pts[idx][1]
                    idx += 1
                if cur is not None:
                    ts_map[ts][k] = cur
        return ts_list, ts_map

    all_b = set()
    for k, m in num_cols.items():
        for b, v in m.items():
            all_b.add(b)
            ts_map.setdefault(b, {})[k] = v
    for k, (_, pts) in rle_cols.items():
        for ts, _ in pts:
            all_b.add((int(ts) // step) * step)
    if all_b:
        first_b, last_b = min(all_b), max(all_b)
        ts_list = list(range(first_b, last_b + 1, step))
    elif any(seed is not None for seed, _ in rle_cols.values()):
        b0 = ((int(frm_ts) if int(frm_ts) > 0 else int(to_ts)) // step) * step
        ts_list = [b0]
    else:
        ts_list = []
    for b in ts_list:
        ts_map.setdefault(b, {})
    for k, (seed, pts) in rle_cols.items():
        cur, idx, n = seed, 0, len(pts)
        for b in ts_list:
            end_ts = b + step - 1
            while idx < n and pts[idx][0] <= end_ts:
                cur = pts[idx][1]
                idx += 1
            if cur is not None:
                ts_map[b][k] = cur
    return ts_list, ts_map

def _csv_cell(v, m=None, aligned=False):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return v
    if aligned and isinstance(v, float):
        d = int(m.get("digits", 1)) if m else 1
        return round(v, max(d + 2, 4))
    return v

def _export_page_matrix(page, frm, to, keys, db_path=None, align="raw"):
    align_norm, step, align_label = _parse_align(align)
    dbp = db_path or _pages.HISTORY_DB
    now = int(time.time())
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts

    metrics_by_key = {m["key"]: m for m in page.get("metrics") or []}
    num_cols = {}
    rle_cols = {}
    unmat_computed = []
    first_ts = None

    import sensorpipe as _sp
    _sp.flush_if_buffered(dbp)
    if os.path.isfile(dbp):
        with _db.open_ro(dbp, timeout=5.0) as conn:
            for k in keys:
                m = metrics_by_key.get(k)
                if not m:
                    continue
                tier = m.get("tier")
                is_bool = (m.get("type") == "bool" or m.get("unit") == "bool")
                if tier in ("raw", "derived"):
                    src = m.get("source")
                    if not src:
                        continue
                    is_txt = m.get("type") == "text"
                    if not is_txt:
                        # Check readings_text if readings has no rows (defensive)
                        try:
                            has_num = conn.execute("SELECT 1 FROM readings WHERE ref = ? LIMIT 1", (src,)).fetchone()
                            if not has_num and conn.execute("SELECT 1 FROM readings_text WHERE ref = ? LIMIT 1", (src,)).fetchone():
                                is_txt = True
                        except sqlite3.OperationalError:
                            pass
                    if is_txt:
                        rle_cols[k] = _query_rle_with_seed(conn, "readings_text", src, frm_ts, to_ts)
                    elif step is None:
                        pts = _pages._query_ref_series(conn, src, frm_ts, to_ts, is_text=False)
                        num_cols[k] = {int(ts): float(v) for ts, v in pts if v is not None}
                    else:
                        num_cols[k] = _query_bucketed_numeric(conn, "readings", src, frm_ts, to_ts, step, is_bool=is_bool)
                elif tier == "computed":
                    cref = rollups.computed_ref(page["id"], k)
                    mat = rollups.has_materialized_computed(conn, cref)
                    if mat == "text":
                        rle_cols[k] = _query_rle_with_seed(conn, "computed_text", cref, frm_ts, to_ts)
                    elif mat == "number":
                        if step is None:
                            pts = _pages._query_ref_series_table(conn, cref, frm_ts, to_ts, "computed_readings", "value")
                            num_cols[k] = {
                                int(ts): (bool(v >= 0.5) if is_bool else float(v))
                                for ts, v in pts if v is not None
                            }
                        else:
                            num_cols[k] = _query_bucketed_numeric(conn, "computed_readings", cref, frm_ts, to_ts, step, is_bool=is_bool)
                    elif mat is None:
                        unmat_computed.append(k)

    if unmat_computed:
        data = _pages.query_page_data(page, frm=frm_ts, to=to_ts, max_pts=6000, db_path=dbp, downsample=False)
        first_ts = (data.get("range") or {}).get("first_ts")
        for k in unmat_computed:
            pts = data["series"].get(k) or []
            if pts and isinstance(pts[-1][1], str):
                rle_cols[k] = (None, [[int(pt[0]), pt[1]] for pt in pts if pt[1] is not None])
            elif step is None:
                num_cols[k] = {int(pt[0]): pt[1] for pt in pts if pt[1] is not None}
            else:
                m = metrics_by_key.get(k) or {}
                is_bool = (m.get("type") == "bool" or m.get("unit") == "bool")
                buckets = {}
                for pt in pts:
                    if pt[1] is None:
                        continue
                    b = (int(pt[0]) // step) * step
                    buckets.setdefault(b, []).append(1.0 if pt[1] is True else (0.0 if pt[1] is False else float(pt[1])))
                num_cols[k] = {
                    b: (bool((sum(vs) / len(vs)) >= 0.5) if is_bool else (sum(vs) / len(vs)))
                    for b, vs in buckets.items()
                }

    ts_list, ts_map = _build_aligned_matrix(num_cols, rle_cols, frm_ts, to_ts, step)
    rg = {"from": frm_ts, "to": to_ts, "first_ts": first_ts or (ts_list[0] if ts_list else None)}
    return ts_list, ts_map, rg, align_norm, step, align_label

def export_page_csv(page, frm=None, to=None, db_path=None, keys=None, align="raw"):
    metrics = page.get("metrics") or []
    metrics_by_key = {m["key"]: m for m in metrics}
    if keys is None:
        keys = [m["key"] for m in metrics]
    ts_list, ts_map, _, _, step, _ = _export_page_matrix(page, frm, to, keys, db_path=db_path, align=align)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts"] + keys)
    aligned = step is not None
    for ts in ts_list:
        row = ts_map[ts]
        w.writerow([ts] + [_csv_cell(row.get(k, ""), metrics_by_key.get(k), aligned=aligned) for k in keys])
    return buf.getvalue()

# ---------------------------------------------------------------- t132u: shared download modal
EXPORT_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

def _axis_label(chart, i):
    axes = chart.get("axes") or []
    ax = axes[i] if i < len(axes) else {}
    return ax.get("name") or ("Axis %d" % (i + 1))

def export_selection(page, charts=None, axes=None):
    """t132u: multi-selection for the download modal.

    charts: chart ids (every axis of that chart). axes: "chart_id:axis_no" with a 1-based axis
    number, the same numbering as the legacy filename suffix -axisN. Every id must match
    ^[A-Za-z_][A-Za-z0-9_]*$. Returns (keys, columns, suffix):
      keys    - metric keys in page metric order, no duplicates
      columns - [{"key", "chart", "axis"}] one per selected axis, in page chart order; a metric on
                two selected axes appears twice (TXT uses this)
    Raises ValueError for a malformed or unknown id."""
    charts = list(charts or [])
    axes = list(axes or [])
    by_id = {c.get("id"): c for c in page.get("charts") or []}
    want = {}                                   # chart id -> set of axis indexes
    for cid in charts:
        if not EXPORT_ID_RE.match(cid or ""):
            raise ValueError("invalid chart id: %r" % cid)
        if cid not in by_id:
            raise ValueError("unknown chart: %s" % cid)
        want.setdefault(cid, set()).update(range(len(by_id[cid].get("axes") or [])))
    for spec in axes:
        parts = (spec or "").split(":")
        if len(parts) != 2 or not EXPORT_ID_RE.match(parts[0]) or not re.match(r"^[0-9]+$", parts[1]):
            raise ValueError("axis must be chart_id:axis_no (axis_no 1-based): %r" % spec)
        cid, no = parts[0], int(parts[1])
        if cid not in by_id:
            raise ValueError("unknown chart: %s" % cid)
        n = len(by_id[cid].get("axes") or [])
        if no < 1 or no > n:
            raise ValueError("chart %s has no axis %d" % (cid, no))
        want.setdefault(cid, set()).add(no - 1)
    if not want:
        raise ValueError("nothing selected")
    columns, picked = [], []
    for c in page.get("charts") or []:
        cid = c.get("id")
        if cid not in want:
            continue
        for i, ax in enumerate(c.get("axes") or []):
            if i not in want[cid]:
                continue
            for k in ax.get("metrics") or []:
                columns.append({"key": k, "chart": cid, "axis": i})
                picked.append(k)
    all_keys = [m["key"] for m in page.get("metrics") or []]
    keys = [k for k in all_keys if k in picked]
    if len(want) == 1:
        cid = next(iter(want))
        idx = sorted(want[cid])
        if len(idx) == len(by_id[cid].get("axes") or []):
            suffix = "-" + cid
        elif len(idx) == 1:
            suffix = "-%s-axis%d" % (cid, idx[0] + 1)
        else:
            suffix = "-selection"
    else:
        suffix = "-selection"
    return keys, columns, suffix

def _export_rows(page, frm, to, keys, db_path=None, align="raw"):
    ts_list, ts_map, rg, _, _, align_label = _export_page_matrix(page, frm, to, keys, db_path=db_path, align=align)
    return {"range": rg, "align_label": align_label, "ts_list": ts_list}, ts_map

def _taipei(ts):
    from datetime import datetime, timezone, timedelta
    return datetime.fromtimestamp(int(ts), timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")

def _txt_cell(v, m):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (int, float)):
        d = m.get("digits", 1) if m else 1
        try:
            return ("%%.%df" % int(d)) % float(v)
        except (TypeError, ValueError):
            return str(v)
    return str(v)

def export_page_txt(page, frm=None, to=None, db_path=None, keys=None, columns=None, align="raw"):
    """t132u: human-readable TXT export. '#' comment header (page, range in Asia/Taipei, columns and
    units), then fixed-width aligned columns: ts, time (Asia/Taipei), then the values.
    columns (from export_selection) gives one column per selected axis, headed
    "<chart> / <axis>: <metric>"; without it every key is one column headed by its label."""
    metrics = {m["key"]: m for m in page.get("metrics") or []}
    if keys is None:
        keys = [m["key"] for m in page.get("metrics") or []]
    data, ts_map = _export_rows(page, frm, to, keys, db_path, align=align)
    if columns is None:
        columns = [{"key": k, "chart": None, "axis": None} for k in keys]
    charts = {c.get("id"): c for c in page.get("charts") or []}

    heads, units = ["ts", "time (Asia/Taipei)"], ["", ""]
    for col in columns:
        m = metrics.get(col["key"], {})
        label = m.get("label") or col["key"]
        if col["chart"] is not None and col["chart"] in charts:
            heads.append("%s / %s: %s" % (charts[col["chart"]].get("title") or col["chart"],
                                          _axis_label(charts[col["chart"]], col["axis"]), label))
        else:
            heads.append("%s (%s)" % (label, col["key"]) if label != col["key"] else col["key"])
        u = m.get("unit") or ""
        units.append("" if u in ("", "bool") else u)
    rows = []
    for ts in sorted(ts_map):
        row = ts_map[ts]
        rows.append([str(ts), _taipei(ts)] + [_txt_cell(row.get(c["key"]), metrics.get(c["key"])) for c in columns])
    widths = [max(len(heads[i]), len(units[i]), *(len(r[i]) for r in rows)) if rows
              else max(len(heads[i]), len(units[i])) for i in range(len(heads))]

    def fmt(cells):
        out = []
        for i, c in enumerate(cells):
            out.append(c.rjust(widths[i]) if i < 2 or _pages._isnum(c) or c == "" else c.ljust(widths[i]))
        return "  ".join(out).rstrip()

    rg = data.get("range") or {}
    tss = sorted(ts_map)
    a = rg.get("from") if frm is None else frm
    b = rg.get("to") if to is None else to
    if a is not None and int(a) <= 0:
        a = tss[0] if tss else rg.get("first_ts")
    rng = "%s  to  %s" % (_taipei(a) if a else "?", _taipei(b) if b else "?")
    lines = ["# Room IoT export: %s (%s)" % (page.get("title") or page.get("id"), page.get("id")),
             "# Range: %s (Asia/Taipei, UTC+8)" % rng,
             "# Rows: %d  |  Interval: %s" % (len(rows), data.get("align_label", "Raw (RLE expanded)")),
             "#"]
    lines.append(fmt(heads))
    if any(units):
        lines.append(fmt(units))
    lines.append("-" * len(fmt([("x" * w) for w in widths])))
    lines += [fmt(r) for r in rows]
    return "\n".join(lines) + "\n"

def _sensor_export_rows(eff, frm, to, keys=None, db_path=None, align="raw"):
    """Rows for one sensor from readings + readings_text, with RLE expansion and optional alignment."""
    _, step, align_label = _parse_align(align)
    dbp = db_path or _pages.HISTORY_DB
    sid = eff["id"]
    now = int(time.time())
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts

    all_meta = []
    for r in eff.get("readings") or []:
        all_meta.append({"key": r["key"], "label": r.get("label") or r["key"], "unit": r.get("unit") or "",
                         "digits": r.get("digits", 1), "type": r.get("type") or "number", "tier": "raw"})
    for r in eff.get("derived") or []:
        all_meta.append({"key": r["key"], "label": r.get("label") or r["key"], "unit": r.get("unit") or "",
                         "digits": r.get("digits", 1), "type": r.get("type") or "number", "tier": "derived"})
    meta_by_key = {m["key"]: m for m in all_meta}
    if keys:
        sel = [meta_by_key[k] for k in keys if k in meta_by_key]
    else:
        sel = all_meta
    num_cols = {}
    rle_cols = {}
    import sensorpipe as _sp
    _sp.flush_if_buffered(dbp)
    if os.path.isfile(dbp) and sel:
        with _db.open_ro(dbp, timeout=5.0) as conn:
            for m in sel:
                ref = "%s.%s" % (sid, m["key"])
                is_txt = m["type"] == "text"
                is_bool = m["type"] == "bool" or m["unit"] == "bool"
                if not is_txt:
                    try:
                        has_num = conn.execute("SELECT 1 FROM readings WHERE ref = ? LIMIT 1", (ref,)).fetchone()
                        if not has_num and conn.execute("SELECT 1 FROM readings_text WHERE ref = ? LIMIT 1", (ref,)).fetchone():
                            is_txt = True
                    except sqlite3.OperationalError:
                        pass
                if is_txt:
                    rle_cols[m["key"]] = _query_rle_with_seed(conn, "readings_text", ref, frm_ts, to_ts)
                elif step is None:
                    pts = _pages._query_ref_series(conn, ref, frm_ts, to_ts, is_text=False)
                    num_cols[m["key"]] = {int(ts): float(v) for ts, v in pts if v is not None}
                else:
                    num_cols[m["key"]] = _query_bucketed_numeric(conn, "readings", ref, frm_ts, to_ts, step, is_bool=is_bool)
    ts_list, by_ts = _build_aligned_matrix(num_cols, rle_cols, frm_ts, to_ts, step)
    return sel, ts_list, by_ts, frm_ts, to_ts, step, align_label

def export_sensor_csv(eff, frm=None, to=None, keys=None, db_path=None, align="raw"):
    sel, ts_list, by_ts, _, _, step, _ = _sensor_export_rows(eff, frm, to, keys=keys, db_path=db_path, align=align)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts", "time_taipei"] + [m["key"] for m in sel])
    aligned = step is not None
    for ts in ts_list:
        row = by_ts[ts]
        w.writerow([ts, _taipei(ts)] + [_csv_cell(row.get(m["key"]), m, aligned=aligned) for m in sel])
    return buf.getvalue()

def export_sensor_txt(eff, frm=None, to=None, keys=None, db_path=None, align="raw"):
    sel, ts_list, by_ts, _, _, _, align_label = _sensor_export_rows(eff, frm, to, keys=keys, db_path=db_path, align=align)
    headers = ["time_taipei"] + [("%s (%s)" % (m["label"], m["unit"]) if m["unit"] else m["label"]) for m in sel]
    rows_out = []
    for ts in ts_list:
        row = by_ts[ts]
        cells = [_taipei(ts)]
        for m in sel:
            cells.append(_txt_cell(row.get(m["key"]), m))
        rows_out.append(cells)
    widths = [len(h) for h in headers]
    for r in rows_out:
        for i, c in enumerate(r):
            if len(c) > widths[i]:
                widths[i] = len(c)
    lines = ["# Interval: %s" % align_label,
             "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))]
    lines.append("  ".join("-" * w for w in widths))
    for r in rows_out:
        lines.append("  ".join((c.rjust(widths[i]) if i > 0 and _pages._isnum(c) else c.ljust(widths[i])) for i, c in enumerate(r)))
    return "\n".join(lines) + "\n"
