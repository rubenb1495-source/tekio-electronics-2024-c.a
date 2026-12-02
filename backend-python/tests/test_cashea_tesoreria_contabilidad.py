from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _obtener_balance(cli: TestClient, headers: dict[str, str]) -> dict:
    r = cli.get("/api/finanzas/estados/balance-general", headers=headers)
    assert r.status_code == 200, r.text
    bg = r.json()
    assert bg["cuadrado"] is True, f"Balance descuadrado: {bg}"
    assert abs(float(bg["diferencia_cuadre_usd"])) < 0.01
    return bg


def test_bloqueo_cashea_en_gastos_compras_y_tesoreria(cliente: TestClient) -> None:
    """Cashea NO es dinero líquido: debe devolverse 400 al usarlo en gastos, compras o traslados."""
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]

    todos = cliente.get("/api/finanzas/instrumentos", headers=cab).json()
    liquidos = cliente.get("/api/finanzas/instrumentos?solo_liquidos=true", headers=cab).json()

    inst_cashea = next(i for i in todos if i["nombre"].lower().startswith("cashea"))
    inst_usd = next(i for i in liquidos if i["moneda"] == "USD" and i.get("es_liquido") is True)

    # Cashea financiado debe venir marcado como no líquido y excluido de ?solo_liquidos=true
    assert inst_cashea["es_liquido"] is False
    assert all(i["id"] != inst_cashea["id"] for i in liquidos)

    # Si existe el banco real "Bnc ... Cashea", debe permanecer líquido
    bnc_cashea = next((i for i in todos if "bnc" in i["nombre"].lower() and "cashea" in i["nombre"].lower()), None)
    if bnc_cashea is not None:
        assert bnc_cashea["es_liquido"] is True
        assert any(i["id"] == bnc_cashea["id"] for i in liquidos)

    # 1. Intentar registrar un gasto operativo usando Cashea -> 400 Bad Request
    r_gasto = cliente.post(
        "/api/finanzas/gastos",
        headers=cab,
        json={
            "fecha": obtener_fecha_hoy().isoformat(),
            "categoria": "SERVICIOS",
            "concepto": "Intento inválido con Cashea",
            "beneficiario": "Proveedor X",
            "instrumento_id": inst_cashea["id"],
            "monto_origen": 50.0,
        },
    )
    assert r_gasto.status_code == 400, f"Esperaba 400 en gasto con Cashea, obtuvo {r_gasto.status_code}: {r_gasto.text}"

    # 2. Intentar registrar una compra/pago a proveedor usando Cashea -> 400 Bad Request
    r_cmp = cliente.post(
        "/api/logistica/compras",
        headers=cab,
        json={
            "origen": "NACIONAL",
            "fecha": obtener_fecha_hoy().isoformat(),
            "factura_orden": "CMP-CASHEA-INV",
            "monto_mercancia_usd": 200.0,
            "recibida": True,
            "equipos": [
                {
                    "serial": "SER-CASHEA-BLOCK-1",
                    "modelo": "HP ProBook",
                    "costo_compra_usd": 200.0,
                    "precio_promo_usd": 300.0,
                }
            ],
            "pagos_compra": [
                {"tipo": "CONTADO", "instrumento_id": inst_cashea["id"], "monto_usd": 200.0}
            ],
        },
    )
    assert r_cmp.status_code == 400, f"Esperaba 400 en compra con Cashea, obtuvo {r_cmp.status_code}: {r_cmp.text}"

    # 3. Intentar un traslado de tesorería usando Cashea como origen -> 400 Bad Request
    r_tes = cliente.post(
        "/api/finanzas/tesoreria",
        headers=cab,
        json={
            "fecha": obtener_fecha_hoy().isoformat(),
            "tipo": "TRANSFERENCIA",
            "instrumento_origen_id": inst_cashea["id"],
            "monto_origen": 100.0,
            "instrumento_destino_id": inst_usd["id"],
            "monto_destino": 100.0,
            "nota": "Intento traslado inválido",
        },
    )
    assert r_tes.status_code == 400, f"Esperaba 400 en tesorería con Cashea, obtuvo {r_tes.status_code}: {r_tes.text}"


def test_venta_cashea_doble_momento_contable_y_balance_cuadrado(cliente: TestClient) -> None:
    """
    Venta Cashea (inicial $100 efectivo + financiado $200 Cashea = $300 total):
    - Momento 1 (Venta): +$100 a caja líquida, +$200 a CxC Cashea (1.1.03), $0 en comisiones 6.3.03,
      Balance General cuadrado y Cierre Diario separando Financiado Cashea (CxC).
    - Momento 2 (Liquidación): +$182 neto a banco líquido (1.1.01), +$18 a 6.3.03, -$200 a 1.1.03,
      Balance General cuadrado y CxC Cashea en $0.
    """
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]

    todos = cliente.get("/api/finanzas/instrumentos", headers=cab).json()
    sucursales = cliente.get("/api/sucursales", headers=cab).json()
    sucursal_id = sucursales[0]["id"]
    inst_cashea = next(i for i in todos if i["nombre"].lower().startswith("cashea"))
    inst_efectivo = next(
        i for i in todos if i["moneda"] == "USD" and i.get("es_liquido") is True and "efectivo" in i["nombre"].lower()
    )

    # Crear artículo tipo SERVICIO en catálogo ($300 regular / $300 promo) para la venta Cashea
    r_cat = cliente.post(
        "/api/catalogo",
        headers=cab,
        json={
            "sku": "SRV-CASHEA-TEST-300",
            "descripcion": "Servicio técnico especializado Cashea",
            "tipo": "SERVICIO",
            "precio_promo_usd": 250.0,
            "precio_regular_usd": 300.0,
        },
    )
    assert r_cat.status_code in (200, 201), r_cat.text
    articulo_id = r_cat.json()["id"]

    usuarios = cliente.get("/api/usuarios", headers=cab).json()
    tecnico_id = next((u["id"] for u in usuarios if u.get("rol") == "TECNICO"), None)
    if tecnico_id is None:
        r_tec = cliente.post(
            "/api/usuarios",
            headers=cab,
            json={
                "nombre": "Tecnico Cashea Test",
                "correo": "tecnico.cashea@tekio.com",
                "clave": "ClaveTest123!",
                "rol": "TECNICO",
                "sucursal_id": sucursal_id,
            },
        )
        assert r_tec.status_code in (200, 201), r_tec.text
        tecnico_id = r_tec.json()["id"]

    bg_antes = _obtener_balance(cliente, cab)
    cajas_antes = float(bg_antes["activos"]["cajas_bancos_usd"])
    cashea_antes = float(bg_antes["activos"]["cashea_por_cobrar_usd"])

    # Momento 1: Emitir venta Cashea ($300 total regular = $100 efectivo inicial + $200 financiado Cashea)
    r_vta = cliente.post(
        "/api/ventas",
        headers=cab,
        json={
            "sucursal_id": sucursal_id,
            "fecha": obtener_fecha_hoy().isoformat(),
            "tecnico_id": tecnico_id,
            "cliente_nombre": "Cliente Cashea Test",
            "cliente_documento": "V-20111222",
            "cliente_telefono": "04141112233",
            "canal_visita": "TIENDA",
            "tipo_entrega": "TIENDA",
            "cashea_numero_orden": "CSH-TEST-9901",
            "items": [
                {
                    "articulo_id": articulo_id,
                    "cantidad": 1,
                    "precio_promo_usd": 250.0,
                    "precio_regular_usd": 300.0,
                }
            ],
            "pagos": [
                {
                    "instrumento_id": inst_efectivo["id"],
                    "monto_moneda_origen": 100.0,
                    "referencia": "EF-INI-100",
                },
                {
                    "instrumento_id": inst_cashea["id"],
                    "monto_moneda_origen": 200.0,
                    "referencia": "CSH-TEST-9901",
                },
            ],
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    # 1a. Balance General después de la venta
    bg_venta = _obtener_balance(cliente, cab)
    cajas_despues = float(bg_venta["activos"]["cajas_bancos_usd"])
    cashea_despues = float(bg_venta["activos"]["cashea_por_cobrar_usd"])

    assert round(cajas_despues - cajas_antes, 2) == 100.00, (
        f"Solo debe sumarse la inicial ($100) a caja líquida; delta={cajas_despues - cajas_antes}"
    )
    assert round(cashea_despues - cashea_antes, 2) == 200.00, (
        f"Debe sumarse $200 a CxC Cashea; delta={cashea_despues - cashea_antes}"
    )

    # 1b. No debe haberse registrado gasto de comisiones Cashea (6.3.03) todavía
    r_asientos = cliente.get("/api/finanzas/contabilidad/asientos", headers=cab)
    assert r_asientos.status_code == 200
    asientos = r_asientos.json()
    assert not any(a.get("modulo_origen") == "CASHEA_DEDUCCIONES" for a in asientos), (
        "No debe existir asiento CASHEA_DEDUCCIONES al emitir la venta"
    )

    # 1c. Conciliación Cashea PENDIENTE coincide exacto con Balance General
    r_conc = cliente.get("/api/finanzas/cashea?estado=PENDIENTE", headers=cab)
    assert r_conc.status_code == 200, r_conc.text
    conc_pend = float(r_conc.json()["kpis"]["financiado_bruto_usd"])
    assert round(conc_pend, 2) == round(cashea_despues, 2)

    # 1d. Cierre Diario separa $100 líquidos recibidos de $200 Financiado Cashea (CxC)
    hoy_str = obtener_fecha_hoy().isoformat()
    r_prev = cliente.get(
        f"/api/finanzas/cierre-caja/preview?fecha={hoy_str}&sucursal_id={sucursal_id}",
        headers=cab,
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert round(float(prev["total_ingresos_usd"]), 2) == 100.00
    assert round(float(prev["total_cashea_usd"]), 2) == 200.00

    # Momento 2: Liquidar la CxC Cashea ($200 bruto -> $182 neto depositado + $18 comisión/impuesto)
    r_cxc = cliente.get("/api/finanzas/cuentas-por-cobrar?tipo=CASHEA&estado=PENDIENTE", headers=cab)
    assert r_cxc.status_code == 200, r_cxc.text
    cxcs_cashea = r_cxc.json()
    assert len(cxcs_cashea) >= 1
    cxc_id = cxcs_cashea[0]["id"]

    # Intentar liquidar hacia el propio instrumento Cashea debe dar 400
    r_liq_bad = cliente.post(
        "/api/finanzas/cashea/liquidar",
        headers=cab,
        json={
            "cuentas_cashea_ids": [cxc_id],
            "instrumento_destino_id": inst_cashea["id"],
            "fecha_pago": obtener_fecha_hoy().isoformat(),
            "comision_usd": 15.0,
            "impuestos_usd": 3.0,
            "referencia": "LIQ-BAD",
        },
    )
    assert r_liq_bad.status_code == 400

    # Liquidar hacia instrumento líquido real
    r_liq = cliente.post(
        "/api/finanzas/cashea/liquidar",
        headers=cab,
        json={
            "cuentas_cashea_ids": [cxc_id],
            "instrumento_destino_id": inst_efectivo["id"],
            "fecha_pago": obtener_fecha_hoy().isoformat(),
            "comision_usd": 15.0,
            "impuestos_usd": 3.0,
            "referencia": "LIQ-CASHEA-OK-01",
        },
    )
    assert r_liq.status_code == 200, r_liq.text
    assert round(float(r_liq.json()["neto_depositado_usd"]), 2) == 182.00

    # Verificar Balance General final tras Momento 2
    bg_final = _obtener_balance(cliente, cab)
    assert round(float(bg_final["activos"]["cajas_bancos_usd"]) - cajas_antes, 2) == 282.00  # 100 inicial + 182 neto
    assert round(float(bg_final["activos"]["cashea_por_cobrar_usd"]), 2) == 0.00
