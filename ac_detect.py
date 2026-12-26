#!/usr/bin/env python3
"""AC-run detector v3 (dev, t44u).

v3 = v2 + a pull-down evidence gate (ACParams.pd_*): a run is kept only if it
contains a genuine compressor-style pull-down - fast (C per 15 min), sustained
(C per hour) and dehumidifying (absolute-humidity drop per hour). Slow overnight
natural cooling never has all three. The v2 state machine is unchanged; the
gate only sits in accept_run().

v2 notes:

Design goals (from owner heuristics + prior physics notes):
  1. Sharp pull-down that looks unlike natural cooling (dT + usually dAH).
  2. Reject short runs (default >= 25 min).
  3. Prefer / confirm with sustained sawtooth hold when present.
  4. Require enough peak-to-trough span so shallow weather / exp-decay is not AC.
  5. Tunable params in one place; full-scan only (no incremental cache).

This module is intentionally independent of dht-web/server.py.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import List, Optional, Sequence, Tuple

Run = List[int]  # [start_ts, end_ts]


@dataclass
class ACParams:
    bin_s: int = 60
    gap_s: int = 300
    min_run_s: int = 1500          # 25 min — owner default
    short_run_s: int = 2700        # <45 min needs stronger evidence
    merge_gap_s: int = 1800        # bridge brief gaps / setpoint bumps
    max_run_s: int = 57600         # 16 h — overnight AC; longer ≈ stuck natural cool

    # pull-down (15-bin ≈ 15 min window on 60s bins)
    drop_win: int = 15
    dT_fast: float = -0.55         # °C over drop_win
    dAH_fast: float = -0.45        # g/m^3 over drop_win (optional helper)
    dT_very_fast: float = -0.90    # AH not required
    onset_lookback: int = 25       # bins to search peak before trigger

    # confirm pull-down before declaring ON
    observe_max_bins: int = 50     # abandon candidate after this
    confirm_drop: float = 0.90     # total °C from onset peak
    confirm_ah_drop: float = 0.50
    confirm_deep: float = 1.40

    # peak-to-trough span gates (natural weather cool is shallow)
    min_span: float = 2.00         # reject runs with < ~2°C high–low
    min_span_nosaw: float = 3.00   # without clear sawtooth, need deeper span
    t_floor: float = 18.0          # reject sensor glitches below this

    # sawtooth / hold
    osc_on: float = 0.12           # SMA of |T - slow baseline|
    osc_off: float = 0.08
    prom_min: float = 0.20         # prominent trough/peak
    cycle_period_lo: int = 6       # bins (~6–30 min half-cycles)
    cycle_period_hi: int = 30

    # end of run
    idle_bins_off: int = 35        # no trough for this long → suspect off
    warm_above_peak: float = 0.35
    suspect_confirm_bins: int = 25
    ambient_hi: float = 29.6       # climbing here hard-confirms off

    # secondary gate: a confirmed run should show either strong pulldown
    # or enough sawtooth during the hold
    min_troughs_in_run: int = 2
    require_ah_or_saw: bool = True

    # v3 pull-down evidence gate (t44u). A real AC run contains, somewhere in
    # it, a window where the room falls quickly, keeps falling for an hour, and
    # is dried. Measured on 29 real AC runs (Sep-Nov 2026) the weakest values
    # were 1.46 C/15 min, 2.36 C/h and 3.18 g/m^3/h; the natural night of
    # 2026-12-02 had 0.27, 1.49 and 0.49 (humidity rising). Thresholds sit
    # between the two groups with ~20% margin to the real-AC side.
    pd_gate: bool = True
    pd_drop15: float = 1.20        # C fall inside a 15-min window
    pd_drop60: float = 2.00        # C fall inside a 60-min window
    pd_ah60: float = 2.50          # g/m^3 absolute-humidity fall inside the same hour
    pd_lead_bins: int = 10         # also look this far before the onset peak


DEFAULTS = ACParams()


def calc_ah(t: float, rh: float) -> float:
    es = 6.112 * math.exp((17.67 * t) / (t + 243.5))
    e = (rh / 100.0) * es
    return (216.7 * e) / (t + 273.15)


def sma(arr: Sequence[float], w: int) -> List[float]:
    n, half = len(arr), w // 2
    out = [0.0] * n
    for i in range(n):
        a, b = max(0, i - half), min(n, i + half + 1)
        out[i] = sum(arr[a:b]) / (b - a)
    return out


def find_prominent_extrema(sT: Sequence[float], min_prom: float, half_win: int = 3):
    n = len(sT)
    troughs, peaks = [], []
    for i in range(half_win + 1, n - half_win - 1):
        if sT[i] <= min(sT[i - half_win:i]) and sT[i] <= min(sT[i + 1:i + half_win + 1]):
            lp = max(sT[max(0, i - 18):i])
            rp = max(sT[i + 1:min(n, i + 19)])
            if (lp - sT[i] >= min_prom) and (rp - sT[i] >= min_prom * 0.8):
                troughs.append(i)
        elif sT[i] >= max(sT[i - half_win:i]) and sT[i] >= max(sT[i + 1:i + half_win + 1]):
            lt = min(sT[max(0, i - 18):i])
            rt = min(sT[i + 1:min(n, i + 19)])
            if (sT[i] - lt >= min_prom) and (sT[i] - rt >= min_prom * 0.8):
                peaks.append(i)
    return troughs, peaks


def peak_before(T: Sequence[float], idx: int, lookback: int) -> int:
    pk = idx
    for j in range(max(0, idx - lookback), idx + 1):
        if T[j] >= T[pk]:
            pk = j
    return pk


def bin_rows(rows: Sequence[Tuple[int, float, float]], p: ACParams):
    segs, cur, acc, bt, last = [], [], [], None, None

    def flush():
        if acc:
            cur.append((bt, sum(a[0] for a in acc) / len(acc),
                        sum(a[1] for a in acc) / len(acc)))

    for ts, t, h in rows:
        if last is not None and ts - last > p.gap_s:
            flush(); acc.clear()
            if len(cur) > 10:
                segs.append(cur)
            cur = []
        b = (ts // p.bin_s) * p.bin_s
        if bt is None:
            bt = b
        if b != bt:
            flush(); acc.clear(); bt = b
        acc.append((t, h)); last = ts
    flush()
    if len(cur) > 10:
        segs.append(cur)
    return segs


def _runs_on_seg(seg, p: ACParams) -> Tuple[List[Run], Optional[int]]:
    n = len(seg)
    if n < 30:
        return [], None
    ts = [x[0] for x in seg]
    T = [x[1] for x in seg]
    H = [x[2] for x in seg]
    AH = [calc_ah(T[i], H[i]) for i in range(n)]
    sT = [(T[max(0, i - 1)] + T[i] + T[min(n - 1, i + 1)]) / 3.0 for i in range(n)]
    smT = sma(T, 9)
    smAH = sma(AH, 9)
    baseT = sma(T, 31)
    oscT = sma([abs(T[i] - baseT[i]) for i in range(n)], 21)
    troughs, peaks = find_prominent_extrema(sT, p.prom_min)
    trough_set, peak_set = set(troughs), set(peaks)

    def ch(a, i, k):
        return a[i] - a[max(0, i - k)]

    state = "OFF"
    cand = onset = last_tr = sus_end = sus_i = None
    recent_tr, recent_pk = [], []
    runs: List[Run] = []
    # per-candidate diagnostics for the secondary gate
    cand_ah0 = None
    run_trough_count = 0
    run_max_osc = 0.0
    run_osc_sum = 0.0
    run_osc_n = 0
    run_total_drop = 0.0
    run_t_min = None

    def accept_run(s_idx, e_idx):
        nonlocal runs
        if s_idx is None or e_idx is None:
            return
        dur = ts[e_idx] - ts[s_idx]
        if dur < p.min_run_s:
            return
        if dur > p.max_run_s:
            return
        # Peak-to-trough span: shallow exp-decay / weather cool ≠ AC.
        if run_total_drop < p.min_span:
            return
        if run_t_min is not None and run_t_min < p.t_floor:
            return
        mean_osc = run_osc_sum / run_osc_n if run_osc_n else 0.0
        # Weather wiggles can make a few troughs; compressor hold has sustained osc.
        saw_ok = (
            run_trough_count >= p.min_troughs_in_run and mean_osc >= p.osc_off
        )
        strong_saw = (
            run_trough_count >= p.min_troughs_in_run + 2 and mean_osc >= p.osc_on
        )
        ah_ok = (
            cand_ah0 is not None
            and (cand_ah0 - smAH[min(e_idx, n - 1)]) >= p.confirm_ah_drop * 0.6
        )
        drop_ok = run_total_drop >= p.confirm_drop
        # Modest span without sustained sawtooth → natural overnight cool.
        if run_total_drop < p.min_span_nosaw and not strong_saw:
            return
        if p.require_ah_or_saw:
            if not (
                (drop_ok and ah_ok)
                or (drop_ok and saw_ok)
                or (strong_saw and run_trough_count >= p.min_troughs_in_run + 1)
            ):
                return
        # Short bursts: owner rarely runs AC < ~45 min — demand clear sawtooth or deep+AH.
        if dur < p.short_run_s:
            deep = run_total_drop >= p.confirm_deep
            if not (strong_saw or (deep and ah_ok)):
                return
        if p.pd_gate and not _pulldown_ok(s_idx, e_idx):
            return
        runs.append([ts[s_idx], ts[e_idx]])

    def _pulldown_ok(s_idx, e_idx):
        """True if some 60-min window inside [onset-lead, end] shows all of:
        smoothed-T fall >= pd_drop60, smoothed-AH fall >= pd_ah60, and a
        15-min smoothed-T fall >= pd_drop15 inside that same hour. Requiring
        them together stops a single spike plus slow drift from adding up."""
        lo = max(0, s_idx - p.pd_lead_bins)
        hi = min(n - 1, e_idx)
        for i in range(lo + 1, hi + 1):
            a = max(lo, i - 60)
            if smT[a] - smT[i] < p.pd_drop60:
                continue
            if smAH[a] - smAH[i] < p.pd_ah60:
                continue
            for j in range(a + 1, i + 1):
                if smT[max(a, j - 15)] - smT[j] >= p.pd_drop15:
                    return True
        return False

    for i in range(p.drop_win, n):
        dT = ch(smT, i, p.drop_win)
        dAH = ch(smAH, i, p.drop_win)
        chk = i - 3
        if chk in trough_set:
            recent_tr.append((chk, sT[chk]))
            if state in ("ON", "SUSPECT"):
                last_tr = chk
                run_trough_count += 1
                if state == "SUSPECT":
                    state = "ON"
                    sus_end = None
        if chk in peak_set:
            recent_pk.append((chk, sT[chk]))
        if state in ("OBSERVE", "ON", "SUSPECT"):
            run_max_osc = max(run_max_osc, oscT[i])
            run_osc_sum += oscT[i]
            run_osc_n += 1

        if state == "OFF":
            trig = (dT <= p.dT_fast and dAH <= p.dAH_fast) or (dT <= p.dT_very_fast)
            # natural night cooling is usually slower AND AH flat/rising;
            # the AH clause above already helps. Also allow sawtooth re-entry.
            reenter = (smT[i] <= 29.2 and oscT[i] >= p.osc_on and dT <= -0.25 and smAH[i] <= 18.5)
            if trig or reenter:
                cand = peak_before(T, i, p.onset_lookback)
                cand_ah0 = smAH[cand]
                run_trough_count = 0
                run_max_osc = oscT[i]
                run_osc_sum = oscT[i]
                run_osc_n = 1
                run_total_drop = 0.0
                run_t_min = T[cand]
                state = "OBSERVE"
                last_tr = i
                recent_tr, recent_pk = [], []

        elif state == "OBSERVE":
            run_total_drop = T[cand] - smT[i]
            run_t_min = min(run_t_min, T[i]) if run_t_min is not None else T[i]
            ah_drop = (cand_ah0 - smAH[i]) if cand_ah0 is not None else 0.0
            # Soft path used to confirm at ~0.55°C + brief osc — that matches
            # natural exp-decay. Require a real pulldown (confirm_drop) now.
            ok = (
                run_total_drop >= p.confirm_deep
                or (run_total_drop >= p.confirm_drop and (
                    ah_drop >= p.confirm_ah_drop or oscT[i] >= p.osc_on
                ))
            )
            if ok:
                state = "ON"
                onset = cand
                last_tr = i
            elif (i - cand) > p.observe_max_bins and dT >= -0.12 and run_total_drop < p.confirm_drop:
                state = "OFF"
                cand = None

        elif state == "ON":
            run_total_drop = max(run_total_drop, T[onset] - smT[i])
            run_t_min = min(run_t_min, T[i]) if run_t_min is not None else T[i]
            if sT[i] - sT[max(0, i - 6)] <= -0.22:
                last_tr = i
            vtr = [v for idx, v in recent_tr if i - idx <= 60]
            vpk = [v for idx, v in recent_pk if i - idx <= 60]
            tr_lvl = min(vtr) if vtr else sT[last_tr if last_tr is not None else i]
            pk_lvl = max(vpk) if vpk else tr_lvl + 0.8
            idle = i - (last_tr if last_tr is not None else onset)
            if ((sT[i] - pk_lvl >= p.warm_above_peak and ch(smT, i, 15) >= 0.18 and sT[i] >= 28.0)
                    or (idle >= p.idle_bins_off and sT[i] >= tr_lvl + 0.55)):
                state = "SUSPECT"
                sus_end = last_tr if last_tr is not None else i
                sus_i = i

        elif state == "SUSPECT":
            run_t_min = min(run_t_min, T[i]) if run_t_min is not None else T[i]
            if sT[i] - sT[max(0, i - 6)] <= -0.22:
                state = "ON"
                last_tr = i
                sus_end = None
            else:
                dur = i - sus_i
                if dur >= p.suspect_confirm_bins or sT[i] >= p.ambient_hi or (
                        dur >= 18 and ch(smT, i, 15) >= 0.30):
                    accept_run(onset, sus_end if sus_end is not None else last_tr)
                    state = "OFF"
                    cand = onset = None

    open_start = None
    if state in ("ON", "SUSPECT") and onset is not None:
        open_start = ts[onset]
        # close into runs for offline eval (segment end ≈ appliance still on)
        end_idx = sus_end if state == "SUSPECT" and sus_end is not None else (
            last_tr if last_tr is not None else n - 1)
        accept_run(onset, end_idx)
        # if accepted, clear open
        if runs and runs[-1][0] == ts[onset]:
            open_start = None

    return runs, open_start


def merge_runs(runs: List[Run], p: ACParams) -> List[Run]:
    if not runs:
        return []
    out = []
    for s, e in sorted(runs):
        if out and s - out[-1][1] <= p.merge_gap_s:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [[s, e] for s, e in out if e - s >= p.min_run_s]


def detect(rows: Sequence[Tuple[int, float, float]], params: Optional[ACParams] = None):
    p = params or DEFAULTS
    runs: List[Run] = []
    open_start = None
    segs = bin_rows(rows, p)
    for k, seg in enumerate(segs):
        r, op = _runs_on_seg(seg, p)
        runs.extend(r)
        if k == len(segs) - 1:
            open_start = op
    return merge_runs(runs, p), open_start, asdict(p)
