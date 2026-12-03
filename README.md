# Gusanito Lector · Fichas comerciales con IA

Sube fotos de libros nuevos → obtén una ficha lista para Facebook Marketplace
(título, descripción, palabras clave, categoría, público y precio sugerido) → revisa, edita y aprueba.

## Cómo piensa (cadena de proveedores)

```
foto → código de barras (ISBN) ──▶ ¿ya hay ficha con ese ISBN? → se reutiliza (sin IA)
     → Open Library / Google Books
     → cadena de IA (GL_PROVIDERS): Gemini → Groq → OpenRouter → NVIDIA ──todas ocupadas──▶ «En espera de IA»
       (se reintenta solo: 1, 2, 4… 15 min; tras 8 intentos, modo local: OCR + plantillas + clasificador)
```

- Una IA con **cuota agotada** o **saturada** queda en pausa y se pasa a la siguiente; cuando la pausa termina, se vuelve a usar sola.
  Tras 2 modelos saturados seguidos (`GL_SATURADOS_SEGUIDOS`) se abandona ese proveedor para no hacer esperar.
- El ISBN manda: título, autor, editorial y año salen de Open Library / Google Books cuando existen.
- Si el código de barras no se puede leer (foto movida, reflejos), la IA copia el **ISBN impreso en texto**;
  solo se usa si pasa la verificación del dígito de control.
- Título comercial de **máximo 99 caracteres** (límite de Facebook Marketplace), recortado sin partir palabras.
- Nunca se inventa el precio: sin costo ni precio de lista cargados, el campo queda vacío.
- Cualquier proveedor compatible con OpenAI se agrega desde el `.env` con un prefijo (`GROQ_BASE_URL`, `GROQ_API_KEY`,
  `GROQ_MODEL`, `GROQ_TIMEOUT`…) y su nombre en `GL_PROVIDERS`.

## Instalación

Requisitos: Python 3.10+ y **Tesseract OCR con idioma español**.
- Windows: instalador de https://github.com/UB-Mannheim/tesseract/wiki (marcar "Spanish") y agregarlo al PATH.
- Ubuntu/Debian: `sudo apt install tesseract-ocr tesseract-ocr-spa`

```bash
pip install -r requirements.txt
Copy-Item .env.example .env              # y completar las claves (GEMINI_API_KEY es gratis en https://aistudio.google.com/apikey)
python -m app.usuarios crear tu_usuario  # el primer usuario es administrador
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Abrir http://localhost:8000 (desde el celular: `http://IP-DE-LA-PC:8000`, misma red wifi) e iniciar sesión.
Para trabajar en local sin contraseña: `GL_AUTH=0` en el `.env`.

Sin claves de IA funciona igual, solo con el modo local.

### Publicarlo en internet

- **cPanel:** sigue [DESPLIEGUE_CPANEL.md](DESPLIEGUE_CPANEL.md) (Passenger + cron).
- **Otro servidor:** con uvicorn siempre encendido, la cola de reintentos funciona sola dentro de la app.
  Donde la app se apaga cuando nadie la usa, pon `GL_COLA_INTERNA=0` y programa cada 5 minutos
  `python -m app.tareas --drive` (reintentos, limpieza y sincronización automática con Drive).
- Usa **https** y `GL_COOKIE_SECURE=1`. Mantén un solo proceso (sin `--workers`) y la carpeta `data/` en un disco permanente.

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
| `GL_COLA_INTERNA` | `1` reintenta dentro de la app; `0` cuando lo hace el cron (`python -m app.tareas`) | `1` |
| `GL_AUTH` | `1` exige usuario y contraseña; `0` lo desactiva (solo para uso local) | `1` |
| `GL_ADMIN_USUARIO` / `GL_ADMIN_PASSWORD` | Primer administrador, creado al arrancar solo si no hay usuarios | (vacío) |
| `GL_SESION_DIAS` | Días que dura la sesión iniciada | `30` |
| `GL_COOKIE_SECURE` | `1` cuando el sitio funciona con https | `0` |
| `GL_LOGIN_INTENTOS` | Intentos fallidos seguidos antes de bloquear 15 minutos | `5` |
| `GL_FOTO_MAX_LADO` | Lado mayor (px) con que se guarda cada foto en `data/uploads` (JPEG); `0` = original | `2000` |
| `GL_FOTOS_RETENCION_DIAS` | Días aprobado antes de dejar solo una miniatura de 400 px; `0` = nunca | `30` |

## Usuarios y contraseñas

Toda la aplicación (página, API y fotos) exige iniciar sesión. No hay registro libre: los usuarios los crea
un **administrador** desde el botón **Usuarios** de la cabecera (crear, cambiar contraseña, dar o quitar
permiso de administrador, borrar). Cualquier usuario puede cambiar su propia contraseña con el botón **Contraseña**.

- El **primer usuario** que se crea siempre es administrador, y nunca puede quedar el sistema sin uno.
- Hosting **sin terminal**: pon `GL_ADMIN_USUARIO` y `GL_ADMIN_PASSWORD` en el `.env`; al arrancar, si no hay
  ningún usuario, se crea ese administrador. Después borra `GL_ADMIN_PASSWORD` del `.env`.
- Con terminal también se pueden administrar desde la carpeta del proyecto:

```bash
python -m app.usuarios crear maria [--admin]   # pide la contraseña dos veces (mínimo 8 caracteres)
python -m app.usuarios cambiar maria   # nueva contraseña; cierra sus sesiones abiertas
python -m app.usuarios borrar maria
python -m app.usuarios listar
```

- Las contraseñas se guardan cifradas con scrypt; la sesión es una cookie `HttpOnly` que dura `GL_SESION_DIAS`.
- Tras 5 intentos fallidos seguidos, ese usuario queda bloqueado 15 minutos desde esa conexión.
- En producción, usa **https** y pon `GL_COOKIE_SECURE=1`.

## Espacio de las fotos

- Cada foto (subida web o Drive) se guarda **comprimida** a 2000 px en JPEG (~400 KB en vez de 3–6 MB).
  Alcanza de sobra para el código de barras y la IA.
- Una vez al día, las fotos de libros **aprobados hace más de 30 días** se reemplazan por una miniatura
  de 400 px (~30 KB), que se sigue viendo en la bandeja. La ficha no cambia, pero ese libro ya no se puede
  «Reprocesar» sin volver a subir sus fotos. Los libros pendientes o con error conservan sus fotos.
- Las fotos que ya estaban guardadas antes de este cambio no se recomprimen; solo se reducen al cumplir el plazo.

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
