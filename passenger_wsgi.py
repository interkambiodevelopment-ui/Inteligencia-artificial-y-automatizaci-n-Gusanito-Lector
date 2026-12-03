"""Arranque en cPanel («Setup Python App» / Passenger).

Passenger habla WSGI y la app es ASGI (FastAPI): a2wsgi hace de puente.
En cPanel el hilo de reintentos interno se desactiva: esas tareas las hace el cron
(python -m app.tareas --drive), porque Passenger apaga la app cuando nadie la usa.

Importante: a2wsgi arranca un hilo con su propio bucle de eventos. Passenger puede cargar este
archivo una vez y luego COPIAR el proceso (fork) para atender visitas; los hilos no sobreviven a
esa copia y la visita se quedaría colgada para siempre. Por eso el puente se crea dentro de cada
proceso, en su primera visita.
"""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# En cPanel la salida suele ser ASCII: sin esto, imprimir una tilde o «» tumba el arranque.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
os.environ.setdefault("GL_COLA_INTERNA", "0")

from a2wsgi import ASGIMiddleware  # noqa: E402

from app.main import app as asgi_app  # noqa: E402

_puente, _pid, _lock = None, None, threading.Lock()


def application(environ, start_response):
    global _puente, _pid
    if _puente is None or _pid != os.getpid():
        with _lock:
            if _puente is None or _pid != os.getpid():
                _puente, _pid = ASGIMiddleware(asgi_app), os.getpid()
    return _puente(environ, start_response)
