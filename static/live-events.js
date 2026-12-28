/* Shared visibility-aware Server-Sent Events (/hub/events) client with polling fallback. */
(function (G) {
  "use strict";

  const subs = new Set();
  let es = null;
  let connected = false;
  let reconnectTimer = null;
  let reconnectDelay = 2000;
  let visWired = false;

  function isHidden() {
    return typeof document !== "undefined" && Boolean(document.hidden);
  }

  function clearReconnect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function stopFallback(sub) {
    if (sub._fbTimer) {
      clearInterval(sub._fbTimer);
      sub._fbTimer = null;
    }
  }

  function startFallback(sub) {
    if (sub._fbTimer || isHidden() || !sub.fallbackMs) return;
    sub._fbTimer = setInterval(() => {
      if (!isHidden() && !connected) sub.trigger({ type: "poll", data: {} });
    }, sub.fallbackMs);
  }

  function syncFallbacks() {
    for (const sub of subs) {
      if (connected || isHidden()) stopFallback(sub);
      else startFallback(sub);
    }
  }

  function closeStream() {
    clearReconnect();
    connected = false;
    if (es) {
      try { es.close(); } catch (_) {}
      es = null;
    }
  }

  function dispatch(type, raw) {
    let data = {};
    if (raw) {
      try { data = JSON.parse(raw); } catch (_) { data = { raw }; }
    }
    for (const sub of subs) {
      if (!sub.events || sub.events.includes(type)) {
        sub.trigger({ type, data });
      }
    }
  }

  function scheduleReconnect() {
    if (reconnectTimer || isHidden() || subs.size === 0) return;
    const wait = reconnectDelay;
    reconnectDelay = Math.min(reconnectDelay * 2, 30000);
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, wait);
  }

  function connect() {
    if (es || isHidden() || subs.size === 0) return;
    if (typeof G.EventSource !== "function") {
      connected = false;
      syncFallbacks();
      return;
    }
    clearReconnect();
    try {
      es = new G.EventSource("/hub/events");
    } catch (_) {
      es = null;
      connected = false;
      syncFallbacks();
      scheduleReconnect();
      return;
    }
    es.onopen = () => {
      connected = true;
      reconnectDelay = 2000;
      syncFallbacks();
    };
    es.addEventListener("sample", (e) => dispatch("sample", e.data));
    es.addEventListener("config", (e) => dispatch("config", e.data));
    es.onerror = () => {
      closeStream();
      syncFallbacks();
      scheduleReconnect();
    };
  }

  function onVisibility() {
    if (isHidden()) {
      closeStream();
      syncFallbacks();
    } else if (subs.size > 0) {
      reconnectDelay = 2000;
      connect();
      syncFallbacks();
      for (const sub of subs) {
        sub.trigger({ type: "visible", data: {} });
      }
    }
  }

  function wireVisibility() {
    if (visWired || typeof document === "undefined") return;
    visWired = true;
    document.addEventListener("visibilitychange", onVisibility);
  }

  function subscribe(handler, opts) {
    const o = opts || {};
    const debounceMs = typeof o.debounceMs === "number" ? o.debounceMs : 500;
    const fallbackMs = typeof o.fallbackMs === "number" ? o.fallbackMs : 30000;
    const events = Array.isArray(o.events) ? o.events : null;
    const sub = {
      handler,
      events,
      fallbackMs,
      _fbTimer: null,
      _debTimer: null,
      trigger(ev) {
        if (isHidden()) return;
        if (debounceMs <= 0) {
          try { handler(ev); } catch (_) {}
          return;
        }
        if (sub._debTimer) clearTimeout(sub._debTimer);
        sub._debTimer = setTimeout(() => {
          sub._debTimer = null;
          if (!isHidden()) {
            try { handler(ev); } catch (_) {}
          }
        }, debounceMs);
      },
    };
    subs.add(sub);
    wireVisibility();
    if (!isHidden()) {
      connect();
      syncFallbacks();
    }
    return function unsubscribe() {
      stopFallback(sub);
      if (sub._debTimer) clearTimeout(sub._debTimer);
      subs.delete(sub);
      if (subs.size === 0) closeStream();
    };
  }

  const api = {
    subscribe,
    isConnected: () => connected,
    _close: closeStream,
  };
  G.RoomIoTLive = api;
  if (typeof module !== "undefined") module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
