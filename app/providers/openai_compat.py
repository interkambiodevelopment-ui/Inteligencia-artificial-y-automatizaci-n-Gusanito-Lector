"""Proveedor 2 (opcional): cualquier API compatible con OpenAI que acepte imágenes
(Groq, OpenRouter, etc.). Se activa si están definidas OPENAI_COMPAT_BASE_URL,
OPENAI_COMPAT_API_KEY y OPENAI_COMPAT_MODEL."""
import base64
import json
import re

import requests

from .. import config
from ..imgutil import prepare_jpeg
from ..quota import ProviderError, QuotaExceeded, model_state, seconds_until_daily_reset
from .prompt import build_prompt

EXTRA = "\nResponde únicamente con un objeto JSON con las claves: titulo, autor, editorial, anio, idioma, titulo_comercial, descripcion, palabras_clave (lista), categoria, publico_objetivo, campos_dudosos (lista), es_grupo (true/false), titulos_grupo (lista)."


class OpenAICompatProvider:
    name = "openai_compat"

    def available(self) -> bool:
        return bool(config.OPENAI_COMPAT_BASE_URL and config.OPENAI_COMPAT_API_KEY and config.OPENAI_COMPAT_MODEL)

    def generate(self, images: list, hints: dict) -> dict:
        content = [{"type": "text", "text": build_prompt(hints, config.MAX_TITLE) + EXTRA}]
        for img in images[:3]:
            b64 = base64.b64encode(prepare_jpeg(img, max_side=1280)).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        # OPENAI_COMPAT_MODEL admite varios modelos separados por coma: si uno está saturado
        # ("rate-limited upstream", 5xx o no responde) se prueba el siguiente.
        modelos = [m.strip() for m in config.OPENAI_COMPAT_MODEL.split(",") if m.strip()]
        avisos, r = [], None
        estado = model_state()
        for modelo in modelos:
            clave = f"{self.name}:{modelo}"
            if not estado.available(clave):
                continue  # saturado hace poco: no se vuelve a llamar todavía
            body = {
                "model": modelo,
                "messages": [{"role": "user", "content": content}],
                "temperature": 0.3,
                "response_format": {"type": "json_object"},
            }
            try:
                r = requests.post(
                    config.OPENAI_COMPAT_BASE_URL.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {config.OPENAI_COMPAT_API_KEY}"},
                    json=body,
                    timeout=(10, 60),
                )
            except requests.Timeout:
                r = None
                estado.block(clave, 300, "no respondió")
                avisos.append(f"{self.name}: modelo {modelo} no respondió, en pausa 5 min")
                continue
            except requests.RequestException as e:
                raise ProviderError(f"{self.name} sin conexión: {e}")
            if r.status_code == 404:
                estado.block(clave, 86400, "modelo no disponible")
                avisos.append(f"{self.name}: el modelo {modelo} ya no existe; quítalo del .env")
                r = None
                continue
            saturado = r.status_code >= 500 or (r.status_code == 429 and "upstream" in r.text.lower())
            if not saturado:
                break
            estado.block(clave, 300, f"saturado (HTTP {r.status_code})")
            avisos.append(f"{self.name}: modelo {modelo} saturado (HTTP {r.status_code}), en pausa 5 min")
        if r is None or r.status_code >= 500 or (r.status_code == 429 and "upstream" in r.text.lower()):
            raise ProviderError(" · ".join(avisos) or f"{self.name} saturado", block_seconds=30)
        if avisos:
            avisos.append(f"{self.name}: se usó el modelo {modelo}")
        if r.status_code == 429 or (r.status_code == 402):
            low = r.text.lower()
            if "per day" in low or "daily" in low or "perday" in low or r.status_code == 402:
                wait = seconds_until_daily_reset()
            else:
                try:
                    wait = float(r.headers.get("retry-after", 65))
                except ValueError:
                    wait = 65
            raise QuotaExceeded(f"{self.name}: cuota agotada", wait)
        if r.status_code in (401, 403):
            raise ProviderError(f"{self.name}: clave inválida o sin permiso", block_seconds=3600)
        if r.status_code >= 400:
            raise ProviderError(f"{self.name} HTTP {r.status_code}: {r.text[:200]}", block_seconds=30 if r.status_code >= 500 else 0)
        try:
            text = r.json()["choices"][0]["message"]["content"]
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            result = json.loads(text)
        except Exception:
            raise ProviderError(f"{self.name}: respuesta no es JSON válido")
        if avisos and isinstance(result, dict):
            result["avisos"] = list(result.get("avisos") or []) + avisos
        return result
