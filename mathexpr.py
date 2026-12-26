"""t92u: safe math expressions for derived readings (no eval, no attributes, no imports).

Used for
  * per-sensor derived readings (drivers + data/sensor_prefs.json): evaluated by sensorpipe
    right after every acquire, over that sensor's raw readings, e.g. "apparent_temp(temp, hum)";
  * page-level derived readings (devices.json layout.derived): only parsed / checked here
    (the browser evaluates them, static/derive.js has the same grammar and functions), e.g.
    "aht21.temp - temp".

Grammar (identical in static/derive.js):
    numbers, names (a-z, 0-9, _), + - * / , unary minus, parentheses and calls of the
    whitelisted functions below. Page expressions may also use "<sensor>.<key>" names.
A missing input (None), a division by zero, a domain error (log(-1), sqrt(-1)) or a
non-finite result gives None (no value), never an exception at evaluation time.

Implementation: ast.parse(src, mode="eval") and a strict node whitelist. Only Expression,
BinOp(+ - * /), UnaryOp(- +), numeric Constant, Name and Call(<whitelisted name>, positional
args) are accepted; everything else (attributes, subscripts, comprehensions, lambdas,
strings, keywords, comparisons, **) is refused when the expression is compiled.
"""
import ast
import math
import re

MAX_LEN = 200
MAX_NODES = 120
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
REF_RE = re.compile(r"\b([a-z][a-z0-9_]{0,31})\.([a-z][a-z0-9_]{0,23})\b")


class ExprError(ValueError):
    pass


def _es(t):
    """Saturation vapour pressure (hPa), Magnus form (Sonntag 1990 constants)."""
    return 6.112 * math.exp(17.62 * t / (243.12 + t))


def apparent_temp(t, h):
    """Australian BoM apparent temperature, still indoor air (wind 0): T + 0.33 e - 4.0."""
    e = (h / 100.0) * 6.105 * math.exp(17.27 * t / (237.7 + t))
    return t + 0.33 * e - 4.0


def dew_point(t, h):
    """Dew point (°C) from temperature (°C) and relative humidity (%RH), Magnus formula."""
    g = math.log(h / 100.0) + 17.62 * t / (243.12 + t)
    return 243.12 * g / (17.62 - g)


def magnus_rh(rh, t_meas, t_real):
    """RH at t_real when the same air (same vapour pressure) reads rh at t_meas."""
    return rh * _es(t_meas) / _es(t_real)


def _round(x, n=0):
    n = int(n)
    if not 0 <= n <= 6:
        raise ValueError("round digits must be 0-6")
    f = 10.0 ** n
    return math.floor(abs(x) * f + 0.5) / f * (1 if x >= 0 else -1)   # half away from zero (same as derive.js)


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


# name: (function, min args, max args, help)
FUNCS = {
    "apparent_temp": (apparent_temp, 2, 2, "apparent_temp(t, h) - feels-like °C from temperature and %RH"),
    "dew_point": (dew_point, 2, 2, "dew_point(t, h) - dew point °C (Magnus)"),
    "magnus_rh": (magnus_rh, 3, 3, "magnus_rh(rh, t_meas, t_real) - RH re-computed for the real temperature"),
    "abs": (abs, 1, 1, "abs(x)"),
    "min": (min, 2, 8, "min(a, b, ...)"),
    "max": (max, 2, 8, "max(a, b, ...)"),
    "round": (_round, 1, 2, "round(x, digits=0) - half away from zero"),
    "clamp": (_clamp, 3, 3, "clamp(x, lo, hi)"),
    "exp": (math.exp, 1, 1, "exp(x)"),
    "log": (math.log, 1, 1, "log(x) - natural logarithm"),
    "sqrt": (math.sqrt, 1, 1, "sqrt(x)"),
}
_BINOPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
           ast.Div: lambda a, b: a / b}


def _check(tree, allowed):
    """Raise ExprError for anything outside the whitelist; return the variable names used (in order)."""
    names = []
    count = 0
    for n in ast.walk(tree):
        count += 1
        if count > MAX_NODES:
            raise ExprError("expression is too complex")
        if isinstance(n, ast.Expression):
            continue
        if isinstance(n, ast.BinOp):
            if type(n.op) not in _BINOPS:
                raise ExprError("only + - * / are allowed")
        elif isinstance(n, ast.UnaryOp):
            if not isinstance(n.op, (ast.USub, ast.UAdd)):
                raise ExprError("only unary - is allowed")
        elif isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or not isinstance(n.value, (int, float)):
                raise ExprError("only numbers are allowed as constants")
        elif isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.func.id not in FUNCS:
                raise ExprError("unknown function%s" % (" '%s'" % n.func.id if isinstance(n.func, ast.Name) else ""))
            if n.keywords or any(isinstance(a, ast.Starred) for a in n.args):
                raise ExprError("%s(): positional arguments only" % n.func.id)
            _, lo, hi, _h = FUNCS[n.func.id]
            if not lo <= len(n.args) <= hi:
                raise ExprError("%s() takes %s argument%s" % (n.func.id, lo if lo == hi else "%d-%d" % (lo, hi), "" if hi == 1 else "s"))
        elif isinstance(n, ast.Name):
            if not isinstance(n.ctx, ast.Load):
                raise ExprError("names can only be read")
            continue   # checked below (a function name is only valid as Call.func)
        elif isinstance(n, (ast.Load, ast.operator, ast.unaryop)):
            continue
        else:
            raise ExprError("'%s' is not allowed in a formula" % type(n).__name__)
    func_nodes = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and id(n) not in func_nodes:
            if n.id in FUNCS:
                raise ExprError("%s is a function: call it, e.g. %s" % (n.id, FUNCS[n.id][3].split(" - ")[0]))
            if not NAME_RE.match(n.id):
                raise ExprError("bad name '%s'" % n.id)
            if allowed is not None and n.id not in allowed:
                raise ExprError("unknown reading '%s' (available: %s)" % (n.id, ", ".join(sorted(allowed)) or "none"))
            if n.id not in names:
                names.append(n.id)
    return names


def _parse(src):
    if not isinstance(src, str) or not src.strip():
        raise ExprError("empty expression")
    if len(src) > MAX_LEN:
        raise ExprError("expression is longer than %d characters" % MAX_LEN)
    if "__" in src:
        raise ExprError("'__' is not allowed")
    try:
        return ast.parse(src.strip(), mode="eval")
    except SyntaxError as e:
        raise ExprError("syntax error%s" % (" at column %d" % e.offset if e.offset else ""))


class Expr:
    """A compiled, checked expression. .names = variables it reads; .eval(vars) → float or None."""

    def __init__(self, src, allowed=None):
        self.src = src.strip() if isinstance(src, str) else src
        self.tree = _parse(src)
        self.names = _check(self.tree, None if allowed is None else set(allowed))

    def eval(self, values):
        fn = getattr(self, "_fast", None)
        if fn is None:
            fn = self._fast = self._compile_fast()
        if fn is not False:
            return fn(values)
        try:
            v = self._ev(self.tree.body, values)
        except (ZeroDivisionError, ValueError, OverflowError, TypeError):
            return None
        if v is None or not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            return None
        return float(v)

    def _compile_fast(self):
        """t126u: compile the checked expression to a Python function (same result as the
        recursive AST interpreter _ev, ~10x faster on the board). Falls back to _ev (False)."""
        def var(vals, name):
            v = vals.get(name)
            if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise TypeError("missing")
            return v

        def src(n):
            if isinstance(n, ast.Constant):
                return repr(n.value)
            if isinstance(n, ast.Name):
                return "_var(_vals, %r)" % n.id
            if isinstance(n, ast.UnaryOp):
                return ("(-%s)" if isinstance(n.op, ast.USub) else "(+%s)") % src(n.operand)
            if isinstance(n, ast.BinOp):
                op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}[type(n.op)]
                return "(%s %s %s)" % (src(n.left), op, src(n.right))
            if isinstance(n, ast.Call):
                return "_fn[%r](%s)" % (n.func.id, ", ".join(src(a) for a in n.args))
            raise TypeError("unsupported")

        try:
            body = src(self.tree.body)
            nl = chr(10)
            code = compile(nl.join(["def _fast_eval(_vals):", "    try:", "        v = %s" % body,
                                    "    except (ZeroDivisionError, ValueError, OverflowError, TypeError):", "        return None",
                                    "    if v is None or not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):", "        return None",
                                    "    return float(v)", ""]), "<mathexpr>", "exec")
        except Exception:
            return False
        ns = {"_var": var, "_fn": {k: v[0] for k, v in FUNCS.items()}, "math": math,
              "isinstance": isinstance, "float": float, "int": int, "bool": bool}
        exec(code, ns)
        return ns["_fast_eval"]

    def _ev(self, n, vals):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            v = vals.get(n.id)
            if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise TypeError("missing")
            return v
        if isinstance(n, ast.UnaryOp):
            a = self._ev(n.operand, vals)
            return -a if isinstance(n.op, ast.USub) else a
        if isinstance(n, ast.BinOp):
            return _BINOPS[type(n.op)](self._ev(n.left, vals), self._ev(n.right, vals))
        if isinstance(n, ast.Call):
            fn = FUNCS[n.func.id][0]
            return fn(*[self._ev(a, vals) for a in n.args])
        raise TypeError("unsupported")


def compile_expr(src, allowed=None):
    return Expr(src, allowed)


def evaluate(src, values, allowed=None):
    return Expr(src, allowed).eval(values)


def page_refs(src):
    """Readings used by a page-level expression (may contain "<sensor>.<key>" names), in order.
    The dotted names are swapped for placeholders before the same whitelist check runs."""
    if not isinstance(src, str):
        raise ExprError("empty expression")
    refs = []

    def sub(m):
        r = m.group(0)
        if r not in refs:
            refs.append(r)
        return "r%d_" % refs.index(r)
    plain = REF_RE.sub(sub, src)
    names = Expr(plain).names
    out = []
    for nm in names:
        m = re.match(r"^r(\d+)_$", nm)
        ref = refs[int(m.group(1))] if m and int(m.group(1)) < len(refs) else nm
        if ref not in out:
            out.append(ref)
    if not out:
        raise ExprError("use at least one sensor reading")
    return out


def help_list():
    return [{"name": k, "args": [v[1], v[2]], "help": v[3]} for k, v in FUNCS.items()]
