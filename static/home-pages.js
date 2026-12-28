/* t100u/t106u/t107u/t141u: Home "Pages" list with icon-only controls:
   move up, move down, show (nav visibility), download (shared modal, default 1d), ">" (Page editor). */
(function (G) {
  "use strict";

  function roomFetch(url, opts) {
    const D = (typeof G !== "undefined" && G && G.RoomIoTDom) || (typeof globalThis !== "undefined" && globalThis.RoomIoTDom);
    if (D && typeof D.authFetch === "function") return D.authFetch(url, opts);
    return fetch(url, opts);
  }

  const $ = (id) => document.getElementById(id);
  let PAGES = null;
  let SENSOR_STATUS = null;
  let rendering = false;
  let MO = null;

  const IC_EYE_ON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12z"></path><circle cx="12" cy="12" r="3"></circle></svg>';
  const IC_EYE_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18"></path><path d="M10.6 10.6a3 3 0 0 0 4.2 4.2"></path><path d="M9.9 5.2A10.7 10.7 0 0 1 12 5.5c6.2 0 10 6.5 10 6.5a17 17 0 0 1-3.4 4.2"></path><path d="M6.2 7.1A17.2 17.2 0 0 0 2 12s3.8 6.5 10 6.5c1.5 0 2.9-.3 4.1-.9"></path></svg>';

  const IGNORED_PREFIXES = new Set(["math", "sensors", "round", "min", "max", "abs", "int", "float", "str", "len", "sum"]);

  function extractComputedSensorIds(expr) {
    const out = [], seen = new Set(), s = String(expr || "");
    const add = (sid) => { if (!sid || IGNORED_PREFIXES.has(sid) || seen.has(sid)) return; seen.add(sid); out.push(sid); };
    if (/^\s*def\s+compute\b/m.test(s)) {
      const rePy = /\b[A-Za-z_][A-Za-z0-9_]*\s*(?:\[\s*|\.get\(\s*)['"]([A-Za-z_][A-Za-z0-9_-]*)\.[A-Za-z_][A-Za-z0-9_]*['"]/g;
      let m; while ((m = rePy.exec(s)) !== null) add(m[1]);
    } else {
      const reDot = /\b([A-Za-z_][A-Za-z0-9_-]*)\.[A-Za-z_][A-Za-z0-9_]*\b/g;
      let m; while ((m = reDot.exec(s)) !== null) add(m[1]);
    }
    return out;
  }

  function pageDeps(p) {
    const deps = [], seen = new Set();
    const add = (sid) => { if (!sid || seen.has(sid)) return; seen.add(sid); deps.push(sid); };
    (p.metrics || []).forEach((m) => {
      if (m.tier === "computed") extractComputedSensorIds(m.expr).forEach(add);
      else { const src = String(m.source || m.key || ""); if (src.includes(".")) add(src.split(".")[0]); }
    });
    return deps;
  }

  function pageStatus(p, sensorStatusMap) {
    const deps = pageDeps(p);
    if (!deps.length) return { cls: "st-none", text: "no sensors", tip: "No sensor metrics mounted on this dashboard" };
    if (!sensorStatusMap) return { cls: "st-unknown", text: "checking…", tip: "Checking sensor status…" };
    const bad = [];
    deps.forEach((sid) => { const info = sensorStatusMap[sid]; const st = info && info.status; if (st !== "working") bad.push(sid + " (" + (st || "missing") + ")"); });
    if (!bad.length) return { cls: "st-ready", text: "ready", tip: "All dependent sensors working: " + deps.join(", ") };
    return { cls: "st-issue", text: "sensor issue", tip: "Not working: " + bad.join(", ") };
  }

  function sortedPages(list) {
    return (list || []).slice().sort((a, b) => {
      const oa = (a.nav && a.nav.order != null) ? Number(a.nav.order) : 10;
      const ob = (b.nav && b.nav.order != null) ? Number(b.nav.order) : 10;
      return (oa - ob) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    });
  }

  function setPageMsg(txt, cls) {
    const m = $("pagesMsg");
    if (!m) return;
    m.textContent = txt || "";
    m.className = "hm-inline-msg" + (cls ? " " + cls : "");
  }

  function syncTopNav() {
    const nav = document.querySelector("nav.pagenav");
    if (!nav || !PAGES) return;
    const home = nav.querySelector("a.nav-home");
    const ac = nav.querySelector('a[href="ir-ac.html"]');
    nav.textContent = "";
    if (home) nav.appendChild(home);
    PAGES.forEach((p) => {
      if (p.nav && p.nav.visible === false) return;
      const a = document.createElement("a");
      a.href = "page.html?id=" + encodeURIComponent(p.id);
      a.textContent = p.title || p.id;
      nav.appendChild(a);
    });
    if (ac) nav.appendChild(ac);
  }

  async function saveNav(focusId) {
    if (!PAGES) return;
    const body = { pages: PAGES.map((p, i) => ({ id: p.id, visible: !(p.nav && p.nav.visible === false), order: i + 1 })) };
    try {
      const r = await roomFetch("/hub/pages/nav", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
      if (Array.isArray(j.pages)) PAGES = sortedPages(j.pages);
      paint();
      syncTopNav();
      setPageMsg("", "");
      if (focusId && window.RoomReorder) window.RoomReorder.focusGrip($("gridPages"), focusId);
    } catch (e) {
      setPageMsg("Could not save dashboard order: " + e.message, "bad");
    }
  }

  /* t207u: new id order from the 6-dot drag handle (or arrow keys on it), saved with PUT /hub/pages/nav */
  function applyPageOrder(ids, focusId) {
    if (!PAGES || !ids) return;
    const m = new Map(PAGES.map((p) => [p.id, p]));
    PAGES = ids.map((id) => m.get(id)).filter(Boolean);
    paint();
    saveNav(focusId);
  }
  function pageGrip(p) {
    const R = window.RoomReorder;
    if (!R) return null;
    const ids = () => PAGES.map((x) => x.id);
    return R.makeGrip(p.title || p.id,
      (e) => R.start(e, e.currentTarget.closest(".hm-li"), { container: $("gridPages"), itemSelector: ".hm-li[data-reorder-id]",
        onDrop: (from, to, before) => applyPageOrder(R.moveId(ids(), from, to, before)) }),
      (delta) => applyPageOrder(R.stepId(ids(), p.id, delta), p.id));
  }

  function toggleVisible(idx) {
    if (!PAGES || !PAGES[idx]) return;
    const p = PAGES[idx];
    const vis = !(p.nav && p.nav.visible === false);
    p.nav = Object.assign({}, p.nav, { visible: !vis });
    paint();
    saveNav(null);
  }

  function iconBtn(cls, svg, title, aria) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "hm-ic-btn " + cls;
    b.title = title;
    b.setAttribute("aria-label", aria || title);
    b.innerHTML = svg;
    return b;
  }

  function row(p, idx, total) {
    const info = pageStatus(p, SENSOR_STATUS);
    const vis = !(p.nav && p.nav.visible === false);
    const r = document.createElement("div");
    r.className = "hm-li hm-li-page " + info.cls + (vis ? "" : " is-hidden-nav");
    r.dataset.pageId = p.id;
    r.dataset.reorderId = p.id;   /* t207u */
    r.classList.add("rl-drag");
    r.dataset.pageStatus = info.text;

    const a = document.createElement("a");
    a.className = "hm-li-a";
    a.href = "page.html?id=" + encodeURIComponent(p.id);
    const b = document.createElement("b");
    b.className = "hm-li-model";
    b.textContent = p.title || p.id;
    a.appendChild(b);
    /* t141u-b: restore the pre-t141u summary: metric labels under the title, "N metrics · M charts" */
    const sub = document.createElement("span");
    sub.className = "hm-li-sub";
    sub.textContent = (p.metrics || []).map((m) => m.label || m.key).join(" · ");
    a.appendChild(sub);

    const mc = (p.metrics || []).length, cc = (p.charts || []).length;
    const val = document.createElement("span");
    val.className = "hm-li-val";
    val.textContent = mc + " metric" + (mc === 1 ? "" : "s") + " · " + cc + " plot" + (cc === 1 ? "" : "s");

    const st = document.createElement("div");
    st.className = "hm-li-st";
    const pill = document.createElement("span");
    pill.className = "hm-badge " + info.cls;
    pill.textContent = info.text;
    pill.title = info.tip;
    st.title = info.tip;
    st.appendChild(pill);

    const act = document.createElement("div");
    act.className = "hm-li-act";

    // t207u: order is changed with the 6-dot drag handle at the left of the row; buttons: show, download, >
    const sh = iconBtn("hm-pg-show" + (vis ? " is-on" : ""), vis ? IC_EYE_ON : IC_EYE_OFF,
      vis ? "Shown in top bar (click to hide)" : "Hidden from top bar (click to show)",
      (vis ? "Hide " : "Show ") + p.title + " in top bar");
    sh.setAttribute("aria-pressed", vis ? "true" : "false");
    sh.onclick = () => toggleVisible(idx);

    const dl = window.RoomDownload ? window.RoomDownload.makeButton("hm-ic-btn hm-pg-dl") : iconBtn("hm-pg-dl", "", "Export");
    dl.title = "Download " + p.title;
    dl.setAttribute("aria-label", "Download " + p.title);
    dl.onclick = () => { if (window.RoomDownload) window.RoomDownload.open({ pageId: p.id, preset: 86400, trigger: dl }); };

    /* t141u-b: old standalone chevron art (t138u): plain "›" text, no bordered box */
    const ed = document.createElement("a");
    ed.className = "hm-li-chev hm-li-edit";
    ed.href = "page-editor.html?id=" + encodeURIComponent(p.id);
    ed.title = "Edit " + p.title;
    ed.setAttribute("aria-label", "Edit " + p.title);
    ed.textContent = "\u203a";

    act.append(sh, dl, ed);
    const grip = pageGrip(p);
    if (grip) r.appendChild(grip);
    r.append(a, val, st, act);
    return r;
  }

  function paint() {
    const grid = $("gridPages");
    if (!grid || !PAGES) return;
    if (window.RoomReorder && window.RoomReorder.isDragging()) return;   /* t207u: don't rebuild rows mid-drag */
    rendering = true;
    if (MO) MO.disconnect();
    grid.textContent = "";
    if (!PAGES.length) {
      const p = document.createElement("p");
      p.className = "hm-li-empty";
      p.textContent = "No dashboards yet.";
      grid.appendChild(p);
    } else {
      PAGES.forEach((p, i) => grid.appendChild(row(p, i, PAGES.length)));
    }
    if (MO) MO.observe(grid, { childList: true });
    rendering = false;
  }

  async function load() {
    try {
      const [pr, sr] = await Promise.all([
        fetch("/hub/pages", { cache: "no-store" }),
        fetch("/hub/status", { cache: "no-store" }).catch(() => null),
      ]);
      const pj = await pr.json();
      if (sr && sr.ok) {
        try { const sj = await sr.json(); if (sj && sj.sensors) SENSOR_STATUS = sj.sensors; } catch (_) {}
      }
      if (pj && pj.ok && Array.isArray(pj.pages)) {
        PAGES = sortedPages(pj.pages);
        paint();
      }
    } catch (_) {}
  }

  function hook() {
    const grid = $("gridPages");
    if (!grid) return;
    MO = new MutationObserver(() => { if (!rendering && PAGES) paint(); });
    MO.observe(grid, { childList: true });
    load();
    if (G.RoomIoTLive) { G.RoomIoTLive.subscribe(() => load(), { debounceMs: 600, fallbackMs: 30000 }); } else { setInterval(() => { if (!document.hidden) load(); }, 10000); }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", hook);
  else hook();
})(window);
