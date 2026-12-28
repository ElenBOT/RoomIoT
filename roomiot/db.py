"""Shared SQLite connection helpers, schema versioning, and online backup.

Python's `with sqlite3.connect(...) as conn:` only commits or rolls back the
transaction — it does NOT close the connection, leaving file descriptors open
until GC (and emitting ResourceWarning). Use `open_rw` / `open_ro` instead.

Schema versions (PRAGMA user_version) for data/sensord/history.db:
  1: base readings, readings_text, rollups_5m/1h/6h, computed_readings,
     computed_text, formula_hashes, rollup_meta tables
  2: RLE text storage (readings_text, computed_text) + SQLite WAL mode
"""
from contextlib import contextmanager
import os
import sqlite3
import sys
import time

SCHEMA_VERSION = 2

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
    """Open a read-write SQLite connection with WAL pragmas, commit/rollback, and always close."""
    conn = sqlite3.connect(path, timeout=timeout)
    try:
        configure_rw(conn, timeout=timeout)
        with conn:
            yield conn
    finally:
        conn.close()


@contextmanager
def open_ro(path, timeout=5.0):
    """Open a read-only SQLite connection (URI mode=ro, query_only=ON) and always close."""
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=timeout)
    try:
        configure_ro(conn, timeout=timeout)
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
        db.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
        ver = SCHEMA_VERSION
    return ver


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
