/* Shared zero-build DOM & fetch utilities for Room IoT frontend (Phase 2). */
(function (G) {
  "use strict";

  /**
   * Create a DOM element.
   * Supports both shorthand el(tag, className, ...children) and el(tag, attrsObj, ...children).
   */
  function el(tag, attrsOrCls) {
    const e = document.createElement(tag);
    if (typeof attrsOrCls === "string") {
      if (attrsOrCls) e.className = attrsOrCls;
    } else if (attrsOrCls && typeof attrsOrCls === "object") {
      for (const k of Object.keys(attrsOrCls)) {
        const v = attrsOrCls[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === "class" || k === "className") e.className = String(v);
        else if (k === "dataset" && typeof v === "object") {
          for (const dk of Object.keys(v)) e.dataset[dk] = String(v[dk]);
        } else if (k === "style" && typeof v === "object") {
          Object.assign(e.style, v);
        } else if (k.startsWith("on") && typeof v === "function") {
          e.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (v === true) {
          e.setAttribute(k, "");
        } else {
          e.setAttribute(k, String(v));
        }
      }
    }
    for (let i = 2; i < arguments.length; i++) {
      const c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      if (typeof c === "object" && typeof c.nodeType === "number") e.appendChild(c);
      else if (Array.isArray(c)) {
        for (const item of c) {
          if (item === null || item === undefined || item === false) continue;
          if (typeof item === "object" && typeof item.nodeType === "number") e.appendChild(item);
          else e.appendChild(document.createTextNode(String(item)));
        }
      } else {
        e.appendChild(document.createTextNode(String(c)));
      }
    }
    return e;
  }

  /** Format a numeric or string reading value cleanly. */
  function fmtVal(v, digits) {
    if (v === null || v === undefined) return "\u2013";
    if (typeof v === "string") return v;
    if (typeof v === "number") {
      if (!Number.isFinite(v)) return "\u2013";
      return digits != null ? v.toFixed(digits) : String(v);
    }
    return String(v);
  }

  /**
   * Format an elapsed duration (seconds) or Unix epoch timestamp (seconds > 1e9) as relative time.
   */
  function ago(secOrTs) {
    if (secOrTs == null || !Number.isFinite(secOrTs)) return "\u2013";
    let s = secOrTs;
    if (s > 1e9) s = Math.floor(Date.now() / 1000) - s;
    s = Math.max(0, Math.round(s));
    if (s < 60) return s + "s ago";
    if (s < 3600) return Math.floor(s / 60) + "m " + (s % 60) + "s ago";
    return Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m ago";
  }

  /**
   * Consistent JSON fetch helper.
   * Supports both apiJson(url, { method, body, headers, signal, cache })
   * and shorthand apiJson(url, method, body).
   */
  async function apiJson(url, optsOrMethod, maybeBody) {
    let method = "GET";
    let body;
    let headers;
    let signal;
    let cache = "no-store";
    if (typeof optsOrMethod === "string") {
      method = optsOrMethod || "GET";
      body = maybeBody;
    } else if (optsOrMethod && typeof optsOrMethod === "object") {
      method = optsOrMethod.method || "GET";
      body = optsOrMethod.body;
      headers = optsOrMethod.headers;
      signal = optsOrMethod.signal;
      if (optsOrMethod.cache) cache = optsOrMethod.cache;
    }
    const hdrs = Object.assign({}, headers || {});
    let payload;
    if (body !== undefined && body !== null) {
      if (typeof body === "string" || (typeof FormData !== "undefined" && body instanceof FormData)) {
        payload = body;
      } else {
        if (!hdrs["Content-Type"]) hdrs["Content-Type"] = "application/json";
        payload = JSON.stringify(body);
      }
    }
    const r = await fetch(url, {
      method,
      cache,
      headers: Object.keys(hdrs).length ? hdrs : undefined,
      body: payload,
      signal,
    });
    let j = null;
    try {
      j = await r.json();
    } catch (e) {
      j = { ok: false, error: "HTTP " + r.status };
    }
    if (!r.ok && j && j.ok !== false) j.ok = false;
    if (!r.ok && j && !j.error) j.error = "HTTP " + r.status;
    return j;
  }

  const api = { el, fmtVal, ago, apiJson };
  G.RoomIoTDom = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
