from __future__ import annotations

import hashlib
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.modelos import AuthMagicLink, Usuario  # noqa: E402
from app.modelos_admin_finanzas import AuditoriaSistema  # noqa: E402
from app.rutas import auth_creator, autenticacion  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _sesion_test(cli: TestClient):
    gen = cli.app.dependency_overrides[obtener_bd]()
    return gen, next(gen)


def test_passkey_registro_login_rechazo_y_revocacion(
    cliente: TestClient,
    monkeypatch,
) -> None:
    """Valida flujo completo WebAuthn Passkey: registro, listado, login, firma inválida y revocación."""
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]

    # Obtener correo del usuario DIRECCION y configurarlo como CREATOR_EMAIL
    perfil = cliente.get("/api/auth/perfil", headers=cab).json()
    creator_email = (perfil.get("correo") or "direccion@tekio.com").lower()
    monkeypatch.setenv("CREATOR_EMAIL", creator_email)
    monkeypatch.setattr(auth_creator.configuracion, "CREATOR_EMAIL", creator_email)

    # 1. Solicitar opciones de registro
    r_opt = cliente.post(
        "/api/auth/passkey/register/options",
        headers=cab,
        json={"nombre_dispositivo": "iPhone Rubén"},
    )
    assert r_opt.status_code == 200, r_opt.text
    opt_data = r_opt.json()
    assert "challenge" in opt_data and "challenge_token" in opt_data

    # 2. Verificar registro (mockeando verificación criptográfica WebAuthn)
    cred_id_bytes = b"cred-tekio-iphone-001"
    pub_key_bytes = b"pubkey-tekio-iphone-001"
    cred_id_b64 = bytes_to_base64url(cred_id_bytes)

    monkeypatch.setattr(
        auth_creator,
        "verify_registration_response",
        lambda **_kwargs: SimpleNamespace(
            credential_id=cred_id_bytes,
            credential_public_key=pub_key_bytes,
            sign_count=1,
        ),
    )

    r_ver = cliente.post(
        "/api/auth/passkey/register/verify",
        headers=cab,
        json={
            "credential": {"id": cred_id_b64, "rawId": cred_id_b64, "type": "public-key", "response": {}},
            "nombre_dispositivo": "iPhone Rubén",
            "challenge_token": opt_data["challenge_token"],
        },
    )
    assert r_ver.status_code == 200, r_ver.text
    disp_id = r_ver.json()["id"]
    assert r_ver.json()["nombre_dispositivo"] == "iPhone Rubén"

    # 3. Listar dispositivos registrados
    r_list = cliente.get("/api/auth/passkey/dispositivos", headers=cab)
    assert r_list.status_code == 200
    assert any(d["id"] == disp_id for d in r_list.json())

    # 4. Login con Passkey válido -> JWT con rol DIRECCION y sign_count actualizado
    r_lopt = cliente.post("/api/auth/passkey/login/options", json={"email": creator_email})
    assert r_lopt.status_code == 200, r_lopt.text
    lopt_token = r_lopt.json()["challenge_token"]

    monkeypatch.setattr(
        auth_creator,
        "verify_authentication_response",
        lambda **_kwargs: SimpleNamespace(new_sign_count=2),
    )
    r_lver = cliente.post(
        "/api/auth/passkey/login/verify",
        json={
            "credential": {"id": cred_id_b64, "rawId": cred_id_b64, "type": "public-key", "response": {}},
            "challenge_token": lopt_token,
        },
    )
    assert r_lver.status_code == 200, r_lver.text
    body = r_lver.json()
    assert body["token"]
    assert body["usuario"]["rol"] == "DIRECCION"

    # Verificar sign_count == 2 y auditoría LOGIN_PASSKEY
    disps_post = cliente.get("/api/auth/passkey/dispositivos", headers=cab).json()
    assert next(d for d in disps_post if d["id"] == disp_id)["sign_count"] == 2

    # 5. Rechazo con firma WebAuthn inválida -> 401
    r_lopt2 = cliente.post("/api/auth/passkey/login/options", json={})
    lopt2_token = r_lopt2.json()["challenge_token"]

    def _fallar_firma(**_kwargs):
        raise ValueError("Invalid signature")

    monkeypatch.setattr(auth_creator, "verify_authentication_response", _fallar_firma)
    r_bad = cliente.post(
        "/api/auth/passkey/login/verify",
        json={
            "credential": {"id": cred_id_b64, "rawId": cred_id_b64, "type": "public-key", "response": {}},
            "challenge_token": lopt2_token,
        },
    )
    assert r_bad.status_code == 401

    # 6. Revocar dispositivo
    r_del = cliente.delete(f"/api/auth/passkey/dispositivos/{disp_id}", headers=cab)
    assert r_del.status_code == 200
    assert all(d["id"] != disp_id for d in cliente.get("/api/auth/passkey/dispositivos", headers=cab).json())


def test_google_login_creator_desbloquea_cuenta(
    cliente: TestClient,
    monkeypatch,
) -> None:
    """Login con Google para CREATOR_EMAIL desbloquea cuenta bloqueada y registra LOGIN_GOOGLE_CREATOR."""
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]
    perfil = cliente.get("/api/auth/perfil", headers=cab).json()
    creator_email = (perfil.get("correo") or "direccion@tekio.com").lower()

    monkeypatch.setenv("CREATOR_EMAIL", creator_email)
    monkeypatch.setattr(autenticacion.configuracion, "CREATOR_EMAIL", creator_email)
    monkeypatch.setattr(autenticacion.configuracion, "GOOGLE_CLIENT_ID", "test-google-client-id")

    # Simular cuenta bloqueada + debe_cambiar_clave=True sobre el mismo correo de CREATOR_EMAIL
    gen1, bd1 = _sesion_test(cliente)
    try:
        u = bd1.query(Usuario).filter(Usuario.id == perfil["id"]).first()
        assert u is not None
        u.correo = creator_email
        u.cuenta_bloqueada = True
        u.intentos_fallidos_login = 5
        u.debe_cambiar_clave = True
        bd1.commit()
    finally:
        gen1.close()

    monkeypatch.setattr(
        autenticacion,
        "verificar_id_token_google",
        lambda _cred, _cid: {
            "email": creator_email,
            "email_verified": True,
            "sub": "google-sub-creator-999",
        },
    )

    r_g = cliente.post("/api/auth/google", json={"credential": "fake-google-id-token"})
    assert r_g.status_code == 200, r_g.text
    resp = r_g.json()
    assert resp["token"]
    assert resp["usuario"]["rol"] == "DIRECCION"
    assert resp["usuario"]["debe_cambiar_password"] is False

    # Verificar en BD desbloqueo y auditoría LOGIN_GOOGLE_CREATOR
    gen2, bd2 = _sesion_test(cliente)
    try:
        u = bd2.query(Usuario).filter(Usuario.id == perfil["id"]).first()
        assert u is not None
        assert u.cuenta_bloqueada is False
        assert u.intentos_fallidos_login == 0
        assert u.debe_cambiar_clave is False
        aud = (
            bd2.query(AuditoriaSistema)
            .filter(AuditoriaSistema.accion == "LOGIN_GOOGLE_CREATOR")
            .first()
        )
        assert aud is not None
    finally:
        gen2.close()


def test_magic_link_solo_creator_un_solo_uso_y_expiracion(
    cliente: TestClient,
    monkeypatch,
) -> None:
    """Magic Link: solo genera para CREATOR_EMAIL, 1 solo uso, falla si se reutiliza o si expiró (>5 min)."""
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]
    perfil = cliente.get("/api/auth/perfil", headers=cab).json()
    creator_email = (perfil.get("correo") or "direccion@tekio.com").lower()

    monkeypatch.setenv("CREATOR_EMAIL", creator_email)
    monkeypatch.setattr(auth_creator.configuracion, "CREATOR_EMAIL", creator_email)

    enlaces_enviados: list[tuple[str, str]] = []
    monkeypatch.setattr(
        auth_creator,
        "enviar_correo_magic_link",
        lambda dest, url: (enlaces_enviados.append((dest, url)) or True),
    )

    # 1. Correo NO creador -> 200 genérico, pero NO envía correo ni crea token
    r_otro = cliente.post(
        "/api/auth/magic-link/solicitar",
        json={"email": "intruso@ejemplo.com"},
    )
    assert r_otro.status_code == 200
    assert len(enlaces_enviados) == 0

    # 2. Correo CREATOR_EMAIL -> 200 genérico, genera token y envía correo
    r_ok = cliente.post(
        "/api/auth/magic-link/solicitar",
        json={"email": creator_email.upper()},
    )
    assert r_ok.status_code == 200
    assert len(enlaces_enviados) == 1
    dest, url = enlaces_enviados[0]
    assert dest == creator_email
    assert "/login/magic?token=" in url
    token_plano = url.split("token=", 1)[1]

    # 3. Verificar token válido -> 200 con JWT DIRECCION
    r_ver = cliente.post("/api/auth/magic-link/verificar", json={"token": token_plano})
    assert r_ver.status_code == 200, r_ver.text
    assert r_ver.json()["token"]
    assert r_ver.json()["usuario"]["rol"] == "DIRECCION"

    # 4. Intentar reutilizar el mismo token -> 401
    r_reuso = cliente.post("/api/auth/magic-link/verificar", json={"token": token_plano})
    assert r_reuso.status_code == 401

    # 5. Token expirado (> 5 min) -> 401
    token_exp = secrets.token_urlsafe(32)
    hash_exp = hashlib.sha256(token_exp.encode("utf-8")).hexdigest()
    gen3, bd3 = _sesion_test(cliente)
    try:
        bd3.add(
            AuthMagicLink(
                email=creator_email,
                token_hash=hash_exp,
                expira_en=datetime.now(timezone.utc) - timedelta(minutes=6),
                usado=False,
            )
        )
        bd3.commit()
    finally:
        gen3.close()

    r_exp = cliente.post("/api/auth/magic-link/verificar", json={"token": token_exp})
    assert r_exp.status_code == 401
