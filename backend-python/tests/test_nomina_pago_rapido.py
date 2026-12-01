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
