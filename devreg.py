"""t52u device registry for the 8081 dev frontend.

One JSON file (``devices.json`` next to devserver.py, NOT under static/) lists every
device the hub knows about. Pages, the nav bar and the Home page are all derived from
it. Several devices may share a type ("1F temp", "2F temp"): a type names a page
*template*; extra instances open the same template with ``?dev=<id>``.

Only the 8081 dev server reads/writes this file. Writes are validated, atomic, and the
previous version is kept as ``devices.json.bak``.
"""
import copy
import json
import os
import re
import threading
import time

PATH = os.environ.get("HUB_DEVICES", os.path.join(os.path.dirname(os.path.abspath(__file__)), "devices.json"))
VERSION = 1
MAX_DEVICES = 32

# type -> what it is and which page template renders it. page None = no page yet.
TYPES = {
    "temp_hum": {"group": "sensor", "template": "index.html", "icon": "🌡️", "models": ["DHT11", "AHT21"]},
    "light":    {"group": "sensor", "template": "light.html", "icon": "💡", "models": ["BH1750"]},
    "air":      {"group": "sensor", "template": "air.html", "icon": "🫧", "models": ["ENS160"]},
    "ir_ac":    {"group": "controller", "template": "ir-ac.html", "icon": "❄️", "models": ["IR LED"]},
    "rf433":    {"group": "controller", "template": None, "icon": "📡", "models": ["433 MHz"]},
    # t53u: user pages built with "Add page" — rendered by the generic page.html?id=<id>
    "custom":   {"group": "page", "template": "page.html", "icon": "", "models": []},
}
# t53u: values a user page can show. src = the built-in device that produces it.
VALUES = {
    "temp":       {"src": "temp",  "unit": "°C"},
    "hum":        {"src": "temp",  "unit": "%RH"},
    "feels_like": {"src": "temp",  "unit": "°C"},
    "lux":        {"src": "light", "unit": "lx"},
    "eco2":       {"src": "air",   "unit": "ppm"},
    "tvoc":       {"src": "air",   "unit": "ppb"},
    "aqi":        {"src": "air",   "unit": ""},
}
MAX_TILES, MAX_CHARTS, MAX_SERIES = 8, 6, 4
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# real = live data from the board (/api via 8080); simulated = deterministic demo data in
# the browser; not_wired = UI + logic exist, hardware path is a dry run; planned = placeholder.
SOURCES = ("real", "simulated", "not_wired", "planned")
PAGES = ("index.html", "light.html", "air.html", "ir-ac.html", "page.html")
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
PAGE_RE = re.compile(r"^(index|light|air|ir-ac)\.html(\?dev=[a-z][a-z0-9_-]{0,31})?$|^page\.html\?id=[a-z][a-z0-9_-]{0,31}$")

DEFAULT = {
    "version": VERSION,
    "devices": [
        {"id": "temp", "sensor": "aht20", "type": "temp_hum", "name": "", "icon": "🌡️", "page": "index.html",
         "nav": {"visible": True, "order": 1}, "builtin": True,
         # t88u (op0-roomiot): the room sensor is the standalone AHT20 on I2C1 (sensord); /api/current is served locally.
         "source": {"kind": "real", "model": "AHT20", "api": "/api/current"}},
        {"id": "ac", "sensor": "ir-led", "type": "ir_ac", "name": "", "icon": "❄️", "page": "ir-ac.html",
         "nav": {"visible": True, "order": 2}, "builtin": True,
         "source": {"kind": "not_wired", "model": "IR LED (dry-run)"}},
        {"id": "light", "sensor": "bh1750", "type": "light", "name": "", "icon": "💡", "page": "light.html",
         "nav": {"visible": True, "order": 3}, "builtin": True,
         "source": {"kind": "real", "model": "BH1750"}},
        {"id": "air", "sensor": "ens160", "type": "air", "name": "", "icon": "🫧", "page": "air.html",
         "nav": {"visible": True, "order": 4}, "builtin": True,
         "source": {"kind": "real", "model": "ENS160"}},
        {"id": "rf433", "sensor": "rf433", "type": "rf433", "name": "", "icon": "📡", "page": None,
         "nav": {"visible": False, "order": 5}, "builtin": True,
         "source": {"kind": "planned", "model": "RF 433MHz"}},
    ],
}

_DEFAULT_BY_ID = {d["id"]: d for d in DEFAULT["devices"]}

# t59u: sensor definitions (sensors/*.json via sensordefs.py) say what each device IS.
# Built-in devices take their model from their definition; other devices may link one
# with "sensor": "<definition id>". If the definitions cannot be loaded at all, the
# built-in defaults above are used unchanged.
try:
    import sensordefs as _sd
except Exception:  # noqa: BLE001
    _sd = None
MODE_TO_KIND = {"real": "real", "simulated": "simulated", "dry_run": "not_wired", "planned": "planned"}
DEF_TYPE_OK = {"temp_hum": ("temp_hum",), "light": ("light",), "air": ("air",), "ir_ac": ("ir_ac",),
               "rf433": ("rf433",), "custom": ()}


def _defs():
    if _sd is None:
        return {}
    try:
        return {d["id"]: d for d in _sd.load_all()["defs"]}
    except Exception:  # noqa: BLE001
        return {}


def primary_sensors():
    """Definition ids that back the built-in devices (their values keep the plain keys temp / hum / lux ...)."""
    return {d["sensor"] for d in DEFAULT["devices"]}


def values_catalog(defs=None):
    """VALUES plus the values of every other simulated or real sensor definition, keyed
    '<definition id>.<value key>' so user pages and downloads can use them (t88u: also real
    sensors such as the AHT21 combo board; the built-in devices' own sensors keep plain keys)."""
    out = dict(VALUES)
    defs = _defs() if defs is None else defs
    prim = primary_sensors()
    for d in defs.values():
        if d["id"] in prim or d.get("kind") != "sensor" or d.get("mode") not in ("simulated", "real"):
            continue
        for v in d["values"]:
            out[d["id"] + "." + v["key"]] = {"src": d["id"], "unit": v["unit"]}
    return out
_lock = threading.Lock()


class RegistryError(ValueError):
    pass


def _s(v, n, field):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise RegistryError("%s must be text" % field)
    v = v.strip()
    if len(v) > n:
        raise RegistryError("%s is longer than %d characters" % (field, n))
    if any(ord(c) < 32 for c in v):
        raise RegistryError("%s has control characters" % field)
    return v


def validate(doc):
    """Return a clean copy of ``doc`` or raise RegistryError. Unknown keys are dropped."""
    if not isinstance(doc, dict) or not isinstance(doc.get("devices"), list):
        raise RegistryError("expected {\"devices\": [...]}")
    devs = doc["devices"]
    if len(devs) > MAX_DEVICES:
        raise RegistryError("at most %d devices" % MAX_DEVICES)
    builtin_ids = {d["id"] for d in DEFAULT["devices"]}
    defs = _defs()
    catalog = values_catalog(defs)
    seen, out = set(), []
    for i, d in enumerate(devs):
        if not isinstance(d, dict):
            raise RegistryError("device %d is not an object" % (i + 1))
        did = d.get("id")
        if not isinstance(did, str) or not ID_RE.match(did):
            raise RegistryError("device %d: id must be a-z, 0-9, _ or - (max 32)" % (i + 1))
        if did in seen:
            raise RegistryError("duplicate id '%s'" % did)
        seen.add(did)
        typ = d.get("type")
        if typ not in TYPES:
            raise RegistryError("%s: unknown type '%s'" % (did, typ))
        tmpl = TYPES[typ]["template"]
        page = d.get("page")
        if page in ("", None):
            page = None
        elif not isinstance(page, str) or not PAGE_RE.match(page):
            raise RegistryError("%s: page must be one of the page templates" % did)
        if page is not None and (tmpl is None or page.split("?")[0] != tmpl):
            raise RegistryError("%s: a %s device uses %s" % (did, typ, tmpl or "no page yet"))
        src = d.get("source") or {}
        if not isinstance(src, dict):
            raise RegistryError("%s: source must be an object" % did)
        kind = src.get("kind")
        if kind not in SOURCES:
            raise RegistryError("%s: source.kind must be one of %s" % (did, ", ".join(SOURCES)))
        # t79u (op0-roomiot): temp_hum, light and air all have real sensors (sensord)
        layout = None
        if typ == "custom":
            if page != "page.html?id=" + did:
                raise RegistryError("%s: a user page lives at page.html?id=%s" % (did, did))
            layout = validate_layout(d.get("layout"), did, catalog)
            used = [v for v in layout["values"] if v in catalog]
            for x in layout.get("derived") or []:
                if x["key"] in layout["values"]:
                    used += x["refs"]
            # t79u: real when every value used comes from a real sensor (built-ins temp / light / air or a real definition)
            kind = "real" if used and all(catalog[v]["src"] in ("temp", "light", "air") or
                                          (defs.get(catalog[v]["src"]) or {}).get("mode") == "real" for v in used) else "simulated"
        elif page and page.startswith("page.html"):
            raise RegistryError("%s: page.html is only for user pages" % did)
        nav = d.get("nav") or {}
        if not isinstance(nav, dict):
            raise RegistryError("%s: nav must be an object" % did)
        order = nav.get("order", i + 1)
        if isinstance(order, bool) or not isinstance(order, (int, float)) or not (-1e6 < order < 1e6):
            raise RegistryError("%s: nav.order must be a number" % did)
        visible = bool(nav.get("visible", True)) and page is not None
        clean = {
            "id": did, "type": typ,
            "name": _s(d.get("name"), 40, did + ": name"),
            "icon": _s(d.get("icon"), 8, did + ": icon") or TYPES[typ]["icon"],
            "page": page,
            "nav": {"visible": visible, "order": order},
            "builtin": did in builtin_ids,
            "source": {"kind": kind,
                       "model": _s(src.get("model"), 40, did + ": source.model")},
        }
        if kind == "real" and typ == "temp_hum":
            clean["source"]["api"] = "/api/current"
        if layout is not None:
            clean["source"]["model"] = ""
            clean["layout"] = layout
        sid = d.get("sensor")
        if did in builtin_ids:
            # built-in devices: name / icon / nav are editable; what they ARE is not
            base = _DEFAULT_BY_ID[did]
            clean["type"] = base["type"]
            clean["page"] = base["page"]
            clean["sensor"] = base["sensor"]
            clean["source"] = copy.deepcopy(base["source"])
            clean["nav"]["visible"] = clean["nav"]["visible"] and base["page"] is not None
            sd = defs.get(base["sensor"])
            if sd and sd.get("model"):
                clean["source"]["model"] = sd["model"]
        elif sid not in (None, ""):
            if not isinstance(sid, str) or not ID_RE.match(sid):
                raise RegistryError("%s: sensor must be a sensor definition id" % did)
            clean["sensor"] = sid
            sd = defs.get(sid)
            if sd:
                if typ not in DEF_TYPE_OK.get(sd["device_type"], ()) and sd["device_type"] != typ:
                    raise RegistryError("%s: sensor '%s' is a %s definition, not %s" % (did, sid, sd["device_type"], typ))
                clean["source"]["model"] = sd["model"]
                kind = MODE_TO_KIND.get(sd["mode"], "planned")
                clean["source"]["kind"] = kind       # t79u: a real definition stays real (sensord)
                clean["source"].pop("api", None)
        out.append(clean)
    # built-in devices can be hidden but never disappear
    for base in DEFAULT["devices"]:
        if base["id"] not in seen:
            extra = copy.deepcopy(base)
            extra["nav"]["order"] = 1e5 + base["nav"]["order"]
            out.append(extra)
    # renumber orders 1..n (stable) so files stay tidy
    out = [x for _, x in sorted(enumerate(out), key=lambda p: (p[1]["nav"]["order"], p[0]))]
    for n, x in enumerate(out, 1):
        x["nav"]["order"] = n
    return {"version": VERSION, "devices": out}


# t61u: derived page readings — "aht21.temp - temp"; t92u: + - * / ( ) and the mathexpr functions (same grammar as static/derive.js)
DERIVED_KEY_RE = re.compile(r"^=[a-z][a-z0-9_]{0,23}$")
_TOK_RE = re.compile(r"\s*(?:(\d+(?:\.\d+)?|\.\d+)|([a-z][a-z0-9_-]*\.[a-z][a-z0-9_]*|[a-z][a-z0-9_]*)|([-+*/()]))")
ALIAS = {"aht20.temp": "temp", "aht20.hum": "hum", "aht20.feels_like": "feels_like", "bh1750.lux": "lux",
         "ens160.eco2": "eco2", "ens160.tvoc": "tvoc", "ens160.aqi": "aqi"}
CHART_TYPES = ("line", "area", "bar", "value")
CHART_RANGES = ("page", "1h", "6h", "1d", "7d")
MAX_DERIVED = 6


def expr_refs(src):
    """Parse a page-level derived expression; return its readings (page keys) or raise ValueError.
    t92u: same whitelisted grammar + functions as per-sensor formulas (mathexpr.page_refs) and static/derive.js."""
    import mathexpr
    try:
        refs = mathexpr.page_refs(src)
    except mathexpr.ExprError as e:
        raise ValueError(str(e))
    out = []
    for r in refs:
        k = ALIAS.get(r, r)
        if k not in out:
            out.append(k)
    return out


def validate_layout(lay, did="page", catalog=None):
    """t53u: what a user page shows. values: which sensor values it uses; tiles: reading
    tiles (value keys, in order); charts: [{title, series:[{value, color}]}]."""
    if not isinstance(lay, dict):
        raise RegistryError("%s: layout is missing" % did)
    vals = lay.get("values")
    if not isinstance(vals, list) or not vals:
        raise RegistryError("%s: choose at least one value" % did)
    catalog = catalog or VALUES
    out_der = []
    der = lay.get("derived") or []
    if not isinstance(der, list) or len(der) > MAX_DERIVED:
        raise RegistryError("%s: at most %d derived readings" % (did, MAX_DERIVED))
    for i, x in enumerate(der):
        f = "%s: derived %d" % (did, i + 1)
        if not isinstance(x, dict) or not isinstance(x.get("key"), str) or not DERIVED_KEY_RE.match(x["key"]):
            raise RegistryError("%s: key must look like =temp_diff" % f)
        if any(o["key"] == x["key"] for o in out_der):
            raise RegistryError("%s: key %s is used twice" % (f, x["key"]))
        try:
            refs = expr_refs(x.get("expr"))
        except ValueError as e:
            raise RegistryError("%s (%s): %s" % (f, x["key"], e))
        bad = [r for r in refs if r not in catalog]
        if bad:
            raise RegistryError("%s (%s): unknown reading %s" % (f, x["key"], ", ".join(bad)))
        col = x.get("color") or "#5b6b7a"
        if not isinstance(col, str) or not COLOR_RE.match(col):
            raise RegistryError("%s: colour must be #rrggbb" % f)
        dec = x.get("decimals", 1)
        if isinstance(dec, bool) or not isinstance(dec, int) or not 0 <= dec <= 6:
            raise RegistryError("%s: decimals must be 0–6" % f)
        out_der.append({"key": x["key"], "label": _s(x.get("label"), 24, f + " label") or x["key"][1:],
                        "unit": _s(x.get("unit"), 12, f + " unit"), "decimals": dec, "color": col.lower(),
                        "expr": x["expr"].strip(), "refs": refs})
    dkeys = {o["key"] for o in out_der}
    out_vals = []
    for v in vals:
        if v in dkeys:
            if v not in out_vals:
                out_vals.append(v)
            continue
        if v not in catalog:
            raise RegistryError("%s: unknown value '%s'" % (did, v))
        if v not in out_vals:
            out_vals.append(v)
    tiles = lay.get("tiles") or []
    if not isinstance(tiles, list) or len(tiles) > MAX_TILES:
        raise RegistryError("%s: at most %d reading tiles" % (did, MAX_TILES))
    for v in tiles:
        if v not in out_vals:
            raise RegistryError("%s: tile value '%s' is not one of the page's values" % (did, v))
    charts = lay.get("charts") or []
    if not isinstance(charts, list) or len(charts) > MAX_CHARTS:
        raise RegistryError("%s: at most %d charts" % (did, MAX_CHARTS))
    if not tiles and not charts:
        raise RegistryError("%s: add at least one tile or chart" % did)
    out_charts = []
    for i, c in enumerate(charts):
        if not isinstance(c, dict):
            raise RegistryError("%s: chart %d is not an object" % (did, i + 1))
        ser = c.get("series")
        if not isinstance(ser, list) or not (1 <= len(ser) <= MAX_SERIES):
            raise RegistryError("%s: chart %d needs 1–%d series" % (did, i + 1, MAX_SERIES))
        out_ser, seen_v = [], set()
        for x in ser:
            if not isinstance(x, dict) or x.get("value") not in out_vals:
                raise RegistryError("%s: chart %d uses a value that is not on the page" % (did, i + 1))
            if x["value"] in seen_v:
                raise RegistryError("%s: chart %d lists '%s' twice" % (did, i + 1, x["value"]))
            seen_v.add(x["value"])
            col = x.get("color")
            if not isinstance(col, str) or not COLOR_RE.match(col):
                raise RegistryError("%s: chart %d: colour must be #rrggbb" % (did, i + 1))
            out_ser.append({"value": x["value"], "color": col.lower()})
        ctype = c.get("type") or "line"
        if ctype not in CHART_TYPES:
            raise RegistryError("%s: chart %d type must be one of %s" % (did, i + 1, ", ".join(CHART_TYPES)))
        crange = c.get("range") or "page"
        if crange not in CHART_RANGES:
            raise RegistryError("%s: chart %d range must be one of %s" % (did, i + 1, ", ".join(CHART_RANGES)))
        out_charts.append({"title": _s(c.get("title"), 40, "%s: chart %d title" % (did, i + 1)), "series": out_ser,
                           "type": ctype, "range": crange})
    out = {"values": out_vals, "tiles": list(tiles), "charts": out_charts}
    if out_der:
        out["derived"] = out_der
    return out


def defaults():
    return copy.deepcopy(DEFAULT)


def load():
    """Registry from disk; the built-in default if the file is missing or invalid."""
    with _lock:
        try:
            with open(PATH, "r", encoding="utf-8") as f:
                doc = json.load(f)
            return validate(doc), None
        except FileNotFoundError:
            return validate(defaults()), None
        except (ValueError, RegistryError) as e:
            return validate(defaults()), "devices.json unreadable, using defaults: %s" % e


def save(doc):
    clean = validate(doc)
    with _lock:
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
            f.write("\n")
        if os.path.exists(PATH):
            try:
                os.replace(PATH, PATH + ".bak")
            except OSError:
                pass
        os.replace(tmp, PATH)
    return clean


def payload():
    doc, warn = load()
    return {"ok": True, "registry": doc, "types": TYPES, "sources": list(SOURCES), "values": values_catalog(),
            "pages": list(PAGES), "warning": warn, "now": int(time.time())}


# ---------------------------------------------------------------- t53u dev settings
# Desired sampling rates. Simulated sensors: applied to their demo generators (pages read
# them). The real DHT11: stored as a wish only — production's sample/store intervals are
# never written from here (needs the owner's explicit approval + the staging routine).
SETTINGS_PATH = os.environ.get("HUB_SETTINGS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev_settings.json"))
SIM_MIN, SIM_MAX = 30, 3600
SETTINGS_DEFAULT = {"version": 1, "sampling": {
    "light": {"interval_s": 60},
    "air": {"interval_s": 60},
    "temp": {"desired_sample_s": None, "desired_store_s": None},
}}


def _int_in(v, lo, hi, field, allow_none=False):
    if v is None and allow_none:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
        raise RegistryError("%s must be a whole number of seconds" % field)
    v = int(v)
    if not (lo <= v <= hi):
        raise RegistryError("%s must be %d–%d s" % (field, lo, hi))
    return v


SIM_DEVICES = {"light": "bh1750", "air": "ens160"}


def sim_limits(defs=None):
    """t59u: per simulated device, the allowed rate comes from its sensor definition
    (sampling.min_s / max_s), kept inside SIM_MIN–SIM_MAX."""
    defs = _defs() if defs is None else defs
    out = {}
    for dev, sid in SIM_DEVICES.items():
        sd = defs.get(sid)
        sm = (sd or {}).get("sampling") or {}
        lo = max(SIM_MIN, int(sm.get("min_s", SIM_MIN)))
        hi = min(SIM_MAX, int(sm.get("max_s", SIM_MAX)))
        if lo > hi:
            lo, hi = SIM_MIN, SIM_MAX
        out[dev] = {"sensor": sid, "model": (sd or {}).get("model"), "min": lo, "max": hi,
                    "interval_s": sm.get("interval_s") if sd and (sd.get("source") or "file") in ("file", "driver") else None}   # t92u: + driver prefs
    return out


def validate_settings(doc, limits=None):
    if not isinstance(doc, dict) or not isinstance(doc.get("sampling"), dict):
        raise RegistryError("expected {\"sampling\": {...}}")
    sm = doc["sampling"]
    out = copy.deepcopy(SETTINGS_DEFAULT)
    limits = limits or {}
    for k in ("light", "air"):
        x = sm.get(k) or {}
        lim = limits.get(k) or {"min": SIM_MIN, "max": SIM_MAX}
        if "interval_s" in x:
            out["sampling"][k]["interval_s"] = _int_in(x["interval_s"], lim["min"], lim["max"], k + ".interval_s")
    t = sm.get("temp") or {}
    out["sampling"]["temp"]["desired_sample_s"] = _int_in(t.get("desired_sample_s"), 2, 3600, "temp.desired_sample_s", True)
    out["sampling"]["temp"]["desired_store_s"] = _int_in(t.get("desired_store_s"), 1, 86400, "temp.desired_store_s", True)
    return out


def load_settings():
    with _lock:
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                out = validate_settings(json.load(f))
        except (FileNotFoundError, ValueError, RegistryError):
            out = copy.deepcopy(SETTINGS_DEFAULT)
    # t59u: a simulated sensor's rate lives in its definition file (sampling.interval_s);
    # dev_settings.json keeps a copy for older pages.
    for dev, lim in sim_limits().items():
        iv = lim.get("interval_s")
        if isinstance(iv, int) and lim["min"] <= iv <= lim["max"]:
            out["sampling"][dev]["interval_s"] = iv
    return out


def save_settings(doc):
    lim = sim_limits()
    clean = validate_settings(doc, lim)
    with _lock:
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, SETTINGS_PATH)
    if _sd is not None:
        for dev, sid in SIM_DEVICES.items():
            iv = clean["sampling"][dev]["interval_s"]
            try:
                import drivers as _drv          # t92u: built-in sensors keep their interval in data/sensor_prefs.json
                if sid in _drv.ids():
                    if _drv.effective(sid)["sampling"]["interval_s"] != iv:
                        _drv.update_prefs(sid, {"sampling": {"interval_s": iv}})
                        try:
                            if os.path.abspath(_drv.PREFS) == os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sensor_prefs.json"):
                                import driverapi           # only the real prefs file drives the running sensord (tests use a temp one)
                                driverapi._apply_sensord()
                        except Exception:  # noqa: BLE001 - sensord picks it up on the next reload/boot
                            pass
                    continue
                d = _sd.get(sid)
                if d and d["sampling"]["interval_s"] != iv:
                    d = copy.deepcopy(d)
                    d["sampling"]["interval_s"] = iv
                    if d.get("source") != "file":
                        _sd.migrate()
                    _sd.save(d)
            except Exception as e:  # noqa: BLE001
                raise RegistryError("rate saved, but sensor %s was not updated: %s" % (sid, e))
    return clean
