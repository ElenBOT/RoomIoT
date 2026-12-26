"""Sensor definitions for the hub (schema_version 1).

t92u: real sensors are defined by drivers/<id>/manifest.json (read-only, in git) merged with
data/sensor_prefs.json (name / interval / enabled / derived readings) - see drivers.py and
docs/driver-guide.md. load_all() turns each of them into the definition shape below (source
"driver"); they cannot be created, replaced, imported or archived through /hub/sensors.
The sensors/*.json files below are only used for the legacy output definitions (IR LED,
RF 433). History of the older design follows.


One JSON file per sensor in ``sensors/<id>.json`` (the sensors/ folder in the project root, NOT under
static/). A definition says what the part is, how it is wired (protocol + pins), how
often it is read, which values it produces, and a small read script (see sensorbox.py
and docs/sensor-definitions-legacy.md) that turns raw bytes into those values.

  * ``load_all()`` never fails: built-in definitions (sensordefs_builtin.BUILTINS) are
    used for any built-in file that is missing or unreadable, so the app keeps working
    with no sensors/ folder at all (a warning says so).
  * ``save()`` validates, writes atomically, keeps the previous file as ``<id>.json.bak``.
  * ``archive()`` moves a user definition to sensors/archive/ (recoverable; built-ins
    cannot be archived). There is no delete.
  * ``migrate()`` writes the built-in files once (never overwrites).
  * Simulated values (``series`` / ``values_now``) are produced by running the
    definition's script in the sandbox, cached per step-aligned timestamp.

Only the 8081 dev server uses this module; production (8080) never reads it.
"""
import copy
import hashlib
import json
import shutil
import os
import paths
import re
import threading
import time

import drivers
import sensorbox
import sensorbuild
import sensordefs_builtin as B
import sensorpipe

SCHEMA_VERSION = 1
DIR = os.environ.get("HUB_SENSORS", os.path.join(paths.ROOT, "sensors"))
MAX_DEFS = 32
MAX_VALUES = 8
MAX_PINS = 8
MAX_FILE = 64 * 1024
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
GPIO_RE = re.compile(r"^P([A-G])([0-9]{1,2})$")
RESERVED_IDS = ("export", "templates", "values", "import", "test", "check", "archive", "series", "new", "conflicts", "pinmap", "readings")
KINDS = ("sensor", "output")
MODES = ("real", "simulated", "dry_run", "planned")
DEVICE_TYPES = ("temp_hum", "light", "air", "ir_ac", "rf433", "generic")
DIRS = ("in", "out", "inout")
PULLS = ("none", "up", "down")
BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
UART_PORTS = ("ttyS0", "ttyS1", "ttyS2", "ttyS3", "ttyUSB0", "ttyUSB1")
UART_FORMATS = ("8N1", "8E1", "8O1", "7E1", "8N2")

# protocol type -> field: (kind, lo, hi | choices, default, label)
PROTOCOLS = {
    "gpio-1wire": {"label": "GPIO single-wire (DHT type)", "fields": {}, "pin_roles": ["data"]},
    "gpio": {"label": "GPIO digital I/O", "fields": {"carrier_khz": ("num", 0, 1000, None, "Carrier kHz (IR)")}, "pin_roles": None},
    "i2c": {"label": "I²C", "fields": {"bus": ("int", 0, 3, 0, "Bus"), "address": ("int", 0x03, 0x77, 0x40, "Address"),
                                        "speed_khz": ("int", 10, 1000, 100, "Speed kHz")}, "pin_roles": []},
    "spi": {"label": "SPI", "fields": {"bus": ("int", 0, 1, 1, "Bus"), "cs": ("int", 0, 3, 0, "CS"),
                                        "mode": ("int", 0, 3, 0, "Mode"), "speed_hz": ("int", 1000, 50000000, 1000000, "Speed Hz")}, "pin_roles": []},
    "uart": {"label": "UART serial port", "fields": {"port": ("choice", UART_PORTS, None, "ttyS1", "Port"),
                                              "baud": ("choice", BAUDS, None, 9600, "Baud"),
                                              "format": ("choice", UART_FORMATS, None, "8N1", "Format")}, "pin_roles": []},
    "analog": {"label": "Analog (external ADC)", "fields": {"channel": ("int", 0, 7, 0, "Channel"), "bits": ("int", 8, 16, 12, "Resolution bits"),
                                                    "vref": ("num", 0.5, 5.5, 3.3, "Reference V")}, "pin_roles": []},
    "sim": {"label": "Simulated (no hardware)", "fields": {}, "pin_roles": []},
}

# Orange Pi Zero (H2+). t79u (op0-roomiot): the 26-pin header is soldered and I2C0 is in use.
def _pin(name, header, pos, funcs="", note="", populated=True):
    m = GPIO_RE.match(name)
    return {"gpio": name, "num": (ord(m.group(1)) - 65) * 32 + int(m.group(2)), "header": header, "pos": pos,
            "funcs": funcs, "note": note, "populated": populated}


BOARD = {
    "name": "Orange Pi Zero (H2+)",
    "pins": [
        _pin("PA4", "debug", 1, "UART0 TX", "Debug header TX (uart0 is disabled, usable as GPIO)"),
        _pin("PA5", "debug", 2, "UART0 RX", "Debug header RX (uart0 is disabled, usable as GPIO)"),
        _pin("PA12", "26-pin", 3, "I2C0 SDA"),
        _pin("PA11", "26-pin", 5, "I2C0 SCL"),
        _pin("PA6", "26-pin", 7, "PWM1"),
        _pin("PG6", "26-pin", 8, "UART1 TX"),
        _pin("PG7", "26-pin", 10, "UART1 RX"),
        _pin("PA1", "26-pin", 11, "UART2 RX"),
        _pin("PA7", "26-pin", 12, ""),
        _pin("PA0", "26-pin", 13, "UART2 TX"),
        _pin("PA3", "26-pin", 15, "UART2 CTS"),
        _pin("PA19", "26-pin", 16, "I2C1 SDA"),
        _pin("PA18", "26-pin", 18, "I2C1 SCL"),
        _pin("PA15", "26-pin", 19, "SPI1 MOSI"),
        _pin("PA16", "26-pin", 21, "SPI1 MISO"),
        _pin("PA2", "26-pin", 22, "UART2 RTS"),
        _pin("PA14", "26-pin", 23, "SPI1 CLK"),
        _pin("PA13", "26-pin", 24, "SPI1 CS0"),
        _pin("PA10", "26-pin", 26, ""),
    ],
    "reserved": {17: "PA17 status LED (orangepi:red:status)"},
    "i2c": {0: {"scl": "PA11", "sda": "PA12"}, 1: {"scl": "PA18", "sda": "PA19"}},
    "spi": {1: {"clk": "PA14", "mosi": "PA15", "miso": "PA16", "cs0": "PA13"}},
    "uart": {"ttyS0": {"tx": "PA4", "rx": "PA5"}, "ttyS1": {"tx": "PG6", "rx": "PG7"}, "ttyS2": {"tx": "PA0", "rx": "PA1"}},
    "has_i2c_dev": True,
}
PIN_BY_NAME = {p["gpio"]: p for p in BOARD["pins"]}
BUILTIN_IDS = [d["id"] for d in B.BUILTINS]
_BUILTIN = {d["id"]: d for d in B.BUILTINS}
# built-in definitions: what each one IS (and the values pages rely on) cannot change
LOCKED = {
    "aht20": {"fields": ("id", "kind", "device_type"), "values": ("temp", "hum", "feels_like")},
    "aht21": {"fields": ("id", "kind", "device_type"), "values": ("temp", "hum", "feels_like")},
    "bh1750": {"fields": ("id", "kind", "device_type"), "values": ("lux",)},
    "ens160": {"fields": ("id", "kind", "device_type"), "values": ("eco2", "tvoc", "aqi")},
    "ir-led": {"fields": ("id", "kind", "device_type", "mode"), "values": ()},
    "rf433": {"fields": ("id", "kind", "device_type", "mode"), "values": ()},
}
_lock = threading.Lock()


PALETTE = ("#2563eb", "#c2410c", "#7c3aed", "#0f766e", "#b45309", "#be185d", "#4d7c0f", "#0369a1")
REF_RE = re.compile(r"^([a-z][a-z0-9_-]{0,31})\.([a-z][a-z0-9_]{0,23})$")
# hooks set by the dev server: latest temp/hum reading / its history (t79u: from the sensord pipeline)
REAL_LATEST = None   # () -> {"ts", "temp", "hum"} or None
REAL_SERIES = None   # (frm, to) -> [(ts, temp, hum), ...]


class DefError(ValueError):
    def __init__(self, msg, field=None, line=None, errors=None):
        super().__init__(msg)
        self.field, self.line, self.errors = field, line, errors

    def as_dict(self):
        d = {"ok": False, "error": str(self)}
        if self.field:
            d["field"] = self.field
        if self.line:
            d["line"] = self.line
        if self.errors:
            d["script_errors"] = self.errors
        return d


def _s(v, n, field, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise DefError("%s must be text" % field, field)
    v = v.strip()
    if required and not v:
        raise DefError("%s is required" % field, field)
    if len(v) > n:
        raise DefError("%s is longer than %d characters" % (field, n), field)
    if any(ord(c) < 32 and c not in "\n\t" for c in v) or ("\n" in v and n < 200):
        raise DefError("%s has control characters" % field, field)
    return v


def _num(v, lo, hi, field, integer=False, allow_none=False):
    if v is None and allow_none:
        return None
    if isinstance(v, str) and integer and re.match(r"^0x[0-9a-fA-F]+$", v.strip()):
        v = int(v.strip(), 16)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise DefError("%s must be a number" % field, field)
    if integer and v != int(v):
        raise DefError("%s must be a whole number" % field, field)
    if not (lo <= v <= hi):
        raise DefError("%s must be %s–%s" % (field, _fmt(lo), _fmt(hi)), field)
    return int(v) if integer else (int(v) if v == int(v) else float(v))


def _fmt(x):
    return str(x)


def gpio_num(name):
    m = GPIO_RE.match(name or "")
    if not m or int(m.group(2)) > 31:
        return None
    return (ord(m.group(1)) - 65) * 32 + int(m.group(2))


def validate(doc, check_script=True):
    """Return a clean definition or raise DefError. Unknown keys are dropped."""
    if not isinstance(doc, dict):
        raise DefError("a definition must be a JSON object")
    sv = doc.get("schema_version", SCHEMA_VERSION)
    if sv != SCHEMA_VERSION:
        raise DefError("schema_version %r is not supported (this hub reads %d)" % (sv, SCHEMA_VERSION), "schema_version")
    did = doc.get("id")
    if not isinstance(did, str) or not ID_RE.match(did):
        raise DefError("id must be a-z, 0-9, _ or - (start with a letter, max 32)", "id")
    if did in RESERVED_IDS:
        raise DefError("'%s' is a reserved word — pick another id" % did, "id")
    out = {"schema_version": SCHEMA_VERSION, "id": did,
           "name": _s(doc.get("name"), 40, "name", True),
           "model": _s(doc.get("model"), 40, "model", True),
           "vendor": _s(doc.get("vendor"), 40, "vendor"),
           "notes": _s(doc.get("notes"), 600, "notes")}
    kind = doc.get("kind", "sensor")
    if kind not in KINDS:
        raise DefError("kind must be sensor or output", "kind")
    out["kind"] = kind
    dt = doc.get("device_type", "generic")
    if dt not in DEVICE_TYPES:
        raise DefError("device_type must be one of %s" % ", ".join(DEVICE_TYPES), "device_type")
    out["device_type"] = dt
    mode = doc.get("mode", "dry_run")
    if mode not in MODES:
        raise DefError("mode must be one of %s" % ", ".join(MODES), "mode")
    # t79u: real = read by the definition's C plugin (startup/acquire) in sensord
    out["mode"] = mode
    # protocol
    p = doc.get("protocol")
    if not isinstance(p, dict) or p.get("type") not in PROTOCOLS:
        raise DefError("protocol.type must be one of %s" % ", ".join(PROTOCOLS), "protocol.type")
    spec = PROTOCOLS[p["type"]]
    proto = {"type": p["type"]}
    for f, (k, a, b, dflt, _lbl) in spec["fields"].items():
        v = p.get(f, dflt)
        fld = "protocol." + f
        if v is None and dflt is None:
            continue
        if k == "choice":
            if v not in a:
                raise DefError("%s must be one of %s" % (fld, ", ".join(str(x) for x in a)), fld)
            proto[f] = v
        else:
            proto[f] = _num(v, a, b, fld, integer=(k == "int"))
    out["protocol"] = proto
    # pins
    pins = doc.get("pins") or []
    if not isinstance(pins, list) or len(pins) > MAX_PINS:
        raise DefError("pins: at most %d" % MAX_PINS, "pins")
    clean_pins, roles = [], set()
    for i, x in enumerate(pins):
        fld = "pins[%d]" % i
        if not isinstance(x, dict):
            raise DefError("%s is not an object" % fld, fld)
        role = _s(x.get("role"), 16, fld + ".role", True)
        if not KEY_RE.match(role):
            raise DefError("%s.role must be a-z, 0-9, _ (e.g. data, tx, rx, int)" % fld, fld + ".role")
        if role in roles:
            raise DefError("pin role '%s' is listed twice" % role, fld + ".role")
        roles.add(role)
        g = (x.get("gpio") or "").strip().upper() if isinstance(x.get("gpio"), str) else x.get("gpio")
        if g in ("", None):
            if mode not in ("planned", "dry_run", "simulated"):
                raise DefError("%s (%s): choose a GPIO" % (fld, role), fld + ".gpio")
            num = None
            g = ""
        else:
            num = gpio_num(g) if isinstance(g, str) else None
            if num is None:
                raise DefError("%s: GPIO must look like PA5 / PG7 (bank A–G, 0–31)" % fld, fld + ".gpio")
            if x.get("num") not in (None, num):
                raise DefError("%s: %s is GPIO number %d, not %s" % (fld, g, num, x.get("num")), fld + ".num")
        d = x.get("dir", "in")
        if d not in DIRS:
            raise DefError("%s.dir must be in, out or inout" % fld, fld + ".dir")
        pu = x.get("pull", "none")
        if pu not in PULLS:
            raise DefError("%s.pull must be none, up or down" % fld, fld + ".pull")
        cp = {"role": role, "gpio": g, "num": num, "dir": d, "pull": pu}
        lb = _s(x.get("label"), 12, fld + ".label")
        if lb:
            cp["label"] = lb          # t61u: what the wire is (SCL, SDA, DAT, ...)
        clean_pins.append(cp)
    need = spec["pin_roles"] or []
    for r in need:
        if r not in roles:
            raise DefError("protocol %s needs a '%s' pin" % (p["type"], r), "pins")
    out["pins"] = clean_pins
    # sampling
    sm = doc.get("sampling") or {}
    if not isinstance(sm, dict):
        raise DefError("sampling must be an object", "sampling")
    lo = _num(sm.get("min_s", 30), 1, 86400, "sampling.min_s", True)
    hi = _num(sm.get("max_s", 3600), 1, 86400, "sampling.max_s", True)
    if lo > hi:
        raise DefError("sampling.min_s must be ≤ max_s", "sampling.min_s")
    iv = _num(sm.get("interval_s", max(lo, 60) if hi >= 60 else lo), lo, hi, "sampling.interval_s", True)
    out["sampling"] = {"interval_s": iv, "min_s": lo, "max_s": hi}
    # values
    vals = doc.get("values") or []
    if not isinstance(vals, list) or len(vals) > MAX_VALUES:
        raise DefError("values: at most %d" % MAX_VALUES, "values")
    if kind == "sensor" and not vals:
        raise DefError("a sensor needs at least one value", "values")
    cv, keys = [], set()
    for i, v in enumerate(vals):
        fld = "values[%d]" % i
        if not isinstance(v, dict):
            raise DefError("%s is not an object" % fld, fld)
        k = v.get("key")
        if not isinstance(k, str) or not KEY_RE.match(k):
            raise DefError("%s.key must be a-z, 0-9, _ (start with a letter, max 24)" % fld, fld + ".key")
        if k in keys:
            raise DefError("value key '%s' is listed twice" % k, fld + ".key")
        keys.add(k)
        vmin = _num(v.get("min"), -1e9, 1e9, fld + ".min", allow_none=True)
        vmax = _num(v.get("max"), -1e9, 1e9, fld + ".max", allow_none=True)
        if vmin is not None and vmax is not None and vmin > vmax:
            raise DefError("%s: min must be ≤ max" % fld, fld + ".min")
        col = v.get("color") or "#5b6b7a"
        if not isinstance(col, str) or not COLOR_RE.match(col):
            raise DefError("%s.color must be #rrggbb" % fld, fld + ".color")
        item = {"key": k, "label": _s(v.get("label"), 24, fld + ".label") or k,
                "unit": _s(v.get("unit"), 12, fld + ".unit"),
                "min": vmin, "max": vmax,
                "decimals": _num(v.get("decimals", 1), 0, 6, fld + ".decimals", True),
                "color": col.lower()}
        rs = v.get("script")
        if rs not in (None, ""):
            if not isinstance(rs, str):
                raise DefError("%s.script must be text" % fld, fld + ".script")
            rs = rs.replace("\r\n", "\n").replace("\t", "    ")
            if check_script:
                errs = sensorbox.check(rs)
                if errs:
                    e = errs[0]
                    raise DefError("reading %s script line %s: %s" % (k, e.get("line"), e["message"]),
                                   fld + ".script", e.get("line"), errs)
            item["script"] = rs        # t61u: this reading's own read(ctx) -> number (fallback pipeline)
        gs = v.get("get")
        if gs in (None, ""):
            gs = sensorpipe.default_get(did, k)
        if not isinstance(gs, str) or len(gs) > 8192:
            raise DefError("%s.get must be text (max 8 kB)" % fld, fld + ".get")
        gs = gs.replace("\r\n", "\n").replace("\t", "    ")
        if check_script:
            errs = sensorbox.check(gs, "get")
            if not errs:
                try:
                    sensorpipe.deps(gs)
                except sensorpipe.PipeError as e:
                    errs = [{"message": str(e), "line": None, "col": None}]
            if errs:
                e = errs[0]
                raise DefError("reading %s get() line %s: %s" % (k, e.get("line"), e["message"]), fld + ".get", e.get("line"), errs)
        item["get"] = gs               # t65u: get() on the server, reads sensor_ctx
        cv.append(item)
    out["values"] = cv
    # script
    src = doc.get("script")
    if not isinstance(src, str):
        raise DefError("script must be text", "script")
    src = src.replace("\r\n", "\n").replace("\t", "    ")
    if check_script:
        errs = sensorbox.check(src)
        if errs:
            e = errs[0]
            raise DefError("script line %s: %s" % (e.get("line"), e["message"]), "script", e.get("line"), errs)
    out["script"] = src
    test = doc.get("test") or {}
    mock = test.get("mock") if isinstance(test, dict) else None
    if mock is not None and not isinstance(mock, dict):
        raise DefError("test.mock must be an object", "test.mock")
    mj = json.dumps(mock or {})
    if len(mj) > 8192:
        raise DefError("test.mock is larger than 8 kB", "test.mock")
    out["test"] = {"mock": json.loads(mj)}
    col = doc.get("color") or PALETTE[sum(map(ord, did)) % len(PALETTE)]
    if not isinstance(col, str) or not COLOR_RE.match(col):
        raise DefError("color must be #rrggbb", "color")
    out["color"] = col.lower()          # t61u: the sensor's colour on the pinout
    try:                                # t65u: startup()/acquire() in C for sensord
        out["c"] = sensorbuild.validate_c(doc.get("c"), did) if doc.get("c") is not None else sensorbuild.default_c(out)
    except ValueError as e:
        raise DefError(str(e), "c")
    if check_script:
        refs_of(out)                    # value("x.y") must use literal names
    # built-ins: what they ARE stays fixed
    if did in LOCKED:
        base = _BUILTIN[did]
        labels = {p["role"]: p["label"] for p in out.get("pins") or [] if p.get("label")}
        for f in LOCKED[did]["fields"]:
            if f in base:
                out[f] = copy.deepcopy(base[f])
        for p in out.get("pins") or []:          # t61u: the wire labels stay editable
            if p["role"] in labels:
                p["label"] = labels[p["role"]]
        have = [v["key"] for v in out["values"]]
        for k in LOCKED[did]["values"]:
            if k not in have:
                raise DefError("built-in %s must keep the value '%s' (pages use it)" % (did, k), "values")
    out["builtin"] = did in LOCKED
    return out


def builtin(did):
    return validate(copy.deepcopy(_BUILTIN[did])) if did in _BUILTIN else None


def _path(did):
    return os.path.join(DIR, did + ".json")


def _read_file(path):
    if os.path.getsize(path) > MAX_FILE:
        raise DefError("file is larger than %d kB" % (MAX_FILE // 1024))
    with open(path, "r", encoding="utf-8") as f:
        return validate(json.load(f))


def driver_ids():
    try:
        return set(drivers.ids())
    except Exception:  # noqa: BLE001
        return set()


def _driver_defs(warns):
    out = []
    try:
        ms, w = drivers.manifests()
        warns.extend(w)
        prefs = drivers.load_prefs()
        for sid in sorted(ms):
            out.append(drivers.to_def(drivers.effective(sid, ms, prefs)))
    except Exception as e:  # noqa: BLE001
        warns.append("drivers/ unreadable: %s" % e)
    return out


def load_all():
    """{"defs": [...], "warnings": [...]} — never raises. t92u: drivers/ first, then legacy files."""
    with _lock:
        defs, warns, seen = [], [], set()
        for d in _driver_defs(warns):
            defs.append(d)
            seen.add(d["id"])
        names = []
        try:
            names = sorted(n for n in os.listdir(DIR) if n.endswith(".json"))
        except FileNotFoundError:
            warns.append("sensors/ folder missing — using the built-in definitions")
        except OSError as e:
            warns.append("sensors/ unreadable (%s) — using the built-in definitions" % e)
        for n in names:
            did = n[:-5]
            path = os.path.join(DIR, n)
            if did in seen:          # t92u: a driver manifest replaces the old definition file
                continue
            try:
                d = _read_file(path)
                if d["id"] != did:
                    raise DefError("id '%s' does not match the file name" % d["id"])
                d["source"] = "file"
            except (ValueError, OSError) as e:
                if did in _BUILTIN:
                    d = builtin(did)
                    d["source"] = "builtin-fallback"
                    warns.append("%s unreadable (%s) — using the built-in definition" % (n, e))
                else:
                    warns.append("%s skipped: %s" % (n, e))
                    continue
            if len(defs) >= MAX_DEFS:
                warns.append("more than %d definitions — %s ignored" % (MAX_DEFS, n))
                continue
            seen.add(did)
            defs.append(d)
        for did in BUILTIN_IDS:
            if did not in seen:
                d = builtin(did)
                d["source"] = "builtin"
                defs.append(d)
        for d in defs:
            if d.get("source") == "driver":
                continue
            # unchanged built-in script: the browser may use its identical JS copy as a fallback
            d["script_builtin"] = d["id"] in _BUILTIN and d["script"] == _BUILTIN[d["id"]]["script"]
        order = {k: i for i, k in enumerate(BUILTIN_IDS)}
        defs.sort(key=lambda d: (order.get(d["id"], 99), d["id"]))
        return {"defs": defs, "warnings": warns}


def get(did):
    for d in load_all()["defs"]:
        if d["id"] == did:
            return d
    return None


def _strip(d):
    return {k: v for k, v in d.items() if k not in ("builtin", "source", "script_builtin")}


# t60u: the built-in definition files on a board were written (t59u) with Chinese names, notes and value labels.
# This maps exactly those old strings (as \u escapes - it is data to migrate, not UI text) to the English defaults.
LEGACY_ZH = {
    "\u63a5\u5728\u9664\u932f\u6392\u91dd\u4e2d\u9593\u8173 PA5\uff083.3 V\uff09\u3002\u5be6\u969b\u8b80\u53d6\u7531\u6b63\u5f0f\u7ad9 dht11.c \u8ca0\u8cac\uff0c\u6bcf 60 \u79d2\u5b58\u4e00\u7b46\uff1b\u9019\u4efd\u5b9a\u7fa9\u53ea\u63cf\u8ff0\u683c\u5f0f\u8207\u63db\u7b97\u3002": "Wired to the middle pin of the debug header, PA5 (3.3 V). The real reading is done by the production dht11.c, which stores one reading every 60 s; this definition only describes the format and the conversion.",
    "\u9084\u6c92\u63a5\u4e0a\u3002\u8173\u672c\u7522\u751f\u5ba4\u5167\u5149\u7dda\u7684\u6a21\u64ec\u8cc7\u6599\uff08\u767d\u5929\u7a97\u5149 + \u665a\u4e0a\u6aaf\u71c8\uff09\u3002\u4e4b\u5f8c\u63a5\u4e0a\u6642\u628a mode \u6539\u6210 real \u4e26\u63db\u6210 i2c \u8b80\u53d6\u3002": "Not connected yet. The script generates simulated indoor light (window daylight plus a lamp in the evening). Replace it with an I2C read once the sensor is wired.",
    "\u9084\u6c92\u63a5\u4e0a\u3002\u8173\u672c\u7522\u751f\u5ba4\u5167\u6d3b\u52d5\uff08\u65e9\u9910\u3001\u5348\u9910\u3001\u665a\u4e0a\u716e\u98ef\uff09\u9020\u6210\u7684 TVOC / eCO\u2082 \u6a21\u64ec\u8cc7\u6599\u3002": "Not connected yet. The script generates simulated TVOC / eCO₂ from indoor activity (breakfast, lunch, cooking in the evening).",
    "\u8f38\u51fa\u88dd\u7f6e\u3002\u51b7\u6c23\u9059\u63a7\u9801\u7684\u6307\u4ee4\u76ee\u524d\u53ea\u662f\u6a21\u64ec\u767c\u9001\uff08/ctl dry-run\uff09\uff0c\u6c92\u6709\u63a5\u8173\u3001\u6c92\u6709\u767c\u51fa\u7d05\u5916\u7dda\u3002\u8173\u4f4d\u78ba\u8a8d\u5f8c\u518d\u586b\u3002": "Output device. Commands from the AC remote page are only simulated for now (/ctl dry-run): no pin is assigned and no infrared is sent. Fill in the pin once it is decided.",
    "\u9810\u7559\u4f4d\u7f6e\uff0c\u9084\u6c92\u6709\u786c\u9ad4\u8207\u7a0b\u5f0f\u3002": "Placeholder: no hardware or code yet.",
    "\u8b80\u4e00\u500b 16 \u4f4d\u5143\u66ab\u5b58\u5668\u4e26\u63db\u7b97\u3002\u6539 address\u3001\u66ab\u5b58\u5668\u8207\u63db\u7b97\u516c\u5f0f\u3002": "Reads one 16-bit register and scales it. Edit the address, the register and the scaling formula.",
    "\u6c92\u6709\u786c\u9ad4\uff1a\u6bcf\u5929\u4e00\u500b\u9031\u671f\u52a0\u4e0a\u5e73\u6ed1\u96dc\u8a0a\u3002": "No hardware: one cycle per day plus smooth noise.",
    "UART 9600 8N1\u3002\u547d\u4ee4 FF 01 86 00 00 00 00 00 79\uff0c\u56de 9 bytes\u3002": "UART 9600 8N1. Send the command FF 01 86 00 00 00 00 00 79; the reply is 9 bytes.",
    "Orange Pi Zero \u6c92\u6709\u5167\u5efa ADC\uff0c\u8981\u5916\u63a5\uff08\u4f8b\u5982 ADS1115 \u8d70 I\u00b2C\uff09\u3002": "The Orange Pi Zero has no built-in ADC; add an external one (for example an ADS1115 on I²C).",
    "\u7d05\u5916\u7dda\u767c\u5c04\uff08\u51b7\u6c23\u9059\u63a7\uff09": "IR transmitter (AC remote)",
    "RF 433 MHz \u6536\u767c": "RF 433 MHz transceiver",
    "DHT11 \u6eab\u6fd5\u5ea6": "DHT11 temperature & humidity",
    "DHT22 \u6eab\u6fd5\u5ea6": "DHT22 temperature & humidity",
    "AHT21 \u6eab\u6fd5\u5ea6": "AHT21 temperature & humidity",
    "BH1750 \u5149\u5f37\u5ea6": "BH1750 light",
    "ENS160 \u7a7a\u6c23\u54c1\u8cea": "ENS160 air quality",
    "\u6a21\u64ec\u611f\u6e2c\u5668": "Simulated sensor",
    "\u9ad4\u611f\u6eab\u5ea6": "Feels like",
    "\u6eab\u5ea6": "Temperature",
    "\u6fd5\u5ea6": "Humidity",
    "\u7167\u5ea6": "Illuminance",
    "\u6578\u503c": "Value",
}


def _write(clean):
    os.makedirs(DIR, exist_ok=True)
    path = _path(clean["id"])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_strip(clean), f, ensure_ascii=False, indent=2)
        f.write("\n")
    if os.path.exists(path):
        try:
            os.replace(path, path + ".bak")
        except OSError:
            pass
    os.replace(tmp, path)


def save(doc, create=False, others=None):
    """Validate and write one definition. create=True refuses an existing id.
    Returns (clean, conflicts). Conflicts with a 'real' definition block the save."""
    if isinstance(doc, dict) and doc.get("id") in driver_ids():
        raise DefError("'%s' is defined by drivers/%s/manifest.json (read-only). Change its name, interval, "
                       "enabled flag or derived readings with PUT /hub/drivers/%s/prefs." % (doc["id"], doc["id"], doc["id"]), "id")
    clean = validate(doc)
    cur = load_all()["defs"]
    exists = any(d["id"] == clean["id"] for d in cur)
    if create and exists:
        raise DefError("id '%s' already exists — pick another id" % clean["id"], "id")
    if not create and not exists:
        raise DefError("no definition '%s' (use POST /hub/sensors to create)" % clean["id"], "id")
    if not exists and len(cur) >= MAX_DEFS:
        raise DefError("at most %d definitions" % MAX_DEFS)
    rest = [d for d in cur if d["id"] != clean["id"]]
    cyc = ref_cycle(rest + [clean])
    if cyc:
        raise DefError("reference cycle: " + " → ".join(cyc), "values")
    try:
        sensorpipe.check_defs(rest + [clean])          # t65u: get() value() links
    except sensorpipe.PipeError as e:
        raise DefError(str(e), "values")
    for name in refs_of(clean):
        sid, key = name.split(".", 1)
        o = clean if sid == clean["id"] else next((d for d in rest if d["id"] == sid), None)
        if o is None or not any(v["key"] == key for v in o["values"]):
            raise DefError("value(%r): no such sensor reading" % name, "values")
    confl = conflicts(rest + [clean])
    mine = [c for c in confl if clean["id"] in c["defs"]]
    hard = [c for c in mine if c["severity"] == "error"]
    if hard:
        raise DefError("pin conflict: " + hard[0]["message"], "pins")
    with _lock:
        _write(clean)
    clean = dict(clean, source="file",
                 script_builtin=clean["id"] in _BUILTIN and clean["script"] == _BUILTIN[clean["id"]]["script"])
    sim_cache_clear(clean["id"])
    return clean, mine


def archive(did):
    if did in _BUILTIN or did in driver_ids():
        raise DefError("built-in definitions cannot be archived")
    path = _path(did)
    if not os.path.exists(path):
        raise DefError("no definition '%s'" % did)
    with _lock:
        adir = os.path.join(DIR, "archive")
        os.makedirs(adir, exist_ok=True)
        dest = os.path.join(adir, "%s.%s.json" % (did, time.strftime("%Y%m%d-%H%M%S", time.gmtime())))
        os.replace(path, dest)
    sim_cache_clear(did)
    return os.path.relpath(dest, DIR)


def migrate_english():
    """t60u: rename the Chinese default text in the built-in definition FILES to English.
    Only exact matches of the old shipped strings in name / notes / values[].label are changed
    (anything the user typed is left alone). The old file is kept as <id>.json.pre-t60u."""
    done = []
    for did in BUILTIN_IDS:
        path = _path(did)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        n = 0
        for k in ("name", "notes"):
            if isinstance(doc.get(k), str) and doc[k] in LEGACY_ZH:
                doc[k] = LEGACY_ZH[doc[k]]; n += 1
        for v in doc.get("values") or []:
            if isinstance(v, dict) and isinstance(v.get("label"), str) and v["label"] in LEGACY_ZH:
                v["label"] = LEGACY_ZH[v["label"]]; n += 1
        if not n:
            continue
        try:
            with _lock:
                bak = path + ".pre-t60u"
                if not os.path.exists(bak):
                    shutil.copy2(path, bak)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                os.replace(tmp, path)
            done.append(did)
        except OSError:
            pass
    return done


def migrate():
    """Write sensors/<id>.json for every built-in that has no file yet. Never overwrites."""
    made = []
    try:
        os.makedirs(DIR, exist_ok=True)
    except OSError:
        return made
    drv = driver_ids()
    for did in BUILTIN_IDS:
        if did not in drv and not os.path.exists(_path(did)):
            try:
                with _lock:
                    _write(builtin(did))
                made.append(did)
            except OSError:
                pass
    return made


# ------------------------------------------------------------------ pins / conflicts
def claims(d):
    """[(gpio_num, gpio_name, what, share_key)] a definition uses. share_key lets two
    definitions on the same bus share its clock/data lines."""
    out = []
    for p in d.get("pins") or []:
        if p.get("num") is not None:
            out.append((p["num"], p["gpio"], "%s %s" % (d["id"], p["role"]), None))
    pr = d.get("protocol") or {}
    t = pr.get("type")
    if t == "i2c" and pr.get("bus") in BOARD["i2c"]:
        for r, g in BOARD["i2c"][pr["bus"]].items():
            out.append((gpio_num(g), g, "%s I2C%d %s" % (d["id"], pr["bus"], r.upper()), "i2c%d" % pr["bus"]))
    elif t == "spi" and pr.get("bus") in BOARD["spi"]:
        for r, g in BOARD["spi"][pr["bus"]].items():
            if r.startswith("cs") and int(r[2:]) != pr.get("cs", 0):
                continue
            share = None if r.startswith("cs") else "spi%d" % pr["bus"]
            out.append((gpio_num(g), g, "%s SPI%d %s" % (d["id"], pr["bus"], r.upper()), share))
    elif t == "uart" and pr.get("port") in BOARD["uart"]:
        for r, g in BOARD["uart"][pr["port"]].items():
            out.append((gpio_num(g), g, "%s %s %s" % (d["id"], pr["port"], r.upper()), None))
    return out


def conflicts(defs):
    """Pin and bus-address clashes between definitions. severity 'error' when a real
    definition is involved (that pin is actually wired), otherwise 'warning'."""
    res = []
    by = {}
    for d in defs:
        if d.get("mode") == "planned" and not any(p.get("num") is not None for p in d.get("pins") or []):
            continue
        for num, g, what, share in claims(d):
            by.setdefault(num, []).append((d, g, what, share))
    for num, users in sorted(by.items()):
        if num in BOARD["reserved"]:
            for d, g, what, _ in users:
                res.append({"severity": "error", "pin": g, "defs": [d["id"]],
                            "message": "%s: %s is reserved (%s)" % (what, g, BOARD["reserved"][num])})
        for i in range(len(users)):
            for j in range(i + 1, len(users)):
                a, b = users[i], users[j]
                if a[0]["id"] == b[0]["id"]:
                    if a[3] is None or b[3] is None:
                        res.append({"severity": "error", "pin": a[1], "defs": [a[0]["id"]],
                                    "message": "%s and %s use the same pin %s" % (a[2], b[2], a[1])})
                    continue
                if a[3] is not None and a[3] == b[3]:
                    continue  # same bus: shared lines are fine
                # t79u: an error only when both definitions really drive the hardware (two real ones);
                # a dry-run / simulated / planned copy never touches the bus, so it is a warning
                real = a[0].get("mode") == "real" and b[0].get("mode") == "real"
                res.append({"severity": "error" if real else "warning", "pin": a[1], "defs": [a[0]["id"], b[0]["id"]],
                            "message": "%s and %s both use %s" % (a[2], b[2], a[1])})
    addr = {}
    for d in defs:
        pr = d.get("protocol") or {}
        if pr.get("type") == "i2c":
            addr.setdefault((pr.get("bus"), pr.get("address")), []).append(d)
        if pr.get("type") == "analog":
            addr.setdefault(("adc", pr.get("channel")), []).append(d)
    for (bus, a), ds in sorted(addr.items(), key=lambda kv: str(kv[0])):
        if len(ds) > 1:
            real = sum(1 for d in ds if d.get("mode") == "real") >= 2   # t79u: see above
            what = ("I2C%s address 0x%02x" % (bus, a)) if bus != "adc" else ("ADC channel %s" % a)
            res.append({"severity": "error" if real else "warning", "pin": None, "defs": [d["id"] for d in ds],
                        "message": "%s is used by %s" % (what, ", ".join(d["id"] for d in ds))})
    for d in defs:
        for p in d.get("pins") or []:
            if p.get("gpio") and p["gpio"] not in PIN_BY_NAME and p.get("num") not in BOARD["reserved"]:
                res.append({"severity": "warning", "pin": p["gpio"], "defs": [d["id"]],
                            "message": "%s %s: %s is not on this board's headers" % (d["id"], p["role"], p["gpio"])})
            elif p.get("gpio") in PIN_BY_NAME and not PIN_BY_NAME[p["gpio"]]["populated"]:
                res.append({"severity": "info", "pin": p["gpio"], "defs": [d["id"]],
                            "message": "%s %s: %s is on the 26-pin header, which is not soldered on this board" % (d["id"], p["role"], p["gpio"])})
    return res


def conflicts_for(doc):
    """Editor helper: validate a draft (script not checked) and list its clashes with the
    saved definitions. {ok, conflicts} or {ok: False, error, field}."""
    try:
        clean = validate(doc, check_script=False)
    except DefError as e:
        return e.as_dict()
    rest = [d for d in load_all()["defs"] if d["id"] != clean["id"]]
    return {"ok": True, "conflicts": [c for c in conflicts(rest + [clean]) if clean["id"] in c["defs"]],
            "claims": [{"gpio": g, "num": n, "what": w, "shared": s} for n, g, w, s in claims(clean)]}


# ------------------------------------------------------------------ t61u: readings, references
def _scripts(d):
    yield None, d.get("script") or ""
    for v in d.get("values") or []:
        if v.get("script"):
            yield v["key"], v["script"]


def refs_of(d):
    """Names used with value("sensor.key") in a definition's scripts. Raises DefError when
    the argument is not a literal 'sensor.key'."""
    import ast
    out = set()
    for key, src in _scripts(d):
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "value":
                a = n.args[0] if len(n.args) == 1 and not n.keywords else None
                if not (isinstance(a, ast.Constant) and isinstance(a.value, str) and REF_RE.match(a.value)):
                    raise DefError("%sline %d: value() needs one literal 'sensor.key', e.g. value(\"dht11.temp\")"
                                   % ("reading %s " % key if key else "", n.lineno),
                                   "values" if key else "script", n.lineno)
                out.add(a.value)
    return sorted(out)


def ref_cycle(defs):
    """First reference cycle between definitions as a list of ids, or None."""
    g = {}
    for d in defs:
        try:
            g[d["id"]] = sorted({r.split(".")[0] for r in refs_of(d)} - {d["id"]})
        except DefError:
            g[d["id"]] = []
    state, path = {}, []

    def dfs(u):
        state[u] = 1
        path.append(u)
        for w in g.get(u, []):
            if state.get(w) == 1:
                return path[path.index(w):] + [w]
            if w in g and not state.get(w):
                c = dfs(w)
                if c:
                    return c
        state[u] = 2
        path.pop()
        return None
    for u in g:
        if not state.get(u):
            c = dfs(u)
            if c:
                return c
    return None


def _apparent(t, rh):
    import math
    return round(t + 0.33 * ((rh / 100.0) * 6.105 * math.exp(17.27 * t / (237.7 + t))) - 4.0, 1)


def _real_vals(r):
    if not r or r.get("temp") is None:
        return {}
    v = {"temp": r["temp"], "hum": r.get("hum")}
    if r.get("hum") is not None:
        v["feels_like"] = _apparent(r["temp"], r["hum"])
    return v


def _defs_map(defs=None):
    return {d["id"]: d for d in (defs if defs is not None else load_all()["defs"])}


def current(d, tz_min=0, t=None, defs=None, _stack=()):
    """One read of every reading of d now: {"ok", "t", "values"} (real DHT11 = latest stored reading)."""
    t = int(t or time.time())
    if d["id"] in _stack:
        raise DefError("reference cycle: " + " → ".join(list(_stack) + [d["id"]]))
    if d["kind"] != "sensor" or d["mode"] == "planned":
        return {"ok": True, "t": t, "values": {}, "note": "nothing to read (%s)" % d["mode"]}
    if d["mode"] == "simulated":
        st = d["sampling"]["interval_s"]
        ta = t - t % st
        keys, rows = series(d, ta, ta, st, tz_min, defs=defs, _stack=_stack)
        return {"ok": True, "t": ta, "values": dict(zip(keys, rows[0][1:])) if rows else {}}
    if d["mode"] == "real":
        # t79u: real = the C plugin in sensord; no Python / simulated stand-in values
        live = _from_pipe(d)
        if live:
            info = next(iter(live.values()))[1]
            return {"ok": True, "t": int(info.get("ctx_ts") or t), "values": {k: x[0] for k, x in live.items()},
                    "source": "sensord"}
        return {"ok": False, "t": t, "values": {}, "error": "no fresh reading from sensord for %s" % d["id"]}
    job = _job(d, tz_min, defs, _stack, t=t)
    if d["mode"] == "real":
        job["latest"] = REAL_LATEST() if REAL_LATEST else None
    r = sensorbox.run(job)
    if not r.get("ok"):
        e = r.get("error") or {}
        return {"ok": False, "t": t, "values": {}, "error": e.get("message"), "line": e.get("line")}
    vals, _ = _round(d, r["values"])
    return {"ok": True, "t": t, "values": vals}


def _resolve(d, tz_min, defs, _stack, t=None, frm=None, to=None, step=None):
    """Values of the other sensors' readings this definition uses: {name: v} for one time,
    or {name: {str(t): v}} for a series."""
    dm = _defs_map(defs)
    stack = tuple(_stack) + (d["id"],)
    out, cache = {}, {}
    for name in refs_of(d):
        sid, key = name.split(".", 1)
        if sid == d["id"]:
            continue
        o = dm.get(sid)
        if o is None:
            raise DefError("value(%r): there is no sensor '%s'" % (name, sid))
        if not any(v["key"] == key for v in o["values"]):
            raise DefError("value(%r): sensor %s has no reading '%s'" % (name, sid, key))
        if sid in stack:
            raise DefError("reference cycle: " + " → ".join(list(stack) + [sid]))
        if frm is None:
            if sid not in cache:
                cache[sid] = current(o, tz_min, t, defs, stack).get("values", {})
            out[name] = cache[sid].get(key)
        else:
            if sid not in cache:
                if o["mode"] in ("real", "simulated"):   # t79u: real = stored sensord history
                    ks, rows = series(o, frm, to, step, tz_min, defs=defs, _stack=stack)
                    cache[sid] = {str(r[0]): dict(zip(ks, r[1:])) for r in rows}
                else:
                    cache[sid] = {}
            out[name] = {tt: v.get(key) for tt, v in cache[sid].items()}
    return out


def _job(d, tz_min=0, defs=None, _stack=(), t=None, times=None):
    job = {"script": d["script"], "keys": [v["key"] for v in d["values"]], "ctx": _ctx(d),
           "readings": {v["key"]: v["script"] for v in d["values"] if v.get("script")},
           "mock": d["test"]["mock"], "tz_min": tz_min}
    if times is None:
        job["t"] = t or time.time()
        job["refs"] = _resolve(d, tz_min, defs, _stack, t=job["t"])
    else:
        job["times"] = times
        step = (times[1] - times[0]) if len(times) > 1 else d["sampling"]["interval_s"]
        job["ref_rows"] = _resolve(d, tz_min, defs, _stack, frm=times[0], to=times[-1], step=max(1, step))
    return job


PIPE = None      # t65u: sensorpipe.Pipe set by the dev server (sensord → sensor_ctx → get())


def _from_pipe(d):
    """{key: (value, info)} for readings fed by a fresh sensor_ctx doc, else {}."""
    if PIPE is None or d.get("kind") != "sensor":
        return {}
    out = {}
    for v in d["values"]:
        val, info = PIPE.value("%s.%s" % (d["id"], v["key"]), d["sampling"]["interval_s"])
        if info is not None:
            out[v["key"]] = (val, info)
    return out


def reading_api(did, key=None, tz_min=0):
    """GET /hub/sensors/<id>/readings[/<key>]: one read now (sensord pipeline when it is live, else the fallback)."""
    defs = load_all()["defs"]
    d = _defs_map(defs).get(did)
    if d is None:
        raise DefError("no definition '%s'" % did)
    if key is not None and not any(v["key"] == key for v in d["values"]):
        raise DefError("sensor %s has no reading '%s'" % (did, key))
    live = _from_pipe(d)
    if live and (key is None and len(live) == len(d["values"]) or key in live):
        vals = {k: x[0] for k, x in live.items()}
        texts = {k: x[1].get("text") for k, x in live.items() if isinstance(x[1].get("text"), str)}   # t93u: string derived readings
        info = next(iter(live.values()))[1]
        cur = {"ok": True, "t": info.get("ctx_ts"), "values": vals}
        errs = {k: x[1].get("error") for k, x in live.items() if x[1].get("error")}
    else:
        cur, info, errs, texts = current(d, tz_min, defs=defs), {"source": "fallback"}, {}, {}
    items = [{"key": v["key"], "ref": "%s.%s" % (did, v["key"]), "label": v["label"], "unit": v["unit"],
              "color": v["color"], "script": "own" if v.get("script") else "shared",
              "api": "/hub/sensors/%s/readings/%s" % (did, v["key"]), "value": cur.get("values", {}).get(v["key"])}
             for v in d["values"] if key is None or v["key"] == key]
    out = {"ok": cur.get("ok", False), "sensor": did, "mode": d["mode"], "t": cur.get("t"),
           "source": info.get("source"), "status": info.get("status")}
    for it in items:
        if it["key"] in texts:
            it["text"] = texts[it["key"]]
            it.pop("error", None)
            errs.pop(it["key"], None)
        if it["key"] in errs:
            it["error"] = errs[it["key"]]
        it["get"] = True
    if cur.get("error"):
        out["error"] = cur["error"]
    if key is None:
        out["readings"] = items
    else:
        out.update(items[0])
    return out


DEFAULT_READING = 'def read(ctx):\n    # one read of this reading; ctx["shared"] holds what the sensor script returned\n    return ctx["shared"].get("%s")\n'


def with_reading_scripts(doc):
    """t61u: give every reading its own script (the old single read() becomes the shared script)."""
    n = 0
    for v in doc.get("values") or []:
        if isinstance(v, dict) and not v.get("script") and isinstance(v.get("key"), str):
            v["script"] = DEFAULT_READING % v["key"]
            n += 1
    return n


def migrate_c():
    """t65u: add the C part (startup/acquire from a template) and per-reading get() to every
    definition file; the old copy is kept as <id>.json.pre-t65u. Idempotent."""
    done = []
    try:
        names = sorted(n for n in os.listdir(DIR) if n.endswith(".json"))
    except OSError:
        return done
    for n in names:
        path = os.path.join(DIR, n)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get("id"), str):
            continue
        need = doc.get("c") is None or any(isinstance(v, dict) and not v.get("get") for v in doc.get("values") or [])
        if not need:
            continue
        try:
            clean = validate(copy.deepcopy(doc), check_script=False)
        except DefError:
            continue
        doc["c"] = doc.get("c") or clean["c"]
        for v, cv in zip(doc.get("values") or [], clean["values"]):
            if isinstance(v, dict) and not v.get("get"):
                v["get"] = cv["get"]
        try:
            with _lock:
                bak = path + ".pre-t65u"
                if not os.path.exists(bak):
                    shutil.copy2(path, bak)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                os.replace(tmp, path)
            done.append(n[:-5])
        except OSError:
            pass
    return done


def set_c(did, c):
    """t65u: replace only the C part of a saved definition (used by the editor's compile button)."""
    d = get(did)
    if d is None:
        raise DefError("no definition '%s'" % did, "id")
    doc = {k: v for k, v in d.items() if k not in ("builtin", "source", "script_builtin")}
    doc["c"] = dict(d.get("c") or {}, **c)
    clean, _ = save(doc)
    return clean


def migrate_readings():
    """t61u: per-reading scripts in every definition file (old copy kept as <id>.json.pre-t61u)."""
    done = []
    try:
        names = sorted(n for n in os.listdir(DIR) if n.endswith(".json"))
    except OSError:
        return done
    for n in names:
        path = os.path.join(DIR, n)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or not with_reading_scripts(doc):
            continue
        try:
            with _lock:
                bak = path + ".pre-t61u"
                if not os.path.exists(bak):
                    shutil.copy2(path, bak)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                os.replace(tmp, path)
            done.append(n[:-5])
        except OSError:
            pass
    return done


# t61u: the physical headers, for the pinout drawing. Only the 3-pin debug header is soldered;
# the 26-pin header is drawn for planning. The 13-pin expansion header carries USB / audio /
# TV-out / IR-RX only (no general GPIO) and is listed, not claimable.
HEADERS = [
    {"id": "debug", "title": "Debug UART header (soldered)", "rows": 1, "populated": True,
     "pins": [{"pos": 1, "name": "PA4", "func": "UART0 TX"}, {"pos": 2, "name": "PA5", "func": "UART0 RX"},
              {"pos": 3, "name": "GND", "func": ""}]},
    {"id": "26-pin", "title": "26-pin header (soldered)", "rows": 2, "populated": True,
     "pins": [{"pos": i + 1, "name": n, "func": f} for i, (n, f) in enumerate([
         ("3.3V", ""), ("5V", ""), ("PA12", "I2C0 SDA"), ("5V", ""), ("PA11", "I2C0 SCL"), ("GND", ""),
         ("PA6", "PWM1"), ("PG6", "UART1 TX"), ("GND", ""), ("PG7", "UART1 RX"), ("PA1", "UART2 RX"), ("PA7", ""),
         ("PA0", "UART2 TX"), ("GND", ""), ("PA3", "UART2 CTS"), ("PA19", "I2C1 SDA"), ("3.3V", ""), ("PA18", "I2C1 SCL"),
         ("PA15", "SPI1 MOSI"), ("GND", ""), ("PA16", "SPI1 MISO"), ("PA2", "UART2 RTS"), ("PA14", "SPI1 CLK"),
         ("PA13", "SPI1 CS0"), ("GND", ""), ("PA10", "")])]},
    {"id": "13-pin", "title": "13-pin expansion (USB / audio / IR, no GPIO)", "rows": 1, "populated": False,
     "pins": [{"pos": i + 1, "name": n, "func": ""} for i, n in enumerate([
         "5V", "GND", "USB-DM2", "USB-DP2", "USB-DM3", "USB-DP3", "LINEOUT-R", "LINEOUT-L", "TV-OUT",
         "MIC-BIAS", "MIC-N", "MIC-P", "IR-RX"])]},
]


def pin_kind(name):
    if name in ("3.3V", "5V"):
        return "power"
    if name == "GND":
        return "ground"
    return "gpio" if GPIO_RE.match(name) else "other"


def pinmap(defs=None):
    """Who claims each header pin: {headers, owners: {gpio: [{sensor, color, role, label, shared}]}, sensors}."""
    defs = defs if defs is not None else load_all()["defs"]
    owners, sensors = {}, []
    for d in defs:
        lab = {p["gpio"]: (p["role"], p.get("label", "")) for p in d.get("pins") or [] if p.get("gpio")}
        mine = []
        for num, g, what, share in claims(d):
            role, label = lab.get(g, (what.split(" ", 1)[1] if " " in what else what, ""))
            owners.setdefault(g, []).append({"sensor": d["id"], "color": d.get("color"), "role": role,
                                             "label": label, "shared": share})
            mine.append(g)
        sensors.append({"id": d["id"], "name": d["name"], "model": d["model"], "mode": d["mode"],
                        "kind": d["kind"], "color": d.get("color"), "pins": sorted(set(mine), key=mine.index),
                        "readings": [v["key"] for v in d["values"]]})
    heads = copy.deepcopy(HEADERS)
    for h in heads:
        for p in h["pins"]:
            p["kind"] = pin_kind(p["name"])
            if p["name"] in PIN_BY_NAME:
                p["num"] = PIN_BY_NAME[p["name"]]["num"]
            if gpio_num(p["name"]) in BOARD["reserved"]:
                p["reserved"] = BOARD["reserved"][gpio_num(p["name"])]
    return {"ok": True, "board": BOARD["name"], "headers": heads, "owners": owners, "sensors": sensors,
            "note": "I2C0 (pins 3 SDA / 5 SCL on the 26-pin header) carries the AHT21, ENS160 and BH1750; I2C1 (pin 16 SDA / 18 SCL) carries the AHT20."}


# ------------------------------------------------------------------ running scripts
def _ctx(d):
    return {"id": d["id"], "mode": d["mode"], "protocol": d["protocol"],
            "pins": {p["role"]: p["num"] for p in d["pins"]}, "sampling": d["sampling"]}


def _round(d, vals):
    dec = {v["key"]: v["decimals"] for v in d["values"]}
    out, warn = {}, []
    for k, v in vals.items():
        if v is not None:
            v = round(float(v), dec.get(k, 2))
            v = int(v) if dec.get(k, 2) == 0 else v
            spec = next(x for x in d["values"] if x["key"] == k)
            if (spec["min"] is not None and v < spec["min"]) or (spec["max"] is not None and v > spec["max"]):
                warn.append("%s = %s is outside %s–%s %s" % (k, v, spec["min"], spec["max"], spec["unit"]))
        out[k] = v
    return out, warn


def test_read(doc, latest=None, latest_err=None, tz_min=0, t=None):
    """Validate (script errors come back with line numbers) and run read(ctx) once in
    the sandbox. Real DHT11: the frame is rebuilt from the latest STORED reading."""
    try:
        d = validate(doc, check_script=False)
    except DefError as e:
        return dict(e.as_dict(), stage="validate")
    errs = sensorbox.check(d["script"])
    if errs:
        return {"ok": False, "stage": "check", "error": errs[0]["message"], "line": errs[0]["line"], "script_errors": errs}
    for _k, src in _scripts(d):
        if _k is None:
            continue
        errs = sensorbox.check(src)
        if errs:
            return {"ok": False, "stage": "check", "reading": _k, "error": "reading %s: %s" % (_k, errs[0]["message"]),
                    "line": errs[0]["line"], "script_errors": errs}
    try:
        job = _job(d, tz_min, t=t or time.time())
    except DefError as e:
        return dict(e.as_dict(), stage="refs")
    note = None
    if d["id"] == "dht11" or (d["protocol"]["type"] == "gpio-1wire" and d["mode"] == "real"):
        job["latest"] = latest
        note = "real sensor: decoded from the latest stored reading (production dht11.c), /dev/mem not touched"
        if latest is None:
            note += "; no reading available" + (" (%s)" % latest_err if latest_err else "")
    elif d["mode"] == "real":
        note = ("real sensor: read by its C plugin (startup/acquire) in sensord. This Python test read is a dry run "
                "with test.mock data; use Build → Test to run the C plugin on the hardware once")
    elif d["mode"] == "simulated":
        note = "simulated: the script computes the value for the current time"
    elif d["kind"] == "output":
        note = "output device: nothing to read"
    else:
        note = "dry run: bus helpers return test.mock data; writes are recorded, not sent"
    r = sensorbox.run(job)
    out = {"ok": bool(r.get("ok")), "stage": "run", "mode": d["mode"], "note": note,
           "log": r.get("log", []), "writes": r.get("writes", []), "slept_ms": r.get("slept_ms", 0),
           "elapsed_ms": r.get("elapsed_ms")}
    if latest and job.get("latest") is not None:
        out["reading_ts"] = latest.get("ts")
    if r.get("ok"):
        vals, warn = _round(d, r["values"])
        out["values"] = vals
        out["warnings"] = r.get("warnings", []) + warn
        missing = [v["key"] for v in d["values"] if v["key"] not in vals]
        if missing:
            out["warnings"].append("not returned: " + ", ".join(missing))
    else:
        e = r.get("error") or {}
        out.update(error=e.get("message"), line=e.get("line"), error_kind=e.get("kind"))
        if r.get("errors"):
            out["script_errors"] = r["errors"]
    return out


# simulated series: cache per (definition hash, tz, step-aligned t)
SERIES_MAX = 30000
_sim = {}
_sim_lock = threading.Lock()


def _hash(d):
    return hashlib.sha1(json.dumps([d["script"], d["values"], d["protocol"], d["pins"], d["test"], d.get("color")],
                                   sort_keys=True).encode("utf-8")).hexdigest()[:12]


def sim_cache_clear(did=None):
    with _sim_lock:
        for k in [k for k in _sim if did is None or k[0] == did]:
            del _sim[k]


def real_series(d, frm, to, step):
    """t79u: rows [[t, v1, ...]] of a real definition from the stored sensord history
    (data/sensord/history.db), averaged into step-aligned buckets. Only buckets that have
    data are returned: no filled-in or simulated points."""
    keys = [v["key"] for v in d["values"]]
    if PIPE is None or not os.path.exists(PIPE.history_path):
        return keys, []
    refs = ["%s.%s" % (d["id"], k) for k in keys]
    import sqlite3
    with sqlite3.connect("file:%s?mode=ro" % PIPE.history_path, uri=True, timeout=5) as db:
        rows = db.execute("SELECT ts - ts %% ? b, ref, AVG(value) FROM readings WHERE ref IN (%s) AND ts BETWEEN ? AND ? "
                          "GROUP BY b, ref ORDER BY b" % ",".join("?" * len(refs)),
                          [step] + refs + [frm, to + step - 1]).fetchall()
    by = {}
    for b, ref, v in rows:
        if frm - step < b <= to:
            by.setdefault(int(b), {})[ref.split(".", 1)[1]] = v
    out = []
    for b in sorted(by):
        vals, _ = _round(d, by[b])
        out.append([b] + [vals.get(k) for k in keys])
    return keys, out


def series(d, frm, to, step, tz_min=0, defs=None, _stack=()):
    """Rows [[t, v1, v2, ...]] for a simulated (or dry-run) definition, step-aligned times.
    t79u: a real definition returns its stored sensord history instead (real_series)."""
    step = max(1, int(step))
    frm, to = int(frm), int(to)
    t0 = -(-frm // step) * step
    n = (to - t0) // step + 1 if to >= t0 else 0
    if n > SERIES_MAX:
        raise DefError("too many points (%d > %d): use a larger step" % (n, SERIES_MAX))
    if d.get("mode") == "real":
        return real_series(d, frm, to, step)
    times = [t0 + i * step for i in range(max(0, n))]
    keys = [v["key"] for v in d["values"]]
    if d["id"] in _stack:
        raise DefError("reference cycle: " + " → ".join(list(_stack) + [d["id"]]))
    has_refs = any(r.split(".")[0] != d["id"] for r in refs_of(d))
    ck = (d["id"], _hash(d), int(tz_min))
    with _sim_lock:
        cache = _sim.setdefault(ck, {})
        missing = [t for t in times if t not in cache] if not has_refs else list(times)
    if missing:
        job = _job(d, tz_min, defs, _stack, times=missing)
        r = sensorbox.run(job, timeout=sensorbox.SERIES_TIMEOUT_S)
        if not r.get("ok"):
            e = r.get("error") or {}
            raise DefError("script failed: %s" % e.get("message"), "script", e.get("line"))
        with _sim_lock:
            cache = _sim.setdefault(ck, {})
            if len(cache) > 200000:
                cache.clear()
            for row in r["rows"]:
                vals, _ = _round(d, dict(zip(keys, row[1:])))
                cache[row[0]] = [vals.get(k) for k in keys]
            # keep at most 8 cached definitions/time zones
            while len(_sim) > 8:
                del _sim[next(iter(_sim))]
    with _sim_lock:
        cache = _sim.get(ck, {})
        return keys, [[t] + list(cache.get(t, [None] * len(keys))) for t in times]


def values_now(defs, tz_min=0, now=None):
    """{def_id: {"t": aligned, "values": {...}}} for simulated definitions (cached per step)."""
    now = int(now or time.time())
    out = {}
    for d in defs:
        if d["mode"] not in ("simulated", "real") or d["kind"] != "sensor":
            continue
        st = d["sampling"]["interval_s"]
        t = now - now % st
        live = _from_pipe(d)                       # t65u: sensord values when they are live
        if live and len(live) == len(d["values"]) and all(x[0] is not None for x in live.values()):
            out[d["id"]] = {"t": int(next(iter(live.values()))[1].get("ctx_ts") or t),
                            "values": {k: x[0] for k, x in live.items()}, "source": "sensord"}
            continue
        if d["mode"] == "real":                    # t79u: no stand-in values for real sensors
            out[d["id"]] = {"t": t, "values": {}, "error": "no fresh reading from sensord", "source": "sensord"}
            continue
        try:
            keys, rows = series(d, t, t, st, tz_min)
            out[d["id"]] = {"t": t, "values": dict(zip(keys, rows[0][1:])) if rows else {}}
        except DefError as e:
            out[d["id"]] = {"t": t, "error": str(e)}
    return out


# ------------------------------------------------------------------ export / import
BUNDLE_FORMAT = "roomiot-sensors"


def export_one(d):
    return _strip(d)


def export_bundle(defs):
    return {"format": BUNDLE_FORMAT, "schema_version": SCHEMA_VERSION,
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "board": BOARD["name"], "sensors": [_strip(d) for d in defs]}


def parse_import(doc):
    """A single definition or a bundle -> list of raw definitions."""
    if isinstance(doc, dict) and doc.get("format") == BUNDLE_FORMAT:
        if doc.get("schema_version") != SCHEMA_VERSION:
            raise DefError("bundle schema_version %r is not supported" % doc.get("schema_version"))
        items = doc.get("sensors")
        if not isinstance(items, list) or not items:
            raise DefError("bundle has no sensors")
        if len(items) > MAX_DEFS:
            raise DefError("bundle has more than %d sensors" % MAX_DEFS)
        return items
    if isinstance(doc, dict) and "id" in doc:
        return [doc]
    raise DefError("not a sensor definition or a %s bundle" % BUNDLE_FORMAT)


def import_defs(doc, overwrite=False, dry=False):
    """Validate everything first; write only when all items are OK (all-or-nothing).
    Returns {"ok", "results": [{id, action, error?}], "conflicts"}."""
    items = parse_import(doc)
    # built-ins with no file yet (in-memory fallback) do not count as existing
    cur = {d["id"]: d for d in load_all()["defs"] if d.get("source") == "file"}
    allcur = {d["id"]: d for d in load_all()["defs"]}
    results, clean, ok = [], [], True
    seen = set()
    for i, raw in enumerate(items):
        rid = raw.get("id") if isinstance(raw, dict) else None
        try:
            c = validate(raw)
            if c["id"] in seen:
                raise DefError("listed twice in the import")
            seen.add(c["id"])
            if c["id"] in cur and not overwrite:
                raise DefError("'%s' already exists (import with overwrite, or change its id)" % c["id"], "id")
            action = "replace" if c["id"] in cur else "create"
            results.append({"id": c["id"], "action": action})
            clean.append(c)
        except DefError as e:
            ok = False
            results.append(dict(e.as_dict(), id=rid, index=i))
    merged = dict(allcur)
    for c in clean:
        merged[c["id"]] = c
    if len(merged) > MAX_DEFS:
        ok = False
        results.append({"ok": False, "error": "at most %d definitions" % MAX_DEFS})
    confl = conflicts(list(merged.values())) if clean else []
    hard = [c for c in confl if c["severity"] == "error" and set(c["defs"]) & {x["id"] for x in clean}]
    if hard:
        ok = False
    if ok and not dry:
        with _lock:
            for c in clean:
                _write(c)
        for c in clean:
            sim_cache_clear(c["id"])
    return {"ok": ok, "dry_run": dry, "results": results,
            "conflicts": [c for c in confl if set(c["defs"]) & {x["id"] for x in clean}],
            "written": [c["id"] for c in clean] if ok and not dry else []}


def payload():
    st = load_all()
    return {"ok": True, "schema_version": SCHEMA_VERSION, "defs": st["defs"], "warnings": st["warnings"],
            "conflicts": conflicts(st["defs"]), "board": BOARD, "protocols": PROTOCOLS,
            "templates": [{"template": t["template"], "title": t["title"], "model": t["def"]["model"],
                           "protocol": t["def"]["protocol"]["type"]} for t in B.TEMPLATES],
            "api": {"namespaces": {k: sorted(v) for k, v in sensorbox.NAMESPACES.items()},
                    "helpers": list(sensorbox.HELPERS), "builtins": list(sensorbox.BUILTINS),
                    "methods": sorted(sensorbox.SAFE_METHODS)},
            "device_sensor": B.DEVICE_SENSOR, "builtin_ids": BUILTIN_IDS, "now": int(time.time())}


def template(name):
    for t in B.TEMPLATES:
        if t["template"] == name:
            doc = copy.deepcopy(t["def"])
            with_reading_scripts(doc)
            return validate(doc)
    return None


def model_for(did, default=None):
    """Model name for a registry device's definition (fallback: default)."""
    try:
        d = get(did)
        return d["model"] if d else default
    except Exception:  # noqa: BLE001
        return default


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--migrate"]:
        print("wrote:", migrate() or "nothing (all files exist)")
    else:
        st = load_all()
        for d in st["defs"]:
            print("%-10s %-9s %-10s %s" % (d["id"], d["mode"], d["protocol"]["type"], d["source"]))
        for w in st["warnings"]:
            print("warning:", w)
