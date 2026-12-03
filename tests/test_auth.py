"""Inicio de sesión: todo exige usuario y contraseña salvo la pantalla de login."""
import pytest
from fastapi.testclient import TestClient

from app import auth, config, db, usuarios


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(config, "AUTH", True)
    monkeypatch.setattr(config, "LOGIN_INTENTOS", 3)
    auth._fallos.clear()
    from app.main import app  # crea las tablas si es la primera prueba

    with db.conn() as c:
        c.execute("DELETE FROM usuarios")
        c.execute("DELETE FROM sesiones")

    return TestClient(app)


def entrar(c, usuario="maria", password="clave-segura-1"):
    return c.post("/api/login", json={"usuario": usuario, "password": password})


def test_sin_sesion_todo_esta_cerrado(cliente):
    r = cliente.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    for ruta in ("/api/books", "/api/config", "/api/photos/1", "/api/export.csv"):
        assert cliente.get(ruta).status_code == 401, ruta
    assert cliente.post("/api/drive/sync").status_code == 401
    assert cliente.get("/static/index.html", follow_redirects=False).status_code == 303
    assert cliente.get("/login").status_code == 200  # la pantalla de login sí se ve


def test_sin_usuarios_avisa_como_crearlos(cliente):
    r = entrar(cliente)
    assert r.status_code == 401 and "python -m app.usuarios crear" in r.json()["detail"]


def test_login_correcto_y_salir(cliente):
    auth.crear_usuario("Maria", "clave-segura-1")
    r = entrar(cliente, "MARIA ")  # sin distinguir mayúsculas ni espacios
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert cliente.get("/api/me").json()["usuario"] == "maria"
    assert cliente.get("/api/books").status_code == 200
    assert cliente.get("/login", follow_redirects=False).status_code == 303  # ya tiene sesión
    cliente.post("/api/logout")
    assert cliente.get("/api/books").status_code == 401


def test_contrasena_incorrecta_y_bloqueo(cliente):
    auth.crear_usuario("maria", "clave-segura-1")
    for _ in range(3):
        assert entrar(cliente, password="otra-cosa").json()["detail"] == "Usuario o contraseña incorrectos"
    r = entrar(cliente)  # aunque ahora sea la correcta: bloqueado
    assert r.status_code == 429
    auth._fallos.clear()  # pasados los 15 minutos
    assert entrar(cliente).status_code == 200


def test_contrasenas_cifradas_y_sesiones_hasheadas(cliente):
    auth.crear_usuario("maria", "clave-segura-1")
    token = entrar(cliente).cookies.get(auth.COOKIE) or cliente.cookies.get(auth.COOKIE)
    with db.conn() as c:
        h = c.execute("SELECT hash FROM usuarios").fetchone()[0]
        t = c.execute("SELECT token_hash FROM sesiones").fetchone()[0]
    assert "clave-segura-1" not in h and h.startswith("scrypt$")
    assert t != token  # en la base no queda el token, solo su hash


def test_cambiar_contrasena_cierra_sesiones(cliente):
    auth.crear_usuario("maria", "clave-segura-1")
    entrar(cliente)
    auth.cambiar_password("maria", "nueva-clave-22")
    assert cliente.get("/api/books").status_code == 401
    assert entrar(cliente, password="clave-segura-1").status_code == 401
    assert entrar(cliente, password="nueva-clave-22").status_code == 200


def test_validaciones_de_usuarios(cliente):
    with pytest.raises(ValueError):
        auth.crear_usuario("corta", "1234567")
    auth.crear_usuario("maria", "clave-segura-1")
    with pytest.raises(ValueError):
        auth.crear_usuario("MARIA", "clave-segura-2")
    with pytest.raises(ValueError):
        auth.borrar_usuario("nadie")


def test_comando_de_consola(cliente, monkeypatch, capsys):
    claves = iter(["clave-segura-1", "clave-segura-1"])
    monkeypatch.setattr(usuarios.getpass, "getpass", lambda _msg: next(claves))
    auth.crear_usuario("jefe", "clave-segura-9")  # el primero es el administrador
    usuarios.main(["crear", "pedro"])
    usuarios.main(["listar"])
    assert "pedro" in capsys.readouterr().out
    assert entrar(cliente, "pedro").status_code == 200
    usuarios.main(["borrar", "pedro"])
    assert cliente.get("/api/books").status_code == 401


# ---------- pantalla «Usuarios» (administradores) ----------
def test_primer_usuario_es_admin_y_el_resto_no(cliente):
    auth.crear_usuario("jefe", "clave-segura-1")
    auth.crear_usuario("maria", "clave-segura-2")
    roles = {u["usuario"]: u["admin"] for u in auth.listar_usuarios()}
    assert roles == {"jefe": True, "maria": False}


def test_admin_gestiona_usuarios_desde_la_web(cliente):
    auth.crear_usuario("jefe", "clave-segura-1")
    entrar(cliente, "jefe")
    assert cliente.get("/api/me").json() == {"usuario": "jefe", "admin": True, "auth": True}
    r = cliente.post("/api/usuarios", json={"usuario": "Maria", "password": "clave-segura-2"})
    assert r.status_code == 200 and {"usuario": "maria", "admin": False} .items() <= next(u for u in r.json() if u["usuario"] == "maria").items()
    assert cliente.post("/api/usuarios", json={"usuario": "x", "password": "clave-segura-2"}).status_code == 400
    assert cliente.post("/api/usuarios", json={"usuario": "pepe", "password": "corta"}).status_code == 400
    assert cliente.put("/api/usuarios/maria", json={"admin": True}).status_code == 200
    assert cliente.put("/api/usuarios/maria", json={"password": "nueva-clave-33"}).status_code == 200
    assert cliente.delete("/api/usuarios/maria").status_code == 200
    assert [u["usuario"] for u in cliente.get("/api/usuarios").json()] == ["jefe"]


def test_usuario_normal_no_puede_gestionar(cliente):
    auth.crear_usuario("jefe", "clave-segura-1")
    auth.crear_usuario("maria", "clave-segura-2")
    entrar(cliente, "maria", "clave-segura-2")
    assert cliente.get("/api/me").json()["admin"] is False
    assert cliente.get("/api/usuarios").status_code == 403
    assert cliente.post("/api/usuarios", json={"usuario": "pepe", "password": "clave-segura-3"}).status_code == 403
    assert cliente.put("/api/usuarios/maria", json={"admin": True}).status_code == 403
    assert cliente.delete("/api/usuarios/jefe").status_code == 403


def test_no_se_queda_sin_administrador(cliente):
    auth.crear_usuario("jefe", "clave-segura-1")
    entrar(cliente, "jefe")
    assert cliente.delete("/api/usuarios/jefe").status_code == 400  # a sí mismo
    assert cliente.put("/api/usuarios/jefe", json={"admin": False}).status_code == 400
    with pytest.raises(ValueError):
        auth.borrar_usuario("jefe")  # tampoco desde la consola: es el único admin
    with pytest.raises(ValueError):
        auth.set_admin("jefe", False)


def test_quitar_admin_tiene_efecto_inmediato(cliente):
    auth.crear_usuario("jefe", "clave-segura-1")
    auth.crear_usuario("maria", "clave-segura-2", admin=True)
    entrar(cliente, "maria", "clave-segura-2")
    assert cliente.get("/api/usuarios").status_code == 200
    auth.set_admin("maria", False)  # otro admin le quita el permiso
    assert cliente.get("/api/usuarios").status_code == 403


def test_cambiar_mi_contrasena_conserva_mi_sesion(cliente):
    auth.crear_usuario("jefe", "clave-segura-1")
    entrar(cliente, "jefe")
    r = cliente.post("/api/me/password", json={"actual": "mal", "nueva": "nueva-clave-44"})
    assert r.status_code == 400 and "actual" in r.json()["detail"]
    assert cliente.post("/api/me/password", json={"actual": "clave-segura-1", "nueva": "nueva-clave-44"}).status_code == 200
    assert cliente.get("/api/books").status_code == 200  # sigue dentro
    otro = TestClient(cliente.app)
    assert entrar(otro, "jefe", "clave-segura-1").status_code == 401
    assert entrar(otro, "jefe", "nueva-clave-44").status_code == 200


def test_admin_inicial_desde_env(cliente, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_USUARIO", "Admin")
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "clave-inicial-1")
    assert "creado" in auth.crear_admin_inicial()
    assert auth.listar_usuarios()[0]["admin"] is True
    assert auth.crear_admin_inicial() is None  # ya hay usuarios: no hace nada aunque cambie el .env
    assert entrar(cliente, "admin", "clave-inicial-1").status_code == 200
