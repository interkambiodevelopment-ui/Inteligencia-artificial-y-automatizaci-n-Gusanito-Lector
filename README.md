# Gusanito Lector · Fichas comerciales con IA

Sube fotos de libros nuevos → obtén una ficha lista para Facebook Marketplace
(título, descripción, palabras clave, categoría, público y precio sugerido) → revisa, edita y aprueba.

## Cómo piensa (cadena de proveedores)

```
foto → código de barras (ISBN) → Open Library / Google Books
     → 1) Gemini (gratis)  ──cuota agotada──▶  2) API compatible OpenAI (opcional)  ──▶  3) Local
                                                                                     (OCR + plantillas + clasificador)
```

- Si Gemini responde "cuota agotada", queda **en pausa** hasta que se reinicie (por minuto: ~1 min; por día: medianoche del Pacífico) y el sistema sigue con el siguiente proveedor. Cuando la pausa termina, **vuelve a usar Gemini solo**.
- El modo **local** nunca falla ni tiene límites. Lo que no puede determinar lo deja vacío y resaltado en amarillo.
- El ISBN del código de barras manda: título, autor, editorial y año salen de Open Library / Google Books cuando existen.
- Nunca se inventa el precio: sin costo ni precio de lista cargados, el campo queda vacío.

## Instalación

Requisitos: Python 3.10+ y **Tesseract OCR con idioma español**.
- Windows: instalador de https://github.com/UB-Mannheim/tesseract/wiki (marcar "Spanish") y agregarlo al PATH.
- Ubuntu/Debian: `sudo apt install tesseract-ocr tesseract-ocr-spa`

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="tu_clave"        # gratis en https://aistudio.google.com/apikey
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Abrir http://localhost:8000 (desde el celular: `http://IP-DE-LA-PC:8000`, misma red wifi).

Sin `GEMINI_API_KEY` funciona igual, solo con el modo local.

## Variables de entorno

Copia `.env.example` como `.env` en la raíz del proyecto y completa tus claves
(`Copy-Item .env.example .env` en PowerShell). El `.env` no se sube a GitHub.
Las variables definidas en el sistema tienen prioridad sobre el `.env`.

| Variable | Para qué sirve | Por defecto |
|---|---|---|
| `GEMINI_API_KEY` | Clave gratuita de Google AI Studio | (vacío) |
| `GEMINI_MODEL` | Modelo de Gemini; revisar cuáles tienen nivel gratuito | `gemini-flash-latest` |
| `OPENAI_COMPAT_BASE_URL` / `_API_KEY` / `_MODEL` | 2º proveedor (Groq, OpenRouter…) con soporte de imágenes | (vacío = desactivado) |
| `GL_PROVIDERS` | Orden de la cadena | `gemini,openai_compat,local` |
| `GL_MARGIN` | Margen sobre el costo | `0.35` |
| `GL_CURRENCY` | Símbolo de moneda | `S/` |
| `GL_MAX_TITLE` | Largo máximo del título | `100` |
| `GL_LOOKUP` | `0` para desactivar la consulta por ISBN | `1` |

## Costos y precio

Subir un CSV (botón "Subir costos") con columnas `isbn,costo,precio_lista`.
Si hay `precio_lista` se usa ese; si solo hay `costo`, el precio es `costo × (1 + margen)` redondeado a 0.10.

## Google Drive

1. Crear una cuenta de servicio en Google Cloud, activar la API de Drive y descargar su JSON.
2. Compartir la carpeta de Drive con el correo de esa cuenta (permiso de lector).
3. Definir `GOOGLE_APPLICATION_CREDENTIALS=/ruta/cuenta.json` y `GL_DRIVE_FOLDER_ID=<id de la carpeta>`.
4. Botón **Sincronizar Drive** (o llamar a `POST /api/drive/sync` cada 2 min con cron).

Convención: una foto suelta = un libro (ideal: la contraportada con el código de barras).
Una subcarpeta = un libro con varias fotos (la primera = portada).

> La integración con Drive está escrita pero **no se pudo probar con una cuenta real** en el desarrollo.

## Salida a Marketplace

- **Copiar ficha**: texto listo para pegar en Marketplace (perfil personal).
- **CSV de aprobados**: título, descripción, precio, categoría, estado, ISBN, etc. (UTF-8, abre bien en Excel).

## Aprendizaje

Cada corrección del librero se guarda. Con 20+ fichas aprobadas, **Entrenar clasificador** mejora
categoría y público del modo local con los datos de la propia librería.

## Pruebas

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```
Funcionan en Linux, Windows y macOS. No usan las claves del `.env` ni Google Drive
(se desactivan al iniciar las pruebas), así que no gastan cuota de IA.
