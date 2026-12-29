/* Page Editor UI (t99u–t110u) — English-only */
(function (G) {
  "use strict";

  function roomFetch(url, opts) {
    const D = (typeof G !== "undefined" && G && G.RoomIoTDom) || (typeof globalThis !== "undefined" && globalThis.RoomIoTDom);
    if (D && typeof D.authFetch === "function") return D.authFetch(url, opts);
    return fetch(url, opts);
  }

  const $ = (id) => document.getElementById(id);
  const qs = typeof location !== "undefined" ? new URLSearchParams(location.search) : new URLSearchParams("");
  const IS_NEW = qs.get("new") === "1";   // t116u: no id → first page (Manage pages)
  let PAGE_ID = qs.get("id") || "";

  const LAYOUT_ICON_PRESETS = [
    ["cols-2", "2 cols"],
    ["rows-2", "2 rows"],
    ["single", "Single"],
    ["grid-2x2", "2×2"],
    ["cols-3", "3 cols"],
    ["rows-3", "3 rows"],
    ["grid-2x3", "2×3"],
    ["grid-3x2", "3×2"],
    ["auto", "Auto grid"],
  ];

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

  const state = {
    isNew: IS_NEW,
    catalog: [],
    detectors: [],
    page: {
      id: "",
      title: "",
      icon: "📊",
      description: "",
      nav: { visible: true, order: 50 },
      metrics: [],
      charts: [{ id: "chart1", title: "Plot 1", axes: [{ name: "Axis 1", ticks: "left", y_min: null, y_max: null, color: "", metrics: [] }] }],
      layouts: [{ id: "single", name: "Single", icon: "single", cols: 1, rows: 1, cells: ["chart1"] }],
      default_layout: "single",
      detectors: [],
      highlights: [],
      plot_defaults: { layout: "single", auto_y: false, max_x_pts: 1000 },
    },
  };

  let activeRowIdx = -1;
  let activeModalTab = "sensor";
  let activeSensorId = "";

  function setStatus(msg, cls) {
    const el = $("peStatus");
    if (!el) return;
    el.textContent = msg || "";
    el.className = "pe-status" + (cls ? " " + cls : "");
  }

  function isNonPlotMetric(m) {
    return m.type === "text" || m.type === "bool" || String(m.unit || "").trim().toLowerCase() === "bool";
  }

  function syncUnitType(m) {
    const u = String(m.unit || "").trim();
    if (u.toLowerCase() === "bool") {
      m.unit = "bool";
      m.type = "bool";
      m.plot = false;
      m.user_decided_plot = false;
    } else if (m.type === "bool") {
      m.type = "number";
    }
  }

  function metricByKey(key) {
    return (state.page.metrics || []).find((m) => m.key === key) || null;
  }

  function numericMetrics() {
    return (state.page.metrics || []).filter((m) => m.key && m.tier !== "editing" && !isNonPlotMetric(m));
  }

  function axisMixedUnits(ax) {
    const units = [];
    const seen = new Set();
    (ax.metrics || []).forEach((k) => {
      const m = metricByKey(k);
      const u = m ? String(m.unit || "").trim() : "";
      if (u && !seen.has(u)) { seen.add(u); units.push(u); }
    });
    return units.length > 1 ? units : [];
  }

  /* ---------------- t109u: red error highlights ---------------- */
  function clearFieldErrors(scope) {
    (scope || document).querySelectorAll(".pe-err-field").forEach((el) => el.classList.remove("pe-err-field"));
  }
  function markError(el) {
    if (!el) return null;
    el.classList.add("pe-err-field");
    return el;
  }
  function focusFirstError(els) {
    const first = (els || []).filter(Boolean)[0];
    if (!first) return;
    try { first.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (_) {}
    const target = first.matches("input,select,textarea,button") ? first : first.querySelector("input,select,textarea,button");
    if (target && typeof target.focus === "function") { try { target.focus({ preventScroll: true }); } catch (_) { target.focus(); } }
  }

  function codeLineMetrics(ta) {
    const cs = window.getComputedStyle(ta);
    let lh = parseFloat(cs.lineHeight);
    if (!Number.isFinite(lh)) lh = (parseFloat(cs.fontSize) || 13) * 1.45;
    const pt = parseFloat(cs.paddingTop) || 0;
    return { lh, pt };
  }
  function positionCodeLineHighlight() {
    const ta = $("peComputeCode");
    const hi = $("peComputeLineHi");
    if (!ta || !hi || hi.hidden) return;
    const n = Number(hi.dataset.lineno) || 0;
    if (n < 1) return;
    const { lh, pt } = codeLineMetrics(ta);
    hi.style.top = (pt + (n - 1) * lh - ta.scrollTop) + "px";
    hi.style.height = lh + "px";
  }
  function highlightCodeLine(lineno) {
    const ta = $("peComputeCode");
    const hi = $("peComputeLineHi");
    const wrap = $("peCodeWrap");
    markError(wrap || ta);
    if (!ta || !hi) return;
    const n = Number(lineno) || 0;
    if (n < 1) { hi.hidden = true; delete hi.dataset.lineno; return; }
    hi.dataset.lineno = String(n);
    hi.hidden = false;
    const { lh, pt } = codeLineMetrics(ta);
    const top = pt + (n - 1) * lh;
    if (top < ta.scrollTop || top + lh > ta.scrollTop + ta.clientHeight) {
      ta.scrollTop = Math.max(0, top - ta.clientHeight / 2 + lh / 2);
    }
    positionCodeLineHighlight();
  }
  function clearCodeError() {
    const wrap = $("peCodeWrap");
    if (wrap) wrap.classList.remove("pe-err-field");
    const ta = $("peComputeCode");
    if (ta) ta.classList.remove("pe-err-field");
    const hi = $("peComputeLineHi");
    if (hi) { hi.hidden = true; delete hi.dataset.lineno; }
  }

  function validateEditorForm(p) {
    clearFieldErrors(document.querySelector(".pe-main") || document);
    const errs = [];
    const marked = [];
    const idRe = /^[a-z0-9][a-z0-9_-]{0,63}$/;
    const IDENT_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;
    if (!p.id) { errs.push("Dashboard ID is required."); marked.push(markError($("peId"))); }
    else if (!idRe.test(p.id)) { errs.push("Dashboard ID may only use lowercase letters, digits, _ or -."); marked.push(markError($("peId"))); }
    if (!p.title) { errs.push("Dashboard title is required."); marked.push(markError($("peTitle"))); }
    else if (p.title.length > 80) { errs.push("Dashboard title must be at most 80 characters."); marked.push(markError($("peTitle"))); }

    // Metrics
    const mRows = document.querySelectorAll("#peMetricsBody tr");
    const keyCount = {};
    (p.metrics || []).forEach((m) => { const k = String(m.key || "").trim(); if (k) keyCount[k] = (keyCount[k] || 0) + 1; });
    (p.metrics || []).forEach((m, i) => {
      const tr = mRows[i];
      if (!tr) return;
      const keyInp = tr.querySelector("td input[type=text]");
      const srcBtn = tr.querySelector('button[data-role="edit-metric"]');
      if (m.tier === "editing" || (m.tier !== "computed" && !String(m.source || "").trim()) ||
          (m.tier === "computed" && !String(m.expr || "").trim())) {
        errs.push("Metric row " + (i + 1) + " is still 'editing': choose a sensor metric or write an expression.");
        marked.push(markError(srcBtn));
        marked.push(markError(tr));
        return;
      }
      const k = String(m.key || "").trim();
      if (!k) { errs.push("Metric row " + (i + 1) + ": Metric ID is required."); marked.push(markError(keyInp)); }
      else if (!IDENT_RE.test(k)) { errs.push("Metric row " + (i + 1) + ": invalid Metric ID '" + k + "' (letters, digits and _ only; cannot start with a digit)."); marked.push(markError(keyInp)); }
      else if (keyCount[k] > 1) { errs.push("Duplicate Metric ID '" + k + "'."); marked.push(markError(keyInp)); }
    });

    // Charts & Axes
    const chartBoxes = document.querySelectorAll("#peChartsList .pe-chart-box");
    const chartIdCount = {};
    (p.charts || []).forEach((c) => { const id = String(c.id || "").trim(); if (id) chartIdCount[id] = (chartIdCount[id] || 0) + 1; });
    (p.charts || []).forEach((ch, ci) => {
      const box = chartBoxes[ci];
      if (!box) return;
      const idInp = box.querySelector('input[data-field="chart-id"]');
      const tInp = box.querySelector('input[data-field="chart-title"]');
      const cid = String(ch.id || "").trim();
      if (!cid || !IDENT_RE.test(cid)) { errs.push("Plot " + (ci + 1) + ": invalid Plot ID (letters, digits and _ only; cannot start with a digit)."); marked.push(markError(idInp)); }
      else if (chartIdCount[cid] > 1) { errs.push("Duplicate Plot ID '" + cid + "'."); marked.push(markError(idInp)); }
      if (!String(ch.title || "").trim()) { errs.push("Plot " + (ci + 1) + ": Title is required."); marked.push(markError(tInp)); }

      const axBoxes = box.querySelectorAll(".pe-axis-box");
      (ch.axes || []).forEach((ax, ai) => {
        const ab = axBoxes[ai];
        if (!ab) return;
        const mnInp = ab.querySelector('input[data-field="y-min"]');
        const mxInp = ab.querySelector('input[data-field="y-max"]');
        if (ax.y_min != null && ax.y_max != null && Number(ax.y_min) >= Number(ax.y_max)) {
          errs.push("Plot '" + (cid || (ci + 1)) + "' Axis " + (ai + 1) + ": Y min must be smaller than Y max.");
          marked.push(markError(mnInp || ab.querySelector('.pe-gear-btn')));
          marked.push(markError(mxInp));
        }
      });
    });

    const layBoxes = document.querySelectorAll("#peLayoutsList .pe-layout-box");
    const layCount = {};
    (p.layouts || []).forEach((l) => { const id = String(l.id || "").trim(); if (id) layCount[id] = (layCount[id] || 0) + 1; });
    (p.layouts || []).forEach((ly, li) => {
      const lb = layBoxes[li];
      const inp = lb && lb.querySelector('input[data-field="layout-id"]');
      const lid = String(ly.id || "").trim();
      if (!lid || !IDENT_RE.test(lid)) { errs.push("Layout " + (li + 1) + ": invalid Layout ID (letters, digits and _ only; cannot start with a digit)."); marked.push(markError(inp)); }
      else if (layCount[lid] > 1) { errs.push("Duplicate Layout ID '" + lid + "'."); marked.push(markError(inp)); }
    });
    layoutShapeDups().forEach((d) => {
      const lb = layBoxes[d.li];
      errs.push("Layout " + (d.li + 1) + " (" + layoutLabel(p.layouts[d.li], d.li) + "): another layout already uses " + d.shape + ". Each cols × rows is allowed once.");
      if (lb) marked.push(markError(lb.querySelector('input[data-field="layout-cols"]')));
    });

    return { errs, marked };
  }

  function highlightServerError(msg) {
    const text = String(msg || "");
    const marked = [];
    if (/page id|already exists/i.test(text) && !/chart id|layout id/i.test(text)) marked.push(markError($("peId")));
    if (/title must/i.test(text)) marked.push(markError($("peTitle")));
    const cm = /chart '([^']+)'|chart #(\d+)/i.exec(text);
    if (cm) {
      const boxes = document.querySelectorAll("#peChartsList .pe-chart-box");
      boxes.forEach((b, idx) => {
        if ((cm[1] && b.dataset.chartId === cm[1]) || (cm[2] && idx === Number(cm[2]) - 1)) marked.push(markError(b));
      });
    }
    const km = /metric '([^']+)'|[Mm]etric (?:key|ID) '([^']+)'/.exec(text);
    const key = km ? (km[1] || km[2]) : null;
    if (key) {
      document.querySelectorAll("#peMetricsBody tr").forEach((tr) => {
        if (tr.dataset.metricKey === key) {
          if (/expression/i.test(text)) marked.push(markError(tr.querySelector('button[data-role="edit-metric"]')));
          else marked.push(markError(tr.querySelector("td input[type=text]")));
          marked.push(markError(tr));
        }
      });
    }
    return marked;
  }

  /* ---------------- Section 3: Multi-Axis Charts Editor ---------------- */
  const IDENT_RE_G = /^[A-Za-z_][A-Za-z0-9_]*$/;
  function sanitizeIdent(text, fallback) {
    let v = String(text || "").replace(/[^A-Za-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
    if (!v) v = fallback || "id";
    if (/^[0-9]/.test(v)) v = "_" + v;
    return v;
  }
  function slugId(base, used) {
    const clean = sanitizeIdent(base, "item");
    if (!used.has(clean)) return clean;
    let n = 2;
    while (used.has(clean + "_" + n)) n++;
    return clean + "_" + n;
  }

  const ctCtx = {
    numeric: () => numericMetrics(),
    all: () => (state.page.metrics || []).filter((m) => m.key && m.tier !== "editing"),
    metric: (k) => metricByKey(k),
    nonNumeric: (m) => isNonPlotMetric(m),
    rerender: () => renderChartsEditor(),
  };

  function renderChartsEditor() {
    const list = $("peChartsList");
    if (!list) return;
    const ctEd = window.RoomChartTypesEditor;
    if (ctEd) ctEd.tidy(state.page.charts || []);
    list.innerHTML = "";
    const numMs = numericMetrics();

    (state.page.charts || []).forEach((ch, ci) => {
      if (!Array.isArray(ch.axes) || !ch.axes.length) {
        ch.axes = [{ name: ch.title || "Axis 1", ticks: "left", y_min: null, y_max: null, color: "", metrics: [] }];
      }
      const box = document.createElement("div");
      box.className = "pe-chart-box";
      box.dataset.chartId = ch.id || "";
      box.dataset.chartIdx = String(ci);

      const top = document.createElement("div");
      top.className = "pe-chart-top";

      const lId = document.createElement("label");
      lId.textContent = "Plot ID";
      const inpId = document.createElement("input");
      inpId.type = "text";
      inpId.dataset.field = "chart-id";
      inpId.value = ch.id || "";
      inpId.placeholder = "e.g. temp, merged";
      inpId.addEventListener("change", () => {
        const oldId = ch.id;
        const newId = inpId.value.trim();
        ch.id = newId;
        inpId.value = newId;
        box.dataset.chartId = newId;
        if (oldId && newId && oldId !== newId) {
          (state.page.layouts || []).forEach((ly) => {
            ly.cells = (ly.cells || []).map((c) => (c === oldId ? newId : c));
          });
        }
        renderLayoutsEditor();
      });
      lId.appendChild(inpId);

      const lTitle = document.createElement("label");
      lTitle.textContent = "Title";
      const inpTitle = document.createElement("input");
      inpTitle.type = "text";
      inpTitle.dataset.field = "chart-title";
      inpTitle.value = ch.title || "";
      inpTitle.placeholder = "e.g. Temperature & Humidity";
      inpTitle.addEventListener("input", () => { ch.title = inpTitle.value; renderLayoutsEditor(); });
      lTitle.appendChild(inpTitle);

      const btnAddAx = document.createElement("button");
      btnAddAx.type = "button";
      btnAddAx.className = "sm";
      btnAddAx.textContent = "+ Add Axis";
      btnAddAx.addEventListener("click", () => {
        const ticks = ch.axes.some((a) => a.ticks === "left") && !ch.axes.some((a) => a.ticks === "right") ? "right" : "left";
        ch.axes.push({ name: "Axis " + (ch.axes.length + 1), ticks: ticks, y_min: null, y_max: null, color: "", metrics: [] });
        renderChartsEditor();
      });

      const btnDelCh = document.createElement("button");
      btnDelCh.type = "button";
      btnDelCh.className = "sm pe-x-btn pe-del-btn";
      btnDelCh.textContent = "×";
      btnDelCh.title = "Remove plot";
      btnDelCh.setAttribute("aria-label", "Remove plot");
      btnDelCh.addEventListener("click", async () => {
        if (!(await confirmDelete("plot", ch.id || ch.title || ""))) return;
        const removedId = ch.id;
        state.page.charts.splice(ci, 1);
        (state.page.layouts || []).forEach((ly) => {
          ly.cells = (ly.cells || []).map((c) => (c === removedId ? "" : c));
        });
        renderChartsEditor();
        renderLayoutsEditor();
      });

      btnAddAx.classList.add("pe-add-axis-btn");
      const chActs = document.createElement("div");
      chActs.className = "pe-chart-actions";
      chActs.append(btnAddAx, btnDelCh);
      /* t163u: drag handle at the far left of the plot header */
      const chGrip = makeDragGrip(ch.id || "plot", (e) => startListDrag(e, box, ch, {
        container: list, itemSelector: ".pe-chart-box", getArray: () => state.page.charts,
        indexAttr: "chartIdx", rerender: () => { renderChartsEditor(); renderLayoutsEditor(); },
      }));
      top.prepend(chGrip);

      top.append(lId, lTitle, chActs);

      const axList = document.createElement("div");
      axList.className = "pe-axes-list";

      ch.axes.forEach((ax, ai) => {
        const ab = document.createElement("div");
        ab.className = "pe-axis-box";
        ab.dataset.axisIdx = String(ai);

        const atop = document.createElement("div");
        atop.className = "pe-axis-top";

        const lNm = document.createElement("label");
        lNm.textContent = "Axis " + (ai + 1);
        const inpNm = document.createElement("input");
        inpNm.type = "text";
        inpNm.dataset.field = "axis-name";
        inpNm.value = ax.name || "";
        inpNm.placeholder = "e.g. Temperature";
        inpNm.addEventListener("input", () => { ax.name = inpNm.value; });
        lNm.appendChild(inpNm);

        const btnGear = document.createElement("button");
        btnGear.type = "button";
        btnGear.className = "sm pe-gear-btn";
        btnGear.dataset.role = "ticks-settings";
        btnGear.title = "Ticks settings";
        btnGear.setAttribute("aria-label", "Ticks settings");
        btnGear.setAttribute("aria-haspopup", "dialog");
        btnGear.innerHTML = GEAR_SVG;
        if (ax.color) {
          btnGear.classList.add("has-color");
          btnGear.style.setProperty("--axis-color", ax.color);
        }
        btnGear.addEventListener("click", () => openAxisModal(ci, ai));

        const btnDelAx = document.createElement("button");
        btnDelAx.type = "button";
        btnDelAx.className = "sm pe-x-btn pe-del-btn";
        btnDelAx.textContent = "×";
        btnDelAx.title = "Remove axis";
        btnDelAx.setAttribute("aria-label", "Remove axis");
        btnDelAx.disabled = ch.axes.length <= 1;
        btnDelAx.addEventListener("click", async () => {
          if (ch.axes.length <= 1) return;
          if (!(await confirmDelete("axis", ax.name || ("Axis " + (ai + 1))))) return;
          const idx = ch.axes.indexOf(ax);
          if (idx >= 0 && ch.axes.length > 1) ch.axes.splice(idx, 1);
          renderChartsEditor();
        });

        const axActs = document.createElement("div");
        axActs.className = "pe-axis-actions";
        axActs.append(btnGear, btnDelAx);

        // Metrics chips + compact "+" button opening a popover menu
        const mWrap = document.createElement("div");
        mWrap.className = "pe-axis-metrics";
        (ax.metrics || []).forEach((mk, mi) => {
          const m = metricByKey(mk);
          const chip = document.createElement("span");
          chip.className = "pe-mchip";
          chip.dataset.metricKey = mk;
          const dot = document.createElement("span");
          dot.className = "pe-mchip-dot";
          dot.style.background = (m && m.color) || "#0e7490";
          const lbl = document.createElement("span");
          lbl.className = "pe-mchip-id";
          lbl.textContent = mk + (m ? "" : " (missing)");
          chip.title = mk + (m ? " — " + m.label + (m.unit ? " (" + m.unit + ")" : "") : "");
          const ksp = document.createElement("span");
          ksp.className = "pe-mchip-key";
          ksp.hidden = true;
          const bx = document.createElement("button");
          bx.type = "button";
          bx.className = "pe-mchip-x";
          bx.textContent = "×";
          bx.title = "Remove metric from axis";
          bx.setAttribute("aria-label", "Remove " + mk + " from axis");
          bx.addEventListener("click", () => {
            ax.metrics.splice(mi, 1);
            renderChartsEditor();
          });
          chip.append(dot, lbl, ksp, bx);
          mWrap.appendChild(chip);
        });

        const axisAddMetricBtn = document.createElement("button");
        axisAddMetricBtn.type = "button";
        axisAddMetricBtn.className = "sm pe-axis-add-btn";
        axisAddMetricBtn.textContent = "+";
        axisAddMetricBtn.title = "Add metric";
        axisAddMetricBtn.setAttribute("aria-label", "Add metric to axis");
        axisAddMetricBtn.setAttribute("aria-haspopup", "menu");
        axisAddMetricBtn.setAttribute("aria-expanded", "false");
        const avail = ctEd ? ctEd.available(ch, ax, ctCtx) : numMs.filter((m) => !(ax.metrics || []).includes(m.key));
        axisAddMetricBtn.disabled = !avail.length;
        if (!avail.length) axisAddMetricBtn.title = "All numeric metrics are already on this axis";
        if (ch.type === "pie" && !avail.length) axisAddMetricBtn.title = "No more metrics";
        axisAddMetricBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          openMetricMenu(axisAddMetricBtn, ax, avail);
        });
        mWrap.appendChild(axisAddMetricBtn);

        atop.append(lNm, mWrap, axActs);
        atop.classList.add("pe-axis-row");
        lNm.classList.add("pe-axis-name");

        ab.append(atop);

        // Unit mismatch warning
        const mixed = axisMixedUnits(ax);
        if (mixed.length) {
          const warn = document.createElement("div");
          warn.className = "pe-unit-warn";
          warn.dataset.role = "unit-mismatch";
          warn.textContent = "⚠ Mixed units on this axis: " + mixed.join(", ");
          ab.appendChild(warn);
        }

        axList.appendChild(ab);
      });

      box.append(top, axList);
      if (ctEd) ctEd.render(ch, box, top, chActs, axList, ctCtx);
      list.appendChild(box);
    });
  }


  /* ---------------- t136u: Sensor dependency (under 2. Metrics) ----------------
     GET /hub/pages/<id>/deps lists the sensors the SAVED page uses (metrics followed down to sensor
     readings), each with its sampling interval and an estimated storage cost. The interval is the
     sensor's own setting: Apply writes PUT /hub/drivers/<id>/prefs {sampling:{interval_s}}, the same
     as the Overview sensor schedule, so every page using that sensor is affected. */
  let depsSeq = 0;
  function depsEl(tag, cls, txt) { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }
  function fmtKb(x) { return (Math.round(x * 10) / 10).toFixed(1); }
  function fmtMb(x) { return (Math.round(x * 100) / 100).toFixed(2); }

  function syncGraphBtn() {
    const b = $("peGraphBtn");
    if (!b) return;
    b.hidden = !!(state.isNew || !PAGE_ID || !window.DepGraph);
    b.onclick = () => window.DepGraph.open(PAGE_ID);
  }

  async function loadSensorDeps() {
    syncGraphBtn();
    const list = $("peDepsList"), total = $("peDepsTotal");
    if (!list) return;
    const my = ++depsSeq;
    if (state.isNew || !PAGE_ID) {
      list.textContent = ""; if (total) total.textContent = "";
      list.appendChild(depsEl("p", "pe-deps-empty", "Available after the dashboard is saved."));
      return;
    }
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(PAGE_ID) + "/deps", { cache: "no-store" });
      const j = await r.json();
      if (my !== depsSeq) return;
      if (!r.ok || !j.ok) throw new Error(j.error || ("HTTP " + r.status));
      renderSensorDeps(j);
    } catch (e) {
      if (my !== depsSeq) return;
      list.textContent = ""; if (total) total.textContent = "";
      list.appendChild(depsEl("p", "pe-deps-empty", "Sensor dependency unavailable: " + e.message));
    }
  }

  function renderSensorDeps(j) {
    const list = $("peDepsList"), total = $("peDepsTotal");
    list.textContent = ""; if (total) total.textContent = "";
    const sensors = j.sensors || [];
    if (!sensors.length) list.appendChild(depsEl("p", "pe-deps-empty", "No sensors: this dashboard has no metrics linked to a sensor."));
    sensors.forEach((s) => {
      const row = depsEl("div", "pe-dep-row");
      row.dataset.sensor = s.id;
      const nm = depsEl("div", "pe-dep-name");
      const a = depsEl("a", null, s.name || s.id);
      a.href = "sensors.html?id=" + encodeURIComponent(s.id);
      nm.appendChild(a);
      if (s.enabled === false) nm.appendChild(depsEl("small", null, "disabled"));
      row.appendChild(nm);

      const ctl = depsEl("div", "pe-dep-ctl");
      /* t141u-b: stopwatch icon instead of "Every", Enter to apply (no Apply button), as on the Sensors page */
      const sw = depsEl("span", "pe-dep-sw");
      sw.title = "Sampling interval (press Enter to apply)";
      sw.innerHTML = '<svg class="pe-dep-sw-ic" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="13" r="8"></circle><path d="M12 9v4l2.5 2.5"></path><path d="M9 2h6"></path><path d="M12 2v3"></path></svg>';
      ctl.appendChild(sw);
      const inp = depsEl("input", "pe-dep-int");
      inp.type = "number"; inp.min = String(s.min_s); inp.max = String(s.max_s); inp.step = "1"; inp.inputMode = "numeric";
      inp.value = String(s.interval_s);
      inp.setAttribute("aria-label", (s.name || s.id) + " sampling interval in seconds (press Enter to apply)");
      inp.title = "Press Enter to apply";
      ctl.appendChild(inp);
      ctl.appendChild(depsEl("span", "pe-dep-unit", "s"));
      row.appendChild(ctl);

      /* t148u: minimal block — per-sensor storage as small muted text at the right end; no "also used by", no totals */
      const cost = depsEl("div", "pe-dep-cost", fmtKb(s.kb_per_day) + " KB/d · " + fmtMb(s.mb_per_month) + " MB/mo");
      cost.title = Math.round(s.rows_per_day) + " rows/day";
      const msg = depsEl("span", "pe-dep-msg"); msg.setAttribute("role", "status");
      row.appendChild(msg);
      row.appendChild(cost);

      const apply = async () => {
        const n = Math.round(Number(inp.value));
        if (inp.value.trim() === "" || !Number.isFinite(n) || n < s.min_s || n > s.max_s) {
          msg.className = "pe-dep-msg bad"; msg.textContent = "Interval must be " + s.min_s + "–" + s.max_s + " s"; return;
        }
        inp.disabled = true;
        try {
          const r = await roomFetch("/hub/drivers/" + encodeURIComponent(s.id) + "/prefs", { method: "PUT", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ sampling: { interval_s: n } }) });
          const jj = await r.json().catch(() => ({}));
          if (!r.ok || jj.ok === false) throw new Error(jj.error || ("HTTP " + r.status));
          await loadSensorDeps();
          const m2 = document.querySelector('#peDepsList .pe-dep-row[data-sensor="' + s.id + '"] .pe-dep-msg');
          if (m2) { m2.className = "pe-dep-msg ok"; m2.textContent = "Saved"; }
        } catch (e) { msg.className = "pe-dep-msg bad"; msg.textContent = "Not saved: " + e.message; inp.disabled = false; }
      };
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); apply(); } });
      list.appendChild(row);
    });
  }

  /* ---------------- Section 4: Layouts (t136u) ----------------
     One row per layout: Name [text] cols [number] rows [number] [auto icon] [default] [up] [down] [x].
     The icon is always drawn from cols x rows. Below: the cols x rows cells, each with a chart picker
     showing chart titles (no IDs). Each cols x rows combination is allowed once per page. */
  function resizeLayoutCells(ly, newCols, newRows) {
    const oldCols = ly.cols || 1, oldRows = ly.rows || 1, oldCells = ly.cells || [];
    const next = [];
    for (let r = 0; r < newRows; r++) {
      for (let c = 0; c < newCols; c++) {
        next.push(r < oldRows && c < oldCols ? (oldCells[r * oldCols + c] || "") : "");
      }
    }
    ly.cols = newCols;
    ly.rows = newRows;
    ly.cells = next;
  }

  function layoutLabel(ly, li) {
    return String(ly.name || "").trim() || ("Layout " + (li + 1));
  }

  /* [{li, text}] for layouts whose cols x rows repeats an earlier layout's */
  function layoutShapeDups() {
    const seen = {}, out = [];
    (state.page.layouts || []).forEach((ly, li) => {
      const k = (ly.cols || 1) + "x" + (ly.rows || 1);
      if (seen[k] != null) out.push({ li: li, other: seen[k], shape: (ly.cols || 1) + "×" + (ly.rows || 1) });
      else seen[k] = li;
    });
    return out;
  }

  function refreshLayoutDupState() {
    const layouts = state.page.layouts || [];
    const dups = layoutShapeDups();
    document.querySelectorAll("#peLayoutsList .pe-layout-box").forEach((box) => {
      const li = Number(box.dataset.layoutIdx);
      const d = dups.find((x) => x.li === li);
      const msg = box.querySelector(".pe-layout-dup");
      if (msg) {
        msg.hidden = !d;
        msg.textContent = d ? ("Another layout already uses " + d.shape + " (" + layoutLabel(layouts[d.other], d.other) + "). Each cols × rows is allowed once.") : "";
      }
      box.classList.toggle("pe-layout-is-dup", !!d);
    });
    const save = $("peSaveBtn");
    if (save) {
      if (dups.length) { save.disabled = true; save.title = "Two layouts use the same cols × rows"; }
      else if (save.dataset.dupBlocked) { save.disabled = false; save.title = ""; }
      save.dataset.dupBlocked = dups.length ? "1" : "";
    }
    return dups;
  }

  function layoutGridIcon(ly) {
    const c = Math.max(1, Math.min(4, ly.cols || 1)), r = Math.max(1, Math.min(4, ly.rows || 1));
    const span = document.createElement("span");
    span.className = "pe-icon-preview pe-layout-icon";
    span.dataset.cols = String(c);
    span.dataset.rows = String(r);
    span.title = c + " × " + r + " grid";
    span.innerHTML = layoutIconSvg("auto", c, r, ly.cells);
    return span;
  }

  function renderLayoutsEditor() {
    const list = $("peLayoutsList");
    if (!list) return;
    list.innerHTML = "";
    const charts = state.page.charts || [];
    const layouts = state.page.layouts || [];

    layouts.forEach((ly, li) => {
      ly.icon = "auto";                                   // t136u: icon always follows cols x rows
      const box = document.createElement("div");
      box.className = "pe-layout-box";
      box.dataset.layoutId = ly.id || "";
      box.dataset.layoutIdx = String(li);

      const top = document.createElement("div");
      top.className = "pe-layout-top pe-lay-row";

      const lNm = document.createElement("label");
      lNm.textContent = "Name";
      const inpNm = document.createElement("input");
      inpNm.type = "text";
      inpNm.className = "pe-lay-name";
      inpNm.dataset.field = "layout-name";
      inpNm.value = ly.name || "";
      inpNm.placeholder = "e.g. Side by side";
      inpNm.addEventListener("input", () => { ly.name = inpNm.value; refreshLayoutDupState(); });
      lNm.appendChild(inpNm);

      const mkNum = (field, label, val, onSet) => {
        const l = document.createElement("label");
        l.textContent = label;
        const inp = document.createElement("input");
        inp.type = "number";
        inp.min = "1"; inp.max = "4"; inp.step = "1";
        inp.inputMode = "numeric";
        inp.className = "pe-lay-num";
        inp.dataset.field = field;
        inp.value = String(val);
        inp.setAttribute("aria-label", layoutLabel(ly, li) + " " + label);
        inp.addEventListener("input", () => {
          const n = Number(inp.value);
          if (inp.value.trim() === "" || !Number.isInteger(n) || n < 1 || n > 4) return;   // wait for a valid value
          onSet(n);
        });
        inp.addEventListener("change", () => {
          const n = Math.max(1, Math.min(4, Math.round(Number(inp.value) || 1)));
          inp.value = String(n);
          onSet(n);
        });
        l.appendChild(inp);
        return l;
      };
      const applyShape = () => {
        const icon = top.querySelector(".pe-layout-icon");
        if (icon) icon.replaceWith(layoutGridIcon(ly));
        renderLayoutGrid(box, ly);
        refreshLayoutDupState();
      };
      const lCols = mkNum("layout-cols", "cols", ly.cols || 1, (n) => { if (n !== ly.cols) { resizeLayoutCells(ly, n, ly.rows || 1); applyShape(); } });
      const lRows = mkNum("layout-rows", "rows", ly.rows || 1, (n) => { if (n !== ly.rows) { resizeLayoutCells(ly, ly.cols || 1, n); applyShape(); } });

      const lDef = document.createElement("label");
      lDef.className = "pe-layout-def";
      lDef.title = "Default layout";
      const rad = document.createElement("input");
      rad.type = "radio";
      rad.name = "peDefaultLayout";
      rad.checked = state.page.default_layout === ly.id;
      rad.setAttribute("aria-label", "Default layout: " + layoutLabel(ly, li));
      rad.addEventListener("change", () => { if (rad.checked) state.page.default_layout = ly.id; });
      lDef.append(rad, document.createTextNode("default"));

      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "sm pe-x-btn pe-del-btn pe-lay-del";
      btnDel.textContent = "×";
      btnDel.title = layouts.length <= 1 ? "A dashboard needs at least one layout" : "Delete layout";
      btnDel.setAttribute("aria-label", "Delete layout " + layoutLabel(ly, li));
      btnDel.disabled = layouts.length <= 1;
      btnDel.addEventListener("click", async () => {
        if (layouts.length <= 1) return;
        if (!(await confirmDelete("layout", layoutLabel(ly, li)))) return;
        const idx = layouts.indexOf(ly);
        if (idx < 0 || layouts.length <= 1) return;
        layouts.splice(idx, 1);
        if (!layouts.some((x) => x.id === state.page.default_layout) && layouts[0]) {
          state.page.default_layout = layouts[0].id;
        }
        renderLayoutsEditor();
      });

      const sp = document.createElement("span");
      sp.className = "pe-lay-sp";
      /* t163u: drag handle at the far left of the layout row */
      const lyGrip = makeDragGrip(layoutLabel(ly, li), (e) => startListDrag(e, box, ly, {
        container: list, itemSelector: ".pe-layout-box", getArray: () => state.page.layouts,
        indexAttr: "layoutIdx", rerender: () => renderLayoutsEditor(),
      }));
      top.append(lyGrip, lNm, lCols, lRows, layoutGridIcon(ly), sp, lDef, btnDel);

      const dup = document.createElement("p");
      dup.className = "pe-layout-dup";
      dup.hidden = true;

      const grid = document.createElement("div");
      grid.className = "pe-layout-grid";
      box.append(top, dup, grid);
      list.appendChild(box);
      renderLayoutGrid(box, ly);
    });
    refreshLayoutDupState();
  }

  function renderLayoutGrid(box, ly) {
    const grid = box.querySelector(".pe-layout-grid");
    if (!grid) return;
    grid.innerHTML = "";
    const charts = state.page.charts || [];
    const cols = Math.max(1, Math.min(4, ly.cols || 1));
    const rows = Math.max(1, Math.min(4, ly.rows || 1));
    grid.style.gridTemplateColumns = "repeat(" + cols + ", minmax(0, 1fr))";
    if (!Array.isArray(ly.cells) || ly.cells.length !== cols * rows) resizeLayoutCells(ly, cols, rows);
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const idx = r * cols + c;
        const cellVal = ly.cells[idx] || "";
        const cell = document.createElement("div");
        cell.className = "pe-layout-cell" + (cellVal ? "" : " is-empty");
        cell.dataset.cellIdx = String(idx);
        const pos = document.createElement("span");
        pos.className = "pe-layout-cell-pos";
        pos.textContent = "R" + (r + 1) + "·C" + (c + 1);
        const sel = document.createElement("select");
        sel.setAttribute("aria-label", "Row " + (r + 1) + " Col " + (c + 1) + " plot");
        const optEmpty = document.createElement("option");
        optEmpty.value = "";
        optEmpty.textContent = "(empty)";
        sel.appendChild(optEmpty);
        charts.forEach((ch) => {
          const o = document.createElement("option");
          o.value = ch.id;
          o.textContent = ch.title || ch.id;
          sel.appendChild(o);
        });
        if (cellVal && !charts.some((ch) => ch.id === cellVal)) {
          const o = document.createElement("option");
          o.value = cellVal;
          o.textContent = "(missing plot)";
          sel.appendChild(o);
        }
        sel.value = cellVal;
        sel.addEventListener("change", () => {
          ly.cells[idx] = sel.value;
          cell.classList.toggle("is-empty", !sel.value);
          const icon = box.querySelector(".pe-layout-icon");
          if (icon) icon.replaceWith(layoutGridIcon(ly));
        });
        cell.append(pos, sel);
        grid.appendChild(cell);
      }
    }
  }

  /* ---------------- Display & Plot 3-state cycling button ---------------- */
  const CYCLE_STATES = [
    ["none", "None", "hidden"],
    ["always", "Always", "always shown"],
    ["toggle", "Toggle", "viewer can switch on in Additional Info"],
  ];
  function segStateOf(m, flag, ud) {
    if (m[flag]) return "always";
    return m[ud] ? "toggle" : "none";
  }
  function segApply(m, flag, ud, st) {
    m[flag] = st === "always";
    m[ud] = st === "toggle";
  }
  function cycleNextState(cur) {
    const i = CYCLE_STATES.findIndex(([k]) => k === cur);
    return CYCLE_STATES[(i + 1) % CYCLE_STATES.length][0];
  }
  function cycleButton(m, flag, ud, label, disabled, disabledReason) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.dataset.role = flag;
    btn.disabled = Boolean(disabled);
    const paint = () => {
      const cur = disabled ? "none" : segStateOf(m, flag, ud);
      const entry = CYCLE_STATES.find(([k]) => k === cur) || CYCLE_STATES[0];
      const next = CYCLE_STATES.find(([k]) => k === cycleNextState(cur)) || CYCLE_STATES[0];
      btn.dataset.state = cur;
      btn.className = "pe-cycle-btn is-" + cur;
      btn.textContent = entry[1];
      btn.setAttribute("aria-label", label + ": " + entry[1]);
      btn.title = disabled
        ? (disabledReason || (label + " disabled"))
        : (label + ": " + entry[1] + " (" + entry[2] + "). Click to switch to " + next[1] + ".");
    };
    btn.addEventListener("click", () => {
      if (disabled) return;
      const cur = segStateOf(m, flag, ud);
      segApply(m, flag, ud, cycleNextState(cur));
      paint();
    });
    paint();
    return btn;
  }

  /* t113u: default Metric ID = short field name (aht20.temp -> temp); if taken, <sensor>_<field>; then _2, _3 */
  function defaultMetricId(item, skipIdx) {
    const src = String(item.source || item.key || "");
    const dot = src.indexOf(".");
    const sensor = dot > 0 ? src.slice(0, dot) : "";
    const field = dot > 0 ? src.slice(dot + 1) : src;
    const short = sanitizeIdent(field, "metric");
    const used = new Set();
    (state.page.metrics || []).forEach((m, i) => { if (i !== skipIdx && m.key) used.add(m.key); });
    if (!used.has(short)) return short;
    const full = sensor ? sanitizeIdent(sensor + "_" + field, "metric") : short;
    if (!used.has(full)) return full;
    return uniqueMetricKey(full, skipIdx);
  }

  function uniqueMetricKey(baseKey, skipIdx) {
    const used = new Set();
    (state.page.metrics || []).forEach((m, i) => {
      if (i !== skipIdx && m.key) used.add(m.key);
    });
    if (!used.has(baseKey)) return baseKey;
    let n = 2;
    while (used.has(baseKey + "_" + n)) n++;
    return baseKey + "_" + n;
  }

  /* ---------- Unified Metric Source Modal (Sensor + Expression tabs) ---------- */
  function groupedCatalog() {
    const map = new Map();
    (state.catalog || []).forEach((item) => {
      if (!map.has(item.sensor_id)) {
        map.set(item.sensor_id, { id: item.sensor_id, name: item.sensor_name || item.sensor_id, items: [] });
      }
      map.get(item.sensor_id).items.push(item);
    });
    return [...map.values()];
  }

  function setModalTab(tab) {
    activeModalTab = tab === "expression" ? "expression" : "sensor";
    const isExpr = activeModalTab === "expression";
    if ($("peTabSensor")) {
      $("peTabSensor").classList.toggle("is-active", !isExpr);
      $("peTabSensor").setAttribute("aria-selected", !isExpr ? "true" : "false");
    }
    if ($("peTabExpr")) {
      $("peTabExpr").classList.toggle("is-active", isExpr);
      $("peTabExpr").setAttribute("aria-selected", isExpr ? "true" : "false");
    }
    if ($("pePaneSensor")) $("pePaneSensor").hidden = isExpr;
    if ($("pePaneExpr")) $("pePaneExpr").hidden = !isExpr;
  }

  function renderSensorPicker() {
    const sBox = $("pePickerSensors");
    const mBox = $("pePickerMetrics");
    const rHd = $("pePickerRightHd");
    if (!sBox || !mBox) return;
    const groups = groupedCatalog();
    if (!activeSensorId && groups.length) activeSensorId = groups[0].id;
    if (activeSensorId && !groups.some((g) => g.id === activeSensorId) && groups.length) activeSensorId = groups[0].id;

    sBox.innerHTML = "";
    groups.forEach((g) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pe-pick-sensor" + (g.id === activeSensorId ? " is-active" : "");
      b.dataset.sensorId = g.id;
      const nm = document.createElement("span");
      nm.textContent = g.name;
      const sub = document.createElement("span");
      sub.className = "pe-pick-sensor-sub";
      sub.textContent = g.id + " (" + g.items.length + ")";
      b.append(nm, sub);
      b.addEventListener("click", () => { activeSensorId = g.id; renderSensorPicker(); });
      sBox.appendChild(b);
    });

    const curGroup = groups.find((g) => g.id === activeSensorId);
    if (rHd) rHd.textContent = curGroup ? (curGroup.name + " — Metrics") : "Metrics";
    mBox.innerHTML = "";
    const curRow = state.page.metrics[activeRowIdx];
    const curSrc = curRow ? curRow.source : "";
    (curGroup ? curGroup.items : []).forEach((item) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pe-pick-metric" + (item.source === curSrc ? " is-selected" : "");
      b.dataset.metricSource = item.source;
      const pill = document.createElement("span");
      pill.className = "pe-tier-pill pe-tier-" + item.tier;
      pill.textContent = item.tier;
      const k = document.createElement("span");
      k.className = "pe-pick-metric-key";
      k.textContent = item.source;
      const lbl = document.createElement("span");
      lbl.className = "pe-pick-metric-lbl";
      lbl.textContent = item.label + (item.unit ? " (" + item.unit + ")" : "");
      b.append(pill, k, lbl);
      b.addEventListener("click", () => applySensorPick(item));
      mBox.appendChild(b);
    });
  }

  function populateExprDropdowns() {
    const sSel = $("peExprSensorSel");
    const mSel = $("peExprMetricSel");
    if (!sSel || !mSel) return;
    const groups = groupedCatalog();
    const prevS = sSel.value;
    sSel.innerHTML = "";
    groups.forEach((g) => {
      const opt = document.createElement("option");
      opt.value = g.id;
      opt.textContent = g.name + " (" + g.id + ")";
      sSel.appendChild(opt);
    });
    const dash = document.createElement("option");
    dash.value = "__dashboard__";
    dash.textContent = "This dashboard (computed)";
    sSel.appendChild(dash);
    if (prevS && (prevS === "__dashboard__" || groups.some((g) => g.id === prevS))) sSel.value = prevS;
    updateExprMetricsDropdown();
  }

  function updateExprMetricsDropdown() {
    const sSel = $("peExprSensorSel");
    const mSel = $("peExprMetricSel");
    if (!sSel || !mSel) return;
    const sid = sSel.value;
    mSel.innerHTML = "";
    if (sid === "__dashboard__") {
      const cur = activeRowIdx >= 0 && state.page.metrics[activeRowIdx] ? state.page.metrics[activeRowIdx].key : "";
      (state.page.metrics || []).forEach((m) => {
        if (m.tier !== "computed" || !m.key || m.key === cur) return;
        const opt = document.createElement("option");
        opt.value = m.key;
        opt.textContent = "[computed] " + m.key + " — " + (m.label || m.key);
        mSel.appendChild(opt);
      });
      return;
    }
    const items = (state.catalog || []).filter((c) => c.sensor_id === sid && (c.tier === "raw" || c.tier === "derived"));
    items.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c.source;
      opt.textContent = "[" + c.tier + "] " + c.source + " — " + c.label + (c.unit ? " (" + c.unit + ")" : "");
      mSel.appendChild(opt);
    });
  }

  function computeTemplate() {
    const first = state.catalog[0] ? state.catalog[0].source : "aht20.temp";
    return 'def compute(sensors):\n' +
      '    # Return a number, bool (True/False), or string\n' +
      '    return sensors["' + first + '"]\n';
  }

  function setComputeMsg(msg, cls) {
    const el = $("peComputeMsg");
    if (!el) return;
    el.textContent = msg || "";
    el.className = "pe-validate-out" + (cls ? " " + cls : "");
  }

  function insertAtCursor(textarea, snippet) {
    if (!textarea) return;
    const start = textarea.selectionStart != null ? textarea.selectionStart : textarea.value.length;
    const end = textarea.selectionEnd != null ? textarea.selectionEnd : start;
    const val = textarea.value;
    textarea.value = val.slice(0, start) + snippet + val.slice(end);
    const pos = start + snippet.length;
    textarea.selectionStart = textarea.selectionEnd = pos;
    textarea.focus();
  }

  let modalSchedMode = "on_change";
  let modalSchedTimes = [];

  function normalizeScheduleObj(raw) {
    if (!raw || typeof raw !== "object") return { mode: "on_change" };
    const mode = String(raw.mode || "on_change").trim().toLowerCase();
    if (mode === "interval") {
      const iv = parseInt(raw.interval_s, 10);
      return Number.isFinite(iv) && iv >= 10 ? { mode: "interval", interval_s: iv } : { mode: "on_change" };
    }
    if (mode === "daily" && Array.isArray(raw.times) && raw.times.length) {
      const ts = [];
      raw.times.forEach((t) => {
        const n = parseDailyTime(t);
        if (n && !ts.includes(n)) ts.push(n);
      });
      ts.sort();
      if (ts.length) return { mode: "daily", times: ts };
    }
    return { mode: "on_change" };
  }

  function parseDailyTime(str) {
    const s = String(str || "").trim();
    const m = /^(\d{1,2}):(\d{2})$/.exec(s);
    if (!m) return null;
    let hh = parseInt(m[1], 10), mn = parseInt(m[2], 10);
    if (hh === 24 && mn === 0) { hh = 0; mn = 0; }
    else if (hh < 0 || hh > 23 || mn < 0 || mn > 59) return null;
    return String(hh).padStart(2, "0") + ":" + String(mn).padStart(2, "0");
  }

  function scheduleSignature(raw) {
    const s = normalizeScheduleObj(raw);
    if (s.mode === "interval") return "interval:" + s.interval_s;
    if (s.mode === "daily") return "daily:" + s.times.join(",");
    return "on_change";
  }

  function scheduleBadgeInfo(raw) {
    const s = normalizeScheduleObj(raw);
    if (s.mode === "interval") return { text: s.interval_s + "s", title: "Scheduled every " + s.interval_s + "s (aligned wall-clock)" };
    if (s.mode === "daily") {
      const text = s.times.length === 1 ? ("Daily " + s.times[0]) : ("Daily ×" + s.times.length);
      return { text: text, title: "Daily (UTC+8): " + s.times.join(", ") };
    }
    return null;
  }

  function renderScheduleChips() {
    const box = $("peSchedDailyChips");
    if (!box) return;
    box.innerHTML = "";
    box.hidden = modalSchedMode !== "daily" || !modalSchedTimes.length;
    modalSchedTimes.forEach((t) => {
      const chip = document.createElement("span");
      chip.className = "pe-sched-chip";
      chip.textContent = t;
      const rm = document.createElement("button");
      rm.type = "button";
      rm.textContent = "×";
      rm.setAttribute("aria-label", "Remove " + t);
      rm.addEventListener("click", () => {
        modalSchedTimes = modalSchedTimes.filter((x) => x !== t);
        renderScheduleChips();
      });
      chip.appendChild(rm);
      box.appendChild(chip);
    });
  }

  function setModalSchedMode(mode) {
    modalSchedMode = (mode === "interval" || mode === "daily") ? mode : "on_change";
    const seg = $("peSchedMode");
    if (seg) {
      seg.querySelectorAll("button[data-mode]").forEach((btn) => {
        const active = btn.dataset.mode === modalSchedMode;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-checked", active ? "true" : "false");
      });
    }
    if ($("peSchedIntervalWrap")) $("peSchedIntervalWrap").hidden = modalSchedMode !== "interval";
    if ($("peSchedDailyWrap")) $("peSchedDailyWrap").hidden = modalSchedMode !== "daily";
    renderScheduleChips();
  }

  function addDailyTimeFromInput() {
    const inp = $("peSchedTimeInput");
    if (!inp) return true;
    const raw = inp.value.trim();
    if (!raw) return true;
    const norm = parseDailyTime(raw);
    if (!norm) {
      setComputeMsg("Error: invalid time '" + raw + "' (use HH:MM, e.g. 04:00 or 24:00).", "err");
      return false;
    }
    if (!modalSchedTimes.includes(norm)) {
      modalSchedTimes.push(norm);
      modalSchedTimes.sort();
    }
    inp.value = "";
    renderScheduleChips();
    return true;
  }

  function loadModalSchedule(m) {
    const s = normalizeScheduleObj(m && m.schedule);
    if ($("peSchedInterval")) $("peSchedInterval").value = s.mode === "interval" ? String(s.interval_s) : "60";
    if ($("peSchedTimeInput")) $("peSchedTimeInput").value = "";
    modalSchedTimes = s.mode === "daily" ? s.times.slice() : [];
    setModalSchedMode(s.mode);
  }

  function readModalSchedule() {
    if (modalSchedMode === "interval") {
      const raw = $("peSchedInterval") ? $("peSchedInterval").value.trim() : "";
      const iv = Number(raw);
      if (!raw || !Number.isInteger(iv) || iv < 10) {
        return { error: "Interval must be an integer >= 10 seconds." };
      }
      return { schedule: { mode: "interval", interval_s: iv } };
    }
    if (modalSchedMode === "daily") {
      if ($("peSchedTimeInput") && $("peSchedTimeInput").value.trim()) {
        if (!addDailyTimeFromInput()) return { error: "Invalid daily time (use HH:MM)." };
      }
      if (!modalSchedTimes.length) {
        return { error: "Add at least one daily time (HH:MM)." };
      }
      return { schedule: { mode: "daily", times: modalSchedTimes.slice() } };
    }
    return { schedule: { mode: "on_change" } };
  }

  function openMetricModal(rowIdx, preferredTab) {
    activeRowIdx = rowIdx;
    const m = state.page.metrics[rowIdx];
    if (!m) return;
    if (m.source && m.source.includes(".")) activeSensorId = m.source.split(".")[0];
    renderSensorPicker();
    populateExprDropdowns();
    if ($("peExprLabel")) $("peExprLabel").value = m.label || "";
    if ($("peExprUnit")) $("peExprUnit").value = m.unit || "";
    if ($("peComputeCode")) $("peComputeCode").value = m.expr ? m.expr : computeTemplate();
    loadModalSchedule(m);
    setComputeMsg("", "");
    clearCodeError();
    const tab = preferredTab || (m.tier === "computed" ? "expression" : "sensor");
    setModalTab(tab);
    if ($("peMetricModal")) $("peMetricModal").hidden = false;
  }

  function closeMetricModal() {
    if ($("peMetricModal")) $("peMetricModal").hidden = true;
    activeRowIdx = -1;
  }

  function applySensorPick(item) {
    const m = state.page.metrics[activeRowIdx];
    if (!m) return;
    const wasEmpty = !m.source && !m.expr;
    const oldKey = m.key;
    m.source = item.source;
    m.expr = "";
    delete m.schedule;
    m.tier = item.tier;
    m.key = defaultMetricId(item, activeRowIdx);
    m.label = item.label || item.key;
    m.unit = item.unit || "";
    m.digits = item.digits != null ? item.digits : 1;
    m.type = item.type || "number";
    if (wasEmpty && item.color) m.color = item.color;
    syncUnitType(m);
    if (isNonPlotMetric(m)) { m.plot = false; m.user_decided_plot = false; }
    if (oldKey && oldKey !== m.key) renameMetricInCharts(oldKey, m.key);
    closeMetricModal();
    renderMetricsTable();
    renderChartsEditor();
  }

  function renameMetricInCharts(oldKey, newKey) {
    (state.page.charts || []).forEach((ch) => {
      if (window.RoomChartTypesEditor) window.RoomChartTypesEditor.rename(ch, oldKey, newKey);
      (ch.axes || []).forEach((ax) => {
        ax.metrics = (ax.metrics || []).map((k) => (k === oldKey ? newKey : k));
      });
    });
    // t171u: rewrite references to the renamed computed metric in formulas on this dashboard
    const esc = oldKey.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const reSub = new RegExp("sensors\\s*\\[\\s*(['\"])" + esc + "\\1\\s*\\]", "g");
    const reHelp = new RegExp("\\b(last_trigger|sec_last|sec_since|n_triggers_since|first_trigger_since|history)\\s*\\(\\s*(['\"])" + esc + "\\2", "g");
    (state.page.metrics || []).forEach((mm) => {
      if (mm.tier !== "computed" || !mm.expr) return;
      let e = String(mm.expr);
      e = e.replace(reSub, (all, q) => "sensors[" + q + newKey + q + "]");
      e = e.replace(reHelp, (all, fn, q) => fn + "(" + q + newKey + q);
      mm.expr = e;
    });
  }

  function formatReturnValue(data) {
    if (data && data.formatted_result !== undefined) return String(data.formatted_result);
    const v = data ? data.sample_result : null;
    if (v === true) return "True";
    if (v === false) return "False";
    if (v === null || v === undefined) return "None";
    return String(v);
  }

  async function validateComputeCode(code) {
    const ckeys = (state.page.metrics || []).filter((m) => m.tier === "computed" && m.key).map((m) => m.key);
    const r = await roomFetch("/hub/pages/validate-compute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code, computed_keys: ckeys, page_id: (state.page && state.page.id) || "" }),
    });
    const j = await r.json();
    return { ok: r.ok && j.ok, data: j };
  }

  /* ---------------- Section 2: Metrics Table (NO Chart column!) ---------------- */
  function renderMetricsTable() {
    renderMountedKeys();
    const body = $("peMetricsBody");
    if (!body) return;
    body.innerHTML = "";

    state.page.metrics.forEach((m, idx) => {
      syncUnitType(m);
      const tr = document.createElement("tr");
      tr.dataset.metricKey = m.key || "";
      tr.dataset.metricTier = m.tier || "editing";
      tr.dataset.metricIdx = String(idx);

      /* t162u: drag handle (far left) to reorder metrics */
      const tdGrip = document.createElement("td");
      tdGrip.className = "pe-grip-col";
      tdGrip.appendChild(makeDragGrip(m.key || "metric", (e) => startMetricDrag(e, tr, m)));

      // Key
      const tdKey = document.createElement("td");
      const inpKey = document.createElement("input");
      inpKey.type = "text";
      inpKey.value = m.key || "";
      inpKey.placeholder = "metric_id";
      inpKey.title = "Metric ID: letters, digits and _ only; cannot start with a digit";
      inpKey.addEventListener("change", () => {
        const oldK = m.key;
        m.key = inpKey.value.trim();
        tr.dataset.metricKey = m.key;
        if (oldK && m.key && oldK !== m.key) renameMetricInCharts(oldK, m.key);
        renderMountedKeys();
        renderChartsEditor();
      });
      tdKey.appendChild(inpKey);

      // Tier
      const tdTier = document.createElement("td");
      const spTier = document.createElement("span");
      spTier.className = "pe-tier-pill pe-tier-" + (m.tier || "editing");
      spTier.textContent = m.tier || "editing";
      tdTier.appendChild(spTier);

      // Source / Expression
      const tdSrc = document.createElement("td");
      const btnSrc = document.createElement("button");
      btnSrc.type = "button";
      btnSrc.dataset.role = "edit-metric";
      if (m.tier === "computed") {
        const hasExpr = Boolean((m.expr || "").trim());
        btnSrc.className = "pe-src-btn pe-expr-btn" + (hasExpr ? "" : " is-empty");
        btnSrc.textContent = hasExpr ? "Expression" : "Configure…";
        btnSrc.title = "Click to edit computed expression or switch to sensor metric";
      } else if (m.tier === "editing") {
        btnSrc.className = "pe-src-btn is-empty";
        btnSrc.textContent = "Select source…";
        btnSrc.title = "Click to choose a sensor metric or write a Python expression";
      } else {
        const hasSrc = Boolean((m.source || "").trim());
        btnSrc.className = "pe-src-btn" + (hasSrc ? "" : " is-empty");
        btnSrc.textContent = hasSrc ? m.source : "Select source…";
        btnSrc.title = hasSrc ? ("Sensor metric: " + m.source + " (click to change)") : "Click to choose a sensor metric";
      }
      btnSrc.addEventListener("click", () => openMetricModal(idx));
      tdSrc.appendChild(btnSrc);
      if (m.tier === "computed") {
        const badge = scheduleBadgeInfo(m.schedule);
        if (badge) {
          const spSch = document.createElement("span");
          spSch.className = "pe-sched-badge";
          spSch.textContent = badge.text;
          spSch.title = badge.title;
          tdSrc.appendChild(spSch);
        }
      }

      // Label & Unit (live-syncs to Charts Section 3!)
      const tdLbl = document.createElement("td");
      const lblWrap = document.createElement("div");
      lblWrap.className = "pe-lu";
      const inpLbl = document.createElement("input");
      inpLbl.type = "text";
      inpLbl.value = m.label || "";
      inpLbl.placeholder = "Label";
      inpLbl.addEventListener("input", () => { m.label = inpLbl.value; renderChartsEditor(); });
      const inpUnit = document.createElement("input");
      inpUnit.type = "text";
      inpUnit.setAttribute("list", "peUnitSuggestions");
      inpUnit.value = m.unit || "";
      inpUnit.placeholder = "Unit";
      inpUnit.className = "pe-unit-inp";
      inpUnit.style.width = "80px";
      inpUnit.style.minWidth = "76px";
      inpUnit.addEventListener("change", () => {
        const wasNonPlot = isNonPlotMetric(m);
        m.unit = inpUnit.value.trim();
        syncUnitType(m);
        if (wasNonPlot !== isNonPlotMetric(m)) renderMetricsTable();
        renderChartsEditor();
      });
      inpUnit.addEventListener("input", () => { m.unit = inpUnit.value; renderChartsEditor(); });
      lblWrap.append(inpLbl, inpUnit);
      tdLbl.appendChild(lblWrap);

      // Color
      const tdCol = document.createElement("td");
      const inpCol = document.createElement("input");
      inpCol.type = "color";
      inpCol.value = /^#[0-9a-fA-F]{6}$/.test(m.color || "") ? m.color : "#0e7490";
      inpCol.addEventListener("input", () => { m.color = inpCol.value; renderChartsEditor(); });
      tdCol.className = "pe-center pe-col-color";
      tdCol.appendChild(inpCol);

      // Display & Plot cycling buttons
      const nonPlot = isNonPlotMetric(m);
      const nonPlotReason = m.type === "bool" || String(m.unit || "").toLowerCase() === "bool"
        ? "Plot disabled for bool metrics (use Highlight rules on the dashboard)"
        : "Plot disabled for text metrics";
      const tdDisp = document.createElement("td");
      tdDisp.className = "pe-center";
      tdDisp.appendChild(cycleButton(m, "display", "user_decided_display", "Display", false));

      const tdPlot = document.createElement("td");
      tdPlot.className = "pe-center";
      tdPlot.appendChild(cycleButton(m, "plot", "user_decided_plot", "Plot", nonPlot, nonPlotReason));

      // Remove
      const tdDel = document.createElement("td");
      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "sm pe-x-btn pe-del-btn";
      btnDel.textContent = "×";
      btnDel.title = "Remove metric";
      btnDel.setAttribute("aria-label", "Remove metric");
      btnDel.addEventListener("click", async () => {
        const removedKey = m.key;
        if (removedKey) {
          // t171u: warn when other computed metrics on this dashboard reference the metric being removed
          const esc = removedKey.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          const reUse = new RegExp("sensors\\s*\\[\\s*['\"]" + esc + "['\"]|\\b(last_trigger|sec_last|sec_since|n_triggers_since|first_trigger_since|history)\\s*\\(\\s*['\"]" + esc + "['\"]");
          const users = (state.page.metrics || []).filter((mm) => mm !== m && mm.tier === "computed" && reUse.test(String(mm.expr || ""))).map((mm) => mm.key);
          if (users.length && !window.confirm("Metric \"" + removedKey + "\" is used by: " + users.join(", ") + ". Remove it anyway?")) return;
        }
        if (!(await confirmDelete("metric", removedKey || m.label || "(new metric)"))) return;
        const idx2 = state.page.metrics.indexOf(m);
        if (idx2 < 0) return;
        state.page.metrics.splice(idx2, 1);
        if (removedKey) {
          (state.page.charts || []).forEach((ch) => {
            if (window.RoomChartTypesEditor) window.RoomChartTypesEditor.forget(ch, removedKey);
            (ch.axes || []).forEach((ax) => {
              ax.metrics = (ax.metrics || []).filter((k) => k !== removedKey);
            });
          });
        }
        renderMetricsTable();
        renderChartsEditor();
      });
      tdDel.appendChild(btnDel);

      tr.append(tdGrip, tdKey, tdTier, tdSrc, tdLbl, tdCol, tdDisp, tdPlot, tdDel);
      body.appendChild(tr);
    });
  }

  /* t162u: pointer-based row reorder (mouse, pen and touch). The drop position is shown as a line
     above/below the hovered row; on release the metrics array is reordered and the table re-rendered.
     The new order is part of the form state, so it marks the form dirty like any other edit. */
  /* t162u/t163u: pointer-based list reorder (mouse, pen and touch), shared by the Metrics, Plots and
     Layouts lists. The drop position is shown as a line above/below the hovered item; on release the
     backing array is reordered and the list re-rendered. The order is part of the form state, so it
     marks the form dirty like any other edit. */
  function makeDragGrip(label, onDown) {
    const grip = document.createElement("span");
    grip.className = "pe-grip";
    grip.title = "Drag to reorder";
    grip.setAttribute("role", "button");
    grip.setAttribute("aria-label", "Drag to reorder " + label);
    grip.innerHTML = "<i></i><i></i><i></i><i></i><i></i><i></i>";
    grip.addEventListener("pointerdown", onDown);
    grip.addEventListener("click", (e) => e.stopPropagation());
    return grip;
  }

  function startListDrag(e, itemEl, item, cfg) {
    /* cfg: { container: Element, itemSelector, getArray: () => array, indexAttr, rerender } */
    if (e.button != null && e.button !== 0) return;
    const body = cfg.container;
    const arr0 = cfg.getArray();
    if (!body || !Array.isArray(arr0) || arr0.length < 2) return;
    e.preventDefault();
    const grip = e.currentTarget;
    try { grip.setPointerCapture(e.pointerId); } catch (_) {}
    const pid = e.pointerId;
    let target = null;   // { row, before }
    itemEl.classList.add("pe-dragging");
    document.body.classList.add("pe-reordering");

    const items = () => [...body.querySelectorAll(cfg.itemSelector)];
    const clearMarks = () => items().forEach((r) => r.classList.remove("pe-drop-before", "pe-drop-after"));
    const onMove = (ev) => {
      if (ev.pointerId !== pid) return;
      ev.preventDefault();
      const rows = items();
      if (!rows.length) return;
      let row = null, before = true;
      for (const r of rows) {
        const bb = r.getBoundingClientRect();
        if (ev.clientY < bb.top + bb.height / 2) { row = r; before = true; break; }
        row = r; before = false;
      }
      clearMarks();
      target = { row, before };
      if (row) row.classList.add(before ? "pe-drop-before" : "pe-drop-after");
      if (ev.clientY < 40) window.scrollBy(0, -12);
      else if (ev.clientY > window.innerHeight - 40) window.scrollBy(0, 12);
    };
    const finish = (ev, apply) => {
      if (ev && ev.pointerId !== pid) return;
      grip.removeEventListener("pointermove", onMove);
      grip.removeEventListener("pointerup", onUp);
      grip.removeEventListener("pointercancel", onCancel);
      try { grip.releasePointerCapture(pid); } catch (_) {}
      clearMarks();
      itemEl.classList.remove("pe-dragging");
      document.body.classList.remove("pe-reordering");
      if (!apply || !target || !target.row) return;
      const ms = cfg.getArray();
      const from = ms.indexOf(item);
      const toItem = ms[Number(target.row.dataset[cfg.indexAttr])];
      if (from < 0 || !toItem || toItem === item) return;
      ms.splice(from, 1);
      let to = ms.indexOf(toItem);
      if (to < 0) { ms.splice(from, 0, item); return; }
      if (!target.before) to += 1;
      ms.splice(to, 0, item);
      if (to !== from) cfg.rerender();
    };
    const onUp = (ev) => finish(ev, true);
    const onCancel = (ev) => finish(ev, false);
    grip.addEventListener("pointermove", onMove);
    grip.addEventListener("pointerup", onUp);
    grip.addEventListener("pointercancel", onCancel);
  }

  function startMetricDrag(e, tr, m) {
    startListDrag(e, tr, m, {
      container: $("peMetricsBody"), itemSelector: "tr", getArray: () => state.page.metrics,
      indexAttr: "metricIdx", rerender: () => renderMetricsTable(),
    });
  }

  function pageId() { return PAGE_ID || (state.page && state.page.id) || ""; }

  function renderMountedKeys() {
    const box = $("peMountedKeys");
    if (!box) return;
    box.innerHTML = "";
    const ms = (state.page.metrics || []).filter((m) => m.key && m.tier !== "editing");
    if (!ms.length) { box.textContent = "(no metrics mounted yet)"; return; }
    ms.forEach((m) => {
      const c = document.createElement("code");
      c.textContent = m.key;
      c.title = m.tier + (m.source ? " " + m.source : (m.expr ? " (computed)" : "")) + (m.type === "text" || m.type === "bool" ? " (" + m.type + ")" : "");
      box.appendChild(c);
      box.appendChild(document.createTextNode(" "));
    });
  }

  function detMsg(t, cls) {
    const el = $("peDetMsg");
    if (!el) return;
    el.textContent = t || "";
    el.className = "pe-status" + (cls ? " " + cls : "");
  }

  async function loadPageDetectors() {
    if (state.isNew || !pageId()) { state.detectors = []; renderDetectorsList(); return; }
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(pageId()) + "/detectors", { cache: "no-store" });
      const j = await r.json();
      if (r.ok && j.ok) {
        state.detectors = j.detectors || [];
        state.page.detectors = j.enabled || [];
      }
    } catch (_) {}
    renderDetectorsList();
  }

  function renderDetectorsList() {
    renderMountedKeys();
    const box = $("peDetectorsList");
    if (!box) return;
    box.innerHTML = "";
    if (state.isNew) {
      box.textContent = "Save the dashboard first, then upload detectors for it.";
      if ($("peDetUpload")) $("peDetUpload").hidden = true;
      return;
    }
    if ($("peDetUpload")) $("peDetUpload").hidden = false;
    if (!state.detectors.length) box.textContent = "No detectors for this dashboard yet.";
    state.detectors.forEach((d) => {
      const row = document.createElement("div");
      row.className = "pe-det-row";
      row.dataset.detector = d.id;
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.dataset.role = "detector-enabled";
      cb.checked = (state.page.detectors || []).includes(d.id);
      cb.title = "Enable on this dashboard";
      cb.addEventListener("change", async () => {
        try {
          const r = await roomFetch("/hub/pages/" + encodeURIComponent(pageId()) + "/detectors/" + encodeURIComponent(d.id), {
            method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: cb.checked }),
          });
          const j = await r.json();
          if (r.ok && j.ok) { state.page.detectors = j.enabled || []; detMsg((cb.checked ? "Enabled " : "Disabled ") + d.id, "ok"); }
          else { cb.checked = !cb.checked; detMsg("Error: " + (j.error || "failed"), "err"); }
        } catch (e) { cb.checked = !cb.checked; detMsg("Error: " + e.message, "err"); }
      });
      const txt = document.createElement("div");
      const nm = document.createElement("strong");
      nm.textContent = d.name + " (" + d.filename + ")";
      if (d.builtin) {
        const bd = document.createElement("span");
        bd.className = "pe-det-badge";
        bd.textContent = "built-in";
        nm.appendChild(bd);
      }
      const desc = document.createElement("div");
      desc.className = "pe-det-desc";
      desc.textContent = (d.description || "Custom Python detector") +
        ((d.required_metrics || []).length ? " | uses: " + d.required_metrics.join(", ") : "") +
        (d.valid === false ? " | error: " + d.error : "");
      txt.append(nm, desc);
      const acts = document.createElement("div");
      acts.className = "pe-det-actions";
      if (!d.builtin) {
        const del = document.createElement("button");
        del.type = "button";
        del.className = "sm pe-del-btn";
        del.textContent = "Delete";
        del.addEventListener("click", async () => {
          if (!(await confirmDelete("detector", d.id))) return;
          const r = await roomFetch("/hub/pages/" + encodeURIComponent(pageId()) + "/detectors/" + encodeURIComponent(d.id), { method: "DELETE" });
          if (r.ok) { detMsg("Deleted " + d.id, "ok"); loadPageDetectors(); }
        });
        acts.appendChild(del);
      }
      row.append(cb, txt, acts);
      box.appendChild(row);
    });
  }

  function detectorTemplate() {
    const keys = (state.page.metrics || []).filter((m) => !isNonPlotMetric(m) && m.key).map((m) => m.key);
    const k0 = keys[0] || "metric_key";
    return 'META = {\n    "name": "My detector",\n    "description": "Describe what this detector finds",\n    "required_metrics": ["' + k0 + '"],\n}\n\n\n' +
      'def detect(data, params=None):\n' +
      '    pts = data.get("series", {}).get("' + k0 + '", [])\n' +
      '    return {"intervals": [], "summary": "%d points checked" % len(pts)}\n';
  }

  function wireDetectorUpload() {
    const fileInp = $("peDetFile");
    if (fileInp) {
      fileInp.addEventListener("change", () => {
        const f = fileInp.files && fileInp.files[0];
        if (!f) return;
        if ($("peDetId") && !$("peDetId").value) $("peDetId").value = f.name.replace(/\.py$/i, "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_");
        const reader = new FileReader();
        reader.onload = () => { if ($("peDetCode")) $("peDetCode").value = String(reader.result || ""); };
        reader.readAsText(f);
      });
    }
    if ($("peDetTemplateBtn")) $("peDetTemplateBtn").addEventListener("click", () => { if ($("peDetCode")) $("peDetCode").value = detectorTemplate(); });
    if ($("peDetTestBtn")) $("peDetTestBtn").addEventListener("click", async () => {
      const code = ($("peDetCode") && $("peDetCode").value) || "";
      if (!code.trim()) { detMsg("Choose a .py file or paste code first.", "err"); return; }
      detMsg("Testing...", "");
      try {
        const to = Math.floor(Date.now() / 1000);
        const r = await roomFetch("/hub/pages/" + encodeURIComponent(pageId()) + "/detectors/preview", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: code, from: to - 86400, to: to }),
        });
        const j = await r.json();
        detMsg(r.ok && j.ok ? ("Valid. Result on last 24 h: " + j.summary) : ("Invalid: " + (j.error || "failed") + (j.lineno ? " (line " + j.lineno + ")" : "")), r.ok && j.ok ? "ok" : "err");
      } catch (e) { detMsg("Error: " + e.message, "err"); }
    });
    if ($("peDetUploadBtn")) $("peDetUploadBtn").addEventListener("click", async () => {
      const code = ($("peDetCode") && $("peDetCode").value) || "";
      const did = (($("peDetId") && $("peDetId").value) || "").trim();
      const fname = (fileInp && fileInp.files && fileInp.files[0]) ? fileInp.files[0].name : (did ? did + ".py" : "");
      if (!code.trim()) { detMsg("Choose a .py file or paste code first.", "err"); return; }
      detMsg("Uploading...", "");
      try {
        const r = await roomFetch("/hub/pages/" + encodeURIComponent(pageId()) + "/detectors", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: did || undefined, filename: fname || undefined, code: code, enable: $("peDetEnable") ? $("peDetEnable").checked : true }),
        });
        const j = await r.json();
        if (!r.ok || !j.ok) { detMsg("Upload failed: " + (j.error || "invalid code") + (j.lineno ? " (line " + j.lineno + ")" : ""), "err"); return; }
        detMsg("Uploaded " + j.detector.filename + " to this dashboard.", "ok");
        loadPageDetectors();
      } catch (e) { detMsg("Error: " + e.message, "err"); }
    });
  }

  function migrateLocalStorage(oldId, newId) {
    if (!oldId || !newId || oldId === newId || typeof localStorage === "undefined") return;
    try {
      const prefixes = ["highlights_v1_", "filters_v1_", "roomPagePrefs_v1_", "page_prefs_"];
      const toMove = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (!k) continue;
        for (const pref of prefixes) {
          if (k === pref + oldId || k.startsWith(pref + oldId + "_")) {
            toMove.push([k, pref + newId + k.slice((pref + oldId).length)]);
            break;
          }
        }
      }
      toMove.forEach(([oldK, newK]) => {
        const v = localStorage.getItem(oldK);
        if (v !== null && localStorage.getItem(newK) === null) localStorage.setItem(newK, v);
        localStorage.removeItem(oldK);
      });
    } catch (_) {}
  }


  /* ---------------- t146u: Cancel + unsaved-changes guard ---------------- */
  let PE_SNAP = null;
  let peLeaveResolve = null;
  let peLeaveOk = false;
  function peFormState() {
    const p = JSON.parse(JSON.stringify(state.page || {}));
    if ($("peId")) p.id = $("peId").value.trim().toLowerCase();
    if ($("peTitle")) p.title = $("peTitle").value.trim();
    if ($("peDesc")) p.description = $("peDesc").value.trim();
    return JSON.stringify({ isNew: !!state.isNew, page: p });
  }
  function peTakeSnapshot() { try { PE_SNAP = peFormState(); } catch (_) { PE_SNAP = null; } }
  function peIsDirty() { if (PE_SNAP == null) return false; try { return peFormState() !== PE_SNAP; } catch (_) { return false; } }
  async function cancelChanges() {
    if (state.isNew) { await openPage(null, false, true); setStatus("Changes discarded.", ""); return; }
    await openPage(PAGE_ID || (state.page && state.page.id), false);
    setStatus("Changes discarded.", "");
  }
  function peConfirmLeave() {
    if (!peIsDirty()) return Promise.resolve(true);
    const m = $("peLeaveModal");
    if (!m) return Promise.resolve(typeof confirm === "function" ? confirm("This page has unsaved changes. Leave and discard them?") : true);
    m.hidden = false;
    if ($("peLeaveStay")) $("peLeaveStay").focus();
    return new Promise((res) => { peLeaveResolve = res; });
  }
  function peCloseLeave(v) {
    const m = $("peLeaveModal"); if (m) m.hidden = true;
    const r = peLeaveResolve; peLeaveResolve = null;
    if (v) peLeaveOk = true;
    if (r) r(v);
  }
  function wireLeaveGuard() {
    if ($("peLeaveStay")) $("peLeaveStay").addEventListener("click", () => peCloseLeave(false));
    if ($("peLeaveDiscard")) $("peLeaveDiscard").addEventListener("click", () => peCloseLeave(true));
    if ($("peLeaveModal")) $("peLeaveModal").addEventListener("click", (e) => { if (e.target === $("peLeaveModal")) peCloseLeave(false); });
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && (e.key === "s" || e.key === "S")) {
        e.preventDefault();
        const btn = $("peSaveBtn");
        if (btn && !btn.disabled) savePage();
        return;
      }
      if (e.key === "Escape") {
        if (peLeaveResolve) { peCloseLeave(false); return; }
        if (confirmResolve) { closeConfirm(false); return; }
        const mm = $("peMetricModal");
        if (mm && !mm.hidden) { closeMetricModal(); return; }
        const am = $("peAxisModal");
        if (am && !am.hidden) { closeAxisModal(); return; }
      }
    });
    document.addEventListener("click", async (e) => {
      const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
      if (!a || a.target === "_blank" || peLeaveOk) return;
      const href = a.getAttribute("href");
      if (!href || href.charAt(0) === "#") return;
      if (!peIsDirty()) return;
      e.preventDefault();
      if (await peConfirmLeave()) location.href = a.href;
    }, true);
    window.addEventListener("beforeunload", (e) => { if (peIsDirty() && !peLeaveOk) { e.preventDefault(); e.returnValue = ""; } });
  }

  /* t150u: muted info line under the title: page id · N metrics · M plots · status pill */
  function peFillHeadSub() {
    const sub = $("peHeadSub");
    if (!sub) return;
    const p = state.page || {};
    const mc = (p.metrics || []).length, cc = (p.charts || []).length;
    sub.textContent = "";
    const parts = [];
    if (!state.isNew && p.id) parts.push(p.id);
    parts.push(mc + " metric" + (mc === 1 ? "" : "s"));
    parts.push(cc + " plot" + (cc === 1 ? "" : "s"));
    sub.appendChild(document.createTextNode(parts.join(" · ")));
    if (!state.isNew) {
      const st = pageStatusOf(p);
      sub.appendChild(document.createTextNode(" · "));
      const pill = document.createElement("span");
      pill.className = "hm-badge " + st.cls;
      pill.textContent = st.text;
      sub.appendChild(pill);
    }
  }

  function fillForm() {
    const p = state.page;
    if ($("peHeading")) $("peHeading").textContent = state.isNew ? "New dashboard" : (p.title || p.id || "Edit dashboard");
    peFillHeadSub();
    if ($("peId")) { $("peId").value = p.id || ""; $("peId").disabled = false; $("peId").readOnly = false; }
    if ($("peTitle")) $("peTitle").value = p.title || "";
    if ($("peDesc")) $("peDesc").value = p.description || "";
    loadSensorDeps();
    if ($("peViewLink")) {
      $("peViewLink").href = "page.html?id=" + encodeURIComponent(p.id || "");
      $("peViewLink").hidden = state.isNew;
    }
    if ($("peDeleteBtn")) $("peDeleteBtn").hidden = state.isNew;
    peTakeSnapshot();
    // t155u: remember the saved computed formulas so savePage can tell which ones changed
    _savedComputedExprs = snapshotComputedExprs(p);

    if (!Array.isArray(p.layouts) || !p.layouts.length) {
      const cid0 = p.charts && p.charts[0] ? p.charts[0].id : "";
      p.layouts = [{ id: "single", name: "Single", icon: "single", cols: 1, rows: 1, cells: [cid0] }];
      p.default_layout = "single";
    }
    if (!p.default_layout && p.layouts[0]) p.default_layout = p.layouts[0].id;

    renderMetricsTable();
    renderChartsEditor();
    renderLayoutsEditor();
    renderDetectorsList();
  }

  function collectForm() {
    const p = state.page;
    p.id = ($("peId") ? $("peId").value : p.id).trim().toLowerCase();
    p.title = ($("peTitle") ? $("peTitle").value : p.title).trim();
    p.icon = p.icon || "📊";
    p.description = ($("peDesc") ? $("peDesc").value : p.description).trim();
    const navIn = p.nav && typeof p.nav === "object" ? p.nav : {};
    p.nav = {
      visible: navIn.visible !== false,
      order: navIn.order != null && Number.isFinite(Number(navIn.order)) ? Number(navIn.order) : (state.isNew ? 50 : 10),
    };
    (p.metrics || []).forEach((m) => {
      m.unit = String(m.unit || "").trim();
      syncUnitType(m);
      if (m.display) m.user_decided_display = false;
      if (m.plot) m.user_decided_plot = false;
      m.display = Boolean(m.display); m.plot = Boolean(m.plot);
      m.user_decided_display = Boolean(m.user_decided_display); m.user_decided_plot = Boolean(m.user_decided_plot);
    });
    return p;
  }

  let _savedComputedExprs = {};
  function snapshotComputedExprs(pg) {
    const out = {};
    ((pg && pg.metrics) || []).forEach((m) => { if (m.tier === "computed") out[m.key] = String(m.expr || "").trim() + "\n" + scheduleSignature(m.schedule); });
    return out;
  }

  async function savePage() {
    const prevComp = Object.assign({}, _savedComputedExprs);
    const p = collectForm();
    const chk = validateEditorForm(p);
    if (chk.errs.length) {
      setStatus(chk.errs.join(" "), "err");
      focusFirstError(chk.marked);
      return;
    }
    setStatus("Saving…", "");
    const targetId = state.isNew ? "" : (PAGE_ID || p.id);
    const url = state.isNew ? "/hub/pages" : ("/hub/pages/" + encodeURIComponent(targetId));
    const method = state.isNew ? "POST" : "PUT";
    try {
      const r = await roomFetch(url, {
        method: method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(p),
      });
      const j = await r.json();
      if (!r.ok || !j.ok) {
        setStatus("Error: " + (j.error || "Save failed"), "err");
        if (window.RoomIoTDom && window.RoomIoTDom.toast) window.RoomIoTDom.toast("Save failed: " + (j.error || "error"), "err");
        focusFirstError(highlightServerError(j.error || ""));
        return;
      }
      const oldId = j.renamed_from || (state.isNew ? "" : PAGE_ID);
      state.isNew = false;
      state.page = j.page;
      PAGE_ID = j.page.id;
      if (oldId && oldId !== PAGE_ID) migrateLocalStorage(oldId, PAGE_ID);
      if (typeof history !== "undefined" && history.replaceState) {
        history.replaceState(null, "", "page-editor.html?id=" + encodeURIComponent(PAGE_ID));
      }
      fillForm();
      if (oldId && oldId !== PAGE_ID) loadPageDetectors();
      refreshPageList();
      const _okMsg = oldId && oldId !== PAGE_ID
        ? ('Saved and renamed dashboard "' + oldId + '" → "' + PAGE_ID + '"!')
        : ('Saved dashboard "' + j.page.title + '"!');
      setStatus(_okMsg, "ok");
      if (window.RoomIoTDom && window.RoomIoTDom.toast) window.RoomIoTDom.toast(_okMsg, "ok");
      // t155u: changedComp was referenced but never defined (ReferenceError after every successful save)
      const savedComp = snapshotComputedExprs(j.page);
      const changedComp = ((j.page && j.page.metrics) || []).filter((m) =>
        m.tier === "computed" && (!(m.key in prevComp) || prevComp[m.key] !== savedComp[m.key]));
      _savedComputedExprs = savedComp;
      if (changedComp.length && window.RoomRecompute) {
        window.RoomRecompute.confirm({
          kind: "computed",
          targetId: j.page.id,
          keys: changedComp.map((m) => m.key),
          labels: changedComp.map((m) => m.label || m.key),
          onStatus: (msg, cls) => setStatus(msg, cls === "err" ? "err" : cls === "ok" ? "ok" : ""),
        });
      }
    } catch (e) {
      setStatus("Error: " + e.message, "err");
    }
  }

  async function deletePage() {
    if (state.isNew || !pageId()) return;
    if (!(await confirmDelete("dashboard", state.page.title || state.page.id || ""))) return;
    try {
      const r = await roomFetch("/hub/pages/" + encodeURIComponent(pageId()), { method: "DELETE" });
      const j = await r.json();
      if (!r.ok || !j.ok) { setStatus("Error: " + (j.error || "Delete failed"), "err"); return; }
      // t116u: stay in Manage pages and select the first remaining page
      await refreshPageList();
      const first = PAGE_LIST[0];
      if (first) await openPage(first.id, true); else await openPage(null, true, true);
      setStatus("Deleted dashboard.", "ok");
    } catch (e) {
      setStatus("Error: " + e.message, "err");
    }
  }

  function wireErrorClearing() {
    const main = document.querySelector(".pe-main");
    if (main) {
      const clearOne = (ev) => {
        const t = ev.target;
        if (t && t.classList && t.classList.contains("pe-err-field")) t.classList.remove("pe-err-field");
        const tr = t && t.closest ? t.closest("tr.pe-err-field,.pe-chart-box.pe-err-field,.pe-axis-box.pe-err-field") : null;
        if (tr && ev.type === "input") tr.classList.remove("pe-err-field");
      };
      main.addEventListener("input", clearOne);
      main.addEventListener("change", clearOne);
    }
    const ta = $("peComputeCode");
    if (ta) {
      ta.addEventListener("input", clearCodeError);
      ta.addEventListener("scroll", positionCodeLineHighlight);
    }
  }


  /* ---------------- t115u: delete confirmation, axis ticks modal, add-metric popover ---------------- */
  const GEAR_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M19.43 12.98c.04-.32.07-.65.07-.98s-.02-.66-.07-.98l2.11-1.65a.5.5 0 0 0 .12-.64l-2-3.46a.5.5 0 0 0-.61-.22l-2.49 1a7.3 7.3 0 0 0-1.69-.98l-.38-2.65A.49.49 0 0 0 14 2h-4a.49.49 0 0 0-.49.42l-.38 2.65c-.61.25-1.17.59-1.69.98l-2.49-1a.49.49 0 0 0-.61.22l-2 3.46a.5.5 0 0 0 .12.64l2.11 1.65c-.04.32-.07.65-.07.98s.02.66.07.98l-2.11 1.65a.5.5 0 0 0-.12.64l2 3.46c.14.24.42.33.61.22l2.49-1c.52.4 1.08.73 1.69.98l.38 2.65c.03.24.24.42.49.42h4c.25 0 .46-.18.49-.42l.38-2.65c.61-.25 1.17-.59 1.69-.98l2.49 1c.23.09.49 0 .61-.22l2-3.46a.5.5 0 0 0-.12-.64l-2.11-1.65zM12 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7z"/></svg>';
  const AXIS_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

  let confirmResolve = null;
  function closeConfirm(result) {
    const modal = $("peConfirmModal");
    if (modal) modal.hidden = true;
    const r = confirmResolve;
    confirmResolve = null;
    if (r) r(Boolean(result));
  }
  /* In-page confirmation before deleting a metric / chart / axis / layout (also detector / page). */
  function confirmDelete(kind, name) {
    const modal = $("peConfirmModal");
    if (!modal) return Promise.resolve(typeof confirm === "function" ? confirm("Delete " + kind + " " + name + "?") : true);
    if (confirmResolve) closeConfirm(false);
    const title = $("peConfirmTitle");
    const msg = $("peConfirmMsg");
    if (title) title.textContent = "Delete " + kind + "?";
    if (msg) {
      msg.textContent = "";
      msg.appendChild(document.createTextNode("Are you sure you want to delete the " + kind + " "));
      const code = document.createElement("code");
      code.textContent = String(name || "");
      msg.appendChild(code);
      msg.appendChild(document.createTextNode("?" + (kind === "metric" ? " It will also be removed from every plot axis." : "")));
    }
    modal.dataset.kind = kind;
    modal.hidden = false;
    const ok = $("peConfirmOk");
    if (ok) setTimeout(() => { try { ok.focus(); } catch (_) {} }, 0);
    return new Promise((resolve) => { confirmResolve = resolve; });
  }

  let axisModalTarget = null;
  function axisModalAxis() {
    if (!axisModalTarget) return null;
    const ch = (state.page.charts || [])[axisModalTarget.ci];
    return ch ? (ch.axes || [])[axisModalTarget.ai] || null : null;
  }
  function syncAxisModal() {
    const ax = axisModalAxis();
    if (!ax) return;
    document.querySelectorAll("#peAxisModal .pe-ticks-seg button").forEach((b) => {
      const on = b.dataset.ticks === (ax.ticks || "left");
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-checked", on ? "true" : "false");
    });
    const mn = $("peAxisYMin"), mx = $("peAxisYMax");
    if (mn) mn.value = ax.y_min != null ? ax.y_min : "";
    if (mx) mx.value = ax.y_max != null ? ax.y_max : "";
    const col = $("peAxisColor"), val = $("peAxisColorVal");
    const c = AXIS_COLOR_RE.test(String(ax.color || "")) ? String(ax.color).toLowerCase() : "";
    if (col) col.value = c || "#3d4753";
    if (val) val.textContent = c || "Default";
  }
  function openAxisModal(ci, ai) {
    closeMetricMenu();
    axisModalTarget = { ci: ci, ai: ai };
    const ax = axisModalAxis();
    const ch = (state.page.charts || [])[ci];
    const t = $("peAxisModalTitle");
    if (t) t.textContent = "Ticks settings — " + ((ax && ax.name) || ("Axis " + (ai + 1))) + (ch && ch.id ? " (" + ch.id + ")" : "");
    syncAxisModal();
    const modal = $("peAxisModal");
    if (modal) modal.hidden = false;
  }
  function closeAxisModal() {
    const modal = $("peAxisModal");
    if (modal) modal.hidden = true;
    axisModalTarget = null;
    renderChartsEditor();
  }

  let metricMenuAnchor = null;
  function closeMetricMenu() {
    const menu = $("peMetricMenu");
    if (menu) menu.hidden = true;
    if (metricMenuAnchor) metricMenuAnchor.setAttribute("aria-expanded", "false");
    metricMenuAnchor = null;
  }
  function openMetricMenu(btn, ax, avail) {
    const menu = $("peMetricMenu");
    if (!menu) return;
    if (metricMenuAnchor === btn) { closeMetricMenu(); return; }
    closeMetricMenu();
    menu.innerHTML = "";
    if (!avail.length) {
      const e = document.createElement("div");
      e.className = "pe-pop-empty";
      e.textContent = "No metrics available";
      menu.appendChild(e);
    }
    avail.forEach((m) => {
      const o = document.createElement("button");
      const it = o;
      it.type = "button";
      it.className = "pe-pop-item";
      it.setAttribute("role", "menuitem");
      it.dataset.metricKey = m.key;
      it.title = m.label + (m.unit ? " (" + m.unit + ")" : "");
      const dot = document.createElement("span");
      dot.className = "pe-mchip-dot";
      dot.style.background = m.color || "#0e7490";
      const tx = document.createElement("span");
      o.textContent = m.key;
      it.append(dot, tx);
      it.addEventListener("click", () => {
        if (!Array.isArray(ax.metrics)) ax.metrics = [];
        if (!ax.metrics.includes(m.key)) ax.metrics.push(m.key);
        closeMetricMenu();
        renderChartsEditor();
      });
      menu.appendChild(it);
    });
    menu.hidden = false;
    metricMenuAnchor = btn;
    btn.setAttribute("aria-expanded", "true");
    const r = btn.getBoundingClientRect();
    const mw = menu.offsetWidth || 160, mh = menu.offsetHeight || 120;
    let left = Math.min(r.left, window.innerWidth - mw - 8);
    let top = r.bottom + 4;
    if (top + mh > window.innerHeight - 8 && r.top - mh - 4 > 0) top = r.top - mh - 4;
    menu.style.left = Math.max(4, left) + "px";
    menu.style.top = Math.max(4, top) + "px";
    const first = menu.querySelector(".pe-pop-item");
    if (first) { try { first.focus(); } catch (_) {} }
  }

  function wireT115u() {
    if ($("peConfirmOk")) $("peConfirmOk").addEventListener("click", () => closeConfirm(true));
    if ($("peConfirmCancel")) $("peConfirmCancel").addEventListener("click", () => closeConfirm(false));
    if ($("peConfirmModal")) $("peConfirmModal").addEventListener("click", (e) => { if (e.target === $("peConfirmModal")) closeConfirm(false); });

    document.querySelectorAll("#peAxisModal .pe-ticks-seg button").forEach((b) => {
      b.addEventListener("click", () => {
        const ax = axisModalAxis();
        if (!ax) return;
        ax.ticks = b.dataset.ticks;
        syncAxisModal();
      });
    });
    const bindY = (id, field) => {
      const el = $(id);
      if (!el) return;
      const upd = () => {
        const ax = axisModalAxis();
        if (!ax) return;
        ax[field] = el.value === "" ? null : Number(el.value);
        el.classList.toggle("pe-err-field", ax.y_min != null && ax.y_max != null && Number(ax.y_min) >= Number(ax.y_max));
        const other = $(id === "peAxisYMin" ? "peAxisYMax" : "peAxisYMin");
        if (other) other.classList.toggle("pe-err-field", ax.y_min != null && ax.y_max != null && Number(ax.y_min) >= Number(ax.y_max));
      };
      el.addEventListener("input", upd);
      el.addEventListener("change", upd);
    };
    bindY("peAxisYMin", "y_min");
    bindY("peAxisYMax", "y_max");
    if ($("peAxisColor")) {
      $("peAxisColor").addEventListener("input", () => {
        const ax = axisModalAxis();
        if (!ax) return;
        const v = String($("peAxisColor").value || "").toLowerCase();
        ax.color = AXIS_COLOR_RE.test(v) ? v : "";
        if ($("peAxisColorVal")) $("peAxisColorVal").textContent = ax.color || "Default";
      });
    }
    if ($("peAxisColorReset")) {
      $("peAxisColorReset").addEventListener("click", () => {
        const ax = axisModalAxis();
        if (!ax) return;
        ax.color = "";
        syncAxisModal();
      });
    }
    ["peAxisModalClose", "peAxisModalDone"].forEach((id) => { if ($(id)) $(id).addEventListener("click", closeAxisModal); });
    if ($("peAxisModal")) $("peAxisModal").addEventListener("click", (e) => { if (e.target === $("peAxisModal")) closeAxisModal(); });

    document.addEventListener("click", (e) => {
      const menu = $("peMetricMenu");
      if (!menu || menu.hidden) return;
      if (menu.contains(e.target) || (metricMenuAnchor && metricMenuAnchor.contains(e.target))) return;
      closeMetricMenu();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if ($("peConfirmModal") && !$("peConfirmModal").hidden) { closeConfirm(false); return; }
      if ($("peAxisModal") && !$("peAxisModal").hidden) { closeAxisModal(); return; }
      closeMetricMenu();
    });
    if ($("peChartsList")) $("peChartsList").addEventListener("scroll", closeMetricMenu);
    const main = document.querySelector(".pe-main");
    if (main) main.addEventListener("scroll", closeMetricMenu);
    window.addEventListener("resize", closeMetricMenu);
  }

  function wireEvents() {
    wireErrorClearing();
    wireT115u();
    if ($("themeBtn")) {
      $("themeBtn").addEventListener("click", () => {
        const cur = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        document.documentElement.dataset.theme = cur;
        try { localStorage.setItem("theme", cur); } catch (_) {}
      });
    }
    if ($("peAddMetricBtn")) {
      $("peAddMetricBtn").addEventListener("click", () => {
        state.page.metrics.push({
          key: "", tier: "editing", source: "", expr: "", label: "", unit: "",
          digits: 1, type: "number", color: "#0e7490",
          display: true, plot: true, user_decided_display: false, user_decided_plot: false,
        });
        renderMetricsTable();
      });
    }
    if ($("peAddChartBtn")) {
      $("peAddChartBtn").addEventListener("click", () => {
        const used = new Set((state.page.charts || []).map((c) => c.id));
        const id = slugId("chart" + (state.page.charts.length + 1), used);
        state.page.charts.push({
          id: id,
          title: "Plot " + (state.page.charts.length + 1),
          axes: [{ name: "Axis 1", ticks: "left", y_min: null, y_max: null, color: "", metrics: [] }],
        });
        renderChartsEditor();
        renderLayoutsEditor();
      });
    }
    if ($("peAddLayoutBtn")) {
      $("peAddLayoutBtn").addEventListener("click", () => {
        const used = new Set((state.page.layouts || []).map((l) => l.id));
        const id = slugId("layout" + (state.page.layouts.length + 1), used);
        const c0 = state.page.charts[0] ? state.page.charts[0].id : "";
        // t136u: start from the first cols x rows combination not used yet
        const shapes = [];
        for (let rr = 1; rr <= 4; rr++) for (let cc = 1; cc <= 4; cc++) shapes.push([cc, rr]);
        shapes.sort((a, b) => (a[0] * a[1] - b[0] * b[1]) || (a[1] - b[1]));
        const taken = new Set(state.page.layouts.map((l) => (l.cols || 1) + "x" + (l.rows || 1)));
        const pick = shapes.find(([cc, rr]) => !taken.has(cc + "x" + rr)) || [2, 1];
        const ly = { id: id, name: "Layout " + (state.page.layouts.length + 1), icon: "auto", cols: 1, rows: 1, cells: [c0] };
        resizeLayoutCells(ly, pick[0], pick[1]);
        if (c0) ly.cells[0] = c0;
        state.page.layouts.push(ly);
        renderLayoutsEditor();
      });
    }
    if ($("peSaveBtn")) $("peSaveBtn").addEventListener("click", savePage);
    if ($("peDeleteBtn")) $("peDeleteBtn").addEventListener("click", deletePage);
    if ($("peCancelBtn")) $("peCancelBtn").addEventListener("click", cancelChanges);
    wireLeaveGuard();

    if ($("peMetricModalClose")) $("peMetricModalClose").addEventListener("click", closeMetricModal);
    if ($("peSensorModalCancel")) $("peSensorModalCancel").addEventListener("click", closeMetricModal);
    if ($("peComputeCancelBtn")) $("peComputeCancelBtn").addEventListener("click", closeMetricModal);
    if ($("peMetricModal")) $("peMetricModal").addEventListener("click", (e) => { if (e.target === $("peMetricModal")) closeMetricModal(); });
    if ($("peTabSensor")) $("peTabSensor").addEventListener("click", () => setModalTab("sensor"));
    if ($("peTabExpr")) $("peTabExpr").addEventListener("click", () => setModalTab("expression"));
    if ($("peExprSensorSel")) $("peExprSensorSel").addEventListener("change", updateExprMetricsDropdown);
    if ($("peExprInsertBtn")) {
      $("peExprInsertBtn").addEventListener("click", () => {
        const src = $("peExprMetricSel") && $("peExprMetricSel").value;
        if (src) insertAtCursor($("peComputeCode"), 'sensors["' + src + '"]');
      });
    }
    if ($("peComputeValidateBtn")) {
      $("peComputeValidateBtn").addEventListener("click", async () => {
        const code = ($("peComputeCode") && $("peComputeCode").value) || "";
        setComputeMsg("Validating…", "");
        try {
          const res = await validateComputeCode(code);
          if (res.ok) { setComputeMsg("return: " + formatReturnValue(res.data), "ok"); clearCodeError(); }
          else { setComputeMsg(res.data.error || "invalid expression", "err"); highlightCodeLine(res.data.lineno); }
        } catch (e) { setComputeMsg("Error: " + e.message, "err"); highlightCodeLine(null); }
      });
    }
    if ($("peSchedMode")) {
      $("peSchedMode").querySelectorAll("button[data-mode]").forEach((btn) => {
        btn.addEventListener("click", () => setModalSchedMode(btn.dataset.mode));
      });
    }
    if ($("peSchedTimeAdd")) {
      $("peSchedTimeAdd").addEventListener("click", () => addDailyTimeFromInput());
    }
    if ($("peSchedTimeInput")) {
      $("peSchedTimeInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); addDailyTimeFromInput(); }
      });
    }
    if ($("peComputeApplyBtn")) {
      $("peComputeApplyBtn").addEventListener("click", async () => {
        const code = (($("peComputeCode") && $("peComputeCode").value) || "").trim();
        if (!code) { setComputeMsg("Error: please enter a Python compute(sensors) function.", "err"); highlightCodeLine(null); return; }
        const schedRes = readModalSchedule();
        if (schedRes.error) { setComputeMsg("Error: " + schedRes.error, "err"); highlightCodeLine(null); return; }
        setComputeMsg("Validating…", "");
        try {
          const res = await validateComputeCode(code);
          if (!res.ok) { setComputeMsg(res.data.error || "invalid expression", "err"); highlightCodeLine(res.data.lineno); return; }
          const m = state.page.metrics[activeRowIdx];
          if (m) {
            const oldKey = m.key;
            m.tier = "computed"; m.source = ""; m.expr = code; m.schedule = schedRes.schedule;
            const lbl = (($("peExprLabel") && $("peExprLabel").value) || "").trim();
            const unit = (($("peExprUnit") && $("peExprUnit").value) || "").trim();
            m.label = lbl; m.unit = unit;
            if (!m.key) {
              const base = (lbl || "computed").toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "") || "computed";
              const safeBase = /^[a-z_]/.test(base) ? base : ("c_" + base);
              m.key = uniqueMetricKey(safeBase, activeRowIdx);
            }
            if (!m.color || m.color === "#0e7490") m.color = "#7c3aed";
            syncUnitType(m);
            if (oldKey && oldKey !== m.key) renameMetricInCharts(oldKey, m.key);
          }
          closeMetricModal();
          renderMetricsTable();
          renderChartsEditor();
        } catch (e) { setComputeMsg("Error: " + e.message, "err"); highlightCodeLine(null); }
      });
    }
  }

  /* ---------------- t116u: Manage pages sidebar ---------------- */
  let PAGE_LIST = [];
  let PAGE_STATUS = null;
  const BLANK_PAGE = JSON.parse(JSON.stringify(state.page));

  function pageDepsOf(p) {
    const deps = [], seen = new Set();
    const add = (sid) => { if (sid && !seen.has(sid)) { seen.add(sid); deps.push(sid); } };
    (p.metrics || []).forEach((m) => {
      if (m.tier === "computed") {
        const re = /\b[A-Za-z_][A-Za-z0-9_]*\s*(?:\[\s*|\.get\(\s*)['"]([A-Za-z_][A-Za-z0-9_-]*)\.[A-Za-z_][A-Za-z0-9_]*['"]/g;
        let mm; const src = String(m.expr || "");
        while ((mm = re.exec(src)) !== null) if (!/^(math|sensors)$/.test(mm[1])) add(mm[1]);
      } else {
        const src = String(m.source || "");
        if (src.includes(".")) add(src.split(".")[0]);
      }
    });
    return deps;
  }
  function pageStatusOf(p) {
    const deps = pageDepsOf(p);
    if (!deps.length) return { cls: "st-none", text: "no sensors" };
    if (!PAGE_STATUS) return { cls: "st-unknown", text: "checking…" };
    const bad = deps.filter((sid) => !PAGE_STATUS[sid] || PAGE_STATUS[sid].status !== "working");
    return bad.length ? { cls: "st-issue", text: "sensor issue" } : { cls: "st-ready", text: "ready" };
  }
  /* t207u: sidebar order via the 6-dot drag handle, persisted with PUT /hub/pages/nav (same as Home Dashboards) */
  async function saveSidebarOrder(ids, focusId) {
    const R = G.RoomReorder;
    if (!Array.isArray(PAGE_LIST) || !ids) return;
    const m = new Map(PAGE_LIST.map((p) => [p.id, p]));
    PAGE_LIST = ids.map((id) => m.get(id)).filter(Boolean);
    renderPageList();
    const body = { pages: PAGE_LIST.map((p, i) => ({ id: p.id, visible: !(p.nav && p.nav.visible === false), order: i + 1 })) };
    try {
      const r = await roomFetch("/hub/pages/nav", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
      await refreshPageList();
    } catch (e) {
      setStatus("Could not save dashboard order: " + e.message, "err");
      await refreshPageList();
    }
    if (focusId && R) R.focusGrip($("pePageList"), focusId);
  }

  function renderPageList() {
    const box = $("pePageList");
    if (!box) return;
    const R = G.RoomReorder;
    if (R && R.isDragging()) return;   /* don't rebuild rows mid-drag */
    box.innerHTML = "";
    const mk = (id, title, sub, st, on, draft, third) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pe-pli" + (on ? " on" : "") + (draft ? " pe-pli-draft" : "");
      b.dataset.pageId = id;
      b.setAttribute("role", "listitem");
      const a = document.createElement("span"); a.className = "pe-pli-a";
      const t = document.createElement("span"); t.className = "pe-pli-title"; t.textContent = title;
      const sm = document.createElement("span"); sm.className = "pe-pli-sum"; sm.textContent = sub;
      const sb = document.createElement("span"); sb.className = "pe-pli-sub"; sb.textContent = third || "";
      a.append(t, sm, sb); b.appendChild(a);
      if (st) { const pill = document.createElement("span"); pill.className = "hm-badge " + st.cls; pill.textContent = st.text; b.appendChild(pill); }
      return b;
    };
    PAGE_LIST.forEach((p) => {
      const mc = (p.metrics || []).length, cc = (p.charts || []).length;
      const b = mk(p.id, (p.title || p.id)   /* t117u: no emoji icons in the pages list */,
        mc + " metric" + (mc === 1 ? "" : "s") + " · " + cc + " plot" + (cc === 1 ? "" : "s"),
        pageStatusOf(p), !state.isNew && p.id === PAGE_ID, false, p.id);
      b.addEventListener("click", async () => { if (!state.isNew && p.id === PAGE_ID) return; if (!(await peConfirmLeave())) return; openPage(p.id, true); });
      if (R) {
        const row = document.createElement("div");
        row.className = "rl-row pe-pli-row rl-drag" + (!state.isNew && p.id === PAGE_ID ? " on" : ""); row.dataset.reorderId = p.id; row.setAttribute("role", "listitem");
        b.removeAttribute("role");
        const ids = () => PAGE_LIST.map((x) => x.id);
        row.appendChild(R.makeGrip(p.title || p.id,
          (e) => R.start(e, row, { container: box, itemSelector: ".rl-row[data-reorder-id]", onDrop: (from, to, before) => saveSidebarOrder(R.moveId(ids(), from, to, before)) }),
          (delta) => saveSidebarOrder(R.stepId(ids(), p.id, delta), p.id)));
        row.appendChild(b);
        box.appendChild(row);
      } else box.appendChild(b);
    });
    if (state.isNew) {
      const b = mk("", "New dashboard (unsaved)", "Fill in the details and click Save changes", null, true, true);
      box.appendChild(b);
    }
    if (!PAGE_LIST.length && !state.isNew) box.textContent = "No dashboards yet.";
  }
  async function refreshPageList() {
    try {
      const [pr, sr] = await Promise.all([
        fetch("/hub/pages", { cache: "no-store" }),
        fetch("/hub/status", { cache: "no-store" }).catch(() => null),
      ]);
      const pj = await pr.json();
      if (sr && sr.ok) { try { const sj = await sr.json(); if (sj && sj.sensors) PAGE_STATUS = sj.sensors; } catch (_) {} }
      if (pr.ok && pj.ok) {
        PAGE_LIST = (pj.pages || []).slice().sort((a, b) => (((a.nav && a.nav.order) || 10) - ((b.nav && b.nav.order) || 10)));
        if (!state.catalog.length && pj.catalog) state.catalog = pj.catalog;
      }
    } catch (_) {}
    renderPageList();
    peFillHeadSub();
    return PAGE_LIST;
  }
  function setUrl(q) {
    try { if (typeof history !== "undefined" && history.replaceState) history.replaceState(null, "", "page-editor.html" + q); } catch (_) {}
  }
  async function openPage(id, updateUrl, asNew) {
    setStatus("", "");
    closeMetricModal();
    if (asNew || !id) {
      state.isNew = true;
      PAGE_ID = "";
      state.page = JSON.parse(JSON.stringify(BLANK_PAGE));
      state.detectors = [];
      try {
        const r = await fetch("/hub/pages", { cache: "no-store" });
        const j = await r.json();
        if (j && j.ok) { state.catalog = j.catalog || state.catalog; }
      } catch (_) {}
      if (updateUrl) setUrl("?new=1");
      fillForm();
      renderPageList();
      const d = $("peDetail"); if (d) d.scrollTop = 0;
      return;
    }
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(id), { cache: "no-store" });
      const j = await r.json();
      if (!r.ok || !j.ok) { setStatus(j.error || "Failed to load", "err"); return; }
      state.isNew = false;
      state.catalog = j.catalog || [];
      state.detectors = j.detectors || [];
      state.page = j.page;
      PAGE_ID = j.page.id;
      if (updateUrl) setUrl("?id=" + encodeURIComponent(PAGE_ID));
      fillForm();
      renderPageList();
      const d = $("peDetail"); if (d) d.scrollTop = 0;
    } catch (e) {
      setStatus("Error: " + e.message, "err");
    }
  }

  /* t154u: About texts for Manage dashboards. Edit them here: each entry is a list of
     {h: bold subtitle, items: [bullets]}. Text between backticks is shown as inline code. Rendered by about-help.js. */
  const PE_ABOUT = {
    page: { title: "About dashboards", secs: [
      { h: "What a dashboard is", items: [
        "A user-defined view of sensor data, stored in `data/pages.json`. Dashboards marked Show appear in the top bar.",
        "Each dashboard has metrics, plots built from those metrics, N×M layouts and optional Python detectors." ] },
      { h: "Metric tiers", items: [
        "`raw`: a reading straight from a sensor.",
        "`derived`: a per-sensor reading computed by `def derive(raw)` (Manage sensors).",
        "`computed`: a Python `def compute(sensors)` over raw/derived readings of one or more sensors." ] },
      { h: "How data reaches a plot", items: [
        "The dashboard view loads `/hub/pages/<id>/data`; short ranges use raw rows, longer ranges use 5 min, 1 h or 6 h rollups.",
        "Computed metrics are stored too; when a formula changes you are asked whether to recompute past data." ] },
      { h: "This page", items: [
        "Changes stay a draft until you click Save changes; Cancel discards them.",
        "Every delete button asks for confirmation first." ] }
    ] },
    general: { title: "About general", secs: [
      { h: "Fields", items: [
        "Dashboard ID: used in the dashboard URL (`page.html?id=...`). Lowercase letters, digits, _ or -.",
        "Title: shown in the top bar and at the top of the dashboard.",
        "Description: short text shown under the title." ] }
    ] },
    metrics: { title: "About metrics", secs: [
      { h: "Three tiers", items: [
        "`raw`: a sensor reading, e.g. `aht20.temp`.",
        "`derived`: computed by the sensor's `def derive(raw)`, e.g. feels-like temperature.",
        "`computed`: Python `def compute(sensors)` combining raw/derived readings. A bare key such as `sensors[\"light_on\"]` uses a computed metric of this dashboard; cycles are rejected.",
        "**Triggers:** `last_trigger(metric, condition, edge, hold_s)` = time of the latest edge; `first_trigger_since(metric, condition, start, offset_s, edge, hold_s)` = first edge of this period. `edge` is rising, falling or both; `hold_s` ignores changes that do not last.",
        "**Durations:** `sec_last(metric, condition, window_s)` = seconds true in the last `window_s`; `sec_since(metric, condition, start, offset_s)` = seconds true since the start of the day, week or month.",
        "**Counts:** `n_triggers_since(metric, condition, edge, start, offset_s)` = number of edges since the period start.",
        "**Time:** `sample_ts()`, `fmt_time(ts)`, `history(metric)`. `condition` is `None` or a lambda such as `lambda v: v > 10`. `start` is day, week or month; `offset_s` shifts the period start (20*3600 = 20:00).",
        "**Examples:** bedtime `first_trigger_since(\"bh1750.lux\", lambda v: v > 10, \"day\", 20*3600, \"falling\", 600)`; wake time `first_trigger_since(\"bh1750.lux\", lambda v: v > 10, \"day\", 4*3600, \"rising\")`; home days `n_triggers_since(\"home_today\", None, \"rising\", \"week\")`." ] },
      { h: "Staleness", items: [
        "A computed value is only produced when its inputs are close in time: `max_skew = max(180 s, 2 × largest interval)`.",
        "Otherwise the point is left empty instead of mixing old and new samples." ] },
      { h: "IDs and display", items: [
        "Metric IDs: letters, digits and _, not starting with a digit.",
        "Display and Plot cycle None, Always, Toggle. Unit `bool` marks a metric used by Highlight rules." ] },
      { h: "Sensor dependency", items: [
        "Lists the sensors this dashboard's metrics use, with each sensor's sampling interval and storage estimate.",
        "**Graph** (advanced, read-only) draws how raw, derived and computed metrics depend on each other and when each updates. Hints flag setups worth a look, such as an on-change metric fed by a remote sensor or a missing input." ] }
    ] },
    plots: { title: "About plots", secs: [
      { h: "Plots and axes", items: [
        "A plot has an ID, a title and one or more Y axes.",
        "Each axis holds metrics from 2. Metrics; the same metric can appear on several plots.",
        "Plot IDs: letters, digits and _, not starting with a digit." ] },
      { h: "Plot types", items: [
        "Each plot has its own type, picked with the icons in its header: Line, Bar, Candle, Pie or Text.",
        "Line: the sliders button sets line style, width, markers, opacity and fill, for all metrics or one.",
        "Bar: one bar per time bucket. Candle: open, high, low and close per bucket.",
        "Pie: shares of several metrics, or Time share of one metric's states over the range in view. Negative values are skipped.",
        "Text: # heading, **bold**, *italic*, - list, [label](https://…) and {{metric_id}} for a live value; {{metric_id.avg}}, .min and .max cover the range." ] },
      { h: "Long ranges", items: [
        "For long ranges the plot draws rollup buckets (average, min, max) instead of every raw sample.",
        "The min-max Band in Plot settings is off by default." ] }
    ] },
    layouts: { title: "About layouts", secs: [
      { h: "Grids", items: [
        "A layout is an N×M grid, 1-4 columns × 1-4 rows; each cell shows one plot.",
        "Each cols × rows combination can be used once." ] },
      { h: "On the dashboard", items: [
        "The dashboard view lets you switch between the layouts defined here; one layout is the default." ] }
    ] },
    detectors: { title: "About detectors", secs: [
      { h: "What a detector does", items: [
        "A Python file with `def detect(data, params=None)` that looks at this dashboard's metric series.",
        "It returns time intervals and a summary, e.g. periods when the AC is on." ] },
      { h: "Scope", items: [
        "Detectors uploaded here belong to this dashboard only (`data/detectors/<dashboard id>/`).",
        "They refer to metrics by the Metric IDs of this dashboard (Mounted Metric IDs)." ] },
      { h: "Using them", items: [
        "Insert template gives a starting point; Test runs the code on this dashboard's data.",
        "Enabled detectors appear in the dashboard's Additional Info sidebar." ] }
    ] }
  };

  /* t150u: About popup on the Manage pages header; t154u: section Abouts + structured content */
  function wireAbout() {
    const m = $("peAboutModal");
    const open = (key) => {
      if (!m) return;
      const a = PE_ABOUT[key] || PE_ABOUT.page;
      if ($("peAboutTitle")) $("peAboutTitle").textContent = a.title;
      const body = $("peAboutBody");
      if (body) {
        if (G.RoomAboutHelp) G.RoomAboutHelp.render(body, a.secs);
        else body.textContent = a.secs.map((x) => x.h).join(", ");
      }
      m.hidden = false;
      if ($("peAboutOk")) $("peAboutOk").focus();
    };
    const close = () => { if (m) m.hidden = true; };
    if ($("pePageAbout")) $("pePageAbout").addEventListener("click", () => open("page"));
    document.querySelectorAll("[data-about]").forEach((b) => {
      const key = b.getAttribute("data-about");
      const t = (PE_ABOUT[key] || {}).title || "About";
      b.setAttribute("aria-label", t); b.title = t;
      b.addEventListener("click", () => open(key));
    });
    if ($("peAboutClose")) $("peAboutClose").addEventListener("click", close);
    if ($("peAboutOk")) $("peAboutOk").addEventListener("click", close);
    if (m) m.addEventListener("click", (e) => { if (e.target === m) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && m && !m.hidden) close(); });
  }

  async function boot() {
    wireEvents();
    wireAbout();
    wireDetectorUpload();
    if ($("peAddPageBtn")) $("peAddPageBtn").addEventListener("click", async () => { if (!(await peConfirmLeave())) return; openPage(null, true, true); });
    await refreshPageList();
    if (IS_NEW) { await openPage(null, false, true); return; }
    let id = PAGE_ID;
    if (!id || !PAGE_LIST.some((p) => p.id === id)) {
      if (id) { await openPage(id, false); renderPageList(); return; }   // unknown id: show server error
      id = PAGE_LIST[0] ? PAGE_LIST[0].id : null;
    }
    if (!id) { await openPage(null, false, true); return; }
    await openPage(id, !PAGE_ID || PAGE_ID !== id ? false : false);
  }

  G.RoomPageEditor = {
    state, renderMetricsTable, renderChartsEditor, renderLayoutsEditor,
    cycleNextState, segStateOf, segApply, axisMixedUnits, layoutIconSvg,
    openMetricModal, setModalTab, migrateLocalStorage,
    validateEditorForm, highlightServerError, highlightCodeLine, clearCodeError, boot,
    openPage, refreshPageList, renderPageList,
  };
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
    else boot();
  }
})(typeof window !== "undefined" ? window : globalThis);
