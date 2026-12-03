"""Instala la tarea programada (cron) sin usar la página «Cron Jobs» de cPanel.

cPanel → Setup Python App → «Execute python script»: instalar_cron.py
Agrega (una sola vez) la línea que ejecuta cron.sh cada 5 minutos y muestra cómo queda el crontab.
Para quitarla: «Execute python script» con  instalar_cron.py --quitar
"""
import os
import subprocess
import sys

CARPETA = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(CARPETA, "cron.sh")
LINEA = f"*/5 * * * * /bin/bash {SCRIPT}"


def leer() -> str:
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""  # sin crontab todavía


def escribir(contenido: str):
    r = subprocess.run(["crontab", "-"], input=contenido, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"No se pudo guardar el crontab: {r.stderr.strip()}")


actual = leer()
lineas = [l for l in actual.splitlines() if l.strip()]
if "--quitar" in sys.argv:
    nuevas = [l for l in lineas if SCRIPT not in l]
    escribir("\n".join(nuevas) + ("\n" if nuevas else ""))
    print("Tarea de Gusanito Lector quitada.")
elif any(SCRIPT in l for l in lineas):
    print("La tarea ya estaba instalada; no se cambió nada.")
else:
    if not os.path.exists(SCRIPT):
        sys.exit(f"No encuentro {SCRIPT}: sube cron.sh a la carpeta de la app primero.")
    escribir("\n".join(lineas + [LINEA]) + "\n")
    print("Tarea instalada: cada 5 minutos se ejecutará cron.sh.")
print("\nCrontab actual:\n" + (leer() or "(vacío)"))
