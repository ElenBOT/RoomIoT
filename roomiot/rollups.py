"""Pre-aggregated rollup tables, materialized computed metrics, and background recompute (t141u).

All tables live in the existing data/sensord/history.db SQLite file:
  - rollups_5m (300 s), rollups_1h (3600 s), rollups_6h (21600 s)
    schema: (bucket INTEGER, ref TEXT, avg REAL, min REAL, max REAL, count INTEGER, PRIMARY KEY (ref, bucket))
  - computed_readings (ts INTEGER, ref TEXT, value REAL, PRIMARY KEY (ref, ts))
  - computed_text     (ts INTEGER, ref TEXT, text TEXT, PRIMARY KEY (ref, ts))
  - formula_hashes    (ref TEXT PRIMARY KEY, hash TEXT, updated_ts INTEGER)
  - rollup_meta       (key TEXT PRIMARY KEY, value TEXT)

Computed refs use the namespace "page:<page_id>.<metric_key>".
Rollups store both raw/derived sensor refs and materialized computed refs uniformly.
"""
from datetime import datetime, timedelta
import hashlib
import os
import paths
import sqlite3
import db as _db
import threading
import time
import uuid

import computepy
import drivers
import mathexpr

HISTORY_DAYS = 730

# Coarsest-last order; choose_tier iterates in reverse to pick the coarsest tier
# that still yields >= max_pts buckets across the requested range.
TIERS = (
    (300, "rollups_5m"),
    (3600, "rollups_1h"),
    (21600, "rollups_6h"),
)

_PAGES_CACHE = {"mtime": None, "pages": None, "compiled": {}}
_JOBS_LOCK = threading.Lock()
_JOBS = {}
_BACKFILL_LOCK = threading.Lock()
_BACKFILL_STARTED = set()


LOCAL_TZ = computepy.LOCAL_TZ  # Asia/Taipei (UTC+8)
_SCHED_LOCK = threading.Lock()
_SCHED_LAST_DONE = {}  # (db_key, page_id, metric_key) -> last t_due handled


def metric_schedule(metric):
    """Return normalized schedule dict for a computed metric (defaults to on_change)."""
    raw = metric.get("schedule") if isinstance(metric, dict) else None
    if not isinstance(raw, dict):
        return {"mode": "on_change"}
    mode = str(raw.get("mode") or "on_change").strip().lower()
    if mode == "interval":
        try:
            iv = int(raw.get("interval_s") or 0)
        except Exception:
            return {"mode": "on_change"}
        if iv >= 10:
            return {"mode": "interval", "interval_s": iv}
        return {"mode": "on_change"}
    if mode == "daily":
        times_in = raw.get("times")
        if isinstance(times_in, (list, tuple)) and times_in:
            norm = []
            for item in times_in:
                if not isinstance(item, str) or ":" not in item:
                    continue
                parts = item.strip().split(":", 1)
                if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
                    continue
                hh, mn = int(parts[0]), int(parts[1])
                if hh == 24 and mn == 0:
                    hh, mn = 0, 0
                if 0 <= hh <= 23 and 0 <= mn <= 59:
                    norm.append("%02d:%02d" % (hh, mn))
            if norm:
                return {"mode": "daily", "times": sorted(set(norm))}
        return {"mode": "on_change"}
    return {"mode": "on_change"}


def is_scheduled_metric(metric):
    return metric_schedule(metric)["mode"] in ("interval", "daily")


def schedule_effective_interval_s(metric):
    """Effective sampling interval in seconds for staleness/max_skew of a scheduled computed metric."""
    sched = metric_schedule(metric)
    if sched["mode"] == "interval":
        return int(sched["interval_s"])
    if sched["mode"] == "daily":
        return 86400
    return None


def _parse_hhmm_list(times):
    out = []
    for s in times or ():
        hh, mn = s.split(":", 1)
        out.append((int(hh), int(mn)))
    return out


def latest_due_ts(sched, now_ts, tz=LOCAL_TZ):
    """Return the latest wall-clock due timestamp <= now_ts for an interval or daily schedule."""
    if not isinstance(sched, dict):
        return None
    mode = sched.get("mode")
    now = int(now_ts)
    if mode == "interval":
        step = int(sched.get("interval_s") or 0)
        if step <= 0:
            return None
        return (now // step) * step
    if mode == "daily":
        hm = _parse_hhmm_list(sched.get("times"))
        if not hm:
            return None
        dt = datetime.fromtimestamp(now, tz)
        day0 = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        best = None
        for hh, mn in hm:
            cand = int((day0 + timedelta(hours=hh, minutes=mn)).timestamp())
            if cand <= now:
                best = cand
        if best is not None:
            return best
        # None of today's times have passed yet -> yesterday's latest configured time
        prev_day0 = day0 - timedelta(days=1)
        last_hh, last_mn = hm[-1]
        return int((prev_day0 + timedelta(hours=last_hh, minutes=last_mn)).timestamp())
    return None


def schedule_grid_ts(sched, start_ts, end_ts, tz=LOCAL_TZ):
    """Generate all wall-clock due timestamps in [start_ts, end_ts] ascending."""
    s = int(start_ts)
    e = int(end_ts)
    if e < s or not isinstance(sched, dict):
        return []
    mode = sched.get("mode")
    if mode == "interval":
        step = int(sched.get("interval_s") or 0)
        if step <= 0:
            return []
        first = ((s + step - 1) // step) * step
        last = (e // step) * step
        if first > last:
            return []
        return list(range(first, last + 1, step))
    if mode == "daily":
        hm = _parse_hhmm_list(sched.get("times"))
        if not hm:
            return []
        dt_start = datetime.fromtimestamp(s, tz).replace(hour=0, minute=0, second=0, microsecond=0)
        dt_end = datetime.fromtimestamp(e, tz).replace(hour=0, minute=0, second=0, microsecond=0)
        out = []
        cur = dt_start
        while cur <= dt_end:
            for hh, mn in hm:
                ts = int((cur + timedelta(hours=hh, minutes=mn)).timestamp())
                if s <= ts <= e:
                    out.append(ts)
            cur += timedelta(days=1)
        return out
    return []


def invalidate_schedule_cache(page_id=None, key=None):
    with _SCHED_LOCK:
        if page_id is None:
            _SCHED_LAST_DONE.clear()
        else:
            drop = [k for k in _SCHED_LAST_DONE if k[1] == page_id and (key is None or k[2] == key)]
            for k in drop:
                _SCHED_LAST_DONE.pop(k, None)


def _db_cache_key(db):
    try:
        rows = db.execute("PRAGMA database_list").fetchall()
        for r in rows:
            if r[1] == "main" and r[2]:
                return os.path.abspath(r[2])
    except Exception:
        pass
    return "mem:%d" % id(db)


def _page_computed_intervals(page, base_intervals):
    iv = dict(base_intervals or {})
    if isinstance(page, dict):
        for m in page.get("metrics") or []:
            if m.get("tier") == "computed":
                eff_iv = schedule_effective_interval_s(m)
                if eff_iv is not None:
                    iv[m["key"]] = eff_iv
    return iv


def _latest_computed_ts(db, cref):
    r1 = db.execute("SELECT MAX(ts) FROM computed_readings WHERE ref = ?", (cref,)).fetchone()
    r2 = db.execute("SELECT MAX(ts) FROM computed_text WHERE ref = ?", (cref,)).fetchone()
    cands = [int(x[0]) for x in (r1, r2) if x is not None and x[0] is not None]
    return max(cands) if cands else None


def formula_hash(code, schedule=None):
    base = (code or "").strip()
    sched = metric_schedule({"schedule": schedule}) if schedule is not None else {"mode": "on_change"}
    if sched["mode"] == "interval":
        base = base + "\n#schedule:interval:" + str(sched["interval_s"])
    elif sched["mode"] == "daily":
        base = base + "\n#schedule:daily:" + ",".join(sched["times"])
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def computed_ref(page_id, metric_key):
    return "page:%s.%s" % (page_id, metric_key)


def rename_computed_page(old_id, new_id, db_path=None):
    """t155u: move materialized computed series (and their rollups / formula hashes) when a dashboard id changes.

    Rows already stored under the new ref win on a timestamp clash; the old ref is removed afterwards.
    """
    if not old_id or not new_id or old_id == new_id:
        return 0
    if db_path is None:
        import pages as P
        db_path = P.HISTORY_DB
    if not db_path or not os.path.isfile(db_path):
        return 0
    old_pre = "page:%s." % old_id
    moved = 0
    with _db.open_rw(db_path, timeout=30) as db:
        ensure_tables(db)
        refs = set()
        for tbl in ("computed_readings", "computed_text", "formula_hashes", "rollups_5m", "rollups_1h", "rollups_6h"):
            for (ref,) in db.execute("SELECT DISTINCT ref FROM %s" % tbl).fetchall():
                if str(ref).startswith(old_pre):
                    refs.add(ref)
        for old_ref in sorted(refs):
            new_ref = computed_ref(new_id, old_ref[len(old_pre):])
            for tbl, col in (("computed_readings", "value"), ("computed_text", "text")):
                db.execute(
                    "INSERT OR IGNORE INTO %s (ts, ref, %s) SELECT ts, ?, %s FROM %s WHERE ref = ?" % (tbl, col, col, tbl),
                    (new_ref, old_ref),
                )
                db.execute("DELETE FROM %s WHERE ref = ?" % tbl, (old_ref,))
            db.execute(
                "INSERT OR IGNORE INTO formula_hashes (ref, hash, updated_ts) "
                "SELECT ?, hash, updated_ts FROM formula_hashes WHERE ref = ?",
                (new_ref, old_ref),
            )
            db.execute("DELETE FROM formula_hashes WHERE ref = ?", (old_ref,))
            for _, tbl in TIERS:
                db.execute("DELETE FROM %s WHERE ref = ?" % tbl, (old_ref,))
            rebuild_rollups_for_ref(db, new_ref, source_table="computed_readings")
            moved += 1
        db.commit()
    return moved


def derived_ref(sensor_id, key):
    return "%s.%s" % (sensor_id, key)


def ensure_tables(db):
    _db.migrate_history_db(db)


def set_formula_hash(db, ref, code, schedule=None):
    db.execute(
        "INSERT OR REPLACE INTO formula_hashes (ref, hash, updated_ts) VALUES (?, ?, ?)",
        (ref, formula_hash(code, schedule=schedule), int(time.time())),
    )


def get_formula_hash(db, ref):
    try:
        row = db.execute("SELECT hash FROM formula_hashes WHERE ref = ?", (ref,)).fetchone()
        return row[0] if row else None
    except sqlite3.OperationalError:
        return None


def choose_tier(frm_ts, to_ts, max_pts=1000):
    """Pick the coarsest rollup tier that still gives >= max_pts buckets for [frm_ts, to_ts], else (None, None)."""
    span = max(1, int(to_ts) - int(frm_ts))
    target = max(50, int(max_pts or 1000))
    for step, tbl in reversed(TIERS):
        if (span // step) >= target:
            return step, tbl
    return None, None


_RLE_TEXT_TABLES = ("readings_text", "computed_text")


def insert_rle_text(db, table, ts, ref, text):
    """Run-Length Encoded insert for text tables (readings_text / computed_text).

    Only stores a row when `text` differs from the latest stored state at or before `ts`.
    Handles exact-ts overwrites and out-of-order inserts safely so consecutive rows for the
    same `ref` never carry identical text. Returns True if a change was written, False if skipped.
    """
    if table not in _RLE_TEXT_TABLES:
        raise ValueError("unsupported RLE text table: %s" % table)
    ts_i = int(ts)
    prev = db.execute(
        "SELECT ts, text FROM %s WHERE ref = ? AND ts <= ? ORDER BY ts DESC LIMIT 1" % table,
        (ref, ts_i),
    ).fetchone()
    if prev is not None and int(prev[0]) == ts_i:
        before = db.execute(
            "SELECT text FROM %s WHERE ref = ? AND ts < ? ORDER BY ts DESC LIMIT 1" % table,
            (ref, ts_i),
        ).fetchone()
        if before is not None and before[0] == text:
            db.execute("DELETE FROM %s WHERE ref = ? AND ts = ?" % table, (ref, ts_i))
            nxt = db.execute(
                "SELECT ts, text FROM %s WHERE ref = ? AND ts > ? ORDER BY ts ASC LIMIT 1" % table,
                (ref, ts_i),
            ).fetchone()
            if nxt is not None and nxt[1] == text:
                db.execute("DELETE FROM %s WHERE ref = ? AND ts = ?" % table, (ref, int(nxt[0])))
            return False
        db.execute("INSERT OR REPLACE INTO %s (ts, ref, text) VALUES (?, ?, ?)" % table, (ts_i, ref, text))
    elif prev is not None and prev[1] == text:
        return False
    else:
        db.execute("INSERT OR REPLACE INTO %s (ts, ref, text) VALUES (?, ?, ?)" % table, (ts_i, ref, text))
    nxt = db.execute(
        "SELECT ts, text FROM %s WHERE ref = ? AND ts > ? ORDER BY ts ASC LIMIT 1" % table,
        (ref, ts_i),
    ).fetchone()
    if nxt is not None and nxt[1] == text:
        db.execute("DELETE FROM %s WHERE ref = ? AND ts = ?" % table, (ref, int(nxt[0])))
    return True


def insert_rle_text_rows(db, table, rows):
    """Insert a batch of (ts, ref, text) rows with RLE deduplication, ordered chronologically."""
    if not rows:
        return 0
    written = 0
    for ts, ref, text in sorted(rows, key=lambda x: (x[1], int(x[0]))):
        if insert_rle_text(db, table, ts, ref, text):
            written += 1
    return written


def compact_rle_text(db_or_path, vacuum=False):
    """Idempotently compact consecutive identical rows in computed_text and readings_text.

    Preserves the earliest timestamp of each constant run. Returns per-table before/after/removed counts.
    """
    owns = isinstance(db_or_path, str)
    conn = sqlite3.connect(db_or_path, timeout=30) if owns else db_or_path
    stats = {}
    try:
        ensure_tables(conn)
        for tbl in _RLE_TEXT_TABLES:
            before = conn.execute("SELECT COUNT(*) FROM %s" % tbl).fetchone()[0]
            conn.execute(
                "DELETE FROM %s WHERE rowid IN ("
                "  SELECT rowid FROM ("
                "    SELECT rowid, text, LAG(text) OVER (PARTITION BY ref ORDER BY ts) AS prev_text"
                "    FROM %s"
                "  ) WHERE prev_text IS NOT NULL AND text = prev_text"
                ")" % (tbl, tbl)
            )
            after = conn.execute("SELECT COUNT(*) FROM %s" % tbl).fetchone()[0]
            stats[tbl] = {"before": int(before), "after": int(after), "removed": int(before - after)}
        conn.commit()
        if vacuum:
            conn.execute("VACUUM")
    finally:
        if owns:
            conn.close()
    return stats


def prune_old(db, now_ts=None, days=HISTORY_DAYS):
    cut = int(now_ts if now_ts is not None else time.time()) - int(days) * 86400
    db.execute("DELETE FROM readings WHERE ts < ?", (cut,))
    # Preserve the latest RLE anchor row (< cut) per ref so active state is never lost on prune
    for tbl in _RLE_TEXT_TABLES:
        db.execute(
            "DELETE FROM %s WHERE ts < ? AND ts < ("
            "  SELECT COALESCE(MAX(t2.ts), -1) FROM %s t2 WHERE t2.ref = %s.ref AND t2.ts < ?"
            ")" % (tbl, tbl, tbl),
            (cut, cut),
        )
    db.execute("DELETE FROM computed_readings WHERE ts < ?", (cut,))
    for step, tbl in TIERS:
        db.execute("DELETE FROM %s WHERE bucket < ?" % tbl, ((cut // step) * step,))
    return cut


def update_rollups_for_points(db, ref, timestamps, source_table="readings"):
    """Idempotently recompute affected 5m -> 1h -> 6h rollup buckets for one numeric ref."""
    if not timestamps:
        return
    b5s = sorted({(int(ts) // 300) * 300 for ts in timestamps})
    for b5 in b5s:
        row = db.execute(
            "SELECT AVG(value), MIN(value), MAX(value), COUNT(*) FROM %s WHERE ref = ? AND ts >= ? AND ts < ?" % source_table,
            (ref, b5, b5 + 300),
        ).fetchone()
        if row and row[3]:
            db.execute(
                "INSERT OR REPLACE INTO rollups_5m (bucket, ref, avg, min, max, count) VALUES (?, ?, ?, ?, ?, ?)",
                (b5, ref, float(row[0]), float(row[1]), float(row[2]), int(row[3])),
            )
        else:
            db.execute("DELETE FROM rollups_5m WHERE ref = ? AND bucket = ?", (ref, b5))

    b1hs = sorted({(b5 // 3600) * 3600 for b5 in b5s})
    for b1h in b1hs:
        row = db.execute(
            "SELECT SUM(avg * count) / SUM(count), MIN(min), MAX(max), SUM(count) "
            "FROM rollups_5m WHERE ref = ? AND bucket >= ? AND bucket < ?",
            (ref, b1h, b1h + 3600),
        ).fetchone()
        if row and row[3]:
            db.execute(
                "INSERT OR REPLACE INTO rollups_1h (bucket, ref, avg, min, max, count) VALUES (?, ?, ?, ?, ?, ?)",
                (b1h, ref, float(row[0]), float(row[1]), float(row[2]), int(row[3])),
            )
        else:
            db.execute("DELETE FROM rollups_1h WHERE ref = ? AND bucket = ?", (ref, b1h))

    b6hs = sorted({(b1h // 21600) * 21600 for b1h in b1hs})
    for b6h in b6hs:
        row = db.execute(
            "SELECT SUM(avg * count) / SUM(count), MIN(min), MAX(max), SUM(count) "
            "FROM rollups_1h WHERE ref = ? AND bucket >= ? AND bucket < ?",
            (ref, b6h, b6h + 21600),
        ).fetchone()
        if row and row[3]:
            db.execute(
                "INSERT OR REPLACE INTO rollups_6h (bucket, ref, avg, min, max, count) VALUES (?, ?, ?, ?, ?, ?)",
                (b6h, ref, float(row[0]), float(row[1]), float(row[2]), int(row[3])),
            )
        else:
            db.execute("DELETE FROM rollups_6h WHERE ref = ? AND bucket = ?", (ref, b6h))


def rebuild_rollups_for_ref(db, ref, source_table="readings"):
    """Full SQL rebuild of all rollup tiers for one ref from its raw/computed source table."""
    for _, tbl in TIERS:
        db.execute("DELETE FROM %s WHERE ref = ?" % tbl, (ref,))
    db.execute(
        "INSERT OR REPLACE INTO rollups_5m (bucket, ref, avg, min, max, count) "
        "SELECT (ts / 300) * 300, ref, AVG(value), MIN(value), MAX(value), COUNT(*) "
        "FROM %s WHERE ref = ? GROUP BY (ts / 300) * 300" % source_table,
        (ref,),
    )
    db.execute(
        "INSERT OR REPLACE INTO rollups_1h (bucket, ref, avg, min, max, count) "
        "SELECT (bucket / 3600) * 3600, ref, SUM(avg * count) / SUM(count), MIN(min), MAX(max), SUM(count) "
        "FROM rollups_5m WHERE ref = ? GROUP BY (bucket / 3600) * 3600",
        (ref,),
    )
    db.execute(
        "INSERT OR REPLACE INTO rollups_6h (bucket, ref, avg, min, max, count) "
        "SELECT (bucket / 21600) * 21600, ref, SUM(avg * count) / SUM(count), MIN(min), MAX(max), SUM(count) "
        "FROM rollups_1h WHERE ref = ? GROUP BY (bucket / 21600) * 21600",
        (ref,),
    )


def _downsample_raw_avg_band(pts, max_pts):
    """Bucket raw [[ts, val], ...] into <= max_pts points of [ts_mid, avg, min, max]."""
    n = len(pts)
    if max_pts <= 0 or n <= max_pts:
        return pts
    buckets = max(1, int(max_pts))
    step = n / float(buckets)
    out = []
    for b in range(buckets):
        lo = int(b * step)
        hi = min(n, int((b + 1) * step))
        if lo >= hi:
            continue
        seg = pts[lo:hi]
        vals = [p[1] for p in seg]
        ts_mid = int((seg[0][0] + seg[-1][0]) // 2)
        out.append([ts_mid, sum(vals) / len(vals), min(vals), max(vals)])
    return out


def _downsample_rollup_rows(rows, max_pts):
    """Merge rollup rows [(bucket, avg, min, max, count), ...] to <= max_pts of [ts, avg, min, max]."""
    n = len(rows)
    if max_pts <= 0 or n <= max_pts:
        return [[int(r[0]), round(float(r[1]), 4), round(float(r[2]), 4), round(float(r[3]), 4)] for r in rows]
    buckets = max(1, int(max_pts))
    step = n / float(buckets)
    out = []
    # t141u-c: same bucket math as before, but a bucket holding a single row (the common case when
    # n is only a little above max_pts, e.g. 7d of 5-minute rollups -> 2000) skips the slice +
    # generator sums, and values are rounded to 4 decimals to shrink the JSON sent to the browser.
    for b in range(buckets):
        lo = int(b * step)
        hi = min(n, int((b + 1) * step))
        if lo >= hi:
            continue
        if hi - lo == 1:
            r = rows[lo]
            if int(r[4]) <= 0:
                continue
            out.append([int(r[0]), round(float(r[1]), 4), round(float(r[2]), 4), round(float(r[3]), 4)])
            continue
        seg = rows[lo:hi]
        tot_c = 0
        w_sum = 0.0
        mn = mx = None
        for r in seg:
            c = int(r[4])
            tot_c += c
            w_sum += float(r[1]) * c
            v2 = float(r[2]); v3 = float(r[3])
            if mn is None or v2 < mn:
                mn = v2
            if mx is None or v3 > mx:
                mx = v3
        if tot_c <= 0:
            continue
        ts_mid = int((seg[0][0] + seg[-1][0]) // 2)
        out.append([ts_mid, round(w_sum / tot_c, 4), round(mn, 4), round(mx, 4)])
    return out


# t141u-c: keep each ref's rollup rows in memory. A 7d chart reads ~3500 five-minute rows per
# series, and sqlite3 building those tuples in Python costs ~50 ms per series on this board.
# The cached list is reused while the database file signature is unchanged, and the
# requested bucket range is sliced out with bisect, so results match the SQL query exactly.
_ROLLUP_ROWS_CACHE = {}
_ROLLUP_ROWS_LOCK = threading.Lock()


def _rollup_rows_cached(conn, rtable, ref):
    try:
        dbfile = conn.execute("PRAGMA database_list").fetchone()[2]
        # Signature of the committed database file. PRAGMA data_version is per connection and a
        # fresh read connection starts at 1 every time, so it cannot tell requests apart.
        # In rollback-journal mode every commit rewrites the main db file, which updates its
        # mtime (ns resolution here); inode covers the file being replaced. If WAL is ever
        # enabled, commits land in the -wal file instead, so include its mtime/size too.
        st = os.stat(dbfile)
        sig = (st.st_ino, st.st_mtime_ns, st.st_size)
        try:
            wst = os.stat(dbfile + "-wal")
            sig += (wst.st_mtime_ns, wst.st_size)
        except OSError:
            pass
        sig += (conn.total_changes,)
    except sqlite3.Error:
        return None
    key = (dbfile, rtable, ref)
    with _ROLLUP_ROWS_LOCK:
        hit = _ROLLUP_ROWS_CACHE.get(key)
        if hit and hit[0] == sig:
            return hit[1]
    rows = conn.execute(
        "SELECT bucket, avg, min, max, count FROM %s WHERE ref = ? ORDER BY bucket ASC" % rtable,
        (ref,),
    ).fetchall()
    buckets = [r[0] for r in rows]
    with _ROLLUP_ROWS_LOCK:
        _ROLLUP_ROWS_CACHE[key] = (sig, (buckets, rows))
    return buckets, rows


def query_numeric_series(conn, ref, frm_ts, to_ts, max_pts=1000, downsample=True, source_table="readings"):
    """Query one numeric ref using the optimal rollup tier when downsample=True.

    Returns (points, stats_dict, tier_name).
    Points are [ts, val] for unbucketed raw, or [ts, avg, min, max] when rolled up / bucketed.
    """
    frm_i, to_i = int(frm_ts), int(to_ts)
    if downsample:
        step, rtable = choose_tier(frm_i, to_i, max_pts)
        if rtable is not None:
            b_frm = (frm_i // step) * step
            b_to = (to_i // step) * step
            try:
                cached = _rollup_rows_cached(conn, rtable, ref)
                if cached is None:
                    rows = conn.execute(
                        "SELECT bucket, avg, min, max, count FROM %s "
                        "WHERE ref = ? AND bucket >= ? AND bucket <= ? ORDER BY bucket ASC" % rtable,
                        (ref, b_frm, b_to),
                    ).fetchall()
                else:
                    import bisect
                    buckets, allrows = cached
                    rows = allrows[bisect.bisect_left(buckets, b_frm):bisect.bisect_right(buckets, b_to)]
            except sqlite3.OperationalError:
                rows = []
            if rows:
                # t141u-c: one pass instead of four generator passes over the rows
                tot_c = 0
                w_sum = 0.0
                mn = mx = None
                for r in rows:
                    c = int(r[4])
                    tot_c += c
                    w_sum += float(r[1]) * c
                    v2 = float(r[2]); v3 = float(r[3])
                    if mn is None or v2 < mn:
                        mn = v2
                    if mx is None or v3 > mx:
                        mx = v3
                if mn is None:
                    mn = min(float(r[2]) for r in rows)
                    mx = max(float(r[3]) for r in rows)
                w_avg = w_sum / tot_c if tot_c else None
                pts = _downsample_rollup_rows(rows, max_pts)
                st = {"min": mn, "max": mx, "avg": w_avg, "count": tot_c, "latest": float(rows[-1][1])}
                return pts, st, rtable

    # Raw path (or fallback when rollup not yet populated for this ref)
    try:
        rows = conn.execute(
            "SELECT ts, value FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % source_table,
            (ref, frm_i, to_i),
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []
    num_pts = [[int(r[0]), float(r[1])] for r in rows if r[1] is not None]
    if not num_pts:
        return [], {"min": None, "max": None, "avg": None, "count": 0, "latest": None}, "raw"
    vals = [p[1] for p in num_pts]
    st = {
        "min": min(vals),
        "max": max(vals),
        "avg": sum(vals) / len(vals),
        "count": len(vals),
        "latest": num_pts[-1][1],
    }
    pts = _downsample_raw_avg_band(num_pts, max_pts) if downsample else num_pts
    return pts, st, "raw"


def query_text_series(conn, ref, frm_ts, to_ts, max_pts=1000, downsample=True, source_table="readings_text", carry_in=True):
    """Fast text query for RLE text tables.

    When carry_in=True and no change point sits exactly at frm_ts, prepends the last known
    state before frm_ts (clamped to frm_ts) so charts/KPIs never appear blank across quiet spans.
    """
    frm_i, to_i = int(frm_ts), int(to_ts)
    try:
        if downsample and max_pts > 0:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM %s WHERE ref = ? AND ts >= ? AND ts <= ?" % source_table,
                (ref, frm_i, to_i),
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT ts, text FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts DESC LIMIT ?" % source_table,
                (ref, frm_i, to_i, int(max_pts)),
            ).fetchall()
            rows.reverse()
            pts = [[int(r[0]), r[1]] for r in rows]
            cnt = int(cnt)
        else:
            rows = conn.execute(
                "SELECT ts, text FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % source_table,
                (ref, frm_i, to_i),
            ).fetchall()
            pts = [[int(r[0]), r[1]] for r in rows]
            cnt = len(pts)
        if carry_in and (not pts or pts[0][0] > frm_i):
            prev = conn.execute(
                "SELECT ts, text FROM %s WHERE ref = ? AND ts < ? ORDER BY ts DESC LIMIT 1" % source_table,
                (ref, frm_i),
            ).fetchone()
            if prev is not None and prev[1] is not None:
                pts.insert(0, [frm_i, prev[1]])
                if downsample and max_pts > 0 and len(pts) > int(max_pts):
                    pts = pts[-int(max_pts):]
                cnt = max(cnt, len(pts))
        return pts, cnt
    except sqlite3.OperationalError:
        return [], 0


def query_bounds(conn, refs, computed_refs=()):
    """O(log N) per-ref min/max timestamp lookup using PK(ref, ts) endpoints."""
    first_ts, last_ts = None, None
    for tbl, rlist in (("readings", refs), ("readings_text", refs), ("computed_readings", computed_refs), ("computed_text", computed_refs)):
        for r in rlist:
            try:
                lo = conn.execute("SELECT ts FROM %s WHERE ref = ? ORDER BY ts ASC LIMIT 1" % tbl, (r,)).fetchone()
                hi = conn.execute("SELECT ts FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % tbl, (r,)).fetchone()
            except sqlite3.OperationalError:
                continue
            if lo and lo[0] is not None:
                v = int(lo[0])
                first_ts = v if first_ts is None else min(first_ts, v)
            if hi and hi[0] is not None:
                v = int(hi[0])
                last_ts = v if last_ts is None else max(last_ts, v)
    return first_ts, last_ts


def has_materialized_computed(conn, cref):
    """True when computed_readings or computed_text has rows (or formula_hashes has an entry) for cref."""
    try:
        if conn.execute("SELECT 1 FROM computed_readings WHERE ref = ? LIMIT 1", (cref,)).fetchone():
            return "number"
        if conn.execute("SELECT 1 FROM computed_text WHERE ref = ? LIMIT 1", (cref,)).fetchone():
            return "text"
        if conn.execute("SELECT 1 FROM formula_hashes WHERE ref = ? LIMIT 1", (cref,)).fetchone():
            return "empty"
    except sqlite3.OperationalError:
        pass
    return None


# ------------------------------------------------------------------ incremental computed evaluation

def _compile_expr_cached(expr):
    import pages as P
    c = _PAGES_CACHE["compiled"].get(expr)
    if c is not None:
        return c
    is_py = computepy.is_python_compute(expr)
    if is_py:
        fn, refs = computepy.compile_compute(expr)
        obj = (True, fn, None, None, list(refs))
    else:
        norm, id_map = P._rewrite_expr(expr)
        fn = mathexpr.compile_expr(norm)
        obj = (False, fn, id_map, None, list(id_map.values()))
    if len(_PAGES_CACHE["compiled"]) > 256:
        _PAGES_CACHE["compiled"].clear()
    _PAGES_CACHE["compiled"][expr] = obj
    return obj


def _load_pages_cached():
    import pages as P
    path = getattr(P, "PAGES_PATH", None) or os.path.join(paths.ROOT, "data", "pages.json")
    try:
        mt = os.path.getmtime(path)
    except OSError:
        mt = None
    if _PAGES_CACHE["pages"] is not None and _PAGES_CACHE["mtime"] == mt:
        return _PAGES_CACHE["pages"]
    plist = P.load_all(path)
    _PAGES_CACHE["mtime"] = mt
    _PAGES_CACHE["pages"] = plist
    invalidate_schedule_cache()
    return plist


def _eval_computed_at(db, expr, t, intervals_map, page_id=None):
    """Evaluate a computed formula at timestamp t using latest samples <= t within max_skew."""
    try:
        is_py, fn, id_map, _, refs = _compile_expr_cached(expr)
    except Exception:
        return None, False
    if not refs:
        return None, False
    ref_intervals = [int(intervals_map.get(r.split(".", 1)[0], 60)) for r in refs]
    max_skew = max(180, 2 * max(ref_intervals))

    ts_list = []
    vals = {}
    for r in refs:
        is_rle = False
        if "." not in r:
            # t171u: bare key = computed metric of the same dashboard
            cref_in = computed_ref(page_id, r)
            row = db.execute(
                "SELECT ts, value FROM computed_readings WHERE ref = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                (cref_in, t),
            ).fetchone()
            if row is None:
                row = db.execute(
                    "SELECT ts, text FROM computed_text WHERE ref = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                    (cref_in, t),
                ).fetchone()
                if row is not None:
                    is_rle = True
        else:
            row = db.execute(
                "SELECT ts, value FROM readings WHERE ref = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                (r, t),
            ).fetchone()
            if row is None:
                row = db.execute(
                    "SELECT ts, text FROM readings_text WHERE ref = ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                    (r, t),
                ).fetchone()
                if row is not None:
                    is_rle = True
        if row is None or row[1] is None:
            return None, False
        if not is_rle:
            if (t - int(row[0])) > max_skew:
                return None, False
            ts_list.append(int(row[0]))
        vals[r] = row[1]
    if ts_list and (max(ts_list) - min(ts_list)) > max_skew:
        return None, False
    try:
        if is_py:
            with computepy.history_scope(t, computepy.db_history_loader(db, page_id), page_id):
                val = fn(vals)
        else:
            env = {ident: float(vals[r]) for ident, r in id_map.items()}
            val = fn.eval(env)
    except Exception:
        return None, False
    if val is None:
        return None, False
    if isinstance(val, bool):
        return val, True
    if isinstance(val, (int, float)):
        if val != val or val in (float("inf"), float("-inf")):
            return None, False
        return float(val), True
    if isinstance(val, str):
        return val, True
    return None, False


def on_new_samples(db, num_rows, txt_rows, pages_list=None):
    """Called right after Pipe._history inserts new rows into readings / readings_text.

    1. Updates 5m/1h/6h rollups for every numeric ref written.
    2. Incrementally evaluates any page computed metric that references a changed ref,
       stores it in computed_readings / computed_text, and updates its rollups.
    """
    ensure_tables(db)
    by_ref_ts = {}
    for ts, ref, _ in num_rows:
        by_ref_ts.setdefault(ref, []).append(int(ts))
    for ref, tlist in by_ref_ts.items():
        update_rollups_for_points(db, ref, tlist, source_table="readings")

    changed_ts = {ref: max(tlist) for ref, tlist in by_ref_ts.items()}
    for ts, ref, _ in txt_rows:
        changed_ts[ref] = max(changed_ts.get(ref, 0), int(ts))
    if not changed_ts:
        return

    plist = pages_list if pages_list is not None else _load_pages_cached()
    intervals = {}
    try:
        for d in drivers.effective_all():
            intervals[d["id"]] = int((d.get("sampling") or {}).get("interval_s") or 60)
    except Exception:
        pass

    changed_set = set(changed_ts)
    for page in plist:
        pid = page.get("id")
        comp = [m for m in (page.get("metrics") or []) if m.get("tier") == "computed" and m.get("expr")]
        if not comp:
            continue
        by_key = {m["key"]: m for m in comp}
        refs_of = {}
        for m in comp:
            try:
                refs_of[m["key"]] = set(computepy.expr_refs(m["expr"]))
            except Exception:
                refs_of[m["key"]] = set()
        # t171u: topological order (dependencies first) over same-dashboard computed refs
        order = []
        state = {}
        def visit(k):
            if state.get(k):
                return
            state[k] = 1
            for d in refs_of.get(k, ()):
                if "." not in d and d in by_key and d != k:
                    visit(d)
            order.append(k)
        for k in by_key:
            visit(k)
        page_intervals = _page_computed_intervals(page, intervals)
        updated = {}   # computed key -> ts written this round
        for k in order:
            m = by_key[k]
            if is_scheduled_metric(m):
                continue
            refs = refs_of[k]
            hit_raw = refs & changed_set
            hit_comp = [d for d in refs if "." not in d and d in updated]
            if not hit_raw and not hit_comp:
                continue
            ts_cands = [changed_ts[r] for r in hit_raw] + [updated[d] for d in hit_comp]
            t = max(ts_cands)
            val, ok = _eval_computed_at(db, m["expr"], t, page_intervals, page_id=pid)
            if not ok:
                continue
            cref = computed_ref(pid, k)
            if isinstance(val, str):
                insert_rle_text(db, "computed_text", t, cref, val)
            else:
                num = 1.0 if isinstance(val, bool) and val else (0.0 if isinstance(val, bool) else float(val))
                db.execute("INSERT OR REPLACE INTO computed_readings (ts, ref, value) VALUES (?, ?, ?)", (t, cref, num))
                update_rollups_for_points(db, cref, [t], source_table="computed_readings")
            if get_formula_hash(db, cref) is None:
                set_formula_hash(db, cref, m["expr"], schedule=m.get("schedule"))
            updated[k] = t


def has_due_scheduled(now=None, pages_list=None, db_key=None):
    """Fast in-memory check: True if any scheduled computed metric has a due wall-clock tick not yet handled."""
    now_ts = int(time.time() if now is None else now)
    plist = pages_list if pages_list is not None else _load_pages_cached()
    dkey = os.path.abspath(db_key) if db_key else None
    with _SCHED_LOCK:
        for page in plist:
            pid = page.get("id")
            for m in (page.get("metrics") or []):
                if m.get("tier") != "computed" or not m.get("expr"):
                    continue
                sched = metric_schedule(m)
                if sched["mode"] not in ("interval", "daily"):
                    continue
                t_due = latest_due_ts(sched, now_ts)
                if t_due is None:
                    continue
                prev = _SCHED_LAST_DONE.get((dkey, pid, m["key"]))
                if prev is None or t_due > prev:
                    return True
    return False


def run_scheduled_computed(db, now=None, pages_list=None):
    """Evaluate all due interval/daily computed metrics at their aligned wall-clock T_due.

    Runs in topological order per page and cascades any newly written scheduled metric
    to dependent on_change computed metrics on the same page.
    Returns the number of computed points written.
    """
    ensure_tables(db)
    now_ts = int(time.time() if now is None else now)
    plist = pages_list if pages_list is not None else _load_pages_cached()
    dkey = _db_cache_key(db)
    base_intervals = {}
    try:
        for d in drivers.effective_all():
            base_intervals[d["id"]] = int((d.get("sampling") or {}).get("interval_s") or 60)
    except Exception:
        pass

    written_total = 0
    for page in plist:
        pid = page.get("id")
        comp = [m for m in (page.get("metrics") or []) if m.get("tier") == "computed" and m.get("expr")]
        if not comp or not any(is_scheduled_metric(m) for m in comp):
            continue
        by_key = {m["key"]: m for m in comp}
        refs_of = {}
        for m in comp:
            try:
                refs_of[m["key"]] = set(computepy.expr_refs(m["expr"]))
            except Exception:
                refs_of[m["key"]] = set()
        order = []
        state = {}
        def visit(k):
            if state.get(k):
                return
            state[k] = 1
            for d in refs_of.get(k, ()):
                if "." not in d and d in by_key and d != k:
                    visit(d)
            order.append(k)
        for k in by_key:
            visit(k)

        page_intervals = _page_computed_intervals(page, base_intervals)
        updated = {}
        for k in order:
            m = by_key[k]
            sched = metric_schedule(m)
            cref = computed_ref(pid, k)
            if sched["mode"] in ("interval", "daily"):
                t_due = latest_due_ts(sched, now_ts)
                if t_due is None:
                    continue
                with _SCHED_LOCK:
                    prev_done = _SCHED_LAST_DONE.get((dkey, pid, k))
                if prev_done is not None and t_due <= prev_done:
                    continue
                last_ts = _latest_computed_ts(db, cref)
                if last_ts is not None and t_due <= last_ts:
                    with _SCHED_LOCK:
                        _SCHED_LAST_DONE[(dkey, pid, k)] = t_due
                    continue
                val, ok = _eval_computed_at(db, m["expr"], t_due, page_intervals, page_id=pid)
                if not ok:
                    # Allow brief grace window right after T_due for in-flight raw sample arrival
                    if (now_ts - t_due) >= 15:
                        with _SCHED_LOCK:
                            _SCHED_LAST_DONE[(dkey, pid, k)] = t_due
                    continue
                if isinstance(val, str):
                    insert_rle_text(db, "computed_text", t_due, cref, val)
                else:
                    num = 1.0 if isinstance(val, bool) and val else (0.0 if isinstance(val, bool) else float(val))
                    db.execute("INSERT OR REPLACE INTO computed_readings (ts, ref, value) VALUES (?, ?, ?)", (t_due, cref, num))
                    update_rollups_for_points(db, cref, [t_due], source_table="computed_readings")
                if get_formula_hash(db, cref) is None:
                    set_formula_hash(db, cref, m["expr"], schedule=sched)
                with _SCHED_LOCK:
                    _SCHED_LAST_DONE[(dkey, pid, k)] = t_due
                updated[k] = t_due
                written_total += 1
            else:
                # on_change metric: cascade if any of its computed dependencies were just updated
                hit_comp = [d for d in refs_of[k] if "." not in d and d in updated]
                if not hit_comp:
                    continue
                t = max(updated[d] for d in hit_comp)
                val, ok = _eval_computed_at(db, m["expr"], t, page_intervals, page_id=pid)
                if not ok:
                    continue
                if isinstance(val, str):
                    insert_rle_text(db, "computed_text", t, cref, val)
                else:
                    num = 1.0 if isinstance(val, bool) and val else (0.0 if isinstance(val, bool) else float(val))
                    db.execute("INSERT OR REPLACE INTO computed_readings (ts, ref, value) VALUES (?, ?, ?)", (t, cref, num))
                    update_rollups_for_points(db, cref, [t], source_table="computed_readings")
                if get_formula_hash(db, cref) is None:
                    set_formula_hash(db, cref, m["expr"], schedule=sched)
                updated[k] = t
                written_total += 1
    return written_total


# ------------------------------------------------------------------ backfill & recompute

def recompute_computed_metric(db, page_id, metric, intervals_map=None, progress_cb=None):
    """Recompute one computed metric over the entire retained history.

    - on_change: evaluates over raw history in 7-day chunks.
    - interval / daily: evaluates ONLY at the aligned wall-clock schedule timestamps in [first_ts, last_ts].
    """
    import pages as P
    ensure_tables(db)
    expr = metric.get("expr") or ""
    sched = metric_schedule(metric)
    cref = computed_ref(page_id, metric["key"])
    refs = list(computepy.expr_refs(expr))
    if not refs:
        set_formula_hash(db, cref, expr, schedule=sched)
        invalidate_schedule_cache(page_id, metric["key"])
        return 0

    if intervals_map is None:
        intervals_map = P._sensor_intervals()
    else:
        intervals_map = dict(intervals_map)
    try:
        pg_obj = P.get_page(page_id)
        if pg_obj:
            intervals_map = _page_computed_intervals(pg_obj, intervals_map)
    except Exception:
        pass
    ref_intervals = [int(intervals_map.get(r.split(".", 1)[0], 60)) for r in refs]
    max_skew = max(180, 2 * max(ref_intervals))

    raw_in = [r for r in refs if "." in r]
    comp_in = [computed_ref(page_id, r) for r in refs if "." not in r]
    first_ts, last_ts = query_bounds(db, raw_in, comp_in)
    db.execute("DELETE FROM computed_readings WHERE ref = ?", (cref,))
    db.execute("DELETE FROM computed_text WHERE ref = ?", (cref,))
    for _, tbl in TIERS:
        db.execute("DELETE FROM %s WHERE ref = ?" % tbl, (cref,))

    if first_ts is None or last_ts is None:
        set_formula_hash(db, cref, expr, schedule=sched)
        invalidate_schedule_cache(page_id, metric["key"])
        return 0

    if sched["mode"] in ("interval", "daily"):
        grid = schedule_grid_ts(sched, first_ts, last_ts)
        total_pts = max(1, len(grid))
        num_buf, txt_buf = [], []
        written = 0
        has_num = False
        last_txt_emitted = None
        has_txt_emitted = False
        for i, t in enumerate(grid):
            val, ok = _eval_computed_at(db, expr, t, intervals_map, page_id=page_id)
            if ok and val is not None:
                if isinstance(val, str):
                    if not has_txt_emitted or val != last_txt_emitted:
                        txt_buf.append((int(t), cref, val))
                        last_txt_emitted = val
                        has_txt_emitted = True
                elif isinstance(val, bool):
                    num_buf.append((int(t), cref, 1.0 if val else 0.0))
                elif isinstance(val, (int, float)):
                    num_buf.append((int(t), cref, float(val)))
            if len(num_buf) >= 500:
                db.executemany("INSERT OR REPLACE INTO computed_readings (ts, ref, value) VALUES (?, ?, ?)", num_buf)
                written += len(num_buf)
                has_num = True
                num_buf = []
                db.commit()
            if len(txt_buf) >= 500:
                db.executemany("INSERT OR REPLACE INTO computed_text (ts, ref, text) VALUES (?, ?, ?)", txt_buf)
                written += len(txt_buf)
                txt_buf = []
                db.commit()
            if progress_cb and (i % 50 == 0 or i == len(grid) - 1):
                progress_cb(min(90, int(90.0 * (i + 1) / total_pts)), written + len(num_buf) + len(txt_buf))
        if num_buf:
            db.executemany("INSERT OR REPLACE INTO computed_readings (ts, ref, value) VALUES (?, ?, ?)", num_buf)
            written += len(num_buf)
            has_num = True
        if txt_buf:
            db.executemany("INSERT OR REPLACE INTO computed_text (ts, ref, text) VALUES (?, ?, ?)", txt_buf)
            written += len(txt_buf)
        if has_num:
            rebuild_rollups_for_ref(db, cref, source_table="computed_readings")
        set_formula_hash(db, cref, expr, schedule=sched)
        db.commit()
        invalidate_schedule_cache(page_id, metric["key"])
        if progress_cb:
            progress_cb(100, written)
        return written

    # Determine which refs are text vs numeric
    cat_types = {}
    try:
        cat_types = {c["key"]: c.get("type", "number") for c in P.metric_catalog()}
    except Exception:
        pass

    # Detect which input refs live in RLE text tables
    rle_refs = set()
    for r in refs:
        if "." not in r:
            if has_materialized_computed(db, computed_ref(page_id, r)) == "text":
                rle_refs.add(r)
        elif cat_types.get(r) == "text":
            rle_refs.add(r)
        else:
            if db.execute("SELECT 1 FROM readings_text WHERE ref = ? LIMIT 1", (r,)).fetchone():
                rle_refs.add(r)

    chunk_s = 7 * 86400
    total_span = max(1, last_ts - first_ts)
    cur_t = first_ts
    written = 0
    has_num = False
    last_txt_emitted = None
    has_txt_emitted = False
    while cur_t <= last_ts:
        end_t = min(last_ts, cur_t + chunk_s - 1)
        pad_from = cur_t - max_skew
        ref_map = {}
        for r in refs:
            if "." not in r:
                cin = computed_ref(page_id, r)
                if r in rle_refs:
                    rows = db.execute(
                        "SELECT ts, text FROM computed_text WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC",
                        (cin, pad_from, end_t),
                    ).fetchall()
                    pts_r = [[int(x[0]), x[1]] for x in rows]
                    prev = db.execute(
                        "SELECT ts, text FROM computed_text WHERE ref = ? AND ts < ? ORDER BY ts DESC LIMIT 1",
                        (cin, pad_from),
                    ).fetchone()
                    if prev is not None and prev[1] is not None:
                        pts_r.insert(0, [int(prev[0]), prev[1]])
                    ref_map[r] = pts_r
                else:
                    rows = db.execute(
                        "SELECT ts, value FROM computed_readings WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC",
                        (cin, pad_from, end_t),
                    ).fetchall()
                    ref_map[r] = [[int(x[0]), x[1]] for x in rows]
                continue
            is_txt = r in rle_refs
            tbl = "readings_text" if is_txt else "readings"
            col = "text" if is_txt else "value"
            rows = db.execute(
                "SELECT ts, %s FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % (col, tbl),
                (r, pad_from, end_t),
            ).fetchall()
            pts_r = [[int(x[0]), x[1]] for x in rows]
            if is_txt:
                prev = db.execute(
                    "SELECT ts, text FROM readings_text WHERE ref = ? AND ts < ? ORDER BY ts DESC LIMIT 1",
                    (r, pad_from),
                ).fetchone()
                if prev is not None and prev[1] is not None:
                    pts_r.insert(0, [int(prev[0]), prev[1]])
            ref_map[r] = pts_r
        pts = P.compute_reactive_series(
            expr, ref_map, intervals_map,
            history_loader=computepy.db_history_loader(db, page_id),
            page_id=page_id, rle_refs=rle_refs,
        )
        num_buf, txt_buf = [], []
        for ts, v in pts:
            if ts < cur_t or ts > end_t or v is None:
                continue
            if isinstance(v, str):
                if not has_txt_emitted or v != last_txt_emitted:
                    txt_buf.append((int(ts), cref, v))
                    last_txt_emitted = v
                    has_txt_emitted = True
            elif isinstance(v, bool):
                num_buf.append((int(ts), cref, 1.0 if v else 0.0))
            elif isinstance(v, (int, float)):
                num_buf.append((int(ts), cref, float(v)))
        if num_buf:
            db.executemany("INSERT OR REPLACE INTO computed_readings (ts, ref, value) VALUES (?, ?, ?)", num_buf)
            written += len(num_buf)
            has_num = True
        if txt_buf:
            db.executemany("INSERT OR REPLACE INTO computed_text (ts, ref, text) VALUES (?, ?, ?)", txt_buf)
            written += len(txt_buf)
        db.commit()
        cur_t = end_t + 1
        if progress_cb:
            pct = min(90, int(90.0 * (cur_t - first_ts) / total_span))
            progress_cb(pct, written)

    if has_num:
        rebuild_rollups_for_ref(db, cref, source_table="computed_readings")
    set_formula_hash(db, cref, expr, schedule=sched)
    db.commit()
    invalidate_schedule_cache(page_id, metric["key"])
    if progress_cb:
        progress_cb(100, written)
    return written


def recompute_derived_sensor(db, sensor_id, keys=None, progress_cb=None):
    """Recompute derived readings of one sensor from its raw rows in readings, rebuild rollups,
    and also recompute any page computed metrics that depend on those derived refs."""
    import pages as P
    ensure_tables(db)
    eff = drivers.effective(sensor_id)
    if eff is None:
        raise ValueError("unknown sensor: %s" % sensor_id)

    raw_keys = [r["key"] for r in eff.get("readings") or []]
    raw_refs = ["%s.%s" % (sensor_id, k) for k in raw_keys]
    all_der_keys = [d["key"] for d in eff.get("derived") or []]
    target_keys = [k for k in (keys or all_der_keys) if k in all_der_keys]
    if not target_keys:
        return 0

    for k in target_keys:
        dref = derived_ref(sensor_id, k)
        db.execute("DELETE FROM readings WHERE ref = ?", (dref,))
        db.execute("DELETE FROM readings_text WHERE ref = ?", (dref,))
        for _, tbl in TIERS:
            db.execute("DELETE FROM %s WHERE ref = ?" % tbl, (dref,))

    first_ts, last_ts = query_bounds(db, raw_refs)
    written = 0
    num_keys_hit = set()
    if first_ts is not None and last_ts is not None:
        chunk_s = 7 * 86400
        total_span = max(1, last_ts - first_ts)
        cur_t = first_ts
        last_txt_by_ref = {}
        while cur_t <= last_ts:
            end_t = min(last_ts, cur_t + chunk_s - 1)
            by_ts = {}
            for rk, rref in zip(raw_keys, raw_refs):
                for ts, val in db.execute(
                    "SELECT ts, value FROM readings WHERE ref = ? AND ts >= ? AND ts <= ?",
                    (rref, cur_t, end_t),
                ).fetchall():
                    by_ts.setdefault(int(ts), {})[rk] = float(val)
            num_buf, txt_buf = [], []
            for ts in sorted(by_ts):
                _, der, _ = drivers.derive_sample(eff, by_ts[ts])
                for k in target_keys:
                    if k not in der or der[k] is None:
                        continue
                    v = der[k]
                    dref = derived_ref(sensor_id, k)
                    if isinstance(v, str):
                        if dref not in last_txt_by_ref or last_txt_by_ref[dref] != v:
                            txt_buf.append((ts, dref, v))
                            last_txt_by_ref[dref] = v
                    elif isinstance(v, bool):
                        num_buf.append((ts, dref, 1.0 if v else 0.0))
                        num_keys_hit.add(k)
                    elif isinstance(v, (int, float)):
                        num_buf.append((ts, dref, float(v)))
                        num_keys_hit.add(k)
            if num_buf:
                db.executemany("INSERT OR REPLACE INTO readings (ts, ref, value) VALUES (?, ?, ?)", num_buf)
                written += len(num_buf)
            if txt_buf:
                db.executemany("INSERT OR REPLACE INTO readings_text (ts, ref, text) VALUES (?, ?, ?)", txt_buf)
                written += len(txt_buf)
            db.commit()
            cur_t = end_t + 1
            if progress_cb:
                pct = min(80, int(80.0 * (cur_t - first_ts) / total_span))
                progress_cb(pct, written)

    code_by_key = {x["key"]: x.get("code", "") for x in (eff.get("derived_items") or [])}
    fallback_code = eff.get("derived_py") or ""
    for k in target_keys:
        dref = derived_ref(sensor_id, k)
        if k in num_keys_hit:
            rebuild_rollups_for_ref(db, dref, source_table="readings")
        set_formula_hash(db, dref, code_by_key.get(k, fallback_code))
    db.commit()

    # Also recompute any page computed metrics referencing these derived refs
    affected_refs = {derived_ref(sensor_id, k) for k in target_keys}
    intervals = P._sensor_intervals()
    for page in P.load_all():
        hit = [m["key"] for m in page.get("metrics") or []
               if m.get("tier") == "computed" and m.get("expr") and set(computepy.expr_refs(m["expr"])) & affected_refs]
        if hit:
            for m in computed_cascade(page, hit):
                recompute_computed_metric(db, page["id"], m, intervals_map=intervals)
    if progress_cb:
        progress_cb(100, written)
    return written


def backfill_all(db_path, pages_list=None):
    """Idempotently backfill rollups for all raw/derived refs and materialize all computed metrics."""
    if not db_path or not os.path.isfile(db_path):
        return {"refs": 0, "computed": 0}
    import pages as P
    with _db.open_rw(db_path, timeout=30) as db:
        ensure_tables(db)
        raw_refs = [r[0] for r in db.execute("SELECT DISTINCT ref FROM readings").fetchall()]
        existing_5m = {r[0] for r in db.execute("SELECT DISTINCT ref FROM rollups_5m").fetchall()}
        rebuilt = 0
        for ref in raw_refs:
            if ref not in existing_5m:
                rebuild_rollups_for_ref(db, ref, source_table="readings")
                rebuilt += 1
        db.commit()

        # Record initial hashes for derived items if not present
        try:
            for eff in drivers.effective_all():
                code_by_key = {x["key"]: x.get("code", "") for x in (eff.get("derived_items") or [])}
                fb = eff.get("derived_py") or ""
                for d in eff.get("derived") or []:
                    dref = derived_ref(eff["id"], d["key"])
                    if get_formula_hash(db, dref) is None:
                        set_formula_hash(db, dref, code_by_key.get(d["key"], fb))
        except Exception:
            pass

        plist = pages_list if pages_list is not None else P.load_all()
        intervals = P._sensor_intervals()
        comp_done = 0
        for page in plist:
            pid = page.get("id")
            for m in page.get("metrics") or []:
                if m.get("tier") != "computed" or not m.get("expr"):
                    continue
                cref = computed_ref(pid, m["key"])
                if get_formula_hash(db, cref) is None:
                    recompute_computed_metric(db, pid, m, intervals_map=intervals)
                    comp_done += 1
        db.execute("INSERT OR REPLACE INTO rollup_meta (key, value) VALUES ('rollups_v1', ?)", (str(int(time.time())),))
        db.commit()
    return {"refs": rebuilt, "computed": comp_done}


def ensure_backfill_async(db_path):
    """Run backfill_all once per db_path in a daemon thread on startup."""
    if not db_path:
        return
    with _BACKFILL_LOCK:
        if db_path in _BACKFILL_STARTED:
            return
        _BACKFILL_STARTED.add(db_path)

    def _run():
        try:
            backfill_all(db_path)
        except Exception:
            pass

    threading.Thread(target=_run, name="rollup-backfill", daemon=True).start()



def computed_cascade(page, keys=None):
    """t171u: computed metrics to recompute, in dependency order (dependencies first).
    With keys, include those metrics plus every computed metric that depends on them
    directly or indirectly (downstream cascade)."""
    comp = [m for m in (page.get("metrics") or []) if m.get("tier") == "computed" and m.get("expr")]
    by_key = {m["key"]: m for m in comp}
    deps = {}
    users = {}
    for m in comp:
        ds = [r for r in computepy.expr_refs(m["expr"]) if "." not in r and r in by_key]
        deps[m["key"]] = ds
        for d in ds:
            users.setdefault(d, []).append(m["key"])
    if keys:
        want = set()
        stack = [k for k in keys if k in by_key]
        while stack:
            k = stack.pop()
            if k in want:
                continue
            want.add(k)
            stack.extend(users.get(k, []))
        # dependencies of wanted metrics must be evaluated first only if also wanted;
        # stored history of non-wanted dependencies is already available.
    else:
        want = set(by_key)
    order = []
    st = {}
    def visit(k):
        if st.get(k):
            return
        st[k] = 1
        for d in deps.get(k, []):
            if d in want:
                visit(d)
        order.append(k)
    for m in comp:
        if m["key"] in want:
            visit(m["key"])
    return [by_key[k] for k in order]


def start_recompute_job(kind, target_id, keys=None, db_path=None, only_new=False):
    """Start a background recompute job for derived or computed metrics. Returns job dict."""
    import pages as P
    dbp = db_path or P.HISTORY_DB
    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "kind": kind,
        "target_id": target_id,
        "keys": list(keys) if keys else [],
        "only_new": bool(only_new),
        "status": "running",
        "progress": 0,
        "done_rows": 0,
        "error": None,
        "started_ts": int(time.time()),
        "finished_ts": None,
    }
    with _JOBS_LOCK:
        _JOBS[jid] = job
        if len(_JOBS) > 64:
            for old in sorted(_JOBS, key=lambda k: _JOBS[k]["started_ts"])[:16]:
                _JOBS.pop(old, None)

    def _upd(pct, rows):
        with _JOBS_LOCK:
            job["progress"] = int(pct)
            job["done_rows"] = int(rows)

    def _worker():
        try:
            os.makedirs(os.path.dirname(dbp), exist_ok=True)
            with _db.open_rw(dbp, timeout=30) as db:
                ensure_tables(db)
                if only_new:
                    if kind == "computed":
                        page = P.get_page(target_id)
                        if page:
                            for m in page.get("metrics") or []:
                                if m.get("tier") == "computed" and (not keys or m["key"] in keys):
                                    set_formula_hash(db, computed_ref(target_id, m["key"]), m.get("expr") or "", schedule=m.get("schedule"))
                    elif kind == "derived":
                        eff = drivers.effective(target_id)
                        if eff:
                            code_by_key = {x["key"]: x.get("code", "") for x in (eff.get("derived_items") or [])}
                            fb = eff.get("derived_py") or ""
                            for d in eff.get("derived") or []:
                                if not keys or d["key"] in keys:
                                    set_formula_hash(db, derived_ref(target_id, d["key"]), code_by_key.get(d["key"], fb))
                    db.commit()
                    _upd(100, 0)
                elif kind == "computed":
                    page = P.get_page(target_id)
                    if not page:
                        raise ValueError("page not found: %s" % target_id)
                    targets = computed_cascade(page, keys)
                    intervals = P._sensor_intervals()
                    total_written = 0
                    for idx, m in enumerate(targets):
                        base = int(100 * idx / max(1, len(targets)))
                        span = int(100 / max(1, len(targets)))
                        w = recompute_computed_metric(
                            db, target_id, m, intervals_map=intervals,
                            progress_cb=lambda p, r, b=base, s=span, tw=total_written: _upd(b + int(p * s / 100), tw + r),
                        )
                        total_written += w
                    _upd(100, total_written)
                elif kind == "derived":
                    w = recompute_derived_sensor(db, target_id, keys=keys or None, progress_cb=_upd)
                    _upd(100, w)
                else:
                    raise ValueError("unknown recompute kind: %s" % kind)
            with _JOBS_LOCK:
                job["status"] = "done"
                job["progress"] = 100
                job["finished_ts"] = int(time.time())
        except Exception as e:
            with _JOBS_LOCK:
                job["status"] = "error"
                job["error"] = str(e)
                job["finished_ts"] = int(time.time())

    threading.Thread(target=_worker, name="recompute-%s" % jid, daemon=True).start()
    return dict(job)


def get_job(job_id):
    with _JOBS_LOCK:
        j = _JOBS.get(job_id)
        return dict(j) if j else None
