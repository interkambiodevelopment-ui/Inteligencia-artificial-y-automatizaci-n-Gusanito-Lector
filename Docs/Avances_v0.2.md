# Gusanito Lector · Avances del prototipo (v0.2)

**Fecha:** 1 de diciembre de 2026 · **Base:** Documentación del proyecto v0.1

## Resumen
Se puso en marcha el prototipo con fotos reales de la librería y se corrigieron los problemas encontrados. Las fichas ahora salen completas, con títulos pensados para la búsqueda en Marketplace, y el sistema sigue funcionando aunque la IA gratuita se sature o agote su cuota.

## Mejoras en las fichas
- **Título de búsqueda.** El título comercial ya no copia el título del libro: es la frase que escribiría un cliente. Ejemplo: *Cuento en inglés para niños de la colección "I CAN READ": PINKALICIOUS*. El título original pasa al pie de la descripción.
- **Marcas y personajes primero.** Disney, Marvel, Peppa Pig, etc. van en el título. Los sellos de la editorial que nadie busca («Reforzando la lectura», «Nivel 1») se omiten.
- **Temporada y formato.** Detecta libros de Navidad, Halloween, San Valentín y otras fechas, y formatos como cartón, tapa dura o stickers.
- **Varias obras en una foto.** Genera una ficha de grupo con un título genérico (*Cuentos infantiles en inglés para niños: SUPERMAN, CHARLIE BROWN Y MÁS*) y la lista de títulos disponibles.
- **Calidad.** Ortografía con mayúsculas y tildes. Si falta un dato, como el público objetivo, el campo queda vacío y en amarillo en vez de inventarse.

## Respaldo de IA (todo en nivel gratuito)
| Proveedor | Modelos | Capacidad aprox./día |
|---|---|---|
| Gemini (Google) | 1 principal + 6 de respaldo | hasta ~140 consultas (20 por modelo) |
| OpenRouter | 5 modelos gratuitos | ~50 consultas |
| Modo local (OCR) | Tesseract español/inglés | ilimitado, menor calidad |

El sistema recuerda qué modelos están sin cuota o saturados y los salta. Así, la mayoría de los libros se procesan en segundos.

## Configuración e integración
- **Claves en un archivo `.env`** (plantilla `.env.example`). Ese archivo, las credenciales y los datos no se suben al repositorio.
- **Google Drive conectado** con una cuenta de servicio. La carpeta *Fotos_Libros* es accesible; falta probar una sincronización con fotos.
- **Uso desde el celular:** las fotos se suben desde la web en la red local. El botón «Sincronizar Drive» aparece solo si Drive está configurado.

## Pruebas automáticas
Las 11 pruebas pasan en Windows (antes solo funcionaban en Linux). Están aisladas de las claves reales del `.env` y de Drive, así que no gastan cuota de IA. Para ejecutarlas: `pip install -r requirements-dev.txt` y `python -m pytest -q`.

## Pendientes
1. Probar la sincronización de Drive con fotos reales.
2. Piloto con 50–100 libros, para medir los campos aceptados sin cambios y el tiempo por ficha.
3. Cargar el CSV de costos para activar el precio sugerido.
