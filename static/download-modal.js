/* t132u: shared download modal, used by Overview (each page row) and the page view (header icon).
   - Time range: an exact copy of the page sidebar time selection (same markup and classes:
     .rangebox > .r rows with From/To, Apply, then .r.quick presets), styled by the shared rules in
     common.css / fonts.css, rounded corners included (t133u).
   - Each axis shows its metrics as the Page Editor's colored pills (.pe-mchip, t133u).
   - Charts and axes: a checkbox tree (Select all > chart > its axes). A chart box ticks all of its
     axes and shows the partial (indeterminate) state when only some are ticked.
   - Format: CSV or TXT, then Download / Cancel. Esc or a backdrop click closes it.
   API: RoomDownload.open({pageId, page?, from?, to?, preset?, trigger?})
        RoomDownload.iconSvg()  RoomDownload.makeButton(extraClass) */
(function (G) {
  "use strict";

  const ICON = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3.5v11"></path>' +
    '<path d="M7.5 10.5 12 15l4.5-4.5"></path><path d="M4.5 17v2.5a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1V17"></path></svg>';
  const PRESETS = [[3600, "1hr"], [21600, "6hr"], [86400, "1d"], [604800, "7d"], [2592000, "1mon"], [0, "ALL"]];
  const ID_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

  let root = null, st = null, lastFocus = null, seq = 0;

  const el = (G.RoomIoTDom && G.RoomIoTDom.el) || ((tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; });
  const now = () => Math.floor(Date.now() / 1000);
  const pad = (n) => String(n).padStart(2, "0");

  function build() {
    if (root) return;
    root = el("div", "dlm"); root.id = "dlModal"; root.hidden = true;
    root.setAttribute("role", "dialog"); root.setAttribute("aria-modal", "true"); root.setAttribute("aria-labelledby", "dlmTitle");
    const scrim = el("div", "dlm-scrim"); scrim.id = "dlmScrim";
    const box = el("div", "dlm-box");

    const head = el("div", "dlm-head");
    const h = el("h3", null, "Download"); h.id = "dlmTitle";
    const x = el("button", "sm dlm-x", "\u00d7"); x.type = "button"; x.id = "dlmClose"; x.setAttribute("aria-label", "Close");
    head.append(h, x);

    // range: copy of the page sidebar "View Settings" range controls
    const rs = el("div", "dlm-sec"); rs.appendChild(el("div", "dlm-lbl", "Time range"));
    const rb = el("div", "rangebox"); rb.id = "dlmRangeBox";
    [["From", "from"], ["To", "to"]].forEach(([lab, k]) => {
      const r = el("div", "r");
      const l = el("label", null, lab); l.htmlFor = "dlm_" + k + "Date"; r.appendChild(l);
      const d = el("input", "dt-date"); d.type = "date"; d.id = "dlm_" + k + "Date";
      const hh = el("input", "dt-t"); hh.type = "number"; hh.min = "0"; hh.max = "23"; hh.placeholder = "hh"; hh.id = "dlm_" + k + "H"; hh.setAttribute("aria-label", k + " hour");
      const mm = el("input", "dt-t"); mm.type = "number"; mm.min = "0"; mm.max = "59"; mm.step = "1"; mm.placeholder = "mm"; mm.id = "dlm_" + k + "M"; mm.setAttribute("aria-label", k + " minute");
      r.append(d, hh, el("span", "dash", ":"), mm);
      rb.appendChild(r);
    });
    const ra = el("div", "r");
    const apply = el("button", "sm full", "Apply"); apply.type = "button"; apply.id = "dlmApply";
    ra.appendChild(apply); rb.appendChild(ra);
    rs.appendChild(rb);
    const quick = el("div", "r quick"); quick.id = "dlmQuick";
    PRESETS.forEach(([sec, txt]) => { const b = el("button", "sm", txt); b.type = "button"; b.dataset.sec = String(sec); quick.appendChild(b); });
    rs.appendChild(quick);
    const info = el("div", "hint dlm-info"); info.id = "dlmInfo";
    rs.appendChild(info);

    // charts / axes
    const cs = el("div", "dlm-sec");
    const clbl = el("div", "dlm-lbl", "Plots and axes"); clbl.id = "dlmTreeLbl"; cs.appendChild(clbl);
    const tree = el("div", "dlm-tree"); tree.id = "dlmTree";
    cs.appendChild(tree);

    // interval (alignment / resampling)
    const isec = el("div", "dlm-sec dlm-fmt");
    isec.appendChild(el("div", "dlm-lbl", "Interval"));
    const ig = el("div", "dlm-fmtopts"); ig.setAttribute("role", "radiogroup"); ig.setAttribute("aria-label", "Interval");
    [["raw", "Raw"], ["1m", "1m"], ["5m", "5m"], ["1h", "1h"]].forEach(([v, txt]) => {
      const lab = el("label");
      const r = el("input"); r.type = "radio"; r.name = "dlmAlign"; r.value = v; r.id = "dlmAlign_" + v; r.checked = v === "raw";
      lab.append(r, el("span", null, txt));
      ig.appendChild(lab);
    });
    isec.appendChild(ig);

    // format
    const fs = el("div", "dlm-sec dlm-fmt");
    fs.appendChild(el("div", "dlm-lbl", "Format"));
    const fg = el("div", "dlm-fmtopts"); fg.setAttribute("role", "radiogroup"); fg.setAttribute("aria-label", "Format");
    ["csv", "txt"].forEach((f) => {
      const lab = el("label");
      const r = el("input"); r.type = "radio"; r.name = "dlmFmt"; r.value = f; r.id = "dlmFmt_" + f; r.checked = f === "csv";
      lab.append(r, el("span", null, f.toUpperCase()));
      fg.appendChild(lab);
    });
    fs.appendChild(fg);

    const foot = el("div", "dlm-foot");
    const msg = el("span", "dlm-msg"); msg.id = "dlmMsg"; msg.setAttribute("role", "status");
    const cancel = el("button", "sm", "Cancel"); cancel.type = "button"; cancel.id = "dlmCancel";
    const dl = el("button", "sm primary", "Download"); dl.type = "button"; dl.id = "dlmGo";
    foot.append(msg, cancel, dl);

    box.append(head, rs, cs, isec, fs, foot);
    root.append(scrim, box);
    document.body.appendChild(root);

    scrim.addEventListener("click", close);
    x.addEventListener("click", close);
    cancel.addEventListener("click", close);
    document.addEventListener("keydown", (e) => { if (!root.hidden && e.key === "Escape") { e.stopPropagation(); close(); } });
    quick.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-sec]"); if (!b || !st) return;
      const sec = Number(b.dataset.sec), n = now();
      st.preset = sec;
      if (sec === 0) { st.from = st.firstTs || 0; st.to = n; st.all = true; }
      else { st.from = n - sec; st.to = n; st.all = false; }
      syncRange();
    });
    apply.addEventListener("click", () => {
      if (!st) return;
      const f = readDT("from"), t = readDT("to");
      if (f != null && t != null && t > f) { st.from = f; st.to = t; st.preset = null; st.all = false; st.badRange = false; }
      else st.badRange = true;
      syncRange();
    });
    ["from", "to"].forEach((k) => ["Date", "H", "M"].forEach((p) => {
      root.querySelector("#dlm_" + k + p).addEventListener("input", () => { if (st) st.edited = true; });
    }));
    ig.addEventListener("change", (e) => { if (st && e.target.name === "dlmAlign") st.align = e.target.value; });
    fg.addEventListener("change", (e) => { if (st && e.target.name === "dlmFmt") st.format = e.target.value; });
    dl.addEventListener("click", () => {
      if (!st || dl.disabled) return;
      const url = buildUrl();
      if (!url) return;
      close();
      G.location.href = url;
    });
  }

  function setDT(ts, k) {
    const d = new Date(ts * 1000);
    root.querySelector("#dlm_" + k + "Date").value = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
    root.querySelector("#dlm_" + k + "H").value = pad(d.getHours());
    root.querySelector("#dlm_" + k + "M").value = pad(d.getMinutes());
  }
  function readDT(k) {
    const dv = root.querySelector("#dlm_" + k + "Date").value;
    if (!dv) return null;
    const p = dv.split("-").map(Number);
    const hh = Number(root.querySelector("#dlm_" + k + "H").value) || 0;
    const mm = Number(root.querySelector("#dlm_" + k + "M").value) || 0;
    return Math.floor(new Date(p[0], p[1] - 1, p[2], hh, mm, 0).getTime() / 1000);
  }
  function fmtDT(ts) {
    const d = new Date(ts * 1000);
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  function syncRange() {
    if (!st) return;
    if (st.all && !st.from) {
      ["Date", "H", "M"].forEach((p) => { root.querySelector("#dlm_from" + p).value = ""; });
      root.querySelector("#dlm_fromDate").placeholder = "beginning";
    } else if (st.from != null) setDT(st.from, "from");
    if (st.to != null) setDT(st.to, "to");
    st.edited = false;
    root.querySelector("#dlmRangeBox").classList.toggle("active", st.preset == null);
    root.querySelectorAll("#dlmQuick button").forEach((b) => b.classList.toggle("on", st.preset != null && Number(b.dataset.sec) === st.preset));
    const info = root.querySelector("#dlmInfo");
    info.classList.toggle("bad", !!st.badRange);
    if (st.badRange) { info.textContent = "Pick a From time before the To time."; return; }
    info.textContent = (st.all ? "All data" : "Custom range") + ": " + (st.from ? fmtDT(st.from) : "beginning") + " \u2192 " + fmtDT(st.to);
    if (st.preset != null && !st.all) info.textContent = fmtDT(st.from) + " \u2192 " + fmtDT(st.to);
  }

  function metricOf(key) { return ((st.page && st.page.metrics) || []).find((x) => x.key === key) || null; }
  /* t133u: same pill as the Page Editor axis rows: .pe-mchip > .pe-mchip-dot (metric color) + .pe-mchip-id (key) */
  function metricPill(key) {
    const m = metricOf(key);
    const chip = el("span", "pe-mchip"); chip.dataset.metricKey = key;
    const dot = el("span", "pe-mchip-dot"); dot.style.background = (m && m.color) || "#0e7490";
    const id = el("span", "pe-mchip-id", key + (m ? "" : " (missing)"));
    chip.title = key + (m ? " \u2014 " + (m.label || key) + (m.unit ? " (" + m.unit + ")" : "") : "");
    chip.append(dot, id);
    return chip;
  }

  function renderSensorTree() {
    const tree = root.querySelector("#dlmTree");
    const lbl = root.querySelector("#dlmTreeLbl");
    if (lbl) lbl.textContent = "Readings";
    tree.textContent = "";
    const drv = st.driver || {};
    const items = []
      .concat((drv.readings || []).map((r) => ({ key: r.key, label: r.label || r.key, unit: r.unit || "", tier: "raw", color: drv.color || "#0e7490" })))
      .concat((drv.derived || []).map((r) => ({ key: r.key, label: r.label || r.key, unit: r.unit || "", tier: "derived", color: drv.color || "#0e7490" })));
    st.sensorKeys = [];
    const all = el("label", "dlm-row dlm-all");
    const acb = el("input"); acb.type = "checkbox"; acb.id = "dlmAll";
    all.append(acb, el("span", null, "Select all"));
    tree.appendChild(all);
    if (!items.length) tree.appendChild(el("div", "hint dlm-empty", "This sensor has no readings."));
    items.forEach((it) => {
      const row = el("label", "dlm-row dlm-arow");
      const cb = el("input"); cb.type = "checkbox"; cb.className = "dlm-a"; cb.checked = true; cb.dataset.key = it.key;
      const chip = el("span", "pe-mchip"); chip.dataset.metricKey = it.key;
      const dot = el("span", "pe-mchip-dot"); dot.style.background = it.color;
      chip.append(dot, el("span", "pe-mchip-id", it.key));
      const meta = el("span", "dlm-aname", it.label + (it.unit ? " (" + it.unit + ")" : "") + " · " + it.tier);
      row.append(cb, chip, meta);
      tree.appendChild(row);
      st.sensorKeys.push({ key: it.key, input: cb });
    });
    acb.checked = items.length > 0;
    const syncS = () => {
      const tot = st.sensorKeys.length, n = st.sensorKeys.filter((x) => x.input.checked).length;
      acb.checked = tot > 0 && n === tot;
      acb.indeterminate = n > 0 && n < tot;
      root.querySelector("#dlmGo").disabled = n === 0;
      root.querySelector("#dlmMsg").textContent = tot ? n + " of " + tot + " readings selected" : "";
    };
    acb.addEventListener("change", () => { st.sensorKeys.forEach((x) => { x.input.checked = acb.checked; }); syncS(); });
    st.sensorKeys.forEach((x) => x.input.addEventListener("change", syncS));
    syncS();
  }

  function renderTree() {
    const lbl = root.querySelector("#dlmTreeLbl");
    if (lbl) lbl.textContent = "Plots and axes";
    const tree = root.querySelector("#dlmTree");
    tree.textContent = "";
    const charts = ((st.page && st.page.charts) || []).filter((c) => ID_RE.test(c.id || ""));
    st.axes = [];
    const all = el("label", "dlm-row dlm-all");
    const acb = el("input"); acb.type = "checkbox"; acb.id = "dlmAll";
    all.append(acb, el("span", null, "Select all"));
    tree.appendChild(all);
    if (!charts.length) tree.appendChild(el("div", "hint dlm-empty", "This page has no plots."));
    charts.forEach((c) => {
      if (c.type === "text") return;
      const grp = el("div", "dlm-chart"); grp.dataset.chart = c.id;
      const crow = el("label", "dlm-row dlm-crow");
      const ccb = el("input"); ccb.type = "checkbox"; ccb.className = "dlm-c"; ccb.dataset.chart = c.id;
      crow.append(ccb, el("span", "dlm-cname", c.title || c.id));
      grp.appendChild(crow);
      const axes = c.axes || [];
      axes.forEach((ax, i) => {
        const arow = el("label", "dlm-row dlm-arow");
        const acb2 = el("input"); acb2.type = "checkbox"; acb2.className = "dlm-a";
        acb2.dataset.chart = c.id; acb2.dataset.axis = String(i + 1);
        const txt = (axes.length > 1 ? "Axis " + (i + 1) : "Axis") + (ax.name ? ": " + ax.name : "");
        const pills = el("span", "pe-axis-metrics dlm-pills");
        (ax.metrics || []).forEach((k) => pills.appendChild(metricPill(k)));
        arow.append(acb2, el("span", "dlm-aname", txt), pills);
        grp.appendChild(arow);
        st.axes.push({ chart: c.id, axis: i + 1, input: acb2, chartAxes: axes.length });
      });
      tree.appendChild(grp);
      ccb.addEventListener("change", () => {
        st.axes.filter((a) => a.chart === c.id).forEach((a) => { a.input.checked = ccb.checked; });
        syncTree();
      });
    });
    // default: everything ticked
    tree.querySelectorAll("input[type=checkbox]").forEach((cb) => { cb.checked = true; });
    acb.addEventListener("change", () => {
      tree.querySelectorAll(".dlm-a").forEach((cb) => { cb.checked = acb.checked; });
      syncTree();
    });
    tree.querySelectorAll(".dlm-a").forEach((cb) => cb.addEventListener("change", syncTree));
    syncTree();
  }

  function syncTree() {
    const tree = root.querySelector("#dlmTree");
    tree.querySelectorAll(".dlm-chart").forEach((grp) => {
      const boxes = Array.from(grp.querySelectorAll(".dlm-a"));
      const n = boxes.filter((b) => b.checked).length;
      const c = grp.querySelector(".dlm-c");
      c.checked = boxes.length > 0 && n === boxes.length;
      c.indeterminate = n > 0 && n < boxes.length;
    });
    const all = st.axes.length, n = st.axes.filter((a) => a.input.checked).length;
    const acb = tree.querySelector("#dlmAll");
    acb.checked = all > 0 && n === all;
    acb.indeterminate = n > 0 && n < all;
    root.querySelector("#dlmGo").disabled = n === 0 && !(all === 0 && st.page);
    const msg = root.querySelector("#dlmMsg");
    msg.textContent = all ? n + " of " + all + " axes selected" : "";
  }

  function buildUrl() {
    if (!st) return null;
    if (st.sensorId) {
      if (!st.driver) return null;
      if (st.edited) {
        const f = readDT("from"), t = readDT("to");
        if (f != null && t != null && t > f) { st.from = f; st.to = t; st.preset = null; st.all = false; }
      }
      let u = "/hub/drivers/" + encodeURIComponent(st.sensorId) + "/export?";
      u += st.all ? "from=0" : "from=" + Math.floor(st.from);
      u += "&to=" + Math.floor(st.to);
      const picked = (st.sensorKeys || []).filter((x) => x.input.checked).map((x) => x.key);
      if (picked.length) u += "&keys=" + encodeURIComponent(picked.join(","));
      u += "&align=" + encodeURIComponent(st.align || "raw");
      u += "&format=" + (st.format || "csv");
      return u;
    }
    if (!st.page) return null;
    // Apply typed-in From/To that were not applied yet
    if (st.edited) {
      const f = readDT("from"), t = readDT("to");
      if (f != null && t != null && t > f) { st.from = f; st.to = t; st.preset = null; st.all = false; }
    }
    let u = "/hub/pages/" + encodeURIComponent(st.pageId) + "/export?";
    u += st.all ? "from=0" : "from=" + Math.floor(st.from);
    u += "&to=" + Math.floor(st.to);
    const all = st.axes.length, picked = st.axes.filter((a) => a.input.checked);
    if (all > 0 && picked.length < all) {
      u += "&sel=1";
      const byChart = {};
      picked.forEach((a) => { (byChart[a.chart] = byChart[a.chart] || []).push(a); });
      Object.keys(byChart).forEach((cid) => {
        const list = byChart[cid];
        if (list.length === list[0].chartAxes) u += "&chart=" + encodeURIComponent(cid);
        else list.forEach((a) => { u += "&axis=" + encodeURIComponent(cid) + ":" + a.axis; });
      });
    }
    u += "&align=" + encodeURIComponent(st.align || "raw");
    u += "&format=" + (st.format || "csv");
    return u;
  }

  function close() {
    if (!root || root.hidden) return;
    root.hidden = true;
    document.documentElement.classList.remove("dlm-open");
    if (lastFocus && lastFocus.focus) { try { lastFocus.focus(); } catch (_) {} }
  }

  async function open(opts) {
    build();
    lastFocus = opts.trigger || document.activeElement;
    const n = now();
    const mySeq = ++seq;
    st = { pageId: opts.pageId || null, page: opts.page || null, sensorId: opts.sensorId || null, driver: opts.driver || null,
           format: "csv", align: opts.align || "raw", preset: null, all: false, badRange: false, edited: false,
           from: opts.from != null ? Math.floor(opts.from) : n - 86400, to: opts.to != null ? Math.floor(opts.to) : n,
           firstTs: null, axes: [], sensorKeys: [] };
    root.querySelectorAll('input[name="dlmFmt"]').forEach((r) => { r.checked = r.value === st.format; });
    root.querySelectorAll('input[name="dlmAlign"]').forEach((r) => { r.checked = r.value === st.align; });
    if (opts.preset !== undefined && opts.preset !== null) {
      st.preset = Number(opts.preset);
      if (st.preset === 0) { st.all = true; st.from = st.from || 0; }
      else if (opts.from == null) { st.from = n - st.preset; st.to = n; }
    } else if (opts.from == null && opts.to == null) {
      st.preset = 86400;
    }
    root.hidden = false;
    document.documentElement.classList.add("dlm-open");
    root.querySelector("#dlmTitle").textContent = "Download";
    syncRange();
    const tree = root.querySelector("#dlmTree");
    if (st.sensorId) {
      if (!st.driver) {
        tree.textContent = ""; tree.appendChild(el("div", "hint", "Loading…"));
        root.querySelector("#dlmGo").disabled = true;
        try {
          const r = await fetch("/hub/drivers/" + encodeURIComponent(st.sensorId), { cache: "no-store" });
          const j = await r.json();
          if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
          if (mySeq !== seq) return;
          st.driver = j.driver || (j.drivers && j.drivers[0]) || j;
        } catch (e) {
          if (mySeq !== seq) return;
          tree.textContent = ""; tree.appendChild(el("div", "hint bad", "Sensor unavailable: " + e.message));
          return;
        }
        if (root.hidden) return;
      }
      root.querySelector("#dlmTitle").textContent = "Download " + (st.driver.name || st.driver.model || st.sensorId);
      renderSensorTree();
      const first = root.querySelector("#dlmAll"); if (first) first.focus();
      return;
    }
    if (!st.page) {
      tree.textContent = ""; tree.appendChild(el("div", "hint", "Loading\u2026"));
      root.querySelector("#dlmGo").disabled = true;
      try {
        const r = await fetch("/hub/pages/" + encodeURIComponent(st.pageId), { cache: "no-store" });
        const j = await r.json();
        if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
        if (mySeq !== seq) return;          // another page was opened meanwhile
        st.page = j.page || j;
      } catch (e) {
        if (mySeq !== seq) return;
        tree.textContent = ""; tree.appendChild(el("div", "hint bad", "Page unavailable: " + e.message));
        return;
      }
      if (root.hidden) return;
    }
    root.querySelector("#dlmTitle").textContent = "Download " + (st.page.title || st.pageId);
    renderTree();
    if (st.all) {
      // ALL: start at the first stored sample when the server tells us
      try {
        const r = await fetch("/hub/pages/" + encodeURIComponent(st.pageId) + "/data?from=0&max_pts=50", { cache: "no-store" });
        const j = await r.json();
        if (mySeq !== seq) return;
        if (j && j.range && j.range.first_ts) { st.firstTs = j.range.first_ts; if (st.all) { st.from = st.firstTs; syncRange(); } }
      } catch (_) {}
    }
    const first = root.querySelector("#dlmAll"); if (first) first.focus();
  }

  function makeButton(cls) {
    const b = el("button", "dlm-icon-btn" + (cls ? " " + cls : ""));
    b.type = "button"; b.title = "Download"; b.setAttribute("aria-label", "Download");
    b.setAttribute("aria-haspopup", "dialog");
    b.innerHTML = ICON;
    return b;
  }

  G.RoomDownload = { open, close, iconSvg: () => ICON, makeButton, buildUrl: () => buildUrl(), state: () => st };
})(typeof window !== "undefined" ? window : globalThis);
