"""Lightweight stdlib-only Prometheus text exposition (/metrics, version 0.0.4)."""
import os
import time

_START_MONO = time.monotonic()


def _db_size_bytes(history_path=None):
    """Total size of history.db plus its -wal file (if present)."""
    if history_path is None:
        try:
            import sensorpipe
            p = sensorpipe.active_pipe()
            if p is not None:
                history_path = p.history_path
        except Exception:  # noqa: BLE001
            pass
    if not history_path:
        try:
            import page_schema
            history_path = page_schema.HISTORY_DB
        except Exception:  # noqa: BLE001
            return 0
    total = 0
    for suffix in ("", "-wal"):
        fp = history_path + suffix
        try:
            if os.path.isfile(fp):
                total += os.path.getsize(fp)
        except OSError:
            pass
    return total


def _pipe_stats():
    try:
        import sensorpipe
        p = sensorpipe.active_pipe()
        if p is not None:
            st = p.status()
            return (
                int(st.get("buffered_rows", 0)),
                int(st.get("flushes", 0)),
                int(st.get("flush_errors", 0)),
            )
    except Exception:  # noqa: BLE001
        pass
    return 0, 0, 0


def _sse_clients():
    try:
        import events
        return int(events.BUS.client_count())
    except Exception:  # noqa: BLE001
        return 0


def _mqtt_connected():
    try:
        import mqttsub
        if hasattr(mqttsub, "status") and callable(mqttsub.status):
            return 1 if mqttsub.status().get("connected") else 0
        lock = getattr(mqttsub, "_lock", None)
        st = getattr(mqttsub, "_status", None)
        if isinstance(st, dict):
            if lock is not None:
                with lock:
                    return 1 if st.get("connected") else 0
            return 1 if st.get("connected") else 0
    except Exception:  # noqa: BLE001
        pass
    return 0


def _alert_stats():
    try:
        import alerts
        rules, history = alerts.list_all()
        return len(rules), len(history)
    except Exception:  # noqa: BLE001
        return 0, 0


def _sensor_counts():
    """Cheap non-blocking sensor status counts: working / error / other."""
    counts = {"working": 0, "error": 0, "other": 0}
    try:
        import drivers
        import sensorpipe
        effs = drivers.effective_all()
        p = sensorpipe.active_pipe()
        docs = {}
        if p is not None:
            with p.lock:
                docs = {k: dict(v) for k, v in p.docs.items()}
        now = time.time()
        for e in effs:
            sid = e["id"]
            if not e.get("enabled", True):
                counts["other"] += 1
                continue
            doc = docs.get(sid)
            if not doc:
                counts["other"] += 1
                continue
            st = doc.get("status")
            if st in ("error", "disconnected") or doc.get("error"):
                counts["error"] += 1
            elif st == "waiting":
                counts["other"] += 1
            else:
                ts = doc.get("ts")
                period = max(1, int((e.get("sampling") or {}).get("interval_s") or 60))
                if ts is not None and (now - float(ts)) <= max(180, 3 * period + 15):
                    counts["working"] += 1
                else:
                    counts["error"] += 1
    except Exception:  # noqa: BLE001
        pass
    return counts


def render_metrics(history_path=None):
    """Return Prometheus 0.0.4 text exposition payload."""
    uptime = max(0.0, time.monotonic() - _START_MONO)
    db_bytes = _db_size_bytes(history_path)
    buf_rows, flushes, flush_errs = _pipe_stats()
    sse_n = _sse_clients()
    mqtt_up = _mqtt_connected()
    alert_rules, alert_events = _alert_stats()
    sc = _sensor_counts()

    lines = [
        "# HELP roomiot_up Whether the RoomIoT HTTP server is up.",
        "# TYPE roomiot_up gauge",
        "roomiot_up 1",
        "# HELP roomiot_process_uptime_seconds Process uptime in seconds.",
        "# TYPE roomiot_process_uptime_seconds gauge",
        "roomiot_process_uptime_seconds %.3f" % uptime,
        "# HELP roomiot_db_size_bytes Size of history.db plus its WAL file in bytes.",
        "# TYPE roomiot_db_size_bytes gauge",
        "roomiot_db_size_bytes %d" % db_bytes,
        "# HELP roomiot_pipe_buffered_rows Number of sensor rows currently buffered in RAM.",
        "# TYPE roomiot_pipe_buffered_rows gauge",
        "roomiot_pipe_buffered_rows %d" % buf_rows,
        "# HELP roomiot_pipe_flushes_total Total successful SQLite batch flushes.",
        "# TYPE roomiot_pipe_flushes_total counter",
        "roomiot_pipe_flushes_total %d" % flushes,
        "# HELP roomiot_pipe_flush_errors_total Total failed SQLite batch flushes.",
        "# TYPE roomiot_pipe_flush_errors_total counter",
        "roomiot_pipe_flush_errors_total %d" % flush_errs,
        "# HELP roomiot_sse_clients Number of currently connected SSE clients.",
        "# TYPE roomiot_sse_clients gauge",
        "roomiot_sse_clients %d" % sse_n,
        "# HELP roomiot_mqtt_connected Whether the MQTT subscriber is connected (0 or 1).",
        "# TYPE roomiot_mqtt_connected gauge",
        "roomiot_mqtt_connected %d" % mqtt_up,
        "# HELP roomiot_alert_rules_total Number of configured threshold alert rules.",
        "# TYPE roomiot_alert_rules_total gauge",
        "roomiot_alert_rules_total %d" % alert_rules,
        "# HELP roomiot_alert_events_total Number of recorded alert events in history.",
        "# TYPE roomiot_alert_events_total counter",
        "roomiot_alert_events_total %d" % alert_events,
        "# HELP roomiot_sensors_total Configured sensors grouped by status.",
        "# TYPE roomiot_sensors_total gauge",
        'roomiot_sensors_total{status="working"} %d' % sc["working"],
        'roomiot_sensors_total{status="error"} %d' % sc["error"],
        'roomiot_sensors_total{status="other"} %d' % sc["other"],
        "",
    ]
    return "\n".join(lines)
