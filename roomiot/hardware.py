"""Generic per-sensor connection settings: manifest defaults + user preferences.

The transport is defined by the driver. Each field declared in hardware_schema.fields
is validated here, rendered by the Sensors page, and passed to the plugin as
SENSOR_CFG_<UPPER_KEY>. New transports (serial, BLE, MQTT) use the same mechanism.
"""
import copy
import glob
import os
import re
from urllib.parse import quote

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_CFG = 4095


def defaults(m):
    if isinstance(m.get("hardware"), dict):
        return {k: copy.deepcopy(v) for k, v in m["hardware"].items() if k != "wiring_note"}
    if m.get("protocol") == "i2c":
        return {"transport": "i2c", "bus": m.get("bus_num"), "addr": m.get("address")}
    return {}


def schema(m):
    sc = copy.deepcopy(m.get("hardware_schema") or {})
    if isinstance(sc, dict) and isinstance(sc.get("fields"), dict):
        sc["fields"].pop("wiring_note", None)      # removed field; ignore legacy manifests
    if not sc and m.get("protocol") == "i2c":
        sc = {"addr_fixed": bool(m.get("address_fixed")), "fields": {
            "bus": {"label": "I2C Bus", "type": "integer", "min": 0, "max": 31},
            "addr": {"label": "I2C Address", "type": "hex", "min": 3, "max": 119}}}
    return sc


def normalize_manifest(m, where, Error):
    """Validate the hardware block and fill legacy aliases used by older consumers (in memory only)."""
    if "hardware" not in m and "hardware_schema" not in m:
        return
    hw = m.get("hardware")
    sc = m.get("hardware_schema", {})
    if not isinstance(hw, dict) or not isinstance(hw.get("transport"), str) or not hw["transport"]:
        raise Error("%s: hardware must be an object with a transport" % where, "hardware")
    if not isinstance(sc, dict) or not isinstance(sc.get("fields", {}), dict):
        raise Error("%s: hardware_schema must be an object with fields" % where, "hardware_schema")
    hw.pop("wiring_note", None)
    sc.get("fields", {}).pop("wiring_note", None)
    for k, f in sc.get("fields", {}).items():
        if not KEY_RE.match(k) or k == "transport" or not isinstance(f, dict):
            raise Error("%s: invalid hardware_schema field '%s'" % (where, k), "hardware_schema")
        if f.get("type", "string") not in ("integer", "hex", "string"):
            raise Error("%s: hardware field '%s' type must be integer, hex or string" % (where, k), "hardware_schema")
        if k not in hw:
            raise Error("%s: hardware.%s needs a default value" % (where, k), "hardware")
    for k, v in hw.items():
        if not KEY_RE.match(k) or isinstance(v, (dict, list)) or v is None or isinstance(v, bool) or not isinstance(v, (str, int)):
            raise Error("%s: hardware.%s must be a text or integer value" % (where, k), "hardware")
    for k, f in sc.get("fields", {}).items():
        hw[k] = validate_value(hw[k], k, f, Error, hw["transport"])
    if hw["transport"] == "i2c":
        for k in ("bus", "addr"):
            if k not in hw:
                raise Error("%s: I2C hardware needs %s" % (where, k), "hardware")
        hw["bus"] = validate_value(hw["bus"], "bus", sc.get("fields", {}).get("bus", {}), Error, "i2c")
        hw["addr"] = validate_value(hw["addr"], "addr", sc.get("fields", {}).get("addr", {}), Error, "i2c")
        m["bus_num"] = hw["bus"]
        m["bus"] = "/dev/i2c-%d" % hw["bus"]
        m["address"] = hw["addr"]
        m["address_fixed"] = bool(sc.get("addr_fixed", sc.get("address_fixed", m.get("address_fixed", False))))


def validate_value(v, k, f, Error, transport):
    field = "hardware." + k
    label = f.get("label") or k
    typ = f.get("type", "string")
    lo, hi = f.get("min"), f.get("max")
    if transport == "i2c" and k == "bus":
        typ, lo, hi, label = "integer", 0, 31, "I2C bus"
    elif transport == "i2c" and k == "addr":
        typ, lo, hi, label = "hex", 3, 119, "I2C address"
    if typ == "integer":
        msg = "%s must be a whole number" % label
        if lo is not None and hi is not None:
            msg += " from %d to %d" % (lo, hi)
        if isinstance(v, bool):
            raise Error(msg, field)
        if isinstance(v, str):
            t = v.strip()
            if not re.fullmatch(r"[0-9]+", t):
                raise Error(msg, field)
            t = t.lstrip("0") or "0"
            if len(t) > 10:
                raise Error(msg, field)
            v = int(t)
        if not isinstance(v, int):
            raise Error(msg, field)
        if (lo is not None and v < lo) or (hi is not None and v > hi) or not -2147483648 <= v <= 2147483647:
            raise Error(msg, field)
        return v
    if typ == "hex":
        msg = "%s must be hexadecimal, for example 0x38" % label
        if not isinstance(v, str) or not re.fullmatch(r"0[xX][0-9a-fA-F]{1,8}", v.strip()):
            raise Error(msg, field)
        n = int(v.strip(), 16)
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            raise Error("%s must be between 0x%02X and 0x%02X" % (label, lo if lo is not None else 0, hi if hi is not None else 0xFFFFFFFF), field)
        return "0x%02x" % n
    limit = int(f.get("max_length", 200))
    if not isinstance(v, str):
        raise Error("%s must be text" % label, field)
    v = v.strip()
    if len(v) > limit or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise Error("%s must be text of at most %d characters without control characters" % (label, limit), field)
    if not v and not f.get("optional"):
        raise Error("%s is required" % label, field)
    if f.get("pattern") and v and not re.fullmatch(f["pattern"], v):
        raise Error("%s has an invalid format%s" % (label, (": " + f["help"]) if f.get("help") else ""), field)
    return v


def apply_patch(m, current, patch, Error):
    """Merge a partial update. hardware=null resets everything; a null field resets that field."""
    if patch is None:
        return {}
    if not isinstance(patch, dict):
        raise Error("hardware must be an object, or null to reset to defaults", "hardware")
    base = defaults(m)
    fields = schema(m).get("fields", {})
    out = {k: v for k, v in current.items() if k != "wiring_note"} if isinstance(current, dict) else {}
    for k, v in patch.items():
        if k == "wiring_note":                     # removed field; ignore legacy clients
            continue
        if k == "transport":
            if v != base.get("transport"):
                raise Error("transport is defined by the driver and cannot be changed here", "hardware.transport")
            continue
        if k not in fields:
            raise Error("unknown hardware field '%s' for this driver" % k, "hardware." + str(k))
        if v is None:
            out.pop(k, None)
            continue
        n = validate_value(v, k, fields[k], Error, base.get("transport"))
        if n == base.get(k):
            out.pop(k, None)
        else:
            out[k] = n
    merged = dict(base)
    merged.update(out)
    if len(encode(merged, m)) > MAX_CFG:
        raise Error("hardware configuration is too large", "hardware")
    return out


def effective(m, pr):
    base = defaults(m)
    ov = pr.get("hardware")
    if not isinstance(ov, dict):
        return base
    fields = schema(m).get("fields", {})
    for k, v in ov.items():
        if k not in fields:
            continue
        try:
            base[k] = validate_value(v, k, fields[k], ValueError, base.get("transport"))
        except (ValueError, TypeError):
            continue          # a hand-edited invalid value falls back to the driver default
    return base


def available_i2c():
    out = []
    for p in glob.glob("/dev/i2c-*"):
        m = re.fullmatch(r"/dev/i2c-([0-9]+)", p)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


def warnings(eff, all_eff):
    hw = eff.get("hardware") or {}
    if hw.get("transport") != "i2c":
        return []
    m = eff["manifest"]
    sc = schema(m)
    out = []
    bus, addr = hw.get("bus"), hw.get("addr")
    if not os.path.exists("/dev/i2c-%s" % bus):
        out.append("/dev/i2c-%s does not exist on this board. Enable the corresponding I2C overlay or choose another bus; the sensor cannot read until the bus is available." % bus)
    try:
        n = int(str(addr), 16)
    except ValueError:
        return out
    options = sc.get("addr_options") or []
    if sc.get("addr_fixed") or sc.get("address_fixed"):
        default = defaults(m).get("addr")
        if n != int(default, 16):
            out.append("%s has a fixed address of %s. At %s it will probably not respond." % (m["model"], default, addr))
    elif options and n not in [int(x, 16) for x in options]:
        out.append("%s is not a supported address for %s (supported: %s). The sensor may not respond." % (addr, m["model"], ", ".join(options)))
    # Also warn while editing a disabled sensor, before it is turned back on.
    for o in all_eff:
        oh = o.get("hardware") or {}
        if o["id"] != eff["id"] and o.get("enabled", True) and oh.get("transport") == "i2c" and oh.get("bus") == bus:
            try:
                same = int(str(oh.get("addr")), 16) == n
            except ValueError:
                same = False
            if same:
                out.append("Conflict: %s (%s) also uses /dev/i2c-%s at %s. Both sensors may return incorrect readings or fail; use a different bus or address." % (o["name"], o["id"], bus, addr))
    return out


def runtime(hw, m=None):
    fields = schema(m).get("fields", {}) if m else {}
    return {k: v for k, v in (hw or {}).items()
            if k not in ("wiring_note", "pins") and fields.get(k, {}).get("runtime", True)}


def encode(hw, m=None):
    return " ".join("%s=%s" % (k, quote(str(v), safe="")) for k, v in sorted(runtime(hw, m).items()))


def environment(hw):
    return {"SENSOR_CFG_" + k.upper(): str(v) for k, v in runtime(hw).items()}


# Informational wiring record; never passed to sensord.
MAX_PINS = 40
PIN_LIMITS = {"gpio": 24, "signal": 32, "wire": 200, "bus_fn": 200}


def validate_pins(pins, Error):
    if not isinstance(pins, list) or len(pins) > MAX_PINS:
        raise Error("pins must be a list of at most %d rows" % MAX_PINS, "pins")
    out = []
    for i, row in enumerate(pins):
        where = "Wiring row %d" % (i + 1)
        field = "pins[%d]" % i
        if not isinstance(row, dict) or set(row) - {"header_pin", "gpio", "signal", "wire", "bus_fn"}:
            raise Error("%s must contain only header_pin, gpio, signal and wire or bus_fn" % where, field)
        hp = row.get("header_pin")
        if hp is None or (isinstance(hp, str) and not hp.strip()):
            hp = None
        else:
            if isinstance(hp, str) and re.fullmatch(r"[0-9]{1,3}", hp.strip()):
                hp = int(hp.strip())
            if isinstance(hp, bool) or not isinstance(hp, int) or not 1 <= hp <= 200:
                raise Error("%s: header pin must be a whole number from 1 to 200, or empty if not connected" % where, field)
        clean = {"header_pin": hp}
        for k, limit in PIN_LIMITS.items():
            v = row.get(k)
            if v is None:
                v = ""
            if not isinstance(v, str):
                raise Error("%s: %s must be text" % (where, k), field)
            v = v.strip()
            if len(v) > limit or any(ord(c) < 32 or ord(c) == 127 for c in v):
                raise Error("%s: %s must be text of at most %d characters" % (where, k, limit), field)
            if k == "gpio":
                if v and not re.fullmatch(r"[A-Za-z0-9_.-]+", v):
                    raise Error("%s: GPIO must be a name such as PA18, or empty" % where, field)
                clean[k] = v or None
            elif k == "signal":
                if not v:
                    raise Error("%s: signal is required (for example SCL or SDA)" % where, field)
                clean[k] = v
            elif v or (k == "wire" and "wire" in row) or (k == "bus_fn" and "bus_fn" in row):
                clean[k] = v
        out.append(clean)
    return out


def effective_pins(m, pr):
    if isinstance(pr.get("pins"), list):
        try:
            return validate_pins(pr["pins"], ValueError)
        except (ValueError, TypeError):
            pass
    return copy.deepcopy(m.get("pins") or [])
