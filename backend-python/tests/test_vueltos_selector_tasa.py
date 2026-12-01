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


def _crear_venta_con_vuelto(
    cliente: TestClient,
    headers: dict[str, str],
    inst_usd_id: int,
    articulo_servicio_id: int,
    tecnico_id: int,
    vuelto_payload: dict,
) -> dict:
    r = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": 1,
            "tecnico_id": tecnico_id,
            "items": [
                {
                    "articulo_id": articulo_servicio_id,
                    "descripcion_servicio": "Servicio técnico prueba vuelto",
                    "cantidad": 1,
                    "precio_pactado_usd": 100.0,
                }
            ],
            "pagos": [
                {
                    "instrumento_id": inst_usd_id,
                    "monto_moneda_origen": 100.0,
                    "referencia": "VTA-VUELTO",
                }
            ],
            "vuelto_pago_movil": vuelto_payload,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_vueltos_selector_tasa_pos_y_panel(cliente: TestClient) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]

    r_tec = cliente.post(
        "/api/usuarios",
        headers=cab_dir,
        json={
            "nombre": "Tecnico Vuelto",
            "correo": "tec.vuelto@tekio.com",
            "clave": "Password123!",
            "rol": "TECNICO",
            "sucursal_id": 1,
        },
    )
    assert r_tec.status_code == 201, r_tec.text
    tecnico_id = r_tec.json()["id"]

    r_art = cliente.post(
        "/api/catalogo",
        headers=cab_dir,
        json={
            "sku": "SRV-VUELTO-01",
            "descripcion": "Servicio de prueba vuelto",
            "tipo": "SERVICIO",
            "precio_promo_usd": 100.0,
            "precio_regular_usd": 100.0,
            "costo_referencia_usd": 0.0,
        },
    )
    assert r_art.status_code == 201, r_art.text
    articulo_servicio_id = r_art.json()["id"]

    r_inst = cliente.get("/api/finanzas/instrumentos", headers=cab_dir)
    assert r_inst.status_code == 200, r_inst.text
    instrumentos = r_inst.json()
    inst_usd = next(i for i in instrumentos if i["moneda"] == "USD")
    inst_bs = next(i for i in instrumentos if i["moneda"] == "BS")

    # 1. Crear venta con vuelto a Tasa BCV ($10)
    _crear_venta_con_vuelto(
        cliente,
        cab_dir,
        inst_usd["id"],
        articulo_servicio_id,
        tecnico_id,
        {
            "tipo_tasa": "BCV",
            "monto_usd": 10.0,
            "banco_destino": "Banesco",
            "telefono_destino": "04141112233",
            "cedula_destino": "V-12345678",
            "cliente_nombre": "Cliente BCV",
        },
    )

    # 2. Crear venta con vuelto Bs exacto (Bs 450 sin calcular USD)
    _crear_venta_con_vuelto(
        cliente,
        cab_dir,
        inst_usd["id"],
        articulo_servicio_id,
        tecnico_id,
        {
            "tipo_tasa": "BS_EXACTO",
            "monto_bs": 450.0,
            "banco_destino": "Mercantil",
            "telefono_destino": "04241112233",
            "cedula_destino": "V-87654321",
            "cliente_nombre": "Cliente Bs Exacto",
        },
    )

    # 3. Listar vueltos: debe exponer tasa_bcv_hoy y tasa_usdt_hoy
    r_list = cliente.get("/api/administracion/vueltos?estado=PENDIENTE", headers=cab_dir)
    assert r_list.status_code == 200, r_list.text
    data = r_list.json()
    assert data["tasa_bcv_hoy"] > 0
    assert data["tasa_usdt_hoy"] > 0

    v_bcv = next(i for i in data["items"] if i["cliente_nombre"] == "Cliente BCV")
    assert round(v_bcv["monto_bs"], 2) == round(10.0 * data["tasa_bcv_hoy"], 2)
    assert "[Tasa BCV]" in v_bcv["nota"]

    v_exacto = next(i for i in data["items"] if i["cliente_nombre"] == "Cliente Bs Exacto")
    assert v_exacto["monto_bs"] == 450.0
    assert v_exacto["monto_usd"] > 0
    assert "[Bs exacto]" in v_exacto["nota"]

    # 4. Pagar vuelto #1 cambiando a BS_EXACTO (Bs 500) desde Panel de Vueltos
    r_pag1 = cliente.patch(
        f"/api/administracion/vueltos/{v_bcv['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_pago_id": inst_bs["id"],
            "referencia_pago": "PM-EXACTO-500",
            "tipo_tasa": "BS_EXACTO",
            "monto_bs_override": 500.0,
        },
    )
    assert r_pag1.status_code == 200, r_pag1.text
    assert r_pag1.json()["monto_bs"] == 500.0
    assert r_pag1.json()["estado"] == "PAGADO"

    # 5. Pagar vuelto #2 usando tasa BCV desde Panel de Vueltos
    r_pag2 = cliente.patch(
        f"/api/administracion/vueltos/{v_exacto['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_pago_id": inst_bs["id"],
            "referencia_pago": "PM-BCV-002",
            "tipo_tasa": "BCV",
        },
    )
    assert r_pag2.status_code == 200, r_pag2.text
    assert r_pag2.json()["estado"] == "PAGADO"
    assert round(r_pag2.json()["monto_bs"], 2) == round(
        v_exacto["monto_usd"] * data["tasa_bcv_hoy"], 2
    )

    # 6. Balance General sigue estrictamente cuadrado ($0.00)
    r_bg = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir)
    assert r_bg.status_code == 200, r_bg.text
    bg = r_bg.json()
    assert bg["cuadrado"] is True
    assert abs(float(bg["diferencia_cuadre_usd"])) < 0.01
