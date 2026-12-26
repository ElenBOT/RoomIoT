#!/usr/bin/env python3
"""Dev-only local AC detection for the 8081 server (t44u).

Production (8080) still runs its own ac_detect v2 and is NOT touched. For the
dev UI, roomiot/server.py serves /api/ac from *this* module instead: it pulls the
readings through production's read-only GET /api/history (60 s rows, 2-day
chunks), keeps them in memory, and runs ./ac_detect.py (v3 = v2 + pull-down
evidence gate) on them. User-tuned production params (GET /api/config
ac_params.raw) are honoured; the v3-only pd_* params use their defaults.

Nothing here writes to production or opens its database.
"""
import json
import threading
import time
import urllib.request
from dataclasses import asdict, fields

import ac_detect as det

CHUNK_S = 2 * 86400
HIST_MAX = 6000
REFRESH_S = 180
OVERLAP_S = 2 * 3600


class AcLocal:
    def __init__(self, upstream, timeout=60):
        self.upstream = upstream
        self.timeout = timeout
        self.lock = threading.Lock()
        self.rows = {}          # ts -> (t, h)
        self.last_fetch = 0
        self.payload = None     # {"runs","open","through","params","at"}
        self.err = None

    def _get(self, path):
        with urllib.request.urlopen(self.upstream + path, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _params(self):
        known = {f.name for f in fields(det.ACParams)}
        raw = {}
        try:
            cfg = self._get("/api/config")
            raw = (cfg.get("ac_params") or {}).get("raw") or {}
        except Exception:
            pass
        kw = {k: v for k, v in raw.items() if k in known}
        # production stores v2 fields only; keep v3 gate at its defaults
        for k in list(kw):
            if k.startswith("pd_"):
                kw.pop(k)
        return det.ACParams(**kw)

    def _fetch(self, frm, to):
        t = frm
        n = 0
        while t < to:
            d = self._get("/api/history?from=%d&to=%d&max=%d" % (t, min(t + CHUNK_S, to), HIST_MAX))
            for r in d.get("points") or []:
                self.rows[int(r[0])] = (float(r[1]), float(r[2]))
                n += 1
            t += CHUNK_S
        return n

    def refresh(self, force=False):
        now = int(time.time())
        with self.lock:
            if (not force and self.payload
                    and now - self.payload["at"] < REFRESH_S):
                return self.payload
            try:
                if not self.rows:
                    st = self._get("/api/stats")
                    first = int(st.get("first_ts") or now - 90 * 86400)
                    self._fetch(first - first % 86400, now + 3600)
                else:
                    last = max(self.rows)
                    self._fetch(last - OVERLAP_S, now + 3600)
                params = self._params()
                rows = [(ts, v[0], v[1]) for ts, v in sorted(self.rows.items())]
                runs, open_start, _ = det.detect(rows, params)
                self.payload = {
                    "runs": [list(r) for r in runs],
                    "open": open_start,
                    "through": rows[-1][0] if rows else 0,
                    "params": params,
                    "at": now,
                }
                self.err = None
            except Exception as e:  # noqa: BLE001
                self.err = e
                if not self.payload:
                    raise
            return self.payload

    def result(self, frm, to):
        """Same JSON shape as production GET /api/ac, plus detector info."""
        p = self.refresh()
        frm, to = int(frm), int(to)
        if to <= frm:
            return {"from": frm, "to": to, "intervals": [], "on_s": 0,
                    "window_s": 0, "ratio": 0.0, "computed_through": p["through"],
                    "detector": "v3-dev"}
        clipped = []
        for s, e in p["runs"]:
            s2, e2 = max(s, frm), min(e, to)
            if e2 - s2 > 60:
                clipped.append([s2, e2])
        op = p["open"]
        if op is not None and op < to:
            if not any(s <= op <= e for s, e in clipped):
                clipped.append([max(op, frm), to])
                clipped.sort()
        on_s = sum(e - s for s, e in clipped)
        win = to - frm
        return {"from": frm, "to": to, "intervals": clipped, "on_s": on_s,
                "window_s": win, "ratio": round(on_s / win, 4) if win else 0.0,
                "computed_through": p["through"], "detector": "v3-dev",
                "params": {"raw": asdict(p["params"])}}
