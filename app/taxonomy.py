"""Listas cerradas de categorías y públicos (la IA solo puede elegir de aquí)."""

CATEGORIAS = [
    "Narrativa y novela",
    "Poesía y teatro",
    "Infantil",
    "Juvenil",
    "Texto escolar y académico",
    "Ciencias y tecnología",
    "Negocios y economía",
    "Autoayuda y desarrollo personal",
    "Historia y biografías",
    "Arte y cultura",
    "Cocina y hogar",
    "Religión y espiritualidad",
    "Idiomas y diccionarios",
    "Otros",
]

PUBLICOS = [
    "Niños (0-7 años)",
    "Niños (8-12 años)",
    "Jóvenes (13-17 años)",
    "Adultos",
    "Estudiantes y docentes",
    "Todo público",
]

PUBLICO_POR_CATEGORIA = {
    "Infantil": "Niños (0-7 años)",
    "Juvenil": "Jóvenes (13-17 años)",
    "Texto escolar y académico": "Estudiantes y docentes",
    "Idiomas y diccionarios": "Estudiantes y docentes",
    "Cocina y hogar": "Todo público",
    "Arte y cultura": "Todo público",
}
