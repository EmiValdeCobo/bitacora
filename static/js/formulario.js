// Formulario para agregar y editar, con búsqueda de portada/datos y subida de imagen.
import { api } from "./api.js";
import { $, crear, ESTADOS, ocupado, SE_VE, TIPOS, toast } from "./comun.js";
import { borrarConDeshacer, reemplazar } from "./estado.js";

const form = $("#formulario");
const dialogo = $("#dialogo");
let editando = null;
let imagenNueva = null; // data URL ya reducida, pendiente de subir

for (const [destino, opciones] of [[form.tipo, TIPOS], [form.estado, ESTADOS]]) {
  for (const [v, t] of Object.entries(opciones)) destino.append(new Option(t, v));
}

function ajustarCampos() {
  const peli = form.tipo.value === "pelicula";
  form.querySelectorAll(".capitulos").forEach((e) => (e.hidden = peli));
  $("#etq-progreso").textContent = SE_VE.includes(form.tipo.value) ? "Episodio actual" : "Capítulo actual";
}
form.tipo.onchange = ajustarCampos;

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

export function abrir(r = null) {
  editando = r;
  imagenNueva = null;
  form.reset();
  $("#estado-imagen").textContent = "";
  $("#error-form").textContent = "";
  $("#sugerencias").hidden = true;
  $("#quitar-imagen").hidden = !(r && r.portada_subida);
  $("#titulo-dialogo").textContent = r ? "Editar" : "Agregar";
  $("#borrar").hidden = !r;
  $("#buscar-datos").hidden = false;
  if (r) {
    for (const campo of form.elements) {
      if (!campo.name) continue;
      if (campo.type === "checkbox") campo.checked = !!r[campo.name];
      else if (campo.name === "etiquetas") campo.value = (r.etiquetas || []).join(", ");
      else campo.value = r[campo.name] ?? "";
    }
  } else {
    form.estado.value = "en_progreso";
  }
  // Abre "Más detalles" si el registro ya usa esos campos
  $("#mas-detalles").open = !!(r && (r.nota != null || r.comentario || r.enlace || r.portada || r.portada_subida || r.etiquetas?.length || r.temporada != null));
  ajustarCampos();
  dialogo.showModal();
  if (!r) form.titulo.focus();
}

function datosDelFormulario() {
  const datos = Object.fromEntries(new FormData(form));
  datos.favorito = form.favorito.checked;
  datos.etiquetas = (datos.etiquetas || "").split(",").map((e) => e.trim()).filter(Boolean);
  return datos;
}

async function guardar() {
  $("#error-form").textContent = "";
  if (!form.titulo.value.trim()) { $("#error-form").textContent = "Escribe un título."; form.titulo.focus(); return; }
  try {
    let guardado = await api(editando ? `/api/registros/${editando.id}` : "/api/registros", editando ? "PATCH" : "POST", datosDelFormulario());
    // Si algo de lo que sigue falla, reintentar edita este registro en vez de crear otro
    editando = guardado;
    reemplazar(guardado);
    if (imagenNueva) {
      guardado = await api(`/api/registros/${guardado.id}/portada`, "PUT", { imagen: imagenNueva });
      imagenNueva = null;
    } else if (guardado.portada_subida && $("#quitar").checked) {
      guardado = await api(`/api/registros/${guardado.id}/portada`, "DELETE");
    }
    reemplazar(guardado);
    dialogo.close();
    toast("Guardado ✓");
  } catch (e) {
    $("#error-form").textContent = e.message;
  }
}

form.onsubmit = (ev) => {
  ev.preventDefault();
  ocupado($("#guardar"), guardar);
};

$("#borrar").onclick = () => {
  const r = editando;
  dialogo.close();
  borrarConDeshacer(r);
};

// ---------- Buscar portada y datos (AniList / Open Library / TMDB, a través del servidor)
$("#buscar-datos").onclick = () => ocupado($("#buscar-datos"), async () => {
  const q = form.titulo.value.trim();
  const caja = $("#sugerencias");
  if (q.length < 2) { $("#error-form").textContent = "Escribe al menos 2 letras del título."; return; }
  $("#error-form").textContent = "";
  try {
    const resultados = await api(`/api/buscar?q=${encodeURIComponent(q)}&tipo=${form.tipo.value}`);
    caja.hidden = false;
    if (!resultados.length) { caja.replaceChildren(crear("p", { className: "suave", textContent: "Sin resultados. Puedes llenarlo a mano." })); return; }
    caja.replaceChildren(...resultados.map((s) => {
      const b = crear("button", { type: "button", role: "listitem" },
        s.portada ? crear("img", { src: s.portada, alt: "", loading: "lazy", referrerPolicy: "no-referrer" }) : crear("span", { className: "sin-portada" }),
        crear("span", {}, s.titulo, s.total ? crear("small", { textContent: `${s.total} en total` }) : null));
      b.onclick = () => {
        form.titulo.value = s.titulo;
        if (s.portada && !imagenNueva) form.portada.value = s.portada;
        if (s.total && !form.total.value) form.total.value = s.total;
        caja.hidden = true;
        toast("Datos aplicados");
      };
      return b;
    }));
  } catch (e) {
    caja.hidden = true;
    $("#error-form").textContent = e.message;
  }
});
