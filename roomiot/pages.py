#!/usr/bin/env python3
"""Unified Custom Page Framework & 3-tier metric data engine (t99u).

Storage: data/pages.json (atomic write + .bak).
Metric tiers:
  - raw:      direct sensor reading stored in history.db (updates on sensor interval)
  - derived:  per-sensor derived field from sensor's derive(raw) (numeric or text)
  - computed: page-level expression across 1+ sensors, evaluated reactively at query time
              whenever ANY referenced sensor updates, with staleness protection:
              max_skew = max(180 s, 2 * largest_interval). Never stored in history.db.
"""
import copy
import csv
import io
import json
import math
import os
import re
import sqlite3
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
AXIS_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")  # t115u: axis text color

_LOCK = threading.Lock()


class PageError(ValueError):
    pass


class PageConflictError(PageError):
    pass


LAYOUT_ICONS = {"cols-2", "rows-2", "single", "grid-2x2", "cols-3", "rows-3", "grid-2x3", "grid-3x2", "auto"}
AXIS_TICKS = {"left", "right", "none"}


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

        metrics.append({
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
        })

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

        charts.append({
            "id": cid,
            "title": ctitle,
            "axes": axes,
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


def load_all(filepath=None):
    path = filepath or DATA_FILE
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
    path = filepath or DATA_FILE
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


def metric_catalog():
    """All available raw and derived sensor fields from active drivers."""
    out = []
    for d in drivers.effective_all():
        sid = d["id"]
        sname = d.get("name") or sid
        interval = (d.get("sampling") or {}).get("interval_s", 60)
        for r in d.get("readings") or []:
            out.append({
                "key": "%s.%s" % (sid, r["key"]),
                "sensor_id": sid,
                "sensor_name": sname,
                "interval_s": interval,
                "tier": "raw",
                "source": "%s.%s" % (sid, r["key"]),
                "label": r.get("label") or r["key"],
                "unit": r.get("unit") or "",
                "digits": r.get("digits", 1),
                "type": "number",
                "color": r.get("color") or "#0e7490",
            })
        for r in d.get("derived") or []:
            out.append({
                "key": "%s.%s" % (sid, r["key"]),
                "sensor_id": sid,
                "sensor_name": sname,
                "interval_s": interval,
                "tier": "derived",
                "source": "%s.%s" % (sid, r["key"]),
                "label": r.get("label") or r["key"],
                "unit": r.get("unit") or "",
                "digits": r.get("digits", 1),
                "type": r.get("type") or "number",
                "color": r.get("color") or "#0f766e",
            })
    return out


def _downsample(pts, max_pts):
    return rollups._downsample_raw_avg_band(pts, max_pts)


def _sensor_intervals():
    res = {}
    try:
        for d in drivers.effective_all():
            res[d["id"]] = int((d.get("sampling") or {}).get("interval_s") or 60)
    except Exception:
        pass
    return res


def _query_ref_series_table(conn, ref, frm, to, table, col):
    try:
        cur = conn.execute(
            "SELECT ts, %s FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % (col, table),
            (ref, int(frm), int(to)),
        )
        return [[int(r[0]), r[1]] for r in cur.fetchall()]
    except sqlite3.OperationalError:
        return []


def _query_ref_series(conn, ref, frm, to, is_text=False):
    table = "readings_text" if is_text else "readings"
    col = "text" if is_text else "value"
    try:
        cur = conn.execute(
            "SELECT ts, %s FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % (col, table),
            (ref, int(frm), int(to)),
        )
        return [[int(r[0]), r[1]] for r in cur.fetchall()]
    except sqlite3.OperationalError:
        return []


def _query_ref_latest(conn, ref, is_text=False):
    table = "readings_text" if is_text else "readings"
    col = "text" if is_text else "value"
    try:
        row = conn.execute(
            "SELECT ts, %s FROM %s WHERE ref = ? ORDER BY ts DESC LIMIT 1" % (col, table),
            (ref,),
        ).fetchone()
        if row:
            return {"ts": int(row[0]), "value": row[1], "type": "text" if is_text else "number"}
    except sqlite3.OperationalError:
        pass
    return None


def compute_reactive_series(expr, ref_series_map, intervals_map, history_loader=None, page_id=None, rle_refs=None):
    """Evaluate a cross-sensor computed metric reactively with staleness protection.

    Supports both Python def compute(sensors): functions and legacy math expressions.
    Whenever ANY referenced sensor has a sample at timestamp t, compute expr(t)
    using the latest sample <= t from each referenced sensor, ONLY IF:
      - every continuous (non-RLE) referenced sensor has a sample <= t with (t - ts_i) <= max_skew, AND
      - max(ts_i) - min(ts_i) <= max_skew across continuous refs
    where max_skew = max(180, 2 * largest_sampling_interval).
    RLE text references hold their latest state indefinitely across quiet spans.
    """
    is_py = computepy.is_python_compute(expr)
    if is_py:
        py_fn, refs = computepy.compile_compute(expr)
        ident_to_ref = None
        compiled = None
    else:
        norm_expr, ident_to_ref = _rewrite_expr(expr)
        compiled = mathexpr.compile_expr(norm_expr)
        refs = list(ident_to_ref.values())
        py_fn = None
    if not refs:
        return []

    ref_intervals = [int(intervals_map.get(r.split(".", 1)[0], 60)) for r in refs]
    max_skew = max(180, 2 * max(ref_intervals))

    clean_series = {}
    all_ts = set()
    for r in refs:
        pts = [p for p in (ref_series_map.get(r) or []) if p[1] is not None]
        pts.sort(key=lambda x: x[0])
        clean_series[r] = pts
        for p in pts:
            all_ts.add(p[0])

    if not all_ts:
        return []

    rle_set = set(rle_refs or ())
    sorted_ts = sorted(all_ts)
    ptrs = {r: 0 for r in refs}
    last_pt = {r: None for r in refs}
    out = []

    for t in sorted_ts:
        for r in refs:
            pts = clean_series[r]
            idx = ptrs[r]
            while idx < len(pts) and pts[idx][0] <= t:
                last_pt[r] = pts[idx]
                idx += 1
            ptrs[r] = idx

        ts_list = []
        vals = {}
        ok = True
        if is_py:
            for r in refs:
                lp = last_pt[r]
                if lp is None:
                    ok = False
                    break
                is_rle = (r in rle_set) or isinstance(lp[1], str)
                if not is_rle:
                    if (t - lp[0]) > max_skew:
                        ok = False
                        break
                    ts_list.append(lp[0])
                vals[r] = lp[1]
        else:
            for ident, r in ident_to_ref.items():
                lp = last_pt[r]
                if lp is None or (t - lp[0]) > max_skew:
                    ok = False
                    break
                ts_list.append(lp[0])
                vals[ident] = float(lp[1])
        if not ok:
            continue
        if ts_list and (max(ts_list) - min(ts_list)) > max_skew:
            continue
        try:
            if is_py:
                with computepy.history_scope(t, history_loader or computepy.map_history_loader(ref_series_map, page_id), page_id):
                    v = py_fn(vals)
            else:
                v = compiled.eval(vals)
            if v is None:
                continue
            if isinstance(v, bool):
                out.append([t, v])
            elif isinstance(v, (int, float)):
                if math.isfinite(v):
                    out.append([t, float(v)])
            elif isinstance(v, str):
                out.append([t, v])
        except Exception:
            continue

    return out


def _query_computed_latest(conn, cref, is_bool=False):
    try:
        row = conn.execute(
            "SELECT ts, value FROM computed_readings WHERE ref = ? ORDER BY ts DESC LIMIT 1",
            (cref,),
        ).fetchone()
        if row:
            v = bool(row[1] >= 0.5) if is_bool else float(row[1])
            return {"ts": int(row[0]), "value": v, "type": "bool" if is_bool else "number"}
    except sqlite3.OperationalError:
        pass
    try:
        row = conn.execute(
            "SELECT ts, text FROM computed_text WHERE ref = ? ORDER BY ts DESC LIMIT 1",
            (cref,),
        ).fetchone()
        if row:
            return {"ts": int(row[0]), "value": row[1], "type": "text"}
    except sqlite3.OperationalError:
        pass
    return None


def query_page_data(page, frm=None, to=None, max_pts=1000, db_path=None, downsample=True):
    dbp = db_path or HISTORY_DB
    now = int(time.time())
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts
    max_pts = max(50, min(6000, int(max_pts or 1000)))

    intervals = _sensor_intervals()
    series_out = {}
    latest = {}
    stats = {}
    tiers_used = {}
    linked_sids = set()

    needed_num_refs = set()
    needed_txt_refs = set()
    computed_metrics = []
    comp_refs = []
    cat_types = None
    for m in page.get("metrics") or []:
        if m["tier"] in ("raw", "derived"):
            src = m["source"]
            linked_sids.add(src.split(".", 1)[0])
            if m.get("type") == "text":
                needed_txt_refs.add(src)
            else:
                needed_num_refs.add(src)
        elif m["tier"] == "computed":
            if cat_types is None:
                cat_types = {c["key"]: c.get("type", "number") for c in metric_catalog()}
            computed_metrics.append(m)
            comp_refs.append(rollups.computed_ref(page["id"], m["key"]))
            for r in computepy.expr_refs(m["expr"]):
                if "." in r:
                    linked_sids.add(r.split(".", 1)[0])

    first_ts = None
    last_ts = None
    metric_latest = {}
    fallback_computed = []
    fallback_num_refs = set()
    fallback_txt_refs = set()

    if os.path.isfile(dbp):
        conn = sqlite3.connect("file:%s?mode=ro" % dbp, uri=True, timeout=5.0)
        try:
            all_refs = list(needed_num_refs | needed_txt_refs)
            # Include computed input refs for bounds/sensor status
            comp_input_refs = set()
            for m in computed_metrics:
                for r in computepy.expr_refs(m["expr"]):
                    comp_input_refs.add(r)
            first_ts, last_ts = rollups.query_bounds(conn, list(set(all_refs) | comp_input_refs), comp_refs)

            # Latest for all linked refs (fast O(log N) per ref)
            for ref in (needed_num_refs | comp_input_refs):
                if ref not in latest:
                    is_t = (cat_types or {}).get(ref) == "text"
                    latest[ref] = _query_ref_latest(conn, ref, is_text=is_t)
            for ref in needed_txt_refs:
                if ref not in latest:
                    latest[ref] = _query_ref_latest(conn, ref, is_text=True)

            # Direct raw / derived metrics via rollups
            for m in page.get("metrics") or []:
                if m["tier"] not in ("raw", "derived"):
                    continue
                key = m["key"]
                src = m["source"]
                lat = latest.get(src)
                metric_latest[key] = lat
                if m.get("type") == "text":
                    pts, cnt = rollups.query_text_series(conn, src, frm_ts, to_ts, max_pts=max_pts, downsample=downsample)
                    series_out[key] = pts
                    stats[key] = {"count": cnt, "latest": lat["value"] if lat else None}
                    tiers_used[key] = "raw_text"
                else:
                    pts, st, tier = rollups.query_numeric_series(
                        conn, src, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="readings"
                    )
                    dig = m.get("digits", 1) + 1
                    if st["count"]:
                        stats[key] = {
                            "min": round(st["min"], dig),
                            "max": round(st["max"], dig),
                            "avg": round(st["avg"], dig),
                            "count": st["count"],
                            "latest": lat["value"] if (lat and lat.get("value") is not None) else st["latest"],
                        }
                    else:
                        stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": lat["value"] if lat else None}
                    series_out[key] = pts
                    tiers_used[key] = tier

            # Computed metrics: prefer materialized computed_readings / rollups, fall back to reactive if unmaterialized
            for m in computed_metrics:
                key = m["key"]
                cref = rollups.computed_ref(page["id"], key)
                mat = rollups.has_materialized_computed(conn, cref)
                if mat is None:
                    fallback_computed.append(m)
                    for r in computepy.expr_refs(m["expr"]):
                        if (cat_types or {}).get(r) == "text":
                            fallback_txt_refs.add(r)
                        else:
                            fallback_num_refs.add(r)
                    continue

                is_bool_metric = (m.get("type") == "bool" or m.get("unit") == "bool")
                lat = _query_computed_latest(conn, cref, is_bool=is_bool_metric)
                if mat == "text":
                    pts, cnt = rollups.query_text_series(
                        conn, cref, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="computed_text"
                    )
                    series_out[key] = pts
                    stats[key] = {"count": cnt, "latest": lat["value"] if lat else None}
                    metric_latest[key] = lat
                    tiers_used[key] = "computed_text"
                elif is_bool_metric:
                    pts, st, tier = rollups.query_numeric_series(
                        conn, cref, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="computed_readings"
                    )
                    bool_pts = [[p[0], bool(p[1] >= 0.5)] for p in pts]
                    tc = int(round((st["avg"] or 0.0) * st["count"])) if st["count"] else 0
                    stats[key] = {
                        "count": st["count"],
                        "latest": lat["value"] if lat else (bool_pts[-1][1] if bool_pts else None),
                        "true_count": tc,
                    }
                    metric_latest[key] = lat or ({"ts": bool_pts[-1][0], "value": bool_pts[-1][1], "type": "bool"} if bool_pts else None)
                    series_out[key] = bool_pts
                    tiers_used[key] = tier
                else:
                    pts, st, tier = rollups.query_numeric_series(
                        conn, cref, frm_ts, to_ts, max_pts=max_pts, downsample=downsample, source_table="computed_readings"
                    )
                    dig = m.get("digits", 1) + 1
                    if st["count"]:
                        stats[key] = {
                            "min": round(st["min"], dig),
                            "max": round(st["max"], dig),
                            "avg": round(st["avg"], dig),
                            "count": st["count"],
                            "latest": lat["value"] if (lat and lat.get("value") is not None) else st["latest"],
                        }
                    else:
                        stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": lat["value"] if lat else None}
                    metric_latest[key] = lat
                    series_out[key] = pts
                    tiers_used[key] = tier

            # Reactive fallback for any unmaterialized computed metric (e.g. ad-hoc test DBs)
            if fallback_computed:
                fb_raw = {}
                fb_rle = set()
                for r in fallback_num_refs:
                    if "." not in r:
                        # t171u: same-dashboard computed metric
                        cin = rollups.computed_ref(page["id"], r)
                        mat_in = rollups.has_materialized_computed(conn, cin)
                        if mat_in == "text":
                            pts_c, _ = rollups.query_text_series(conn, cin, frm_ts, to_ts, downsample=False, source_table="computed_text", carry_in=True)
                            fb_rle.add(r)
                        else:
                            pts_c = _query_ref_series_table(conn, cin, frm_ts, to_ts, "computed_readings", "value")
                            if not pts_c:
                                pts_c, _ = rollups.query_text_series(conn, cin, frm_ts, to_ts, downsample=False, source_table="computed_text", carry_in=True)
                                if pts_c:
                                    fb_rle.add(r)
                        fb_raw[r] = pts_c
                        continue
                    fb_raw[r] = _query_ref_series(conn, r, frm_ts, to_ts, is_text=False)
                for r in fallback_txt_refs:
                    pts_t, _ = rollups.query_text_series(conn, r, frm_ts, to_ts, downsample=False, source_table="readings_text", carry_in=True)
                    fb_raw[r] = pts_t
                    fb_rle.add(r)
                for m in fallback_computed:
                    key = m["key"]
                    pts = compute_reactive_series(
                        m["expr"], fb_raw, intervals,
                        history_loader=computepy.db_history_loader(conn, page["id"]),
                        page_id=page["id"], rle_refs=fb_rle,
                    )
                    is_bool_metric = (m.get("type") == "bool" or m.get("unit") == "bool" or (pts and isinstance(pts[-1][1], bool)))
                    tiers_used[key] = "reactive"
                    if is_bool_metric:
                        bool_pts = [[p[0], bool(p[1])] for p in pts if p[1] is not None]
                        if bool_pts:
                            stats[key] = {"count": len(bool_pts), "latest": bool_pts[-1][1], "true_count": sum(1 for p in bool_pts if p[1])}
                            metric_latest[key] = {"ts": bool_pts[-1][0], "value": bool_pts[-1][1], "type": "bool"}
                        else:
                            stats[key] = {"count": 0, "latest": None, "true_count": 0}
                            metric_latest[key] = None
                        series_out[key] = bool_pts[-max_pts:] if downsample else bool_pts
                    elif pts and isinstance(pts[-1][1], str):
                        stats[key] = {"count": len(pts), "latest": pts[-1][1]}
                        metric_latest[key] = {"ts": pts[-1][0], "value": pts[-1][1], "type": "text"}
                        series_out[key] = pts[-max_pts:] if downsample else pts
                    elif pts:
                        num_pts = [[p[0], float(p[1])] for p in pts if isinstance(p[1], (int, float)) and not isinstance(p[1], bool)]
                        vals = [p[1] for p in num_pts]
                        dig = m.get("digits", 1) + 1
                        stats[key] = {
                            "min": round(min(vals), dig),
                            "max": round(max(vals), dig),
                            "avg": round(sum(vals) / len(vals), dig),
                            "count": len(vals),
                            "latest": num_pts[-1][1],
                        }
                        metric_latest[key] = {"ts": num_pts[-1][0], "value": num_pts[-1][1], "type": "number"}
                        series_out[key] = _downsample(num_pts, max_pts) if downsample else num_pts
                    else:
                        stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": None}
                        metric_latest[key] = None
                        series_out[key] = []
        finally:
            conn.close()
    else:
        for m in page.get("metrics") or []:
            key = m["key"]
            series_out[key] = []
            metric_latest[key] = None
            stats[key] = {"min": None, "max": None, "avg": None, "count": 0, "latest": None}

    sensors_info = []
    eff_by_id = {d["id"]: d for d in drivers.effective_all()}
    for sid in sorted(linked_sids):
        d = eff_by_id.get(sid)
        interval_s = int((d.get("sampling") or {}).get("interval_s") or 60) if d else 60
        s_ts = None
        for r, lv in latest.items():
            if r.startswith(sid + ".") and lv and lv.get("ts"):
                if s_ts is None or lv["ts"] > s_ts:
                    s_ts = lv["ts"]
        age_s = (now - s_ts) if s_ts else None
        status = "live" if (age_s is not None and age_s <= max(180, 3 * interval_s)) else ("stale" if s_ts else "no_data")
        sensors_info.append({
            "id": sid,
            "name": d.get("name") if d else sid,
            "model": d.get("model") if d else sid,
            "interval_s": interval_s,
            "enabled": bool(d.get("enabled", True)) if d else False,
            "last_ts": s_ts,
            "age_s": age_s,
            "status": status,
            "link": "sensors.html?id=%s" % sid,
        })

    return {
        "ok": True,
        "page": page,
        "range": {"from": frm_ts, "to": to_ts, "first_ts": first_ts, "last_ts": last_ts},
        "series": series_out,
        "latest": metric_latest,
        "stats": stats,
        "tiers": tiers_used,
        "sensors": sensors_info,
    }

def export_scope_keys(page, chart=None, axis=None):
    """t130u: columns for a page download. chart=None -> every metric of the page (as before);
    chart=<chart id> -> the metrics on that chart; + axis=<index> -> only that axis of the chart.
    Returns (keys, suffix) or raises ValueError for an unknown chart / axis."""
    metrics = page.get("metrics") or []
    all_keys = [m["key"] for m in metrics]
    if chart is None:
        if axis is not None:
            raise ValueError("axis needs a chart")
        return all_keys, ""
    ch = next((c for c in page.get("charts") or [] if c.get("id") == chart), None)
    if ch is None:
        raise ValueError("unknown chart: %s" % chart)
    axes = ch.get("axes") or []
    if axis is None:
        picked = [k for a in axes for k in (a.get("metrics") or [])]
        suffix = "-" + chart
    else:
        if axis < 0 or axis >= len(axes):
            raise ValueError("chart %s has no axis %d" % (chart, axis))
        picked = list(axes[axis].get("metrics") or [])
        suffix = "-%s-axis%d" % (chart, axis + 1)
    keys = [k for k in all_keys if k in picked]          # page metric order, no duplicates
    return keys, suffix


EXPORT_ALIGNS = {
    "raw": (None, "Raw (RLE expanded)"),
    "1m": (60, "1 min (aligned)"),
    "5m": (300, "5 min (aligned)"),
    "1h": (3600, "1 hour (aligned)"),
}


def _parse_align(align):
    norm = (align or "raw").strip().lower()
    if norm not in EXPORT_ALIGNS:
        raise ValueError("align must be one of: raw, 1m, 5m, 1h")
    step, label = EXPORT_ALIGNS[norm]
    return norm, step, label


def _query_rle_with_seed(conn, table, ref, frm_ts, to_ts):
    """Return (seed_val_before_frm, [[ts, text], ...]) for an RLE text ref in [frm_ts, to_ts]."""
    try:
        prev = conn.execute(
            "SELECT text FROM %s WHERE ref = ? AND ts < ? ORDER BY ts DESC LIMIT 1" % table,
            (ref, int(frm_ts)),
        ).fetchone()
        seed = prev[0] if prev is not None else None
        rows = conn.execute(
            "SELECT ts, text FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC" % table,
            (ref, int(frm_ts), int(to_ts)),
        ).fetchall()
        return seed, [[int(r[0]), r[1]] for r in rows if r[1] is not None]
    except sqlite3.OperationalError:
        return None, []


def _query_bucketed_numeric(conn, source_table, ref, frm_ts, to_ts, step, is_bool=False):
    """Return {bucket_ts: avg_or_bool} for [frm_ts, to_ts], using rollups_5m/rollups_1h when populated."""
    frm_i, to_i, st_i = int(frm_ts), int(to_ts), int(step)
    if st_i in (300, 3600):
        rtbl = "rollups_5m" if st_i == 300 else "rollups_1h"
        b_lo = (frm_i // st_i) * st_i
        b_hi = (to_i // st_i) * st_i
        try:
            has_any = conn.execute("SELECT 1 FROM %s WHERE ref = ? LIMIT 1" % rtbl, (ref,)).fetchone()
            if has_any:
                rows = conn.execute(
                    "SELECT bucket, avg FROM %s WHERE ref = ? AND bucket >= ? AND bucket <= ? ORDER BY bucket ASC" % rtbl,
                    (ref, b_lo, b_hi),
                ).fetchall()
                return {int(b): (bool(v >= 0.5) if is_bool else float(v)) for b, v in rows if v is not None}
        except sqlite3.OperationalError:
            pass
    try:
        rows = conn.execute(
            "SELECT (ts / ?) * ? AS b, AVG(value) FROM %s WHERE ref = ? AND ts >= ? AND ts <= ? GROUP BY b ORDER BY b ASC" % source_table,
            (st_i, st_i, ref, frm_i, to_i),
        ).fetchall()
        return {int(b): (bool(v >= 0.5) if is_bool else float(v)) for b, v in rows if v is not None}
    except sqlite3.OperationalError:
        return {}


def _build_aligned_matrix(num_cols, rle_cols, frm_ts, to_ts, step):
    """Assemble (sorted_ts_list, ts_map) with on-the-fly RLE forward-fill (raw or bucketed)."""
    ts_map = {}
    if step is None:
        all_ts = set()
        for k, m in num_cols.items():
            for ts, v in m.items():
                all_ts.add(ts)
                ts_map.setdefault(ts, {})[k] = v
        for k, (_, pts) in rle_cols.items():
            for ts, _ in pts:
                all_ts.add(ts)
        if not all_ts and any(seed is not None for seed, _ in rle_cols.values()):
            all_ts.add(int(frm_ts) if int(frm_ts) > 0 else int(to_ts))
        ts_list = sorted(all_ts)
        for ts in ts_list:
            ts_map.setdefault(ts, {})
        for k, (seed, pts) in rle_cols.items():
            cur, idx, n = seed, 0, len(pts)
            for ts in ts_list:
                while idx < n and pts[idx][0] <= ts:
                    cur = pts[idx][1]
                    idx += 1
                if cur is not None:
                    ts_map[ts][k] = cur
        return ts_list, ts_map

    all_b = set()
    for k, m in num_cols.items():
        for b, v in m.items():
            all_b.add(b)
            ts_map.setdefault(b, {})[k] = v
    for k, (_, pts) in rle_cols.items():
        for ts, _ in pts:
            all_b.add((int(ts) // step) * step)
    if all_b:
        first_b, last_b = min(all_b), max(all_b)
        ts_list = list(range(first_b, last_b + 1, step))
    elif any(seed is not None for seed, _ in rle_cols.values()):
        b0 = ((int(frm_ts) if int(frm_ts) > 0 else int(to_ts)) // step) * step
        ts_list = [b0]
    else:
        ts_list = []
    for b in ts_list:
        ts_map.setdefault(b, {})
    for k, (seed, pts) in rle_cols.items():
        cur, idx, n = seed, 0, len(pts)
        for b in ts_list:
            end_ts = b + step - 1
            while idx < n and pts[idx][0] <= end_ts:
                cur = pts[idx][1]
                idx += 1
            if cur is not None:
                ts_map[b][k] = cur
    return ts_list, ts_map


def _csv_cell(v, m=None, aligned=False):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return v
    if aligned and isinstance(v, float):
        d = int(m.get("digits", 1)) if m else 1
        return round(v, max(d + 2, 4))
    return v


def _export_page_matrix(page, frm, to, keys, db_path=None, align="raw"):
    align_norm, step, align_label = _parse_align(align)
    dbp = db_path or HISTORY_DB
    now = int(time.time())
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts

    metrics_by_key = {m["key"]: m for m in page.get("metrics") or []}
    num_cols = {}
    rle_cols = {}
    unmat_computed = []
    first_ts = None

    if os.path.isfile(dbp):
        conn = sqlite3.connect("file:%s?mode=ro" % dbp, uri=True, timeout=5.0)
        try:
            for k in keys:
                m = metrics_by_key.get(k)
                if not m:
                    continue
                tier = m.get("tier")
                is_bool = (m.get("type") == "bool" or m.get("unit") == "bool")
                if tier in ("raw", "derived"):
                    src = m.get("source")
                    if not src:
                        continue
                    is_txt = m.get("type") == "text"
                    if not is_txt:
                        # Check readings_text if readings has no rows (defensive)
                        try:
                            has_num = conn.execute("SELECT 1 FROM readings WHERE ref = ? LIMIT 1", (src,)).fetchone()
                            if not has_num and conn.execute("SELECT 1 FROM readings_text WHERE ref = ? LIMIT 1", (src,)).fetchone():
                                is_txt = True
                        except sqlite3.OperationalError:
                            pass
                    if is_txt:
                        rle_cols[k] = _query_rle_with_seed(conn, "readings_text", src, frm_ts, to_ts)
                    elif step is None:
                        pts = _query_ref_series(conn, src, frm_ts, to_ts, is_text=False)
                        num_cols[k] = {int(ts): float(v) for ts, v in pts if v is not None}
                    else:
                        num_cols[k] = _query_bucketed_numeric(conn, "readings", src, frm_ts, to_ts, step, is_bool=is_bool)
                elif tier == "computed":
                    cref = rollups.computed_ref(page["id"], k)
                    mat = rollups.has_materialized_computed(conn, cref)
                    if mat == "text":
                        rle_cols[k] = _query_rle_with_seed(conn, "computed_text", cref, frm_ts, to_ts)
                    elif mat == "number":
                        if step is None:
                            pts = _query_ref_series_table(conn, cref, frm_ts, to_ts, "computed_readings", "value")
                            num_cols[k] = {
                                int(ts): (bool(v >= 0.5) if is_bool else float(v))
                                for ts, v in pts if v is not None
                            }
                        else:
                            num_cols[k] = _query_bucketed_numeric(conn, "computed_readings", cref, frm_ts, to_ts, step, is_bool=is_bool)
                    elif mat is None:
                        unmat_computed.append(k)
        finally:
            conn.close()

    if unmat_computed:
        data = query_page_data(page, frm=frm_ts, to=to_ts, max_pts=6000, db_path=dbp, downsample=False)
        first_ts = (data.get("range") or {}).get("first_ts")
        for k in unmat_computed:
            pts = data["series"].get(k) or []
            if pts and isinstance(pts[-1][1], str):
                rle_cols[k] = (None, [[int(pt[0]), pt[1]] for pt in pts if pt[1] is not None])
            elif step is None:
                num_cols[k] = {int(pt[0]): pt[1] for pt in pts if pt[1] is not None}
            else:
                m = metrics_by_key.get(k) or {}
                is_bool = (m.get("type") == "bool" or m.get("unit") == "bool")
                buckets = {}
                for pt in pts:
                    if pt[1] is None:
                        continue
                    b = (int(pt[0]) // step) * step
                    buckets.setdefault(b, []).append(1.0 if pt[1] is True else (0.0 if pt[1] is False else float(pt[1])))
                num_cols[k] = {
                    b: (bool((sum(vs) / len(vs)) >= 0.5) if is_bool else (sum(vs) / len(vs)))
                    for b, vs in buckets.items()
                }

    ts_list, ts_map = _build_aligned_matrix(num_cols, rle_cols, frm_ts, to_ts, step)
    rg = {"from": frm_ts, "to": to_ts, "first_ts": first_ts or (ts_list[0] if ts_list else None)}
    return ts_list, ts_map, rg, align_norm, step, align_label


def export_page_csv(page, frm=None, to=None, db_path=None, keys=None, align="raw"):
    metrics = page.get("metrics") or []
    metrics_by_key = {m["key"]: m for m in metrics}
    if keys is None:
        keys = [m["key"] for m in metrics]
    ts_list, ts_map, _, _, step, _ = _export_page_matrix(page, frm, to, keys, db_path=db_path, align=align)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts"] + keys)
    aligned = step is not None
    for ts in ts_list:
        row = ts_map[ts]
        w.writerow([ts] + [_csv_cell(row.get(k, ""), metrics_by_key.get(k), aligned=aligned) for k in keys])
    return buf.getvalue()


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


# ---------------------------------------------------------------- t132u: shared download modal
EXPORT_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _axis_label(chart, i):
    axes = chart.get("axes") or []
    ax = axes[i] if i < len(axes) else {}
    return ax.get("name") or ("Axis %d" % (i + 1))


def export_selection(page, charts=None, axes=None):
    """t132u: multi-selection for the download modal.

    charts: chart ids (every axis of that chart). axes: "chart_id:axis_no" with a 1-based axis
    number, the same numbering as the legacy filename suffix -axisN. Every id must match
    ^[A-Za-z_][A-Za-z0-9_]*$. Returns (keys, columns, suffix):
      keys    - metric keys in page metric order, no duplicates
      columns - [{"key", "chart", "axis"}] one per selected axis, in page chart order; a metric on
                two selected axes appears twice (TXT uses this)
    Raises ValueError for a malformed or unknown id."""
    charts = list(charts or [])
    axes = list(axes or [])
    by_id = {c.get("id"): c for c in page.get("charts") or []}
    want = {}                                   # chart id -> set of axis indexes
    for cid in charts:
        if not EXPORT_ID_RE.match(cid or ""):
            raise ValueError("invalid chart id: %r" % cid)
        if cid not in by_id:
            raise ValueError("unknown chart: %s" % cid)
        want.setdefault(cid, set()).update(range(len(by_id[cid].get("axes") or [])))
    for spec in axes:
        parts = (spec or "").split(":")
        if len(parts) != 2 or not EXPORT_ID_RE.match(parts[0]) or not re.match(r"^[0-9]+$", parts[1]):
            raise ValueError("axis must be chart_id:axis_no (axis_no 1-based): %r" % spec)
        cid, no = parts[0], int(parts[1])
        if cid not in by_id:
            raise ValueError("unknown chart: %s" % cid)
        n = len(by_id[cid].get("axes") or [])
        if no < 1 or no > n:
            raise ValueError("chart %s has no axis %d" % (cid, no))
        want.setdefault(cid, set()).add(no - 1)
    if not want:
        raise ValueError("nothing selected")
    columns, picked = [], []
    for c in page.get("charts") or []:
        cid = c.get("id")
        if cid not in want:
            continue
        for i, ax in enumerate(c.get("axes") or []):
            if i not in want[cid]:
                continue
            for k in ax.get("metrics") or []:
                columns.append({"key": k, "chart": cid, "axis": i})
                picked.append(k)
    all_keys = [m["key"] for m in page.get("metrics") or []]
    keys = [k for k in all_keys if k in picked]
    if len(want) == 1:
        cid = next(iter(want))
        idx = sorted(want[cid])
        if len(idx) == len(by_id[cid].get("axes") or []):
            suffix = "-" + cid
        elif len(idx) == 1:
            suffix = "-%s-axis%d" % (cid, idx[0] + 1)
        else:
            suffix = "-selection"
    else:
        suffix = "-selection"
    return keys, columns, suffix


def _export_rows(page, frm, to, keys, db_path=None, align="raw"):
    ts_list, ts_map, rg, _, _, align_label = _export_page_matrix(page, frm, to, keys, db_path=db_path, align=align)
    return {"range": rg, "align_label": align_label, "ts_list": ts_list}, ts_map


def _taipei(ts):
    from datetime import datetime, timezone, timedelta
    return datetime.fromtimestamp(int(ts), timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _txt_cell(v, m):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (int, float)):
        d = m.get("digits", 1) if m else 1
        try:
            return ("%%.%df" % int(d)) % float(v)
        except (TypeError, ValueError):
            return str(v)
    return str(v)


def export_page_txt(page, frm=None, to=None, db_path=None, keys=None, columns=None, align="raw"):
    """t132u: human-readable TXT export. '#' comment header (page, range in Asia/Taipei, columns and
    units), then fixed-width aligned columns: ts, time (Asia/Taipei), then the values.
    columns (from export_selection) gives one column per selected axis, headed
    "<chart> / <axis>: <metric>"; without it every key is one column headed by its label."""
    metrics = {m["key"]: m for m in page.get("metrics") or []}
    if keys is None:
        keys = [m["key"] for m in page.get("metrics") or []]
    data, ts_map = _export_rows(page, frm, to, keys, db_path, align=align)
    if columns is None:
        columns = [{"key": k, "chart": None, "axis": None} for k in keys]
    charts = {c.get("id"): c for c in page.get("charts") or []}

    heads, units = ["ts", "time (Asia/Taipei)"], ["", ""]
    for col in columns:
        m = metrics.get(col["key"], {})
        label = m.get("label") or col["key"]
        if col["chart"] is not None and col["chart"] in charts:
            heads.append("%s / %s: %s" % (charts[col["chart"]].get("title") or col["chart"],
                                          _axis_label(charts[col["chart"]], col["axis"]), label))
        else:
            heads.append("%s (%s)" % (label, col["key"]) if label != col["key"] else col["key"])
        u = m.get("unit") or ""
        units.append("" if u in ("", "bool") else u)
    rows = []
    for ts in sorted(ts_map):
        row = ts_map[ts]
        rows.append([str(ts), _taipei(ts)] + [_txt_cell(row.get(c["key"]), metrics.get(c["key"])) for c in columns])
    widths = [max(len(heads[i]), len(units[i]), *(len(r[i]) for r in rows)) if rows
              else max(len(heads[i]), len(units[i])) for i in range(len(heads))]

    def fmt(cells):
        out = []
        for i, c in enumerate(cells):
            out.append(c.rjust(widths[i]) if i < 2 or _isnum(c) or c == "" else c.ljust(widths[i]))
        return "  ".join(out).rstrip()

    rg = data.get("range") or {}
    tss = sorted(ts_map)
    a = rg.get("from") if frm is None else frm
    b = rg.get("to") if to is None else to
    if a is not None and int(a) <= 0:
        a = tss[0] if tss else rg.get("first_ts")
    rng = "%s  to  %s" % (_taipei(a) if a else "?", _taipei(b) if b else "?")
    lines = ["# Room IoT export: %s (%s)" % (page.get("title") or page.get("id"), page.get("id")),
             "# Range: %s (Asia/Taipei, UTC+8)" % rng,
             "# Rows: %d  |  Interval: %s" % (len(rows), data.get("align_label", "Raw (RLE expanded)")),
             "#"]
    lines.append(fmt(heads))
    if any(units):
        lines.append(fmt(units))
    lines.append("-" * len(fmt([("x" * w) for w in widths])))
    lines += [fmt(r) for r in rows]
    return "\n".join(lines) + "\n"


def _isnum(c):
    try:
        float(c)
        return True
    except (TypeError, ValueError):
        return c in ("True", "False")


# ---------------------------------------------------------------- t136u: sensor dependency + storage estimate
def _dbstat_bytes(conn):
    """{object name: bytes} from dbstat, or None when SQLite was built without dbstat."""
    try:
        return {n: int(b) for n, b in conn.execute("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name")}
    except sqlite3.Error:
        return None


def storage_stats(db_path=None):
    """Measured bytes per stored row, including the PRIMARY KEY index, separately for the numeric
    table (readings) and the text table (readings_text). Falls back to file size / rows."""
    dbp = db_path or HISTORY_DB
    out = {"db_bytes": 0, "rows_num": 0, "rows_text": 0, "bytes_per_row_num": 60.0, "bytes_per_row_text": 74.0,
           "method": "fallback", "retention_days": None, "refs": {}}
    try:
        import sensorpipe
        out["retention_days"] = getattr(sensorpipe, "HISTORY_DAYS", None)
    except Exception:
        pass
    if not os.path.isfile(dbp):
        return out
    out["db_bytes"] = os.path.getsize(dbp)
    conn = sqlite3.connect("file:%s?mode=ro" % dbp, uri=True, timeout=5.0)
    try:
        tabs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "readings" in tabs:
            out["rows_num"] = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            for ref, n in conn.execute("SELECT ref, COUNT(*) FROM readings GROUP BY ref"):
                out["refs"][ref] = {"rows": n, "table": "num"}
        if "readings_text" in tabs:
            out["rows_text"] = conn.execute("SELECT COUNT(*) FROM readings_text").fetchone()[0]
            for ref, n in conn.execute("SELECT ref, COUNT(*) FROM readings_text GROUP BY ref"):
                out["refs"][ref] = {"rows": n, "table": "text"}
        st = _dbstat_bytes(conn)
        if st:
            if out["rows_num"]:
                out["bytes_per_row_num"] = (st.get("readings", 0) + st.get("sqlite_autoindex_readings_1", 0)) / out["rows_num"]
            if out["rows_text"]:
                out["bytes_per_row_text"] = (st.get("readings_text", 0) + st.get("sqlite_autoindex_readings_text_1", 0)) / out["rows_text"]
            out["method"] = "dbstat (table + primary-key index pages) / rows"
        else:
            tot = out["rows_num"] + out["rows_text"]
            if tot:
                out["bytes_per_row_num"] = out["bytes_per_row_text"] = out["db_bytes"] / tot
            out["method"] = "db file size / rows"
    finally:
        conn.close()
    for k in ("bytes_per_row_num", "bytes_per_row_text"):
        out[k] = round(out[k], 2)
    return out


def _sensor_stored_refs(d):
    """Refs sensord's pipeline stores for one sensor on every sample: all raw readings + all derived."""
    sid = d["id"]
    refs = [{"ref": "%s.%s" % (sid, r["key"]), "tier": "raw", "kind": "text" if r.get("type") == "text" else "num"}
            for r in d.get("readings") or []]
    refs += [{"ref": "%s.%s" % (sid, r["key"]), "tier": "derived", "kind": "text" if r.get("type") == "text" else "num"}
             for r in d.get("derived") or []]
    return refs


def _metric_refs(m):
    if m.get("tier") == "computed":
        try:
            return list(computepy.expr_refs(m.get("expr") or ""))
        except Exception:
            return []
    src = str(m.get("source") or "")
    return [src] if src else []


def page_sensor_deps(page, pages=None, db_path=None):
    """t136u: sensors a page depends on. Walks every metric: raw/derived -> its source ref,
    computed -> the refs in its expression; derived sensor readings are followed to the raw
    readings of the same sensor. Storage is per sensor: every sample stores all raw + derived
    readings of that sensor, whatever the page shows."""
    pages = pages if pages is not None else load_all()
    eff = {d["id"]: d for d in drivers.effective_all()}
    st = storage_stats(db_path)
    titles = {p["id"]: p.get("title") or p["id"] for p in pages}

    def sensors_of(p):
        found = {}
        for m in p.get("metrics") or []:
            for ref in _metric_refs(m):
                sid = ref.split(".", 1)[0]
                if sid in eff:
                    found.setdefault(sid, [])
                    if m["key"] not in found[sid]:
                        found[sid].append(m["key"])
        return found

    usage = {}
    for p in pages:
        for sid in sensors_of(p):
            usage.setdefault(sid, []).append(p["id"])

    def cost(sid):
        d = eff[sid]
        smp = d.get("sampling") or {}
        interval = int(smp.get("interval_s") or 60)
        refs = _sensor_stored_refs(d)
        per_sample = 0.0
        for r in refs:
            per_sample += st["bytes_per_row_text"] if r["kind"] == "text" else st["bytes_per_row_num"]
        spd = 86400.0 / max(1, interval)
        bpd = spd * per_sample
        return refs, interval, smp, spd, bpd

    mine = sensors_of(page)
    sensors = []
    for sid, keys in mine.items():
        d = eff[sid]
        refs, interval, smp, spd, bpd = cost(sid)
        used_refs = set()
        for m in page.get("metrics") or []:
            if m["key"] in keys:
                used_refs.update(r for r in _metric_refs(m) if r.split(".", 1)[0] == sid)
        sensors.append({
            "id": sid,
            "name": d.get("name") or sid,
            "model": d.get("model") or sid,
            "enabled": bool(d.get("enabled", True)),
            "interval_s": interval,
            "min_s": int(smp.get("min_s") or 1),
            "max_s": int(smp.get("max_s") or 3600),
            "page_metrics": keys,
            "used_refs": sorted(used_refs),
            "stored_refs": refs,
            "stored_rows_per_sample": len(refs),
            "samples_per_day": round(spd, 2),
            "rows_per_day": round(spd * len(refs), 2),
            "bytes_per_day": round(bpd, 1),
            "kb_per_day": round(bpd / 1024, 2),
            "mb_per_month": round(bpd * 30 / (1024 * 1024), 3),
            "other_pages": [{"id": q, "title": titles.get(q, q)} for q in usage.get(sid, []) if q != page["id"]],
        })
    # t141u: include materialized computed metrics storage for this page
    computed_storage = []
    for m in page.get("metrics") or []:
        if m.get("tier") != "computed" or not m.get("expr"):
            continue
        mrefs = _metric_refs(m)
        sids_m = [r.split(".", 1)[0] for r in mrefs if r.split(".", 1)[0] in eff]
        iv_m = min([max(1, int((eff[s].get("sampling") or {}).get("interval_s") or 60)) for s in sids_m] or [60])
        spd_m = 86400.0 / iv_m
        is_txt_m = m.get("type") == "text"
        bpd_m = spd_m * (st["bytes_per_row_text"] if is_txt_m else st["bytes_per_row_num"] * ROLLUP_OVERHEAD)
        computed_storage.append({
            "key": m["key"],
            "label": m.get("label") or m["key"],
            "interval_s": iv_m,
            "bytes_per_day": round(bpd_m, 1),
            "kb_per_day": round(bpd_m / 1024.0, 2),
            "mb_per_month": round(bpd_m * 30.0 / (1024.0 * 1024.0), 3),
        })
    comp_bpd = sum(x["bytes_per_day"] for x in computed_storage)
    page_bpd = sum(x["bytes_per_day"] for x in sensors) + comp_bpd
    all_bpd = 0.0
    db_total = []
    for sid, d in sorted(eff.items()):
        if not d.get("enabled", True):
            continue
        refs, interval, smp, spd, bpd = cost(sid)
        all_bpd += bpd
        db_total.append({"id": sid, "interval_s": interval, "kb_per_day": round(bpd / 1024, 2)})
    return {
        "ok": True,
        "page_id": page["id"],
        "sensors": sensors,
        "computed_metrics": computed_storage,
        "page_total": {"kb_per_day": round(page_bpd / 1024, 2), "mb_per_month": round(page_bpd * 30 / (1024 * 1024), 3)},
        "db_total": {"kb_per_day": round(all_bpd / 1024, 2), "mb_per_month": round(all_bpd * 30 / (1024 * 1024), 3),
                     "sensors": db_total},
        "storage": {k: st[k] for k in ("db_bytes", "rows_num", "rows_text", "bytes_per_row_num", "bytes_per_row_text",
                                       "method", "retention_days")},
        "month_days": 30,
    }


# ---------------------------------------------------------------- t141u: sensor storage + full-res sensor export
ROLLUP_OVERHEAD = 1.30   # 5m (~27%) + 1h (~2.2%) + 6h (~0.4%)


def sensor_storage_estimate(d, st=None, db_path=None):
    """Estimated KB/day and MB/month for one sensor (raw + derived + numeric rollups)."""
    st = st or storage_stats(db_path)
    refs = _sensor_stored_refs(d)
    smp = d.get("sampling") or {}
    interval = max(1, int(smp.get("interval_s") or 60))
    spd = 86400.0 / interval
    bpd = spd * sum(
        (st["bytes_per_row_text"] if r["kind"] == "text" else st["bytes_per_row_num"] * ROLLUP_OVERHEAD)
        for r in refs
    )
    return {
        "interval_s": interval,
        "stored_rows_per_sample": len(refs),
        "bytes_per_day": round(bpd, 1),
        "kb_per_day": round(bpd / 1024.0, 2),
        "mb_per_month": round(bpd * 30.0 / (1024.0 * 1024.0), 3),
    }


def _sensor_export_rows(eff, frm, to, keys=None, db_path=None, align="raw"):
    """Rows for one sensor from readings + readings_text, with RLE expansion and optional alignment."""
    _, step, align_label = _parse_align(align)
    dbp = db_path or HISTORY_DB
    sid = eff["id"]
    now = int(time.time())
    to_ts = int(to) if to is not None else now
    frm_ts = int(frm) if frm is not None else (to_ts - 86400)
    if frm_ts > to_ts:
        frm_ts, to_ts = to_ts, frm_ts

    all_meta = []
    for r in eff.get("readings") or []:
        all_meta.append({"key": r["key"], "label": r.get("label") or r["key"], "unit": r.get("unit") or "",
                         "digits": r.get("digits", 1), "type": r.get("type") or "number", "tier": "raw"})
    for r in eff.get("derived") or []:
        all_meta.append({"key": r["key"], "label": r.get("label") or r["key"], "unit": r.get("unit") or "",
                         "digits": r.get("digits", 1), "type": r.get("type") or "number", "tier": "derived"})
    meta_by_key = {m["key"]: m for m in all_meta}
    if keys:
        sel = [meta_by_key[k] for k in keys if k in meta_by_key]
    else:
        sel = all_meta
    num_cols = {}
    rle_cols = {}
    if os.path.isfile(dbp) and sel:
        conn = sqlite3.connect("file:%s?mode=ro" % dbp, uri=True, timeout=5.0)
        try:
            for m in sel:
                ref = "%s.%s" % (sid, m["key"])
                is_txt = m["type"] == "text"
                is_bool = m["type"] == "bool" or m["unit"] == "bool"
                if not is_txt:
                    try:
                        has_num = conn.execute("SELECT 1 FROM readings WHERE ref = ? LIMIT 1", (ref,)).fetchone()
                        if not has_num and conn.execute("SELECT 1 FROM readings_text WHERE ref = ? LIMIT 1", (ref,)).fetchone():
                            is_txt = True
                    except sqlite3.OperationalError:
                        pass
                if is_txt:
                    rle_cols[m["key"]] = _query_rle_with_seed(conn, "readings_text", ref, frm_ts, to_ts)
                elif step is None:
                    pts = _query_ref_series(conn, ref, frm_ts, to_ts, is_text=False)
                    num_cols[m["key"]] = {int(ts): float(v) for ts, v in pts if v is not None}
                else:
                    num_cols[m["key"]] = _query_bucketed_numeric(conn, "readings", ref, frm_ts, to_ts, step, is_bool=is_bool)
        finally:
            conn.close()
    ts_list, by_ts = _build_aligned_matrix(num_cols, rle_cols, frm_ts, to_ts, step)
    return sel, ts_list, by_ts, frm_ts, to_ts, step, align_label


def export_sensor_csv(eff, frm=None, to=None, keys=None, db_path=None, align="raw"):
    sel, ts_list, by_ts, _, _, step, _ = _sensor_export_rows(eff, frm, to, keys=keys, db_path=db_path, align=align)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts", "time_taipei"] + [m["key"] for m in sel])
    aligned = step is not None
    for ts in ts_list:
        row = by_ts[ts]
        w.writerow([ts, _taipei(ts)] + [_csv_cell(row.get(m["key"]), m, aligned=aligned) for m in sel])
    return buf.getvalue()


def export_sensor_txt(eff, frm=None, to=None, keys=None, db_path=None, align="raw"):
    sel, ts_list, by_ts, _, _, _, align_label = _sensor_export_rows(eff, frm, to, keys=keys, db_path=db_path, align=align)
    headers = ["time_taipei"] + [("%s (%s)" % (m["label"], m["unit"]) if m["unit"] else m["label"]) for m in sel]
    rows_out = []
    for ts in ts_list:
        row = by_ts[ts]
        cells = [_taipei(ts)]
        for m in sel:
            cells.append(_txt_cell(row.get(m["key"]), m))
        rows_out.append(cells)
    widths = [len(h) for h in headers]
    for r in rows_out:
        for i, c in enumerate(r):
            if len(c) > widths[i]:
                widths[i] = len(c)
    lines = ["# Interval: %s" % align_label,
             "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))]
    lines.append("  ".join("-" * w for w in widths))
    for r in rows_out:
        lines.append("  ".join((c.rjust(widths[i]) if i > 0 and _isnum(c) else c.ljust(widths[i])) for i, c in enumerate(r)))
    return "\n".join(lines) + "\n"
