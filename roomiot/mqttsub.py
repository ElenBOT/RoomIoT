"""Event-driven MQTT subscriber for RoomIoT sensor instances with transport "mqtt".

Remote nodes (an MCU, or another board such as op0-dht) publish to the local Mosquitto broker:

  <topic>        data, flat JSON with the driver readings keys, e.g. {"temp": 21.7, "hum": 47.0}
                 (optional "ts": unix seconds; otherwise the arrival time is used)
  <topic>/availability  optional LWT status ("online" / "offline", retained) for instant offline detection
  <topic>/meta   retained descriptor sent by the node when it starts, e.g.
                 {"schema_version": 1, "sensor_id": "dht11", "model": "DHT11", "node": "op0-dht",
                  "sampling_interval_s": 60, "readings": ["temp", "hum"]}

<topic> defaults to roomiot/sensors/<sensor_id> and can be changed per instance (hardware.topic).

For every enabled MQTT instance this module writes /run/sensor_ctx/<sensor_id>.json in the same
schema sensord uses, so the existing pipe (derived readings, history.db, rollups) picks the sample
up unchanged. sensord itself does not start a polling plugin for MQTT instances.
After an instance is enabled (service start, or turned off and on again) it is Waiting until the
first telemetry packet arrives; if none arrives within its offline timeout it becomes Disconnected.
A watcher marks an instance Disconnected when no message arrived within its offline timeout
(sampling.timeout_s, default max(180, 3 x interval)). Turned-off instances ignore messages.
"""
import json
import math
import os
import socket
import threading
import time

import mqtt311
import sensorbuild

BROKER_HOST = os.environ.get("ROOMIOT_MQTT_HOST", "127.0.0.1")
BROKER_PORT = int(os.environ.get("ROOMIOT_MQTT_PORT", "1883"))
WATCH_S = 5.0
RELOAD_S = 2.0
TIMEOUT_MIN, TIMEOUT_MAX = 5, 86400

_lock = threading.RLock()
_state = {}          # sid -> dict(last_ts, last_interval_s, seq, meta, topic, timeout_s, enabled, keys, written)
_status = {"connected": False, "error": None, "since": None, "messages": 0}
_thread = None
_stop = threading.Event()
_wake = threading.Event()
_log = lambda m: None


def default_topic(sid):
    return "roomiot/sensors/%s" % sid


def default_timeout(interval_s):
    try:
        iv = int(interval_s)
    except (TypeError, ValueError):
        iv = 60
    return max(180, 3 * iv)


def topic_of(eff):
    t = (eff.get("hardware") or {}).get("topic")
    return t if isinstance(t, str) and t.strip() else default_topic(eff["id"])


def is_mqtt(eff):
    return (eff.get("hardware") or {}).get("transport") == "mqtt"


def timeout_of(eff):
    t = (eff.get("sampling") or {}).get("timeout_s")
    if isinstance(t, int) and not isinstance(t, bool) and TIMEOUT_MIN <= t <= TIMEOUT_MAX:
        return t
    return default_timeout((eff.get("sampling") or {}).get("interval_s"))


def _instances():
    import drivers
    out = []
    for e in drivers.effective_all():
        if is_mqtt(e):
            out.append(e)
    return out


# ------------------------------------------------------------------ ctx files
def _ctx_path(sid):
    return os.path.join(sensorbuild.ctx_dir(), sid + ".json")


def _read_ctx(sid):
    try:
        with open(_ctx_path(sid)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_ctx(doc):
    p = _ctx_path(doc["id"])
    tmp = os.path.join(os.path.dirname(p), ".%s.mqtt.tmp" % doc["id"])
    with open(tmp, "w") as f:
        f.write(json.dumps(doc, separators=(",", ":")) + "\n")
    os.replace(tmp, p)


def _fmt_num(v):
    return int(v) if float(v).is_integer() else v


def _doc(sid, st, ts, status, values, error, raw=""):
    d = {"id": sid, "ts": round(float(ts), 3), "seq": st.get("seq", 0), "status": status,
         "values": values, "raw": raw[:160], "error": error or ""}
    d["last_interval_s"] = st.get("last_interval_s")
    if st.get("meta") is not None:
        d["meta"] = st["meta"]
    d["source"] = "mqtt"
    return d


def _mark_disconnected(sid, st, reason):
    old = _read_ctx(sid) or {}
    ts = st.get("last_ts") or old.get("ts") or time.time()
    doc = _doc(sid, st, ts, "error", {}, reason, old.get("raw") or "")
    if old.get("status") == "error" and old.get("error") == reason and old.get("meta") == doc.get("meta") \
            and old.get("source") == "mqtt":
        return
    _write_ctx(doc)


def _mark_waiting(sid, st):
    """Enabled, but no telemetry packet since enabled_since: status "waiting" (never stale "ready")."""
    old = _read_ctx(sid) or {}
    since = st.get("enabled_since") or time.time()
    ts = old.get("ts") or since
    doc = _doc(sid, st, ts, "waiting", old.get("values") or {}, "", old.get("raw") or "")
    doc["enabled_since"] = round(float(since), 3)
    if old.get("status") == "waiting" and old.get("enabled_since") == doc["enabled_since"]             and old.get("meta") == doc.get("meta") and old.get("source") == "mqtt":
        return
    _write_ctx(doc)


def _begin_waiting(sid, st, now):
    """Instance became enabled: restart the waiting timer and drop pre-enable receive state."""
    st["enabled_since"] = now
    st["awaiting"] = True
    st["last_rx"] = None
    st["last_ts"] = None
    st["bad"] = False
    st["lwt_offline"] = False
    _mark_waiting(sid, st)


# ------------------------------------------------------------------ messages
def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def _clean_meta(j, now):
    keep = {}
    for k in ("schema_version", "sensor_id", "driver_id", "model", "name", "transport", "node", "firmware"):
        v = j.get(k)
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            keep[k] = v if not isinstance(v, str) else v[:80]
    iv = _num(j.get("sampling_interval_s"))
    if iv is not None and 0 < iv <= 86400:
        keep["sampling_interval_s"] = _fmt_num(iv)
    rd = j.get("readings")
    if isinstance(rd, list):
        keep["readings"] = [x[:24] for x in rd if isinstance(x, str)][:32]
    keep["received_at"] = round(now, 3)
    return keep


def on_message(topic, payload, now=None):
    """Handle one PUBLISH from the broker. Returns the sensor id it was applied to, or None."""
    now = now or time.time()
    with _lock:
        targets = [(sid, st) for sid, st in _state.items()
                   if topic == st["topic"] or topic == st["topic"] + "/meta"
                   or topic == st["topic"] + "/availability"]
        applied = None
        for sid, st in targets:
            if not st["enabled"]:
                continue
            try:
                j = json.loads(payload.decode("utf-8") if isinstance(payload, bytes) else payload)
            except (ValueError, UnicodeDecodeError):
                j = None
            if topic.endswith("/availability") and topic == st["topic"] + "/availability":
                raw_av = (payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload)).strip()
                av_state = ""
                if isinstance(j, dict):
                    av_state = str(j.get("state") or j.get("status") or "").strip().lower()
                else:
                    av_state = raw_av.lower()
                if av_state == "offline":
                    st["lwt_offline"] = True
                    st["awaiting"] = False
                    _mark_disconnected(sid, st, "Node reported offline (LWT on %s/availability)" % st["topic"])
                    applied = sid
                elif av_state == "online":
                    was_lwt = st.get("lwt_offline")
                    st["lwt_offline"] = False
                    if was_lwt:
                        _begin_waiting(sid, st, now)
                    applied = sid
                continue
            if topic.endswith("/meta") and topic == st["topic"] + "/meta":
                if not isinstance(j, dict):
                    if payload in (b"", ""):
                        st["meta"] = None       # retained descriptor cleared
                    continue
                st["meta"] = _clean_meta(j, now)
                cur = _read_ctx(sid)
                if cur and cur.get("source") == "mqtt":
                    cur["meta"] = st["meta"]
                    _write_ctx(cur)
                elif st.get("awaiting"):
                    _mark_waiting(sid, st)
                elif not cur:
                    _mark_disconnected(sid, st, "No MQTT message on %s yet" % st["topic"])
                applied = sid
                continue
            if not isinstance(j, dict):
                _mark_disconnected(sid, st, "MQTT payload on %s is not a JSON object" % st["topic"])
                st["bad"] = True
                applied = sid
                continue
            values = {}
            for k in st["keys"]:
                v = _num(j.get(k))
                if v is not None:
                    values[k] = v
            if not values:
                _mark_disconnected(sid, st, "MQTT payload on %s has none of the readings %s" % (st["topic"], ", ".join(st["keys"])))
                applied = sid
                continue
            ts = _num(j.get("ts"))
            ts = float(ts) if ts is not None and ts > 0 else now
            since = st.get("enabled_since")
            if st.get("awaiting") and since is not None and ts < since:
                continue        # packet stamped before this enable: stale, keep waiting
            st["awaiting"] = False
            st["lwt_offline"] = False
            prev = st.get("last_ts")
            if prev is not None and ts > prev:
                st["last_interval_s"] = round(ts - prev, 1)
            st["last_ts"] = max(ts, prev) if prev is not None else ts
            st["last_rx"] = now
            st["seq"] = st.get("seq", 0) + 1
            _write_ctx(_doc(sid, st, ts, "ready", values, "", json.dumps(j, separators=(",", ":"))))
            applied = sid
        if applied:
            _status["messages"] += 1
        return applied


# ------------------------------------------------------------------ configuration
def reload_config():
    """Re-read sensor instances; returns (subscribe, unsubscribe) topic lists."""
    inst = _instances()
    sub, unsub = [], []
    with _lock:
        seen = set()
        for e in inst:
            sid = e["id"]
            seen.add(sid)
            st = _state.setdefault(sid, {"seq": 0, "last_ts": None, "last_interval_s": None, "meta": None})
            topic = topic_of(e)
            was_enabled = st.get("enabled")
            if st.get("topic") and st["topic"] != topic:
                st.update(last_ts=None, last_interval_s=None, meta=None, topic_changed=True)
            st.update(topic=topic, enabled=bool(e["enabled"]), timeout_s=timeout_of(e),
                      keys=[r["key"] for r in e["readings"]], started=st.get("started") or time.time())
            if st["enabled"] and not was_enabled:
                # service start (was_enabled None) or turned off -> on: wait for a fresh packet
                st["enabled_at"] = time.time()
                _begin_waiting(sid, st, st["enabled_at"])
            elif st["enabled"] and st.get("topic_changed"):
                _begin_waiting(sid, st, time.time())
            st.pop("topic_changed", None)
        for sid in list(_state):
            if sid not in seen:
                _state.pop(sid, None)
        want = set()
        for st in _state.values():
            if st["enabled"]:
                want.add(st["topic"])
                want.add(st["topic"] + "/meta")
                want.add(st["topic"] + "/availability")
        cur = _status.setdefault("subs", set())
        sub, unsub = sorted(want - cur), sorted(cur - want)
        _status["subs"] = want
    return sub, unsub


def check_timeouts(now=None):
    now = now or time.time()
    with _lock:
        for sid, st in _state.items():
            if not st.get("enabled"):
                continue
            if st.get("lwt_offline"):
                continue
            tmo = st.get("timeout_s", 180)
            if st.get("awaiting"):
                since = st.get("enabled_since") or now
                if now - since >= tmo:
                    st["awaiting"] = False
                    _mark_disconnected(sid, st, "No MQTT message on %s within %d s after enabling (timeout %d s)"
                                       % (st["topic"], int(now - since), tmo))
                else:
                    _mark_waiting(sid, st)
                continue
            last = st.get("last_rx")
            if last is None:
                _mark_disconnected(sid, st, "No MQTT message on %s yet" % st["topic"])
            elif now - last > tmo:
                _mark_disconnected(sid, st, "No MQTT message for %d s (timeout %d s)" % (int(now - last), tmo))


def rename_state(old_id, new_id):
    """Sensor ID renamed: carry the node's runtime state (meta, last interval) over to the new id."""
    with _lock:
        st = _state.pop(old_id, None)
        if st is not None:
            _state[new_id] = st


def notify():
    """Prefs changed: re-evaluate subscriptions soon."""
    _wake.set()


def info(sid):
    """Runtime info for the API: meta descriptor, last interval, timeout, broker connection."""
    with _lock:
        st = _state.get(sid)
        out = {"broker_connected": bool(_status.get("connected")), "broker_error": _status.get("error")}
        if st:
            out.update(topic=st.get("topic"), meta=st.get("meta"), last_interval_s=st.get("last_interval_s"),
                       timeout_s=st.get("timeout_s"), last_received_at=st.get("last_rx"),
                       availability=("offline" if st.get("lwt_offline") else ("online" if st.get("last_rx") is not None else None)))
        return out


def last_interval(sid):
    with _lock:
        st = _state.get(sid)
        return st.get("last_interval_s") if st else None


# ------------------------------------------------------------------ thread
def _run():
    cli = None
    backoff = 1.0
    last_reload = last_watch = last_ping = 0.0
    while not _stop.is_set():
        try:
            if cli is None:
                mqtt_user = os.environ.get("ROOMIOT_MQTT_USER") or None
                mqtt_pass = os.environ.get("ROOMIOT_MQTT_PASS") if mqtt_user is not None else None
                cli = mqtt311.Client("roomiot-subscriber-%d" % os.getpid(), keepalive=60,
                                     username=mqtt_user, password=mqtt_pass)
                cli.connect(BROKER_HOST, BROKER_PORT, timeout=5)
                with _lock:
                    _status.update(connected=True, error=None, since=time.time())
                    _status["subs"] = set()
                backoff = 1.0
                last_reload = 0.0
                last_ping = time.time()
                _log("mqtt: connected to broker %s:%d" % (BROKER_HOST, BROKER_PORT))
            now = time.time()
            if _wake.is_set() or now - last_reload >= RELOAD_S:
                _wake.clear()
                sub, unsub = reload_config()
                if unsub:
                    cli.unsubscribe(unsub)
                if sub:
                    cli.subscribe(sub, qos=1)  # QoS 1 for /meta and /availability delivery
                last_reload = now
            if now - last_watch >= WATCH_S:
                check_timeouts(now)
                last_watch = now
            if now - last_ping >= 25:
                cli.ping()
                last_ping = now
            pkt = cli.read(1.0)
            if pkt and pkt[0] == "publish":
                on_message(pkt[1], pkt[2])
        except (OSError, mqtt311.MqttError, socket.timeout) as e:
            if cli is not None:
                cli.close()
            cli = None
            with _lock:
                was = _status.get("connected")
                _status.update(connected=False, error=str(e)[:200])
            if was:
                _log("mqtt: broker connection lost: %s" % e)
            _stop.wait(backoff)
            backoff = min(backoff * 2, 30.0)
        except Exception as e:  # noqa: BLE001 — never let the subscriber thread die
            _log("mqtt: subscriber error: %r" % (e,))
            _stop.wait(2.0)
    if cli is not None:
        cli.close()


def start(log=None):
    global _thread, _log
    if log:
        _log = log
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    try:
        reload_config()      # enabled MQTT instances go to "waiting" before the first API answer
    except Exception as e:  # noqa: BLE001
        _log("mqtt: initial config load failed: %r" % (e,))
    _thread = threading.Thread(target=_run, name="mqtt-subscriber", daemon=True)
    _thread.start()


def stop():
    _stop.set()
