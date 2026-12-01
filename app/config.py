"""Configuración central. Todo se controla con variables de entorno."""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

# Carga las claves desde el archivo .env de la raíz del proyecto (si existe).
# Las variables ya definidas en el sistema tienen prioridad sobre el .env.
try:
    from dotenv import load_dotenv
    load_dotenv(BASE / ".env")
except ImportError:
    pass
DATA = Path(os.getenv("GL_DATA_DIR", BASE / "data"))
UPLOADS = DATA / "uploads"
DB_PATH = DATA / "gusanito.db"
QUOTA_FILE = DATA / "quota_state.json"
CLASSIFIER_FILE = DATA / "classifier.joblib"

# Orden de la cadena de proveedores. Se usa el primero disponible; si su cuota
# se agota pasa al siguiente. "local" (OCR + plantillas + clasificador) siempre
# queda al final como red de seguridad.
PROVIDER_ORDER = [p.strip() for p in os.getenv("GL_PROVIDERS", "gemini,openai_compat,local").split(",") if p.strip()]

# Proveedor 1: Gemini (nivel gratuito de Google AI Studio)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
# Modelos de respaldo (separados por coma): se usan si el principal está saturado o sin cuota.
# La cuota gratuita es POR MODELO, así que cada respaldo suma sus propias consultas diarias.
GEMINI_FALLBACK_MODELS = [m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.6-flash,gemini-3.5-flash,gemini-3-flash-preview,gemini-flash-lite-latest,gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",") if m.strip()]
# Segundos máximos de espera por modelo antes de considerarlo saturado y probar el siguiente
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "40"))

# Proveedor 2 (opcional): cualquier API compatible con OpenAI que acepte imágenes
# (Groq, OpenRouter, etc.). Ejemplo OpenRouter: https://openrouter.ai/api/v1
OPENAI_COMPAT_BASE_URL = os.getenv("OPENAI_COMPAT_BASE_URL", "")
OPENAI_COMPAT_API_KEY = os.getenv("OPENAI_COMPAT_API_KEY", "")
OPENAI_COMPAT_MODEL = os.getenv("OPENAI_COMPAT_MODEL", "")

# Consulta de metadatos por ISBN (Open Library + Google Books)
LOOKUP_ENABLED = os.getenv("GL_LOOKUP", "1") == "1"
LOOKUP_TIMEOUT = float(os.getenv("GL_LOOKUP_TIMEOUT", "6"))

# Precio: costo * (1 + margen) si no hay precio de lista
MARGIN = float(os.getenv("GL_MARGIN", "0.35"))
CURRENCY = os.getenv("GL_CURRENCY", "S/")

# Largo máximo del título comercial
MAX_TITLE = int(os.getenv("GL_MAX_TITLE", "100"))

# Google Drive (cuenta de servicio con la carpeta compartida)
DRIVE_FOLDER_ID = os.getenv("GL_DRIVE_FOLDER_ID", "")
GOOGLE_SA_FILE = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")

UPLOADS.mkdir(parents=True, exist_ok=True)
