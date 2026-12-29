/* Read-only dependency graph (GET /hub/pages/<id>/graph). No dependencies. */
(function () {
  "use strict";
  const NW = 176, NH = 62, GX = 48, GY = 10, PAD = 10;
  const S = { id: "", scope: "page", view: "", data: null, sel: null, seq: 0, opener: null };
  let modal;

  function el(tag, cls, txt) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function svg(tag, attrs) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function btn(txt, title, fn, cls) {
    const b = el("button", cls || "sm", txt);
    b.type = "button";
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    b.addEventListener("click", fn);
    return b;
  }
  let ui = {};

  function tabs(opts, onPick, label) {
    const t = el("div", "dg-tabs");
    t.setAttribute("role", "group"); t.setAttribute("aria-label", label);
    opts.forEach(([v, txt]) => {
      const b = btn(txt, null, () => onPick(v), "dg-tab");
      b.dataset.v = v; t.appendChild(b);
    });
    return t;
  }
  function mark(t, v) {
    t.querySelectorAll(".dg-tab").forEach((b) => { b.classList.toggle("on", b.dataset.v === v); b.setAttribute("aria-pressed", String(b.dataset.v === v)); });
  }

  function ensure() {
    if (modal) return;
    modal = el("div", "pe-modal dg-modal");
    modal.id = "dgModal"; modal.hidden = true;
    modal.setAttribute("role", "dialog"); modal.setAttribute("aria-modal", "true"); modal.setAttribute("aria-label", "Dependency graph");
    const box = el("div", "pe-modal-box dg-box");
    const head = el("div", "dg-head");
    head.appendChild(el("h3", null, "Dependencies"));
    ui.scope = tabs([["page", "This"], ["all", "All"]], (v) => { S.scope = v; S.sel = null; load(); }, "Scope");
    ui.scope.children[0].title = "This dashboard"; ui.scope.children[1].title = "All dashboards";
    ui.view = tabs([["graph", "Graph"], ["tree", "Tree"]], (v) => { S.view = v; render(); }, "View");
    const ctl = el("div", "dg-ctl");
    ctl.appendChild(ui.scope); ctl.appendChild(ui.view);
    head.appendChild(ctl);
    ui.close = btn("×", "Close", close, "sm pe-modal-x");
    head.appendChild(ui.close);
    const legend = el("div", "dg-legend");
    [["raw", "raw"], ["derived", "derived"], ["computed", "computed"], ["missing", "missing"]].forEach(([k, t]) => {
      const i = el("span", "dg-key dg-" + k); i.dataset.k = k; i.appendChild(el("i")); i.appendChild(document.createTextNode(t)); legend.appendChild(i);
    });
    const r = el("span", "dg-key"); r.appendChild(el("b", "dg-remote", "MQTT")); r.appendChild(document.createTextNode("remote")); legend.appendChild(r);
    ui.canvas = el("div", "dg-canvas");
    ui.detail = el("div", "dg-detail"); ui.detail.hidden = true;
    ui.hints = el("div", "dg-hints");
    [head, legend, ui.canvas, ui.detail, ui.hints].forEach((x) => box.appendChild(x));
    ui.box = box;
    modal.appendChild(box);
    modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) close(); });
    document.body.appendChild(modal);
  }

  function close() {
    modal.hidden = true;
    if (S.opener && document.contains(S.opener)) S.opener.focus();
  }

  async function load() {
    const my = ++S.seq;
    mark(ui.scope, S.scope); mark(ui.view, S.view);
    ui.canvas.textContent = ""; ui.hints.textContent = ""; ui.detail.hidden = true;
    ui.canvas.appendChild(el("p", "dg-empty", "Loading…"));
    try {
      const r = await fetch("/hub/pages/" + encodeURIComponent(S.id) + "/graph" + (S.scope === "all" ? "?scope=all" : ""), { cache: "no-store" });
      const j = await r.json();
      if (my !== S.seq) return;
      if (!r.ok || !j.ok) throw new Error(j.error || "HTTP " + r.status);
      S.data = index(j);
      render();
    } catch (e) {
      if (my !== S.seq) return;
      ui.canvas.textContent = "";
      ui.canvas.appendChild(el("p", "dg-empty", "Graph unavailable: " + e.message));
    }
  }

  function index(j) {
    const by = new Map(), ins = new Map(), outs = new Map(), hints = new Map();
    j.nodes.forEach((n) => { by.set(n.id, n); ins.set(n.id, []); outs.set(n.id, []); hints.set(n.id, []); });
    j.edges.forEach((e) => { if (by.has(e.from) && by.has(e.to)) { ins.get(e.to).push(e.from); outs.get(e.from).push(e.to); } });
    j.hints.forEach((h) => { if (hints.has(h.node)) hints.get(h.node).push(h); });
    return { nodes: j.nodes, edges: j.edges, hintList: j.hints, by, ins, outs, hints, scope: j.scope };
  }

  function related(id) {
    const set = new Set([id]);
    [S.data.ins, S.data.outs].forEach((adj) => {
      const st = [id], seen = new Set();
      while (st.length) adj.get(st.pop()).forEach((x) => { if (!seen.has(x)) { seen.add(x); set.add(x); st.push(x); } });
    });
    return set;
  }

  function sub(n) {
    if (n.kind === "computed") return S.data.scope === "all" ? n.page_title + " · " + n.ref : n.ref;
    return n.kind === "missing" ? "missing" : n.ref;
  }

  function card(n) {
    const c = btn(null, null, () => { S.at = c; select(S.sel === n.id ? null : n.id); }, "dg-node dg-" + n.kind + (n.level ? " dg-l-" + n.level : ""));
    c.dataset.id = n.id;
    c.title = n.label + " (" + n.ref + ")";
    const top = el("span", "dg-top");
    top.appendChild(el("span", "dg-name", n.label));
    if (n.level) top.appendChild(el("span", "dg-flag dg-f-" + n.level, n.level === "info" ? "i" : "!"));
    c.appendChild(top);
    c.appendChild(el("span", "dg-ref", sub(n)));
    const bot = el("span", "dg-bot");
    if (n.remote) bot.appendChild(el("b", "dg-remote", (n.transport || "remote").toUpperCase()));
    if (n.enabled === false) bot.appendChild(el("b", "dg-off", "off"));
    if (n.mode) {
      const m = el("span", "dg-mode" + (n.schedule ? " dg-m-" + (n.schedule.mode === "on_change" ? "chg" : "sch") : ""), n.mode);
      bot.appendChild(m);
    }
    c.appendChild(bot);
    return c;
  }

  function layout() {
    const D = S.data, cols = [];
    D.nodes.forEach((n) => { (cols[n.depth] = cols[n.depth] || []).push(n); });
    const pos = new Map();
    const place = () => cols.forEach((c) => (c || []).forEach((n, i) => pos.set(n.id, i)));
    cols.forEach((c) => c && c.sort((a, b) => String(a.sensor || a.page || "").localeCompare(String(b.sensor || b.page || ""))));
    place();
    const sweep = (adj, order) => order.forEach((k) => {
      const c = cols[k]; if (!c) return;
      const w = new Map();
      c.forEach((n) => { const nb = adj.get(n.id); w.set(n.id, nb.length ? nb.reduce((s, x) => s + pos.get(x), 0) / nb.length : pos.get(n.id)); });
      c.sort((a, b) => w.get(a.id) - w.get(b.id)); place();
    });
    const ks = cols.map((_, i) => i);
    for (let i = 0; i < 3; i++) { sweep(D.ins, ks); sweep(D.outs, ks.slice().reverse()); }
    sweep(D.ins, ks);
    const xy = new Map();
    let h = 0;
    cols.forEach((c, k) => (c || []).forEach((n, i) => { xy.set(n.id, [PAD + k * (NW + GX), PAD + i * (NH + GY)]); h = Math.max(h, i + 1); }));
    return { xy, w: PAD * 2 + cols.length * NW + Math.max(0, cols.length - 1) * GX, h: PAD * 2 + h * NH + Math.max(0, h - 1) * GY };
  }

  function drawGraph() {
    const L = layout();
    const wrap = el("div", "dg-graph");
    wrap.style.width = L.w + "px"; wrap.style.height = L.h + "px";
    const s = svg("svg", { width: L.w, height: L.h, class: "dg-edges", "aria-hidden": "true" });
    S.data.edges.forEach((e) => {
      const a = L.xy.get(e.from), b = L.xy.get(e.to); if (!a || !b) return;
      const x1 = a[0] + NW, y1 = a[1] + NH / 2, x2 = b[0] - 1, y2 = b[1] + NH / 2, dx = Math.max(24, (x2 - x1) / 2);
      const g = svg("g", { class: "dg-edge" + (S.data.by.get(e.from).remote ? " dg-e-remote" : "") });
      g.dataset.from = e.from; g.dataset.to = e.to;
      g.appendChild(svg("path", { d: "M" + x1 + " " + y1 + "C" + (x1 + dx) + " " + y1 + " " + (x2 - dx) + " " + y2 + " " + x2 + " " + y2, fill: "none" }));
      g.appendChild(svg("path", { d: "M" + x2 + " " + y2 + "l-6 -4v8z", class: "dg-arrow" }));
      s.appendChild(g);
    });
    wrap.appendChild(s);
    S.data.nodes.forEach((n) => {
      const c = card(n), p = L.xy.get(n.id);
      c.style.left = p[0] + "px"; c.style.top = p[1] + "px"; c.style.width = NW + "px"; c.style.height = NH + "px";
      wrap.appendChild(c);
    });
    ui.canvas.appendChild(wrap);
  }

  function drawTree() {
    const D = S.data, shown = new Set();
    const branch = (id, trail, depth) => {
      shown.add(id);
      const li = el("li");
      li.appendChild(card(D.by.get(id)));
      const kids = D.ins.get(id).filter((k) => !trail.includes(k));
      if (kids.length && depth < 12) {
        const ul = el("ul");
        kids.forEach((k) => ul.appendChild(branch(k, trail.concat(id), depth + 1)));
        li.appendChild(ul);
      }
      return li;
    };
    const root = el("ul", "dg-tree");
    const rank = { computed: 0, derived: 1, raw: 2, missing: 3 };
    D.nodes.filter((n) => !D.outs.get(n.id).length).sort((a, b) => rank[a.kind] - rank[b.kind]).forEach((n) => root.appendChild(branch(n.id, [], 0)));
    D.nodes.forEach((n) => { if (!shown.has(n.id)) root.appendChild(branch(n.id, [], 0)); });
    ui.canvas.appendChild(root);
  }

  function ago(ts) {
    const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
    return s < 90 ? s + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : s < 172800 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " d ago";
  }
  function link(href, txt) { const a = el("a", "dg-link", txt); a.href = href; return a; }

  function drawDetail() {
    const D = S.data, n = D.by.get(S.sel), d = ui.detail;
    d.textContent = ""; d.hidden = !n;
    if (!n) return;
    const h = el("div", "dg-dhead");
    if (n.kind !== "missing") h.appendChild(el("span", "pe-tier-pill pe-tier-" + n.kind, n.kind));
    h.appendChild(el("strong", null, n.label));
    h.appendChild(el("code", null, n.ref));
    h.appendChild(el("span", "dg-sp"));
    if (n.sensor) h.appendChild(link("sensors.html?id=" + encodeURIComponent(n.sensor), "Sensor ›"));
    if (n.page && n.page !== S.id) h.appendChild(link("page-editor.html?id=" + encodeURIComponent(n.page), "Edit ›"));
    if (n.page) h.appendChild(link("page.html?id=" + encodeURIComponent(n.page), "View ›"));
    d.appendChild(h);
    const f = [];
    if (n.sensor_name) f.push(n.sensor_name);
    if (n.page_title) f.push(n.page_title);
    if (n.mode) f.push(n.mode);
    if (n.runs_per_day) f.push((n.schedule.mode === "on_change" ? "≈" : "") + n.runs_per_day + " runs/day");
    if ("last_ts" in n) f.push(n.last_ts ? "last stored " + ago(n.last_ts) : "no stored data");
    if (f.length) d.appendChild(el("div", "dg-facts", f.join(" · ")));
    [["Inputs", D.ins], ["Feeds", D.outs]].forEach(([t, adj]) => {
      const xs = adj.get(n.id); if (!xs.length) return;
      const r = el("div", "dg-rel"); r.appendChild(el("span", "dg-rl", t));
      xs.forEach((x) => r.appendChild(btn(D.by.get(x).ref, null, () => select(x, true), "dg-chip dg-" + D.by.get(x).kind)));
      d.appendChild(r);
    });
    D.hints.get(n.id).forEach((x) => d.appendChild(hintRow(x, false)));
  }

  function hintRow(h, pick) {
    const r = el(pick ? "button" : "div", "dg-hint dg-h-" + h.level);
    if (pick) { r.type = "button"; r.addEventListener("click", () => select(h.node, true)); }
    r.appendChild(el("span", "dg-flag dg-f-" + h.level, h.level === "info" ? "i" : "!"));
    const t = el("span");
    if (pick) { t.appendChild(el("strong", null, (h.name || S.data.by.get(h.node).ref) + " ")); }
    t.appendChild(document.createTextNode(h.text));
    r.appendChild(t);
    return r;
  }

  function select(id, reveal) {
    S.sel = id;
    const rel = id && S.view === "graph" ? related(id) : null;
    let first = null;
    ui.canvas.querySelectorAll(".dg-node").forEach((c) => {
      c.classList.toggle("sel", c.dataset.id === id);
      c.classList.toggle("dim", !!rel && !rel.has(c.dataset.id));
      if (!first && c.dataset.id === id) first = c;
    });
    ui.canvas.querySelectorAll(".dg-edge").forEach((g) => {
      const on = !!rel && rel.has(g.dataset.from) && rel.has(g.dataset.to);
      g.classList.toggle("on", on); g.classList.toggle("dim", !!rel && !on);
    });
    drawDetail();
    if (S.view === "tree") {
      const at = S.at && ui.canvas.contains(S.at) && S.at.dataset.id === id ? S.at : first;
      ui.canvas.querySelectorAll(".dg-node.sel").forEach((c) => c.classList.toggle("sel", c === at));
      if (at) at.after(ui.detail); else ui.box.insertBefore(ui.detail, ui.hints);
    }
    if (reveal && first && first.scrollIntoView) {
      const cv = ui.canvas;
      if (S.view === "graph") cv.scrollTo(Math.max(0, first.offsetLeft - 20), Math.max(0, first.offsetTop - 20));
      ui.detail.scrollIntoView({ block: "nearest" });
    }
  }

  function render() {
    mark(ui.view, S.view);
    if (!S.data) return;
    ui.box.insertBefore(ui.detail, ui.hints);
    ui.box.querySelector('.dg-key[data-k="missing"]').hidden = !S.data.nodes.some((n) => n.kind === "missing");
    ui.box.querySelector(".dg-legend .dg-remote").parentNode.hidden = !S.data.nodes.some((n) => n.remote);
    S.at = null;
    ui.canvas.textContent = ""; ui.hints.textContent = "";
    ui.canvas.classList.toggle("is-tree", S.view === "tree");
    if (!S.data.nodes.length) { ui.canvas.appendChild(el("p", "dg-empty", "No metrics.")); ui.detail.hidden = true; return; }
    (S.view === "tree" ? drawTree : drawGraph)();
    const seen = new Set();
    S.data.hintList.forEach((h) => {
      let x = h;
      if (h.code === "disabled" || h.code === "no_recent_data") {   // one line per sensor
        if (seen.has(h.text)) return;
        seen.add(h.text);
        x = Object.assign({}, h, { name: S.data.by.get(h.node).sensor });
      }
      ui.hints.appendChild(hintRow(x, true));
    });
    if (!S.data.hintList.length) ui.hints.appendChild(el("div", "dg-ok", "✓ No issues found"));
    select(S.sel && S.data.by.has(S.sel) ? S.sel : null);
  }

  window.DepGraph = {
    open(id) {
      ensure();
      S.id = id; S.scope = "page"; S.sel = null; S.data = null; S.opener = document.activeElement;
      S.view = window.innerWidth < 700 ? "tree" : "graph";
      modal.hidden = false;
      ui.close.focus();
      load();
    },
  };
})();
