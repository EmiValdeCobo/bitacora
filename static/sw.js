// Service worker: guarda solo la "cáscara" de la app (HTML, CSS, JS, íconos) para abrir rápido.
// Nunca guarda /api/: los datos siempre vienen del servidor con tu sesión.
const VERSION = "bitacora-v1";
const CASCARA = [
  "/", "/static/estilo.css", "/static/logo.svg", "/static/js/tema.js", "/static/js/main.js", "/static/js/comun.js",
  "/static/js/api.js", "/static/js/estado.js", "/static/js/lista.js", "/static/js/formulario.js",
  "/static/js/cuenta.js", "/static/js/acceso.js", "/static/js/portadas.js",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(CASCARA)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/c/")) return;
  // Red primero (siempre lo más nuevo); si no hay conexión, lo guardado
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        if (r.ok) { const copia = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copia)); }
        return r;
      })
      .catch(() => caches.match(e.request).then((r) => r || caches.match("/"))),
  );
});
