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
| `GL_MAX_TITLE` | Largo máximo del título comercial (Facebook Marketplace admite hasta 99; no se puede subir de ahí) | `99` |
| `GL_LOOKUP` | `0` para desactivar la consulta por ISBN | `1` |
| `GL_DRIVE_MOVE_DONE` | `1` mueve las fotos de Drive a «Con ficha» al terminar la ficha; `0` las deja donde están | `1` |
| `GL_DRIVE_DONE_FOLDER` | Nombre de la subcarpeta de fotos ya procesadas | `Con ficha` |
| `GL_DRIVE_RETENTION_DAYS` | Días en «Con ficha» antes de mandarlas a la papelera de Drive; `0` = nunca | `30` |

## Costos y precio

Subir un CSV (botón "Subir costos") con columnas `isbn,costo,precio_lista`.
Si hay `precio_lista` se usa ese; si solo hay `costo`, el precio es `costo × (1 + margen)` redondeado a 0.10.

## Google Drive

1. Crear una cuenta de servicio en Google Cloud, activar la API de Drive y descargar su JSON.
2. Compartir la carpeta de Drive con el correo de esa cuenta como **Editor** (no Lector):
   el sistema necesita escribir para mover las fotos a «Con ficha» y mandarlas a la papelera.
3. Definir `GOOGLE_APPLICATION_CREDENTIALS=/ruta/cuenta.json` y `GL_DRIVE_FOLDER_ID=<id de la carpeta>`.
4. Botón **Sincronizar Drive** (o llamar a `POST /api/drive/sync` cada 2 min con cron).

Convención de carpetas:

```
Fotos_Libros/            ← GL_DRIVE_FOLDER_ID
├── contra_123.jpg       ← una foto suelta = un libro (ideal: la contraportada con el código de barras)
├── Libro de cuentos/    ← una subcarpeta = un libro con varias fotos (la primera = portada)
├── Escaneado 3 dic.pdf  ← un PDF = un libro; cada página es una foto (botón de cámara/escáner de la app de Drive)
└── Con ficha/           ← fotos ya procesadas; la sincronización la ignora
```

- **Al terminar una ficha** (estado «revisar»), las fotos de ese libro se mueven a `Con ficha`.
  La carpeta se crea sola si no existe. Si el libro termina en error, no se mueve nada. Si mover falla
  (permisos, red), la ficha se genera igual y la bitácora muestra *«Drive: no se pudieron mover las fotos…»*.
  Reprocesar un libro no vuelve a mover sus fotos. Las subcarpetas de libro quedan vacías y se pueden borrar a mano.
- **Limpieza a los 30 días** (`GL_DRIVE_RETENTION_DAYS`): las fotos que el sistema movió hace más de
  ese plazo van a la **papelera** de Drive, nunca se borran definitivamente, así que aún se pueden recuperar
  desde allí. Nunca se tocan archivos que alguien puso a mano en `Con ficha`. Se ejecuta sola una vez
  al día al sincronizar, o con `POST /api/drive/cleanup`, que devuelve `{"limpiadas": n, "errores": m}`.
- Las fotos ya están copiadas en `data/uploads`, así que mover o limpiar en Drive **no afecta** a las fichas.
- **Si las fotos las sube otra persona** (por ejemplo, desde su celular), el dueño de cada archivo es quien
  lo subió. Mover y mandar a la papelera depende de los permisos de la carpeta compartida. En carpetas
  de «Mi unidad», Drive puede negar la papelera a quien no es dueño del archivo (error 403: esas fotos se
  saltan y se reintentan en la siguiente limpieza). **Hay que confirmarlo con la cuenta real.**

> La importación de fotos funciona con la cuenta real. Mover a «Con ficha» y la limpieza
> **no se pudieron probar con una cuenta real**, solo con un Drive simulado en las pruebas automáticas.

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
