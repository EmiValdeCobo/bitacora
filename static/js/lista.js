// Pinta el resumen, "Continuar", los filtros rápidos y las tarjetas.
import { $, crear, ESTADOS, guardarPref, leerPref, limpio, SE_VE, textoEstado, TIPOS, unidad, unidadLarga } from "./comun.js";
import { alternarFavorito, avanzar, estaCargado, registros, suscribir, terminar } from "./estado.js";
import { ponerPortada } from "./portadas.js";

let abrirFormulario = () => {};
export function alEditar(fn) { abrirFormulario = fn; }

const filtros = { etiqueta: "", favoritos: false };

for (const [destino, opciones] of [[$("#filtro-tipo"), TIPOS], [$("#filtro-estado"), ESTADOS]]) {
  for (const [v, t] of Object.entries(opciones)) destino.append(new Option(t, v));
}

// ---------- Preferencias de vista y orden
function ponerVista(vista) {
  $("#lista").className = `lista vista-${vista}`;
  $("#vista-lista").setAttribute("aria-pressed", String(vista === "lista"));
  $("#vista-cuadricula").setAttribute("aria-pressed", String(vista === "cuadricula"));
  guardarPref("vista", vista);
}
ponerVista(leerPref("vista", "lista"));
$("#orden").value = leerPref("orden", "reciente");
$("#vista-lista").onclick = () => ponerVista("lista");
$("#vista-cuadricula").onclick = () => ponerVista("cuadricula");
$("#orden").onchange = () => { guardarPref("orden", $("#orden").value); pintar(); };
let espera;
$("#buscar").oninput = () => { clearTimeout(espera); espera = setTimeout(pintar, 150); };
$("#filtro-tipo").onchange = pintar;
$("#filtro-estado").onchange = pintar;

// ---------- Tarjeta
function textoAvance(r) {
  const temp = r.temporada != null ? `T${r.temporada} · ` : "";
  return `${temp}${unidad(r.tipo)} ${r.progreso}${r.total ? " de " + r.total : ""}`;
}

function botonAvanzar(r) {
  const peli = r.tipo === "pelicula";
  const terminado = r.estado === "completado";
  if (peli ? terminado : (terminado && !r.total) || (r.total && r.progreso >= r.total)) return null;
  const b = crear("button", {
    type: "button", className: "principal", textContent: peli ? "Ya la vi" : `+1 ${unidad(r.tipo)}`,
    aria: { label: peli ? `Marcar «${r.titulo}» como vista` : `Sumar un ${unidadLarga(r.tipo)} a «${r.titulo}»` },
  });
  b.onclick = () => avanzar(r);
  return b;
}

function tarjeta(r) {
  const peli = r.tipo === "pelicula";
  const portada = crear("div", { className: "portada" }, crear("span", { textContent: r.titulo.charAt(0).toUpperCase(), aria: { hidden: "true" } }));
  ponerPortada(portada, r);

  const fav = crear("button", { type: "button", className: "fav", textContent: r.favorito ? "♥" : "♡", aria: { pressed: String(!!r.favorito), label: `Favorito: ${r.titulo}` } });
  fav.onclick = () => alternarFavorito(r);

  const info = crear("div", { className: "info" },
    crear("h2", { textContent: r.titulo }),
    crear("p", { className: "meta" },
      crear("span", { className: "chip tipo", textContent: TIPOS[r.tipo] }),
      crear("span", { className: "chip estado " + r.estado, textContent: textoEstado(r) }),
      r.nota != null && crear("span", { className: "chip", textContent: "★ " + r.nota, aria: { label: `Nota ${r.nota} de 10` } })));

  if (!peli) {
    info.append(crear("p", { className: "avance", textContent: textoAvance(r) }));
    if (r.total) {
      const pct = Math.min(100, Math.round((r.progreso / r.total) * 100));
      const barra = crear("div", { className: "barra-avance", role: "progressbar", aria: { valuenow: String(pct), valuemin: "0", valuemax: "100", label: `Avance ${r.progreso} de ${r.total}` } }, crear("i"));
      barra.firstChild.style.width = pct + "%";
      info.append(barra);
    }
  }
  if (r.comentario) info.append(crear("p", { className: "comentario", textContent: r.comentario }));
  if (r.etiquetas?.length) info.append(crear("p", { className: "etiquetas" }, ...r.etiquetas.map((e) => crear("span", { textContent: "#" + e }))));

  const acciones = crear("div", { className: "acciones" }, botonAvanzar(r));
  if (!peli && r.estado !== "completado") {
    const b = crear("button", { type: "button", className: "secundaria", textContent: "Terminé", aria: { label: `Marcar «${r.titulo}» como terminado` } });
    b.onclick = () => terminar(r);
    acciones.append(b);
  }
  const editar = crear("button", { type: "button", textContent: "Editar", aria: { label: `Editar «${r.titulo}»` } });
  editar.onclick = () => abrirFormulario(r);
  acciones.append(editar);
  if (r.enlace) acciones.append(crear("a", { className: "secundaria", href: r.enlace, target: "_blank", rel: "noopener noreferrer", textContent: "Abrir ↗", aria: { label: `Abrir «${r.titulo}» en otra pestaña` } }));
  info.append(acciones);

  return crear("article", { className: "tarjeta " + r.tipo }, portada, fav, info);
}

function mini(r) {
  const portada = crear("div", { className: "portada " + r.tipo }, crear("span", { textContent: r.titulo.charAt(0).toUpperCase(), aria: { hidden: "true" } }));
  ponerPortada(portada, r);
  const caja = crear("div", { className: "mini " + r.tipo }, portada,
    crear("div", { className: "info" }, crear("h3", { textContent: r.titulo }), crear("p", { textContent: textoAvance(r) })),
    botonAvanzar(r));
  return caja;
}

// ---------- Orden y filtros
const ORDEN = {
  reciente: (a, b) => (b.actualizado || "").localeCompare(a.actualizado || ""),
  titulo: (a, b) => a.titulo.localeCompare(b.titulo, "es", { sensitivity: "base" }),
  nota: (a, b) => (b.nota ?? -1) - (a.nota ?? -1),
  avance: (a, b) => (b.total ? b.progreso / b.total : 0) - (a.total ? a.progreso / a.total : 0),
};

function pintarResumen() {
  const cuenta = (e) => registros.filter((r) => r.estado === e).length;
  const actual = $("#filtro-estado").value;
  $("#resumen").replaceChildren(...[["Total", registros.length, ""], ["En progreso", cuenta("en_progreso"), "en_progreso"], ["Terminados", cuenta("completado"), "completado"], ["Pendientes", cuenta("pendiente"), "pendiente"]]
    .map(([t, n, filtro]) => {
      const b = crear("button", { type: "button", aria: { pressed: String(actual === filtro) } }, crear("strong", { textContent: n }), crear("span", { textContent: t }));
      b.onclick = () => { $("#filtro-estado").value = filtro; pintar(); };
      return b;
    }));
}

function pintarContinuar() {
  const hace14 = Date.now() - 14 * 864e5;
  const recientes = registros
    .filter((r) => r.estado === "en_progreso" && r.tipo !== "pelicula" && Date.parse(r.actualizado || 0) >= hace14)
    .sort(ORDEN.reciente).slice(0, 10);
  $("#continuar").hidden = recientes.length < 2;
  $("#carrusel").replaceChildren(...recientes.map(mini));
}

function pintarChips() {
  const conteo = new Map();
  for (const r of registros) for (const e of r.etiquetas || []) conteo.set(e, (conteo.get(e) || 0) + 1);
  if (filtros.etiqueta && !conteo.has(filtros.etiqueta)) filtros.etiqueta = "";
  const hayFav = registros.some((r) => r.favorito);
  const chips = [];
  if (hayFav) {
    const b = crear("button", { type: "button", textContent: "♥ Favoritos", aria: { pressed: String(filtros.favoritos) } });
    b.onclick = () => { filtros.favoritos = !filtros.favoritos; pintar(); };
    chips.push(b);
  }
  for (const [e] of [...conteo].sort((a, b) => b[1] - a[1]).slice(0, 20)) {
    const b = crear("button", { type: "button", textContent: "#" + e, aria: { pressed: String(filtros.etiqueta === e) } });
    b.onclick = () => { filtros.etiqueta = filtros.etiqueta === e ? "" : e; pintar(); };
    chips.push(b);
  }
  $("#chips").replaceChildren(...chips);
}

function estadoVacio() {
  const b = crear("button", { type: "button", className: "principal", textContent: "Agregar mi primer título" });
  b.onclick = () => abrirFormulario();
  return crear("div", { className: "vacio" },
    crear("div", { className: "ilustracion", textContent: "📚", aria: { hidden: "true" } }),
    crear("h2", { textContent: "Tu bitácora está vacía" }),
    crear("p", { textContent: "Anota en qué capítulo vas y nunca vuelvas a perder la cuenta." }),
    crear("ul", {}, ...["Manga y manhwa", "Novelas y libros", "Anime y series", "Películas"].map((t) => crear("li", { className: "chip", textContent: t }))),
    b);
}

export function pintar() {
  const lista = $("#lista");
  if (!estaCargado()) {
    lista.setAttribute("aria-busy", "true");
    lista.replaceChildren(...Array.from({ length: 4 }, () => crear("div", { className: "esqueleto", aria: { hidden: "true" } })));
    return;
  }
  lista.setAttribute("aria-busy", "false");
  pintarResumen();
  pintarContinuar();
  pintarChips();

  const q = limpio($("#buscar").value.trim());
  const tipo = $("#filtro-tipo").value;
  const estado = $("#filtro-estado").value;
  const visibles = registros.filter((r) =>
    (!tipo || r.tipo === tipo) && (!estado || r.estado === estado) &&
    (!filtros.favoritos || r.favorito) && (!filtros.etiqueta || (r.etiquetas || []).includes(filtros.etiqueta)) &&
    (!q || limpio(`${r.titulo} ${r.comentario} ${(r.etiquetas || []).join(" ")}`).includes(q)))
    .sort(ORDEN[$("#orden").value] || ORDEN.reciente);

  lista.replaceChildren(...visibles.map(tarjeta));
  if (!registros.length) lista.append(estadoVacio());
  else if (!visibles.length) lista.append(crear("p", { className: "vacio", textContent: "Nada coincide con esa búsqueda o filtros." }));
}

suscribir(pintar);
export { SE_VE };
