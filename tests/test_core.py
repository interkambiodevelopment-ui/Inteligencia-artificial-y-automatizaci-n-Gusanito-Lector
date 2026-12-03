import io
import json
import time

import pytest

from app import barcode, classifier, db, isbn, pipeline, price
from app.providers.local import LocalProvider
from app.quota import ProviderError, QuotaExceeded, QuotaManager
from tests.conftest import ISBN, make_back


# ---------- ISBN ----------
def test_isbn_validation():
    assert isbn.is_valid_isbn13(ISBN)
    assert not isbn.is_valid_isbn13("9780306406158")
    assert isbn.to_isbn13("0-306-40615-2") == ISBN  # ISBN-10 -> 13
    assert isbn.to_isbn13("1234567890123") is None
    assert isbn.find_in_text("ISBN 978-0-306-40615-7 Lima 2020") == ISBN


def test_barcode_read(back, cover):
    assert barcode.read_isbn([cover, back]) == ISBN
    assert barcode.read_isbn([cover]) is None


# ---------- Proveedor local ----------
def test_local_provider(cover, back):
    out = LocalProvider().generate([cover, back], {"isbn": ISBN, "meta": {}})
    assert "explorador" in out["titulo"].lower()
    assert out["categoria"]
    assert out["palabras_clave"]
    assert out["descripcion"]
    assert "campos_dudosos" in out


# ---------- Cuota y fallback ----------
class FakeProvider:
    def __init__(self, name, behavior):
        self.name, self.behavior, self.calls = name, behavior, 0

    def generate(self, images, hints):
        self.calls += 1
        if isinstance(self.behavior, Exception):
            raise self.behavior
        return self.behavior


AI_OK = {
    "titulo": "El pequeño explorador", "autor": "Mario Vargas", "editorial": "", "anio": "", "idioma": "es",
    "titulo_comercial": "El pequeño explorador - Mario Vargas",
    "descripcion": "Una aventura para toda la familia.", "palabras_clave": ["aventura", "aventura", "niños"],
    "categoria": "Infantil", "publico_objetivo": "Niños (8-12 años)", "campos_dudosos": ["editorial"],
}


def test_fallback_on_quota(tmp_path, cover, back):
    qm = QuotaManager(tmp_path / "q.json")
    gem = FakeProvider("gemini", QuotaExceeded("cuota", 3600))
    alt = FakeProvider("openai_compat", ProviderError("caído"))
    chain = [gem, alt, LocalProvider()]
    res, used, log = pipeline.run_chain([cover, back], {"isbn": ISBN, "meta": {}}, chain, qm)
    assert used == "local" and res["titulo"]
    assert not qm.available("gemini")  # quedó en pausa
    assert any("cuota agotada" in l for l in log)

    # segunda ficha: Gemini NO se vuelve a llamar mientras esté en pausa
    pipeline.run_chain([cover], {"isbn": None, "meta": {}}, chain, qm)
    assert gem.calls == 1 and alt.calls == 2


def test_quota_recovery(tmp_path, cover):
    qm = QuotaManager(tmp_path / "q.json")
    qm.block("gemini", 1, "prueba")
    assert not qm.available("gemini")
    time.sleep(1.2)
    assert qm.available("gemini")
    # el estado persiste en disco
    qm.block("gemini", 600)
    assert not QuotaManager(tmp_path / "q.json").available("gemini")


def test_retry_queue_instead_of_local(tmp_path, cover, monkeypatch):
    """Si ninguna IA responde, el libro queda 'esperando' (no se usa el modo local) y se
    reintenta; tras GL_MAX_REINTENTOS intentos se usa el modo local como último recurso."""
    from app import config

    db.init()
    monkeypatch.setattr(config, "MAX_REINTENTOS", 2)
    qm = QuotaManager(tmp_path / "q.json")
    gem = FakeProvider("gemini", ProviderError("saturado"))
    chain = [gem, LocalProvider()]
    bid = db.create_book("web")
    p = tmp_path / "foto.jpg"
    p.write_bytes(cover)
    db.add_photo(bid, str(p), 0)

    pipeline.process_book(bid, chain, qm)  # intento 1: en espera
    b = db.get_book(bid)
    assert b["status"] == "esperando" and b["attempts"] == 1 and b["retry_at"] > time.time()
    assert "Reintento automático" in b["error"] and not b["ficha"]
    assert bid not in db.due_retries(time.time())  # todavía no toca
    assert bid in db.due_retries(time.time() + 3600)

    pipeline.process_book(bid, chain, qm)  # intento 2: sigue en espera
    assert db.get_book(bid)["attempts"] == 2

    pipeline.process_book(bid, chain, qm)  # alcanzó el máximo: modo local como último recurso
    b = db.get_book(bid)
    assert b["status"] == "revisar" and b["provider"] == "local" and b["attempts"] == 0
    assert gem.calls == 3

    # cuando la IA vuelve a responder, se usa normalmente
    ok = FakeProvider("gemini", AI_OK)
    pipeline.process_book(bid, [ok, LocalProvider()], qm)
    assert db.get_book(bid)["provider"] == "gemini"


def test_reuse_ficha_by_isbn(tmp_path, back):
    """Un libro con un ISBN ya procesado reutiliza su ficha al instante, sin llamar a la IA."""
    db.init()
    qm = QuotaManager(tmp_path / "q.json")

    def nuevo_libro():
        bid = db.create_book("web")
        p = tmp_path / f"contra_{bid}.jpg"
        p.write_bytes(back)  # contraportada con código de barras del ISBN de prueba
        db.add_photo(bid, str(p), 0)
        return bid

    a = nuevo_libro()
    pipeline.process_book(a, [FakeProvider("gemini", AI_OK), LocalProvider()], qm)
    fa = db.get_book(a)["ficha"]
    fa["titulo_comercial"] = "Título corregido por el librero"
    db.update_final(a, fa)
    db.set_status(a, "aprobado")

    b = nuevo_libro()
    ia = FakeProvider("gemini", AI_OK)
    pipeline.process_book(b, [ia, LocalProvider()], qm)
    libro = db.get_book(b)
    assert ia.calls == 0 and libro["provider"] == "reutilizada" and libro["status"] == "revisar"
    assert libro["ficha"]["titulo_comercial"] == "Título corregido por el librero"
    assert libro["ficha"]["reutilizada_de"] == a

    # «Reprocesar» (reuse=False) genera una ficha nueva con IA
    pipeline.process_book(b, [ia, LocalProvider()], qm, reuse=False)
    assert ia.calls == 1 and db.get_book(b)["provider"] == "gemini"


def test_primary_used_when_available(tmp_path, cover):
    qm = QuotaManager(tmp_path / "q.json")
    gem = FakeProvider("gemini", AI_OK)
    res, used, _ = pipeline.run_chain([cover], {"isbn": ISBN, "meta": {}}, [gem, LocalProvider()], qm)
    assert used == "gemini" and gem.calls == 1


# ---------- Ficha y precio ----------
def test_build_ficha_and_price():
    db.init()
    db.upsert_costs([{"isbn": ISBN, "costo": 20.0, "precio_lista": None}])
    f = pipeline.build_ficha(AI_OK, {}, ISBN, "gemini")
    assert f["precio"] == 27.0  # 20 * 1.35
    assert f["precio_info"]["base"].startswith("costo")
    assert f["palabras_clave"] == ["aventura", "niños"]  # sin duplicados
    assert f["confianza"]["editorial"] == "vacío"
    assert f["estado"] == "Nuevo" and f["isbn"] == ISBN
    assert "ISBN: " + ISBN in f["descripcion"]

    db.upsert_costs([{"isbn": ISBN, "costo": 20.0, "precio_lista": 39.9}])
    assert price.suggest(ISBN)["precio"] == 39.9
    assert price.suggest("9780000000002")["precio"] is None  # sin datos: no inventa

    # categoría inválida de la IA -> "Otros" con confianza baja
    bad = dict(AI_OK, categoria="Cosas raras")
    g = pipeline.build_ficha(bad, {}, None, "gemini")
    assert g["categoria"] == "Otros" and g["confianza"]["categoria"] == "baja"


def test_metadata_overrides_ai():
    meta = {"titulo": "Título oficial", "autor": "Autora Real", "editorial": "Editorial X", "anio": "2019", "fuentes": ["Open Library"]}
    f = pipeline.build_ficha(AI_OK, meta, ISBN, "gemini")
    assert f["titulo"] == "Título oficial" and f["confianza"]["titulo"] == "alta"
    assert f["editorial"] == "Editorial X"


# ---------- Clasificador ----------
def test_classifier_rules_and_training():
    cat, _ = classifier.predict("Cuento infantil para niños y niñas con pictogramas")
    assert cat == "Infantil"
    samples = [("receta cocina postres gastronomía " + str(i), "Cocina y hogar") for i in range(12)] + [
        ("novela thriller misterio asesino " + str(i), "Narrativa y novela") for i in range(12)
    ]
    r = classifier.train(samples)
    assert r["entrenado"]
    assert classifier.predict("recetas de cocina y postres")[0] == "Cocina y hogar"
    assert not classifier.train(samples[:3])["entrenado"]


# ---------- API de punta a punta ----------
def test_api_end_to_end(cover, back, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config
    from app.main import app

    # otras pruebas dejan fichas con el mismo ISBN: aquí se prueba la generación, no la reutilización
    monkeypatch.setattr(config, "REUSAR_ISBN", False)

    c = TestClient(app)
    assert c.get("/").status_code == 200
    st = c.get("/api/status").json()
    assert st["proveedor_actual"] == "local"  # sin clave de Gemini

    files = [("files", ("portada.jpg", cover, "image/jpeg")), ("files", ("contra.jpg", back, "image/jpeg"))]
    r = c.post("/api/books", files=files, data={"modo": "uno"})
    assert r.status_code == 200
    bid = r.json()["ids"][0]

    b = c.get(f"/api/books/{bid}").json()
    assert b["status"] == "revisar", b
    assert b["isbn"] == ISBN and b["provider"] == "local"
    assert len(b["photos"]) == 2 and c.get(f"/api/photos/{b['photos'][0]}").status_code == 200

    # el librero edita y aprueba
    f = b["ficha"]
    f["titulo_comercial"] = "El pequeño explorador - Mario Vargas"
    f["categoria"] = "Infantil"
    f["precio"] = 35
    assert c.put(f"/api/books/{bid}/ficha", json=f).status_code == 200
    assert c.post(f"/api/books/{bid}/approve").json()["status"] == "aprobado"

    csv_text = c.get("/api/export.csv").content.decode("utf-8-sig")
    assert "El pequeño explorador - Mario Vargas" in csv_text and ISBN in csv_text and "35.00" in csv_text

    # cada foto es un libro
    r = c.post("/api/books", files=[("files", ("a.jpg", back, "image/jpeg")), ("files", ("b.jpg", cover, "image/jpeg"))], data={"modo": "cada"})
    assert len(r.json()["ids"]) == 2

    # costos
    csvb = f"isbn,costo,precio_lista\n{ISBN},18.5,\n123,5,\n".encode()
    rc = c.post("/api/costs", files={"file": ("c.csv", csvb, "text/csv")}).json()
    assert rc == {"cargados": 1, "omitidos_isbn_invalido": 1}

    # corrección registrada para aprendizaje
    with db.conn() as cx:
        n = cx.execute("SELECT COUNT(*) FROM corrections WHERE book_id=?", (bid,)).fetchone()[0]
    assert n >= 1


def test_upload_validation():
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    assert c.post("/api/books", files=[("files", ("x.jpg", b"", "image/jpeg"))]).status_code == 400


def test_corta_tras_modelos_saturados_seguidos(monkeypatch, cover):
    """Si 2 modelos seguidos de un proveedor no responden, no se prueban los demás (se pasa al siguiente proveedor)."""
    import requests

    from app.providers import openai_compat

    monkeypatch.setenv("LENTO_BASE_URL", "https://ejemplo.invalid/v1")
    monkeypatch.setenv("LENTO_API_KEY", "x")
    monkeypatch.setenv("LENTO_MODEL", "m-lento-1,m-lento-2,m-lento-3,m-lento-4")
    llamadas = []

    def colgado(url, seconds, **kw):
        llamadas.append(kw["json"]["model"])
        raise requests.Timeout("simulado")

    monkeypatch.setattr(openai_compat, "post_with_deadline", colgado)
    p = openai_compat.OpenAICompatProvider("lento")
    with pytest.raises(ProviderError) as e:
        p.generate([cover], {"isbn": None, "meta": {}})
    assert llamadas == ["m-lento-1", "m-lento-2"]
    assert "paso al siguiente proveedor" in str(e.value)


def test_titulo_maximo_99_caracteres():
    """Facebook Marketplace solo admite 99 caracteres en el título."""
    from app import config

    assert config.MAX_TITLE <= 99
    largo = "Novelas clásicas en inglés para jóvenes y adultos: THE TIME MACHINE, ROBIN HOOD, TOM SAWYER, OLIVER TWIST"
    g = pipeline.build_ficha(dict(AI_OK, titulo_comercial=largo, es_grupo=True, titulos_grupo=["a", "b", "c", "d"]), {}, None, "gemini")
    assert len(g["titulo_comercial"]) <= 99 and g["titulo_comercial"].endswith("Y MÁS")
    f = pipeline.build_ficha(dict(AI_OK, titulo_comercial="Cuento " + "muy " * 40 + "largo"), {}, None, "gemini")
    assert len(f["titulo_comercial"]) <= 99


def test_guardar_recorta_titulo_largo(cover):
    from fastapi.testclient import TestClient

    from app.main import app

    db.init()
    bid = db.create_book("web")
    db.save_ficha(bid, dict(AI_OK), "gemini", [])
    c = TestClient(app)
    assert c.get("/api/config").json()["max_titulo"] <= 99
    r = c.put(f"/api/books/{bid}/ficha", json=dict(AI_OK, titulo_comercial="Libro " + "x" * 150)).json()
    assert len(r["ficha"]["titulo_comercial"]) <= 99


def test_isbn_impreso_leido_por_la_ia(tmp_path, cover):
    """Si el código de barras no se lee, se usa el ISBN que la IA leyó del texto, solo si es válido."""
    db.init()
    qm = QuotaManager(tmp_path / "q.json")

    def procesar(isbn_ia):
        bid = db.create_book("web")
        p = tmp_path / f"portada_{bid}.jpg"
        p.write_bytes(cover)  # sin código de barras
        db.add_photo(bid, str(p), 0)
        pipeline.process_book(bid, [FakeProvider("gemini", {**AI_OK, "isbn_impreso": isbn_ia}), LocalProvider()], qm, reuse=False)
        return db.get_book(bid)

    ok = procesar("ISBN 978-0-306-40615-7")
    assert ok["ficha"]["isbn"] == ISBN and ok["isbn"] == ISBN
    assert any("leído del texto impreso" in l for l in ok["log"])

    malo = procesar("9780306406158")  # un dígito mal leído: no pasa el dígito de control
    assert malo["ficha"]["isbn"] == ""
    assert any("no pasa la verificación" in l for l in malo["log"])
