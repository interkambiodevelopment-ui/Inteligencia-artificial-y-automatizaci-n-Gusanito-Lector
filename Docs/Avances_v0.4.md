# Gusanito Lector · Avances del prototipo (v0.4)

**Fecha:** 3 de diciembre de 2026 · **Base:** Avances v0.3 (2 de diciembre de 2026)

## Resumen
Esta versión pone el prototipo en internet. La app ya funciona en **https://marketplace.agentedepaz.com**, con acceso por usuario y contraseña. El flujo quedó automático: se toma la foto con el escáner de Google Drive y, en unos 5 minutos, la ficha aparece sola en la bandeja para revisarla.

## Flujo automático desde el celular
- **Escáner de Google Drive.** El botón de cámara de la app de Drive guarda cada escaneo como PDF. La app ahora lo importa: **un PDF es un libro** y cada página es una foto (portada, contraportada…). Así se juntan varias fotos de un libro sin crear carpetas.
- **Sincronización sola.** Una tarea programada revisa Drive cada 5 minutos, genera las fichas nuevas y reintenta las que quedaron en espera. Ya no hace falta pulsar «Sincronizar Drive», aunque el botón sigue disponible.
- **Fotos procesadas fuera de la vista.** Al terminar la ficha, sus fotos pasan a la subcarpeta «Con ficha» de Drive; a los 30 días van a la papelera de Drive, nunca se borran definitivamente.

## Fichas más completas
- **Título de 99 caracteres como máximo**, el límite de Facebook Marketplace. El formulario muestra un contador (por ejemplo, 84/99) y los títulos largos se recortan sin partir palabras.
- **ISBN impreso.** Muchas fotos de contraportada salen movidas o con el reflejo del plástico y el código de barras no se puede leer. Ahora la IA copia el ISBN impreso en texto. Solo se usa si pasa la verificación del dígito de control, así que un número mal leído nunca entra en la ficha. Con ese ISBN se completan título, autor, editorial, año y precio.

## Acceso seguro
- **Usuario y contraseña** para toda la app (página, datos y fotos). Las contraseñas se guardan cifradas y, tras 5 intentos fallidos, el usuario queda bloqueado 15 minutos.
- **Pantalla «Usuarios»** para administradores: crear usuarios, cambiar contraseñas, dar o quitar permiso de administrador y borrar. Cada persona puede cambiar su propia contraseña.
- **https** activo (certificado gratuito de cPanel).

## Espacio y velocidad
- **Fotos comprimidas.** Se guardan a 2000 px (de 3–6 MB a unos 400 KB), suficiente para el código de barras y la IA.
- **Miniaturas para libros aprobados hace más de 30 días**, para que el servidor no se llene. La ficha no cambia.
- **Respuesta visible.** Al pulsar un botón aparece un indicador de carga y una barra en la parte superior; el botón no se puede pulsar dos veces.
- **Menos espera.** La bandeja y la ficha cargan fotos reducidas (unas 10 veces más livianas) y «Aprobar» hace la mitad de consultas al servidor.

## Despliegue en cPanel
- Publicado con *Setup Python App* (Passenger) en `/home/agentedepa/marketplace`, Python 3.13, fuera de `public_html` para que las claves y los datos no sean accesibles desde la web.
- Se resolvieron tres problemas propios del hosting: la página se quedaba cargando (el servidor copiaba el proceso de la app sin su hilo interno), cPanel reemplaza el archivo de arranque al crear la app, y la página «Cron Jobs» rechazaba la tarea con un falso aviso de sesión vencida.
- Quedaron herramientas para el mantenimiento: `diagnostico.py` (revisa el servidor desde cPanel), `instalar_cron.py` (instala la tarea programada) y la guía paso a paso `DESPLIEGUE_CPANEL.md`.
- Se mantiene SQLite: para una librería es suficiente. Lo importante es la carpeta `data/` (base y fotos), que está en el disco permanente del hosting.

## Documentación
- **Manual de uso** (para el personal, sin conocimientos técnicos) y **Manual técnico** (arquitectura, tecnologías y flujo de las IAs), en formato Word.
- README y guía de despliegue actualizados.

## Pruebas automáticas
Pasan las **62 pruebas** (13 en v0.3). Se agregaron pruebas de PDF, compresión y miniaturas, inicio de sesión y usuarios, ISBN impreso, tareas programadas y arranque en cPanel. Siguen sin usar claves reales ni gastar cuota.

## Pendientes
1. Confirmar con un escaneo real que la sincronización automática cada 5 minutos funciona en el servidor.
2. Confirmar con la cuenta real la limpieza a los 30 días (papelera de Drive); solo se probó con un Drive simulado.
3. Piloto con 50–100 libros para medir los campos aceptados sin cambios y el tiempo por ficha.
4. Cargar el CSV de costos para activar el precio sugerido.
5. Quitar del `.env` el modelo `particle-ai/particle-1:free` de OpenRouter, que ya no existe.
6. Copias de seguridad periódicas de la carpeta `data/` del servidor.
7. Abrir el pull request de la rama `prototipo-fichas-ia` hacia `main`.
