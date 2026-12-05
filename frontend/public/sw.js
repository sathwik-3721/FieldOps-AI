/* FieldOps service worker: lets the app open with no signal.
 * - Page loads: network first, falling back to the cached shell.
 * - Hashed build assets (/assets/*): cache first. They never change under the same name.
 * - Google Fonts: cache first.
 * - /api, /ws and /health are never touched: offline data lives in IndexedDB, not here. */
const SHELL = "fieldops-shell-v1";
const FONTS = "fieldops-fonts-v1";

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL);
      const res = await fetch("/", { cache: "no-store" });
      const html = await res.clone().text();
      await cache.put("/", res);
      const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]);
      await cache.addAll([...new Set([...assets, "/manifest.webmanifest", "/icon.svg"])]);
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keep = new Set([SHELL, FONTS]);
      for (const key of await caches.keys()) if (!keep.has(key)) await caches.delete(key);
      await self.clients.claim();
    })(),
  );
});

async function cacheFirst(cacheName, request) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request);
  if (hit) return hit;
  const res = await fetch(request);
  if (res.ok || res.type === "opaque") await cache.put(request, res.clone());
  return res;
}

async function shellNetworkFirst(request) {
  const cache = await caches.open(SHELL);
  try {
    const res = await fetch(request);
    if (res.ok) await cache.put("/", res.clone());
    return res;
  } catch {
    return (await cache.match("/")) ?? Response.error();
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  if (url.hostname === "fonts.googleapis.com" || url.hostname === "fonts.gstatic.com") {
    event.respondWith(cacheFirst(FONTS, request));
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (/^\/(api|ws|health)(\/|$)/.test(url.pathname)) return;

  if (request.mode === "navigate") {
    event.respondWith(shellNetworkFirst(request));
  } else if (url.pathname.startsWith("/assets/")) {
    event.respondWith(cacheFirst(SHELL, request));
  } else if (url.pathname === "/manifest.webmanifest" || url.pathname === "/icon.svg") {
    event.respondWith(cacheFirst(SHELL, request));
  }
});
