// Portadas subidas: se piden con el token solo cuando la tarjeta aparece en pantalla.
// La URL lleva ?v=<versión>, así el navegador las guarda en caché y no se descargan otra vez.
import { pedir } from "./api.js";

const urls = new Map(); // "id:version" -> Promise<objectURL|null>

function cargar(id, version) {
  const clave = `${id}:${version}`;
  if (!urls.has(clave)) {
    urls.set(clave, pedir(`/api/registros/${id}/portada?v=${encodeURIComponent(version)}`)
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => (b ? URL.createObjectURL(b) : null))
      .catch(() => { urls.delete(clave); return null; }));
  }
  return urls.get(clave);
}

const observador = "IntersectionObserver" in window
  ? new IntersectionObserver((entradas) => {
    for (const e of entradas) {
      if (!e.isIntersecting) continue;
      observador.unobserve(e.target);
      mostrar(e.target);
    }
  }, { rootMargin: "300px" })
  : null;

function mostrar(caja) {
  const { id, version } = caja.dataset;
  cargar(id, version).then((url) => {
    if (url && caja.isConnected && !caja.querySelector("img")) caja.append(Object.assign(document.createElement("img"), { src: url, alt: "", decoding: "async" }));
  });
}

/** Pone la portada en `caja` (un .portada) cuando sea visible. */
export function ponerPortada(caja, r) {
  if (r.portada_subida) {
    caja.dataset.id = r.id;
    caja.dataset.version = r.portada_version || "1";
    if (observador) observador.observe(caja); else mostrar(caja);
  } else if (r.portada) {
    const img = Object.assign(document.createElement("img"), { src: r.portada, alt: "", loading: "lazy", decoding: "async", referrerPolicy: "no-referrer" });
    img.onerror = () => img.remove();
    caja.append(img);
  }
}

export function limpiarPortadas() {
  for (const p of urls.values()) p.then((u) => u && URL.revokeObjectURL(u));
  urls.clear();
}
