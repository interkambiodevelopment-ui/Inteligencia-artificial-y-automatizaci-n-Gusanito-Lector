# Despliegue en cPanel

Guía para publicar Gusanito Lector en un hosting cPanel con **Setup Python App** (Passenger).

**Instalación actual:** `https://marketplace.agentedepaz.com`, carpeta `/home/agentedepa/marketplace`, Python 3.13.
En los ejemplos, `USUARIO` es el usuario de cPanel, `marketplace` la carpeta de la app y `3.13` la versión de
Python: cámbialos si instalas en otro sitio.

## 0. Antes de empezar

- En cPanel debe existir **Setup Python App** (sección *Software*) con **Python 3.10 o superior**.
- Ten a mano, desde tu PC: el paquete `gusanito_cpanel.zip`, tu archivo `.env` y la carpeta `secrets/`
  (el JSON de la cuenta de servicio de Google Drive).
- El modo local de respaldo usa Tesseract, que en cPanel normalmente **no** está instalado: la app funciona
  igual con las IAs; solo el último recurso (cuando todas las IAs fallan) saldrá más pobre.

## 1. Subir el código (FUERA de public_html)

> **Importante:** la app NO va dentro de `public_html`. Ahí cualquiera podría descargar el `.env`
> (con tus claves), la base de datos y las fotos. La carpeta del dominio en `public_html` solo es la
> «puerta de entrada»: al crear la app, cPanel escribe en su `.htaccess` la redirección hacia la app.

1. **File Manager** → carpeta de inicio (`/home/USUARIO`) → **+ Folder** → `marketplace`.
2. Entra en `marketplace` → **Upload** → sube `gusanito_cpanel.zip`.
3. Clic derecho sobre el zip → **Extract** → en la misma carpeta. Luego borra el zip.
4. Sube también tu `.env` y crea la carpeta `secrets/` con el JSON de Drive dentro
   (activa *Settings → Show Hidden Files* para ver el `.env`).

Debe quedar así:

```
/home/USUARIO/marketplace/
├── app/  static/  passenger_wsgi.py  cron.sh  instalar_cron.py  diagnostico.py  requirements.txt ...
├── .env
└── secrets/cuenta-de-servicio.json
```

## 2. Ajustar el `.env` del servidor

Edita el `.env` desde el File Manager (**Edit**) y revisa:

```ini
# acceso: primer administrador (solo se crea si aún no hay usuarios)
GL_AUTH=1
GL_ADMIN_USUARIO=tu_usuario
GL_ADMIN_PASSWORD=una-clave-temporal-larga
# déjalo en 0 hasta tener https (paso 5), luego 1
GL_COOKIE_SECURE=0
# ruta del JSON de Drive, relativa a la carpeta del proyecto
GOOGLE_APPLICATION_CREDENTIALS=secrets/cuenta-de-servicio.json
```

(`passenger_wsgi.py` ya desactiva el hilo de reintentos interno: en cPanel esa tarea la hace el cron del paso 6.)

## 3. Crear la aplicación Python

1. **Setup Python App** → **Create Application**:
   - **Python version:** la más alta disponible (mínimo 3.10).
   - **Application root:** `marketplace` (solo el nombre de la carpeta).
   - **Application URL:** el dominio, por ejemplo `marketplace.agentedepaz.com`; deja vacío el campo de la derecha.
   - **Application startup file:** `passenger_wsgi.py`
   - **Application Entry point:** `application`
   - Environment variables: vacío (la app lee el `.env`).
2. **Create**.
3. **Al crear la app, cPanel reemplaza `passenger_wsgi.py` por uno de ejemplo** (con `load_source('wsgi', 'passenger_wsgi.py')`
   o «It works!»). Ese archivo se carga a sí mismo y la app no arranca (`RecursionError`).
   **Vuelve a subir el `passenger_wsgi.py` del paquete** (empieza con «Arranque en cPanel») cada vez que crees la app.
4. En la carpeta del dominio (`public_html/marketplace.agentedepaz.com`) **borra o renombra `index.html`**:
   si existe, el servidor muestra ese archivo en vez de la app.

## 4. Instalar las dependencias y entrar

1. En la app, sección **Configuration files**: escribe `requirements.txt` en *«Add another file and press enter»* → **Add**.
2. **Run Pip Install** → `requirements.txt`. Tarda unos minutos; al terminar sale un check verde arriba a la derecha.
   (El aviso naranja «Some modules might be incompatible…» es genérico.)
3. **STOP APP**, espera unos segundos, **START APP**. Abre el dominio: debe aparecer la pantalla de inicio de sesión.
4. Entra con `GL_ADMIN_USUARIO` / `GL_ADMIN_PASSWORD`, cambia la contraseña con el botón **Contraseña** y
   deja vacío `GL_ADMIN_PASSWORD=` en el `.env`.

Los demás usuarios se crean desde el botón **Usuarios** de la propia app.

## 5. HTTPS (obligatorio: la contraseña viaja por internet)

1. **SSL/TLS Status** → marca el dominio → **Run AutoSSL** (gratis). Espera a que aparezca el candado verde.
2. **Domains** → activa **Force HTTPS Redirect** para el dominio.
3. En el `.env`: `GL_COOKIE_SECURE=1` → **STOP APP** y **START APP**.

## 6. Tareas automáticas (cron)

cPanel apaga la app cuando nadie la usa, así que los reintentos, la limpieza de fotos y la **sincronización con
Drive** los hace un cron cada 5 minutos con `cron.sh`. Con esto el flujo queda automático:
**foto en Drive → en ≤ 5 minutos aparece la ficha en la bandeja**, sin pulsar *Sincronizar Drive*.

**Forma recomendada:** en la app → **Execute python script** → `instalar_cron.py` → **Run Script**.
Agrega la línea `*/5 * * * * /bin/bash /home/USUARIO/marketplace/cron.sh` sin tocar las demás tareas de la cuenta
y muestra cómo queda. Ejecutarlo dos veces no duplica nada; para quitarla: `instalar_cron.py --quitar`.

> La página **Cron Jobs** de cPanel puede fallar con un falso aviso *«Your login session has expired»* al guardar
> (así pasó en este hosting). Si funciona en el tuyo, el comando es simplemente
> `/bin/bash /home/USUARIO/marketplace/cron.sh` cada 5 minutos. No escribas comandos con `&&` o `>>` ahí.

`cron.sh` entra en la carpeta, busca el Python del entorno virtual (`~/virtualenv/<carpeta>/<versión>/`, sirve
con cualquier nombre de carpeta) y guarda la salida en `tareas.log`. Ese archivo solo se escribe cuando trae libros
nuevos, reintenta alguno o hay un error. Si una ejecución sigue trabajando cuando llega la siguiente, la nueva no hace nada.

## 7. Actualizar a una versión nueva

1. Sube y extrae el nuevo zip en la carpeta de la app (reemplazando archivos), o sube solo los archivos que cambiaron.
   **No** borres `.env`, `secrets/` ni `data/`.
2. Si cambió `requirements.txt`, vuelve a ejecutar **Run Pip Install**.
3. **STOP APP** y **START APP**. Recarga la página con **Ctrl+F5**.

## 8. Cambiar el nombre de la carpeta de la app

El nombre de la carpeta no lo ve nadie, pero cPanel lo usa en tres sitios (la app, su entorno de Python y el cron).
Para renombrarla:

1. Desde la app actual: **Execute python script** → `instalar_cron.py --quitar`.
2. **DESTROY** la app (no borra tus archivos, el `.env` ni `data/`).
3. Renombra la carpeta en el File Manager.
4. Crea la app de nuevo con el nuevo *Application root* (paso 3, **incluido volver a subir `passenger_wsgi.py`**)
   y repite el paso 4 (**Run Pip Install**, STOP/START).
5. **Execute python script** → `instalar_cron.py`.

## 9. Copias de seguridad

Todo lo importante está en la carpeta `data/` de la app (base de datos `gusanito.db` y fotos).
El backup general de cPanel (*Backup*) incluye la carpeta de inicio. Además, descarga de vez en cuando
`data/` a tu PC (clic derecho → *Compress* → descarga el zip).

## Diagnóstico

Si la página no carga o se queda «cargando»: en la app → **Execute python script** → `diagnostico.py` → **Run Script**.
Mide la carga de bibliotecas, revisa que la base no esté bloqueada y simula visitas sin pasar por el navegador
(no modifica nada). Los errores de arranque quedan en `stderr.log`, dentro de la carpeta de la app.

## Problemas frecuentes

| Síntoma | Qué revisar |
|---|---|
| `RecursionError` en `stderr.log` o en `diagnostico.py` | cPanel reemplazó `passenger_wsgi.py` (paso 3.3): vuelve a subir el del paquete. |
| Se ve «It works!» o una página vacía | Paso 3.3 (`passenger_wsgi.py`) y 3.4 (`index.html` en la carpeta del dominio). |
| `No module named …` en `stderr.log` | Falta instalar dependencias (paso 4). |
| La página se queda cargando sin errores | Usa el `passenger_wsgi.py` actual del paquete (crea el puente a2wsgi en cada proceso) y haz STOP/START. Luego `diagnostico.py`. |
| Falso «Your login session has expired» al crear el cron | Usa `instalar_cron.py` (paso 6). |
| No llegan los libros de Drive solos | Revisa `tareas.log` y que el cron esté instalado (`instalar_cron.py` muestra el crontab). |
| No puedo iniciar sesión tras activar https | `GL_COOKIE_SECURE=1` solo cuando el sitio abre con `https://`. |
| La primera visita tarda unos segundos | Normal: cPanel apaga la app tras un rato sin uso y la vuelve a arrancar. |
| Cambié el `.env` y no pasa nada | Hay que pulsar **STOP APP** y **START APP**. |
