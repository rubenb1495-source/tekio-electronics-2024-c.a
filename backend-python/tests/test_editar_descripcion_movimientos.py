from __future__ import annotations

from fastapi.testclient import TestClient

from app.modelos_admin_finanzas import AuditoriaSistema, GastoOperativo
from app.modelos_finanzas import Pago
from app.rutas.tasas import obtener_fecha_hoy
from tests.test_fase5 import cliente  # noqa: F401


def _login(cliente: TestClient, correo: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"correo": correo, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_editar_descripcion_gasto_pago_tesoreria_auditoria_y_rbac(
    cliente: TestClient,
) -> None:
    cab_dir = _login(cliente, "direccion@tekioelectronics.com", "Tekio2026!")
    hoy = obtener_fecha_hoy().isoformat()

    insts = cliente.get("/api/finanzas/instrumentos", headers=cab_dir).json()
    inst_usd = next(i for i in insts if i["moneda"] == "USD" and "efectivo" in i["nombre"].lower())

    # 1. Crear gasto operativo de $25
    r_g = cliente.post(
        "/api/finanzas/gastos",
        headers=cab_dir,
        json={
            "fecha": hoy,
            "categoria": "SERVICIOS",
            "descripcion": "Pago internet oficina",
            "monto_origen": 25.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "REF-OLD-01",
        },
    )
    assert r_g.status_code == 201, r_g.text
    gasto_id = r_g.json()["id"]

    # 2. Editar descripción del GASTO (sincroniza GastoOperativo + Pago sin alterar monto)
    r_ed = cliente.patch(
        "/api/finanzas/tesoreria/editar-descripcion",
        headers=cab_dir,
        json={
            "tipo_entidad": "GASTO",
            "entidad_id": gasto_id,
            "descripcion": "Pago internet fibra Tekio Central (diciembre)",
            "referencia": "REF-NEW-99",
        },
    )
    assert r_ed.status_code == 200, r_ed.text
    assert r_ed.json()["ok"] is True

    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        g_bd = bd.query(GastoOperativo).filter(GastoOperativo.id == gasto_id).first()
        assert g_bd is not None
        assert g_bd.descripcion == "Pago internet fibra Tekio Central (diciembre)"
        assert g_bd.referencia_pago == "REF-NEW-99"
        assert float(g_bd.monto_usd) == 25.0

        p_bd = bd.query(Pago).filter(Pago.id == g_bd.pago_egreso_id).first()
        assert p_bd is not None
        assert "Pago internet fibra Tekio Central (diciembre)" in p_bd.nota
        assert p_bd.referencia == "REF-NEW-99"
        assert float(p_bd.usd_nominal) == 25.0
        pago_id = p_bd.id

        aud = (
            bd.query(AuditoriaSistema)
            .filter(
                AuditoriaSistema.accion == "EDITAR_DESCRIPCION_MOVIMIENTO",
                AuditoriaSistema.entidad_id == f"GASTO-{gasto_id}",
            )
            .first()
        )
        assert aud is not None
    finally:
        bd.close()

    # 3. Editar desde PAGO sincroniza también el GastoOperativo vinculado
    r_ed_p = cliente.patch(
        "/api/finanzas/tesoreria/editar-descripcion",
        headers=cab_dir,
        json={
            "tipo_entidad": "PAGO",
            "entidad_id": pago_id,
            "descripcion": "Internet fibra óptica sede principal",
        },
    )
    assert r_ed_p.status_code == 200, r_ed_p.text

    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        g_bd = bd.query(GastoOperativo).filter(GastoOperativo.id == gasto_id).first()
        assert g_bd is not None
        assert g_bd.descripcion == "Internet fibra óptica sede principal"
    finally:
        bd.close()

    # 4. RBAC: ASESORA no puede editar descripciones financieras (403)
    r_u = cliente.post(
        "/api/usuarios",
        headers=cab_dir,
        json={
            "nombre": "Asesora Desc",
            "correo": "asesora_desc@tekioelectronics.com",
            "clave": "Password2026!",
            "rol": "ASESORA",
            "sucursal_id": 2,
        },
    )
    assert r_u.status_code == 201, r_u.text
    cab_as = _login(cliente, "asesora_desc@tekioelectronics.com", "Password2026!")
    r_forb = cliente.patch(
        "/api/finanzas/tesoreria/editar-descripcion",
        headers=cab_as,
        json={
            "tipo_entidad": "PAGO",
            "entidad_id": pago_id,
            "descripcion": "Intento no autorizado",
        },
    )
    assert r_forb.status_code == 403
