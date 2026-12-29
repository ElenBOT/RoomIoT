"""Shared SQLite connection helpers, schema versioning, and online backup.

Python's `with sqlite3.connect(...) as conn:` only commits or rolls back the
transaction — it does NOT close the connection, leaving file descriptors open
until GC (and emitting ResourceWarning). Use `open_rw` / `open_ro` instead.

Schema versions (PRAGMA user_version) for data/sensord/history.db:
  1: base readings, readings_text, rollups_5m/1h/6h, computed_readings,
     computed_text, formula_hashes, rollup_meta tables
  2: RLE text storage (readings_text, computed_text) + SQLite WAL mode
  3: history_recent staging table

Low-write live path (LiveWriter):
Every table is indexed by (ref, ts), so one sample touching ~20 refs (plus three rollup
tiers each) dirties dozens of scattered 4 KiB index pages. LiveWriter instead appends live
rows to the small history_recent table (one or two pages per commit) on a connection that
stays open, so the WAL is checkpointed only by wal_autocheckpoint instead of on every close.
Staged rows are merged into the main tables, and their rollups updated, every merge interval.

Invariant: for each (table, ref) all staged rows are newer than every row in the main table,
so the two sides concatenate. Any write that would break this merges first and goes direct.
open_ro() overlays staged rows with TEMP views of the same names; every other writer
(open_rw, ...) merges staged rows before touching the main tables.
"""
from contextlib import contextmanager
import os
import sqlite3
import sys
import threading
import time

SCHEMA_VERSION = 3

_HISTORY_DDL = (
    "CREATE TABLE IF NOT EXISTS readings (ts INTEGER, ref TEXT, value REAL, PRIMARY KEY (ref, ts))",
    "CREATE TABLE IF NOT EXISTS readings_text (ts INTEGER, ref TEXT, text TEXT, PRIMARY KEY (ref, ts))",
    "CREATE TABLE IF NOT EXISTS rollups_5m ("
    "bucket INTEGER NOT NULL, ref TEXT NOT NULL, "
    "avg REAL NOT NULL, min REAL NOT NULL, max REAL NOT NULL, count INTEGER NOT NULL, "
    "PRIMARY KEY (ref, bucket))",
    "CREATE TABLE IF NOT EXISTS rollups_1h ("
    "bucket INTEGER NOT NULL, ref TEXT NOT NULL, "
    "avg REAL NOT NULL, min REAL NOT NULL, max REAL NOT NULL, count INTEGER NOT NULL, "
    "PRIMARY KEY (ref, bucket))",
    "CREATE TABLE IF NOT EXISTS rollups_6h ("
    "bucket INTEGER NOT NULL, ref TEXT NOT NULL, "
    "avg REAL NOT NULL, min REAL NOT NULL, max REAL NOT NULL, count INTEGER NOT NULL, "
    "PRIMARY KEY (ref, bucket))",
    "CREATE TABLE IF NOT EXISTS computed_readings ("
    "ts INTEGER NOT NULL, ref TEXT NOT NULL, value REAL NOT NULL, PRIMARY KEY (ref, ts))",
    "CREATE TABLE IF NOT EXISTS computed_text ("
    "ts INTEGER NOT NULL, ref TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY (ref, ts))",
    "CREATE TABLE IF NOT EXISTS formula_hashes ("
    "ref TEXT PRIMARY KEY, hash TEXT NOT NULL, updated_ts INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS rollup_meta ("
    "key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)

# kind -> (main table, value column). Staged rows wait here between merges.
RECENT_KINDS = (
    ("readings", "value"),
    ("readings_text", "text"),
    ("computed_readings", "value"),
    ("computed_text", "text"),
)
_KIND_OF = {t: i for i, (t, _) in enumerate(RECENT_KINDS)}
_RECENT_DDL = (
    "CREATE TABLE IF NOT EXISTS history_recent (kind INTEGER NOT NULL, ts INTEGER NOT NULL, ref TEXT NOT NULL, val)",
)


class _Conn(sqlite3.Connection):
    """sqlite3 connection that can carry staging state."""
    recent = None          # {(table, ref): [sorted ts]} of staged numeric rows (reader overlay)
    recent_patch = None    # lazily computed rollup buckets for those refs
    recent_count = 0
    recent_max = 0
    overlay = False
    live = False           # True while this writer stages live rows


def configure_rw(conn, timeout=30.0):
    """Apply WAL + embedded flash-friendly pragmas on a read-write connection."""
    busy_ms = max(5000, int(float(timeout) * 1000))
    conn.execute("PRAGMA busy_timeout=%d" % busy_ms)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA wal_autocheckpoint=1000")
    conn.execute("PRAGMA temp_store=MEMORY")


def configure_ro(conn, timeout=5.0):
    """Apply read-only pragmas so readers never block writers or error on brief locks."""
    busy_ms = max(5000, int(float(timeout) * 1000))
    conn.execute("PRAGMA busy_timeout=%d" % busy_ms)
    conn.execute("PRAGMA query_only=ON")


@contextmanager
def open_rw(path, timeout=30.0):
    """Open a read-write SQLite connection with WAL pragmas, commit/rollback, and always close.
    Rows staged by the live writer are merged into the main tables first."""
    key = _key(path)
    with _GATE:
        _PLAIN[key] = _PLAIN.get(key, 0) + 1
    try:
        conn = sqlite3.connect(path, timeout=timeout)
        try:
            configure_rw(conn, timeout=timeout)
            if has_recent(conn):
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    merge_recent(conn)
            with conn:
                yield conn
        finally:
            conn.close()
    finally:
        with _GATE:
            n = _PLAIN.get(key, 1) - 1
            if n > 0:
                _PLAIN[key] = n
            else:
                _PLAIN.pop(key, None)
            _bump()


@contextmanager
def plain_writer(path):
    """Keep the live writer from staging rows while a raw sqlite3 connection edits main tables."""
    key = _key(path)
    with _GATE:
        _PLAIN[key] = _PLAIN.get(key, 0) + 1
    try:
        yield
    finally:
        with _GATE:
            n = _PLAIN.get(key, 1) - 1
            if n > 0:
                _PLAIN[key] = n
            else:
                _PLAIN.pop(key, None)
            _bump()


@contextmanager
def open_ro(path, timeout=5.0):
    """Open a read-only SQLite connection (URI mode=ro, query_only=ON) and always close."""
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=timeout, factory=_Conn)
    try:
        configure_ro(conn, timeout=timeout)
        _attach_overlay(conn)
        yield conn
    finally:
        conn.close()


def migrate_history_db(db):
    """Idempotently ensure history.db tables exist and advance PRAGMA user_version."""
    row = db.execute("PRAGMA user_version").fetchone()
    ver = int(row[0]) if row and row[0] is not None else 0
    if ver >= SCHEMA_VERSION:
        return ver
    for ddl in _HISTORY_DDL:
        db.execute(ddl)
    if ver < 1:
        db.execute("PRAGMA user_version = 1")
        ver = 1
    if ver < 2:
        db.execute(
            "INSERT OR IGNORE INTO rollup_meta (key, value) VALUES (?, ?)",
            ("schema_v2_ts", str(int(time.time()))),
        )
        db.execute("PRAGMA user_version = 2")
        ver = 2
    if ver < 3:
        for ddl in _RECENT_DDL:
            db.execute(ddl)
        db.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
        ver = SCHEMA_VERSION
    return ver


# ------------------------------------------------------------------ rollup maintenance
def update_rollups(db, ref, timestamps, source_table="readings"):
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


# ------------------------------------------------------------------ staging (history_recent)
_GATE = threading.RLock()
_PLAIN = {}      # realpath -> number of open direct writers
_LIVE = {}       # realpath -> LiveWriter


def _key(path):
    return os.path.realpath(str(path))


def has_recent(conn):
    try:
        return conn.execute("SELECT 1 FROM main.history_recent LIMIT 1").fetchone() is not None
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return False
        raise


def merge_recent(conn):
    """Move staged rows into the main tables and refresh their rollups (caller commits)."""
    if not has_recent(conn):
        return 0
    rows = conn.execute("SELECT kind, ts, ref, val FROM main.history_recent ORDER BY rowid").fetchall()
    touched = {}
    for kind, (tbl, col) in enumerate(RECENT_KINDS):
        part = [(ts, ref, val) for k, ts, ref, val in rows if k == kind]
        if not part:
            continue
        conn.executemany("INSERT OR REPLACE INTO main.%s (ts, ref, %s) VALUES (?, ?, ?)" % (tbl, col), part)
        if col == "value":
            for ts, ref, _ in part:
                touched.setdefault((tbl, ref), []).append(ts)
    conn.execute("DELETE FROM main.history_recent")
    was = getattr(conn, "overlay", False)
    if was:
        _drop_views(conn)
    for (tbl, ref), tss in touched.items():
        update_rollups(conn, ref, tss, source_table=tbl)
    if was:
        _make_views(conn)
    return len(rows)


def _make_views(conn):
    for kind, (tbl, col) in enumerate(RECENT_KINDS):
        cast = "CAST(val AS REAL)" if col == "value" else "CAST(val AS TEXT)"
        conn.execute(
            "CREATE TEMP VIEW %s AS SELECT ts, ref, %s FROM main.%s "
            "UNION ALL SELECT ts, ref, %s FROM main.history_recent WHERE kind = %d"
            % (tbl, col, tbl, cast, kind))
    conn.overlay = True


def _drop_views(conn):
    for tbl, _ in RECENT_KINDS:
        conn.execute("DROP VIEW IF EXISTS temp.%s" % tbl)
    conn.overlay = False


def _attach_overlay(conn):
    """Show staged rows to a reader. Pins one snapshot so a concurrent merge can't skew results."""
    conn.isolation_level = None
    try:
        conn.execute("BEGIN")
        try:
            rows = conn.execute("SELECT rowid, kind, ts, ref FROM main.history_recent ORDER BY rowid").fetchall()
        except sqlite3.OperationalError as e:
            if "no such table" not in str(e):
                raise
            conn.execute("COMMIT")
            conn.isolation_level = ""
            return
        if not rows:
            return
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA query_only=OFF")
        _make_views(conn)
        conn.execute("PRAGMA query_only=ON")
        recent = {}
        for _, kind, ts, ref in rows:
            tbl, col = RECENT_KINDS[kind]
            if col == "value":
                recent.setdefault((tbl, ref), []).append(int(ts))
        conn.recent = recent
        conn.recent_patch = {}
        conn.recent_count = len(rows)
        conn.recent_max = rows[-1][0]
    except sqlite3.Error:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        conn.isolation_level = ""
        raise


def data_marker(conn):
    """Changes whenever a new raw reading lands (staged or merged)."""
    top = conn.execute("SELECT MAX(rowid) FROM main.readings").fetchone()[0]
    if getattr(conn, "recent_count", 0):
        n = conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM main.history_recent WHERE kind IN (0, 1)").fetchone()[0]
        last = conn.execute("SELECT ts FROM main.history_recent ORDER BY rowid LIMIT 1").fetchone()[0]
        return (top, n, last)
    return top


def live_generation(path):
    """Change marker while a live writer keeps path open (the WAL may then be rewritten in place)."""
    key = _KEYS.get(path)
    if key is None:
        key = _KEYS[path] = _key(path)
    w = _LIVE.get(key)
    return None if w is None else (w.tag, w.generation, _GEN)


_KEYS = {}
_GEN = 0


def _bump():
    global _GEN
    _GEN += 1


def _combine(conn, child_rows, patched, lo, hi):
    """Aggregate child buckets exactly like update_rollups' SQL, with patched buckets applied."""
    merged = {r[0]: r for r in child_rows}
    for b, r in patched.items():
        if lo <= b < hi:
            merged[b] = r
    rows = [merged[b] for b in sorted(merged)]
    if not rows:
        return None
    src = " UNION ALL ".join(["SELECT CAST(? AS REAL) a, CAST(? AS REAL) l, CAST(? AS REAL) h, CAST(? AS INTEGER) c"] +
                             ["SELECT ?, ?, ?, ?"] * (len(rows) - 1))
    args = [v for r in rows for v in r[1:5]]
    row = conn.execute("SELECT SUM(a * c) / SUM(c), MIN(l), MAX(h), SUM(c) FROM (%s)" % src, args).fetchone()
    return (lo, float(row[0]), float(row[1]), float(row[2]), int(row[3])) if row and row[3] else None


def recent_rollups(conn, rtable, ref):
    """{bucket: (bucket, avg, min, max, count)} that staged rows of ref would produce at merge."""
    recent = getattr(conn, "recent", None)
    if not recent:
        return None
    hit = conn.recent_patch.get(ref)
    if hit is None:
        hit = {"rollups_5m": {}, "rollups_1h": {}, "rollups_6h": {}}
        for tbl in ("readings", "computed_readings"):
            tss = recent.get((tbl, ref))
            if not tss:
                continue
            p5 = hit["rollups_5m"]
            for b5 in sorted({(t // 300) * 300 for t in tss}):
                row = conn.execute(
                    "SELECT AVG(value), MIN(value), MAX(value), COUNT(*) FROM %s WHERE ref = ? AND ts >= ? AND ts < ?" % tbl,
                    (ref, b5, b5 + 300)).fetchone()
                if row and row[3]:
                    p5[b5] = (b5, float(row[0]), float(row[1]), float(row[2]), int(row[3]))
        for step, child, parent in ((3600, "rollups_5m", "rollups_1h"), (21600, "rollups_1h", "rollups_6h")):
            for b in sorted({(c // step) * step for c in hit[child]}):
                kids = conn.execute(
                    "SELECT bucket, avg, min, max, count FROM %s WHERE ref = ? AND bucket >= ? AND bucket < ?" % child,
                    (ref, b, b + step)).fetchall()
                r = _combine(conn, kids, hit[child], b, b + step)
                if r:
                    hit[parent][b] = r
        conn.recent_patch[ref] = hit
    return hit.get(rtable) or None


def apply_recent_rollups(rows, patch):
    """rows sorted by bucket with the patched buckets replaced or appended."""
    if not patch:
        return rows
    first = min(patch)
    cut = len(rows)
    while cut > 0 and rows[cut - 1][0] >= first:
        cut -= 1
    tail = {r[0]: r for r in rows[cut:]}
    tail.update(patch)
    return rows[:cut] + [tail[b] for b in sorted(tail)]


def _leave_staging(conn):
    merge_recent(conn)
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    _drop_views(conn)
    conn.live = False


def stage_numeric(conn, table, ts, ref, value):
    """Append a live numeric row to history_recent. False = caller must write the main table."""
    if not getattr(conn, "live", False):
        return False
    last = conn.execute("SELECT ts FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % table, (ref,)).fetchone()
    if last is not None and last[0] is not None and int(ts) <= last[0]:
        _leave_staging(conn)
        return False
    conn.execute("INSERT INTO main.history_recent (kind, ts, ref, val) VALUES (?, ?, ?, ?)",
                 (_KIND_OF[table], int(ts), ref, float(value)))
    return True


def stage_text(conn, table, ts, ref, text):
    """RLE-append a live text row. Returns True/False (written or not) or None = use the main table."""
    if not getattr(conn, "live", False):
        return None
    last = conn.execute("SELECT ts, text FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % table, (ref,)).fetchone()
    if last is not None:
        if last[0] is None or int(ts) <= last[0]:
            if last[0] is not None and int(ts) < last[0]:
                prev = conn.execute("SELECT ts, text FROM %s WHERE ref = ? AND ts <= ? ORDER BY ts DESC LIMIT 1" % table,
                                    (ref, int(ts))).fetchone()
                if prev is not None and int(prev[0]) < int(ts) and prev[1] == text:
                    return False
            _leave_staging(conn)
            return None
        if last[1] == text:
            return False
    conn.execute("INSERT INTO main.history_recent (kind, ts, ref, val) VALUES (?, ?, ?, ?)",
                 (_KIND_OF[table], int(ts), ref, str(text)))
    return True


class LiveWriter:
    """Long-lived writer connection for the sensor pipeline (callers serialize access)."""

    def __init__(self, path, merge_interval=1800.0, max_rows=3000, timeout=5.0):
        self.path = path
        self.key = _key(path)
        self.merge_interval = float(merge_interval)
        self.max_rows = int(max_rows)
        self.timeout = timeout
        self.conn = None
        self.inode = None
        self.since = time.monotonic()
        self.generation = 0
        self.merges = 0
        self.tag = "%d:%x" % (os.getpid(), id(self))

    def _connect(self):
        try:
            st = os.stat(self.path)
            ino = (st.st_dev, st.st_ino)
        except OSError:
            ino = None
        if self.conn is not None and ino != self.inode:
            self._close_conn()
        if self.conn is None:
            c = sqlite3.connect(self.path, timeout=self.timeout, factory=_Conn, check_same_thread=False)
            try:
                configure_rw(c, timeout=self.timeout)
                # Each commit is fsynced to the WAL, so a power cut loses no more than before.
                c.execute("PRAGMA synchronous=FULL")
                c.execute("PRAGMA journal_size_limit=4194304")
                with c:
                    migrate_history_db(c)
            except Exception:
                c.close()
                raise
            st = os.stat(self.path)
            self.conn, self.inode = c, (st.st_dev, st.st_ino)
            _LIVE[self.key] = self
        return self.conn

    def _close_conn(self):
        if _LIVE.get(self.key) is self:
            _LIVE.pop(self.key, None)
        if self.conn is not None:
            c, self.conn = self.conn, None
            c.close()

    def _due(self, c):
        if time.monotonic() - self.since >= self.merge_interval:
            return True
        return c.execute("SELECT COUNT(*) FROM main.history_recent").fetchone()[0] >= self.max_rows

    @contextmanager
    def transaction(self, direct=False):
        c = self._connect()
        try:
            # Take the SQLite write lock before checking for direct writers: they register
            # first and then take this lock to merge, so one side always sees the other.
            c.execute("BEGIN IMMEDIATE")
            before = c.total_changes
            direct = direct or self.key in _PLAIN
            if not direct and self._due(c):
                direct = True
            if direct:
                if c.overlay:
                    _drop_views(c)
                c.live = False
                if merge_recent(c):
                    self.merges += 1
                self.since = time.monotonic()
            else:
                if not c.overlay:
                    _make_views(c)
                c.live = True
            yield c
            changed = c.total_changes != before
            c.execute("COMMIT")
            if changed:
                self.generation += 1
            if not direct and not c.live:
                self.since = time.monotonic()
                self.merges += 1
        except BaseException:
            try:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                merge_state = c.execute("SELECT COUNT(*) FROM temp.sqlite_master WHERE type='view'").fetchone()[0]
                c.overlay = merge_state > 0
            except sqlite3.Error:
                self._close_conn()
            raise

    def merge_if_due(self):
        if self.conn is None or time.monotonic() - self.since < self.merge_interval:
            return 0
        if not has_recent(self.conn):
            self.since = time.monotonic()
            return 0
        with self.transaction(direct=True):
            pass
        return 1

    def close(self):
        """Merge staged rows and close (the last close checkpoints and removes the WAL)."""
        try:
            if self.conn is not None or os.path.isfile(self.path):
                if self.conn is not None and not has_recent(self.conn):
                    return
                with self.transaction(direct=True):
                    pass
        finally:
            self._close_conn()


def backup_sqlite(src_path, dst_path, pages=256, sleep=0.01):
    """Create a consistent online backup of a SQLite database (safe under active WAL writes)."""
    if not src_path or not os.path.isfile(src_path):
        raise FileNotFoundError("source SQLite file not found: %s" % src_path)
    dst_dir = os.path.dirname(os.path.abspath(dst_path))
    if dst_dir:
        os.makedirs(dst_dir, exist_ok=True)
    tmp_path = dst_path + ".tmp.%d" % os.getpid()
    if os.path.exists(tmp_path):
        os.unlink(tmp_path)
    src = sqlite3.connect("file:%s?mode=ro" % src_path, uri=True, timeout=30.0)
    dst = sqlite3.connect(tmp_path, timeout=30.0)
    try:
        configure_ro(src, timeout=30.0)
        src.backup(dst, pages=pages, sleep=sleep)
        merge_recent(dst)   # backups carry everything in the main tables
        dst.commit()
    except Exception:
        dst.close()
        src.close()
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    dst.close()
    src.close()
    os.replace(tmp_path, dst_path)
    return {
        "ok": True,
        "src": os.path.abspath(src_path),
        "dst": os.path.abspath(dst_path),
        "bytes": os.path.getsize(dst_path),
    }


def _cli(argv):
    if len(argv) >= 3 and argv[1] == "backup":
        dst = argv[2]
        src = argv[3] if len(argv) >= 4 else os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "sensord", "history.db",
        )
        res = backup_sqlite(src, dst)
        print("Backed up %s -> %s (%d bytes)" % (res["src"], res["dst"], res["bytes"]))
        return 0
    sys.stderr.write("Usage: python3 -m roomiot.db backup <dst_path> [src_path]\n")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
