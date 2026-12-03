// The service worker makes ea installable and opens its shell without a network.
// It never touches the daemon's API or its stream: those are always live.
const SHELL = "ea-shell-v1";
const API = ["/threads", "/agent", "/health", "/openapi.json", "/docs"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL)
      .then((cache) => cache.addAll(["/", "/manifest.webmanifest"])),
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((k) => k !== SHELL).map((k) => caches.delete(k)),
        ),
      ),
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (
    request.method !== "GET" ||
    url.origin !== self.location.origin ||
    API.some((p) => url.pathname === p || url.pathname.startsWith(p + "/"))
  ) {
    return;
  }
  // Network first, so a new build shows at once; the cache is only for being offline.
  event.respondWith(
    fetch(request)
      .then((response) => {
        const copy = response.clone();
        void caches.open(SHELL).then((cache) => cache.put(request, copy));
        return response;
      })
      .catch(() =>
        caches.match(request).then((hit) => hit ?? caches.match("/")),
      ),
  );
});
