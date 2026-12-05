"""Mi Bitácora: registro personal de mangas, manhwas, series, películas y más.

Cada persona entra con su cuenta de Google (Firebase Authentication). El servidor
verifica el token de Google en CADA petición y saca el uid del token: nunca de lo
que envía el navegador. Los datos viven separados por usuario:
    usuarios/{uid}/registros/{id}
    usuarios/{uid}/portadas/{id}
"""
import base64
import binascii
import json
import os
import re
import struct
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, g, jsonify, render_template, request

TIPOS = ["manga", "manhwa", "manhua", "novela", "libro", "anime", "serie", "pelicula"]
ESTADOS = ["pendiente", "en_progreso", "completado", "pausado", "abandonado"]

# K_SERVICE solo existe dentro de Cloud Run
EN_NUBE = bool(os.environ.get("K_SERVICE"))

# Portadas subidas: JPEG, máximo 400x600 px y 300 KB
PORTADA_MAX_BYTES = 300 * 1024
PORTADA_MAX_ANCHO = 400
PORTADA_MAX_ALTO = 600

ID_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
UID_VALIDO = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class ErrorAcceso(Exception):
    """Fallo al identificar a la persona. `codigo` es el estado HTTP."""

    def __init__(self, mensaje, codigo=401):
        super().__init__(mensaje)
        self.mensaje, self.codigo = mensaje, codigo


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
    def _espacio(datos, uid):
        return datos.setdefault("usuarios", {}).setdefault(uid, {}).setdefault("registros", {}), \
            datos["usuarios"][uid].setdefault("portadas", {})

    def listar(self, uid):
        with self.candado:
            regs, _ = self._espacio(self._leer(), uid)
            return [dict(v, id=k) for k, v in regs.items()]

    def obtener(self, uid, id_):
        with self.candado:
            v = self._espacio(self._leer(), uid)[0].get(id_)
            return dict(v, id=id_) if v else None

    def crear(self, uid, item):
        with self.candado:
            datos = self._leer()
            id_ = uuid.uuid4().hex
            self._espacio(datos, uid)[0][id_] = item
            self._escribir(datos)
            return dict(item, id=id_)

    def actualizar(self, uid, id_, cambios):
        with self.candado:
            datos = self._leer()
            regs, _ = self._espacio(datos, uid)
            regs[id_].update(cambios)
            self._escribir(datos)
            return dict(regs[id_], id=id_)

    def borrar(self, uid, id_):
        with self.candado:
            datos = self._leer()
            regs, port = self._espacio(datos, uid)
            regs.pop(id_, None)
            port.pop(id_, None)
            self._escribir(datos)

    def guardar_portada(self, uid, id_, jpeg):
        with self.candado:
            datos = self._leer()
            regs, port = self._espacio(datos, uid)
            port[id_] = {"datos": base64.b64encode(jpeg).decode(), "actualizado": ahora()}
            regs[id_]["portada_subida"] = True
            self._escribir(datos)

    def leer_portada(self, uid, id_):
        with self.candado:
            p = self._espacio(self._leer(), uid)[1].get(id_)
            return base64.b64decode(p["datos"]) if p else None

    def borrar_portada(self, uid, id_):
        with self.candado:
            datos = self._leer()
            regs, port = self._espacio(datos, uid)
            port.pop(id_, None)
            if id_ in regs:
                regs[id_]["portada_subida"] = False
            self._escribir(datos)


class AlmacenFirestore:
    """usuarios/{uid}/registros/{id} y usuarios/{uid}/portadas/{id}."""

    def __init__(self, cliente=None):
        if cliente is None:
            from google.cloud import firestore

            cliente = firestore.Client()
        self.db = cliente

    def _regs(self, uid):
        return self.db.collection("usuarios").document(uid).collection("registros")

    def _port(self, uid):
        return self.db.collection("usuarios").document(uid).collection("portadas")

    def listar(self, uid):
        return [dict(d.to_dict(), id=d.id) for d in self._regs(uid).stream()]

    def obtener(self, uid, id_):
        d = self._regs(uid).document(id_).get()
        return dict(d.to_dict(), id=d.id) if d.exists else None

    def crear(self, uid, item):
        ref = self._regs(uid).document()
        ref.set(item)
        return dict(item, id=ref.id)

    def actualizar(self, uid, id_, cambios):
        self._regs(uid).document(id_).update(cambios)
        return self.obtener(uid, id_)

    def borrar(self, uid, id_):
        self._regs(uid).document(id_).delete()
        self._port(uid).document(id_).delete()

    def guardar_portada(self, uid, id_, jpeg):
        self._port(uid).document(id_).set({"datos": jpeg, "actualizado": ahora()})
        self._regs(uid).document(id_).update({"portada_subida": True})

    def leer_portada(self, uid, id_):
        d = self._port(uid).document(id_).get()
        return bytes(d.to_dict()["datos"]) if d.exists else None

    def borrar_portada(self, uid, id_):
        self._port(uid).document(id_).delete()
        self._regs(uid).document(id_).update({"portada_subida": False})


# ------------------------------------------------------- verificación de token
def verificador_firebase(proyecto):
    """Devuelve una función token -> {"uid", "email", "verificado"} que valida con Firebase Admin.

    Comprueba firma, caducidad, emisor y que el token sea de ESTE proyecto.
    """
    import firebase_admin
    from firebase_admin import auth
    from google.auth.exceptions import DefaultCredentialsError

    try:
        app = firebase_admin.get_app()
    except ValueError:
        app = firebase_admin.initialize_app(options={"projectId": proyecto})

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


def ahora():
    return datetime.now(timezone.utc).isoformat()


def numero(valor, nombre, maximo=100000):
    if valor in (None, ""):
        return None
    try:
        n = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{nombre} debe ser un número")
    if not 0 <= n <= maximo:  # también rechaza NaN
        raise ValueError(f"{nombre} debe estar entre 0 y {maximo}")
    return int(n) if n.is_integer() else round(n, 2)


def texto(valor, largo):
    return str(valor or "").strip()[:largo]


def validar(datos, actual=None):
    """Devuelve el registro completo y válido, mezclando los cambios con lo actual."""
    if not isinstance(datos, dict):
        raise ValueError("Datos inválidos")
    base = {
        "titulo": "", "tipo": "manga", "estado": "en_progreso", "progreso": 0,
        "total": None, "temporada": None, "nota": None, "enlace": "",
        "portada": "", "comentario": "",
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


def crear_app(almacen=None, verificador=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 600 * 1024  # una portada en base64 pesa ~400 KB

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
            return f(*a, **kw)

        return envoltura

    @app.after_request
    def cabeceras(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.errorhandler(413)
    def demasiado_grande(_):
        return jsonify(error="El archivo es demasiado grande"), 413

    @app.get("/")
    def inicio():
        return render_template("index.html", config_web=config_web)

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
        item["creado"] = item["actualizado"] = ahora()
        return jsonify(almacen.crear(g.uid, item)), 201

    @app.patch("/api/registros/<id_>")
    @protegido
    def editar(id_):
        actual = almacen.obtener(g.uid, id_)
        if not actual:
            return jsonify(error="No existe"), 404
        try:
            item = validar(request.get_json(silent=True), actual)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        item["actualizado"] = ahora()
        return jsonify(almacen.actualizar(g.uid, id_, item))

    @app.post("/api/registros/<id_>/avanzar")
    @protegido
    def avanzar(id_):
        actual = almacen.obtener(g.uid, id_)
        if not actual:
            return jsonify(error="No existe"), 404
        if actual["tipo"] == "pelicula":
            cambios = {"estado": "completado"}
        else:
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
    def subir_portada(id_):
        if not almacen.obtener(g.uid, id_):
            return jsonify(error="No existe"), 404
        try:
            jpeg = leer_portada_enviada(request.get_json(silent=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        almacen.guardar_portada(g.uid, id_, jpeg)
        return jsonify(ok=True)

    @app.get("/api/registros/<id_>/portada")
    @protegido
    def ver_portada(id_):
        jpeg = almacen.leer_portada(g.uid, id_)
        if jpeg is None:
            return jsonify(error="No existe"), 404
        return Response(jpeg, mimetype="image/jpeg")

    @app.delete("/api/registros/<id_>/portada")
    @protegido
    def quitar_portada(id_):
        if not almacen.obtener(g.uid, id_):
            return jsonify(error="No existe"), 404
        almacen.borrar_portada(g.uid, id_)
        return jsonify(ok=True)

    @app.get("/api/exportar")
    @protegido
    def exportar():
        r = jsonify(almacen.listar(g.uid))  # solo registros, sin imágenes
        r.headers["Content-Disposition"] = "attachment; filename=mi-bitacora.json"
        return r

    return app


app = crear_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8080)))
