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


def test_apertura_carga_directa_saldos_idempotente_y_balance_cuadrado(cliente: TestClient) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]

    # 1. Estado de apertura debe exponer lista de cajas y bancos activos (sin financiadoras)
    r_est = cliente.get("/api/finanzas/apertura/estado", headers=cab_dir)
    assert r_est.status_code == 200, r_est.text
    est = r_est.json()
    assert len(est["instrumentos"]) >= 2
    inst_usd = next(i for i in est["instrumentos"] if i["moneda"] == "USD")
    inst_bs = next(i for i in est["instrumentos"] if i["moneda"] == "BS")

    # 2. Primera carga directa: $160 USD + Bs 0
    r_c1 = cliente.post(
        "/api/finanzas/apertura/cargar-saldos-iniciales",
        headers=cab_dir,
        json={
            "fecha_apertura": "2026-12-01",
            "saldos": [
                {"instrumento_id": inst_usd["id"], "saldo_inicial": 160.0},
                {"instrumento_id": inst_bs["id"], "saldo_inicial": 0.0},
            ],
        },
    )
    assert r_c1.status_code == 200, r_c1.text
    assert r_c1.json()["total_usd"] == 160.0

    r_bg1 = cliente.get("/api/finanzas/estados/balance-general?fecha_corte=2026-12-01", headers=cab_dir)
    assert r_bg1.status_code == 200, r_bg1.text
    bg1 = r_bg1.json()
    assert bg1["cuadrado"] is True
    assert abs(float(bg1["diferencia_cuadre_usd"])) < 0.01
    assert bg1["activos"]["cajas_bancos_usd"] == 160.0

    # 3. Segunda carga directa (actualización a $250): idempotente, sin duplicar $160 + $250
    r_c2 = cliente.post(
        "/api/finanzas/apertura/cargar-saldos-iniciales",
        headers=cab_dir,
        json={
            "fecha_apertura": "2026-12-01",
            "saldos": [
                {"instrumento_id": inst_usd["id"], "saldo_inicial": 250.0},
                {"instrumento_id": inst_bs["id"], "saldo_inicial": 0.0},
            ],
        },
    )
    assert r_c2.status_code == 200, r_c2.text
    assert r_c2.json()["total_usd"] == 250.0

    r_bg2 = cliente.get("/api/finanzas/estados/balance-general?fecha_corte=2026-12-01", headers=cab_dir)
    assert r_bg2.status_code == 200, r_bg2.text
    bg2 = r_bg2.json()
    assert bg2["cuadrado"] is True
    assert abs(float(bg2["diferencia_cuadre_usd"])) < 0.01
    assert bg2["activos"]["cajas_bancos_usd"] == 250.0
