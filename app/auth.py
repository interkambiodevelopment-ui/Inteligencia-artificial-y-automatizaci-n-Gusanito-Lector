"""Acceso con usuario y contraseña.

- Contraseñas guardadas con scrypt (sal aleatoria por usuario); nunca en texto plano.
- Sesión: cookie HttpOnly con un token aleatorio; en la base solo se guarda su hash SHA-256,
  así que robar la base no permite entrar con las sesiones abiertas.
- Tras GL_LOGIN_INTENTOS intentos fallidos seguidos (usuario + IP), se bloquea 15 minutos.
- Los usuarios se administran desde la web (pantalla «Usuarios», solo administradores) o
  desde la consola: python -m app.usuarios crear <usuario> [--admin]
- El primer usuario que se crea siempre es administrador, y nunca puede quedar el sistema
  sin al menos un administrador.
"""
import hashlib
import hmac
import re
import secrets
import time

from . import config, db

COOKIE = "gl_sesion"
BLOQUEO_SEG = 15 * 60
_fallos: dict = {}  # (ip, usuario) -> [marcas de tiempo de intentos fallidos]


# ---------- contraseñas ----------
def hash_password(password: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=sal, n=2**14, r=8, p=1)
    return f"scrypt${sal.hex()}${h.hex()}"


def check_password(password: str, guardado: str) -> bool:
    try:
        _, sal, h = guardado.split("$")
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(sal), n=2**14, r=8, p=1)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


_HASH_FALSO = hash_password(secrets.token_hex(8))  # para tardar lo mismo si el usuario no existe


# ---------- usuarios ----------
def _validar_password(password: str):
    if len(password or "") < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")


def crear_usuario(usuario: str, password: str, admin: bool = False):
    usuario = (usuario or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,32}", usuario):
        raise ValueError("El usuario debe tener de 3 a 32 caracteres: letras sin tildes, números, punto, guion o guion bajo")
    _validar_password(password)
    with db.conn() as c:
        if c.execute("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)).fetchone():
            raise ValueError(f"El usuario «{usuario}» ya existe")
        primero = c.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone() is None
        c.execute("INSERT INTO usuarios(usuario,hash,creado,admin) VALUES(?,?,?,?)",
                  (usuario, hash_password(password), db.now(), 1 if (admin or primero) else 0))


def _existe(c, usuario: str):
    r = c.execute("SELECT usuario, admin FROM usuarios WHERE usuario=?", (usuario,)).fetchone()
    if not r:
        raise ValueError(f"No existe el usuario «{usuario}»")
    return r


def _admins(c) -> int:
    return c.execute("SELECT COUNT(*) FROM usuarios WHERE admin=1").fetchone()[0]


def cambiar_password(usuario: str, password: str, conservar_token: str = None):
    """Cambia la contraseña y cierra sus sesiones (salvo la sesión desde la que la cambió él mismo)."""
    _validar_password(password)
    usuario = usuario.strip().lower()
    with db.conn() as c:
        _existe(c, usuario)
        c.execute("UPDATE usuarios SET hash=? WHERE usuario=?", (hash_password(password), usuario))
        c.execute("DELETE FROM sesiones WHERE usuario=? AND token_hash<>?",
                  (usuario, _h(conservar_token) if conservar_token else ""))


def cambiar_mi_password(usuario: str, actual: str, nueva: str, token: str):
    with db.conn() as c:
        r = c.execute("SELECT hash FROM usuarios WHERE usuario=?", (usuario,)).fetchone()
    if not r or not check_password(actual or "", r["hash"]):
        raise ValueError("La contraseña actual no es correcta")
    cambiar_password(usuario, nueva, conservar_token=token)


def set_admin(usuario: str, admin: bool):
    usuario = usuario.strip().lower()
    with db.conn() as c:
        r = _existe(c, usuario)
        if r["admin"] and not admin and _admins(c) <= 1:
            raise ValueError("Debe quedar al menos un administrador")
        c.execute("UPDATE usuarios SET admin=? WHERE usuario=?", (1 if admin else 0, usuario))


def borrar_usuario(usuario: str):
    usuario = usuario.strip().lower()
    with db.conn() as c:
        r = _existe(c, usuario)
        if r["admin"] and _admins(c) <= 1:
            raise ValueError("No se puede borrar al único administrador")
        c.execute("DELETE FROM usuarios WHERE usuario=?", (usuario,))
        c.execute("DELETE FROM sesiones WHERE usuario=?", (usuario,))


def listar_usuarios() -> list:
    with db.conn() as c:
        return [{**dict(r), "admin": bool(r["admin"])} for r in c.execute(
            "SELECT usuario, admin, creado, ultimo_acceso FROM usuarios ORDER BY usuario")]


def crear_admin_inicial():
    """Si no hay ningún usuario y el .env trae GL_ADMIN_USUARIO / GL_ADMIN_PASSWORD, crea ese administrador.
    Devuelve un mensaje para la consola, o None si no hizo nada."""
    if hay_usuarios() or not (config.ADMIN_USUARIO and config.ADMIN_PASSWORD):
        return None
    try:
        crear_usuario(config.ADMIN_USUARIO, config.ADMIN_PASSWORD, admin=True)
    except ValueError as e:
        return f"No se pudo crear el administrador inicial: {e}"
    return f"Administrador inicial «{config.ADMIN_USUARIO.lower()}» creado. Ya puedes borrar GL_ADMIN_PASSWORD del .env."


def hay_usuarios() -> bool:
    with db.conn() as c:
        return c.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone() is not None


# ---------- inicio de sesión ----------
class Bloqueado(Exception):
    pass


def _clave(ip: str, usuario: str):
    return (ip or "?", usuario.strip().lower())


def _recientes(clave) -> list:
    ahora = time.time()
    lista = [t for t in _fallos.get(clave, []) if ahora - t < BLOQUEO_SEG]
    _fallos[clave] = lista
    return lista


def login(usuario: str, password: str, ip: str):
    """Devuelve el token de sesión, o None si los datos no son correctos. Lanza Bloqueado tras muchos fallos."""
    clave = _clave(ip, usuario)
    if len(_recientes(clave)) >= config.LOGIN_INTENTOS:
        raise Bloqueado()
    with db.conn() as c:
        r = c.execute("SELECT usuario, hash FROM usuarios WHERE usuario=?", (clave[1],)).fetchone()
    ok = check_password(password, r["hash"] if r else _HASH_FALSO) and r is not None
    if not ok:
        _fallos.setdefault(clave, []).append(time.time())
        return None
    _fallos.pop(clave, None)
    token = secrets.token_urlsafe(32)
    with db.conn() as c:
        c.execute("DELETE FROM sesiones WHERE expira<?", (time.time(),))  # limpieza de sesiones vencidas
        c.execute("INSERT INTO sesiones(token_hash,usuario,expira) VALUES(?,?,?)",
                  (_h(token), r["usuario"], time.time() + config.SESION_DIAS * 86400))
        c.execute("UPDATE usuarios SET ultimo_acceso=? WHERE usuario=?", (db.now(), r["usuario"]))
    return token


def usuario_de(token: str):
    """{"usuario", "admin"} de la sesión, o None. El permiso de admin se lee en cada consulta,
    así que quitarlo tiene efecto inmediato."""
    if not token:
        return None
    with db.conn() as c:
        r = c.execute(
            "SELECT u.usuario, u.admin FROM sesiones s JOIN usuarios u ON u.usuario=s.usuario "
            "WHERE s.token_hash=? AND s.expira>?", (_h(token), time.time())).fetchone()
    return {"usuario": r["usuario"], "admin": bool(r["admin"])} if r else None


def logout(token: str):
    if token:
        with db.conn() as c:
            c.execute("DELETE FROM sesiones WHERE token_hash=?", (_h(token),))


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
