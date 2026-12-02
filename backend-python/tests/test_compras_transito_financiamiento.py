from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _obtener_balance(cli: TestClient, headers: dict[str, str]) -> dict:
    r = cli.get("/api/finanzas/estados/balance-general", headers=headers)
    assert r.status_code == 200, r.text
    bg = r.json()
    assert bg["cuadrado"] is True, f"Balance descuadrado: {bg}"
    assert abs(float(bg["diferencia_cuadre_usd"])) < 0.01
    return bg


def _saldo_cuenta(bg: dict, codigo: str) -> float:
    for grupo in ("activos", "pasivos", "patrimonio"):
        for item in bg.get(grupo, []):
            if item.get("codigo") == codigo:
                return float(item.get("saldo_usd", 0))
    return 0.0


def test_compra_en_transito_con_financiamiento_mixto_y_recepcion(cliente: TestClient) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]

    # 1. Crear un préstamo activo para vincularlo a la compra
    r_pr = cliente.post(
        "/api/finanzas/prestamos",
        headers=cab,
        json={
            "acreedor": "EFRAIN TEST",
            "monto_principal_usd": 2000,
            "tasa_interes_anual_pct": 12,
            "plazo_meses": 6,
            "fecha_inicio": "2026-10-06",
            "notas": "Préstamo para compra internacional",
        },
    )
    assert r_pr.status_code == 201, r_pr.text
    prestamo_id = r_pr.json()["id"]

    insts = cliente.get("/api/finanzas/instrumentos", headers=cab).json()
    inst_usd = next(i for i in insts if i["moneda"] == "USD" and i.get("activo", True))

    bg_antes = _obtener_balance(cliente, cab)
    inv_disp_antes = float(bg_antes["activos"]["inventario_equipos_usd"])
    cxp_antes = float(bg_antes["pasivos"]["cxp_proveedores_usd"])

    # 2. Registrar compra NO recibida (EN_TRANSITO) con pago mixto:
    # Mercancía $2,500 + Aduana $300 = $2,800 total
    # Financiamiento: $2,000 Préstamo + $500 Contado Banco + $300 Crédito Aduana
    r_cmp = cliente.post(
        "/api/logistica/compras",
        headers=cab,
        json={
            "origen": "IMPORTACION",
            "fecha": "2026-10-06",
            "factura_orden": "ORD-TRANSITO-001",
            "monto_mercancia_usd": 2500,
            "aduana_usd": 300,
            "recibida": False,
            "equipos": [
                {
                    "serial": "TR-TEST-001",
                    "modelo": "Dell Latitude 7420",
                    "costo_compra_usd": 1250,
                    "precio_promo_usd": 1600,
                },
                {
                    "serial": "TR-TEST-002",
                    "modelo": "Dell Latitude 7420",
                    "costo_compra_usd": 1250,
                    "precio_promo_usd": 1600,
                },
            ],
            "pagos_compra": [
                {"tipo": "PRESTAMO", "prestamo_id": prestamo_id, "monto_usd": 2000},
                {
                    "tipo": "CONTADO",
                    "instrumento_id": inst_usd["id"],
                    "monto_usd": 500,
                    "referencia": "REF-TEKIO-500",
                },
                {"tipo": "CREDITO", "monto_usd": 300, "descripcion": "Aduana pendiente"},
            ],
        },
    )
    assert r_cmp.status_code == 201, r_cmp.text
    data = r_cmp.json()
    assert data["estado"] == "EN_TRANSITO"
    assert data["aduana_usd"] == 300.0
    assert data["saldo_pendiente_usd"] == 300.0
    assert "EFRAIN TEST" in data["nota"]
    assert "Aduana pendiente" in data["nota"]
    compra_id = data["id"]

    # Verificar Balance General: inventario_en_transito_usd == $2,800; inventario_equipos_usd sin cambios; cxp +$300
    bg_transito = _obtener_balance(cliente, cab)
    assert float(bg_transito["activos"]["inventario_en_transito_usd"]) == 2800.0
    assert float(bg_transito["activos"]["inventario_equipos_usd"]) == inv_disp_antes
    assert float(bg_transito["pasivos"]["cxp_proveedores_usd"]) == round(cxp_antes + 300.0, 2)

    # 3. Confirmar recepción física -> reclasifica de Inventario en Tránsito -> Inventario de Equipos
    r_rec = cliente.post(f"/api/logistica/compras/{compra_id}/recibir", headers=cab)
    assert r_rec.status_code == 200, r_rec.text
    assert r_rec.json()["estado"] == "RECIBIDA"
    assert r_rec.json()["equipos_recibidos"] == 2
    assert r_rec.json()["reclasificado_usd"] == 2800.0

    bg_recibida = _obtener_balance(cliente, cab)
    assert float(bg_recibida["activos"]["inventario_en_transito_usd"]) == 0.0
    assert float(bg_recibida["activos"]["inventario_equipos_usd"]) == round(inv_disp_antes + 2800.0, 2)
