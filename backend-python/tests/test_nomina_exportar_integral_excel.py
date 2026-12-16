from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Usuario
from app.modelos_admin_finanzas import NominaEmpleado
from app.modelos_finanzas import (
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    TipoCuentaPorCobrar,
    Venta,
)
from app.modelos_logistica import Tercero, TipoTercero
from app.seguridad import crear_token_acceso, generar_hash_clave


def _crear_usuario_y_token(bd, *, nombre: str, username: str, rol: str, sucursal_id: int | None = 1) -> tuple[Usuario, dict[str, str]]:
    u = Usuario(
        nombre=nombre,
        username=username,
        correo=f"{username}@tekio.test",
        clave_hash=generar_hash_clave("Clave1234!"),
        rol=rol,
        sucursal_id=sucursal_id,
        activo=True,
        tiene_acceso=True,
    )
    bd.add(u)
    bd.flush()
    tok = crear_token_acceso(u)
    return u, {"Authorization": f"Bearer {tok}"}


def test_exportar_reporte_integral_personal_excel_rbac_y_5_pestanas() -> None:
    with TestClient(app) as cliente:
        _run_test_exportar(cliente)


def _run_test_exportar(cliente: TestClient) -> None:
    suf = uuid.uuid4().hex[:6]
    nombre_ase = f"Asesora Export {suf}"
    with SesionLocal() as bd:
        u_dir, hdr_dir = _crear_usuario_y_token(bd, nombre="Dir Export", username=f"dir_exp_{suf}", rol=RolUsuario.DIRECCION.value)
        u_adm, hdr_adm = _crear_usuario_y_token(bd, nombre="Adm Export", username=f"adm_exp_{suf}", rol=RolUsuario.ADMINISTRACION.value)
        u_ase, hdr_ase = _crear_usuario_y_token(bd, nombre=nombre_ase, username=f"ase_exp_{suf}", rol=RolUsuario.ASESORA.value)
        u_tec, hdr_tec = _crear_usuario_y_token(bd, nombre="Tecnico Export", username=f"tec_exp_{suf}", rol=RolUsuario.TECNICO.value)
        u_lid, hdr_lid = _crear_usuario_y_token(bd, nombre="Lider Export", username=f"lid_exp_{suf}", rol=RolUsuario.LIDER_VENTAS.value)

        emp_ase = NominaEmpleado(
            usuario_id=u_ase.id,
            cedula=f"V-19{suf}",
            cargo="Asesora Comercial",
            categoria_laboral="ASESOR",
            sucursal_id=1,
            salario_base_usd=Decimal("200.00"),
            bono_cestaticket_usd=Decimal("40.00"),
            porcentaje_comision=Decimal("2.00"),
            activo=True,
        )
        bd.add(emp_ase)
        bd.flush()
        emp_ase_id = emp_ase.id

        terc = Tercero(
            tipo=TipoTercero.CLIENTE.value,
            nombre=nombre_ase,
            documento=f"V-19{suf}",
            telefono="04141112233",
        )
        bd.add(terc)
        bd.flush()

        venta_ref = bd.query(Venta.id).order_by(Venta.id.asc()).first()
        venta_ref_id = venta_ref[0] if venta_ref else 1

        cxc_adl = CuentaPorCobrar(
            venta_id=venta_ref_id,
            tipo=TipoCuentaPorCobrar.CLIENTE.value,
            cliente_id=terc.id,
            monto_original_usd=Decimal("50.00"),
            saldo_pendiente_usd=Decimal("30.00"),
            estado=EstadoCuentaPorCobrar.PENDIENTE.value,
            observaciones=f"[ADELANTO SUELDO] Adelanto quincena {nombre_ase}",
            nro_nota_anterior=f"ADL-{suf}",
            fecha_venta_original=date(2026, 12, 5),
        )
        bd.add(cxc_adl)
        bd.commit()

    url = "/api/nomina/exportar-detalle-integral-excel?fecha_desde=2026-12-01&fecha_hasta=2026-12-15&solo_pendientes=true"

    # 1. RBAC estricto: 403 para ASESORA, TECNICO y LIDER_VENTAS
    assert cliente.get(url, headers=hdr_ase).status_code == 403
    assert cliente.get(url, headers=hdr_tec).status_code == 403
    assert cliente.get(url, headers=hdr_lid).status_code == 403

    # 2. 200 OK para ADMINISTRACION y DIRECCION
    r_adm = cliente.get(url, headers=hdr_adm)
    assert r_adm.status_code == 200, r_adm.text
    assert "spreadsheetml.sheet" in r_adm.headers["content-type"]

    r_dir = cliente.get(f"{url}&empleado_id={emp_ase_id}", headers=hdr_dir)
    assert r_dir.status_code == 200, r_dir.text
    wb = load_workbook(io.BytesIO(r_dir.content), data_only=False)

    assert wb.sheetnames == [
        "Resumen a Pagar",
        "Detalle Nómina",
        "Comisiones Ventas",
        "Servicio Técnico y Prep",
        "Adelantos y Por Cobrar",
    ]

    ws1 = wb["Resumen a Pagar"]
    # Fila 5 debe ser Asesora Export con fórmulas de Total Generado (=SUM(D5:F5)) y Neto a Pagar (=G5-H5)
    assert ws1["A5"].value == nombre_ase
    assert float(ws1["D5"].value) == 120.0  # Quincena de ($200 + $40) / 2 = $120
    assert float(ws1["H5"].value) == 30.0   # Saldo pendiente del adelanto
    assert ws1["G5"].value == "=SUM(D5:F5)"
    assert ws1["I5"].value == "=G5-H5"
    # Fila 6 es TOTALES con fórmulas =SUM(...)
    assert ws1["A6"].value == "TOTALES"
    assert str(ws1["I6"].value).startswith("=SUM(")

    ws5 = wb["Adelantos y Por Cobrar"]
    assert ws5["B5"].value == nombre_ase
    assert ws5["C5"].value == "Adelanto Nómina"
    assert float(ws5["E5"].value) == 50.0
    assert float(ws5["F5"].value) == 20.0
    assert float(ws5["G5"].value) == 30.0
    assert str(ws5["G6"].value).startswith("=SUM(")
