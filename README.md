# Mi Bitácora

Registro de mangas, manhwas, manhuas, novelas, libros, anime, series y películas:
en qué capítulo vas, estado, nota, enlace, portada (enlace o imagen subida) y comentario.

**Tecnologías:** Python (Flask), Cloud Run, Firestore y Firebase Authentication (Google o correo y contraseña).
Frontend en JavaScript sin framework, con módulos ES (`static/js/`) y CSS propio con tokens (`static/estilo.css`).

## Qué puedes hacer
- Agregar títulos en segundos y **buscar portada y total** automáticamente (AniList para manga/manhwa/manhua/novela/anime,
  Open Library para libros y TMDB para series y películas si configuras `TMDB_API_KEY`).
- **+1 capítulo** al instante, sección **Continuar**, ordenar, buscar, filtrar por estado, tipo, **etiquetas** y **favoritos**.
- Vista de **lista o cuadrícula**, tema **claro/oscuro/sistema**, instalable como app (**PWA**).
- **Eliminar con deshacer**, **estadísticas** del año, **exportar e importar** respaldos.
- **Compartir** tu lista con un enlace de solo lectura (revocable) y **borrar tu cuenta** con todos tus datos.

## Estructura
    main.py                 servidor: almacenes, validación, API, cabeceras de seguridad
    templates/              index.html (app) y compartida.html (lista pública de solo lectura)
    static/js/              main.js (arranque), api.js, estado.js, lista.js, formulario.js, cuenta.js, acceso.js, portadas.js
    static/sw.js            service worker (solo guarda la interfaz; nunca /api/)
    firestore.rules         reglas: todo cerrado al navegador
    test_*.py               pruebas (aislamiento entre cuentas y reglas de negocio)

## Cómo protege tus datos
- Entras con Google o con correo y contraseña. El navegador envía un token en cada petición.
- El servidor **verifica el token con Firebase en cada petición** y saca el `uid` de ahí;
  nunca de lo que envíe el navegador.
- Cada cuenta guarda sus datos aparte: `usuarios/{uid}/registros/{id}` y `usuarios/{uid}/portadas/{id}`.
  Una cuenta no puede ver ni modificar los datos ni las imágenes de otra.
- Portadas subidas: JPEG, máximo 400x600 px y 300 KB (el navegador reduce la imagen solo).
- Opcional: `CORREOS_PERMITIDOS` (lista separada por comas) limita qué cuentas pueden entrar.
- Límites por cuenta: `MAX_REGISTROS` (2000 por defecto) y `MAX_ESCRITURAS_MINUTO` (120).
- Cabeceras de seguridad: CSP, `X-Frame-Options`, HSTS (en Cloud Run) y `nosniff`.
- La lista compartida solo muestra título, tipo, estado, avance, nota y portada; nunca comentarios, enlaces ni correo.

## Publicar gratis en Vercel (sin tarjeta)
Usa Firebase en el plan gratuito **Spark** (Authentication + Firestore) y Vercel Hobby para el servidor.

1. **Firebase > Authentication > Método de acceso**: habilita Google y Correo electrónico/contraseña.
2. **Firebase > Firestore Database > Crear base de datos** (modo producción). En **Reglas** pega `firestore.rules` y publica.
3. **Firebase > Configuración del proyecto > Cuentas de servicio > Generar nueva clave privada**.
   Se descarga un `.json`. Es una contraseña de administrador: **no lo subas a GitHub ni lo compartas**.
4. En vercel.com entra con GitHub > **Add New > Project** > importa este repositorio (sin cambiar nada del build).
5. Antes de **Deploy**, en **Environment Variables** agrega:
   - `FIREBASE_API_KEY` = la `apiKey` de tu app web
   - `FIREBASE_PROJECT_ID` = el `projectId`
   - `FIREBASE_SERVICE_ACCOUNT` = el contenido completo del `.json` del paso 3 (pégalo tal cual)
   - Opcionales: `CORREOS_PERMITIDOS`, `TMDB_API_KEY`
6. **Deploy**. Luego en **Firebase > Authentication > Configuración > Dominios autorizados** agrega tu dominio
   de Vercel (por ejemplo `mi-bitacora.vercel.app`).

Cada `git push` a `main` vuelve a publicar solo. Límites gratuitos: revisa los cupos vigentes de Vercel Hobby
y de Firestore Spark (aprox. 50.000 lecturas y 20.000 escrituras al día). Si se agotan, Firestore deja de
responder hasta el día siguiente, pero **no cobra**.

## Publicar en Google Cloud (paso a paso)

### 1. Agregar Firebase a tu proyecto y crear la app web
1. Abre https://console.firebase.google.com > **Agregar proyecto** > elige tu proyecto de
   Google Cloud existente (el mismo donde publicarás). Desactiva Google Analytics.
2. Engranaje junto a "Descripción general" > **Configuración del proyecto** > pestaña **General** >
   **Tus apps** > icono **`</>` (Web)** > apodo `mi-bitacora` > **no** marques Firebase Hosting > Registrar.
3. Copia el valor de **`apiKey`** (empieza con `AIza`). Lo pedirá `desplegar.sh`.

### 2. Activar el proveedor Google
1. Menú **Compilación > Authentication > Comenzar**.
2. Pestaña **Método de acceso** > **Google** > **Habilitar**.
3. Elige tu correo como "correo de asistencia del proyecto" > **Guardar**.
4. **Agregar proveedor nuevo** > **Correo electrónico/contraseña** > activa solo la primera opción > **Guardar**.
   Así también se puede crear una cuenta con correo y contraseña.

> Google como proveedor no tiene costo. No actives el acceso por teléfono (SMS) ni aceptes
> actualizaciones de Authentication que no necesites.

### 3. Publicar
1. Abre Cloud Shell (icono `>_`), menú de tres puntos > **Subir** > `mi-bitacora.zip`.
2. Ejecuta:

       unzip -o mi-bitacora.zip && cd mi-bitacora
       gcloud config set project TU_ID_DE_PROYECTO
       bash desplegar.sh

3. Pega la `apiKey` cuando la pida. Si quieres que solo tu correo pueda entrar, escríbelo cuando
   pregunte por los correos permitidos.
4. Al terminar muestra el enlace de la app y el dominio que debes autorizar (paso siguiente).

### 4. Autorizar el dominio de Cloud Run en Firebase
Sin esto, el botón de Google falla con "dominio no autorizado".
1. Firebase > **Authentication > Configuración > Dominios autorizados** > **Agregar dominio**.
2. Escribe el dominio que mostró el script, sin `https://` (algo como
   `mi-bitacora-123456789.us-central1.run.app`) > **Agregar**.
   (`localhost` ya viene autorizado.)

### 5. Probar
Abre el enlace y pulsa **Continuar con Google** (o crea una cuenta con correo). Para comprobar el aislamiento, entra con una
segunda cuenta de Google: debe verse vacía, sin nada de la primera.

### 6. Migrar datos antiguos (solo si tenías datos en `registros` / `portadas`)
Primero entra a la app una vez con tu cuenta. Luego, en Cloud Shell, dentro de la carpeta:

    pip install --user -r requirements.txt
    python3 migrar.py --correo TU_CORREO@gmail.com --simular   # solo cuenta, no escribe
    python3 migrar.py --correo TU_CORREO@gmail.com             # copia de verdad

Copia `registros/{id}` y `portadas/{id}` a `usuarios/{tu uid}/...` con el mismo id. **No borra los
originales** y se puede repetir sin duplicar. La app no migra sola a propósito: así los datos
viejos nunca se asignan a la primera persona que entre.

### Firestore: reglas
La app accede a Firestore solo desde el servidor. Para que nadie lo use directo desde un navegador,
copia el contenido de `firestore.rules` en Firebase > **Firestore Database > Reglas** > **Publicar**.

El servidor no se ve afectado: usa credenciales de administrador.

### Opcional: datos de series y películas
Crea una cuenta gratuita en themoviedb.org, copia el "token de lectura de la API" y despliega con:

    TMDB_API_KEY=eyJ... bash desplegar.sh

### Respaldos automáticos (recomendado)
Activa la recuperación a un punto en el tiempo (7 días) de Firestore:

    gcloud firestore databases update --database='(default)' --enable-pitr

Revisa su precio vigente antes. Además, cada persona puede descargar su respaldo desde ⚙️ > Respaldos.

## Evitar cobros
- Pon un presupuesto con alerta: Consola de Google Cloud > **Facturación > Presupuestos y alertas** >
  crea uno de 1 USD con alertas al 50 % y 100 %. (Las alertas avisan; no cortan el gasto solas.)
- El servicio usa `--max-instances 1` y `--min-instances 0` (no cuesta si nadie lo usa).
- Revisa la página de precios vigentes de Cloud Run, Firestore, Cloud Build y Artifact Registry:
  los cupos gratuitos pueden cambiar.

## Probar en tu computadora
    pip install -r requirements-dev.txt
    python -m pytest -q        # aislamiento entre usuarios, reglas de negocio, importar, compartir...

Las pruebas también corren solas en GitHub Actions en cada push (`.github/workflows/pruebas.yml`).

Para abrir la app local necesitas el mismo Firebase y credenciales de Google:

    gcloud auth application-default login
    FIREBASE_API_KEY=AIza... FIREBASE_PROJECT_ID=tu-proyecto python main.py   # http://127.0.0.1:8080

Los datos locales se guardan en `datos.json`, separados por cuenta (está en `.gitignore`).

## Versión de los datos
Cada registro lleva `v` (versión del esquema, hoy 1). Los campos nuevos se rellenan solos al
leer y guardar (`validar()` en `main.py`), así que agregar campos no exige migraciones.

## Borrar al terminar
    gcloud run services delete mi-bitacora --region us-central1

Eso quita la app. La base de datos y la imagen en Artifact Registry
(repositorio `cloud-run-source-deploy`) se borran aparte desde la consola.
