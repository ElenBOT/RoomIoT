"""The Python half of the sensor pipeline (manifest-driven, safe formulas).

    sensord (C)   --acquire()-->  /run/sensor_ctx/<id>.json      (tmpfs RAM pool, one file per sensor, atomic)
    Pipe (here)   --watch-->      raw readings of the changed sensor (the keys in drivers/<id>/manifest.json)
                  --derive-->     per-sensor derived readings: def derive(raw) -> dict (derivepy.py; manifest default or
                                  data/sensor_prefs.json derived_py), numbers or strings, from THAT sample
                  --buffer-->     RAM write buffer flushed to data/sensord/history.db (WAL mode) every
                                  ROOMIOT_FLUSH_S (default 10 s), or immediately on read via flush_if_buffered()
                  --stage-->      live rows commit to the small history_recent table (db.LiveWriter); readers
                                  see them at once, and they merge into the tables below every ROOMIOT_MERGE_S
                  --store-->      readings (numeric) + readings_text (RLE change-only strings) + 5m/1h/6h rollups

Cross-sensor dashboard computed metrics (def compute(sensors)) are materialized in
computed_readings / computed_text with rollups (and fall back to reactive query-time evaluation
when unmaterialized).
"""
import atexit
import json
import os
import sqlite3
import threading
import time
import weakref

import alerts as _alerts
import db as _db
import drivers
import events as _events
import rollups
import sensorbuild

HISTORY_DAYS = rollups.HISTORY_DAYS
HISTORY_FLUSH_S = float(os.environ.get("ROOMIOT_FLUSH_S", "10"))
# Low-write staging: live rows go to history_recent and are merged every ROOMIOT_MERGE_S (0 = off).
HISTORY_MERGE_S = float(os.environ.get("ROOMIOT_MERGE_S", "1800"))
SNAPSHOT_S = 900

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PIPE = None


def register_active_pipe(pipe):
    """Register (or clear with None) the process-wide active Pipe instance."""
    global _ACTIVE_PIPE
    with _ACTIVE_LOCK:
        _ACTIVE_PIPE = pipe


def active_pipe():
    """Return the active Pipe instance, or None if not running."""
    with _ACTIVE_LOCK:
        return _ACTIVE_PIPE


def flush_if_buffered(db_path=None):
    """Flush RAM-buffered rows from the active Pipe before a history.db read.

    Thread-safe and non-blocking when the buffer is empty. If db_path is given
    and differs from the active Pipe's history_path, this is a no-op.
    """
    p = active_pipe()
    if p is None:
        return 0
    if db_path is not None:
        try:
            if os.path.abspath(db_path) != os.path.abspath(p.history_path):
                return 0
        except Exception:  # noqa: BLE001
            return 0
    if not p.has_buffered() and not p.is_flushing():
        return 0
    try:
        return p.flush(force=True)
    except Exception:  # noqa: BLE001
        return 0


# ------------------------------------------------------------------ ctx files
def read_docs(dirpath=None):
    d = dirpath or sensorbuild.ctx_dir()
    out = {}
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for f in names:
        if f.startswith(".") or not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, f)) as fh:
                j = json.load(fh)
            j["_mtime"] = os.path.getmtime(os.path.join(d, f))
            out[f[:-5]] = j
        except (OSError, ValueError):
            continue
    return out


def fresh(doc, period_s, now=None):
    """A ctx doc counts while it is younger than 3 periods (+15 s) and not an error."""
    if not doc or doc.get("status") == "error":
        return False
    now = now or time.time()
    return now - float(doc.get("_mtime") or doc.get("ts") or 0) <= 3 * max(1, period_s) + 15


def sample_readings(eff, doc):
    """One pool document → {"<id>.<key>": {value, error, ts, kind}} for raw + derived readings.
    Every reading of the sample gets the SAME ts (the sample's own timestamp). A document in
    status "error" stores nothing (its values may be stale)."""
    if eff is None or not doc:
        return {}
    if doc.get("status") == "waiting":
        return {}          # MQTT enabled, no fresh packet yet: nothing new to store
    sid = eff["id"]
    try:
        ts = int(float(doc.get("ts")))
    except (TypeError, ValueError):
        return {}
    bad = doc.get("status") == "error"
    out = {}
    if bad:
        for r in eff["readings"]:
            out["%s.%s" % (sid, r["key"])] = {"value": None, "error": doc.get("error") or "sensor error", "ts": ts, "kind": "raw"}
        return out
    raw, der, derr = drivers.derive_sample(eff, doc.get("values") or {})
    for k, v in raw.items():
        out["%s.%s" % (sid, k)] = {"value": v, "error": None if v is not None else "missing in pool file", "ts": ts, "kind": "raw"}
    # t93u: derive(raw) output; strings go to "text" (value stays None, so numeric readers never see a str)
    keys = list(der) + [d["key"] for d in eff["derived"] if d["key"] not in der]
    for k in keys:
        v = der.get(k)
        txt = v if isinstance(v, str) else None
        num = None if txt is not None else v
        out["%s.%s" % (sid, k)] = {"value": num, "text": txt, "ts": ts, "kind": "derived",
                                   "error": derr or (None if v is not None else "no value")}
    return out


def _ensure_tables(db):
    rollups.ensure_tables(db)


class Pipe:
    """Background watcher: polls the ctx dir (mtime) once a second and stores raw + derived readings."""

    def __init__(self, load_defs=None, interval=1.0, history_path=None, flush_interval=None, merge_interval=None):
        self.load_defs = load_defs
        self.interval = interval
        self.lock = threading.Lock()
        self.docs, self.mtimes, self.cache = {}, {}, {}
        self.errors = 0
        self.flushes = 0
        self.flush_errors = 0
        self.last_snapshot = 0
        self.history_path = history_path or os.path.join(sensorbuild._data(), "history.db")
        if flush_interval is None:
            self.flush_interval = float(os.environ.get("ROOMIOT_FLUSH_S", str(HISTORY_FLUSH_S)))
        else:
            self.flush_interval = float(flush_interval)
        # merge_interval None = direct writes; the service passes HISTORY_MERGE_S.
        self.writer = _db.LiveWriter(self.history_path, merge_interval) if merge_interval and merge_interval > 0 else None
        self._pruned_at = None
        self._buf_lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._flushing = False
        self._buf_num = []
        self._buf_txt = []
        self._buf_sensors = set()
        self._last_flush = time.monotonic()
        self._stop_event = threading.Event()
        self._atexit_registered = False
        self.thread = None
        self.runs = 0

    def has_buffered(self):
        with self._buf_lock:
            return bool(self._buf_num or self._buf_txt)

    def is_flushing(self):
        return self._flushing

    def start(self):
        register_active_pipe(self)
        if not self.thread:
            self._stop_event.clear()
            rollups.ensure_backfill_async(self.history_path)
            if not self._atexit_registered:
                self._atexit_registered = True
                wref = weakref.ref(self)

                def _flush_on_exit():
                    inst = wref()
                    if inst is not None:
                        try:
                            inst.flush(force=True)
                            if inst.writer is not None and inst.writer.conn is not None:
                                with inst._flush_lock:
                                    inst.writer.close()
                        except Exception:  # noqa: BLE001
                            pass

                atexit.register(_flush_on_exit)
            self.thread = threading.Thread(target=self._loop, name="sensor-pipe", daemon=True)
            self.thread.start()

    def stop(self):
        """Stop the background loop cleanly and flush any RAM-buffered rows to SQLite."""
        self._stop_event.set()
        t = self.thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=5.0)
        self.thread = None
        try:
            n = self.flush(force=True)
            if self.writer is not None:
                with self._flush_lock:
                    self.writer.close()     # a stopped service leaves every row in the main tables
            return n
        finally:
            if active_pipe() is self:
                register_active_pipe(None)

    def _loop(self):
        while not self._stop_event.is_set():
            try:
                self.poll()
                self.maybe_flush()
                self.maybe_run_scheduled()
                if self.writer is not None and self.writer.conn is not None:
                    with self._flush_lock:
                        self.writer.merge_if_due()
            except Exception:  # noqa: BLE001 — never let the watcher die
                self.errors += 1
            self._stop_event.wait(self.interval)

    def poll(self):
        """One watcher pass: for every sensor whose pool file changed, store raw + derived readings
        at the sample's own timestamp. Returns the refs computed."""
        docs = read_docs()
        changed = [sid for sid, d in docs.items() if self.mtimes.get(sid) != d["_mtime"]]
        if not changed:
            return []
        effs = {e["id"]: e for e in drivers.effective_all()}
        with self.lock:
            self.docs.update(docs)
            for sid in changed:
                self.mtimes[sid] = docs[sid]["_mtime"]
        res = {}
        for sid in changed:
            res.update(sample_readings(effs.get(sid), docs[sid]))
        with self.lock:
            self.cache.update(res)
        self.runs += 1
        self._history(res)
        try:
            _alerts.evaluate(res, docs=docs)
        except Exception:  # noqa: BLE001 — alerting must never break sensor polling
            pass
        if time.time() - self.last_snapshot > SNAPSHOT_S:
            self._snapshot(docs)
        return sorted(res)

    def raw_doc(self, sid):
        """The latest pool document of one sensor (fresh read of the tmpfs file)."""
        return read_docs().get(sid)

    def value(self, ref, period_s):
        """(value, info) when the reading is fed by a fresh ctx doc, else (None, None) → callers fall back."""
        sid = ref.split(".", 1)[0]
        with self.lock:
            doc, r = self.docs.get(sid), self.cache.get(ref)
        if r is None or not fresh(doc, period_s):
            return None, None
        return r.get("value"), {"source": "sensord", "ctx_ts": doc.get("ts"), "status": doc.get("status"),
                                "error": r.get("error"), "seq": doc.get("seq"), "text": r.get("text")}

    def status(self):
        with self.lock:
            with self._buf_lock:
                buffered = len(self._buf_num) + len(self._buf_txt)
            return {"docs": {k: {x: v.get(x) for x in ("ts", "status", "seq", "error", "values")} for k, v in self.docs.items()},
                    "readings": len(self.cache), "runs": self.runs, "errors": self.errors,
                    "buffered_rows": buffered, "flushes": self.flushes, "flush_errors": self.flush_errors,
                    "flush_interval_s": self.flush_interval,
                    "merge_interval_s": self.writer.merge_interval if self.writer else 0,
                    "merges": self.writer.merges if self.writer else 0,
                    "ctx_dir": sensorbuild.ctx_dir()}

    # dev-only history, separate from production's readings.db
    def _history(self, res):
        """Buffer incoming rows in RAM and flush in a single SQLite transaction every flush_interval seconds.
        Numbers → readings(ts, ref, value REAL); strings → readings_text(ts, ref, text) via RLE."""
        rows = [(int(r["ts"]), ref, float(r["value"])) for ref, r in res.items()
                if isinstance(r.get("value"), (int, float)) and r.get("ts") is not None]
        trows = [(int(r["ts"]), ref, r["text"]) for ref, r in res.items()
                 if isinstance(r.get("text"), str) and r.get("ts") is not None]
        if not rows and not trows:
            return
        with self._buf_lock:
            self._buf_num.extend(rows)
            self._buf_txt.extend(trows)
            for _, ref, _ in rows:
                self._buf_sensors.add(ref.split(".", 1)[0])
            for _, ref, _ in trows:
                self._buf_sensors.add(ref.split(".", 1)[0])
            due = self.flush_interval <= 0 or (time.monotonic() - self._last_flush) >= self.flush_interval
        if due:
            self.flush(force=True)

    def maybe_flush(self):
        """Flush buffered rows if flush_interval has elapsed (called on every _loop tick)."""
        with self._buf_lock:
            has_data = bool(self._buf_num or self._buf_txt)
            due = has_data and (self.flush_interval <= 0 or (time.monotonic() - self._last_flush) >= self.flush_interval)
        if due:
            return self.flush(force=True)
        return 0

    def maybe_run_scheduled(self):
        """Run any due interval/daily computed metrics using the single-writer history DB pipeline."""
        if not rollups.has_due_scheduled(db_key=self.history_path):
            return 0
        if self.has_buffered():
            self.flush(force=True)
        if not os.path.exists(self.history_path):
            return 0
        written = 0
        with self._flush_lock:
            with self._write() as db:
                _ensure_tables(db)
                written = rollups.run_scheduled_computed(db)
        if written > 0:
            try:
                _events.BUS.publish("sample", {
                    "ts": int(time.time()),
                    "sensors": [],
                    "count": written,
                    "scheduled": True,
                })
            except Exception:  # noqa: BLE001
                pass
        return written

    def _write(self, direct=False):
        if self.writer is not None:
            return self.writer.transaction(direct=direct)
        return _db.open_rw(self.history_path, timeout=5)

    def flush(self, force=True):
        """Write all RAM-buffered rows to history.db in one transaction and publish an SSE sample event."""
        with self._flush_lock:
            self._flushing = True
            try:
                with self._buf_lock:
                    if not self._buf_num and not self._buf_txt:
                        self._last_flush = time.monotonic()
                        return 0
                    if not force and self.flush_interval > 0 and (time.monotonic() - self._last_flush) < self.flush_interval:
                        return 0
                    rows = self._buf_num
                    trows = self._buf_txt
                    sensors = sorted(self._buf_sensors)
                    self._buf_num = []
                    self._buf_txt = []
                    self._buf_sensors = set()
                    self._last_flush = time.monotonic()
                os.makedirs(os.path.dirname(self.history_path) or ".", exist_ok=True)
                try:
                    prune = self.runs % 500 == 1
                    if self.writer is not None:
                        prune = prune and self._pruned_at != self.runs
                    with self._write(direct=prune) as db:
                        _ensure_tables(db)
                        if rows:
                            if self.writer is None:
                                db.executemany("INSERT OR REPLACE INTO readings VALUES (?, ?, ?)", rows)
                            else:
                                for ts, ref, val in rows:
                                    if not _db.stage_numeric(db, "readings", ts, ref, val):
                                        db.execute("INSERT OR REPLACE INTO readings VALUES (?, ?, ?)", (ts, ref, val))
                        if trows:
                            rollups.insert_rle_text_rows(db, "readings_text", trows)
                        rollups.on_new_samples(db, rows, trows)
                        if prune:
                            rollups.prune_old(db, days=HISTORY_DAYS)
                    if prune:
                        self._pruned_at = self.runs
                    self.flushes += 1
                except Exception:
                    self.flush_errors += 1
                    with self._buf_lock:
                        self._buf_num = rows + self._buf_num
                        self._buf_txt = trows + self._buf_txt
                        self._buf_sensors.update(sensors)
                    raise
            finally:
                self._flushing = False
        try:
            ts_list = [r[0] for r in rows] + [r[0] for r in trows]
            _events.BUS.publish("sample", {
                "ts": max(ts_list) if ts_list else int(time.time()),
                "sensors": sensors,
                "count": len(rows) + len(trows),
            })
        except Exception:  # noqa: BLE001
            pass
        return len(rows) + len(trows)

    def history(self, ref, frm, to, limit=20000):
        """[(ts, value)] of one reading; value is a str for text readings (readings_text)."""
        if self.has_buffered() or self.is_flushing():
            self.flush(force=True)
        if not os.path.exists(self.history_path):
            return []
        try:
            with _db.open_ro(self.history_path, timeout=5) as db:
                rows = db.execute("SELECT ts, value FROM readings WHERE ref = ? AND ts BETWEEN ? AND ? ORDER BY ts LIMIT ?",
                                  (ref, int(frm), int(to), int(limit))).fetchall()
                if rows:
                    return rows
                return db.execute("SELECT ts, text FROM readings_text WHERE ref = ? AND ts BETWEEN ? AND ? ORDER BY ts LIMIT ?",
                                  (ref, int(frm), int(to), int(limit))).fetchall()
        except sqlite3.OperationalError:
            return []

    def _snapshot(self, docs):
        """Optional, infrequent copy of the tmpfs ctx to disk (a reboot clears tmpfs)."""
        self.last_snapshot = time.time()
        p = os.path.join(sensorbuild._data(), "ctx_snapshot.json")
        try:
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                json.dump({k: {x: v.get(x) for x in ("id", "ts", "status", "values")} for k, v in docs.items()}, f)
            os.replace(tmp, p)
        except OSError:
            pass
