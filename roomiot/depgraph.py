"""Read-only dependency graph of raw, derived and computed metrics, with configuration hints.

Nodes: one per sensor reading ("s:<sensor>.<key>") and one per computed metric ("c:<page>.<key>").
Edges: {"from": <input id>, "to": <dependent id>}. Hints never change anything.
"""
import ast
import os
import sqlite3
import time

import computepy
import db as _db
import derivepy
import drivers
import rollups

REMOTE_TRANSPORTS = ("mqtt", "wifi", "ble")
PERIOD_HELPERS = ("sec_since", "n_triggers_since", "first_trigger_since")


def _dur(s):
    s = int(s)
    for n, u in ((86400, "d"), (3600, "h"), (60, "min")):
        if s >= n and s % n == 0:
            return "%d %s" % (s // n, u)
    if s >= 172800:
        return "%d d" % round(s / 86400.0)
    if s >= 7200:
        return "%d h" % round(s / 3600.0)
    if s >= 120:
        return "%d min" % round(s / 60.0)
    return "%d s" % s


def _every(s):
    s = int(s)
    for n, u in ((86400, "d"), (3600, "h"), (60, "min")):
        if s % n == 0:
            return "every %d %s" % (s // n, u)
    return "every %d s" % s


def mode_label(sched):
    if sched["mode"] == "interval":
        return _every(sched["interval_s"])
    if sched["mode"] == "daily":
        return "daily " + ", ".join(sched["times"])
    return "on change"


def _helpers(expr):
    """History helper calls in a compute() body as (name, period or None)."""
    if not computepy.is_python_compute(expr):
        return []
    try:
        tree = ast.parse(expr)
    except (SyntaxError, ValueError):
        return []
    pos = {"sec_since": 2, "n_triggers_since": 3, "first_trigger_since": 2}
    dflt = {"sec_since": "day", "n_triggers_since": "week", "first_trigger_since": "day"}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in computepy.HELPER_METRIC_FUNCS:
            f = n.func.id
            per = None
            if f in pos:
                arg = n.args[pos[f]] if len(n.args) > pos[f] else None
                for kw in n.keywords:
                    if kw.arg == "start":
                        arg = kw.value
                per = arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else dflt[f]
            out.append((f, per))
    return out


def _sensor_interval(d):
    smp = d.get("sampling") or {}
    iv = int(smp.get("interval_s") or 60)
    if (d.get("hardware") or {}).get("transport") == "mqtt":
        try:
            import mqttsub
            meta = mqttsub.info(d["id"]).get("meta")
            rep = meta.get("sampling_interval_s") if isinstance(meta, dict) else None
            iv = int(rep if rep else (smp.get("default_s") or iv))
        except Exception:  # noqa: BLE001
            pass
    return max(1, iv)


class _Graph:
    def __init__(self, sensors):
        self.sensors = {d["id"]: d for d in sensors}
        self.nodes = {}
        self.edges = []
        self._seen = set()
        self.hints = []

    def hint(self, nid, level, code, text):
        self.hints.append({"node": nid, "level": level, "code": code, "text": text})

    def edge(self, a, b):
        if (a, b) not in self._seen:
            self._seen.add((a, b))
            self.edges.append({"from": a, "to": b})

    def missing(self, nid, label):
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, "kind": "missing", "label": label, "ref": label, "hints": 0}
        return nid

    def reading(self, ref):
        nid = "s:" + ref
        if nid in self.nodes:
            return nid
        sid, _, key = ref.partition(".")
        d = self.sensors.get(sid)
        if d is None:
            self.missing(nid, ref)
            self.hint(nid, "error", "missing_sensor", "Sensor '%s' does not exist." % sid)
            return nid
        raw = {r["key"]: r for r in d.get("readings") or []}
        der = {r["key"]: r for r in d.get("derived") or []}
        r = raw.get(key) or der.get(key)
        if r is None:
            self.missing(nid, ref)
            self.hint(nid, "error", "missing_ref", "'%s' has no reading '%s'." % (sid, key))
            return nid
        transport = (d.get("hardware") or {}).get("transport") or ""
        iv = _sensor_interval(d)
        kind = "raw" if key in raw else "derived"
        node = {"id": nid, "kind": kind, "label": r.get("label") or key, "ref": ref, "sensor": sid,
                "sensor_name": d.get("name") or sid, "unit": r.get("unit") or "", "type": r.get("type") or "number",
                "interval_s": iv, "mode": _every(iv), "transport": transport,
                "remote": transport in REMOTE_TRANSPORTS, "enabled": bool(d.get("enabled", True)),
                "used_by": [], "hints": 0}
        self.nodes[nid] = node
        if not node["enabled"]:
            self.hint(nid, "warn", "disabled", "Sensor '%s' is turned off." % sid)
        if kind == "derived":
            code = None
            for it in d.get("derived_items") or []:
                if it.get("key") == key:
                    code = it.get("code")
            if not code:
                code = d.get("derived_py") or ""
            used = []
            for k, _ in derivepy.raw_refs(code):
                if k not in used:
                    used.append(k)
            if d.get("derived_error"):
                self.hint(nid, "error", "derive_error", "Derived code error: %s" % d["derived_error"])
            for k in used or list(raw):
                if k in raw or k not in der:
                    self.edge(self.reading("%s.%s" % (sid, k)), nid)
        return nid

    def page(self, page):
        pid = page["id"]
        metrics = page.get("metrics") or []
        comp = {m["key"]: m for m in metrics if m.get("tier") == "computed"}
        order = [m["key"] for m in rollups.computed_cascade(page)]
        order += [k for k in comp if k not in order]
        for m in metrics:
            if m.get("tier") != "computed" and m.get("source"):
                nid = self.reading(str(m["source"]))
                n = self.nodes[nid]
                n.setdefault("used_by", []).append({"page": pid, "key": m["key"]})
                if self.single and m.get("label") and n["kind"] != "missing":
                    n["label"] = m["label"]
        deps = {}
        for k in order:
            m = comp[k]
            nid = "c:%s.%s" % (pid, k)
            sched = rollups.metric_schedule(m)
            expr = str(m.get("expr") or "")
            self.nodes[nid] = {"id": nid, "kind": "computed", "label": m.get("label") or k, "ref": k, "page": pid,
                               "page_title": page.get("title") or pid, "unit": m.get("unit") or "",
                               "type": m.get("type") or "number", "schedule": sched, "mode": mode_label(sched),
                               "cref": rollups.computed_ref(pid, k), "hints": 0}
            try:
                refs = computepy.validate_expr(expr, computed_keys=set(comp))
            except Exception as e:  # noqa: BLE001
                refs = computepy.expr_refs(expr)
                unknown = [r for r in refs if "." not in r and r not in comp]
                if not unknown:
                    self.hint(nid, "error", "invalid_expr", "Invalid formula: %s" % e)
            deps[k] = refs
        for k in order:
            nid = "c:%s.%s" % (pid, k)
            n = self.nodes[nid]
            m = comp[k]
            inputs = []
            for r in deps[k]:
                if "." in r:
                    src = self.reading(r)
                elif r in comp:
                    src = "c:%s.%s" % (pid, r)
                else:
                    src = self.missing("c:%s.%s" % (pid, r), r)
                    self.hint(src, "error", "missing_ref", "No computed metric '%s' on this dashboard." % r)
                self.edge(src, nid)
                inputs.append(self.nodes[src])
            if _reaches(deps, k, k):
                self.hint(nid, "error", "cycle", "Circular dependency.")
                continue
            self._checks(n, m, inputs)

    def _upstream(self, n, seen=None):
        """Sensor readings reaching n through on-change hops only."""
        seen = set() if seen is None else seen
        out = []
        for e in self.edges:
            if e["to"] != n["id"] or e["from"] in seen:
                continue
            seen.add(e["from"])
            u = self.nodes[e["from"]]
            if u["kind"] in ("raw", "derived"):
                out.append(u)
            elif u["kind"] == "computed" and u["schedule"]["mode"] == "on_change":
                out.extend(self._upstream(u, seen))
        return out

    def _checks(self, n, m, inputs):
        nid, sched = n["id"], n["schedule"]
        live = [i for i in inputs if i["kind"] in ("raw", "derived")]
        comps = [i for i in inputs if i["kind"] == "computed"]
        ivs = [i["interval_s"] for i in live] + [
            rollups.schedule_effective_interval_s({"schedule": i["schedule"]}) or 60 for i in comps]

        if sched["mode"] == "on_change":
            up = self._upstream(n)
            cad = [u["interval_s"] for u in up] + [
                rollups.schedule_effective_interval_s({"schedule": i["schedule"]}) for i in comps
                if i["schedule"]["mode"] != "on_change"]
            n["interval_s"] = min(cad) if cad else 60
            if up:
                n["runs_per_day"] = int(86400 / n["interval_s"])
            # attribute inherited problems to the metric that introduces them
            direct_remote = sorted({i["sensor"] for i in live if i["remote"]})
            mixed_remote = sorted({u["sensor"] for u in up if u["remote"]})
            sources = {u["sensor"] for u in up}
            if direct_remote:
                why = "It runs on every report from each source." if len(sources) > 1 else "Remote reports can drift or arrive late."
                self.hint(nid, "warn", "remote_on_change",
                          "On change with remote input (%s). %s An interval schedule is steadier." % (", ".join(direct_remote), why))
            elif mixed_remote and live and len(sources) > 1:
                self.hint(nid, "warn", "remote_on_change",
                          "On change mixes remote (%s) and other inputs. An interval schedule is steadier." % ", ".join(mixed_remote))
            srciv = {u["sensor"]: u["interval_s"] for u in up}
            if live and len(srciv) > 1:
                fast, slow = min(srciv.values()), max(srciv.values())
                if slow >= 3 * fast:
                    self.hint(nid, "info", "mixed_rates",
                              "Inputs update at different rates (%s vs %s), so most runs reuse a stale value. Consider a schedule."
                              % (_dur(fast), _dur(slow)))
            per = [(f, p) for f, p in _helpers(str(m.get("expr") or "")) if f in PERIOD_HELPERS and p in ("day", "week", "month")]
            if per and up and n["interval_s"] < 600:
                f, p = per[0]
                self.hint(nid, "info", "period_on_change",
                          "%s() covers a whole %s but reruns about %d times a day. A schedule would cost less."
                          % (f, p, int(86400 / n["interval_s"])))
        else:
            n["interval_s"] = rollups.schedule_effective_interval_s(m)
            srciv = [i["interval_s"] for i in live]
            if sched["mode"] == "interval" and srciv and not comps and sched["interval_s"] * 2 <= min(srciv):
                self.hint(nid, "info", "oversampled",
                          "Runs every %s but its inputs only change every %s." % (_dur(sched["interval_s"]), _dur(min(srciv))))

        # Only hint where evaluation can really fail: _eval_computed_at widens max_skew to twice the
        # slowest direct input, so a gap appears only when an on-change relay hides a slow ancestor.
        if sched["mode"] != "on_change" or live:
            skew = max(180, 2 * max(ivs or [60]))
            for i in comps:
                if i["schedule"]["mode"] == "on_change" and i.get("type") != "text" and (i.get("interval_s") or 60) > skew:
                    self.hint(nid, "warn", "stale_input",
                              "'%s' updates about every %s, slower than the %s allowed here, so some runs are skipped."
                              % (i["ref"], _dur(i["interval_s"]), _dur(skew)))


def _reaches(deps, start, target):
    stack, seen = [d for d in deps.get(start, ()) if d in deps], set()
    while stack:
        k = stack.pop()
        if k == target:
            return True
        if k in seen:
            continue
        seen.add(k)
        stack.extend(d for d in deps.get(k, ()) if d in deps)
    return False


def _add_data_state(g, db_path, now):
    """Add last stored timestamps and flag silent inputs with a few index lookups."""
    if not db_path or not os.path.isfile(db_path):
        return
    try:
        import sensorpipe
        sensorpipe.flush_if_buffered(db_path)
        stale = []
        with _db.open_ro(db_path) as conn:
            for n in g.nodes.values():
                if n["kind"] == "missing":
                    continue
                if n["kind"] == "computed":
                    tables, ref = ("computed_readings", "computed_text"), n["cref"]
                else:
                    tables, ref = ("readings", "readings_text"), n["ref"]
                last, text = None, False
                for t in tables:
                    r = conn.execute("SELECT ts FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % t, (ref,)).fetchone()
                    if r and r[0] is not None and (last is None or r[0] > last):
                        last, text = int(r[0]), t.endswith("text")
                n["last_ts"] = last
                if n["kind"] != "computed" and n.get("enabled") and last is not None and not text:
                    limit = max(600, 5 * n["interval_s"])
                    d = g.sensors[n["sensor"]]
                    limit = max(limit, 2 * int((d.get("sampling") or {}).get("timeout_s") or 0))
                    if now - last > limit:
                        stale.append((n, now - last))
            newest = {}
            for n, age in stale:
                newest[n["sensor"]] = min(age, newest.get(n["sensor"], age))
            for n, age in stale:
                g.hint(n["id"], "warn", "no_recent_data", "No data from '%s' for %s." % (n["sensor"], _dur(newest[n["sensor"]])))
    except sqlite3.Error:
        pass


def build(page_list, sensors=None, db_path=None, now=None):
    g = _Graph(drivers.effective_all() if sensors is None else sensors)
    g.single = len(page_list) == 1
    for p in page_list:
        g.page(p)
    if db_path:
        _add_data_state(g, db_path, int(now if now is not None else time.time()))
    seen, hints = set(), []
    for h in g.hints:
        sig = (h["node"], h["text"])
        if sig in seen:
            continue
        seen.add(sig)
        n = g.nodes[h["node"]]
        n["hints"] += 1
        rank = {"error": 0, "warn": 1, "info": 2}
        if rank[h["level"]] < rank.get(n.get("level"), 9):
            n["level"] = h["level"]
        hints.append(h)
    hints.sort(key=lambda h: {"error": 0, "warn": 1, "info": 2}[h["level"]])
    # depth = longest path from a source (bounded for cycles)
    depth = {k: 0 for k in g.nodes}
    for _ in range(min(len(g.nodes), 32)):
        changed = False
        for e in g.edges:
            v = depth[e["from"]] + 1
            if v > depth[e["to"]] and v < 32:
                depth[e["to"]] = v
                changed = True
        if not changed:
            break
    for k, n in g.nodes.items():
        n["depth"] = depth[k]
        n.pop("cref", None)
        if "runs_per_day" not in n and n["kind"] == "computed" and n["schedule"]["mode"] == "daily":
            n["runs_per_day"] = len(n["schedule"]["times"])
        elif "runs_per_day" not in n and n["kind"] == "computed" and n.get("interval_s") and n["schedule"]["mode"] == "interval":
            n["runs_per_day"] = int(86400 / n["interval_s"])
    return {"ok": True, "nodes": list(g.nodes.values()), "edges": g.edges, "hints": hints}
