"""t93u: per-sensor derived readings as a small Python function.

    def derive(raw):
        return {"feels_like": round(apparent_temp(raw["temp"], raw["hum"]), 2)}

raw is a dict of this sensor's raw readings from the latest sample (None when a value is missing).
The returned dict's keys become derived readings <id>.<key>; values may be numbers or strings
(e.g. "Good"), None means "no value this time".

Safety (the code comes from the web UI, so it is treated as untrusted):
  * checked with ast before it ever runs: no import, global, nonlocal, while, class, with, yield,
    async, no names or attributes that start with "_" (no dunder access), ** only with a small
    constant exponent;
  * runs with a tiny builtins table (no __import__, open, eval, exec, compile, getattr, type, ...),
    a read-only math namespace and the helper functions below;
  * a line budget (sys.settrace) stops runaway loops; the output is validated (keys a-z0-9_, at
    most 16 readings, finite numbers, strings up to 64 characters).
This is a guard against mistakes and casual misuse on the LAN dev box, not a hardened sandbox.
"""
import ast
import math
import traceback
import re
import sys
import types

import mathexpr

SIG = "def derive(raw): return {...}"
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
MAX_SRC = 4000
MAX_KEYS = 16
MAX_STR = 64
MAX_LINES = 20000          # executed lines per call (settrace budget)
MAX_POW = 8

FORBIDDEN = (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.While, ast.ClassDef, ast.With,
             ast.AsyncWith, ast.AsyncFunctionDef, ast.AsyncFor, ast.Await, ast.Yield, ast.YieldFrom,
             ast.Lambda, ast.Starred)
NICE = {ast.Import: "import", ast.ImportFrom: "import", ast.Global: "global", ast.Nonlocal: "nonlocal",
        ast.While: "while loops (use for)", ast.ClassDef: "class", ast.With: "with", ast.Lambda: "lambda",
        ast.Yield: "yield", ast.YieldFrom: "yield", ast.Starred: "*args"}
BLOCKED_NAMES = {"eval", "exec", "compile", "open", "input", "getattr", "setattr", "delattr", "globals", "locals",
                 "vars", "dir", "type", "object", "breakpoint", "help", "memoryview", "super", "classmethod",
                 "staticmethod", "property", "exit", "quit"}


class DeriveError(ValueError):
    def __init__(self, msg, line=None):
        super().__init__(("line %d: %s" % (line, msg)) if line else msg)
        self.line = line


def _f(fn):
    """Wrap a mathexpr helper: None in → None out (a missing reading never raises)."""
    def w(*a):
        if any(x is None for x in a):
            return None
        return fn(*a)
    w.__name__ = fn.__name__
    return w


def clamp(x, lo, hi):
    return None if x is None else max(lo, min(hi, x))


_MATH = types.SimpleNamespace(**{k: getattr(math, k) for k in (
    "sqrt", "exp", "log", "log10", "log2", "pow", "floor", "ceil", "fabs", "isfinite", "isnan",
    "sin", "cos", "tan", "atan", "atan2", "hypot", "pi", "e")})
SAFE_BUILTINS = {k: __builtins__[k] if isinstance(__builtins__, dict) else getattr(__builtins__, k) for k in (
    "round", "abs", "min", "max", "int", "float", "str", "bool", "len", "sum", "any", "all",
    "range", "sorted", "enumerate", "zip", "list", "dict", "tuple", "set", "isinstance",
    "ValueError", "ZeroDivisionError", "TypeError", "KeyError", "Exception")}
SAFE_BUILTINS["True"], SAFE_BUILTINS["False"], SAFE_BUILTINS["None"] = True, False, None
_round = round


def _safe_round(x, n=None):
    """round() that passes None through, so round(apparent_temp(None, ..), 2) is just None."""
    return None if x is None else _round(x, n)


SAFE_BUILTINS["round"] = _safe_round
HELPERS = {"apparent_temp": _f(mathexpr.apparent_temp), "dew_point": _f(mathexpr.dew_point),
           "magnus_rh": _f(mathexpr.magnus_rh), "clamp": clamp, "math": _MATH}


def help_list():
    return ["apparent_temp(t, rh)", "dew_point(t, rh)", "magnus_rh(rh, t_meas, t_real)", "clamp(x, lo, hi)",
            "math.*", "round abs min max int float str bool len sum any all range sorted"]


def check(src):
    """Parse + validate; returns the ast.Module. Raises DeriveError (with a line number when known)."""
    if not isinstance(src, str) or not src.strip():
        raise DeriveError("empty code - write " + SIG)
    if len(src) > MAX_SRC:
        raise DeriveError("code is longer than %d characters" % MAX_SRC)
    try:
        tree = ast.parse(src, "<derive>", "exec")
    except SyntaxError as e:
        raise DeriveError("syntax error: %s" % (e.msg,), e.lineno)
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    rest = [n for n in tree.body if not isinstance(n, ast.FunctionDef)
            and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str))
            and not (isinstance(n, ast.Assign) and all(isinstance(t, ast.Name) for t in n.targets))]
    if rest:
        raise DeriveError("only def blocks and simple constants are allowed at the top level", rest[0].lineno)
    main = [f for f in funcs if f.name == "derive"]
    if len(main) != 1:
        raise DeriveError("define exactly one function: " + SIG)
    a = main[0].args
    if len(a.args) != 1 or a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or a.defaults:
        raise DeriveError("derive takes exactly one argument: derive(raw)", main[0].lineno)
    for f in funcs:
        if f.decorator_list:
            raise DeriveError("decorators are not allowed", f.lineno)
    for n in ast.walk(tree):
        ln = getattr(n, "lineno", None)
        if isinstance(n, FORBIDDEN):
            raise DeriveError("%s is not allowed" % NICE.get(type(n), type(n).__name__), ln)
        if isinstance(n, ast.FunctionDef) and n not in tree.body:
            raise DeriveError("nested functions are not allowed", ln)
        if isinstance(n, ast.Name) and (n.id.startswith("_") or n.id in BLOCKED_NAMES):
            raise DeriveError("'%s' is not allowed" % n.id, ln)
        if isinstance(n, ast.Attribute) and n.attr.startswith("_"):
            raise DeriveError("attributes starting with '_' are not allowed", ln)
        if isinstance(n, ast.arg) and n.arg.startswith("_"):
            raise DeriveError("names starting with '_' are not allowed", ln)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow):
            r = n.right
            if isinstance(r, ast.UnaryOp) and isinstance(r.op, (ast.USub, ast.UAdd)):
                r = r.operand
            if not (isinstance(r, ast.Constant) and isinstance(r.value, (int, float)) and abs(r.value) <= MAX_POW):
                raise DeriveError("** needs a constant exponent ≤ %d (use math.pow / math.exp)" % MAX_POW, ln)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult) and any(
                isinstance(x, (ast.List, ast.Tuple, ast.JoinedStr)) or (isinstance(x, ast.Constant) and isinstance(x.value, (str, bytes)))
                for x in (n.left, n.right)):
            raise DeriveError("repeating strings / lists with * is not allowed", ln)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 200:
            raise DeriveError("string constant too long", ln)
    return tree


def compile_derive(src):
    tree = check(src)
    code = compile(tree, "<derive>", "exec")
    g = {"__builtins__": dict(SAFE_BUILTINS)}
    g.update(HELPERS)
    exec(code, g)                    # only defines functions / constants (checked above)
    return g["derive"]


def _budget():
    left = [MAX_LINES]

    def tr(frame, event, arg):
        if frame.f_code.co_filename != "<derive>":
            return None
        if event == "line":
            left[0] -= 1
            if left[0] < 0:
                raise DeriveError("too many steps (runaway loop?)")
        return tr
    return tr


def _line_of(tb):
    ln = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<derive>":
            ln = tb.tb_lineno
        tb = tb.tb_next
    return ln


def clean_output(out, raw_keys=()):
    if out is None:
        return {}
    if not isinstance(out, dict):
        raise DeriveError("derive must return a dict, got %s" % type(out).__name__)
    if len(out) > MAX_KEYS:
        raise DeriveError("at most %d derived readings" % MAX_KEYS)
    res = {}
    for k, v in out.items():
        if not isinstance(k, str) or not KEY_RE.match(k):
            raise DeriveError("key %r: use a-z, 0-9, _ (start with a letter, ≤ 24)" % (k,))
        if k in raw_keys:
            raise DeriveError("key '%s' is a raw reading of this sensor - pick another name" % k)
        if v is None:
            res[k] = None
        elif isinstance(v, bool):
            res[k] = 1 if v else 0
        elif isinstance(v, (int, float)):
            res[k] = float(v) if math.isfinite(v) else None
            if isinstance(v, int) and abs(v) < 2 ** 53:
                res[k] = int(v)
        elif isinstance(v, str):
            if len(v) > MAX_STR or any(ord(c) < 32 for c in v):
                raise DeriveError("'%s': strings must be one line ≤ %d characters" % (k, MAX_STR))
            res[k] = v
        else:
            raise DeriveError("'%s': value must be a number, a string or None (got %s)" % (k, type(v).__name__))
    return res


def run(src_or_fn, raw, raw_keys=None, allow_scalar=False):
    """Run derive(raw) → clean dict. Raises DeriveError with the line of the failure."""
    fn = compile_derive(src_or_fn) if isinstance(src_or_fn, str) else src_or_fn
    raw = dict(raw or {})
    old = sys.gettrace()
    sys.settrace(_budget())
    try:
        out = fn(raw)
    except DeriveError:
        raise
    except RecursionError:
        raise DeriveError("recursion is too deep")
    except Exception as e:  # noqa: BLE001 - user code: report, never crash the caller
        raise DeriveError("%s: %s" % (type(e).__name__, e), _line_of(e.__traceback__))
    finally:
        sys.settrace(old)
    if allow_scalar and not isinstance(out, dict):
        # t118u: single-value derive(raw); caller maps it to the sensor's derived reading key
        return {"__scalar__": None if out is None else out}
    return clean_output(out, set(raw_keys if raw_keys is not None else raw))


_CACHE = {}


def cached(src):
    """compile_derive with a small cache (the pipe calls it once per sample)."""
    fn = _CACHE.get(src)
    if fn is None:
        fn = compile_derive(src)
        if len(_CACHE) > 32:
            _CACHE.clear()
        _CACHE[src] = fn
    return fn


# ---------------------------------------------------------------- t116u: one derived reading = one def derive(raw)
READING_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class _RawOnly(dict):
    """raw dict that only knows this sensor's raw readings (derived keys are never visible)."""

    def __init__(self, data, raw_keys, derived_keys):
        super().__init__(data)
        self._raw_keys = set(raw_keys or ())
        self._derived = set(derived_keys or ()) - self._raw_keys

    def _chk(self, k):
        if isinstance(k, str) and k in self._derived:
            raise KeyError("'%s' is a derived reading - a derived reading may only use this sensor's raw readings (%s)"
                           % (k, ", ".join(sorted(self._raw_keys))))

    def __getitem__(self, k):
        self._chk(k)
        return super().__getitem__(k)

    def get(self, k, default=None):
        self._chk(k)
        return super().get(k, default)


def _syn(e):
    try:
        txt = "".join(traceback.format_exception_only(e)).rstrip("\n")
    except Exception:
        txt = "SyntaxError: %s" % (e.msg or "invalid syntax")
    return txt or "SyntaxError: invalid syntax"


def check_reading(src):
    """check() but with verbatim Python SyntaxError text (source line + caret)."""
    if isinstance(src, str) and src.strip() and len(src) <= MAX_SRC:
        try:
            ast.parse(src, "<derive>", "exec")
        except SyntaxError as e:
            err = DeriveError(_syn(e))
            err.line = e.lineno
            err.offset = getattr(e, "offset", None)
            raise err
    return check(src)


def raw_refs(src):
    """Constant keys read from raw via raw["k"], raw.get("k") or "k" in raw."""
    refs = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return refs
    for n in ast.walk(tree):
        k = None
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == "raw":
            c = n.slice
            if isinstance(c, ast.Constant) and isinstance(c.value, str):
                k = c.value
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) \
                and n.func.value.id == "raw" and n.func.attr == "get" and n.args:
            c = n.args[0]
            if isinstance(c, ast.Constant) and isinstance(c.value, str):
                k = c.value
        elif isinstance(n, ast.Compare) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str) \
                and any(isinstance(c, ast.Name) and c.id == "raw" for c in n.comparators):
            k = n.left.value
        if k is not None:
            refs.append((k, getattr(n, "lineno", None)))
    return refs


def _verbatim_runtime(src, e):
    line = _line_of(e.__traceback__)
    try:
        txt = "".join(traceback.format_exception_only(type(e), e)).rstrip("\n")
    except Exception:
        txt = "%s: %s" % (type(e).__name__, e)
    if isinstance(e, KeyError):
        txt = "KeyError: %s" % (e.args[0] if e.args else "")
    if line:
        lines = str(src or "").splitlines()
        src_line = lines[line - 1] if 0 < line <= len(lines) else ""
        msg = "Line %d: %s" % (line, txt)
        if src_line.strip():
            msg += "\n    " + src_line.strip()
        return msg, line
    return txt, None


def clean_value(k, v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            return None
        if isinstance(v, int) and abs(v) < 2 ** 53:
            return int(v)
        return float(v)
    if isinstance(v, str):
        if len(v) > MAX_STR or any(ord(c) < 32 for c in v):
            raise DeriveError("'%s': strings must be one line ≤ %d characters" % (k, MAX_STR))
        return v
    raise DeriveError("'%s': must return a number, a string, a bool or None (got %s)" % (k, type(v).__name__))


def run_reading(src, raw, raw_keys, key, derived_keys=()):
    """Run one derived reading's def derive(raw) on raw-only values.
    Returns a number / string / bool / None. A dict return (legacy derive(raw) -> {...}) picks out key."""
    check_reading(src)
    rk = set(raw_keys or ())
    dk = set(derived_keys or ())
    for k, ln in raw_refs(src):
        if k not in rk:
            raise DeriveError("'%s' is not a raw reading of this sensor - a derived reading may only use raw readings (%s)"
                              % (k, ", ".join(sorted(rk)) or "none"), ln)
    fn = compile_derive(src)
    r = _RawOnly({k: (raw or {}).get(k) for k in rk}, rk, dk)
    old = sys.gettrace()
    sys.settrace(_budget())
    try:
        out = fn(r)
    except DeriveError:
        raise
    except RecursionError:
        raise DeriveError("recursion is too deep")
    except Exception as e:  # noqa: BLE001
        msg, ln = _verbatim_runtime(src, e)
        err = DeriveError(msg)
        err.line = ln
        raise err
    finally:
        sys.settrace(old)
    if isinstance(out, dict):
        # t118u: per-reading derived code returns a single value (like Page Editor compute(sensors))
        raise DeriveError("derive(raw) returned a dict - return a single value directly, e.g. return round(raw[\"%s\"], 2)"
                          % (sorted(raw_keys or ["temp"])[0]))
    return clean_value(key, out)
