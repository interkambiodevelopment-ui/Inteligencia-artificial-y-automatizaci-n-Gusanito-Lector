"""Sincronización con una carpeta de Google Drive (cuenta de servicio).

Configuración (una sola vez):
  1. En Google Cloud, crear una cuenta de servicio y descargar su JSON.
  2. Activar la API de Google Drive en ese proyecto.
  3. Compartir la carpeta de Drive con el correo de la cuenta de servicio como EDITOR
     (necesita escribir para mover las fotos a «Con ficha» y mandarlas a la papelera).
  4. Definir GOOGLE_APPLICATION_CREDENTIALS (ruta al JSON) y GL_DRIVE_FOLDER_ID.

Convención de fotos:
  - Una foto suelta en la carpeta = un libro (recomendado: foto de la contraportada,
    donde está el código de barras).
  - Una subcarpeta = un libro con varias fotos (la primera, ordenada por fecha, se
    considera la portada).
  - Un PDF = un libro: es lo que guarda el botón de cámara (escáner) de la app de Drive.
    Cada página del escaneo es una foto, así que se pueden escanear varias páginas
    (portada, contraportada…) en un solo PDF sin crear carpetas.
  - Cuando la ficha queda lista, sus fotos se mueven a la subcarpeta «Con ficha»
    (GL_DRIVE_DONE_FOLDER), que la sincronización ignora. Pasados GL_DRIVE_RETENTION_DAYS
    días se mandan a la PAPELERA de Drive (nunca se borran definitivamente). Las fotos ya
    están copiadas en data/uploads, así que esto no afecta a las fichas.
"""
import io
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, db

API = "https://www.googleapis.com/drive/v3/files"
IMG_PREFIX = "image/"
FOLDER = "application/vnd.google-apps.folder"
PDF = "application/pdf"


def configured() -> bool:
    return bool(config.DRIVE_FOLDER_ID and config.GOOGLE_SA_FILE)


def _session():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(
        config.GOOGLE_SA_FILE, scopes=["https://www.googleapis.com/auth/drive"]
    )
    return AuthorizedSession(creds)


def _list(session, folder_id: str) -> list:
    files, token = [], None
    while True:
        params = {
            "q": f"'{folder_id}' in parents and trashed=false",
            "fields": "nextPageToken,files(id,name,mimeType,createdTime)",
            "pageSize": 200,
            "orderBy": "createdTime",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if token:
            params["pageToken"] = token
        r = session.get(API, params=params, timeout=30)
        r.raise_for_status()
        j = r.json()
        files += j.get("files", [])
        token = j.get("nextPageToken")
        if not token:
            return files


def _download(session, file_id: str) -> bytes:
    r = session.get(f"{API}/{file_id}", params={"alt": "media", "supportsAllDrives": "true"}, timeout=120)
    r.raise_for_status()
    return r.content


def _save(book_id: int, data: bytes, name: str, position: int, drive_id: str):
    d = config.UPLOADS / str(book_id)
    d.mkdir(parents=True, exist_ok=True)
    ext = Path(name).suffix.lower() or ".jpg"
    path = d / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(data)
    db.add_photo(book_id, str(path), position, drive_id)


def _pdf_images(data: bytes) -> list:
    """Extrae una imagen JPEG por página (la más grande de cada página) de un PDF escaneado."""
    from pypdf import PdfReader

    from .imgutil import open_image

    out = []
    for page in PdfReader(io.BytesIO(data)).pages:
        try:
            imgs = list(page.images)
        except Exception:
            continue
        if not imgs:
            continue
        mayor = max(imgs, key=lambda im: len(im.data))
        try:
            img = open_image(mayor.data) if mayor.data[:3] == b"\xff\xd8\xff" else mayor.image.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=92)
            out.append(buf.getvalue())
        except Exception:
            continue
    return out


def _fotos_de(session, item: dict) -> list:
    """Devuelve [(bytes, nombre)] de un archivo de Drive: una entrada si es imagen, una por página si es PDF."""
    data = _download(session, item["id"])
    if item["mimeType"] != PDF:
        return [(data, item["name"])]
    base = Path(item["name"]).stem
    return [(img, f"{base}-p{i + 1}.jpg") for i, img in enumerate(_pdf_images(data))]


def _importable(item: dict) -> bool:
    return item["mimeType"].startswith(IMG_PREFIX) or item["mimeType"] == PDF


class DriveError(Exception):
    pass


def _check(r):
    if r.status_code >= 400:
        raise DriveError(f"HTTP {r.status_code}")
    return r


def _es_carpeta_con_ficha(item: dict) -> bool:
    return item["id"] == db.meta_get("drive_done_folder_id") or (
        item.get("name", "").strip().lower() == config.DRIVE_DONE_FOLDER.strip().lower()
    )


def _done_folder(session) -> str:
    """Id de la subcarpeta «Con ficha»: se busca por nombre y, si no existe, se crea. Se guarda en drive_meta."""
    cached = db.meta_get("drive_done_folder_id")
    if cached:
        return cached
    nombre = config.DRIVE_DONE_FOLDER.replace("\\", "\\\\").replace("'", "\\'")
    r = _check(session.get(API, params={
        "q": f"name='{nombre}' and '{config.DRIVE_FOLDER_ID}' in parents and mimeType='{FOLDER}' and trashed=false",
        "fields": "files(id,name)",
        "supportsAllDrives": "true",
        "includeItemsFromAllDrives": "true",
    }, timeout=30))
    files = r.json().get("files", [])
    if files:
        folder_id = files[0]["id"]
    else:
        r = _check(session.post(API, params={"supportsAllDrives": "true", "fields": "id"}, json={
            "name": config.DRIVE_DONE_FOLDER, "mimeType": FOLDER, "parents": [config.DRIVE_FOLDER_ID],
        }, timeout=30))
        folder_id = r.json()["id"]
    db.meta_set("drive_done_folder_id", folder_id)
    return folder_id


def move_book_photos(book_id: int):
    """Mueve a «Con ficha» las fotos de Drive del libro que aún no se movieron.
    Devuelve una línea para la bitácora (o None si no había nada que mover). Nunca lanza errores."""
    pendientes = db.drive_pending_move(book_id)
    if not pendientes:
        return None
    movidas = 0
    try:
        s = _session()
        destino = _done_folder(s)
        for file_id in pendientes:
            r = _check(s.get(f"{API}/{file_id}", params={"fields": "parents", "supportsAllDrives": "true"}, timeout=30))
            padres = r.json().get("parents", [])
            if destino not in padres:
                _check(s.patch(f"{API}/{file_id}", params={
                    "addParents": destino,
                    "removeParents": ",".join(padres),
                    "supportsAllDrives": "true",
                    "fields": "id,parents",
                }, json={}, timeout=30))
            db.mark_drive_moved(file_id, book_id)
            movidas += 1
    except Exception as e:
        # la carpeta pudo haberse borrado: la próxima vez se vuelve a buscar o crear
        db.meta_set("drive_done_folder_id", None)
        extra = f"; {movidas} de {len(pendientes)} sí se movieron" if movidas else ""
        return f"Drive: no se pudieron mover las fotos ({e}{extra})"
    return f"Drive: {movidas} foto(s) movida(s) a «{config.DRIVE_DONE_FOLDER}»"


def cleanup(session=None) -> dict:
    """Manda a la PAPELERA de Drive las fotos que el sistema movió a «Con ficha» hace más de
    GL_DRIVE_RETENTION_DAYS días. Solo toca archivos registrados en drive_seen con moved_at."""
    if config.DRIVE_RETENTION_DAYS <= 0:
        return {"limpiadas": 0, "errores": 0, "desactivada": True}
    corte = (datetime.now(timezone.utc) - timedelta(days=config.DRIVE_RETENTION_DAYS)).isoformat(timespec="seconds")
    pendientes = db.drive_due_cleanup(corte)
    limpiadas = errores = 0
    if not pendientes:
        return {"limpiadas": 0, "errores": 0}
    s = session or _session()
    for file_id in pendientes:
        try:
            r = s.patch(f"{API}/{file_id}", params={"supportsAllDrives": "true", "fields": "id,trashed"},
                        json={"trashed": True}, timeout=30)
        except Exception:
            errores += 1
            continue
        if r.status_code < 400 or r.status_code == 404:  # 404: ya no existe, se da por limpiada
            db.mark_drive_trashed(file_id)
            limpiadas += 1
        else:  # 403 u otro error: se salta y se sigue con las demás
            errores += 1
    return {"limpiadas": limpiadas, "errores": errores}


def cleanup_if_due():
    """Limpieza automática: como máximo una vez cada 24 h (se llama al final de cada sincronización)."""
    if config.DRIVE_RETENTION_DAYS <= 0:
        return None
    ultimo = float(db.meta_get("drive_last_cleanup") or 0)
    if time.time() - ultimo < 86400:
        return None
    db.meta_set("drive_last_cleanup", time.time())
    return cleanup()


def sync() -> list:
    """Descarga las fotos nuevas y crea los libros. Devuelve los ids creados."""
    if not configured():
        raise RuntimeError("Drive no está configurado (GL_DRIVE_FOLDER_ID / GOOGLE_APPLICATION_CREDENTIALS).")
    s = _session()
    created = []
    for item in _list(s, config.DRIVE_FOLDER_ID):
        if _importable(item):
            if db.drive_seen(item["id"]):
                continue
            fotos = _fotos_de(s, item)
            if not fotos:  # PDF sin imágenes: se marca como visto para no reintentarlo siempre
                db.mark_drive_seen(item["id"], None)
                continue
            bid = db.create_book("drive")
            for i, (data, nombre) in enumerate(fotos):
                _save(bid, data, nombre, i, item["id"])
            db.mark_drive_seen(item["id"], bid)
            created.append(bid)
        elif item["mimeType"] == FOLDER:
            if _es_carpeta_con_ficha(item):
                continue  # fotos que ya tienen ficha: no se vuelven a importar
            archivos = [f for f in _list(s, item["id"]) if _importable(f) and not db.drive_seen(f["id"])]
            fotos = [(f["id"], data, nombre) for f in archivos for data, nombre in _fotos_de(s, f)]
            if not fotos:
                for f in archivos:
                    db.mark_drive_seen(f["id"], None)
                continue
            bid = db.create_book("drive")
            for i, (fid, data, nombre) in enumerate(fotos):
                _save(bid, data, nombre, i, fid)
            for f in archivos:
                db.mark_drive_seen(f["id"], bid)
            created.append(bid)
    return created
