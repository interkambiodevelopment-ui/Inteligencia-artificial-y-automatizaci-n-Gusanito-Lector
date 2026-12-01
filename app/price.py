"""Precio sugerido para libros NUEVOS.

Regla: si hay precio de lista, se usa; si solo hay costo, costo × (1 + margen);
si no hay dato, no se sugiere nada (nunca se inventa un precio).
"""
import math
from typing import Optional

from . import config, db


def suggest(isbn: Optional[str]) -> dict:
    row = db.get_cost(isbn) if isbn else None
    if not row:
        return {"precio": None, "base": "", "confianza": "sin datos"}
    if row.get("precio_lista"):
        return {"precio": round(float(row["precio_lista"]), 2), "base": "precio de lista", "confianza": "alta"}
    if row.get("costo"):
        p = math.ceil(float(row["costo"]) * (1 + config.MARGIN) * 10) / 10
        return {"precio": round(p, 2), "base": f"costo + {int(config.MARGIN * 100)}%", "confianza": "media"}
    return {"precio": None, "base": "", "confianza": "sin datos"}
