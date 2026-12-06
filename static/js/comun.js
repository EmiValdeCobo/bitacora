// Utilidades compartidas: configuración, DOM y avisos.
const config = JSON.parse(document.getElementById("config").textContent);

export const FIREBASE = config.firebase;
export const TIPOS = Object.fromEntries(config.tipos);
export const ESTADOS = Object.fromEntries(config.estados);
export const SE_VE = ["anime", "serie", "pelicula"];

export const $ = (s) => document.querySelector(s);

export function crear(etiqueta, props = {}, ...hijos) {
  const { dataset, aria, ...resto } = props;
  const e = Object.assign(document.createElement(etiqueta), resto);
  if (dataset) Object.assign(e.dataset, dataset);
  if (aria) for (const [k, v] of Object.entries(aria)) e.setAttribute(`aria-${k}`, v);
  e.append(...hijos.filter((h) => h !== null && h !== undefined && h !== false));
  return e;
}

export const unidad = (tipo) => (SE_VE.includes(tipo) ? "Ep." : "Cap.");
export const unidadLarga = (tipo) => (SE_VE.includes(tipo) ? "episodio" : "capítulo");
export const limpio = (s) => String(s || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export function textoEstado(r) {
  if (r.estado === "en_progreso") return SE_VE.includes(r.tipo) ? "Viendo" : "Leyendo";
  if (r.estado === "completado") return SE_VE.includes(r.tipo) ? "Visto" : "Leído";
  return ESTADOS[r.estado];
}

/** Aviso breve. `accion` = { texto, alPulsar } para "Deshacer", etc. */
export function toast(mensaje, { tipo = "ok", accion = null, duracion = 4000 } = {}) {
  const t = crear("div", { className: `toast ${tipo}`, role: tipo === "error" ? "alert" : "status" }, crear("span", { textContent: mensaje }));
  let cerrado = false;
  const cerrar = () => { if (!cerrado) { cerrado = true; t.remove(); } };
  if (accion) {
    const b = crear("button", { type: "button", textContent: accion.texto });
    b.onclick = () => { accion.alPulsar(); cerrar(); };
    t.append(b);
  }
  $("#toasts").append(t);
  setTimeout(cerrar, tipo === "error" ? Math.max(duracion, 6000) : duracion);
  return cerrar;
}

/** Desactiva el botón mientras corre la tarea (evita dobles envíos). */
export async function ocupado(boton, tarea) {
  if (boton.disabled) return;
  boton.disabled = true;
  boton.setAttribute("aria-busy", "true");
  try { return await tarea(); } finally { boton.disabled = false; boton.removeAttribute("aria-busy"); }
}

export function guardarPref(clave, valor) { try { localStorage.setItem(clave, valor); } catch { /* modo privado */ } }
export function leerPref(clave, porDefecto) { try { return localStorage.getItem(clave) ?? porDefecto; } catch { return porDefecto; } }

// Cerrar diálogos con cualquier botón [data-cerrar] y al tocar el fondo
for (const d of document.querySelectorAll("dialog")) {
  d.addEventListener("click", (ev) => {
    if (ev.target === d || ev.target.closest("[data-cerrar]")) d.close();
  });
}
