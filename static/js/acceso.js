// Pantalla de acceso: Google (popup, o redirección si el popup no se puede abrir) o correo y contraseña.
import { createUserWithEmailAndPassword, getRedirectResult, GoogleAuthProvider, sendPasswordResetEmail, signInWithEmailAndPassword, signInWithPopup, signInWithRedirect } from "https://www.gstatic.com/firebasejs/12.17.1/firebase-auth.js";
import { $, ocupado } from "./comun.js";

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
const mensajeDe = (e, porDefecto) => MENSAJES[e.code] || porDefecto;
const avisar = (error = "", ok = "") => { $("#error-acceso").textContent = error; $("#ok-acceso").textContent = ok; };

// Navegadores dentro de apps (Instagram, Facebook, TikTok...) suelen bloquear el acceso con Google
const EN_APP = /FBAN|FBAV|Instagram|Line\/|TikTok|Snapchat|; wv\)/i.test(navigator.userAgent);

export function iniciarAcceso(auth) {
  const form = $("#form-acceso");
  let modoCrear = false;

  function cambiarModo(crear) {
    modoCrear = crear;
    $("#tab-entrar").setAttribute("aria-pressed", String(!crear));
    $("#tab-crear").setAttribute("aria-pressed", String(crear));
    $("#titulo-acceso").textContent = crear ? "Crea tu cuenta" : "Bienvenido de nuevo";
    $("#sub-acceso").textContent = crear ? "Solo necesitas un correo y una contraseña." : "Entra para seguir tu registro de lo que lees y ves.";
    $("#enviar-acceso").textContent = crear ? "Crear cuenta" : "Iniciar sesión";
    form.clave.autocomplete = crear ? "new-password" : "current-password";
    $("#ayuda-clave").hidden = !crear;
    $("#olvide").hidden = crear;
    avisar();
  }
  $("#tab-entrar").onclick = () => cambiarModo(false);
  $("#tab-crear").onclick = () => cambiarModo(true);
  $("#ver-clave").onclick = () => {
    const ver = form.clave.type === "password";
    form.clave.type = ver ? "text" : "password";
    $("#ver-clave").textContent = ver ? "Ocultar" : "Mostrar";
    $("#ver-clave").setAttribute("aria-label", ver ? "Ocultar contraseña" : "Mostrar contraseña");
  };

  if (EN_APP) avisar("", "Si el acceso con Google falla, abre esta página en tu navegador (Chrome o Safari) o usa tu correo.");
  getRedirectResult(auth).catch((e) => avisar(mensajeDe(e, "No se pudo entrar con Google. Intenta de nuevo.")));

  $("#entrar").onclick = () => ocupado($("#entrar"), async () => {
    avisar();
    const proveedor = new GoogleAuthProvider();
    try { await signInWithPopup(auth, proveedor); }
    catch (e) {
      if (e.code === "auth/popup-closed-by-user" || e.code === "auth/cancelled-popup-request") return;
      if (e.code === "auth/popup-blocked" || e.code === "auth/operation-not-supported-in-this-environment") {
        try { await signInWithRedirect(auth, proveedor); return; } catch (e2) { e = e2; }
      }
      avisar(mensajeDe(e, "No se pudo entrar con Google. Intenta de nuevo."));
    }
  });

  form.onsubmit = (ev) => {
    ev.preventDefault();
    const correo = form.correo.value.trim();
    const clave = form.clave.value;
    if (!form.correo.checkValidity() || !correo) { form.correo.focus(); return avisar("Escribe un correo válido."); }
    if (clave.length < 6) { form.clave.focus(); return avisar("La contraseña debe tener al menos 6 caracteres."); }
    ocupado($("#enviar-acceso"), async () => {
      avisar();
      try {
        if (modoCrear) await createUserWithEmailAndPassword(auth, correo, clave);
        else await signInWithEmailAndPassword(auth, correo, clave);
      } catch (e) {
        avisar(mensajeDe(e, modoCrear ? "No se pudo crear la cuenta." : "No se pudo iniciar sesión."));
      }
    });
  };

  $("#olvide").onclick = async () => {
    const correo = form.correo.value.trim();
    if (!correo || !form.correo.checkValidity()) { form.correo.focus(); return avisar("Escribe tu correo arriba y vuelve a pulsar."); }
    try {
      await sendPasswordResetEmail(auth, correo);
      avisar("", "Si existe una cuenta con ese correo, te enviamos un enlace para cambiar la contraseña.");
    } catch (e) { avisar(mensajeDe(e, "No se pudo enviar el correo.")); }
  };
}

export function bloquearAcceso(mensaje) {
  avisar(mensaje);
  for (const b of document.querySelectorAll("#acceso button")) b.disabled = true;
}
