from __future__ import annotations

from fastapi.testclient import TestClient

from app.modelos_finanzas import Pago
from app.modelos_logistica import Equipo
from app.rutas.tasas import obtener_fecha_hoy
from tests.test_fase5 import cliente  # noqa: F401


def _login(cliente: TestClient, correo: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"correo": correo, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_recepcion_parcial_con_pago_envio_acumulativo_y_prorrateo(
    cliente: TestClient,
) -> None:
    cab_dir = _login(cliente, "direccion@tekioelectronics.com", "Tekio2026!")
    hoy = obtener_fecha_hoy().isoformat()

    sucs = {s["nombre"]: s["id"] for s in cliente.get("/api/sucursales", headers=cab_dir).json()}
    central_id = sucs["Tekio Central"]
    insts = cliente.get("/api/finanzas/instrumentos", headers=cab_dir).json()
    inst_usd = next(i for i in insts if i["moneda"] == "USD" and "efectivo" in i["nombre"].lower())

    # 1. Crear compra internacional en tránsito de 2 equipos ($200 c/u = $400)
    r_cmp = cliente.post(
        "/api/logistica/compras",
        headers=cab_dir,
        json={
            "origen": "INTERNACIONAL",
            "fecha": hoy,
            "llega_preparada": False,
            "cantidad_esperada": 2,
            "monto_mercancia_usd": 400.0,
            "equipos": [],
        },
    )
    assert r_cmp.status_code == 201, r_cmp.text
    compra_id = r_cmp.json()["id"]

    # 2. Recepción parcial #1: llega EQ1 + pago parcial de envío $40 desde Efectivo USD
    r_rec1 = cliente.post(
        f"/api/compras/{compra_id}/recepcion-confirmar",
        headers=cab_dir,
        json={
            "sucursal_destino_id": central_id,
            "gastos_envio_venezuela_usd": 40.0,
            "instrumento_envio_id": inst_usd["id"],
            "referencia_envio": "ENV-REF-001",
            "nota_envio": "Caja 1 de 2",
            "cerrar_compra": False,
            "equipos": [
                {"serial": "ENV-PARC-EQ1", "modelo": "Dell 5420"},
            ],
        },
    )
    assert r_rec1.status_code == 201, r_rec1.text
    d1 = r_rec1.json()
    assert d1["estado_compra"] == "RECIBIDA_PARCIAL"
    assert d1["envio_parcial_registrado_usd"] == 40.0
    assert d1["gastos_envio_venezuela_acumulado_usd"] == 40.0
    assert d1["pago_envio_id"] is not None
    assert d1["asiento_envio_id"] is not None

    # 3. Recepción parcial #2: llega EQ2 + pago parcial de envío $60 -> completa compra ($100 envío total / 2 = $50 c/u)
    r_rec2 = cliente.post(
        f"/api/compras/{compra_id}/recepcion-confirmar",
        headers=cab_dir,
        json={
            "sucursal_destino_id": central_id,
            "gastos_envio_venezuela_usd": 60.0,
            "instrumento_envio_id": inst_usd["id"],
            "referencia_envio": "ENV-REF-002",
            "nota_envio": "Caja 2 de 2",
            "cerrar_compra": True,
            "equipos": [
                {"serial": "ENV-PARC-EQ2", "modelo": "Dell 5420"},
            ],
        },
    )
    assert r_rec2.status_code == 201, r_rec2.text
    d2 = r_rec2.json()
    assert d2["estado_compra"] == "RECIBIDA"
    assert d2["gastos_envio_venezuela_acumulado_usd"] == 100.0
    assert d2["flete_unitario_prorrateado_usd"] == 50.0
    assert d2["pago_envio_id"] is not None

    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        p1 = bd.query(Pago).filter(Pago.id == d1["pago_envio_id"]).first()
        p2 = bd.query(Pago).filter(Pago.id == d2["pago_envio_id"]).first()
        assert p1 is not None and float(p1.usd_nominal) == 40.0 and p1.referencia == "ENV-REF-001"
        assert p2 is not None and float(p2.usd_nominal) == 60.0 and p2.referencia == "ENV-REF-002"

        eq1 = bd.query(Equipo).filter(Equipo.serial == "ENV-PARC-EQ1").first()
        eq2 = bd.query(Equipo).filter(Equipo.serial == "ENV-PARC-EQ2").first()
        assert eq1 is not None and float(eq1.costo_flete_usd) == 50.0
        assert eq2 is not None and float(eq2.costo_flete_usd) == 50.0
    finally:
        bd.close()

    # 4. Balance General sigue cuadrado exacto ($0.00)
    r_bg = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir)
    assert r_bg.status_code == 200
    assert r_bg.json()["cuadrado"] is True
    assert abs(float(r_bg.json()["diferencia_cuadre_usd"])) < 0.01


def test_boton_independiente_pago_envio_parcial_suma_costo_equipos(
    cliente: TestClient,
) -> None:
    cab_dir = _login(cliente, "direccion@tekioelectronics.com", "Tekio2026!")
    hoy = obtener_fecha_hoy().isoformat()

    sucs = {s["nombre"]: s["id"] for s in cliente.get("/api/sucursales", headers=cab_dir).json()}
    central_id = sucs["Tekio Central"]
    insts = cliente.get("/api/finanzas/instrumentos", headers=cab_dir).json()
    inst_usd = next(i for i in insts if i["moneda"] == "USD" and "efectivo" in i["nombre"].lower())

    r_cmp = cliente.post(
        "/api/logistica/compras",
        headers=cab_dir,
        json={
            "origen": "INTERNACIONAL",
            "fecha": hoy,
            "llega_preparada": False,
            "cantidad_esperada": 2,
            "monto_mercancia_usd": 400.0,
            "equipos": [
                {"serial": "ENV-IND-EQ1", "modelo": "HP 840", "ubicacion_id": central_id, "costo_compra_usd": 200.0},
                {"serial": "ENV-IND-EQ2", "modelo": "HP 840", "ubicacion_id": central_id, "costo_compra_usd": 200.0},
            ],
        },
    )
    assert r_cmp.status_code == 201, r_cmp.text
    compra_id = r_cmp.json()["id"]

    # Pago parcial #1 ($30) desde Efectivo USD
    r1 = cliente.post(
        f"/api/logistica/compras/{compra_id}/pago-envio-parcial",
        headers=cab_dir,
        json={
            "monto_usd": 30.0,
            "instrumento_id": inst_usd["id"],
            "referencia": "ENV-IND-1",
            "nota": "Caja 1",
        },
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["gastos_envio_venezuela_acumulado_usd"] == 30.0
    assert d1["flete_unitario_prorrateado_usd"] == 15.0
    assert d1["equipos_actualizados"] == 2
    assert d1["pago_envio_id"] is not None

    # Pago parcial #2 ($50) desde Efectivo USD -> total $80 / 2 = $40 c/u
    r2 = cliente.post(
        f"/api/logistica/compras/{compra_id}/pago-envio-parcial",
        headers=cab_dir,
        json={
            "monto_usd": 50.0,
            "instrumento_id": inst_usd["id"],
            "referencia": "ENV-IND-2",
            "nota": "Caja 2",
        },
    )
    assert r2.status_code == 201, r2.text
    d2 = r2.json()
    assert d2["gastos_envio_venezuela_acumulado_usd"] == 80.0
    assert d2["flete_unitario_prorrateado_usd"] == 40.0

    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        eq1 = bd.query(Equipo).filter(Equipo.serial == "ENV-IND-EQ1").first()
        eq2 = bd.query(Equipo).filter(Equipo.serial == "ENV-IND-EQ2").first()
        assert eq1 is not None and float(eq1.costo_flete_usd) == 40.0 and float(eq1.primer_costo_usd) == 240.0
        assert eq2 is not None and float(eq2.costo_flete_usd) == 40.0 and float(eq2.primer_costo_usd) == 240.0
    finally:
        bd.close()

    r_bg = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir)
    assert r_bg.status_code == 200
    assert r_bg.json()["cuadrado"] is True
    assert abs(float(r_bg.json()["diferencia_cuadre_usd"])) < 0.01
