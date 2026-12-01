"""Utilidades de imagen: abrir, orientar, reducir."""
import io

from PIL import Image, ImageOps

try:  # fotos HEIC de iPhone, si está instalado pillow-heif
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:  # pragma: no cover
    pass


def open_image(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


def prepare_jpeg(data: bytes, max_side: int = 1600, quality: int = 85) -> bytes:
    """Reduce la imagen para enviarla a una API (ahorra cuota y tiempo)."""
    img = open_image(data)
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality)
    return out.getvalue()
