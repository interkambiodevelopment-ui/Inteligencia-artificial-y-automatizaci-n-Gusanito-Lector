"""Base de datos SQLite (un solo archivo, sin servidor)."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS books(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  isbn TEXT, status TEXT NOT NULL DEFAULT 'nuevo', error TEXT,
  source TEXT DEFAULT 'web', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL,
  path TEXT NOT NULL, position INTEGER DEFAULT 0, drive_id TEXT, reducida INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS fichas(
  book_id INTEGER PRIMARY KEY, ai_json TEXT, final_json TEXT,
  provider TEXT, log TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS costs(isbn TEXT PRIMARY KEY, costo REAL, precio_lista REAL);
CREATE TABLE IF NOT EXISTS corrections(
  id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER, campo TEXT,
  valor_ia TEXT, valor_final TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS drive_seen(
  drive_id TEXT PRIMARY KEY, book_id INTEGER, moved_at TEXT, trashed_at TEXT);
CREATE TABLE IF NOT EXISTS drive_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS usuarios(
  id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT UNIQUE NOT NULL, hash TEXT NOT NULL, creado TEXT);
CREATE TABLE IF NOT EXISTS sesiones(token_hash TEXT PRIMARY KEY, usuario TEXT NOT NULL, expira REAL NOT NULL);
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
        # columnas añadidas después (bases de datos ya existentes)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(books)")}
        if "attempts" not in cols:
            c.execute("ALTER TABLE books ADD COLUMN attempts INTEGER DEFAULT 0")
        if "retry_at" not in cols:
            c.execute("ALTER TABLE books ADD COLUMN retry_at REAL")
        if "approved_at" not in cols:  # cuándo se aprobó (para la limpieza de fotos)
            c.execute("ALTER TABLE books ADD COLUMN approved_at TEXT")
        cols = {r["name"] for r in c.execute("PRAGMA table_info(usuarios)")}
        if "admin" not in cols:  # 1 = puede administrar usuarios desde la web
            c.execute("ALTER TABLE usuarios ADD COLUMN admin INTEGER DEFAULT 0")
            c.execute("UPDATE usuarios SET admin=1 WHERE id=(SELECT MIN(id) FROM usuarios)")  # el más antiguo
        if "ultimo_acceso" not in cols:
            c.execute("ALTER TABLE usuarios ADD COLUMN ultimo_acceso TEXT")
        cols = {r["name"] for r in c.execute("PRAGMA table_info(photos)")}
        if "reducida" not in cols:  # 1 = la foto ya se reemplazó por una miniatura
            c.execute("ALTER TABLE photos ADD COLUMN reducida INTEGER DEFAULT 0")
        cols = {r["name"] for r in c.execute("PRAGMA table_info(drive_seen)")}
        if "moved_at" not in cols:  # cuándo se movió la foto a «Con ficha»
            c.execute("ALTER TABLE drive_seen ADD COLUMN moved_at TEXT")
        if "trashed_at" not in cols:  # cuándo se mandó a la papelera de Drive
            c.execute("ALTER TABLE drive_seen ADD COLUMN trashed_at TEXT")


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
        if status == "aprobado":
            c.execute("UPDATE books SET approved_at=? WHERE id=?", (now(), book_id))
        else:
            c.execute("UPDATE books SET approved_at=NULL WHERE id=?", (book_id,))


def set_isbn(book_id: int, isbn: str):
    with conn() as c:
        c.execute("UPDATE books SET isbn=? WHERE id=?", (isbn, book_id))


def schedule_retry(book_id: int, retry_at: float, attempts: int, message: str):
    """Deja el libro 'esperando' a que alguna IA esté disponible; se reintenta solo a la hora indicada."""
    with conn() as c:
        c.execute(
            "UPDATE books SET status='esperando', error=?, attempts=?, retry_at=?, updated_at=? WHERE id=?",
            (message, attempts, retry_at, now(), book_id),
        )


def reset_attempts(book_id: int):
    with conn() as c:
        c.execute("UPDATE books SET attempts=0, retry_at=NULL WHERE id=?", (book_id,))


def due_retries(ts: float) -> list:
    """Libros en espera cuyo reintento ya toca."""
    with conn() as c:
        return [r["id"] for r in c.execute(
            "SELECT id FROM books WHERE status='esperando' AND (retry_at IS NULL OR retry_at<=?) ORDER BY id", (ts,)
        )]


def stuck_processing() -> list:
    """Libros que quedaron 'procesando'/'nuevo' (p. ej. si el servidor se reinició a mitad)."""
    with conn() as c:
        return [r["id"] for r in c.execute("SELECT id FROM books WHERE status IN ('procesando','nuevo') ORDER BY id")]


def tomar_libro(book_id: int, estados: tuple, viejo_seg: float = None) -> bool:
    """Marca el libro como «procesando» solo si sigue en uno de `estados` (y, con viejo_seg, si lleva
    más de ese tiempo sin cambios). Es atómico: si dos procesos lo intentan a la vez, solo uno lo consigue."""
    q = f"UPDATE books SET status='procesando', updated_at=? WHERE id=? AND status IN ({','.join('?' * len(estados))})"
    args = [now(), book_id, *estados]
    if viejo_seg is not None:
        q += " AND updated_at<?"
        args.append((datetime.now(timezone.utc) - timedelta(seconds=viejo_seg)).isoformat(timespec="seconds"))
    with conn() as c:
        return c.execute(q, args).rowcount == 1


def get_book(book_id: int):
    with conn() as c:
        b = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not b:
            return None
        f = c.execute("SELECT * FROM fichas WHERE book_id=?", (book_id,)).fetchone()
    out = dict(b)
    fotos = photos(book_id)
    out["photos"] = [p["id"] for p in fotos]
    out["fotos_reducidas"] = any(p.get("reducida") for p in fotos)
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


def fotos_para_reducir(cutoff: str) -> list:
    """Fotos de libros aprobados antes de `cutoff` que todavía están en tamaño completo."""
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT p.id, p.path FROM photos p JOIN books b ON b.id=p.book_id "
            "WHERE b.status='aprobado' AND COALESCE(b.approved_at, b.updated_at)<? AND COALESCE(p.reducida,0)=0 "
            "ORDER BY p.id",
            (cutoff,),
        )]


def marcar_reducida(photo_id: int, path: str):
    with conn() as c:
        c.execute("UPDATE photos SET reducida=1, path=? WHERE id=?", (path, photo_id))


def photo_path(photo_id: int):
    with conn() as c:
        r = c.execute("SELECT path FROM photos WHERE id=?", (photo_id,)).fetchone()
        return r["path"] if r else None


# ---- fichas ----
def append_log(book_id: int, line: str):
    """Agrega una línea a la bitácora de la ficha."""
    with conn() as c:
        row = c.execute("SELECT log FROM fichas WHERE book_id=?", (book_id,)).fetchone()
        if not row:
            return
        log = json.loads(row["log"]) if row["log"] else []
        log.append(line)
        c.execute("UPDATE fichas SET log=? WHERE book_id=?", (json.dumps(log, ensure_ascii=False), book_id))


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


def ficha_por_isbn(isbn: str, exclude_id: int):
    """Mejor ficha ya existente para ese ISBN: primero una APROBADA por el librero; si no hay,
    la más reciente generada por una IA externa (nunca una del modo local ni de grupo)."""
    if not isbn:
        return None
    with conn() as c:
        rows = c.execute(
            "SELECT b.id, b.status, f.provider, f.final_json FROM books b JOIN fichas f ON f.book_id=b.id "
            "WHERE b.isbn=? AND b.id<>? AND f.final_json IS NOT NULL "
            "ORDER BY (b.status='aprobado') DESC, f.updated_at DESC",
            (isbn, exclude_id),
        ).fetchall()
    for r in rows:
        ficha = json.loads(r["final_json"])
        if ficha.get("es_grupo"):
            continue
        if r["status"] == "aprobado" or r["provider"] not in ("local", "reutilizada", None):
            return {"book_id": r["id"], "status": r["status"], "provider": r["provider"], "ficha": ficha}
    return None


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


def drive_pending_move(book_id: int) -> list:
    """Ids de Drive de las fotos del libro que todavía no se movieron a «Con ficha»."""
    with conn() as c:
        return [r["drive_id"] for r in c.execute(
            "SELECT p.drive_id FROM photos p LEFT JOIN drive_seen d ON d.drive_id=p.drive_id "
            "WHERE p.book_id=? AND p.drive_id IS NOT NULL AND d.moved_at IS NULL "
            "GROUP BY p.drive_id ORDER BY MIN(p.position), MIN(p.id)",  # un PDF da varias fotos con el mismo id
            (book_id,),
        )]


def mark_drive_moved(drive_id: str, book_id: int, when: str = None):
    with conn() as c:
        c.execute(
            "INSERT INTO drive_seen(drive_id,book_id,moved_at) VALUES(?,?,?) "
            "ON CONFLICT(drive_id) DO UPDATE SET moved_at=excluded.moved_at",
            (drive_id, book_id, when or now()),
        )


def drive_due_cleanup(cutoff: str) -> list:
    """Fotos que el sistema movió a «Con ficha» antes de `cutoff` y que aún no están en la papelera."""
    with conn() as c:
        return [r["drive_id"] for r in c.execute(
            "SELECT drive_id FROM drive_seen WHERE moved_at IS NOT NULL AND moved_at<? AND trashed_at IS NULL ORDER BY moved_at",
            (cutoff,),
        )]


def mark_drive_trashed(drive_id: str):
    with conn() as c:
        c.execute("UPDATE drive_seen SET trashed_at=? WHERE drive_id=?", (now(), drive_id))


def meta_get(key: str):
    with conn() as c:
        r = c.execute("SELECT value FROM drive_meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None


def meta_set(key: str, value):
    with conn() as c:
        if value is None:
            c.execute("DELETE FROM drive_meta WHERE key=?", (key,))
        else:
            c.execute(
                "INSERT INTO drive_meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )
