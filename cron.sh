#!/bin/bash
# Tarea del cron de cPanel (cada 5 minutos): reintentos, limpieza y sincronización con Drive.
# En Cron Jobs basta con el comando:  /bin/bash /home/USUARIO/<carpeta-de-la-app>/cron.sh
# (cPanel rechaza comandos con && o >> en el cron mostrando un falso «session expired»).
# Funciona con cualquier nombre de carpeta: cPanel crea el entorno de Python en
# ~/virtualenv/<nombre-de-la-carpeta>/<versión>/, así que se busca con ese mismo nombre.
cd "$(dirname "$0")" || exit 1
APP=$(basename "$PWD")
PY=$(ls -d "$HOME/virtualenv/$APP"/*/bin/python 2>/dev/null | tail -n 1)
if [ ! -x "$PY" ]; then
  echo "$(date "+%Y-%m-%d %H:%M") · no encuentro el Python de la app en ~/virtualenv/$APP (¿se creó la app en Setup Python App?)" >> tareas.log
  exit 1
fi
"$PY" -m app.tareas --drive >> tareas.log 2>&1
