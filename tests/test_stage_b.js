/* Stage B: RoomIoTDom authFetch / sessionStorage token behavior (no browser). */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "dom.js"), "utf8");

function makeStorage() {
  const s = {};
  return {
    getItem(k) { return Object.prototype.hasOwnProperty.call(s, k) ? s[k] : null; },
    setItem(k, v) { s[k] = String(v); },
    removeItem(k) { delete s[k]; },
  };
}

function loadDom(fetchImpl, storage) {
  const sandbox = {
    console,
    setTimeout,
    clearTimeout,
    sessionStorage: storage,
    fetch: fetchImpl,
    module: { exports: {} },
    Headers,
  };
  sandbox.globalThis = sandbox;
  sandbox.exports = sandbox.module.exports;
  vm.runInNewContext(src, sandbox, { filename: "dom.js" });
  return sandbox.module.exports;
}

(async () => {
  const storage = makeStorage();
  const calls = [];
  const api = loadDom(async (url, opts) => {
    calls.push({ url, opts: opts || {} });
    return { status: 200, ok: true, json: async () => ({ ok: true }) };
  }, storage);

  assert.strictEqual(typeof api.getToken, "function");
  assert.strictEqual(typeof api.setToken, "function");
  assert.strictEqual(typeof api.authFetch, "function");
  assert.strictEqual(api.getToken(), "");

  api.setToken("abc");
  assert.strictEqual(api.getToken(), "abc");
  assert.strictEqual(storage.getItem("roomiot_token"), "abc");

  await api.authFetch("/hub/alerts", { method: "GET" });
  assert.strictEqual(calls.length, 1);
  const getHeaders = calls[0].opts.headers;
  assert.ok(!getHeaders || !getHeaders["X-RoomIoT-Token"]);

  await api.authFetch("/hub/alerts", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  const post = calls[1];
  assert.strictEqual(post.opts.headers["X-RoomIoT-Token"], "abc");
  assert.strictEqual(post.opts.headers["Content-Type"], "application/json");

  await api.authFetch("/hub/alerts/x", { method: "PUT" });
  assert.strictEqual(calls[2].opts.headers["X-RoomIoT-Token"], "abc");
  await api.authFetch("/hub/alerts/x", { method: "DELETE" });
  assert.strictEqual(calls[3].opts.headers["X-RoomIoT-Token"], "abc");

  api.setToken("");
  assert.strictEqual(api.getToken(), "");
  await api.authFetch("/hub/alerts", { method: "POST" });
  const bare = calls[4].opts.headers;
  assert.ok(!bare || !bare["X-RoomIoT-Token"]);

  let n401 = 0;
  const api401 = loadDom(async () => {
    n401 += 1;
    return { status: 401, ok: false, json: async () => ({ ok: false, error: "unauthorized" }) };
  }, makeStorage());
  const r = await api401.authFetch("/hub/alerts", { method: "POST", body: "{}" });
  assert.strictEqual(r.status, 401);
  assert.strictEqual(n401, 1);

  const st2 = makeStorage();
  const seen = [];
  const api2 = loadDom(async (url, opts) => {
    seen.push(opts || {});
    return { status: 200, ok: true, json: async () => ({ ok: true, url }) };
  }, st2);
  api2.setToken("tok2");
  const j = await api2.apiJson("/hub/alerts", "POST", { name: "n" });
  assert.strictEqual(j.ok, true);
  assert.strictEqual(seen[0].headers["X-RoomIoT-Token"], "tok2");

  const html = fs.readFileSync(path.join(__dirname, "..", "static", "sensors.html"), "utf8");
  assert.ok(html.includes('id="sdAlerts"'));
  assert.ok(html.includes("+ Rule"));
  const sensors = fs.readFileSync(path.join(__dirname, "..", "static", "sensors.js"), "utf8");
  assert.ok(sensors.includes("/hub/alerts"));
  assert.ok(!/\beval\s*\(/.test(sensors));

  console.log("stage_b js ok");
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
