"""Proveedores compatibles con la API de OpenAI que acepten imágenes (OpenRouter, Groq,
Mistral, GitHub Models, NVIDIA, etc.).

- "openai_compat" usa OPENAI_COMPAT_BASE_URL, OPENAI_COMPAT_API_KEY y OPENAI_COMPAT_MODEL.
- Cualquier otro nombre en GL_PROVIDERS (p. ej. "groq") se configura con variables con ese
  prefijo: GROQ_BASE_URL, GROQ_API_KEY, GROQ_MODEL y, opcionales, GROQ_PRESUPUESTO (s) y
  GROQ_MAX_IMAGENES. Así se añaden proveedores nuevos solo editando el .env.
"""
import base64
import os
import json
import re
import time

import requests

from .. import config
from ..net import post_with_deadline
from ..imgutil import prepare_jpeg
from ..quota import ProviderError, QuotaExceeded, model_state, seconds_until_daily_reset
from .prompt import build_prompt

EXTRA = "\nResponde únicamente con un objeto JSON con las claves: titulo, autor, editorial, anio, idioma, titulo_comercial, descripcion, palabras_clave (lista), categoria, publico_objetivo, campos_dudosos (lista), es_grupo (true/false), titulos_grupo (lista), isbn_impreso."


class OpenAICompatProvider:
    def __init__(self, name: str = "openai_compat"):
        self.name = name
        if name == "openai_compat":
            self.base_url = config.OPENAI_COMPAT_BASE_URL
            self.api_key = config.OPENAI_COMPAT_API_KEY
            self.models_raw = config.OPENAI_COMPAT_MODEL
            self.presupuesto = config.OPENAI_COMPAT_PRESUPUESTO
            self.max_imagenes = 3
            self.timeout = float(os.getenv("OPENAI_COMPAT_TIMEOUT", "25"))
        else:
            pre = name.upper()
            self.base_url = os.getenv(f"{pre}_BASE_URL", "")
            self.api_key = os.getenv(f"{pre}_API_KEY", "")
            self.models_raw = os.getenv(f"{pre}_MODEL", "")
            self.presupuesto = float(os.getenv(f"{pre}_PRESUPUESTO", "30"))
            self.max_imagenes = int(os.getenv(f"{pre}_MAX_IMAGENES", "3"))
            # segundos máximos por modelo antes de pasar al siguiente
            self.timeout = float(os.getenv(f"{pre}_TIMEOUT", "25"))

        # si se pegó la URL completa de ejemplo (".../v1/chat/completions"), se deja solo la base
        self.base_url = re.sub(r"/chat/completions/?$", "", (self.base_url or "").strip()).rstrip("/")

    def available(self) -> bool:
        return bool(self.base_url and self.api_key and self.models_raw)

    def generate(self, images: list, hints: dict) -> dict:
        content = [{"type": "text", "text": build_prompt(hints, config.MAX_TITLE) + EXTRA}]
        for img in images[: self.max_imagenes]:
            b64 = base64.b64encode(prepare_jpeg(img, max_side=1280)).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        # OPENAI_COMPAT_MODEL admite varios modelos separados por coma: si uno está saturado
        # ("rate-limited upstream", 5xx o no responde) se prueba el siguiente.
        modelos = [m.strip() for m in self.models_raw.split(",") if m.strip()]
        avisos, r = [], None
        estado = model_state()
        fin = time.monotonic() + self.presupuesto  # tiempo máximo en total
        seguidos = 0  # modelos saturados seguidos en esta consulta
        for modelo in modelos:
            clave = f"{self.name}:{modelo}"
            if not estado.available(clave):
                continue  # saturado hace poco: no se vuelve a llamar todavía
            restante = fin - time.monotonic()
            if restante < 5:
                avisos.append(f"{self.name}: se agotó el tiempo máximo ({self.presupuesto:g} s)")
                r = None
                break
            body = {
                "model": modelo,
                "messages": [{"role": "user", "content": content}],
                "temperature": 0.3,
                "response_format": {"type": "json_object"},
            }
            try:
                r = self._post(body, min(self.timeout, restante))
                if r.status_code == 400 and ("response_format" in r.text or "json" in r.text.lower()):
                    # algunos modelos no admiten el modo JSON: se repite sin él (el prompt ya pide JSON)
                    body.pop("response_format", None)
                    r = self._post(body, max(5, min(self.timeout, fin - time.monotonic())))
            except requests.Timeout:
                r = None
                estado.block(clave, config.SATURADO_PAUSA_MIN * 60, "no respondió")
                avisos.append(f"{self.name}: modelo {modelo} no respondió, en pausa {config.SATURADO_PAUSA_MIN} min")
                seguidos += 1
                if seguidos >= config.SATURADOS_SEGUIDOS:
                    avisos.append(f"{self.name}: {seguidos} modelos seguidos saturados; paso al siguiente proveedor")
                    break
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
            estado.block(clave, config.SATURADO_PAUSA_MIN * 60, f"saturado (HTTP {r.status_code})")
            avisos.append(f"{self.name}: modelo {modelo} saturado (HTTP {r.status_code}), en pausa {config.SATURADO_PAUSA_MIN} min")
            seguidos += 1
            if seguidos >= config.SATURADOS_SEGUIDOS:
                avisos.append(f"{self.name}: {seguidos} modelos seguidos saturados; paso al siguiente proveedor")
                break
        if r is None or r.status_code >= 500 or (r.status_code == 429 and "upstream" in r.text.lower()):
            raise ProviderError(" · ".join(avisos) or f"{self.name} saturado", block_seconds=30)
        if avisos:
            avisos.append(f"{self.name}: se usó el modelo {modelo}")
        if r.status_code == 402 and "subscription" in r.text.lower():
            # cuenta sin plan activado (p. ej. Mistral pide activar el plan gratuito "Experiment")
            raise ProviderError(f"{self.name}: la cuenta necesita activar un plan (aunque sea el gratuito)", block_seconds=6 * 3600)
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
            msg = r.json()["choices"][0]["message"]
            # los modelos con razonamiento a veces dejan "content" vacío y ponen todo en "reasoning_content"
            text = msg.get("content") or ""
            if "{" not in text:
                razon = msg.get("reasoning_content") or msg.get("reasoning") or ""
                m = re.search(r"\{.*\}", razon, flags=re.S)
                text = m.group(0) if m else text
            m = re.search(r"\{.*\}", text, flags=re.S)  # ignora texto antes/después del JSON
            text = m.group(0) if m else text
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            result = json.loads(text)
        except Exception:
            raise ProviderError(f"{self.name}: respuesta no es JSON válido")
        if avisos and isinstance(result, dict):
            result["avisos"] = list(result.get("avisos") or []) + avisos
        return result

    def _post(self, body: dict, seconds: float):
        return post_with_deadline(
            self.base_url.rstrip("/") + "/chat/completions",
            seconds,  # límite TOTAL por modelo; si no responde, al siguiente
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=body,
        )
