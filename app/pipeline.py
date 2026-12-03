"""Pipeline completo: fotos -> ISBN -> metadatos -> proveedor de IA (con fallback) -> ficha."""
import re
import time
from pathlib import Path
from typing import Optional

from . import barcode, config, db, drive, isbn as isbnlib, lookup, price
from .providers import build_chain
from .providers.local import LocalProvider
from .quota import ProviderError, QuotaExceeded, QuotaManager
from .taxonomy import CATEGORIAS, PUBLICOS

quota = QuotaManager()


class AllProvidersBusy(Exception):
    """Ninguna IA externa respondió (saturadas o sin cuota) y no se permite usar el modo local."""

    def __init__(self, retry_in: float, log: list):
        super().__init__("Todas las IAs están saturadas o sin cuota")
        self.retry_in = retry_in
        self.log = log


def run_chain(images, hints, chain=None, qm=None, allow_local=True):
    """Prueba los proveedores en orden. Si uno agota su cuota, lo pausa y sigue con el
    siguiente. Devuelve (resultado, nombre_proveedor, bitácora).
    Con allow_local=False, si ninguna IA externa responde se lanza AllProvidersBusy
    (el libro queda en espera y se reintenta) en vez de usar el modo local."""
    chain = chain or build_chain()
    qm = qm or quota
    log = []
    externos = [p for p in chain if p.name != "local"]
    for p in chain:
        if p.name == "local" and not allow_local and externos:
            pausas = [qm.remaining(e.name) for e in externos if qm.remaining(e.name) > 0]
            raise AllProvidersBusy(min(pausas) if pausas else 0, log)
        if p.name != "local" and not qm.available(p.name):
            log.append(f"{p.name}: en pausa (saturado o sin cuota)")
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


def retry_delay(pausa_proveedores: float, attempts: int) -> float:
    """Cuándo reintentar: cuando termine la pausa más corta, con espera creciente (1, 2, 4… min), máx. 15 min."""
    espera = min(60 * (2 ** max(attempts - 1, 0)), 900)
    return max(60.0, min(max(pausa_proveedores, espera), 900.0))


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


def _mover_fotos_drive(book_id: int):
    """Si la ficha quedó lista y el libro vino de Drive, mueve sus fotos a «Con ficha».
    Un fallo aquí nunca afecta a la ficha: solo deja una línea en la bitácora."""
    try:
        b = db.get_book(book_id)
        if not b or b.get("source") != "drive" or b.get("status") != "revisar":
            return
        if not (config.DRIVE_MOVE_DONE and drive.configured()):
            return
        linea = drive.move_book_photos(book_id)
    except Exception as e:
        linea = f"Drive: no se pudieron mover las fotos ({e})"
    if linea:
        db.append_log(book_id, linea)


def process_book(book_id: int, chain=None, qm=None, reuse: bool = True):
    db.set_status(book_id, "procesando")
    t0 = time.time()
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
        # Reutilizar: si ese ISBN ya tiene una ficha buena, se copia al instante (sin IA ni cuota).
        if reuse and isbn and config.REUSAR_ISBN:
            previa = db.ficha_por_isbn(isbn, book_id)
            if previa:
                ficha = dict(previa["ficha"])
                ficha["isbn"] = isbn
                # fichas antiguas pudieron guardarse con un título más largo que el límite actual
                ficha["titulo_comercial"] = fit_title(ficha.get("titulo_comercial") or "", config.MAX_TITLE, bool(ficha.get("es_grupo")))
                pr = price.suggest(isbn)  # el precio se recalcula por si cambiaron los costos
                ficha["precio"], ficha["precio_info"] = pr["precio"], pr
                ficha.setdefault("confianza", {})["precio"] = pr["confianza"] if pr["precio"] is not None else "vacío"
                ficha["proveedor"] = "reutilizada"
                ficha["reutilizada_de"] = previa["book_id"]
                origen = "aprobada" if previa["status"] == "aprobado" else f"generada por {previa['provider']}, sin aprobar"
                log += [
                    f"ISBN {isbn} ya procesado: ficha reutilizada del libro #{previa['book_id']} ({origen})",
                    "Pulsa «Reprocesar» si prefieres generar una ficha nueva con IA",
                    f"Tiempo: {time.time() - t0:.0f} s en total (sin IA)",
                ]
                db.save_ficha(book_id, ficha, "reutilizada", log)
                db.reset_attempts(book_id)
                db.set_status(book_id, "revisar", isbn=isbn)
                _mover_fotos_drive(book_id)
                return
        meta = lookup.lookup_isbn(isbn) if isbn else {}
        if isbn:
            log.append(f"ISBN {isbn}" + (f" · metadatos: {', '.join(meta.get('fuentes', []))}" if meta else " · sin metadatos en línea"))
        hints = {"isbn": isbn, "meta": meta}
        t_ia = time.time()
        attempts = int((existing or {}).get("attempts") or 0)
        # El modo local solo se usa como último recurso, tras GL_MAX_REINTENTOS intentos fallidos
        allow_local = attempts >= config.MAX_REINTENTOS
        try:
            ai, used, chain_log = run_chain(images, hints, chain, qm, allow_local=allow_local)
        except AllProvidersBusy as busy:
            attempts += 1
            espera = retry_delay(busy.retry_in, attempts)
            hora = time.strftime("%H:%M", time.localtime(time.time() + espera))
            ultimo = attempts >= config.MAX_REINTENTOS
            db.schedule_retry(
                book_id, time.time() + espera, attempts,
                f"Las IAs están saturadas o sin cuota. Reintento automático a las {hora} "
                f"(intento {attempts} de {config.MAX_REINTENTOS}"
                + (", el siguiente usará el modo local)" if ultimo else ")"),
            )
            return
        if allow_local and used == "local" and attempts:
            chain_log.append(f"Tras {attempts} intentos sin IA disponible se usó el modo local (revisa la ficha con cuidado)")
        db.reset_attempts(book_id)
        chain_log += list((ai or {}).get("avisos") or [])
        if not isbn and (ai or {}).get("isbn_impreso"):
            # el código de barras no se pudo leer (foto movida, reflejos): la IA leyó el ISBN impreso en
            # texto. Solo se usa si pasa la verificación del dígito de control.
            leido = str(ai["isbn_impreso"])
            cand = isbnlib.to_isbn13(leido) or isbnlib.find_in_text(leido)
            if cand:
                isbn = cand
                meta = lookup.lookup_isbn(isbn) or {}
                chain_log.append(f"ISBN {isbn} leído del texto impreso (dígito de control correcto)"
                                 + (f" · metadatos: {', '.join(meta.get('fuentes', []))}" if meta else " · sin metadatos en línea"))
            else:
                chain_log.append(f"La IA leyó el ISBN «{leido[:20]}», pero no pasa la verificación: no se usa")
        t_fin = time.time()
        ficha = build_ficha(ai, meta, isbn, used)
        if ficha.get("es_grupo"):
            chain_log.append(
                f"La foto muestra {len(ficha['titulos_grupo'])} libros distintos: se generó una ficha de grupo "
                "(si quieres venderlos por separado, sube una foto por libro)"
            )
        chain_log.append(f"Tiempo: {t_fin - t0:.0f} s en total ({t_fin - t_ia:.0f} s de IA)")
        db.save_ficha(book_id, ficha, used, log + chain_log)
        db.set_status(book_id, "revisar", isbn=ficha.get("isbn") or "")
        _mover_fotos_drive(book_id)
    except Exception as e:
        db.set_status(book_id, "error", error=f"{type(e).__name__}: {e}")
