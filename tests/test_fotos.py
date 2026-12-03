"""Espacio de las fotos: compresión al guardar y miniaturas para los libros aprobados hace tiempo."""
import io
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from app import barcode, config, db, fotos
from tests.conftest import ISBN, make_back


def foto_grande(lado=4000) -> bytes:
    """Una foto «de celular»: grande y con detalle (ruido) para que pese como una real."""
    import os

    img = Image.frombytes("RGB", (lado, lado * 3 // 4), os.urandom(lado * (lado * 3 // 4) * 3))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=95)
    return b.getvalue()


def hace(dias):
    return (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds")


def libro_aprobado(dias, data=None):
    bid = db.create_book("web")
    fotos.guardar(bid, data or foto_grande(1200), "foto.jpg", 0)
    db.set_status(bid, "aprobado")
    with db.conn() as c:
        c.execute("UPDATE books SET approved_at=? WHERE id=?", (hace(dias), bid))
    return bid


def test_guardar_comprime_fotos_grandes():
    original = foto_grande()
    bid = db.create_book("web")
    ruta = Path(fotos.guardar(bid, original, "IMG_0001.HEIC", 0))
    assert ruta.suffix == ".jpg"
    assert ruta.stat().st_size < len(original) / 3
    with Image.open(ruta) as im:
        assert max(im.size) == config.FOTO_MAX_LADO


def test_guardar_deja_intactas_fotos_pequenas_o_no_imagenes():
    bid = db.create_book("web")
    raro = Path(fotos.guardar(bid, b"no-es-una-imagen", "x.png", 0))
    assert raro.read_bytes() == b"no-es-una-imagen" and raro.suffix == ".png"


def test_codigo_de_barras_se_lee_tras_comprimir():
    bid = db.create_book("web")
    big = Image.open(io.BytesIO(make_back())).resize((3000, 4200))  # contraportada «de celular»
    b = io.BytesIO()
    big.save(b, "JPEG", quality=95)
    fotos.guardar(bid, b.getvalue(), "contra.jpg", 0)
    # se lee en la ORIGINAL antes de comprimir y queda guardado en el libro (el pipeline lo usa)
    assert db.get_book(bid)["isbn"] == ISBN


def test_limpieza_reduce_solo_aprobados_viejos(monkeypatch):
    with db.conn() as c:  # cada prueba parte sin libros aprobados de otras pruebas
        c.execute("UPDATE books SET status='revisar' WHERE status='aprobado'")
    viejo = libro_aprobado(40)
    reciente = libro_aprobado(5)
    pendiente = db.create_book("web")
    fotos.guardar(pendiente, foto_grande(1200), "p.jpg", 0)
    db.set_status(pendiente, "revisar")

    r = fotos.limpiar()
    assert r["reducidas"] == 1 and r["liberado_mb"] > 0

    fv = db.photos(viejo)[0]
    assert fv["reducida"] == 1 and fv["path"].endswith("_min.jpg")
    with Image.open(fv["path"]) as im:
        assert max(im.size) == config.MINIATURA_LADO
    assert len(list(Path(fv["path"]).parent.iterdir())) == 1  # la foto grande se borró
    assert db.get_book(viejo)["fotos_reducidas"] is True
    assert db.get_book(reciente)["fotos_reducidas"] is False
    assert db.photos(pendiente)[0]["reducida"] == 0
    assert fotos.limpiar()["reducidas"] == 0  # no se vuelve a reducir


def test_limpieza_desactivada_y_diaria(monkeypatch):
    with db.conn() as c:
        c.execute("UPDATE books SET status='revisar' WHERE status='aprobado'")
    libro_aprobado(40)
    monkeypatch.setattr(config, "FOTOS_RETENCION_DIAS", 0)
    assert fotos.limpiar()["desactivada"] and fotos.limpiar_si_toca() is None
    monkeypatch.setattr(config, "FOTOS_RETENCION_DIAS", 30)
    db.meta_set("fotos_last_cleanup", None)
    assert fotos.limpiar_si_toca()["reducidas"] == 1
    libro_aprobado(40)
    assert fotos.limpiar_si_toca() is None  # ya se hizo hoy
    db.meta_set("fotos_last_cleanup", time.time() - 90000)
    assert fotos.limpiar_si_toca()["reducidas"] == 1


def test_quitar_aprobacion_reinicia_el_plazo():
    bid = libro_aprobado(40)
    db.set_status(bid, "revisar")
    with db.conn() as c:
        assert c.execute("SELECT approved_at FROM books WHERE id=?", (bid,)).fetchone()[0] is None
    assert all(f["id"] != db.photos(bid)[0]["id"] for f in db.fotos_para_reducir(hace(0)))


def test_no_se_puede_reprocesar_con_miniaturas():
    from fastapi.testclient import TestClient

    from app.main import app

    with db.conn() as c:
        c.execute("UPDATE books SET status='revisar' WHERE status='aprobado'")
    bid = libro_aprobado(40)
    fotos.limpiar()
    r = TestClient(app).post(f"/api/books/{bid}/reprocess")
    assert r.status_code == 409 and "miniaturas" in r.json()["detail"]


def test_miniatura_bajo_demanda():
    from fastapi.testclient import TestClient

    from app.main import app

    bid = db.create_book("web")
    fotos.guardar(bid, foto_grande(1600), "f.jpg", 0)
    pid = db.photos(bid)[0]["id"]
    c = TestClient(app)
    completa = c.get(f"/api/photos/{pid}")
    mini = c.get(f"/api/photos/{pid}?ancho=120")
    assert completa.status_code == mini.status_code == 200
    assert len(mini.content) < len(completa.content) / 10
    with Image.open(io.BytesIO(mini.content)) as im:
        assert im.width == 120
    assert "max-age" in mini.headers["cache-control"]
