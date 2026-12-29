/* Per-plot types: option defaults, styled lines, bars, pie slices and safe text blocks.
   page.js owns the time axis and the data; this file only aggregates and draws. */
(function (G) {
  "use strict";

  /* Keep in step with CHART_TYPES in roomiot/page_schema.py */
  const DEFAULTS = {
    line: { dash: "solid", width: 1.7, marker: "none", marker_size: 3, opacity: 1, fill: false },
    bar: { bucket: 0, agg: "avg", layout: "group", opacity: 0.85, zero: true },
    candle: { bucket: 0 },
    pie: { agg: "avg", hole: 0, labels: "both", opacity: 1 },
    text: { size: "m", align: "left", hide_title: false, text: "", color: "" },
  };
  const BUCKETS = [0, 300, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400];
  const PALETTE = ["#2563eb", "#e0663d", "#16a34a", "#9333ea", "#d4a017", "#0891b2", "#db2777", "#65a30d"];
  const NEUTRAL = "#94a3b8";
  const MAX_SLICES = 8;

  function typeOf(ch) { return ch && Object.prototype.hasOwnProperty.call(DEFAULTS, ch.type) ? ch.type : "line"; }
  function isPanel(ch) { const t = typeOf(ch); return t === "pie" || t === "text"; }
  function opts(ch) { return Object.assign({}, DEFAULTS[typeOf(ch)], (ch && ch.style) || {}); }
  function lineOpts(ch, key) {
    if (!ch || (!ch.style && !ch.series_style)) return null;
    const own = ch.series_style && ch.series_style[key];
    if (!ch.style && !own) return null;
    return Object.assign({}, DEFAULTS.line, ch.style || {}, own || {});
  }
  const isNum = (v) => typeof v === "number" && Number.isFinite(v);

  /* ---------------- styled lines ---------------- */
  function dashFor(kind, w) {
    if (kind === "dashed") return [Math.max(5, w * 4), Math.max(4, w * 2.5)];
    if (kind === "dotted") return [0.01, Math.max(3.5, w * 2.5)];
    return [];
  }

  function markerPath(g, shape, x, y, r) {
    if (shape === "circle") { g.moveTo(x + r, y); g.arc(x, y, r, 0, Math.PI * 2); }
    else if (shape === "square") g.rect(x - r * 0.9, y - r * 0.9, r * 1.8, r * 1.8);
    else if (shape === "diamond") { g.moveTo(x, y - r * 1.25); g.lineTo(x + r * 1.25, y); g.lineTo(x, y + r * 1.25); g.lineTo(x - r * 1.25, y); g.closePath(); }
    else if (shape === "triangle") { g.moveTo(x, y - r * 1.3); g.lineTo(x + r * 1.2, y + r * 0.9); g.lineTo(x - r * 1.2, y + r * 0.9); g.closePath(); }
    else if (shape === "cross") { g.moveTo(x - r, y - r); g.lineTo(x + r, y + r); g.moveTo(x + r, y - r); g.lineTo(x - r, y + r); }
  }

  /* Markers thin out on dense series. Anchored to time so they do not crawl while panning. */
  function markerPoints(pts, X, r, noLine, lo, hi) {
    const minPx = noLine ? Math.max(2, r) : Math.max(10, r * 4);
    const pxPerS = Math.abs(X(3600) - X(0)) / 3600 || 1;
    const out = [];
    let slot = null, last = -Infinity;
    for (let j = 0; j < pts.length; j++) {
      const x = X(pts[j][0]);
      if (x < lo - 2 * r) continue;
      if (x > hi + 2 * r) break;
      const s = Math.floor(pts[j][0] * pxPerS / (minPx * 1.5));
      if (s !== slot && x - last >= minPx * 0.75) { out.push(pts[j]); slot = s; last = x; }
    }
    return out;
  }

  /* geom: {X, Y, gapT, left, right, bottom} */
  function drawLine(g, pts, color, o, geom) {
    const { X, Y, gapT } = geom;
    const shape = o.dash === "none" && o.marker === "none" ? "circle" : o.marker;
    const segs = [];
    let seg = [];
    for (let j = 0; j < pts.length; j++) {
      if (j && pts[j][0] - pts[j - 1][0] > gapT && seg.length) { segs.push(seg); seg = []; }
      seg.push([X(pts[j][0]), Y(pts[j][1])]);
    }
    if (seg.length) segs.push(seg);
    g.save();
    g.fillStyle = color; g.strokeStyle = color;
    if (o.fill) {
      g.globalAlpha = 0.18 * o.opacity;
      segs.forEach((s) => {
        if (s.length < 2) return;
        g.beginPath(); g.moveTo(s[0][0], geom.bottom);
        s.forEach((p) => g.lineTo(p[0], p[1]));
        g.lineTo(s[s.length - 1][0], geom.bottom); g.closePath(); g.fill();
      });
    }
    g.globalAlpha = o.opacity;
    if (o.dash !== "none") {
      g.lineWidth = o.width;
      g.lineCap = o.dash === "dotted" ? "round" : "butt";
      g.lineJoin = "round";
      g.setLineDash(dashFor(o.dash, o.width));
      g.beginPath();
      segs.forEach((s) => {
        g.moveTo(s[0][0], s[0][1]); g.lineTo(s[0][0] + 0.5, s[0][1]);
        for (let k = 1; k < s.length; k++) g.lineTo(s[k][0], s[k][1]);
      });
      g.stroke();
      g.setLineDash([]);
    }
    if (shape !== "none") {
      g.beginPath();
      markerPoints(pts, X, o.marker_size, o.dash === "none", geom.left, geom.right)
        .forEach((p) => markerPath(g, shape, X(p[0]), Y(p[1]), o.marker_size));
      if (shape === "cross") { g.lineWidth = Math.max(1.5, o.width); g.lineCap = "butt"; g.stroke(); } else g.fill();
    }
    g.restore();
  }

  function styleSwatch(el, color, o) {
    if (!o) return;
    el.style.opacity = String(o.opacity);
    if (o.dash === "none") { el.style.width = "7px"; el.style.height = "7px"; el.style.borderRadius = o.marker === "square" ? "0" : "50%"; return; }
    if (o.width > 2) el.style.height = Math.min(5, Math.round(o.width)) + "px";
    if (o.dash !== "solid") {
      el.style.width = "16px";
      const on = o.dash === "dashed" ? 5 : 2, off = 2.5;
      el.style.background = "repeating-linear-gradient(90deg," + color + " 0 " + on + "px,transparent " + on + "px " + (on + off) + "px)";
    }
  }

  /* ---------------- bars ---------------- */
  function medianStep(pts) {
    const d = [];
    const stride = Math.max(1, Math.floor(pts.length / 400));
    for (let j = 1; j < pts.length; j += stride) { const v = pts[j][0] - pts[j - 1][0]; if (v > 0) d.push(v); }
    d.sort((a, b) => a - b);
    return d[d.length >> 1] || 0;
  }

  /* A fixed bucket widens when it is finer than the loaded data or would give more than 300 bars. */
  function barBucket(span, choice, autoFn, dataStep) {
    if (!choice) return autoFn(span);
    let b = choice;
    while ((span / b > 300 || dataStep > b * 1.5) && b < 86400 * 400) b = BUCKETS.find((x) => x > b) || b * 2;
    return b;
  }

  /* buckets start on local clock boundaries */
  function bucketStart(t, b) {
    const off = -new Date(t * 1000).getTimezoneOffset() * 60;
    return Math.floor((t + off) / b) * b - off;
  }

  /* -> [{t, v}]; rollup points carry min and max in slots 2 and 3 */
  function barBuckets(pts, b, agg, xs, xe) {
    const map = new Map();
    let c = null;
    for (const p of pts) {
      const t = p[0], v = p[1];
      if (!isNum(t) || !isNum(v) || t < xs - b || t > xe + b) continue;
      if (!c || t < c.t || t >= c.t + b) {
        const s = bucketStart(t, b);
        if (s + b <= xs || s > xe) { c = null; continue; }
        c = map.get(s);
        if (!c) { c = { t: s, sum: 0, n: 0, lo: Infinity, hi: -Infinity, last: v, tl: -Infinity }; map.set(s, c); }
      }
      const lo = p.length >= 4 && isNum(p[2]) ? p[2] : v, hi = p.length >= 4 && isNum(p[3]) ? p[3] : v;
      c.sum += v; c.n++;
      if (lo < c.lo) c.lo = lo;
      if (hi > c.hi) c.hi = hi;
      if (t >= c.tl) { c.tl = t; c.last = v; }
    }
    return [...map.values()].sort((a, d) => a.t - d.t)
      .map((q) => ({ t: q.t, v: agg === "min" ? q.lo : agg === "max" ? q.hi : agg === "last" ? q.last : q.sum / q.n }));
  }

  function barModel(series, xs, xe, o, autoFn) {
    const steps = series.map((s) => medianStep(s.pts.filter((p) => p[0] >= xs && p[0] <= xe))).filter((x) => x > 0);
    const b = barBucket(xe - xs, o.bucket, autoFn, steps.length ? Math.min.apply(null, steps) : 0);
    const stack = o.layout === "stack";
    const axes = [...new Set(series.map((s) => s.axisIdx))];
    const acc = new Map();
    const list = series.map((s, i) => {
      const e = { s, slot: i, of: series.length, bars: [] };
      if (o.layout === "overlap") { e.slot = 0; e.of = 1; }
      if (stack) { e.slot = axes.indexOf(s.axisIdx); e.of = axes.length; if (!acc.has(s.axisIdx)) acc.set(s.axisIdx, new Map()); }
      e.bars = barBuckets(s.pts, b, o.agg, xs, xe).map((q) => {
        const bar = { t: q.t, v: q.v, y0: 0, y1: q.v };
        if (stack) {
          const a = acc.get(s.axisIdx), c = a.get(q.t) || [0, 0], k = q.v < 0 ? 1 : 0;
          bar.y0 = c[k]; bar.y1 = c[k] + q.v; c[k] = bar.y1; a.set(q.t, c);
        }
        return bar;
      });
      return e;
    });
    function range(ai) {
      let lo = Infinity, hi = -Infinity;
      list.forEach((e) => {
        if (e.s.axisIdx !== ai) return;
        e.bars.forEach((q) => { if (q.y1 < lo) lo = q.y1; if (q.y1 > hi) hi = q.y1; });
      });
      if (!Number.isFinite(lo)) return null;
      if (o.zero || stack) {
        lo = Math.min(lo, 0); hi = Math.max(hi, 0);
        const pad = (hi - lo || 1) * 0.08;
        return [lo < 0 ? lo - pad : 0, hi > 0 || lo === 0 ? hi + pad : 0];
      }
      if (lo === hi) { lo -= 1; hi += 1; }
      const pad = (hi - lo) * 0.12;
      return [lo - pad, hi + pad];
    }
    function near(t) {
      const want = bucketStart(t, b);
      let best = null, bd = Infinity;
      list.forEach((e) => e.bars.forEach((q) => {
        const d = q.t === want ? -1 : Math.abs(q.t + b / 2 - t);
        if (d < bd) { bd = d; best = q.t; }
      }));
      return bd <= b * 1.5 ? best : null;
    }
    return { b, list, range, near, floating: !o.zero && !stack };
  }

  function drawBars(g, model, o, geom) {
    const slotW = geom.X(geom.xs + model.b) - geom.X(geom.xs);
    const groupW = slotW * (slotW > 8 ? 0.8 : 0.9);
    model.list.forEach((e) => {
      const Y = geom.Yof(e.s.axisIdx), floor = geom.rangeOf(e.s.axisIdx)[0];
      const w = groupW / e.of, gap = w > 6 ? 1 : 0;
      g.save(); g.globalAlpha = o.opacity; g.fillStyle = e.s.color;
      e.bars.forEach((q) => {
        const x = geom.X(q.t) + (slotW - groupW) / 2 + w * e.slot;
        const a = Y(model.floating ? Math.min(floor, q.y1) : q.y0), c = Y(q.y1);
        g.fillRect(x + gap / 2, Math.min(a, c), Math.max(1, w - gap), Math.max(1, Math.abs(a - c)));
      });
      g.restore();
    });
  }

  /* ---------------- pie data ---------------- */
  function aggregate(pts, agg, xs, xe) {
    let sum = 0, n = 0, lo = Infinity, hi = -Infinity, last = null, tl = -Infinity;
    for (const p of pts) {
      const v = p[1];
      if (!isNum(v) || p[0] < xs || p[0] > xe) continue;
      sum += v; n++;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
      if (p[0] >= tl) { tl = p[0]; last = v; }
    }
    if (!n) return null;
    return agg === "min" ? lo : agg === "max" ? hi : agg === "latest" ? last : sum / n;
  }

  function finishPie(items, notes) {
    const zero = items.filter((i) => i.value === 0);
    let slices = items.filter((i) => i.value > 0);
    const total = slices.reduce((a, i) => a + i.value, 0);
    if (slices.length > MAX_SLICES) {
      const keep = new Set(slices.slice().sort((a, b) => b.value - a.value).slice(0, MAX_SLICES - 1));
      const rest = slices.filter((i) => !keep.has(i));
      slices = slices.filter((i) => keep.has(i));
      slices.push({ label: "Other (" + rest.length + ")", value: rest.reduce((a, i) => a + i.value, 0), color: NEUTRAL, unit: rest[0].unit, digits: rest[0].digits });
    }
    slices.forEach((i) => { i.share = i.value / total; });
    zero.forEach((i) => { i.share = 0; });
    return { slices: slices.concat(zero), total, notes, empty: total > 0 ? "" : (zero.length ? "All values are zero" : "No data") };
  }

  const firstVal = (e) => { const p = e.pts.find((q) => q[1] != null); return p ? p[1] : (e.latest ? e.latest.value : null); };

  /* entries: [{metric, pts, latest}]. useLatest: the view ends now, so prefer the live value. */
  function pieShares(entries, agg, xs, xe, useLatest) {
    const items = [], neg = [], bad = [], none = [], used = new Set();
    entries.forEach((e, idx) => {
      const m = e.metric, label = m.label || m.key, sample = firstVal(e);
      if (typeof sample === "string" || typeof sample === "boolean" || m.type === "text" || m.type === "bool") { bad.push(label); return; }
      const live = agg === "latest" && useLatest && e.latest && isNum(e.latest.value);
      const v = live ? e.latest.value : aggregate(e.pts, agg, xs, xe);
      if (v == null) { none.push(label); return; }
      if (v < 0) { neg.push(label); return; }
      let color = String(m.color || "").toLowerCase();
      if (!color || used.has(color)) color = PALETTE.find((c) => !used.has(c)) || PALETTE[idx % PALETTE.length];
      used.add(color);
      items.push({ label, value: v, color, unit: m.unit || "", digits: m.digits });
    });
    const notes = [];
    if (neg.length) notes.push("Negative, skipped: " + neg.join(", "));
    if (bad.length) notes.push("Not numeric, skipped: " + bad.join(", "));
    if (none.length && items.length) notes.push("No data: " + none.join(", "));
    const out = finishPie(items, notes);
    out.unit = new Set(items.map((i) => i.unit)).size === 1 ? items[0].unit : null;
    out.digits = items.length ? items[0].digits : 1;
    if (!items.length && neg.length) out.empty = "Only negative values";
    else if (!items.length && bad.length) out.empty = "Needs numeric metrics";
    return out;
  }

  function stateLabel(v, m) {
    if (typeof v === "boolean") return v ? "True" : "False";
    if (m.type === "bool" && typeof v === "number") return v >= 0.5 ? "True" : "False";
    if (typeof v === "number") return String(Math.round(v * 100) / 100);
    return String(v).trim() || "(empty)";
  }

  /* Seconds spent in each state inside [xs, xe]. Sampled series stop holding a state after a long
     gap, the same rule that breaks lines. */
  function timeShares(pts, m, xs, xe, continuous) {
    const out = new Map();
    const clean = pts.filter((p) => isNum(p[0])).slice().sort((a, b) => a[0] - b[0]);
    const hold = continuous ? Infinity : Math.max(3600, medianStep(clean) * 2.5);
    for (let i = 0; i < clean.length; i++) {
      const t = clean[i][0], v = clean[i][1];
      if (t >= xe) break;
      if (v == null || (typeof v === "number" && !Number.isFinite(v))) continue;
      const end = Math.min(xe, i + 1 < clean.length ? clean[i + 1][0] : Infinity, t + hold);
      const d = end - Math.max(xs, t);
      if (d <= 0) continue;
      const k = stateLabel(v, m);
      out.set(k, (out.get(k) || 0) + d);
    }
    return out;
  }

  function pieTime(e, xs, xe) {
    const m = e.metric, sample = firstVal(e), mode = (m.schedule || {}).mode;
    const isBool = m.type === "bool" || typeof sample === "boolean";
    /* text is stored only when it changes; scheduled metrics stay valid until their next run */
    const continuous = typeof sample === "string" || m.type === "text" || mode === "interval" || mode === "daily";
    const map = timeShares(e.pts, m, xs, xe, continuous);
    const names = [...map.keys()].sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
    const bySize = names.slice().sort((a, b) => map.get(b) - map.get(a));
    const colored = new Set(bySize.slice(0, PALETTE.length));
    const slot = names.filter((k) => colored.has(k));
    const items = bySize.map((k) => ({
      label: k, value: map.get(k),
      color: isBool ? (k === "True" ? (m.color || PALETTE[0]) : NEUTRAL) : PALETTE[Math.max(0, slot.indexOf(k))],
    }));
    const out = finishPie(items, []);
    out.time = true;
    return out;
  }

  function fmtDur(s) {
    s = Math.round(s);
    if (s < 60) return s + "s";
    const m = Math.round(s / 60);
    if (m < 60) return m + "m";
    const h = Math.floor(m / 60), mm = m % 60;
    if (h < 48) return h + "h" + (mm ? " " + mm + "m" : "");
    return Math.floor(h / 24) + "d" + (h % 24 ? " " + (h % 24) + "h" : "");
  }
  function fmtPct(x) { const p = x * 100; return (p > 0 && p < 9.95 ? p.toFixed(1) : String(Math.round(p))) + "%"; }

  /* ---------------- pie rendering ---------------- */
  function el(tag, cls, txt) { const e = G.document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }
  function svg(tag, attrs) {
    const e = G.document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.keys(attrs).forEach((k) => e.setAttribute(k, attrs[k]));
    return e;
  }

  function slicePath(a0, a1, R, r) {
    const pt = (a, rad) => (Math.sin(a) * rad).toFixed(2) + " " + (-Math.cos(a) * rad).toFixed(2);
    const big = a1 - a0 > Math.PI ? 1 : 0;
    if (!r) return "M0 0L" + pt(a0, R) + "A" + R + " " + R + " 0 " + big + " 1 " + pt(a1, R) + "Z";
    return "M" + pt(a0, R) + "A" + R + " " + R + " 0 " + big + " 1 " + pt(a1, R) + "L" + pt(a1, r) + "A" + r + " " + r + " 0 " + big + " 0 " + pt(a0, r) + "Z";
  }

  function renderPie(box, data, o, fmt) {
    box.textContent = "";
    box.className = "pie-box";
    const val = (s) => data.time ? fmtDur(s.value) : fmt(s.value, s.digits) + (s.unit ? " " + s.unit : "");
    if (data.empty) {
      box.classList.add("is-empty");
      box.appendChild(el("div", "pie-empty", data.empty));
    } else {
      const fig = el("div", "pie-fig");
      const R = 48, r = R * o.hole;
      const s = svg("svg", { viewBox: "-50 -50 100 100", role: "img", "aria-label": data.slices.map((q) => q.label + " " + fmtPct(q.share)).join(", ") });
      const drawn = data.slices.filter((q) => q.value > 0);
      const list = el("ul", o.labels === "both" ? "pie-leg" : "pie-leg one");
      let a = 0;
      const labels = [];
      data.slices.forEach((q) => {
        const li = el("li");
        const sw = el("i", "pie-sw"); sw.style.background = q.color; sw.style.opacity = String(o.opacity);
        li.title = q.label + ": " + val(q) + " (" + fmtPct(q.share) + ")";
        li.append(sw, el("span", "pie-name", q.label));
        if (o.labels !== "pct") li.appendChild(el("span", "pie-val", val(q)));
        if (o.labels !== "value") li.appendChild(el("b", "pie-pct", fmtPct(q.share)));
        list.appendChild(li);
        if (q.value <= 0) return;
        const a1 = a + q.share * Math.PI * 2;
        let sh;
        if (drawn.length > 1) sh = svg("path", { d: slicePath(a, a1, R, r), fill: q.color, "fill-opacity": o.opacity, class: "pie-sl" });
        else if (r) sh = svg("circle", { r: (R + r) / 2, fill: "none", stroke: q.color, "stroke-width": R - r, "stroke-opacity": o.opacity });
        else sh = svg("circle", { r: R, fill: q.color, "fill-opacity": o.opacity });
        const tt = svg("title", {}); tt.textContent = li.title; sh.appendChild(tt);
        s.appendChild(sh);
        if (o.labels !== "value" && q.share >= 0.09 && R - r >= 14) {
          const mid = (a + a1) / 2, rad = r ? (R + r) / 2 : (drawn.length === 1 ? 0 : R * 0.62);
          const t = svg("text", { x: (Math.sin(mid) * rad).toFixed(1), y: (-Math.cos(mid) * rad).toFixed(1) });
          t.textContent = Math.round(q.share * 100) + "%";
          labels.push(t);
        }
        a = a1;
        if (drawn.length > 1) {
          const on = (v) => () => { fig.classList.toggle("hl", v); sh.classList.toggle("on", v); li.classList.toggle("on", v); };
          [sh, li].forEach((n) => { n.addEventListener("pointerenter", on(true)); n.addEventListener("pointerleave", on(false)); });
        }
      });
      labels.forEach((t) => s.appendChild(t));
      fig.appendChild(s);
      if (o.hole >= 0.45 && (data.time || data.unit != null)) {
        const top = data.slices[0], c = el("div", "pie-mid");
        c.style.width = Math.round(o.hole * 90) + "%";
        if (data.time) c.append(el("b", "", fmtPct(top.share)), el("span", "", top.label));
        else { c.appendChild(el("b", "", fmt(data.total, data.digits))); if (data.unit) c.appendChild(el("span", "", data.unit)); }
        fig.appendChild(c);
      }
      const main = el("div", "pie-main");
      main.append(fig, list);
      box.appendChild(main);
    }
    if (data.notes.length) { const n = el("div", "pie-note", data.notes.join(" · ")); n.title = n.textContent; box.appendChild(n); }
  }

  /* ---------------- text blocks ----------------
     User input only ever becomes text nodes. */
  function safeHref(u) {
    u = String(u).trim();
    if (/[\u0000-\u001f\u007f\\]/.test(u)) return null;
    if (/^https?:\/\/[^\s/]\S*$/i.test(u)) return u;
    if (/^\/(?!\/)/.test(u) || /^[A-Za-z0-9_-]+\.html([?#].*)?$/.test(u)) return u;
    return null;
  }

  const INLINE_SRC = "`([^`]+)`|\\*\\*(.+?)\\*\\*|\\*([^*\\s](?:[^*]*[^*\\s])?)\\*|\\[([^\\]]+)\\]\\(([^)\\s]+)\\)|\\{\\{\\s*([A-Za-z_][A-Za-z0-9_]*)(?:\\.(avg|min|max|latest))?\\s*\\}\\}";

  function inline(src, noLinks, depth) {
    const re = new RegExp(INLINE_SRC), out = [];
    const nest = (x, nl) => (depth || 0) > 3 ? [{ t: "s", v: x }] : inline(x, nl, (depth || 0) + 1);
    const push = (n) => { const p = out[out.length - 1]; if (n.t === "s" && p && p.t === "s") p.v += n.v; else out.push(n); };
    let rest = src;
    while (rest) {
      const m = re.exec(rest);
      if (!m) { push({ t: "s", v: rest }); break; }
      if (m.index) push({ t: "s", v: rest.slice(0, m.index) });
      if (m[1] != null) push({ t: "code", v: m[1] });
      else if (m[2] != null) push({ t: "b", c: nest(m[2], noLinks) });
      else if (m[3] != null) push({ t: "i", c: nest(m[3], noLinks) });
      else if (m[4] != null) {
        const h = noLinks ? null : safeHref(m[5]);
        push(h ? { t: "a", href: h, c: nest(m[4], true) } : { t: "s", v: m[0] });
      } else push({ t: "m", key: m[6], agg: m[7] || "latest" });
      rest = rest.slice(m.index + m[0].length);
    }
    return out;
  }

  function parseText(src) {
    const blocks = [];
    let cur = null;
    String(src || "").replace(/\r\n?/g, "\n").split("\n").forEach((raw) => {
      const line = raw.trim();
      if (!line) { cur = null; return; }
      const h = /^(#{1,3})\s+(.*)$/.exec(line);
      if (h) { blocks.push({ t: "h", n: h[1].length, c: inline(h[2]) }); cur = null; return; }
      if (/^-{3,}$/.test(line)) { blocks.push({ t: "hr" }); cur = null; return; }
      const ul = /^[-*+]\s+(.*)$/.exec(line), ol = /^\d{1,3}[.)]\s+(.*)$/.exec(line);
      if (ul || ol) {
        const t = ul ? "ul" : "ol";
        if (!cur || cur.t !== t) { cur = { t, items: [] }; blocks.push(cur); }
        cur.items.push(inline((ul || ol)[1]));
        return;
      }
      if (!cur || cur.t !== "p") { cur = { t: "p", lines: [] }; blocks.push(cur); }
      cur.lines.push(inline(line));
    });
    return blocks;
  }

  function textRefs(src) {
    const refs = [], re = /\{\{\s*([A-Za-z_][A-Za-z0-9_]*)(?:\.(avg|min|max|latest))?\s*\}\}/g;
    let m;
    while ((m = re.exec(String(src || "")))) refs.push([m[1], m[2] || "latest"]);
    return refs;
  }

  function buildText(box, o, lookup) {
    box.className = "txt-box txt-" + o.size;
    box.style.textAlign = o.align;
    box.style.color = /^#[0-9a-f]{6}$/i.test(o.color || "") ? o.color : "";
    const keepScroll = box.scrollTop;
    box.textContent = "";
    const inner = el("div", "txt-in");
    const add = (parent, nodes) => nodes.forEach((n) => {
      if (n.t === "s") { parent.appendChild(G.document.createTextNode(n.v)); return; }
      if (n.t === "code") { parent.appendChild(el("code", "", n.v)); return; }
      if (n.t === "m") {
        const r = lookup ? lookup(n.key, n.agg) : null;
        const sp = el("span", "txt-m", r ? r.text : "{{" + n.key + (n.agg !== "latest" ? "." + n.agg : "") + "}}");
        if (r) { if (r.color && !o.color) sp.style.color = r.color; if (r.title) sp.title = r.title; } else sp.classList.add("missing");
        parent.appendChild(sp); return;
      }
      const e = el(n.t);
      if (n.t === "a") { e.setAttribute("href", n.href); if (/^https?:/i.test(n.href)) { e.target = "_blank"; e.rel = "noopener noreferrer"; } }
      add(e, n.c); parent.appendChild(e);
    });
    parseText(o.text).forEach((b) => {
      if (b.t === "hr") { inner.appendChild(el("hr")); return; }
      const e = el(b.t === "h" ? "div" : b.t, b.t === "h" ? "txt-h txt-h" + b.n : "");
      if (b.t === "h") { e.setAttribute("role", "heading"); e.setAttribute("aria-level", String(b.n + 1)); add(e, b.c); }
      else if (b.t === "p") b.lines.forEach((l, i) => { if (i) e.appendChild(el("br")); add(e, l); });
      else b.items.forEach((it) => { const li = el("li"); add(li, it); e.appendChild(li); });
      inner.appendChild(e);
    });
    box.appendChild(inner);
    box.scrollTop = keepScroll;
  }

  const api = { DEFAULTS, BUCKETS, typeOf, isPanel, opts, lineOpts, dashFor, markerPoints, drawLine, styleSwatch,
    medianStep, barBucket, bucketStart, barBuckets, barModel, drawBars, aggregate, pieShares, timeShares, pieTime,
    fmtDur, fmtPct, slicePath, renderPie, safeHref, parseText, textRefs, buildText };
  G.RoomChartTypes = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
