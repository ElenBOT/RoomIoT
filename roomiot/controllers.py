"""t150u: Home "Controllers" list + Manage controllers shell.

Controllers are the devices.json entries whose type is a controller type (ir_ac, rf433).
devices.json is only READ here. User settings (display name, enabled, shown-on-Home, order)
live in data/controller_prefs.json.
t151u: hardware + wiring facts are read-only files controllers/<id>/manifest.json (like the sensor
driver manifests). Both controls are physically wired; while the software cannot transmit yet the
status is reported as "wired" instead of "not wired" / "planned".
"""
import json
import os
import threading

from paths import ROOT as HERE  # project root (roomiot/paths.py)
DEVICES = os.path.join(HERE, "devices.json")
PREFS = os.path.join(HERE, "data", "controller_prefs.json")
MANIFESTS = os.path.join(HERE, "controllers")
CONTROLLER_TYPES = {"ir_ac": "AC Remote", "rf433": "RF 433 MHz"}
_LOCK = threading.Lock()


def _devices():
    try:
        with open(DEVICES, encoding="utf-8") as f:
            reg = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for d in reg.get("devices", []):
        if isinstance(d, dict) and d.get("type") in CONTROLLER_TYPES and d.get("id"):
            out.append(d)
    return out


def _prefs():
    try:
        with open(PREFS, encoding="utf-8") as f:
            p = json.load(f)
        return p.get("controllers", {}) if isinstance(p, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_prefs(p):
    os.makedirs(os.path.dirname(PREFS), exist_ok=True)
    tmp = PREFS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "controllers": p}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, PREFS)


def manifest(cid):
    if not cid or not all(ch.isalnum() or ch in "_-" for ch in cid):
        return None
    try:
        with open(os.path.join(MANIFESTS, cid, "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else None
    except Exception:  # noqa: BLE001
        return None


def nav_visible(cid):
    """t152u: False when the control is hidden on Home (data/controller_prefs.json "visible": false).
    Used by the server-side top bar, the same way hidden dashboards are left out."""
    pr = _prefs().get(cid)
    return not (isinstance(pr, dict) and pr.get("visible", True) is False)


def list_controllers(status=None):
    prefs = _prefs()
    out = []
    for i, d in enumerate(_devices()):
        cid = str(d["id"])
        pr = prefs.get(cid) if isinstance(prefs.get(cid), dict) else {}
        src = d.get("source") if isinstance(d.get("source"), dict) else {}
        default_name = (d.get("name") or "").strip() or CONTROLLER_TYPES.get(d.get("type"), cid)
        st = (status or {}).get(cid) or {}
        order = pr.get("order")
        status_s = st.get("status") or "unknown"
        reason = st.get("reason") or ""
        man = manifest(cid)
        if man and man.get("wired") and status_s in ("not_wired", "planned"):
            status_s = "wired"
        out.append({
            "id": cid,
            "manifest": man,
            "type": d.get("type"),
            "type_label": CONTROLLER_TYPES.get(d.get("type"), d.get("type")),
            "default_name": default_name,
            "name": (pr.get("name") or "").strip() or default_name,
            "model": src.get("model") or "",
            "source_kind": src.get("kind") or "",
            "page": d.get("page"),
            "enabled": pr.get("enabled", True) is not False,
            "visible": pr.get("visible", True) is not False,
            "order": order if isinstance(order, int) else 100 + i,
            "status": status_s,
            "reason": reason,
            "detail": st.get("ac"),
        })
    out.sort(key=lambda c: (c["order"], c["id"]))
    return out


def update(body, status=None):
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    ids = [str(d["id"]) for d in _devices()]
    with _LOCK:
        prefs = _prefs()
        prefs = {k: dict(v) for k, v in prefs.items() if isinstance(v, dict)}
        items = body.get("controllers")
        if items is None and body.get("id"):
            items = [body]
        if items is not None:
            if not isinstance(items, list):
                raise ValueError("controllers must be a list")
            for it in items:
                if not isinstance(it, dict) or str(it.get("id")) not in ids:
                    raise ValueError("unknown controller '%s'" % (it.get("id") if isinstance(it, dict) else it))
                pr = prefs.setdefault(str(it["id"]), {})
                if "name" in it:
                    nm = it["name"]
                    if nm is None:
                        nm = ""
                    if not isinstance(nm, str) or len(nm.strip()) > 48:
                        raise ValueError("name must be text of at most 48 characters")
                    pr["name"] = nm.strip()
                for k in ("enabled", "visible"):
                    if k in it:
                        if not isinstance(it[k], bool):
                            raise ValueError(k + " must be true or false")
                        pr[k] = it[k]
        order = body.get("order")
        if order is not None:
            if not isinstance(order, list) or any(str(x) not in ids for x in order):
                raise ValueError("order must be a list of controller ids")
            for n, cid in enumerate(order):
                prefs.setdefault(str(cid), {})["order"] = n + 1
        _save_prefs(prefs)
    return list_controllers(status)
