#!/usr/bin/env python3
"""HTTP API router for /hub/pages* and /hub/detectors* (t99u)."""
import copy
import json
import os
import db as _db
import events as _events
import threading
import time
import re
import urllib.parse

import computepy
import detectors
import pages


def _read_json(h, limit=256 * 1024):
    n = int(h.headers.get("Content-Length") or 0)
    if n <= 0 or n > limit:
        raise ValueError("body must be 1 B - %d kB" % (limit // 1024))
    raw = h.rfile.read(n).decode("utf-8")
    return json.loads(raw)


def _parse_multipart_py(h, limit=256 * 1024):
    """Minimal multipart/form-data parser for .py file uploads (stdlib-only, Python 3.13+ safe)."""
    ctype = h.headers.get("Content-Type") or ""
    m = re.search(r'boundary=([^;\s]+)', ctype)
    if not m:
        raise ValueError("missing multipart boundary")
    boundary = m.group(1).strip('"').encode("utf-8")
    n = int(h.headers.get("Content-Length") or 0)
    if n <= 0 or n > limit:
        raise ValueError("upload exceeds size limit")
    body = h.rfile.read(n)
    parts = body.split(b"--" + boundary)
    fields = {}
    filename = None
    code = None
    for part in parts[1:]:
        if part.startswith(b"--"):
            break
        if b"\r\n\r\n" not in part:
            continue
        hdr_raw, payload = part.split(b"\r\n\r\n", 1)
        payload = payload.rstrip(b"\r\n")
        hdr = hdr_raw.decode("utf-8", errors="replace")
        nm = re.search(r'name="([^"]+)"', hdr)
        fn = re.search(r'filename="([^"]+)"', hdr)
        name = nm.group(1) if nm else ""
        if fn:
            filename = fn.group(1)
            code = payload.decode("utf-8")
        elif name:
            fields[name] = payload.decode("utf-8")
    return {"id": fields.get("id"), "filename": filename or fields.get("filename"), "code": code or fields.get("code")}



# t141u-c: the built-in ac_on detector re-runs v3 over the full raw history on every range
# change / refresh (~3 s on the board) and, holding the GIL, delays the chart data requests.
# v3 always detects over the full history and only clips to the window afterwards, so cache the
# full-history runs (window 0..now) until a new sample lands or the page / detector code changes,
# and clip them per request exactly like the detector does.
_AC_RUNS_CACHE = {}
_AC_RUNS_LOCK = threading.Lock()


def _data_version():
    try:
        import sensorpipe as _sp
        _sp.flush_if_buffered(pages.HISTORY_DB)
        with _db.open_ro(pages.HISTORY_DB, timeout=5.0) as conn:
            return _db.data_marker(conn)
    except Exception:
        return None


def _file_sig(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _clip_ac_runs(runs, open_start, frm, to):
    clipped = []
    for s_, e_ in runs:
        s2, e2 = max(s_, frm), min(e_, to)
        if e2 - s2 > 60:
            clipped.append([s2, e2])
    if open_start is not None and open_start < to:
        if not any(s_ <= open_start <= e_ for s_, e_ in clipped):
            clipped.append([max(open_start, frm), to])
            clipped.sort()
    intervals, total_s = [], 0
    for s_, e_ in clipped:
        dur = max(0, e_ - s_)
        total_s += dur
        intervals.append({"start": s_, "end": e_, "label": "AC On (%dm)" % (dur // 60), "color": "rgba(14, 165, 233, 0.18)"})
    return intervals, total_s


def _run_detector_cached(pid, did, p, frm, to, params):
    if did != "ac_on" or params:
        return detectors.run_page_detector(pid, did, _detector_input(p, frm, to, did=did), params=params)
    import time as _t
    now = int(_t.time())
    try:
        det_path = os.path.join(detectors._page_dir(pid), did + ".py")
    except Exception:
        det_path = None
    ver = (_data_version(), _file_sig(det_path) if det_path else None,
           json.dumps(p.get("metrics"), sort_keys=True, default=str))
    key = (pid, did)
    with _AC_RUNS_LOCK:
        hit = _AC_RUNS_CACHE.get(key)
    if not hit or hit[0] != ver or ver[0] is None:
        # full-history run; window 0..now so the open run (if any) ends at now
        full = detectors.run_page_detector(pid, did, _detector_input(p, 0, now, did=did), params=params)
        hit = (ver, full, now)
        with _AC_RUNS_LOCK:
            _AC_RUNS_CACHE[key] = hit
    full, full_to = hit[1], hit[2]
    if frm is None and to is None:
        return copy.deepcopy(full)
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts
    ivs = full.get("intervals") or []
    runs, open_start = [], None
    for iv in ivs:
        s_, e_ = int(iv["start"]), int(iv["end"])
        if e_ >= full_to and s_ < full_to and iv is ivs[-1]:
            open_start = s_      # open run was clipped to full_to
        else:
            runs.append([s_, e_])
    color = ivs[0].get("color") if ivs else None
    intervals, total_s = _clip_ac_runs(runs, open_start, frm_ts, to_ts)
    if color:
        for iv in intervals:
            iv["color"] = color
    res = dict((k, v) for k, v in full.items() if k not in ("intervals", "summary", "count", "total_s", "elapsed_ms"))
    if not ivs and not full.get("ok", True):
        return copy.deepcopy(full)
    if "Insufficient" in str(full.get("summary", "")):
        return copy.deepcopy(full)
    res["intervals"] = intervals
    if "count" in full:
        res["count"] = len(intervals)
    if "total_s" in full:
        res["total_s"] = total_s
    if not intervals:
        res["summary"] = "No AC intervals detected"
    else:
        res["summary"] = "%d interval%s (%.1fh total)" % (len(intervals), "s" if len(intervals) != 1 else "", total_s / 3600.0)
    res["elapsed_ms"] = 0.0
    return res


def _encode_delta_columns(series):
    """t141u-c: columnar delta encoding for &ts=delta.

    Each series becomes [ts_deltas, col1, col2, ...] where ts_deltas[0] is the first
    timestamp and later entries are differences from the previous timestamp.
    A numeric column whose values are all multiples of 0.0001 is stored as
    ["d4", first, d1, d2, ...] of the value * 10000 (delta coded), which gzips to
    roughly 60% of the row-wise delta form. Any other column (bool, text, odd values)
    is stored as ["v", v0, v1, ...] unchanged. Series that are not uniform point
    lists are left as they are.
    """
    enc = {}
    for key, pts in series.items():
        if not pts or not all(isinstance(pt, (list, tuple)) and pt for pt in pts):
            enc[key] = pts
            continue
        width = len(pts[0])
        if any(len(pt) != width for pt in pts):
            enc[key] = pts
            continue
        ts = [pts[0][0]]
        ok = isinstance(pts[0][0], int)
        for i in range(1, len(pts)):
            t = pts[i][0]
            if not isinstance(t, int):
                ok = False
                break
            ts.append(t - pts[i - 1][0])
        if not ok:
            enc[key] = pts
            continue
        cols = [ts]
        for c in range(1, width):
            vals = [pt[c] for pt in pts]
            scaled = []
            numeric = True
            for v in vals:
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    numeric = False
                    break
                x = v * 10000
                rr = int(round(x))
                if abs(x - rr) > 1e-3:
                    numeric = False
                    break
                scaled.append(rr)
            if numeric and scaled:
                col = ["d4", scaled[0]]
                col.extend(scaled[i] - scaled[i - 1] for i in range(1, len(scaled)))
            else:
                col = ["v"] + vals
            cols.append(col)
        enc[key] = cols
    return enc


def _emit_config(detail=None):
    try:
        _events.BUS.publish('config', {'scope': 'pages', 'detail': detail})
    except Exception:
        pass


def _j(h, code, obj):
    return h._send(code, json.dumps(obj, ensure_ascii=False))


def _detector_input(p, frm=None, to=None, did=None):
    """Detector input built from the page's mounted metrics (keyed by page metric keys).

    t120u: for the built-in ac_on (ac_detect.py v3) the series is loaded at full
    resolution (no min/max downsampling, which would distort the 60 s bins) and
    over the full stored history up to max(to, now), like GET /api/ac which runs
    v3 on all history and then clips. The requested window is passed as
    window_from / window_to so ac_on clips its runs the same way.
    """
    if did == "ac_on":
        import time
        now = int(time.time())
        to_ts = int(to) if to is not None else now
        frm_ts = int(frm) if frm is not None else (to_ts - 86400)
        if frm_ts > to_ts:
            frm_ts, to_ts = to_ts, frm_ts
        pdata = pages.query_page_data(p, frm=0, to=max(to_ts, now), max_pts=6000, downsample=False)
        by_source = {}
        for m in p.get("metrics") or []:
            if m.get("source"):
                by_source[m["source"]] = m["key"]
        return {
            "page": p["id"],
            "series": pdata["series"],
            "by_source": by_source,
            "metrics": p["metrics"],
            "from": pdata["range"]["from"],
            "to": pdata["range"]["to"],
            "window_from": frm_ts,
            "window_to": to_ts,
        }
    pdata = pages.query_page_data(p, frm=frm, to=to, max_pts=4000)
    by_source = {}
    for m in p.get("metrics") or []:
        if m.get("source"):
            by_source[m["source"]] = m["key"]
    return {
        "page": p["id"],
        "series": pdata["series"],
        "by_source": by_source,
        "metrics": p["metrics"],
        "from": pdata["range"]["from"],
        "to": pdata["range"]["to"],
    }


def handle(h, path, method):
    """Handle /hub/pages* and /hub/detectors*. Returns False if path does not match."""
    q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)

    # --- /hub/detectors* ---
    if path == "/hub/detectors" or path.startswith("/hub/detectors/"):
        sub = path[len("/hub/detectors"):].strip("/")
        parts = [p for p in sub.split("/") if p]
        try:
            if not parts:
                if method in ("GET", "HEAD"):
                    inc = q.get("code") == ["1"]
                    return _j(h, 200, {"ok": True, "detectors": detectors.list_detectors(include_code=inc)})
                if method == "POST":
                    ctype = (h.headers.get("Content-Type") or "").lower()
                    if "multipart/form-data" in ctype:
                        body = _parse_multipart_py(h)
                    else:
                        body = _read_json(h)
                    info = detectors.save_detector(
                        code=body.get("code") or "",
                        did=body.get("id"),
                        filename=body.get("filename"),
                    )
                    return _j(h, 201, {"ok": True, "detector": info})
                return _j(h, 405, {"ok": False, "error": "GET or POST"})

            if parts == ["preview"] and method == "POST":
                body = _read_json(h)
                code = body.get("code") or ""
                sample = body.get("data") or {"series": {}, "metrics": [], "from": 0, "to": 0}
                params = body.get("params") or {}
                res = detectors.execute_code(code, sample, params=params)
                return _j(h, 200, res)

            if len(parts) == 1:
                did = urllib.parse.unquote(parts[0])
                if method in ("GET", "HEAD"):
                    det = detectors.get_detector(did)
                    if det is None:
                        return _j(h, 404, {"ok": False, "error": "detector not found"})
                    return _j(h, 200, {"ok": True, "detector": det})
                if method == "DELETE":
                    detectors.delete_detector(did)
                    return _j(h, 200, {"ok": True, "deleted": did})
                return _j(h, 405, {"ok": False, "error": "GET or DELETE"})

            return _j(h, 404, {"ok": False, "error": "not found"})
        except detectors.DetectorError as e:
            return _j(h, 400, {"ok": False, "error": str(e), "lineno": e.lineno})
        except ValueError as e:
            return _j(h, 400, {"ok": False, "error": str(e)})

    # --- /hub/pages* ---
    if path == "/hub/pages" or path.startswith("/hub/pages/"):
        sub = path[len("/hub/pages"):].strip("/")
        parts = [p for p in sub.split("/") if p]
        try:
            if not parts:
                if method in ("GET", "HEAD"):
                    return _j(h, 200, {
                        "ok": True,
                        "pages": pages.load_all(),
                        "catalog": pages.metric_catalog(),
                        "detectors": detectors.list_detectors(include_code=False),
                    })
                if method == "POST":
                    body = _read_json(h)
                    created = pages.upsert_page(body, create_only=True)
                    _emit_config('create')
                    return _j(h, 201, {"ok": True, "page": created})
                return _j(h, 405, {"ok": False, "error": "GET or POST"})

            # t131u: Overview page list saves order + Show flags: PUT /hub/pages/nav {pages:[{id, visible, order}]}
            if parts == ["nav"]:
                if method != "PUT":
                    return _j(h, 405, {"ok": False, "error": "PUT"})
                body = _read_json(h)
                try:
                    saved = pages.set_pages_nav(body.get("pages") if isinstance(body, dict) else None)
                    _emit_config("nav")
                except pages.PageError as e:
                    return _j(h, 400, {"ok": False, "error": str(e)})
                return _j(h, 200, {"ok": True, "pages": saved})

            # t107u: validate & dry-run a computed metric Python function / expression
            if parts == ["validate-compute"] and method == "POST":
                body = _read_json(h)
                code = str(body.get("code") if body.get("code") is not None else (body.get("expr") or ""))
                ckeys = set(str(k).strip() for k in (body.get("computed_keys") or []) if str(k).strip())
                preview_pid = str(body.get("page_id") or "").strip()
                cat = pages.metric_catalog()
                allowed = {c["key"] for c in cat}
                cat_by_key = {c["key"]: c for c in cat}
                try:
                    refs = computepy.validate_expr(code, allowed_refs=allowed or None, computed_keys=ckeys)
                    sample = {}
                    import sensorpipe as _sp
                    _sp.flush_if_buffered(pages.HISTORY_DB)
                    if os.path.isfile(pages.HISTORY_DB):
                        with _db.open_ro(pages.HISTORY_DB, timeout=3.0) as conn:
                            for r in refs:
                                if "." not in r:
                                    # t171u: same-dashboard computed metric
                                    import rollups as _ru
                                    lv = pages._query_computed_latest(conn, _ru.computed_ref(preview_pid, r)) if preview_pid else None
                                    if lv is not None and lv.get("value") is not None:
                                        sample[r] = lv["value"]
                                    continue
                                is_txt = (cat_by_key.get(r) or {}).get("type") == "text"
                                lv = pages._query_ref_latest(conn, r, is_text=is_txt)
                                if lv is not None and lv.get("value") is not None:
                                    sample[r] = lv["value"]
                    for r in refs:
                        if r not in sample:
                            is_txt = (cat_by_key.get(r) or {}).get("type") == "text"
                            sample[r] = "Good" if is_txt else 25.0
                    if computepy.is_python_compute(code):
                        fn, _ = computepy.compile_compute(code)
                        # t166u: history helpers see stored readings up to now in the preview
                        if os.path.isfile(pages.HISTORY_DB):
                            with _db.open_ro(pages.HISTORY_DB, timeout=3.0) as _hc:
                                with computepy.history_scope(int(time.time()), computepy.db_history_loader(_hc, preview_pid or None), preview_pid or None):
                                    res_val = fn(sample)
                        else:
                            res_val = fn(sample)
                    else:
                        norm, ident_to_ref = pages._rewrite_expr(code)
                        import mathexpr
                        compiled = mathexpr.compile_expr(norm)
                        res_val = compiled.eval({ident: float(sample[r]) for ident, r in ident_to_ref.items()})
                    return _j(h, 200, {"ok": True, "refs": refs, "sample_inputs": sample, "sample_result": res_val, "formatted_result": repr(res_val) if isinstance(res_val, str) else ("None" if res_val is None else str(res_val))})
                except computepy.ComputeError as e:
                    return _j(h, 400, {"ok": False, "error": str(e), "lineno": e.line, "offset": getattr(e, "offset", None)})
                except Exception as e:
                    return _j(h, 400, {"ok": False, "error": str(e)})

            pid = urllib.parse.unquote(parts[0])
            if len(parts) == 1:
                if method in ("GET", "HEAD"):
                    p = pages.get_page(pid)
                    if p is None:
                        return _j(h, 404, {"ok": False, "error": "page not found"})
                    return _j(h, 200, {
                        "ok": True,
                        "page": p,
                        "catalog": pages.metric_catalog(),
                        "detectors": detectors.list_page_detectors(pid, include_code=False),
                    })
                if method == "PUT":
                    body = _read_json(h)
                    if not str(body.get("id") or "").strip():
                        body["id"] = pid
                    saved = pages.rename_and_upsert_page(pid, body)
                    _emit_config('update')
                    resp = {"ok": True, "page": saved}
                    if saved["id"] != pid:
                        detectors.rename_page_dir(pid, saved["id"])
                        resp["renamed_from"] = pid
                        # t155u: computed history is keyed by "page:<id>.<metric>"; carry it over to the new id
                        try:
                            import rollups
                            rollups.rename_computed_page(pid, saved["id"])
                        except Exception as e:
                            print("computed rename %s -> %s failed: %s" % (pid, saved["id"], e), flush=True)
                    return _j(h, 200, resp)
                if method == "DELETE":
                    pages.delete_page(pid)
                    _emit_config('delete')
                    detectors.remove_page_dir(pid)
                    return _j(h, 200, {"ok": True, "deleted": pid})
                return _j(h, 405, {"ok": False, "error": "GET, PUT, or DELETE"})

            if len(parts) == 2 and parts[1] == "deps" and method in ("GET", "HEAD"):
                # t136u: sensors this page depends on, with interval and storage estimate
                p = pages.get_page(pid)
                if p is None:
                    return _j(h, 404, {"ok": False, "error": "page not found"})
                return _j(h, 200, pages.page_sensor_deps(p))

            if len(parts) == 2 and parts[1] == "graph":
                # read-only dependency graph; ?scope=all covers every dashboard
                if method not in ("GET", "HEAD"):
                    return _j(h, 405, {"ok": False, "error": "GET"})
                import depgraph
                p = pages.get_page(pid)
                if p is None:
                    return _j(h, 404, {"ok": False, "error": "page not found"})
                scope = "all" if q.get("scope") == ["all"] else "page"
                res = depgraph.build(pages.load_all() if scope == "all" else [p], db_path=pages.HISTORY_DB)
                res.update(page_id=pid, scope=scope)
                return _j(h, 200, res)

            if len(parts) == 2 and parts[1] == "data" and method in ("GET", "HEAD"):
                p = pages.get_page(pid)
                if p is None:
                    return _j(h, 404, {"ok": False, "error": "page not found"})
                frm = int(q["from"][0]) if "from" in q and q["from"][0].lstrip("-").isdigit() else None
                to = int(q["to"][0]) if "to" in q and q["to"][0].lstrip("-").isdigit() else None
                max_pts = int(q["max_pts"][0]) if "max_pts" in q and q["max_pts"][0].isdigit() else 1000
                data = pages.query_page_data(p, frm=frm, to=to, max_pts=max_pts)
                # t141u-c: compact JSON (no spaces) -> smaller payload over the network.
                # With &ts=delta the timestamps after the first point of each series are deltas
                # from the previous point (same order), which gzips much better on slow links.
                if (q.get("ts") or [""])[0] == "delta" and isinstance(data, dict) and isinstance(data.get("series"), dict):
                    data = dict(data)
                    data["series"] = _encode_delta_columns(data["series"])
                    data["ts_encoding"] = "delta-cols"
                return h._send(200, json.dumps(data, ensure_ascii=False, separators=(",", ":")))

            if len(parts) == 2 and parts[1] == "export" and method in ("GET", "HEAD"):
                p = pages.get_page(pid)
                if p is None:
                    return _j(h, 404, {"ok": False, "error": "page not found"})
                frm = int(q["from"][0]) if "from" in q and q["from"][0].lstrip("-").isdigit() else None
                to = int(q["to"][0]) if "to" in q and q["to"][0].lstrip("-").isdigit() else None
                fmt = (q["format"][0] if "format" in q and q["format"][0] else "csv").lower()
                if fmt not in ("csv", "txt"):
                    return _j(h, 400, {"ok": False, "error": "format must be csv or txt"})
                align = (q["align"][0] if "align" in q and q["align"][0] else "raw").lower()
                if align not in pages.EXPORT_ALIGNS:
                    return _j(h, 400, {"ok": False, "error": "align must be one of: raw, 1m, 5m, 1h"})
                chart_vals = [v for v in q.get("chart", [])]
                axis_vals = [v for v in q.get("axis", [])]
                # t132u: multi-selection when sel=1, when an axis is "chart_id:axis_no", or when a
                # chart / axis is repeated or comma-separated. Otherwise the t130u scope applies.
                multi = (q.get("sel") == ["1"] or any(":" in v for v in axis_vals) or len(chart_vals) > 1
                         or len(axis_vals) > 1 or any("," in v for v in chart_vals + axis_vals))
                columns = None
                try:
                    if multi:
                        split = lambda vals: [x.strip() for v in vals for x in v.split(",") if x.strip()]
                        keys, columns, suffix = pages.export_selection(p, split(chart_vals), split(axis_vals))
                    else:
                        # t130u: optional scope: &chart=<chart id> (one chart) [&axis=<0-based index>] (one axis)
                        chart = chart_vals[0] if chart_vals and chart_vals[0] else None
                        axis = None
                        if axis_vals and axis_vals[0] != "":
                            if not axis_vals[0].isdigit():
                                return _j(h, 400, {"ok": False, "error": "axis must be a 0-based index"})
                            axis = int(axis_vals[0])
                        keys, suffix = pages.export_scope_keys(p, chart, axis)
                except ValueError as e:
                    return _j(h, 400, {"ok": False, "error": str(e)})
                if fmt == "txt":
                    text = pages.export_page_txt(p, frm=frm, to=to, keys=keys, columns=columns, align=align)
                    ctype = "text/plain; charset=utf-8"
                else:
                    text = pages.export_page_csv(p, frm=frm, to=to, keys=keys, align=align)
                    ctype = "text/csv; charset=utf-8"
                align_sfx = "" if align == "raw" else ("-" + align)
                safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in pid + suffix + align_sfx)
                return h._send(
                    200,
                    text,
                    ctype=ctype,
                    extra={"Content-Disposition": 'attachment; filename="%s.%s"' % (safe, fmt)},
                )

            # t100u: page-scoped detector management (upload / list / get / delete / preview)
            if len(parts) >= 2 and parts[1] == "detectors":
                p = pages.get_page(pid)
                if p is None:
                    return _j(h, 404, {"ok": False, "error": "page not found"})
                if len(parts) == 2:
                    if method in ("GET", "HEAD"):
                        return _j(h, 200, {"ok": True, "page_id": pid,
                                           "detectors": detectors.list_page_detectors(pid, include_code=q.get("code") == ["1"]),
                                           "enabled": p.get("detectors") or [],
                                           "metric_keys": [m["key"] for m in p.get("metrics") or []],
                                           "metrics": p.get("metrics") or []})
                    if method == "POST":
                        ctype = (h.headers.get("Content-Type") or "").lower()
                        body = _parse_multipart_py(h) if "multipart/form-data" in ctype else _read_json(h)
                        info = detectors.save_page_detector(pid, body.get("code") or "", did=body.get("id"),
                                                            filename=body.get("filename"))
                        if body.get("enable", True) and info["id"] not in (p.get("detectors") or []):
                            p["detectors"] = list(p.get("detectors") or []) + [info["id"]]
                            pages.upsert_page(p)
                        return _j(h, 201, {"ok": True, "detector": info, "enabled": pages.get_page(pid).get("detectors") or []})
                    return _j(h, 405, {"ok": False, "error": "GET or POST"})
                if len(parts) == 3 and parts[2] == "preview" and method == "POST":
                    body = _read_json(h)
                    params = body.get("params") if isinstance(body.get("params"), dict) else {}
                    frm = int(body["from"]) if body.get("from") is not None else None
                    to = int(body["to"]) if body.get("to") is not None else None
                    res = detectors.execute_code(body.get("code") or "", _detector_input(p, frm, to), params=params)
                    return _j(h, 200, res)
                if len(parts) == 3:
                    did = urllib.parse.unquote(parts[2])
                    if method in ("GET", "HEAD"):
                        det = detectors.get_page_detector(pid, did)
                        if det is None:
                            return _j(h, 404, {"ok": False, "error": "detector not found"})
                        return _j(h, 200, {"ok": True, "detector": det})
                    if method == "DELETE":
                        detectors.delete_page_detector(pid, did)
                        if did in (p.get("detectors") or []):
                            p["detectors"] = [d for d in p["detectors"] if d != did]
                            pages.upsert_page(p)
                        return _j(h, 200, {"ok": True, "deleted": did})
                    if method == "PUT":
                        # enable / disable this detector on the page
                        body = _read_json(h)
                        en = bool(body.get("enabled", True))
                        cur = list(p.get("detectors") or [])
                        if detectors.get_page_detector(pid, did) is None:
                            return _j(h, 404, {"ok": False, "error": "detector not found"})
                        if en and did not in cur:
                            cur.append(did)
                        if not en:
                            cur = [d for d in cur if d != did]
                        p["detectors"] = cur
                        pages.upsert_page(p)
                        return _j(h, 200, {"ok": True, "enabled": cur})
                    return _j(h, 405, {"ok": False, "error": "GET, PUT or DELETE"})
                return _j(h, 404, {"ok": False, "error": "not found"})

            if len(parts) == 3 and parts[1] == "detect" and method in ("GET", "POST"):
                p = pages.get_page(pid)
                if p is None:
                    return _j(h, 404, {"ok": False, "error": "page not found"})
                did = urllib.parse.unquote(parts[2])
                params = {}
                frm = int(q["from"][0]) if "from" in q and q["from"][0].lstrip("-").isdigit() else None
                to = int(q["to"][0]) if "to" in q and q["to"][0].lstrip("-").isdigit() else None
                if method == "POST":
                    try:
                        body = _read_json(h)
                        if isinstance(body, dict):
                            if body.get("from") is not None:
                                frm = int(body["from"])
                            if body.get("to") is not None:
                                to = int(body["to"])
                            if isinstance(body.get("params"), dict):
                                params = body["params"]
                    except ValueError:
                        pass
                res = _run_detector_cached(pid, did, p, frm, to, params)
                return _j(h, 200, res)

            return _j(h, 404, {"ok": False, "error": "not found"})
        except pages.PageConflictError as e:
            return _j(h, 409, {"ok": False, "error": str(e)})
        except (pages.PageError, detectors.DetectorError) as e:
            return _j(h, 400, {"ok": False, "error": str(e)})
        except ValueError as e:
            return _j(h, 400, {"ok": False, "error": str(e)})

    return False
