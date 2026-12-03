"""API web de Gusanito Lector."""
import csv
import io
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import auth, classifier, config, db, drive, fotos, isbn as isbnlib, pipeline, tareas
from .providers import build_chain
from .taxonomy import CATEGORIAS, PUBLICOS

def _cola_de_reintentos():
    """Proceso de fondo: reintenta los libros que quedaron 'esperando' porque ninguna IA respondía."""
    # al arrancar: libros que quedaron a medias si el servidor se reinició mientras procesaba
    try:
        tareas.ejecutar_pendientes(atascados_desde=0)
    except Exception:
        pass
    while True:
        try:
            tareas.ejecutar_pendientes()  # reintentos + limpieza diaria de fotos
        except Exception:
            pass  # nunca detener la cola
        time.sleep(20)


@asynccontextmanager
async def lifespan(_app):
    if config.COLA_INTERNA:  # en cPanel la hace el cron (python -m app.tareas)
        threading.Thread(target=_cola_de_reintentos, daemon=True, name="cola-reintentos").start()
    yield


db.init()
_msg = auth.crear_admin_inicial()
if _msg:
    try:
        print(_msg, file=sys.stderr)
    except Exception:
        pass  # un mensaje informativo nunca debe impedir que la app arranque
app = FastAPI(title="Gusanito Lector – Fichas con IA", lifespan=lifespan)
STATIC = Path(__file__).resolve().parent.parent / "static"
MAX_BYTES = 15 * 1024 * 1024


PUBLICAS = {"/login", "/api/login"}  # lo único que se ve sin iniciar sesión


@app.middleware("http")
async def requiere_login(request: Request, call_next):
    """Todo (página, API y fotos) exige sesión iniciada, salvo la pantalla de inicio de sesión."""
    if not config.AUTH or request.url.path in PUBLICAS:
        return await call_next(request)
    usuario = auth.usuario_de(request.cookies.get(auth.COOKIE))
    if not usuario:
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Inicia sesión para continuar"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    request.state.usuario = usuario
    return await call_next(request)


@app.get("/login")
def login_page(request: Request):
    if config.AUTH and auth.usuario_de(request.cookies.get(auth.COOKIE)):
        return RedirectResponse("/", status_code=303)  # ya tiene sesión
    return FileResponse(STATIC / "login.html")


@app.post("/api/login")
def login(datos: dict, request: Request):
    usuario, password = str(datos.get("usuario") or ""), str(datos.get("password") or "")
    try:
        token = auth.login(usuario, password, request.client.host if request.client else "")
    except auth.Bloqueado:
        raise HTTPException(429, "Demasiados intentos fallidos. Espera 15 minutos e inténtalo de nuevo.")
    if not token:
        if not auth.hay_usuarios():
            raise HTTPException(401, "Todavía no hay usuarios. Créalo en el servidor con: python -m app.usuarios crear <usuario>")
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    r = JSONResponse({"ok": True})
    r.set_cookie(auth.COOKIE, token, max_age=config.SESION_DIAS * 86400, httponly=True,
                 samesite="lax", secure=config.COOKIE_SECURE)
    return r


@app.post("/api/logout")
def logout(request: Request):
    auth.logout(request.cookies.get(auth.COOKIE))
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


@app.get("/api/me")
def me(request: Request):
    u = getattr(request.state, "usuario", None) or {}
    return {"usuario": u.get("usuario"), "admin": bool(u.get("admin")), "auth": config.AUTH}


def _ok_o_400(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/me/password")
def cambiar_mi_password(datos: dict, request: Request):
    u = getattr(request.state, "usuario", None)
    if not u:
        raise HTTPException(409, "El inicio de sesión está desactivado (GL_AUTH=0)")
    _ok_o_400(auth.cambiar_mi_password, u["usuario"], str(datos.get("actual") or ""),
              str(datos.get("nueva") or ""), request.cookies.get(auth.COOKIE))
    return {"ok": True}


# ---- administración de usuarios (solo administradores) ----
def _solo_admin(request: Request) -> dict:
    u = getattr(request.state, "usuario", None)
    if not u or not u.get("admin"):
        raise HTTPException(403, "Solo un administrador puede gestionar usuarios")
    return u


@app.get("/api/usuarios")
def usuarios_listar(request: Request):
    _solo_admin(request)
    return auth.listar_usuarios()


@app.post("/api/usuarios")
def usuarios_crear(datos: dict, request: Request):
    _solo_admin(request)
    _ok_o_400(auth.crear_usuario, str(datos.get("usuario") or ""), str(datos.get("password") or ""), bool(datos.get("admin")))
    return auth.listar_usuarios()


@app.put("/api/usuarios/{usuario}")
def usuarios_editar(usuario: str, datos: dict, request: Request):
    yo = _solo_admin(request)
    if "admin" in datos:
        if usuario.lower() == yo["usuario"] and not datos["admin"]:
            raise HTTPException(400, "No puedes quitarte tu propio permiso de administrador")
        _ok_o_400(auth.set_admin, usuario, bool(datos["admin"]))
    if datos.get("password"):
        _ok_o_400(auth.cambiar_password, usuario, str(datos["password"]),
                  conservar_token=request.cookies.get(auth.COOKIE) if usuario.lower() == yo["usuario"] else None)
    return auth.listar_usuarios()


@app.delete("/api/usuarios/{usuario}")
def usuarios_borrar(usuario: str, request: Request):
    yo = _solo_admin(request)
    if usuario.lower() == yo["usuario"]:
        raise HTTPException(400, "No puedes borrar tu propio usuario")
    _ok_o_400(auth.borrar_usuario, usuario)
    return auth.listar_usuarios()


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
        for i, (name, data) in enumerate(g):
            fotos.guardar(bid, data, name, i)  # se comprime para no llenar data/uploads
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
def get_photo(photo_id: int, ancho: int = 0):
    """Foto del libro. Con ?ancho=N devuelve una versión reducida (miniaturas de la bandeja y la ficha):
    así no se descargan fotos de 1-2 MB solo para mostrarlas pequeñas."""
    p = db.photo_path(photo_id)
    if not p or not Path(p).exists():
        raise HTTPException(404)
    cache = {"Cache-Control": "private, max-age=86400"}  # el navegador la guarda un día
    if ancho:
        try:
            from .imgutil import open_image

            img = open_image(Path(p).read_bytes())
            lado = max(60, min(int(ancho), 1200))
            img.thumbnail((lado, lado * 2))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            return Response(buf.getvalue(), media_type="image/jpeg", headers=cache)
        except Exception:
            pass  # si no se puede reducir, se envía la original
    return FileResponse(p, headers=cache)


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
    b = db.get_book(book_id)
    if not b:
        raise HTTPException(404)
    if b.get("fotos_reducidas"):
        raise HTTPException(409, f"Las fotos de este libro ya se redujeron a miniaturas (lleva más de "
                                 f"{config.FOTOS_RETENCION_DIAS} días aprobado). Vuelve a subir sus fotos para generar una ficha nueva.")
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
