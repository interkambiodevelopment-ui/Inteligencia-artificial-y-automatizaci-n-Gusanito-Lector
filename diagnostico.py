"""Diagnóstico del servidor (cPanel → Setup Python App → «Execute python script»: diagnostico.py).

Mide cuánto tarda en cargar la app, si la base de datos responde o está bloqueada, y simula visitas
a la página sin pasar por el navegador. No modifica nada.
"""
import faulthandler
import io
import os
import sqlite3
import sys
import threading
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GL_COLA_INTERNA", "0")
faulthandler.dump_traceback_later(90, exit=True)  # si algo se cuelga, muestra dónde y termina


def paso(nombre, fn):
    t = time.time()
    try:
        r = fn()
        print(f"[OK]  {nombre}: {time.time() - t:.1f} s {r if r is not None else ''}", flush=True)
        return r
    except Exception as e:
        print(f"[ERR] {nombre}: {time.time() - t:.1f} s -> {type(e).__name__}: {e}", flush=True)
        return None


print("Python", sys.version.split()[0], "| carpeta", os.getcwd(), flush=True)
try:
    import resource
    print("Límite de memoria (RLIMIT_AS):", resource.getrlimit(resource.RLIMIT_AS), flush=True)
except Exception:
    pass

paso("importar bibliotecas pesadas (numpy, sklearn, PIL, zxing)", lambda: [__import__(m) for m in ("numpy", "sklearn", "PIL", "zxingcpp")] and None)
cfg = paso("leer configuración", lambda: __import__("app.config", fromlist=["x"]))
if cfg:
    db_path = str(cfg.DB_PATH)
    print("Base de datos:", db_path, "| existe:", os.path.exists(db_path), flush=True)

    def estados():
        c = sqlite3.connect(db_path, timeout=5)
        r = dict(c.execute("SELECT status, COUNT(*) FROM books GROUP BY status").fetchall())
        c.close()
        return r

    paso("leer la base (libros por estado)", estados)

    def escritura():
        c = sqlite3.connect(db_path, timeout=5)
        c.execute("BEGIN IMMEDIATE")  # falla si otro proceso la tiene bloqueada
        c.rollback()
        c.close()
        return "sin bloqueos"

    paso("comprobar que la base no está bloqueada", escritura)
    for f in ("-wal", "-journal", "-shm"):
        if os.path.exists(db_path + f):
            print(f"  aviso: existe {os.path.basename(db_path)}{f} ({os.path.getsize(db_path + f)} bytes)", flush=True)

wsgi = paso("cargar la app (passenger_wsgi)", lambda: __import__("passenger_wsgi"))


def visita(ruta):
    from wsgiref.util import setup_testing_defaults

    env = {}
    setup_testing_defaults(env)
    env.update(PATH_INFO=ruta, REQUEST_METHOD="GET", **{"wsgi.input": io.BytesIO(b"")})
    out = {}

    def sr(status, headers, exc=None):
        out["status"] = status

    res = {}

    def run():
        res["body"] = b"".join(wsgi.application(env, sr))

    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(30)
    if th.is_alive():
        raise TimeoutError("no respondió en 30 s (se queda colgada)")
    return f"{out.get('status')} ({len(res.get('body', b''))} bytes)"


if wsgi:
    for ruta in ("/login", "/", "/api/books"):
        paso(f"visita {ruta}", lambda r=ruta: visita(r))

print("Hilos activos:", [t.name for t in threading.enumerate()], flush=True)
faulthandler.cancel_dump_traceback_later()
print("Diagnóstico terminado.", flush=True)
os._exit(0)
