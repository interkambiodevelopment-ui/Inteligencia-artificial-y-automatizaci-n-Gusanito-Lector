"""Almacenamiento de las fotos en data/uploads, para que no crezca sin control.

1. Compresión al guardar: cada foto se reduce a GL_FOTO_MAX_LADO px (lado mayor) en JPEG.
   Es más que suficiente para leer el código de barras y para la IA (que recibe ~1280 px).
2. Limpieza de aprobados: pasados GL_FOTOS_RETENCION_DIAS días desde la aprobación, la foto
   se reemplaza por una miniatura de GL_MINIATURA_LADO px para seguir viéndola en la bandeja.
   La ficha no se toca, pero ese libro ya no se puede «Reprocesar» sin volver a subir fotos.
"""
import io
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import barcode, config, db
from .imgutil import open_image

EXT_OK = r"\.(jpe?g|png|webp|heic|heif|bmp|tiff?)"


def _jpeg(data: bytes, lado: int, calidad: int) -> bytes:
    img = open_image(data)
    img.thumbnail((lado, lado))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=calidad, optimize=True)
    return out.getvalue()


def comprimir(data: bytes):
    """Devuelve (bytes, extensión). Si no se puede abrir como imagen o no conviene, la deja como está."""
    if config.FOTO_MAX_LADO <= 0:
        return data, None
    try:
        nueva = _jpeg(data, config.FOTO_MAX_LADO, config.FOTO_CALIDAD)
    except Exception:
        return data, None  # formato no soportado (p. ej. HEIC sin pillow-heif): se guarda la original
    if len(nueva) >= len(data):
        return data, None  # ya era pequeña
    return nueva, ".jpg"


def guardar(book_id: int, data: bytes, nombre: str, position: int, drive_id=None) -> str:
    """Comprime y guarda la foto en data/uploads/<libro>/ y la registra en la base.
    El código de barras se lee ANTES de comprimir, en la foto original: en algunas fotos queda
    tan justo que la compresión basta para que zxing ya no lo encuentre."""
    d = config.UPLOADS / str(book_id)
    d.mkdir(parents=True, exist_ok=True)
    nueva, ext = comprimir(data)
    if ext:
        _leer_isbn_original(book_id, data)
    data = nueva
    if not ext:
        ext = (Path(nombre or "").suffix or ".jpg").lower()
        if not re.fullmatch(EXT_OK, ext):
            ext = ".jpg"
    path = d / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(data)
    db.add_photo(book_id, str(path), position, drive_id)
    return str(path)


def _leer_isbn_original(book_id: int, data: bytes):
    try:
        b = db.get_book(book_id)
        if b and not b.get("isbn"):
            isbn = barcode.read_isbn([data])
            if isbn:
                db.set_isbn(book_id, isbn)
    except Exception:
        pass  # si falla, el procesamiento intentará leerlo de la foto guardada


def limpiar() -> dict:
    """Reduce a miniatura las fotos de libros aprobados hace más de GL_FOTOS_RETENCION_DIAS días."""
    if config.FOTOS_RETENCION_DIAS <= 0:
        return {"reducidas": 0, "liberado_mb": 0, "desactivada": True}
    corte = (datetime.now(timezone.utc) - timedelta(days=config.FOTOS_RETENCION_DIAS)).isoformat(timespec="seconds")
    reducidas, liberado = 0, 0
    for foto in db.fotos_para_reducir(corte):
        vieja = Path(foto["path"])
        nueva = vieja
        try:
            data = vieja.read_bytes()
            mini = _jpeg(data, config.MINIATURA_LADO, 80)
            nueva = vieja.with_name(f"{vieja.stem}_min.jpg")
            nueva.write_bytes(mini)
            if nueva != vieja:
                vieja.unlink()
            liberado += len(data) - len(mini)
        except FileNotFoundError:
            pass  # ya no existía: solo se marca
        except Exception:
            continue  # imagen dañada u otro problema: se deja como está y se sigue
        db.marcar_reducida(foto["id"], str(nueva))
        reducidas += 1
    return {"reducidas": reducidas, "liberado_mb": round(max(liberado, 0) / 1048576, 1)}


def limpiar_si_toca():
    """Limpieza automática: como máximo una vez cada 24 h (la llama la cola de fondo)."""
    if config.FOTOS_RETENCION_DIAS <= 0:
        return None
    ultimo = float(db.meta_get("fotos_last_cleanup") or 0)
    if time.time() - ultimo < 86400:
        return None
    db.meta_set("fotos_last_cleanup", time.time())
    return limpiar()
