// Réseau d'abord ; la coquille reste disponible hors ligne. L'API n'est jamais mise en cache.
const SHELL = ["/", "/static/style.css", "/static/app.js", "/static/manifest.json"];
self.addEventListener("install", e => e.waitUntil(caches.open("v1").then(c => c.addAll(SHELL))));
self.addEventListener("fetch", e => {
  if (e.request.method === "GET" && SHELL.includes(new URL(e.request.url).pathname))
    e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
