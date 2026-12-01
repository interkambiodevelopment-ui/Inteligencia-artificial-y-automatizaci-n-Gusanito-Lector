"""Clasificador de categoría y público (modo local, sin API).

Combina reglas por palabras clave con un modelo scikit-learn (TF-IDF +
regresión logística) que se entrena con las fichas que el librero aprueba.
Cada semana de uso lo vuelve más preciso.
"""
import re
import unicodedata
from typing import Optional, Tuple

from . import config
from .taxonomy import CATEGORIAS, PUBLICO_POR_CATEGORIA

REGLAS = {
    "Infantil": ["cuento infantil", "infantil", "ninos", "ninas", "pictograma", "colorear", "primeras palabras", "fabulas", "preescolar", "para ninos",
                 "primeros lectores", "aprendo a leer", "yo se leer", "libro ilustrado",
                 # libros en inglés para niños (series de lectura inicial, álbumes ilustrados)
                 "i can read", "beginning reading", "beginner reader", "early reader", "ready to read", "step into reading",
                 "picture book", "children", "kids", "bedtime", "fairy", "princess", "ages 3", "ages 4", "ages 5", "ages 6"],
    "Juvenil": ["juvenil", "adolescente", "young adult", "saga", "distopia", "fantasia juvenil", "teen"],
    "Texto escolar y académico": ["texto escolar", "primaria", "secundaria", "bachillerato", "universitario", "manual", "ejercicios", "matematica", "algebra", "calculo", "fisica", "quimica", "gramatica", "curso de", "preuniversitario", "editorial santillana", "docente"],
    "Ciencias y tecnología": ["ciencia", "tecnologia", "programacion", "python", "computacion", "inteligencia artificial", "ingenieria", "medicina", "biologia", "astronomia", "matematicas", "divulgacion cientifica"],
    "Negocios y economía": ["negocios", "empresa", "marketing", "finanzas", "inversion", "liderazgo", "emprendimiento", "economia", "contabilidad", "gestion", "ventas"],
    "Autoayuda y desarrollo personal": ["autoayuda", "habitos", "motivacion", "superacion", "desarrollo personal", "exito", "mindfulness", "felicidad", "autoestima", "bienestar"],
    "Historia y biografías": ["historia", "biografia", "memorias", "imperio", "guerra", "revolucion", "autobiografia", "siglo xx", "cronica"],
    "Arte y cultura": ["arte", "fotografia", "pintura", "arquitectura", "musica", "cine", "diseno", "cultura"],
    "Cocina y hogar": ["cocina", "recetas", "gastronomia", "repostería", "reposteria", "jardineria", "hogar", "manualidades", "dieta"],
    "Religión y espiritualidad": ["biblia", "religion", "espiritualidad", "oracion", "teologia", "cristian", "dios", "meditacion"],
    "Idiomas y diccionarios": ["diccionario", "ingles", "aprender idiomas", "english", "vocabulario", "quechua", "frances", "portugues", "traduccion"],
    "Poesía y teatro": ["poesia", "poemas", "poemario", "versos", "teatro", "obra dramatica", "tragedia", "comedia teatral"],
    "Narrativa y novela": ["novela", "cuentos", "narrativa", "relatos", "thriller", "misterio", "romance", "ciencia ficcion", "literatura", "premio planeta", "bestseller"],
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def predict_rules(text: str) -> Tuple[str, float]:
    t = _norm(text)
    scores = {}
    for cat, words in REGLAS.items():
        n = sum(len(re.findall(r"\b" + re.escape(_norm(w)), t)) for w in words)
        if n:
            scores[cat] = n
    if not scores:
        return "Otros", 0.0
    cat = max(scores, key=scores.get)
    total = sum(scores.values())
    return cat, scores[cat] / total


_model = None
_model_mtime = None


def _load_model():
    global _model, _model_mtime
    try:
        import joblib

        if not config.CLASSIFIER_FILE.exists():
            _model = None
            return None
        mt = config.CLASSIFIER_FILE.stat().st_mtime
        if _model is None or mt != _model_mtime:
            _model = joblib.load(config.CLASSIFIER_FILE)
            _model_mtime = mt
        return _model
    except Exception:
        return None


def predict(text: str) -> Tuple[str, str]:
    """Devuelve (categoría, confianza 'media'|'baja')."""
    rule_cat, rule_conf = predict_rules(text)
    model = _load_model()
    if model is not None:
        try:
            proba = model.predict_proba([text])[0]
            i = int(proba.argmax())
            if proba[i] >= 0.5:
                return str(model.classes_[i]), "media"
        except Exception:
            pass
    if rule_cat != "Otros" and rule_conf >= 0.5:
        return rule_cat, "media"
    return rule_cat, "baja"


def predict_publico(categoria: str, text: str) -> str:
    t = _norm(text)
    if categoria == "Infantil" and re.search(r"\b(8|9|10|11|12) (anos|years)\b|\bages (8|9|10)\b", t):
        return "Niños (8-12 años)"
    if categoria == "Otros":
        return ""  # sin evidencia: queda vacío para que lo elija el librero
    return PUBLICO_POR_CATEGORIA.get(categoria, "Adultos")


def train(samples: list) -> dict:
    """samples: lista de (texto, categoría). Devuelve un resumen del entrenamiento."""
    clean = [(t, c) for t, c in samples if t and c in CATEGORIAS]
    classes = {c for _, c in clean}
    if len(clean) < 20 or len(classes) < 2:
        return {"entrenado": False, "motivo": f"Se necesitan al menos 20 fichas aprobadas y 2 categorías (hay {len(clean)} y {len(classes)})."}
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    X, y = zip(*clean)
    model = make_pipeline(
        TfidfVectorizer(preprocessor=_norm, ngram_range=(1, 2), min_df=1, sublinear_tf=True),
        LogisticRegression(max_iter=1000, C=5.0),
    )
    model.fit(list(X), list(y))
    joblib.dump(model, config.CLASSIFIER_FILE)
    global _model
    _model = None
    return {"entrenado": True, "ejemplos": len(clean), "categorias": sorted(classes)}
