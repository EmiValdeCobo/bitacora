"""Pruebas: cada cuenta solo ve y modifica lo suyo. Ejecutar:  python -m pytest -q"""
import base64
import struct

import pytest

from main import AlmacenFirestore, AlmacenLocal, ErrorAcceso, crear_app


# ---- Firestore simulado (misma forma de rutas que el real) ----
class Doc:
    def __init__(self, bd, ruta):
        self.bd, self.ruta = bd, ruta
        self.id = ruta[-1]

    def collection(self, nombre):
        return Col(self.bd, self.ruta + (nombre,))

    def get(self):
        return Snap(self.id, self.bd.get(self.ruta))

    def set(self, datos):
        self.bd[self.ruta] = dict(datos)

    def update(self, cambios):
        if self.ruta not in self.bd:
            raise KeyError("NotFound")
        self.bd[self.ruta].update(cambios)

    def delete(self):
        self.bd.pop(self.ruta, None)


class Snap:
    def __init__(self, id_, datos):
        self.id, self._d = id_, datos
        self.exists = datos is not None

    def to_dict(self):
        return dict(self._d)


class Col:
    def __init__(self, bd, ruta):
        self.bd, self.ruta = bd, ruta

    def document(self, id_=None):
        import uuid

        return Doc(self.bd, self.ruta + (id_ or uuid.uuid4().hex[:20],))

    def stream(self):
        n = len(self.ruta)
        return [Snap(r[-1], d) for r, d in list(self.bd.items()) if len(r) == n + 1 and r[:n] == self.ruta]


class FirestoreFalso:
    def __init__(self):
        self.bd = {}

    def collection(self, nombre):
        return Col(self.bd, (nombre,))


# ---- Tokens falsos: "token-ana" -> uid ana; cualquier otra cosa -> 401 ----
USUARIOS = {
    "token-ana": {"uid": "ana", "email": "ana@gmail.com", "verificado": True},
    "token-beto": {"uid": "beto", "email": "beto@gmail.com", "verificado": True},
}


def verificador(token):
    if token not in USUARIOS:
        raise ErrorAcceso("Sesión no válida", 401)
    return USUARIOS[token]


def jpeg(ancho, alto, relleno=0):
    """JPEG mínimo con cabecera SOF0 real (suficiente para validar tamaño)."""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, alto, ancho, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + sof + b"\xff\xda\x00\x02" + b"\x00" * relleno + b"\xff\xd9"


def b64(b):
    return base64.b64encode(b).decode()


@pytest.fixture(params=["local", "firestore"])
def cliente(request, tmp_path):
    almacen = AlmacenLocal(str(tmp_path / "d.json")) if request.param == "local" else AlmacenFirestore(FirestoreFalso())
    app = crear_app(almacen=almacen, verificador=verificador)
    c = app.test_client()
    c.almacen = almacen
    return c


def h(token):
    return {"Authorization": f"Bearer {token}"}


def nuevo(c, token, titulo="Berserk"):
    r = c.post("/api/registros", json={"titulo": titulo, "tipo": "manga"}, headers=h(token))
    assert r.status_code == 201, r.get_json()
    return r.get_json()["id"]


def test_sin_token_o_token_falso_no_entra(cliente):
    assert cliente.get("/api/registros").status_code == 401
    assert cliente.get("/api/registros", headers={"Authorization": "Basic x"}).status_code == 401
    assert cliente.get("/api/registros", headers=h("inventado")).status_code == 401
    assert cliente.get("/api/exportar").status_code == 401
    assert cliente.post("/api/registros", json={"titulo": "x"}).status_code == 401


def test_cada_cuenta_ve_solo_lo_suyo(cliente):
    id_ana = nuevo(cliente, "token-ana", "Solo Leveling")
    id_beto = nuevo(cliente, "token-beto", "Naruto")
    ana = cliente.get("/api/registros", headers=h("token-ana")).get_json()
    beto = cliente.get("/api/registros", headers=h("token-beto")).get_json()
    assert [r["titulo"] for r in ana] == ["Solo Leveling"]
    assert [r["titulo"] for r in beto] == ["Naruto"]
    assert id_ana not in [r["id"] for r in beto]
    assert [r["titulo"] for r in cliente.get("/api/exportar", headers=h("token-beto")).get_json()["registros"]] == ["Naruto"]


def test_no_se_puede_tocar_el_registro_ajeno(cliente):
    id_ana = nuevo(cliente, "token-ana")
    b = h("token-beto")
    assert cliente.patch(f"/api/registros/{id_ana}", json={"titulo": "hackeado"}, headers=b).status_code == 404
    assert cliente.post(f"/api/registros/{id_ana}/avanzar", json={}, headers=b).status_code == 404
    assert cliente.put(f"/api/registros/{id_ana}/portada", json={"imagen": b64(jpeg(100, 100))}, headers=b).status_code == 404
    assert cliente.delete(f"/api/registros/{id_ana}/portada", headers=b).status_code == 404
    cliente.delete(f"/api/registros/{id_ana}", headers=b)  # borrar es idempotente: no debe borrar lo de Ana
    ana = cliente.get("/api/registros", headers=h("token-ana")).get_json()
    assert [r["titulo"] for r in ana] == ["Berserk"]


def test_el_uid_enviado_por_el_navegador_se_ignora(cliente):
    id_ana = nuevo(cliente, "token-ana")
    # Intentos de colarse: uid en cabeceras, en la URL y en el cuerpo
    r = cliente.post(
        "/api/registros?uid=ana",
        json={"titulo": "Colado", "tipo": "manga", "uid": "ana", "usuario": "ana"},
        headers={**h("token-beto"), "X-Uid": "ana", "X-User-Id": "ana"},
    )
    assert r.status_code == 201
    ana = [x["titulo"] for x in cliente.get("/api/registros?uid=beto", headers={**h("token-ana"), "X-Uid": "beto"}).get_json()]
    assert ana == ["Berserk"]
    beto = cliente.get("/api/registros", headers=h("token-beto")).get_json()
    assert [x["titulo"] for x in beto] == ["Colado"] and "uid" not in beto[0]
    assert cliente.patch(f"/api/registros/{id_ana}?uid=ana", json={"uid": "ana", "titulo": "x"}, headers=h("token-beto")).status_code == 404


def test_portadas_aisladas_y_validadas(cliente):
    id_ana = nuevo(cliente, "token-ana")
    a = h("token-ana")
    assert cliente.get(f"/api/registros/{id_ana}/portada", headers=a).status_code == 404
    ok = cliente.put(f"/api/registros/{id_ana}/portada", json={"imagen": "data:image/jpeg;base64," + b64(jpeg(300, 450))}, headers=a)
    assert ok.status_code == 200
    img = cliente.get(f"/api/registros/{id_ana}/portada", headers=a)
    assert img.status_code == 200 and img.mimetype == "image/jpeg" and img.data == jpeg(300, 450)
    assert cliente.get("/api/registros", headers=a).get_json()[0]["portada_subida"] is True
    # Beto no puede ver la imagen de Ana, ni con su mismo id
    assert cliente.get(f"/api/registros/{id_ana}/portada", headers=h("token-beto")).status_code == 404
    # Validaciones
    malas = {
        "no es jpeg": b64(b"GIF89a....."),
        "muy ancha": b64(jpeg(401, 450)),
        "muy alta": b64(jpeg(300, 601)),
        "pesa mucho": b64(jpeg(300, 450, relleno=300 * 1024)),
        "base64 roto": "%%%%",
    }
    for nombre, imagen in malas.items():
        r = cliente.put(f"/api/registros/{id_ana}/portada", json={"imagen": imagen}, headers=a)
        assert r.status_code == 400, nombre
    assert cliente.delete(f"/api/registros/{id_ana}/portada", headers=a).status_code == 200
    assert cliente.get(f"/api/registros/{id_ana}/portada", headers=a).status_code == 404


def test_borrar_registro_borra_su_portada(cliente):
    id_ana = nuevo(cliente, "token-ana")
    cliente.put(f"/api/registros/{id_ana}/portada", json={"imagen": b64(jpeg(100, 100))}, headers=h("token-ana"))
    cliente.delete(f"/api/registros/{id_ana}", headers=h("token-ana"))
    assert cliente.almacen.leer_portada("ana", id_ana) is None


def test_ids_raros_y_rutas_de_firestore(cliente):
    for malo in ["..", ".", "a.b", "x" * 80]:
        assert cliente.get(f"/api/registros/{malo}/portada", headers=h("token-ana")).status_code == 404


def test_uid_invalido_en_el_token_se_rechaza(tmp_path):
    c = crear_app(almacen=AlmacenLocal(str(tmp_path / "d.json")),
                  verificador=lambda t: {"uid": "../otro", "email": "", "verificado": True}).test_client()
    assert c.get("/api/registros", headers=h("x")).status_code == 401


def test_lista_de_correos_permitidos(tmp_path, monkeypatch):
    monkeypatch.setenv("CORREOS_PERMITIDOS", "ana@gmail.com")
    c = crear_app(almacen=AlmacenLocal(str(tmp_path / "d.json")), verificador=verificador).test_client()
    assert c.get("/api/registros", headers=h("token-ana")).status_code == 200
    assert c.get("/api/registros", headers=h("token-beto")).status_code == 403


def test_firestore_guarda_en_la_ruta_por_usuario():
    fs = FirestoreFalso()
    a = AlmacenFirestore(fs)
    r = a.crear("ana", {"titulo": "x"})
    a.guardar_portada("ana", r["id"], b"jpegbytes", "v1")
    assert ("usuarios", "ana", "registros", r["id"]) in fs.bd
    assert ("usuarios", "ana", "portadas", r["id"]) in fs.bd
    assert a.listar("beto") == [] and a.obtener("beto", r["id"]) is None and a.leer_portada("beto", r["id"]) is None


def test_la_verificacion_real_rechaza_basura():
    """Con firebase-admin de verdad: un token inventado nunca pasa (401, o 503 si no hay credenciales)."""
    c = crear_app(almacen=AlmacenLocal("/tmp/x.json")).test_client()  # sin proyecto: 503 controlado
    assert c.get("/api/registros", headers=h("abc.def.ghi")).status_code == 503
    from main import verificador_firebase

    v = verificador_firebase("demo-proyecto")
    with pytest.raises(ErrorAcceso) as e:
        v("no-es-un-token")
    assert e.value.codigo in (401, 503)


# ---- Migración de los datos antiguos ----
def test_migracion_copia_sin_borrar_y_es_repetible():
    from migrar import migrar

    fs = FirestoreFalso()
    fs.collection("registros").document("r1").set({"titulo": "Viejo 1", "tipo": "manga", "estado": "pendiente", "progreso": 0})
    fs.collection("registros").document("r2").set({"titulo": "Viejo 2", "tipo": "anime", "estado": "pendiente", "progreso": 0})
    fs.collection("portadas").document("r1").set({"datos": b"jpeg1"})
    fs.collection("portadas").document("huerfana").set({"datos": b"x"})
    originales = {k: dict(v) for k, v in fs.bd.items()}

    # Simulación: no escribe nada
    assert migrar(fs, "ana", simular=True)["registros_copiados"] == 2
    assert fs.bd == originales

    r = migrar(fs, "ana")
    assert (r["registros_copiados"], r["portadas_copiadas"], r["portadas_sin_registro"]) == (2, 2, 1)
    for k, v in originales.items():  # originales intactos
        assert fs.bd[k] == v
    assert fs.bd[("usuarios", "ana", "registros", "r1")]["portada_subida"] is True

    # Ana ve sus datos desde la app; Beto no ve nada
    a = AlmacenFirestore(fs)
    assert sorted(x["titulo"] for x in a.listar("ana")) == ["Viejo 1", "Viejo 2"]
    assert a.leer_portada("ana", "r1") == b"jpeg1" and a.listar("beto") == []

    # Repetir no duplica ni pisa cambios hechos después
    a.actualizar("ana", "r2", {"titulo": "Editado"})
    r2 = migrar(fs, "ana")
    assert (r2["registros_copiados"], r2["registros_omitidos"]) == (0, 2)
    assert a.obtener("ana", "r2")["titulo"] == "Editado"
