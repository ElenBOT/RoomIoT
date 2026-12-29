/* Unified Custom Page Renderer (t99u) — English-only */
(function (G) {
  "use strict";

  function roomFetch(url, opts) {
    const D = (typeof G !== "undefined" && G && G.RoomIoTDom) || (typeof globalThis !== "undefined" && globalThis.RoomIoTDom);
    if (D && typeof D.authFetch === "function") return D.authFetch(url, opts);
    return fetch(url, opts);
  }

  const $ = (id) => document.getElementById(id);
  const qs = typeof location !== "undefined" ? new URLSearchParams(location.search) : new URLSearchParams("");
  const PAGE_ID = qs.get("id") || "temp-humidity";

  const state = {
    page: null,
    data: null,
    detectorsMeta: {},
    detectorResults: {},
    detectorEnabled: {},
    userPrefs: { display: {}, plot: {} },
    statsVisible: { min: true, max: true, avg: true, std: false },
    highlights: [],
    rangeSec: 21600,
    from: null,
    to: null,
    layout: "ud",
    autoY: false,
    showLegend: false,
    showBand: false,
    yBounds: {},
    maxXpts: 1000,
    hoverTime: null,
    viewStart: null,
    viewEnd: null,
    bufFrom: null,
    bufTo: null,
    manualView: false,
    baseQuick: 21600,
    baseFrom: null,
    baseTo: null,
    sel: null,
    stockMarket: false,
    stockBar: "auto",
  };

  function prefKey() { return "roomPagePrefs_v1_" + PAGE_ID; }

  function loadLocalPrefs() {
    try {
      const raw = localStorage.getItem(prefKey());
      if (!raw) return;
      const p = JSON.parse(raw);
      if (p && typeof p === "object") {
        if (p.display) state.userPrefs.display = p.display;
        if (p.plot) state.userPrefs.plot = p.plot;
        if (p.detectorEnabled) state.detectorEnabled = p.detectorEnabled;
        if (p.layout) state.layout = p.layout;
        if (typeof p.autoY === "boolean") state.autoY = p.autoY;
        if (typeof p.showLegend === "boolean") state.showLegend = p.showLegend;
        if (typeof p.showBand === "boolean") state.showBand = p.showBand;
        if (p.maxXpts) state.maxXpts = p.maxXpts;
        if (p.yBounds) state.yBounds = p.yBounds;
        if (Array.isArray(p.highlights)) state.highlights = p.highlights;
        /* t165u: remembered Statistic checkboxes (min/max/avg/std) */
        if (p.statsVisible && typeof p.statsVisible === "object") {
          ["min", "max", "avg", "std"].forEach((k) => {
            if (typeof p.statsVisible[k] === "boolean") state.statsVisible[k] = p.statsVisible[k];
          });
        }
      }
    } catch (_) {}
  }

  function saveLocalPrefs() {
    try {
      localStorage.setItem(prefKey(), JSON.stringify({
        display: state.userPrefs.display,
        plot: state.userPrefs.plot,
        detectorEnabled: state.detectorEnabled,
        layout: state.layout,
        autoY: state.autoY,
        showLegend: state.showLegend,
        showBand: state.showBand,
        maxXpts: state.maxXpts,
        yBounds: state.yBounds,
        highlights: state.highlights,
        statsVisible: state.statsVisible,
      }));
    } catch (_) {}
  }

  function effectiveDisplay(m) {
    if (m.display) return true;
    return Boolean(m.user_decided_display && state.userPrefs.display[m.key]);
  }

  function effectivePlot(m) {
    if (m.type === "text") return false;
    if (m.plot) return true;
    return Boolean(m.user_decided_plot && state.userPrefs.plot[m.key]);
  }

  function fmtVal(val, digits) {
    const d = digits != null ? digits : 1;
    if (G.RoomIoTDom && G.RoomIoTDom.fmtVal) return typeof val === "number" ? G.RoomIoTDom.fmtVal(val, d) : G.RoomIoTDom.fmtVal(val);
    if (val === null || val === undefined) return "–";
    if (typeof val === "number") return Number.isFinite(val) ? val.toFixed(d) : "–";
    return String(val);
  }

  function fmtTs(ts) {
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return pad(d.getMonth() + 1) + "/" + pad(d.getDate()) + " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  function syncRangeInputs() {
    if (!state.from || !state.to) return;
    const setDT = (ts, dId, hId, mId) => {
      const d = new Date(ts * 1000);
      const pad = (n) => String(n).padStart(2, "0");
      if ($(dId)) $(dId).value = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
      if ($(hId)) $(hId).value = pad(d.getHours());
      if ($(mId)) $(mId).value = pad(d.getMinutes());
    };
    setDT(state.from, "fromDate", "fromH", "fromM");
    setDT(state.to, "toDate", "toH", "toM");
  }

  function readCustomRange() {
    const parseDT = (dId, hId, mId) => {
      const dv = $(dId) && $(dId).value;
      if (!dv) return null;
      const parts = dv.split("-").map(Number);
      const hh = Number($(hId) && $(hId).value) || 0;
      const mm = Number($(mId) && $(mId).value) || 0;
      return Math.floor(new Date(parts[0], parts[1] - 1, parts[2], hh, mm, 0).getTime() / 1000);
    };
    const f = parseDT("fromDate", "fromH", "fromM");
    const t = parseDT("toDate", "toH", "toM");
    if (f && t && t > f) {
      state.rangeSec = null;
      state.from = f;
      state.to = t;
      return true;
    }
    return false;
  }


  function layoutIconSvg(icon, cols, rows, cells) {
    const drawGrid = (c, r, cellArr) => {
      const pad = 2, gap = 1.6, w = (20 - pad * 2 - gap * (c - 1)) / c, h = (20 - pad * 2 - gap * (r - 1)) / r;
      let rects = "";
      for (let ri = 0; ri < r; ri++) {
        for (let ci = 0; ci < c; ci++) {
          const x = (pad + ci * (w + gap)).toFixed(1), y = (pad + ri * (h + gap)).toFixed(1);
          const idx = ri * c + ci;
          const empty = cellArr && idx < cellArr.length && !cellArr[idx];
          if (empty) {
            rects += '<rect x="' + x + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="1" fill="none" stroke="currentColor" stroke-width="1" stroke-dasharray="1.5 1.2" opacity="0.55"></rect>';
          } else {
            rects += '<rect x="' + x + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="1" stroke="none"></rect>';
          }
        }
      }
      return '<svg viewBox="0 0 20 20" aria-hidden="true">' + rects + "</svg>";
    };
    if (icon === "cols-2") return drawGrid(2, 1);
    if (icon === "rows-2") return drawGrid(1, 2);
    if (icon === "single") return drawGrid(1, 1);
    if (icon === "grid-2x2") return drawGrid(2, 2);
    if (icon === "cols-3") return drawGrid(3, 1);
    if (icon === "rows-3") return drawGrid(1, 3);
    if (icon === "grid-2x3") return drawGrid(2, 3);
    if (icon === "grid-3x2") return drawGrid(3, 2);
    return drawGrid(Math.max(1, Math.min(4, cols || 1)), Math.max(1, Math.min(4, rows || 1)), cells);
  }

  function pageLayouts() {
    const p = state.page;
    if (p && Array.isArray(p.layouts) && p.layouts.length) return p.layouts;
    const ids = ((p && p.charts) || []).map((c) => c.id);
    if (ids.length >= 2) {
      return [
        { id: "lr", name: "Side by side", icon: "cols-2", cols: 2, rows: 1, cells: ids.slice(0, 2) },
        { id: "ud", name: "Stacked", icon: "rows-2", cols: 1, rows: ids.length, cells: ids.slice() },
      ];
    }
    return [{ id: "single", name: "Single", icon: "single", cols: 1, rows: 1, cells: ids.slice(0, 1) }];
  }

  function activeLayout() {
    const list = pageLayouts();
    const mapped = state.layout === "sbs" ? "lr" : state.layout;
    return list.find((l) => l.id === mapped)
      || list.find((l) => l.id === (state.page && state.page.default_layout))
      || list.find((l) => l.id === "ud")
      || list[0];
  }

  function chartById(cid) {
    return ((state.page && state.page.charts) || []).find((c) => c.id === cid) || null;
  }

  function metricByKey(key) {
    return ((state.page && state.page.metrics) || []).find((m) => m.key === key) || null;
  }

  /* Per-plot types (static/charttypes.js). Without that script every plot stays a line. */
  function CT() { return window.RoomChartTypes || null; }
  function chartType(ch) { return CT() && ch && ch.type ? CT().typeOf(ch) : "line"; }
  function chartIsPanel(ch) { const t = chartType(ch); return t === "pie" || t === "text"; }
  /* The global stock-style switch only affects line plots. */
  function candleMode(ch, span) {
    const t = chartType(ch);
    if (t === "candle") { const c = CT().opts(ch).bucket; return { b: stockBucketS(span, c || "auto"), own: true, auto: !c }; }
    if (t === "line" && state.stockMarket) return { b: stockBucketS(span, state.stockBar), own: false, auto: state.stockBar === "auto" };
    return null;
  }
  function barBucketFor(ch, span) {
    const o = CT().opts(ch);
    const [f, t] = viewWindow();
    if (!o.bucket) return stockAutoBar(span);
    const steps = chartPlottedMetrics(ch).map((m) => CT().medianStep(seriesOf(m.key).filter((p) => p[0] >= f && p[0] <= t))).filter((x) => x > 0);
    return CT().barBucket(span, o.bucket, stockAutoBar, steps.length ? Math.min.apply(null, steps) : 0);
  }

  function chartAxes(ch) {
    if (Array.isArray(ch.axes) && ch.axes.length) return ch.axes;
    const legacy = ((state.page && state.page.metrics) || []).filter((m) => m.chart_id === ch.id).map((m) => m.key);
    return [{ name: ch.title || ch.id, ticks: "left", y_min: ch.y_min != null ? ch.y_min : null, y_max: ch.y_max != null ? ch.y_max : null, metrics: legacy }];
  }

  function chartPlottedMetrics(ch) {
    const out = [];
    const seen = new Set();
    chartAxes(ch).forEach((ax) => {
      (ax.metrics || []).forEach((k) => {
        if (seen.has(k)) return;
        const m = metricByKey(k);
        if (m && effectivePlot(m)) { seen.add(k); out.push(m); }
      });
    });
    /* t162u: statistics and legend follow the Metrics table order */
    const order = new Map(((state.page && state.page.metrics) || []).map((m, i) => [m.key, i]));
    return out.sort((a, b) => (order.has(a.key) ? order.get(a.key) : 1e9) - (order.has(b.key) ? order.get(b.key) : 1e9));
  }

  function axisBoundsKey(chartId, axisIdx) {
    return chartId + "::" + axisIdx;
  }

  function buildLayoutButtons() {
    const box = $("laySel");
    if (!box || !state.page) return;
    box.innerHTML = "";
    const layouts = pageLayouts();
    const cur = activeLayout();
    state.layout = cur.id;
    layouts.forEach((ly) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.lay = ly.id;
      btn.title = ly.name || ly.id;
      btn.setAttribute("aria-label", ly.name || ly.id);
      btn.innerHTML = layoutIconSvg(ly.icon || "auto", ly.cols, ly.rows, ly.cells);
      btn.classList.toggle("on", ly.id === cur.id);
      btn.addEventListener("click", () => {
        state.layout = ly.id;
        markLayout();
        saveLocalPrefs();
        renderYBounds();
        renderCharts();
        evaluateHighlights();
      });
      box.appendChild(btn);
    });
  }

  function renderYBounds() {
    const yb = $("chartYBounds");
    if (!yb || !state.page) return;
    yb.innerHTML = "";
    const ly = activeLayout();
    const visIds = [];
    (ly.cells || []).forEach((cid) => { if (cid && !visIds.includes(cid)) visIds.push(cid); });
    const visCharts = visIds.map(chartById).filter(Boolean);
    const list = visCharts.length ? visCharts : (state.page.charts || []);

    list.forEach((ch) => {
      if (chartIsPanel(ch)) return;
      const axes = chartAxes(ch);
      axes.forEach((ax, ai) => {
        const bk = axisBoundsKey(ch.id, ai);
        const cur = state.yBounds[bk] || { min: ax.y_min, max: ax.y_max };
        const row = document.createElement("div");
        row.className = "r";
        const lbl = document.createElement("label");
        lbl.textContent = axes.length > 1 ? ((ax.name || ("Axis " + (ai + 1)))) : (ch.title || ch.id);
        lbl.title = ch.title + (ax.name ? " — " + ax.name : "");
        const inpMin = document.createElement("input");
        inpMin.type = "number"; inpMin.step = "any"; inpMin.placeholder = "min";
        if (cur.min !== null && cur.min !== undefined) inpMin.value = cur.min;
        const dash = document.createElement("span");
        dash.className = "yb-dash";
        dash.textContent = "–";
        const pair = document.createElement("span");
        pair.className = "yb-pair";
        const inpMax = document.createElement("input");
        inpMax.type = "number"; inpMax.step = "any"; inpMax.placeholder = "max";
        if (cur.max !== null && cur.max !== undefined) inpMax.value = cur.max;

        const onChg = () => {
          state.yBounds[bk] = {
            min: inpMin.value === "" ? null : Number(inpMin.value),
            max: inpMax.value === "" ? null : Number(inpMax.value),
          };
          state.autoY = false;
          if ($("autoY")) $("autoY").checked = false;
          saveLocalPrefs();
          renderCharts();
        };
        inpMin.addEventListener("change", onChg);
        inpMax.addEventListener("change", onChg);
        pair.append(inpMin, dash, inpMax);
        row.append(lbl, pair);
        yb.appendChild(row);
      });
    });
  }

  function buildSidebarControls() {
    const page = state.page;
    buildLayoutButtons();
    renderYBounds();

    const udBox = $("userDecidedBox");
    if (udBox) {
      /* t156u/t158u: one row per metric — name pill (with the metric colour dot) on the left, Show / Plot on the right.
         Every metric is listed: fixed "always" options are checked + disabled, fixed "never" options unchecked + disabled,
         user-decided options stay toggleable. */
      udBox.innerHTML = "";
      (page.metrics || []).forEach((m) => {
        const udShow = !m.display && Boolean(m.user_decided_display);
        const udPlot = !m.plot && Boolean(m.user_decided_plot) && m.type !== "text";
        /* t160u: metrics whose Show and Plot are both fixed are not listed */
        if (!udShow && !udPlot) return;
        const name = String(m.label || m.key);
        const row = document.createElement("div");
        row.className = "ud-row";
        row.dataset.udKey = m.key;
        const pill = document.createElement("span");
        pill.className = "ud-pill";
        pill.title = name;
        const dot = document.createElement("span");
        dot.className = "pe-mchip-dot";
        dot.style.background = m.color || "#0e7490";
        const nm = document.createElement("span");
        nm.className = "ud-pill-name";
        nm.textContent = name;
        pill.append(dot, nm);
        const opts = document.createElement("span");
        opts.className = "ud-opts";
        const mk = (kind, text) => {
          const lb = document.createElement("label");
          lb.className = "ud-opt";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          const isDisplay = kind === "display";
          const toggle = isDisplay ? udShow : udPlot;
          if (toggle) {
            if (isDisplay) {
              cb.dataset.udDisplay = m.key;
              cb.checked = Boolean(state.userPrefs.display[m.key]);
              cb.addEventListener("change", () => {
                state.userPrefs.display[m.key] = cb.checked;
                saveLocalPrefs();
                renderTiles();
                renderCharts();
              });
            } else {
              cb.dataset.udPlot = m.key;
              cb.checked = Boolean(state.userPrefs.plot[m.key]);
              cb.addEventListener("change", () => {
                state.userPrefs.plot[m.key] = cb.checked;
                saveLocalPrefs();
                renderCharts();
              });
            }
          } else {
            const always = isDisplay ? Boolean(m.display) : Boolean(m.plot) && m.type !== "text";
            cb.checked = always;
            cb.disabled = true;
            lb.classList.add("ud-fixed");
            lb.title = text + (always ? ": always" : ": never") + " (fixed in Edit dashboard)";
          }
          lb.append(cb, document.createTextNode(" " + text));
          return lb;
        };
        opts.append(mk("display", "Show"), mk("plot", "Plot"));
        row.append(pill, opts);
        udBox.appendChild(row);
      });
    }

    const detBox = $("detectorsBox");
    if (detBox) {
      detBox.innerHTML = "";
      (page.detectors || []).forEach((did) => {
        const meta = state.detectorsMeta[did] || { id: did, name: did };
        if (state.detectorEnabled[did] === undefined) state.detectorEnabled[did] = true;
        const wrap = document.createElement("div");
        wrap.className = "det-item";
        const lb = document.createElement("label");
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.dataset.detector = did;
        cb.checked = Boolean(state.detectorEnabled[did]);
        const sumEl = document.createElement("div");
        sumEl.className = "det-sum";
        sumEl.id = "detSum_" + did;
        sumEl.textContent = cb.checked ? "Running…" : "Off";

        cb.addEventListener("change", () => {
          state.detectorEnabled[did] = cb.checked;
          saveLocalPrefs();
          if (cb.checked) {
            runDetector(did);
          } else {
            delete state.detectorResults[did];
            sumEl.textContent = "Off";
            renderCharts();
          }
        });
        lb.append(cb, document.createTextNode(" " + meta.name));
        wrap.append(lb, sumEl);
        detBox.appendChild(wrap);
      });
    }

  }

  /* ---------------- t102u: header "updated Xs ago" chip + live clock ---------------- */
  function fmtRel(s) {
    s = Math.max(0, Math.floor(s));
    if (s < 60) return s + "s";
    if (s < 3600) return Math.floor(s / 60) + "m";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return m ? h + "h " + m + "m" : h + "h";
  }
  function fmtClock(d) {
    let h = d.getHours(); const ap = h < 12 ? "AM" : "PM"; h = h % 12 || 12;
    return h + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()) + " " + ap;
  }
  function latestSampleTs() {
    let ts = 0;
    const latest = (state.data && state.data.latest) || {};
    (state.page && state.page.metrics || []).filter(effectiveDisplay).forEach((m) => {
      const l = latest[m.key];
      if (l && l.ts && l.ts > ts) ts = l.ts;
    });
    if (!ts) Object.keys(latest).forEach((k) => { if (latest[k] && latest[k].ts > ts) ts = latest[k].ts; });
    return ts;
  }
  function ensureUpdatedChip() {
    let chip = $("updatedChip");
    if (chip) return chip;
    chip = document.createElement("span");
    chip.id = "updatedChip";
    chip.className = "updated-chip";
    chip.setAttribute("aria-live", "polite");
    const brand = document.querySelector(".header-bar .brand, header .brand");
    if (brand && brand.parentNode) brand.parentNode.insertBefore(chip, brand.nextSibling);
    return chip;
  }
  function tickHeader() {
    const clock = $("clock");
    if (clock) clock.textContent = fmtClock(new Date());
    const chip = ensureUpdatedChip();
    const ts = latestSampleTs();
    chip.textContent = ts ? "updated " + fmtRel(Math.floor(Date.now() / 1000) - ts) + " ago" : "";
    chip.hidden = !ts;
  }

  /* t102u: KPI tiles are label + big value + unit only (no age, no min/max/avg). */
  function renderTiles() {
    const box = $("pgTiles");
    if (!box || !state.page || !state.data) return;
    box.innerHTML = "";
    const metrics = (state.page.metrics || []).filter(effectiveDisplay);
    box.className = "nowbar";
    box.hidden = metrics.length === 0;
    metrics.forEach((m, i) => {
      if (i > 0) {
        const dv = document.createElement("div");
        dv.className = "div";
        box.appendChild(dv);
      }
      const lat = state.data.latest && state.data.latest[m.key];
      const tile = document.createElement("div");
      tile.className = "now";
      tile.dataset.metricKey = m.key;
      tile.style.setProperty("--mc", m.color || "var(--ink)");
      const lbl = document.createElement("span");
      lbl.className = "lbl";
      lbl.textContent = m.label;
      const big = document.createElement("span");
      big.className = "big";
      const b = document.createElement("b");
      const v = lat ? lat.value : null;
      const isBool = m.type === "bool" || m.unit === "bool" || typeof v === "boolean";
      if (isBool) {
        b.textContent = v === true ? "True" : v === false ? "False" : "\u2013";
      } else if (m.type === "text") {
        b.textContent = v == null ? "\u2013" : String(v);
      } else {
        b.textContent = fmtVal(v, m.digits);
      }
      big.appendChild(b);
      if (m.unit && m.type !== "text" && !isBool) {
        big.appendChild(document.createTextNode(" "));
        const u = document.createElement("span");
        u.textContent = m.unit;
        big.appendChild(u);
      }
      tile.append(lbl, big);
      box.appendChild(tile);
    });
    tickHeader();
  }

  /* ---------------- t102u: statistics in the top-right of each chart (.ct .accap) ---------------- */
  function viewWindow() {
    if (state.viewStart != null && state.viewEnd != null) return [state.viewStart, state.viewEnd];
    const rg = (state.data && state.data.range) || {};
    return [rg.from, rg.to];
  }

  function statsInView(m) {
    const [f, t] = viewWindow();
    const pts = seriesOf(m.key)
      .filter((p) => p[1] !== null && p[1] !== undefined && Number.isFinite(p[1]) && (f == null || p[0] >= f) && (t == null || p[0] <= t));
    if (!pts.length) return null;
    let mn = Infinity, mx = -Infinity, sum = 0;
    pts.forEach((p) => { if (p[1] < mn) mn = p[1]; if (p[1] > mx) mx = p[1]; sum += p[1]; });
    const avg = sum / pts.length;
    /* t158u: population standard deviation over the same in-view points as min/max/avg */
    let sq = 0;
    pts.forEach((p) => { sq += (p[1] - avg) * (p[1] - avg); });
    return { min: mn, max: mx, avg: avg, std: Math.sqrt(sq / pts.length), count: pts.length };
  }

  function statText(m) {
    if (!state.data || m.type === "text") return "";
    const st = statsInView(m);
    if (!st || !st.count) return "";
    const bits = [];
    if (state.statsVisible.min && st.min != null) bits.push("min " + fmtVal(st.min, m.digits));
    if (state.statsVisible.max && st.max != null) bits.push("max " + fmtVal(st.max, m.digits));
    if (state.statsVisible.avg && st.avg != null) bits.push("avg " + fmtVal(st.avg, m.digits));
    if (state.statsVisible.std && st.std != null) bits.push("std " + fmtVal(st.std, m.digits));
    return bits.join(" \u00b7 ");
  }

  function chartStatsText(assigned) {
    const list = assigned.filter((m) => m.type !== "text");
    return list.map((m) => {
      const t = statText(m);
      if (!t) return "";
      return list.length > 1 ? m.label + " " + t : t;
    }).filter(Boolean).join("  |  ");
  }

  function renderStats() {
    renderCharts();
  }

  /* t158u: Data & Sensor shows only the sensor names (links to the sensor page); sampling-interval
     controls and storage estimates were removed from the dashboard sidebar. */
  function renderSensors() {
    const box = $("sensorList");
    if (!box || !state.data) return;
    const sensors = state.data.sensors || [];
    const ids = sensors.map((s) => s.id).join(",");
    if (box.dataset.ids === ids && box.children.length) return;
    box.innerHTML = "";
    box.dataset.ids = ids;
    sensors.forEach((s) => {
      const row = document.createElement("div");
      row.className = "ds-sensor";
      row.dataset.sensor = s.id;
      const head = document.createElement("div");
      head.className = "ds-head ds-info";
      const a = document.createElement("a");
      a.href = s.link || ("sensors.html?id=" + encodeURIComponent(s.id));
      a.textContent = s.name || s.id;
      head.appendChild(a);
      row.appendChild(head);
      box.appendChild(row);
    });
  }

  function matchHighlight(val, rule) {
    if (val === null || val === undefined || !Number.isFinite(val)) return false;
    if (rule.op === ">") return val > rule.value;
    if (rule.op === ">=") return val >= rule.value;
    if (rule.op === "<") return val < rule.value;
    if (rule.op === "<=") return val <= rule.value;
    if (rule.op === "between") {
      const lo = Math.min(rule.value, rule.value2 != null ? rule.value2 : rule.value);
      const hi = Math.max(rule.value, rule.value2 != null ? rule.value2 : rule.value);
      return val >= lo && val <= hi;
    }
    return false;
  }

  function axisPx() { return (window.RoomFonts && window.RoomFonts.px) ? window.RoomFonts.px("axis") : 11; }
  function cssVar(name, fb) {
    try { const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim(); if (v) return v; } catch (_) {}
    return fb;
  }
  function pad2(n) { return String(n).padStart(2, "0"); }

  /* ---------------- t125u: Stock market style (OHLC candlesticks) ----------------
     Each plotted numeric series is folded into time-aligned buckets [start, open, high, low, close, count].
     Auto picks the first clean bar length whose visible window holds at most 55 bars, so candles stay
     readable at any zoom level. Up (close >= open) candles are green, down candles red. */
  const STOCK_AUTO_BARS = [60, 300, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400];
  const STOCK_BAR_CHOICES = ["auto", "300", "900", "1800", "3600", "7200", "14400", "86400"];
  const STOCK_UP = "#16a34a", STOCK_DOWN = "#dc2626";
  const STOCK_UP_ALT = "#22c55e", STOCK_DOWN_ALT = "#ef4444";
  let stockActiveBarS = null;

  function stockBarLabel(sec) {
    if (!(sec > 0)) return "";
    if (sec % 86400 === 0) return (sec / 86400) + "d";
    if (sec % 3600 === 0) return (sec / 3600) + "h";
    if (sec % 60 === 0) return (sec / 60) + "m";
    return sec + "s";
  }

  function stockAutoBar(spanS) {
    const span = Math.max(1, Number(spanS) || 1);
    for (const b of STOCK_AUTO_BARS) if (span / b <= 55) return b;
    let b = 86400;
    while (span / b > 55) b *= 2;
    return b;
  }

  function stockBucketS(spanS, choice) {
    if (choice && choice !== "auto") {
      const n = Number(choice);
      if (Number.isFinite(n) && n > 0) return n;
    }
    return stockAutoBar(spanS);
  }

  /* pts: [[ts, value], ...] (any order). Buckets overlapping [xs, xe] are kept; empty buckets are skipped. */
  function stockOHLC(pts, bucketS, xs, xe) {
    const map = new Map();
    (pts || []).forEach((p) => {
      const ts = p[0], v = p[1];
      if (!Number.isFinite(ts) || v === null || v === undefined || !Number.isFinite(v)) return;
      const start = Math.floor(ts / bucketS) * bucketS;
      if (xs != null && start + bucketS <= xs) return;
      if (xe != null && start > xe) return;
      let c = map.get(start);
      if (!c) { map.set(start, { start, open: v, high: v, low: v, close: v, count: 1, t0: ts, t1: ts }); return; }
      if (ts < c.t0) { c.t0 = ts; c.open = v; }
      if (ts >= c.t1) { c.t1 = ts; c.close = v; }
      if (v > c.high) c.high = v;
      if (v < c.low) c.low = v;
      c.count++;
    });
    return [...map.values()].sort((a, b) => a.start - b.start)
      .map((c) => [c.start, c.open, c.high, c.low, c.close, c.count]);
  }

  function loadStockPrefs() {
    try { state.stockMarket = localStorage.getItem("stockMarketStyle") === "1"; } catch (_) {}
    try {
      const b = localStorage.getItem("stockBarInterval");
      state.stockBar = STOCK_BAR_CHOICES.includes(b) ? b : "auto";
    } catch (_) {}
  }

  function syncStockControls() {
    const chk = $("stockMarketChk"), row = $("stockBarRow"), sel = $("stockBarSel");
    if (chk) chk.checked = Boolean(state.stockMarket);
    if (row) row.hidden = !state.stockMarket;
    if (sel) {
      sel.value = state.stockBar;
      const auto = sel.querySelector('option[value="auto"]');
      if (auto) auto.textContent = (state.stockMarket && state.stockBar === "auto" && stockActiveBarS) ? ("Auto (" + stockBarLabel(stockActiveBarS) + ")") : "Auto";
    }
  }

  /* t101u: chart renderer ported from the production op0-dht:8080 canvas chart:
     margins mL 42 / mR 8 (42 with a second axis), mT 6, mB 18 (28 with a date line);
     5 horizontal gridlines, Y labels toFixed(1); nice X steps labelled HH:MM (+ M/D);
     semibold 11px axis font; lineWidth 1.7 with gap breaks; on-canvas hover labels. */
  function drawChartCanvas(canvas, chart) {
    if (!canvas || !canvas.getContext) return;
    let g = null;
    try { g = canvas.getContext("2d"); } catch (_) { return; }
    if (!g) return;

    const dpr = (typeof window !== "undefined" && window.devicePixelRatio) || 1;
    const rect = canvas.getBoundingClientRect ? canvas.getBoundingClientRect() : { width: 600, height: 260 };
    const W = Math.round(rect.width || 600), H = Math.round(rect.height || 260);
    if (!W || !H) return;
    canvas.width = W * dpr; canvas.height = H * dpr;
    g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
    g.font = "600 " + axisPx() + "px system-ui,sans-serif";
    const grid = cssVar("--chart-grid", "#e2e6ea"), lab = cssVar("--chart-label", "#3d4753"), muted = cssVar("--muted", "#6b7280");

    const axesDef = chartAxes(chart);
    const axisEntries = axesDef.map((ax, ai) => {
      const ms = (ax.metrics || []).map(metricByKey).filter((m) => m && effectivePlot(m) && m.type !== "text" && m.type !== "bool");
      const series = ms.map((m) => ({
        metric: m,
        axisIdx: ai,
        color: m.color || cssVar("--accent", "#2563eb"),
        pts: seriesOf(m.key).filter((p) => p[1] !== null && p[1] !== undefined && Number.isFinite(p[1])),
      }));
      return { ax, ai, ticks: ax.ticks || "left", series };
    });

    const allSeries = [];
    axisEntries.forEach((ae) => ae.series.forEach((s) => allSeries.push(s)));
    const nPts = allSeries.reduce((a, s) => a + s.pts.length, 0);
    const rg = (state.data && state.data.range) || {};
    const allTs = [];
    allSeries.forEach((s) => s.pts.forEach((p) => allTs.push(p[0])));
    const vw = viewWindow();
    const xs = vw[0] != null ? vw[0] : (rg.from != null ? rg.from : (allTs.length ? Math.min.apply(null, allTs) : 0));
    const xe = vw[1] != null ? vw[1] : (rg.to != null ? rg.to : (allTs.length ? Math.max.apply(null, allTs) : 1));
    const span = xe - xs;

    if (!nPts) {
      g.fillStyle = muted; g.textAlign = "center"; g.textBaseline = "middle";
      g.fillText("no data", W / 2, H / 2);
      canvas._hoverGeom = null;
      canvas._yRanges = [];
      return;
    }

    const leftAxes = axisEntries.filter((ae) => ae.ticks === "left");
    const rightAxes = axisEntries.filter((ae) => ae.ticks === "right");
    const hasLeft = leftAxes.length > 0;
    const hasRight = rightAxes.length > 0;
    const hideAxisName = mergedSingleAxisUnit(chart) !== null;
    const hasAxisTitles = !hideAxisName && axisEntries.some((ae) => ae.ticks !== "none" && ae.ax.name);

    const steps = [1, 5, 15, 30, 60, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400, 172800, 604800, 1209600, 2592000];
    const step = steps.find((s) => span / s <= 6) || 2592000;
    const dayKey = (s) => { const d = new Date(s * 1000); return d.getFullYear() + "-" + d.getMonth() + "-" + d.getDate(); };
    const dateLine = step < 86400 && dayKey(xs) !== dayKey(xe);
    const mL = hasLeft ? (leftAxes.length > 1 ? 50 : 44) : 10;
    const mR = hasRight ? (rightAxes.length > 1 ? 50 : 44) : 10;
    const mT = hasAxisTitles ? 18 : 6;
    const mB = dateLine ? 28 : 18;
    const pw = Math.max(10, W - mL - mR), ph = Math.max(10, H - mT - mB);

    /* t105u: auto-scale Y — visible [xs, xe] window per axis */
    const inView = (p) => p[0] >= xs && p[0] <= xe;
    const padFor = (list) => {
      const units = list.map((s) => String(s.metric.unit || ""));
      if (units.length && units.every((u) => /%/.test(u))) return [0.12, 1];
      if (units.some((u) => /°|C\b/.test(u))) return [0.14, 0.4];
      return [0.12, 0];
    };

    const ctype = chartType(chart);
    const cm = ctype === "line" ? null : candleMode(chart, span);
    const bopts = ctype === "bar" ? CT().opts(chart) : null;
    if (bopts && bopts.bucket) bopts.bucket = barBucketFor(chart, span);
    const bars = bopts ? CT().barModel(allSeries, xs, xe, bopts, stockAutoBar) : null;

    const yr = axisEntries.map((ae) => {
      const bk = axisBoundsKey(chart.id, ae.ai);
      const b = state.yBounds[bk] || { min: ae.ax.y_min, max: ae.ax.y_max };
      const fixed = !state.autoY && b.min != null && b.max != null && Number.isFinite(b.min) && Number.isFinite(b.max) && b.max > b.min;
      if (fixed) return [b.min, b.max];
      let lo = Infinity, hi = -Infinity;
      if (bars) { const br = bars.range(ae.ai); if (br) return br; }
      if (cm) {
        ae.series.forEach((s) => stockOHLC(s.pts, cm.b, xs, xe).forEach((c) => { if (c[3] < lo) lo = c[3]; if (c[2] > hi) hi = c[2]; }));
      } else if (state.stockMarket && !bars) {
        const bsY = stockBucketS(span, state.stockBar);
        ae.series.forEach((s) => stockOHLC(s.pts, bsY, xs, xe).forEach((c) => { if (c[3] < lo) lo = c[3]; if (c[2] > hi) hi = c[2]; }));
      } else {
        ae.series.forEach((s) => s.pts.forEach((p) => { if (inView(p)) { const vLo = p.length >= 4 ? p[2] : p[1], vHi = p.length >= 4 ? p[3] : p[1]; if (vLo < lo) lo = vLo; if (vHi > hi) hi = vHi; } }));
      }
      if (!Number.isFinite(lo)) {
        ae.series.forEach((s) => s.pts.forEach((p) => { const vLo = p.length >= 4 ? p[2] : p[1], vHi = p.length >= 4 ? p[3] : p[1]; if (vLo < lo) lo = vLo; if (vHi > hi) hi = vHi; }));
      }
      if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
      if (lo === hi) { lo -= 1; hi += 1; }
      const pf = padFor(ae.series);
      const p = Math.max((hi - lo) * pf[0], pf[1]);
      return [lo - p, hi + p];
    });

    const X = (t) => mL + (t - xs) / ((xe - xs) || 1) * pw;
    const Yof = (ai) => (v) => mT + (1 - (v - yr[ai][0]) / ((yr[ai][1] - yr[ai][0]) || 1)) * ph;
    canvas._yRanges = yr.map((r) => r.slice());
    canvas._axisMeta = axisEntries.map((ae) => ({ name: ae.ax.name, ticks: ae.ticks, metrics: ae.series.map((s) => s.metric.key) }));
    canvas._yVisible = allSeries.map((s) => { const v = s.pts.filter(inView).map((p) => p[1]); return v.length ? [Math.min.apply(null, v), Math.max.apply(null, v)] : null; });

    /* detector shading, behind grid and traces */
    Object.keys(state.detectorResults).forEach((did) => {
      if (!state.detectorEnabled[did]) return;
      const res = state.detectorResults[did];
      g.save(); g.fillStyle = cssVar("--ac-band", "rgba(90,169,230,.16)");
      ((res && res.intervals) || []).forEach((iv) => {
        const a = Math.max(iv.start, xs), e = Math.min(iv.end, xe);
        if (e > a) { if (iv.color) g.fillStyle = iv.color; g.fillRect(X(a), mT, X(e) - X(a), ph); }
      });
      g.restore();
    });

    /* highlight-rule bands */
    const flb = flBandsByChart[chart.id] || [];
    if (flb.length) {
      g.save();
      for (const bd of flb) {
        g.fillStyle = hexToRgba(bd.color || "#e0663d", 0.18);
        for (const sp of bd.spans) {
          const a = Math.max(sp[0], xs), b = Math.min(sp[1], xe);
          if (b > a) g.fillRect(X(a), mT, X(b) - X(a), ph);
        }
      }
      g.restore();
    }

    const axisColor = (ae) => {
      // t115u: explicit axis text color from the editor's Ticks settings
      const custom = String((ae.ax && ae.ax.color) || "").trim();
      if (/^#[0-9a-fA-F]{6}$/.test(custom)) return custom;
      if (axisEntries.length > 1 && ae.series.length) return ae.series[0].color;
      return lab;
    };
    const axisHeading = (ae) => {
      const nm = String(ae.ax.name || "").trim();
      const units = [...new Set(ae.series.map((s) => String(s.metric.unit || "").trim()).filter(Boolean))];
      if (units.length === 1 && nm && !nm.includes(units[0])) return nm + " (" + units[0] + ")";
      return nm || (units.length === 1 ? units[0] : "");
    };

    /* Axis names at top-left / top-right (default display instead of individual metric labels) */
    if (hasAxisTitles) {
      g.textBaseline = "top";
      if (hasLeft) {
        g.textAlign = "left";
        g.fillStyle = axisColor(leftAxes[0]);
        g.fillText(leftAxes.map(axisHeading).filter(Boolean).join(" / "), mL, 2);
      }
      if (hasRight) {
        g.textAlign = "right";
        g.fillStyle = axisColor(rightAxes[0]);
        g.fillText(rightAxes.map(axisHeading).filter(Boolean).join(" / "), W - mR, 2);
      }
    }

    /* Horizontal gridlines + Left / Right Y ticks (respecting ticks: left | right | none) */
    g.textBaseline = "middle";
    for (let k = 0; k <= 4; k++) {
      const y = mT + ph * k / 4, f = k / 4;
      g.strokeStyle = grid; g.lineWidth = 1; g.beginPath(); g.moveTo(mL, y); g.lineTo(W - mR, y); g.stroke();
      if (hasLeft) {
        const aeL = leftAxes[0];
        const rL = yr[aeL.ai];
        g.textAlign = "right"; g.fillStyle = axisColor(aeL);
        g.fillText((rL[1] - (rL[1] - rL[0]) * f).toFixed(1), mL - 5, y);
      }
      if (hasRight) {
        const aeR = rightAxes[0];
        const rR = yr[aeR.ai];
        g.textAlign = "left"; g.fillStyle = axisColor(aeR);
        g.fillText((rR[1] - (rR[1] - rR[0]) * f).toFixed(1), W - mR + 5, y);
      }
    }

    /* X-axis ticks */
    g.textAlign = "center"; g.textBaseline = "top";
    const md = (d) => (d.getMonth() + 1) + "/" + d.getDate();
    let prevDay = null;
    for (let t = Math.ceil(xs / step) * step; t <= xe; t += step) {
      const x = X(t), d = new Date(t * 1000);
      g.strokeStyle = grid; g.beginPath(); g.moveTo(x, mT); g.lineTo(x, mT + ph); g.stroke();
      g.fillStyle = lab;
      if (step >= 86400) { g.fillText(md(d), x, mT + ph + 3); }
      else {
        g.fillText(pad2(d.getHours()) + ":" + pad2(d.getMinutes()), x, mT + ph + 3);
        const dk = dayKey(t);
        if (dateLine && dk !== prevDay) g.fillText(md(d), x, mT + ph + 15);
        prevDay = dk;
      }
    }

    /* t125u: candlesticks */
    const stockOn = ctype === "line" ? Boolean(state.stockMarket) : Boolean(cm);
    const stockBS = cm ? cm.b : stockOn ? stockBucketS(span, state.stockBar) : 0;
    const stockCandles = stockOn ? allSeries.map((s) => stockOHLC(s.pts, stockBS, xs, xe)) : [];
    if (stockOn && !cm) stockActiveBarS = stockBS;
    const K = Math.max(1, allSeries.length);

    /* Plot traces */
    g.save(); g.beginPath(); g.rect(mL, mT, pw, ph); g.clip();
    if (stockOn) {
      const slotW = stockBS / ((xe - xs) || 1) * pw;
      const subW = slotW / K;
      const gap = subW >= 4 ? 1 : 0;
      const bodyW = Math.max(1, Math.min(subW - gap, subW * 0.78, 28));
      allSeries.forEach((s, si) => {
        const Y = Yof(s.axisIdx);
        const hollow = si % 2 === 1;          // secondary series: hollow bodies so overlaps stay readable
        stockCandles[si].forEach((c) => {
          const up = c[4] >= c[1];
          const col = hollow ? (up ? STOCK_UP_ALT : STOCK_DOWN_ALT) : (up ? STOCK_UP : STOCK_DOWN);
          const cx = X(c[0]) + subW * (si + 0.5);
          const yH = Y(c[2]), yL = Y(c[3]);
          let top = Math.min(Y(c[1]), Y(c[4])), bot = Math.max(Y(c[1]), Y(c[4]));
          if (bot - top < 1.5) { const mid = (top + bot) / 2; top = mid - 0.75; bot = mid + 0.75; }
          const bx = cx - bodyW / 2;
          if (hollow && bodyW >= 3) {
            g.fillStyle = cssVar("--panel", "#fff");
            g.fillRect(bx, top, bodyW, bot - top);
            g.strokeStyle = col; g.lineWidth = 1.25;
            g.strokeRect(bx + 0.5, top, Math.max(1, bodyW - 1), bot - top);
          } else {
            g.fillStyle = col;
            g.fillRect(bx, top, bodyW, bot - top);
          }
          /* t127u: high/low wicks, drawn after the body. Upper wick high -> top of body, lower wick
             bottom of body -> low (never through a hollow body). A wick shorter than 1px is drawn
             1px long so it stays visible; longer wicks end exactly at y(high) / y(low). */
          const xw = Math.round(cx) + 0.5;
          g.strokeStyle = col; g.lineWidth = 1.25; g.lineCap = "butt";
          g.beginPath();
          if (yH < top - 0.01) { g.moveTo(xw, Math.min(yH, top - 1)); g.lineTo(xw, top); }
          if (yL > bot + 0.01) { g.moveTo(xw, bot); g.lineTo(xw, Math.max(yL, bot + 1)); }
          g.stroke();
        });
      });
    } else if (bars) {
      CT().drawBars(g, bars, bopts, { X, Yof, xs, rangeOf: (ai) => yr[ai] });
    } else
    allSeries.forEach((s) => {
      const Y = Yof(s.axisIdx), pts = s.pts;
      const lopts = CT() ? CT().lineOpts(chart, s.metric.key) : null;
      const dts = [];
      for (let j = 1; j < pts.length; j++) dts.push(pts[j][0] - pts[j - 1][0]);
      dts.sort((a, c) => a - c);
      const med = dts[dts.length >> 1] || 1;
      const gapT = Math.max(3600, med * 2.5);
      /* t141u: faint min-max band behind the average line when bucketed/rolled up ([ts, avg, min, max]) */
      /* t141u-b: the band shows the local min-max envelope. A 5-minute bucket on a multi-day view
         spans only a few samples, so its own min-max is often thinner than the line itself (humidity
         ~0.15 %RH). Widen each point's min/max to the min/max of the rolled-up points within
         +/- (visible span / 48) (~4 px each side on a desktop chart), and draw it at alpha 0.26. */
      const bandPts = !state.showBand ? null : (() => {
        if (!pts.some((r) => r.length >= 4)) return null;
        const half = Math.max(1, span / 48);
        const lo = pts.map((r) => (r.length >= 4 ? Math.min(r[2], r[3]) : r[1]));
        const hi = pts.map((r) => (r.length >= 4 ? Math.max(r[2], r[3]) : r[1]));
        const out = new Array(pts.length);
        for (let i = 0; i < pts.length; i++) {
          let mn = lo[i], mx = hi[i];
          for (let k = i - 1; k >= 0 && pts[i][0] - pts[k][0] <= half; k--) { if (lo[k] < mn) mn = lo[k]; if (hi[k] > mx) mx = hi[k]; }
          for (let k = i + 1; k < pts.length && pts[k][0] - pts[i][0] <= half; k++) { if (lo[k] < mn) mn = lo[k]; if (hi[k] > mx) mx = hi[k]; }
          out[i] = [pts[i][0], pts[i][1], mn, mx, pts[i].length];
        }
        return out;
      })();
      if (bandPts && bandPts.some((r) => r[4] >= 4 && r[2] !== r[3])) {
        g.save();
        g.fillStyle = s.color;
        g.globalAlpha = 0.26;
        if (lopts) g.globalAlpha = 0.26 * lopts.opacity;
        let seg = [];
        const flushBand = () => {
          if (seg.length >= 2) {
            g.beginPath();
            g.moveTo(X(seg[0][0]), Y(seg[0][3]));
            for (let k = 1; k < seg.length; k++) g.lineTo(X(seg[k][0]), Y(seg[k][3]));
            for (let k = seg.length - 1; k >= 0; k--) g.lineTo(X(seg[k][0]), Y(seg[k][2]));
            g.closePath();
            g.fill();
          }
          seg = [];
        };
        for (let j = 0; j < bandPts.length; j++) {
          const r = bandPts[j];
          if (seg.length && (r[0] - bandPts[j - 1][0]) > gapT) flushBand();
          if (r[4] >= 4) seg.push(r); else flushBand();
        }
        flushBand();
        g.restore();
      }
      if (lopts) { CT().drawLine(g, pts, s.color, lopts, { X, Y, gapT, left: mL, right: mL + pw, bottom: mT + ph }); return; }
      g.strokeStyle = s.color; g.lineWidth = 1.7; g.beginPath(); let pen = false;
      for (let j = 0; j < pts.length; j++) {
        const row = pts[j];
        if (pen && (row[0] - pts[j - 1][0]) > gapT) pen = false;
        const x = X(row[0]), y = Y(row[1]);
        if (pen) g.lineTo(x, y); else { g.moveTo(x, y); g.lineTo(x + 0.5, y); pen = true; }
      }
      g.stroke();
    });
    g.restore();

    /* drag-select band */
    if (state.sel) {
      const a = X(Math.max(state.sel.t0, xs)), b2 = X(Math.min(state.sel.t1, xe));
      g.save();
      g.fillStyle = cssVar("--sel-band", "rgba(100,108,122,.20)"); g.fillRect(a, mT, b2 - a, ph);
      g.strokeStyle = cssVar("--chart-axis", "#8b95a1"); g.lineWidth = 1;
      g.beginPath(); g.moveTo(a, mT); g.lineTo(a, mT + ph); g.moveTo(b2, mT); g.lineTo(b2, mT + ph); g.stroke();
      g.restore();
    }

    /* on-canvas hover crosshair + tooltip for all plotted metrics */
    if (stockOn && state.hoverTime != null && !state.sel) {
      /* snap to the candle bucket under the cursor (or the nearest non-empty bucket) */
      const starts = [...new Set([].concat(...stockCandles.map((cs) => cs.map((c) => c[0]))))].sort((a, b) => a - b);
      let bStart = null;
      const want = Math.floor(state.hoverTime / stockBS) * stockBS;
      if (starts.includes(want)) bStart = want;
      else {
        let bd = Infinity;
        starts.forEach((st) => { const d = Math.abs(st + stockBS / 2 - state.hoverTime); if (d < bd) { bd = d; bStart = st; } });
        if (bStart != null && bd > stockBS * 1.5) bStart = null;
      }
      if (bStart != null && bStart + stockBS > xs && bStart <= xe) {
        const x = X(bStart + stockBS / 2);
        g.strokeStyle = cssVar("--chart-axis", "#8b95a1"); g.lineWidth = 1;
        g.setLineDash([3, 3]);
        g.beginPath(); g.moveTo(x, mT); g.lineTo(x, mT + ph); g.stroke();
        g.setLineDash([]);
        const hm = (t) => { const d = new Date(t * 1000); return pad2(d.getHours()) + ":" + pad2(d.getMinutes()); };
        const hd = new Date(bStart * 1000);
        const lines = [(hd.getMonth() + 1) + "/" + hd.getDate() + " " + hm(bStart) + "\u2013" + hm(bStart + stockBS) + " \u00b7 " + stockBarLabel(stockBS) + " bar"];
        const lineCols = [cssVar("--ink", "#1f2933")];
        allSeries.forEach((s, si) => {
          const c = stockCandles[si].find((q) => q[0] === bStart);
          if (!c) return;
          const dg = s.metric.digits != null ? s.metric.digits : 1;
          const ch = c[4] - c[1];
          const u = s.metric.unit || "";
          const pref = allSeries.length > 1 ? (s.metric.label + "  ") : "";
          lines.push(pref + "O " + fmtVal(c[1], dg) + "  H " + fmtVal(c[2], dg) + "  L " + fmtVal(c[3], dg) + "  C " + fmtVal(c[4], dg) + u
            + "  " + (ch >= 0 ? "+" : "\u2212") + fmtVal(Math.abs(ch), dg));
          lineCols.push(ch >= 0 ? STOCK_UP : STOCK_DOWN);
          const Y = Yof(s.axisIdx);
          g.fillStyle = ch >= 0 ? STOCK_UP : STOCK_DOWN;
          g.beginPath(); g.arc(x, Math.max(mT, Math.min(mT + ph, Y(c[4]))), 2.5, 0, 7); g.fill();
        });
        let tw = 0;
        lines.forEach((t) => { tw = Math.max(tw, g.measureText(t).width); });
        tw += 10;
        const bh = lines.length * 16 + 4;
        const bx = Math.max(mL, Math.min(x + 8, W - mR - tw)), by = mT + 1;
        g.fillStyle = cssVar("--panel", "#fff"); g.strokeStyle = cssVar("--line", "#dfe3e8");
        g.fillRect(bx, by, tw, bh); g.strokeRect(bx, by, tw, bh);
        g.textAlign = "left"; g.textBaseline = "middle";
        lines.forEach((t, i) => { g.fillStyle = lineCols[i]; g.fillText(t, bx + 5, by + 2 + i * 16 + 8); });
      }
    } else if (bars && state.hoverTime != null && !state.sel) {
      const t0 = bars.near(state.hoverTime);
      if (t0 != null && t0 + bars.b > xs && t0 <= xe) {
        const x = X(t0 + bars.b / 2), hd = new Date(t0 * 1000);
        g.fillStyle = cssVar("--sel-band", "rgba(100,108,122,.20)");
        g.globalAlpha = 0.6; g.fillRect(Math.max(mL, X(t0)), mT, Math.min(mL + pw, X(t0 + bars.b)) - Math.max(mL, X(t0)), ph); g.globalAlpha = 1;
        const hm = (t) => { const d = new Date(t * 1000); return pad2(d.getHours()) + ":" + pad2(d.getMinutes()); };
        const lines = [[(hd.getMonth() + 1) + "/" + hd.getDate() + " " + (bars.b >= 86400 ? "" : hm(t0) + "\u2013" + hm(t0 + bars.b) + " ") + "\u00b7 " + bopts.agg, cssVar("--ink", "#1f2933")]];
        bars.list.forEach((e) => {
          const q = e.bars.find((z) => z.t === t0);
          if (!q) return;
          const m = e.s.metric;
          lines.push([(allSeries.length > 1 ? m.label + ": " : "") + fmtVal(q.v, m.digits) + (m.unit || ""), allSeries.length > 1 ? e.s.color : lines[0][1]]);
        });
        const tw = Math.max.apply(null, lines.map((l) => g.measureText(l[0]).width)) + 10, bh = lines.length * 16 + 4;
        const bx = Math.max(mL, Math.min(x + 8, W - mR - tw));
        g.lineWidth = 1;
        g.fillStyle = cssVar("--panel", "#fff"); g.strokeStyle = cssVar("--line", "#dfe3e8");
        g.fillRect(bx, mT + 1, tw, bh); g.strokeRect(bx, mT + 1, tw, bh);
        g.textAlign = "left"; g.textBaseline = "middle";
        lines.forEach((l, i) => { g.fillStyle = l[1]; g.fillText(l[0], bx + 5, mT + 11 + i * 16); });
      }
    } else if (state.hoverTime != null && !state.sel) {
      let bestQ = null, bestD = Infinity;
      allSeries.forEach((s) => s.pts.forEach((p) => { const d = Math.abs(p[0] - state.hoverTime); if (d < bestD) { bestD = d; bestQ = p[0]; } }));
      if (bestQ != null && bestQ >= xs && bestQ <= xe) {
        const x = X(bestQ);
        g.strokeStyle = cssVar("--chart-axis", "#8b95a1"); g.lineWidth = 1;
        g.beginPath(); g.moveTo(x, mT); g.lineTo(x, mT + ph); g.stroke();
        const hd = new Date(bestQ * 1000);
        const tstr = " · " + pad2(hd.getHours()) + ":" + pad2(hd.getMinutes());
        let row = 0;
        allSeries.forEach((s) => {
          let q = null, bd = Infinity;
          s.pts.forEach((p) => { const dd = Math.abs(p[0] - bestQ); if (dd < bd) { bd = dd; q = p; } });
          if (!q || q[1] == null || bd > 3600) return;
          const Y = Yof(s.axisIdx);
          const yc = Math.max(mT, Math.min(mT + ph, Y(q[1])));
          g.fillStyle = s.color; g.beginPath(); g.arc(x, yc, 3, 0, 7); g.fill();
          const dg = s.metric.digits != null ? s.metric.digits : 1;
          const pref = allSeries.length > 1 ? (s.metric.label + ": ") : "";
          const rng = (q.length >= 4 && Math.abs(q[3] - q[2]) > 1e-9) ? (" (" + fmtVal(q[2], dg) + "–" + fmtVal(q[3], dg) + ")") : "";
          const txt = pref + fmtVal(q[1], dg) + (s.metric.unit || "") + rng + (row === 0 ? tstr : "");
          const tw = g.measureText(txt).width + 10;
          const bx = Math.max(mL, Math.min(x + 8, W - mR - tw)), by = mT + 1 + row * 19; row++;
          g.fillStyle = cssVar("--panel", "#fff"); g.strokeStyle = cssVar("--line", "#dfe3e8");
          g.fillRect(bx, by, tw, 17); g.strokeRect(bx, by, tw, 17);
          g.fillStyle = cssVar("--ink", "#1f2933"); g.textAlign = "left"; g.textBaseline = "middle";
          g.fillText(txt, bx + 5, by + 9);
        });
      }
    }
    canvas._hoverGeom = { mL, pw, xs, xe };
    wireChartNav(canvas);
  }

  /* ---------------- t102u: pan / zoom (gestures as in pre-t99u) ----------------
     Desktop: left-drag = select a range to zoom into · middle-drag or Shift+drag = pan ·
              wheel or Shift+wheel = zoom around the cursor · double-click = reset.
     Touch:   1 finger = pan · 2 fingers = pinch zoom · double-tap = reset.
     Manual pan/zoom switches the page out of the live quick-window refresh (custom range). */
  function dataLo() { return bufDataLo(); }
  function dataHi() { return bufDataHi(); }
  function clampViewWindow(f, t) {
    let d = t - f; if (!(d > 0)) return [f, t];
    const hi = dataHi(), lo = dataLo() != null ? dataLo() : f;
    const minD = 60, maxD = Math.max(minD, (hi - lo) || 90 * 86400);
    if (d < minD) { const m = (f + t) / 2; f = m - minD / 2; t = m + minD / 2; d = minD; }
    if (d > maxD) { const m = (f + t) / 2; f = m - maxD / 2; t = m + maxD / 2; d = maxD; }
    if (t > hi) { t = hi; f = t - d; }
    if (f < lo) { f = lo; t = f + d; }
    if (t > hi) t = hi;
    return [Math.round(f), Math.round(t)];
  }
  function markCustomRange() {
    state.rangeSec = null;
    if ($("quick")) $("quick").querySelectorAll("button").forEach((b) => b.classList.remove("on"));
    if ($("rangeBox")) $("rangeBox").classList.add("active");
  }
  function leaveLiveIfNeeded() {
    if (!state.manualView) {
      state.manualView = true;
      markCustomRange();
    }
  }
  function bufferCovers(f, t) {
    return state.bufFrom != null && state.bufTo != null && state.bufFrom <= f + 2 && state.bufTo >= t - 2;
  }
  let _fetchTimer = null, _fetchSeq = 0;
  function setViewWindow(f, t, commit) {
    if (!(t - f >= 30)) return;
    [f, t] = clampViewWindow(f, t);
    leaveLiveIfNeeded();
    state.viewStart = f; state.viewEnd = t;
    state.from = f; state.to = t;
    syncRangeInputs();
    renderCharts();
    evaluateHighlights();
    const d = t - f;
    const near = !bufferCovers(f, t) || (state.bufFrom != null && (f - state.bufFrom < 0.4 * d || state.bufTo - t < 0.4 * d));
    clearTimeout(_fetchTimer);
    if (commit) { if (near || !bufferCovers(f, t)) fetchDetail(f, t); else rerunDetectors(); }
    else if (near) _fetchTimer = setTimeout(() => fetchDetail(f, t), 120);
  }
  function rerunDetectors() {
    (state.page.detectors || []).forEach((did) => { if (state.detectorEnabled[did]) runDetector(did); });
  }
  function selectRange(t0, t1) {
    if (!(t1 - t0 >= 30)) return;
    setViewWindow(t0, t1, true);
  }
  function resetView() {
    state.manualView = false;
    state.viewStart = null; state.viewEnd = null;
    if (state.baseQuick != null) {
      state.rangeSec = state.baseQuick;
      if ($("quick")) $("quick").querySelectorAll("button").forEach((b) => b.classList.toggle("on", Number(b.dataset.sec) === state.baseQuick));
      if ($("rangeBox")) $("rangeBox").classList.remove("active");
    } else if (state.baseFrom != null) {
      state.rangeSec = null; state.from = state.baseFrom; state.to = state.baseTo;
    }
    loadData();
  }

  function chartGeom(canvas) {
    const gm = canvas._hoverGeom;
    return gm || null;
  }
  function xToTime(canvas, px, clamp) {
    const gm = chartGeom(canvas);
    if (!gm) return null;
    let f = (px - gm.mL) / gm.pw;
    if (clamp) f = Math.max(0, Math.min(1, f));
    else if (f < 0 || f > 1) return null;
    return gm.xs + f * (gm.xe - gm.xs);
  }
  function wireChartNav(canvas) {
    if (canvas._navWired) return;
    canvas._navWired = true;
    canvas.style.touchAction = "none";
    const ptrs = new Map();
    let gest = null, dragging = false, zoomTimer = null, lastTap = 0;
    const rect = () => canvas.getBoundingClientRect();
    const bounds = () => { const gm = chartGeom(canvas); return gm ? [gm.xs, gm.xe] : null; };
    const setSel = (s) => { state.sel = s; renderCharts(); };

    canvas.addEventListener("pointerdown", (e) => {
      if (!chartGeom(canvas)) return;
      const touch = e.pointerType === "touch" || e.pointerType === "pen";
      ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
      try { canvas.setPointerCapture(e.pointerId); } catch (_) {}
      const [xs0, xe0] = bounds();
      if (touch && ptrs.size >= 2) {
        e.preventDefault();
        const [a, b] = [...ptrs.values()];
        const midX = (a.x + b.x) / 2 - rect().left;
        const anchor = xToTime(canvas, midX, true);
        state.sel = null; dragging = true; state.hoverTime = null;
        gest = { type: "pinch", dist0: Math.hypot(a.x - b.x, a.y - b.y) || 1, span0: xe0 - xs0, xs0, xe0,
                 anchor: anchor != null ? anchor : (xs0 + xe0) / 2, lastF: xs0, lastT: xe0 };
        return;
      }
      if (gest && gest.type === "pinch") return;
      const mode = (touch || e.button === 1 || (e.button === 0 && e.shiftKey)) ? "pan" : e.button === 0 ? "sel" : null;
      if (!mode) return;
      if (mode === "pan" || e.button === 1) e.preventDefault();
      const tSel0 = xToTime(canvas, e.clientX - rect().left, true);
      if (mode === "sel" && tSel0 == null) return;
      gest = { type: mode, id: e.pointerId, x0: e.clientX, xs0, xe0, span0: xe0 - xs0, tSel0, active: false, moved: false, lastF: xs0, lastT: xe0 };
    });
    canvas.addEventListener("pointermove", (e) => {
      if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (!gest) {
        if (e.pointerType !== "touch") {
          const t = xToTime(canvas, e.clientX - rect().left);
          if (t !== state.hoverTime) { state.hoverTime = t; renderCharts(); }
        }
        return;
      }
      if (gest.type === "pinch") {
        e.preventDefault();
        const pts = [...ptrs.values()];
        if (pts.length < 2) return;
        const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1;
        const newSpan = gest.span0 * (gest.dist0 / dist);
        const ratio = gest.span0 > 0 ? (gest.anchor - gest.xs0) / gest.span0 : 0.5;
        gest.lastF = gest.anchor - newSpan * ratio; gest.lastT = gest.lastF + newSpan;
        setViewWindow(gest.lastF, gest.lastT, false);
        return;
      }
      if (e.pointerId !== gest.id) return;
      const dx = e.clientX - gest.x0;
      if (!gest.active) {
        if (Math.abs(dx) < 4) return;
        gest.active = true; dragging = true; state.hoverTime = null;
        if (gest.type === "pan") canvas.classList.add("panning");
      }
      if (gest.type === "sel") {
        const t = xToTime(canvas, e.clientX - rect().left, true);
        if (t != null && gest.tSel0 != null) setSel({ t0: Math.min(gest.tSel0, t), t1: Math.max(gest.tSel0, t) });
      } else {
        const gm = chartGeom(canvas);
        const dt = dx / Math.max(1, gm ? gm.pw : 1) * gest.span0;
        gest.lastF = gest.xs0 - dt; gest.lastT = gest.xe0 - dt;
        setViewWindow(gest.lastF, gest.lastT, false);
      }
    });
    const up = (e) => {
      ptrs.delete(e.pointerId);
      try { canvas.releasePointerCapture(e.pointerId); } catch (_) {}
      if (!gest) return;
      if (gest.type === "pinch") {
        if (ptrs.size >= 2) return;
        canvas.classList.remove("panning"); dragging = false;
        const g2 = gest; gest = null;
        setViewWindow(g2.lastF, g2.lastT, true);
        return;
      }
      if (e.pointerId !== gest.id) return;
      canvas.classList.remove("panning");
      const g2 = gest, s = state.sel;
      dragging = false; gest = null; state.sel = null;
      if (!g2.active) {
        renderCharts();
        if (e.pointerType === "touch") {
          const now = Date.now();
          if (now - lastTap < 320) { lastTap = 0; resetView(); }
          else lastTap = now;
        }
        return;
      }
      if (g2.type === "sel" && s && s.t1 - s.t0 >= 30) selectRange(Math.round(s.t0), Math.round(s.t1));
      else if (g2.type === "pan") setViewWindow(g2.lastF, g2.lastT, true);
      else renderCharts();
    };
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);
    canvas.addEventListener("auxclick", (e) => { if (e.button === 1) e.preventDefault(); });
    canvas.addEventListener("pointerleave", () => { if (!dragging && state.hoverTime != null) { state.hoverTime = null; renderCharts(); } });
    canvas.addEventListener("wheel", (e) => {
      const b = bounds();
      if (!b) return;
      e.preventDefault();
      const [xs, xe] = b;
      const anchor = xToTime(canvas, e.clientX - rect().left, true);
      const a = anchor != null ? anchor : (xs + xe) / 2;
      const factor = e.deltaY > 0 ? 1.18 : 1 / 1.18;
      const span = (xe - xs) * factor;
      const ratio = (xe - xs) > 0 ? (a - xs) / (xe - xs) : 0.5;
      const f = a - span * ratio, t = f + span;
      setViewWindow(f, t, false);
      clearTimeout(zoomTimer);
      zoomTimer = setTimeout(() => { const [vf, vt] = viewWindow(); setViewWindow(vf, vt, true); }, 180);
    }, { passive: false });
    canvas.addEventListener("dblclick", (e) => { e.preventDefault(); resetView(); });
  }

  /* ---------------- t103u: left/right buffer + overview, ported from pre-t99u temp.js ----------------
     Original (temp.js): detail is fetched with a ±2× pad (min 2 h, max 14 d each side) and MERGED
     into a retained buffer so a pan does not drop the side we came from; a coarse all-time
     overview is loaded once and stitched into any gaps, so a fast pan past the detail pad shows
     a low-res line instead of a blank chart. Prefetch starts when the camera nears the detail edge.
     Here the same logic runs per page metric (seriesBuffer[key]) instead of one shared row array. */
  const seriesBuffer = {
    detail: {},        // key -> [[ts, v], ...] detail points inside [bufFrom, bufTo]
    overview: null,    // key -> [[ts, v], ...] coarse all-time series
    bucket: null,
    firstTs: null,
    lastTs: null,
  };

  function bufDataLo() { return seriesBuffer.firstTs; }
  function bufDataHi() {
    const now = Math.floor(Date.now() / 1000);
    return seriesBuffer.lastTs != null ? Math.max(seriesBuffer.lastTs, now) : now;
  }
  function similarBucket(nb) {
    if (seriesBuffer.bucket == null || nb == null) return false;
    return nb <= seriesBuffer.bucket * 2 && nb >= seriesBuffer.bucket / 2;
  }
  function detailCovers(bf, bt) {
    if (state.bufFrom == null || state.bufTo == null) return false;
    const has = Object.keys(seriesBuffer.detail).some((k) => seriesBuffer.detail[k] && seriesBuffer.detail[k].length);
    if (!has) return false;
    return state.bufFrom <= bf + 2 && state.bufTo >= bt - 2;
  }
  function fetchWindowFor(f, t, source) {
    const d = Math.max(1, t - f), lo = bufDataLo(), hi = bufDataHi();
    let bf = f, bt = t;
    if (source !== "all") {
      const padS = Math.min(14 * 86400, Math.max(2 * d, 2 * 3600));
      bf = f - padS; bt = t + padS;
      if (lo != null && bf < lo) bf = lo;
      if (hi != null && bt > hi) bt = hi;
    }
    const span = Math.max(1, bt - bf);
    const mul = Math.max(1, Math.ceil(span / d));
    const mx = Math.min(6000, (state.maxXpts || 1000) * mul);
    const bucket = Math.max(1, Math.ceil(span / Math.max(1, mx)));
    return { bf: Math.floor(bf), bt: Math.ceil(bt), mx: Math.round(mx), bucket, d };
  }

  function mergeSeries(oldPts, newPts, nf, nt) {
    const kept = (oldPts || []).filter((p) => p[0] < nf || p[0] > nt);
    const merged = [];
    let i = 0, j = 0;
    while (i < kept.length || j < newPts.length) {
      if (j >= newPts.length || (i < kept.length && kept[i][0] < newPts[j][0])) merged.push(kept[i++]);
      else if (i < kept.length && j < newPts.length && kept[i][0] === newPts[j][0]) { merged.push(newPts[j]); i++; j++; }
      else merged.push(newPts[j++]);
    }
    return merged;
  }

  /* mergeDetail(h) from temp.js, applied to every metric series */
  function mergeDetail(j, bucket) {
    const series = j.series || {};
    const nb = bucket || 1, nf = j.range.from, nt = j.range.to;
    const similar = similarBucket(nb) && state.bufFrom != null && Object.keys(seriesBuffer.detail).length > 0;
    const overlap = similar && nf <= state.bufTo + nb * 2 && nt >= state.bufFrom - nb * 2;
    const keys = new Set(Object.keys(seriesBuffer.detail).concat(Object.keys(series)));
    if (overlap) {
      keys.forEach((k) => { seriesBuffer.detail[k] = mergeSeries(seriesBuffer.detail[k], series[k] || [], nf, nt); });
      state.bufFrom = Math.min(state.bufFrom, nf); state.bufTo = Math.max(state.bufTo, nt);
      seriesBuffer.bucket = Math.max(seriesBuffer.bucket, nb);
      const total = Object.keys(seriesBuffer.detail).reduce((a, k) => a + seriesBuffer.detail[k].length, 0);
      if (total > 12000 * Math.max(1, keys.size)) {
        const [vf, vt] = viewWindow();
        const dd = Math.max(1, vt - vf), a = vf - 4 * dd, b = vt + 4 * dd;
        keys.forEach((k) => { seriesBuffer.detail[k] = seriesBuffer.detail[k].filter((p) => p[0] >= a && p[0] <= b); });
        state.bufFrom = Math.max(state.bufFrom, a); state.bufTo = Math.min(state.bufTo, b);
      }
    } else {
      seriesBuffer.detail = {};
      keys.forEach((k) => { seriesBuffer.detail[k] = (series[k] || []).slice(); });
      state.bufFrom = nf; state.bufTo = nt; seriesBuffer.bucket = nb;
    }
  }

  /* stitchPts() from temp.js, per metric: overview outside the detail buffer + detail */
  function stitchSeries(key) {
    const det = seriesBuffer.detail[key] || [];
    const ov = (seriesBuffer.overview && seriesBuffer.overview[key]) || [];
    if (!det.length) return ov.slice();
    if (!ov.length || state.bufFrom == null) return det.slice();
    const left = [], right = [];
    for (const p of ov) {
      if (p[0] < state.bufFrom) left.push(p);
      else if (p[0] > state.bufTo) right.push(p);
    }
    return left.concat(det, right);
  }
  function seriesOf(key) { return stitchSeries(key); }

  async function ensureOverview() {
    const lo = bufDataLo(), hi = seriesBuffer.lastTs;
    if (lo == null || hi == null || hi <= lo) return;
    if (seriesBuffer.overview) return;
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(PAGE_ID) + "/data?from=" + lo + "&to=" + hi + "&max_pts=1500&ts=delta");
      const j = decodeDeltaSeries(await r.json());
      if (j && j.ok && j.series) {
        seriesBuffer.overview = j.series;
        renderCharts();
      }
    } catch (_) {}
  }

  let _prefetchTimer = null, _viewSeq = 0;
  /* drawRange(..., {quiet:true}) from temp.js: fetch the padded window, merge, redraw.
     The chart is never cleared meanwhile: it keeps drawing the stitched buffer. */
  async function fetchDetail(f, t, source) {
    const { bf, bt, mx, bucket } = fetchWindowFor(f, t, source || "custom");
    if (source !== "all" && detailCovers(bf, bt) && similarBucket(bucket)) return;
    const seq = ++_viewSeq;
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(PAGE_ID) + "/data?from=" + bf + "&to=" + bt + "&max_pts=" + mx + "&ts=delta");
      const j = decodeDeltaSeries(await r.json());
      if (seq !== _viewSeq || !r.ok || !j.ok) return;
      mergeDetail(j, bucket);
      renderCharts();
      feedHighlightData();
      rerunDetectors();
    } catch (_) {}
  }
  function maybePrefetch(f, t) {
    const { bf, bt, bucket, d } = fetchWindowFor(f, t, "custom");
    const near = !detailCovers(f, t) || (f - state.bufFrom < 0.4 * d) || (state.bufTo - t < 0.4 * d);
    if (!near) return;
    if (detailCovers(bf, bt) && similarBucket(bucket)) return;
    clearTimeout(_prefetchTimer);
    _prefetchTimer = setTimeout(() => fetchDetail(f, t, "custom"), 100);
  }

  /* ---------------- t103u: original Highlight rules (pre-t99u filters.js + expr.js) ----------------
     filters.js is loaded unchanged. It talks to charts through chart.setBands(list) and draws its
     caption chips next to the chart caption; here each plot zone gets a small adapter object. */
  /* ---------------- t108u: Bool-Metric Highlight Rules engine & modal ---------------- */
  const HL_PALETTE = ["#e0663d", "#2f7fd1", "#0f9d8e", "#7c3aed", "#c48a16", "#db2777"];
  let flBandsByChart = {};
  let hlRules = [];
  let hlMounted = false;

  function hlStorageKey() { return "highlights_v1_" + PAGE_ID; }

  function hexToRgba(hex, alpha) {
    const h = String(hex || "").trim();
    const m = /^#([0-9a-fA-F]{6})$/.exec(h);
    if (!m) return "rgba(224,102,61," + alpha + ")";
    const n = parseInt(m[1], 16);
    return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + alpha + ")";
  }

  function fmtDurShort(sec) {
    const s = Math.max(0, Math.round(sec || 0));
    if (s >= 3600) return (s / 3600).toFixed(1) + "h";
    if (s >= 60) return Math.round(s / 60) + "m";
    return s + "s";
  }

  function boolMetrics() {
    return ((state.page && state.page.metrics) || []).filter(
      (m) => m.type === "bool" || String(m.unit || "").trim().toLowerCase() === "bool"
    );
  }

  function loadHighlightRules() {
    try {
      const raw = localStorage.getItem(hlStorageKey());
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          hlRules = parsed;
          return;
        }
      }
    } catch (_) {}
    hlRules = [];
  }

  function saveHighlightRules() {
    try {
      localStorage.setItem(hlStorageKey(), JSON.stringify(hlRules));
    } catch (_) {}
  }

  /* Core bool interval algorithm:
     1. Build contiguous true runs [start, end] from sorted [ts, val] points.
     2. Bridge adjacent runs whenever (r2.start - r1.end) <= maxGapSec.
     3. Keep only merged runs with (r.end - r.start) >= minDurationSec. */
  function computeBoolHighlightIntervals(pts, minDurationSec, maxGapSec) {
    const minDur = Math.max(0, Number(minDurationSec) || 0);
    const maxGap = Math.max(0, Number(maxGapSec) || 0);
    const clean = (pts || [])
      .filter((p) => p && p[0] != null && p[1] !== null && p[1] !== undefined)
      .slice()
      .sort((a, b) => a[0] - b[0]);
    if (!clean.length) return [];

    // 1. Contiguous true runs
    const runs = [];
    let cur = null;
    for (let i = 0; i < clean.length; i++) {
      const ts = clean[i][0];
      const isTrue = clean[i][1] === true || clean[i][1] === 1 || clean[i][1] === "true";
      if (isTrue) {
        if (!cur) cur = [ts, ts];
        else cur[1] = ts;
      } else if (cur) {
        runs.push(cur);
        cur = null;
      }
    }
    if (cur) runs.push(cur);
    if (!runs.length) return [];

    // 2. Bridge gaps <= maxGapSec
    const merged = [runs[0].slice()];
    for (let i = 1; i < runs.length; i++) {
      const prev = merged[merged.length - 1];
      if (runs[i][0] - prev[1] <= maxGap) {
        prev[1] = Math.max(prev[1], runs[i][1]);
      } else {
        merged.push(runs[i].slice());
      }
    }

    // 3. Filter by minDurationSec
    return merged.filter((r) => (r[1] - r[0]) >= minDur);
  }

  function updateHighlightSummary() {
    const el = $("flSummary");
    if (!el) return;
    if (!hlRules.length) { el.textContent = "No rules"; return; }
    const active = hlRules.filter((r) => r.enabled !== false).length;
    el.textContent = active === hlRules.length
      ? (active + (active === 1 ? " rule" : " rules"))
      : (active + " / " + hlRules.length + " on");
  }

  function evaluateHighlights() {
    flBandsByChart = {};
    if (!state.page) return;
    const charts = state.page.charts || [];
    const [vs, ve] = viewWindow();
    const bms = boolMetrics();
    const bmByKey = {};
    bms.forEach((m) => { bmByKey[m.key] = m; });

    hlRules.forEach((rule) => {
      if (rule.enabled === false || !rule.metric_key) return;
      const pts = seriesOf(rule.metric_key);
      const minDurSec = Math.max(0, Number(rule.min_duration_min) || 0) * 60;
      const maxGapSec = Math.max(0, Number(rule.max_gap_min) || 0) * 60;
      const spans = computeBoolHighlightIntervals(pts, minDurSec, maxGapSec);
      const visSpans = [];
      let visSec = 0;
      let visCount = 0;
      spans.forEach((sp) => {
        const a = vs != null ? Math.max(sp[0], vs) : sp[0];
        const b = ve != null ? Math.min(sp[1], ve) : sp[1];
        if (b >= a && (vs == null || sp[1] >= vs) && (ve == null || sp[0] <= ve)) {
          visSpans.push([a, b]);
          visSec += Math.max(0, b - a);
          visCount++;
        }
      });
      const targetCharts = Array.isArray(rule.charts) && rule.charts.length
        ? rule.charts
        : charts.map((c) => c.id);
      /* t161u: a blank label stays blank (no fallback to the metric name) */
      const lbl = rule.label != null ? String(rule.label).trim() : "";
      targetCharts.forEach((cid) => {
        if (!flBandsByChart[cid]) flBandsByChart[cid] = [];
        flBandsByChart[cid].push({
          label: lbl,
          color: rule.color || "#e0663d",
          spans: visSpans,
          visibleSec: visSec,
          count: visCount,
          /* t160u: per-rule legend options (duration default on = previous behaviour) */
          showDur: rule.show_duration !== false,
          showCount: Boolean(rule.show_count),
        });
      });
    });
    updateHighlightSummary();
  }

  function renderHighlightModal() {
    const list = $("hlList");
    const emptyMsg = $("hlNoBool");
    const addBtn = $("hlAddBtn");
    if (!list) return;
    const bms = boolMetrics();
    const charts = (state.page && state.page.charts) || [];
    const hasBools = bms.length > 0;
    if (emptyMsg) emptyMsg.hidden = hasBools;
    if (addBtn) addBtn.disabled = !hasBools;

    list.innerHTML = "";
    if (!hlRules.length && hasBools) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = "No highlight rules yet. Click + Add Rule to shade intervals where a bool metric is True.";
      list.appendChild(p);
      return;
    }

    const onChange = () => {
      saveHighlightRules();
      evaluateHighlights();
      renderCharts();
    };

    hlRules.forEach((rule, idx) => {
      const card = document.createElement("div");
      card.className = "hl-rule";
      card.dataset.ruleIdx = String(idx);

      // Row 1: Enable, Bool metric key, Label, Color, Delete
      const r1 = document.createElement("div");
      r1.className = "hl-row";

      const cbEn = document.createElement("input");
      cbEn.type = "checkbox";
      cbEn.checked = rule.enabled !== false;
      cbEn.title = "Enable rule";
      cbEn.addEventListener("change", () => { rule.enabled = cbEn.checked; onChange(); });

      const selKey = document.createElement("select");
      selKey.className = "hl-key-sel";
      selKey.setAttribute("aria-label", "Bool metric");
      bms.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m.key;
        opt.textContent = m.key;  // t113u: references show the Metric ID only
        selKey.appendChild(opt);
      });
      if (rule.metric_key && !bms.some((m) => m.key === rule.metric_key)) {
        const opt = document.createElement("option");
        opt.value = rule.metric_key;
        opt.textContent = rule.metric_key + " (missing)";
        selKey.appendChild(opt);
      }
      selKey.value = rule.metric_key || (bms[0] ? bms[0].key : "");
      rule.metric_key = selKey.value;
      selKey.addEventListener("change", () => { rule.metric_key = selKey.value; onChange(); });

      const inpLbl = document.createElement("input");
      inpLbl.type = "text";
      inpLbl.className = "hl-lbl-inp";
      inpLbl.value = rule.label || "";
      inpLbl.placeholder = "Display label";
      inpLbl.setAttribute("aria-label", "Display label");
      inpLbl.addEventListener("input", () => { rule.label = inpLbl.value; onChange(); });

      const inpCol = document.createElement("input");
      inpCol.type = "color";
      inpCol.className = "hl-col-inp";
      inpCol.value = /^#[0-9a-fA-F]{6}$/.test(rule.color || "") ? rule.color : HL_PALETTE[idx % HL_PALETTE.length];
      inpCol.title = "Band color";
      inpCol.addEventListener("input", () => { rule.color = inpCol.value; onChange(); });

      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "sm";
      btnDel.textContent = "×";
      btnDel.title = "Delete rule";
      btnDel.addEventListener("click", () => {
        hlRules.splice(idx, 1);
        onChange();
        renderHighlightModal();
      });

      r1.append(cbEn, selKey, inpLbl, inpCol, btnDel);

      // Row 2: Min duration (min), Max gap (min)
      const r2 = document.createElement("div");
      r2.className = "hl-row hl-params";

      const lMin = document.createElement("label");
      lMin.textContent = "Min duration (min) ";
      const inpMin = document.createElement("input");
      inpMin.type = "number";
      inpMin.min = "0";
      inpMin.step = "any";
      inpMin.value = String(rule.min_duration_min != null ? rule.min_duration_min : 0);
      inpMin.addEventListener("input", () => { rule.min_duration_min = Math.max(0, Number(inpMin.value) || 0); onChange(); });
      lMin.appendChild(inpMin);

      const lGap = document.createElement("label");
      lGap.textContent = "Max gap (min) ";
      const inpGap = document.createElement("input");
      inpGap.type = "number";
      inpGap.min = "0";
      inpGap.step = "any";
      inpGap.value = String(rule.max_gap_min != null ? rule.max_gap_min : 0);
      inpGap.addEventListener("input", () => { rule.max_gap_min = Math.max(0, Number(inpGap.value) || 0); onChange(); });
      lGap.appendChild(inpGap);

      r2.append(lMin, lGap);

      /* t160u: legend chip options — occurrence count (×n) and total duration */
      const lCnt = document.createElement("label");
      lCnt.className = "hl-chk";
      lCnt.title = "Show the number of occurrences (×n) in the plot legend";
      const cbCnt = document.createElement("input");
      cbCnt.type = "checkbox";
      cbCnt.checked = Boolean(rule.show_count);
      cbCnt.addEventListener("change", () => { rule.show_count = cbCnt.checked; onChange(); });
      lCnt.append(cbCnt, document.createTextNode(" Count (×n)"));
      const lDur = document.createElement("label");
      lDur.className = "hl-chk";
      lDur.title = "Show the total duration in the plot legend";
      const cbDur = document.createElement("input");
      cbDur.type = "checkbox";
      cbDur.checked = rule.show_duration !== false;
      cbDur.addEventListener("change", () => { rule.show_duration = cbDur.checked; onChange(); });
      lDur.append(cbDur, document.createTextNode(" Duration"));
      r2.append(lCnt, lDur);

      // Row 3: Target charts
      const r3 = document.createElement("div");
      r3.className = "hl-charts";
      const spCh = document.createElement("span");
      spCh.className = "hl-charts-lbl";
      spCh.textContent = "Plots:";
      r3.appendChild(spCh);
      if (!Array.isArray(rule.charts) || !rule.charts.length) {
        rule.charts = charts.map((c) => c.id);
      }
      charts.forEach((ch) => {
        if (chartIsPanel(ch)) return;
        const lb = document.createElement("label");
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = rule.charts.includes(ch.id);
        cb.addEventListener("change", () => {
          const set = new Set(rule.charts || []);
          if (cb.checked) set.add(ch.id);
          else set.delete(ch.id);
          rule.charts = [...set];
          onChange();
        });
        lb.append(cb, document.createTextNode(" " + (ch.title || ch.id)));
        r3.appendChild(lb);
      });

      card.append(r1, r2, r3);
      list.appendChild(card);
    });
  }

  function openHighlightModal() {
    renderHighlightModal();
    if ($("hlModal")) $("hlModal").hidden = false;
  }

  function closeHighlightModal() {
    if ($("hlModal")) $("hlModal").hidden = true;
  }


  /* t113u: metric keys became strict Metric IDs (aht20.temp -> temp). Map stored references
     that still use a legacy dotted key to the metric whose source matches, or to the short field name. */
  function migrateLegacyMetricKey(k) {
    const key = String(k || "");
    const ms = (state.page && state.page.metrics) || [];
    if (!key || ms.some((m) => m.key === key)) return key;
    const bySrc = ms.find((m) => m.source === key);
    if (bySrc) return bySrc.key;
    const field = key.includes(".") ? key.split(".").pop() : key;
    const byField = ms.find((m) => m.key === field);
    if (byField) return byField.key;
    const full = key.replace(/[^A-Za-z0-9_]+/g, "_");
    const byFull = ms.find((m) => m.key === full);
    return byFull ? byFull.key : key;
  }
  function migrateLegacyStoredRefs() {
    let changed = false;
    hlRules.forEach((r) => { const nk = migrateLegacyMetricKey(r.metric_key); if (nk !== r.metric_key) { r.metric_key = nk; changed = true; } });
    if (changed) saveHighlightRules();
    ["display", "plot"].forEach((kind) => {
      const obj = state.userPrefs[kind] || {};
      Object.keys(obj).forEach((k) => {
        const nk = migrateLegacyMetricKey(k);
        if (nk !== k) { if (obj[nk] === undefined) obj[nk] = obj[k]; delete obj[k]; }
      });
    });
  }

  function mountHighlights() {
    if (hlMounted || !state.page) return;
    hlMounted = true;
    loadHighlightRules();
    migrateLegacyStoredRefs();
    if ($("flOpen")) $("flOpen").addEventListener("click", openHighlightModal);
    if ($("hlClose")) $("hlClose").addEventListener("click", closeHighlightModal);
    if ($("hlDoneBtn")) $("hlDoneBtn").addEventListener("click", closeHighlightModal);
    if ($("hlScrim")) $("hlScrim").addEventListener("click", closeHighlightModal);
    if ($("hlAddBtn")) {
      $("hlAddBtn").addEventListener("click", () => {
        const bms = boolMetrics();
        if (!bms.length) return;
        const m0 = bms[0];
        const charts = (state.page && state.page.charts) || [];
        hlRules.push({
          id: "hl_" + Date.now() + "_" + hlRules.length,
          enabled: true,
          metric_key: m0.key,
          label: "",
          color: HL_PALETTE[hlRules.length % HL_PALETTE.length],
          min_duration_min: 0,
          max_gap_min: 0,
          charts: charts.map((c) => c.id),
          show_count: false,
          show_duration: true,
        });
        saveHighlightRules();
        evaluateHighlights();
        renderHighlightModal();
        renderCharts();
      });
    }
    evaluateHighlights();
  }

  function feedHighlightData() {
    evaluateHighlights();
    renderCharts();
  }

  /* t111u: a chart with exactly one axis whose name equals the chart title is redundant;
     hide that axis name and put the axis unit into the chart title instead. */
  function mergedSingleAxisUnit(ch) {
    const axes = chartAxes(ch);
    if (axes.length !== 1) return null;
    const t = String(ch.title || ch.id || "").trim().toLowerCase();
    const n = String(axes[0].name || "").trim().toLowerCase();
    if (!t || !n || t !== n) return null;
    const units = [...new Set((axes[0].metrics || []).map(metricByKey).filter(Boolean)
      .map((m) => String(m.unit || "").trim()).filter(Boolean))];
    return units.length === 1 ? units[0] : "";
  }

  const PIE_AGG = { avg: "avg", latest: "latest", min: "min", max: "max", time: "time share" };

  function panelValue(key, agg) {
    const m = metricByKey(key);
    if (!m) return null;
    const lat = ((state.data && state.data.latest) || {})[key];
    let v = lat ? lat.value : null;
    if (agg !== "latest") { const [f, t] = viewWindow(); v = CT().aggregate(seriesOf(key), agg, f, t); }
    const isBool = typeof v === "boolean";
    const txt = isBool ? (v ? "True" : "False") : fmtVal(v, m.digits);
    const unit = v != null && !isBool && typeof v !== "string" && m.unit && m.type !== "text" ? " " + m.unit : "";
    return { text: txt + unit, color: m.color, title: (m.label || key) + (agg !== "latest" ? " (" + agg + ")" : "") };
  }

  function renderPanel(card, ch) {
    let body = card.querySelector(".panel-body");
    if (!body) {
      const cv = card.querySelector("canvas"); if (cv) cv.remove();
      const lg = card.querySelector(".pg-legend"); if (lg) lg.hidden = true;
      body = document.createElement("div"); body.className = "panel-body";
      body.appendChild(document.createElement("div"));
      card.querySelector(".cwrap").appendChild(body);
      card.dataset.chartType = ch.type;
    }
    const o = CT().opts(ch), head = card.querySelector(".ct");
    const title = head.querySelector("span"), cap = head.querySelector(".accap");
    title.textContent = ch.title || ch.id; title.title = title.textContent;
    if (ch.type === "text") {
      head.hidden = Boolean(o.hide_title);
      const vals = {};
      CT().textRefs(o.text).forEach(([k, a]) => { vals[k + "." + a] = panelValue(k, a); });
      const sig = JSON.stringify([o, vals]);
      if (body._sig === sig) return;
      body._sig = sig;
      CT().buildText(body.firstChild, o, (k, a) => vals[k + "." + a] || null);
      return;
    }
    const now = Date.now() / 1000;
    const [f, t] = viewWindow();
    const live = f != null && t != null && (state.rangeSec != null || t >= now - 180);
    const ms = ((chartAxes(ch)[0] || {}).metrics || []).map(metricByKey).filter(Boolean)
      .filter((m) => m.plot || !m.user_decided_plot || effectivePlot(m));
    const lat = (state.data && state.data.latest) || {};
    const entries = ms.map((m) => ({ metric: m, pts: seriesOf(m.key), latest: lat[m.key] || null }));
    let data;
    if (!entries.length) data = { slices: [], total: 0, notes: [], empty: ms.length || !(chartAxes(ch)[0].metrics || []).length ? "No metrics selected" : "No metrics shown" };
    else if (o.agg === "time") data = CT().pieTime(entries[0], f == null ? 0 : f, Math.min(t == null ? now : t, now));
    else data = CT().pieShares(entries, o.agg, f == null ? -Infinity : f, t == null ? Infinity : t, live);
    const pname = ms[0] ? (ms[0].label || ms[0].key) : "";
    cap.textContent = (o.agg === "time" && pname && pname !== (ch.title || "") ? pname + " \u00b7 " : "") + PIE_AGG[o.agg];
    cap.title = o.agg === "time" ? "Share of time in view spent in each state" : o.agg === "latest" ? (live ? "Latest values" : "Last values in view") : PIE_AGG[o.agg] + " over the range in view";
    const sig = JSON.stringify([o, data]);
    if (body._sig === sig) return;
    body._sig = sig;
    CT().renderPie(body.firstChild, data, o, fmtVal);
  }

  function renderCharts() {
    const wrap = $("pgCharts");
    if (!wrap || !state.page) return;
    const ly = activeLayout();
    const cols = Math.max(1, Math.min(4, ly.cols || 1));
    const rows = Math.max(1, Math.min(4, ly.rows || 1));
    const cells = Array.isArray(ly.cells) && ly.cells.length ? ly.cells : [];
    const totalCells = cols * rows;

    wrap.className = "plots pg-grid";
    wrap.style.setProperty("--pg-cols", String(cols));
    wrap.style.gridTemplateColumns = "repeat(" + cols + ", minmax(0, 1fr))";
    wrap.dataset.layoutId = ly.id;
    wrap.dataset.cols = String(cols);
    wrap.dataset.rows = String(rows);
    document.body.dataset.layout = ly.id;

    const sig = ly.id + ":" + cols + "x" + rows + ":" + cells.slice(0, totalCells).join(",");
    if (wrap.dataset.layoutSig !== sig) {
      wrap.innerHTML = "";
      wrap.dataset.layoutSig = sig;
      for (let i = 0; i < totalCells; i++) {
        const cid = cells[i] || "";
        const ch = cid ? chartById(cid) : null;
        if (!ch) {
          const empty = document.createElement("div");
          empty.className = "pg-cell-empty";
          empty.dataset.cellEmpty = "1";
          empty.dataset.cellIdx = String(i);
          wrap.appendChild(empty);
          continue;
        }
        const card = document.createElement("div");
        card.className = "card";
        card.dataset.chartId = ch.id;
        card.dataset.cellIdx = String(i);
        const head0 = document.createElement("div");
        head0.className = "ct";
        head0.append(document.createElement("span"), Object.assign(document.createElement("span"), { className: "accap" }));
        const leg0 = document.createElement("div");
        leg0.className = "pg-legend";
        leg0.hidden = !state.showLegend;
        const cw0 = document.createElement("div");
        cw0.className = "cwrap";
        const cv0 = document.createElement("canvas");
        cv0.id = "chart_" + ch.id + "_" + i;
        cw0.appendChild(cv0);
        card.append(head0, leg0, cw0);
        wrap.appendChild(card);
      }
    }

    let firstChartCard = true;
    wrap.querySelectorAll(".card[data-chart-id]").forEach((card) => {
      const ch = chartById(card.dataset.chartId);
      if (!ch) return;
      if (chartIsPanel(ch)) { renderPanel(card, ch); return; }
      const assigned = chartPlottedMetrics(ch);
      const head = card.querySelector(".ct");
      const title = head.querySelector("span");
      const baseTitle = ch.title || ch.id;
      const mergedUnit = mergedSingleAxisUnit(ch);
      const fullTitle = mergedUnit ? (baseTitle + " (" + mergedUnit + ")") : baseTitle;
      title.textContent = fullTitle;
      title.title = fullTitle;
      // t115u: when the single axis name is folded into the chart title, the title carries the axis text color
      const soloAx = chartAxes(ch).length === 1 ? chartAxes(ch)[0] : null;
      const soloColor = soloAx && mergedUnit !== null ? String(soloAx.color || "").trim() : "";
      title.style.color = /^#[0-9a-fA-F]{6}$/.test(soloColor) ? soloColor : "";

      // Optional compact legend row (hidden by default; shown when #showLegendChk is checked)
      const leg = card.querySelector(".pg-legend");
      if (leg) {
        leg.hidden = !state.showLegend || !assigned.length;
        leg.innerHTML = "";
        if (state.showLegend) {
          assigned.forEach((m) => {
            const it = document.createElement("span");
            it.className = "pg-leg-item";
            const sw = document.createElement("i");
            sw.className = "pg-leg-sw";
            sw.style.background = m.color || "#0e7490";
            if (chartType(ch) === "line" && !state.stockMarket && CT()) CT().styleSwatch(sw, m.color || "#0e7490", CT().lineOpts(ch, m.key));
            it.append(sw, document.createTextNode(m.label || m.key));
            leg.appendChild(it);
          });
        }
      }

      const cap = head.querySelector(".accap");
      cap.innerHTML = "";
      /* t164u: one coloured group per metric (metric colour), no name prefix, groups split by "|" */
      const stGroups = assigned.filter((m) => m.type !== "text")
        .map((m) => ({ m, t: statText(m) })).filter((g) => g.t);
      if (stGroups.length) {
        const sp1 = document.createElement("span");
        sp1.className = "accap-stats";
        stGroups.forEach((g, i) => {
          if (i > 0) {
            const sep = document.createElement("span");
            sep.className = "accap-gsep";
            sep.textContent = " | ";
            sp1.appendChild(sep);
          }
          const gs = document.createElement("span");
          gs.className = "accap-mstat";
          /* t165u: colour only distinguishes groups when 2+ metric groups are shown */
          if (stGroups.length > 1) gs.style.color = g.m.color || "#0e7490";
          else gs.style.color = "var(--ink)";
          gs.title = g.m.label || g.m.key;
          gs.textContent = g.t;
          sp1.appendChild(gs);
        });
        cap.appendChild(sp1);
      }
      if (firstChartCard) {
        firstChartCard = false;
        const sums = [];
        Object.keys(state.detectorResults).forEach((did) => {
          if (!state.detectorEnabled[did]) return;
          const res = state.detectorResults[did];
          if (res && res.summary) sums.push(res.summary);
        });
        if (sums.length) {
          if (stGroups.length) {
            const sep = document.createElement("span");
            sep.className = "accap-sep";
            sep.textContent = " \u2022 ";
            cap.appendChild(sep);
          }
          const sp2 = document.createElement("span");
          sp2.className = "accap-tally";
          sp2.textContent = sums.join("   ");
          cap.appendChild(sp2);
        }
      }
      if (state.stockMarket) {
        const vwS = viewWindow();
        stockActiveBarS = stockBucketS((vwS[0] != null && vwS[1] != null) ? (vwS[1] - vwS[0]) : (state.rangeSec || 21600), state.stockBar);
      }
      if (chartType(ch) !== "line") {
        const vwT = viewWindow(), spT = (vwT[0] != null && vwT[1] != null) ? (vwT[1] - vwT[0]) : (state.rangeSec || 21600);
        const ot = CT().opts(ch), isBar = ch.type === "bar";
        const bt = isBar ? barBucketFor(ch, spT) : candleMode(ch, spT).b;
        const tg = document.createElement("span");
        tg.className = "accap-sms";
        tg.textContent = (cap.childNodes.length ? " \u2022 " : "") + (isBar ? "bars " + ot.agg + "/" : "candles ") + stockBarLabel(bt);
        cap.appendChild(tg);
      } else if (state.stockMarket && stockActiveBarS) {
        const sm = document.createElement("span");
        sm.className = "accap-sms";
        sm.textContent = (cap.childNodes.length ? " • " : "") + "candles " + (state.stockBar === "auto" ? "Auto (" + stockBarLabel(stockActiveBarS) + ")" : stockBarLabel(stockActiveBarS));
        cap.appendChild(sm);
      }
      const hlBands = (flBandsByChart[ch.id] || []).filter((b) => b.spans && b.spans.length);
      hlBands.forEach((bd) => {
        const chip = document.createElement("span");
        chip.className = "hl-chip";
        const dot = document.createElement("i");
        dot.className = "hl-dot";
        dot.style.background = bd.color || "#e0663d";
        const bits = [];
        if (bd.label) bits.push(bd.label);
        if (bd.showCount) bits.push("×" + (bd.count || 0));
        if (bd.showDur) bits.push(fmtDurShort(bd.visibleSec));
        /* t161u: blank label with count and duration both off -> no chip, only the bands */
        if (!bits.length) return;
        chip.appendChild(dot);
        bits.forEach((b, i) => {
          if (i > 0) {
            const sep = document.createElement("span");
            sep.className = "hl-sep";
            sep.textContent = "·";
            chip.appendChild(sep);
          }
          chip.appendChild(document.createTextNode(b));
        });
        cap.appendChild(chip);
      });
      drawChartCanvas(card.querySelector("canvas"), ch);
    });
  }

  async function runDetector(did) {
    const sumEl = $("detSum_" + did);
    if (sumEl) sumEl.textContent = "Running…";
    try {
      const q = new URLSearchParams();
      if (state.from) q.set("from", String(state.from));
      if (state.to) q.set("to", String(state.to));
      const r = await roomFetch("/hub/pages/" + encodeURIComponent(PAGE_ID) + "/detect/" + encodeURIComponent(did) + "?" + q.toString(), { method: "POST" });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error(j.error || "Detector failed");
      state.detectorResults[did] = j;
      if (sumEl) sumEl.textContent = j.summary || (j.count + " interval(s)");
      renderCharts();
    } catch (e) {
      if (sumEl) sumEl.textContent = "Error: " + e.message;
    }
  }

  /* t141u-c: light loading indicator while a range loads; only the newest load may draw */
  let _loadSeq = 0, _loadingTimer = null, _loadAbort = null;
  function setRangeLoading(on) {
    clearTimeout(_loadingTimer);
    const apply = () => {
      document.body.classList.toggle("pg-loading", on);
      document.querySelectorAll(".chart canvas, canvas.chart, .ct canvas").forEach((c) => {});
      const hi = $("histInfo");
      if (hi) hi.classList.toggle("is-loading", on);
    };
    if (on) _loadingTimer = setTimeout(apply, 150);   // no flicker for fast loads
    else apply();
  }
  function markQuickHighlight() {
    if (!$("quick")) return;
    const custom = $("rangeBox") && $("rangeBox").classList.contains("active");
    $("quick").querySelectorAll("button[data-sec]").forEach((b) => {
      b.classList.toggle("on", !custom && state.rangeSec != null && Number(b.dataset.sec) === Number(state.rangeSec));
    });
  }

  /* t141u-c: server sends delta-encoded timestamps when asked with &ts=delta; restore absolute ts */
  function decodeDeltaSeries(j) {
    if (j && j.ts_encoding === "delta-cols" && j.series) {
      /* t141u-c: columnar form [ts_deltas, col1, col2, ...]; "d4" columns are delta-coded value*10000 */
      Object.keys(j.series).forEach((k) => {
        const cols = j.series[k];
        if (!Array.isArray(cols) || !cols.length || !Array.isArray(cols[0])) return;
        const ts = cols[0];
        const n = ts.length;
        const decoded = [];
        for (let c = 1; c < cols.length; c++) {
          const col = cols[c] || [];
          const out = new Array(n);
          if (col[0] === "d4") {
            let acc = 0;
            for (let i = 0; i < n; i++) {
              acc = i === 0 ? col[1] : acc + col[i + 1];
              out[i] = acc / 10000;
            }
          } else {
            for (let i = 0; i < n; i++) out[i] = col[i + 1];
          }
          decoded.push(out);
        }
        const pts = new Array(n);
        let prev = 0;
        for (let i = 0; i < n; i++) {
          prev = i === 0 ? ts[i] : prev + ts[i];
          const pt = [prev];
          for (let c = 0; c < decoded.length; c++) pt.push(decoded[c][i]);
          pts[i] = pt;
        }
        j.series[k] = pts;
      });
      delete j.ts_encoding;
      return j;
    }
    if (!j || j.ts_encoding !== "delta" || !j.series) return j;
    Object.keys(j.series).forEach((k) => {
      const a = j.series[k] || [];
      let prev = 0;
      for (let i = 0; i < a.length; i++) {
        const pt = a[i];
        if (!Array.isArray(pt) || !pt.length) continue;
        prev = i === 0 ? pt[0] : prev + pt[0];
        pt[0] = prev;
      }
    });
    delete j.ts_encoding;
    return j;
  }

  async function loadData() {
    const myLoad = ++_loadSeq;
    if (_loadAbort) { try { _loadAbort.abort(); } catch (_) {} }
    _loadAbort = (typeof AbortController !== "undefined") ? new AbortController() : null;
    setRangeLoading(true);
    try {
      return await loadDataInner(myLoad);
    } finally {
      if (myLoad === _loadSeq) setRangeLoading(false);
    }
  }

  async function loadDataInner(myLoad) {
    const now = Math.floor(Date.now() / 1000);
    if (state.rangeSec === 0) {
      state.from = 0;
      state.to = now;
    } else if (state.rangeSec) {
      state.to = now;
      state.from = now - state.rangeSec;
    }
    const isAll = state.rangeSec === 0;
    const reqFrom = isAll ? 0 : state.from, reqTo = state.to;
    /* t103u: load the visible window plus the original left/right pad (pre-t99u fetchWindowFor) */
    const fw = isAll ? null : fetchWindowFor(reqFrom, reqTo, "custom");
    const q = new URLSearchParams();
    q.set("from", String(isAll ? 0 : fw.bf));
    if (reqTo != null) q.set("to", String(isAll ? reqTo : fw.bt));
    q.set("max_pts", String(isAll ? 1500 : fw.mx));

    q.set("ts", "delta");
    let r, j;
    try {
      r = await fetch("/hub/pages/" + encodeURIComponent(PAGE_ID) + "/data?" + q.toString(), _loadAbort ? { signal: _loadAbort.signal } : undefined);
      j = decodeDeltaSeries(await r.json());
    } catch (e) {
      if (e && e.name === "AbortError") return;
      throw e;
    }
    if (myLoad !== _loadSeq) return;   // a newer range request superseded this one
    if (!r.ok || !j.ok) {
      if ($("pgEmpty")) { $("pgEmpty").hidden = false; $("pgEmpty").textContent = j.error || "Failed to load page data"; }
      return;
    }
    state.data = j;
    if (state.rangeSec === 0 && j.range && j.range.first_ts) {
      state.from = j.range.first_ts;
      state.to = j.range.last_ts || now;
    }
    if (j.range) {
      if (j.range.first_ts != null) seriesBuffer.firstTs = j.range.first_ts;
      if (j.range.last_ts != null) seriesBuffer.lastTs = Math.max(seriesBuffer.lastTs || 0, j.range.last_ts);
      mergeDetail(j, isAll ? 1 : fw.bucket);
      state.viewStart = state.rangeSec === 0 ? j.range.from : (state.from != null ? state.from : j.range.from);
      state.viewEnd = state.rangeSec === 0 ? (j.range.last_ts || j.range.to) : (state.to != null ? state.to : j.range.to);
    }
    syncRangeInputs();
    markQuickHighlight();
    if ($("histInfo")) {
      const totalPts = Object.values(j.series || {}).reduce((a, arr) => a + arr.length, 0);
      $("histInfo").textContent = fmtTs(j.range.from) + " → " + fmtTs(j.range.to) + " (" + totalPts + " pts)";
    }
    renderTiles();
    renderCharts();
    renderSensors();
    renderCharts();
    feedHighlightData();
    setTimeout(ensureOverview, 400);

    (state.page.detectors || []).forEach((did) => {
      if (state.detectorEnabled[did]) runDetector(did);
    });
  }

  function markLayout() {
    if (!$("laySel")) return;
    const cur = activeLayout();
    $("laySel").querySelectorAll("button[data-lay]").forEach((b) => b.classList.toggle("on", b.dataset.lay === cur.id));
  }

  function wireEvents() {
    if ($("panelBtn")) $("panelBtn").addEventListener("click", () => {
      document.body.dataset.panel = document.body.dataset.panel === "open" ? "closed" : "open";
    });
    if ($("backdrop")) $("backdrop").addEventListener("click", () => { document.body.dataset.panel = "closed"; });
    if ($("themeBtn")) {
      $("themeBtn").addEventListener("click", () => {
        const cur = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        document.documentElement.dataset.theme = cur;
        try { localStorage.setItem("theme", cur); } catch (_) {}
        renderCharts();
      });
    }

    if ($("quick")) {
      $("quick").querySelectorAll("button[data-sec]").forEach((btn) => {
        btn.addEventListener("click", () => {
          /* t141u-c: keep the previous highlight until the new range's data is drawn (loadData moves it) */
          state.rangeSec = Number(btn.dataset.sec);
          state.manualView = false;
          state.baseQuick = state.rangeSec;
          if ($("rangeBox")) $("rangeBox").classList.remove("active");
          loadData();
        });
      });
    }
    if ($("rangeApply")) {
      $("rangeApply").addEventListener("click", () => {
        if (readCustomRange()) {
          state.manualView = false;
          state.baseQuick = null; state.baseFrom = state.from; state.baseTo = state.to;
          if ($("rangeBox")) $("rangeBox").classList.add("active");
          loadData();
        }
      });
    }
    if ($("refreshBtn")) $("refreshBtn").addEventListener("click", () => loadData());

    if ($("showLegendChk")) {
      $("showLegendChk").checked = Boolean(state.showLegend);
      $("showLegendChk").addEventListener("change", () => {
        state.showLegend = $("showLegendChk").checked;
        saveLocalPrefs();
        renderCharts();
      });
    }
    if ($("showBandChk")) {
      $("showBandChk").checked = Boolean(state.showBand);
      $("showBandChk").addEventListener("change", () => {
        state.showBand = $("showBandChk").checked;
        saveLocalPrefs();
        renderCharts();
      });
    }
    if ($("autoY")) {
      $("autoY").checked = state.autoY;
      $("autoY").addEventListener("change", () => {
        state.autoY = $("autoY").checked;
        saveLocalPrefs();
        renderCharts();
      });
    }
    if ($("maxXpts")) {
      $("maxXpts").value = String(state.maxXpts);
      $("maxXpts").addEventListener("change", () => {
        state.maxXpts = Math.max(50, Math.min(6000, Number($("maxXpts").value) || 1000));
        saveLocalPrefs();
        loadData();
      });
    }

    if ($("statChecks")) {
      $("statChecks").querySelectorAll("input[data-stat]").forEach((cb) => {
        cb.checked = Boolean(state.statsVisible[cb.dataset.stat]);
        cb.addEventListener("change", () => {
          state.statsVisible[cb.dataset.stat] = cb.checked;
          saveLocalPrefs();
          renderCharts();
        });
      });
    }

    /* t104u: text size is handled by the original pre-t99u fonts.js (presets S/M/L/XL + gear with per-role sliders) */
    window.addEventListener("roomfonts", () => renderCharts());

    if ($("desktopPreviewChk")) {
      try { $("desktopPreviewChk").checked = localStorage.getItem("desktopPreview") === "1"; } catch (_) {}
      $("desktopPreviewChk").addEventListener("change", () => {
        const on = $("desktopPreviewChk").checked;
        try { localStorage.setItem("desktopPreview", on ? "1" : "0"); } catch (_) {}
        if (on) document.documentElement.setAttribute("data-desktop-preview", "1");
        else document.documentElement.removeAttribute("data-desktop-preview");
      });
    }

    /* t125u: Stock market style toggle + Bar selector (persisted in localStorage) */
    loadStockPrefs();
    syncStockControls();
    if ($("stockMarketChk")) {
      $("stockMarketChk").addEventListener("change", () => {
        state.stockMarket = $("stockMarketChk").checked;
        try { localStorage.setItem("stockMarketStyle", state.stockMarket ? "1" : "0"); } catch (_) {}
        syncStockControls();
        renderCharts();
        syncStockControls();
      });
    }
    if ($("stockBarSel")) {
      $("stockBarSel").addEventListener("change", () => {
        const v = $("stockBarSel").value;
        state.stockBar = STOCK_BAR_CHOICES.includes(v) ? v : "auto";
        try { localStorage.setItem("stockBarInterval", state.stockBar); } catch (_) {}
        renderCharts();
        syncStockControls();
      });
    }

    /* t132u: header download icon opens the shared download modal; the range starts as the
       chart's current visible window (after panning / zooming too). */
    if ($("pgDlBtn")) {
      $("pgDlBtn").addEventListener("click", () => {
        if (!window.RoomDownload || !state.page) return;
        // state.from/to is the visible window: loadData sets it from the chosen range and panning /
        // zooming (setViewWindow) writes the moved window back into it.
        let f = state.from, t = state.to;
        if (f == null || t == null) { [f, t] = viewWindow(); }
        const opts = { pageId: PAGE_ID, page: state.page, trigger: $("pgDlBtn") };
        if (f != null && t != null) { opts.from = Math.floor(f); opts.to = Math.ceil(t); }
        else opts.preset = 86400;
        if (!state.manualView && state.rangeSec != null && !(state.from != null && state.viewStart != null && Math.abs(state.viewStart - state.from) > 2)) {
          opts.preset = state.rangeSec;   // highlight the quick button the page is on
          if (state.rangeSec === 0) opts.from = 0;
        }
        RoomDownload.open(opts);
      });
    }

    /* t158u: the Data & Sensor download button opens the shared download dialog (range + axes/metrics) */
    if ($("exportCsvBtn")) {
      $("exportCsvBtn").addEventListener("click", () => {
        if (window.RoomDownload && state.page && $("pgDlBtn")) { $("pgDlBtn").click(); return; }
        const q = new URLSearchParams();
        if (state.from != null) q.set("from", String(state.from));
        if (state.to != null) q.set("to", String(state.to));
        location.href = "/hub/pages/" + encodeURIComponent(PAGE_ID) + "/export?" + q.toString();
      });
    }

    if (typeof window !== "undefined") window.addEventListener("resize", () => renderCharts());
  }

  /* live refresh like a monitoring page: reload the quick window every 30 s, keep ages ticking */
  tickHeader();
  setInterval(tickHeader, 1000);
  if (G.RoomIoTLive) {
    G.RoomIoTLive.subscribe(() => {
      if (state.rangeSec && document.visibilityState !== "hidden") loadData().catch(() => {});
    }, { debounceMs: 800, fallbackMs: 30000 });
  } else {
    setInterval(() => {
      if (state.rangeSec && document.visibilityState !== "hidden") loadData().catch(() => {});
    }, 30000);
  }

  async function boot() {
    loadLocalPrefs();
    wireEvents();
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(PAGE_ID));
      const j = await r.json();
      if (!r.ok || !j.ok || !j.page) {
        document.title = "Room IoT — Page not found";
        if ($("pgEmpty")) { $("pgEmpty").hidden = false; $("pgEmpty").textContent = j.error || ('Unknown page "' + PAGE_ID + '"'); }
        return;
      }
      state.page = j.page;
      (j.detectors || []).forEach((d) => { state.detectorsMeta[d.id] = d; });
      if (j.page.plot_defaults) {
        let hasLocal = false;
        try { hasLocal = Boolean(localStorage.getItem(prefKey())); } catch (_) {}
        if (!hasLocal) {
          /* t101u: first load matches production op0-dht:8080 — stacked layout, auto-scale Y off */
          state.layout = j.page.default_layout || (j.page.layouts && j.page.layouts[0] && j.page.layouts[0].id) || "ud";
          state.autoY = false;
          state.maxXpts = j.page.plot_defaults.max_x_pts || 1000;
        }
      }

      document.title = "Room IoT — " + j.page.title;
      
      
      if ($("pgEdit")) $("pgEdit").href = "page-editor.html?id=" + encodeURIComponent(j.page.id);
      if ($("autoY")) $("autoY").checked = state.autoY;
      if ($("showLegendChk")) $("showLegendChk").checked = Boolean(state.showLegend);
      if ($("showBandChk")) $("showBandChk").checked = Boolean(state.showBand);
      if ($("maxXpts")) $("maxXpts").value = String(state.maxXpts);

      buildSidebarControls();
      markLayout();
      renderCharts();          // create the chart cards so filters.js can attach its caption chips
      mountHighlights();
      await loadData();
    } catch (e) {
      document.title = "Room IoT — Error loading page";
      if ($("pgEmpty")) { $("pgEmpty").hidden = false; $("pgEmpty").textContent = String(e); }
    }
  }

  G.RoomPage = { state, effectiveDisplay, effectivePlot, boot };
  window.RoomPage = { seriesBuffer, stockOHLC, stockAutoBar, stockBucketS, stockBarLabel, syncStockControls, state, seriesBuffer, activeLayout, chartAxes, chartPlottedMetrics, renderCharts, renderYBounds, computeBoolHighlightIntervals, evaluateHighlights, loadHighlightRules, saveHighlightRules, openHighlightModal, boolMetrics };
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
    else boot();
  }
})(typeof window !== "undefined" ? window : globalThis);
