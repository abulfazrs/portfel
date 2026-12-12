/* Əvvəl internet (yeni versiya dərhal gəlsin), alınmasa son saxlanmış nüsxə. Kənar saytlara toxunmur. */
const CACHE = "portfel-v1", FILES = ["./", "index.html", "app.js", "data.json", "manifest.webmanifest", "icon-192.png", "icon-512.png", "apple-touch-icon.png"];
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES))); });
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url); if (e.request.method !== "GET" || u.origin !== location.origin) return;
  e.respondWith((async () => {
    const c = await caches.open(CACHE);
    try { const r = await fetch(e.request, { cache: "no-cache" }); if (r.ok) c.put(u.pathname, r.clone()); return r; }
    catch (err) { return (await c.match(u.pathname)) || (e.request.mode === "navigate" ? await c.match("./") : null) || Response.error(); }
  })());
});
