"""Control de cuota por proveedor.

Cuando un proveedor responde "cuota agotada" se lo pone en pausa hasta que se
reinicie (por minuto: unos segundos; por día: medianoche del Pacífico, que es
cuando Google reinicia el nivel gratuito). El estado se guarda en disco para
sobrevivir a reinicios del servidor.
"""
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config


class QuotaExceeded(Exception):
    def __init__(self, message: str, retry_seconds: float = 60):
        super().__init__(message)
        self.retry_seconds = retry_seconds


class ProviderError(Exception):
    """Fallo no relacionado con cuota (clave inválida, respuesta rota, red)."""

    def __init__(self, message: str, block_seconds: float = 0):
        super().__init__(message)
        self.block_seconds = block_seconds


def seconds_until_daily_reset() -> float:
    try:
        tz = ZoneInfo("America/Los_Angeles")
    except Exception:
        # Windows sin el paquete tzdata: hora del Pacífico aproximada (UTC-8, sin horario de verano)
        tz = timezone(timedelta(hours=-8))
    now = datetime.now(tz)
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=1, second=0, microsecond=0)
    return (nxt - now).total_seconds()


class QuotaManager:
    def __init__(self, path=None):
        self.path = path or config.QUOTA_FILE
        self._lock = threading.Lock()
        self._state: dict = {}
        try:
            self._state = json.loads(open(self.path).read())
        except Exception:
            self._state = {}

    def _save(self):
        try:
            with open(self.path, "w") as f:
                json.dump(self._state, f)
        except Exception:
            pass

    def available(self, name: str) -> bool:
        with self._lock:
            s = self._state.get(name)
            return not s or s["until"] <= time.time()

    def reason(self, name: str) -> str:
        with self._lock:
            return (self._state.get(name) or {}).get("reason", "")

    def remaining(self, name: str) -> float:
        """Segundos que faltan para que termine la pausa (0 si está disponible)."""
        with self._lock:
            s = self._state.get(name)
            return max(0.0, s["until"] - time.time()) if s else 0.0

    def block(self, name: str, seconds: float, reason: str = ""):
        with self._lock:
            self._state[name] = {"until": time.time() + max(seconds, 1), "reason": reason[:200]}
            self._save()

    def clear(self, name: str):
        with self._lock:
            self._state.pop(name, None)
            self._save()

    def status(self) -> dict:
        now = time.time()
        with self._lock:
            return {
                n: {"pausado": s["until"] > now, "hasta": s["until"], "motivo": s.get("reason", "")}
                for n, s in self._state.items()
                if s["until"] > now
            }


# Estado POR MODELO (sin cuota / saturado), separado de la pausa por proveedor de la cadena.
MODEL_STATE_FILE = config.DATA / "model_state.json"
_model_state = None


def model_state() -> "QuotaManager":
    global _model_state
    if _model_state is None:
        _model_state = QuotaManager(MODEL_STATE_FILE)
    return _model_state
