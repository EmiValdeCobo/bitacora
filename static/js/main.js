// Arranque: Firebase, sesión y conexión de las piezas.
import { initializeApp } from "https://www.gstatic.com/firebasejs/12.17.1/firebase-app.js";
import { getAuth, onAuthStateChanged, signOut } from "https://www.gstatic.com/firebasejs/12.17.1/firebase-auth.js";
import { bloquearAcceso, iniciarAcceso } from "./acceso.js";
import { configurarApi } from "./api.js";
import { $, FIREBASE, toast } from "./comun.js";
import { alBorrarCuenta } from "./cuenta.js";
import { cargar, vaciar } from "./estado.js";
import { abrir } from "./formulario.js";
import { alEditar, pintar } from "./lista.js";
import { limpiarPortadas } from "./portadas.js";

alEditar(abrir);
$("#nuevo").onclick = () => abrir();

function mostrar(pantalla) {
  $("#cargando").hidden = pantalla !== "cargando";
  $("#acceso").hidden = pantalla !== "acceso";
  $("#app").hidden = pantalla !== "app";
}

if ("serviceWorker" in navigator) {
  addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}

if (!FIREBASE.apiKey) {
  mostrar("acceso");
  bloquearAcceso("Falta configurar Firebase en el servidor (FIREBASE_API_KEY y FIREBASE_PROJECT_ID).");
} else {
  const auth = getAuth(initializeApp(FIREBASE));
  configurarApi(auth, () => signOut(auth));
  iniciarAcceso(auth);
  alBorrarCuenta(() => signOut(auth));
  $("#salir").onclick = () => signOut(auth);

  onAuthStateChanged(auth, async (usuario) => {
    if (!usuario) {
      // Al cerrar sesión no queda nada de la cuenta anterior en pantalla ni en memoria
      vaciar();
      limpiarPortadas();
      for (const d of document.querySelectorAll("dialog[open]")) d.close();
      mostrar("acceso");
      return;
    }
    $("#cuenta").textContent = usuario.email || "";
    mostrar("app");
    pintar(); // esqueleto mientras carga
    try { await cargar(); }
    catch (e) { toast(e.message, { tipo: "error" }); }
  });
}
