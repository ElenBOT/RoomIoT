"""Pluggable IR-AC senders and brand profiles.

The hardware IR emitter is not wired yet. The default sender is a dry-run
logger that records the command it *would* transmit. GPIO is never opened.

A later real sender can implement the BrandSender.send(brand, state) hook
without changing the API or UI. See docs/ir-control.md for the hardware path.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any, Protocol

# IRremoteESP8266-style protocol names, used as a future encoding hint only.
BRANDS: dict[str, dict[str, Any]] = {
    "generic": {
        "id": "generic", "name": "Generic",
        "protocol": "UNKNOWN", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True,
        "region": "any",
    },
    "heran": {
        "id": "heran", "name": "Heran",
        "protocol": "GREE",  # many Heran units are Gree OEM
        "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "teco": {
        "id": "teco", "name": "TECO",
        "protocol": "TECO", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "tatung": {
        "id": "tatung", "name": "Tatung",
        "protocol": "TATUNG", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "kolin": {
        "id": "kolin", "name": "Kolin",
        "protocol": "KOLIN", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "sampo": {
        "id": "sampo", "name": "Sampo",
        "protocol": "SAMPO", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "maxe": {
        "id": "maxe", "name": "Maxe",
        "protocol": "GREE", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "daikin": {
        "id": "daikin", "name": "Daikin",
        "protocol": "DAIKIN", "temp_min": 18, "temp_max": 32,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
        "notes": "Many wall units use DAIKIN216 / DAIKIN128; confirm per model.",
    },
    "panasonic": {
        "id": "panasonic", "name": "Panasonic",
        "protocol": "PANASONIC_AC", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "hitachi": {
        "id": "hitachi", "name": "Hitachi",
        "protocol": "HITACHI_AC", "temp_min": 16, "temp_max": 32,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "mitsubishi": {
        "id": "mitsubishi", "name": "Mitsubishi Electric",
        "protocol": "MITSUBISHI_AC", "temp_min": 16, "temp_max": 31,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "fujitsu": {
        "id": "fujitsu", "name": "Fujitsu",
        "protocol": "FUJITSU_AC", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "any",
    },
    "sharp": {
        "id": "sharp", "name": "Sharp",
        "protocol": "SHARP_AC", "temp_min": 16, "temp_max": 32,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "toshiba": {
        "id": "toshiba", "name": "Toshiba",
        "protocol": "TOSHIBA_AC", "temp_min": 17, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "any",
    },
    "lg": {
        "id": "lg", "name": "LG",
        "protocol": "LG", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "any",
    },
    "samsung": {
        "id": "samsung", "name": "Samsung",
        "protocol": "SAMSUNG_AC", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "any",
    },
    "gree": {
        "id": "gree", "name": "Gree",
        "protocol": "GREE", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "midea": {
        "id": "midea", "name": "Midea",
        "protocol": "MIDEA", "temp_min": 17, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
    "haier": {
        "id": "haier", "name": "Haier",
        "protocol": "HAIER_AC", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "any",
    },
    "carrier": {
        "id": "carrier", "name": "Carrier",
        "protocol": "CARRIER_AC", "temp_min": 16, "temp_max": 30,
        "modes": ["cool", "heat", "dry", "fan", "auto"],
        "fans": ["auto", "low", "mid", "high"],
        "swing": True, "sleep": True, "region": "TW",
    },
}

# Prefer Taiwan-common brands first, then global, then generic last.
BRAND_ORDER = [
    "heran", "teco", "tatung", "kolin", "sampo", "maxe",
    "daikin", "panasonic", "hitachi", "mitsubishi",
    "fujitsu", "sharp", "toshiba", "lg", "samsung",
    "gree", "midea", "haier", "carrier", "generic",
]


def list_brands() -> list[dict]:
    out = []
    for bid in BRAND_ORDER:
        b = dict(BRANDS[bid])
        out.append(b)
    return out


def get_brand(brand_id: str | None) -> dict:
    bid = (brand_id or "generic").strip().lower()
    if bid not in BRANDS:
        raise KeyError(bid)
    return dict(BRANDS[bid])


def clamp_state(brand_id: str, state: dict) -> dict:
    from .rules import default_state
    b = get_brand(brand_id)
    out = default_state()
    out.update({k: v for k, v in (state or {}).items() if v is not None})
    lo, hi = int(b["temp_min"]), int(b["temp_max"])
    try:
        out["set"] = max(lo, min(hi, int(out.get("set") or 26)))
    except (TypeError, ValueError):
        out["set"] = max(lo, min(hi, 26))
    if out.get("mode") not in b["modes"]:
        out["mode"] = "cool" if "cool" in b["modes"] else b["modes"][0]
    if out.get("fan") not in b["fans"]:
        out["fan"] = "auto" if "auto" in b["fans"] else b["fans"][0]
    for k in ("power", "swing", "sleep"):
        if out.get(k) not in ("on", "off"):
            out[k] = "off"
    if not b.get("swing"):
        out["swing"] = "off"
    if not b.get("sleep"):
        out["sleep"] = "off"
    return out


def summarize(brand_id: str, state: dict) -> str:
    b = get_brand(brand_id)
    st = clamp_state(brand_id, state)
    return (
        f"{b['protocol']} POWER={st['power'].upper()} MODE={st['mode'].upper()} "
        f"TEMP={st['set']} FAN={st['fan'].upper()} SWING={st['swing'].upper()} "
        f"SLEEP={st['sleep'].upper()}"
    )


class BrandSender(Protocol):
    dry_run: bool
    name: str

    def send(self, brand_id: str, state: dict) -> dict:  # pragma: no cover - protocol
        ...


class DryRunSender:
    """Logs the frame that would be sent. Does not touch GPIO."""

    dry_run = True
    name = "dry-run"

    def send(self, brand_id: str, state: dict) -> dict:
        b = get_brand(brand_id)
        st = clamp_state(brand_id, state)
        summary = summarize(brand_id, st)
        return {
            "ok": True,
            "dry_run": True,
            "sender": self.name,
            "brand": b["id"],
            "brand_name": b["name"],
            "protocol": b["protocol"],
            "state": st,
            "summary": summary,
            "timing_hint": "would emit a ~38 kHz IR frame; GPIO is not enabled",
            "ts": int(time.time()),
        }


# Future hook (not constructed anywhere yet):
# class IrCtlSender:
#     dry_run = False
#     name = "ir-ctl"
#     def send(self, brand_id, state):
#         raise NotImplementedError("GPIO IR is not enabled")


def get_sender() -> DryRunSender:
    return DryRunSender()
