"""HTTP routes for sensord (t65u). t92u: the browser C editor is gone - plugins come from
drivers/<id>/manifest.json → driver.plugin_c and are compiled at service start (boot()) when
the source changed. POST /hub/sensors/<id>/build* now answer 410 (see docs/driver-guide.md).

GET  /hub/sensord                      sensord status + ctx docs + pipeline + security note
POST /hub/sensord/start                start sensord as this user (no root)
POST /hub/sensord/acquire/<id>         acquire now (sensord applies the sensor's min interval)
POST /hub/sensord/rerun/<id>           restart the plugin (runs startup() again)
POST /hub/sensord/period/<id>          {"ms": 60000} — this run only; the definition's interval is the saved value
GET  /hub/sensord/templates            C templates (custom / kernel / vendor / sim / proxy)
GET  /hub/sensord/history?ref=&from=&to=   dev-only history of get() results
GET  /hub/ctx[/<id>]                   raw sensor_ctx documents
GET  /hub/sensors/<id>/build           build status (staging / current / prev) + log tail
POST /hub/sensors/<id>/build*          410 (removed in t92u; edit the C plugin on the board, restart the service)
GET  /hub/sensors/<id>/driver          read-only kernel driver / overlay status + the root steps to enable it
"""
import glob
import os
import time
import urllib.parse

import sensorbuild as SB
import sensordefs as S

PIPE = None
REMOVED_BUILD = True     # t92u: no compile / activate / rollback from the browser
DRIVERS = {"aht20": ["aht20", "hih6130"], "aht21": ["aht20", "hih6130"], "bh1750": ["bh1750"], "ens160": ["ens160_core", "ens160_i2c", "ens160"]}


def _defs():
    return S.load_all()["defs"]


def proxied(handler):
    """Requests relayed by another server carry these headers; compile/run only answers direct tailnet clients."""
    return any(handler.headers.get(h) for h in ("X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP", "Via", "Forwarded"))


def reload_sensord():
    SB.write_conf(_defs())
    r = SB.sensord_cmd("reload")
    try:
        import mqttsub
        mqttsub.notify()
    except Exception:  # noqa: BLE001
        pass
    return {"reloaded": bool(r.get("ok")), "running": bool(r.get("running"))}


def status():
    st = SB.sensord_cmd("status")
    out = {"ok": True, "sensord": st, "running": bool(st.get("running")), "ctx_dir": SB.ctx_dir(),
           "pipe": PIPE.status() if PIPE else None, "security": SB.SECURITY_NOTE,
           "gcc": bool(_which("gcc")), "libgpiod_headers": os.path.exists("/usr/include/gpiod.h"),
           "conf": SB.paths()["conf"]}
    return out


def _which(x):
    for d in ("/usr/bin", "/bin", "/usr/local/bin"):
        if os.path.exists(os.path.join(d, x)):
            return os.path.join(d, x)
    return None


def _read(path, n=4096):
    try:
        with open(path, errors="replace") as f:
            return f.read(n)
    except OSError:
        return None


def driver_info(did):
    """What the kernel offers for this sensor — read only; enabling needs root and is listed as steps."""
    env = _read("/boot/armbianEnv.txt") or ""
    kv = dict(l.split("=", 1) for l in env.splitlines() if "=" in l)
    rel = os.uname().release
    mods = _read("/lib/modules/%s/modules.dep" % rel, 4 << 20) or ""
    built = _read("/lib/modules/%s/modules.builtin" % rel, 1 << 20) or ""
    loaded = _read("/proc/modules", 1 << 16) or ""
    names = DRIVERS.get(did, [])
    drv = [{"module": m, "available": ("/%s.ko" % m) in mods or ("/%s.ko" % m) in built,
            "loaded": any(l.split(" ", 1)[0] == m for l in loaded.splitlines())} for m in names]
    iio = []
    for p in sorted(glob.glob("/sys/bus/iio/devices/iio:device*")):
        iio.append({"path": p, "name": (_read(os.path.join(p, "name"), 64) or "").strip()})
    pre = kv.get("overlay_prefix", "sun8i-h3")
    avail = sorted(os.path.basename(p)[len(pre) + 1:-5] for p in glob.glob("/boot/dtb/overlay/%s-*.dtbo" % pre))
    steps = []
    if did == "dht11":
        steps = ["Nothing to enable for the dev pipeline: it reads production's stored reading.",
                 "Do not add a dht11 overlay on PA5 while production's dht11.c reads it through /dev/mem (both would drive the pin).",
                 "This kernel (%s) has no dht11 module; the IIO template would need it built and an overlay for a free GPIO." % rel]
    elif did in ("bh1750", "ens160"):
        steps = ["sudo sed -i 's/^overlays=.*/& i2c0/' /boot/armbianEnv.txt   # adds i2c0 (PA11 SCL, PA12 SDA on the 26-pin header)",
                 "sudo reboot",
                 "echo 'KERNEL==\"i2c-[0-9]*\", GROUP=\"i2c\", MODE=\"0660\"' | sudo tee /etc/udev/rules.d/60-i2c.rules && sudo groupadd -f i2c && sudo usermod -aG i2c op0",
                 "Solder the 26-pin header and wire the sensor (3.3 V, GND, SCL, SDA).",
                 "Then switch the acquire template to the I2C one (user space). A kernel IIO driver for %s is %s in this kernel." %
                 (did.upper(), "available" if any(x["available"] for x in drv) else "not available")]
    else:
        steps = ["Kernel drivers are enabled once on the board with root (overlay in /boot/armbianEnv.txt, module, udev rule); the web page only reads their files."]
    steps.append("Optional: sudo apt install libgpiod-dev   # real gpio_get/gpio_set in plugins (today a dry-run stub)")
    return {"ok": True, "sensor": did, "kernel": rel, "overlays": kv.get("overlays", ""), "user_overlays": kv.get("user_overlays", ""),
            "available_overlays": avail, "modules": drv, "iio_devices": iio,
            "i2c_devices": sorted(glob.glob("/dev/i2c-*")), "gpiochips": sorted(glob.glob("/dev/gpiochip*")),
            "libgpiod_headers": os.path.exists("/usr/include/gpiod.h"), "root_steps": steps,
            "note": "Read-only. Nothing on this page changes the kernel, overlays or permissions; those need root on the board."}


def handle(h, path, m):
    """Returns True when the route was handled."""
    u = urllib.parse.urlparse(h.path)
    q = urllib.parse.parse_qs(u.query)
    qv = lambda k, d=None: (q.get(k) or [d])[0]  # noqa: E731
    parts = [p for p in path.split("/") if p][1:]       # after /hub
    try:
        if parts[0] == "ctx" and m in ("GET", "HEAD"):
            from sensorpipe import read_docs
            docs = read_docs()
            if len(parts) == 2:
                d = docs.get(parts[1])
                return h._j(200 if d else 404, {"ok": bool(d), "ctx": d} if d else {"ok": False, "error": "no ctx for '%s'" % parts[1]})
            return h._j(200, {"ok": True, "dir": SB.ctx_dir(), "ctx": docs, "now": time.time()})
        if parts[0] == "sensord":
            sub = parts[1] if len(parts) > 1 else None
            if sub is None and m in ("GET", "HEAD"):
                return h._j(200, status())
            if sub == "templates" and m in ("GET", "HEAD"):
                return h._j(200, {"ok": True, "templates": SB.templates(), "sources": list(SB.SOURCES)})
            if sub == "history" and m in ("GET", "HEAD"):
                now = int(time.time())
                rows = PIPE.history(qv("ref", ""), int(float(qv("from", now - 86400))), int(float(qv("to", now)))) if PIPE else []
                return h._j(200, {"ok": True, "ref": qv("ref"), "rows": rows, "note": "dev-only history (data/sensord/history.db), separate from production"})
            if m != "POST":
                return h._j(405, {"ok": False, "error": "POST"})
            if proxied(h):
                return h._j(403, {"ok": False, "error": "sensord control is only answered on the dev port directly"})
            if sub == "reload" and len(parts) == 2:       # t92u: re-write the conf from drivers + prefs, sensord re-reads it
                return h._j(200, dict(reload_sensord(), ok=True))
            if sub == "start":
                SB.write_conf(_defs())
                return h._j(200, SB.sensord_start())
            if sub in ("acquire", "rerun") and len(parts) == 3 and S.ID_RE.match(parts[2]):
                return h._j(200, SB.sensord_cmd("%s %s" % (sub, parts[2])))
            if sub == "period" and len(parts) == 3 and S.ID_RE.match(parts[2]):
                body = h._body(4096)
                return h._j(200, SB.sensord_cmd("period %s %d" % (parts[2], int(body.get("ms", 0)))))
            return h._j(404, {"ok": False, "error": "not found"})
        # /hub/sensors/<id>/build… and /driver
        did = parts[1]
        sub = parts[2]
        if S.get(did) is None:
            return h._j(404, {"ok": False, "error": "no definition '%s'" % did})
        if sub == "driver" and m in ("GET", "HEAD"):
            return h._j(200, driver_info(did))
        if sub != "build":
            return False
        act = parts[3] if len(parts) > 3 else None
        if act is None and m in ("GET", "HEAD"):
            d = S.get(did)
            return h._j(200, {"ok": True, "c": d.get("c"), "status": SB.build_status(did), "security": SB.SECURITY_NOTE})
        if m != "POST":
            return h._j(405, {"ok": False, "error": "POST"})
        if REMOVED_BUILD:
            return h._j(410, {"ok": False, "error": "removed in t92u: the C plugin of a sensor is the file named by "
                              "drivers/%s/manifest.json → driver.plugin_c; edit it on the board and restart room-iot.service "
                              "(it is compiled when it changed). See docs/driver-guide.md." % did})
        if proxied(h):
            return h._j(403, {"ok": False, "error": "compile / run is only answered on the dev port directly"})
        if act is None:
            body = h._body(128 * 1024)
            c = {k: body[k] for k in ("source", "template", "startup", "acquire", "libs", "enabled", "align") if k in body}
            clean = S.set_c(did, c)                      # save first (the editor shows what was compiled)
            info = SB.compile_c(did, clean["c"])
            return h._j(200, dict(info, c=clean["c"]))
        if act == "test":
            d = S.get(did)
            return h._j(200, SB.test_run(did, d["sampling"]["interval_s"]))
        if act == "activate":
            r = SB.activate(did)
            if r.get("ok"):
                r.update(reload_sensord())
            return h._j(200 if r.get("ok") else 400, r)
        if act == "rollback":
            r = SB.rollback(did)
            if r.get("ok"):
                old = SB.build_c(did)
                if old:                                  # the editor shows what runs again
                    r["c"] = S.set_c(did, {k: v for k, v in old.items() if v is not None})["c"]
                r.update(reload_sensord())
            return h._j(200 if r.get("ok") else 400, r)
        return h._j(404, {"ok": False, "error": "not found"})
    except S.DefError as e:
        return h._j(400, e.as_dict())
    except (ValueError, KeyError, IndexError) as e:
        return h._j(400, {"ok": False, "error": str(e)[:300]})


def _seed_prefs(log):
    """t92u: first start → data/sensor_prefs.json from the names / intervals of the old sensors/<id>.json files."""
    import json
    import drivers
    old = {}
    for p in sorted(glob.glob(os.path.join(S.DIR, "archive", "pre-t92u", "*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            old[d["id"]] = d
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if drivers.seed_prefs(old):
        log("sensor prefs: data/sensor_prefs.json created (%s)" % (", ".join(sorted(old)) or "defaults"))


def build_drivers(log):
    """Compile each driver's C plugin when it has no build yet or its source changed (startup / acquire / libs / align)."""
    built = []
    import drivers as _drivers
    todo = []
    for d in _defs():
        if d.get("source") != "driver":
            continue
        todo.append((d.get("driver_id") or d["id"], d.get("c")))
    # every pool driver gets a build, even one without instances yet (e.g. virtual)
    seen, uniq = set(), []
    for k, c in todo:
        if k not in seen:
            seen.add(k)
            uniq.append((k, c))
    todo = uniq
    have = set(x[0] for x in todo)
    for did, m in sorted(_drivers.manifests()[0].items()):
        if did in have:
            continue
        try:
            todo.append((did, _drivers.c_part({"manifest": m, "enabled": False})))
        except OSError:
            todo.append((did, None))
    for key, c in todo:
        d = {"id": key}
        if not c:
            log("sensord: %s has no readable C plugin (drivers/%s/manifest.json → driver.plugin_c)" % (d["id"], d["id"]))
            continue
        cur = SB.build_c(d["id"]) or {}
        same = all((cur.get(k) or "").strip() == (c.get(k) or "").strip() for k in ("startup", "acquire")) and \
            (cur.get("libs") or "") == (c.get("libs") or "") and bool(cur.get("align")) == bool(c.get("align"))
        if same and os.path.exists(os.path.join(SB.paths(d["id"])["current"], "plugin")):
            continue
        info = SB.compile_c(d["id"], c)
        if info["ok"]:
            SB.activate(d["id"])
            built.append(d["id"])
            log("sensord: built %s from %s" % (d["id"], c.get("template")))
        else:
            log("sensord: %s did not compile (the previous build keeps running): %s" %
                (d["id"], (info["errors"] or [{}])[0].get("message")))
    return built


def boot(log):
    """Service start: prefs seed, build changed driver plugins, sensord conf + start, start the pool watcher."""
    global PIPE
    import sensorpipe
    try:
        _seed_prefs(log)
    except Exception as e:  # noqa: BLE001
        log("sensor prefs seed failed: %r" % (e,))
    rt = SB.ensure_runtime()
    if not rt["ok"]:
        log("sensord runtime build failed: %s" % rt.get("log", "")[-300:])
    build_drivers(log)
    SB.write_conf(_defs())
    PIPE = sensorpipe.Pipe(_defs)
    S.PIPE = PIPE
    PIPE.start()
    if os.environ.get("SENSORD_AUTOSTART", "1") == "1":
        r = SB.sensord_start()
        log("sensord: %s" % ("already running" if r.get("ok") and not r.get("started") else
                             "started pid %s" % r.get("pid") if r.get("ok") else "not started: %s" % r.get("error")))
        if r.get("ok") and not r.get("started"):
            SB.sensord_cmd("reload")      # a running sensord re-reads the conf (interval / enabled / new builds)
    else:
        SB.sensord_cmd("reload")
    try:
        import mqttsub
        mqttsub.start(log)
    except Exception as e:  # noqa: BLE001
        log("mqtt subscriber not started: %r" % (e,))
