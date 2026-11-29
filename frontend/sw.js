// MailMate service worker — enables "install as app" and basic offline shell.
const CACHE = "mailmate-v1";
const SHELL = [
  "/", "/index.html", "/styles.css", "/app.js",
  "/manifest.json", "/icon-192.png", "/icon-512.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL).catch(() => {})));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  // Drop old caches on new versions.
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  // NEVER cache API calls or logins — mail data must always be live & private.
  if (url.pathname.startsWith("/api/") || url.pathname === "/login") return;
  if (e.request.method !== "GET") return;
  // Network-first, fall back to cached shell when offline.
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy)).catch(() => {});
        return res;
      })
      .catch(() => caches.match(e.request).then((r) => r || caches.match("/")))
  );
});
