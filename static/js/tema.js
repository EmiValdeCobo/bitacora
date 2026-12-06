// Se carga antes de pintar para evitar un destello del tema equivocado.
try {
  const t = localStorage.getItem("tema");
  if (t === "claro" || t === "oscuro") document.documentElement.dataset.tema = t;
} catch { /* sin localStorage: se usa el del sistema */ }
