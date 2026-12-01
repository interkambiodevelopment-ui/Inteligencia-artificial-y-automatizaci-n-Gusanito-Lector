"""Pipeline completo: fotos -> ISBN -> metadatos -> proveedor de IA (con fallback) -> ficha."""
import re
from pathlib import Path
from typing import Optional

from . import barcode, config, db, isbn as isbnlib, lookup, price
from .providers import build_chain
from .providers.local import LocalProvider
from .quota import ProviderError, QuotaExceeded, QuotaManager
from .taxonomy import CATEGORIAS, PUBLICOS

quota = QuotaManager()


def run_chain(images, hints, chain=None, qm=None):
    """Prueba los proveedores en orden. Si uno agota su cuota, lo pausa y sigue con el
    siguiente. Devuelve (resultado, nombre_proveedor, bitácora)."""
    chain = chain or build_chain()
    qm = qm or quota
    log = []
    for p in chain:
        if p.name != "local" and not qm.available(p.name):
            log.append(f"{p.name}: en pausa por cuota")
            continue
        try:
            result = p.generate(images, hints)
            log.append(f"{p.name}: OK")
            return result, p.name, log
        except QuotaExceeded as e:
            qm.block(p.name, e.retry_seconds, str(e))
            log.append(f"{p.name}: cuota agotada, pausado {int(e.retry_seconds // 60)} min → paso al siguiente")
        except ProviderError as e:
            if e.block_seconds:
                qm.block(p.name, e.block_seconds, str(e))
            log.append(f"{p.name}: error ({e})")
        except Exception as e:  # nunca romper la cadena
            log.append(f"{p.name}: error inesperado ({type(e).__name__}: {e})")
    # no debería ocurrir (local no falla), pero por seguridad
    return LocalProvider().generate(images, hints), "local", log + ["local: último recurso"]


def _compose_description(body: str, f: dict) -> str:
    lines = [body.strip()] if body and body.strip() else []
    grupo = f.get("titulos_grupo") or []
    pie = ["Libros nuevos." if grupo else "Libro nuevo."]
    if grupo:
        pie.append("Títulos disponibles:\n" + "\n".join(f"• {t}" for t in grupo))
    elif f.get("titulo"):
        pie.append(f"Título: {f['titulo']}.".replace("!.", "!").replace("?.", "?"))
    if f.get("autor"):
        pie.append(f"Autor: {f['autor']}.")
    det = " · ".join(x for x in [f"Editorial: {f['editorial']}" if f.get("editorial") else "", f"Año: {f['anio']}" if f.get("anio") else ""] if x)
    if det:
        pie.append(det + ".")
    if f.get("isbn"):
        pie.append(f"ISBN: {f['isbn']}.")
    if f.get("publico_objetivo"):
        pie.append(f"Ideal para: {f['publico_objetivo']}.")
    pie.append("Escríbenos para más información.")
    lines.append(" ".join(pie[:1]) + "\n" + "\n".join(pie[1:]))
    return "\n\n".join(lines)


def _all_lower(s: str) -> bool:
    letters = [c for c in s or "" if c.isalpha()]
    return len(letters) >= 8 and not any(c.isupper() for c in letters)


def _sentence_case(s: str) -> str:
    """Mayúscula al inicio del texto y después de . ! ? (red de seguridad si la IA devuelve todo en minúsculas)."""
    return re.sub(r"(^|[.!?¡¿]\s+|\n\s*)([a-záéíóúñü])", lambda m: m.group(1) + m.group(2).upper(), s)


TIPO_POR_CATEGORIA = {
    "Narrativa y novela": "Novela",
    "Poesía y teatro": "Libro de poesía y teatro",
    "Infantil": "Cuento",
    "Juvenil": "Novela juvenil",
    "Texto escolar y académico": "Libro escolar",
    "Ciencias y tecnología": "Libro de ciencia y tecnología",
    "Negocios y economía": "Libro de negocios",
    "Autoayuda y desarrollo personal": "Libro de autoayuda",
    "Historia y biografías": "Libro de historia",
    "Arte y cultura": "Libro de arte",
    "Cocina y hogar": "Libro de cocina",
    "Religión y espiritualidad": "Libro de espiritualidad",
    "Idiomas y diccionarios": "Libro para aprender idiomas",
}
PUBLICO_FRASE = {
    "Niños (0-7 años)": "para niños",
    "Niños (8-12 años)": "para niños",
    "Jóvenes (13-17 años)": "para jóvenes",
    "Estudiantes y docentes": "para estudiantes",
}


def search_title(titulo: str, categoria: str, publico: str, idioma: str = "") -> str:
    """Título de búsqueda cuando la IA no lo da: 'Cuento en inglés para niños: PINKALICIOUS'."""
    if not titulo:
        return ""
    partes = [TIPO_POR_CATEGORIA.get(categoria, "Libro")]
    idioma = (idioma or "").strip().lower()
    if idioma and not idioma.startswith(("esp", "spa", "es")):
        partes.append(f"en {idioma}")
    if PUBLICO_FRASE.get(publico):
        partes.append(PUBLICO_FRASE[publico])
    nombre = re.sub(r"\s*:\s*", " - ", titulo.strip()).upper()  # evita "X: Y: Z"
    return f"{' '.join(partes)}: {nombre}"


def fit_title(tc: str, max_len: int, grupo: bool = False) -> str:
    """Recorta el título sin cortar palabras; en grupos termina en 'Y MÁS'."""
    tc = tc.strip()
    if len(tc) <= max_len:
        return tc
    sufijo = " Y MÁS" if grupo else ""
    limite = max_len - len(sufijo)
    corte = tc[:limite]
    if grupo:
        # cortar entre nombres completos: tras la última coma; si no hay, "...: VARIOS TÍTULOS"
        pos_coma, pos_dp = corte.rfind(","), tc.find(":")
        if pos_coma > pos_dp > 0:
            return corte[:pos_coma].rstrip() + sufijo
        if 0 < pos_dp and pos_dp + len(": VARIOS TÍTULOS") <= max_len:
            return tc[:pos_dp].rstrip() + ": VARIOS TÍTULOS"
    pos = corte.rfind(" ")
    if pos > limite * 0.6:
        corte = corte[:pos]
    return corte.rstrip(" ,;:-/\"") + sufijo


def build_ficha(ai: dict, meta: dict, isbn: Optional[str], provider: str) -> dict:
    ai = ai or {}
    meta = meta or {}
    titulos_grupo = [str(t).strip() for t in (ai.get("titulos_grupo") or []) if str(t).strip()]
    es_grupo = bool(ai.get("es_grupo")) and len(titulos_grupo) >= 2
    if es_grupo:
        # Foto con varios libros: un código de barras leído sería de UNO solo de ellos, así que
        # no se usan sus metadatos ni su ISBN/precio para la ficha del grupo.
        meta, isbn = {}, None
    dudosos = set(ai.get("campos_dudosos") or [])
    conf = {}

    def pick(field, ai_key=None, meta_key=None):
        ai_key = ai_key or field
        meta_key = meta_key or field
        if meta.get(meta_key):
            conf[field] = "alta"
            return str(meta[meta_key])
        v = (ai.get(ai_key) or "")
        v = str(v).strip()
        if not v:
            conf[field] = "vacío"
        elif ai_key in dudosos or provider == "local":
            conf[field] = "baja"
        else:
            conf[field] = "media"
        return v

    f = {
        "titulo": pick("titulo"),
        "autor": pick("autor"),
        "editorial": pick("editorial"),
        "anio": pick("anio"),
        "idioma": pick("idioma"),
        "isbn": isbn or "",
    }
    conf["isbn"] = "alta" if isbn else "vacío"
    f["es_grupo"], f["titulos_grupo"] = es_grupo, (titulos_grupo if es_grupo else [])
    if es_grupo:
        # en una ficha de grupo, ISBN/autor/editorial/año no aplican: no se marcan en amarillo
        for k in ("isbn", "autor", "editorial", "anio"):
            if not f[k]:
                conf[k] = "no aplica"

    cat = ai.get("categoria")
    if cat not in CATEGORIAS:
        cat, c_conf = "Otros", "baja"
    else:
        c_conf = "baja" if ("categoria" in dudosos or provider == "local" and cat == "Otros") else "media"
    f["categoria"], conf["categoria"] = cat, c_conf

    pub = ai.get("publico_objetivo")
    if pub not in PUBLICOS:
        pub, p_conf = "", "vacío"  # sin evidencia no se adivina el público
    else:
        p_conf = "baja" if ("publico_objetivo" in dudosos or provider == "local" and cat == "Otros") else "media"
    f["publico_objetivo"], conf["publico_objetivo"] = pub, p_conf

    # Título comercial = frase de búsqueda ("Cuento en inglés para niños de la colección ...: PINKALICIOUS").
    tc = (ai.get("titulo_comercial") or "").strip()
    if _all_lower(tc):
        tc = ""  # todo en minúsculas: se arma de nuevo con el formato de búsqueda
    tc = tc or search_title(f["titulo"], cat, pub, f["idioma"])
    f["titulo_comercial"] = fit_title(tc, config.MAX_TITLE, es_grupo)
    conf["titulo_comercial"] = "vacío" if not tc else ("baja" if "titulo" in dudosos or provider == "local" else "media")

    kws, seen = [], set()
    for k in ai.get("palabras_clave") or []:
        k = str(k).strip()
        if k and k.lower() not in seen:
            seen.add(k.lower())
            kws.append(k)
    f["palabras_clave"] = kws[:12]
    conf["palabras_clave"] = "vacío" if not kws else "media"

    body = (ai.get("descripcion") or "").strip()
    if _all_lower(body):
        body = _sentence_case(body)
    f["descripcion"] = _compose_description(body, f)
    conf["descripcion"] = "vacío" if not body else ("baja" if "descripcion" in dudosos or provider == "local" else "media")

    pr = price.suggest(isbn)
    f["precio"] = pr["precio"]
    f["precio_info"] = pr
    conf["precio"] = pr["confianza"] if pr["precio"] is not None else "vacío"
    f["moneda"] = config.CURRENCY
    f["estado"] = "Nuevo"
    f["proveedor"] = provider
    f["fuentes_datos"] = meta.get("fuentes", [])
    f["confianza"] = conf
    return f


def process_book(book_id: int, chain=None, qm=None):
    db.set_status(book_id, "procesando")
    try:
        images = [Path(p["path"]).read_bytes() for p in db.photos(book_id)]
        if not images:
            raise ValueError("El libro no tiene fotos")
        existing = db.get_book(book_id)
        isbn = (existing or {}).get("isbn") or barcode.read_isbn(images)
        log = []
        if not isbn:
            # último intento: ISBN impreso en el texto (OCR) lo resuelve el proveedor local si hace falta
            log.append("No se pudo leer el código de barras")
        meta = lookup.lookup_isbn(isbn) if isbn else {}
        if isbn:
            log.append(f"ISBN {isbn}" + (f" · metadatos: {', '.join(meta.get('fuentes', []))}" if meta else " · sin metadatos en línea"))
        hints = {"isbn": isbn, "meta": meta}
        ai, used, chain_log = run_chain(images, hints, chain, qm)
        chain_log += list((ai or {}).get("avisos") or [])
        ficha = build_ficha(ai, meta, isbn, used)
        if ficha.get("es_grupo"):
            chain_log.append(
                f"La foto muestra {len(ficha['titulos_grupo'])} libros distintos: se generó una ficha de grupo "
                "(si quieres venderlos por separado, sube una foto por libro)"
            )
        db.save_ficha(book_id, ficha, used, log + chain_log)
        db.set_status(book_id, "revisar", isbn=ficha.get("isbn") or "")
    except Exception as e:
        db.set_status(book_id, "error", error=f"{type(e).__name__}: {e}")
