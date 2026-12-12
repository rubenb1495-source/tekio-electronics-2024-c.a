from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.main import app  # noqa: E402
from app.modelos_finanzas import InstrumentoFinanciero  # noqa: E402
from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from test_fase5 import (  # noqa: E402
    _preparar_escenario_base,
    cliente,  # noqa: F401
)


def test_cierre_caja_aislamiento_por_tienda_y_recepcion_en_administracion(
    cliente: TestClient,
) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]
    cab_as = ctx["headers_as"]
    hoy_str = obtener_fecha_hoy().isoformat()

    # Crear cajas separadas por sucursal (sucursal 1, sucursal 2 y Administración None)
    override_bd = app.dependency_overrides[obtener_bd]
    gen_bd = override_bd()
    bd = next(gen_bd)
    try:
        caja_t1 = InstrumentoFinanciero(
            nombre="Efectivo divisas Tienda 1",
            moneda="USD",
            tipo_precio="PROMO",
            requiere_verificacion=False,
            liquida_en_bs=False,
            activo=True,
            tipo_instrumento="Efectivo",
            sucursal_id=1,
        )
        caja_t2 = InstrumentoFinanciero(
            nombre="Efectivo divisas Tienda 2",
            moneda="USD",
            tipo_precio="PROMO",
            requiere_verificacion=False,
            liquida_en_bs=False,
            activo=True,
            tipo_instrumento="Efectivo",
            sucursal_id=2,
        )
        caja_admin = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.nombre == "Efectivo divisas Administración")
            .first()
        )
        if caja_admin is None:
            caja_admin = InstrumentoFinanciero(
                nombre="Efectivo divisas Administración",
                moneda="USD",
                tipo_precio="PROMO",
                requiere_verificacion=False,
                liquida_en_bs=False,
                activo=True,
                tipo_instrumento="Efectivo",
                sucursal_id=None,
            )
            bd.add(caja_admin)
        bd.add_all([caja_t1, caja_t2])
        bd.commit()
        caja_t1_id = caja_t1.id
    finally:
        try:
            next(gen_bd)
        except StopIteration:
            pass

    # 1. Asesora de Sucursal 1 solo ve las cajas de Sucursal 1 en tablero-saldos (nunca Tienda 2 ni Admin)
    r_tab_as = cliente.get(
        f"/api/finanzas/cierre-caja/tablero-saldos?fecha={hoy_str}",
        headers=cab_as,
    )
    assert r_tab_as.status_code == 200, r_tab_as.text
    tab_as = r_tab_as.json()
    assert tab_as["administracion_general"] is None
    nombres_locales = [c["nombre"] for c in tab_as["tienda"]["canales_locales"]]
    assert any(
        n in nombres_locales
        for n in ("Efectivo divisas Tienda 1", "Efectivo Tienda (Por Entregar a Admin)")
    )
    assert "Efectivo divisas Tienda 2" not in nombres_locales
    assert "Efectivo divisas Administración" not in nombres_locales

    # 1b. Cargar saldo inicial de APERTURA ($160) en Caja Tienda 1 y verificar que NO contamina el cierre diario de tienda
    r_ap = cliente.post(
        "/api/finanzas/apertura/cargar-saldos-iniciales",
        headers=cab_dir,
        json={
            "fecha_apertura": hoy_str,
            "saldos": [{"instrumento_id": caja_t1_id, "saldo_inicial": 160.0}],
        },
    )
    assert r_ap.status_code == 200, r_ap.text

    r_prev_t1 = cliente.get(
        f"/api/finanzas/cierre-caja/preview?fecha={hoy_str}&sucursal_id=1",
        headers=cab_dir,
    )
    assert r_prev_t1.status_code == 200, r_prev_t1.text
    prev_t1 = r_prev_t1.json()
    assert prev_t1["total_ingresos_usd"] == 0.0
    assert prev_t1["efectivo_esperado_usd"] == 0.0

    # 2. Dirección cierra Tienda 1 individualmente con $250 declarados
    r_cierre = cliente.post(
        "/api/finanzas/cierre-caja",
        headers=cab_dir,
        json={
            "fecha": hoy_str,
            "sucursal_id": 1,
            "efectivo_declarado_usd": 250.0,
            "observaciones": "Cierre individual tienda 1",
        },
    )
    assert r_cierre.status_code == 201, r_cierre.text
    cierre = r_cierre.json()
    assert cierre["sucursal_id"] == 1
    assert cierre["recepcion_administracion"] is None

    # 3. Asesora NO puede recibir caja en Administración (403)
    r_forb = cliente.post(
        f"/api/finanzas/cierre-caja/{cierre['id']}/recibir-administracion",
        headers=cab_as,
        json={},
    )
    assert r_forb.status_code == 403

    # 4. Dirección recibe la caja en Administración (transfiere Tienda 1 -> Admin)
    r_rec = cliente.post(
        f"/api/finanzas/cierre-caja/{cierre['id']}/recibir-administracion",
        headers=cab_dir,
        json={},
    )
    assert r_rec.status_code == 200, r_rec.text
    rec_info = r_rec.json()["recepcion_administracion"]
    assert rec_info["recibido"] is True
    assert rec_info["monto_usd"] == 250.0
    assert rec_info["origen"] in (
        "Efectivo divisas Tienda 1",
        "Efectivo Tienda (Por Entregar a Admin)",
    )
    assert rec_info["destino"] in (
        "Efectivo divisas Administración",
        "Efectivo divisas",
    )

    # 5. Doble recepción bloqueada con 409 Conflict
    r_dup = cliente.post(
        f"/api/finanzas/cierre-caja/{cierre['id']}/recibir-administracion",
        headers=cab_dir,
        json={},
    )
    assert r_dup.status_code == 409

    # 6. Balance General sigue 100% cuadrado ($0.00)
    r_bg = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir)
    assert r_bg.status_code == 200, r_bg.text
    assert r_bg.json()["cuadrado"] is True
    assert abs(float(r_bg.json()["diferencia_cuadre_usd"])) < 0.01
