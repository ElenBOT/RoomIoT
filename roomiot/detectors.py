#!/usr/bin/env python3
"""Sandboxed Python detector plugin system for Room IoT custom pages (t99u).

Detectors are stored as .py files under data/detectors/.
Built-in starter detectors (e.g. ac_on.py) are seeded automatically if absent.

Plugin contract:
    META = {
        "name": "Detect AC On",
        "description": "Detects cooling & dehumidifying intervals.",
        "required_metrics": ["temp", "hum"],
    }

    def detect(data, params=None):
        # data: {"series": {key: [[ts, val], ...]}, "metrics": [...], "from": int, "to": int}
        # returns: {"intervals": [{"start": ts, "end": ts, "label": "..."}], "summary": "..."}
"""
import ast
import datetime
import math
import os
import re
import statistics
import time

from paths import ROOT as HERE  # project root (roomiot/paths.py)
DATA_DIR = os.path.join(HERE, "data", "detectors")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
MAX_SRC = 64 * 1024

ALLOWED_IMPORTS = {"math", "statistics", "datetime"}

FORBIDDEN_NODES = (
    ast.Global, ast.Nonlocal, ast.Raise, ast.With, ast.AsyncWith,
    ast.AsyncFunctionDef, ast.AsyncFor, ast.Await, ast.Yield, ast.YieldFrom,
    ast.ClassDef, ast.Delete,
)

FORBIDDEN_NAMES = {
    "__import__", "eval", "exec", "compile", "open", "input", "breakpoint",
    "globals", "locals", "vars", "dir", "getattr", "setattr", "delattr",
    "hasattr", "type", "object", "super", "memoryview", "bytearray",
    "classmethod", "staticmethod", "property", "__builtins__",
}

SAFE_BUILTINS = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "enumerate": enumerate, "filter": filter, "float": float, "int": int,
    "isinstance": isinstance, "len": len, "list": list, "map": map,
    "max": max, "min": min, "pow": pow, "range": range, "reversed": reversed,
    "round": round, "set": set, "sorted": sorted, "str": str, "sum": sum,
    "tuple": tuple, "zip": zip, "None": None, "True": True, "False": False,
}

BUILTIN_IDS = {"ac_on"}

BUILTIN_AC_ON_PY = '''"""Built-in detector: Detect AC On intervals (ac_detect.py v3, t44u).

Runs the original ac_detect.py v3 algorithm with its default ACParams:
the v2 state machine (15-min pull-down, min span 2.0-3.0 C, min 25 min,
compressor sawtooth hold) plus the v3 pull-down evidence gate (within the run:
15-min fall >= 1.20 C, 60-min fall >= 2.00 C and absolute-humidity fall
>= 2.50 g/m^3 in the same hour), which rejects slow natural night cooling.

ac_v3_detect(rows, params) is provided by the server and calls
ac_detect.detect([(ts, temp, hum), ...]) directly. Optional params may
override ACParams fields by name (e.g. {"min_run_s": 1800}).
"""

META = {
    "name": "Detect AC On",
    "description": "Detects air-conditioning runs with the original ac_detect.py v3 algorithm (state machine + pull-down evidence gate).",
    "required_metrics": ["temp", "hum"],
}

AC_ON_COLOR = "rgba(14, 165, 233, 0.18)"


def _find_series(series, suffix, by_source=None):
    # prefer the page metric whose sensor source is <sensor>.<suffix>
    for src, key in (by_source or {}).items():
        if (src == suffix or src.endswith("." + suffix)) and series.get(key):
            return series[key]
    if suffix in series:
        return series[suffix]
    for k, pts in series.items():
        if k.endswith("." + suffix) or k == suffix:
            return pts
    return []


def _clean(pts):
    out = []
    for pt in pts or []:
        if len(pt) >= 2 and pt[0] is not None and pt[1] is not None:
            out.append((int(pt[0]), float(pt[1])))
    out.sort()
    return out


def _build_rows(t_pts, h_pts, tol=90):
    # rows = [(ts, temp, hum)] like /api/ac. Humidity is matched on the exact
    # timestamp; if temp and hum were sampled at slightly different times, the
    # nearest humidity sample within tol seconds is used.
    rows = []
    j = 0
    n = len(h_pts)
    for ts, tv in t_pts:
        while j < n and h_pts[j][0] < ts:
            j += 1
        best = None
        for k in (j - 1, j):
            if 0 <= k < n:
                d = abs(h_pts[k][0] - ts)
                if d <= tol and (best is None or d < best[0]):
                    best = (d, h_pts[k][1])
        if best is not None:
            rows.append((ts, tv, best[1]))
    return rows


def detect(data, params=None):
    series = data.get("series") or {}
    by_source = data.get("by_source")
    t_pts = _clean(_find_series(series, "temp", by_source))
    h_pts = _clean(_find_series(series, "hum", by_source))
    rows = _build_rows(t_pts, h_pts)
    if len(rows) < 4:
        return {"intervals": [], "summary": "Insufficient temperature/humidity data"}

    runs, open_start = ac_v3_detect(rows, params or {})

    # Clip to the requested window exactly like GET /api/ac (acdev.result).
    frm = data.get("window_from")
    to = data.get("window_to")
    if frm is None or to is None:
        clipped = [[s, e] for s, e in runs]
    else:
        frm = int(frm)
        to = int(to)
        clipped = []
        for s, e in runs:
            s2, e2 = max(s, frm), min(e, to)
            if e2 - s2 > 60:
                clipped.append([s2, e2])
        if open_start is not None and open_start < to:
            if not any(s <= open_start <= e for s, e in clipped):
                clipped.append([max(open_start, frm), to])
                clipped.sort()

    intervals = []
    total_s = 0
    for s, e in clipped:
        dur = max(0, e - s)
        total_s += dur
        intervals.append({
            "start": s,
            "end": e,
            "label": "AC On (%dm)" % (dur // 60),
            "color": AC_ON_COLOR,
        })
    if not intervals:
        return {"intervals": [], "summary": "No AC intervals detected"}
    return {
        "intervals": intervals,
        "summary": "%d interval%s (%.1fh total)" % (
            len(intervals), "s" if len(intervals) != 1 else "", total_s / 3600.0),
    }
'''


class DetectorError(ValueError):
    def __init__(self, msg, lineno=None):
        super().__init__(msg)
        self.lineno = lineno


def _ensure_dir(dirpath=None):
    d = dirpath or DATA_DIR
    os.makedirs(d, exist_ok=True)
    ac_path = os.path.join(d, "ac_on.py")
    cur = None
    if os.path.exists(ac_path):
        try:
            with open(ac_path, "r", encoding="utf-8") as f:
                cur = f.read()
        except OSError:
            cur = None
    # t120u: the built-in ac_on is read-only, so keep the on-disk copy in sync
    # with BUILTIN_AC_ON_PY (refreshes the t99u simplified copy seeded earlier).
    if cur != BUILTIN_AC_ON_PY:
        tmp = ac_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(BUILTIN_AC_ON_PY)
        os.replace(tmp, ac_path)
    return d


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level != 0 or name not in ALLOWED_IMPORTS:
        raise DetectorError("import of %r is not allowed (allowed: %s)" % (name, ", ".join(sorted(ALLOWED_IMPORTS))))
    return __import__(name, globals, locals, fromlist, level)


def check_code(src):
    """AST-validate detector Python source code. Raises DetectorError if unsafe or invalid."""
    if not isinstance(src, str) or not src.strip():
        raise DetectorError("detector code is empty")
    if len(src) > MAX_SRC:
        raise DetectorError("detector code exceeds %d bytes" % MAX_SRC)
    try:
        tree = ast.parse(src, "<detector>", "exec")
    except SyntaxError as e:
        raise DetectorError("syntax error: %s" % e.msg, e.lineno)

    detect_funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "detect"]
    if len(detect_funcs) != 1:
        raise DetectorError("define exactly one top-level function: def detect(data, params=None):")
    args = detect_funcs[0].args
    if len(args.args) < 1 or len(args.args) > 2:
        raise DetectorError("detect() must accept 1 or 2 arguments: (data, params=None)", detect_funcs[0].lineno)

    for node in ast.walk(tree):
        ln = getattr(node, "lineno", None)
        if isinstance(node, FORBIDDEN_NODES):
            raise DetectorError("forbidden construct: %s" % type(node).__name__, ln)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in ALLOWED_IMPORTS:
                    raise DetectorError("import %r is not allowed (allowed: math, statistics, datetime)" % alias.name, ln)
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0 or node.module not in ALLOWED_IMPORTS:
                raise DetectorError("from %r import ... is not allowed" % node.module, ln)
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                raise DetectorError("dunder attribute access is not allowed: %s" % node.attr, ln)
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES or (node.id.startswith("__") and node.id.endswith("__")):
                raise DetectorError("forbidden identifier: %s" % node.id, ln)
    return tree


def ac_v3_detect(rows, params=None):
    """t120u: run the original ac_detect.py v3 on rows [(ts, temp, hum), ...].

    Returns (runs, open_start) with runs = [[start_ts, end_ts], ...].
    params may override ACParams fields by name; unknown keys are ignored.
    """
    import dataclasses

    import ac_detect

    p = ac_detect.ACParams()
    if isinstance(params, dict):
        defaults = dataclasses.asdict(ac_detect.ACParams())
        for f in dataclasses.fields(ac_detect.ACParams):
            if f.name in params and params[f.name] is not None:
                try:
                    v = params[f.name]
                    dv = defaults[f.name]
                    if isinstance(dv, bool):
                        v = bool(v)
                    elif isinstance(dv, int):
                        v = int(v)
                    elif isinstance(dv, float):
                        v = float(v)
                    setattr(p, f.name, v)
                except (TypeError, ValueError):
                    raise DetectorError("invalid value for AC param %r: %r" % (f.name, params[f.name]))
    runs, open_start, _ = ac_detect.detect([tuple(r) for r in rows], p)
    return [[int(s), int(e)] for s, e in runs], (int(open_start) if open_start is not None else None)


def _load_namespace(src):
    tree = check_code(src)
    builtins_map = dict(SAFE_BUILTINS)
    builtins_map["__import__"] = _safe_import
    ns = {
        "__builtins__": builtins_map,
        "math": math,
        "statistics": statistics,
        "datetime": datetime,
        # t120u: exact ac_detect.py v3 for the built-in ac_on detector
        "ac_v3_detect": ac_v3_detect,
    }
    code = compile(tree, "<detector>", "exec")
    exec(code, ns, ns)  # noqa: S102
    meta = ns.get("META")
    if not isinstance(meta, dict):
        meta = {}
    return ns, meta


def _normalize_id(raw_id, filename=None):
    cand = (raw_id or "").strip().lower()
    if not cand and filename:
        base = os.path.basename(filename)
        if base.endswith(".py"):
            base = base[:-3]
        cand = re.sub(r"[^a-z0-9_-]+", "_", base.lower()).strip("_-")
    if not cand or not ID_RE.match(cand):
        raise DetectorError("invalid detector id %r (use lowercase letters, digits, _ or -)" % (cand,))
    return cand


def _meta_view(did, src, mtime=None):
    try:
        _, meta = _load_namespace(src)
        err = None
    except Exception as e:  # noqa: BLE001
        meta = {}
        err = str(e)
    req = meta.get("required_metrics")
    if not isinstance(req, list):
        req = []
    return {
        "id": did,
        "name": str(meta.get("name") or did),
        "description": str(meta.get("description") or ""),
        "required_metrics": [str(x) for x in req],
        "builtin": did in BUILTIN_IDS,
        "filename": did + ".py",
        "valid": err is None,
        "error": err,
        "updated_at": int(mtime) if mtime else None,
    }


def list_detectors(dirpath=None, include_code=False):
    d = _ensure_dir(dirpath)
    out = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".py"):
            continue
        did = fn[:-3]
        if not ID_RE.match(did):
            continue
        full = os.path.join(d, fn)
        try:
            with open(full, "r", encoding="utf-8") as f:
                src = f.read()
            st = os.stat(full)
        except OSError:
            continue
        info = _meta_view(did, src, st.st_mtime)
        if include_code:
            info["code"] = src
        out.append(info)
    return out


def get_detector(did, dirpath=None):
    d = _ensure_dir(dirpath)
    if not ID_RE.match(did):
        raise DetectorError("invalid detector id")
    full = os.path.join(d, did + ".py")
    if not os.path.isfile(full):
        return None
    with open(full, "r", encoding="utf-8") as f:
        src = f.read()
    info = _meta_view(did, src, os.stat(full).st_mtime)
    info["code"] = src
    return info


def save_detector(code, did=None, filename=None, dirpath=None):
    d = _ensure_dir(dirpath)
    clean_id = _normalize_id(did, filename)
    _load_namespace(code)  # raises DetectorError if invalid
    full = os.path.join(d, clean_id + ".py")
    tmp = full + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(code)
    os.replace(tmp, full)
    info = _meta_view(clean_id, code, os.stat(full).st_mtime)
    info["code"] = code
    return info


def delete_detector(did, dirpath=None):
    d = _ensure_dir(dirpath)
    if not ID_RE.match(did):
        raise DetectorError("invalid detector id")
    if did in BUILTIN_IDS:
        raise DetectorError("built-in detector %r cannot be deleted" % did)
    full = os.path.join(d, did + ".py")
    if not os.path.isfile(full):
        raise DetectorError("detector %r not found" % did)
    os.remove(full)
    return True


def execute_code(src, data, params=None):
    t0 = time.monotonic()
    ns, meta = _load_namespace(src)
    fn = ns["detect"]
    raw_out = fn(data, params or {})
    if not isinstance(raw_out, dict):
        raise DetectorError("detect() must return a dict")
    raw_iv = raw_out.get("intervals") or []
    if not isinstance(raw_iv, list):
        raise DetectorError("detect()['intervals'] must be a list")
    intervals = []
    total_s = 0
    for item in raw_iv:
        if not isinstance(item, dict):
            continue
        try:
            s = int(item["start"])
            e = int(item["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if e < s:
            s, e = e, s
        total_s += (e - s)
        iv = {"start": s, "end": e, "label": str(item.get("label") or meta.get("name") or "Detected")}
        if item.get("color"):
            iv["color"] = str(item["color"])
        intervals.append(iv)
    return {
        "ok": True,
        "name": str(meta.get("name") or "Detector"),
        "intervals": intervals,
        "count": len(intervals),
        "total_s": total_s,
        "summary": str(raw_out.get("summary") or ("%d interval(s)" % len(intervals))),
        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
    }


def run_detector(did, data, params=None, dirpath=None):
    det = get_detector(did, dirpath=dirpath)
    if det is None:
        raise DetectorError("detector %r not found" % did)
    res = execute_code(det["code"], data, params=params)
    res["id"] = did
    return res


# ---------------------------------------------------------------------------
# t100u: page-scoped detectors.
#   data/detectors/ac_on.py            built-in, available on every page
#   data/detectors/<page_id>/<id>.py   uploaded from that page's Page Editor
# Detectors receive the page's mounted metric series keyed by the page metric keys:
#   data = {"page": id, "series": {metric_key: [[ts, v], ...]},
#           "by_source": {"<sensor>.<field>": metric_key, ...},
#           "metrics": [...page metric definitions...], "from": ts, "to": ts}
# ---------------------------------------------------------------------------
PAGE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _page_dir(page_id, dirpath=None):
    if not isinstance(page_id, str) or not PAGE_ID_RE.match(page_id):
        raise DetectorError("invalid page id")
    return os.path.join(dirpath or DATA_DIR, page_id)


def _scan(d, page_id=None, builtin=False, include_code=False):
    out = []
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".py"):
            continue
        did = fn[:-3]
        if not ID_RE.match(did):
            continue
        full = os.path.join(d, fn)
        try:
            with open(full, "r", encoding="utf-8") as f:
                src = f.read()
            st = os.stat(full)
        except OSError:
            continue
        info = _meta_view(did, src, st.st_mtime)
        info["builtin"] = bool(builtin)
        info["page_id"] = page_id
        if include_code:
            info["code"] = src
        out.append(info)
    return out


def list_page_detectors(page_id, dirpath=None, include_code=False):
    root = _ensure_dir(dirpath)
    out = _scan(root, None, builtin=True, include_code=include_code)
    out = [d for d in out if d["id"] in BUILTIN_IDS]
    out += _scan(_page_dir(page_id, dirpath), page_id, builtin=False, include_code=include_code)
    return out


def get_page_detector(page_id, did, dirpath=None):
    if not ID_RE.match(did or ""):
        raise DetectorError("invalid detector id")
    pd = _page_dir(page_id, dirpath)
    full = os.path.join(pd, did + ".py")
    builtin = False
    if not os.path.isfile(full):
        if did in BUILTIN_IDS:
            root = _ensure_dir(dirpath)
            full = os.path.join(root, did + ".py")
            builtin = True
        if not os.path.isfile(full):
            return None
    with open(full, "r", encoding="utf-8") as f:
        src = f.read()
    info = _meta_view(did, src, os.stat(full).st_mtime)
    info["builtin"] = builtin
    info["page_id"] = None if builtin else page_id
    info["code"] = src
    return info


def save_page_detector(page_id, code, did=None, filename=None, dirpath=None):
    pd = _page_dir(page_id, dirpath)
    os.makedirs(pd, exist_ok=True)
    clean_id = _normalize_id(did, filename)
    if clean_id in BUILTIN_IDS:
        raise DetectorError("%r is a built-in detector id; choose another name" % clean_id)
    _load_namespace(code)  # raises DetectorError with a clear message
    full = os.path.join(pd, clean_id + ".py")
    tmp = full + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(code)
    os.replace(tmp, full)
    info = _meta_view(clean_id, code, os.stat(full).st_mtime)
    info["builtin"] = False
    info["page_id"] = page_id
    info["code"] = code
    return info


def delete_page_detector(page_id, did, dirpath=None):
    if not ID_RE.match(did or ""):
        raise DetectorError("invalid detector id")
    if did in BUILTIN_IDS:
        raise DetectorError("built-in detector %r cannot be deleted" % did)
    full = os.path.join(_page_dir(page_id, dirpath), did + ".py")
    if not os.path.isfile(full):
        raise DetectorError("detector %r not found on page %r" % (did, page_id))
    os.remove(full)
    return True


def run_page_detector(page_id, did, data, params=None, dirpath=None):
    det = get_page_detector(page_id, did, dirpath=dirpath)
    if det is None:
        raise DetectorError("detector %r not found on page %r" % (did, page_id))
    res = execute_code(det["code"], data, params=params)
    res["id"] = did
    res["page_id"] = page_id
    return res


def remove_page_dir(page_id, dirpath=None):
    import shutil
    pd = _page_dir(page_id, dirpath)
    if os.path.isdir(pd):
        shutil.rmtree(pd, ignore_errors=True)


def rename_page_dir(old_id, new_id, dirpath=None):
    import shutil
    old_dir = _page_dir(old_id, dirpath)
    new_dir = _page_dir(new_id, dirpath)
    if old_id == new_id:
        return False
    if not os.path.isdir(old_dir):
        return False
    if os.path.exists(new_dir):
        raise DetectorError("detector directory for %r already exists" % new_id)
    shutil.move(old_dir, new_dir)
    return True
