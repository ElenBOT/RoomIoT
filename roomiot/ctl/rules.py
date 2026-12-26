"""Readable IR-AC rule language: parse, validate, evaluate, simulate.

Design (why this, not Python-on-the-board):
  * A small IF/THEN language maps 1:1 to a visual builder, so a phone
    user can create automations without writing code.
  * The same text is stored and can be edited by power users.
  * Validation is strict; there is no eval() / exec() path.
  * OR is omitted on purpose (write two rules). AND is explicit.
  * Time-of-day and weekdays use Asia/Taipei, not the board's UTC clock.

Grammar (one or more rule blocks):

    rule "name"
    pri 10
    enabled yes
    if temp >= 28 for 10 min and hum >= 40
    then power on, mode cool, set 26, fan auto
    hysteresis 1.0
    min-on 20 min
    min-off 15 min

Sensors: temp, hum, tvoc, eco2, aqi, lux, ac_on
Ops: >= <= > < == !=
Time:  time in 22:30-07:00     (wraps midnight)
Days:  day in mon-fri | mon,sat | daily
"""
from __future__ import annotations

import calendar
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Iterable

# Board clock is UTC; automations are for a Taiwan apartment.
TZ_NAME = "Asia/Taipei"
TZ_OFFSET_S = 8 * 3600  # fallback if zoneinfo/tzdata is missing

SENSORS = ("temp", "hum", "tvoc", "eco2", "aqi", "lux", "ac_on")
OPS = (">=", "<=", "!=", "==", ">", "<")  # longer first for scanning
MODES = ("cool", "heat", "dry", "fan", "auto")
FANS = ("auto", "low", "mid", "high")
ONOFF = ("on", "off")
DAYS = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
DAY_RANGE_NAMES = {0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat", 6: "sun"}

_TOKEN = re.compile(
    r"""
    \s+
    |\#[^\n]*
    |"(?:[^"\\]|\\.)*"
    |[0-9]{1,2}:[0-9]{2}(?:-[0-9]{1,2}:[0-9]{2})?
    |[0-9]+(?:\.[0-9]+)?[smhd](?:in|ins|inute|inutes|ec|ecs|econd|econds|r|rs|our|ours)?
    |[0-9]+(?:\.[0-9]+)?
    |>=|<=|!=|==|[><]
    |[A-Za-z_][A-Za-z0-9_-]*
    |,
    |-
    |[^\s]
    """,
    re.VERBOSE,
)

_DUR_RE = re.compile(
    r"""^
    (?P<n>[0-9]+(?:\.[0-9]+)?)
    (?:
        (?P<u>s|sec|secs|second|seconds|m|min|mins|minute|minutes|
              h|hr|hrs|hour|hours|d|day|days)
    )?
    $""",
    re.VERBOSE | re.IGNORECASE,
)

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?:-(\d{1,2}):(\d{2}))?$")


class RuleError(ValueError):
    def __init__(self, message: str, line: int | None = None):
        self.line = line
        self.message = message
        super().__init__(f"line {line}: {message}" if line else message)

    def to_dict(self) -> dict:
        return {"error": self.message, "line": self.line}


def _taipei_parts(ts: int) -> tuple[int, int, int]:
    """Return (minutes_from_midnight, weekday mon=0, local_date_ordinal) in Taipei.

    Taiwan has no DST, so UTC+8 arithmetic is exact and much cheaper than
    constructing a ZoneInfo/datetime on every simulate tick.
    """
    local = int(ts) + TZ_OFFSET_S
    days, rem = divmod(local, 86400)
    minutes = rem // 60
    # 1970-01-01 was Thursday; weekday mon=0 → (days + 3) % 7
    wd = (days + 3) % 7
    return minutes, wd, days


def taipei_now_parts(now: int | None = None) -> tuple[int, int, int]:
    import time
    return _taipei_parts(int(now if now is not None else time.time()))


def parse_duration_s(text: str) -> int:
    m = _DUR_RE.match(text.strip())
    if not m:
        raise RuleError(f"bad duration '{text}'")
    n = float(m.group("n"))
    u = (m.group("u") or "min").lower()
    if u in ("s", "sec", "secs", "second", "seconds"):
        scale = 1
    elif u in ("m", "min", "mins", "minute", "minutes"):
        scale = 60
    elif u in ("h", "hr", "hrs", "hour", "hours"):
        scale = 3600
    else:
        scale = 86400
    s = int(round(n * scale))
    if s < 0 or s > 7 * 86400:
        raise RuleError(f"duration out of range '{text}'")
    return s


def format_duration(s: int | None) -> str:
    if not s:
        return "0 min"
    s = int(s)
    if s % 86400 == 0 and s >= 86400:
        return f"{s // 86400} d"
    if s % 3600 == 0 and s >= 3600:
        return f"{s // 3600} h"
    if s % 60 == 0:
        return f"{s // 60} min"
    return f"{s} s"


def _parse_hhmm(h: str, m: str) -> int:
    hh, mm = int(h), int(m)
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise RuleError(f"bad time {h}:{m}")
    return hh * 60 + mm


@dataclass
class Condition:
    kind: str  # "sensor" | "time" | "day"
    sensor: str | None = None
    op: str | None = None
    value: float | None = None
    for_s: int = 0
    t0: int | None = None  # minutes from midnight, inclusive
    t1: int | None = None  # minutes from midnight, exclusive at exact end? inclusive range, wraps
    days: list[int] | None = None  # mon=0..sun=6, sorted unique

    def to_json(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if v is not None and v != [] and v != 0}
        if self.for_s:
            d["for_s"] = self.for_s
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Condition":
        return cls(
            kind=d["kind"],
            sensor=d.get("sensor"),
            op=d.get("op"),
            value=d.get("value"),
            for_s=int(d.get("for_s") or 0),
            t0=d.get("t0"),
            t1=d.get("t1"),
            days=list(d["days"]) if d.get("days") is not None else None,
        )


@dataclass
class Action:
    power: str | None = None  # on|off
    mode: str | None = None
    set: int | None = None
    fan: str | None = None
    swing: str | None = None
    sleep: str | None = None

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @classmethod
    def from_json(cls, d: dict) -> "Action":
        setv = d.get("set")
        return cls(
            power=d.get("power"),
            mode=d.get("mode"),
            set=int(setv) if setv is not None else None,
            fan=d.get("fan"),
            swing=d.get("swing"),
            sleep=d.get("sleep"),
        )

    def is_empty(self) -> bool:
        return not self.to_json()


@dataclass
class Rule:
    name: str
    priority: int = 0
    enabled: bool = True
    conditions: list[Condition] = field(default_factory=list)
    action: Action = field(default_factory=Action)
    hysteresis: float | None = None
    min_on_s: int = 0
    min_off_s: int = 0
    source: str = ""
    line: int = 1

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "priority": self.priority,
            "enabled": self.enabled,
            "conditions": [c.to_json() for c in self.conditions],
            "action": self.action.to_json(),
            "hysteresis": self.hysteresis,
            "min_on_s": self.min_on_s,
            "min_off_s": self.min_off_s,
        }

    @classmethod
    def from_json(cls, d: dict) -> "Rule":
        return cls(
            name=d.get("name") or "",
            priority=int(d.get("priority") or 0),
            enabled=bool(d.get("enabled", True)),
            conditions=[Condition.from_json(c) for c in (d.get("conditions") or [])],
            action=Action.from_json(d.get("action") or {}),
            hysteresis=d.get("hysteresis"),
            min_on_s=int(d.get("min_on_s") or 0),
            min_off_s=int(d.get("min_off_s") or 0),
            source=d.get("source") or "",
        )


# --------------------------------------------------------------------------- lexer
@dataclass
class Tok:
    kind: str
    value: str
    line: int

    def low(self) -> str:
        return self.value.lower()


def tokenize(text: str) -> list[Tok]:
    toks: list[Tok] = []
    line = 1
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "\n":
            line += 1
            i += 1
            continue
        m = _TOKEN.match(text, i)
        if not m:
            raise RuleError(f"unexpected character {text[i]!r}", line)
        raw = m.group(0)
        i = m.end()
        if raw.isspace() or raw.startswith("#"):
            # comments may contain no newline (newline consumed above)
            continue
        if raw.startswith('"'):
            try:
                val = bytes(raw, "utf-8").decode("unicode_escape")
                # the above is too aggressive; decode the quoted string properly
                val = _unquote(raw)
            except Exception as e:
                raise RuleError(f"bad string {raw}", line) from e
            toks.append(Tok("str", val, line))
        elif re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", raw):
            toks.append(Tok("num", raw, line))
        elif raw in OPS:
            toks.append(Tok("op", raw, line))
        elif raw == ",":
            toks.append(Tok("comma", raw, line))
        elif raw == "-":
            toks.append(Tok("dash", raw, line))
        else:
            toks.append(Tok("word", raw, line))
    toks.append(Tok("eof", "", line))
    return toks


def _unquote(raw: str) -> str:
    if len(raw) < 2 or raw[0] != '"' or raw[-1] != '"':
        raise ValueError("not a string")
    out = []
    i = 1
    while i < len(raw) - 1:
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw) - 1:
            nxt = raw[i + 1]
            out.append({"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class _P:
    def __init__(self, toks: list[Tok]):
        self.toks = toks
        self.i = 0

    @property
    def cur(self) -> Tok:
        return self.toks[self.i]

    def peek_low(self) -> str:
        return self.cur.low()

    def line(self) -> int:
        return self.cur.line

    def eat(self, *kinds_or_words) -> Tok:
        t = self.cur
        if not kinds_or_words:
            self.i += 1
            return t
        for k in kinds_or_words:
            if t.kind == k or t.low() == k:
                self.i += 1
                return t
        want = "|".join(kinds_or_words)
        raise RuleError(f"expected {want}, got {t.value!r}", t.line)

    def try_eat(self, *kinds_or_words) -> Tok | None:
        t = self.cur
        for k in kinds_or_words:
            if t.kind == k or t.low() == k:
                self.i += 1
                return t
        return None

    def at_rule_boundary(self) -> bool:
        return self.cur.kind == "eof" or self.peek_low() == "rule"


def _parse_days(p: _P) -> list[int]:
    days: set[int] = set()
    if p.peek_low() in ("daily", "everyday", "all"):
        p.eat()
        return list(range(7))
    while True:
        t = p.cur
        key = t.low()
        # tokenizer may keep "mon-fri" as one word because '-' is allowed
        if key not in DAYS and "-" in key:
            a_s, b_s = key.split("-", 1)
            if a_s not in DAYS or b_s not in DAYS:
                raise RuleError(f"expected weekday, got {t.value!r}", t.line)
            p.eat()
            a, b = DAYS[a_s], DAYS[b_s]
            if a <= b:
                days.update(range(a, b + 1))
            else:
                days.update(list(range(a, 7)) + list(range(0, b + 1)))
        elif key not in DAYS:
            raise RuleError(f"expected weekday, got {t.value!r}", t.line)
        else:
            a = DAYS[key]
            p.eat()
            if p.try_eat("dash", "-"):
                t2 = p.cur
                if t2.low() not in DAYS:
                    raise RuleError(f"expected weekday after '-', got {t2.value!r}", t2.line)
                b = DAYS[t2.low()]
                p.eat()
                if a <= b:
                    days.update(range(a, b + 1))
                else:
                    days.update(list(range(a, 7)) + list(range(0, b + 1)))
            else:
                days.add(a)
        if not p.try_eat("comma"):
            break
    return sorted(days)


def _parse_duration_tokens(p: _P) -> int:
    t = p.cur
    if t.kind == "num":
        p.eat()
        unit = "min"
        if p.cur.kind == "word" and _DUR_RE.match("1" + p.cur.low()):
            # word like min, minutes, h
            unit = p.eat().low()
        return parse_duration_s(t.value + unit)
    if t.kind == "word" and _DUR_RE.match(t.low()):
        p.eat()
        return parse_duration_s(t.value)
    raise RuleError(f"expected duration, got {t.value!r}", t.line)


def _parse_time_span(p: _P) -> tuple[int, int]:
    t = p.cur
    m = _TIME_RE.match(t.value)
    if not m:
        raise RuleError(f"expected HH:MM-HH:MM, got {t.value!r}", t.line)
    p.eat()
    t0 = _parse_hhmm(m.group(1), m.group(2))
    if m.group(3) is not None:
        t1 = _parse_hhmm(m.group(3), m.group(4))
        return t0, t1
    if p.try_eat("dash", "-"):
        t2 = p.cur
        m2 = _TIME_RE.match(t2.value)
        if not m2 or m2.group(3) is not None:
            raise RuleError(f"expected HH:MM, got {t2.value!r}", t2.line)
        p.eat()
        t1 = _parse_hhmm(m2.group(1), m2.group(2))
        return t0, t1
    raise RuleError("expected a time range HH:MM-HH:MM", t.line)


def _parse_condition(p: _P) -> Condition:
    kw = p.peek_low()
    if kw in ("time", "at"):
        p.eat()
        p.try_eat("in", "between")
        t0, t1 = _parse_time_span(p)
        return Condition(kind="time", t0=t0, t1=t1)
    if kw in ("day", "days", "weekday", "weekdays", "on"):
        # "on" is also used as a value; only treat as day-intro if next is a weekday or "in"
        if kw == "on":
            nxt = p.toks[p.i + 1] if p.i + 1 < len(p.toks) else None
            if nxt is None or (nxt.low() not in DAYS and nxt.low() not in ("in", "daily", "everyday", "all")):
                raise RuleError("expected a condition", p.line())
        p.eat()
        p.try_eat("in", "is")
        return Condition(kind="day", days=_parse_days(p))
    if kw not in SENSORS:
        raise RuleError(f"unknown sensor or condition '{p.cur.value}'", p.line())
    sensor = p.eat().low()
    if p.cur.kind != "op":
        raise RuleError(f"expected operator after {sensor}", p.line())
    op = p.eat().value
    # value: number or on/off for ac_on
    if p.peek_low() in ONOFF:
        val = 1.0 if p.eat().low() == "on" else 0.0
    elif p.cur.kind == "num":
        val = float(p.eat().value)
    else:
        raise RuleError(f"expected a value after {op}", p.line())
    for_s = 0
    if p.peek_low() == "for":
        p.eat()
        for_s = _parse_duration_tokens(p)
    return Condition(kind="sensor", sensor=sensor, op=op, value=val, for_s=for_s)


def _parse_action_item(p: _P) -> dict:
    kw = p.peek_low()
    if kw in ("power", "ac"):
        p.eat()
        v = p.eat()
        if v.low() not in ONOFF:
            raise RuleError("power expects on or off", v.line)
        return {"power": v.low()}
    if kw in ONOFF and kw in ("on", "off"):
        # bare "on" / "off" / "poweron" already handled; allow "then on"
        p.eat()
        return {"power": kw}
    if kw == "mode":
        p.eat()
        v = p.eat()
        if v.low() not in MODES:
            raise RuleError(f"mode expects {'|'.join(MODES)}", v.line)
        return {"mode": v.low()}
    if kw in ("set", "temp", "setpoint", "temperature"):
        p.eat()
        if p.peek_low() == "to":
            p.eat()
        if p.cur.kind != "num":
            raise RuleError("set expects a number", p.line())
        n = float(p.eat().value)
        if n != int(n) or not (16 <= int(n) <= 32):
            raise RuleError("setpoint must be an integer 16–32 °C", p.line())
        return {"set": int(n)}
    if kw == "fan":
        p.eat()
        v = p.eat()
        if v.low() not in FANS:
            raise RuleError(f"fan expects {'|'.join(FANS)}", v.line)
        return {"fan": v.low()}
    if kw == "swing":
        p.eat()
        v = p.eat()
        if v.low() not in ONOFF:
            raise RuleError("swing expects on or off", v.line)
        return {"swing": v.low()}
    if kw == "sleep":
        p.eat()
        v = p.eat()
        if v.low() not in ONOFF:
            raise RuleError("sleep expects on or off", v.line)
        return {"sleep": v.low()}
    raise RuleError(f"unknown action '{p.cur.value}'", p.line())


def _parse_action(p: _P) -> Action:
    parts: dict = {}
    while True:
        item = _parse_action_item(p)
        parts.update(item)
        if not p.try_eat("comma") and p.peek_low() != "and":
            # allow "then power on mode cool" without commas
            if p.peek_low() in ("power", "ac", "mode", "set", "temp", "setpoint",
                                "temperature", "fan", "swing", "sleep"):
                continue
            break
        if p.peek_low() == "and":
            p.eat()
    act = Action.from_json(parts)
    if act.is_empty():
        raise RuleError("empty THEN action", p.line())
    return act


def _parse_rule_body(p: _P) -> Rule:
    start = p.line()
    p.eat("rule")
    if p.cur.kind != "str":
        raise RuleError('expected a quoted name after rule, e.g. rule "too hot"', p.line())
    name = p.eat("str").value.strip()
    if not name:
        raise RuleError("rule name is empty", start)
    if len(name) > 80:
        raise RuleError("rule name is too long (max 80)", start)
    pri = 0
    enabled = True
    conditions: list[Condition] | None = None
    action: Action | None = None
    hyst = None
    min_on = 0
    min_off = 0
    seen = set()

    def mark(k):
        if k in seen:
            raise RuleError(f"duplicate field '{k}'", p.line())
        seen.add(k)

    while not p.at_rule_boundary():
        kw = p.peek_low()
        if kw in ("pri", "priority"):
            mark("pri")
            p.eat()
            if p.cur.kind != "num":
                raise RuleError("pri expects a number", p.line())
            pri = int(float(p.eat().value))
            if not (-1000 <= pri <= 1000):
                raise RuleError("pri out of range -1000..1000", p.line())
        elif kw == "enabled":
            mark("enabled")
            p.eat()
            v = p.eat().low()
            if v in ("yes", "true", "on", "1"):
                enabled = True
            elif v in ("no", "false", "off", "0"):
                enabled = False
            else:
                raise RuleError("enabled expects yes or no", p.line())
        elif kw in ("if", "when"):
            mark("if")
            p.eat()
            conds = [_parse_condition(p)]
            while p.peek_low() == "and":
                p.eat()
                conds.append(_parse_condition(p))
            conditions = conds
        elif kw == "then":
            mark("then")
            p.eat()
            action = _parse_action(p)
        elif kw in ("hysteresis", "hyst"):
            mark("hysteresis")
            p.eat()
            if p.cur.kind != "num":
                raise RuleError("hysteresis expects a number", p.line())
            hyst = float(p.eat().value)
            if not (0 <= hyst <= 10):
                raise RuleError("hysteresis must be 0–10", p.line())
        elif kw in ("min-on", "min_on", "minon"):
            mark("min-on")
            p.eat()
            min_on = _parse_duration_tokens(p)
        elif kw in ("min-off", "min_off", "minoff"):
            mark("min-off")
            p.eat()
            min_off = _parse_duration_tokens(p)
        else:
            raise RuleError(f"unexpected token {p.cur.value!r} in rule '{name}'", p.line())

    if not conditions:
        raise RuleError(f"rule '{name}' is missing IF", start)
    if action is None:
        raise RuleError(f"rule '{name}' is missing THEN", start)
    return Rule(
        name=name, priority=pri, enabled=enabled,
        conditions=conditions, action=action,
        hysteresis=hyst, min_on_s=min_on, min_off_s=min_off,
        line=start,
    )


def parse_rules(text: str) -> list[Rule]:
    if text is None:
        raise RuleError("missing text")
    # strip BOM / normalize newlines
    src = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not src:
        return []
    p = _P(tokenize(src))
    rules: list[Rule] = []
    names = set()
    while p.cur.kind != "eof":
        if p.peek_low() != "rule":
            raise RuleError(f"expected 'rule', got {p.cur.value!r}", p.line())
        r = _parse_rule_body(p)
        key = r.name.casefold()
        if key in names:
            raise RuleError(f"duplicate rule name '{r.name}'", r.line)
        names.add(key)
        r.source = ""  # filled by render
        rules.append(r)
    for r in rules:
        r.source = render_rule(r)
    return rules


def parse_one(text: str) -> Rule:
    rules = parse_rules(text)
    if len(rules) != 1:
        raise RuleError(f"expected exactly one rule, got {len(rules)}")
    return rules[0]


def validate_text(text: str) -> dict:
    try:
        rules = parse_rules(text)
    except RuleError as e:
        return {"ok": False, **e.to_dict(), "rules": []}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "line": None, "rules": []}
    return {"ok": True, "error": None, "line": None, "rules": [r.to_json() for r in rules],
            "text": "\n\n".join(r.source or render_rule(r) for r in rules)}


# --------------------------------------------------------------------------- render (canonical text)
def _fmt_days(days: list[int]) -> str:
    days = sorted(set(days))
    if days == list(range(7)):
        return "daily"
    # compress ranges
    parts = []
    i = 0
    while i < len(days):
        j = i
        while j + 1 < len(days) and days[j + 1] == days[j] + 1:
            j += 1
        if j - i >= 2:
            parts.append(f"{DAY_RANGE_NAMES[days[i]]}-{DAY_RANGE_NAMES[days[j]]}")
        else:
            for k in range(i, j + 1):
                parts.append(DAY_RANGE_NAMES[days[k]])
        i = j + 1
    return ",".join(parts)


def _fmt_hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _fmt_cond(c: Condition) -> str:
    if c.kind == "time":
        return f"time in {_fmt_hhmm(c.t0 or 0)}-{_fmt_hhmm(c.t1 or 0)}"
    if c.kind == "day":
        return f"day in {_fmt_days(c.days or list(range(7)))}"
    val: Any = c.value
    if c.sensor == "ac_on" and c.value in (0, 1, 0.0, 1.0):
        val = "on" if c.value else "off"
    elif isinstance(val, float) and val == int(val):
        val = int(val)
    s = f"{c.sensor} {c.op} {val}"
    if c.for_s:
        s += f" for {format_duration(c.for_s)}"
    return s


def _fmt_action(a: Action) -> str:
    parts = []
    if a.power:
        parts.append(f"power {a.power}")
    if a.mode:
        parts.append(f"mode {a.mode}")
    if a.set is not None:
        parts.append(f"set {a.set}")
    if a.fan:
        parts.append(f"fan {a.fan}")
    if a.swing:
        parts.append(f"swing {a.swing}")
    if a.sleep:
        parts.append(f"sleep {a.sleep}")
    return ", ".join(parts) or "power on"


def render_rule(r: Rule) -> str:
    lines = [f'rule "{r.name}"']
    if r.priority:
        lines.append(f"pri {r.priority}")
    if not r.enabled:
        lines.append("enabled no")
    lines.append("if " + " and ".join(_fmt_cond(c) for c in r.conditions))
    lines.append("then " + _fmt_action(r.action))
    if r.hysteresis:
        # keep one decimal if needed
        h = r.hysteresis
        hs = str(int(h)) if float(h) == int(h) else str(h)
        lines.append(f"hysteresis {hs}")
    if r.min_on_s:
        lines.append(f"min-on {format_duration(r.min_on_s)}")
    if r.min_off_s:
        lines.append(f"min-off {format_duration(r.min_off_s)}")
    return "\n".join(lines)


def render_rules(rules: Iterable[Rule]) -> str:
    return "\n\n".join(render_rule(r) for r in rules)


# --------------------------------------------------------------------------- evaluation
def _cmp(op: str, left: float, right: float) -> bool:
    if op == ">=":
        return left >= right
    if op == "<=":
        return left <= right
    if op == ">":
        return left > right
    if op == "<":
        return left < right
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    return False


def _hyst_threshold(op: str, value: float, hyst: float, was_true: bool) -> tuple[str, float]:
    """Adjust the comparison when the condition was already true.

    For >= / > : stay true until left < value - hyst (use < vs value-hyst).
    For <= / < : stay true until left > value + hyst.
    == / != are unchanged (hysteresis is not well-defined).
    """
    if not was_true or hyst <= 0:
        return op, value
    if op in (">=", ">"):
        return ">=", value - hyst
    if op in ("<=", "<"):
        return "<=", value + hyst
    return op, value


def _in_time_window(minutes: int, t0: int, t1: int) -> bool:
    if t0 == t1:
        return True  # 24h window
    if t0 < t1:
        return t0 <= minutes < t1
    return minutes >= t0 or minutes < t1


def eval_sensor_instant(cond: Condition, value: float | None, was_true: bool,
                        hyst: float | None) -> bool:
    if value is None:
        return False
    op, thr = cond.op, cond.value
    if op is None or thr is None:
        return False
    if hyst:
        op, thr = _hyst_threshold(op, float(thr), float(hyst), was_true)
    return _cmp(op, float(value), float(thr))


def eval_non_sensor(cond: Condition, ts: int) -> bool:
    minutes, wd, _ = _taipei_parts(ts)
    if cond.kind == "time":
        return _in_time_window(minutes, int(cond.t0 or 0), int(cond.t1 or 0))
    if cond.kind == "day":
        days = cond.days if cond.days is not None else list(range(7))
        return wd in days
    return False


def _lookup(sample: dict, sensor: str) -> float | None:
    if sample is None or sensor not in sample or sample[sensor] is None:
        return None
    try:
        return float(sample[sensor])
    except (TypeError, ValueError):
        return None


def condition_holds(cond: Condition, ts: int, snapshot: dict,
                    history: list[dict], was_true: bool,
                    hyst: float | None) -> bool:
    """history is a list of dicts with at least 'ts' and sensor keys, sorted by ts, covering <= ts."""
    if cond.kind in ("time", "day"):
        return eval_non_sensor(cond, ts)
    if cond.kind != "sensor":
        return False
    now_val = _lookup(snapshot, cond.sensor)
    if not eval_sensor_instant(cond, now_val, was_true, hyst):
        return False
    if not cond.for_s:
        return True
    start = ts - cond.for_s
    # Evidence must cover the start of the window: a sample at or before
    # `start` (within slack) is required. A first sample *after* start is
    # not enough — we would be short of N minutes of proof.
    slack = 90
    covered = False
    for s in history:
        t = int(s.get("ts") or 0)
        if t < start - slack:
            continue
        if t <= start:
            covered = True
        if t < start:
            continue
        if t > ts:
            break
        val = _lookup(s, cond.sensor)
        if not eval_sensor_instant(cond, val, was_true, hyst):
            return False
    return covered


def rule_matches(rule: Rule, ts: int, snapshot: dict, history: list[dict],
                 was_true: bool) -> bool:
    hyst = rule.hysteresis
    return all(condition_holds(c, ts, snapshot, history, was_true, hyst)
               for c in rule.conditions)


@dataclass
class Safety:
    min_on_s: int = 20 * 60
    min_off_s: int = 15 * 60
    cooldown_s: int = 60

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict | None) -> "Safety":
        d = d or {}
        def _clamp(name, default, lo, hi):
            try:
                v = int(d.get(name, default))
            except (TypeError, ValueError):
                v = default
            return max(lo, min(hi, v))
        return cls(
            min_on_s=_clamp("min_on_s", 20 * 60, 0, 6 * 3600),
            min_off_s=_clamp("min_off_s", 15 * 60, 0, 6 * 3600),
            cooldown_s=_clamp("cooldown_s", 60, 0, 3600),
        )


def default_state() -> dict:
    return {
        "power": "off",
        "mode": "cool",
        "set": 26,
        "fan": "auto",
        "swing": "off",
        "sleep": "off",
    }


def merge_action(state: dict, action: Action) -> dict:
    out = dict(default_state())
    out.update({k: v for k, v in (state or {}).items() if v is not None})
    a = action.to_json() if isinstance(action, Action) else dict(action or {})
    for k, v in a.items():
        if v is not None:
            out[k] = v
    if out.get("set") is not None:
        try:
            out["set"] = int(out["set"])
        except (TypeError, ValueError):
            out["set"] = 26
    return out


def states_equal(a: dict, b: dict) -> bool:
    keys = ("power", "mode", "set", "fan", "swing", "sleep")
    aa, bb = a or {}, b or {}
    return all(aa.get(k) == bb.get(k) for k in keys)


def safety_block(safety: Safety, last_state: dict, last_send_ts: int | None,
                 last_power_change_ts: int | None, new_state: dict, now: int,
                 rule_min_on: int = 0, rule_min_off: int = 0) -> tuple[str | None, int]:
    """Return (reason, remain_s) if the send should be deferred, else (None, 0)."""
    min_on = max(safety.min_on_s, int(rule_min_on or 0))
    min_off = max(safety.min_off_s, int(rule_min_off or 0))
    last_power = (last_state or {}).get("power") or "off"
    new_power = (new_state or {}).get("power") or "off"
    if last_send_ts is not None and safety.cooldown_s and now - int(last_send_ts) < safety.cooldown_s:
        remain = int(safety.cooldown_s) - (now - int(last_send_ts))
        return "cooldown", max(0, remain)
    if new_power != last_power:
        anchor = int(last_power_change_ts or last_send_ts or 0)
        if last_power == "on" and new_power == "off" and min_on and anchor and now - anchor < min_on:
            return "min-on", max(0, min_on - (now - anchor))
        if last_power == "off" and new_power == "on" and min_off and anchor and now - anchor < min_off:
            return "min-off", max(0, min_off - (now - anchor))
    return None, 0


@dataclass
class EvalEvent:
    ts: int
    rule: str | None
    reason: str  # fire | skip-same | deferred | none
    detail: str = ""
    action: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return asdict(self)


def evaluate_tick(
    rules: list[Rule],
    ts: int,
    snapshot: dict,
    history: list[dict],
    last_state: dict,
    eval_state: dict,
    safety: Safety,
) -> tuple[dict, dict, EvalEvent | None]:
    """Pick the highest-priority matching enabled rule and maybe propose a send.

    eval_state keys:
      last_send_ts, last_power_change_ts, last_state,
      cond_true: {rule_name: bool}
    Returns (new_eval_state, proposed_state_or_last, event_or_none).
    """
    evs = dict(eval_state or {})
    cond_true = dict(evs.get("cond_true") or {})
    last_state = merge_action(default_state(), Action.from_json(last_state or evs.get("last_state") or {}))
    last_send_ts = evs.get("last_send_ts")
    last_power_change_ts = evs.get("last_power_change_ts")

    ranked = sorted(
        [r for r in rules if r.enabled],
        key=lambda r: (-int(r.priority), r.name.casefold()),
    )
    chosen: Rule | None = None
    for r in ranked:
        was = bool(cond_true.get(r.name, False))
        ok = rule_matches(r, ts, snapshot, history, was)
        cond_true[r.name] = ok
        if ok and chosen is None:
            chosen = r
    # disabled / non-ranked rules: do not update their was_true? still update all
    for r in rules:
        if r.name not in cond_true:
            cond_true[r.name] = False

    evs["cond_true"] = cond_true
    evs["last_state"] = last_state
    if chosen is None:
        return evs, last_state, None

    proposed = merge_action(last_state, chosen.action)
    if states_equal(proposed, last_state):
        return evs, last_state, EvalEvent(
            ts=ts, rule=chosen.name, reason="skip-same",
            detail="state already matches", action=chosen.action.to_json(),
            state=last_state,
        )
    blocked, remain_s = safety_block(
        safety, last_state, last_send_ts, last_power_change_ts, proposed, ts,
        chosen.min_on_s, chosen.min_off_s,
    )
    if blocked:
        return evs, last_state, EvalEvent(
            ts=ts, rule=chosen.name, reason="deferred",
            detail=blocked, action=chosen.action.to_json(), state=last_state,
        )
    evs["last_send_ts"] = ts
    if proposed.get("power") != last_state.get("power"):
        evs["last_power_change_ts"] = ts
    evs["last_state"] = proposed
    return evs, proposed, EvalEvent(
        ts=ts, rule=chosen.name, reason="fire",
        detail="rule matched", action=chosen.action.to_json(), state=proposed,
    )


def needed_lookback_s(rules: Iterable[Rule]) -> int:
    n = 0
    for r in rules:
        for c in r.conditions:
            if c.for_s:
                n = max(n, c.for_s)
    return n + 180  # slack for coverage


def simulate(
    rules: list[Rule],
    series: list[dict],
    safety: Safety | None = None,
    initial_state: dict | None = None,
    start_ts: int | None = None,
    end_ts: int | None = None,
) -> dict:
    """Walk a historical series (sorted dicts with ts + sensors) and record fires.

    Only 'fire' events are returned by default, plus a summary.
    """
    safety = safety or Safety()
    series = sorted((s for s in series if "ts" in s), key=lambda s: int(s["ts"]))
    if start_ts is not None:
        series = [s for s in series if int(s["ts"]) >= int(start_ts)]
    if end_ts is not None:
        series = [s for s in series if int(s["ts"]) <= int(end_ts)]
    evs = {
        "last_send_ts": None,
        "last_power_change_ts": None,
        "last_state": merge_action(default_state(), Action.from_json(initial_state or {})),
        "cond_true": {},
    }
    state = evs["last_state"]
    fires: list[dict] = []
    deferred = 0
    skipped = 0
    history: list[dict] = []
    lookback = needed_lookback_s(rules)
    for s in series:
        ts = int(s["ts"])
        history.append(s)
        # trim
        cut = ts - lookback
        if len(history) > 4 and int(history[0]["ts"]) < cut:
            history = [h for h in history if int(h["ts"]) >= cut]
        evs, state, event = evaluate_tick(rules, ts, s, history, state, evs, safety)
        if not event:
            continue
        if event.reason == "fire":
            fires.append(event.to_json())
        elif event.reason == "deferred":
            deferred += 1
        elif event.reason == "skip-same":
            skipped += 1
    return {
        "ok": True,
        "points": len(series),
        "fires": fires,
        "fire_count": len(fires),
        "deferred_count": deferred,
        "skipped_same": skipped,
        "final_state": state,
    }


# Useful example templates (disabled by default when installed)
EXAMPLES = '''# Examples — copy into the editor or use the Templates button.
# Sensors temp/hum are real; tvoc/eco2/aqi/lux are labelled DEMO until wired.

rule "Too hot: turn on"
pri 20
enabled no
if temp >= 28 for 10 min
then power on, mode cool, set 26, fan auto
hysteresis 1
min-on 20 min
min-off 15 min

rule "Cool enough: turn off"
pri 10
enabled no
if temp <= 25 for 15 min
then power off
hysteresis 1
min-on 20 min

rule "Weeknight off"
pri 40
enabled no
if time in 23:00-07:00 and day in mon-fri
then power off
'''
