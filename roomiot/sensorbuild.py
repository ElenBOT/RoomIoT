"""t65u: C plugins for sensord — templates, compile (gcc, as the normal user), test run,
activate (swap in via `sensord reload`), rollback, sensord.conf, and the sensord client.

Layout (all under data/sensord/, nothing needs root):
    bin/sensord, bin/libsensorrt.a          built from sensord/*.c by sensord/build.sh
    build/<id>/staging/{plugin.c,plugin,build.json}   last compile
    build/<id>/current/…                    what sensord runs
    build/<id>/prev/…                       the build before (one-click rollback)
    sensord.conf, sensord.sock, sensord.log, logs/<id>.log
"""
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time

from paths import ROOT as HERE  # project root (roomiot/paths.py)
SRC = os.path.join(HERE, "sensord")
TPL_DIR = os.path.join(SRC, "templates")
DATA = os.environ.get("SENSORD_DATA", os.path.join(HERE, "data", "sensord"))


def _data():
    """Read at call time, so a test that sets SENSORD_DATA after this module was imported is isolated."""
    return os.environ.get("SENSORD_DATA") or DATA
SOURCES = ("custom", "kernel", "vendor", "sim", "proxy")
MAX_C = 32 * 1024
COMPILE_TIMEOUT = 90
TEST_TIMEOUT = 15
CFLAGS = ["-O2", "-std=gnu11", "-Wall", "-Wno-unused-function", "-ffp-contract=off"]
TZ_MIN = int(os.environ.get("SENSOR_TZ_MIN", "480"))      # the user's zone (Asia/Taipei)
SECURITY_NOTE = ("Code compiled here runs on the board as user op0 (not root): it can use what op0 can "
                 "(GPIO / I2C devices of its groups, files in its home). It is only reachable on the dev "
                 "port 8081 inside the tailnet; production 8080 never compiles or runs anything. "
                 "No sudo or root password is used or stored.")


def paths(did=None):
    DATA = _data()
    p = {"data": DATA, "bin": os.path.join(DATA, "bin"), "conf": os.path.join(DATA, "sensord.conf"),
         "sock": os.path.join(DATA, "sensord.sock"), "log": os.path.join(DATA, "sensord.log"),
         "logs": os.path.join(DATA, "logs")}
    if did:
        b = os.path.join(DATA, "build", did)
        p.update(build=b, staging=os.path.join(b, "staging"), current=os.path.join(b, "current"),
                 prev=os.path.join(b, "prev"))
    return p


# ------------------------------------------------------------------ ctx dir
def ctx_dir():
    """/run/sensor_ctx if we may write there (root-made, owned by op0), else /dev/shm, else $XDG_RUNTIME_DIR."""
    env = os.environ.get("SENSOR_CTX_DIR")
    cands = [env] if env else []
    cands += ["/run/sensor_ctx", "/dev/shm/sensor_ctx"]
    if os.environ.get("XDG_RUNTIME_DIR"):
        cands.append(os.path.join(os.environ["XDG_RUNTIME_DIR"], "sensor_ctx"))
    cands.append(os.path.join(_data(), "ctx"))
    for c in cands:
        try:
            os.makedirs(c, exist_ok=True)
            if os.access(c, os.W_OK | os.X_OK):
                return c
        except OSError:
            continue
    return cands[-1]


# ------------------------------------------------------------------ templates
_META_RE = re.compile(r"^//// meta (\{.*\})\s*$", re.M)


def _parse_tpl(text):
    m = _META_RE.search(text)
    meta = json.loads(m.group(1)) if m else {}
    parts = re.split(r"^//// (startup|acquire)\s*$", text, flags=re.M)
    sec = {parts[i]: parts[i + 1].strip("\n") + "\n" for i in range(1, len(parts) - 1, 2)}
    return meta, sec.get("startup", ""), sec.get("acquire", "")


def templates():
    out = []
    for f in sorted(os.listdir(TPL_DIR)):
        if f.endswith(".c"):
            with open(os.path.join(TPL_DIR, f), encoding="utf-8") as fh:
                meta, st, aq = _parse_tpl(fh.read())
            out.append(dict(meta, name=f[:-2], startup=st, acquire=aq))
    return out


def template(name):
    t = next((t for t in templates() if t["name"] == name), None)
    if t is not None:
        return t
    # Legacy template names used by older sensor definitions now resolve to driver packages.
    for did, legacy in DEFAULT_TEMPLATE.items():
        if name == legacy and did != "ir-led":
            p = os.path.join(HERE, "drivers", did, "driver.c")
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as fh:
                    meta, st, aq = _parse_tpl(fh.read())
                return dict(meta, name=name, startup=st, acquire=aq)
    return None


DEFAULT_TEMPLATE = {"aht20": "aht20_i2c", "aht21": "aht21_i2c", "bh1750": "bh1750_i2c", "ens160": "ens160_i2c", "ir-led": "dry_run"}


def default_c(d):
    """The C part for a definition that has none yet (t65u migration)."""
    did, mode = d["id"], d.get("mode")
    name = DEFAULT_TEMPLATE.get(did) or ("sim" if mode == "simulated" else "dry_run")
    t = template(name)
    enabled = d.get("kind") == "sensor" and mode in ("real", "simulated")
    return {"source": t.get("source", "custom"), "template": name, "startup": t["startup"], "acquire": t["acquire"],
            "enabled": bool(enabled), "align": bool(t.get("align")), "libs": ""}


def validate_c(c, did):
    """Clean the definition's "c" object (sources are plain text; compiled only on request)."""
    if c is None:
        return None
    if not isinstance(c, dict):
        raise ValueError("c must be an object")
    out = {}
    src = c.get("source", "custom")
    if src not in SOURCES:
        raise ValueError("c.source must be one of " + ", ".join(SOURCES))
    out["source"] = src
    for k in ("startup", "acquire"):
        v = c.get(k, "")
        if not isinstance(v, str) or len(v.encode("utf-8")) > MAX_C:
            raise ValueError("c.%s must be text up to %d kB" % (k, MAX_C // 1024))
        out[k] = v.replace("\r\n", "\n")
    t = c.get("template") or ""
    if not isinstance(t, str) or len(t) > 40:
        raise ValueError("c.template must be a short name")
    out["template"] = t
    libs = c.get("libs") or ""
    if not isinstance(libs, str) or not re.fullmatch(r"(\s*-l[A-Za-z0-9_+.-]{1,40})*\s*", libs):
        raise ValueError("c.libs may only list -lname flags")
    out["libs"] = libs.strip()
    out["enabled"] = bool(c.get("enabled", False))
    out["align"] = bool(c.get("align", False))
    return out


# ------------------------------------------------------------------ compile
PRELUDE = ('#include "sensor_api.h"\n#include <math.h>\n#include <stdio.h>\n#include <stdlib.h>\n'
           '#include <string.h>\n#include <stdint.h>\n')
DIAG_RE = re.compile(r"^(?P<file>[^:\n]+):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$")
LINK_RE = re.compile(r"(?:undefined reference to [`'](?P<sym>[^'`]+)'|(?P<other>ld returned \d+ exit status|cannot find -l\S+))")


def compose(startup, acquire):
    return PRELUDE + '#line 1 "startup.c"\n' + startup + ("" if startup.endswith("\n") else "\n") + \
        '#line 1 "acquire.c"\n' + acquire + ("" if acquire.endswith("\n") else "\n")


def parse_diagnostics(text):
    """gcc output → [{area: startup|acquire|api|link, line, col, severity, message}]."""
    out = []
    for raw in (text or "").splitlines():
        m = DIAG_RE.match(raw.strip())
        if m:
            f = os.path.basename(m.group("file"))
            area = "startup" if f == "startup.c" else "acquire" if f == "acquire.c" else "api"
            sev = "error" if m.group("sev") in ("error", "fatal error") else m.group("sev")
            out.append({"area": area, "line": int(m.group("line")), "col": int(m.group("col") or 0) or None,
                        "severity": sev, "message": m.group("msg").strip()[:300]})
            continue
        m = LINK_RE.search(raw)
        if m and m.group("sym"):
            out.append({"area": "link", "line": None, "col": None, "severity": "error",
                        "message": "undefined reference to '%s' (missing function or library)" % m.group("sym")})
        elif m and "cannot find" in (m.group("other") or ""):
            out.append({"area": "link", "line": None, "col": None, "severity": "error", "message": m.group("other")})
    return out[:50]


def ensure_runtime():
    """Build bin/sensord + bin/libsensorrt.a when missing or older than the sources."""
    p = paths()
    lib, dmn = os.path.join(p["bin"], "libsensorrt.a"), os.path.join(p["bin"], "sensord")
    srcs = [os.path.join(SRC, f) for f in ("sensord.c", "sched.c", "sched.h", "sensor_rt.c", "ctxfile.c", "ctxfile.h", "sensor_api.h")]
    newest = max(os.path.getmtime(f) for f in srcs)
    if all(os.path.exists(f) and os.path.getmtime(f) >= newest for f in (lib, dmn)):
        return {"ok": True, "built": False}
    r = subprocess.run(["sh", os.path.join(SRC, "build.sh"), p["bin"]], capture_output=True, text=True, timeout=180)
    return {"ok": r.returncode == 0, "built": True, "log": (r.stdout + r.stderr)[-4000:]}


def compile_c(did, c):
    """Compile startup + acquire into build/<id>/staging/plugin. Returns {ok, errors, warnings, log, ms}."""
    rt = ensure_runtime()
    if not rt["ok"]:
        return {"ok": False, "errors": [{"area": "api", "line": None, "col": None, "severity": "error",
                                         "message": "runtime build failed"}], "warnings": [], "log": rt.get("log", "")}
    p = paths(did)
    tmp = p["staging"] + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    src = os.path.join(tmp, "plugin.c")
    with open(src, "w", encoding="utf-8") as f:
        f.write(compose(c.get("startup", ""), c.get("acquire", "")))
    cmd = ["gcc"] + CFLAGS + ["-I", SRC, "-o", os.path.join(tmp, "plugin"), src,
                              os.path.join(p["bin"], "libsensorrt.a"), "-lm"] + (c.get("libs") or "").split()
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=COMPILE_TIMEOUT, cwd=tmp)
        log, rc = r.stderr + r.stdout, r.returncode
    except subprocess.TimeoutExpired:
        log, rc = "compile took longer than %d s" % COMPILE_TIMEOUT, -1
    diags = parse_diagnostics(log)
    errs = [d for d in diags if d["severity"] == "error"]
    if rc != 0 and not errs:
        errs = [{"area": "api", "line": None, "col": None, "severity": "error", "message": (log.strip().splitlines() or ["gcc failed"])[-1][:300]}]
    info = {"ok": rc == 0, "errors": errs, "warnings": [d for d in diags if d["severity"] == "warning"],
            "log": log[-6000:], "ms": int((time.time() - t0) * 1000), "built_at": int(time.time()),
            "source": c.get("source"), "template": c.get("template"), "align": bool(c.get("align")),
            "c": {k: c.get(k) for k in ("source", "template", "startup", "acquire", "libs", "align")}}
    with open(os.path.join(tmp, "build.json"), "w") as f:
        json.dump(info, f)
    shutil.rmtree(p["staging"], ignore_errors=True)
    os.rename(tmp, p["staging"])
    return info


def test_run(did, period_s=60, now=None):
    """Run the staging build once (startup + acquire) with a private ctx dir. Never touches the live ctx."""
    p = paths(did)
    exe = os.path.join(p["staging"], "plugin")
    if not os.path.exists(exe):
        return {"ok": False, "error": "compile first"}
    info = _read_json(os.path.join(p["staging"], "build.json")) or {}
    if not info.get("ok"):
        return {"ok": False, "error": "the last compile failed"}
    with tempfile.TemporaryDirectory() as td:
        env = {"PATH": "/usr/bin:/bin", "SENSOR_ID": did, "SENSOR_CTX_DIR": td, "SENSOR_PERIOD_S": str(period_s),
               "SENSOR_TZ_MIN": str(TZ_MIN), "SENSOR_ALIGN": "1" if info.get("align") else "0"}
        if now:
            env["SENSOR_NOW"] = str(now)
        import drivers
        import hardware
        eff = drivers.effective(did)
        if not eff:
            m = drivers.manifest(did)
            if m:
                eff = {"hardware": hardware.defaults(m), "manifest": m}
        if eff:
            env.update(hardware.environment(hardware.runtime(eff["hardware"], eff["manifest"])))
        t0 = time.time()
        try:
            r = subprocess.run([exe, "--once"], capture_output=True, text=True, timeout=TEST_TIMEOUT, env=env, cwd=td)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "test run took longer than %d s (stopped)" % TEST_TIMEOUT}
        out = {"ok": False, "exit": r.returncode, "log": r.stderr[-4000:], "ms": int((time.time() - t0) * 1000)}
        try:
            j = json.loads((r.stdout.strip().splitlines() or ["{}"])[-1])
            out.update(ok=bool(j.get("ok")), stage=j.get("stage"), rc=j.get("rc"), ctx=j.get("ctx"))
        except ValueError:
            out["error"] = "plugin crashed (exit %s)" % r.returncode
        if out.get("ctx") and out["ctx"].get("error"):
            out["error"] = out["ctx"]["error"]
        info["tested_at"] = int(time.time())
        info["test_ok"] = out["ok"]
        with open(os.path.join(p["staging"], "build.json"), "w") as f:
            json.dump(info, f)
        return out


def activate(did):
    """staging → current (current → prev), then tell sensord to reload."""
    p = paths(did)
    info = _read_json(os.path.join(p["staging"], "build.json")) or {}
    if not info.get("ok"):
        return {"ok": False, "error": "nothing compiled successfully to activate"}
    shutil.rmtree(p["prev"], ignore_errors=True)
    if os.path.isdir(p["current"]):
        os.rename(p["current"], p["prev"])
    shutil.copytree(p["staging"], p["current"])
    return {"ok": True, "status": build_status(did)}


def rollback(did):
    p = paths(did)
    if not os.path.isdir(p["prev"]):
        return {"ok": False, "error": "no previous build to roll back to"}
    tmp = p["build"] + "/swap"
    shutil.rmtree(tmp, ignore_errors=True)
    if os.path.isdir(p["current"]):
        os.rename(p["current"], tmp)
    os.rename(p["prev"], p["current"])
    if os.path.isdir(tmp):
        os.rename(tmp, p["prev"])
    # sensord compares the executable's inode on reload, so the swap restarts the plugin
    return {"ok": True, "status": build_status(did)}


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def build_c(did, which="current"):
    """The C sources a build was made from (rollback puts them back into the definition)."""
    return (_read_json(os.path.join(paths(did)[which], "build.json")) or {}).get("c")


def build_status(did):
    p = paths(did)
    out = {}
    for k in ("staging", "current", "prev"):
        j = _read_json(os.path.join(p[k], "build.json"))
        out[k] = None if j is None else {x: j.get(x) for x in ("ok", "built_at", "tested_at", "test_ok", "template", "source", "ms")}
        if j is not None:
            out[k]["errors"] = len(j.get("errors") or [])
            out[k]["warnings"] = len(j.get("warnings") or [])
    lp = os.path.join(paths()["logs"], did + ".log")
    out["log_tail"] = _tail(lp, 30)
    return out


def _tail(path, n):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8192))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []


# ------------------------------------------------------------------ sensord
def write_conf(defs):
    """One line per definition with an active build; disabled ones are listed with enabled=0."""
    p = paths()
    os.makedirs(p["logs"], exist_ok=True)
    lines = ["# written by the dev server (t65u) — do not edit by hand",
             "@ctx_dir %s" % ctx_dir(), "@log_dir %s" % p["logs"], "@tz_min %d" % TZ_MIN]
    for d in defs:
        c = d.get("c")
        if not c or d.get("kind") != "sensor":
            continue
        if (d.get("hardware") or {}).get("transport") == "mqtt":
            continue          # MQTT instances are fed by roomiot/mqttsub.py, not by a polling plugin
        exe = os.path.join(paths(d.get("driver_id") or d["id"])["current"], "plugin")   # one build per driver, shared by its instances
        if not os.path.exists(exe):
            continue
        st = int(d.get("sampling", {}).get("interval_s", 60))
        mn = int(d.get("sampling", {}).get("min_s", 2))
        en = 1 if c.get("enabled") and d.get("mode") in ("real", "simulated", "dry_run") else 0
        line = "%s %d %d %d %d %d %d %s" % (d["id"], en, st * 1000, mn * 1000, 15000, 10000,
                                          1 if c.get("align") else 0, exe)
        if d.get("hardware"):
            import hardware
            cfg = hardware.encode(d["hardware"])
            if cfg:
                line += " " + cfg
        lines.append(line)
    tmp = p["conf"] + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, p["conf"])
    return p["conf"]


def sensord_cmd(cmd, timeout=2.0):
    """One command over sensord's Unix socket → its JSON reply, or {ok: False, running: False}."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(paths()["sock"])
        s.sendall((cmd + "\n").encode())
        buf = b""
        while True:
            b = s.recv(65536)
            if not b:
                break
            buf += b
        j = json.loads(buf.decode("utf-8", "replace") or "{}")
        j.setdefault("running", True)
        return j
    except (OSError, ValueError) as e:
        return {"ok": False, "running": False, "error": "sensord is not running (%s)" % e.__class__.__name__}
    finally:
        s.close()


def sensord_start():
    """Start sensord as this user (setsid + nohup style) if it does not answer. No root."""
    if sensord_cmd("ping").get("running"):
        return {"ok": True, "started": False}
    rt = ensure_runtime()
    if not rt["ok"]:
        return {"ok": False, "error": "runtime build failed", "log": rt.get("log")}
    p = paths()
    # double fork through sh: sensord is re-parented to init, so neither the dev server nor a test
    # runner has to reap it, and restarting the dev server leaves it running.
    with open(p["log"], "ab") as log:
        subprocess.run(["sh", "-c", 'setsid "$0" "$@" < /dev/null >&2 &', os.path.join(p["bin"], "sensord"),
                        "-c", p["conf"], "-s", p["sock"]], stdout=log, stderr=log, timeout=10)
    for _ in range(30):
        time.sleep(0.1)
        st = sensord_cmd("status")
        if st.get("running"):
            return {"ok": True, "started": True, "pid": st.get("pid")}
    return {"ok": False, "error": "sensord did not come up; see %s" % p["log"]}
