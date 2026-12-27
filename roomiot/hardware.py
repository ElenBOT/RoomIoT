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

# Protocols an instance can select in "2. Communication". Wired ones show the Module pin wiring table.
PROTOCOL_ORDER = ("i2c", "spi", "uart", "gpio", "wifi", "ble", "virtual")
PROTOCOL_LABELS = {"i2c": "I2C", "spi": "SPI", "uart": "UART", "gpio": "GPIO / 1-Wire",
                   "wifi": "WiFi (HTTP)", "ble": "BLE", "virtual": "Virtual"}
WIRED = ("i2c", "spi", "uart", "gpio")
GENERIC = {
    "i2c": {"defaults": {"bus": 0, "addr": "0x38"}, "fields": {
        "bus": {"label": "I2C Bus", "type": "integer", "min": 0, "max": 31, "help": "Bus number 0-31 for /dev/i2c-N"},
        "addr": {"label": "I2C Address", "type": "hex", "min": 3, "max": 119, "help": "7-bit hexadecimal address, e.g. 0x38"}}},
    "spi": {"defaults": {"spi_bus": 0, "cs": 0, "speed_khz": 1000}, "fields": {
        "spi_bus": {"label": "SPI Bus", "type": "integer", "min": 0, "max": 31},
        "cs": {"label": "Chip Select / CS", "type": "integer", "min": 0, "max": 31},
        "speed_khz": {"label": "Speed (kHz)", "type": "integer", "min": 1, "max": 100000, "optional": True}}},
    "uart": {"defaults": {"device": "/dev/ttyS1", "baud": 9600}, "fields": {
        "device": {"label": "Serial device", "type": "string", "max_length": 120, "pattern": "/dev/[A-Za-z0-9_./-]+", "help": "for example /dev/ttyS1"},
        "baud": {"label": "Baud rate", "type": "integer", "min": 300, "max": 4000000}}},
    "gpio": {"defaults": {"pin": ""}, "fields": {
        "pin": {"label": "GPIO / 1-Wire pin", "type": "string", "max_length": 24, "pattern": "[A-Za-z0-9_.-]+", "optional": True, "help": "SoC GPIO such as PA6, or a pin number"}}},
    "wifi": {"defaults": {"url": "", "temp_key": "temp", "hum_key": "hum", "timeout_s": 5}, "fields": {
        "url": {"label": "Endpoint URL", "type": "string", "max_length": 300, "help": "must start with http:// or https://, for example http://host:8080/api/latest"},
        "temp_key": {"label": "Temp key", "type": "string", "max_length": 40, "pattern": "[A-Za-z0-9_.-]+", "optional": True, "help": "JSON key of the temperature (default temp)"},
        "hum_key": {"label": "Hum key", "type": "string", "max_length": 40, "pattern": "[A-Za-z0-9_.-]+", "optional": True, "help": "JSON key of the humidity (default hum)"},
        "timeout_s": {"label": "Timeout (s)", "type": "integer", "min": 1, "max": 60}}},
    "ble": {"defaults": {"address": "", "uuid": ""}, "fields": {
        "address": {"label": "Device MAC / Address", "type": "string", "max_length": 40, "optional": True, "help": "for example AA:BB:CC:DD:EE:FF"},
        "uuid": {"label": "Service / Char UUID", "type": "string", "max_length": 64, "optional": True}}},
    "virtual": {"defaults": {"mode": "sine", "base": "25.0", "amplitude": "5.0", "period_s": 300}, "fields": {
        "mode": {"label": "Mode", "type": "string", "pattern": "sine|random|fixed", "help": "sine, random or fixed"},
        "base": {"label": "Base value", "type": "string", "pattern": "-?[0-9]+(\\.[0-9]+)?"},
        "amplitude": {"label": "Amplitude", "type": "string", "pattern": "-?[0-9]+(\\.[0-9]+)?"},
        "period_s": {"label": "Period (s)", "type": "integer", "min": 1, "max": 86400}}},
}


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


def driver_transport(m):
    return defaults(m).get("transport") or m.get("protocol")


def supported_transports(m):
    st = m.get("supported_transports")
    base = driver_transport(m)
    out = [base] if base else []
    if isinstance(st, list):
        for t in st:
            if isinstance(t, str) and t in PROTOCOL_ORDER and t not in out:
                out.append(t)
    return out


def protocol_fields(m, transport):
    """Field specs for one protocol: the driver's own schema when it is the driver's protocol."""
    if transport == driver_transport(m):
        return copy.deepcopy(schema(m).get("fields", {}))
    return copy.deepcopy(GENERIC.get(transport, {}).get("fields", {}))


def protocol_defaults(m, transport):
    if transport == driver_transport(m):
        d = defaults(m)
        d["transport"] = transport
        return d
    d = {"transport": transport}
    d.update(copy.deepcopy(GENERIC.get(transport, {}).get("defaults", {})))
    return d


def protocols_view(m):
    out = {}
    for t in PROTOCOL_ORDER:
        out[t] = {"label": PROTOCOL_LABELS[t], "wired": t in WIRED,
                  "defaults": protocol_defaults(m, t), "fields": protocol_fields(m, t)}
    return out


def check_url(v, label, Error, field):
    if not v:
        return v          # empty can be saved; the plugin then reports Disconnected
    if not re.match(r"^https?://[^\s/?#]+", v) or any(c.isspace() for c in v) or v.startswith("-"):
        raise Error("%s must start with http:// or https:// and name a host" % label, field)
    return v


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
    if transport == "wifi" and k == "url":
        check_url(v, label, Error, field)
    return v


def apply_patch(m, current, patch, Error):
    """Merge a partial update. hardware=null resets everything; a null field resets that field.
    "transport" selects the protocol (2. Communication); switching protocol starts from that
    protocol's defaults and drops the previous protocol's fields."""
    if patch is None:
        return {}
    if not isinstance(patch, dict):
        raise Error("hardware must be an object, or null to reset to defaults", "hardware")
    base_t = driver_transport(m)
    cur = effective(m, {"hardware": current} if isinstance(current, dict) else {})
    cur_t = cur.get("transport") or base_t
    target = cur_t
    if "transport" in patch:
        v = patch["transport"]
        if v is None:
            target = base_t
        elif not isinstance(v, str) or v not in PROTOCOL_ORDER:
            raise Error("protocol must be one of %s" % ", ".join(PROTOCOL_ORDER), "hardware.transport")
        else:
            target = v
    fields = protocol_fields(m, target)
    pdefs = protocol_defaults(m, target)
    if target == cur_t:
        out = {k: cur[k] for k in fields if k in cur}
    else:
        out = {k: copy.deepcopy(pdefs[k]) for k in fields if k in pdefs}
    for k, v in patch.items():
        if k == "wiring_note":                     # removed field; ignore legacy clients
            continue
        if k == "transport":
            continue
        if k not in fields:
            raise Error("unknown hardware field '%s' for protocol '%s'" % (k, target), "hardware." + str(k))
        if v is None:
            if k in pdefs:
                out[k] = copy.deepcopy(pdefs[k])
            else:
                out.pop(k, None)
            continue
        out[k] = validate_value(v, k, fields[k], Error, target)
    stored = {}
    if target != base_t:
        stored["transport"] = target
    for k in fields:
        if k in out and out[k] != pdefs.get(k):
            stored[k] = out[k]
    merged = dict(pdefs)
    merged.update(stored)
    if len(encode(merged, m)) > MAX_CFG:
        raise Error("hardware configuration is too large", "hardware")
    return stored


def effective(m, pr):
    base = defaults(m)
    ov = pr.get("hardware")
    if not isinstance(ov, dict):
        return base
    base_t = driver_transport(m)
    t = ov.get("transport", base_t)
    if not isinstance(t, str) or t not in PROTOCOL_ORDER:
        t = base_t
    out = protocol_defaults(m, t)
    out["transport"] = t
    fields = protocol_fields(m, t)
    for k, v in ov.items():
        if k == "transport" or k not in fields:
            continue
        try:
            out[k] = validate_value(v, k, fields[k], ValueError, t)
        except (ValueError, TypeError):
            continue          # a hand-edited invalid value falls back to the default
    return out


def available_i2c():
    out = []
    for p in glob.glob("/dev/i2c-*"):
        m = re.fullmatch(r"/dev/i2c-([0-9]+)", p)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


def warnings(eff, all_eff):
    hw = eff.get("hardware") or {}
    m = eff["manifest"]
    out = []
    t = hw.get("transport")
    sup = supported_transports(m)
    if t and sup and t not in sup:
        out.append("This driver natively supports: %s; other protocols require driver support." % ", ".join(PROTOCOL_LABELS.get(x, x) for x in sup))
    if t != "i2c":
        return out
    sc = schema(m)
    bus, addr = hw.get("bus"), hw.get("addr")
    if not os.path.exists("/dev/i2c-%s" % bus):
        out.append("/dev/i2c-%s does not exist on this board. Enable the corresponding I2C overlay or choose another bus; the sensor cannot read until the bus is available." % bus)
    try:
        n = int(str(addr), 16)
    except ValueError:
        return out
    options = sc.get("addr_options") or []
    if driver_transport(m) != "i2c":
        pass
    elif sc.get("addr_fixed") or sc.get("address_fixed"):
        default = defaults(m).get("addr")
        if n != int(default, 16):
            out.append("%s has a fixed address of %s. At %s it will probably not respond." % (m["model"], default, addr))
    elif options and n not in [int(x, 16) for x in options]:
        out.append("%s is not a supported address for %s (supported: %s). The sensor may not respond." % (addr, m["model"], ", ".join(options)))
    # Also warn while editing a disabled sensor, before it is turned back on.
    for o in all_eff:
        oh = o.get("hardware") or {}
        if o["id"] != eff["id"] and oh.get("transport") == "i2c" and oh.get("bus") == bus:
            try:
                same = int(str(oh.get("addr")), 16) == n
            except ValueError:
                same = False
            if same:
                out.append("Same I2C bus and address as %s; avoid polling the same physical chip with two instances or check for an I2C address conflict." % o["id"])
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
