"""t92u: driver manifests (read-only, in git) + user preferences (writable, not in git).

    drivers/<id>/manifest.json   hardware facts written by the developer who added the driver:
                                 model, bus, address, wiring, C plugin, raw readings, sampling
                                 limits, the default derive(raw) function. Never written by the app.
    data/sensor_prefs.json       what the web UI may change: display name, sampling interval,
                                 enabled, derived_py (the sensor's own derive(raw)). Never in git.

Per-sensor derived readings (t93u) are a Python function def derive(raw) -> dict run by
derivepy.py (checked + restricted); values may be numbers or strings.

effective(id) merges the two. A manifest update (git pull) never clobbers user preferences,
and connection overrides are stored separately in preferences; plugin and raw keys stay in the manifest.
See docs/driver-guide.md.
"""
import copy
import json
import os
import re
import threading

import derivepy
import hardware

from paths import ROOT as HERE  # project root (roomiot/paths.py)
DIR = os.environ.get("ROOMIOT_DRIVERS", os.path.join(HERE, "drivers"))
PREFS = os.environ.get("ROOMIOT_PREFS", os.path.join(HERE, "data", "sensor_prefs.json"))

def _prefs_path():
    return os.environ.get("ROOMIOT_PREFS") or PREFS
SCHEMA_VERSION = 1
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
CATEGORIES = ("temp_hum", "light", "air_quality", "generic", "virtual")
PROTOCOLS = ("virtual", "i2c", "spi", "uart", "1wire", "gpio", "analog", "kernel", "usb", "serial", "ble", "mqtt", "wifi")
DRIVER_KINDS = ("c_plugin",)
DEVICE_TYPE = {"temp_hum": "temp_hum", "light": "light", "air_quality": "air", "generic": "generic"}
DEFAULT_PY = "def derive(raw):\n    return {}\n"
PALETTE = ("#0f766e", "#7c3aed", "#b45309", "#be185d", "#4d7c0f", "#0369a1", "#c2410c", "#2563eb")
_lock = threading.Lock()


class DriverError(ValueError):
    def __init__(self, msg, field=None):
        super().__init__(msg)
        self.field = field

    def as_dict(self):
        return {"ok": False, "error": str(self), "field": self.field}


# ------------------------------------------------------------------ manifests
def _req(m, k, typ, where):
    v = m.get(k)
    if not isinstance(v, typ) or (isinstance(v, str) and not v.strip()):
        raise DriverError("%s: '%s' is required (%s)" % (where, k, typ.__name__ if isinstance(typ, type) else "/".join(t.__name__ for t in typ)), k)
    return v


def _meta_ok(meta, where):
    """derived_meta: optional display hints {key: {label?, unit?, digits?, color?}} for keys derive() returns."""
    if not isinstance(meta, dict):
        raise DriverError("%s: derived_meta must be an object" % where, "derived_meta")
    for k, v in meta.items():
        if not KEY_RE.match(str(k)) or not isinstance(v, dict):
            raise DriverError("%s: derived_meta.%s must be an object with a valid key" % (where, k), "derived_meta")
        if not isinstance(v.get("label", ""), str) or len(v.get("label", "")) > 32 or not isinstance(v.get("unit", ""), str) or len(v.get("unit", "")) > 12:
            raise DriverError("%s: derived_meta.%s: label ≤ 32, unit ≤ 12 characters" % (where, k), "derived_meta")
        dg = v.get("digits", 2)
        if isinstance(dg, bool) or not isinstance(dg, int) or not 0 <= dg <= 6:
            raise DriverError("%s: derived_meta.%s.digits must be 0-6" % (where, k), "derived_meta")
        if "color" in v and not COLOR_RE.match(str(v["color"])):
            raise DriverError("%s: derived_meta.%s.color must be #rrggbb" % (where, k), "derived_meta")
    return meta


def validate_manifest(m, did=None):
    where = "drivers/%s/manifest.json" % (did or (m.get("id") if isinstance(m, dict) else "?"))
    if not isinstance(m, dict):
        raise DriverError("%s: not a JSON object" % where)
    sid = _req(m, "id", str, where)
    if not ID_RE.match(sid) or (did and sid != did):
        raise DriverError("%s: id must match the folder name (a-z, 0-9, _)" % where, "id")
    for k in ("model", "default_name"):
        _req(m, k, str, where)
    if m.get("category") not in CATEGORIES:
        raise DriverError("%s: category must be one of %s" % (where, ", ".join(CATEGORIES)), "category")
    if m.get("protocol") not in PROTOCOLS:
        raise DriverError("%s: protocol must be one of %s" % (where, ", ".join(PROTOCOLS)), "protocol")
    hardware.normalize_manifest(m, where, DriverError)
    if m["protocol"] == "i2c":
        if not isinstance(m.get("bus_num"), int) or not re.match(r"^/dev/i2c-\d+$", str(m.get("bus"))):
            raise DriverError("%s: i2c needs bus (\"/dev/i2c-N\") and bus_num" % where, "bus")
        if not re.match(r"^0x[0-7][0-9a-fA-F]$", str(m.get("address"))):
            raise DriverError("%s: i2c address must look like \"0x38\"" % where, "address")
    if not isinstance(m.get("pins", []), list):
        raise DriverError("%s: pins must be a list" % where, "pins")
    s = _req(m, "sampling", dict, where)
    try:
        lo, hi, df = int(s["min_s"]), int(s["max_s"]), int(s["default_s"])
    except (KeyError, TypeError, ValueError):
        raise DriverError("%s: sampling needs default_s, min_s, max_s (seconds)" % where, "sampling")
    if not 1 <= lo <= df <= hi <= 86400:
        raise DriverError("%s: sampling must satisfy 1 ≤ min_s ≤ default_s ≤ max_s ≤ 86400" % where, "sampling")
    drv = _req(m, "driver", dict, where)
    if drv.get("kind") not in DRIVER_KINDS:
        raise DriverError("%s: driver.kind must be one of %s" % (where, ", ".join(DRIVER_KINDS)), "driver")
    pc = _req(drv, "plugin_c", str, where + " driver")
    if pc.startswith("/") or ".." in pc.split("/") or not pc.endswith(".c"):
        raise DriverError("%s: driver.plugin_c must be a relative path to a .c file" % where, "driver")
    if not isinstance(drv.get("depends_on", []), list):
        raise DriverError("%s: driver.depends_on must be a list of sensor ids" % where, "driver")
    rd = _req(m, "readings", list, where)
    keys = []
    for i, r in enumerate(rd):
        if not isinstance(r, dict) or not isinstance(r.get("key"), str) or not KEY_RE.match(r["key"]) or r["key"] in keys:
            raise DriverError("%s: readings[%d] needs a unique key (a-z, 0-9, _)" % (where, i), "readings")
        keys.append(r["key"])
    if not keys:
        raise DriverError("%s: at least one raw reading" % where, "readings")
    if "derived_py" in m and not isinstance(m["derived_py"], str):
        raise DriverError("%s: derived_py must be a string with def derive(raw)" % where, "derived_py")
    try:
        derivepy.check(m.get("derived_py") or DEFAULT_PY)
    except derivepy.DeriveError as e:
        raise DriverError("%s: derived_py: %s" % (where, e), "derived_py")
    _meta_ok(m.get("derived_meta") or {}, where)
    return m


_MANIFEST_CACHE = {"sig": None, "val": None}


def _manifest_sig():
    sig = []
    try:
        names = sorted(os.listdir(DIR))
    except OSError:
        return None
    for n in names:
        p = os.path.join(DIR, n, "manifest.json")
        try:
            st = os.stat(p)
        except OSError:
            continue
        sig.append((n, st.st_mtime_ns, st.st_size))
    return tuple(sig)


def manifests():
    """{id: manifest} for every valid drivers/<id>/manifest.json, plus [warnings]."""
    # t141u-c: cache parsed+validated manifests until a manifest file changes (mtime/size),
    # so page data requests do not re-parse and re-validate every derive() on each call.
    sig = _manifest_sig()
    if sig is not None and _MANIFEST_CACHE["sig"] == sig:
        out, warns = _MANIFEST_CACHE["val"]
        return copy.deepcopy(out), list(warns)
    out, warns = _manifests_uncached()
    if sig is not None:
        _MANIFEST_CACHE["sig"] = sig
        _MANIFEST_CACHE["val"] = (copy.deepcopy(out), list(warns))
    return out, warns


def _manifests_uncached():
    out, warns = {}, []
    try:
        names = sorted(os.listdir(DIR))
    except OSError:
        return out, ["drivers/ folder missing"]
    for n in names:
        if n.startswith("_"):          # t146u: drivers/_removed/ holds archived (removed) sensor folders
            continue
        p = os.path.join(DIR, n, "manifest.json")
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                m = validate_manifest(json.load(f), n)
            out[n] = m
        except (OSError, ValueError) as e:
            warns.append("%s skipped: %s" % (n, e))
    return out, warns


def ids():
    return sorted(manifests()[0])


def manifest(sid):
    return manifests()[0].get(sid)


# ------------------------------------------------------------------ preferences
def load_prefs():
    try:
        with open(_prefs_path(), encoding="utf-8") as f:
            j = json.load(f)
        if isinstance(j, dict) and isinstance(j.get("sensors"), dict):
            return j
    except (OSError, ValueError):
        pass
    return {"schema_version": SCHEMA_VERSION, "sensors": {}}


def _write_prefs(p):
    pp = _prefs_path()
    os.makedirs(os.path.dirname(pp), exist_ok=True)
    tmp = pp + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=2)
        f.write("\n")
    if os.path.exists(pp):
        try:
            os.replace(pp, pp + ".bak")
        except OSError:
            pass
    os.replace(tmp, pp)


def seed_prefs(old_defs):
    """First start after t92u: keep the names / intervals / enabled flags the user had in sensors/<id>.json."""
    with _lock:
        if os.path.exists(_prefs_path()):
            return False
        p = {"schema_version": SCHEMA_VERSION, "sensors": {}}
        ms = manifests()[0]
        for sid, d in (old_defs or {}).items():
            if sid not in ms or not isinstance(d, dict):
                continue
            e = {}
            if isinstance(d.get("name"), str) and d["name"].strip():
                e["name"] = d["name"].strip()[:48]
            iv = (d.get("sampling") or {}).get("interval_s")
            s = ms[sid]["sampling"]
            if isinstance(iv, int) and s["min_s"] <= iv <= s["max_s"]:
                e["sampling"] = {"interval_s": iv}
            c = d.get("c") or {}
            if "enabled" in c:
                e["enabled"] = bool(c["enabled"])
            p["sensors"][sid] = e
        _write_prefs(p)
        return True


INSTANCE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,38}$")   # sensord ids are at most 39 characters
MAX_INSTANCES = 64


def _driver_of(sid, pr, ms):
    did = pr.get("driver_id") if isinstance(pr, dict) else None
    if isinstance(did, str) and did:
        return did
    return sid                      # legacy entry: the sensor id is also the driver id


def instance_drivers(ms=None, prefs=None):
    """{sensor_id: driver_id} for every configured sensor instance.

    drivers/<driver_id>/ is the Driver Pool. Instances live in data/sensor_prefs.json:
      sensors[sensor_id].driver_id   which pool driver the instance uses (missing = sensor_id, legacy)
      removed_instances              auto-instances the user removed (so they are not bootstrapped again)
    A pool driver whose manifest does not say "auto_instance": false is bootstrapped as an instance with
    the same id when it is not listed in sensors and not in removed_instances (legacy installations).
    """
    ms = ms if ms is not None else manifests()[0]
    p = prefs if prefs is not None else load_prefs()
    sensors = p.get("sensors") or {}
    removed = set(x for x in (p.get("removed_instances") or []) if isinstance(x, str))
    out = {}
    for sid, pr in sensors.items():
        if not isinstance(sid, str) or not INSTANCE_RE.match(sid):
            continue
        did = _driver_of(sid, pr if isinstance(pr, dict) else {}, ms)
        if did in ms:
            out[sid] = did
    for did, m in ms.items():
        if m.get("auto_instance", True) is False:
            continue
        if did in sensors or did in removed or did in out:
            continue
        out[did] = did
    return out


def driver_id_of(sid):
    return instance_drivers().get(sid)


def depends_of(m, hw):
    """Pool dependencies of an instance. A driver may declare driver.comp_source_key: the hardware
    field naming the instance whose pool file it reads (ENS160 compensation); it replaces depends_on."""
    d = m.get("driver") or {}
    key = d.get("comp_source_key")
    if key:
        src = (hw or {}).get(key)
        if not isinstance(src, str) or not src:
            src = (m.get("hardware") or {}).get(key) or (d.get("depends_on") or [None])[0]
        return [src] if src else []
    return list(d.get("depends_on") or [])


TIMEOUT_MIN, TIMEOUT_MAX = 5, 86400


def default_timeout(interval_s):
    """Offline timeout default for MQTT instances: max(180 s, 3 x interval)."""
    return max(180, 3 * int(interval_s or 60))


def _sampling_view(s, iv, pr, hw):
    out = {"interval_s": iv, "min_s": int(s["min_s"]), "max_s": int(s["max_s"]), "default_s": int(s["default_s"])}
    t = (pr.get("sampling") or {}).get("timeout_s")
    if not isinstance(t, int) or isinstance(t, bool) or not TIMEOUT_MIN <= t <= TIMEOUT_MAX:
        t = None
    out["timeout_default_s"] = default_timeout(iv)
    out["timeout_s"] = t if t is not None else out["timeout_default_s"]
    out["timeout_custom"] = t is not None
    return out


def effective(sid, ms=None, prefs=None):
    """Manifest + preferences → the config sensord, sensorpipe and the API use (None if no driver)."""
    ms = ms if ms is not None else manifests()[0]
    prefs = prefs if prefs is not None else load_prefs()
    did = instance_drivers(ms, prefs).get(sid)
    m = ms.get(did) if did else None
    if m is None:
        return None
    pr = (prefs.get("sensors") or {}).get(sid) or {}
    s = m["sampling"]
    iv = (pr.get("sampling") or {}).get("interval_s")
    if not isinstance(iv, int) or isinstance(iv, bool) or not s["min_s"] <= iv <= s["max_s"]:
        iv = int(s["default_s"])
    raw = [dict(r) for r in m["readings"]]
    default_py = m.get("derived_py") or DEFAULT_PY
    custom = isinstance(pr.get("derived_py"), str)
    src, derr = (pr["derived_py"] if custom else default_py), None
    if custom:
        try:
            derivepy.check(src)
        except derivepy.DeriveError as e:   # e.g. saved before a rule got stricter: keep the default
            src, derr, custom = default_py, "saved derive(raw) is invalid, the default is used: %s" % e, False
    items = derived_items_of(sid, pr, src, m, raw)
    der = items_as_derived(items, m) if isinstance(pr.get("derived_items"), list) else derived_list(sid, src, m, raw)
    hw_eff = hardware.effective(m, pr)
    if hw_eff.get("transport") == "mqtt" and not hw_eff.get("topic"):
        hw_eff["topic"] = "roomiot/sensors/%s" % sid          # per-instance default topic
    return {"id": sid, "hardware": hw_eff, "pins": hardware.effective_pins(m, pr), "derived_items": items, "derived_items_custom": isinstance(pr.get("derived_items"), list), "name": pr.get("name") or m["default_name"], "model": m["model"], "vendor": m.get("vendor", ""),
            "category": m["category"], "color": pr["color"] if isinstance(pr.get("color"), str) and COLOR_RE.match(pr["color"]) else (m.get("color") or "#5b6b7a"),
            "driver_id": did,
            "sampling": _sampling_view(s, iv, pr, hw_eff),
            "enabled": bool(pr.get("enabled", True)), "description": pr["description"] if isinstance(pr.get("description"), str) else (m.get("description") or ""), "order": int(pr["order"]) if isinstance(pr.get("order"), int) and not isinstance(pr.get("order"), bool) else None, "readings": raw, "derived": der,
            "derived_py": src, "derived_py_default": default_py, "derived_sig": derivepy.SIG,
            "derived_source": "prefs" if custom else "manifest_default", "derived_error": derr,
            "depends_on": depends_of(m, hw_eff), "manifest": m,
            "prefs": copy.deepcopy(pr)}


def effective_all():
    ms, _ = manifests()
    p = load_prefs()
    effs = [effective(sid, ms, p) for sid in sorted(instance_drivers(ms, p))]
    effs = [e for e in effs if e is not None]
    effs.sort(key=lambda e: (e["order"] if e.get("order") is not None else 9999, e["id"]))
    return effs


def set_order(order_ids):
    """Persist sensor display order in data/sensor_prefs.json (t141u)."""
    if not isinstance(order_ids, list) or not all(isinstance(x, str) for x in order_ids):
        raise DriverError("order must be a list of sensor ids", "order")
    ms = instance_drivers()
    seen = set()
    clean = []
    for sid in order_ids:
        if sid in ms and sid not in seen:
            clean.append(sid)
            seen.add(sid)
    for sid in sorted(ms):
        if sid not in seen:
            clean.append(sid)
    with _lock:
        p = load_prefs()
        for idx, sid in enumerate(clean):
            cur = dict(p["sensors"].get(sid) or {})
            cur["order"] = idx + 1
            p["sensors"][sid] = cur
        _write_prefs(p)
    return effective_all()


def update_prefs(sid, patch):
    """Validate and store a partial preference update {name?, sampling?: {interval_s}, enabled?, derived_py?}.
    derived_py = null resets to the manifest default. Returns the new effective config."""
    ms = manifests()[0]
    did = instance_drivers(ms, load_prefs()).get(sid)
    m = ms.get(did) if did else None
    if m is None:
        raise DriverError("no sensor '%s'" % sid, "id")
    if not isinstance(patch, dict):
        raise DriverError("body must be a JSON object")
    bad = set(patch) - {"name", "description", "sampling", "enabled", "order", "derived_py", "derived", "derived_items", "hardware", "pins", "color"}
    if "derived" in patch and patch["derived"] is not None:
        raise DriverError("per-sensor formulas were replaced by derived_py (def derive(raw): return {...})", "derived_py")
    if bad:
        raise DriverError("only name, description, color, sampling.interval_s, enabled, hardware, pins, derived_py and derived_items can be changed here (%s is defined by the driver - see drivers/%s/manifest.json)"
                          % (", ".join(sorted(bad)), did), sorted(bad)[0])
    with _lock:
        p = load_prefs()
        cur = dict(p["sensors"].get(sid) or {})
        if "name" in patch:
            nm = patch["name"]
            if nm is None or (isinstance(nm, str) and not nm.strip()):
                cur.pop("name", None)
            elif not isinstance(nm, str) or len(nm.strip()) > 48 or any(ord(c) < 32 for c in nm):
                raise DriverError("name must be text ≤ 48 characters", "name")
            else:
                cur["name"] = nm.strip()
        if "color" in patch:
            cv = patch["color"]
            if cv is None or cv == "":
                cur.pop("color", None)
            elif not isinstance(cv, str) or not COLOR_RE.match(cv.strip()):
                raise DriverError("color must be #rrggbb", "color")
            elif cv.strip().lower() == str(m.get("color") or "").lower():
                cur.pop("color", None)
            else:
                cur["color"] = cv.strip().lower()
        if "description" in patch:               # t151u: free-text description shown in Manage sensors "1. General"
            ds = patch["description"]
            if ds is None or (isinstance(ds, str) and not ds.strip()):
                cur.pop("description", None)
            elif not isinstance(ds, str) or len(ds.strip()) > 200 or any(ord(c) < 32 for c in ds):
                raise DriverError("description must be text ≤ 200 characters", "description")
            else:
                cur["description"] = ds.strip()
        if "sampling" in patch:
            s = patch["sampling"]
            if not isinstance(s, dict) or not set(s) <= {"interval_s", "timeout_s"} or not s:
                raise DriverError("sampling must be an object with interval_s and/or timeout_s", "sampling")
            cs = dict(cur.get("sampling") or {}) if isinstance(cur.get("sampling"), dict) else {}
            if "interval_s" in s:
                iv = s.get("interval_s")
                lo, hi = m["sampling"]["min_s"], m["sampling"]["max_s"]
                if isinstance(iv, float) and iv.is_integer():
                    iv = int(iv)
                if not isinstance(iv, int) or isinstance(iv, bool) or not lo <= iv <= hi:
                    raise DriverError("sampling interval must be a whole number of seconds in %d-%d (manifest limits)" % (lo, hi), "interval_s")
                cs["interval_s"] = iv
            if "timeout_s" in s:
                t = s.get("timeout_s")
                if isinstance(t, float) and t.is_integer():
                    t = int(t)
                if t is None:
                    cs.pop("timeout_s", None)
                elif not isinstance(t, int) or isinstance(t, bool) or not TIMEOUT_MIN <= t <= TIMEOUT_MAX:
                    raise DriverError("offline timeout must be a whole number of seconds in %d-%d" % (TIMEOUT_MIN, TIMEOUT_MAX), "timeout_s")
                else:
                    cs["timeout_s"] = t
            cur["sampling"] = cs
        if "hardware" in patch:
            hw_patch = patch["hardware"]
            if isinstance(hw_patch, dict) and "pins" in hw_patch:
                raise DriverError("send wiring rows as the top-level pins field", "pins")
            hw = hardware.apply_patch(m, cur.get("hardware"), hw_patch, DriverError)
            if hw:
                cur["hardware"] = hw
            else:
                cur.pop("hardware", None)
        if "pins" in patch:
            if patch["pins"] is None:
                cur.pop("pins", None)
            else:
                pins = hardware.validate_pins(patch["pins"], DriverError)
                if pins == (m.get("pins") or []):
                    cur.pop("pins", None)
                else:
                    cur["pins"] = pins
        if isinstance(cur.get("hardware"), dict) and "wiring_note" in cur["hardware"]:
            cur["hardware"] = {k: v for k, v in cur["hardware"].items() if k != "wiring_note"}
            if not cur["hardware"]:
                cur.pop("hardware")
        if "enabled" in patch:
            if not isinstance(patch["enabled"], bool):
                raise DriverError("enabled must be true or false", "enabled")
            cur["enabled"] = patch["enabled"]
        if "order" in patch:
            ov = patch["order"]
            if ov is None:
                cur.pop("order", None)
            elif not isinstance(ov, int) or isinstance(ov, bool):
                raise DriverError("order must be an integer", "order")
            else:
                cur["order"] = ov
        cur.pop("derived", None)                 # t93u: the old formula rows are gone
        if "derived_items" in patch:
            if patch["derived_items"] is None:
                cur.pop("derived_items", None)
            else:
                cur["derived_items"] = validate_items(sid, m, patch["derived_items"])
        elif "derived_py" in patch:
            cur.pop("derived_items", None)       # the whole-function editor replaces per-reading items
        if "derived_py" in patch:
            code = patch["derived_py"]
            if code is None:
                cur.pop("derived_py", None)
            else:
                rk = [r["key"] for r in m["readings"]]
                try:
                    derivepy.check(code)
                    raw = _live_raw(sid, rk)
                    if raw is not None:                     # a trial run on the latest sample
                        derivepy.run(code, raw, rk)
                except derivepy.DeriveError as e:
                    err = DriverError(str(e), "derived_py")
                    err.line = e.line
                    raise err
                cur["derived_py"] = code.replace("\r\n", "\n").rstrip() + "\n"
        p["sensors"][sid] = cur
        p["schema_version"] = SCHEMA_VERSION
        _write_prefs(p)
    return effective(sid)


_KEYS = {}          # (sid, code) → {key: "number" | "text"} seen in derive() output
_klock = threading.Lock()


def _live_raw(sid, raw_keys):
    """Raw values of the latest pool sample of one sensor ({key: float | None}), None when there is none."""
    try:
        from sensorpipe import read_docs
        doc = read_docs().get(sid)
    except Exception:  # noqa: BLE001
        doc = None
    if not doc or doc.get("status") == "error":
        return None
    return raw_values(raw_keys, doc.get("values") or {})


def raw_values(raw_keys, values):
    out = {}
    for k in raw_keys:
        v = (values or {}).get(k)
        out[k] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    return out


def _remember(sid, code, res):
    with _klock:
        cur = dict(_KEYS.get((sid, code)) or {})
        for k, v in res.items():
            if isinstance(v, str):
                cur[k] = "text"
            elif v is not None or k not in cur:
                cur[k] = cur.get(k) if (v is None and k in cur) else "number"
        if len(_KEYS) > 64:
            _KEYS.clear()
        _KEYS[(sid, code)] = cur
        return cur


def derived_list(sid, code, m, readings=None):
    """The derived readings derive() produces, with display hints from derived_meta:
    [{key, label, unit, digits, color, type: number|text}]. Keys come from derive()'s output on the
    latest sample (cached per code); before any sample, the derived_meta keys are listed."""
    with _klock:
        kinds = _KEYS.get((sid, code))
    if kinds is None:
        rk = [r["key"] for r in (readings or m["readings"])]
        raw = _live_raw(sid, rk)
        kinds = {}
        if raw is not None:
            try:
                kinds = _remember(sid, code, run_default(sid, code, raw, rk, m.get("derived_meta")))
            except derivepy.DeriveError:
                kinds = {}
        if not kinds:
            kinds = {k: "text" if v.get("type") == "text" else "number" for k, v in (m.get("derived_meta") or {}).items()}
    meta = m.get("derived_meta") or {}
    out = []
    for i, (k, t) in enumerate(kinds.items()):
        mt = meta.get(k) or {}
        out.append({"key": k, "label": mt.get("label") or k.replace("_", " ").capitalize(), "unit": "" if t == "text" else mt.get("unit", ""),
                    "digits": mt.get("digits", 2), "color": (mt.get("color") or PALETTE[i % len(PALETTE)]).lower(), "type": t})
    return out



# ------------------------------------------------------------------ t116u: per-reading derived items
READING_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
NEW_ITEM_PY = "def derive(raw):\n    return None\n"


def derived_items_of(sid, pr, src, m, raw=None):
    """[{key, label, unit, code}] - saved per-reading items, or one item per key of the current derive(raw)."""
    meta = m.get("derived_meta") or {}
    saved = pr.get("derived_items")
    if isinstance(saved, list):
        out = []
        for it in saved:
            if isinstance(it, dict) and isinstance(it.get("key"), str):
                out.append({"key": it["key"], "label": it.get("label") or "", "unit": it.get("unit") or "",
                            "code": it.get("code") or NEW_ITEM_PY})
        return out
    out = []
    for d in derived_list(sid, src, m, raw):
        out.append({"key": d["key"], "label": d["label"], "unit": d["unit"], "code": src})
    return out


def items_as_derived(items, m):
    meta = m.get("derived_meta") or {}
    out = []
    for i, it in enumerate(items):
        mt = meta.get(it["key"]) or {}
        unit = it.get("unit") or ""
        out.append({"key": it["key"], "label": it.get("label") or it["key"].replace("_", " ").capitalize(),
                    "unit": unit, "digits": mt.get("digits", 2),
                    "color": (mt.get("color") or PALETTE[i % len(PALETTE)]).lower(),
                    "type": "text" if mt.get("type") == "text" else "number"})
    return out


def validate_items(sid, m, items):
    if not isinstance(items, list):
        raise DriverError("derived_items must be a list of {key, label, unit, code}", "derived_items")
    if len(items) > derivepy.MAX_KEYS:
        raise DriverError("at most %d derived readings" % derivepy.MAX_KEYS, "derived_items")
    rk = [r["key"] for r in m["readings"]]
    raw = _live_raw(sid, rk)
    seen, out = set(), []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise DriverError("derived_items[%d] must be an object" % i, "derived_items")
        k = str(it.get("key") or "").strip()
        if not READING_ID_RE.match(k) or len(k) > 32:
            raise DriverError("Reading ID '%s': letters, digits and _ only; cannot start with a digit (≤ 32)" % k, "derived_items")
        if k in rk:
            raise DriverError("Reading ID '%s' is a raw reading of this sensor - pick another name" % k, "derived_items")
        if k in seen:
            raise DriverError("duplicate Reading ID '%s'" % k, "derived_items")
        seen.add(k)
        label, unit, code = it.get("label") or "", it.get("unit") or "", it.get("code")
        if not isinstance(label, str) or len(label) > 32 or not isinstance(unit, str) or len(unit) > 12:
            raise DriverError("'%s': label ≤ 32, unit ≤ 12 characters" % k, "derived_items")
        if not isinstance(code, str):
            raise DriverError("'%s': code must be a string with def derive(raw)" % k, "derived_items")
        code = code.replace("\r\n", "\n").rstrip() + "\n"
        try:
            derivepy.check_reading(code)
            if raw is not None:
                derivepy.run_reading(code, raw, rk, k, seen | {x.get("key") for x in items if isinstance(x, dict)})
        except derivepy.DeriveError as e:
            err = DriverError("'%s': %s" % (k, e), "derived_items")
            err.line = e.line
            raise err
        out.append({"key": k, "label": label.strip(), "unit": unit.strip(), "code": code})
    return out


def run_items(eff, raw):
    """Evaluate per-reading items on raw → ({key: value}, error|None)."""
    rk = [r["key"] for r in eff["readings"]]
    items = eff.get("derived_items") or []
    dk = [it["key"] for it in items]
    res, errs = {}, []
    for it in items:
        try:
            res[it["key"]] = derivepy.run_reading(it["code"], raw, rk, it["key"], dk)
        except derivepy.DeriveError as e:
            res[it["key"]] = None
            errs.append("%s: %s" % (it["key"], e))
    return res, ("; ".join(errs) or None)

def derive_sample(eff, values):
    """Raw values of one sample → (raw {key: float|None}, derived {key: number|str|None}, error|None)."""
    rk = [r["key"] for r in eff["readings"]]
    raw = raw_values(rk, values)
    if eff.get("derived_items_custom"):
        res, err = run_items(eff, raw)
        return raw, res, err
    try:
        res = run_default(eff["id"], eff["derived_py"], raw, rk, eff["manifest"].get("derived_meta"))
    except derivepy.DeriveError as e:
        return raw, {}, str(e)
    _remember(eff["id"], eff["derived_py"], res)
    return raw, res, None


def run_default(sid, code, raw, rk, meta):
    """t118u: manifest/prefs derive(raw) may return a dict (old style) or, for a sensor with one
    derived reading, a single value. Always returns a dict {key: value}."""
    out = derivepy.run(derivepy.cached(code), raw, rk, allow_scalar=True)
    if isinstance(out, dict) and "__scalar__" in out:
        keys = list((meta or {}).keys())
        if len(keys) != 1:
            raise derivepy.DeriveError("derive(raw) returned a single value but the sensor has %d derived readings" % len(keys))
        v = out["__scalar__"]
        return {keys[0]: None if v is None else derivepy.clean_value(keys[0], v)}
    return out


def compute(eff, values):
    """Raw + derived values of one sample in one dict (derive() errors → no derived values)."""
    raw, der, _err = derive_sample(eff, values)
    return dict(raw, **der)


def preview(sid, code, values):
    """Run a derive(raw) the user is editing on the live raw sample, without saving."""
    eff = effective(sid)
    if eff is None:
        raise DriverError("no driver '%s'" % sid, "id")
    rk = [r["key"] for r in eff["readings"]]
    raw = raw_values(rk, values)
    try:
        res = derivepy.run(code, raw, rk)
    except derivepy.DeriveError as e:
        return {"ok": False, "error": str(e), "line": e.line, "field": "derived_py", "raw": raw}
    return {"ok": True, "raw": raw, "result": res,
            "types": {k: ("text" if isinstance(v, str) else "number" if v is not None else "none") for k, v in res.items()}}


# ------------------------------------------------------------------ C plugin + legacy shape
def plugin_path(m):
    return os.path.join(HERE, m["driver"]["plugin_c"])


def c_part(eff):
    """The {startup, acquire} sections of the driver's C plugin file, in the shape sensorbuild compiles."""
    m = eff["manifest"]
    import sensorbuild
    with open(plugin_path(m), encoding="utf-8") as f:
        _meta, st, aq = sensorbuild._parse_tpl(f.read())
    d = m["driver"]
    return {"source": "custom", "template": d.get("template") or os.path.basename(d["plugin_c"])[:-2],
            "startup": st, "acquire": aq, "libs": d.get("libs") or "", "enabled": eff["enabled"], "align": bool(d.get("align"))}


DEVICE_SENSOR = {"temp": "aht20", "light": "bh1750", "air": "ens160", "ac": "ir-led", "rf433": "rf433"}


def all_defs():
    """All configured sensor instances in the legacy-compatible definition shape."""
    return [to_def(e) for e in effective_all()]


def get_def(sid):
    """Single sensor instance in definition shape, or None."""
    e = effective(sid)
    return to_def(e) if e is not None else None


def to_def(eff):
    """Effective config → the definition shape the rest of the hub (sensordefs, localapi, devreg, pages) reads."""
    m = eff["manifest"]
    vals = []
    for r in eff["readings"]:
        rg = r.get("range") or [None, None]
        vals.append({"key": r["key"], "label": r.get("label") or r["key"], "unit": r.get("unit", ""), "min": rg[0], "max": rg[1],
                     "decimals": r.get("digits", 1), "color": r.get("color") or "#5b6b7a", "kind": "raw"})
    for dv in eff["derived"]:
        vals.append({"key": dv["key"], "label": dv["label"], "unit": dv["unit"], "min": None, "max": None,
                     "decimals": dv["digits"], "color": dv["color"], "kind": "derived", "expr": "derive(raw)",
                     "text": dv["type"] == "text"})
    proto = {"type": m["protocol"]}
    hw = eff.get("hardware") or hardware.defaults(m)
    if m["protocol"] == "i2c":
        proto.update(bus=hw["bus"], address=int(hw["addr"], 16), speed_khz=m.get("speed_khz", 100))
    try:
        c = c_part(eff)
    except OSError:
        c = None
    return {"schema_version": 1, "id": eff["id"], "name": eff["name"], "model": eff["model"], "vendor": eff["vendor"],
            "notes": m.get("summary", ""), "kind": "sensor", "device_type": DEVICE_TYPE.get(eff["category"], "generic"),
            "mode": "real", "protocol": proto, "pins": [], "sampling": {k: eff["sampling"][k] for k in ("interval_s", "min_s", "max_s")},
            "values": vals, "script": "", "test": {"mock": {}}, "color": eff["color"], "c": c,
            "hardware": hardware.runtime(hw, m),
            "builtin": True, "source": "driver", "script_builtin": False, "driver": True, "enabled": eff["enabled"],
            "driver_id": eff.get("driver_id") or eff["id"]}


# ------------------------------------------------------------------ t146u: remove (archive) a sensor
REMOVED_DIR = "_removed"


def remove_driver(sid):
    """Remove one sensor INSTANCE (recoverable). drivers/<driver_id>/ stays in the Driver Pool, so other
    instances of the same driver keep working and the driver can be added again.
    The instance entry moves to removed[sensor_id] in data/sensor_prefs.json (name, hardware, pins,
    derived readings kept); adding the same id again restores it. An auto-bootstrapped id is also listed
    in removed_instances so it does not come back by itself. Readings history is left untouched.
    Refuses while another instance depends on it (shared pool)."""
    if not INSTANCE_RE.match(sid or ""):
        raise DriverError("bad sensor id", "id")
    with _lock:
        ms = manifests()[0]
        p = load_prefs()
        inst = instance_drivers(ms, p)
        if sid not in inst:
            raise DriverError("no sensor '%s'" % sid, "id")
        users = []
        for o in sorted(inst):
            if o == sid:
                continue
            e = effective(o, ms, p)
            if e and sid in e["depends_on"]:
                users.append(o)
        if users:
            raise DriverError("%s depends on %s (it reads %s from the shared pool) - remove %s first"
                              % (", ".join(users), sid, sid, ", ".join(users)), "depends_on")
        did = inst[sid]
        entry = dict((p.get("sensors") or {}).get(sid) or {})
        entry.setdefault("driver_id", did)
        p.setdefault("sensors", {}).pop(sid, None)
        arch = dict(p.get("removed") or {})
        arch[sid] = entry
        p["removed"] = arch
        m = ms.get(did) or {}
        if sid == did and m.get("auto_instance", True) is not False:
            rem = [x for x in (p.get("removed_instances") or []) if isinstance(x, str)]
            if sid not in rem:
                rem.append(sid)
            p["removed_instances"] = rem
        p["schema_version"] = SCHEMA_VERSION
        _write_prefs(p)
    return "data/sensor_prefs.json (removed.%s)" % sid


def suggest_instance_id(did, used):
    """driver_id if unused, else driver_id_2, driver_id_3, ... (unique, valid Sensor ID)."""
    base = did if INSTANCE_RE.match(did or "") else "sensor"
    if base not in used:
        return base
    n = 2
    while True:
        cand = "%s_%d" % (base[:36], n)
        if cand not in used:
            return cand
        n += 1


def create_instance(body):
    """Create a sensor instance from a pool driver: {driver_id, id?, name?, color?}. Without id a unique id is generated.
    New instances start powered OFF (enabled: false) so wiring can be set before the first test.
    Hardware and wiring come from the driver manifest defaults unless the same id was removed before
    (then its archived settings are restored)."""
    if not isinstance(body, dict):
        raise DriverError("body must be a JSON object")
    did = body.get("driver_id")
    sid = body.get("id")
    ms = manifests()[0]
    if not isinstance(did, str) or did not in ms:
        raise DriverError("choose a driver from the driver pool", "driver_id")
    auto = sid is None or (isinstance(sid, str) and not sid.strip())
    if not auto and (not isinstance(sid, str) or not INSTANCE_RE.match(sid)):
        raise DriverError("Sensor ID: letters, digits and _ only; it must start with a letter or _ (max 39)", "id")
    with _lock:
        p = load_prefs()
        inst = instance_drivers(ms, p)
        if auto:
            sid = suggest_instance_id(did, set(inst))
        if sid in inst:
            raise DriverError("sensor id '%s' already exists" % sid, "id")
        if len(inst) >= MAX_INSTANCES:
            raise DriverError("at most %d sensors" % MAX_INSTANCES, "id")
        arch = dict(p.get("removed") or {})
        old = arch.pop(sid, None)
        restored = isinstance(old, dict) and (old.get("driver_id") or sid) == did
        e = dict(old) if restored else {}
        e["driver_id"] = did
        e["enabled"] = False
        nm = body.get("name")
        if nm is not None and nm != "":
            if not isinstance(nm, str) or len(nm.strip()) > 48 or any(ord(c) < 32 for c in nm):
                raise DriverError("name must be text <= 48 characters", "name")
            if nm.strip():
                e["name"] = nm.strip()
        cv = body.get("color")
        if cv not in (None, ""):
            if not isinstance(cv, str) or not COLOR_RE.match(cv.strip()):
                raise DriverError("color must be #rrggbb", "color")
            if cv.strip().lower() != str(ms[did].get("color") or "").lower():
                e["color"] = cv.strip().lower()
        e.pop("order", None)
        p.setdefault("sensors", {})[sid] = e
        if arch:
            p["removed"] = arch
        else:
            p.pop("removed", None)
        if isinstance(p.get("removed_instances"), list) and sid in p["removed_instances"]:
            p["removed_instances"] = [x for x in p["removed_instances"] if x != sid]
        p["schema_version"] = SCHEMA_VERSION
        _write_prefs(p)
    return effective(sid), restored


def driver_pool():
    """Driver Pool for the Add sensor dialog."""
    ms, warns = manifests()
    inst = instance_drivers(ms)
    out = []
    for did, m in sorted(ms.items()):
        hw = hardware.defaults(m)
        out.append({"driver_id": did, "model": m["model"], "vendor": m.get("vendor", ""), "default_name": m["default_name"],
                    "category": m["category"], "color": m.get("color") or "#5b6b7a", "summary": m.get("summary", ""),
                    "transport": hw.get("transport") or m.get("protocol"), "supported_transports": hardware.supported_transports(m),
                    "auto_instance": m.get("auto_instance", True) is not False,
                    "hardware": hw, "pins": m.get("pins") or [],
                    "readings": [{"key": r["key"], "label": r.get("label") or r["key"], "unit": r.get("unit", "")} for r in m["readings"]],
                    "instances": sorted(s for s, d in inst.items() if d == did)})
    return out, warns


# ------------------------------------------------------------------ Sensor ID rename (Manage sensors "1. General")
_PENDING_HISTORY_SWEEP = []   # renames whose history is swept again after sensord reloads


def finish_history_sweep():
    """Called after sensord / the MQTT subscriber were reloaded for a rename: the old id can no longer
    produce samples, so move any row the pipeline stored under the old id in between."""
    import time
    time.sleep(1.3)          # one pipeline poll (1 s) so an in-flight old sample is stored first
    moved = 0
    while _PENDING_HISTORY_SWEEP:
        old_id, new_id = _PENDING_HISTORY_SWEEP.pop(0)
        try:
            import sensorbuild
            stale = os.path.join(sensorbuild.ctx_dir(), old_id + ".json")
            if os.path.isfile(stale) and old_id not in instance_drivers():
                os.remove(stale)
        except Exception:  # noqa: BLE001
            pass
        try:
            moved += _rename_history_refs(old_id, new_id, merge=True)
        except DriverError:
            pass
    return moved


HISTORY_REF_TABLES = ("readings", "readings_text", "rollups_5m", "rollups_1h", "rollups_6h",
                      "computed_readings", "computed_text", "formula_hashes")


def _history_db():
    return os.path.join(os.path.dirname(os.path.abspath(_prefs_path())), "sensord", "history.db")


def _rename_history_refs(old_id, new_id, db_path=None, merge=False):
    """Move every history row whose ref is "<old_id>.<key>" to "<new_id>.<key>" in one transaction.
    Refuses (and changes nothing) when rows already exist under the new id, so two histories never mix."""
    import sqlite3
    db_path = db_path or _history_db()
    if not os.path.isfile(db_path):
        return 0
    old_pre, new_pre = old_id + ".", new_id + "."
    moved = 0
    import db as _db
    with _db.plain_writer(db_path):
        return _rename_history_rows(db_path, old_id, new_id, old_pre, new_pre, merge)


def _rename_history_rows(db_path, old_id, new_id, old_pre, new_pre, merge):
    import sqlite3
    import db as _db
    moved = 0
    db = sqlite3.connect(db_path, timeout=30, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        # rows staged by the live writer join the main tables first
        _db.merge_recent(db)
        have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        tables = [t for t in HISTORY_REF_TABLES if t in have]
        for t in tables:
            clash = db.execute("SELECT 1 FROM %s WHERE substr(ref, 1, ?) = ? LIMIT 1" % t,
                               (len(new_pre), new_pre)).fetchone()
            if clash and not merge:
                raise DriverError("history already has readings stored under '%s' - choose another Sensor ID" % new_id, "id")
        for t in tables:
            cur = db.execute("UPDATE OR IGNORE %s SET ref = ? || substr(ref, ?) WHERE substr(ref, 1, ?) = ?" % t,
                             (new_pre, len(old_pre) + 1, len(old_pre), old_pre))
            moved += max(cur.rowcount, 0)
            if merge:   # rows that clashed on (ref, ts) are duplicates of the same sample
                db.execute("DELETE FROM %s WHERE substr(ref, 1, ?) = ?" % t, (len(old_pre), old_pre))
        db.execute("COMMIT")
    except BaseException:
        try:
            db.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        db.close()
    return moved


def _rewrite_sensor_refs(obj, old_id, new_id):
    """Rewrite "<old_id>.<key>" references (sources, chart metrics, formulas) inside a pages document."""
    pat = re.compile(r"(?<![A-Za-z0-9_.])" + re.escape(old_id) + r"(?=\.[A-Za-z_])")
    changed = 0

    def walk(o):
        nonlocal changed
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        if isinstance(o, str):
            n = pat.sub(new_id, o)
            if n != o:
                changed += 1
            return n
        return o
    return walk(obj), changed


def _rename_pages_refs(old_id, new_id):
    import pages
    path = pages.DATA_FILE
    if not os.path.isfile(path):
        return 0
    with pages._LOCK:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        new_doc, changed = _rewrite_sensor_refs(doc, old_id, new_id)
        if changed:
            pages._write_unlocked(new_doc, path)
    return changed


def _rename_ctx(old_id, new_id):
    """Move the live RAM pool file /run/sensor_ctx/<old_id>.json to <new_id>.json (id field updated)."""
    try:
        import sensorbuild
        d = sensorbuild.ctx_dir()
    except Exception:  # noqa: BLE001
        return False
    old_p, new_p = os.path.join(d, old_id + ".json"), os.path.join(d, new_id + ".json")
    moved = False
    try:
        if os.path.isfile(old_p):
            with open(old_p, encoding="utf-8") as f:
                doc = json.load(f)
            if isinstance(doc, dict):
                doc["id"] = new_id
                tmp = new_p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                os.replace(tmp, new_p)
                moved = True
            os.remove(old_p)
    except (OSError, ValueError):
        pass
    snap = os.path.join(sensorbuild._data(), "ctx_snapshot.json")
    try:
        if os.path.isfile(snap):
            with open(snap, encoding="utf-8") as f:
                s = json.load(f)
            if isinstance(s, dict) and old_id in s:
                s = {(new_id if k == old_id else k): v for k, v in s.items()}
                if isinstance(s.get(new_id), dict):
                    s[new_id]["id"] = new_id
                tmp = snap + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(s, f)
                os.replace(tmp, snap)
    except (OSError, ValueError):
        pass
    return moved


def rename_instance(old_id, new_id):
    """Rename a sensor instance's Sensor ID, keeping its settings, order, history and dashboard references.

    - data/sensor_prefs.json: the entry moves to new_id at the same position; driver_id is stored explicitly
      (legacy entries used the sensor id as the driver id). An auto-bootstrapped old id is listed in
      removed_instances so it does not come back as a second sensor.
    - other instances whose compensation source (comp_source) is old_id now point at new_id.
    - an MQTT instance that relied on the default topic roomiot/sensors/<old_id> keeps that topic explicitly.
    - history.db refs "<old_id>.<key>" -> "<new_id>.<key>" (one transaction).
    - data/pages.json references "<old_id>.<key>" -> "<new_id>.<key>".
    - the RAM pool file is moved to <new_id>.json.
    Allowed while the sensor is on: the caller reloads sensord / the MQTT subscriber afterwards."""
    if not isinstance(new_id, str):
        raise DriverError("Sensor ID must be text", "id")
    new_id = new_id.strip()
    if not INSTANCE_RE.match(new_id):
        raise DriverError("Sensor ID: letters, digits and _ only; it must start with a letter or _ (max 39)", "id")
    if not INSTANCE_RE.match(old_id or ""):
        raise DriverError("bad sensor id", "id")
    with _lock:
        ms = manifests()[0]
        p = load_prefs()
        inst = instance_drivers(ms, p)
        if old_id not in inst:
            raise DriverError("no sensor '%s'" % old_id, "id")
        if new_id == old_id:
            return effective(old_id, ms, p)
        if new_id in inst:
            raise DriverError("sensor id '%s' already exists" % new_id, "id")
        sensors = p.get("sensors") or {}
        old_entry = dict(sensors.get(old_id) or {})
        did = inst[old_id]
        e_old = effective(old_id, ms, p)
        # history first: it is the step most likely to refuse
        _rename_history_refs(old_id, new_id)
        try:
            pages_changed = _rename_pages_refs(old_id, new_id)
        except Exception:
            _rename_history_refs(new_id, old_id)
            raise
        entry = dict(old_entry)
        entry["driver_id"] = did
        hw_eff = (e_old or {}).get("hardware") or {}
        if hw_eff.get("transport") == "mqtt" and not (isinstance(entry.get("hardware"), dict) and entry["hardware"].get("topic")):
            hw = dict(entry.get("hardware") or {})
            hw["topic"] = "roomiot/sensors/%s" % old_id
            entry["hardware"] = hw
        new_sensors = {}
        for k, v in sensors.items():
            new_sensors[new_id if k == old_id else k] = entry if k == old_id else v
        if old_id not in sensors:
            new_sensors[new_id] = entry
        p["sensors"] = new_sensors
        # compensation sources that point at the old id
        for o, pr in list(new_sensors.items()):
            if o == new_id or not isinstance(pr, dict):
                continue
            oe = effective(o, ms, p)
            if not oe:
                continue
            key = (oe["manifest"].get("driver") or {}).get("comp_source_key")
            if key and old_id in (oe.get("depends_on") or []):
                hw = dict(pr.get("hardware") or {}) if isinstance(pr.get("hardware"), dict) else {}
                hw[key] = new_id
                pr = dict(pr)
                pr["hardware"] = hw
                new_sensors[o] = pr
        m = ms.get(did) or {}
        rem = [x for x in (p.get("removed_instances") or []) if isinstance(x, str)]
        if old_id == did and m.get("auto_instance", True) is not False and old_id not in rem:
            rem.append(old_id)
        if new_id in rem:
            rem = [x for x in rem if x != new_id]
        if rem:
            p["removed_instances"] = rem
        else:
            p.pop("removed_instances", None)
        arch = dict(p.get("removed") or {})
        if new_id in arch:
            arch.pop(new_id, None)
            if arch:
                p["removed"] = arch
            else:
                p.pop("removed", None)
        p["schema_version"] = SCHEMA_VERSION
        try:
            _write_prefs(p)
        except Exception:
            _rename_history_refs(new_id, old_id)
            if pages_changed:
                _rename_pages_refs(new_id, old_id)
            raise
    _rename_ctx(old_id, new_id)
    _PENDING_HISTORY_SWEEP.append((old_id, new_id))
    try:
        import mqttsub
        mqttsub.rename_state(old_id, new_id)
    except Exception:  # noqa: BLE001
        pass
    return effective(new_id)
