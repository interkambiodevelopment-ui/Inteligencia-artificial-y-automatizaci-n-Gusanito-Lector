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
# Segundos máximos de espera del modelo principal antes de considerarlo saturado (los respaldos: máx. 15 s)
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "20"))
# Segundos máximos para Gemini en total (sumando todos sus modelos) antes de pasar a OpenRouter
GEMINI_PRESUPUESTO = float(os.getenv("GEMINI_PRESUPUESTO", "45"))
# Minutos que un modelo saturado queda en pausa (los libros siguientes van directo a uno que funciona)
SATURADO_PAUSA_MIN = int(os.getenv("GL_SATURADO_PAUSA_MIN", "15"))
# Si este número de modelos SEGUIDOS de un mismo proveedor están saturados, se deja de probar
# el resto de sus modelos y se pasa al siguiente proveedor (la saturación suele ser general)
SATURADOS_SEGUIDOS = int(os.getenv("GL_SATURADOS_SEGUIDOS", "2"))

# Si ninguna IA responde, el libro queda en espera y se reintenta solo; tras este número
# de intentos se usa el modo local (OCR) como último recurso
MAX_REINTENTOS = int(os.getenv("GL_MAX_REINTENTOS", "8"))

# Proveedor 2 (opcional): cualquier API compatible con OpenAI que acepte imágenes
# (Groq, OpenRouter, etc.). Ejemplo OpenRouter: https://openrouter.ai/api/v1
OPENAI_COMPAT_BASE_URL = os.getenv("OPENAI_COMPAT_BASE_URL", "")
OPENAI_COMPAT_API_KEY = os.getenv("OPENAI_COMPAT_API_KEY", "")
OPENAI_COMPAT_MODEL = os.getenv("OPENAI_COMPAT_MODEL", "")
# Segundos máximos para este proveedor en total (sumando todos sus modelos)
OPENAI_COMPAT_PRESUPUESTO = float(os.getenv("OPENAI_COMPAT_PRESUPUESTO", "40"))

# Reutilizar la ficha de un libro con el mismo ISBN ya procesado (aprobada o de IA): 1 = sí
REUSAR_ISBN = os.getenv("GL_REUSAR_ISBN", "1") == "1"

# Consulta de metadatos por ISBN (Open Library + Google Books)
LOOKUP_ENABLED = os.getenv("GL_LOOKUP", "1") == "1"
LOOKUP_TIMEOUT = float(os.getenv("GL_LOOKUP_TIMEOUT", "6"))

# Precio: costo * (1 + margen) si no hay precio de lista
MARGIN = float(os.getenv("GL_MARGIN", "0.35"))
CURRENCY = os.getenv("GL_CURRENCY", "S/")

# Largo máximo del título comercial (Facebook Marketplace admite hasta 99 caracteres)
MAX_TITLE = min(int(os.getenv("GL_MAX_TITLE", "99")), 99)

# Google Drive (cuenta de servicio con la carpeta compartida)
DRIVE_FOLDER_ID = os.getenv("GL_DRIVE_FOLDER_ID", "")
GOOGLE_SA_FILE = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
if GOOGLE_SA_FILE and not Path(GOOGLE_SA_FILE).is_absolute():  # ruta relativa: desde la carpeta del proyecto
    GOOGLE_SA_FILE = str(BASE / GOOGLE_SA_FILE)
# Al terminar una ficha, mover sus fotos de Drive a la subcarpeta «Con ficha» (1 = sí)
DRIVE_MOVE_DONE = os.getenv("GL_DRIVE_MOVE_DONE", "1") == "1"
DRIVE_DONE_FOLDER = os.getenv("GL_DRIVE_DONE_FOLDER", "Con ficha")
# Días que las fotos movidas quedan en «Con ficha» antes de ir a la papelera de Drive (0 = nunca)
DRIVE_RETENTION_DAYS = int(os.getenv("GL_DRIVE_RETENTION_DAYS", "30"))

# Hilo de fondo para reintentos dentro de la app. En cPanel se desactiva (lo hace el cron: python -m app.tareas)
COLA_INTERNA = os.getenv("GL_COLA_INTERNA", "1") == "1"

# --- Acceso con usuario y contraseña ---
AUTH = os.getenv("GL_AUTH", "1") == "1"  # 0 = sin inicio de sesión (solo para uso local)
SESION_DIAS = int(os.getenv("GL_SESION_DIAS", "30"))  # días que dura la sesión iniciada
COOKIE_SECURE = os.getenv("GL_COOKIE_SECURE", "0") == "1"  # 1 cuando el sitio funciona con https
LOGIN_INTENTOS = int(os.getenv("GL_LOGIN_INTENTOS", "5"))  # fallos seguidos antes de bloquear 15 min
# Primer administrador: se crea al arrancar SOLO si todavía no hay ningún usuario (hosting sin terminal).
ADMIN_USUARIO = os.getenv("GL_ADMIN_USUARIO", "").strip()
ADMIN_PASSWORD = os.getenv("GL_ADMIN_PASSWORD", "")

# --- Espacio de las fotos en data/uploads ---
FOTO_MAX_LADO = int(os.getenv("GL_FOTO_MAX_LADO", "2000"))  # px del lado mayor al guardar; 0 = guardar la original
FOTO_CALIDAD = int(os.getenv("GL_FOTO_CALIDAD", "85"))  # calidad JPEG al comprimir
FOTOS_RETENCION_DIAS = int(os.getenv("GL_FOTOS_RETENCION_DIAS", "30"))  # días aprobado antes de dejar solo la miniatura; 0 = nunca
MINIATURA_LADO = int(os.getenv("GL_MINIATURA_LADO", "400"))

UPLOADS.mkdir(parents=True, exist_ok=True)
