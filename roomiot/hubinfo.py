"""t52u read-only status for the Home page (GET /hub/status on 8081).

Everything here only READS: /proc, /sys, `ip`, `tailscale status`, `systemctl show`,
file sizes, and production's read-only GET /api/current + /api/stats. Nothing is
written, restarted or sent. No keys, tokens, peers, user names or Wi-Fi names are
returned — only this machine's own addresses and names.
"""
import json
import os
import paths
import shutil
import socket
import subprocess
import threading
import time
import urllib.request

UPSTREAM = os.environ.get("DEV_UPSTREAM", "http://127.0.0.1:8080")
DEV_PORT = int(os.environ.get("DEV_PORT", "8081"))
FRESH_S = 180          # a reading younger than this = working (3 samples at 60 s)
STARTING_S = 180       # service started less than this ago and no fresh reading yet = starting
SYS_TTL = 15
_START = time.time()
_lock = threading.Lock()
_cache = {"t": 0, "sys": None}


def _run(args, timeout=3):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def _get(path, timeout=6):
    with urllib.request.urlopen(UPSTREAM + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def lan_ips():
    out = _run(["ip", "-o", "-4", "addr", "show"]) or ""
    res = []
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 4 and p[2] == "inet":
            iface, ip = p[1], p[3].split("/")[0]
            if iface == "lo" or iface.startswith(("tailscale", "docker", "veth", "br-", "virbr")) or ip.startswith("127."):
                continue
            res.append({"iface": iface, "ip": ip})
    return res


def tailscale():
    raw = _run(["tailscale", "status", "--json", "--peers=false"]) or _run(["tailscale", "status", "--json"])
    if not raw:
        return {"available": False}
    try:
        d = json.loads(raw)
    except ValueError:
        return {"available": False}
    me = d.get("Self") or {}
    ips = me.get("TailscaleIPs") or []
    return {
        "available": True,
        "state": d.get("BackendState"),
        "online": bool(me.get("Online")),
        "dns": (me.get("DNSName") or "").rstrip("."),
        "ip4": next((x for x in ips if ":" not in x), None),
        "ip6": next((x for x in ips if ":" in x), None),
    }


def wifi():
    try:
        with open("/proc/net/wireless") as f:
            lines = f.read().splitlines()[2:]
        for ln in lines:
            p = ln.split()
            if len(p) >= 4:
                return {"iface": p[0].rstrip(":"), "link": float(p[2].rstrip(".")), "dbm": float(p[3].rstrip("."))}
    except Exception:  # noqa: BLE001
        pass
    return None


def meminfo():
    m = {}
    try:
        with open("/proc/meminfo") as f:
            for ln in f:
                k, v = ln.split(":", 1)
                m[k] = int(v.split()[0]) * 1024
    except Exception:  # noqa: BLE001
        return None
    return {"total": m.get("MemTotal"), "available": m.get("MemAvailable")}


def _num(path, div=1.0):
    try:
        with open(path) as f:
            return float(f.read().split()[0]) / div
    except Exception:  # noqa: BLE001
        return None


def service(unit):
    out = _run(["systemctl", "show", unit, "--timestamp=unix",
                "-p", "ActiveState,SubState,MainPID,ActiveEnterTimestamp,NRestarts"])
    if out is None:
        return {"unit": unit, "known": False}
    kv = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    since = kv.get("ActiveEnterTimestamp", "")
    since = int(since[1:]) if since.startswith("@") and since[1:].isdigit() else None
    return {"unit": unit, "known": True, "active": kv.get("ActiveState"), "sub": kv.get("SubState"),
            "pid": int(kv.get("MainPID") or 0) or None, "since": since,
            "restarts": int(kv.get("NRestarts") or 0)}


def disk(path="/"):
    try:
        u = shutil.disk_usage(path)
        return {"total": u.total, "used": u.used, "free": u.free}
    except OSError:
        return None


def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return None


def system(sched_status=None):
    with _lock:
        if _cache["sys"] and time.time() - _cache["t"] < SYS_TTL:
            s = dict(_cache["sys"])
            s["devserver"] = dict(s["devserver"], scheduler=sched_status)
            return s
    here = paths.ROOT
    try:
        import localapi                     # t79u: stored sensord history (data/sensord/history.db)
        st = localapi.stats()
    except Exception:  # noqa: BLE001
        st = None
    ld = None
    try:
        with open("/proc/loadavg") as f:
            ld = [float(x) for x in f.read().split()[:3]]
    except Exception:  # noqa: BLE001
        pass
    s = {
        "hostname": socket.gethostname(),
        "lan": lan_ips(),
        "tailscale": tailscale(),
        "wifi": wifi(),
        "uptime_s": _num("/proc/uptime"),
        "load": ld,
        "cpus": os.cpu_count(),
        "cpu_temp_c": _num("/sys/class/thermal/thermal_zone0/temp", 1000.0),
        "mem": meminfo(),
        "disk": disk("/"),
        "db": {"readings_bytes": (st or {}).get("db_bytes"), "rows": (st or {}).get("count"),
               "first_ts": (st or {}).get("first_ts"), "ctl_bytes": _size(os.path.join(here, "data", "ctl.db"))},
        "services": [service("room-iot")],
        "devserver": {"pid": os.getpid(), "since": int(_START), "port": DEV_PORT, "scheduler": sched_status},
        "ports": {"app": DEV_PORT},
    }
    with _lock:
        _cache.update(t=time.time(), sys=s)
    return s


def temp_status(svc, now=None, current=None, err=None):
    """working / starting / disconnected for the real DHT11 path. Pure: easy to test."""
    now = now or time.time()
    r = (current or {}).get("reading") if current else None
    age = None
    if r and r.get("ts"):
        age = max(0, int(now - r["ts"]))
    up = None
    if svc and svc.get("since"):
        up = max(0, int(now - svc["since"]))
    out = {"reading": r, "age_s": age, "service_up_s": up}
    if err is not None:
        out.update(status="disconnected", reason="service_unreachable")
    elif svc and svc.get("active") in ("activating", "reloading"):
        out.update(status="starting", reason="service_starting")
    elif svc and svc.get("known") and svc.get("active") not in ("active", None):
        out.update(status="disconnected", reason="service_" + str(svc.get("active")))
    elif age is not None and age < FRESH_S:
        out.update(status="working", reason="fresh")
    elif up is not None and up < STARTING_S:
        out.update(status="starting", reason="first_reading_pending")
    elif age is None:
        out.update(status="disconnected", reason="no_reading")
    else:
        out.update(status="disconnected", reason="stale")
    if current and current.get("error"):
        out["sensor_error"] = str(current.get("error"))[:200]
    return out


def sensor_status(did, now=None):
    """t79u: working / starting / disconnected for a real sensor fed by sensord (its sensor_ctx doc)."""
    now = now or time.time()
    import sensordefs as S
    p = S.PIPE
    up = max(0, int(now - _START))
    if p is None:
        return {"status": "starting" if up < STARTING_S else "disconnected",
                "reason": "service_starting" if up < STARTING_S else "service_unreachable", "age_s": None}
    with p.lock:
        doc = dict(p.docs.get(did) or {})
    ts = doc.get("ts")
    age = max(0, int(now - float(ts))) if ts else None
    out = {"age_s": age, "service_up_s": up, "sensor": did}
    if doc.get("status") in ("error", "disconnected") or doc.get("error"):
        out.update(status="disconnected", reason="stale" if age is not None else "no_reading",
                   sensor_error=str(doc.get("error") or "error")[:200])
    elif age is not None and age < FRESH_S:
        out.update(status="working", reason="fresh")
    elif up < STARTING_S:
        out.update(status="starting", reason="first_reading_pending")
    elif age is None:
        out.update(status="disconnected", reason="no_reading")
    else:
        out.update(status="disconnected", reason="stale")
    return out


def layout_sensors(d, defs=None):
    """Sensor definition ids a user page reads: '<id>.<key>' values name their definition, the plain keys the
    built-in devices' sensors (temp / hum / feels_like -> the room sensor ...)."""
    import devreg
    import sensordefs_builtin as B
    L = d.get("layout") or {}
    keys = list(L.get("values") or [])
    for x in L.get("derived") or []:
        if x["key"] in keys:
            keys += x.get("refs") or []
    out = []
    for k in keys:
        if k.startswith("="):
            continue
        sid = k.split(".", 1)[0] if "." in k else (B.DEVICE_SENSOR.get(devreg.VALUES.get(k, {}).get("src")) or None)
        if sid and sid not in out:
            out.append(sid)
    return out


def sensors_status(now=None):
    """t88u: {definition id: status} for every real sensor definition (Home lists them all)."""
    import sensordefs as S
    return {d["id"]: sensor_status(d["id"], now) for d in S.load_all()["defs"]
            if d.get("kind") == "sensor" and d.get("mode") == "real"}


def device_status(registry, sysinfo, ctl_state=None, now=None):
    now = now or time.time()
    res = {}
    for d in registry["devices"]:
        kind = d["source"]["kind"]
        if kind == "real":
            import sensordefs_builtin as B
            if d["type"] == "custom":                     # t88u: a user page is as healthy as the sensors it reads
                sts = [sensor_status(sid, now) for sid in layout_sensors(d)] or [sensor_status(B.DEVICE_SENSOR["temp"], now)]
                x = next((s for s in sts if s["status"] != "working"), sts[0])
                res[d["id"]] = dict(x, sensors=layout_sensors(d))
                continue
            did = d.get("sensor") or B.DEVICE_SENSOR.get(d["id"]) or d["id"]
            x = sensor_status(did, now)
            if d["type"] == "temp_hum":
                try:
                    import localapi
                    x["reading"] = localapi.current().get("reading")
                except Exception:  # noqa: BLE001
                    x["reading"] = None
            res[d["id"]] = x
        elif kind == "simulated":
            res[d["id"]] = {"status": "simulated", "reason": "demo_data"}
        elif kind == "not_wired":
            x = {"status": "not_wired", "reason": "dry_run"}
            if d["type"] == "ir_ac" and ctl_state:
                x["ac"] = ctl_state
            res[d["id"]] = x
        else:
            res[d["id"]] = {"status": "planned", "reason": "placeholder"}
    return res
