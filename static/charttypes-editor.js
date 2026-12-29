/* Type selector and per-type options inside each plot box of the dashboard editor. */
(function (G) {
  "use strict";
  const T = G.RoomChartTypes;
  if (!T) return;

  const ICONS = {
    line: '<path d="M3 17l6-7 4 4 8-9"/>',
    bar: '<path d="M5 20v-8M12 20V5M19 20v-11" stroke-width="4" stroke-linecap="butt"/>',
    candle: '<path d="M7 3v18M17 5v14"/><rect x="4.5" y="8" width="5" height="8" class="f"/><rect x="14.5" y="9" width="5" height="6" class="f"/>',
    pie: '<circle cx="12" cy="12" r="9"/><path d="M12 3v9l7.8 4.5"/>',
    text: '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>',
    style: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    reset: '<path d="M5 13a7 7 0 1 0 2.5-6.3L5 9"/><path d="M5 4v5h5"/>',
    dashed: '<path d="M2 12h5M10 12h4M18 12h4" stroke-linecap="butt"/>',
    dotted: '<path d="M3 12h.1M9 12h.1M15 12h.1M21 12h.1" stroke-width="3"/>',
    solid: '<path d="M2 12h20"/>',
    left: '<path d="M4 6h16M4 12h10M4 18h13"/>', center: '<path d="M4 6h16M7 12h10M5.5 18h13"/>', right: '<path d="M4 6h16M10 12h10M7 18h13"/>',
  };
  const NAMES = { line: "Line", bar: "Bar", candle: "Candle", pie: "Pie", text: "Text" };
  const memo = new WeakMap();   // per plot object, only for this editing session

  function el(tag, cls, txt) { const e = G.document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }
  const ico = (n) => '<svg class="ct-ico" viewBox="0 0 24 24" aria-hidden="true">' + ICONS[n] + "</svg>";
  const clone = (x) => (x == null ? x : JSON.parse(JSON.stringify(x)));
  function mem(ch) { if (!memo.has(ch)) memo.set(ch, { stash: {}, open: false, target: "" }); return memo.get(ch); }
  function keysOf(ch) { const out = []; (ch.axes || []).forEach((a) => (a.metrics || []).forEach((k) => { if (!out.includes(k)) out.push(k); })); return out; }
  const plainAxis = (metrics) => ({ name: "", ticks: "left", y_min: null, y_max: null, color: "", metrics: metrics });
  const blabel = (s) => !s ? "Auto" : s >= 86400 ? s / 86400 + "d" : s >= 3600 ? s / 3600 + "h" : s / 60 + "m";

  function setChart(ch, type, style, ss) {
    delete ch.type; delete ch.style; delete ch.series_style;
    if (type !== "line") ch.type = type;
    if (style && Object.keys(style).length) ch.style = style;
    if (ss && Object.keys(ss).length && type === "line") ch.series_style = ss;
  }

  function switchType(ch, to, ctx) {
    const from = T.typeOf(ch), m = mem(ch);
    if (from === to) return;
    m.stash[from] = { style: clone(ch.style), ss: clone(ch.series_style) };
    const wasTs = !T.isPanel({ type: from }), toTs = !T.isPanel({ type: to });
    if (wasTs && !toTs) m.tsAxes = ch.axes;
    const saved = m.stash[to] || {};
    let style = clone(saved.style);
    if (from === "pie") m.pieKeys = keysOf(ch);
    if (toTs) {
      if (!wasTs) {
        const ok = new Set(ctx.numeric().map((x) => x.key));
        ch.axes = m.tsAxes || [Object.assign(plainAxis(keysOf(ch).filter((k) => ok.has(k))), { name: "Axis 1" })];
      }
    } else if (to === "text") ch.axes = [plainAxis([])];
    else {
      let ks = m.pieKeys || keysOf(ch);
      if (!("style" in saved) && ks.length === 1) {
        const one = ctx.metric(ks[0]);
        if (one && ctx.nonNumeric(one)) style = { agg: "time" };
      }
      ch.axes = [plainAxis(ks.slice())];
    }
    setChart(ch, to, style, clone(saved.ss));
    ctx.rerender();
  }

  function field(label, ...kids) {
    const single = kids.length === 1 && /^(SELECT|INPUT)$/.test(kids[0].tagName);
    const f = el(single ? "label" : "span", "ct-opt");
    if (label) f.appendChild(el("span", "", label));
    f.append(...kids);
    return f;
  }
  function seg(name, choices, cur, onPick) {
    const s = el("div", "pe-ticks-seg ct-seg");
    s.setAttribute("role", "radiogroup"); s.setAttribute("aria-label", name); s.dataset.opt = name.toLowerCase();
    choices.forEach(([v, lbl, icon]) => {
      const b = el("button"); b.type = "button"; b.dataset.v = String(v);
      b.setAttribute("role", "radio"); b.title = lbl; b.setAttribute("aria-label", lbl);
      if (icon) b.innerHTML = ico(icon); else b.textContent = lbl;
      b.classList.toggle("is-active", v === cur); b.setAttribute("aria-checked", String(v === cur));
      b.addEventListener("click", () => onPick(v));
      s.appendChild(b);
    });
    return s;
  }
  function select(name, choices, cur, onPick) {
    const s = el("select"); s.setAttribute("aria-label", name); s.dataset.opt = name.toLowerCase();
    choices.forEach(([v, lbl]) => { const o = el("option", "", lbl); o.value = String(v); s.appendChild(o); });
    s.value = String(cur);
    s.addEventListener("change", () => { const c = choices.find((x) => String(x[0]) === s.value); if (c) onPick(c[0]); });
    return s;
  }
  function num(name, cur, lo, hi, step, onPick) {
    const i = el("input"); i.type = "number"; i.min = lo; i.max = hi; i.step = step; i.value = cur;
    i.setAttribute("aria-label", name); i.dataset.opt = name.toLowerCase();
    i.addEventListener("change", () => {
      const v = i.value === "" ? cur : Number(i.value);
      onPick(Number.isFinite(v) ? Math.max(lo, Math.min(hi, Math.round(v * 100) / 100)) : cur);
    });
    return i;
  }
  function range(name, cur, lo, hi, step, onPick) {
    const i = el("input"); i.type = "range"; i.min = lo; i.max = hi; i.step = step; i.value = cur;
    i.setAttribute("aria-label", name); i.dataset.opt = name.toLowerCase();
    const out = el("span", "ct-out", Math.round(cur * 100) + "%");
    i.addEventListener("input", () => { out.textContent = Math.round(i.value * 100) + "%"; });
    i.addEventListener("change", () => onPick(Number(i.value)));
    return field(name, i, out);
  }
  function check(name, cur, onPick) {
    const i = el("input"); i.type = "checkbox"; i.checked = !!cur; i.dataset.opt = name.toLowerCase();
    i.addEventListener("change", () => onPick(i.checked));
    const f = el("label", "ct-opt"); f.append(i, el("span", "", name)); return f;
  }

  function render(ch, box, top, acts, axList, ctx) {
    const type = T.typeOf(ch), m = mem(ch), o = T.opts(ch);
    box.dataset.type = type;
    const pick = el("div", "pe-ticks-seg ct-types");
    pick.setAttribute("role", "radiogroup"); pick.setAttribute("aria-label", "Plot type");
    Object.keys(NAMES).forEach((t) => {
      const b = el("button"); b.type = "button"; b.dataset.type = t; b.title = NAMES[t];
      b.setAttribute("role", "radio"); b.setAttribute("aria-label", NAMES[t]); b.setAttribute("aria-checked", String(t === type));
      b.classList.toggle("is-active", t === type);
      b.innerHTML = ico(t); b.appendChild(el("span", "ct-tlbl", NAMES[t]));
      b.addEventListener("click", () => switchType(ch, t, ctx));
      pick.appendChild(b);
    });
    top.insertBefore(pick, acts);

    const row = el("div", "ct-opts");
    const put = (k, v, quiet) => {
      const st = Object.assign({}, ch.style || {});
      if (v === T.DEFAULTS[type][k]) delete st[k]; else st[k] = v;
      setChart(ch, type, st, ch.series_style);
      if (!quiet) ctx.rerender();
    };
    const on = (k) => (v) => put(k, v);
    const bucket = () => field("Every", select("Bucket", T.BUCKETS.map((b) => [b, blabel(b)]), o.bucket, on("bucket")));
    const opacity = (val, fn) => range("Opacity", val, 0.1, 1, 0.05, fn);

    if (type === "line") {
      const sb = el("button", "sm pe-gear-btn ct-stylebtn"); sb.type = "button";
      sb.title = "Line style"; sb.setAttribute("aria-label", "Line style"); sb.setAttribute("aria-expanded", String(m.open));
      sb.innerHTML = ico("style");
      if (ch.style || ch.series_style) sb.classList.add("has-color");
      sb.addEventListener("click", () => { m.open = !m.open; ctx.rerender(); });
      top.insertBefore(sb, acts);
      if (!m.open) return;
      const ks = keysOf(ch);
      if (!ks.includes(m.target) || ks.length < 2) m.target = "";
      const base = m.target ? o : T.DEFAULTS.line;
      const cur = Object.assign({}, o, (m.target && ch.series_style && ch.series_style[m.target]) || {});
      const store = (obj) => {
        if (!m.target) { setChart(ch, "line", obj, ch.series_style); return; }
        const ss = Object.assign({}, ch.series_style || {});
        if (Object.keys(obj).length) ss[m.target] = obj; else delete ss[m.target];
        setChart(ch, "line", ch.style, ss);
      };
      const mine = () => Object.assign({}, (m.target ? (ch.series_style || {})[m.target] : ch.style) || {});
      const set = (k) => (v) => { const obj = mine(); if (v === base[k]) delete obj[k]; else obj[k] = v; store(obj); ctx.rerender(); };
      if (ks.length > 1) {
        row.appendChild(field("", select("Applies to", [["", "All metrics"]].concat(ks.map((k) => [k, k + (ch.series_style && ch.series_style[k] ? " •" : "")])), m.target,
          (v) => { m.target = v; ctx.rerender(); })));
      }
      row.appendChild(field("Line", seg("Line", [["solid", "Solid", "solid"], ["dashed", "Dashed", "dashed"], ["dotted", "Dotted", "dotted"], ["none", "Off"]], cur.dash, set("dash"))));
      if (cur.dash !== "none") row.appendChild(field("Width", num("Width", cur.width, 0.5, 8, 0.1, set("width"))));
      const shapes = [["circle", "● Circle"], ["square", "■ Square"], ["diamond", "◆ Diamond"], ["triangle", "▲ Triangle"], ["cross", "× Cross"]];
      if (cur.dash !== "none") shapes.unshift(["none", "None"]);
      const shown = cur.dash === "none" && cur.marker === "none" ? "circle" : cur.marker;
      const mf = field("Marker", select("Marker", shapes, shown, set("marker")));
      if (shown !== "none") { const sz = num("Marker size", cur.marker_size, 1, 10, 0.5, set("marker_size")); sz.title = "Marker size"; mf.appendChild(sz); }
      row.appendChild(mf);
      row.appendChild(opacity(cur.opacity, set("opacity")));
      row.appendChild(check("Fill", cur.fill, set("fill")));
      if (Object.keys(mine()).length) {
        const r = el("button", "sm pe-gear-btn"); r.type = "button"; r.title = "Reset style"; r.setAttribute("aria-label", "Reset style");
        r.innerHTML = ico("reset"); r.addEventListener("click", () => { store({}); ctx.rerender(); });
        row.appendChild(r);
      }
    } else if (type === "bar") {
      row.append(bucket(),
        field("Value", seg("Value", [["avg", "Avg"], ["min", "Min"], ["max", "Max"], ["last", "Last"]], o.agg, on("agg"))),
        field("", seg("Layout", [["group", "Side"], ["stack", "Stack"], ["overlap", "Overlap"]], o.layout, on("layout"))),
        opacity(o.opacity, on("opacity")));
      row.children[2].firstChild.title = "Arrange several metrics: side by side, stacked per axis, or overlapping";
      if (o.layout !== "stack") row.appendChild(check("From 0", o.zero, on("zero")));
    } else if (type === "candle") {
      row.appendChild(bucket());
    } else if (type === "pie") {
      const timed = o.agg === "time";
      const dataSel = select("Data", [["avg", "Average"], ["latest", "Latest"], ["min", "Min"], ["max", "Max"], ["time", "Time share"]], o.agg, (v) => {
        const ax = ch.axes[0];
        if (v === "time" && !timed) {
          m.shareKeys = ax.metrics.slice();
          if (ax.metrics.length !== 1) ax.metrics = [];
        } else if (timed && v !== "time") {
          const ok = new Set(ctx.numeric().map((x) => x.key));
          ax.metrics = (m.shareKeys && m.shareKeys.length ? m.shareKeys : ax.metrics).filter((k) => ok.has(k));
        }
        put("agg", v);
      });
      dataSel.title = "Average/min/max over the range in view, latest value, or time spent in each state of one metric";
      const donut = o.hole > 0;
      row.append(field("Data", dataSel),
        field("", seg("Shape", [[false, "Pie"], [true, "Donut"]], donut, (d) => { if (d !== donut) put("hole", d ? 0.6 : 0); })));
      if (donut) row.appendChild(range("Hole", o.hole, 0.2, 0.75, 0.05, on("hole")));
      row.append(field("Show", seg("Show", [["both", "Both"], ["pct", "%"], ["value", "Value"]], o.labels, on("labels"))),
        opacity(o.opacity, on("opacity")));
      const arow = axList.querySelector(".pe-axis-row");
      if (arow) arow.prepend(el("span", "ct-pick", timed ? "Metric" : "Slices"));
      if (timed) { const w = axList.querySelector(".pe-unit-warn"); if (w) w.remove(); }
      else { const w = axList.querySelector(".pe-unit-warn"); if (w) w.textContent = w.textContent.replace("on this axis", "in this pie"); }
    } else if (type === "text") {
      const wrap = el("div", "ct-text");
      const ta = el("textarea"); ta.maxLength = 4000; ta.value = o.text; ta.dataset.opt = "text";
      ta.setAttribute("aria-label", "Text"); ta.spellcheck = false;
      ta.placeholder = "# Heading\n**bold** *italic* `code`\n- list item\n[link](https://example.com)\n{{metric_id}} or {{metric_id.avg}}";
      const prev = el("div", "ct-prev"), inner = el("div");
      prev.appendChild(inner);
      const look = (k, a) => { const mt = ctx.metric(k); return mt ? { text: (mt.label || k) + (a !== "latest" ? " " + a : ""), color: mt.color } : null; };
      const refresh = () => T.buildText(inner, Object.assign({}, o, { text: ta.value }), look);
      ta.addEventListener("input", () => { put("text", ta.value.trim() ? ta.value : "", true); refresh(); });
      wrap.append(ta, prev); refresh();

      const all = ctx.all();
      const ins = select("Insert value", [["", "+ Value"]].concat(all.map((x) => [x.key, x.key])), "", (k) => {
        if (!k) return;
        const a = ta.selectionStart != null ? ta.selectionStart : ta.value.length, b = ta.selectionEnd != null ? ta.selectionEnd : a;
        const s = (ta.value.slice(0, a) + "{{" + k + "}}" + ta.value.slice(b)).slice(0, 4000);
        ta.value = s; ta.dispatchEvent(new G.Event("input")); ins.value = "";
      });
      ins.title = "Insert a live value. Over the range: {{id.avg}}, {{id.min}}, {{id.max}}";
      const col = el("input"); col.type = "color"; col.value = o.color || "#1f2933"; col.setAttribute("aria-label", "Text color"); col.dataset.opt = "color";
      col.addEventListener("change", () => put("color", col.value.toLowerCase()));
      row.append(field("", ins),
        field("Size", seg("Size", [["s", "S"], ["m", "M"], ["l", "L"], ["xl", "XL"]], o.size, on("size"))),
        field("", seg("Align", [["left", "Left", "left"], ["center", "Center", "center"], ["right", "Right", "right"]], o.align, on("align"))),
        field("Color", col));
      if (o.color) {
        const r = el("button", "sm pe-gear-btn"); r.type = "button"; r.title = "Default color"; r.setAttribute("aria-label", "Default color");
        r.innerHTML = ico("reset"); r.addEventListener("click", () => put("color", ""));
        row.lastChild.appendChild(r);
      }
      row.appendChild(check("Hide title", o.hide_title, on("hide_title")));
      box.append(row, wrap);
      return;
    }
    box.insertBefore(row, axList);
  }

  /* metrics offered by the + menu */
  function available(ch, ax, ctx) {
    const have = ax.metrics || [];
    if (T.typeOf(ch) === "pie" && T.opts(ch).agg === "time") {
      const all = ctx.all();
      return all.filter(ctx.nonNumeric).concat(all.filter((x) => !ctx.nonNumeric(x))).filter((x) => !have.includes(x.key));
    }
    return ctx.numeric().filter((x) => !have.includes(x.key));
  }

  function afterPick(charts) {
    charts.forEach((ch) => {
      if (T.typeOf(ch) === "pie" && T.opts(ch).agg === "time" && ch.axes[0] && ch.axes[0].metrics.length > 1) ch.axes[0].metrics = ch.axes[0].metrics.slice(-1);
      if (ch.series_style) {
        const ks = keysOf(ch), ss = {};
        ks.forEach((k) => { if (ch.series_style[k]) ss[k] = ch.series_style[k]; });
        if (Object.keys(ss).length) ch.series_style = ss; else delete ch.series_style;
      }
    });
  }

  function rename(ch, a, b) {
    const mv = (ss) => { if (ss && ss[a]) { ss[b] = ss[a]; delete ss[a]; } };
    const retext = (st) => { if (st && st.text) st.text = st.text.replace(new RegExp("(\\{\\{\\s*)" + a.replace(/[^A-Za-z0-9_.-]/g, "\\$&") + "((?:\\.\\w+)?\\s*\\}\\})", "g"), (_, x, y) => x + b + y); };
    mv(ch.series_style); retext(ch.style);
    const m = memo.get(ch);
    if (!m) return;
    const sw = (l) => l && l.map((k) => (k === a ? b : k));
    m.pieKeys = sw(m.pieKeys); m.shareKeys = sw(m.shareKeys);
    if (m.target === a) m.target = b;
    (m.tsAxes || []).forEach((ax) => { ax.metrics = sw(ax.metrics); });
    Object.values(m.stash).forEach((s) => { mv(s.ss); retext(s.style); });
  }
  function forget(ch, k) {
    const m = memo.get(ch);
    if (!m) return;
    const drop = (l) => l && l.filter((x) => x !== k);
    m.pieKeys = drop(m.pieKeys); m.shareKeys = drop(m.shareKeys);
    (m.tsAxes || []).forEach((ax) => { ax.metrics = drop(ax.metrics); });
  }

  G.RoomChartTypesEditor = { render, available, tidy: afterPick, rename, forget };
})(typeof window !== "undefined" ? window : globalThis);
