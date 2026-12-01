"""Base de datos SQLite (un solo archivo, sin servidor)."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS books(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  isbn TEXT, status TEXT NOT NULL DEFAULT 'nuevo', error TEXT,
  source TEXT DEFAULT 'web', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL,
  path TEXT NOT NULL, position INTEGER DEFAULT 0, drive_id TEXT);
CREATE TABLE IF NOT EXISTS fichas(
  book_id INTEGER PRIMARY KEY, ai_json TEXT, final_json TEXT,
  provider TEXT, log TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS costs(isbn TEXT PRIMARY KEY, costo REAL, precio_lista REAL);
CREATE TABLE IF NOT EXISTS corrections(
  id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER, campo TEXT,
  valor_ia TEXT, valor_final TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS drive_seen(drive_id TEXT PRIMARY KEY, book_id INTEGER);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def conn():
    c = sqlite3.connect(config.DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    config.DATA.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)


# ---- libros y fotos ----
def create_book(source="web") -> int:
    with conn() as c:
        cur = c.execute("INSERT INTO books(status,source,created_at,updated_at) VALUES('nuevo',?,?,?)", (source, now(), now()))
        return cur.lastrowid


def add_photo(book_id: int, path: str, position: int, drive_id=None):
    with conn() as c:
        c.execute("INSERT INTO photos(book_id,path,position,drive_id) VALUES(?,?,?,?)", (book_id, path, position, drive_id))


def photos(book_id: int) -> list:
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM photos WHERE book_id=? ORDER BY position,id", (book_id,))]


def set_status(book_id: int, status: str, error: str = None, isbn: str = None):
    with conn() as c:
        if isbn is not None:
            c.execute("UPDATE books SET isbn=? WHERE id=?", (isbn, book_id))
        c.execute("UPDATE books SET status=?, error=?, updated_at=? WHERE id=?", (status, error, now(), book_id))


def get_book(book_id: int):
    with conn() as c:
        b = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not b:
            return None
        f = c.execute("SELECT * FROM fichas WHERE book_id=?", (book_id,)).fetchone()
    out = dict(b)
    out["photos"] = [p["id"] for p in photos(book_id)]
    out["ficha"] = json.loads(f["final_json"]) if f and f["final_json"] else None
    out["provider"] = f["provider"] if f else None
    out["log"] = json.loads(f["log"]) if f and f["log"] else []
    return out


def list_books(status: str = None) -> list:
    with conn() as c:
        q = "SELECT id FROM books"
        args = ()
        if status:
            q += " WHERE status=?"
            args = (status,)
        ids = [r["id"] for r in c.execute(q + " ORDER BY id DESC", args)]
    return [get_book(i) for i in ids]


def photo_path(photo_id: int):
    with conn() as c:
        r = c.execute("SELECT path FROM photos WHERE id=?", (photo_id,)).fetchone()
        return r["path"] if r else None


# ---- fichas ----
def save_ficha(book_id: int, ficha: dict, provider: str, log: list):
    js = json.dumps(ficha, ensure_ascii=False)
    with conn() as c:
        c.execute(
            "INSERT INTO fichas(book_id,ai_json,final_json,provider,log,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(book_id) DO UPDATE SET ai_json=excluded.ai_json, final_json=excluded.final_json, "
            "provider=excluded.provider, log=excluded.log, updated_at=excluded.updated_at",
            (book_id, js, js, provider, json.dumps(log, ensure_ascii=False), now()),
        )


def update_final(book_id: int, final: dict):
    """Guarda la versión editada y registra las correcciones respecto a la IA."""
    with conn() as c:
        row = c.execute("SELECT ai_json FROM fichas WHERE book_id=?", (book_id,)).fetchone()
        if not row:
            return False
        ai = json.loads(row["ai_json"])
        for k, v in final.items():
            if k in ("confianza", "proveedor", "precio_info", "fuentes_datos"):
                continue
            if json.dumps(ai.get(k), ensure_ascii=False) != json.dumps(v, ensure_ascii=False):
                c.execute(
                    "DELETE FROM corrections WHERE book_id=? AND campo=?", (book_id, k)
                )
                c.execute(
                    "INSERT INTO corrections(book_id,campo,valor_ia,valor_final,created_at) VALUES(?,?,?,?,?)",
                    (book_id, k, json.dumps(ai.get(k), ensure_ascii=False), json.dumps(v, ensure_ascii=False), now()),
                )
        c.execute("UPDATE fichas SET final_json=?, updated_at=? WHERE book_id=?", (json.dumps(final, ensure_ascii=False), now(), book_id))
        isbn = final.get("isbn")
        if isbn is not None:
            c.execute("UPDATE books SET isbn=?, updated_at=? WHERE id=?", (isbn, now(), book_id))
    return True


def approved_fichas() -> list:
    with conn() as c:
        rows = c.execute(
            "SELECT b.id, b.isbn, f.final_json FROM books b JOIN fichas f ON f.book_id=b.id WHERE b.status='aprobado' ORDER BY b.id"
        ).fetchall()
    return [{"id": r["id"], "isbn": r["isbn"], "ficha": json.loads(r["final_json"]), "photos": photos(r["id"])} for r in rows]


def training_samples() -> list:
    out = []
    for a in approved_fichas():
        f = a["ficha"]
        text = " ".join([f.get("titulo", ""), f.get("autor", ""), f.get("descripcion", ""), " ".join(f.get("palabras_clave", []))])
        out.append((text, f.get("categoria", "")))
    return out


# ---- costos ----
def upsert_costs(rows: list) -> int:
    with conn() as c:
        for r in rows:
            c.execute(
                "INSERT INTO costs(isbn,costo,precio_lista) VALUES(?,?,?) ON CONFLICT(isbn) DO UPDATE SET costo=excluded.costo, precio_lista=excluded.precio_lista",
                (r["isbn"], r.get("costo"), r.get("precio_lista")),
            )
    return len(rows)


def get_cost(isbn: str):
    with conn() as c:
        r = c.execute("SELECT * FROM costs WHERE isbn=?", (isbn,)).fetchone()
        return dict(r) if r else None


# ---- drive ----
def drive_seen(drive_id: str) -> bool:
    with conn() as c:
        return c.execute("SELECT 1 FROM drive_seen WHERE drive_id=?", (drive_id,)).fetchone() is not None


def mark_drive_seen(drive_id: str, book_id: int):
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO drive_seen(drive_id,book_id) VALUES(?,?)", (drive_id, book_id))
