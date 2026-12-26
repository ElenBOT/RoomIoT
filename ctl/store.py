"""SQLite store for the 8081 IR-AC control backend.

Path: $CTL_DATA/ctl.db (default: <devserver dir>/data/ctl.db).
Never points at /var/lib/dht-web/readings.db.
Connections are always closed (lesson from the t17u leak).
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

DEFAULT_LOG_CAP = 500

_lock = threading.RLock()
_path: str | None = None
_conn_obj: sqlite3.Connection | None = None
_conn_path: str | None = None


def data_dir() -> str:
    env = os.environ.get("CTL_DATA")
    if env:
        return os.path.abspath(env)
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "data")


def db_path() -> str:
    global _path
    if _path:
        return _path
    return os.path.join(data_dir(), "ctl.db")


def set_db_path(path: str) -> None:
    global _path
    close()
    _path = os.path.abspath(path)


def close() -> None:
    """Close the reused connection (tests change the db path)."""
    global _conn_obj, _conn_path
    with _lock:
        if _conn_obj is not None:
            try:
                _conn_obj.close()
            except Exception:
                pass
        _conn_obj = None
        _conn_path = None


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    """Reuse one SQLite connection.

    Opening a new connection and running PRAGMA journal_mode=WAL on every
    call is expensive on the board's SD card (hundreds of ms, sometimes
    seconds when the card is busy). Callers already hold `_lock`.
    check_same_thread=False is safe because all use is under that lock.
    """
    global _conn_obj, _conn_path
    path = db_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if _conn_obj is None or _conn_path != path:
        if _conn_obj is not None:
            try:
                _conn_obj.close()
            except Exception:
                pass
            _conn_obj = None
        c = sqlite3.connect(path, timeout=10, isolation_level=None,
                            check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=5000")
        c.execute("PRAGMA cache_size=-500")  # ~500 KiB
        _conn_obj = c
        _conn_path = path
    yield _conn_obj


SCHEMA = """
CREATE TABLE IF NOT EXISTS config (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  text TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  priority INTEGER NOT NULL DEFAULT 0,
  parsed TEXT NOT NULL DEFAULT '{}',
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  source TEXT NOT NULL,
  dry_run INTEGER NOT NULL DEFAULT 1,
  brand TEXT,
  summary TEXT,
  payload TEXT NOT NULL,
  result TEXT
);
CREATE INDEX IF NOT EXISTS log_ts ON log(ts DESC);
"""


# keys are the old Chinese template names (kept as \u escapes: this is data to migrate, not UI text)
TEMPLATE_NAME_MAP = {
    "\u592a\u71b1\u5c31\u958b": "Too hot: turn on",
    "\u5920\u6dbc\u5c31\u95dc": "Cool enough: turn off",
    "\u5e73\u65e5\u591c\u9593\u95dc\u9589": "Weeknight off",
}


def migrate_template_rule_names() -> None:
    """One-shot rename of shipped template rule names to English (t25u)."""
    if get_config("migrated_rule_names") == "t25u":
        return
    import re
    from .rules import RuleError
    for row in list_rules():
        old = row.get("name") or ""
        new = TEMPLATE_NAME_MAP.get(old)
        if not new:
            continue
        text = row.get("text") or ""
        text2, n = re.subn(r'rule\s+"' + re.escape(old) + r'"', f'rule "{new}"', text, count=1)
        if n == 0:
            text2 = f'rule "{new}"\n' + text
        try:
            upsert_rule(text2, rid=row["id"], enabled=row.get("enabled"))
        except Exception:
            now = int(time.time())
            with _lock, _conn() as c:
                c.execute(
                    "UPDATE rules SET name=?, updated=? WHERE id=?",
                    (new, now, int(row["id"])),
                )
    set_config("migrated_rule_names", "t25u")


def init() -> str:
    with _lock, _conn() as c:
        c.executescript(SCHEMA)
    migrate_template_rule_names()
    return db_path()


def get_config(key: str, default: Any = None) -> Any:
    with _lock, _conn() as c:
        row = c.execute("SELECT v FROM config WHERE k=?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["v"])
    except ValueError:
        return row["v"]


def set_config(key: str, value: Any) -> None:
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    with _lock, _conn() as c:
        c.execute("INSERT INTO config(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                  (key, raw))


def get_all_config() -> dict:
    with _lock, _conn() as c:
        rows = c.execute("SELECT k,v FROM config").fetchall()
    out = {}
    for r in rows:
        try:
            out[r["k"]] = json.loads(r["v"])
        except ValueError:
            out[r["k"]] = r["v"]
    return out


def list_rules() -> list[dict]:
    with _lock, _conn() as c:
        rows = c.execute(
            "SELECT id,name,text,enabled,priority,parsed,created,updated "
            "FROM rules ORDER BY priority DESC, id ASC"
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["parsed"] = json.loads(item["parsed"] or "{}")
        except ValueError:
            item["parsed"] = {}
        item["enabled"] = bool(item["enabled"])
        out.append(item)
    return out


def get_rule(rid: int) -> dict | None:
    with _lock, _conn() as c:
        r = c.execute(
            "SELECT id,name,text,enabled,priority,parsed,created,updated FROM rules WHERE id=?",
            (int(rid),),
        ).fetchone()
    if not r:
        return None
    item = dict(r)
    try:
        item["parsed"] = json.loads(item["parsed"] or "{}")
    except ValueError:
        item["parsed"] = {}
    item["enabled"] = bool(item["enabled"])
    return item


def upsert_rule(text: str, rid: int | None = None, enabled: bool | None = None) -> dict:
    from .rules import parse_one, render_rule
    rule = parse_one(text)
    now = int(time.time())
    canon = render_rule(rule)
    parsed = json.dumps(rule.to_json(), ensure_ascii=False)
    en = rule.enabled if enabled is None else bool(enabled)
    with _lock, _conn() as c:
        if rid is None:
            cur = c.execute(
                "INSERT INTO rules(name,text,enabled,priority,parsed,created,updated) "
                "VALUES(?,?,?,?,?,?,?)",
                (rule.name, canon, 1 if en else 0, rule.priority, parsed, now, now),
            )
            rid = int(cur.lastrowid)
        else:
            existing = c.execute("SELECT id FROM rules WHERE id=?", (int(rid),)).fetchone()
            if not existing:
                raise KeyError(rid)
            c.execute(
                "UPDATE rules SET name=?, text=?, enabled=?, priority=?, parsed=?, updated=? WHERE id=?",
                (rule.name, canon, 1 if en else 0, rule.priority, parsed, now, int(rid)),
            )
    item = get_rule(int(rid))
    assert item is not None
    return item


def set_rule_enabled(rid: int, enabled: bool) -> dict:
    now = int(time.time())
    with _lock, _conn() as c:
        cur = c.execute(
            "UPDATE rules SET enabled=?, updated=? WHERE id=?",
            (1 if enabled else 0, now, int(rid)),
        )
        if cur.rowcount == 0:
            raise KeyError(rid)
        # keep the stored text in sync (enabled yes/no is in the language)
        row = c.execute("SELECT text FROM rules WHERE id=?", (int(rid),)).fetchone()
    if row:
        try:
            from .rules import parse_one, render_rule
            r = parse_one(row["text"])
            r.enabled = bool(enabled)
            upsert_rule(render_rule(r), rid=rid, enabled=enabled)
        except Exception:
            pass
    item = get_rule(int(rid))
    assert item is not None
    return item


def delete_rule(rid: int) -> bool:
    with _lock, _conn() as c:
        cur = c.execute("DELETE FROM rules WHERE id=?", (int(rid),))
        return cur.rowcount > 0


def add_log(source: str, payload: dict, dry_run: bool = True, brand: str | None = None,
            summary: str | None = None, result: str | None = None, ts: int | None = None,
            cap: int = DEFAULT_LOG_CAP) -> int:
    now = int(ts if ts is not None else time.time())
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO log(ts,source,dry_run,brand,summary,payload,result) VALUES(?,?,?,?,?,?,?)",
            (now, source, 1 if dry_run else 0, brand, summary, raw, result),
        )
        lid = int(cur.lastrowid)
        # cap: delete oldest beyond cap
        c.execute(
            "DELETE FROM log WHERE id NOT IN (SELECT id FROM log ORDER BY id DESC LIMIT ?)",
            (int(cap),),
        )
    return lid


def list_log(limit: int = 80, before_id: int | None = None) -> list[dict]:
    limit = max(1, min(200, int(limit)))
    with _lock, _conn() as c:
        if before_id:
            rows = c.execute(
                "SELECT id,ts,source,dry_run,brand,summary,payload,result "
                "FROM log WHERE id < ? ORDER BY id DESC LIMIT ?",
                (int(before_id), limit),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT id,ts,source,dry_run,brand,summary,payload,result "
                "FROM log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["dry_run"] = bool(item["dry_run"])
        try:
            item["payload"] = json.loads(item["payload"] or "{}")
        except ValueError:
            item["payload"] = {}
        out.append(item)
    return out
