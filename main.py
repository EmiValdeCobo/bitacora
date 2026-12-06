"""Mi Bitácora: registro personal de mangas, manhwas, series, películas y más.

Cada persona entra con su cuenta (Firebase Authentication: Google o correo). El servidor
verifica el token en CADA petición y saca el uid del token: nunca de lo que envía el
navegador. Los datos viven separados por usuario:
    usuarios/{uid}                    perfil (enlace para compartir, contador)
    usuarios/{uid}/registros/{id}
    usuarios/{uid}/portadas/{id}
    compartidos/{token}               -> {"uid"} (solo lectura pública, revocable)
"""
import base64
import binascii
import json
import logging
import os
import re
import secrets
import struct
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, abort, g, jsonify, render_template, request

TIPOS = {"manga": "Manga", "manhwa": "Manhwa", "manhua": "Manhua", "novela": "Novela", "libro": "Libro",
         "anime": "Anime", "serie": "Serie", "pelicula": "Película"}
ESTADOS = {"en_progreso": "En progreso", "pendiente": "Pendiente", "completado": "Terminado",
           "pausado": "Pausado", "abandonado": "Abandonado"}
VERSION_DATOS = 1

# K_SERVICE existe en Cloud Run y VERCEL en Vercel: en ambos se usa Firestore
EN_NUBE = bool(os.environ.get("K_SERVICE") or os.environ.get("VERCEL"))


def cuenta_de_servicio():
    """Lee la cuenta de servicio de Firebase desde FIREBASE_SERVICE_ACCOUNT (el JSON completo).

    Hace falta fuera de Google Cloud (por ejemplo en Vercel). En Cloud Run no se usa:
    allí las credenciales vienen solas. Devuelve un dict o None.
    """
    crudo = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    if not crudo:
        return None
    try:
        datos = json.loads(crudo if crudo.startswith("{") else base64.b64decode(crudo).decode())
    except (ValueError, binascii.Error):
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT no es un JSON válido")
    if datos.get("type") != "service_account":
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT debe ser la clave JSON de una cuenta de servicio")
    return datos

# Portadas subidas: JPEG, máximo 400x600 px y 300 KB
PORTADA_MAX_BYTES = 300 * 1024
PORTADA_MAX_ANCHO = 400
PORTADA_MAX_ALTO = 600

# Límites por cuenta (evitan abuso y costos)
MAX_REGISTROS = int(os.environ.get("MAX_REGISTROS", 2000))
MAX_ESCRITURAS_MINUTO = int(os.environ.get("MAX_ESCRITURAS_MINUTO", 120))
MAX_ETIQUETAS = 10

ID_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
UID_VALIDO = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
TOKEN_VALIDO = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

log = logging.getLogger("bitacora")


class ErrorAcceso(Exception):
    """Fallo al identificar a la persona. `codigo` es el estado HTTP."""

    def __init__(self, mensaje, codigo=401):
        super().__init__(mensaje)
        self.mensaje, self.codigo = mensaje, codigo


class NoExiste(Exception):
    """El registro desapareció entre la lectura y la escritura."""


# ---------------------------------------------------------------- almacenes
class AlmacenLocal:
    """Guarda en un archivo JSON, separado por uid. Sirve para pruebas sin Google Cloud."""

    def __init__(self, ruta):
        self.ruta = ruta
        self.candado = threading.RLock()

    def _leer(self):
        if not os.path.exists(self.ruta):
            return {}
        with open(self.ruta, encoding="utf-8") as f:
            return json.load(f)

    def _escribir(self, datos):
        carpeta = os.path.dirname(os.path.abspath(self.ruta))
        fd, tmp = tempfile.mkstemp(dir=carpeta, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.ruta)  # escritura atómica

    @staticmethod
    def _usuario(datos, uid):
        u = datos.setdefault("usuarios", {}).setdefault(uid, {})
        u.setdefault("registros", {}), u.setdefault("portadas", {}), u.setdefault("perfil", {})
        return u

    def listar(self, uid):
        with self.candado:
            regs = self._usuario(self._leer(), uid)["registros"]
            return [dict(v, id=k) for k, v in regs.items()]

    def contar(self, uid):
        with self.candado:
            return len(self._usuario(self._leer(), uid)["registros"])

    def obtener(self, uid, id_):
        with self.candado:
            v = self._usuario(self._leer(), uid)["registros"].get(id_)
            return dict(v, id=id_) if v else None

    def crear(self, uid, item):
        with self.candado:
            datos = self._leer()
            id_ = uuid.uuid4().hex
            self._usuario(datos, uid)["registros"][id_] = item
            self._escribir(datos)
            return dict(item, id=id_)

    def crear_varios(self, uid, items):
        with self.candado:
            datos = self._leer()
            regs = self._usuario(datos, uid)["registros"]
            for item in items:
                regs[uuid.uuid4().hex] = item
            self._escribir(datos)

    def actualizar(self, uid, id_, cambios):
        with self.candado:
            datos = self._leer()
            regs = self._usuario(datos, uid)["registros"]
            if id_ not in regs:
                raise NoExiste()
            regs[id_].update(cambios)
            self._escribir(datos)
            return dict(regs[id_], id=id_)

    def borrar(self, uid, id_):
        with self.candado:
            datos = self._leer()
            u = self._usuario(datos, uid)
            u["registros"].pop(id_, None)
            u["portadas"].pop(id_, None)
            self._escribir(datos)

    def guardar_portada(self, uid, id_, jpeg, version):
        with self.candado:
            datos = self._leer()
            u = self._usuario(datos, uid)
            u["portadas"][id_] = {"datos": base64.b64encode(jpeg).decode(), "actualizado": version}
            u["registros"][id_].update(portada_subida=True, portada_version=version)
            self._escribir(datos)

    def leer_portada(self, uid, id_):
        with self.candado:
            p = self._usuario(self._leer(), uid)["portadas"].get(id_)
            return base64.b64decode(p["datos"]) if p else None

    def borrar_portada(self, uid, id_):
        with self.candado:
            datos = self._leer()
            u = self._usuario(datos, uid)
            u["portadas"].pop(id_, None)
            if id_ in u["registros"]:
                u["registros"][id_].update(portada_subida=False, portada_version=None)
            self._escribir(datos)

    def perfil(self, uid):
        with self.candado:
            return dict(self._usuario(self._leer(), uid)["perfil"])

    def guardar_perfil(self, uid, cambios):
        with self.candado:
            datos = self._leer()
            self._usuario(datos, uid)["perfil"].update(cambios)
            self._escribir(datos)

    def compartido(self, token):
        with self.candado:
            return self._leer().get("compartidos", {}).get(token)

    def guardar_compartido(self, token, uid):
        with self.candado:
            datos = self._leer()
            datos.setdefault("compartidos", {})[token] = uid
            self._escribir(datos)

    def borrar_compartido(self, token):
        with self.candado:
            datos = self._leer()
            datos.setdefault("compartidos", {}).pop(token, None)
            self._escribir(datos)

    def borrar_cuenta(self, uid):
        with self.candado:
            datos = self._leer()
            token = datos.get("usuarios", {}).get(uid, {}).get("perfil", {}).get("compartir")
            if token:
                datos.setdefault("compartidos", {}).pop(token, None)
            datos.get("usuarios", {}).pop(uid, None)
            self._escribir(datos)


class AlmacenFirestore:
    """usuarios/{uid}/registros/{id}, usuarios/{uid}/portadas/{id} y compartidos/{token}."""

    def __init__(self, cliente=None):
        if cliente is None:
            from google.cloud import firestore

            info = cuenta_de_servicio()
            if info:
                from google.oauth2 import service_account

                credenciales = service_account.Credentials.from_service_account_info(info)
                cliente = firestore.Client(project=info["project_id"], credentials=credenciales)
            else:
                cliente = firestore.Client()
        self.db = cliente

    def _usuario(self, uid):
        return self.db.collection("usuarios").document(uid)

    def _regs(self, uid):
        return self._usuario(uid).collection("registros")

    def _port(self, uid):
        return self._usuario(uid).collection("portadas")

    def listar(self, uid):
        return [dict(d.to_dict(), id=d.id) for d in self._regs(uid).stream()]

    def contar(self, uid):
        col = self._regs(uid)
        if hasattr(col, "count"):  # agregación: 1 lectura por cada 1000 documentos
            return int(col.count().get()[0][0].value)
        return sum(1 for _ in col.stream())

    def obtener(self, uid, id_):
        d = self._regs(uid).document(id_).get()
        return dict(d.to_dict(), id=d.id) if d.exists else None

    def crear(self, uid, item):
        ref = self._regs(uid).document()
        ref.set(item)
        return dict(item, id=ref.id)

    def crear_varios(self, uid, items):
        for item in items:  # pocas escrituras; un batch no aporta en este volumen
            self._regs(uid).document().set(item)

    def actualizar(self, uid, id_, cambios):
        try:
            self._regs(uid).document(id_).update(cambios)
        except Exception as e:  # google.api_core.exceptions.NotFound (o KeyError en el simulado)
            if type(e).__name__ in ("NotFound", "KeyError"):
                raise NoExiste() from e
            raise
        return self.obtener(uid, id_)

    def borrar(self, uid, id_):
        self._regs(uid).document(id_).delete()
        self._port(uid).document(id_).delete()

    def guardar_portada(self, uid, id_, jpeg, version):
        self._port(uid).document(id_).set({"datos": jpeg, "actualizado": version})
        self._regs(uid).document(id_).update({"portada_subida": True, "portada_version": version})

    def leer_portada(self, uid, id_):
        d = self._port(uid).document(id_).get()
        return bytes(d.to_dict()["datos"]) if d.exists else None

    def borrar_portada(self, uid, id_):
        self._port(uid).document(id_).delete()
        self._regs(uid).document(id_).update({"portada_subida": False, "portada_version": None})

    def perfil(self, uid):
        d = self._usuario(uid).get()
        return d.to_dict() if d.exists else {}

    def guardar_perfil(self, uid, cambios):
        ref = self._usuario(uid)
        ref.set(dict(self.perfil(uid), **cambios))

    def compartido(self, token):
        d = self.db.collection("compartidos").document(token).get()
        return d.to_dict().get("uid") if d.exists else None

    def guardar_compartido(self, token, uid):
        self.db.collection("compartidos").document(token).set({"uid": uid})

    def borrar_compartido(self, token):
        self.db.collection("compartidos").document(token).delete()

    def borrar_cuenta(self, uid):
        token = self.perfil(uid).get("compartir")
        if token:
            self.borrar_compartido(token)
        for col in (self._regs(uid), self._port(uid)):
            for d in col.stream():
                col.document(d.id).delete()
        self._usuario(uid).delete()


# ------------------------------------------------------- verificación de token
def verificador_firebase(proyecto):
    """Devuelve una función token -> {"uid", "email", "verificado"} que valida con Firebase Admin.

    Comprueba firma, caducidad, emisor y que el token sea de ESTE proyecto.
    """
    import firebase_admin
    import firebase_admin.credentials
    from firebase_admin import auth
    from google.auth.exceptions import DefaultCredentialsError

    try:
        app = firebase_admin.get_app()
    except ValueError:
        info = cuenta_de_servicio()
        credencial = firebase_admin.credentials.Certificate(info) if info else None
        app = firebase_admin.initialize_app(credencial, options={"projectId": proyecto})

    def verificar(token):
        try:
            d = auth.verify_id_token(token, app=app)
        except auth.ExpiredIdTokenError:
            raise ErrorAcceso("La sesión caducó. Vuelve a entrar.", 401)
        except (auth.InvalidIdTokenError, ValueError):
            raise ErrorAcceso("Sesión no válida", 401)
        except (auth.CertificateFetchError, DefaultCredentialsError):
            raise ErrorAcceso("No se pudo verificar la sesión. Intenta de nuevo.", 503)
        return {"uid": d.get("uid"), "email": d.get("email", ""), "verificado": bool(d.get("email_verified"))}

    return verificar


def verificador_sin_configurar(token):
    raise ErrorAcceso("Falta configurar Firebase (FIREBASE_PROJECT_ID).", 503)


def borrador_firebase(uid):
    """Borra la cuenta de Firebase Authentication (los datos se borran antes)."""
    from firebase_admin import auth

    try:
        auth.delete_user(uid)
    except auth.UserNotFoundError:
        pass


def ahora():
    return datetime.now(timezone.utc).isoformat()


def numero(valor, nombre, maximo=100000):
    if valor in (None, ""):
        return None
    if isinstance(valor, bool):
        raise ValueError(f"{nombre} debe ser un número")
    try:
        n = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{nombre} debe ser un número")
    if not 0 <= n <= maximo:  # también rechaza NaN
        raise ValueError(f"{nombre} debe estar entre 0 y {maximo}")
    return int(n) if n.is_integer() else round(n, 2)


def texto(valor, largo):
    return str(valor or "").strip()[:largo]


def etiquetas(valor):
    if valor in (None, ""):
        return []
    if isinstance(valor, str):
        valor = valor.split(",")
    if not isinstance(valor, list):
        raise ValueError("Etiquetas no válidas")
    limpias = []
    for e in valor:
        e = texto(e, 30).lower()
        if e and e not in limpias:
            limpias.append(e)
    if len(limpias) > MAX_ETIQUETAS:
        raise ValueError(f"Máximo {MAX_ETIQUETAS} etiquetas")
    return limpias


def validar(datos, actual=None):
    """Devuelve el registro completo y válido, mezclando los cambios con lo actual."""
    if not isinstance(datos, dict):
        raise ValueError("Datos inválidos")
    base = {
        "titulo": "", "tipo": "manga", "estado": "en_progreso", "progreso": 0,
        "total": None, "temporada": None, "nota": None, "enlace": "",
        "portada": "", "comentario": "", "etiquetas": [], "favorito": False,
    }
    if actual:
        base.update({k: actual.get(k, v) for k, v in base.items()})
    base.update({k: v for k, v in datos.items() if k in base})

    item = {
        "titulo": texto(base["titulo"], 150),
        "tipo": base["tipo"],
        "estado": base["estado"],
        "progreso": numero(base["progreso"], "El capítulo") or 0,
        "total": numero(base["total"], "El total") or None,
        "temporada": numero(base["temporada"], "La temporada", 200),
        "nota": numero(base["nota"], "La nota", 10),
        "enlace": texto(base["enlace"], 500),
        "portada": texto(base["portada"], 500),
        "comentario": texto(base["comentario"], 1000),
        "etiquetas": etiquetas(base["etiquetas"]),
        "favorito": base["favorito"] in (True, "true", "on", "1", 1),
        "v": VERSION_DATOS,
    }
    if not item["titulo"]:
        raise ValueError("Escribe un título")
    if item["tipo"] not in TIPOS:
        raise ValueError("Tipo no válido")
    if item["estado"] not in ESTADOS:
        raise ValueError("Estado no válido")
    for campo in ("enlace", "portada"):
        if item[campo] and not item[campo].lower().startswith(("http://", "https://")):
            raise ValueError(f"El campo {campo} debe empezar con http:// o https://")

    if item["tipo"] == "pelicula":
        item.update(progreso=0, total=None, temporada=None)
    elif item["total"]:
        recien_terminado = item["estado"] == "completado" and (
            not actual or actual.get("estado") != "completado"
        )
        if recien_terminado:
            item["progreso"] = item["total"]
        elif item["progreso"] >= item["total"]:
            item["progreso"] = item["total"]
            item["estado"] = "completado"
        elif item["estado"] == "completado":
            item["estado"] = "en_progreso"  # salieron capítulos nuevos o se corrigió el avance

    # Fechas automáticas: cuándo empezó y cuándo terminó
    antes = actual or {}
    item["iniciado_en"] = antes.get("iniciado_en")
    item["terminado_en"] = antes.get("terminado_en")
    if item["estado"] in ("en_progreso", "completado") and not item["iniciado_en"]:
        item["iniciado_en"] = ahora()
    if item["estado"] == "completado" and antes.get("estado") != "completado":
        item["terminado_en"] = ahora()
    elif item["estado"] != "completado":
        item["terminado_en"] = None
    return item


def medir_jpeg(datos):
    """Devuelve (ancho, alto) de un JPEG leyendo su cabecera; lanza ValueError si no es JPEG válido."""
    if not datos.startswith(b"\xff\xd8\xff"):
        raise ValueError("La portada debe ser una imagen JPEG")
    i, n = 2, len(datos)
    while i + 4 <= n:
        if datos[i] != 0xFF:
            break
        m = datos[i + 1]
        if m == 0xFF:  # relleno
            i += 1
        elif m == 0x01 or 0xD0 <= m <= 0xD8:  # marcadores sin longitud
            i += 2
        elif m in (0xD9, 0xDA):  # fin o datos de imagen: ya no hay SOF
            break
        else:
            largo = struct.unpack(">H", datos[i + 2:i + 4])[0]
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                if i + 9 > n:
                    break
                alto, ancho = struct.unpack(">HH", datos[i + 5:i + 9])
                if not ancho or not alto:
                    break
                return ancho, alto
            i += 2 + largo
    raise ValueError("El archivo JPEG está dañado")


def leer_portada_enviada(cuerpo):
    """Valida {"imagen": base64 o data URL} y devuelve los bytes del JPEG."""
    if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("imagen"), str):
        raise ValueError("Falta la imagen")
    b64 = cuerpo["imagen"].split(",", 1)[-1] if cuerpo["imagen"].startswith("data:") else cuerpo["imagen"]
    try:
        jpeg = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("La imagen no es válida")
    if len(jpeg) > PORTADA_MAX_BYTES:
        raise ValueError("La portada pesa más de 300 KB")
    ancho, alto = medir_jpeg(jpeg)
    if ancho > PORTADA_MAX_ANCHO or alto > PORTADA_MAX_ALTO:
        raise ValueError(f"La portada no puede pasar de {PORTADA_MAX_ANCHO}x{PORTADA_MAX_ALTO} px")
    return jpeg


# --------------------------------------------------- búsqueda de datos externos
def _pedir_json(url, datos=None, cabeceras=None, espera=6):
    req = urllib.request.Request(url, data=json.dumps(datos).encode() if datos else None,
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          "User-Agent": "mi-bitacora/1.0", **(cabeceras or {})})
    with urllib.request.urlopen(req, timeout=espera) as r:  # noqa: S310 (URLs fijas https)
        return json.load(r)


ANILIST = """query ($q: String, $tipo: MediaType, $pais: CountryCode) {
  Page(perPage: 6) { media(search: $q, type: $tipo, countryOfOrigin: $pais, sort: SEARCH_MATCH) {
    title { romaji english } coverImage { large } chapters episodes format } } }"""


def buscador_externo(q, tipo):
    """Busca título, portada y total en AniList, Open Library o TMDB. Devuelve una lista corta."""
    if tipo in ("manga", "manhwa", "manhua", "novela", "anime"):
        variables = {"q": q, "tipo": "ANIME" if tipo == "anime" else "MANGA"}
        variables["pais"] = {"manga": "JP", "manhwa": "KR", "manhua": "CN"}.get(tipo)
        if not variables["pais"]:
            del variables["pais"]
        d = _pedir_json("https://graphql.anilist.co", {"query": ANILIST, "variables": variables})
        return [{"titulo": m["title"]["english"] or m["title"]["romaji"], "portada": (m.get("coverImage") or {}).get("large") or "",
                 "total": m.get("episodes") if tipo == "anime" else m.get("chapters")}
                for m in d["data"]["Page"]["media"]]
    if tipo == "libro":
        d = _pedir_json("https://openlibrary.org/search.json?limit=6&fields=title,cover_i&q=" + urllib.parse.quote(q))
        return [{"titulo": b["title"], "total": None,
                 "portada": f"https://covers.openlibrary.org/b/id/{b['cover_i']}-L.jpg" if b.get("cover_i") else ""}
                for b in d.get("docs", [])]
    clave = os.environ.get("TMDB_API_KEY", "")
    if not clave:
        return []
    ruta = "movie" if tipo == "pelicula" else "tv"
    d = _pedir_json(f"https://api.themoviedb.org/3/search/{ruta}?language=es-MX&query=" + urllib.parse.quote(q),
                    cabeceras={"Authorization": f"Bearer {clave}"})
    return [{"titulo": r.get("title") or r.get("name"), "total": None,
             "portada": f"https://image.tmdb.org/t/p/w342{r['poster_path']}" if r.get("poster_path") else ""}
            for r in d.get("results", [])[:6]]


# ------------------------------------------------------------------- la app
class Limitador:
    """Cuenta escrituras por uid en una ventana de 60 s (en memoria: basta con 1 instancia)."""

    def __init__(self, maximo):
        self.maximo, self.marcas, self.candado = maximo, defaultdict(deque), threading.Lock()

    def permitir(self, uid):
        ahora_ = time.monotonic()
        with self.candado:
            q = self.marcas[uid]
            while q and ahora_ - q[0] > 60:
                q.popleft()
            if len(q) >= self.maximo:
                return False
            q.append(ahora_)
            return True


CAMPOS_PUBLICOS = ("titulo", "tipo", "estado", "progreso", "total", "temporada", "nota", "portada", "favorito")


def crear_app(almacen=None, verificador=None, borrador=None, buscador=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # importar respaldos grandes; portadas se validan aparte

    config_web = {
        "apiKey": os.environ.get("FIREBASE_API_KEY", ""),
        "projectId": os.environ.get("FIREBASE_PROJECT_ID", ""),
    }
    config_web["authDomain"] = os.environ.get("FIREBASE_AUTH_DOMAIN") or (
        f"{config_web['projectId']}.firebaseapp.com" if config_web["projectId"] else ""
    )
    permitidos = {c.strip().lower() for c in os.environ.get("CORREOS_PERMITIDOS", "").split(",") if c.strip()}

    if EN_NUBE and not (config_web["apiKey"] and config_web["projectId"]):
        raise RuntimeError("Faltan las variables FIREBASE_API_KEY y FIREBASE_PROJECT_ID")
    if verificador is None:
        verificador = (
            verificador_firebase(config_web["projectId"]) if config_web["projectId"] else verificador_sin_configurar
        )
    if almacen is None:
        almacen = AlmacenFirestore() if EN_NUBE else AlmacenLocal("datos.json")
    borrador = borrador or (borrador_firebase if config_web["projectId"] else (lambda uid: None))
    buscador = buscador or buscador_externo
    limitador = Limitador(MAX_ESCRITURAS_MINUTO)

    auth_dominio = config_web["authDomain"] or "*.firebaseapp.com"
    csp = "; ".join([
        "default-src 'self'",
        "script-src 'self' https://www.gstatic.com https://apis.google.com",
        "style-src 'self'",
        "img-src 'self' https: data: blob:",
        "connect-src 'self' https://www.gstatic.com https://identitytoolkit.googleapis.com "
        "https://securetoken.googleapis.com https://www.googleapis.com",
        f"frame-src https://{auth_dominio} https://accounts.google.com https://apis.google.com",
        "manifest-src 'self'",
        "worker-src 'self'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "object-src 'none'",
    ])

    def protegido(f):
        @wraps(f)
        def envoltura(*a, **kw):
            cab = request.headers.get("Authorization", "")
            if not cab.startswith("Bearer ") or not cab[7:].strip():
                return jsonify(error="Inicia sesión"), 401
            try:
                usuario = verificador(cab[7:].strip())
            except ErrorAcceso as e:
                return jsonify(error=e.mensaje), e.codigo
            uid = usuario.get("uid")
            if not isinstance(uid, str) or not UID_VALIDO.match(uid):
                return jsonify(error="Sesión no válida"), 401
            if permitidos and not (usuario.get("verificado") and usuario.get("email", "").lower() in permitidos):
                return jsonify(error="Esta cuenta no tiene acceso"), 403
            # El uid sale SOLO del token verificado, nunca de la petición
            g.uid = uid
            if request.method in ("POST", "PATCH", "PUT") and not request.is_json:
                return jsonify(error="Se esperaba JSON"), 415
            if not ID_VALIDO.match(str(kw.get("id_", "x"))):
                return jsonify(error="No existe"), 404
            if request.method != "GET" and not limitador.permitir(uid):
                return jsonify(error="Vas muy rápido. Espera un minuto."), 429
            return f(*a, **kw)

        return envoltura

    @app.after_request
    def cabeceras(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Content-Security-Policy"] = csp
        r.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"  # popup de Google
        if EN_NUBE:
            r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/") and "Cache-Control" not in r.headers:
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.errorhandler(413)
    def demasiado_grande(_):
        return jsonify(error="El archivo es demasiado grande"), 413

    @app.errorhandler(Exception)
    def error_inesperado(e):
        from werkzeug.exceptions import HTTPException

        if isinstance(e, HTTPException):
            if request.path.startswith("/api/"):
                return jsonify(error=e.description), e.code
            return e
        log.exception("Error inesperado")
        return jsonify(error="Algo salió mal en el servidor. Intenta de nuevo."), 500

    def con_registro(f):
        """Carga el registro de la cuenta o responde 404."""
        @wraps(f)
        def envoltura(id_):
            actual = almacen.obtener(g.uid, id_)
            if not actual:
                return jsonify(error="No existe"), 404
            try:
                return f(id_, actual)
            except NoExiste:
                return jsonify(error="No existe"), 404
        return envoltura

    @app.get("/")
    def inicio():
        return render_template("index.html", config_web=config_web,
                               tipos=list(TIPOS.items()), estados=list(ESTADOS.items()))  # listas: conservan el orden

    @app.get("/sw.js")
    def service_worker():
        r = app.send_static_file("sw.js")
        r.headers["Cache-Control"] = "no-cache"
        r.headers["Service-Worker-Allowed"] = "/"
        return r

    @app.get("/manifest.webmanifest")
    def manifiesto():
        r = app.send_static_file("manifest.webmanifest")
        r.mimetype = "application/manifest+json"
        return r

    @app.get("/api/registros")
    @protegido
    def listar():
        items = almacen.listar(g.uid)
        items.sort(key=lambda i: i.get("actualizado", ""), reverse=True)
        return jsonify(items)

    @app.post("/api/registros")
    @protegido
    def crear():
        try:
            item = validar(request.get_json(silent=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        if almacen.contar(g.uid) >= MAX_REGISTROS:
            return jsonify(error=f"Llegaste al máximo de {MAX_REGISTROS} títulos."), 409
        item["creado"] = item["actualizado"] = ahora()
        return jsonify(almacen.crear(g.uid, item)), 201

    @app.patch("/api/registros/<id_>")
    @protegido
    @con_registro
    def editar(id_, actual):
        try:
            item = validar(request.get_json(silent=True), actual)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        item["actualizado"] = ahora()
        return jsonify(almacen.actualizar(g.uid, id_, item))

    @app.post("/api/registros/<id_>/avanzar")
    @protegido
    @con_registro
    def avanzar(id_, actual):
        if actual["tipo"] == "pelicula":
            cambios = {"estado": "completado"}
        else:
            if actual.get("estado") == "completado" and not actual.get("total"):
                return jsonify(error="Ya está terminado. Edítalo si salieron capítulos nuevos."), 409
            siguiente = actual.get("progreso", 0) + 1
            if actual.get("total"):
                siguiente = min(siguiente, actual["total"])
            cambios = {"progreso": siguiente, "estado": "en_progreso"}
        item = validar(cambios, actual)  # marca completado si llegó al total
        item["actualizado"] = ahora()
        return jsonify(almacen.actualizar(g.uid, id_, item))

    @app.delete("/api/registros/<id_>")
    @protegido
    def borrar(id_):
        almacen.borrar(g.uid, id_)
        return jsonify(ok=True)

    @app.put("/api/registros/<id_>/portada")
    @protegido
    @con_registro
    def subir_portada(id_, actual):
        try:
            jpeg = leer_portada_enviada(request.get_json(silent=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        version = uuid.uuid4().hex[:12]
        almacen.guardar_portada(g.uid, id_, jpeg, version)
        return jsonify(almacen.obtener(g.uid, id_))

    @app.get("/api/registros/<id_>/portada")
    @protegido
    def ver_portada(id_):
        jpeg = almacen.leer_portada(g.uid, id_)
        if jpeg is None:
            return jsonify(error="No existe"), 404
        r = Response(jpeg, mimetype="image/jpeg")
        # La URL lleva ?v=<versión>: si cambia la imagen, cambia la URL
        r.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return r

    @app.delete("/api/registros/<id_>/portada")
    @protegido
    @con_registro
    def quitar_portada(id_, actual):
        almacen.borrar_portada(g.uid, id_)
        return jsonify(almacen.obtener(g.uid, id_))

    @app.get("/api/exportar")
    @protegido
    def exportar():
        r = jsonify({"app": "mi-bitacora", "version": VERSION_DATOS, "exportado": ahora(),
                     "registros": almacen.listar(g.uid)})  # solo registros, sin imágenes
        r.headers["Content-Disposition"] = "attachment; filename=mi-bitacora.json"
        return r

    @app.post("/api/importar")
    @protegido
    def importar():
        cuerpo = request.get_json(silent=True)
        lista = cuerpo.get("registros") if isinstance(cuerpo, dict) else cuerpo
        if not isinstance(lista, list) or not lista:
            return jsonify(error="El archivo no tiene registros"), 400
        existentes = {(r.get("titulo", "").strip().lower(), r.get("tipo")) for r in almacen.listar(g.uid)}
        libres = MAX_REGISTROS - len(existentes)
        nuevos, omitidos, errores = [], 0, 0
        for crudo in lista[:MAX_REGISTROS]:
            try:
                item = validar({k: v for k, v in (crudo or {}).items() if k not in ("portada_subida", "id")})
            except (ValueError, AttributeError):
                errores += 1
                continue
            clave = (item["titulo"].lower(), item["tipo"])
            if clave in existentes:
                omitidos += 1
                continue
            if len(nuevos) >= libres:
                errores += 1
                continue
            existentes.add(clave)
            for campo in ("creado", "iniciado_en", "terminado_en"):
                if isinstance(crudo.get(campo), str):
                    item[campo] = crudo[campo][:40]
            item.setdefault("creado", ahora())
            item["actualizado"] = crudo.get("actualizado") if isinstance(crudo.get("actualizado"), str) else ahora()
            nuevos.append(item)
        almacen.crear_varios(g.uid, nuevos)
        return jsonify(importados=len(nuevos), omitidos=omitidos, errores=errores)

    @app.get("/api/buscar")
    @protegido
    def buscar():
        q, tipo = texto(request.args.get("q"), 100), request.args.get("tipo", "manga")
        if len(q) < 2 or tipo not in TIPOS:
            return jsonify([])
        try:
            resultados = buscador(q, tipo)
        except Exception:  # servicio externo caído o lento: no es un error de la app
            log.warning("Búsqueda externa falló", exc_info=True)
            return jsonify(error="No se pudo buscar ahora. Llénalo a mano."), 502
        return jsonify([dict(r, titulo=texto(r.get("titulo"), 150)) for r in resultados if r.get("titulo")])

    @app.get("/api/cuenta")
    @protegido
    def ver_cuenta():
        token = almacen.perfil(g.uid).get("compartir")
        return jsonify(compartir=token, max_registros=MAX_REGISTROS)

    @app.post("/api/compartir")
    @protegido
    def compartir():
        anterior = almacen.perfil(g.uid).get("compartir")
        if anterior:
            almacen.borrar_compartido(anterior)
        token = secrets.token_urlsafe(18)
        almacen.guardar_compartido(token, g.uid)
        almacen.guardar_perfil(g.uid, {"compartir": token})
        return jsonify(compartir=token)

    @app.delete("/api/compartir")
    @protegido
    def dejar_de_compartir():
        token = almacen.perfil(g.uid).get("compartir")
        if token:
            almacen.borrar_compartido(token)
        almacen.guardar_perfil(g.uid, {"compartir": None})
        return jsonify(compartir=None)

    @app.delete("/api/cuenta")
    @protegido
    def borrar_cuenta():
        cuerpo = request.get_json(silent=True) or {}
        if cuerpo.get("confirmar") != "BORRAR":
            return jsonify(error="Escribe BORRAR para confirmar"), 400
        almacen.borrar_cuenta(g.uid)
        borrador(g.uid)
        return jsonify(ok=True)

    # ---- lista compartida (pública, solo lectura, sin datos personales)
    def registros_publicos(token):
        if not TOKEN_VALIDO.match(token or ""):
            return None
        uid = almacen.compartido(token)
        if not uid:
            return None
        items = sorted(almacen.listar(uid), key=lambda i: i.get("actualizado", ""), reverse=True)
        return [{k: i.get(k) for k in CAMPOS_PUBLICOS} for i in items]

    @app.get("/c/<token>")
    def ver_compartida(token):
        items = registros_publicos(token)
        if items is None:
            abort(404)
        r = Response(render_template("compartida.html", registros=items, tipos=TIPOS, estados=ESTADOS))
        r.headers["X-Robots-Tag"] = "noindex"
        r.headers["Cache-Control"] = "no-store"
        return r

    return app


app = crear_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8080)))
