"""Metadatos por ISBN desde Open Library y Google Books (gratuitos, sin clave).

Si no hay internet o la fuente no conoce el libro, devuelve {} y el resto del
pipeline sigue funcionando.
"""
import re

import requests

from . import config

HEADERS = {"User-Agent": "GusanitoLector/0.1 (ficha-comercial)"}


def _open_library(isbn: str) -> dict:
    r = requests.get(
        "https://openlibrary.org/api/books",
        params={"bibkeys": f"ISBN:{isbn}", "format": "json", "jscmd": "data"},
        headers=HEADERS,
        timeout=config.LOOKUP_TIMEOUT,
    )
    r.raise_for_status()
    d = r.json().get(f"ISBN:{isbn}")
    if not d:
        return {}
    notes = d.get("notes")
    if isinstance(notes, dict):
        notes = notes.get("value")
    return {
        "titulo": " ".join(x for x in [d.get("title"), d.get("subtitle")] if x),
        "autor": ", ".join(a.get("name", "") for a in d.get("authors", []) if a.get("name")),
        "editorial": ", ".join(p.get("name", "") for p in d.get("publishers", []) if p.get("name")),
        "anio": (re.search(r"\d{4}", d.get("publish_date", "") or "") or [""])[0] if d.get("publish_date") else "",
        "paginas": d.get("number_of_pages") or "",
        "temas": [s.get("name") for s in d.get("subjects", [])[:8] if s.get("name")],
        "sinopsis": notes if isinstance(notes, str) else "",
    }


def _google_books(isbn: str) -> dict:
    r = requests.get(
        "https://www.googleapis.com/books/v1/volumes",
        params={"q": f"isbn:{isbn}", "maxResults": 1},
        headers=HEADERS,
        timeout=config.LOOKUP_TIMEOUT,
    )
    r.raise_for_status()
    items = r.json().get("items") or []
    if not items:
        return {}
    v = items[0].get("volumeInfo", {})
    return {
        "titulo": " ".join(x for x in [v.get("title"), v.get("subtitle")] if x),
        "autor": ", ".join(v.get("authors", [])),
        "editorial": v.get("publisher", ""),
        "anio": (re.search(r"\d{4}", v.get("publishedDate", "") or "") or [""])[0] if v.get("publishedDate") else "",
        "paginas": v.get("pageCount") or "",
        "temas": v.get("categories", [])[:8],
        "sinopsis": v.get("description", ""),
        "idioma": v.get("language", ""),
    }


def lookup_isbn(isbn: str) -> dict:
    """Combina ambas fuentes. Open Library tiene prioridad en título/autor; Google
    Books suele traer mejor la sinopsis."""
    if not config.LOOKUP_ENABLED or not isbn:
        return {}
    merged: dict = {}
    fuentes = []
    for name, fn in (("Open Library", _open_library), ("Google Books", _google_books)):
        try:
            d = fn(isbn)
        except Exception:
            continue
        if not d:
            continue
        fuentes.append(name)
        for k, v in d.items():
            if v and not merged.get(k):
                merged[k] = v
        # la sinopsis más larga gana
        if len(d.get("sinopsis", "") or "") > len(merged.get("sinopsis", "") or ""):
            merged["sinopsis"] = d["sinopsis"]
    if merged:
        merged["fuentes"] = fuentes
    return merged
