"""API web de Gusanito Lector."""
import csv
import io
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import classifier, config, db, drive, isbn as isbnlib, pipeline
from .providers import build_chain
from .taxonomy import CATEGORIAS, PUBLICOS

def _cola_de_reintentos():
    """Proceso de fondo: reintenta los libros que quedaron 'esperando' porque ninguna IA respondía."""
    # libros que quedaron a medias si el servidor se reinició mientras procesaba
    for book_id in db.stuck_processing():
        pipeline.process_book(book_id)
    while True:
        try:
            for book_id in db.due_retries(time.time()):
                pipeline.process_book(book_id)
        except Exception:
            pass  # nunca detener la cola
        time.sleep(20)


@asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=_cola_de_reintentos, daemon=True, name="cola-reintentos").start()
    yield


db.init()
app = FastAPI(title="Gusanito Lector – Fichas con IA", lifespan=lifespan)
STATIC = Path(__file__).resolve().parent.parent / "static"
MAX_BYTES = 15 * 1024 * 1024


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/api/config")
def get_config():
    return {"categorias": CATEGORIAS, "publicos": PUBLICOS, "moneda": config.CURRENCY, "max_titulo": config.MAX_TITLE}


@app.get("/api/status")
def status():
    chain = [p.name for p in build_chain()]
    paused = pipeline.quota.status()
    items = []
    for n in chain:
        p = paused.get(n)
        items.append({"proveedor": n, "estado": "en pausa" if p else "activo", "hasta": p["hasta"] if p else None, "motivo": p["motivo"] if p else ""})
    active = next((i["proveedor"] for i in items if i["estado"] == "activo"), "local")
    return {"cadena": items, "proveedor_actual": active, "drive": drive.configured(), "ahora": time.time()}


@app.post("/api/books")
async def upload_books(background: BackgroundTasks, files: List[UploadFile] = File(...), modo: str = Form("uno")):
    """modo='uno': todas las fotos son de un mismo libro (portada primero).
    modo='cada': cada foto es un libro distinto."""
    blobs = []
    for f in files:
        data = await f.read()
        if not data:
            continue
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"{f.filename}: la foto supera 15 MB")
        blobs.append((f.filename or "foto.jpg", data))
    if not blobs:
        raise HTTPException(400, "No se recibieron fotos")
    groups = [[b] for b in blobs] if modo == "cada" else [blobs]
    ids = []
    for g in groups:
        bid = db.create_book("web")
        d = config.UPLOADS / str(bid)
        d.mkdir(parents=True, exist_ok=True)
        for i, (name, data) in enumerate(g):
            ext = (Path(name).suffix or ".jpg").lower()
            if not re.fullmatch(r"\.(jpe?g|png|webp|heic|heif|bmp|tiff?)", ext):
                ext = ".jpg"
            path = d / f"{uuid.uuid4().hex}{ext}"
            path.write_bytes(data)
            db.add_photo(bid, str(path), i)
        db.set_status(bid, "nuevo")
        background.add_task(pipeline.process_book, bid)
        ids.append(bid)
    return {"ids": ids}


@app.get("/api/books")
def list_books(estado: str = None):
    return db.list_books(estado)


@app.get("/api/books/{book_id}")
def get_book(book_id: int):
    b = db.get_book(book_id)
    if not b:
        raise HTTPException(404, "Libro no encontrado")
    return b


@app.get("/api/photos/{photo_id}")
def get_photo(photo_id: int):
    p = db.photo_path(photo_id)
    if not p or not Path(p).exists():
        raise HTTPException(404)
    return FileResponse(p)


@app.put("/api/books/{book_id}/ficha")
def save_ficha(book_id: int, ficha: dict):
    if not db.get_book(book_id):
        raise HTTPException(404)
    if "palabras_clave" in ficha and isinstance(ficha["palabras_clave"], str):
        ficha["palabras_clave"] = [k.strip() for k in ficha["palabras_clave"].split(",") if k.strip()]
    if len(ficha.get("titulo_comercial") or "") > config.MAX_TITLE:  # límite de Marketplace
        ficha["titulo_comercial"] = pipeline.fit_title(ficha["titulo_comercial"], config.MAX_TITLE, bool(ficha.get("es_grupo")))
    if ficha.get("isbn"):
        norm = isbnlib.to_isbn13(ficha["isbn"])
        ficha["isbn"] = norm or ficha["isbn"]
    if not db.update_final(book_id, ficha):
        raise HTTPException(409, "El libro aún no tiene ficha generada")
    return db.get_book(book_id)


@app.post("/api/books/{book_id}/approve")
def approve(book_id: int):
    b = db.get_book(book_id)
    if not b or not b["ficha"]:
        raise HTTPException(409, "No hay ficha para aprobar")
    db.set_status(book_id, "aprobado")
    return db.get_book(book_id)


@app.post("/api/books/{book_id}/unapprove")
def unapprove(book_id: int):
    db.set_status(book_id, "revisar")
    return db.get_book(book_id)


@app.post("/api/books/{book_id}/reprocess")
def reprocess(book_id: int, background: BackgroundTasks):
    if not db.get_book(book_id):
        raise HTTPException(404)
    # «Reprocesar» pide una ficha NUEVA con IA: no se reutiliza la de otro libro con el mismo ISBN
    background.add_task(pipeline.process_book, book_id, reuse=False)
    return {"ok": True}


@app.get("/api/export.csv")
def export_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["titulo", "descripcion", "precio", "categoria", "estado", "isbn", "publico_objetivo", "palabras_clave", "autor", "editorial", "foto_1"])
    for a in db.approved_fichas():
        f = a["ficha"]
        w.writerow(
            [
                pipeline.fit_title(f.get("titulo_comercial") or "", config.MAX_TITLE, bool(f.get("es_grupo"))),
                f.get("descripcion", ""),
                "" if f.get("precio") in (None, "") else f"{float(f['precio']):.2f}",
                f.get("categoria", ""),
                f.get("estado", "Nuevo"),
                f.get("isbn", ""),
                f.get("publico_objetivo", ""),
                ", ".join(f.get("palabras_clave", [])),
                f.get("autor", ""),
                f.get("editorial", ""),
                str(a["photos"][0]["path"]) if a["photos"] else "",
            ]
        )
    return Response(
        ("﻿" + out.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="fichas_aprobadas.csv"'},
    )


@app.post("/api/costs")
async def upload_costs(file: UploadFile = File(...)):
    """CSV con columnas: isbn, costo, precio_lista (precio_lista es opcional)."""
    text = (await file.read()).decode("utf-8-sig", errors="replace")
    rows, bad = [], 0
    sample = text[:2000]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    for r in csv.DictReader(io.StringIO(text), delimiter=delim):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        isbn = isbnlib.to_isbn13(r.get("isbn", ""))
        if not isbn:
            bad += 1
            continue

        def num(x):
            try:
                return float(x.replace(",", ".")) if x else None
            except ValueError:
                return None

        rows.append({"isbn": isbn, "costo": num(r.get("costo", "")), "precio_lista": num(r.get("precio_lista", ""))})
    db.upsert_costs(rows)
    return {"cargados": len(rows), "omitidos_isbn_invalido": bad}


@app.post("/api/drive/sync")
def drive_sync(background: BackgroundTasks):
    if not drive.configured():
        raise HTTPException(409, "Drive no está configurado. Ver README.")
    try:
        ids = drive.sync()
    except Exception as e:
        raise HTTPException(502, f"Error al sincronizar con Drive: {e}")
    for i in ids:
        background.add_task(pipeline.process_book, i)
    # limpieza automática de «Con ficha» (como máximo una vez cada 24 h); un fallo no afecta a la sincronización
    try:
        limpieza = drive.cleanup_if_due()
    except Exception as e:
        limpieza = {"limpiadas": 0, "errores": 0, "aviso": f"no se pudo limpiar: {e}"}
    return {"nuevos": ids, "limpieza": limpieza}


@app.post("/api/drive/cleanup")
def drive_cleanup():
    """Manda a la papelera de Drive las fotos de «Con ficha» con más de GL_DRIVE_RETENTION_DAYS días."""
    if not drive.configured():
        raise HTTPException(409, "Drive no está configurado. Ver README.")
    try:
        return drive.cleanup()
    except Exception as e:
        raise HTTPException(502, f"Error al limpiar Drive: {e}")


@app.post("/api/classifier/train")
def train_classifier():
    return classifier.train(db.training_samples())
