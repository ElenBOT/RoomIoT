#!/usr/bin/env python3
"""t107u: page-level computed metrics as a small sandboxed Python function.

    def compute(sensors):
        return round(sensors["aht21.temp"] - sensors["aht20.temp"], 2)

`sensors` is a dict containing ONLY the referenced sensor raw/derived metrics
(e.g. "aht20.temp", "aht20.feels_like"). Computed metrics CANNOT reference other
computed metrics (no nesting).

Safety follows derivepy.py:
  * AST checked before execution: no import, global, nonlocal, while, class, with,
    yield, async, lambda, starred, no names/attributes starting with "_", exponent
    ** capped at MAX_POW.
  * Restricted builtins + read-only math and mathexpr helpers.
  * an execution budget (t126u: instrumented loop/call ticks, no sys.settrace) stops runaway loops.
  * Output validated: None, finite number (int/float, not bool), or str <= 64 chars.
"""
import ast
import bisect
import contextvars
import math
import re
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import derivepy
import mathexpr

SIG = "def compute(sensors): return ..."
MAX_SRC = 4000
MAX_STR = 64
MAX_LINES = 20000
MAX_POW = 8
REF_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*\.[A-Za-z_][A-Za-z0-9_]*$")
DOT_REF_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_-]*\.[A-Za-z_][A-Za-z0-9_]*\b")


class ComputeError(ValueError):
    """t109u: the message is stored as-is (Python's own error text verbatim for syntax/runtime
    errors); line / offset carry the 1-based location so the editor can highlight it."""
    def __init__(self, msg, line=None, offset=None):
        super().__init__(msg)
        self.line = line
        self.offset = offset


def _syntax_error(src, e):
    """Python's own SyntaxError text (with source line + caret) via traceback.format_exception_only."""
    try:
        txt = "".join(traceback.format_exception_only(e)).rstrip("\n")
    except Exception:
        txt = "SyntaxError: %s" % (e.msg or "invalid syntax")
    if not txt.strip():
        txt = "SyntaxError: %s" % (e.msg or "invalid syntax")
    return ComputeError(txt, e.lineno, getattr(e, "offset", None))


def _user_frame_line(tb):
    line = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<compute>":
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def _runtime_error(src, e):
    """Verbatim Python exception (e.g. "Line 3: ZeroDivisionError: division by zero") + source line."""
    line = getattr(e, "lineno", None) if isinstance(e, SyntaxError) else None
    if line is None:
        line = _user_frame_line(e.__traceback__)
    try:
        txt = "".join(traceback.format_exception_only(type(e), e)).rstrip("\n")
    except Exception:
        txt = "%s: %s" % (type(e).__name__, e)
    if line:
        lines = str(src or "").splitlines()
        src_line = lines[line - 1] if 0 < line <= len(lines) else ""
        msg = "Line %d: %s" % (line, txt)
        if src_line.strip():
            msg += "\n    " + src_line.strip()
        return ComputeError(msg, line)
    return ComputeError(txt, None)


def is_python_compute(expr):
    return bool(re.search(r"^\s*def\s+compute\b", str(expr or ""), re.M))


def _rewrite_legacy_expr(expr):
    refs = []
    ref_map = {}

    def repl(m):
        tok = m.group(0)
        if tok not in ref_map:
            ident = "v%d" % len(refs)
            ref_map[tok] = ident
            refs.append(tok)
        return ref_map[tok]

    norm = DOT_REF_RE.sub(repl, expr)
    return norm, {v: k for k, v in ref_map.items()}


def _check_ast(src):
    if not isinstance(src, str) or not src.strip():
        raise ComputeError("code is empty")
    if len(src) > MAX_SRC:
        raise ComputeError("code exceeds %d characters" % MAX_SRC)
    try:
        tree = ast.parse(src, filename="<compute>", mode="exec")
    except SyntaxError as e:
        raise _syntax_error(src, e)

    fn_node = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "compute":
            fn_node = node
        elif isinstance(node, (ast.FunctionDef, ast.Assign, ast.AugAssign, ast.Expr)):
            pass
        else:
            raise ComputeError("top-level %s is not allowed; define %s" % (type(node).__name__, SIG), getattr(node, "lineno", None))

    if fn_node is None:
        raise ComputeError("must define %s" % SIG)
    args = fn_node.args
    if len(args.args) != 1 or args.vararg or args.kwarg or args.kwonlyargs:
        raise ComputeError("compute() must take exactly one argument: %s" % SIG, fn_node.lineno)
    param_name = args.args[0].arg
    if param_name.startswith("_"):
        raise ComputeError("parameter name cannot start with '_'", fn_node.lineno)

    refs = []
    seen_refs = set()

    for node in ast.walk(tree):
        line = getattr(node, "lineno", None)
        if isinstance(node, derivepy.FORBIDDEN) and not isinstance(node, ast.Lambda):  # t171u: lambda conditions
            raise ComputeError("%s is not allowed" % derivepy.NICE.get(type(node), type(node).__name__), line)
        if isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise ComputeError("names starting with '_' are not allowed", line)
            if node.id in derivepy.BLOCKED_NAMES:
                raise ComputeError("%r is not allowed" % node.id, line)
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ComputeError("attributes starting with '_' are not allowed", line)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_"):
            raise ComputeError("function names starting with '_' are not allowed", line)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            if not (isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float))
                    and not isinstance(node.right.value, bool) and 0 <= node.right.value <= MAX_POW):
                raise ComputeError("exponent ** must be a constant between 0 and %d" % MAX_POW, line)

        # Extract literal sensor references from param["sensor.field"] and param.get("sensor.field", ...)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == param_name:
            sl = node.slice
            if not (isinstance(sl, ast.Constant) and isinstance(sl.value, str)):
                raise ComputeError("%s[...] key must be a string literal like 'aht20.temp'" % param_name, line)
            k = sl.value.strip()
            if k not in seen_refs:
                seen_refs.add(k)
                refs.append((k, line))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and isinstance(node.func.value, ast.Name) and node.func.value.id == param_name
              and node.func.attr == "get"):
            if not node.args or not (isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                raise ComputeError("%s.get(...) key must be a string literal like 'aht20.temp'" % param_name, line)
            k = node.args[0].value.strip()
            if k not in seen_refs:
                seen_refs.add(k)
                refs.append((k, line))

        # t171u: metric argument of history helpers: first positional arg or metric=
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in HELPER_METRIC_FUNCS:
            arg = node.args[0] if node.args else None
            for kw in node.keywords:
                if kw.arg == "metric":
                    arg = kw.value
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                raise ComputeError("%s(...) metric must be a string literal like 'bh1750.lux' or 'light_on'" % node.func.id, line)
            k = arg.value.strip()
            if k not in seen_refs:
                seen_refs.add(k)
                refs.append((k, line))
        # t171u: a condition lambda may only depend on its own argument
        if isinstance(node, ast.Lambda):
            own = {a.arg for a in node.args.args}
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id not in own and sub.id not in LAMBDA_OK_NAMES:
                    raise ComputeError("condition lambda may only use its own argument (found %r)" % sub.id, line)

    return tree, refs


HELPER_METRIC_FUNCS = {"last_trigger", "sec_last", "sec_since", "n_triggers_since", "first_trigger_since", "history"}
LAMBDA_OK_NAMES = set(derivepy.SAFE_BUILTINS) | set(getattr(derivepy, "HELPERS", {})) | {"True", "False", "None"}


def _validate_refs(ref_items, allowed_refs=None, computed_keys=None):
    if not ref_items:
        raise ComputeError("must reference at least one sensor metric (e.g. sensors['aht20.temp'])")
    ckeys = set(computed_keys or ())
    allowed = set(allowed_refs) if allowed_refs is not None else None
    out = []
    for k, line in ref_items:
        if "." not in k:
            # t171u: bare key = computed metric of the same dashboard
            if k in ckeys:
                out.append(k)
                continue
            raise ComputeError("unknown computed metric %r on this dashboard (a bare key must name a computed metric of the same dashboard)" % k, line)
        if not REF_RE.match(k):
            raise ComputeError("invalid sensor metric reference %r (expected '<sensor_id>.<field>')" % k, line)
        if allowed is not None and k not in allowed:
            raise ComputeError("unknown sensor metric %r (only sensor raw/derived metrics and computed metrics of this dashboard are allowed)" % k, line)
        out.append(k)
    return out


def validate_python(code, allowed_refs=None, computed_keys=None):
    tree, ref_items = _check_ast(code)
    refs = _validate_refs(ref_items, allowed_refs=allowed_refs, computed_keys=computed_keys)
    return tree, refs


def validate_expr(expr, allowed_refs=None, computed_keys=None):
    """Validate either a Python def compute(sensors): function or a legacy math expression.
    Returns list of referenced sensor keys (<sensor_id>.<field>)."""
    text = str(expr or "").strip()
    if not text:
        raise ComputeError("computed expression is empty")
    if is_python_compute(text):
        _, refs = validate_python(text, allowed_refs=allowed_refs, computed_keys=computed_keys)
        return refs
    # Legacy math expression
    norm, ident_to_ref = _rewrite_legacy_expr(text)
    refs = list(ident_to_ref.values())
    if not refs:
        raise ComputeError("must reference at least one sensor metric (e.g. aht20.temp)")
    ckeys = set(computed_keys or ())
    allowed = set(allowed_refs) if allowed_refs is not None else None
    for r in refs:
        if r in ckeys:
            raise ComputeError("cannot reference computed metric %r (nesting is not allowed)" % r)
        if allowed is not None and r not in allowed:
            raise ComputeError("unknown sensor metric %r (only sensor raw/derived metrics are allowed)" % r)
    try:
        mathexpr.compile_expr(norm)
    except Exception as e:
        raise ComputeError("expression syntax error: %s" % e)
    return refs


def expr_refs(expr):
    """Extract sensor metric references from either Python compute() or legacy math expression."""
    text = str(expr or "").strip()
    if not text:
        return []
    if is_python_compute(text):
        try:
            _, ref_items = _check_ast(text)
            return [k for k, _ in ref_items]
        except ComputeError:
            return []
    _, ident_to_ref = _rewrite_legacy_expr(text)
    return list(ident_to_ref.values())


def _clean_result(v):
    if v is None:
        return None
    # Check bool BEFORE (int, float) because isinstance(True, int) is True in Python!
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        f = float(v)
        if not math.isfinite(f):
            return None
        return f
    if isinstance(v, str):
        if len(v) > MAX_STR:
            raise ComputeError("returned string exceeds %d characters" % MAX_STR)
        return v
    raise ComputeError("compute() must return a number, bool, string, or None (got %s)" % type(v).__name__)


def compile_compute(code):
    """Compile a Python def compute(sensors): function and return (callable, refs)."""
    tree, ref_items = _check_ast(code)
    refs = [k for k, _ in ref_items]
    # t126u: runaway-loop budget without sys.settrace. settrace installs a Python
    # callback on every executed line of EVERY thread in the process, which cost
    # ~0.4 ms per compute() call on this board and slowed all concurrent requests.
    # Instead the compiled code itself is instrumented: every function entry and
    # every for-loop iteration / comprehension element calls a tick that raises
    # once MAX_LINES ticks are used up (for/while-free straight-line code is bounded
    # by MAX_SRC, and runaway recursion still ends in RecursionError).
    state = [0]

    def tick():
        state[0] += 1
        if state[0] > MAX_LINES:
            raise ComputeError("exceeded execution limit (%d lines)" % MAX_LINES)
        return True

    def guard(iterable):
        for item in iterable:
            tick()
            yield item

    tree = _instrument(tree)
    ns = {"__builtins__": derivepy.SAFE_BUILTINS, _TICK: tick, _GUARD: guard}
    ns.update(derivepy.HELPERS)
    ns.update(HISTORY_HELPERS)
    try:
        exec(compile(tree, "<compute>", "exec"), ns, ns)
    except SyntaxError as e:
        raise _syntax_error(code, e)
    except Exception as e:
        raise _runtime_error(code, e)
    fn = ns.get("compute")
    if not callable(fn):
        raise ComputeError("must define %s" % SIG)

    def run(sensors_dict):
        # Strictly pass ONLY the referenced sensor keys
        scoped = {r: sensors_dict.get(r) for r in refs}
        state[0] = 0
        try:
            res = fn(scoped)
        except ComputeError:
            raise
        except RecursionError:
            raise ComputeError("exceeded execution limit (recursion too deep)")
        except Exception as e:
            raise _runtime_error(code, e)
        return _clean_result(res)

    return run, refs


_TICK = "__budget_tick__"
_GUARD = "__budget_guard__"


def _instrument(tree):
    """t126u: wrap every for-loop / comprehension iterable in __budget_guard__(...) and count
    every function entry with __budget_tick__(). Line numbers are preserved."""
    def call(name, args, like):
        c = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=args, keywords=[])
        return ast.copy_location(c, like)

    class T(ast.NodeTransformer):
        def visit_FunctionDef(self, node):
            self.generic_visit(node)
            t = ast.Expr(value=call(_TICK, [], node))
            ast.copy_location(t, node)
            node.body.insert(0, t)
            return node

        def visit_For(self, node):
            self.generic_visit(node)
            node.iter = call(_GUARD, [node.iter], node.iter)
            return node

        def _gens(self, node):
            self.generic_visit(node)
            for g in node.generators:
                g.iter = call(_GUARD, [g.iter], g.iter)
            return node

        visit_ListComp = _gens
        visit_SetComp = _gens
        visit_GeneratorExp = _gens
        visit_DictComp = _gens

    tree = T().visit(tree)
    ast.fix_missing_locations(tree)
    return tree



# ------------------------------------------------------------------ t171u: history / time helpers v2
# Public helpers available inside compute():
#   sample_ts()                                   epoch seconds of the sample being computed
#   fmt_time(ts, fmt="%H:%M")                      Taipei time; adds the date if not the sample's day
#   history(ref)                                  [(ts, value), ...] with ts <= sample_ts() (bounded lookback)
#   last_trigger(metric, condition=None, edge="rising", hold_s=0)
#   sec_last(metric, condition=None, window_s=...)  seconds condition true in (t - window_s, t]
#   sec_since(metric, condition=None, start="day", offset_s=0)
#   n_triggers_since(metric, condition=None, edge="rising", start="week", offset_s=0)
# metric: "sensor.field" (raw/derived) or a bare key = computed metric of the same dashboard.
# condition: None (truthiness of the value) or a lambda depending only on the value.
# Timing: each sample counts until the next one, capped at GAP_CAP_S (180 s); the newest sample counts until t.
LOCAL_TZ = timezone(timedelta(hours=8))
GAP_CAP_S = 180
HISTORY_LOOKBACK_S = 7 * 86400
_HIST = contextvars.ContextVar("compute_hist", default=None)


class HistContext:
    def __init__(self, t, loader, page_id=None):
        self.t = int(t)
        self.loader = loader
        self.page_id = page_id if page_id is not None else getattr(loader, "page_id", None)


def db_history_loader(db, page_id=None):
    """Loader over a history DB connection. One loader per connection is reused so helper state
    (incremental accumulators / edge machines) survives between samples and requests."""
    load = getattr(db, "_t171u_hist_loader", None)
    if load is None:
        load = _DbLoader(db)
        try:
            db._t171u_hist_loader = load
        except Exception:
            pass
    if page_id is not None:
        load.page_id = page_id
    return load


class _DbLoader:
    def __init__(self, db):
        self.db = db
        self.page_id = None
        self.states = {}
        self.kind = {}

    def resolve(self, metric, page_id):
        m = str(metric)
        if "." in m:
            return ("raw", m)
        pid = page_id if page_id is not None else self.page_id
        return ("computed", "page:%s.%s" % (pid, m))

    def _tables(self, kind, ref):
        if kind == "raw":
            return (("readings", "value"), ("readings_text", "text"))
        k = self.kind.get(ref)
        if k == "text":
            return (("computed_text", "text"),)
        if k == "number":
            return (("computed_readings", "value"),)
        return (("computed_readings", "value"), ("computed_text", "text"))

    def _q(self, kind, ref, sql_tail, args):
        for tbl, col in self._tables(kind, ref):
            try:
                rows = self.db.execute("SELECT ts, %s FROM %s WHERE ref = ? %s" % (col, tbl, sql_tail), (ref,) + tuple(args)).fetchall()
            except Exception:
                rows = []
            if rows:
                if kind == "computed":
                    self.kind[ref] = "text" if tbl == "computed_text" else "number"
                return [(int(a), b) for a, b in rows if b is not None]
        return []

    def latest_ts(self, kind, ref):
        best = None
        for tbl, _ in self._tables(kind, ref):
            try:
                r = self.db.execute("SELECT ts FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % tbl, (ref,)).fetchone()
            except Exception:
                r = None
            if r and (best is None or int(r[0]) > best):
                best = int(r[0])
        return best

    def first_ts(self, kind, ref):
        best = None
        for tbl, _ in self._tables(kind, ref):
            try:
                r = self.db.execute("SELECT ts FROM %s WHERE ref = ? ORDER BY ts ASC LIMIT 1" % tbl, (ref,)).fetchone()
            except Exception:
                r = None
            if r and (best is None or int(r[0]) < best):
                best = int(r[0])
        return best

    def range(self, kind, ref, lo, hi):
        """samples with lo <= ts <= hi (lo None = from the beginning), ascending."""
        if lo is None:
            return self._q(kind, ref, "AND ts <= ? ORDER BY ts ASC", (hi,))
        return self._q(kind, ref, "AND ts >= ? AND ts <= ? ORDER BY ts ASC", (lo, hi))

    def before(self, kind, ref, ts):
        """last sample with ts < given ts."""
        rows = self._q(kind, ref, "AND ts < ? ORDER BY ts DESC LIMIT 1", (ts,))
        return rows[0] if rows else None


def map_history_loader(ref_map, page_id=None):
    """In-memory loader {ref: [[ts, value], ...]} used when no DB is available."""
    return _MapLoader(ref_map, page_id)


class _MapLoader:
    def __init__(self, ref_map, page_id=None):
        self.ref_map = ref_map or {}
        self.page_id = page_id
        self.states = {}
        self.cache = {}

    def resolve(self, metric, page_id):
        return ("map", str(metric))

    def _pts(self, ref):
        if ref not in self.cache:
            pts = [(int(p[0]), p[1]) for p in (self.ref_map.get(ref) or []) if p[1] is not None]
            pts.sort(key=lambda x: x[0])
            self.cache[ref] = pts
        return self.cache[ref]

    def latest_ts(self, kind, ref):
        pts = self._pts(ref)
        return pts[-1][0] if pts else None

    def first_ts(self, kind, ref):
        pts = self._pts(ref)
        return pts[0][0] if pts else None

    def range(self, kind, ref, lo, hi):
        pts = self._pts(ref)
        tsl = [p[0] for p in pts]
        i = 0 if lo is None else bisect.bisect_left(tsl, lo)
        j = bisect.bisect_right(tsl, hi)
        return pts[i:j]

    def before(self, kind, ref, ts):
        pts = self._pts(ref)
        i = bisect.bisect_left([p[0] for p in pts], ts)
        return pts[i - 1] if i > 0 else None


@contextmanager
def history_scope(t, loader, page_id=None):
    token = _HIST.set(HistContext(t, loader, page_id) if loader is not None and t is not None else None)
    try:
        yield
    finally:
        _HIST.reset(token)


def h_sample_ts():
    ctx = _HIST.get()
    return None if ctx is None else ctx.t


def h_fmt_time(ts, fmt="%H:%M"):
    if ts is None:
        return ""
    d = datetime.fromtimestamp(int(ts), LOCAL_TZ)
    ctx = _HIST.get()
    now = datetime.fromtimestamp(ctx.t if ctx is not None else int(ts), LOCAL_TZ)
    if fmt == "%H:%M" and d.date() != now.date():
        return d.strftime("%m-%d %H:%M")
    return d.strftime(fmt)


def h_history(ref):
    ctx = _HIST.get()
    if ctx is None:
        return []
    kind, r = ctx.loader.resolve(ref, ctx.page_id)
    return [[ts, v] for ts, v in ctx.loader.range(kind, r, ctx.t - HISTORY_LOOKBACK_S, ctx.t)]


# ---------------- conditions ----------------
def _cond_key(condition):
    if condition is None:
        return None
    if not callable(condition):
        raise ComputeError("condition must be a lambda like 'lambda v: v > 10' or None")
    code = getattr(condition, "__code__", None)
    key = getattr(condition, "_t171u_src", None)
    if key is None:
        key = (getattr(code, "co_code", b""), getattr(code, "co_consts", ()), getattr(code, "co_names", ()))
        try:
            condition._t171u_src = key
        except Exception:
            pass
    return key


def _truth(v, condition):
    if v is None:
        return False
    if condition is None:
        return bool(v)
    try:
        return bool(condition(v))
    except Exception:
        return False


def _edge_ok(edge, direction):
    if edge == "both":
        return True
    return edge == direction


def _check_edge(edge):
    if edge not in ("rising", "falling", "both"):
        raise ComputeError("edge must be 'rising', 'falling' or 'both'")
    return edge


# ---------------- period boundaries ----------------
def _begin_of(dt, start):
    d0 = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if start == "day":
        return d0
    if start == "week":
        return d0 - timedelta(days=d0.weekday())
    if start == "month":
        return d0.replace(day=1)
    raise ComputeError("start must be 'day', 'week' or 'month'")


def _prev_begin(b, start):
    if start == "day":
        return b - timedelta(days=1)
    if start == "week":
        return b - timedelta(days=7)
    prev_month_last = b.replace(day=1) - timedelta(days=1)
    return prev_month_last.replace(day=1)


def period_start(t, start="day", offset_s=0):
    """Latest (begin_of_period + offset_s) <= t, Taipei time, weeks start Monday."""
    offset_s = int(offset_s or 0)
    b = _begin_of(datetime.fromtimestamp(int(t), LOCAL_TZ), start)
    for _ in range(400):
        cand = int(b.timestamp()) + offset_s
        if cand <= t:
            return cand
        b = _prev_begin(b, start)
    return int(b.timestamp()) + offset_s


# ---------------- incremental states ----------------
class _Stream:
    """Base: walks samples with ts <= t in order, keeping O(1) state. Restarts if time goes
    backwards or if stored rows were rewritten (recompute) ."""
    def __init__(self, loader, kind, ref, condition):
        self.loader = loader
        self.kind = kind
        self.ref = ref
        self.cond = condition
        self.reset()

    def reset(self):
        self.started = False
        self.last_t = None
        self.latest_seen = None
        self.prev = None          # (ts, truth) of newest processed sample
        self.init_state()

    def init_state(self):
        pass

    def start_from(self):
        return None

    def sync(self, t):
        latest = self.loader.latest_ts(self.kind, self.ref)
        if self.started and (t < self.last_t or latest != self.latest_seen and self._rewritten(latest)):
            self.reset()
        if not self.started:
            lo = self.start_from_at(t)
            rows = self.loader.range(self.kind, self.ref, lo, t)
            if lo is not None:
                b = self.loader.before(self.kind, self.ref, lo)
                if b is not None:
                    self.prev = (b[0], _truth(b[1], self.cond))
            self.started = True
        else:
            lo = (self.prev[0] + 1) if self.prev is not None else None
            rows = self.loader.range(self.kind, self.ref, lo, t)
        for ts, v in rows:
            self.step(ts, _truth(v, self.cond))
            self.prev = (ts, _truth(v, self.cond))
        self.last_t = t
        self.latest_seen = latest

    def _rewritten(self, latest):
        # new rows appended -> latest grows; a recompute that rewrote history may change it too.
        return latest is None or (self.latest_seen is not None and latest < self.latest_seen)

    def start_from_at(self, t):
        return None

    def step(self, ts, c):
        pass


def _state_for(ctx, name, metric, condition, params):
    kind, ref = ctx.loader.resolve(metric, ctx.page_id)
    key = (name, kind, ref, _cond_key(condition)) + tuple(params)
    st = ctx.loader.states.get(key)
    if st is None:
        st = STATES[name](ctx.loader, kind, ref, condition, *params)
        ctx.loader.states[key] = st
    return st


def _overlap(a, b, lo, hi):
    return max(0, min(b, hi) - max(a, lo))


class _SecSince(_Stream):
    """Resetting accumulator: adds each completed interval's true-time; drops everything before
    the current period start."""
    def __init__(self, loader, kind, ref, condition, start, offset_s):
        self.start = start
        self.offset_s = offset_s
        super().__init__(loader, kind, ref, condition)

    def init_state(self):
        self.acc = 0.0
        self.pstart = None

    def _roll(self, t):
        ps = period_start(t, self.start, self.offset_s)
        if self.pstart is None or ps != self.pstart:
            if self.pstart is not None and ps < self.pstart:
                pass
            self.pstart = ps
            self.acc = 0.0
            return True
        return False

    def step(self, ts, c):
        # close previous sample's interval at ts
        if self.prev is not None:
            pts, pc = self.prev
            if pc:
                end = min(ts, pts + GAP_CAP_S)
                self.acc += _overlap(pts, end, self.pstart if self.pstart is not None else pts, ts)
        self.prev_pending = None

    def sync(self, t):
        # handle period rollover before processing: if period changed since last call, reset acc
        ps = period_start(t, self.start, self.offset_s)
        if self.started and self.pstart is not None and ps != self.pstart and t >= self.last_t:
            # recompute from new period start: restart stream at ps (need sample before ps)
            self.reset()
        self._ps_next = ps
        super().sync(t)

    def start_from_at(self, t):
        self.pstart = self._ps_next
        return self.pstart

    def value(self, t):
        total = self.acc
        if self.prev is not None and self.prev[1]:
            pts = self.prev[0]
            end = min(t, pts + GAP_CAP_S)
            total += _overlap(pts, end, self.pstart, t)
        return total


class _NTrig(_Stream):
    """Counts edges (no hold) at samples >= period start."""
    def __init__(self, loader, kind, ref, condition, edge, start, offset_s):
        self.edge = edge
        self.start = start
        self.offset_s = offset_s
        super().__init__(loader, kind, ref, condition)

    def init_state(self):
        self.count = 0
        self.pstart = None

    def sync(self, t):
        ps = period_start(t, self.start, self.offset_s)
        if self.started and self.pstart is not None and ps != self.pstart and t >= self.last_t:
            self.reset()
        self._ps_next = ps
        super().sync(t)

    def start_from_at(self, t):
        self.pstart = self._ps_next
        return self.pstart

    def step(self, ts, c):
        if self.prev is not None and c != self.prev[1] and ts >= self.pstart:
            d = "rising" if c else "falling"
            if _edge_ok(self.edge, d):
                self.count += 1


class _EdgeMachine(_Stream):
    """Edge state machine with hold_s.
    A change of the condition at sample ts starts a candidate. The candidate is confirmed once the
    new state has lasted hold_s seconds without changing back and without a gap > 180 s between
    consecutive samples (the newest sample covers at most 180 s). The trigger ts is the change ts.
    Confirmed triggers are delivered to on_trigger(change_ts, direction)."""
    def __init__(self, loader, kind, ref, condition, hold_s):
        self.hold_s = max(0, int(hold_s or 0))
        super().__init__(loader, kind, ref, condition)

    def init_state(self):
        self.cand = None   # [change_ts, new_truth, confirmed]

    def on_trigger(self, ts, direction):
        pass

    def _confirm(self):
        self.cand[2] = True
        self.on_trigger(self.cand[0], "rising" if self.cand[1] else "falling")

    def step(self, ts, c):
        if self.prev is None:
            return
        pts, pc = self.prev
        gap_broken = ts - pts > GAP_CAP_S
        if self.cand is not None and not self.cand[2]:
            if gap_broken and pts + GAP_CAP_S < self.cand[0] + self.hold_s:
                self.cand = None
            elif c == self.cand[1] and ts - self.cand[0] >= self.hold_s:
                self._confirm()
            elif c != self.cand[1]:
                # state changed back at ts: it held if the change is at least hold_s after it began
                if ts - self.cand[0] >= self.hold_s and not (gap_broken and pts + GAP_CAP_S < self.cand[0] + self.hold_s):
                    self._confirm()
                else:
                    self.cand = None
        if c != pc:
            self.cand = [ts, c, False]
            if self.hold_s == 0:
                self._confirm()

    def settle(self, t):
        if self.cand is not None and not self.cand[2] and self.prev is not None:
            pts, pc = self.prev
            if pc == self.cand[1]:
                cover_end = min(t, pts + GAP_CAP_S)
                if cover_end >= self.cand[0] + self.hold_s:
                    self._confirm()
                elif t - pts > GAP_CAP_S:
                    self.cand = None


class _LastTrig(_EdgeMachine):
    """Keeps the latest confirmed trigger per direction."""
    def __init__(self, loader, kind, ref, condition, edge, hold_s):
        self.edge = edge
        super().__init__(loader, kind, ref, condition, hold_s)

    def init_state(self):
        super().init_state()
        self.last = {"rising": None, "falling": None, "both": None}

    def on_trigger(self, ts, direction):
        self.last[direction] = ts
        self.last["both"] = ts

    def value(self, t):
        self.settle(t)
        return self.last[self.edge]


class _FirstTrig(_EdgeMachine):
    """First confirmed trigger of this period (change ts >= period start). Rescans the current
    period when the period changes."""
    def __init__(self, loader, kind, ref, condition, edge, start, offset_s, hold_s):
        self.edge = edge
        self.start = start
        self.offset_s = offset_s
        super().__init__(loader, kind, ref, condition, hold_s)

    def init_state(self):
        super().init_state()
        self.first = {"rising": None, "falling": None, "both": None}
        self.pstart = None

    def on_trigger(self, ts, direction):
        if self.pstart is not None and ts < self.pstart:
            return
        if self.first[direction] is None:
            self.first[direction] = ts
        if self.first["both"] is None:
            self.first["both"] = ts

    def sync(self, t):
        ps = period_start(t, self.start, self.offset_s)
        if self.started and self.pstart is not None and ps != self.pstart and t >= self.last_t:
            self.reset()
        self._ps_next = ps
        super().sync(t)

    def start_from_at(self, t):
        self.pstart = self._ps_next
        return self.pstart

    def value(self, t):
        self.settle(t)
        return self.first[self.edge]


STATES = {"sec_since": _SecSince, "n_triggers": _NTrig, "last_trigger": _LastTrig, "first_trigger": _FirstTrig}


def h_sec_since(metric, condition=None, start="day", offset_s=0):
    ctx = _HIST.get()
    if ctx is None:
        return None
    st = _state_for(ctx, "sec_since", metric, condition, (start, int(offset_s or 0)))
    st.sync(ctx.t)
    return float(st.value(ctx.t))


def h_n_triggers_since(metric, condition=None, edge="rising", start="week", offset_s=0):
    ctx = _HIST.get()
    if ctx is None:
        return None
    _check_edge(edge)
    st = _state_for(ctx, "n_triggers", metric, condition, (edge, start, int(offset_s or 0)))
    st.sync(ctx.t)
    return int(st.count)


def h_last_trigger(metric, condition=None, edge="rising", hold_s=0):
    ctx = _HIST.get()
    if ctx is None:
        return None
    _check_edge(edge)
    st = _state_for(ctx, "last_trigger", metric, condition, (edge, int(hold_s or 0)))
    st.sync(ctx.t)
    return st.value(ctx.t)


def h_first_trigger_since(metric, condition=None, start="day", offset_s=0, edge="rising", hold_s=0):
    ctx = _HIST.get()
    if ctx is None:
        return None
    _check_edge(edge)
    st = _state_for(ctx, "first_trigger", metric, condition, (edge, start, int(offset_s or 0), int(hold_s or 0)))
    st.sync(ctx.t)
    return st.value(ctx.t)


def h_sec_last(metric, condition=None, window_s=None):
    """Sliding window (t - window_s, t]: load samples in the window plus the one before it,
    two-pointer walk over intervals, prorate the interval cut by the left edge."""
    ctx = _HIST.get()
    if ctx is None:
        return None
    if window_s is None:
        raise ComputeError("sec_last() requires window_s, e.g. sec_last('bh1750.lux', lambda v: v > 10, 3600)")
    w = float(window_s)
    if w <= 0:
        return 0.0
    t = ctx.t
    lo = t - w
    kind, ref = ctx.loader.resolve(metric, ctx.page_id)
    rows = ctx.loader.range(kind, ref, int(lo) - GAP_CAP_S, t)
    b = ctx.loader.before(kind, ref, int(lo) - GAP_CAP_S)
    if b is not None:
        rows = [b] + rows
    total = 0.0
    n = len(rows)
    for i in range(n):
        ts, v = rows[i]
        if not _truth(v, condition):
            continue
        nxt = rows[i + 1][0] if i + 1 < n else t
        end = min(nxt, ts + GAP_CAP_S, t)
        # left edge exclusive: (lo, t]
        a = max(ts, lo)
        if ts < lo:
            a = lo
        if end > a and not (ts < lo and end <= lo):
            seg_a = max(ts, lo)
            if seg_a < lo:
                seg_a = lo
            # exclusive left edge
            if end > max(seg_a, lo) or (seg_a >= lo and end > seg_a):
                total += max(0, end - max(ts, lo))
    # the interval ending exactly at lo contributes nothing; samples before lo-? handled by before()
    return float(total)


HISTORY_HELPERS = {
    "sample_ts": h_sample_ts,
    "fmt_time": h_fmt_time,
    "history": h_history,
    "last_trigger": h_last_trigger,
    "sec_last": h_sec_last,
    "sec_since": h_sec_since,
    "n_triggers_since": h_n_triggers_since,
    "first_trigger_since": h_first_trigger_since,
}
