"""Proveedor local (sin API, sin límites): OCR + plantillas + clasificador.

Es la red de seguridad: siempre está disponible y nunca falla; lo que no puede
determinar lo deja vacío para que el librero lo complete.
"""
import re
from collections import Counter

from .. import classifier, config, isbn as isbnlib
from ..imgutil import open_image

STOP = set(
    """a al algo ante con contra cual cuando de del desde donde el ella ellos en entre era es esa ese eso esta este esto
    fue ha han hasta hay la las le les lo los mas me mi muy no nos o para pero por que se sin sobre su sus te tu un una uno unos
    y ya como tambien sus ser son han fue ha todo todos cada otra otros nueva nuevo libro the and of to in for is on with by from""".split()
)


def _find_tesseract():
    """Ruta a tesseract: TESSERACT_CMD, el PATH o las carpetas de instalación habituales en Windows."""
    import os
    import shutil
    from pathlib import Path

    cmd = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if cmd:
        return cmd
    for base in (os.getenv("LOCALAPPDATA"), os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)")):
        if base:
            exe = Path(base) / ("Programs" if base == os.getenv("LOCALAPPDATA") else "") / "Tesseract-OCR" / "tesseract.exe"
            if exe.exists():
                return str(exe)
    return None


def _ocr_lines(img):
    """Devuelve líneas con texto, altura media, posición vertical y confianza."""
    import pytesseract

    cmd = _find_tesseract()
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd

    w, h = img.size
    if max(w, h) < 1500:
        s = 1500 / max(w, h)
        img = img.resize((int(w * s), int(h * s)))
    d = pytesseract.image_to_data(img, lang="spa+eng", output_type=pytesseract.Output.DICT, config="--psm 11")
    lines = {}
    for i, txt in enumerate(d["text"]):
        txt = (txt or "").strip()
        try:
            conf = float(d["conf"][i])
        except ValueError:
            conf = -1
        if not txt or conf < 35:
            continue
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        L = lines.setdefault(key, {"words": [], "heights": [], "tops": [], "confs": []})
        L["words"].append(txt)
        L["heights"].append(d["height"][i])
        L["tops"].append(d["top"][i])
        L["confs"].append(conf)
    out = []
    for L in lines.values():
        text = " ".join(L["words"]).strip()
        if len(re.sub(r"[^A-Za-zÁÉÍÓÚáéíóúñÑüÜ]", "", text)) < 2:
            continue
        out.append(
            {
                "text": text,
                "h": sum(L["heights"]) / len(L["heights"]),
                "top": min(L["tops"]),
                "conf": sum(L["confs"]) / len(L["confs"]),
            }
        )
    out.sort(key=lambda x: x["top"])
    return out


def _title_case(s: str) -> str:
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        small = {"de", "del", "la", "las", "el", "los", "y", "en", "a", "con", "por", "para", "un", "una"}
        words = s.lower().split()
        return " ".join(w if (i > 0 and w in small) else w.capitalize() for i, w in enumerate(words))
    return s


def _guess_title_author(cover_lines):
    if not cover_lines:
        return "", ""
    big = max(l["h"] for l in cover_lines)
    title_lines = [l for l in cover_lines if l["h"] >= 0.7 * big]
    title = " ".join(l["text"] for l in title_lines)
    rest = [l for l in cover_lines if l not in title_lines and l["h"] >= 0.35 * big]
    author = ""
    for l in rest:
        words = l["text"].split()
        if 2 <= len(words) <= 4 and all(re.match(r"^[A-Za-zÁÉÍÓÚáéíóúñÑüÜ.\-']+$", w) for w in words):
            author = l["text"]
            break
    return _title_case(title.strip()), _title_case(author)


def _clean_backcover(lines) -> str:
    parts = []
    for l in lines:
        t = l["text"]
        if re.search(r"\d{6,}", t) or "ISBN" in t.upper() or "www." in t.lower() or "@" in t:
            continue
        if len(t.split()) < 4:
            continue
        parts.append(t)
    return " ".join(parts)


def _truncate_sentence(s: str, n: int = 600) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= n:
        return s
    cut = s[:n]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[: end + 1] if end > 200 else cut.rsplit(" ", 1)[0] + "…").strip()


def _keywords(*texts, extra=()) -> list:
    words = []
    for t in texts:
        words += [w for w in re.findall(r"[A-Za-zÁÉÍÓÚáéíóúñÑüÜ]{4,}", (t or "").lower()) if w not in STOP]
    common = [w for w, _ in Counter(words).most_common(8)]
    out, seen = [], set()
    for k in list(extra) + common:
        k = k.strip()
        if k and k.lower() not in seen:
            seen.add(k.lower())
            out.append(k)
    return out[:12]


class LocalProvider:
    name = "local"

    def available(self) -> bool:
        return True

    def generate(self, images: list, hints: dict) -> dict:
        meta = hints.get("meta") or {}
        all_lines, per_image, avisos = [], [], []
        try:
            for data in images[:4]:
                lines = _ocr_lines(open_image(data))
                per_image.append(lines)
                all_lines += lines
        except Exception as e:
            per_image = per_image or [[]]
            if type(e).__name__ == "TesseractNotFoundError":
                avisos.append("OCR no disponible: Tesseract no está instalado o no está en el PATH (ver README)")
            else:
                avisos.append(f"OCR falló ({type(e).__name__}: {e})")
        if not all_lines and not avisos:
            avisos.append("OCR: no se reconoció texto en las fotos")

        cover = per_image[0] if per_image else []
        back = per_image[1:] if len(per_image) > 1 else []
        ocr_title, ocr_author = _guess_title_author(cover)
        back_text = _clean_backcover([l for ls in back for l in ls]) or (
            _clean_backcover(cover) if len(per_image) == 1 and not meta.get("sinopsis") else ""
        )

        titulo = meta.get("titulo") or ocr_title
        autor = meta.get("autor") or ocr_author
        sinopsis = meta.get("sinopsis") or back_text
        dudosos = []
        if not meta.get("titulo"):
            dudosos.append("titulo")
        if not meta.get("autor"):
            dudosos.append("autor")
        if not sinopsis:
            dudosos.append("descripcion")

        # texto para clasificar
        corpus = " ".join([titulo, autor, sinopsis, " ".join(meta.get("temas", []) or [])])
        categoria, _conf = classifier.predict(corpus)
        publico = classifier.predict_publico(categoria, corpus)

        if sinopsis:
            descripcion = _truncate_sentence(sinopsis)
        elif titulo:
            descripcion = f"{titulo}" + (f", de {autor}." if autor else ".")
        else:
            descripcion = ""

        titulo_comercial = ""  # lo arma build_ficha con el formato de búsqueda (search_title)
        return {
            "titulo": titulo,
            "autor": autor,
            "editorial": meta.get("editorial", ""),
            "anio": str(meta.get("anio", "") or ""),
            "idioma": meta.get("idioma", ""),
            "titulo_comercial": titulo_comercial[: config.MAX_TITLE],
            "descripcion": descripcion,
            "palabras_clave": _keywords(titulo, autor, sinopsis, extra=[titulo, autor] + ([categoria] if categoria != "Otros" else [])),
            "categoria": categoria,
            "publico_objetivo": publico,
            "campos_dudosos": dudosos,
            "avisos": avisos,
        }
