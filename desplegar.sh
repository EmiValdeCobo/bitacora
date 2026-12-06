#!/usr/bin/env bash
# Publica Mi Bitácora en Cloud Run con Firestore e inicio de sesión con Google.
# Ejecutar en Google Cloud Shell:  bash desplegar.sh
# Antes: crea la app web en Firebase y activa Google (pasos 1 a 3 del README).
set -euo pipefail
cd "$(dirname "$0")"

REGION="${REGION:-us-central1}"
SERVICIO="mi-bitacora"
PROYECTO="$(gcloud config get-value project 2>/dev/null || true)"

if [[ -z "$PROYECTO" || "$PROYECTO" == "(unset)" ]]; then
  echo "No hay proyecto seleccionado. Ejecuta:  gcloud config set project TU_ID_DE_PROYECTO"
  exit 1
fi
echo "Proyecto: $PROYECTO   Región: $REGION"

# Clave web de Firebase (no es un secreto: va en el navegador; se protege con los dominios autorizados)
API_KEY="${FIREBASE_API_KEY:-}"
if [[ -z "$API_KEY" ]]; then
  echo "Pega la apiKey de tu app web de Firebase (empieza con AIza; Firebase > Configuración del proyecto > Tus apps)."
  read -rp "apiKey: " API_KEY
fi
if [[ ! "$API_KEY" =~ ^AIza[0-9A-Za-z_-]{20,}$ ]]; then
  echo "Esa apiKey no parece válida. Vuelve a ejecutar el script."; exit 1
fi

# Opcional: limitar quién puede entrar (cada cuenta solo ve lo suyo de todos modos)
CORREOS="${CORREOS_PERMITIDOS:-}"
if [[ -z "$CORREOS" && -t 0 ]]; then
  read -rp "Correos de Google permitidos, separados por coma (Enter = cualquier cuenta de Google): " CORREOS
fi

echo "1/4 Activando servicios..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com firestore.googleapis.com iam.googleapis.com \
  identitytoolkit.googleapis.com

echo "2/4 Preparando la base de datos..."
if ! gcloud firestore databases describe --database='(default)' >/dev/null 2>&1; then
  gcloud firestore databases create --location="$REGION" --type=firestore-native
fi

echo "3/4 Configurando permisos..."
CUENTA="bitacora-app@${PROYECTO}.iam.gserviceaccount.com"
if ! gcloud iam service-accounts describe "$CUENTA" >/dev/null 2>&1; then
  gcloud iam service-accounts create bitacora-app --display-name="Mi Bitacora"
  sleep 20
fi
gcloud projects add-iam-policy-binding "$PROYECTO" \
  --member="serviceAccount:$CUENTA" --role="roles/datastore.user" --condition=None >/dev/null
NUMERO="$(gcloud projects describe "$PROYECTO" --format='value(projectNumber)')"
gcloud projects add-iam-policy-binding "$PROYECTO" \
  --member="serviceAccount:${NUMERO}-compute@developer.gserviceaccount.com" \
  --role="roles/run.builder" --condition=None >/dev/null
sleep 30

echo "4/4 Publicando (tarda unos minutos)..."
VARIABLES="$(mktemp --suffix=.yaml)"
trap 'rm -f "$VARIABLES"' EXIT
TMDB_API_KEY="${TMDB_API_KEY:-}" API_KEY="$API_KEY" PROYECTO="$PROYECTO" CORREOS="$CORREOS" python3 -c '
import json, os
v = {
    "FIREBASE_API_KEY": os.environ["API_KEY"],
    "FIREBASE_PROJECT_ID": os.environ["PROYECTO"],
    "FIREBASE_AUTH_DOMAIN": os.environ["PROYECTO"] + ".firebaseapp.com",
}
if os.environ.get("TMDB_API_KEY", "").strip():
    v["TMDB_API_KEY"] = os.environ["TMDB_API_KEY"].strip()  # opcional: datos de series y películas
if os.environ["CORREOS"].strip():
    v["CORREOS_PERMITIDOS"] = os.environ["CORREOS"].strip()
print(json.dumps(v))
' > "$VARIABLES"

# --env-vars-file reemplaza todas las variables anteriores del servicio
gcloud run deploy "$SERVICIO" --source . --region "$REGION" \
  --allow-unauthenticated --service-account "$CUENTA" \
  --max-instances 1 --min-instances 0 --memory 512Mi --env-vars-file "$VARIABLES" --quiet

URL="$(gcloud run services describe "$SERVICIO" --region "$REGION" --format='value(status.url)')"
DOMINIO="${URL#https://}"
echo
echo "Listo. Tu app está en: $URL"
echo
echo "ÚLTIMO PASO (sin esto el botón de Google da error):"
echo "  Firebase > Authentication > Configuración > Dominios autorizados > Agregar dominio:"
echo "  $DOMINIO"
echo "  https://console.firebase.google.com/project/$PROYECTO/authentication/settings"
echo
echo "Si tenías datos de la versión anterior, entra una vez a la app y luego copia tus datos con:"
echo "  python3 migrar.py --correo TU_CORREO --simular   # y luego sin --simular"
