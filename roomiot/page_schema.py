#!/usr/bin/env python3
"""Unified Custom Page Framework & 3-tier metric data engine (t99u).

Storage: data/pages.json (atomic write + .bak).
Metric tiers:
  - raw:      direct sensor reading stored in history.db (updates on sensor interval)
  - derived:  per-sensor derived field from sensor's derive(raw) (numeric or text)
  - computed: page-level expression across 1+ sensors, materialized in history.db
              (computed_readings / computed_text + 5m/1h/6h rollups) with staleness protection:
              max_skew = max(180 s, 2 * largest_interval), falling back to reactive query-time
              evaluation when unmaterialized.
"""
import copy
import csv
import io
import json
import math
import os
import re
import sys
import sqlite3
import db as _db
import threading
import time

import drivers
import computepy
import mathexpr
import rollups

from paths import ROOT as HERE  # project root (roomiot/paths.py)
DATA_FILE = os.path.join(HERE, "data", "pages.json")
HISTORY_DB = os.path.join(HERE, "data", "sensord", "history.db")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")  # legacy metric keys (may contain . or -)
# t113u: strict identifier rule for Metric IDs, Chart IDs and Layout IDs (Page IDs keep ID_RE, hyphens allowed)
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")

MIN_SCHEDULE_INTERVAL_S = 10
TIME_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def normalize_schedule(raw_sched, metric_key=""):
    """Validate and normalize a computed metric's update schedule.

    Supported modes:
      - {"mode": "on_change"} (default; dependency-driven)
      - {"mode": "interval", "interval_s": <int >= 10>} (aligned wall-clock grid)
      - {"mode": "daily", "times": ["HH:MM", ...]} (Asia/Taipei wall-clock times; 24:00 -> 00:00)
    """
    prefix = ("metric %r: " % metric_key) if metric_key else ""
    if raw_sched is None or raw_sched == {}:
        return {"mode": "on_change"}
    if not isinstance(raw_sched, dict):
        raise PageError(prefix + "schedule must be an object")
    mode = str(raw_sched.get("mode") or "on_change").strip().lower()
    if mode == "on_change":
        return {"mode": "on_change"}
    if mode == "interval":
        val = raw_sched.get("interval_s")
        if isinstance(val, bool) or val is None:
            raise PageError(prefix + "schedule.interval_s must be an integer >= %d" % MIN_SCHEDULE_INTERVAL_S)
        if isinstance(val, float):
            if not val.is_integer():
                raise PageError(prefix + "schedule.interval_s must be an integer >= %d" % MIN_SCHEDULE_INTERVAL_S)
            iv = int(val)
        elif isinstance(val, int):
            iv = val
        elif isinstance(val, str) and val.strip().isdigit():
            iv = int(val.strip())
        else:
            raise PageError(prefix + "schedule.interval_s must be an integer >= %d" % MIN_SCHEDULE_INTERVAL_S)
        if iv < MIN_SCHEDULE_INTERVAL_S:
            raise PageError(prefix + "schedule.interval_s must be >= %d seconds" % MIN_SCHEDULE_INTERVAL_S)
        return {"mode": "interval", "interval_s": iv}
    if mode == "daily":
        times_in = raw_sched.get("times")
        if not isinstance(times_in, (list, tuple)) or not times_in:
            raise PageError(prefix + "schedule.times must be a non-empty list of HH:MM times")
        norm = []
        for item in times_in:
            if not isinstance(item, str):
                raise PageError(prefix + "invalid daily schedule time %r (expected HH:MM)" % (item,))
            s = item.strip()
            mm = TIME_HHMM_RE.match(s)
            if not mm:
                raise PageError(prefix + "invalid daily schedule time %r (expected HH:MM)" % (item,))
            hh, mn = int(mm.group(1)), int(mm.group(2))
            if hh == 24 and mn == 0:
                hh, mn = 0, 0
            elif not (0 <= hh <= 23 and 0 <= mn <= 59):
                raise PageError(prefix + "invalid daily schedule time %r (expected 00:00..23:59 or 24:00)" % (item,))
            norm.append("%02d:%02d" % (hh, mn))
        return {"mode": "daily", "times": sorted(set(norm))}
    raise PageError(prefix + "schedule.mode must be on_change, interval, or daily")
AXIS_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")  # t115u: axis text color

_LOCK = threading.Lock()


class PageError(ValueError):
    pass


class PageConflictError(PageError):
    pass


LAYOUT_ICONS = {"cols-2", "rows-2", "single", "grid-2x2", "cols-3", "rows-3", "grid-2x3", "grid-3x2", "auto"}
AXIS_TICKS = {"left", "right", "none"}


# Per-chart type and options. Keys equal to their default are not stored, so a plain line chart
# keeps exactly its old shape. Spec: (default, choices) or (default, lo, hi).
CHART_BUCKETS = (0, 300, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400)
CHART_TEXT_MAX = 4000
_LINE_OPTS = {
    "dash": ("solid", ("solid", "dashed", "dotted", "none")),
    "width": (1.7, 0.5, 8.0),
    "marker": ("none", ("none", "circle", "square", "diamond", "triangle", "cross")),
    "marker_size": (3.0, 1.0, 10.0),
    "opacity": (1.0, 0.1, 1.0),
    "fill": (False, (False, True)),
}
CHART_TYPES = {
    "line": _LINE_OPTS,
    "bar": {
        "bucket": (0, CHART_BUCKETS),
        "agg": ("avg", ("avg", "min", "max", "last")),
        "layout": ("group", ("group", "stack", "overlap")),
        "opacity": (0.85, 0.1, 1.0),
        "zero": (True, (True, False)),
    },
    "candle": {"bucket": (0, CHART_BUCKETS)},
    "pie": {
        "agg": ("avg", ("avg", "latest", "min", "max", "time")),
        "hole": (0.0, 0.0, 0.75),
        "labels": ("both", ("both", "pct", "value")),
        "opacity": (1.0, 0.1, 1.0),
    },
    "text": {
        "size": ("m", ("s", "m", "l", "xl")),
        "align": ("left", ("left", "center", "right")),
        "hide_title": (False, (False, True)),
    },
}


def _clean_chart_opts(cid, ctype, raw, keep_defaults=False):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise PageError("chart %r: style must be an object" % cid)
    out = {}
    for k, spec in CHART_TYPES[ctype].items():
        if k not in raw or raw[k] is None or raw[k] == "":
            continue
        v, dflt = raw[k], spec[0]
        if len(spec) == 2:
            if isinstance(dflt, int) and not isinstance(dflt, bool):
                n = _clean_num(v, None)
                v = int(n) if n is not None and n == int(n) else None
            ok = type(v) is type(dflt) and v in spec[1]
            if not ok:
                raise PageError("chart %r: invalid %s %r" % (cid, k, raw[k]))
        else:
            v = _clean_num(v, None)
            if v is None or isinstance(raw[k], bool):
                raise PageError("chart %r: %s must be a number" % (cid, k))
            v = round(max(spec[1], min(spec[2], v)), 2)
        if keep_defaults or v != dflt:
            out[k] = v
    if ctype == "text":
        txt = raw.get("text") or ""
        if not isinstance(txt, str):
            raise PageError("chart %r: text must be a string" % cid)
        txt = txt.replace("\r\n", "\n")
        if len(txt) > CHART_TEXT_MAX:
            raise PageError("chart %r: text is longer than %d characters" % (cid, CHART_TEXT_MAX))
        if txt.strip():
            out["text"] = txt
        col = str(raw.get("color") or "").strip()
        if col:
            if not AXIS_COLOR_RE.match(col):
                raise PageError("chart %r: color must be '' or '#rrggbb'" % cid)
            out["color"] = col.lower()
    return out


def _chart_extras(c, cid, axes):
    """Validate type/style and return (extra keys, axes). Pie and text keep one plain axis."""
    ctype = str(c.get("type") or "line").strip().lower()
    if ctype not in CHART_TYPES:
        raise PageError("chart %r: type must be one of %s, got %r" % (cid, ", ".join(CHART_TYPES), ctype))
    style = _clean_chart_opts(cid, ctype, c.get("style"))
    out = {}
    if ctype != "line":
        out["type"] = ctype
    if style:
        out["style"] = style
    keys = []
    for ax in axes:
        keys.extend(k for k in ax["metrics"] if k not in keys)
    if ctype in ("pie", "text"):
        if ctype == "text":
            keys = []
        elif style.get("agg") == "time":
            keys = keys[:1]
        axes = [{"name": "", "ticks": "left", "y_min": None, "y_max": None, "color": "", "metrics": keys}]
    if ctype == "line" and c.get("series_style") is not None:
        ss = c.get("series_style")
        if not isinstance(ss, dict):
            raise PageError("chart %r: series_style must be an object" % cid)
        clean = {}
        for k in keys:
            if k in ss:
                # an override may restore a default that the chart-level style changed
                o = {a: b for a, b in _clean_chart_opts(cid, "line", ss[k], keep_defaults=True).items()
                     if b != style.get(a, _LINE_OPTS[a][0])}
                if o:
                    clean[k] = o
        if clean:
            out["series_style"] = clean
    return out, axes


def default_pages():
    """Default unified pages (t110u multi-axis charts + customizable N x M grid layouts)."""
    return {
        "schema_version": 2,
        "pages": [
            {
                "id": "temp-humidity",
                "title": "Temp & Humidity",
                "icon": "🌡️",
                "description": "Room temperature and relative humidity (AHT20).",
                "nav": {"visible": True, "order": 1},
                "metrics": [
                    {
                        "key": "aht20.temp", "tier": "raw", "source": "aht20.temp", "expr": "",
                        "label": "Temperature", "unit": "°C", "digits": 1, "type": "number",
                        "color": "#e0663d", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                    {
                        "key": "aht20.feels_like", "tier": "derived", "source": "aht20.feels_like", "expr": "",
                        "label": "Feels like", "unit": "°C", "digits": 1, "type": "number",
                        "color": "#0f766e", "display": False, "plot": False,
                        "user_decided_display": True, "user_decided_plot": True,
                    },
                    {
                        "key": "aht20.hum", "tier": "raw", "source": "aht20.hum", "expr": "",
                        "label": "Humidity", "unit": "%RH", "digits": 1, "type": "number",
                        "color": "#2f7fd1", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                ],
                "charts": [
                    {
                        "id": "temp", "title": "Temperature",
                        "axes": [{"name": "Temperature", "ticks": "left", "y_min": 18, "y_max": 36,
                                  "metrics": ["aht20.temp", "aht20.feels_like"]}],
                    },
                    {
                        "id": "hum", "title": "Humidity",
                        "axes": [{"name": "Humidity", "ticks": "left", "y_min": 30, "y_max": 90,
                                  "metrics": ["aht20.hum"]}],
                    },
                    {
                        "id": "merged", "title": "Temperature & Humidity",
                        "axes": [
                            {"name": "Temperature", "ticks": "left", "y_min": 18, "y_max": 36,
                             "metrics": ["aht20.temp", "aht20.feels_like"]},
                            {"name": "Humidity", "ticks": "right", "y_min": 30, "y_max": 90,
                             "metrics": ["aht20.hum"]},
                        ],
                    },
                ],
                "layouts": [
                    {"id": "lr", "name": "Side by side", "icon": "cols-2", "cols": 2, "rows": 1, "cells": ["temp", "hum"]},
                    {"id": "ud", "name": "Stacked", "icon": "rows-2", "cols": 1, "rows": 2, "cells": ["temp", "hum"]},
                    {"id": "merged", "name": "Merged", "icon": "single", "cols": 1, "rows": 1, "cells": ["merged"]},
                ],
                "default_layout": "ud",
                "detectors": ["ac_on"],
                "highlights": [],
                "plot_defaults": {"layout": "ud", "auto_y": False, "max_x_pts": 1000},
            },
            {
                "id": "air-quality",
                "title": "Air Quality",
                "icon": "🫧",
                "description": "Indoor TVOC, eCO2, and AQI (ENS160).",
                "nav": {"visible": True, "order": 2},
                "metrics": [
                    {
                        "key": "ens160.tvoc", "tier": "raw", "source": "ens160.tvoc", "expr": "",
                        "label": "TVOC", "unit": "ppb", "digits": 0, "type": "number",
                        "color": "#0f9d8e", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                    {
                        "key": "ens160.eco2", "tier": "raw", "source": "ens160.eco2", "expr": "",
                        "label": "eCO2", "unit": "ppm", "digits": 0, "type": "number",
                        "color": "#3b82c4", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                    {
                        "key": "ens160.aqi", "tier": "raw", "source": "ens160.aqi", "expr": "",
                        "label": "AQI", "unit": "", "digits": 0, "type": "number",
                        "color": "#7c5cbf", "display": True, "plot": False,
                        "user_decided_display": False, "user_decided_plot": True,
                    },
                    {
                        "key": "ens160.air_quality", "tier": "derived", "source": "ens160.air_quality", "expr": "",
                        "label": "Air quality", "unit": "", "digits": 0, "type": "text",
                        "color": "#0369a1", "display": True, "plot": False,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                ],
                "charts": [
                    {
                        "id": "tvoc", "title": "TVOC",
                        "axes": [{"name": "TVOC", "ticks": "left", "y_min": 0, "y_max": 1000,
                                  "metrics": ["ens160.tvoc", "ens160.aqi"]}],
                    },
                    {
                        "id": "eco2", "title": "eCO2",
                        "axes": [{"name": "eCO2", "ticks": "left", "y_min": 400, "y_max": 2000,
                                  "metrics": ["ens160.eco2"]}],
                    },
                    {
                        "id": "merged", "title": "TVOC & eCO2",
                        "axes": [
                            {"name": "TVOC", "ticks": "left", "y_min": 0, "y_max": 1000, "metrics": ["ens160.tvoc"]},
                            {"name": "eCO2", "ticks": "right", "y_min": 400, "y_max": 2000, "metrics": ["ens160.eco2"]},
                        ],
                    },
                ],
                "layouts": [
                    {"id": "lr", "name": "Side by side", "icon": "cols-2", "cols": 2, "rows": 1, "cells": ["tvoc", "eco2"]},
                    {"id": "ud", "name": "Stacked", "icon": "rows-2", "cols": 1, "rows": 2, "cells": ["tvoc", "eco2"]},
                    {"id": "merged", "name": "Merged", "icon": "single", "cols": 1, "rows": 1, "cells": ["merged"]},
                ],
                "default_layout": "ud",
                "detectors": [],
                "highlights": [],
                "plot_defaults": {"layout": "ud", "auto_y": False, "max_x_pts": 1000},
            },
            {
                "id": "light",
                "title": "Light",
                "icon": "💡",
                "description": "Ambient illuminance (BH1750).",
                "nav": {"visible": True, "order": 3},
                "metrics": [
                    {
                        "key": "bh1750.lux", "tier": "raw", "source": "bh1750.lux", "expr": "",
                        "label": "Illuminance", "unit": "lx", "digits": 0, "type": "number",
                        "color": "#c48a16", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                ],
                "charts": [
                    {
                        "id": "lux", "title": "Illuminance",
                        "axes": [{"name": "Illuminance", "ticks": "left", "y_min": 0, "y_max": 500,
                                  "metrics": ["bh1750.lux"]}],
                    },
                ],
                "layouts": [
                    {"id": "single", "name": "Single", "icon": "single", "cols": 1, "rows": 1, "cells": ["lux"]},
                ],
                "default_layout": "single",
                "detectors": [],
                "highlights": [],
                "plot_defaults": {"layout": "single", "auto_y": False, "max_x_pts": 1000},
            },
            {
                "id": "aht21-combo",
                "title": "AHT21 Combo",
                "icon": "🔀",
                "description": "AHT21 temperature/humidity plus live diff vs AHT20.",
                "nav": {"visible": True, "order": 4},
                "metrics": [
                    {
                        "key": "aht21.temp", "tier": "raw", "source": "aht21.temp", "expr": "",
                        "label": "AHT21 Temp", "unit": "°C", "digits": 1, "type": "number",
                        "color": "#d97706", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                    {
                        "key": "aht20.temp", "tier": "raw", "source": "aht20.temp", "expr": "",
                        "label": "AHT20 Temp", "unit": "°C", "digits": 1, "type": "number",
                        "color": "#e0663d", "display": False, "plot": True,
                        "user_decided_display": True, "user_decided_plot": False,
                    },
                    {
                        "key": "aht21.hum", "tier": "raw", "source": "aht21.hum", "expr": "",
                        "label": "AHT21 Hum", "unit": "%RH", "digits": 1, "type": "number",
                        "color": "#2f7fd1", "display": True, "plot": False,
                        "user_decided_display": False, "user_decided_plot": True,
                    },
                    {
                        "key": "aht21.feels_like", "tier": "derived", "source": "aht21.feels_like", "expr": "",
                        "label": "AHT21 Feels like", "unit": "°C", "digits": 1, "type": "number",
                        "color": "#0f766e", "display": True, "plot": False,
                        "user_decided_display": False, "user_decided_plot": True,
                    },
                    {
                        "key": "dtemp", "tier": "computed", "source": "", "expr": "aht21.temp - aht20.temp",
                        "label": "Temp diff vs AHT20", "unit": "°C", "digits": 1, "type": "number",
                        "color": "#c2410c", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                    {
                        "key": "dhum", "tier": "computed", "source": "", "expr": "aht21.hum - aht20.hum",
                        "label": "Hum diff vs AHT20", "unit": "%RH", "digits": 1, "type": "number",
                        "color": "#7c3aed", "display": True, "plot": True,
                        "user_decided_display": False, "user_decided_plot": False,
                    },
                ],
                "charts": [
                    {
                        "id": "combo-temp", "title": "Temperature & Humidity",
                        "axes": [
                            {"name": "Temperature", "ticks": "left", "y_min": 18, "y_max": 45,
                             "metrics": ["aht21.temp", "aht20.temp", "aht21.feels_like"]},
                            {"name": "Humidity", "ticks": "right", "y_min": 30, "y_max": 90,
                             "metrics": ["aht21.hum"]},
                        ],
                    },
                    {
                        "id": "combo-diff", "title": "Difference (AHT21 - AHT20)",
                        "axes": [
                            {"name": "Temp diff", "ticks": "left", "y_min": -10, "y_max": 10, "metrics": ["dtemp"]},
                            {"name": "Hum diff", "ticks": "right", "y_min": -25, "y_max": 25, "metrics": ["dhum"]},
                        ],
                    },
                ],
                "layouts": [
                    {"id": "lr", "name": "Side by side", "icon": "cols-2", "cols": 2, "rows": 1, "cells": ["combo-temp", "combo-diff"]},
                    {"id": "ud", "name": "Stacked", "icon": "rows-2", "cols": 1, "rows": 2, "cells": ["combo-temp", "combo-diff"]},
                ],
                "default_layout": "lr",
                "detectors": [],
                "highlights": [],
                "plot_defaults": {"layout": "lr", "auto_y": True, "max_x_pts": 1000},
            },
        ],
    }


def _clean_num(v, default=None):
    if v is None or v == "":
        return default
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


_CHART_TITLE_UNIT_RE = re.compile(r"^(.+?)\s*\(([^()]{1,20})\)\s*$")


def _split_chart_title_unit(title, unit=None):
    t = str(title or "").strip()
    u = str(unit).strip() if unit is not None else ""
    if not u and t:
        m = _CHART_TITLE_UNIT_RE.match(t)
        if m:
            t = m.group(1).strip()
            u = m.group(2).strip()
    return t[:80], u[:24]


def _default_layouts_for_charts(charts):
    ids = [c["id"] for c in charts]
    if not ids:
        return []
    if len(ids) == 1:
        return [{"id": "single", "name": "Single", "icon": "single", "cols": 1, "rows": 1, "cells": [ids[0]]}]
    if len(ids) == 2:
        return [
            {"id": "lr", "name": "Side by side", "icon": "cols-2", "cols": 2, "rows": 1, "cells": [ids[0], ids[1]]},
            {"id": "ud", "name": "Stacked", "icon": "rows-2", "cols": 1, "rows": 2, "cells": [ids[0], ids[1]]},
        ]
    rows_ud = min(4, len(ids))
    rows_grid = min(4, (len(ids) + 1) // 2)
    grid_cells = (ids[: 2 * rows_grid] + [""] * (2 * rows_grid))[: 2 * rows_grid]
    return [
        {"id": "ud", "name": "Stacked", "icon": "auto", "cols": 1, "rows": rows_ud, "cells": ids[:rows_ud]},
        {"id": "grid", "name": "Grid", "icon": "grid-2x2" if rows_grid == 2 else "auto", "cols": 2, "rows": rows_grid, "cells": grid_cells},
    ]


def _sanitize_ident(text, fallback="id"):
    s = re.sub(r"[^A-Za-z0-9_]+", "_", str(text or "")).strip("_")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = "_" + s
    return s


def migrate_identifiers(raw):
    """t113u: rename legacy dotted / hyphenated metric keys and chart ids to strict identifiers.

    Metric: short field name from its source (aht20.temp -> temp); if that short name is
    claimed by more than one metric, use <sensor>_<field> (aht20_temp); then _2, _3 ...
    Chart: '-' and other characters become '_' (combo-temp -> combo_temp).
    Returns a new dict; references in axes[].metrics[], legacy chart_id and layout cells follow.
    """
    import copy
    if not isinstance(raw, dict):
        return raw
    p = copy.deepcopy(raw)
    metrics = p.get("metrics") if isinstance(p.get("metrics"), list) else []
    charts = p.get("charts") if isinstance(p.get("charts"), list) else []
    layouts = p.get("layouts") if isinstance(p.get("layouts"), list) else []

    # ---- metric ids
    mlist = [m for m in metrics if isinstance(m, dict)]
    taken = {str(m.get("key") or "").strip() for m in mlist if IDENT_RE.match(str(m.get("key") or "").strip())}
    todo = [m for m in mlist if str(m.get("key") or "").strip() and not IDENT_RE.match(str(m.get("key") or "").strip())
            and KEY_RE.match(str(m.get("key") or "").strip())]
    short_count = {}
    cand = {}
    for m in todo:
        key = str(m.get("key") or "").strip()
        src = str(m.get("source") or "").strip() or key
        if "." in src:
            sensor, field = src.split(".", 1)
        else:
            sensor, field = "", src
        short = _sanitize_ident(field, "metric")
        full = _sanitize_ident((sensor + "_" + field) if sensor else field, "metric")
        cand[id(m)] = (short, full)
        short_count[short] = short_count.get(short, 0) + 1
    rename = {}
    for m in todo:
        key = str(m.get("key") or "").strip()
        short, full = cand[id(m)]
        pick = short if (short_count[short] == 1 and short not in taken) else full
        base = pick
        n = 2
        while pick in taken:
            pick = "%s_%d" % (base, n)
            n += 1
        taken.add(pick)
        rename[key] = pick
        m["key"] = pick
    if rename:
        for m in mlist:
            if str(m.get("chart_id") or "") and not m.get("source") and m.get("tier") != "computed":
                pass
        for c in charts:
            if isinstance(c, dict) and isinstance(c.get("series_style"), dict):
                c["series_style"] = {rename.get(str(k), k): v for k, v in c["series_style"].items()}
            if isinstance(c, dict) and isinstance(c.get("axes"), list):
                for ax in c["axes"]:
                    if isinstance(ax, dict) and isinstance(ax.get("metrics"), list):
                        ax["metrics"] = [rename.get(str(k), k) for k in ax["metrics"]]

    # ---- chart ids
    cmap = {}
    ctaken = set()
    clist = [c for c in charts if isinstance(c, dict)]
    for c in clist:
        cid = str(c.get("id") or "").strip()
        if cid and IDENT_RE.match(cid):
            ctaken.add(cid)
    for c in clist:
        cid = str(c.get("id") or "").strip()
        if not cid or IDENT_RE.match(cid) or not ID_RE.match(cid.lower()) or not re.search(r"[^A-Za-z0-9_]", cid):
            continue
        base = _sanitize_ident(cid, "chart")
        pick, n = base, 2
        while pick in ctaken:
            pick = "%s_%d" % (base, n)
            n += 1
        ctaken.add(pick)
        cmap[cid] = pick
        cmap.setdefault(cid.lower(), pick)
        c["id"] = pick
    if cmap:
        for m in mlist:
            lc = str(m.get("chart_id") or "").strip()
            if lc and lc in cmap:
                m["chart_id"] = cmap[lc]
            elif lc and lc.lower() in cmap:
                m["chart_id"] = cmap[lc.lower()]
        for ly in layouts:
            if isinstance(ly, dict) and isinstance(ly.get("cells"), list):
                ly["cells"] = [cmap.get(str(x), cmap.get(str(x).lower(), x)) if x else x for x in ly["cells"]]

    # ---- layout ids
    ltaken = set()
    llist = [ly for ly in layouts if isinstance(ly, dict)]
    for ly in llist:
        lid = str(ly.get("id") or "").strip()
        if lid and IDENT_RE.match(lid):
            ltaken.add(lid)
    lmap = {}
    for ly in llist:
        lid = str(ly.get("id") or "").strip()
        if not lid or IDENT_RE.match(lid) or not ID_RE.match(lid.lower()) or not re.search(r"[^A-Za-z0-9_]", lid):
            continue
        base = _sanitize_ident(lid, "layout")
        pick, n = base, 2
        while pick in ltaken:
            pick = "%s_%d" % (base, n)
            n += 1
        ltaken.add(pick)
        lmap[lid] = pick
        ly["id"] = pick
    dl = str(p.get("default_layout") or "").strip()
    if dl in lmap:
        p["default_layout"] = lmap[dl]
    pd = p.get("plot_defaults")
    if isinstance(pd, dict) and str(pd.get("layout") or "") in lmap:
        pd["layout"] = lmap[str(pd.get("layout"))]
    if rename or cmap or lmap:
        p["_id_migration"] = {"metrics": rename, "charts": {k: v for k, v in cmap.items()}, "layouts": lmap}
    return p


def validate_page(raw):
    raw = migrate_identifiers(raw)
    _mig = raw.pop("_id_migration", None) if isinstance(raw, dict) else None
    if not isinstance(raw, dict):
        raise PageError("page must be an object")
    pid = str(raw.get("id") or "").strip().lower()
    if not ID_RE.match(pid):
        raise PageError("invalid page id %r (use lowercase letters, digits, _ or -)" % (pid,))
    title = str(raw.get("title") or "").strip()
    if not title or len(title) > 80:
        raise PageError("page title must be 1-80 characters")
    icon = str(raw.get("icon") or "📊").strip()[:8]
    desc = str(raw.get("description") or "").strip()[:240]

    nav_in = raw.get("nav") if isinstance(raw.get("nav"), dict) else {}
    nav = {
        "visible": bool(nav_in.get("visible", True)),
        "order": int(nav_in.get("order", 10)) if str(nav_in.get("order", 10)).lstrip("-").isdigit() else 10,
    }

    # --- 1. Metrics (3 tiers: raw, derived, computed) ---
    # Validated BEFORE charts so charts' axes[] can reference metric keys.
    metrics_in = raw.get("metrics")
    if not isinstance(metrics_in, list):
        metrics_in = []
    metrics = []
    seen_keys = set()
    legacy_chart_map = {}  # legacy metric chart_id -> list of metric keys
    computed_keys = {
        str(m.get("key") or "").strip()
        for m in metrics_in
        if isinstance(m, dict) and str(m.get("tier") or "").strip().lower() == "computed"
    }
    try:
        allowed_sensor_refs = {c["key"] for c in metric_catalog()}
    except Exception:
        allowed_sensor_refs = None

    for i, m in enumerate(metrics_in):
        if not isinstance(m, dict):
            raise PageError("metric #%d must be an object" % (i + 1))
        key = str(m.get("key") or "").strip()
        if not IDENT_RE.match(key):
            raise PageError("invalid Metric ID %r (letters, digits and _ only; cannot start with a digit)" % (key,))
        if key in seen_keys:
            raise PageError("duplicate Metric ID %r" % (key,))
        seen_keys.add(key)

        tier = str(m.get("tier") or "raw").strip().lower()
        if tier not in ("raw", "derived", "computed"):
            raise PageError("metric %r: tier must be raw, derived, or computed" % key)

        source = str(m.get("source") or "").strip()
        expr = str(m.get("expr") or "").strip()
        if tier in ("raw", "derived"):
            if not source:
                source = key
            if "." not in source:
                raise PageError("metric %r: %s source must be '<sensor_id>.<field>'" % (key, tier))
        else:
            if not expr:
                raise PageError("computed metric %r requires an expression" % key)
            try:
                computepy.validate_expr(
                    expr,
                    allowed_refs=allowed_sensor_refs or None,
                    computed_keys=computed_keys,
                )
            except Exception as e:
                raise PageError("computed metric %r expression error: %s" % (key, e))

        unit_clean = str(m.get("unit") if m.get("unit") is not None else "").strip()[:16]
        mtype = str(m.get("type") or "number").strip().lower()
        if unit_clean.lower() == "bool":
            unit_clean = "bool"
            mtype = "bool"
        elif mtype not in ("number", "text", "bool"):
            mtype = "number"
        if mtype == "bool" and not unit_clean:
            unit_clean = "bool"

        display = bool(m.get("display", True))
        plot = bool(m.get("plot", mtype == "number"))
        ud_display = False if display else bool(m.get("user_decided_display", False))
        ud_plot = False if plot else bool(m.get("user_decided_plot", False))
        if mtype in ("text", "bool"):
            plot = False
            ud_plot = False

        leg_cid = str(m.get("chart_id") or "").strip().lower()
        if leg_cid and mtype == "number":
            legacy_chart_map.setdefault(leg_cid, []).append(key)

        color = str(m.get("color") or "#0e7490").strip()
        if not COLOR_RE.match(color):
            color = "#0e7490"
        digits = int(m.get("digits", 1)) if str(m.get("digits", 1)).isdigit() else 1
        digits = max(0, min(6, digits))

        sched = normalize_schedule(m.get("schedule"), metric_key=key) if tier == "computed" else None
        m_out = {
            "key": key,
            "tier": tier,
            "source": source if tier != "computed" else "",
            "expr": expr if tier == "computed" else "",
            "label": str(m.get("label") or key).strip()[:64],
            "unit": unit_clean,
            "digits": digits,
            "type": mtype,
            "color": color,
            "display": display,
            "plot": plot,
            "user_decided_display": ud_display,
            "user_decided_plot": ud_plot,
        }
        if tier == "computed":
            m_out["schedule"] = sched
        metrics.append(m_out)

    # t171u: computed metrics may reference computed metrics of the same dashboard; reject cycles
    _ckeys = {m["key"] for m in metrics if m["tier"] == "computed"}
    _deps = {}
    for m in metrics:
        if m["tier"] == "computed":
            _deps[m["key"]] = [r for r in computepy.expr_refs(m["expr"]) if "." not in r and r in _ckeys]
    _state = {}
    def _visit(k, stack):
        _state[k] = 1
        stack.append(k)
        for d in _deps.get(k, []):
            if _state.get(d) == 1:
                cyc = stack[stack.index(d):] + [d]
                raise PageError("computed metrics form a cycle: " + " -> ".join(cyc))
            if _state.get(d) != 2:
                _visit(d, stack)
        stack.pop()
        _state[k] = 2
    for k in _deps:
        if _state.get(k) != 2:
            _visit(k, [])

    # --- 2. Charts (t110u multi-axis schema + legacy migration) ---
    charts_in = raw.get("charts")
    if not isinstance(charts_in, list):
        charts_in = []
    charts = []
    seen_charts = set()
    for i, c in enumerate(charts_in):
        if not isinstance(c, dict):
            raise PageError("chart #%d must be an object" % (i + 1))
        ctitle, cunit = _split_chart_title_unit(c.get("title") or ("Chart %d" % (i + 1)), c.get("unit"))
        if str(c.get("type") or "").strip().lower() in ("pie", "text"):
            ctitle = str(c.get("title") or ("Chart %d" % (i + 1))).strip()[:80]
        if not ctitle:
            ctitle = "Chart %d" % (i + 1)
        raw_cid = str(c.get("id") or "").strip()
        if not raw_cid:
            raw_cid = _sanitize_ident(ctitle, "chart%d" % (i + 1))
            base_cid, n_cid = raw_cid, 2
            while raw_cid in seen_charts:
                raw_cid = "%s_%d" % (base_cid, n_cid)
                n_cid += 1
        if not IDENT_RE.match(raw_cid):
            raise PageError("chart #%d: invalid Chart ID %r (letters, digits and _ only; cannot start with a digit)" % (i + 1, raw_cid))
        cid = raw_cid
        if cid in seen_charts:
            raise PageError("duplicate chart id %r" % cid)
        seen_charts.add(cid)

        axes_in = c.get("axes")
        axes = []
        if isinstance(axes_in, list):
            for ai, ax in enumerate(axes_in):
                if not isinstance(ax, dict):
                    raise PageError("chart %r axis #%d must be an object" % (cid, ai + 1))
                aname = str(ax.get("name") or "").strip()[:64]
                aticks = str(ax.get("ticks") or "left").strip().lower()
                if aticks not in AXIS_TICKS:
                    raise PageError(f"axis ticks must be one of {sorted(AXIS_TICKS)}, got {aticks!r}")
                aymin = _clean_num(ax.get("y_min"), None)
                aymax = _clean_num(ax.get("y_max"), None)
                if aymin is not None and aymax is not None and aymin >= aymax:
                    raise PageError("chart %r axis #%d: y_min must be smaller than y_max" % (cid, ai + 1))
                amets_in = ax.get("metrics") if isinstance(ax.get("metrics"), list) else []
                amets = []
                for mk in amets_in:
                    mks = str(mk or "").strip()
                    if mks and mks in seen_keys and mks not in amets:
                        amets.append(mks)
                # t115u: optional axis text color ("" = default theme color, or "#rrggbb")
                acolor_raw = ax.get("color")
                acolor = "" if acolor_raw is None else str(acolor_raw).strip()
                if acolor and not AXIS_COLOR_RE.match(acolor):
                    raise PageError("chart %r axis #%d: color must be '' or '#rrggbb', got %r" % (cid, ai + 1, acolor))
                axes.append({
                    "name": aname,
                    "ticks": aticks,
                    "y_min": aymin,
                    "y_max": aymax,
                    "color": acolor.lower(),
                    "metrics": amets,
                })
        else:
            # Legacy migration: build 1 left axis from chart y_min/y_max + metrics with chart_id == cid
            lymin = _clean_num(c.get("y_min"), None)
            lymax = _clean_num(c.get("y_max"), None)
            if lymin is not None and lymax is not None and lymin >= lymax:
                lymin, lymax = None, None
            axes.append({
                "name": ctitle,
                "ticks": "left",
                "y_min": lymin,
                "y_max": lymax,
                "color": "",
                "metrics": list(legacy_chart_map.get(cid, [])),
            })

        if not axes:
            axes.append({"name": ctitle, "ticks": "left", "y_min": None, "y_max": None, "color": "", "metrics": []})

        extras, axes = _chart_extras(c, cid, axes)
        charts.append({
            "id": cid,
            "title": ctitle,
            "axes": axes,
            **extras,
        })

    # --- 3. Layouts (t110u customizable N x M grid layouts) ---
    layouts_in = raw.get("layouts")
    layouts = []
    seen_layouts = set()
    seen_shapes = {}                                  # t136u: (cols, rows) -> (position, layout name)
    if isinstance(layouts_in, list) and layouts_in:
        for li, ly in enumerate(layouts_in):
            if not isinstance(ly, dict):
                raise PageError("layout #%d must be an object" % (li + 1))
            lid = str(ly.get("id") or ("layout%d" % (li + 1))).strip()
            if not IDENT_RE.match(lid):
                raise PageError("layout #%d: invalid Layout ID %r (letters, digits and _ only; cannot start with a digit)" % (li + 1, lid))
            if lid in seen_layouts:
                raise PageError("duplicate layout id %r" % lid)
            seen_layouts.add(lid)
            lname = str(ly.get("name") or lid).strip()[:40] or lid
            licon = str(ly.get("icon") or "auto").strip().lower()
            if licon not in LAYOUT_ICONS:
                licon = "auto"
            try:
                cols = int(ly.get("cols", 1))
            except (TypeError, ValueError):
                cols = 1
            try:
                rows = int(ly.get("rows", 1))
            except (TypeError, ValueError):
                rows = 1
            cols = max(1, min(4, cols))
            rows = max(1, min(4, rows))
            need = cols * rows
            cells_in = ly.get("cells") if isinstance(ly.get("cells"), list) else []
            cells = []
            for ci in range(need):
                cv = str(cells_in[ci] or "").strip() if ci < len(cells_in) else ""
                if cv and cv not in seen_charts:
                    raise PageError("layout %r references unknown chart id %r" % (lid, cv))
                cells.append(cv)
            shape = (cols, rows)
            if shape in seen_shapes:
                raise PageError("duplicate layout size %d x %d: layout #%d %r and layout #%d %r; each cols x rows combination is allowed once"
                                % (cols, rows, seen_shapes[shape][0], seen_shapes[shape][1], li + 1, lname))
            seen_shapes[shape] = (li + 1, lname)
            layouts.append({
                "id": lid,
                "name": lname,
                "icon": licon,
                "cols": cols,
                "rows": rows,
                "cells": cells,
            })
    else:
        layouts = _default_layouts_for_charts(charts)
        seen_layouts = {ly["id"] for ly in layouts}

    def_lay = str(raw.get("default_layout") or "").strip().lower()
    if def_lay not in seen_layouts:
        if "ud" in seen_layouts:
            def_lay = "ud"
        elif layouts:
            def_lay = layouts[0]["id"]
        else:
            def_lay = ""

    dets_in = raw.get("detectors") if isinstance(raw.get("detectors"), list) else []
    detectors = []
    for d in dets_in:
        ds = str(d).strip().lower()
        if ID_RE.match(ds) and ds not in detectors:
            detectors.append(ds)

    hl_in = raw.get("highlights") if isinstance(raw.get("highlights"), list) else []
    highlights = []
    for h in hl_in:
        if not isinstance(h, dict):
            continue
        mkey = str(h.get("metric") or "").strip()
        op = str(h.get("op") or ">").strip()
        if not mkey or op not in (">", ">=", "<", "<=", "between"):
            continue
        v1 = _clean_num(h.get("value"), None)
        v2 = _clean_num(h.get("value2"), None)
        if v1 is None:
            continue
        highlights.append({
            "metric": mkey,
            "op": op,
            "value": v1,
            "value2": v2,
            "color": str(h.get("color") or "rgba(239, 68, 68, 0.16)"),
            "label": str(h.get("label") or "")[:64],
        })

    pd_in = raw.get("plot_defaults") if isinstance(raw.get("plot_defaults"), dict) else {}
    lay = str(pd_in.get("layout") or def_lay or "ud")
    max_x = int(pd_in.get("max_x_pts", 1000)) if str(pd_in.get("max_x_pts", 1000)).isdigit() else 1000
    max_x = max(50, min(6000, max_x))

    return {
        "id": pid,
        "title": title,
        "icon": icon,
        "description": desc,
        "nav": nav,
        "metrics": metrics,
        "charts": charts,
        "layouts": layouts,
        "default_layout": def_lay,
        "detectors": detectors,
        "highlights": highlights,
        "plot_defaults": {
            "layout": lay,
            "auto_y": bool(pd_in.get("auto_y", False)),
            "max_x_pts": max_x,
        },
    }


def _rewrite_expr(expr):
    """Replace dotted sensor refs like aht21.temp with safe identifiers __r0, __r1 for mathexpr."""
    refs = []
    ref_map = {}

    def repl(m):
        tok = m.group(0)
        if tok not in ref_map:
            ident = "v%d" % len(refs)
            ref_map[tok] = ident
            refs.append(tok)
        return ref_map[tok]

    # Match <sensor>.<field> but not float literals (e.g. 1.5)
    norm = re.sub(r"\b[A-Za-z_][A-Za-z0-9_-]*\.[A-Za-z_][A-Za-z0-9_]*\b", repl, expr)
    return norm, {v: k for k, v in ref_map.items()}


def _resolve_data_file(filepath=None):
    if filepath is not None:
        return filepath
    _pm = sys.modules.get("pages")
    if _pm is not None and hasattr(_pm, "DATA_FILE"):
        return _pm.DATA_FILE
    return DATA_FILE


def load_all(filepath=None):
    path = _resolve_data_file(filepath)
    with _LOCK:
        if not os.path.isfile(path):
            doc = default_pages()
            _write_unlocked(doc, path)
            return doc["pages"]
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        pages = doc.get("pages") if isinstance(doc, dict) else []
        return [validate_page(p) for p in pages]


def _write_unlocked(doc, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isfile(path):
        try:
            with open(path, "rb") as src, open(path + ".bak", "wb") as dst:
                dst.write(src.read())
        except OSError:
            pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def save_all(pages_list, filepath=None):
    path = _resolve_data_file(filepath)
    clean = []
    seen = set()
    for p in pages_list:
        cp = validate_page(p)
        if cp["id"] in seen:
            raise PageError("duplicate page id %r" % cp["id"])
        seen.add(cp["id"])
        clean.append(cp)
    clean.sort(key=lambda x: (x["nav"]["order"], x["id"]))
    with _LOCK:
        _write_unlocked({"schema_version": 2, "pages": clean}, path)
    return clean


def get_page(pid, filepath=None):
    for p in load_all(filepath):
        if p["id"] == pid:
            return p
    return None


def upsert_page(raw, filepath=None, create_only=False):
    cp = validate_page(raw)
    pages = load_all(filepath)
    idx = next((i for i, p in enumerate(pages) if p["id"] == cp["id"]), None)
    if create_only and idx is not None:
        raise PageConflictError("page %r already exists" % cp["id"])
    if idx is None:
        pages.append(cp)
    else:
        pages[idx] = cp
    save_all(pages, filepath)
    return cp


def rename_and_upsert_page(old_id, raw, filepath=None):
    cp = validate_page(raw)
    new_id = cp["id"]
    if new_id == old_id:
        return upsert_page(cp, filepath=filepath, create_only=False)
    pages = load_all(filepath)
    old_idx = next((i for i, p in enumerate(pages) if p["id"] == old_id), None)
    if old_idx is None:
        raise PageError("page %r not found" % old_id)
    if any(p["id"] == new_id for p in pages):
        raise PageConflictError("page %r already exists" % new_id)
    pages[old_idx] = cp
    save_all(pages, filepath)
    return cp


def delete_page(pid, filepath=None):
    pages = load_all(filepath)
    kept = [p for p in pages if p["id"] != pid]
    if len(kept) == len(pages):
        raise PageError("page %r not found" % pid)
    save_all(kept, filepath)
    return True



def set_pages_nav(items, filepath=None):
    """t131u: Overview page list. items = [{id, visible?, order?}, ...] in the wanted order is NOT
    assumed; each item sets that page's nav.visible / nav.order. Pages not listed keep theirs.
    Only nav changes; everything else on the page is untouched. Returns the saved pages."""
    if not isinstance(items, list):
        raise PageError("pages must be a list")
    allp = load_all(filepath)
    by_id = {p["id"]: p for p in allp}
    seen = set()
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            raise PageError("each entry needs an id")
        pid = it["id"]
        if pid not in by_id:
            raise PageError("page %r not found" % pid)
        if pid in seen:
            raise PageError("duplicate page id %r" % pid)
        seen.add(pid)
        nav = by_id[pid].setdefault("nav", {"visible": True, "order": 10})
        if "visible" in it:
            if not isinstance(it["visible"], bool):
                raise PageError("visible must be true or false")
            nav["visible"] = it["visible"]
        if "order" in it:
            o = it["order"]
            if isinstance(o, bool) or not isinstance(o, (int, float)) or int(o) != o:
                raise PageError("order must be a whole number")
            nav["order"] = int(o)
    return save_all(allp, filepath)


