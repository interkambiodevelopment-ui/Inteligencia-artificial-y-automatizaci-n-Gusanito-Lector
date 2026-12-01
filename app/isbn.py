"""Validación y normalización de ISBN."""
import re


def _clean(s: str) -> str:
    return re.sub(r"[^0-9Xx]", "", s or "").upper()


def is_valid_isbn13(s: str) -> bool:
    s = _clean(s)
    if len(s) != 13 or not s.isdigit():
        return False
    total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(s[:12]))
    return (10 - total % 10) % 10 == int(s[12])


def is_valid_isbn10(s: str) -> bool:
    s = _clean(s)
    if len(s) != 10 or not s[:9].isdigit():
        return False
    total = sum((10 - i) * int(c) for i, c in enumerate(s[:9]))
    last = 10 if s[9] == "X" else (int(s[9]) if s[9].isdigit() else -1)
    if last < 0:
        return False
    return (total + last) % 11 == 0


def to_isbn13(s: str):
    """Devuelve el ISBN-13 (solo dígitos) o None si no es válido."""
    s = _clean(s)
    if len(s) == 13 and is_valid_isbn13(s) and s.startswith(("978", "979")):
        return s
    if len(s) == 10 and is_valid_isbn10(s):
        core = "978" + s[:9]
        total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(core))
        return core + str((10 - total % 10) % 10)
    return None


def find_in_text(text: str):
    """Busca un ISBN válido dentro de texto libre (por ejemplo, salida de OCR)."""
    for m in re.finditer(r"(?:97[89][\s\-]?)?(?:\d[\s\-]?){9}[\dXx]", text or ""):
        cand = to_isbn13(m.group(0))
        if cand:
            return cand
    return None
