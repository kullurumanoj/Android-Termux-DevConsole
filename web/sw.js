"use strict";

// The offline recovery guide was first cached as devconsole-studio-offline-v11; keep this generation newer so updated recovery steps replace stale copies.
const CACHE_NAME = "devconsole-studio-offline-v15";
const OFFLINE_URL = new URL("/offline.html", self.registration.scope).toString();
const RETRY_DELAYS_MS = [350, 800];

function delay(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function fetchNavigationWithRetry(request) {
  let lastError;
  for (let attempt = 0; attempt <= RETRY_DELAYS_MS.length; attempt++) {
    try {
      return await fetch(request);
    } catch (error) {
      lastError = error;
      if (attempt < RETRY_DELAYS_MS.length) {
        await delay(RETRY_DELAYS_MS[attempt]);
      }
    }
  }
  throw lastError;
}

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll([
      new Request(OFFLINE_URL, { cache: "reload" }),
      new Request(new URL("/manifest.webmanifest", self.registration.scope), { cache: "reload" }),
      new Request(new URL("/app-icon.svg", self.registration.scope), { cache: "reload" })
    ]);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys
      .filter(key => key.startsWith("devconsole-studio-offline-") && key !== CACHE_NAME)
      .map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  // Never replay stale API responses, job states, build logs or project profile data.
  if (url.pathname.startsWith("/api/")) return;
  if (request.mode !== "navigate" && url.pathname !== "/") return;

  event.respondWith((async () => {
    try {
      return await fetchNavigationWithRetry(request);
    } catch (_error) {
      const cache = await caches.open(CACHE_NAME);
      const fallback = await cache.match(OFFLINE_URL);
      if (fallback) return fallback;
      return new Response("DevConsole is not running. Open Termux and run: android-devconsole --web", {
        status: 503,
        headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" }
      });
    }
  })());
});
