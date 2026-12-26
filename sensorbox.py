"""t59u sandbox for sensor read scripts (8081 dev only).

A sensor definition (sensors/*.json) carries a small read script written in a
restricted Python subset. This module

  * checks the script statically (``check``): only a whitelisted set of syntax
    nodes, no imports, no names or attributes that start with ``_``, attribute
    access only on the helper namespaces (gpio, i2c, spi, uart, adc, sim, board,
    math) or a short list of safe list/dict/str methods;
  * runs it in a separate ``python3 -I -S`` process (``run``) with a wall-clock
    timeout, CPU / memory / file-size limits and ``nice``. Builtins are replaced
    by a whitelist; there is no open / eval / exec / getattr / import.

Hardware: on this board every bus helper is a DRY RUN. gpio/i2c/spi/uart/adc read
mock data from the definition's ``test.mock`` section and record writes; nothing
touches /dev/mem, /dev/i2c-*, /dev/spidev* or a tty. Live DHT11 numbers come from
production's stored reading (``board.latest()``), which the dev server fetches
read-only from /api/current and passes in.
"""
import ast
import json
import os
import subprocess
import sys

TIMEOUT_S = 2.0          # one test read
SERIES_TIMEOUT_S = 30.0  # a whole simulated series (8 days at 30 s on the board ≈ 10 s)
MAX_SCRIPT = 16 * 1024
MAX_LOG = 50
MEM_BYTES = 256 * 1024 * 1024

NAMESPACES = {
    "math": {"sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "exp", "log", "log10",
             "pow", "floor", "ceil", "fabs", "hypot", "isfinite", "pi", "e"},
    "sim": {"noise", "hash01", "hour", "weekday", "day_seed", "daily_wave", "minute"},
    "gpio": {"read", "write", "dht_frame", "pulses"},
    "i2c": {"read", "write", "read_raw"},
    "spi": {"xfer"},
    "uart": {"read", "write", "readline"},
    "adc": {"read"},
    "board": {"latest"},
}
SAFE_METHODS = {"append", "extend", "pop", "insert", "get", "keys", "values", "items", "index",
                "count", "copy", "startswith", "endswith", "strip", "split", "join", "lower", "upper"}
BUILTINS = ("abs", "min", "max", "round", "int", "float", "bool", "len", "range", "sum", "str",
            "list", "dict", "tuple", "enumerate", "zip", "sorted", "reversed", "any", "all", "divmod", "pow")
HELPERS = ("clamp", "rnd", "log", "fail", "unpack", "u16be", "s16be", "u16le", "s16le", "u24be",
           "crc8", "checksum8", "sleep_ms", "now", "apparent_temp", "bits", "value")
ALLOWED_NODES = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.AugAssign,
    ast.If, ast.For, ast.While, ast.Break, ast.Continue, ast.Pass, ast.Expr,
    ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.Call, ast.keyword,
    ast.Name, ast.Load, ast.Store, ast.Constant, ast.Attribute, ast.Subscript, ast.Slice,
    ast.List, ast.Tuple, ast.Dict, ast.ListComp, ast.comprehension,
    ast.JoinedStr, ast.FormattedValue,
    ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, ast.Invert,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.LShift, ast.RShift, ast.BitOr, ast.BitAnd, ast.BitXor,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
)
NODE_HINT = {
    "Import": "import is not allowed — use the helpers (math, sim, gpio, i2c, …)",
    "ImportFrom": "import is not allowed — use the helpers (math, sim, gpio, i2c, …)",
    "Lambda": "lambda is not allowed — use def",
    "ClassDef": "class is not allowed",
    "With": "with is not allowed (no files)",
    "Try": "try/except is not allowed — call fail(\"…\") to report an error",
    "Raise": "raise is not allowed — call fail(\"…\")",
    "Global": "global is not allowed", "Nonlocal": "nonlocal is not allowed",
    "Delete": "del is not allowed", "Yield": "yield is not allowed", "Await": "async is not allowed",
    "AsyncFunctionDef": "async is not allowed",
}
RESERVED = set(NAMESPACES) | set(BUILTINS) | set(HELPERS)
# not in the builtins whitelist anyway (NameError at run time); flagged early with a clear message
FORBIDDEN_NAMES = {"open", "eval", "exec", "compile", "getattr", "setattr", "delattr", "hasattr", "globals",
                   "locals", "vars", "type", "object", "print", "input", "help", "dir", "id", "memoryview",
                   "bytearray", "bytes", "breakpoint", "exit", "quit", "classmethod", "staticmethod",
                   "property", "super", "iter", "next", "callable", "issubclass", "isinstance", "hash", "format"}


class ScriptError(ValueError):
    def __init__(self, msg, line=None, col=None):
        super().__init__(msg)
        self.msg, self.line, self.col = msg, line, col

    def as_dict(self):
        return {"message": self.msg, "line": self.line, "col": self.col}


HARDWARE = ("gpio", "i2c", "spi", "uart", "adc", "board", "sleep_ms")


def check(src, entry="read"):
    """Return a list of problems [{message, line, col}] (empty = OK).
    entry="get" (t65u): a reading's get() — no arguments, reads ctx only (no hardware helpers)."""
    if not isinstance(src, str) or not src.strip():
        return [{"message": "script is empty — define " + ("get()" if entry == "get" else "read(ctx)"), "line": 1, "col": 0}]
    if len(src.encode("utf-8")) > MAX_SCRIPT:
        return [{"message": "script is longer than %d kB" % (MAX_SCRIPT // 1024), "line": 1, "col": 0}]
    try:
        tree = ast.parse(src, "<script>", "exec")
    except SyntaxError as e:
        return [{"message": "syntax error: %s" % (e.msg,), "line": e.lineno, "col": (e.offset or 1) - 1}]
    errs = []
    parent = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n

    def bad(node, msg):
        n = node
        while n is not None and getattr(n, "lineno", None) is None:
            n = parent.get(n)
        errs.append({"message": msg, "line": getattr(n, "lineno", 1), "col": getattr(n, "col_offset", 0)})

    has_read = False
    for top in tree.body:
        if isinstance(top, ast.FunctionDef):
            if entry == "get" and top.name == "get":
                has_read = True
                if top.args.args:
                    bad(top, "get takes no arguments: def get(): return ctx[\"sensor\"][\"key\"]")
            elif entry == "read" and top.name == "read":
                has_read = True
                if len(top.args.args) != 1:
                    bad(top, "read must take exactly one argument: read(ctx)")
        elif isinstance(top, ast.Assign):
            if any(isinstance(n, ast.Call) for n in ast.walk(top.value)):
                bad(top, "top-level lines may only set constants (no calls) — do the work inside read(ctx)")
        elif isinstance(top, ast.Expr) and isinstance(top.value, ast.Constant):
            pass
        elif not isinstance(top, ALLOWED_NODES):
            pass  # reported below with a specific hint
        else:
            bad(top, "only def, constants and comments at the top level")
    for node in ast.walk(tree):
        nm = type(node).__name__
        if isinstance(node, ast.alias):
            continue
        if not isinstance(node, ALLOWED_NODES):
            bad(node, NODE_HINT.get(nm, "%s is not allowed in a read script" % nm))
            continue
        if isinstance(node, ast.FunctionDef):
            if node.decorator_list:
                bad(node, "decorators are not allowed")
            a = node.args
            if a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs:
                bad(node, "only plain positional arguments")
            if node.name.startswith("_") or node.name in RESERVED:
                bad(node, "'%s' cannot be used as a function name" % node.name)
        elif isinstance(node, ast.arg):
            if node.arg.startswith("_") or node.arg in RESERVED:
                bad(node, "'%s' cannot be used as an argument name" % node.arg)
        elif isinstance(node, ast.Name):
            if entry == "get" and node.id in HARDWARE:
                bad(node, "get() reads ctx only — '%s' (hardware) belongs in the C acquire()" % node.id)
            elif node.id.startswith("_"):
                bad(node, "names starting with _ are not allowed")
            elif node.id in FORBIDDEN_NAMES:
                bad(node, "'%s' is not available in read scripts (no files, imports or introspection)" % node.id)
            elif isinstance(node.ctx, ast.Store) and node.id in RESERVED:
                bad(node, "'%s' is a helper and cannot be reassigned" % node.id)
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                bad(node, "attributes starting with _ are not allowed")
            elif isinstance(node.value, ast.Name) and node.value.id in NAMESPACES:
                if node.attr not in NAMESPACES[node.value.id]:
                    bad(node, "%s.%s does not exist (have: %s)" % (node.value.id, node.attr,
                                                                  ", ".join(sorted(NAMESPACES[node.value.id]))))
            elif node.attr not in SAFE_METHODS:
                bad(node, "'.%s' is not allowed (only helper namespaces and %s)" % (node.attr, ", ".join(sorted(SAFE_METHODS))))
            if isinstance(node.ctx, ast.Store):
                bad(node, "cannot assign to an attribute")
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, (bytes, complex)) or node.value is Ellipsis:
                bad(node, "bytes / complex / ... literals are not allowed — use lists of numbers")
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Attribute):
            bad(node, "cannot assign into a helper")
    if not has_read and not errs:
        errs.append({"message": "define get(): it must return one number, e.g. return ctx[\"dht11\"][\"temp\"]" if entry == "get"
                     else "define read(ctx): it must return {value_key: number}", "line": 1, "col": 0})
    errs.sort(key=lambda e: (e["line"] or 0, e["col"] or 0))
    return errs[:20]


def _child_env():
    return {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}


def _limits(cpu_s):
    def f():
        try:
            import resource
            c = int(cpu_s) + 1
            resource.setrlimit(resource.RLIMIT_CPU, (c, c + 1))
            resource.setrlimit(resource.RLIMIT_AS, (MEM_BYTES, MEM_BYTES))
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except Exception:  # noqa: BLE001
            pass
        try:
            os.nice(10)
        except OSError:
            pass
    return f


def run_gets(gets, ctx, timeout=TIMEOUT_S):
    """t65u: evaluate get() scripts [(ref, src), …] in this order with ctx = {sensor: {key: number}}.
    value("sensor.key") inside a get() sees the results computed before it. → {ok, results: {ref: {value, error}}}"""
    for ref, src in gets:
        errs = check(src, "get")
        if errs:
            return {"ok": False, "error": dict(errs[0], kind="check", reading=ref), "errors": errs}
    return _spawn({"kind": "gets", "gets": [list(g) for g in gets], "ctx": ctx}, timeout)


def run(job, timeout=TIMEOUT_S):
    """Run a job in the sandbox child. job = {script, mode, ctx_base, times|None, mock, latest}.
    Returns the child's JSON reply, or {ok: False, error: {...}} on timeout / crash."""
    errs = check(job.get("script"))
    if errs:
        return {"ok": False, "error": dict(errs[0], kind="check"), "errors": errs}
    for k, src in (job.get("readings") or {}).items():
        errs = check(src)
        if errs:
            return {"ok": False, "error": dict(errs[0], kind="check", reading=k), "errors": errs}
    return _spawn(job, timeout)


def _spawn(job, timeout):
    child = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sensorbox_child.py")
    try:
        p = subprocess.run([sys.executable, "-I", "-S", "-B", child], input=json.dumps(job).encode("utf-8"),
                           capture_output=True, timeout=timeout, env=_child_env(), cwd="/",
                           preexec_fn=_limits(timeout), close_fds=True)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": {"kind": "timeout", "message": "script took longer than %.1f s (stopped)" % timeout,
                                       "line": None, "col": None}}
    out = p.stdout.decode("utf-8", "replace").strip()
    if p.returncode != 0 or not out:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        msg = "sandbox stopped (exit %s)" % p.returncode
        if p.returncode in (-9, -24, 137, 152) or "MemoryError" in tail[0]:
            msg += ": CPU or memory limit"
        return {"ok": False, "error": {"kind": "crash", "message": (msg + " " + tail[0][:200]).strip(), "line": None, "col": None}}
    try:
        return json.loads(out.splitlines()[-1])
    except ValueError:
        return {"ok": False, "error": {"kind": "crash", "message": "bad sandbox reply", "line": None, "col": None}}
