from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from test_fase5 import (  # noqa: E402
    _preparar_escenario_base,
    cliente,  # noqa: F401
)


def _verificar_balance_cuadrado(cliente: TestClient, headers: dict[str, str]) -> None:
    r = cliente.get("/api/finanzas/estados/balance-general", headers=headers)
    assert r.status_code == 200, r.text
    bg = r.json()
    assert bg["cuadrado"] is True, f"Balance descuadrado: {bg}"
    assert abs(float(bg["diferencia_cuadre_usd"])) < 0.01


def test_nomina_pago_rapido_quincena_y_adelanto(cliente: TestClient) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]

    r_inst = cliente.get("/api/finanzas/instrumentos", headers=cab_dir)
    inst_usd = next(i for i in r_inst.json() if i["moneda"] == "USD")

    # 1. Crear ficha laboral ($300 sueldo + $40 bono -> quincena automática = $170)
    r_emp = cliente.post(
        "/api/finanzas/nomina/empleados",
        headers=cab_dir,
        json={
            "usuario_id": ctx["asesora_id"],
            "cedula": "V-25999888",
            "cargo": "Asesora Comercial",
            "categoria_laboral": "ASESOR",
            "salario_base_usd": 300.0,
            "bono_cestaticket_usd": 40.0,
            "datos_bancarios": "Banesco 0134-0000",
        },
    )
    assert r_emp.status_code == 201, r_emp.text
    emp_id = r_emp.json()["id"]

    # 2. Pago Quincenal automático (sin monto_usd -> calcula $170.00 de la ficha)
    r_qnc = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab_dir,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "QUINCENA",
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "QNC-001",
            "notas": "1ra quincena diciembre",
        },
    )
    assert r_qnc.status_code == 201, r_qnc.text
    qnc = r_qnc.json()
    assert qnc["monto_usd"] == 170.0
    assert qnc["recibo_id"] is not None

    r_pdf = cliente.get(f"/api/finanzas/nomina/recibos/{qnc['recibo_id']}/pdf", headers=cab_dir)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF")
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 3. Adelanto de Sueldo ($50) -> crea CxC [ADELANTO SUELDO] y mantiene Balance cuadrado
    r_adl = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab_dir,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "ADELANTO",
            "monto_usd": 50.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "ADL-001",
            "notas": "Adelanto personal",
        },
    )
    assert r_adl.status_code == 201, r_adl.text
    adl = r_adl.json()
    assert adl["monto_usd"] == 50.0
    assert adl["cxc_id"] is not None
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 4. Préstamo al personal ($100) -> deuda acumulada = $150 ($50 adelanto + $100 préstamo)
    r_pre = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab_dir,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "PRESTAMO",
            "monto_usd": 100.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "PRE-001",
            "notas": "Préstamo médico",
        },
    )
    assert r_pre.status_code == 201, r_pre.text
    assert r_pre.json()["cxc_id"] is not None
    _verificar_balance_cuadrado(cliente, cab_dir)

    r_emps = cliente.get("/api/finanzas/nomina/empleados", headers=cab_dir)
    emp_data = next(e for e in r_emps.json() if e["id"] == emp_id)
    assert emp_data["saldo_prestamos_adelantos_usd"] == 150.0

    # 5. Quincena siguiente (2026-12-Q2) con descuento PARCIAL ($60 de $150 -> neto $110, queda $90)
    r_q_parc = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab_dir,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q2",
            "descuento_deuda_usd": 60.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "QNC-PARC-02",
        },
    )
    assert r_q_parc.status_code == 201, r_q_parc.text
    qp = r_q_parc.json()
    assert qp["monto_bruto_usd"] == 170.0
    assert qp["descuento_deuda_usd"] == 60.0
    assert qp["monto_usd"] == 110.0
    assert qp["nuevo_saldo_deuda_usd"] == 90.0
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 6. Quincena siguiente (2027-01-Q1) con descuento TOTAL ($90 restantes -> neto $80, deuda $0)
    r_q_tot = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab_dir,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2027-01-Q1",
            "descuento_deuda_usd": 90.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "QNC-TOT-03",
        },
    )
    assert r_q_tot.status_code == 201, r_q_tot.text
    qt = r_q_tot.json()
    assert qt["monto_usd"] == 80.0
    assert qt["nuevo_saldo_deuda_usd"] == 0.0
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 7. Rechazar descuento cuando deuda ya es $0 (400 Bad Request)
    r_err = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab_dir,
        json={
            "empleado_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2027-01-Q2",
            "descuento_deuda_usd": 10.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "QNC-ERR-04",
        },
    )
    assert r_err.status_code == 400
