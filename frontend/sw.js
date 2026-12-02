// MailMate service worker — enables "install as app". Designed to NEVER hang:
// it tries the network first, but falls back to the cached shell quickly if the
// (free-tier) server is slow to wake, so the app always renders.
const CACHE = "mailmate-v2";
const SHELL = [
  "/", "/styles.css", "/app.js",
  "/manifest.json", "/icon-192.png", "/icon-512.png",
];

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL).catch(() => {})));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Network-first with a short timeout → fall back to cache so we never freeze.
function networkFirst(req, timeoutMs) {
  return new Promise((resolve) => {
    let settled = false;
    const timer = setTimeout(() => {
      caches.match(req).then((cached) => { if (cached && !settled) { settled = true; resolve(cached); } });
    }, timeoutMs);
    fetch(req)
      .then((res) => {
        if (settled) return;
        settled = true; clearTimeout(timer);
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
        resolve(res);
      })
      .catch(() => {
        if (settled) return;
        settled = true; clearTimeout(timer);
        caches.match(req).then((cached) => resolve(cached || Response.error()));
      });
  });
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin) return;   // only our own site
  // Mail data + login must ALWAYS be live — never cache these.
  if (url.pathname.startsWith("/api/") || url.pathname === "/login") return;
  if (e.request.method !== "GET") return;
  e.respondWith(networkFirst(e.request, 3500));
});
