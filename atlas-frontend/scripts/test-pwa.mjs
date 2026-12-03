import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import vm from "node:vm";

const source = await readFile(new URL("../public/sw.js", import.meta.url), "utf8");
const origin = "https://atlas.korsakovgroup.com";

function harness({ online = true } = {}) {
  const listeners = new Map();
  const stored = new Map();
  const cacheNames = new Set(["unrelated-app-cache", "atlas-connection-old", "atlas-connection-v1"]);
  const network = [];
  const cache = {
    put: async (key, value) => { stored.set(key, value.clone()); },
    match: async (key) => stored.get(key)?.clone(),
  };
  const context = {
    URL, Response, Set, Promise,
    Request: class extends Request {
      constructor(input, init) { super(new URL(input, origin), init); }
    },
    self: {
      location: { origin },
      clients: { claim: async () => {} },
      addEventListener: (type, handler) => listeners.set(type, handler),
    },
    caches: {
      open: async (name) => { cacheNames.add(name); return cache; },
      keys: async () => [...cacheNames],
      delete: async (name) => cacheNames.delete(name),
    },
    fetch: async (request) => {
      network.push(request);
      if (!online && new URL(request.url).pathname !== "/offline.html") throw new TypeError("Network unavailable");
      const text = new URL(request.url).pathname === "/offline.html" ? "connection page" : "private trip";
      return new Response(text, { headers: { "Content-Type": "text/html" } });
    },
  };
  vm.runInNewContext(source, context);
  return {
    stored, cacheNames, network,
    async lifecycle(type) {
      let task;
      listeners.get(type)({ waitUntil(promise) { task = promise; } });
      await task;
    },
    request(path, { method = "GET", mode = "navigate" } = {}) {
      let response;
      listeners.get("fetch")({
        request: { url: new URL(path, origin).href, method, mode },
        respondWith(promise) { response = promise; },
      });
      return response;
    },
  };
}

test("the only stored response is the public connection page", async () => {
  const worker = harness();
  await worker.lifecycle("install");
  assert.equal(worker.network[0].credentials, "omit");
  assert.equal(worker.network[0].cache, "reload");
  assert.equal(await (await worker.request("/trip?private=example")).text(), "private trip");
  assert.deepEqual([...worker.stored.keys()], ["/offline.html"]);
});

test("failed trip navigation shows a useful fallback without persisting the trip", async () => {
  const worker = harness({ online: false });
  await worker.lifecycle("install");
  for (const path of ["/", "/trip", "/import", "/attention", "/booking/example", "/transfer/tashkent-airport-samarkand"]) {
    assert.equal(await (await worker.request(path)).text(), "connection page");
  }
  assert.deepEqual([...worker.stored.keys()], ["/offline.html"]);
});

test("API calls, token URLs, posts and external providers are never intercepted", () => {
  const worker = harness({ online: false });
  for (const path of ["/demo/trip", "/demo/import/pdf", "/demo/trip/private-token", "/demo/plan/route", "/demo/sample", "/demo/reset", "/revenue/view", "/.well-known/assetlinks.json", "https://partner.example/"]) {
    assert.equal(worker.request(path), undefined, path);
  }
  assert.equal(worker.request("/trip", { mode: "cors" }), undefined);
  assert.equal(worker.request("/import", { method: "POST" }), undefined);
  assert.equal(worker.network.length, 0);
});

test("updating the worker does not delete another application's cache", async () => {
  const worker = harness();
  await worker.lifecycle("install");
  await worker.lifecycle("activate");
  assert.ok(worker.cacheNames.has("unrelated-app-cache"));
  assert.ok(!worker.cacheNames.has("atlas-connection-old"));
  assert.ok(!worker.cacheNames.has("atlas-connection-v1"));
  assert.ok(worker.cacheNames.has("atlas-connection-v2"));
});

test("fallback remains useful if browser storage was evicted", async () => {
  const worker = harness({ online: false });
  const response = await worker.request("/trip");
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("Cache-Control"), "no-store");
  assert.match(await response.text(), /internet connection/);
});
