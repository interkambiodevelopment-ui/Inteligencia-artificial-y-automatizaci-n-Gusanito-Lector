"""Administración de usuarios desde la consola.

    python -m app.usuarios crear <usuario> [--admin]   (pide la contraseña dos veces;
                                                        el primer usuario siempre es administrador)
    python -m app.usuarios cambiar <usuario>    (nueva contraseña; cierra sus sesiones)
    python -m app.usuarios borrar <usuario>
    python -m app.usuarios listar
"""
import argparse
import getpass
import sys

from . import auth, db


def _pedir_password() -> str:
    p1 = getpass.getpass("Contraseña (mínimo 8 caracteres): ")
    p2 = getpass.getpass("Repite la contraseña: ")
    if p1 != p2:
        sys.exit("Las contraseñas no coinciden")
    return p1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.usuarios", description="Usuarios de Gusanito Lector")
    ap.add_argument("accion", choices=["crear", "cambiar", "borrar", "listar"])
    ap.add_argument("usuario", nargs="?")
    ap.add_argument("--admin", action="store_true", help="con permiso para administrar usuarios desde la web")
    a = ap.parse_args(argv)
    db.init()
    try:
        if a.accion == "listar":
            us = auth.listar_usuarios()
            print("\n".join(f"{u['usuario']}{'  [admin]' if u['admin'] else ''}  (creado {u['creado'][:10]})" for u in us)
                  or "No hay usuarios todavía.")
            return
        if not a.usuario:
            sys.exit("Indica el nombre de usuario")
        if a.accion == "crear":
            auth.crear_usuario(a.usuario, _pedir_password(), admin=a.admin)
            print(f"Usuario «{a.usuario.strip().lower()}» creado.")
        elif a.accion == "cambiar":
            auth.cambiar_password(a.usuario, _pedir_password())
            print("Contraseña cambiada; sus sesiones abiertas se cerraron.")
        elif a.accion == "borrar":
            auth.borrar_usuario(a.usuario)
            print("Usuario borrado.")
    except ValueError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
