# Despliegue en cPanel

Guía para publicar Gusanito Lector en un hosting cPanel con **Setup Python App** (Passenger).
En los ejemplos, `USUARIO` es tu usuario de cPanel y `3.11` la versión de Python elegida: cámbialos por los tuyos.

## 0. Antes de empezar

- En cPanel debe existir **Setup Python App** (sección *Software*) con **Python 3.10 o superior**.
- Ten a mano, desde tu PC: el paquete `gusanito_cpanel.zip`, tu archivo `.env` y la carpeta `secrets/`
  (el JSON de la cuenta de servicio de Google Drive).
- El modo local de respaldo usa Tesseract, que en cPanel normalmente **no** está instalado: la app funciona
  igual con las IAs; solo el último recurso (cuando todas las IAs fallan) saldrá más pobre.

## 1. Subir el código (FUERA de public_html)

> **Importante:** la app NO va dentro de `public_html`. Ahí cualquiera podría descargar el `.env`
> (con tus claves), la base de datos y las fotos.

1. **File Manager** → carpeta de inicio (`/home/USUARIO`) → **+ Folder** → `gusanito`.
2. Entra en `gusanito` → **Upload** → sube `gusanito_cpanel.zip`.
3. Clic derecho sobre el zip → **Extract** → en la misma carpeta. Luego borra el zip.
4. Sube también tu `.env` a `/home/USUARIO/gusanito/` y crea la carpeta `secrets/` con el JSON de Drive dentro
   (activa *Settings → Show Hidden Files* para ver el `.env`).

Debe quedar así:

```
/home/USUARIO/gusanito/
├── app/  static/  passenger_wsgi.py  requirements.txt  ...
├── .env
└── secrets/cuenta-de-servicio.json
```

## 2. Ajustar el `.env` del servidor

Edita `/home/USUARIO/gusanito/.env` desde el File Manager (**Edit**) y revisa:

```ini
# acceso: primer administrador (solo se crea si aún no hay usuarios)
GL_AUTH=1
GL_ADMIN_USUARIO=tu_usuario
GL_ADMIN_PASSWORD=una-clave-temporal-larga
# la cola de reintentos la hace el cron (paso 6)
GL_COLA_INTERNA=0
# déjalo en 0 hasta tener https (paso 5), luego 1
GL_COOKIE_SECURE=0
# ruta del JSON de Drive, relativa a la carpeta del proyecto
GOOGLE_APPLICATION_CREDENTIALS=secrets/cuenta-de-servicio.json
```

## 3. Crear la aplicación Python

1. **Setup Python App** → **Create Application**:
   - **Python version:** la más alta disponible (mínimo 3.10).
   - **Application root:** `gusanito`
   - **Application URL:** el dominio `marketplace.agentedepaz.com…` (elige el que aparece en la lista).
   - **Application startup file:** `passenger_wsgi.py`
   - **Application Entry point:** `application`
   - **Passenger log file:** `/home/USUARIO/gusanito/passenger.log` (útil si algo falla).
2. **Create**. Arriba aparece un comando como
   `source /home/USUARIO/virtualenv/gusanito/3.11/bin/activate && cd /home/USUARIO/gusanito`: **cópialo**.
3. **Al crear la app, cPanel reemplaza `passenger_wsgi.py` por uno de ejemplo** (con `load_source('wsgi', 'passenger_wsgi.py')`
   o «It works!»). Ese archivo se carga a sí mismo y la app no arranca (`RecursionError` en `stderr.log`).
   Vuelve a subir el `passenger_wsgi.py` del paquete (empieza con «Arranque en cPanel») cada vez que crees la app.
4. En la carpeta del dominio (`public_html/marketplace.agentedepaz.com…`) **borra o renombra `index.html`**:
   si existe, el servidor muestra ese archivo en vez de la app.

## 4. Instalar las dependencias

Opción A: en **Setup Python App**, sección *Configuration files*, escribe `requirements.txt` → **Add** → **Run Pip Install**.

Opción B (Terminal de cPanel):

```bash
source /home/USUARIO/virtualenv/gusanito/3.11/bin/activate && cd /home/USUARIO/gusanito
pip install -r requirements.txt
```

Luego **Restart** en Setup Python App y abre el dominio: debe aparecer la pantalla de inicio de sesión.
Entra con `GL_ADMIN_USUARIO` / `GL_ADMIN_PASSWORD`, cambia la contraseña con el botón **Contraseña** y
**borra `GL_ADMIN_PASSWORD` del `.env`**.

## 5. HTTPS (obligatorio: la contraseña viaja por internet)

1. **SSL/TLS Status** → marca el dominio → **Run AutoSSL** (gratis). Espera a que aparezca el candado verde.
2. **Domains** → activa **Force HTTPS Redirect** para el dominio.
3. En el `.env`: `GL_COOKIE_SECURE=1` → **Restart** en Setup Python App.

## 6. Tareas automáticas (cron)

cPanel apaga la app cuando nadie la usa, así que los reintentos y la sincronización con Drive los hace un cron.
**Cron Jobs** → *Add New Cron Job* → **cada 5 minutos** (`*/5 * * * *`) con este comando:

```bash
/bin/bash /home/USUARIO/gusanito/cron.sh
```

`cron.sh` (incluido en el paquete) entra en la carpeta, busca el Python del entorno virtual y guarda la salida
en `tareas.log`. No escribas el comando largo con `&&` o `>>` directamente en el cron: el filtro de seguridad
de cPanel lo rechaza mostrando un falso aviso de «Your login session has expired».

Con esto el flujo queda automático: **foto en Drive → en ≤ 5 min aparece la ficha en la bandeja**.
Sin `--drive`, solo hace los reintentos (las fotos de Drive se traen con el botón *Sincronizar Drive*).
Si una ejecución sigue trabajando cuando llega la siguiente, la nueva no hace nada.

## 7. Actualizar a una versión nueva

1. Sube y extrae el nuevo zip en `/home/USUARIO/gusanito` (reemplazando archivos). **No** borres `.env`, `secrets/` ni `data/`.
2. Si cambió `requirements.txt`, vuelve a ejecutar **Run Pip Install**.
3. **Restart** en Setup Python App.

## 8. Copias de seguridad

Todo lo importante está en `/home/USUARIO/gusanito/data/` (base de datos y fotos). Un cron diario de ejemplo
(3:00 a. m.) que guarda una copia segura de la base:

```bash
cd /home/USUARIO/gusanito && /home/USUARIO/virtualenv/gusanito/3.11/bin/python -c "import sqlite3; sqlite3.connect('data/gusanito.db').backup(sqlite3.connect('data/copia_gusanito.db'))"
```

Además, el backup general de cPanel incluye la carpeta de inicio. Descarga de vez en cuando `data/` a tu PC.

## Problemas frecuentes

| Síntoma | Qué revisar |
|---|---|
| `RecursionError` en `stderr.log` o en `diagnostico.py` | cPanel reemplazó `passenger_wsgi.py` (paso 3.3): vuelve a subir el del paquete. |
| Se ve «It works!» o una página vacía | Paso 3.3 (passenger_wsgi.py del paquete) y 3.4 (`index.html` en la carpeta del dominio). |
| Error 500 / «Web application could not be started» | `passenger.log`: casi siempre falta una dependencia (paso 4) o hay un error en el `.env`. |
| No llegan los libros de Drive solos | Revisa `tareas.log` y que el cron use la ruta del Python del entorno virtual (paso 6). |
| No puedo iniciar sesión tras activar https | Que `GL_COOKIE_SECURE=1` solo esté puesto cuando el sitio abre con `https://`. |
| Cambié el `.env` y no pasa nada | Hay que pulsar **Restart** en Setup Python App. |
