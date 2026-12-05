import { initializeApp } from "https://www.gstatic.com/firebasejs/12.17.1/firebase-app.js";
import { getAuth, GoogleAuthProvider, onAuthStateChanged, signInWithPopup, signOut, createUserWithEmailAndPassword, signInWithEmailAndPassword, sendPasswordResetEmail } from "https://www.gstatic.com/firebasejs/12.17.1/firebase-auth.js";

const TIPOS = { manga: "Manga", manhwa: "Manhwa", manhua: "Manhua", novela: "Novela", libro: "Libro", anime: "Anime", serie: "Serie", pelicula: "Película" };
const ESTADOS = { en_progreso: "En progreso", pendiente: "Pendiente", completado: "Terminado", pausado: "Pausado", abandonado: "Abandonado" };
const SE_VE = ["anime", "serie", "pelicula"];

const $ = (s) => document.querySelector(s);
const form = $("#formulario");
let registros = [];
let editando = null;

function crear(etiqueta, props = {}, ...hijos) {
  const e = Object.assign(document.createElement(etiqueta), props);
  e.append(...hijos.filter(Boolean));
  return e;
}

for (const [destino, opciones] of [[$("#filtro-tipo"), TIPOS], [form.tipo, TIPOS], [$("#filtro-estado"), ESTADOS], [form.estado, ESTADOS]]) {
  for (const [v, t] of Object.entries(opciones)) destino.append(new Option(t, v));
}

// --- Firebase: el navegador solo guarda el token; el servidor lo verifica en cada petición
const config = JSON.parse($("#config-firebase").textContent);
const auth = config.apiKey ? getAuth(initializeApp(config)) : null;

async function pedir(ruta, metodo = "GET", cuerpo) {
  const token = await auth.currentUser.getIdToken(); // se renueva solo cuando caduca
  const headers = { Authorization: `Bearer ${token}` };
  if (metodo !== "GET" && metodo !== "DELETE") headers["Content-Type"] = "application/json";
  const r = await fetch(ruta, {
    method: metodo,
    headers,
    body: metodo === "GET" || metodo === "DELETE" ? undefined : JSON.stringify(cuerpo || {}),
  });
  if (r.status === 401) { await signOut(auth); throw new Error("Tu sesión terminó. Vuelve a entrar."); }
  return r;
}

async function api(ruta, metodo = "GET", cuerpo) {
  const r = await pedir(ruta, metodo, cuerpo);
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(datos.error || "Algo salió mal. Intenta de nuevo.");
  return datos;
}

// --- Portadas subidas: se piden con el token y se muestran como imagen local
const imagenes = new Map(); // id -> { version, url }
function imagenSubida(r) {
  const guardada = imagenes.get(r.id);
  if (guardada && guardada.version === r.actualizado) return guardada.promesa;
  if (guardada?.url) URL.revokeObjectURL(guardada.url);
  const entrada = { version: r.actualizado, url: null };
  entrada.promesa = pedir(`/api/registros/${r.id}/portada`)
    .then((resp) => (resp.ok ? resp.blob() : null))
    .then((b) => (b ? (entrada.url = URL.createObjectURL(b)) : null))
    .catch(() => null);
  imagenes.set(r.id, entrada);
  return entrada.promesa;
}

function quitarDelCache(id) {
  const i = imagenes.get(id);
  if (i?.url) URL.revokeObjectURL(i.url);
  imagenes.delete(id);
}

async function reducirImagen(archivo) {
  const bmp = await createImageBitmap(archivo);
  const f = Math.min(1, 400 / bmp.width, 600 / bmp.height);
  const lienzo = Object.assign(document.createElement("canvas"), { width: Math.max(1, Math.round(bmp.width * f)), height: Math.max(1, Math.round(bmp.height * f)) });
  const ctx = lienzo.getContext("2d");
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  ctx.drawImage(bmp, 0, 0, lienzo.width, lienzo.height);
  for (let calidad = 0.9; calidad >= 0.3; calidad -= 0.1) {
    const url = lienzo.toDataURL("image/jpeg", calidad);
    if ((url.length - url.indexOf(",") - 1) * 0.75 <= 300 * 1024) return url;
  }
  throw new Error("No se pudo reducir la imagen a 300 KB. Prueba con otra.");
}

async function cargar() {
  try {
    registros = await api("/api/registros");
    $("#aviso").textContent = "";
    pintar();
  } catch (e) {
    $("#aviso").textContent = e.message;
  }
}

function textoEstado(r) {
  if (r.estado === "en_progreso") return SE_VE.includes(r.tipo) ? "Viendo" : "Leyendo";
  if (r.estado === "completado") return SE_VE.includes(r.tipo) ? "Visto" : "Leído";
  return ESTADOS[r.estado];
}

function tarjeta(r) {
  const peli = r.tipo === "pelicula";
  const unidad = SE_VE.includes(r.tipo) ? "Ep." : "Cap.";

  const portada = crear("div", { className: "portada" }, crear("span", { textContent: r.titulo.charAt(0).toUpperCase() }));
  if (r.portada_subida) {
    imagenSubida(r).then((url) => { if (url) portada.append(crear("img", { src: url, alt: "" })); });
  } else if (r.portada) {
    const img = crear("img", { src: r.portada, alt: "", loading: "lazy", referrerPolicy: "no-referrer" });
    img.onerror = () => img.remove();
    portada.append(img);
  }

  const info = crear("div", { className: "info" },
    crear("h3", { textContent: r.titulo }),
    crear("p", { className: "meta" },
      crear("span", { className: "tipo", textContent: TIPOS[r.tipo] }),
      crear("span", { className: "estado " + r.estado, textContent: textoEstado(r) }),
      r.nota != null && crear("span", { textContent: "★ " + r.nota })));

  if (!peli) {
    const temp = r.temporada != null ? `T${r.temporada} · ` : "";
    info.append(crear("p", { className: "avance", textContent: `${temp}${unidad} ${r.progreso}${r.total ? " de " + r.total : ""}` }));
    if (r.total) info.append(crear("progress", { max: r.total, value: r.progreso }));
  }
  if (r.comentario) info.append(crear("p", { className: "comentario", textContent: r.comentario }));

  const acciones = crear("div", { className: "acciones" });
  const terminado = r.estado === "completado";
  if (peli ? !terminado : !(r.total && r.progreso >= r.total)) {
    const b = crear("button", { className: "principal", textContent: peli ? "Ya la vi" : `+1 ${unidad}` });
    b.onclick = () => accion(b, () => api(`/api/registros/${r.id}/avanzar`, "POST"));
    acciones.append(b);
  }
  if (!peli && !terminado) {
    const b = crear("button", { textContent: "Terminé" });
    b.onclick = () => accion(b, () => api(`/api/registros/${r.id}`, "PATCH", { estado: "completado" }));
    acciones.append(b);
  }
  const editar = crear("button", { textContent: "Editar" });
  editar.onclick = () => abrir(r);
  acciones.append(editar);
  if (r.enlace) acciones.append(crear("a", { href: r.enlace, target: "_blank", rel: "noopener noreferrer", textContent: "Abrir ↗" }));
  info.append(acciones);

  return crear("article", { className: "tarjeta " + r.tipo }, portada, info);
}

async function accion(boton, tarea) {
  boton.disabled = true;
  try { await tarea(); await cargar(); }
  catch (e) { $("#aviso").textContent = e.message; boton.disabled = false; }
}

function pintar() {
  const cuenta = (e) => registros.filter((r) => r.estado === e).length;
  $("#resumen").replaceChildren(...[["Total", registros.length, ""], ["En progreso", cuenta("en_progreso"), "en_progreso"], ["Terminados", cuenta("completado"), "completado"], ["Pendientes", cuenta("pendiente"), "pendiente"]]
    .map(([t, n, filtro]) => {
      const b = crear("button", { className: $("#filtro-estado").value === filtro ? "activo" : "" }, crear("strong", { textContent: n }), crear("span", { textContent: t }));
      b.onclick = () => { $("#filtro-estado").value = filtro; pintar(); };
      return b;
    }));

  const limpio = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const q = limpio($("#buscar").value.trim());
  const tipo = $("#filtro-tipo").value;
  const estado = $("#filtro-estado").value;
  const visibles = registros.filter((r) => (!tipo || r.tipo === tipo) && (!estado || r.estado === estado) && limpio(r.titulo).includes(q));

  $("#lista").replaceChildren(...visibles.map(tarjeta));
  if (!visibles.length) {
    $("#lista").append(crear("p", { className: "vacio", textContent: registros.length ? "Nada coincide con esos filtros." : "Tu bitácora está vacía. Toca «+ Agregar» para anotar tu primer título." }));
  }
}

function ajustarCampos() {
  const peli = form.tipo.value === "pelicula";
  document.querySelectorAll(".capitulos").forEach((e) => (e.hidden = peli));
  $("#etq-progreso").textContent = SE_VE.includes(form.tipo.value) ? "Episodio actual" : "Capítulo actual";
}

let imagenNueva = null; // data URL ya reducida, pendiente de subir

$("#archivo").onchange = async (ev) => {
  imagenNueva = null;
  $("#estado-imagen").textContent = "";
  const archivo = ev.target.files[0];
  if (!archivo) return;
  try {
    imagenNueva = await reducirImagen(archivo);
    $("#estado-imagen").textContent = `Imagen lista (${Math.round(((imagenNueva.length - imagenNueva.indexOf(",") - 1) * 0.75) / 1024)} KB). Se sube al guardar.`;
  } catch (e) {
    ev.target.value = "";
    $("#estado-imagen").textContent = e.message || "No se pudo leer esa imagen.";
  }
};

function abrir(r = null) {
  editando = r;
  imagenNueva = null;
  $("#estado-imagen").textContent = "";
  $("#quitar-imagen").hidden = !(r && r.portada_subida);
  form.reset();
  $("#error-form").textContent = "";
  $("#titulo-dialogo").textContent = r ? "Editar" : "Agregar";
  $("#borrar").hidden = !r;
  if (r) for (const campo of form.elements) if (campo.name) campo.value = r[campo.name] ?? "";
  ajustarCampos();
  $("#dialogo").showModal();
}

form.onsubmit = async (ev) => {
  ev.preventDefault();
  const datos = Object.fromEntries(new FormData(form));
  delete datos.quitar; delete datos.archivo;
  try {
    const guardado = await api(editando ? `/api/registros/${editando.id}` : "/api/registros", editando ? "PATCH" : "POST", datos);
    if (imagenNueva) await api(`/api/registros/${guardado.id}/portada`, "PUT", { imagen: imagenNueva });
    else if (editando?.portada_subida && $("#quitar").checked) await api(`/api/registros/${guardado.id}/portada`, "DELETE");
    quitarDelCache(guardado.id);
    $("#dialogo").close();
    await cargar();
  } catch (e) {
    $("#error-form").textContent = e.message;
  }
};

$("#borrar").onclick = async () => {
  if (!confirm(`¿Eliminar «${editando.titulo}»?`)) return;
  try { await api(`/api/registros/${editando.id}`, "DELETE"); quitarDelCache(editando.id); $("#dialogo").close(); await cargar(); }
  catch (e) { $("#error-form").textContent = e.message; }
};
$("#nuevo").onclick = () => abrir();
$("#cancelar").onclick = () => $("#dialogo").close();
form.tipo.onchange = ajustarCampos;
for (const s of ["#buscar", "#filtro-tipo", "#filtro-estado"]) $(s).oninput = pintar;

// --- Acceso: Google o correo y contraseña
const formAcceso = $("#form-acceso");
let modoCrear = false;
const MENSAJES = {
  "auth/unauthorized-domain": "Este dominio no está autorizado en Firebase (Authentication > Configuración > Dominios autorizados).",
  "auth/invalid-credential": "Correo o contraseña incorrectos.",
  "auth/wrong-password": "Correo o contraseña incorrectos.",
  "auth/user-not-found": "Correo o contraseña incorrectos.",
  "auth/invalid-email": "Ese correo no es válido.",
  "auth/email-already-in-use": "Ya existe una cuenta con ese correo. Inicia sesión.",
  "auth/weak-password": "La contraseña debe tener al menos 6 caracteres.",
  "auth/too-many-requests": "Demasiados intentos. Espera unos minutos.",
  "auth/operation-not-allowed": "Este método de acceso no está activado en Firebase.",
  "auth/account-exists-with-different-credential": "Ese correo ya está registrado con otro método. Usa ese método.",
  "auth/network-request-failed": "Sin conexión. Revisa tu internet.",
};
const avisarAcceso = (error = "", ok = "") => { $("#error-acceso").textContent = error; $("#ok-acceso").textContent = ok; };
const mensajeDe = (e, porDefecto) => MENSAJES[e.code] || porDefecto;

function cambiarModo(crear) {
  modoCrear = crear;
  $("#tab-entrar").setAttribute("aria-selected", String(!crear));
  $("#tab-crear").setAttribute("aria-selected", String(crear));
  $("#titulo-acceso").textContent = crear ? "Crea tu cuenta" : "Bienvenido de nuevo";
  $("#sub-acceso").textContent = crear ? "Solo necesitas un correo y una contraseña." : "Entra para seguir tu registro de lo que lees y ves.";
  $("#enviar-acceso").textContent = crear ? "Crear cuenta" : "Iniciar sesión";
  formAcceso.clave.autocomplete = crear ? "new-password" : "current-password";
  $("#ayuda-clave").hidden = !crear;
  $("#olvide").hidden = crear;
  avisarAcceso();
}
$("#tab-entrar").onclick = () => cambiarModo(false);
$("#tab-crear").onclick = () => cambiarModo(true);
$("#ver-clave").onclick = () => {
  const ver = formAcceso.clave.type === "password";
  formAcceso.clave.type = ver ? "text" : "password";
  $("#ver-clave").textContent = ver ? "Ocultar" : "Mostrar";
  $("#ver-clave").setAttribute("aria-label", ver ? "Ocultar contraseña" : "Mostrar contraseña");
};

async function ocupado(boton, tarea) {
  boton.disabled = true;
  boton.setAttribute("aria-busy", "true");
  try { await tarea(); } finally { boton.disabled = false; boton.removeAttribute("aria-busy"); }
}

$("#entrar").onclick = () => ocupado($("#entrar"), async () => {
  avisarAcceso();
  try { await signInWithPopup(auth, new GoogleAuthProvider()); }
  catch (e) {
    if (e.code === "auth/popup-closed-by-user" || e.code === "auth/cancelled-popup-request") return;
    avisarAcceso(mensajeDe(e, "No se pudo entrar con Google. Intenta de nuevo."));
  }
});

formAcceso.onsubmit = (ev) => {
  ev.preventDefault();
  const correo = formAcceso.correo.value.trim();
  const clave = formAcceso.clave.value;
  if (!formAcceso.correo.checkValidity() || !correo) return avisarAcceso("Escribe un correo válido.");
  if (clave.length < 6) return avisarAcceso("La contraseña debe tener al menos 6 caracteres.");
  ocupado($("#enviar-acceso"), async () => {
    avisarAcceso();
    try {
      if (modoCrear) await createUserWithEmailAndPassword(auth, correo, clave);
      else await signInWithEmailAndPassword(auth, correo, clave);
    } catch (e) {
      avisarAcceso(mensajeDe(e, modoCrear ? "No se pudo crear la cuenta." : "No se pudo iniciar sesión."));
    }
  });
};

$("#olvide").onclick = async () => {
  const correo = formAcceso.correo.value.trim();
  if (!correo || !formAcceso.correo.checkValidity()) { formAcceso.correo.focus(); return avisarAcceso("Escribe tu correo arriba y vuelve a pulsar."); }
  try {
    await sendPasswordResetEmail(auth, correo);
    avisarAcceso("", "Si existe una cuenta con ese correo, te enviamos un enlace para cambiar la contraseña.");
  } catch (e) { avisarAcceso(mensajeDe(e, "No se pudo enviar el correo.")); }
};
$("#salir").onclick = () => signOut(auth);
$("#respaldo").onclick = async () => {
  try {
    const r = await pedir("/api/exportar");
    if (!r.ok) throw new Error();
    const enlace = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await r.blob()), download: "mi-bitacora.json" });
    enlace.click();
    URL.revokeObjectURL(enlace.href);
  } catch { $("#aviso").textContent = "No se pudo descargar el respaldo."; }
};

if (!auth) {
  $("#acceso").hidden = false;
  $("#error-acceso").textContent = "Falta configurar Firebase en el servidor (FIREBASE_API_KEY y FIREBASE_PROJECT_ID).";
  for (const b of document.querySelectorAll("#acceso button")) b.disabled = true;
} else {
  onAuthStateChanged(auth, (usuario) => {
    $("#acceso").hidden = !!usuario;
    $("#app").hidden = !usuario;
    if (usuario) {
      $("#cuenta").textContent = usuario.email || "";
      cargar();
    } else {
      // Al cerrar sesión no queda nada de la cuenta anterior en pantalla ni en memoria
      registros = [];
      for (const i of imagenes.values()) if (i.url) URL.revokeObjectURL(i.url);
      imagenes.clear();
      $("#lista").replaceChildren();
      $("#aviso").textContent = "";
    }
  });
}
