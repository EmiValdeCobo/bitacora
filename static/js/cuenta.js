// Menú de cuenta: respaldos, importar, compartir, borrar cuenta, tema y estadísticas.
import { api, pedir } from "./api.js";
import { $, crear, guardarPref, leerPref, ocupado, SE_VE, TIPOS, toast } from "./comun.js";
import { cargar, registros } from "./estado.js";

// ---------- Tema: sistema → claro → oscuro
const TEMAS = ["sistema", "claro", "oscuro"];
function ponerTema(t) {
  if (t === "sistema") delete document.documentElement.dataset.tema;
  else document.documentElement.dataset.tema = t;
  guardarPref("tema", t);
  $("#btn-tema").title = `Tema: ${t}`;
  $("#btn-tema").setAttribute("aria-label", `Cambiar tema (ahora: ${t})`);
}
ponerTema(leerPref("tema", "sistema"));
$("#btn-tema").onclick = () => {
  const siguiente = TEMAS[(TEMAS.indexOf(leerPref("tema", "sistema")) + 1) % TEMAS.length];
  ponerTema(siguiente);
  toast(`Tema: ${siguiente}`);
};

// ---------- Respaldos
$("#respaldo").onclick = () => ocupado($("#respaldo"), async () => {
  try {
    const r = await pedir("/api/exportar");
    if (!r.ok) throw new Error();
    const fecha = new Date().toISOString().slice(0, 10);
    const enlace = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await r.blob()), download: `mi-bitacora-${fecha}.json` });
    enlace.click();
    setTimeout(() => URL.revokeObjectURL(enlace.href), 1000);
  } catch { toast("No se pudo descargar el respaldo.", { tipo: "error" }); }
});

$("#importar").onchange = async (ev) => {
  const archivo = ev.target.files[0];
  ev.target.value = "";
  if (!archivo) return;
  try {
    const datos = JSON.parse(await archivo.text());
    const r = await api("/api/importar", "POST", datos);
    await cargar();
    toast(`Importados: ${r.importados}. Ya existían: ${r.omitidos}.${r.errores ? ` Con errores: ${r.errores}.` : ""}`, { duracion: 7000 });
  } catch (e) {
    toast(e instanceof SyntaxError ? "Ese archivo no es un respaldo válido." : e.message, { tipo: "error" });
  }
};

// ---------- Compartir
function pintarCompartir(token) {
  const caja = $("#compartir-estado");
  if (!token) {
    const b = crear("button", { type: "button", className: "principal", textContent: "Crear enlace para compartir" });
    b.onclick = () => ocupado(b, async () => { try { pintarCompartir((await api("/api/compartir", "POST")).compartir); } catch (e) { toast(e.message, { tipo: "error" }); } });
    caja.replaceChildren(b);
    return;
  }
  const url = `${location.origin}/c/${token}`;
  const campo = crear("input", { className: "enlace-compartir", value: url, readOnly: true, aria: { label: "Enlace para compartir" } });
  const copiar = crear("button", { type: "button", textContent: "Copiar" });
  copiar.onclick = async () => { try { await navigator.clipboard.writeText(url); toast("Enlace copiado"); } catch { campo.select(); } };
  const nuevo = crear("button", { type: "button", textContent: "Cambiar enlace" });
  nuevo.onclick = () => ocupado(nuevo, async () => {
    try { pintarCompartir((await api("/api/compartir", "POST")).compartir); toast("El enlace anterior dejó de funcionar"); }
    catch (e) { toast(e.message, { tipo: "error" }); }
  });
  const quitar = crear("button", { type: "button", className: "peligro", textContent: "Dejar de compartir" });
  quitar.onclick = () => ocupado(quitar, async () => {
    try { await api("/api/compartir", "DELETE"); pintarCompartir(null); toast("Ya no se comparte tu lista"); }
    catch (e) { toast(e.message, { tipo: "error" }); }
  });
  caja.replaceChildren(campo, crear("div", { className: "fila" }, copiar, nuevo, quitar));
}

$("#btn-cuenta").onclick = async () => {
  $("#confirmar-borrar").value = "";
  $("#borrar-cuenta").disabled = true;
  $("#compartir-estado").replaceChildren(crear("p", { className: "suave", textContent: "Cargando…" }));
  $("#dlg-cuenta").showModal();
  try { pintarCompartir((await api("/api/cuenta")).compartir); }
  catch (e) { $("#compartir-estado").replaceChildren(crear("p", { className: "error", textContent: e.message })); }
};

// ---------- Borrar cuenta
$("#confirmar-borrar").oninput = () => { $("#borrar-cuenta").disabled = $("#confirmar-borrar").value.trim() !== "BORRAR"; };
export function alBorrarCuenta(fn) {
  $("#borrar-cuenta").onclick = () => ocupado($("#borrar-cuenta"), async () => {
    try {
      await api("/api/cuenta", "DELETE", { confirmar: "BORRAR" });
      $("#dlg-cuenta").close();
      await fn();
      toast("Tu cuenta y tus datos se borraron.");
    } catch (e) { toast(e.message, { tipo: "error" }); }
  });
}

// ---------- Estadísticas (se calculan en el navegador)
function barras(pares, total) {
  const max = Math.max(1, ...pares.map(([, n]) => n));
  return crear("div", { className: "barras" }, ...pares.map(([etq, n]) => {
    const i = crear("i");
    i.style.width = `${(n / max) * 100}%`;
    return crear("div", { aria: { label: `${etq}: ${n}` } }, crear("span", { textContent: etq }), crear("span", {}, i), crear("b", { textContent: n }));
  }));
}

$("#btn-stats").onclick = () => {
  const anio = new Date().getFullYear();
  const delAnio = registros.filter((r) => r.terminado_en?.startsWith(String(anio)));
  const leidos = registros.filter((r) => !SE_VE.includes(r.tipo)).reduce((s, r) => s + (Number(r.progreso) || 0), 0);
  const vistos = registros.filter((r) => SE_VE.includes(r.tipo) && r.tipo !== "pelicula").reduce((s, r) => s + (Number(r.progreso) || 0), 0);
  const notas = registros.filter((r) => r.nota != null);
  const media = notas.length ? (notas.reduce((s, r) => s + r.nota, 0) / notas.length).toFixed(1) : "—";
  const cifra = (n, t) => crear("div", { className: "cifra" }, crear("strong", { textContent: n }), crear("span", { textContent: t }));
  const meses = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
  const porMes = meses.map((m, i) => [m, delAnio.filter((r) => new Date(r.terminado_en).getMonth() === i).length]);
  const porTipo = Object.entries(TIPOS).map(([k, t]) => [t, registros.filter((r) => r.tipo === k).length]).filter(([, n]) => n);

  $("#stats").replaceChildren(
    crear("div", { className: "cifras" },
      cifra(registros.length, "títulos"),
      cifra(delAnio.length, `terminados en ${anio}`),
      cifra(leidos, "capítulos leídos"),
      cifra(vistos, "episodios vistos"),
      cifra(media, "nota media")),
    crear("h3", { textContent: `Terminados por mes (${anio})` }),
    barras(porMes),
    crear("h3", { textContent: "Por tipo" }),
    porTipo.length ? barras(porTipo) : crear("p", { className: "suave", textContent: "Aún no hay títulos." }));
  $("#dlg-stats").showModal();
};
