"""Tareas de fondo, para ejecutar con cron en hostings como cPanel (donde la app se apaga sola
cuando nadie la usa y no puede tener un hilo de fondo permanente).

    python -m app.tareas            reintentos pendientes + limpieza diaria de fotos
    python -m app.tareas --drive    además sincroniza Google Drive y genera las fichas nuevas

Ejemplo de cron cada 5 minutos (cPanel → Cron Jobs):
    */5 * * * * cd /home/USUARIO/gusanito && /home/USUARIO/virtualenv/gusanito/3.11/bin/python -m app.tareas --drive

Si una ejecución anterior sigue trabajando, la nueva termina sin hacer nada (archivo de bloqueo).
"""
import argparse
import os
import sys
import time

from . import config, db, drive, fotos, pipeline

ATASCADO_SEG = 10 * 60  # un libro «procesando» más de 10 min se considera interrumpido


def ejecutar_pendientes(atascados_desde: float = ATASCADO_SEG) -> int:
    """Procesa los libros en espera cuyo reintento ya toca y los que quedaron interrumpidos.
    Cada libro se «toma» de forma atómica: si otro proceso ya lo está trabajando, se salta."""
    n = 0
    for book_id in db.stuck_processing():
        if db.tomar_libro(book_id, ("procesando", "nuevo"), viejo_seg=atascados_desde):
            pipeline.process_book(book_id)
            n += 1
    for book_id in db.due_retries(time.time()):
        if db.tomar_libro(book_id, ("esperando",)):
            pipeline.process_book(book_id)
            n += 1
    fotos.limpiar_si_toca()
    return n


def sincronizar_drive() -> int:
    """Trae las fotos nuevas de Drive y genera sus fichas en este mismo proceso."""
    if not drive.configured():
        return 0
    nuevos = drive.sync()
    try:
        drive.cleanup_if_due()
    except Exception:
        pass
    for book_id in nuevos:
        if db.tomar_libro(book_id, ("nuevo",)):
            pipeline.process_book(book_id)
    return len(nuevos)


class _Bloqueo:
    """Evita que dos ejecuciones del cron trabajen a la vez."""

    def __init__(self, ruta):
        self.ruta, self.f = ruta, None

    def __enter__(self):
        self.f = open(self.ruta, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            return False
        return True

    def __exit__(self, *exc):
        if self.f and not self.f.closed:
            self.f.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.tareas", description="Tareas de fondo de Gusanito Lector")
    ap.add_argument("--drive", action="store_true", help="sincronizar Google Drive y generar las fichas nuevas")
    a = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):  # el cron suele tener salida ASCII: que una tilde no lo tumbe
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    db.init()
    with _Bloqueo(config.DATA / "tareas.lock") as ok:
        if not ok:
            return 0  # otra ejecución sigue trabajando
        nuevos = 0
        if a.drive:
            try:
                nuevos = sincronizar_drive()
            except Exception as e:
                print(f"Drive: {e}", file=sys.stderr)
        n = ejecutar_pendientes()
        if nuevos or n:
            print(f"{time.strftime('%Y-%m-%d %H:%M')} · Drive: {nuevos} libro(s) nuevo(s) · reintentos: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
