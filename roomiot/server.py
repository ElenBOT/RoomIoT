#!/usr/bin/env python3
"""Room IoT web app (op0-roomiot, port 8080, room-iot.service). Serves ./static.
t79u: GET /api/* is served locally from the sensord pipeline (localapi.py: AHT20 temp/hum
from data/sensord/history.db); there is no production server to proxy on this board.
The notes below are the history of the earlier dev copy on op0-dht.

Dev-only extras (production on 8080 is never modified):
  * gzip when the client sends Accept-Encoding: gzip
  * 60s proxy timeout (was 10s; a stale production /api/ac full-scan takes ~12s)
  * /api/ac is computed LOCALLY (acdev.py + ac_detect.py v3, t44u): readings come
    from production's read-only GET /api/history, runs are cached ~180 s. If the
    local path fails the old behaviour (proxy production /api/ac) is the fallback.
  * t53u: GET/PUT /hub/settings — desired sampling rates in ./dev_settings.json (dev
    only; simulated sensors use them, the real DHT11 rate is shown read-only and is
    never written to production from here).
  * t52u hub: GET /hub/status (read-only machine + device status for the Home
    page), GET/PUT /hub/devices (device registry ./devices.json, validated, previous
    version kept as devices.json.bak). "/" now opens home.html.
  * t59u: /hub/sensors* — sensor definitions (./sensors/*.json, sensordefs.py): list,
    get, create (POST), save (PUT, .bak kept), archive (POST …/archive, no delete),
    export one / all, import (validated, all-or-nothing), test read (sandboxed script,
    dry run; the real DHT11 decodes production's latest STORED reading), script check,
    simulated series / current values. See docs/sensor-definitions-legacy.md.
  * POST/PUT/DELETE /ctl/* — IR-AC control API (own SQLite under ./data/,
    dry-run sender, rule scheduler). GET /api/* stays a read-only proxy;
    delete/clear/reset/remove/wipe are still blocked. Production is untouched.

This process is typically started with nohup and is not a systemd unit, so
the scheduler thread stops on reboot until 8081 is started again.
Set CTL_NOSCHED=1 to serve /ctl/* without starting the scheduler (tests).
"""
import gzip
import hashlib
import hmac
import http.server
import json
import os
import paths
import queue
import re
import signal
import socket
import socketserver
import sys
import threading
import time
import urllib.parse
import urllib.request

import events as _events

try:
    import acdev as _acdev
    AC_LOCAL = None
except Exception as _e:  # noqa: BLE001
    _acdev = None
    AC_LOCAL = None
    sys.stderr.write("acdev unavailable: %r\n" % (_e,))

try:
    from ctl import api as ctl_api
    from ctl import scheduler as ctl_sched
    from ctl import store as ctl_store
    CTL_OK = True
    CTL_ERR = None
except Exception as e:  # noqa: BLE001
    CTL_OK = False
    CTL_ERR = e
    ctl_api = ctl_sched = ctl_store = None

try:
    import sensordefs as _sdefs
    SDEFS_OK = True
except Exception as _e:  # noqa: BLE001
    _sdefs = None
    SDEFS_OK = False
    sys.stderr.write("sensor definitions unavailable: %r\n" % (_e,))

try:
    import devreg as _devreg
    import hubinfo as _hubinfo
    HUB_OK = True
except Exception as _e:  # noqa: BLE001
    _devreg = _hubinfo = None
    HUB_OK = False
    sys.stderr.write("hub unavailable: %r\n" % (_e,))

PORT = int(os.environ.get("DEV_PORT", "8081"))       # DEV_PORT / DEV_UPSTREAM: only for local test runs
ROOT = os.path.join(paths.ROOT, "static")
BLOCK = ("delete", "clear", "reset", "remove", "wipe")
UPSTREAM = os.environ.get("DEV_UPSTREAM", "http://127.0.0.1:8080")   # t79u: this server itself (acdev reads /api/history)
try:
    import localapi as _localapi   # t79u: /api/* from the sensord pipeline
except Exception as _e:  # noqa: BLE001
    _localapi = None
    sys.stderr.write("localapi unavailable: %r\n" % (_e,))
PROXY_TIMEOUT = 60
# t92u: the old in-browser sensor editor routes (create / import / templates / script check / test read /
# C compile) are gone; sensors are drivers/<id>/manifest.json + a C plugin (docs/driver-guide.md)
GONE = {"ok": False, "error": "removed in t92u: sensors are defined by drivers/<id>/manifest.json + a C plugin "
                              "(see docs/driver-guide.md); the web UI only edits name, interval, enabled and derived "
                              "readings (PUT /hub/drivers/<id>/prefs)", "guide": "docs/driver-guide.md"}
AC_TTL_S = 180

_ac_lock = threading.Lock()
_ac_cache = None  # {"t": epoch, "payload": dict}  (fallback path only)
if _acdev is not None:
    AC_LOCAL = _acdev.AcLocal(UPSTREAM, PROXY_TIMEOUT)

CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def clip_ac(payload, frm, to):
    frm, to = int(frm), int(to)
    clipped = []
    for pair in payload.get("intervals") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        s2, e2 = max(int(pair[0]), frm), min(int(pair[1]), to)
        if e2 - s2 > 60:
            clipped.append([s2, e2])
    on_s = sum(e - s for s, e in clipped)
    win = max(0, to - frm)
    out = dict(payload)
    out.update({"from": frm, "to": to, "intervals": clipped, "on_s": on_s,
                "window_s": win, "ratio": round(on_s / win, 4) if win else 0.0})
    return out



# ---- t114u: render the top bar server-side so every page arrives with the final nav ----
_NAV_BLOCK_RE = re.compile(r'<nav class="pagenav"[^>]*>.*?</nav>', re.S)


_HOME_SVG = ('<svg viewBox="0 0 24 24" class="nav-ic nav-house" aria-hidden="true">'
             '<path d="M3.5 10.6 12 3.8l8.5 6.8"></path>'
             '<path d="M6 9.2V19.5a.5.5 0 0 0 .5.5H10v-5.2h4V20h3.5a.5.5 0 0 0 .5-.5V9.2"></path></svg>')


def top_nav_items():
    """[(href, label)] in the one deterministic top-bar order: Home, visible pages by nav order, AC Remote."""
    items = [("home.html", "Home")]
    try:
        import pages as _pages
        plist = _pages.load_all()
    except Exception:  # noqa: BLE001
        plist = []
    vis = [pg for pg in plist if not isinstance(pg.get("nav"), dict) or pg["nav"].get("visible", True) is not False]
    vis.sort(key=lambda pg: ((pg.get("nav") or {}).get("order", 10) if isinstance(pg.get("nav"), dict) else 10))
    for pg in vis:
        items.append(("page.html?id=" + urllib.parse.quote(str(pg.get("id", "")), safe=""), str(pg.get("title") or pg.get("id") or "")))
    # t152u: a control hidden on Home is left out of the top bar too
    ac_visible = True
    try:
        import controllers as _ctlprefs
        ac_visible = _ctlprefs.nav_visible("ac")
    except Exception:  # noqa: BLE001
        ac_visible = True
    if ac_visible:
        items.append(("ir-ac.html", "AC Remote"))
    return items


def render_top_nav(path_with_query):
    import html as _html
    u = urllib.parse.urlparse(path_with_query)
    cur_file = (u.path or "/").rsplit("/", 1)[-1] or "home.html"
    cur_id = (urllib.parse.parse_qs(u.query).get("id") or [None])[0]
    out = ['<nav class="pagenav" aria-label="Pages" data-ssr="1">']
    for href, label in top_nav_items():
        hu = urllib.parse.urlparse(href)
        hid = (urllib.parse.parse_qs(hu.query).get("id") or [None])[0]
        active = hu.path == cur_file and (hid is None or hid == cur_id)
        attrs = ' class="is-active" aria-current="page"' if active else ""
        if href == "home.html":
            # same markup nav.js builds for Home (house icon + label), so JS never has to change it
            attrs = ' class="nav-home%s"%s' % (" is-active" if active else "", ' aria-current="page"' if active else "")
            out.append('<a href="home.html"%s data-dev="home" title="Home" aria-label="Home">%s<span class="nav-tx">Home</span></a>'
                       % (attrs, _HOME_SVG))
            continue
        out.append('<a href="%s"%s>%s</a>' % (_html.escape(href, quote=True), attrs, _html.escape(label)))
    out.append("</nav>")
    return "".join(out)


def inject_top_nav(body, path_with_query):
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return body
    if 'class="pagenav"' not in text:
        return body
    new, n = _NAV_BLOCK_RE.subn(lambda m: render_top_nav(path_with_query), text, count=1)
    return new.encode("utf-8") if n else body


def _etag_matches(header_val, etag):
    if not header_val or not etag:
        return False
    norm = etag[2:] if etag.startswith("W/") else etag
    for part in header_val.split(","):
        tok = part.strip()
        if tok == "*":
            return True
        if tok.startswith("W/"):
            tok = tok[2:]
        if tok == norm:
            return True
    return False


class H(http.server.BaseHTTPRequestHandler):
    server_version = "dht-dev/1.5"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        extra = dict(extra or {})
        accept = (self.headers.get("Accept-Encoding") or "").lower()
        if body and "gzip" in accept and len(body) >= 400 and "Content-Encoding" not in extra:
            body = gzip.compress(body, compresslevel=6)
            extra["Content-Encoding"] = "gzip"
            extra["Vary"] = "Accept-Encoding"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        try:
            self.wfile.flush()
        except Exception:
            pass

    def _proxy(self, path):  # noqa: D401
        url = UPSTREAM + path
        req = urllib.request.Request(
            url, method="GET",
            headers={"Accept": self.headers.get("Accept") or "*/*"})
        with urllib.request.urlopen(req, timeout=PROXY_TIMEOUT) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "application/json")

    def _ac(self, path):
        global _ac_cache
        q = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
        now = int(time.time())
        try:
            frm = int(float(q.get("from", ["0"])[0]))
            to = int(float(q.get("to", [str(now)])[0]))
        except ValueError:
            frm, to = 0, now
        if AC_LOCAL is not None:
            try:
                return self._send(200, json.dumps(AC_LOCAL.result(frm, to),
                                                  separators=(",", ":")))
            except Exception as e:  # noqa: BLE001
                # t79u: no production to proxy on this board (UPSTREAM is this server): answer "no runs"
                sys.stderr.write("local AC failed: %r\n" % (e,))
                return self._send(200, json.dumps({"from": frm, "to": to, "intervals": [], "on_s": 0,
                                                   "window_s": max(0, to - frm), "ratio": 0.0, "computed_through": 0,
                                                   "error": str(e)[:200]}))
        with _ac_lock:
            if _ac_cache and now - _ac_cache["t"] < AC_TTL_S:
                body = json.dumps(clip_ac(_ac_cache["payload"], frm, to),
                                  separators=(",", ":"))
                return self._send(200, body)
        wide = "/api/ac?from=0&to=%d" % (now + 3600)
        try:
            status, raw, ctype = self._proxy(wide)
        except Exception as e:
            return self.send_error(502, str(e))
        if status == 200:
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:
                payload = None
            if payload is not None:
                with _ac_lock:
                    _ac_cache = {"t": now, "payload": payload}
                body = json.dumps(clip_ac(payload, frm, to), separators=(",", ":"))
                return self._send(200, body)
        return self._send(status, raw, ctype)

    def do_GET(self):
        if self.path.startswith("/api/"):
            if any(b in self.path.lower() for b in BLOCK):
                self.send_error(403, "blocked in dev proxy")
                return
            if self.path.split("?")[0] == "/api/ac":
                return self._ac(self.path)
            # t79u (op0-roomiot): /api/* is served locally from the sensord pipeline (localapi.py)
            try:
                res = _localapi.handle(self, None) if _localapi is not None else None
            except Exception as e:  # noqa: BLE001
                return self._send(500, json.dumps({"error": str(e)[:300]}))
            if res is None:
                return self._send(404, json.dumps({"error": "not found"}))
            st, body, ctype, extra = res
            return self._send(st, body, ctype, extra)
        if self.path.startswith("/ctl/"):
            return self._ctl()
        if self.path.startswith("/hub/"):
            return self._hub()
        rel = self.path.split("?", 1)[0]
        if rel in ("", "/"):
            rel = "/home.html"
        if rel in ("/settings.html", "/overview.html"):   # t141u: Overview removed; redirect to Home
            q = self.path.split("?", 1)
            self.send_response(302)
            self.send_header("Location", "/home.html" + ("?" + q[1] if len(q) > 1 else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        full = os.path.normpath(os.path.join(ROOT, rel.lstrip("/")))
        if not full.startswith(ROOT + os.sep) and full != ROOT:
            return self.send_error(403)
        if not os.path.isfile(full):
            return self.send_error(404)
        ext = os.path.splitext(full)[1].lower()
        st = os.stat(full)
        inm = self.headers.get("If-None-Match")
        if ext != ".html":
            etag = 'W/"%d-%d"' % (st.st_mtime_ns, st.st_size)
            if _etag_matches(inm, etag):
                return self._send_304(etag)
            with open(full, "rb") as f:
                body = f.read()
        else:
            with open(full, "rb") as f:
                body = f.read()
            body = inject_top_nav(body, self.path)
            digest = hashlib.sha256(body).hexdigest()[:16]
            etag = 'W/"%d-%d-%s"' % (st.st_mtime_ns, len(body), digest)
            if _etag_matches(inm, etag):
                return self._send_304(etag)
        return self._send(200, body, CTYPES.get(ext, "application/octet-stream"),
                          extra={"ETag": etag, "Cache-Control": "no-cache"})

    def _send_304(self, etag):
        self.send_response(304)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()
        try:
            self.wfile.flush()
        except Exception:
            pass

    def _sse_events(self):
        sub = _events.BUS.subscribe()
        if sub is None:
            return self._send(503, json.dumps({"ok": False, "error": "too many event clients"}),
                              extra={"Retry-After": "5"})
        cid, q = sub
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command == "HEAD":
                return
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    frame = q.get(timeout=_events.KEEPALIVE_S)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                if frame is None:
                    break
                self.wfile.write(frame)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            _events.BUS.unsubscribe(cid)

    def do_HEAD(self):
        self.do_GET()

    def _ctl(self):
        if not CTL_OK:
            body = json.dumps({"error": "ctl unavailable", "detail": str(CTL_ERR)})
            return self._send(503, body)
        return ctl_api.handle(self, self.command)

    def _ac_brief(self):
        if not CTL_OK:
            return None
        try:
            st = ctl_api._state_payload(include_brands=False)
        except Exception:  # noqa: BLE001
            return None
        last = st.get("last_state") or {}
        return {"brand": st.get("brand"), "last_state": {k: last.get(k) for k in ("power", "mode", "set", "fan")},
                "last_send_ts": st.get("last_send_ts"), "dry_run": True,
                "gpio_enabled": False, "scheduler": st.get("scheduler")}

    def _body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > limit:
            raise ValueError("body must be 1 B – %d kB" % (limit // 1024))
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("invalid JSON")

    def _latest(self):
        """Latest temp/hum reading (t79u: local sensord pipeline, localapi.current())."""
        try:
            r = _localapi.current().get("reading") if _localapi is not None else None
            if not r:
                return None, "no reading"
            return {"ts": r.get("ts"), "temp_c": r.get("temp"), "humidity_pct": r.get("hum")}, None
        except Exception as e:  # noqa: BLE001
            return None, str(e)[:200]

    def _j(self, code, obj, extra=None):
        return self._send(code, json.dumps(obj, ensure_ascii=False), extra=extra)

    def _sensors(self, path):
        """t59u /hub/sensors* (8081 only)."""
        S = _sdefs
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        qv = lambda k, d=None: (q.get(k) or [d])[0]  # noqa: E731
        parts = path.split("/")[3:]          # after /hub/sensors
        m = self.command
        try:
            tz = int(float(qv("tz", "0")))
            tz = max(-840, min(840, tz))
        except ValueError:
            tz = 0
        try:
            if not parts:
                if m in ("GET", "HEAD"):
                    return self._j(200, S.payload())
                if m == "POST":
                    return self._j(410, GONE)
                return self._j(405, {"ok": False, "error": "GET"})
            head = parts[0]
            # t92u: no more sensor definitions written from the browser (templates, script check / test
            # read, import, create): a sensor is a driver folder (drivers/<id>/manifest.json + C plugin)
            if head in ("templates", "check", "test", "import", "conflicts") or (len(parts) == 2 and parts[1] == "archive"):
                return self._j(410, GONE)
            if head == "export" and len(parts) == 1 and m in ("GET", "HEAD"):
                b = S.export_bundle(S.load_all()["defs"])
                name = "roomiot-sensors-%s.json" % time.strftime("%Y%m%d", time.gmtime())
                return self._send(200, json.dumps(b, ensure_ascii=False, indent=2), "application/json; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="%s"' % name})
            if head == "pinmap" and len(parts) == 1 and m in ("GET", "HEAD"):
                return self._j(200, S.pinmap())
            if head == "values" and len(parts) == 1 and m in ("GET", "HEAD"):
                defs = S.load_all()["defs"]
                return self._j(200, {"ok": True, "now": int(time.time()), "tz": tz, "values": S.values_now(defs, tz)})
            did = head
            if not S.ID_RE.match(did):
                return self._j(404, {"ok": False, "error": "not found"})
            if len(parts) == 1:
                if m in ("GET", "HEAD"):
                    d = S.get(did)
                    if not d:
                        return self._j(404, {"ok": False, "error": "no definition '%s'" % did})
                    allc = S.conflicts(S.load_all()["defs"])
                    return self._j(200, {"ok": True, "def": d, "conflicts": [c for c in allc if did in c["defs"]]})
                if m == "PUT":
                    doc = self._body(64 * 1024)
                    if not isinstance(doc, dict) or doc.get("id") != did:
                        return self._j(400, {"ok": False, "error": "id in the body must be '%s'" % did, "field": "id"})
                    clean, confl = S.save(doc)
                    return self._j(200, {"ok": True, "def": clean, "conflicts": confl})
                return self._j(405, {"ok": False, "error": "GET or PUT"})
            if len(parts) in (2, 3) and parts[1] == "readings" and m in ("GET", "HEAD"):
                if not S.get(did):
                    return self._j(404, {"ok": False, "error": "no definition '%s'" % did})
                return self._j(200, S.reading_api(did, parts[2] if len(parts) == 3 else None, tz))
            sub = parts[1] if len(parts) == 2 else None
            if sub == "export" and m in ("GET", "HEAD"):
                d = S.get(did)
                if not d:
                    return self._j(404, {"ok": False, "error": "no definition '%s'" % did})
                return self._send(200, json.dumps(S.export_one(d), ensure_ascii=False, indent=2), "application/json; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="%s.json"' % did})
            if sub == "series" and m in ("GET", "HEAD"):
                d = S.get(did)
                if not d:
                    return self._j(404, {"ok": False, "error": "no definition '%s'" % did})
                if d["mode"] not in ("simulated", "real"):
                    return self._j(400, {"ok": False, "error": "series is only for simulated or real definitions (%s is %s)" % (did, d["mode"])})
                now = int(time.time())
                frm = int(float(qv("from", str(now - 86400))))
                to = min(int(float(qv("to", str(now)))), now + 86400)
                step = int(float(qv("step", str(d["sampling"]["interval_s"]))))
                step = max(d["sampling"]["min_s"], min(step, 86400))
                keys, rows = S.series(d, frm, to, step, tz)
                return self._j(200, {"ok": True, "id": did, "keys": keys, "step": step, "tz": tz, "rows": rows,
                                     "simulated": d["mode"] == "simulated", "source": "sensord" if d["mode"] == "real" else "script",
                                     "model": d["model"]})
            return self._j(404 if m in ("GET", "HEAD") else 405, {"ok": False, "error": "not found"})
        except S.DefError as e:
            return self._j(400, e.as_dict())
        except ValueError as e:
            return self._j(400, {"ok": False, "error": str(e)[:300]})

    def _hub(self):
        path0 = urllib.parse.urlparse(self.path).path.rstrip("/")
        if path0 == "/hub/events":
            if self.command not in ("GET", "HEAD"):
                return self._j(405, {"ok": False, "error": "GET"})
            return self._sse_events()
        if path0 == "/hub/alerts" or path0.startswith("/hub/alerts/"):
            import alerts as _alerts
            body = b""
            if self.command in ("POST", "PUT", "PATCH"):
                n = int(self.headers.get("Content-Length") or "0")
                body = self.rfile.read(n) if n > 0 else b""
            st, obj = _alerts.handle(self.command, self.path, body)
            return self._send(st, json.dumps(obj, ensure_ascii=False))
        if path0 in ("/hub/pages", "/hub/detectors") or path0.startswith(("/hub/pages/", "/hub/detectors/")):  # t99u: unified custom pages + detectors
            import pageapi
            try:
                if pageapi.handle(self, path0, self.command) is not False:
                    return
            except Exception as e:  # noqa: BLE001
                return self._send(500, json.dumps({"ok": False, "error": str(e)[:300]}))
        if path0 == "/hub/recompute" or path0.startswith("/hub/recompute/"):  # t141u: background recompute jobs
            import rollups
            try:
                parts = [p for p in path0.split("/") if p][2:]
                if not parts:
                    if self.command != "POST":
                        return self._j(405, {"ok": False, "error": "POST"})
                    body = self._body(16 * 1024)
                    kind = (body.get("kind") or "").strip()
                    target_id = (body.get("page_id") or body.get("sensor_id") or body.get("target_id") or "").strip()
                    keys = body.get("keys")
                    only_new = bool(body.get("only_new"))
                    if kind not in ("computed", "derived") or not target_id:
                        return self._j(400, {"ok": False, "error": "kind (computed|derived) and target_id required"})
                    job = rollups.start_recompute_job(kind, target_id, keys=keys, only_new=only_new)
                    return self._j(200, {"ok": True, "job": job})
                if len(parts) == 1:
                    if self.command not in ("GET", "HEAD"):
                        return self._j(405, {"ok": False, "error": "GET"})
                    job = rollups.get_job(parts[0])
                    if job is None:
                        return self._j(404, {"ok": False, "error": "job not found"})
                    return self._j(200, {"ok": True, "job": job})
                return self._j(404, {"ok": False, "error": "not found"})
            except Exception as e:  # noqa: BLE001
                return self._j(400, {"ok": False, "error": str(e)[:300]})
        if path0 == "/hub/controllers":      # t150u: controllers (devices.json read-only + data/controller_prefs.json)
            import controllers as _ctlprefs
            try:
                status = None
                try:
                    reg0, _w0 = _devreg.load()
                    status = _hubinfo.device_status(reg0, _hubinfo.system(None), self._ac_brief())
                except Exception:  # noqa: BLE001
                    status = None
                if self.command in ("GET", "HEAD"):
                    return self._send(200, json.dumps({"ok": True, "controllers": _ctlprefs.list_controllers(status)}, ensure_ascii=False))
                if self.command == "PUT":
                    n = int(self.headers.get("Content-Length") or 0)
                    if n <= 0 or n > 16 * 1024:
                        return self._send(400, json.dumps({"ok": False, "error": "body must be 1 B - 16 kB"}))
                    try:
                        doc = json.loads(self.rfile.read(n).decode("utf-8"))
                        out = _ctlprefs.update(doc, status)
                    except ValueError as e:
                        return self._send(400, json.dumps({"ok": False, "error": str(e) or "invalid JSON"}))
                    return self._send(200, json.dumps({"ok": True, "controllers": out}, ensure_ascii=False))
                return self._send(405, json.dumps({"ok": False, "error": "GET or PUT"}))
            except Exception as e:  # noqa: BLE001
                return self._send(500, json.dumps({"ok": False, "error": str(e)[:300]}))
        if path0 == "/hub/drivers" or path0.startswith("/hub/drivers/") or path0 == "/hub/driver-pool":      # t92u: manifest-driven sensors
            import driverapi
            try:
                return driverapi.handle(self, path0, self.command)
            except Exception as e:  # noqa: BLE001
                return self._send(500, json.dumps({"ok": False, "error": str(e)[:300]}))
        # t65u: sensord, sensor_ctx and the C editor (dev only)
        if SDEFS_OK and (path0 == "/hub/sensord" or path0.startswith("/hub/sensord/") or path0 == "/hub/ctx"
                         or path0.startswith("/hub/ctx/") or re.match(r"^/hub/sensors/[^/]+/(build|driver)(/|$)", path0)):
            import sensordapi
            if sensordapi.handle(self, path0, self.command) is not False:
                return
        if path0 == "/hub/sensors" or path0.startswith("/hub/sensors/"):
            if not SDEFS_OK:
                return self._send(503, json.dumps({"ok": False, "error": "sensor definitions unavailable"}))
            try:
                return self._sensors(path0)
            except Exception as e:  # noqa: BLE001
                return self._send(500, json.dumps({"ok": False, "error": str(e)[:300]}))
        if not HUB_OK:
            return self._send(503, json.dumps({"ok": False, "error": "hub unavailable"}))
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        try:
            if path == "/hub/devices":
                if self.command in ("GET", "HEAD"):
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    out = _devreg.payload()
                    if q.get("defaults") == ["1"]:
                        out["registry"] = _devreg.validate(_devreg.defaults())
                    return self._send(200, json.dumps(out, ensure_ascii=False))
                if self.command == "PUT":
                    n = int(self.headers.get("Content-Length") or 0)
                    if n <= 0 or n > 64 * 1024:
                        return self._send(400, json.dumps({"ok": False, "error": "body must be 1 B – 64 kB"}))
                    try:
                        doc = json.loads(self.rfile.read(n).decode("utf-8"))
                    except ValueError:
                        return self._send(400, json.dumps({"ok": False, "error": "invalid JSON"}))
                    try:
                        clean = _devreg.save(doc)
                    except _devreg.RegistryError as e:
                        return self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                    return self._send(200, json.dumps({"ok": True, "registry": clean}, ensure_ascii=False))
                return self._send(405, json.dumps({"ok": False, "error": "GET or PUT"}))
            if path == "/hub/settings":
                if self.command in ("GET", "HEAD"):
                    live, err = None, None
                    try:
                        st, raw, _ = self._proxy("/api/config")          # read-only GET
                        c = json.loads(raw.decode("utf-8"))
                        live = {"sample_interval_s": c.get("sample_interval_s"), "store_interval_s": c.get("store_interval_s")}
                    except Exception as e:  # noqa: BLE001
                        err = str(e)[:200]
                    return self._send(200, json.dumps({"ok": True, "settings": _devreg.load_settings(),
                                                       "temp_live": live, "temp_live_error": err,
                                                       "temp_locked": True,
                                                       "limits": {"sim": [_devreg.SIM_MIN, _devreg.SIM_MAX]},
                                                       "sensors": _devreg.sim_limits()}, ensure_ascii=False))
                if self.command == "PUT":
                    n = int(self.headers.get("Content-Length") or 0)
                    if n <= 0 or n > 16 * 1024:
                        return self._send(400, json.dumps({"ok": False, "error": "body must be 1 B – 16 kB"}))
                    try:
                        doc = json.loads(self.rfile.read(n).decode("utf-8"))
                        clean = _devreg.save_settings(doc)
                    except ValueError as e:
                        return self._send(400, json.dumps({"ok": False, "error": str(e) or "invalid JSON"}, ensure_ascii=False))
                    return self._send(200, json.dumps({"ok": True, "settings": clean}))
                return self._send(405, json.dumps({"ok": False, "error": "GET or PUT"}))
            if path == "/hub/status":
                if self.command not in ("GET", "HEAD"):
                    return self._send(405, json.dumps({"ok": False, "error": "read-only"}))
                reg, warn = _devreg.load()
                sched = None
                if CTL_OK:
                    try:
                        sched = ctl_sched.status()
                    except Exception:  # noqa: BLE001
                        sched = None
                sysinfo = _hubinfo.system(sched)
                devs = _hubinfo.device_status(reg, sysinfo, self._ac_brief())
                return self._send(200, json.dumps({"ok": True, "now": int(time.time()), "system": sysinfo,
                                                   "devices": devs, "sensors": _hubinfo.sensors_status(), "warning": warn}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            return self._send(500, json.dumps({"ok": False, "error": str(e)[:300]}))
        return self._send(404, json.dumps({"ok": False, "error": "not found"}))

    def _check_write_token(self):
        """Optional ROOMIOT_TOKEN write-guard (Phase 3).
        When ROOMIOT_TOKEN is unset or empty, all mutating requests proceed unchanged.
        """
        tok = os.environ.get("ROOMIOT_TOKEN") or ""
        if not tok:
            return True
        cand = ""
        auth = self.headers.get("Authorization") or ""
        if auth[:7].lower() == "bearer ":
            cand = auth[7:].strip()
        else:
            cand = (self.headers.get("X-RoomIoT-Token") or "").strip()
        if cand and hmac.compare_digest(cand, tok):
            return True
        self._send(401, json.dumps({"ok": False, "error": "unauthorized"}),
                   extra={"WWW-Authenticate": "Bearer"})
        return False

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self.send_error(405, "read-only dev proxy")
        if not self._check_write_token():
            return
        if self.path.startswith("/ctl/"):
            return self._ctl()
        if self.path.startswith(("/hub/sensors", "/hub/sensord", "/hub/drivers", "/hub/pages", "/hub/detectors", "/hub/recompute", "/hub/alerts")):
            return self._hub()
        self.send_error(405, "read-only dev proxy")

    def do_PUT(self):
        if self.path.startswith("/api/"):
            return self.send_error(405, "read-only dev proxy")
        if not self._check_write_token():
            return
        if self.path.startswith("/ctl/"):
            return self._ctl()
        if self.path.startswith("/hub/"):
            return self._hub()
        self.send_error(405, "read-only dev proxy")

    def do_DELETE(self):
        if self.path.startswith("/api/"):
            return self.send_error(405, "read-only dev proxy")
        if not self._check_write_token():
            return
        if self.path.startswith("/ctl/"):
            return self._ctl()
        if self.path.startswith(("/hub/pages/", "/hub/detectors/", "/hub/alerts/")):
            return self._hub()
        self.send_error(405, "read-only dev proxy")

    def do_PATCH(self):
        if self.path.startswith("/api/"):
            return self.send_error(405, "read-only dev proxy")
        if not self._check_write_token():
            return
        self.send_error(405, "read-only dev proxy")


class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64      # t88u: the default backlog (5) reset connections when a page opens ~20 requests at once
    address_family = socket.AF_INET6

    def server_bind(self):
        # Accept IPv6 and IPv4-mapped clients. Listening on 0.0.0.0 only
        # left the tailnet IPv6 address (fd7a:…) refusing :8081, so a
        # browser that tried AAAA first could stall 10–15 s before IPv4.
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except OSError:
            pass
        super().server_bind()

    def get_request(self):
        req, addr = super().get_request()
        try:
            req.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        return req, addr


def _up_json(path, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(UPSTREAM + path, method="GET"), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _real_latest():
    """t61u hook: latest temp/hum reading (t79u: local sensord pipeline)."""
    try:
        r = _localapi.current().get("reading") if _localapi is not None else None
        return {"ts": r.get("ts"), "temp_c": r.get("temp"), "humidity_pct": r.get("hum")} if r else None
    except Exception:  # noqa: BLE001
        return None


def _real_series(frm, to):
    """t61u hook: stored temp/hum readings as [(ts, temp, hum)] (t79u: local sensord history)."""
    try:
        return [(p[0], p[1], p[2]) for p in _localapi.history(frm, to, 5000)["points"]] if _localapi is not None else []
    except Exception:  # noqa: BLE001
        return []


if SDEFS_OK:
    _sdefs.REAL_LATEST = _real_latest
    _sdefs.REAL_SERIES = _real_series


if __name__ == "__main__":
    if CTL_OK:
        path = ctl_store.init()
        sys.stderr.write("ir-ctl db %s\n" % path)
        if os.environ.get("CTL_NOSCHED") != "1":
            ctl_sched.start()
            sys.stderr.write("ir-ctl scheduler started (interval 60s)\n")
        else:
            sys.stderr.write("ir-ctl scheduler disabled (CTL_NOSCHED=1)\n")
    else:
        sys.stderr.write("ir-ctl failed to load: %r\n" % (CTL_ERR,))
    if SDEFS_OK and os.environ.get("SENSORS_NOWARM") != "1":
        def _sensors_warm():
            try:
                made = _sdefs.migrate()
                if made:
                    sys.stderr.write("sensor definitions written: %s\n" % ", ".join(made))
                ren = _sdefs.migrate_english()
                per = _sdefs.migrate_readings()
                try:                                   # t65u: sensord pipeline (falls back cleanly if it fails)
                    import sensordapi
                    sensordapi.boot(lambda m: sys.stderr.write(m + "\n"))
                except Exception as e:  # noqa: BLE001
                    sys.stderr.write("sensord pipeline not started: %r\n" % (e,))
                if per:
                    sys.stderr.write("sensor definitions: per-reading scripts added (old copies: <id>.json.pre-t61u): %s\n" % ", ".join(per))
                if ren:
                    sys.stderr.write("sensor definitions renamed to English (old copies: <id>.json.pre-t60u): %s\n" % ", ".join(ren))
                now = int(time.time())
                tz = int(os.environ.get("SENSORS_WARM_TZ", "480"))   # owner's zone (Asia/Taipei)
                for d in _sdefs.load_all()["defs"]:
                    if d["mode"] == "simulated" and d["kind"] == "sensor":   # (real ones have no warm-up)
                        st = d["sampling"]["interval_s"]
                        _sdefs.series(d, now - 8 * 86400 - 3600, now, st, tz)
                sys.stderr.write("sensor sim cache warm (%d s)\n" % (time.time() - now))
            except Exception as e:  # noqa: BLE001
                sys.stderr.write("sensor warm failed: %r\n" % (e,))
        threading.Thread(target=_sensors_warm, daemon=True).start()
    if AC_LOCAL is not None:
        def _warm():
            # t88u: AC detection reads this server's own /api/history, so the first try (started before
            # serve_forever) used to fail with "connection refused": wait until the port answers.
            err = None
            for _ in range(20):
                try:
                    AC_LOCAL.refresh(force=True)
                    sys.stderr.write("local AC warm: %d runs\n" % len(AC_LOCAL.payload["runs"]))
                    return
                except Exception as e:  # noqa: BLE001
                    err = e
                    time.sleep(1.5)
            sys.stderr.write("local AC warm failed: %r\n" % (err,))
        threading.Thread(target=_warm, daemon=True).start()
    sys.stderr.write("devserver listening on 0.0.0.0:%s (static %s)\n" % (PORT, ROOT))
    sys.stderr.flush()
    try:
        httpd = S(("::", PORT), H)
    except OSError:
        # Some hosts cannot dual-stack-bind; fall back to IPv4-only.
        sys.stderr.write("IPv6 bind failed, falling back to 0.0.0.0:%s\n" % PORT)
        class S4(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True
            request_queue_size = 64
            def get_request(self):
                req, addr = super().get_request()
                try:
                    req.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
                return req, addr
        httpd = S4(("0.0.0.0", PORT), H)

    def _on_signal(signum, _frame):
        sys.stderr.write("received signal %d, shutting down cleanly...\n" % signum)
        sys.stderr.flush()
        _events.BUS.close_all()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    for _sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(_sig, _on_signal)
        except Exception:
            pass

    try:
        httpd.serve_forever()
    finally:
        _events.BUS.close_all()
        try:
            import sensordapi
            if getattr(sensordapi, "PIPE", None) is not None:
                n = sensordapi.PIPE.stop()
                sys.stderr.write("sensorpipe flushed %d buffered rows on exit\n" % n)
        except Exception as e:
            sys.stderr.write("sensorpipe flush on exit failed: %r\n" % (e,))
        httpd.server_close()
