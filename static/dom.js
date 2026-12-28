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
    const r = await authFetch(url, {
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

  /**
   * Show a non-blocking toast notification (Phase 3).
   * kind: "info" | "ok" | "err" (default "info"), auto-dismisses after durationMs (~3000 ms).
   */
  function toast(msg, kind, durationMs) {
    if (typeof document === "undefined" || !document.body) return null;
    const k = kind === "ok" || kind === "err" ? kind : "info";
    const ms = typeof durationMs === "number" && durationMs > 0 ? durationMs : 3000;
    let stack = document.getElementById("roomiot-toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.id = "roomiot-toast-stack";
      stack.setAttribute("role", "status");
      stack.setAttribute("aria-live", "polite");
      document.body.appendChild(stack);
    }
    const item = document.createElement("div");
    item.className = "ri-toast ri-toast-" + k;
    item.textContent = String(msg == null ? "" : msg);
    stack.appendChild(item);
    setTimeout(function () {
      item.classList.add("ri-toast-out");
      setTimeout(function () {
        if (item.parentNode) item.parentNode.removeChild(item);
      }, 220);
    }, ms);
    return item;
  }


  const TOKEN_KEY = "roomiot_token";
  const WRITE_METHODS = { POST: 1, PUT: 1, DELETE: 1, PATCH: 1 };

  function sessionStore() {
    try {
      if (typeof sessionStorage !== "undefined") return sessionStorage;
    } catch (e) {}
    try {
      if (G && G.sessionStorage) return G.sessionStorage;
    } catch (e) {}
    return null;
  }

  function getToken() {
    const s = sessionStore();
    if (!s) return "";
    try { return s.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; }
  }

  function setToken(t) {
    const s = sessionStore();
    if (!s) return;
    try {
      if (t == null || String(t) === "") s.removeItem(TOKEN_KEY);
      else s.setItem(TOKEN_KEY, String(t));
    } catch (e) {}
  }

  function methodOf(opts) {
    return String((opts && opts.method) || "GET").toUpperCase();
  }

  function headerHas(headers, name) {
    if (!headers) return false;
    const want = name.toLowerCase();
    if (typeof Headers !== "undefined" && headers instanceof Headers) return headers.has(name);
    if (Array.isArray(headers)) return headers.some((pair) => String(pair[0]).toLowerCase() === want);
    return Object.keys(headers).some((k) => k.toLowerCase() === want);
  }

  function withTokenHeader(opts, token) {
    const o = Object.assign({}, opts || {});
    if (!token) return o;
    const src = o.headers;
    if (headerHas(src, "X-RoomIoT-Token") || headerHas(src, "Authorization")) return o;
    if (typeof Headers !== "undefined" && src instanceof Headers) {
      const h = new Headers(src);
      h.set("X-RoomIoT-Token", token);
      o.headers = h;
    } else if (Array.isArray(src)) {
      o.headers = src.concat([["X-RoomIoT-Token", token]]);
    } else {
      o.headers = Object.assign({}, src || {}, { "X-RoomIoT-Token": token });
    }
    return o;
  }

  let tokenPrompt = null;

  function promptWriteToken() {
    if (typeof document === "undefined" || !document.body) return Promise.resolve(null);
    if (tokenPrompt) return tokenPrompt;
    tokenPrompt = new Promise((resolve) => {
      const prev = document.activeElement;
      const back = el("div", { class: "ri-token-modal", role: "dialog", "aria-modal": "true", "aria-labelledby": "riTokenTitle" });
      const box = el("div", "ri-token-box");
      const head = el("div", "ri-token-head");
      const title = el("h3", null, "Write token");
      title.id = "riTokenTitle";
      head.appendChild(title);
      const label = el("label", "ri-token-label", "Token");
      const input = el("input", { type: "password", id: "riTokenInput", autocomplete: "off", spellcheck: "false" });
      label.appendChild(input);
      const err = el("p", "ri-token-err");
      err.hidden = true;
      const foot = el("div", "ri-token-foot");
      const cancel = el("button", { type: "button", class: "sm" }, "Cancel");
      const save = el("button", { type: "button", class: "sm primary" }, "Save & Retry");
      foot.appendChild(cancel);
      foot.appendChild(save);
      box.appendChild(head);
      box.appendChild(label);
      box.appendChild(err);
      box.appendChild(foot);
      back.appendChild(box);
      document.body.appendChild(back);

      function finish(value) {
        document.removeEventListener("keydown", onKey, true);
        if (back.parentNode) back.parentNode.removeChild(back);
        tokenPrompt = null;
        if (prev && typeof prev.focus === "function") {
          try { prev.focus(); } catch (e) {}
        }
        resolve(value);
      }
      function submit() {
        const v = input.value;
        if (!v) {
          err.hidden = false;
          err.textContent = "Enter the write token.";
          input.focus();
          return;
        }
        finish(v);
      }
      function onKey(e) {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          finish(null);
        } else if (e.key === "Enter" && back.contains(e.target)) {
          e.preventDefault();
          e.stopPropagation();
          submit();
        }
      }
      cancel.addEventListener("click", () => finish(null));
      save.addEventListener("click", submit);
      back.addEventListener("click", (e) => { if (e.target === back) finish(null); });
      document.addEventListener("keydown", onKey, true);
      setTimeout(() => { try { input.focus(); } catch (e) {} }, 0);
    });
    return tokenPrompt;
  }

  /**
   * fetch() wrapper for optional ROOMIOT_TOKEN write protection.
   * Write methods attach X-RoomIoT-Token from sessionStorage when a token is stored.
   * A 401 on a write opens a token prompt, stores the entered token, and retries once.
   */
  async function authFetch(url, opts) {
    const base = opts ? Object.assign({}, opts) : {};
    const write = !!WRITE_METHODS[methodOf(base)];
    const firstOpts = write ? withTokenHeader(base, getToken()) : base;
    const r = await fetch(url, firstOpts);
    if (!write || r.status !== 401) return r;
    const entered = await promptWriteToken();
    if (entered == null) return r;
    setToken(entered);
    const retry = await fetch(url, withTokenHeader(base, entered));
    if (retry.status === 401) {
      setToken("");
      toast("Write token rejected.", "err");
    }
    return retry;
  }

  const api = { el, fmtVal, ago, apiJson, toast, getToken, setToken, authFetch };
  G.RoomIoTDom = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
