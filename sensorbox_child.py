"""t59u sandbox child: runs ONE sensor read script (see sensorbox.py).

Started as ``python3 -I -S -B sensorbox_child.py`` with rlimits; reads one JSON job on
stdin, writes one JSON line on stdout. The script is re-checked here, compiled, and
executed with a whitelisted builtins dict. All bus helpers are dry-run mocks.
"""
import ast
import json
import math as _math
import struct as _struct
import sys
import time as _time

import os as _os  # noqa: E402  (only to find sensorbox.py; never reachable from a script)
sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import sensorbox as _box  # noqa: E402  (same directory; check() only)


class SensorError(Exception):
    pass


_LOG = []
_WRITES = []
_SLEPT = [0.0]
_JOB = {}
_T = [0.0]


def _num_list(b, name):
    if not isinstance(b, (list, tuple)) or not all(isinstance(x, int) and 0 <= x <= 255 for x in b):
        raise SensorError("%s must be a list of bytes 0–255" % name)
    return list(b)


# ------------------------------------------------------------------ JS-compatible numbers
def _u32(v):
    return int(v) & 0xFFFFFFFF


def _i32(v):
    v = _u32(v)
    return v - 0x100000000 if v & 0x80000000 else v


def _imul(a, b):
    return _i32(_u32(a) * _u32(b))


def hash01(seed):
    """Same as common.js u01(seed): a deterministic number in [0, 1)."""
    seed = float(seed)
    if seed != seed or seed in (float("inf"), float("-inf")):
        seed = 0.0
    x = _imul(_i32(seed) ^ _i32(0x9e3779b9), 0x21f0aaad)
    x = _imul(x ^ (_u32(x) >> 15), 0x735a2d97)
    return _u32(x ^ (_u32(x) >> 15)) / 4294967296.0


def noise(t, period, salt):
    """Same as common.js valueNoise(t, period, salt): smooth noise in [0, 1)."""
    p = float(t) / float(period)
    i = float(_math.floor(p))
    f = p - i
    s = f * f * (3 - 2 * f)
    return hash01(i * 1103515245.0 + salt) * (1 - s) + hash01((i + 1) * 1103515245.0 + salt) * s


def _local(t):
    return int(_math.floor(float(t) + _JOB.get("tz_min", 0) * 60))


def hour(t=None):
    """Local hour of day as a float (0–24), in the browser's time zone."""
    x = _local(_T[0] if t is None else t)
    return (x // 3600) % 24 + ((x // 60) % 60) / 60 + (x % 60) / 3600


def minute(t=None):
    x = _local(_T[0] if t is None else t)
    return (x // 60) % 1440


def _ymd(t):
    days = _local(t) // 86400
    # civil-from-days (Howard Hinnant), days since 1970-01-01
    z = days + 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    return (y + (1 if m <= 2 else 0), m, d, days)


def weekday(t=None):
    """0 = Sunday … 6 = Saturday (like JS getDay)."""
    return (_ymd(_T[0] if t is None else t)[3] + 4) % 7


def day_seed(t=None):
    """YYYYMMDD of the local date (common.js daySeed)."""
    y, m, d, _ = _ymd(_T[0] if t is None else t)
    return y * 10000 + m * 100 + d


def daily_wave(t, mean, amp, peak_hour=14.0):
    """mean + amp·cos(2π(h − peak_hour)/24): a smooth daily cycle peaking at peak_hour."""
    return mean + amp * _math.cos((hour(t) - peak_hour) / 24.0 * 2 * _math.pi)


# ------------------------------------------------------------------ general helpers
def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def rnd(x, d=0):
    """Round half up like JavaScript Math.round (Python's round() rounds half to even)."""
    k = 10 ** int(d)
    v = _math.floor(x * k + 0.5) / k
    return int(v) if d == 0 else v


def log(*a):
    if len(_LOG) < _box.MAX_LOG:
        _LOG.append(" ".join(str(x) for x in a)[:300])


def fail(msg="read failed"):
    raise SensorError(str(msg)[:300])


def unpack(fmt, b):
    if not isinstance(fmt, str) or len(fmt) > 32 or any(c not in "<>!=xbBhHiIlLqQfd?0123456789" for c in fmt):
        raise SensorError("unpack: format may use only <>!= x b B h H i I l L q Q f d ? and counts")
    return list(_struct.unpack(fmt, bytes(_num_list(b, "unpack data"))))


def _word(b, off, n, big, signed):
    b = _num_list(b, "data")
    if off < 0 or off + n > len(b):
        raise SensorError("not enough bytes (need %d at offset %d, have %d)" % (n, off, len(b)))
    return int.from_bytes(bytes(b[off:off + n]), "big" if big else "little", signed=signed)


def u16be(b, off=0): return _word(b, off, 2, True, False)
def s16be(b, off=0): return _word(b, off, 2, True, True)
def u16le(b, off=0): return _word(b, off, 2, False, False)
def s16le(b, off=0): return _word(b, off, 2, False, True)
def u24be(b, off=0): return _word(b, off, 3, True, False)


def bits(v, lo, n=1):
    """n bits of v starting at bit lo."""
    return (int(v) >> int(lo)) & ((1 << int(n)) - 1)


def crc8(b, poly=0x31, init=0xFF):
    """CRC-8 (Sensirion / AHT style by default: poly 0x31, init 0xFF)."""
    c = init & 0xFF
    for x in _num_list(b, "crc8 data"):
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ poly) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def checksum8(b):
    return sum(_num_list(b, "checksum data")) & 0xFF


def sleep_ms(ms):
    """Dry run: recorded, not slept (at most 5 s total per read)."""
    ms = float(ms)
    if ms < 0:
        raise SensorError("sleep_ms: negative")
    _SLEPT[0] += ms
    if _SLEPT[0] > 5000:
        raise SensorError("sleep_ms: more than 5 s in one read")


def now():
    return _T[0]


def apparent_temp(t, rh):
    """Indoor apparent temperature (same formula as the temperature page)."""
    e = (rh / 100.0) * 6.105 * _math.exp(17.27 * t / (237.7 + t))
    return t + 0.33 * e - 4.0


# ------------------------------------------------------------------ mock buses (dry run)
class _NS:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def _mock(kind):
    return ((_JOB.get("mock") or {}).get(kind)) or {}


def _key(v):
    return "0x%02x" % int(v)


def _rec(kind, **kw):
    if len(_WRITES) < 100:
        _WRITES.append(dict(kw, bus=kind))


def _gpio_read(pin):
    return int((_mock("gpio").get(str(int(pin))) or 0) and 1)


def _gpio_write(pin, v):
    _rec("gpio", pin=int(pin), value=1 if v else 0)


def _dht_frame(pin):
    """5 bytes [hum_int, hum_dec, temp_int, temp_dec, checksum]. Dry run: rebuilt from the
    latest reading production stored (dht11.c on the same pin), or test.mock.dht_frame."""
    m = _JOB.get("mock") or {}
    if isinstance(m.get("dht_frame"), list):
        return _num_list(m["dht_frame"], "mock dht_frame")
    r = _JOB.get("latest")
    if not r or r.get("temp_c") is None or r.get("humidity_pct") is None:
        return None
    t, h = float(r["temp_c"]), float(r["humidity_pct"])
    neg = t < 0
    t = abs(t)
    ti, td = int(t), int(round((t - int(t)) * 10)) % 10
    hi, hd = int(h), int(round((h - int(h)) * 10)) % 10
    f = [hi & 0xFF, hd, (ti & 0x7F) | (0x80 if neg else 0), td]
    return f + [sum(f) & 0xFF]


def _pulses(pin, n=0):
    return list((_mock("gpio").get("pulses")) or [])


def _i2c_read(addr, reg, n=1):
    dev = _mock("i2c").get(_key(addr))
    if dev is None:
        raise SensorError("i2c: no device at %s (dry run: add it to test.mock.i2c)" % _key(addr))
    data = dev.get(_key(reg)) if isinstance(dev, dict) else None
    if data is None:
        raise SensorError("i2c %s: register %s not in the mock" % (_key(addr), _key(reg)))
    data = _num_list(data if isinstance(data, list) else [data], "mock register")
    return (data * (int(n) // max(1, len(data)) + 1))[:int(n)]


def _i2c_read_raw(addr, n):
    dev = _mock("i2c").get(_key(addr))
    if dev is None:
        raise SensorError("i2c: no device at %s (dry run: add it to test.mock.i2c)" % _key(addr))
    data = dev.get("raw") if isinstance(dev, dict) else dev
    data = _num_list(data or [], "mock raw")
    if len(data) < int(n):
        raise SensorError("i2c %s: mock raw has %d bytes, read wants %d" % (_key(addr), len(data), int(n)))
    return data[:int(n)]


def _i2c_write(addr, data):
    _rec("i2c", addr=_key(addr), data=_num_list(data if isinstance(data, list) else [data], "i2c data"))


def _spi_xfer(data):
    data = _num_list(data, "spi data")
    _rec("spi", data=data)
    resp = _num_list(_mock("spi").get("response") or [0] * len(data), "mock spi response")
    return (resp + [0] * len(data))[:len(data)]


def _uart_write(data):
    if isinstance(data, str):
        data = list(data.encode("utf-8"))
    _rec("uart", data=_num_list(data, "uart data"))


def _uart_read(n):
    rx = _num_list(_mock("uart").get("rx") or [], "mock uart rx")
    return rx[:int(n)]


def _uart_readline():
    s = _mock("uart").get("line")
    return str(s) if s is not None else ""


def _adc_read(ch):
    v = _mock("adc").get(str(int(ch)))
    if v is None:
        raise SensorError("adc: channel %d not in test.mock.adc" % int(ch))
    return int(v)


def _latest():
    r = _JOB.get("latest")
    return dict(r) if r else None


_CUR = {"t": None, "vals": {}}


def value(name):
    """t61u: another reading, 'sensor.key' (e.g. value("dht11.temp")). The hub resolves
    other sensors' readings before the run; this sensor's own readings come from the
    shared read(ctx) result or readings computed earlier in the list."""
    if not isinstance(name, str) or "." not in name:
        raise SensorError("value() needs 'sensor.key', e.g. value(\"dht11.temp\")")
    sid, key = name.split(".", 1)
    if _JOB.get("kind") == "gets":            # t65u: results of get() scripts computed earlier
        if name in _GETS:
            return _GETS[name]
        raise SensorError("value(%r) is not computed before this reading" % name)
    if sid == (_JOB.get("ctx") or {}).get("id"):
        if key in _CUR["vals"]:
            return _CUR["vals"][key]
        raise SensorError("value(%r): this sensor has no reading '%s' computed before this one" % (name, key))
    rows = _JOB.get("ref_rows")
    if rows is not None:
        col = rows.get(name)
        if col is None:
            raise SensorError("value(%r) was not resolved by the hub" % name)
        return col.get(str(int(_T[0])))
    refs = _JOB.get("refs") or {}
    if name not in refs:
        raise SensorError("value(%r) was not resolved by the hub" % name)
    return refs[name]


def _env():
    b = __builtins__ if isinstance(__builtins__, dict) else __builtins__.__dict__
    safe = {k: b[k] for k in _box.BUILTINS}
    g = {"__builtins__": safe}
    g["math"] = _NS(**{k: getattr(_math, k) for k in _box.NAMESPACES["math"]})
    g["sim"] = _NS(noise=noise, hash01=hash01, hour=hour, weekday=weekday, day_seed=day_seed,
                   daily_wave=daily_wave, minute=minute)
    g["gpio"] = _NS(read=_gpio_read, write=_gpio_write, dht_frame=_dht_frame, pulses=_pulses)
    g["i2c"] = _NS(read=_i2c_read, write=_i2c_write, read_raw=_i2c_read_raw)
    g["spi"] = _NS(xfer=_spi_xfer)
    g["uart"] = _NS(read=_uart_read, write=_uart_write, readline=_uart_readline)
    g["adc"] = _NS(read=_adc_read)
    g["board"] = _NS(latest=_latest)
    for k in _box.HELPERS:
        g[k] = globals()[k]
    return g


def _where(tb):
    line = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<script>":
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def _one(v, key):
    if v is None:
        return None
    if isinstance(v, dict):
        v = v.get(key)
        if v is None:
            return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not _math.isfinite(v):
        raise SensorError("reading '%s' must return a finite number or None" % key)
    return v


def _read_all(fn, rfns, base, keys):
    """shared read(ctx) dict, then each reading's own read(ctx) (t61u) in list order."""
    out, warn = _clean(fn(base), keys)
    _CUR["vals"] = dict(out)
    for k, f in rfns:
        _CUR["vals"][k] = out[k] = _one(f(dict(base, shared=dict(_CUR["vals"]))), k)
    return out, warn


def _clean(out, keys):
    if not isinstance(out, dict):
        raise SensorError("read(ctx) must return a dict like {\"temp\": 25.1}, got %s" % type(out).__name__)
    res, warn = {}, []
    for k, v in out.items():
        if k not in keys:
            warn.append("'%s' is not one of the definition's values (ignored)" % k)
            continue
        if v is None:
            res[k] = None
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not _math.isfinite(v):
            raise SensorError("value '%s' must be a finite number or None" % k)
        res[k] = v
    return res, warn


_GETS = {}


def _gets():
    """t65u: one get() per reading, in dependency order; each in a fresh namespace without hardware helpers."""
    out = {}
    ctx = _JOB.get("ctx") or {}
    t0 = _time.monotonic()
    for ref, src in _JOB.get("gets") or []:
        g = _env()
        for k in _box.HARDWARE:
            g.pop(k, None)
        g["ctx"] = json.loads(json.dumps(ctx))
        try:
            exec(compile(ast.parse(src, "<script>"), "<script>", "exec"), g)  # noqa: S102 (checked subset)
            v = g["get"]()
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
                if v is None:
                    raise SensorError("get() returned None")
                raise SensorError("get() must return a number, not %s" % type(v).__name__)
            _GETS[ref] = v
            out[ref] = {"value": v}
        except KeyError as e:
            out[ref] = {"value": None, "error": "ctx has no %s yet" % e, "line": _where(sys.exc_info()[2])}
        except Exception as e:  # noqa: BLE001
            out[ref] = {"value": None, "error": "%s: %s" % (type(e).__name__ if not isinstance(e, SensorError) else "error", str(e)[:200]),
                        "line": _where(sys.exc_info()[2])}
    print(json.dumps({"ok": True, "results": out, "log": _LOG, "elapsed_ms": round((_time.monotonic() - t0) * 1000, 1)}, allow_nan=False))


def main():
    global _JOB
    _JOB = json.loads(sys.stdin.read() or "{}")
    if _JOB.get("kind") == "gets":
        return _gets()
    src = _JOB.get("script") or ""
    errs = _box.check(src)
    if errs:
        print(json.dumps({"ok": False, "error": dict(errs[0], kind="check"), "errors": errs}))
        return
    keys = _JOB.get("keys") or []
    g = _env()
    t_start = _time.monotonic()
    try:
        exec(compile(ast.parse(src, "<script>"), "<script>", "exec"), g)  # noqa: S102 (checked subset)
        fn = g.get("read")
        if not callable(fn):
            raise SensorError("define read(ctx)")
        base = _JOB.get("ctx") or {}
        rfns = []
        for k, rsrc in (_JOB.get("readings") or {}).items():
            gk = _env()
            exec(compile(ast.parse(rsrc, "<script>"), "<script>", "exec"), gk)  # noqa: S102 (checked subset)
            rfns.append((k, gk["read"]))
        times = _JOB.get("times")
        if times is None:
            _T[0] = float(_JOB.get("t") or _time.time())
            ctx = dict(base, t=_T[0])
            vals, warn = _read_all(fn, rfns, ctx, keys)
            reply = {"ok": True, "values": vals, "warnings": warn, "t": _T[0]}
        else:
            rows, warn = [], []
            for t in times:
                _T[0] = float(t)
                del _WRITES[:]
                _SLEPT[0] = 0.0
                vals, w = _read_all(fn, rfns, dict(base, t=_T[0]), keys)
                if w and not warn:
                    warn = w
                rows.append([t] + [vals.get(k) for k in keys])
            reply = {"ok": True, "keys": keys, "rows": rows, "warnings": warn}
    except SensorError as e:
        reply = {"ok": False, "error": {"kind": "sensor", "message": str(e), "line": _where(sys.exc_info()[2]), "col": None}}
    except RecursionError:
        reply = {"ok": False, "error": {"kind": "runtime", "message": "recursion too deep", "line": None, "col": None}}
    except MemoryError:
        reply = {"ok": False, "error": {"kind": "runtime", "message": "memory limit", "line": None, "col": None}}
    except Exception as e:  # noqa: BLE001
        reply = {"ok": False, "error": {"kind": "runtime", "message": "%s: %s" % (type(e).__name__, str(e)[:240]),
                                        "line": _where(sys.exc_info()[2]), "col": None}}
    reply["log"] = _LOG
    reply["writes"] = _WRITES[:50]
    reply["slept_ms"] = _SLEPT[0]
    reply["elapsed_ms"] = round((_time.monotonic() - t_start) * 1000, 1)
    print(json.dumps(reply, allow_nan=False))


if __name__ == "__main__":
    sys.setrecursionlimit(200)
    main()
