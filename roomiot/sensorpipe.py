"""The Python half of the sensor pipeline (t65u; t92u: manifest-driven, safe formulas).

    sensord (C)   --acquire()-->  /run/sensor_ctx/<id>.json      (tmpfs RAM pool, one file per sensor, atomic)
    Pipe (here)   --watch-->      raw readings of the changed sensor (the keys in drivers/<id>/manifest.json)
                  --derive-->     per-sensor derived readings: def derive(raw) -> dict (derivepy.py; manifest default or
                                  data/sensor_prefs.json derived_py), numbers or strings, from THAT sample
                  --store-->      data/sensord/history.db, raw + derived rows with the sample's own timestamp ts

Cross-sensor formulas (page level) are never stored: the browser computes them at query time
(static/derive.js, with time alignment and staleness protection).

The old get() script helpers below (default_get, deps, graph, ...) only remain for the legacy
output definitions in sensors/*.json (IR LED, RF 433); real sensors no longer use them.
"""
import ast
import atexit
import json
import os
import sqlite3
import db as _db
import alerts as _alerts
import events as _events
import threading
import time
import weakref

import drivers
import sensorbox
import rollups
import sensorbuild

DEFAULT_GET = 'def get():\n    return ctx["%s"]["%s"]\n'
FEELS_GET = ('def get():\n    # computed here from the two numbers acquire() stored\n'
             '    return rnd(apparent_temp(ctx["%s"]["temp"], ctx["%s"]["hum"]), 1)\n')
HISTORY_DAYS = rollups.HISTORY_DAYS
HISTORY_FLUSH_S = float(os.environ.get("ROOMIOT_FLUSH_S", "10"))
SNAPSHOT_S = 900


class PipeError(ValueError):
    pass


def default_get(sid, key):
    if sid in ("aht20", "aht21") and key == "feels_like":
        return FEELS_GET % (sid, sid)
    return DEFAULT_GET % (sid, key)


def deps(src):
    """(sensors read through ctx["…"], readings read through value("…")) of a get() script."""
    try:
        tree = ast.parse(src or "")
    except SyntaxError:
        return set(), set()
    sens, refs = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == "ctx":
            sl = n.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                sens.add(sl.value)
            else:
                raise PipeError("ctx[…] needs a literal sensor id, e.g. ctx[\"dht11\"]")
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "value":
            if n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                refs.add(n.args[0].value)
            else:
                raise PipeError("value() needs a literal name, e.g. value(\"dht11.temp\")")
    return sens, refs


def graph(defs):
    """{ "sensor.key": {sensor, key, src, sensors, refs} } for every reading of every sensor definition."""
    g = {}
    for d in defs:
        if d.get("kind") != "sensor":
            continue
        for v in d.get("values") or []:
            src = v.get("get") or default_get(d["id"], v["key"])
            s, r = deps(src)
            g["%s.%s" % (d["id"], v["key"])] = {"sensor": d["id"], "key": v["key"], "src": src, "sensors": s, "refs": r}
    return g


def order(g):
    """Readings in dependency order (value() targets first). Raises PipeError on a cycle or unknown reading."""
    out, state = [], {}

    def visit(n, path):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            i = path.index(n)
            raise PipeError("get() cycle: " + " → ".join(path[i:] + [n]))
        if n not in g:
            raise PipeError("value(%r): no such reading (in %s)" % (n, path[-1] if path else "?"))
        state[n] = 1
        for r in sorted(g[n]["refs"]):
            visit(r, path + [n])
        state[n] = 2
        out.append(n)
    for n in sorted(g):
        visit(n, [])
    return out


def check_defs(defs):
    """Save-time check: every get() parses as a get, and the value() graph has no cycle."""
    g = graph(defs)
    order(g)
    return g


def affected(g, changed):
    """Readings whose get() (directly or through value()) reads one of the changed sensors."""
    hit = {n for n, x in g.items() if x["sensors"] & set(changed)}
    grew = True
    while grew:
        grew = False
        for n, x in g.items():
            if n not in hit and x["refs"] & hit:
                hit.add(n)
                grew = True
    return hit


def evaluate(defs, docs, only=None):
    """Run the get() scripts (all, or `only` + what they need) against ctx docs → {ref: {value, error, ts}}."""
    g = graph(defs)
    seq = order(g)
    if only is not None:
        need = set(only)
        stack = list(need)
        while stack:
            for r in g[stack.pop()]["refs"]:
                if r not in need:
                    need.add(r)
                    stack.append(r)
        seq = [n for n in seq if n in need]
    ctx = {sid: dict(doc.get("values") or {}) for sid, doc in docs.items()}
    r = sensorbox.run_gets([(n, g[n]["src"]) for n in seq], ctx)
    if not r.get("ok"):
        e = r.get("error") or {}
        return {n: {"value": None, "error": e.get("message"), "line": e.get("line")} for n in seq}
    res = r.get("results") or {}
    for n in seq:          # dependency order: a value() source's ts is known before its users
        ts = [docs[s].get("ts") for s in g[n]["sensors"] if s in docs] + \
             [res[r].get("ts") for r in g[n]["refs"] if r in res and res[r].get("ts")]
        res.setdefault(n, {"value": None, "error": "not computed"})["ts"] = max(ts) if ts else None
    return res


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
    """Background watcher: polls the ctx dir (mtime) once a second and recomputes affected readings."""

    def __init__(self, load_defs, interval=1.0, history_path=None, flush_interval=None):
        self.load_defs = load_defs
        self.interval = interval
        self.lock = threading.Lock()
        self.docs, self.mtimes, self.cache = {}, {}, {}
        self.errors = 0
        self.last_snapshot = 0
        self.history_path = history_path or os.path.join(sensorbuild._data(), "history.db")
        if flush_interval is None:
            self.flush_interval = float(os.environ.get("ROOMIOT_FLUSH_S", str(HISTORY_FLUSH_S)))
        else:
            self.flush_interval = float(flush_interval)
        self._buf_lock = threading.Lock()
        self._buf_num = []
        self._buf_txt = []
        self._buf_sensors = set()
        self._last_flush = time.monotonic()
        self._stop_event = threading.Event()
        self._atexit_registered = False
        self.thread = None
        self.runs = 0

    def start(self):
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
        return self.flush(force=True)

    def _loop(self):
        while not self._stop_event.is_set():
            try:
                self.poll()
                self.maybe_flush()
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
                    "buffered_rows": buffered, "flush_interval_s": self.flush_interval,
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

    def flush(self, force=True):
        """Write all RAM-buffered rows to history.db in one transaction and publish an SSE sample event."""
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
            with _db.open_rw(self.history_path, timeout=5) as db:
                _ensure_tables(db)
                if rows:
                    db.executemany("INSERT OR REPLACE INTO readings VALUES (?, ?, ?)", rows)
                if trows:
                    rollups.insert_rle_text_rows(db, "readings_text", trows)
                rollups.on_new_samples(db, rows, trows)
                if self.runs % 500 == 1:
                    rollups.prune_old(db, days=HISTORY_DAYS)
        except Exception:
            with self._buf_lock:
                self._buf_num = rows + self._buf_num
                self._buf_txt = trows + self._buf_txt
                self._buf_sensors.update(sensors)
            raise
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
        with self._buf_lock:
            has_buf = bool(self._buf_num or self._buf_txt)
        if has_buf:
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
