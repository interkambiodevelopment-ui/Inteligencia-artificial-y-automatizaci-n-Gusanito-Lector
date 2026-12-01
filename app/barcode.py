"""Lectura del código de barras (ISBN) de las fotos, sin IA."""
from typing import Iterable, Optional

import zxingcpp
from PIL import ImageOps

from . import isbn as isbnlib
from .imgutil import open_image


def _variants(img):
    yield img
    gray = ImageOps.autocontrast(ImageOps.grayscale(img))
    yield gray
    w, h = gray.size
    if max(w, h) > 1800:
        s = 1800 / max(w, h)
        yield gray.resize((int(w * s), int(h * s)))
    if max(w, h) < 1200:
        yield gray.resize((w * 2, h * 2))


def read_isbn(images: Iterable[bytes]) -> Optional[str]:
    """Devuelve el primer ISBN-13 válido encontrado en cualquiera de las fotos."""
    for data in images:
        try:
            img = open_image(data)
        except Exception:
            continue
        for v in _variants(img):
            try:
                results = zxingcpp.read_barcodes(v)
            except Exception:
                continue
            for r in results:
                found = isbnlib.to_isbn13(r.text)
                if found:
                    return found
    return None
