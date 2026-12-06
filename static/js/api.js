// Comunicación con el servidor. El navegador solo guarda el token; el servidor lo verifica siempre.
let auth = null;
let alCaducar = () => {};
let ultimoToken = "";

export function configurarApi(instanciaAuth, siCaduca) {
  auth = instanciaAuth;
  alCaducar = siCaduca;
}

export async function pedir(ruta, metodo = "GET", cuerpo, extra = {}) {
  if (!auth?.currentUser) throw new Error("Inicia sesión para continuar.");
  const token = await auth.currentUser.getIdToken(); // se renueva solo cuando caduca
  ultimoToken = token;
  const headers = { Authorization: `Bearer ${token}` };
  const conCuerpo = metodo !== "GET" && cuerpo !== undefined;
  if (conCuerpo || ["POST", "PATCH", "PUT"].includes(metodo)) headers["Content-Type"] = "application/json";
  let r;
  try {
    r = await fetch(ruta, { method: metodo, headers, body: conCuerpo || ["POST", "PATCH", "PUT"].includes(metodo) ? JSON.stringify(cuerpo ?? {}) : undefined, ...extra });
  } catch {
    throw new Error("Sin conexión. Revisa tu internet e intenta de nuevo.");
  }
  if (r.status === 401) { alCaducar(); throw new Error("Tu sesión terminó. Vuelve a entrar."); }
  return r;
}

export async function api(ruta, metodo = "GET", cuerpo) {
  const r = await pedir(ruta, metodo, cuerpo);
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(datos.error || "Algo salió mal. Intenta de nuevo.");
  return datos;
}

/** Petición que sobrevive al cierre de la pestaña (para borrados pendientes). */
export function pedirAlSalir(ruta, metodo) {
  if (!ultimoToken) return;
  fetch(ruta, { method: metodo, keepalive: true, headers: { Authorization: `Bearer ${ultimoToken}` } }).catch(() => {});
}
