"""Shared SQLite connection helpers with deterministic closing.

Python's `with sqlite3.connect(...) as conn:` only commits or rolls back the
transaction — it does NOT close the connection, leaving file descriptors open
until GC (and emitting ResourceWarning). Use `open_rw` / `open_ro` instead.
"""
from contextlib import contextmanager
import sqlite3


@contextmanager
def open_rw(path, timeout=30.0):
    """Open a read-write SQLite connection, commit/rollback, and always close."""
    conn = sqlite3.connect(path, timeout=timeout)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@contextmanager
def open_ro(path, timeout=5.0):
    """Open a read-only SQLite connection (URI mode=ro) and always close."""
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=timeout)
    try:
        yield conn
    finally:
        conn.close()
