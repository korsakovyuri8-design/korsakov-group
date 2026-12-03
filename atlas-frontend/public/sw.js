/* Atlas v2: static offline viewer reads an explicitly stale device snapshot. Never cache private pages or API responses. */
const CACHE_PREFIX = "atlas-connection-";
const CACHE_NAME = `${CACHE_PREFIX}v2`;
const OFFLINE_PATH = "/offline.html";
const APP_PAGES = new Set(["/", "/trip", "/discover", "/map", "/import", "/profile", "/attention", "/demo"]);

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const response = await fetch(new Request(OFFLINE_PATH, {
      credentials: "omit",
      cache: "reload",
    }));
    if (!response.ok || !response.headers.get("content-type")?.includes("text/html")) {
      throw new Error("Atlas connection page is unavailable");
    }
    const cache = await caches.open(CACHE_NAME);
    await cache.put(OFFLINE_PATH, response);
  })());
  // Updates wait for open Atlas windows to close; do not replace a worker mid-trip.
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter((name) => name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME)
      .map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // Explicit page allowlist excludes /demo/trip/{token}, /demo/plan/*,
  // revenue endpoints, assets, assetlinks.json and all other API traffic.
  if (!APP_PAGES.has(url.pathname) && !url.pathname.startsWith("/transfer/") && !url.pathname.startsWith("/booking/")) return;

  event.respondWith((async () => {
    try {
      return await fetch(request);
    } catch {
      const cache = await caches.open(CACHE_NAME);
      return await cache.match(OFFLINE_PATH) || new Response(
        "Atlas needs an internet connection. Reconnect and reload this page.",
        { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" } },
      );
    }
  })());
});
