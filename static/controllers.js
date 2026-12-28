/* t150u: Manage controllers — shell page with the same layout as Manage sensors / Manage pages.
   Data: GET /hub/controllers (controller entries of devices.json, read-only, + data/controller_prefs.json).
   Save changes stores the display name and enabled flag in data/controller_prefs.json. */
(function (G) {
  "use strict";

  function roomFetch(url, opts) {
    const D = (typeof G !== "undefined" && G && G.RoomIoTDom) || (typeof globalThis !== "undefined" && globalThis.RoomIoTDom);
    if (D && typeof D.authFetch === "function") return D.authFetch(url, opts);
    return fetch(url, opts);
  }
  const doc = () => document;
  const $ = (s) => document.querySelector(s);
  const _D = (typeof window !== "undefined" && window.RoomIoTDom) || {};
  const el = _D.el || ((tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; });

  const STATUS = { not_wired: "not wired", planned: "planned", wired: "under dev", working: "working", unknown: "checking…" };
  let LIST = [];
  let SEL = null;
  let DRAFT = null;   // {id, name, enabled}

  const api = (url, method, body) => _D.apiJson ? _D.apiJson(url, method, body) : fetch(url, { method: method || "GET", cache: "no-store" }).then(r => r.json());
  const cur = () => LIST.find((c) => c.id === SEL) || null;
  const statusText = (c) => STATUS[c.status] || c.status || "unknown";
  function resetDraft(c) { DRAFT = c ? { id: c.id, name: c.name || "", enabled: c.enabled !== false } : null; }
  function isDirty() {
    const c = cur();
    if (!c || !DRAFT || DRAFT.id !== c.id) return false;
    return DRAFT.name.trim() !== (c.name || "") || DRAFT.enabled !== (c.enabled !== false);
  }
  function markDirty() {
    const b = $("#ctSaveBtn"); if (b) b.classList.toggle("sd-has-changes", isDirty());
  }
  function setMsg(text, kind) {
    const m = $("#ctSaveMsg"); if (!m) return;
    m.textContent = text || ""; m.className = "pe-status sd-status" + (kind ? " " + kind : "");
  }

  async function load() {
    const j = await api("/hub/controllers");
    const w = $("#ctWarn");
    if (!j || !j.ok) { w.hidden = false; w.textContent = "Could not load controls: " + ((j && j.error) || "no answer"); return; }
    w.hidden = true;
    LIST = j.controllers || [];
    if (!SEL || !cur()) {
      let q = null; try { q = new URLSearchParams(location.search).get("id"); } catch (e) {}
      SEL = (q && LIST.some((c) => c.id === q)) ? q : (LIST[0] && LIST[0].id);
      resetDraft(cur());
    }
    $("#ctSum").textContent = LIST.length + " control" + (LIST.length === 1 ? "" : "s");
    renderList();
    renderPanel();
  }

  /* t207u: sidebar order via the 6-dot drag handle, persisted with PUT /hub/controllers {order} (same as Home) */
  async function saveSidebarOrder(ids, focusId) {
    if (!Array.isArray(LIST) || !ids) return;
    const m = new Map(LIST.map((c) => [c.id, c]));
    LIST = ids.map((id) => m.get(id)).filter(Boolean);
    renderList();
    try {
      const r = await roomFetch("/hub/controllers", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ order: LIST.map((c) => c.id) }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
      if (Array.isArray(j.controllers)) LIST = j.controllers;
    } catch (e) {
      const w = $("#ctWarn"); if (w) { w.hidden = false; w.textContent = "Could not save control order: " + e.message; }
      await load();
    }
    renderList();
    if (focusId && G.RoomReorder) G.RoomReorder.focusGrip($("#ctList"), focusId);
  }

  function renderList() {
    const box = $("#ctList");
    const R = G.RoomReorder;
    if (R && R.isDragging()) return;   /* don't rebuild rows mid-drag */
    box.textContent = "";
    if (!LIST.length) { box.appendChild(el("p", "hm-hint", "No controls.")); return; }
    for (const c of LIST) {
      const b = el("button", "hm-li sd-li st-" + c.status + (c.id === SEL ? " on" : "") + (c.enabled === false ? " is-disabled" : ""));
      b.type = "button"; b.dataset.id = c.id; b.setAttribute("role", "listitem");
      const a = el("div", "hm-li-a");
      a.appendChild(el("b", "hm-li-model", c.name || c.default_name || c.id));
      a.appendChild(el("span", "hm-li-sub", c.model || c.type_label || ""));
      a.appendChild(el("span", "sd-li-sum", c.id + " · " + (c.type_label || c.type) + (c.enabled === false ? " · disabled" : "")));
      b.appendChild(a);
      b.appendChild(el("span", "hm-badge st-" + c.status, statusText(c)));
      b.onclick = async () => {
        if (c.id === SEL) return;
        if (!(await confirmLeave())) return;
        SEL = c.id; resetDraft(c);
        try { history.replaceState(null, "", "controllers.html?id=" + encodeURIComponent(c.id)); } catch (e) {}
        renderList(); renderPanel();
      };
      if (R) {
        const row = el("div", "rl-row sd-li-row rl-drag st-" + c.status + (c.id === SEL ? " on" : "")); row.dataset.reorderId = c.id; row.setAttribute("role", "listitem");
        b.removeAttribute("role");
        const ids = () => LIST.map((x) => x.id);
        row.appendChild(R.makeGrip(c.name || c.default_name || c.id,
          (e) => R.start(e, row, { container: box, itemSelector: ".rl-row[data-reorder-id]", onDrop: (from, to, before) => saveSidebarOrder(R.moveId(ids(), from, to, before)) }),
          (delta) => saveSidebarOrder(R.stepId(ids(), c.id, delta), c.id)));
        row.appendChild(b);
        box.appendChild(row);
      } else box.appendChild(b);
    }
  }

  /* About popup. t154u: structured texts; edit CT_ABOUT here. Each entry is a list of
     {h: bold subtitle, items: [bullets]}; text between backticks is shown as inline code. Rendered by about-help.js. */
  const CT_ABOUT = {
    page: { title: "About controls", secs: [
      { h: "What a control is", items: [
        "A device that sends commands instead of measuring: the IR transmitter (AC remote) and the SYN115 433 MHz transmitter.",
        "Controls are listed in the device registry `devices.json`; hardware and wiring come from `controllers/<id>/manifest.json`." ] },
      { h: "Status", items: [
        "Both transmitters are wired, but the transmit software is not written yet, so the status shows under dev.",
        "IR commands are only logged (dry-run); RF transmit is not implemented." ] },
      { h: "This page", items: [
        "Here you change the display name and the Enabled flag. Changes stay a draft until you click Save changes; Cancel discards them.",
        "Order and Show on Home are set with the buttons on the Home Controls list. A control hidden on Home is also hidden in the top bar." ] }
    ] },
    name: { title: "About name & enabled", secs: [
      { h: "Settings", items: [
        "Display name: the name shown on Home and in this page's list.",
        "Enabled: saved in `data/controller_prefs.json`. Controls are under development, so it has no effect yet." ] }
    ] },
    device: { title: "About device", secs: [
      { h: "Hardware facts", items: [
        "Read-only, from `controllers/<id>/manifest.json`: model, output pin, supply and circuit.",
        "IR: PA6 (header pin 7) drives an S8050 transistor that switches the IR LED.",
        "RF: PA1 (header pin 11) drives the DAT input of the SYN115; the antenna is a 14 cm wire." ] }
    ] },
    wiring: { title: "About wiring", secs: [
      { h: "Header pins", items: [
        "Connections on the 26-pin header of the Orange Pi Zero: physical header pin, the SoC GPIO name, the signal and notes.",
        "Read-only, from `controllers/<id>/manifest.json`." ] }
    ] },
    commands: { title: "About commands", secs: [
      { h: "Commands", items: [
        "Shows the last known command state of the control, when there is one.",
        "Sending commands is under development: nothing is transmitted yet." ] }
    ] }
  };
  function openAbout(key) {
    const m = $("#ctAboutModal"); if (!m) return;
    const a = CT_ABOUT[key] || CT_ABOUT.page;
    $("#ctAboutTitle").textContent = a.title;
    const body = $("#ctAboutBody");
    if (G.RoomAboutHelp) G.RoomAboutHelp.render(body, a.secs); else body.textContent = a.secs.map((x) => x.h).join(", ");
    m.hidden = false; $("#ctAboutOk").focus();
  }
  function closeAbout() { const m = $("#ctAboutModal"); if (m) m.hidden = true; }

  /* leave with unsaved changes */
  let LEAVE_RES = null, LEAVE_OK = false;
  function confirmLeave() {
    if (!isDirty()) return Promise.resolve(true);
    const m = $("#ctLeaveModal");
    if (!m) return Promise.resolve(G.confirm("This control has unsaved changes. Leave and discard them?"));
    m.hidden = false; $("#ctLeaveStay").focus();
    return new Promise((res) => { LEAVE_RES = res; });
  }
  function closeLeave(v) { const m = $("#ctLeaveModal"); if (m) m.hidden = true; const r = LEAVE_RES; LEAVE_RES = null; if (r) r(v); if (v) LEAVE_OK = true; }

  async function saveChanges() {
    const c = cur(); if (!c || !DRAFT) return;
    if (!isDirty()) { setMsg("No changes to save.", ""); return; }
    setMsg("Saving…", "");
    const j = await api("/hub/controllers", "PUT", { id: c.id, name: DRAFT.name.trim(), enabled: DRAFT.enabled });
    if (!j.ok) { setMsg("Not saved: " + j.error, "err"); return; }
    if (Array.isArray(j.controllers)) LIST = j.controllers;
    resetDraft(cur());
    renderList(); renderPanel();
    setMsg("Saved.", "ok");
  }
  function cancelChanges() {
    resetDraft(cur());
    renderPanel();
    setMsg("Changes discarded.", "");
  }

  function card(num, title, aboutKey) {
    const s = el("section", "pe-card sd-sec");
    const hd = el("div", "pe-card-head sd-card-head");
    hd.appendChild(el("h2", null, num + ". " + title));
    if (aboutKey) {   /* t154u: section About */
      const b = el("button", "sm sd-about", "About"); b.type = "button"; b.setAttribute("aria-haspopup", "dialog");
      const t = (CT_ABOUT[aboutKey] || {}).title || "About";
      b.setAttribute("aria-label", t); b.title = t;
      b.onclick = () => openAbout(aboutKey);
      hd.appendChild(b);
    }
    s.appendChild(hd);
    return s;
  }
  function kv(rows) {
    const t = el("table", "sd-kv");
    for (const [k, v] of rows) {
      if (v == null || v === "") continue;
      const tr = el("tr"); tr.appendChild(el("th", null, k)); const td = el("td");
      if (v instanceof G.Node) td.appendChild(v); else td.textContent = String(v);
      tr.appendChild(td); t.appendChild(tr);
    }
    return t;
  }

  function renderPanel() {
    const box = $("#ctEd"); box.textContent = "";
    const c = cur();
    if (!c) { box.appendChild(el("p", "hm-hint", "No controls found.")); return; }
    if (!DRAFT || DRAFT.id !== c.id) resetDraft(c);
    const p = el("div", "sd-panel"); p.id = "ctPanel"; p.dataset.id = c.id;

    const head = el("div", "pe-head sd-head");
    const hl = el("div", "sd-head-l");
    hl.appendChild(el("h1", "sd-title", DRAFT.name || c.name || c.id));
    const sub = el("p", "pe-sub sd-model");
    sub.appendChild(doc().createTextNode([c.id, c.model || c.type_label].filter(Boolean).join(" · ") + " · "));
    sub.appendChild(el("span", "hm-badge st-" + c.status, statusText(c)));
    hl.appendChild(sub);
    head.appendChild(hl);
    const acts = el("div", "pe-actions sd-actions");
    const back = el("a", "sm navbtn", "Back to Home"); back.href = "home.html"; back.id = "ctBackHome";
    back.onclick = async (ev) => { if (!isDirty()) return; ev.preventDefault(); if (await confirmLeave()) { LEAVE_OK = true; location.href = "home.html"; } };
    const sv = el("button", "sm primary", "Save changes"); sv.type = "button"; sv.id = "ctSaveBtn"; sv.onclick = saveChanges;
    const cc = el("button", "sm", "Cancel"); cc.type = "button"; cc.id = "ctCancelBtn"; cc.title = "Discard unsaved changes"; cc.onclick = cancelChanges;
    acts.append(back, sv, cc);
    head.appendChild(acts);
    p.appendChild(head);
    const msg = el("div", "pe-status sd-status"); msg.id = "ctSaveMsg"; msg.setAttribute("role", "status"); p.appendChild(msg);

    /* 1. Name & enabled */
    const s1 = card(1, "Name & enabled", "name");
    const g = el("div", "sd-grid sd-grid-name");
    const nm = el("input"); nm.type = "text"; nm.id = "ctName"; nm.maxLength = 48; nm.value = DRAFT.name; nm.placeholder = c.default_name || "";
    nm.oninput = () => { DRAFT.name = nm.value; const h = $("#ctPanel h1"); if (h) h.textContent = nm.value.trim() || c.default_name || c.id; markDirty(); };
    const f = el("label", "sd-f"); f.appendChild(el("span", "sd-fl", "Display name")); f.appendChild(nm);
    g.appendChild(f);
    const en = el("input"); en.type = "checkbox"; en.id = "ctEnabled"; en.checked = DRAFT.enabled;
    en.onchange = () => { DRAFT.enabled = en.checked; markDirty(); };
    const ef = el("label", "sd-f sd-check"); ef.appendChild(en); ef.appendChild(el("span", null, "Enabled"));
    g.appendChild(ef);
    s1.appendChild(g);
    p.appendChild(s1);

    /* 2. Device */
    const s2 = card(2, "Device", "device");
    let pageLink = null;
    if (c.page) { pageLink = el("a", null, c.page); pageLink.href = c.page; }
    s2.appendChild(kv([
      ["Control ID", c.id],
      ["Type", c.type_label || c.type],
      ["Hardware", (c.manifest && c.manifest.model) || c.model],
      ["Output", c.manifest && c.manifest.gpio ? c.manifest.gpio + (c.manifest.header_pin != null ? " (header pin " + c.manifest.header_pin + ")" : "") : ""],
      ["Supply", c.manifest && c.manifest.supply_v != null ? c.manifest.supply_v + " V" : ""],
      ["Software", c.manifest && c.manifest.software ? c.manifest.software : (c.source_kind ? c.source_kind.replace("_", " ") : "")],
      ["Status", statusText(c)],
      ["Manifest", c.manifest ? "controllers/" + c.id + "/manifest.json" : ""],
      ["Control page", pageLink || "none"],
      ["Shown on Home", c.visible === false ? "no" : "yes"],
    ]));
    if (c.manifest && c.manifest.summary) s2.appendChild(el("p", "hm-hint ct-sum", c.manifest.summary));
    if (c.manifest && Array.isArray(c.manifest.circuit) && c.manifest.circuit.length) {
      s2.appendChild(el("h4", "sd-h4", "Circuit"));
      const ul = el("ul", "sd-ul");
      c.manifest.circuit.forEach((x) => ul.appendChild(el("li", null, x)));
      s2.appendChild(ul);
    }
    p.appendChild(s2);

    /* 3. Wiring (t151u) */
    const sw = card(3, "Wiring", "wiring");
    const pins = (c.manifest && Array.isArray(c.manifest.pins)) ? c.manifest.pins : [];
    if (pins.length) {
      const t = el("table", "sd-tbl sd-pins");
      const hr = el("tr"); ["Header pin", "SoC GPIO", "Signal", "Notes"].forEach((x) => hr.appendChild(el("th", null, x)));
      const th = el("thead"); th.appendChild(hr); t.appendChild(th);
      const tb = el("tbody");
      pins.forEach((x) => {
        const tr = el("tr");
        [x.header_pin == null ? "–" : x.header_pin, x.gpio || "–", x.signal, x.bus_fn || x.wire || ""].forEach((v) => tr.appendChild(el("td", null, v == null ? "–" : String(v))));
        tb.appendChild(tr);
      });
      t.appendChild(tb);
      sw.appendChild(t);
    } else {
      sw.appendChild(el("p", "hm-hint", "No wiring information (controllers/" + c.id + "/manifest.json)."));
    }
    p.appendChild(sw);

    /* 4. Commands */
    const s3 = card(4, "Commands", "commands");
    const d = c.detail;
    if (c.type === "ir_ac" && d) {
      const s = d.last_state || {};
      s3.appendChild(kv([
        ["Brand", d.brand],
        ["Last state", d.last_send_ts ? [s.power, s.mode, s.set != null ? s.set + " °C" : "", s.fan ? "fan " + s.fan : ""].filter(Boolean).join(" · ") : "nothing sent yet"],
        ["Automation", d.scheduler && d.scheduler.running ? "running" : "stopped"],
        ["Mode", d.dry_run ? "dry-run (commands are only logged)" : ""],
      ]));
    } else {
      s3.appendChild(el("p", "hm-hint", "No commands yet."));
    }
    if (c.page) {
      const foot = el("div", "hm-foot");
      const a = el("a", "sm navbtn", "Open " + (c.type_label || "control page")); a.href = c.page;
      foot.appendChild(a); s3.appendChild(foot);
    }
    p.appendChild(s3);

    box.appendChild(p);
    markDirty();
  }

  function wire() {
    const on = (id, ev, fn) => { const e = document.getElementById(id); if (e) e.addEventListener(ev, fn); };
    on("ctPageAbout", "click", () => openAbout("page"));
    on("ctAboutClose", "click", closeAbout);
    on("ctAboutOk", "click", closeAbout);
    on("ctAboutModal", "click", (e) => { if (e.target === $("#ctAboutModal")) closeAbout(); });
    on("ctLeaveStay", "click", () => closeLeave(false));
    on("ctLeaveDiscard", "click", () => closeLeave(true));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") { if (LEAVE_RES) closeLeave(false); else closeAbout(); } });
    document.addEventListener("click", async (e) => {
      const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
      if (!a || a.target === "_blank" || !isDirty() || LEAVE_OK) return;
      if (a.id === "ctBackHome") return;
      e.preventDefault();
      if (await confirmLeave()) { LEAVE_OK = true; location.href = a.href; }
    }, true);
    window.addEventListener("beforeunload", (e) => { if (isDirty() && !LEAVE_OK) { e.preventDefault(); e.returnValue = ""; } });
    load();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})(window);
