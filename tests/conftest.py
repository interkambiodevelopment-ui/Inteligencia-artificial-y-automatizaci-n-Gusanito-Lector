import io
import os
import sys
import tempfile
from pathlib import Path

# Datos de prueba aislados: se define ANTES de importar la app
_tmp = tempfile.mkdtemp(prefix="gl_test_")
os.environ["GL_DATA_DIR"] = _tmp
os.environ["GL_LOOKUP"] = "0"  # sin internet en las pruebas
os.environ.pop("GEMINI_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from PIL import Image, ImageDraw, ImageFont

FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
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


@pytest.fixture(scope="session")
def cover():
    return make_cover()


@pytest.fixture(scope="session")
def back():
    return make_back()
