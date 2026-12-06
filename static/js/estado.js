// Estado central: la lista de registros y las acciones que la cambian.
// Las acciones actualizan la pantalla al instante (optimista) y corrigen si el servidor falla.
import { api, pedirAlSalir } from "./api.js";
import { toast } from "./comun.js";

export let registros = [];
let cargado = false;
const oyentes = new Set();
const borradosPendientes = new Map(); // id -> { registro, temporizador }

export const estaCargado = () => cargado;
export function suscribir(fn) { oyentes.add(fn); }
function avisar() { for (const fn of oyentes) fn(); }

export async function cargar() {
  registros = await api("/api/registros");
  cargado = true;
  avisar();
}

export function vaciar() {
  registros = [];
  cargado = false;
  for (const { temporizador } of borradosPendientes.values()) clearTimeout(temporizador);
  borradosPendientes.clear();
  avisar();
}

/** Pone (o agrega al inicio) la versión del servidor de un registro. */
export function reemplazar(r) {
  const i = registros.findIndex((x) => x.id === r.id);
  if (i >= 0) registros[i] = r; else registros.unshift(r);
  avisar();
}

function cambiarLocal(id, cambios) {
  const i = registros.findIndex((x) => x.id === id);
  if (i < 0) return null;
  const antes = registros[i];
  registros[i] = { ...antes, ...cambios };
  avisar();
  return antes;
}

async function optimista(id, cambios, peticion) {
  const antes = cambiarLocal(id, cambios);
  if (!antes) return;
  try {
    reemplazar(await peticion());
  } catch (e) {
    reemplazar(antes);
    toast(e.message, { tipo: "error" });
  }
}

/** +1 capítulo/episodio (o "ya la vi" en películas). Imita la regla del servidor. */
export function avanzar(r) {
  let cambios;
  if (r.tipo === "pelicula") cambios = { estado: "completado" };
  else {
    const progreso = r.total ? Math.min(r.progreso + 1, r.total) : r.progreso + 1;
    cambios = { progreso, estado: r.total && progreso >= r.total ? "completado" : "en_progreso", actualizado: new Date().toISOString() };
  }
  return optimista(r.id, cambios, () => api(`/api/registros/${r.id}/avanzar`, "POST"));
}

export function terminar(r) {
  return optimista(r.id, { estado: "completado", progreso: r.total || r.progreso },
    () => api(`/api/registros/${r.id}`, "PATCH", { estado: "completado" }));
}

export function alternarFavorito(r) {
  return optimista(r.id, { favorito: !r.favorito }, () => api(`/api/registros/${r.id}`, "PATCH", { favorito: !r.favorito }));
}

/** Quita el registro de la vista y lo borra de verdad tras 6 s, salvo que se pulse "Deshacer". */
export function borrarConDeshacer(r) {
  const i = registros.findIndex((x) => x.id === r.id);
  if (i < 0) return;
  registros.splice(i, 1);
  avisar();
  const confirmar = async () => {
    borradosPendientes.delete(r.id);
    try { await api(`/api/registros/${r.id}`, "DELETE"); }
    catch (e) { registros.splice(Math.min(i, registros.length), 0, r); avisar(); toast(`No se pudo eliminar: ${e.message}`, { tipo: "error" }); }
  };
  const temporizador = setTimeout(confirmar, 6000);
  borradosPendientes.set(r.id, { registro: r, temporizador });
  toast(`Eliminaste «${r.titulo}»`, {
    duracion: 6000,
    accion: {
      texto: "Deshacer",
      alPulsar: () => {
        clearTimeout(temporizador);
        borradosPendientes.delete(r.id);
        registros.splice(Math.min(i, registros.length), 0, r);
        avisar();
      },
    },
  });
}

// Si se cierra la pestaña con borrados pendientes, se envían igual
addEventListener("pagehide", () => {
  for (const [id, { temporizador }] of borradosPendientes) {
    clearTimeout(temporizador);
    pedirAlSalir(`/api/registros/${id}`, "DELETE");
  }
  borradosPendientes.clear();
});
