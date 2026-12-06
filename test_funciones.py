"""Pruebas de reglas de negocio y funciones nuevas. Ejecutar:  python -m pytest -q"""
import pytest

import main
from main import AlmacenFirestore, AlmacenLocal, crear_app, validar
from test_aislamiento import FirestoreFalso, b64, h, jpeg, nuevo, verificador


@pytest.fixture(params=["local", "firestore"])
def cliente(request, tmp_path):
    almacen = AlmacenLocal(str(tmp_path / "d.json")) if request.param == "local" else AlmacenFirestore(FirestoreFalso())
    borrados = []
    app = crear_app(almacen=almacen, verificador=verificador, borrador=borrados.append,
                    buscador=lambda q, t: [{"titulo": f"{q} ({t})", "portada": "https://x/y.jpg", "total": 10}])
    c = app.test_client()
    c.almacen, c.borrados = almacen, borrados
    return c


# ---- validar(): reglas de avance y estado
@pytest.mark.parametrize("datos, actual, esperado", [
    ({"titulo": "x", "progreso": 10, "total": 10}, None, ("completado", 10)),
    ({"titulo": "x", "progreso": 12, "total": 10}, None, ("completado", 10)),
    ({"titulo": "x", "estado": "completado", "progreso": 3, "total": 10}, None, ("completado", 10)),
    ({"total": 20}, {"titulo": "x", "estado": "completado", "progreso": 10, "total": 10}, ("en_progreso", 10)),
    ({"titulo": "x", "estado": "pendiente", "progreso": 2}, None, ("pendiente", 2)),
    ({"titulo": "x", "tipo": "pelicula", "progreso": 5, "total": 9}, None, ("en_progreso", 0)),
])
def test_reglas_de_avance(datos, actual, esperado):
    item = validar(datos, actual)
    assert (item["estado"], item["progreso"]) == esperado


@pytest.mark.parametrize("datos", [
    {"titulo": ""}, {"titulo": "x", "tipo": "comic"}, {"titulo": "x", "estado": "raro"},
    {"titulo": "x", "nota": 11}, {"titulo": "x", "progreso": "abc"}, {"titulo": "x", "enlace": "javascript:alert(1)"},
    {"titulo": "x", "etiquetas": [str(i) for i in range(11)]}, {"titulo": "x", "progreso": True},
])
def test_datos_invalidos(datos):
    with pytest.raises(ValueError):
        validar(datos)


def test_etiquetas_favorito_fechas_y_version():
    item = validar({"titulo": "x", "etiquetas": "Isekai, isekai ,  Acción", "favorito": "on"})
    assert item["etiquetas"] == ["isekai", "acción"] and item["favorito"] is True and item["v"] == 1
    assert item["iniciado_en"] and item["terminado_en"] is None
    fin = validar({"estado": "completado"}, item)
    assert fin["terminado_en"] and fin["iniciado_en"] == item["iniciado_en"]
    assert validar({"estado": "pausado"}, fin)["terminado_en"] is None


# ---- API
def test_avanzar_y_no_reabrir_terminado_sin_total(cliente):
    a = h("token-ana")
    id_ = nuevo(cliente, "token-ana")
    r = cliente.post(f"/api/registros/{id_}/avanzar", json={}, headers=a).get_json()
    assert r["progreso"] == 1 and r["estado"] == "en_progreso"
    cliente.patch(f"/api/registros/{id_}", json={"estado": "completado"}, headers=a)
    assert cliente.post(f"/api/registros/{id_}/avanzar", json={}, headers=a).status_code == 409


def test_limite_de_registros(cliente, monkeypatch):
    monkeypatch.setattr(main, "MAX_REGISTROS", 2)
    nuevo(cliente, "token-ana", "A")
    nuevo(cliente, "token-ana", "B")
    r = cliente.post("/api/registros", json={"titulo": "C"}, headers=h("token-ana"))
    assert r.status_code == 409
    nuevo(cliente, "token-beto", "Otro")  # el límite es por cuenta


def test_limite_de_escrituras_por_minuto(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "MAX_ESCRITURAS_MINUTO", 3)
    c = crear_app(almacen=AlmacenLocal(str(tmp_path / "d.json")), verificador=verificador).test_client()
    codigos = [c.post("/api/registros", json={"titulo": str(i)}, headers=h("token-ana")).status_code for i in range(4)]
    assert codigos == [201, 201, 201, 429]
    assert c.get("/api/registros", headers=h("token-ana")).status_code == 200  # leer no cuenta


def test_portada_con_version_y_cache(cliente):
    a = h("token-ana")
    id_ = nuevo(cliente, "token-ana")
    r = cliente.put(f"/api/registros/{id_}/portada", json={"imagen": b64(jpeg(100, 150))}, headers=a).get_json()
    assert r["portada_subida"] is True and r["portada_version"]
    img = cliente.get(f"/api/registros/{id_}/portada?v={r['portada_version']}", headers=a)
    assert "max-age" in img.headers["Cache-Control"]
    # Avanzar no cambia la versión de la portada
    r2 = cliente.post(f"/api/registros/{id_}/avanzar", json={}, headers=a).get_json()
    assert r2["portada_version"] == r["portada_version"]
    sin = cliente.delete(f"/api/registros/{id_}/portada", headers=a).get_json()
    assert sin["portada_subida"] is False and sin["portada_version"] is None


def test_cabeceras_de_seguridad(cliente):
    r = cliente.get("/")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY"
    assert cliente.get("/api/registros", headers=h("token-ana")).headers["Cache-Control"] == "no-store"


def test_exportar_e_importar_sin_duplicar(cliente):
    a = h("token-ana")
    nuevo(cliente, "token-ana", "Berserk")
    respaldo = cliente.get("/api/exportar", headers=a).get_json()
    respaldo["registros"].append({"titulo": "Monster", "tipo": "manga", "progreso": 5})
    respaldo["registros"].append({"titulo": "", "tipo": "manga"})
    r = cliente.post("/api/importar", json=respaldo, headers=a).get_json()
    assert r == {"importados": 1, "omitidos": 1, "errores": 1}
    # Beto importa el mismo archivo en su cuenta: todo es nuevo para él
    assert cliente.post("/api/importar", json=respaldo, headers=h("token-beto")).get_json()["importados"] == 2
    assert sorted(x["titulo"] for x in cliente.get("/api/registros", headers=a).get_json()) == ["Berserk", "Monster"]


def test_compartir_solo_lectura_y_revocable(cliente):
    a = h("token-ana")
    id_ = nuevo(cliente, "token-ana", "Vagabond")
    cliente.patch(f"/api/registros/{id_}", json={"comentario": "secreto", "enlace": "https://privado"}, headers=a)
    token = cliente.post("/api/compartir", json={}, headers=a).get_json()["compartir"]
    pagina = cliente.get(f"/c/{token}")
    assert pagina.status_code == 200 and "Vagabond" in pagina.text
    assert "secreto" not in pagina.text and "privado" not in pagina.text
    nuevo_token = cliente.post("/api/compartir", json={}, headers=a).get_json()["compartir"]
    assert cliente.get(f"/c/{token}").status_code == 404  # el enlace anterior ya no sirve
    cliente.delete("/api/compartir", headers=a)
    assert cliente.get(f"/c/{nuevo_token}").status_code == 404
    assert cliente.get("/c/../x").status_code == 404


def test_borrar_cuenta(cliente):
    a = h("token-ana")
    id_ = nuevo(cliente, "token-ana")
    cliente.put(f"/api/registros/{id_}/portada", json={"imagen": b64(jpeg(10, 10))}, headers=a)
    nuevo(cliente, "token-beto", "De Beto")
    assert cliente.delete("/api/cuenta", json={}, headers=a).status_code == 400
    assert cliente.delete("/api/cuenta", json={"confirmar": "BORRAR"}, headers=a).status_code == 200
    assert cliente.get("/api/registros", headers=a).get_json() == []
    assert cliente.almacen.leer_portada("ana", id_) is None
    assert cliente.borrados == ["ana"]
    assert len(cliente.get("/api/registros", headers=h("token-beto")).get_json()) == 1


def test_buscar_datos(cliente):
    a = h("token-ana")
    r = cliente.get("/api/buscar?q=Berserk&tipo=manga", headers=a).get_json()
    assert r[0]["titulo"] == "Berserk (manga)" and r[0]["total"] == 10
    assert cliente.get("/api/buscar?q=x&tipo=manga", headers=a).get_json() == []
    assert cliente.get("/api/buscar?q=Berserk", headers=h("nadie")).status_code == 401


def test_editar_registro_borrado_da_404(cliente):
    a = h("token-ana")
    id_ = nuevo(cliente, "token-ana")
    cliente.delete(f"/api/registros/{id_}", headers=a)
    assert cliente.patch(f"/api/registros/{id_}", json={"titulo": "x"}, headers=a).status_code == 404
