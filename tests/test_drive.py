"""Pruebas de la integración con Google Drive usando un Drive SIMULADO (sin internet ni cuenta real)."""
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from app import config, db, drive, pipeline
from app.providers.local import LocalProvider
from app.quota import QuotaManager
from tests.test_core import AI_OK, FakeProvider

RAIZ = "carpeta-raiz"


class Resp:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self._data, self.content = status, data or {}, content
        self.text = str(self._data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeDrive:
    """Imita los endpoints de Drive v3 que usa app/drive.py y registra cada llamada."""

    def __init__(self):
        self.files = {}  # id -> {name, mimeType, parents, trashed}
        self.calls = []  # (método, id o "lista", params, json)
        self.fail_patch = {}  # id -> código HTTP a devolver en PATCH
        self.n = 0

    def add(self, fid, name, parent=RAIZ, mime="image/jpeg", content=None):
        self.files[fid] = {"name": name, "mimeType": mime, "parents": [parent], "trashed": False, "content": content}

    def _id(self, url):
        tail = url.rsplit("/files", 1)[1].strip("/")
        return tail or "lista"

    def get(self, url, params=None, timeout=None):
        fid = self._id(url)
        self.calls.append(("GET", fid, params or {}, None))
        if fid == "lista":
            q = params["q"]
            padre = re.search(r"'([^']+)' in parents", q).group(1)
            nombre = re.search(r"name='([^']+)'", q)
            out = [
                {"id": k, "name": v["name"], "mimeType": v["mimeType"], "createdTime": k}
                for k, v in sorted(self.files.items())
                if padre in v["parents"] and not v["trashed"]
                and (not nombre or (v["name"] == nombre.group(1) and v["mimeType"] == drive.FOLDER))
            ]
            return Resp(200, {"files": out})
        if fid not in self.files:
            return Resp(404)
        if (params or {}).get("alt") == "media":
            return Resp(200, content=self.files[fid].get("content") or b"foto-" + fid.encode())
        return Resp(200, {"parents": list(self.files[fid]["parents"])})

    def post(self, url, params=None, json=None, timeout=None):
        self.calls.append(("POST", "lista", params or {}, json))
        self.n += 1
        fid = f"carpeta-nueva-{self.n}"
        self.add(fid, json["name"], json["parents"][0], json["mimeType"])
        return Resp(200, {"id": fid})

    def patch(self, url, params=None, json=None, timeout=None):
        fid = self._id(url)
        self.calls.append(("PATCH", fid, params or {}, json))
        if fid in self.fail_patch:
            return Resp(self.fail_patch[fid])
        if fid not in self.files:
            return Resp(404)
        f = self.files[fid]
        if json and json.get("trashed"):
            f["trashed"] = True
        if params and params.get("addParents"):
            quitar = set(params.get("removeParents", "").split(","))
            f["parents"] = [p for p in f["parents"] if p not in quitar] + [params["addParents"]]
        return Resp(200, {"id": fid})

    def metodos(self, metodo, fid=None):
        return [c for c in self.calls if c[0] == metodo and (fid is None or c[1] == fid)]


@pytest.fixture
def fake(monkeypatch):
    db.init()
    fd = FakeDrive()
    monkeypatch.setattr(config, "DRIVE_FOLDER_ID", RAIZ)
    monkeypatch.setattr(config, "GOOGLE_SA_FILE", "cuenta-falsa.json")
    monkeypatch.setattr(config, "DRIVE_MOVE_DONE", True)
    monkeypatch.setattr(config, "DRIVE_DONE_FOLDER", "Con ficha")
    monkeypatch.setattr(config, "DRIVE_RETENTION_DAYS", 30)
    monkeypatch.setattr(drive, "_session", lambda: fd)
    with db.conn() as c:  # cada prueba empieza con el estado de Drive limpio
        c.execute("DELETE FROM drive_meta")
        c.execute("DELETE FROM drive_seen")
    return fd


def libro_drive(tmp_path, cover, ids, source="drive", existe=True):
    """Crea un libro como lo deja la sincronización: fotos descargadas + registro en drive_seen."""
    bid = db.create_book(source)
    for i, fid in enumerate(ids):
        p = tmp_path / f"{bid}_{fid}.jpg"
        if existe:
            p.write_bytes(cover)
        db.add_photo(bid, str(p), i, fid)
        db.mark_drive_seen(fid, bid)
    return bid


def procesar(bid, tmp_path):
    pipeline.process_book(bid, [FakeProvider("gemini", AI_OK), LocalProvider()], QuotaManager(tmp_path / "q.json"), reuse=False)
    return db.get_book(bid)


def moved_at(fid):
    with db.conn() as c:
        r = c.execute("SELECT moved_at, trashed_at FROM drive_seen WHERE drive_id=?", (fid,)).fetchone()
    return dict(r) if r else None


# ---------- Función 1: mover a «Con ficha» ----------
def test_mueve_fotos_y_crea_carpeta_una_sola_vez(fake, tmp_path, cover):
    fake.add("f1", "portada.jpg")
    fake.add("f2", "contra.jpg")
    fake.add("f3", "otro.jpg")
    b = procesar(libro_drive(tmp_path, cover, ["f1", "f2"]), tmp_path)
    assert b["status"] == "revisar"
    destino = db.meta_get("drive_done_folder_id")
    assert destino and fake.files[destino]["name"] == "Con ficha" and fake.files[destino]["parents"] == [RAIZ]
    assert fake.files["f1"]["parents"] == [destino] and fake.files["f2"]["parents"] == [destino]
    assert moved_at("f1")["moved_at"] and moved_at("f2")["moved_at"]
    assert any("2 foto(s) movida(s)" in l for l in b["log"])
    assert len(fake.metodos("POST")) == 1

    # segundo libro: reutiliza el id guardado, no busca ni crea la carpeta otra vez
    busquedas = len([c for c in fake.metodos("GET", "lista") if "name=" in c[2].get("q", "")])
    procesar(libro_drive(tmp_path, cover, ["f3"]), tmp_path)
    assert len(fake.metodos("POST")) == 1
    assert len([c for c in fake.metodos("GET", "lista") if "name=" in c[2].get("q", "")]) == busquedas
    assert fake.files["f3"]["parents"] == [destino]


def test_reutiliza_carpeta_existente(fake, tmp_path, cover):
    fake.add("ya-existe", "Con ficha", mime=drive.FOLDER)
    fake.add("f1", "foto.jpg")
    procesar(libro_drive(tmp_path, cover, ["f1"]), tmp_path)
    assert db.meta_get("drive_done_folder_id") == "ya-existe"
    assert not fake.metodos("POST") and fake.files["f1"]["parents"] == ["ya-existe"]


def test_sync_ignora_carpeta_con_ficha(fake):
    fake.add("cf", "Con ficha", mime=drive.FOLDER)
    fake.add("vieja", "ya procesada.jpg", parent="cf")
    fake.add("sub", "Libro de varias fotos", mime=drive.FOLDER)
    fake.add("s1", "a.jpg", parent="sub")
    fake.add("suelta", "suelta.jpg")
    nuevos = drive.sync()
    assert len(nuevos) == 2  # la subcarpeta normal y la foto suelta
    assert not db.drive_seen("vieja")
    # también por id aunque se renombre la carpeta
    db.meta_set("drive_done_folder_id", "cf")
    fake.files["cf"]["name"] = "Terminados"
    assert drive.sync() == [] and not db.drive_seen("vieja")


def test_libro_web_no_mueve(fake, tmp_path, cover):
    b = procesar(libro_drive(tmp_path, cover, ["w1"], source="web"), tmp_path)
    assert b["status"] == "revisar" and fake.calls == []


def test_libro_con_error_no_mueve(fake, tmp_path, cover):
    fake.add("e1", "foto.jpg")
    b = procesar(libro_drive(tmp_path, cover, ["e1"], existe=False), tmp_path)  # la foto local no existe
    assert b["status"] == "error" and fake.calls == [] and not moved_at("e1")["moved_at"]


def test_fallo_al_mover_no_rompe_la_ficha(fake, tmp_path, cover):
    fake.add("x1", "foto.jpg")
    fake.fail_patch["x1"] = 403
    b = procesar(libro_drive(tmp_path, cover, ["x1"]), tmp_path)
    assert b["status"] == "revisar" and b["ficha"]
    assert any(l.startswith("Drive: no se pudieron mover las fotos") and "403" in l for l in b["log"])
    assert not moved_at("x1")["moved_at"]


def test_reprocesar_no_vuelve_a_mover(fake, tmp_path, cover):
    fake.add("r1", "foto.jpg")
    bid = libro_drive(tmp_path, cover, ["r1"])
    procesar(bid, tmp_path)
    antes = len(fake.calls)
    b = procesar(bid, tmp_path)
    assert len(fake.calls) == antes and b["status"] == "revisar"
    assert not any(l.startswith("Drive:") for l in b["log"])


def test_movimiento_desactivado(fake, tmp_path, cover, monkeypatch):
    monkeypatch.setattr(config, "DRIVE_MOVE_DONE", False)
    fake.add("d1", "foto.jpg")
    procesar(libro_drive(tmp_path, cover, ["d1"]), tmp_path)
    assert fake.calls == []


# ---------- Función 2: limpieza a los N días ----------
def hace(dias):
    return (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds")


def test_limpieza_solo_lo_viejo_y_movido_por_el_sistema(fake):
    for fid in ("vieja", "nueva", "a-mano", "borrada", "prohibida", "otra-vieja"):
        fake.add(fid, fid + ".jpg", parent="cf")
    db.mark_drive_moved("vieja", 1, hace(31))
    db.mark_drive_moved("nueva", 1, hace(5))
    db.mark_drive_moved("prohibida", 1, hace(40))
    db.mark_drive_moved("otra-vieja", 1, hace(35))
    db.mark_drive_moved("borrada", 1, hace(60))
    del fake.files["borrada"]  # alguien ya la borró en Drive -> 404
    fake.fail_patch["prohibida"] = 403
    # "a-mano" está en la carpeta pero el sistema nunca la movió

    r = drive.cleanup()
    assert r == {"limpiadas": 3, "errores": 1}
    assert fake.files["vieja"]["trashed"] and fake.files["otra-vieja"]["trashed"]
    assert not fake.files["nueva"]["trashed"] and not fake.files["a-mano"]["trashed"]
    assert moved_at("borrada")["trashed_at"]  # 404 -> marcada como limpiada
    assert not moved_at("prohibida")["trashed_at"]  # 403 -> se reintentará
    assert all(c[3] == {"trashed": True} for c in fake.metodos("PATCH"))  # papelera, nunca borrado

    # lo ya limpiado no se vuelve a tocar
    antes = len(fake.metodos("PATCH"))
    fake.fail_patch.clear()
    assert drive.cleanup() == {"limpiadas": 1, "errores": 0}
    assert len(fake.metodos("PATCH")) == antes + 1


def test_retencion_cero_no_limpia(fake, monkeypatch):
    monkeypatch.setattr(config, "DRIVE_RETENTION_DAYS", 0)
    fake.add("v", "v.jpg")
    db.mark_drive_moved("v", 1, hace(400))
    assert drive.cleanup()["limpiadas"] == 0
    assert drive.cleanup_if_due() is None and fake.calls == []


def test_limpieza_automatica_una_vez_al_dia(fake):
    fake.add("v", "v.jpg")
    db.mark_drive_moved("v", 1, hace(31))
    assert drive.cleanup_if_due() == {"limpiadas": 1, "errores": 0}
    fake.add("v2", "v2.jpg")
    db.mark_drive_moved("v2", 1, hace(31))
    assert drive.cleanup_if_due() is None  # ya se intentó hoy
    db.meta_set("drive_last_cleanup", time.time() - 90000)
    assert drive.cleanup_if_due() == {"limpiadas": 1, "errores": 0}


def test_endpoints_drive(fake, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(pipeline, "process_book", lambda *a, **k: None)  # aquí solo se prueba la API
    c = TestClient(app)
    fake.add("v", "v.jpg")
    db.mark_drive_moved("v", 1, hace(31))
    assert c.post("/api/drive/cleanup").json() == {"limpiadas": 1, "errores": 0}
    r = c.post("/api/drive/sync").json()
    assert "nuevos" in r and "limpieza" in r


# ---------- Migración ----------
def test_migracion_desde_esquema_anterior(tmp_path, monkeypatch):
    viejo = tmp_path / "vieja.db"
    with sqlite3.connect(viejo) as cx:
        cx.executescript(
            """
            CREATE TABLE books(id INTEGER PRIMARY KEY AUTOINCREMENT, isbn TEXT, status TEXT NOT NULL DEFAULT 'nuevo',
              error TEXT, source TEXT DEFAULT 'web', created_at TEXT, updated_at TEXT);
            CREATE TABLE drive_seen(drive_id TEXT PRIMARY KEY, book_id INTEGER);
            INSERT INTO books(status, source) VALUES('revisar', 'drive');
            INSERT INTO drive_seen VALUES('abc', 1);
            """
        )
    monkeypatch.setattr(config, "DB_PATH", viejo)
    db.init()
    with sqlite3.connect(viejo) as cx:
        cols = {r[1] for r in cx.execute("PRAGMA table_info(drive_seen)")}
        assert {"moved_at", "trashed_at"} <= cols
        assert cx.execute("SELECT book_id, moved_at FROM drive_seen WHERE drive_id='abc'").fetchone() == (1, None)
        assert cx.execute("SELECT status FROM books WHERE id=1").fetchone()[0] == "revisar"
    assert db.drive_pending_move(1) == []  # sin fotos registradas: nada que mover
    db.meta_set("x", "1")
    assert db.meta_get("x") == "1"


def pdf_escaneado(paginas: int) -> bytes:
    """Un PDF como el del escáner de la app de Drive: una foto JPEG por página."""
    import io

    from PIL import Image

    imgs = [Image.new("RGB", (300, 400), (40 * i, 120, 200)) for i in range(paginas)]
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def test_sync_pdf_del_escaner_es_un_libro_con_sus_paginas(fake):
    fake.add("scan1", "Escaneado 3 dic.pdf", mime=drive.PDF, content=pdf_escaneado(3))
    fake.add("suelta", "foto.jpg")
    nuevos = drive.sync()
    assert len(nuevos) == 2
    fotos = db.photos(nuevos[0])
    assert len(fotos) == 3  # las 3 páginas del PDF son las fotos del mismo libro
    from pathlib import Path
    assert all(Path(f["path"]).read_bytes()[:3] == b"\xff\xd8\xff" for f in fotos)  # guardadas como JPEG
    assert db.drive_pending_move(nuevos[0]) == ["scan1"]  # se mueve el PDF una sola vez
    assert drive.sync() == []  # no se vuelve a importar


def test_sync_pdf_sin_imagenes_se_ignora(fake):
    from pypdf import PdfWriter
    import io

    w = PdfWriter()
    w.add_blank_page(100, 100)
    buf = io.BytesIO()
    w.write(buf)
    fake.add("vacio", "texto.pdf", mime=drive.PDF, content=buf.getvalue())
    assert drive.sync() == []
    assert db.drive_seen("vacio")
