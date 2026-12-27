/* t207u: shared 6-dot drag-to-reorder handle for the Home lists (Sensors, Dashboards, Controls)
   and the management sidebars. Same grip markup, pointer handling (mouse, pen and touch) and drop
   indicator as the dashboard Metrics / Plots / Layouts lists in page-editor.js. */
(function (G) {
  "use strict";
  let dragging = false;

  function makeGrip(label, onDown, onStep) {
    const grip = document.createElement("span");
    grip.className = "pe-grip";
    grip.title = "Drag to reorder";
    grip.setAttribute("role", "button");
    grip.setAttribute("aria-label", "Drag to reorder " + label);
    grip.innerHTML = "<i></i><i></i><i></i><i></i><i></i><i></i>";
    grip.addEventListener("pointerdown", onDown);
    grip.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); });
    if (onStep) {
      /* keyboard fallback for the removed up/down buttons */
      grip.tabIndex = 0;
      grip.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault(); e.stopPropagation();
        onStep(e.key === "ArrowUp" ? -1 : 1);
      });
    }
    return grip;
  }

  /* cfg: { container, itemSelector (reorderable items, each with data-reorder-id), onDrop(fromId, toId, before) } */
  function start(e, itemEl, cfg) {
    if (e.button != null && e.button !== 0) return;
    const body = cfg.container;
    if (!body) return;
    const items = () => [...body.querySelectorAll(cfg.itemSelector)];
    if (items().length < 2) return;
    e.preventDefault();
    e.stopPropagation();
    const grip = e.currentTarget;
    try { grip.setPointerCapture(e.pointerId); } catch (_) {}
    const pid = e.pointerId;
    let target = null;   // { row, before }
    dragging = true;
    itemEl.classList.add("pe-dragging");
    document.body.classList.add("pe-reordering");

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
      if (row && row !== itemEl) row.classList.add(before ? "pe-drop-before" : "pe-drop-after");
      const sc = scrollParent(body);
      if (sc) {
        const sb = sc.getBoundingClientRect();
        if (ev.clientY < sb.top + 30) sc.scrollTop -= 12;
        else if (ev.clientY > sb.bottom - 30) sc.scrollTop += 12;
      }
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
      dragging = false;
      if (!apply || !target || !target.row || target.row === itemEl) return;
      const fromId = itemEl.dataset.reorderId;
      const toId = target.row.dataset.reorderId;
      if (!fromId || !toId || fromId === toId) return;
      cfg.onDrop(fromId, toId, target.before);
    };
    const onUp = (ev) => finish(ev, true);
    const onCancel = (ev) => finish(ev, false);
    grip.addEventListener("pointermove", onMove);
    grip.addEventListener("pointerup", onUp);
    grip.addEventListener("pointercancel", onCancel);
  }

  function scrollParent(el) {
    for (let n = el; n && n !== document.body; n = n.parentElement) {
      const oy = getComputedStyle(n).overflowY;
      if ((oy === "auto" || oy === "scroll") && n.scrollHeight > n.clientHeight) return n;
    }
    return null;
  }

  /* Returns a new id array with fromId moved before/after toId, or null when nothing changes. */
  function moveId(ids, fromId, toId, before) {
    const next = ids.slice();
    const from = next.indexOf(fromId);
    if (from < 0 || next.indexOf(toId) < 0) return null;
    next.splice(from, 1);
    let to = next.indexOf(toId);
    if (!before) to += 1;
    next.splice(to, 0, fromId);
    return next.join("\u0000") === ids.join("\u0000") ? null : next;
  }

  /* Returns a new id array with id moved by delta (-1 / +1), or null when nothing changes. */
  function stepId(ids, id, delta) {
    const i = ids.indexOf(id), j = i + delta;
    if (i < 0 || j < 0 || j >= ids.length) return null;
    const next = ids.slice();
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  }

  function isDragging() { return dragging; }

  /* Re-focus the grip of one item after a re-render (keyboard moves). */
  function focusGrip(container, id) {
    if (!container) return;
    const it = [...container.querySelectorAll("[data-reorder-id]")].find((x) => x.dataset.reorderId === id);
    const g = it && it.querySelector(".pe-grip");
    if (g && g.tabIndex >= 0) g.focus();
  }

  G.RoomReorder = { makeGrip, start, moveId, stepId, isDragging, focusGrip };
})(typeof window !== "undefined" ? window : globalThis);
