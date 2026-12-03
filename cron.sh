#!/bin/bash
# Tarea del cron de cPanel (cada 5 minutos): reintentos, limpieza y sincronización con Drive.
# En Cron Jobs basta con el comando:  /bin/bash /home/USUARIO/gusanito/cron.sh
# (cPanel rechaza comandos con && o >> en el cron mostrando un falso «session expired»).
cd "$(dirname "$0")" || exit 1
PY=$(ls -d "$HOME"/virtualenv/gusanito/*/bin/python 2>/dev/null | tail -n 1)
[ -x "$PY" ] || PY=python3
"$PY" -m app.tareas --drive >> tareas.log 2>&1
