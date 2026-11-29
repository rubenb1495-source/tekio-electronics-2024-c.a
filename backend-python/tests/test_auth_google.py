from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.configuracion import configuracion
from app.main import app
from app.modelos import RolUsuario, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.rutas import autenticacion as auth_mod
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno(monkeypatch):
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(configuracion, "GOOGLE_CLIENT_ID", "test-google-client-id.apps.googleusercontent.com")
    app.dependency_overrides[obtener_bd] = _override_bd
    client = TestClient(app)
    yield client, Sesion
    app.dependency_overrides.clear()


def test_login_google_exitoso_actualiza_sub_ultimo_acceso_y_auditoria(entorno, monkeypatch):
    client, Sesion = entorno

    # Simular verificación exitosa de Google (correo en mayúsculas para validar insensibilidad)
    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {
            "email": "DIRECCION@TEKIOELECTRONICS.COM",
            "email_verified": True,
            "sub": "google-sub-123456789",
            "aud": cid,
        },
    )

    resp = client.post("/api/auth/google", json={"credential": "fake-valid-google-id-token-12345"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["token"]
    assert data["access_token"] == data["token"]
    assert data["token_type"] == "bearer"
    assert data["usuario"]["correo"].lower() == "direccion@tekioelectronics.com"
    assert data["usuario"]["ultimo_acceso_en"] is not None

    # Verificar que el JWT emitido sirve para rutas protegidas
    r_perfil = client.get(
        "/api/auth/perfil",
        headers={"Authorization": f"Bearer {data['token']}"},
    )
    assert r_perfil.status_code == 200, r_perfil.text

    # Verificar persistencia de google_sub, ultimo_acceso_en y evento LOGIN_GOOGLE en auditoría
    bd = Sesion()
    usr = bd.query(Usuario).filter(Usuario.correo == "direccion@tekioelectronics.com").first()
    assert usr is not None
    assert usr.google_sub == "google-sub-123456789"
    assert usr.intentos_fallidos_login == 0
    assert usr.ultimo_acceso_en is not None
    audit = (
        bd.query(AuditoriaSistema)
        .filter(AuditoriaSistema.modulo == "SEGURIDAD", AuditoriaSistema.accion == "LOGIN_GOOGLE")
        .first()
    )
    assert audit is not None
    bd.close()


def test_login_google_rechaza_403_si_correo_no_registrado_ni_auto_registro(entorno, monkeypatch):
    client, Sesion = entorno

    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {
            "email": "desconocido@gmail.com",
            "email_verified": True,
            "sub": "google-sub-externo",
        },
    )

    resp = client.post("/api/auth/google", json={"credential": "fake-valid-google-id-token-externo"})
    assert resp.status_code == 403, resp.text
    assert "no está registrado en Tekio Electronics" in resp.json()["detail"]

    # Confirmar que NO se creó ningún usuario nuevo automáticamente
    bd = Sesion()
    assert bd.query(Usuario).filter(Usuario.correo == "desconocido@gmail.com").first() is None
    bd.close()


def test_login_google_rechaza_403_sin_acceso_y_423_bloqueado(entorno, monkeypatch):
    client, Sesion = entorno

    bd = Sesion()
    bd.add(
        Usuario(
            nombre="Asesora Sin Acceso",
            username="sinacceso",
            correo="sinacceso@tekioelectronics.com",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ASESORA.value,
            tiene_acceso=False,
            activo=True,
        )
    )
    bd.add(
        Usuario(
            nombre="Asesora Bloqueada",
            username="bloqueada",
            correo="bloqueada@tekioelectronics.com",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ASESORA.value,
            tiene_acceso=True,
            activo=True,
            cuenta_bloqueada=True,
        )
    )
    bd.commit()
    bd.close()

    # 1. Usuario con tiene_acceso=False -> 403 Forbidden
    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {"email": "sinacceso@tekioelectronics.com", "email_verified": True, "sub": "sub-sa"},
    )
    r_sa = client.post("/api/auth/google", json={"credential": "fake-token-sin-acceso-123"})
    assert r_sa.status_code == 403, r_sa.text

    # 2. Usuario con cuenta_bloqueada=True -> 423 Locked
    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {"email": "bloqueada@tekioelectronics.com", "email_verified": True, "sub": "sub-blq"},
    )
    r_blq = client.post("/api/auth/google", json={"credential": "fake-token-bloqueada-123"})
    assert r_blq.status_code == 423, r_blq.text
    assert "Cuenta bloqueada" in r_blq.json()["detail"]


def test_login_google_rechaza_401_si_token_invalido_o_no_verificado(entorno, monkeypatch):
    client, _Sesion = entorno

    # Token inválido / expirado -> 401
    def _fallar(_cred, _cid):
        raise ValueError("Token expired")

    monkeypatch.setattr(auth_mod, "verificar_id_token_google", _fallar)
    r_inv = client.post("/api/auth/google", json={"credential": "token-invalido-expirado-123"})
    assert r_inv.status_code == 401, r_inv.text

    # Correo no verificado -> 401
    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {
            "email": "direccion@tekioelectronics.com",
            "email_verified": False,
            "sub": "sub-unverified",
        },
    )
    r_unv = client.post("/api/auth/google", json={"credential": "token-correo-no-verificado"})
    assert r_unv.status_code == 401, r_unv.text
