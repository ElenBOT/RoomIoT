"""t92u: HTTP routes for the manifest-driven sensors (the Sensors page).

GET  /hub/drivers                    every driver: manifest + effective prefs + live pool doc + sensord runtime + status
GET  /hub/drivers/<id>               one of them
PUT  /hub/drivers/<id>/prefs         {name?, sampling?: {interval_s}, enabled?, derived_py?: "def derive(raw): ..." | null}
                                     → stored in data/sensor_prefs.json; sensord picks up interval / enabled at once
POST /hub/drivers/<id>/preview       {code} → run def derive(raw) on the LIVE raw reading → {raw, result}
                                     (/dev/shm/sensor_ctx/<id>.json); nothing is saved
POST /hub/drivers/<id>/test-read     ask sensord for one acquire now (its min interval applies)

No C is compiled from here; derive(raw) is checked and run by derivepy.py (restricted Python).
Connection settings are stored in data/sensor_prefs.json and passed to plugins at startup;
the plugin and raw readings are defined by drivers/<id>/manifest.json (see docs/driver-guide.md).
"""
import os
import time
import events as _events
import urllib.parse

import drivers
import hardware
import derivepy
import sensorbuild as SB


def _pipe():
    import sensorpipe
    return sensorpipe.active_pipe()


def _runtime_by_id():
    st = SB.sensord_cmd("status")
    return st, {x.get("id"): x for x in (st.get("sensors") or [])}


def hardware_view(eff, effs=None):
    m = eff["manifest"]
    return {"hardware": eff["hardware"], "hardware_defaults": hardware.defaults(m),
            "hardware_schema": hardware.schema(m),
            "protocols": hardware.protocols_view(m), "protocol_order": list(hardware.PROTOCOL_ORDER),
            "supported_transports": hardware.supported_transports(m), "driver_transport": hardware.driver_transport(m),
            "pins": eff["pins"], "pins_defaults": eff["manifest"].get("pins") or [],
            "warnings": hardware.warnings(eff, effs if effs is not None else drivers.effective_all())}


def connection_status(eff, base, live, runtime, sensord_running):
    """Combine the daemon's current attempt with the latest context document."""
    st = dict(base)
    if not eff["enabled"]:
        st.update(status="disabled", reason="disabled")
        st.pop("sensor_error", None)
        return st

    def disconnected(message, reason="sensor_error"):
        st.update(status="disconnected", reason=reason, sensor_error=str(message)[:300])
        return st

    if (eff.get("hardware") or {}).get("transport") == "mqtt":
        # MQTT instances are written by roomiot/mqttsub.py (event driven + offline timeout watcher)
        live = live or {}
        if not live:
            st.update(status="waiting", reason="waiting_for_message")
            st.pop("sensor_error", None)
            return st
        if live.get("status") == "waiting":
            st.update(status="waiting", reason="waiting_for_message")
            st.pop("sensor_error", None)
            return st
        if live.get("status") in ("error", "disconnected") or live.get("error"):
            return disconnected(live.get("error") or "Sensor reported an error", "mqtt_timeout")
        if live.get("status") == "ready":
            st.update(status="working", reason="fresh")
            st.pop("sensor_error", None)
            return st
        return disconnected("No reading received from the sensor")
    if sensord_running is False:
        return disconnected("sensord is not running", "service_unreachable")
    rt = runtime or {}
    state = rt.get("state")
    rc = rt.get("last_rc")
    live = live or {}
    negative = isinstance(rc, (int, float)) and not isinstance(rc, bool) and rc < 0
    if state == "error" or negative:
        msg = rt.get("last_msg")
        if not msg or msg == "ok":
            msg = live.get("error")
        if not msg:
            msg = "Sensor returned error code %s" % rc if negative else "Sensor plugin failed"
        return disconnected(msg)
    if rt and (state in ("starting", "warming") or (state == "ready" and rt.get("acquired") is False)):
        st.update(status="starting", reason="first_reading_pending")
        st.pop("sensor_error", None)
        return st
    if live.get("status") in ("error", "disconnected") or live.get("error"):
        return disconnected(live.get("error") or "Sensor reported an error")
    if rt and state == "off":
        return disconnected("Sensor plugin is not running")
    if sensord_running is True and runtime is None:
        return disconnected("Sensor is not running in sensord")
    if st.get("status") == "disconnected" and not st.get("sensor_error"):
        if st.get("reason") == "stale":
            st["sensor_error"] = "No recent reading (%s s since the last sample)" % st.get("age_s")
        elif st.get("reason") == "service_unreachable":
            st["sensor_error"] = "Sensor service is unreachable"
        else:
            st["sensor_error"] = "No reading received from the sensor"
    return st


def last_interval_from_history(eff):
    """Seconds between the last two stored samples of this sensor's first raw reading (1 decimal), or None."""
    import sqlite3
    import db as _db
    p = _pipe()
    path = p.history_path if p is not None else None
    if not path or not os.path.exists(path) or not eff.get("readings"):
        return None
    ref = "%s.%s" % (eff["id"], eff["readings"][0]["key"])
    import sensorpipe
    sensorpipe.flush_if_buffered(path)
    try:
        with _db.open_ro(path, timeout=5) as db:
            rows = db.execute("SELECT ts FROM readings WHERE ref = ? ORDER BY ts DESC LIMIT 2", (ref,)).fetchall()
    except sqlite3.Error:
        return None
    if len(rows) < 2 or rows[0][0] <= rows[1][0]:
        return None
    return round(float(rows[0][0] - rows[1][0]), 1)


def sampling_view(eff, doc):
    """Unified 3. Sampling info: interval (editable or reported by the node), offline timeout, last interval."""
    import mqttsub
    hw = eff.get("hardware") or {}
    mqtt = hw.get("transport") == "mqtt"
    smp = eff["sampling"]
    li = None
    if doc and isinstance(doc.get("last_interval_s"), (int, float)) and not isinstance(doc.get("last_interval_s"), bool):
        li = doc.get("last_interval_s")
    if li is None and mqtt:
        li = mqttsub.last_interval(eff["id"])
    if li is None:
        li = last_interval_from_history(eff)
    out = {"transport": hw.get("transport"), "mqtt": mqtt, "last_interval_s": li}
    if mqtt:
        meta = (doc or {}).get("meta") if (doc or {}).get("source") == "mqtt" else None
        if not isinstance(meta, dict):
            meta = mqttsub.info(eff["id"]).get("meta")
        rep = meta.get("sampling_interval_s") if isinstance(meta, dict) else None
        out.update(interval_s=rep if rep is not None else smp["default_s"],
                   interval_source="node" if rep is not None else "driver_default",
                   interval_editable=False, timeout_s=mqttsub.timeout_of(eff), timeout_editable=True,
                   topic=mqttsub.topic_of(eff), meta=meta if isinstance(meta, dict) else None,
                   broker_connected=mqttsub.info(eff["id"]).get("broker_connected"))
    else:
        iv = smp["interval_s"]
        out.update(interval_s=iv, interval_source="setting", interval_editable=True,
                   timeout_s=3 * int(iv), timeout_editable=False, timeout_rule="3 × interval")
    return out


def view(eff, runtime=None, sensord_running=None, now=None):
    now = now or time.time()
    import hubinfo
    sid = eff["id"]
    m = eff["manifest"]
    p = _pipe()
    doc = None
    if p is not None:
        doc = p.raw_doc(sid)
    else:
        from sensorpipe import read_docs
        doc = read_docs().get(sid)
    computed = {}
    if p is not None:
        with p.lock:
            for k in [r["key"] for r in eff["readings"]] + [d["key"] for d in eff["derived"]]:
                c = p.cache.get("%s.%s" % (sid, k))
                if c is not None:
                    computed[k] = {"value": c.get("value") if c.get("text") is None else c.get("text"),
                                   "ts": c.get("ts"), "error": c.get("error"), "type": "text" if c.get("text") is not None else "number"}
    live = None
    if doc:
        ts = doc.get("ts")
        live = {"ts": ts, "age_s": max(0, int(now - float(ts))) if ts else None, "status": doc.get("status"),
                "seq": doc.get("seq"), "error": doc.get("error") or None, "values": doc.get("values") or {},
                "raw": doc.get("raw"), "pool_file": os.path.join(SB.ctx_dir(), sid + ".json")}
    st = connection_status(eff, hubinfo.sensor_status(sid, now), live, runtime, sensord_running)
    status = st.get("status")
    b = SB.build_status(eff.get("driver_id") or sid)
    out = {k: eff[k] for k in ("id", "name", "model", "vendor", "category", "color", "sampling", "enabled", "description", "order", "readings",
                                "derived", "derived_items", "derived_py", "derived_py_default", "derived_sig",
                                "derived_source", "derived_error", "depends_on", "driver_id")}
    try:
        out["derived_items_default"] = [{"key": it["key"], "label": it["label"], "unit": it["unit"], "code": it["code"]}
                                        for it in drivers.derived_items_of(eff["id"], {}, eff["derived_py_default"], m)]
    except Exception:  # noqa: BLE001
        out["derived_items_default"] = []
    out.update(manifest=m, live=live, computed=computed, status=status, status_detail=st,
               sampling_info=sampling_view(eff, doc),
               runtime=runtime, sensord_running=sensord_running,
               build={"current": b.get("current"), "log_tail": (b.get("log_tail") or [])[-12:]},
               plugin_c=m["driver"]["plugin_c"], plugin_exists=os.path.isfile(drivers.plugin_path(m)),
               transport=(eff.get("hardware") or {}).get("transport"),
               prefs=eff["prefs"],
               api={"prefs": "/hub/drivers/%s/prefs" % sid, "preview": "/hub/drivers/%s/preview" % sid,
                    "readings": "/hub/drivers/%s/series" % sid})
    return out


def payload(sid=None):
    import pages as _pages
    st, rt = _runtime_by_id()
    effs = drivers.effective_all()
    st_stats = _pages.storage_stats()
    users = {}
    for e in effs:
        for dep in e["depends_on"]:
            users.setdefault(dep, []).append(e["id"])
    now = time.time()
    views = []
    for e in effs:
        if sid and e["id"] != sid:
            continue
        v = view(e, rt.get(e["id"]), bool(st.get("running")), now)
        v.update(hardware_view(e, effs))
        v["used_by"] = users.get(e["id"], [])
        v["storage"] = _pages.sensor_storage_estimate(e, st=st_stats)
        views.append(v)
    return {"ok": True, "now": int(now), "drivers": views, "functions": derivepy.help_list(),
            "available_i2c_buses": hardware.available_i2c(),
            "sensord": {"running": bool(st.get("running")), "pid": st.get("pid"), "ctx_dir": SB.ctx_dir()},
            "guide": "docs/driver-guide.md", "warnings": drivers.manifests()[1]}


def _emit_config(detail=None):
    try:
        _events.BUS.publish('config', {'scope': 'drivers', 'detail': detail})
    except Exception:
        pass


def _apply_sensord():
    _emit_config('sensord')
    import sensordapi
    return sensordapi.reload_sensord()


def pool_payload():
    pool, warns = drivers.driver_pool()
    return {"ok": True, "pool": pool, "warnings": warns,
            "instances": sorted(drivers.instance_drivers()),
            "id_rule": "^[A-Za-z_][A-Za-z0-9_]*$ (max 39)"}


def handle(h, path, m):
    """/hub/drivers… → True when handled."""
    if path.rstrip("/") == "/hub/driver-pool":
        if m in ("GET", "HEAD"):
            return h._j(200, pool_payload())
        return h._j(405, {"ok": False, "error": "GET"})
    parts = [p for p in path.split("/") if p][2:]      # after /hub/drivers
    try:
        if not parts:
            if m in ("GET", "HEAD"):
                return h._j(200, payload())
            if m == "POST":
                # create a sensor instance from a pool driver: {driver_id, id, name?, color?}; starts powered off
                body = h._body(16 * 1024)
                eff, restored = drivers.create_instance(body)
                try:
                    import sensordapi
                    sensordapi.build_drivers(lambda *_: None)
                except Exception:  # noqa: BLE001
                    pass
                r = _apply_sensord()
                j = payload(eff["id"])
                return h._j(201, dict(j, ok=True, created=eff["id"], restored=bool(restored), driver=j["drivers"][0] if j["drivers"] else None, sensord=r))
            return h._j(405, {"ok": False, "error": "GET or POST"})
        if parts == ["order"]:
            if m != "PUT":
                return h._j(405, {"ok": False, "error": "PUT"})
            body = h._body(16 * 1024)
            order = body.get("order") if isinstance(body, dict) else None
            drivers.set_order(order)
            return h._j(200, payload())
        sid = parts[0]
        if not drivers.INSTANCE_RE.match(sid) or drivers.effective(sid) is None:
            return h._j(404, {"ok": False, "error": "no sensor '%s'" % sid})
        sub = parts[1] if len(parts) > 1 else None
        if len(parts) > 2:
            return h._j(404, {"ok": False, "error": "not found"})
        if sub is None:
            if m in ("GET", "HEAD"):
                j = payload(sid)
                return h._j(200, dict(j, driver=j["drivers"][0]))
            return h._j(405, {"ok": False, "error": "GET"})
        if sub == "remove":
            # recoverable removal of the sensor instance only; drivers/<driver_id>/ stays in the Driver Pool
            if m != "POST":
                return h._j(405, {"ok": False, "error": "POST"})
            archived = drivers.remove_driver(sid)
            r = _apply_sensord()          # sensord re-reads its config: the removed plugin is stopped
            pass
            return h._j(200, {"ok": True, "removed": sid, "archived": archived, "sensord": r,
                              "note": "readings history kept; the driver stays in the driver pool; adding the same Sensor ID again restores its settings"})
        if sub == "prefs":
            if m in ("GET", "HEAD"):
                e = drivers.effective(sid)
                return h._j(200, dict(hardware_view(e), ok=True, prefs=e["prefs"], effective={k: e[k] for k in ("name", "sampling", "enabled", "hardware", "derived", "derived_py", "derived_source", "derived_error")}))
            if m != "PUT":
                return h._j(405, {"ok": False, "error": "GET or PUT"})
            body = h._body(32 * 1024)
            if isinstance(body, dict) and body.get("enabled") is False:
                deps = [e["id"] for e in drivers.effective_all() if e["enabled"] and sid in e["depends_on"] and e["id"] != sid]
                if deps:
                    return h._j(400, {"ok": False, "field": "enabled",
                                      "error": "%s depends on %s (it reads %s from the shared pool) - disable %s first" %
                                      (", ".join(deps), sid, sid, ", ".join(deps))})
            new_id = None
            if isinstance(body, dict) and "id" in body:
                # Sensor ID rename from Manage sensors "1. General" (may come with other changes)
                new_id = body.get("id")
                body = {k: v for k, v in body.items() if k != "id"}
                if not isinstance(new_id, str) or not drivers.INSTANCE_RE.match(new_id.strip()):
                    return h._j(400, {"ok": False, "field": "id",
                                      "error": "Sensor ID: letters, digits and _ only; it must start with a letter or _ (max 39)"})
                new_id = new_id.strip()
                if new_id != sid and new_id in drivers.instance_drivers():
                    return h._j(400, {"ok": False, "field": "id", "error": "sensor id '%s' already exists" % new_id})
                if new_id == sid:
                    new_id = None
            if isinstance(body, dict):
                hw = body.get("hardware")
                legacy_only = isinstance(hw, dict) and set(hw) == {"wiring_note"}
                changes_connection = ("hardware" in body and not legacy_only) or "pins" in body
                if changes_connection and drivers.effective(sid)["enabled"]:
                    return h._j(409, {"ok": False, "field": "hardware" if "hardware" in body else "pins",
                                      "error": "Turn off the sensor before editing communication settings."})
            if body or new_id is None:
                e = drivers.update_prefs(sid, body)
            renamed_from = None
            if new_id is not None:
                drivers.rename_instance(sid, new_id)
                renamed_from, sid = sid, new_id
                try:
                    import sensordapi
                    sensordapi.build_drivers(lambda *_: None)
                except Exception:  # noqa: BLE001
                    pass
            e = drivers.effective(sid)
            r = _apply_sensord() if (renamed_from or "sampling" in body or "enabled" in body or "hardware" in body) else {}

            if renamed_from:
                drivers.finish_history_sweep()
            return h._j(200, dict(hardware_view(e), **{"ok": True, "effective": {k: e[k] for k in ("name", "sampling", "enabled", "hardware", "derived", "derived_py", "derived_source", "derived_error")},
                              "sensord": r, "renamed_from": renamed_from, "id": sid,
                              "note": "derive(raw) runs from the next sample on" if "derived_py" in body else None}))
        if sub == "preview":
            if m != "POST":
                return h._j(405, {"ok": False, "error": "POST"})
            body = h._body(16 * 1024)
            if not isinstance(body, dict) or not isinstance(body.get("code"), str):
                return h._j(400, {"ok": False, "error": "body must be {\"code\": \"def derive(raw): ...\"}", "field": "derived_py"})
            from sensorpipe import read_docs
            doc = read_docs().get(sid) or {}
            raw = {} if doc.get("status") == "error" else (doc.get("values") or {})
            r = drivers.preview(sid, body["code"], raw)
            r.update(sample_ts=doc.get("ts"), sample_status=doc.get("status"),
                     pool_file=os.path.join(SB.ctx_dir(), sid + ".json"))
            return h._j(200 if r["ok"] else 400, r)
        if sub == "validate-derive":
            # t116u: validate ONE derived reading's def derive(raw) on the CURRENT live raw values
            if m != "POST":
                return h._j(405, {"ok": False, "error": "POST"})
            body = h._body(16 * 1024)
            if not isinstance(body, dict) or not isinstance(body.get("code"), str):
                return h._j(400, {"ok": False, "error": "body must be {\"code\": \"def derive(raw): ...\", \"key\": \"...\"}"})
            eff = drivers.effective(sid)
            rk = [r["key"] for r in eff["readings"]]
            dk = [d["key"] for d in eff["derived"]]
            key = str(body.get("key") or "").strip() or "derived"
            from sensorpipe import read_docs
            doc = read_docs().get(sid) or {}
            vals = {} if doc.get("status") == "error" else (doc.get("values") or {})
            raw = drivers.raw_values(rk, vals)
            base = {"raw": raw, "raw_keys": rk, "key": key, "sample_ts": doc.get("ts"), "sample_status": doc.get("status"),
                    "pool_file": os.path.join(SB.ctx_dir(), sid + ".json")}
            if not derivepy.READING_ID_RE.match(key):
                return h._j(400, dict(base, ok=False, field="key", lineno=None,
                                      error="Reading ID '%s': letters, digits and _ only; cannot start with a digit" % key))
            if key in rk:
                return h._j(400, dict(base, ok=False, field="key", lineno=None,
                                      error="Reading ID '%s' is a raw reading of this sensor - pick another name" % key))
            try:
                val = derivepy.run_reading(body["code"], raw, rk, key, dk)
            except derivepy.DeriveError as e:
                return h._j(400, dict(base, ok=False, error=str(e), lineno=e.line, offset=getattr(e, "offset", None),
                                      field="derived_items"))
            if isinstance(val, bool):
                fmt = "True" if val else "False"
            elif val is None:
                fmt = "None"
            elif isinstance(val, str):
                fmt = repr(val)
            else:
                fmt = str(val)
            return h._j(200, dict(base, ok=True, result=val, formatted_result=fmt,
                                  type="bool" if isinstance(val, bool) else "text" if isinstance(val, str) else "none" if val is None else "number"))
        if sub == "series":
            if m not in ("GET", "HEAD"):
                return h._j(405, {"ok": False, "error": "GET"})
            import sqlite3
            import db as _db
            import sensorpipe
            eff = drivers.effective(sid)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
            now = int(time.time())
            frm = int(float((q.get("from") or [str(now - 86400)])[0]))
            to = min(int(float((q.get("to") or [str(now)])[0])), now + 86400)
            step = max(1, int(float((q.get("step") or [str(eff["sampling"]["interval_s"])])[0])))
            keys = [r["key"] for r in eff["readings"]] + [dv["key"] for dv in eff["derived"]]
            refs = ["%s.%s" % (sid, k) for k in keys]
            p = _pipe()
            db_path = p.history_path if p is not None else os.path.join(SB._data(), "history.db")
            sensorpipe.flush_if_buffered(db_path)
            buckets = {}
            if os.path.exists(db_path) and refs:
                ph = ",".join("?" for _ in refs)
                try:
                    with _db.open_ro(db_path, timeout=5) as db:
                        for b, ref, avg in db.execute(
                            "SELECT (ts / ?) * ? AS b, ref, AVG(value) FROM readings "
                            "WHERE ref IN (%s) AND ts BETWEEN ? AND ? GROUP BY b, ref ORDER BY b" % ph,
                            (step, step, *refs, frm, to),
                        ):
                            buckets.setdefault(int(b), {})[ref.split(".", 1)[1]] = avg
                        for b, ref, txt in db.execute(
                            "SELECT (ts / ?) * ? AS b, ref, text FROM readings_text "
                            "WHERE ref IN (%s) AND ts BETWEEN ? AND ? ORDER BY ts" % ph,
                            (step, step, *refs, frm, to),
                        ):
                            buckets.setdefault(int(b), {})[ref.split(".", 1)[1]] = txt
                except sqlite3.OperationalError:
                    pass
            rows = [[t] + [buckets[t].get(k) for k in keys] for t in sorted(buckets)]
            return h._j(200, {"ok": True, "id": sid, "keys": keys, "rows": rows,
                              "step": step, "from": frm, "to": to, "source": "sensord"})
        if sub == "export":
            if m not in ("GET", "HEAD"):
                return h._j(405, {"ok": False, "error": "GET"})
            import pages as _pages
            q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
            eff = drivers.effective(sid)
            frm = int(float(q["from"][0])) if q.get("from") else None
            to = int(float(q["to"][0])) if q.get("to") else None
            keys = [k.strip() for k in (q.get("keys") or [""])[0].split(",") if k.strip()] or None
            fmt = ((q.get("format") or ["csv"])[0] or "csv").lower()
            align = ((q.get("align") or ["raw"])[0] or "raw").lower()
            if align not in _pages.EXPORT_ALIGNS:
                return h._j(400, {"ok": False, "error": "align must be one of: raw, 1m, 5m, 1h"})
            if fmt == "txt":
                data = _pages.export_sensor_txt(eff, frm=frm, to=to, keys=keys, align=align)
                ctype = "text/plain; charset=utf-8"
                ext = "txt"
            else:
                data = _pages.export_sensor_csv(eff, frm=frm, to=to, keys=keys, align=align)
                ctype = "text/csv; charset=utf-8"
                ext = "csv"
            align_sfx = "" if align == "raw" else ("-" + align)
            fn = "%s_export%s.%s" % (sid, align_sfx, ext)
            return h._send(200, data, ctype, {"Content-Disposition": 'attachment; filename="%s"' % fn})
        if sub == "test-read":
            if m != "POST":
                return h._j(405, {"ok": False, "error": "POST"})
            import sensordapi
            if sensordapi.proxied(h):
                return h._j(403, {"ok": False, "error": "only answered on the port directly"})
            return h._j(200, SB.sensord_cmd("acquire %s" % sid))
        return h._j(404, {"ok": False, "error": "not found"})
    except drivers.DriverError as e:
        return h._j(400, dict(e.as_dict(), line=getattr(e, "line", None)))
    except ValueError as e:
        return h._j(400, {"ok": False, "error": str(e)[:300]})
