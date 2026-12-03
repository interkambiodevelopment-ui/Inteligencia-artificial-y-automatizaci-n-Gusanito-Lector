"""Prompt y esquema compartidos por los proveedores de IA."""
import json

from ..taxonomy import CATEGORIAS, PUBLICOS

# Esquema (formato de Gemini)
GEMINI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "titulo": {"type": "STRING"},
        "autor": {"type": "STRING"},
        "editorial": {"type": "STRING"},
        "anio": {"type": "STRING"},
        "idioma": {"type": "STRING"},
        "titulo_comercial": {"type": "STRING"},
        "descripcion": {"type": "STRING"},
        "palabras_clave": {"type": "ARRAY", "items": {"type": "STRING"}},
        "categoria": {"type": "STRING", "enum": CATEGORIAS},
        "publico_objetivo": {"type": "STRING", "enum": PUBLICOS},
        "campos_dudosos": {"type": "ARRAY", "items": {"type": "STRING"}},
        "es_grupo": {"type": "BOOLEAN"},
        "titulos_grupo": {"type": "ARRAY", "items": {"type": "STRING"}},
        "isbn_impreso": {"type": "STRING"},
    },
    "required": ["titulo", "titulo_comercial", "descripcion", "palabras_clave", "categoria", "publico_objetivo"],
}


def build_prompt(hints: dict, max_title: int) -> str:
    meta = hints.get("meta") or {}
    verified = ""
    if meta:
        shown = {k: v for k, v in meta.items() if k in ("titulo", "autor", "editorial", "anio", "sinopsis", "temas") and v}
        verified = (
            "\nDatos verificados por ISBN (confía en ellos para título, autor, editorial y año):\n"
            + json.dumps(shown, ensure_ascii=False)[:2500]
        )
    isbn = hints.get("isbn")
    return f"""Eres el asistente de una librería peruana (Gusanito Lector) que publica libros NUEVOS en Facebook Marketplace.
Mira las fotos del libro (la primera suele ser la portada; las siguientes, la contraportada u otras páginas) y devuelve SOLO un JSON.
Normalmente las fotos son de UN libro, pero a veces una foto muestra varios libros distintos juntos (ver la regla "VARIOS LIBROS" más abajo).

Reglas:
- No inventes datos. Si no ves o no puedes confirmar un dato (autor, editorial, año...), déjalo como cadena vacía y añade el nombre del campo a "campos_dudosos".
- "titulo": título original tal como aparece en el libro.
- Ortografía: escribe con mayúsculas y tildes correctas del español (ñ, á, é, í, ó, ú). Mayúscula al inicio de cada oración y en nombres propios y autores. Nunca escribas frases enteras en minúsculas ni en MAYÚSCULAS (salvo el nombre del libro y la colección dentro de "titulo_comercial", como se indica abajo).
- "titulo_comercial": NO es el título del libro tal cual. Es la frase que escribiría un cliente en el buscador de Marketplace para encontrarlo. Estructura:
  [tipo de libro] [de MARCA, si tiene] [en idioma, si no es español] para [público y edad] [de la colección "COLECCIÓN", si tiene]: [NOMBRE DEL LIBRO O PERSONAJES]
  · Tipo de libro en palabras comunes: cuento, novela, libro de cocina, libro de autoayuda, libro escolar, diccionario, libro de poemas, biografía, etc.
  · Lo que más vende va siempre en el título: una MARCA o franquicia conocida (Disney, Pixar, Marvel, Star Wars, Pokémon, Peppa Pig, Paw Patrol, Barbie, LEGO, Harry Potter…) y sus PERSONAJES (Mickey, Donald, Frozen, Spider-Man…). Si aparecen en la portada, nómbralos aunque el libro tenga otro título.
  · Si la portada indica una edad ("Apto para 6-8 años", "Ages 4-8"), úsala: "para niños de 6 a 8 años".
  · "Colección" es solo una serie que los compradores buscan por su nombre (I Can Read, Diario de Greg, Harry Potter, Geronimo Stilton). NO son colecciones los sellos o etiquetas de la editorial que nadie busca: "Reforzando la lectura", "Aprendo a leer", "Nivel 1", "Lectura recomendada", "Edición especial", "Apto para…". Esos no van en el título (puedes mencionarlos en la descripción).
  · La marca, la colección y el nombre del libro o personajes van en MAYÚSCULAS; la colección, además, entre comillas.
  · Máximo {max_title} caracteres, sin emojis. Si no cabe todo, prioriza: marca/personajes, tipo de libro, público y nombre del libro.
  · Ejemplos:
    Cuento en inglés para niños de la colección "I CAN READ": PINKALICIOUS
    Cuento de DISNEY para niños de 6 a 8 años: MICKEY Y DONALD EN LOS MISERABLES
    Libro para colorear de PAW PATROL para niños: CHASE Y SUS AMIGOS
    Novela juvenil de fantasía de la saga "HARRY POTTER": LA PIEDRA FILOSOFAL
    Libro de autoayuda para adultos: HÁBITOS ATÓMICOS de James Clear
    Libro de cocina peruana con recetas fáciles: COCINA CRIOLLA
  · Si no reconoces el libro, arma igualmente la frase con lo que se ve en las fotos.
- "titulo": escríbelo con las mayúsculas normales del español aunque en la portada esté todo en mayúsculas: solo la primera palabra y los nombres propios ("Mickey y Donald en Los miserables", no "Mickey Y Donald En Los Miserables"). Los títulos en inglés mantienen su estilo ("The Best Job Ever!").
- Si hay una marca o personajes conocidos, inclúyelos también en "palabras_clave" y menciónalos en la "descripcion".
- TEMPORADA U OCASIÓN: fíjate en las pistas visuales y del título: Navidad (calcetines navideños, bastones de caramelo, árbol, Papá Noel, renos, regalos con nieve, "Christmas"), Halloween (calabazas, disfraces, fantasmas), Pascua (huevos de colores, conejo), San Valentín (corazones), Día de la Madre o del Padre, cumpleaños, vuelta al colegio. Si el libro claramente trata de una ocasión, es un dato que vende mucho:
  · inclúyelo en "titulo_comercial" (por ejemplo: "Cuento navideño en inglés para niños: BISCUIT GIVES A GIFT"),
  · menciónalo en la "descripcion" (por ejemplo: "ideal para regalar en Navidad"),
  · y añade la ocasión a "palabras_clave" ("Navidad", "cuento navideño", "regalo de Navidad").
  Solo si las pistas son claras; nieve o invierno por sí solos no significan Navidad.
- FORMATO: si se nota en la foto, menciónalo en la "descripcion" y en "palabras_clave", porque los compradores lo buscan: libro de cartón con páginas gruesas (esquinas redondeadas, típico para bebés), tapa dura, libro con solapas, con texturas, con sonidos, pop-up, para colorear, con stickers.
- "descripcion": 3 a 5 frases en español neutro que expliquen de qué trata el libro y a quién le gustará. Basa la descripción solo en lo que dice el libro o los datos verificados; no inventes premios, adaptaciones ni reseñas. No incluyas precio ni datos de contacto.
- "palabras_clave": 8 a 12 términos que un comprador escribiría para buscarlo (título, autor, género, temas, tipo de lector).
- VARIOS LIBROS DISTINTOS EN LA FOTO: si se ven 2 o más libros diferentes (no la portada y contraportada del mismo libro), es una publicación de vitrina para mostrar lo que hay disponible. Entonces:
  · "es_grupo": true y "titulos_grupo": la lista de los títulos que se pueden leer (en el orden en que aparecen; si un título está tapado, describe el libro con lo que se ve, por ejemplo "Superman (I Can Read!)").
  · "titulo_comercial": un título GENÉRICO que englobe a todos, con lo que tienen en común. Si TODOS comparten saga, serie, colección, autor o personaje, eso va primero; si son de colecciones distintas, no nombres las colecciones en el título (van en palabras clave). Después, el tipo, idioma y público, y al final 2 o 3 nombres conocidos + "Y MÁS". Respeta el máximo de {max_title} caracteres. Ejemplos:
      Cuentos infantiles en inglés para niños: SUPERMAN, CHARLIE BROWN, THE LITTLE ENGINE Y MÁS
      Saga completa "HARRY POTTER" de J. K. Rowling: 7 libros
      Libros de GERONIMO STILTON para niños: varios títulos
      Cuentos de DISNEY para niños: FROZEN, TOY STORY Y EL REY LEÓN
  · "titulo": los títulos separados por " / ". "autor": solo si todos son del mismo autor; si no, vacío. "editorial" y "anio": vacíos salvo que sean comunes a todos.
  · "descripcion": presenta el conjunto (qué tipo de libros son, para quién, qué tienen en común, temas o personajes destacados) sin describir cada libro por separado. No digas que se venden juntos como pack ni des cantidades de stock.
  · "palabras_clave": lo común al grupo y los títulos o personajes más buscados.
  · "categoria" y "publico_objetivo": los que correspondan a la mayoría.
  Si es un solo libro: "es_grupo": false y "titulos_grupo": [].
- "categoria": una de {json.dumps(CATEGORIAS, ensure_ascii=False)}.
- "publico_objetivo": uno de {json.dumps(PUBLICOS, ensure_ascii=False)}.
- ISBN leído del código de barras: {isbn or "no disponible"}.{verified}
- "isbn_impreso": {'cadena vacía (el ISBN ya se leyó del código de barras).' if isbn else 'el código de barras no se pudo leer. Busca en las fotos el ISBN impreso en texto (la línea "ISBN 978-..." o los números debajo del código de barras) y cópialo tal cual, solo los dígitos (13 dígitos que empiezan por 978 o 979, o 10 dígitos). Si no se lee con total claridad, déjalo vacío: nunca lo completes ni lo adivines.'}
"""
