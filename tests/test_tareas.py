"""Tareas de fondo para cron (cPanel): reintentos, libros interrumpidos y Drive, sin procesar dos veces."""
import time
from datetime import datetime, timedelta, timezone

import pytest

from app import config, db, drive, pipeline, tareas


@pytest.fixture
def procesados(monkeypatch):
    db.init()
    lista = []
    monkeypatch.setattr(pipeline, "process_book", lambda bid, **kw: lista.append(bid) or db.set_status(bid, "revisar"))
    with db.conn() as c:  # que no interfieran libros de otras pruebas
        c.execute("UPDATE books SET status='revisar' WHERE status IN ('nuevo','procesando','esperando')")
    return lista


def envejecer(bid, minutos):
    t = (datetime.now(timezone.utc) - timedelta(minutes=minutos)).isoformat(timespec="seconds")
    with db.conn() as c:
        c.execute("UPDATE books SET updated_at=? WHERE id=?", (t, bid))


def test_tomar_libro_es_exclusivo():
    db.init()
    bid = db.create_book("web")
    db.schedule_retry(bid, time.time() - 1, 1, "esperando")
    assert db.tomar_libro(bid, ("esperando",)) is True
    assert db.tomar_libro(bid, ("esperando",)) is False  # otro proceso ya lo tomó
    assert db.get_book(bid)["status"] == "procesando"


def test_pendientes_reintenta_lo_que_toca(procesados):
    toca = db.create_book("web")
    db.schedule_retry(toca, time.time() - 5, 1, "x")
    no_toca = db.create_book("web")
    db.schedule_retry(no_toca, time.time() + 600, 1, "x")
    assert tareas.ejecutar_pendientes() == 1
    assert procesados == [toca]


def test_pendientes_no_roba_libros_recien_subidos(procesados):
    recien = db.create_book("web")  # «nuevo»: la app lo está procesando ahora mismo
    viejo = db.create_book("web")
    db.set_status(viejo, "procesando")
    envejecer(viejo, 30)  # el servidor se cayó a mitad hace 30 min
    tareas.ejecutar_pendientes()
    assert procesados == [viejo]
    assert db.get_book(recien)["status"] == "nuevo"


def test_cron_con_drive_genera_las_fichas(procesados, monkeypatch):
    def sync_falso():
        return [db.create_book("drive"), db.create_book("drive")]

    monkeypatch.setattr(drive, "configured", lambda: True)
    monkeypatch.setattr(drive, "sync", sync_falso)
    monkeypatch.setattr(drive, "cleanup_if_due", lambda: None)
    assert tareas.main(["--drive"]) == 0
    assert len(procesados) == 2


def test_cron_sin_drive_configurado_no_falla(procesados):
    assert tareas.sincronizar_drive() == 0


def test_cron_no_se_solapa(procesados):
    with tareas._Bloqueo(config.DATA / "tareas.lock") as ok:
        assert ok
        bid = db.create_book("web")
        db.schedule_retry(bid, time.time() - 5, 1, "x")
        assert tareas.main([]) == 0  # hay otra ejecución trabajando: no hace nada
        assert procesados == []
    tareas.main([])
    assert procesados == [bid]


def test_passenger_wsgi_arranca():
    import passenger_wsgi

    assert callable(passenger_wsgi.application)
