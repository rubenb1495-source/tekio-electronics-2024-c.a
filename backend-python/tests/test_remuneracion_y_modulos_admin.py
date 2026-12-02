from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.main import app  # noqa: E402
from app.modelos import RolUsuario, Sucursal, Usuario  # noqa: E402
from app.modelos_finanzas import EstadoVenta, Venta, VentaDetalle  # noqa: E402
from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from app.seguridad import crear_token_acceso  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _sesion():
    return next(app.dependency_overrides[obtener_bd]())


def test_doble_escala_comisiones_y_rbac_4_modulos_admin(
    cliente: TestClient,  # noqa: F811
) -> None:
    esc = _preparar_escenario_base(cliente)
    h_dir = esc["headers_dir"]
    hoy = obtener_fecha_hoy()

    bd = _sesion()
    try:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        suc_id = suc.id
    finally:
        bd.close()

    # 1. Guardar y leer sueldo_base_usd, comision_pasillo_pct y comision_leads_pct en ASESORA, ENCARGADO y LIDER_VENTAS
    casos_roles = [
        ("Asesora Doble Escala", "ASESORA", "ASESOR", 200.0, 1.0, 8.0),
        ("Encargado Doble Escala", "ENCARGADO", "LIDER_ENCARGADO", 350.0, 1.5, 5.0),
        ("Lider Doble Escala", "LIDER_VENTAS", "LIDER_ENCARGADO", 450.0, 2.0, 6.0),
    ]
    creados: dict[str, dict] = {}
    for nombre, rol, cat, sueldo, pasillo_pct, leads_pct in casos_roles:
        r = cliente.post(
            "/api/finanzas/nomina/nuevo-ingreso",
            headers=h_dir,
            json={
                "nombre": nombre,
                "cedula": f"V-28{int(sueldo)}999",
                "rol": rol,
                "cargo": rol,
                "categoria_laboral": cat,
                "sucursal_id": suc_id,
                "sueldo_base_usd": sueldo,
                "comision_pasillo_pct": pasillo_pct,
                "comision_leads_pct": leads_pct,
            },
        )
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["compensacion"]["sueldo_base_usd"] == sueldo
        assert data["compensacion"]["comision_pasillo_pct"] == pasillo_pct
        assert data["compensacion"]["comision_leads_pct"] == leads_pct
        creados[rol] = data

    # Verificar lectura en listado de empleados
    r_emps = cliente.get("/api/finanzas/nomina/empleados", headers=h_dir)
    assert r_emps.status_code == 200
    emp_asesora = next(e for e in r_emps.json() if e["usuario_id"] == creados["ASESORA"]["usuario_id"])
    assert emp_asesora["sueldo_base_usd"] == 200.0
    assert emp_asesora["comision_pasillo_pct"] == 1.0
    assert emp_asesora["comision_leads_pct"] == 8.0

    # 2. Sembrar 2 ventas para ASESORA (Pasillo $500 => 1% = $5.00; Lead $500 => 8% = $40.00; Total = $45.00)
    asesora_uid = creados["ASESORA"]["usuario_id"]
    lider_uid = creados["LIDER_VENTAS"]["usuario_id"]
    bd = _sesion()
    try:
        u_as = bd.query(Usuario).filter(Usuario.id == asesora_uid).first()
        u_as.tiene_acceso = True
        u_lid = bd.query(Usuario).filter(Usuario.id == lider_uid).first()
        u_lid.tiene_acceso = True
        bd.flush()

        h_asesora = {"Authorization": f"Bearer {crear_token_acceso(u_as)}"}
        h_lider = {"Authorization": f"Bearer {crear_token_acceso(u_lid)}"}

        v_pas = Venta(
            numero_venta="N-ESC-001",
            sucursal_id=suc_id,
            fecha=hoy,
            asesor_id=asesora_uid,
            canal_visita="Tienda",
            origen_venta="PASILLO",
            total_promo_usd=Decimal("500.00"),
            total_regular_usd=Decimal("550.00"),
            estado=EstadoVenta.CUADRADA.value,
            creado_por_id=asesora_uid,
        )
        v_lead = Venta(
            numero_venta="N-ESC-002",
            sucursal_id=suc_id,
            fecha=hoy,
            asesor_id=asesora_uid,
            canal_visita="Lead",
            origen_venta="LEAD",
            total_promo_usd=Decimal("500.00"),
            total_regular_usd=Decimal("550.00"),
            estado=EstadoVenta.CUADRADA.value,
            creado_por_id=asesora_uid,
        )
        bd.add_all([v_pas, v_lead])
        bd.flush()
        bd.add_all([
            VentaDetalle(
                venta_id=v_pas.id,
                descripcion="Laptop Pasillo",
                cantidad=1,
                precio_promo_usd=Decimal("500.00"),
                precio_regular_usd=Decimal("550.00"),
            ),
            VentaDetalle(
                venta_id=v_lead.id,
                descripcion="Laptop Lead",
                cantidad=1,
                precio_promo_usd=Decimal("500.00"),
                precio_regular_usd=Decimal("550.00"),
            ),
        ])
        bd.commit()
    finally:
        bd.close()

    # Verificar cálculo dinámico en /api/finanzas/comisiones
    r_com = cliente.get(
        f"/api/finanzas/comisiones?fecha_inicio={hoy.isoformat()}&fecha_fin={hoy.isoformat()}&usuario_id={asesora_uid}",
        headers=h_dir,
    )
    assert r_com.status_code == 200, r_com.text
    rep_as = r_com.json()["comisiones"][0]
    assert rep_as["ventas_pasillo_usd"] == 500.0
    assert rep_as["ventas_leads_usd"] == 500.0
    assert rep_as["total_comision_usd"] == 45.0  # $5 (1%) + $40 (8%)

    # Verificar también en /api/ventas/lider/comisiones
    r_com_lid = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&asesor_id={asesora_uid}",
        headers=h_lider,
    )
    assert r_com_lid.status_code == 200
    assert r_com_lid.json()["totales"]["comision_acumulada_usd"] == 45.0

    # 3. RBAC 200 OK para DIRECCION y 403 Forbidden para roles operativos en los 4 módulos (Fiscal, Laboral, Contable, Auditoría)
    rutas_admin = [
        "/api/finanzas/fiscal/documentos",
        "/api/finanzas/nomina/empleados",
        "/api/finanzas/estados/balance-general",
        "/api/finanzas/auditoria",
    ]
    for ruta in rutas_admin:
        assert cliente.get(ruta, headers=h_dir).status_code == 200, f"DIRECCION falló en {ruta}"
        assert cliente.get(ruta, headers=h_asesora).status_code == 403, f"ASESORA no bloqueada en {ruta}"
        assert cliente.get(ruta, headers=h_lider).status_code == 403, f"LIDER_VENTAS no bloqueado en {ruta}"
