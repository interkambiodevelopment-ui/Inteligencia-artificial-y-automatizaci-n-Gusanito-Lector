"""Proveedor 1: Gemini (nivel gratuito de Google AI Studio)."""
import base64
import json
import re
import time

import requests

from .. import config
from ..imgutil import prepare_jpeg
from ..quota import ProviderError, QuotaExceeded, model_state, seconds_until_daily_reset
from .prompt import GEMINI_SCHEMA, build_prompt


def _retry_seconds(body_text: str) -> float:
    """Decide cuánto esperar según el mensaje de error de Google."""
    low = body_text.lower()
    if "perday" in low.replace(" ", "").replace("_", "") or "per day" in low or "daily" in low:
        return seconds_until_daily_reset()
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body_text)
    if m:
        return float(m.group(1)) + 2
    return 65  # límite por minuto


class GeminiProvider:
    name = "gemini"

    def available(self) -> bool:
        return bool(config.GEMINI_API_KEY)

    def generate(self, images: list, hints: dict) -> dict:
        parts = [{"text": build_prompt(hints, config.MAX_TITLE)}]
        for img in images[:4]:
            parts.append(
                {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(prepare_jpeg(img)).decode()}}
            )
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json",
                "responseSchema": GEMINI_SCHEMA,
            },
        }
        # Un modelo saturado responde 500/503 ("high demand") o se queda colgado sin responder.
        # En ambos casos se reintenta el principal (solo si fue 503) y luego se prueban los
        # modelos de respaldo antes de pasar al siguiente proveedor de la cadena.
        modelos = [config.GEMINI_MODEL] + [m for m in config.GEMINI_FALLBACK_MODELS if m != config.GEMINI_MODEL]
        estado = model_state()
        avisos, tipos = [], set()
        r, primero, ok = None, True, False
        for modelo in modelos:
            clave = f"gemini:{modelo}"
            if not estado.available(clave):
                tipos.add("pausado")  # sin cuota o saturado hace poco: no se vuelve a llamar
                continue
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
            r = None
            for espera in ((3, 8, None) if primero else (None,)):
                try:
                    r = requests.post(
                        url,
                        headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
                        json=body,
                        # el primero espera GEMINI_TIMEOUT; los respaldos, como mucho 20 s (si se cuelgan, al siguiente)
                        timeout=(10, config.GEMINI_TIMEOUT if primero else min(config.GEMINI_TIMEOUT, 20)),
                    )
                except requests.Timeout:
                    r = None  # colgado: no se reintenta el mismo modelo, se pasa al siguiente
                    break
                except requests.RequestException as e:
                    raise ProviderError(f"Gemini sin conexión: {e}")
                if r.status_code not in (500, 503) or espera is None:
                    break
                time.sleep(espera)
            primero = False

            if r is None or r.status_code in (500, 503):
                motivo = "no respondió a tiempo" if r is None else f"HTTP {r.status_code}"
                estado.block(clave, 300, f"saturado ({motivo})")
                avisos.append(f"Gemini: modelo {modelo} saturado ({motivo}), en pausa 5 min")
                tipos.add("saturado")
                continue
            if r.status_code == 429:
                # la cuota gratuita es POR MODELO (p. ej. 20 consultas/día): se pausa ese modelo y se prueba otro
                espera_cuota = _retry_seconds(r.text)
                estado.block(clave, espera_cuota, "sin cuota")
                avisos.append(f"Gemini: modelo {modelo} sin cuota, en pausa {espera_cuota / 3600:.1f} h")
                tipos.add("cuota")
                continue
            if r.status_code == 404:
                estado.block(clave, 86400, "modelo no disponible")
                avisos.append(f"Gemini: el modelo {modelo} ya no existe; quítalo del .env")
                tipos.add("404")
                continue
            ok = True
            break

        if not ok:
            if tipos and tipos <= {"cuota", "pausado"}:
                # todos sin cuota: se pausa Gemini hasta que el primer modelo vuelva a estar disponible
                espera_min = min((estado.remaining(f"gemini:{m}") for m in modelos), default=65)
                raise QuotaExceeded("Gemini: todos los modelos sin cuota", max(espera_min, 60))
            raise ProviderError(" · ".join(avisos) or "Gemini: ningún modelo disponible", block_seconds=60)
        if modelo != modelos[0]:
            avisos.append(f"Gemini: se usó el modelo de respaldo {modelo}")
        if r.status_code in (401, 403):
            raise ProviderError("Gemini: clave inválida o sin permiso", block_seconds=3600)
        if r.status_code >= 400:
            raise ProviderError(f"Gemini HTTP {r.status_code}: {r.text[:200]}", block_seconds=30 if r.status_code >= 500 else 0)
        try:
            data = r.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            result = json.loads(text)
        except Exception:
            raise ProviderError("Gemini: respuesta vacía o no es JSON (posible bloqueo de contenido)")
        if avisos and isinstance(result, dict):
            result["avisos"] = list(result.get("avisos") or []) + avisos
        return result
