"""Sincronización con una carpeta de Google Drive (cuenta de servicio).

Configuración (una sola vez):
  1. En Google Cloud, crear una cuenta de servicio y descargar su JSON.
  2. Activar la API de Google Drive en ese proyecto.
  3. Compartir la carpeta de Drive con el correo de la cuenta de servicio (lector).
  4. Definir GOOGLE_APPLICATION_CREDENTIALS (ruta al JSON) y GL_DRIVE_FOLDER_ID.

Convención de fotos:
  - Una foto suelta en la carpeta = un libro (recomendado: foto de la contraportada,
    donde está el código de barras).
  - Una subcarpeta = un libro con varias fotos (la primera, ordenada por fecha, se
    considera la portada).
"""
import uuid
from pathlib import Path

from . import config, db

API = "https://www.googleapis.com/drive/v3/files"
IMG_PREFIX = "image/"
FOLDER = "application/vnd.google-apps.folder"


def configured() -> bool:
    return bool(config.DRIVE_FOLDER_ID and config.GOOGLE_SA_FILE)


def _session():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(
        config.GOOGLE_SA_FILE, scopes=["https://www.googleapis.com/auth/drive.readonly"]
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


def sync() -> list:
    """Descarga las fotos nuevas y crea los libros. Devuelve los ids creados."""
    if not configured():
        raise RuntimeError("Drive no está configurado (GL_DRIVE_FOLDER_ID / GOOGLE_APPLICATION_CREDENTIALS).")
    s = _session()
    created = []
    for item in _list(s, config.DRIVE_FOLDER_ID):
        if item["mimeType"].startswith(IMG_PREFIX):
            if db.drive_seen(item["id"]):
                continue
            bid = db.create_book("drive")
            _save(bid, _download(s, item["id"]), item["name"], 0, item["id"])
            db.mark_drive_seen(item["id"], bid)
            created.append(bid)
        elif item["mimeType"] == FOLDER:
            imgs = [f for f in _list(s, item["id"]) if f["mimeType"].startswith(IMG_PREFIX) and not db.drive_seen(f["id"])]
            if not imgs:
                continue
            bid = db.create_book("drive")
            for i, f in enumerate(imgs):
                _save(bid, _download(s, f["id"]), f["name"], i, f["id"])
                db.mark_drive_seen(f["id"], bid)
            created.append(bid)
    return created
