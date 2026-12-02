from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.servicios.nomina_calculo import calcular_nomina_quincena  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def test_nomina_prorrateo_ingreso_egreso_extras_faltas_bloqueo_y_pdf(
    cliente: TestClient,  # noqa: F811
) -> None:
    esc = _preparar_escenario_base(cliente)
    h_admin = esc["headers_dir"]
    insts = cliente.get("/api/finanzas/instrumentos?solo_liquidos=true", headers=h_admin).json()
    inst_id = next(i["id"] for i in insts if i["moneda"] == "USD")

    # 1. Validar fórmula pura directa: $300/mes ($10/día, $1.25/hora), ingreso día 6 Q1 (10 días = $100),
    # 1 día extra (1.0x = $10), 4 horas extras (1.5x = $7.50), 1 día no trabajado (-$10) => Neto = $107.50
    calc_puro = calcular_nomina_quincena(
        sueldo_base_mensual=Decimal("300.00"),
        horas_jornada_diaria=Decimal("8.00"),
        fecha_inicio_q=date(2026, 12, 1),
        fecha_fin_q=date(2026, 12, 15),
        fecha_ingreso=date(2026, 12, 6),
        dias_extras=Decimal("1.00"),
        factor_dia_extra=Decimal("1.00"),
        horas_extras=Decimal("4.00"),
        factor_hora_extra=Decimal("1.50"),
        dias_no_trabajados=Decimal("1.00"),
    )
    assert calc_puro["salario_diario_usd"] == Decimal("10.00")
    assert calc_puro["salario_hora_usd"] == Decimal("1.25")
    assert calc_puro["dias_laborados_prorrateo"] == Decimal("10.00")
    assert calc_puro["es_prorrateado"] is True
    assert calc_puro["monto_prorrateado_usd"] == Decimal("100.00")
    assert calc_puro["monto_dias_extras_usd"] == Decimal("10.00")
    assert calc_puro["monto_horas_extras_usd"] == Decimal("7.50")
    assert calc_puro["monto_descuento_faltas_usd"] == Decimal("10.00")
    assert calc_puro["sueldo_neto_quincena_usd"] == Decimal("107.50")

    # 2. Registrar empleado por API con ingreso el 2026-12-06 y sueldo $300/mes
    r_emp = cliente.post(
        "/api/finanzas/nomina/nuevo-ingreso",
        headers=h_admin,
        json={
            "nombre": "Carlos Prorrateo",
            "cedula": "V-25999111",
            "rol": "ASESORA",
            "cargo": "Asesor Ventas",
            "categoria_laboral": "ASESOR",
            "fecha_ingreso": "2026-12-06",
            "horas_jornada_diaria": 8,
            "salario_base_usd": 300,
            "bono_cestaticket_usd": 0,
        },
    )
    assert r_emp.status_code == 201, r_emp.text
    emp_id = r_emp.json()["empleado_id"]

    # Consultar estado-quincena con novedades en 2026-12-Q1
    r_est = cliente.get(
        f"/api/finanzas/nomina/estado-quincena?empleado_id={emp_id}&quincena=2026-12-Q1"
        "&dias_extras=1&factor_dia_extra=1.0&horas_extras=4&factor_hora_extra=1.5&dias_no_trabajados=1",
        headers=h_admin,
    )
    assert r_est.status_code == 200, r_est.text
    est = r_est.json()
    assert est["dias_laborados_prorrateo"] == 10.0
    assert est["es_prorrateado"] is True
    assert est["monto_prorrateado_usd"] == 100.0
    assert est["monto_dias_extras_usd"] == 10.0
    assert est["monto_horas_extras_usd"] == 7.5
    assert est["monto_descuento_faltas_usd"] == 10.0
    assert est["sueldo_neto_quincena_usd"] == 107.5
    assert est["faltante_sueldo"] == 107.5

    # Pagar el neto prorrateado exacto ($107.50) vía POST /api/finanzas/nomina/pagos
    r_pago = cliente.post(
        "/api/finanzas/nomina/pagos",
        headers=h_admin,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "dias_extras": 1,
            "factor_dia_extra": 1.0,
            "horas_extras": 4,
            "factor_hora_extra": 1.5,
            "dias_no_trabajados": 1,
            "detalle_novedades": "Ingresó 06/12, 1 día extra, 4h extras, faltó 1 día",
            "instrumento_id": inst_id,
            "referencia_pago": "REF-PRORR-001",
            "fecha_pago": "2026-12-15",
        },
    )
    assert r_pago.status_code == 201, r_pago.text
    pago_data = r_pago.json()
    assert pago_data["monto_usd"] == 107.5
    assert pago_data["sueldo_neto_quincena_usd"] == 107.5
    comp_id = pago_data["comprobante_id"]

    # 3. Verificar bloqueo 400 al intentar pagar más sueldo en 2026-12-Q1 (100% cubierta)
    r_dup = cliente.post(
        "/api/finanzas/nomina/pagos",
        headers=h_admin,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "monto_usd": 20,
            "instrumento_id": inst_id,
            "referencia_pago": "REF-DUP-001",
            "fecha_pago": "2026-12-15",
        },
    )
    assert r_dup.status_code == 400

    # Pero ADELANTO_SUELDO sí debe permitirse (201)
    r_adl = cliente.post(
        "/api/finanzas/nomina/pagos",
        headers=h_admin,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "ADELANTO_SUELDO",
            "quincena": "2026-12-Q1",
            "monto_usd": 25,
            "instrumento_id": inst_id,
            "referencia_pago": "REF-ADL-001",
            "fecha_pago": "2026-12-15",
        },
    )
    assert r_adl.status_code == 201, r_adl.text

    # 4. Comprobante PDF 200 OK
    r_pdf = cliente.get(f"/api/finanzas/nomina/pagos/{comp_id}/comprobante-pdf", headers=h_admin)
    assert r_pdf.status_code == 200
    assert "application/pdf" in r_pdf.headers.get("content-type", "")
    assert r_pdf.content.startswith(b"%PDF")

    # 5. Empleado con fecha_egreso a mitad de quincena (egreso 2026-12-10 en Q1 => 10 días = $100.00)
    r_emp_eg = cliente.post(
        "/api/finanzas/nomina/nuevo-ingreso",
        headers=h_admin,
        json={
            "nombre": "Maria Egreso",
            "cedula": "V-25999222",
            "rol": "ASESORA",
            "cargo": "Asesora",
            "categoria_laboral": "ASESOR",
            "fecha_ingreso": "2026-01-10",
            "fecha_egreso": "2026-12-10",
            "horas_jornada_diaria": 8,
            "salario_base_usd": 300,
            "bono_cestaticket_usd": 0,
        },
    )
    assert r_emp_eg.status_code == 201, r_emp_eg.text
    emp_eg_id = r_emp_eg.json()["empleado_id"]

    r_est_eg = cliente.get(
        f"/api/finanzas/nomina/estado-quincena?empleado_id={emp_eg_id}&quincena=2026-12-Q1",
        headers=h_admin,
    )
    assert r_est_eg.status_code == 200
    est_eg = r_est_eg.json()
    assert est_eg["dias_laborados_prorrateo"] == 10.0
    assert est_eg["es_prorrateado"] is True
    assert est_eg["monto_prorrateado_usd"] == 100.0
    assert est_eg["sueldo_neto_quincena_usd"] == 100.0
