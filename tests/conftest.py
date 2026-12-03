import io
import os
import sys
import tempfile
from pathlib import Path

# Datos de prueba aislados: se define ANTES de importar la app
_tmp = tempfile.mkdtemp(prefix="gl_test_")
os.environ["GL_DATA_DIR"] = _tmp
os.environ["GL_LOOKUP"] = "0"  # sin internet en las pruebas
os.environ["GL_AUTH"] = "0"  # el inicio de sesión se prueba aparte (test_auth.py)
# Sin IA real ni Drive en las pruebas. Se definen VACÍAS (no se borran) porque la app carga
# el archivo .env y este no sobrescribe variables que ya existen: así las claves reales del
# .env nunca se usan aquí (ni se gasta cuota).
for _var in (
    "GEMINI_API_KEY",
    "OPENAI_COMPAT_BASE_URL",
    "OPENAI_COMPAT_API_KEY",
    "OPENAI_COMPAT_MODEL",
    "GL_DRIVE_FOLDER_ID",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GL_ADMIN_USUARIO",
    "GL_ADMIN_PASSWORD",
):
    os.environ[_var] = ""
# solo la cadena básica: proveedores extra del .env (nvidia, groq, github…) no entran en las pruebas
os.environ["GL_PROVIDERS"] = "gemini,openai_compat,local"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from PIL import Image, ImageDraw, ImageFont


def _find_font(bold: bool = False) -> str:
    """Primera fuente TrueType disponible (Linux, Windows o macOS)."""
    candidatos = (
        ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]
        if bold else
        ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf",
         "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"]
    )
    for ruta in candidatos:
        if Path(ruta).exists():
            return ruta
    raise RuntimeError("No se encontró una fuente TrueType para dibujar las portadas de prueba")


FONT_B = _find_font(bold=True)
FONT = _find_font()
ISBN = "9780306406157"  # ISBN-13 con dígito verificador válido


def make_cover() -> bytes:
    img = Image.new("RGB", (900, 1300), "#f1e7d0")
    d = ImageDraw.Draw(img)
    d.text((70, 260), "EL PEQUEÑO", font=ImageFont.truetype(FONT_B, 95), fill="#1a1a1a")
    d.text((70, 400), "EXPLORADOR", font=ImageFont.truetype(FONT_B, 95), fill="#1a1a1a")
    d.text((70, 1080), "Mario Vargas", font=ImageFont.truetype(FONT, 56), fill="#333")
    b = io.BytesIO()
    img.save(b, "JPEG", quality=92)
    return b.getvalue()


def make_back(with_barcode=True) -> bytes:
    import barcode
    from barcode.writer import ImageWriter

    img = Image.new("RGB", (1000, 1400), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 38)
    text = [
        "Una novela de aventuras para toda la familia.",
        "Tomás es un niño curioso que descubre un mapa",
        "escondido en el desván de su abuela. Con la ayuda",
        "de su perro y de su mejor amiga, recorrerá la selva",
        "para encontrar el tesoro de un antiguo explorador.",
        "Un cuento lleno de humor, amistad y valentía.",
    ]
    for i, line in enumerate(text):
        d.text((60, 90 + i * 60), line, font=f, fill="black")
    if with_barcode:
        ean = barcode.get("ean13", ISBN[:12], writer=ImageWriter())
        bio = io.BytesIO()
        ean.write(bio, options={"module_height": 22, "font_size": 10, "quiet_zone": 6})
        bc = Image.open(io.BytesIO(bio.getvalue())).convert("RGB")
        bc.thumbnail((700, 400))
        img.paste(bc, (150, 900))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=92)
    return b.getvalue()


@pytest.fixture(autouse=True, scope="session")
def _sin_claves_reales():
    """Falla de inmediato si alguna clave real del .env llegó a la configuración de pruebas."""
    from app import config

    assert not config.GEMINI_API_KEY and not config.OPENAI_COMPAT_API_KEY, "Las pruebas no deben usar claves reales"
    assert not config.DRIVE_FOLDER_ID and not config.GOOGLE_SA_FILE, "Las pruebas no deben usar Google Drive"


@pytest.fixture(scope="session")
def cover():
    return make_cover()


@pytest.fixture(scope="session")
def back():
    return make_back()
