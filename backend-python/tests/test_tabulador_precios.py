from __future__ import annotations

from decimal import Decimal

import pytest

from tests.test_fase5 import cliente  # noqa: F401
from app.base_datos import obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Compra, Equipo, EstadoEquipo
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_tabulador import TabuladorPrecioCpu
from app.seguridad import crear_token_acceso, generar_hash_clave


@pytest.fixture()
def sesion_bd(cliente):  # noqa: F811
    gen = app.dependency_overrides[obtener_bd]()
    bd = next(gen)
    try:
        yield bd
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def _crear_token(bd, rol: RolUsuario, correo: str) -> str:
    usr = bd.query(Usuario).filter(Usuario.correo == correo).first()
    if usr is None:
        suc = bd.query(Sucursal).first()
        usr = Usuario(
            nombre=f"Test {rol.value}",
            correo=correo,
            clave_hash=generar_hash_clave("Clave123!"),
            rol=rol.value,
            sucursal_id=suc.id if suc else None,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(usr)
        bd.commit()
        bd.refresh(usr)
    return crear_token_acceso(usr)


def _crear_equipo_test(
    bd,
    *,
    serial: str,
    marca: str,
    modelo: str,
    compra_id: int | None = None,
    costo_compra_usd: Decimal = Decimal("120.00"),
    costo_taller_usd: Decimal = Decimal("0.00"),
    estado: str = EstadoEquipo.POR_PREPARAR.value,
) -> Equipo:
    suc = bd.query(Sucursal).first()
    eq = Equipo(
        serial=serial,
        marca=marca,
        modelo=modelo,
        compra_id=compra_id,
        ubicacion_id=suc.id,
        estado=estado,
        costo_compra_usd=costo_compra_usd,
        costo_taller_usd=costo_taller_usd,
        costo_final_usd=costo_compra_usd + costo_taller_usd,
        precio_promo_usd=Decimal("0.00"),
    )
    bd.add(eq)
    bd.commit()
    bd.refresh(eq)
    return eq


def test_tabulador_cuatro_casos_exactos_y_pantalla_12_5(cliente, sesion_bd):
    token_dir = _crear_token(sesion_bd, RolUsuario.DIRECCION, "dir.tabulador@tekio.test")
    headers = {"Authorization": f"Bearer {token_dir}"}

    # 1. Lenovo ThinkPad T495 (Ryzen 5 Serie 3000, 16GB DDR4, 256GB SSD, 14") = $325 y conserva modelo intacto
    eq_t495 = _crear_equipo_test(
        sesion_bd,
        serial="SN-T495-TAB-01",
        marca="Lenovo",
        modelo="Lenovo ThinkPad T495",
        costo_compra_usd=Decimal("180.00"),
    )
    r1 = cliente.patch(
        f"/api/inventario/equipos/{eq_t495.serial}/ficha-tecnica",
        headers=headers,
        json={
            "modelo": "Lenovo T490",  # Intento sin confirmar_cambio_modelo debe ser ignorado
            "procesador": "AMD Ryzen 5 PRO 3500U",
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_5",
            "generacion_cpu": "3000",
            "ram_gb": 16,
            "tipo_ram": "DDR4",
            "ssd_gb": 256,
            "pantalla_pulgadas": '14"',
            "es_serie_h": False,
            "es_tactil": False,
            "tiene_grafica_dedicada": False,
        },
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["modelo"] == "Lenovo ThinkPad T495"
    assert d1["precio_tabulador_usd"] == 325.0
    assert d1["precio_promo_usd"] == 325.0
    assert d1["precio_personalizado"] is False

    # 2. Ryzen 5 5600H (Serie 5000, H detectado automáticamente, 16GB DDR4, 512GB SSD, 15.6", Gráfica Dedicada) = $455
    r2 = cliente.post(
        "/api/tabulador-precios/calcular",
        headers=headers,
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_5",
            "generacion_cpu": "5000",
            "procesador_texto": "AMD Ryzen 5 5600H",
            "ram_gb": 16,
            "tipo_ram": "DDR4",
            "ssd_gb": 512,
            "pantalla_pulgadas": '15.6"',
            "es_serie_h": False,  # debe detectarlo automáticamente del texto 5600H
            "es_tactil": False,
            "tiene_grafica_dedicada": True,
        },
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["encontrado"] is True
    assert d2["es_serie_h"] is True
    assert d2["precio_tabulador_usd"] == 455.0

    # 3. Ryzen 7 5700U (Serie 5000, 32GB DDR4, 1TB SSD, 15.6") = $590
    r3 = cliente.post(
        "/api/tabulador-precios/calcular",
        headers=headers,
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_7",
            "generacion_cpu": "5000",
            "procesador_texto": "AMD Ryzen 7 5700U",
            "ram_gb": 32,
            "tipo_ram": "DDR4",
            "ssd_gb": 1000,
            "pantalla_pulgadas": '15.6"',
            "es_serie_h": False,
            "es_tactil": False,
            "tiene_grafica_dedicada": False,
        },
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["precio_tabulador_usd"] == 590.0

    # 4. Ryzen 7 5800H (Serie 5000, H, 24GB DDR4, 1TB SSD, 15.6", Gráfica Dedicada) = $585
    r4 = cliente.post(
        "/api/tabulador-precios/calcular",
        headers=headers,
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_7",
            "generacion_cpu": "5000",
            "procesador_texto": "AMD Ryzen 7 5800H",
            "ram_gb": 24,
            "tipo_ram": "DDR4",
            "ssd_gb": 1024,
            "pantalla_pulgadas": '15.6"',
            "es_serie_h": True,
            "es_tactil": False,
            "tiene_grafica_dedicada": True,
        },
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["precio_tabulador_usd"] == 585.0

    # 5. Pantalla 12.5" aplica $0 (sin descuento ni recargo)
    r5 = cliente.post(
        "/api/tabulador-precios/calcular",
        headers=headers,
        json={
            "marca_cpu": "INTEL",
            "familia_cpu": "CORE_I5",
            "generacion_cpu": "8va",
            "ram_gb": 8,
            "tipo_ram": "DDR4",
            "ssd_gb": 128,
            "pantalla_pulgadas": '12.5"',
        },
    )
    assert r5.status_code == 200, r5.text
    d5 = r5.json()
    assert d5["desglose"]["adicional_pantalla"] == 0.0
    assert d5["precio_tabulador_usd"] == 220.0


def test_precio_manual_lote_auditoria_y_proteccion_contra_recalculo_global(cliente, sesion_bd):
    token_dir = _crear_token(sesion_bd, RolUsuario.DIRECCION, "dir.lote@tekio.test")
    headers = {"Authorization": f"Bearer {token_dir}"}

    from datetime import date
    from app.modelos_logistica import Tercero

    prov = sesion_bd.query(Tercero).first()
    if prov is None:
        prov = Tercero(nombre="Proveedor Tabulador", tipo="PROVEEDOR", activo=True)
        sesion_bd.add(prov)
        sesion_bd.commit()
        sesion_bd.refresh(prov)

    c1 = Compra(
        numero_compra="CMP-TAB-001",
        origen="NACIONAL",
        fecha=date(2026, 12, 12),
        proveedor_id=prov.id,
        tipo_compra="NACIONAL",
        moneda="USD",
        monto_mercancia_usd=Decimal("400.00"),
    )
    c2 = Compra(
        numero_compra="CMP-TAB-002",
        origen="NACIONAL",
        fecha=date(2026, 12, 12),
        proveedor_id=prov.id,
        tipo_compra="NACIONAL",
        moneda="USD",
        monto_mercancia_usd=Decimal("200.00"),
    )
    sesion_bd.add_all([c1, c2])
    sesion_bd.commit()
    sesion_bd.refresh(c1)
    sesion_bd.refresh(c2)

    eq_a1 = _crear_equipo_test(sesion_bd, serial="SN-LOT-A1", marca="Lenovo", modelo="Lenovo T495", compra_id=c1.id)
    eq_a2 = _crear_equipo_test(sesion_bd, serial="SN-LOT-A2", marca="Lenovo", modelo="Lenovo T495", compra_id=c1.id)
    eq_b1 = _crear_equipo_test(sesion_bd, serial="SN-LOT-B1", marca="Lenovo", modelo="Lenovo T495", compra_id=c2.id)

    for eq in (eq_a1, eq_a2, eq_b1):
        r = cliente.patch(
            f"/api/inventario/equipos/{eq.serial}/ficha-tecnica",
            headers=headers,
            json={
                "marca_cpu": "AMD",
                "familia_cpu": "RYZEN_5",
                "generacion_cpu": "3000",
                "ram_gb": 16,
                "tipo_ram": "DDR4",
                "ssd_gb": 256,
                "pantalla_pulgadas": '14"',
            },
        )
        assert r.status_code == 200
        assert r.json()["precio_promo_usd"] == 325.0

    # Editar precio manual en lote SOLO para compra c1
    r_man = cliente.patch(
        f"/api/inventario/equipos/{eq_a1.serial}/precio-manual",
        headers=headers,
        json={
            "precio_venta_usd": 360.0,
            "motivo": "Lote grado A+ con batería nueva",
            "alcance": "LOTE_MISMO_MODELO",
        },
    )
    assert r_man.status_code == 200, r_man.text
    d_man = r_man.json()
    assert d_man["equipos_afectados"] == 2
    assert set(d_man["seriales_afectados"]) == {"SN-LOT-A1", "SN-LOT-A2"}

    sesion_bd.refresh(eq_a1)
    sesion_bd.refresh(eq_a2)
    sesion_bd.refresh(eq_b1)
    assert float(eq_a1.precio_promo_usd) == 360.0 and eq_a1.precio_personalizado is True
    assert float(eq_a2.precio_promo_usd) == 360.0 and eq_a2.precio_personalizado is True
    assert float(eq_b1.precio_promo_usd) == 325.0 and eq_b1.precio_personalizado is False

    # Verificar auditoría CAMBIO_PRECIO_MANUAL
    aud = (
        sesion_bd.query(AuditoriaSistema)
        .filter(AuditoriaSistema.accion == "CAMBIO_PRECIO_MANUAL")
        .order_by(AuditoriaSistema.id.desc())
        .first()
    )
    assert aud is not None

    # Ajuste porcentual global +10% en AMD: debe recalcular eq_b1 pero NO sobrescribir eq_a1/eq_a2
    r_adj = cliente.post(
        "/api/tabulador-precios/ajuste-porcentual",
        headers=headers,
        json={"porcentaje": 10.0, "marca_cpu": "AMD", "incluir_adicionales": False, "redondear_entero": True},
    )
    assert r_adj.status_code == 200, r_adj.text
    sesion_bd.refresh(eq_a1)
    sesion_bd.refresh(eq_a2)
    sesion_bd.refresh(eq_b1)
    assert float(eq_a1.precio_promo_usd) == 360.0
    assert float(eq_a2.precio_promo_usd) == 360.0
    precio_b1_tras_pct = float(eq_b1.precio_promo_usd)
    assert precio_b1_tras_pct > 325.0

    # Ajuste por monto fijo +$10 USD en AMD: sube exactamente $10 a eq_b1 y respeta candado en eq_a1/eq_a2
    r_fijo = cliente.post(
        "/api/tabulador-precios/ajuste-porcentual",
        headers=headers,
        json={
            "tipo_ajuste": "MONTO_USD",
            "monto_usd": 10.0,
            "marca_cpu": "AMD",
            "incluir_adicionales": False,
        },
    )
    assert r_fijo.status_code == 200, r_fijo.text
    sesion_bd.refresh(eq_a1)
    sesion_bd.refresh(eq_b1)
    assert float(eq_a1.precio_promo_usd) == 360.0
    assert float(eq_b1.precio_promo_usd) == precio_b1_tras_pct + 10.0

    # Restaurar eq_a1 al tabulador
    r_rest = cliente.post(
        f"/api/inventario/equipos/{eq_a1.serial}/restaurar-precio-tabulador",
        headers=headers,
    )
    assert r_rest.status_code == 200, r_rest.text
    sesion_bd.refresh(eq_a1)
    assert eq_a1.precio_personalizado is False
    assert float(eq_a1.precio_promo_usd) == float(eq_a1.precio_tabulador_usd)


def test_alerta_pasiva_no_bloquea_y_rbac_oculto_a_asesora(cliente, sesion_bd):
    token_dir = _crear_token(sesion_bd, RolUsuario.DIRECCION, "dir.alerta@tekio.test")
    token_ase = _crear_token(sesion_bd, RolUsuario.ASESORA, "ase.alerta@tekio.test")

    # Equipo con costo alto ($340) cuyo tabulador da $325 -> BAJO_COSTO sin bloquear guardado
    eq = _crear_equipo_test(
        sesion_bd,
        serial="SN-ALERTA-COSTO-01",
        marca="Lenovo",
        modelo="Lenovo T495",
        costo_compra_usd=Decimal("310.00"),
        costo_taller_usd=Decimal("30.00"),
    )
    r_save = cliente.patch(
        f"/api/inventario/equipos/{eq.serial}/ficha-tecnica",
        headers={"Authorization": f"Bearer {token_dir}"},
        json={
            "marca_cpu": "AMD",
            "familia_cpu": "RYZEN_5",
            "generacion_cpu": "3000",
            "ram_gb": 16,
            "tipo_ram": "DDR4",
            "ssd_gb": 256,
            "pantalla_pulgadas": '14"',
        },
    )
    assert r_save.status_code == 200, r_save.text
    d_dir = r_save.json()
    assert d_dir["alerta_margen_bajo"] is True
    assert d_dir["tipo_alerta_margen"] == "BAJO_COSTO"
    assert d_dir["costo_total_usd"] == 340.0

    # Asesora NO puede editar precio manual ni tabulador (403)
    r_forb = cliente.patch(
        f"/api/inventario/equipos/{eq.serial}/precio-manual",
        headers={"Authorization": f"Bearer {token_ase}"},
        json={"precio_venta_usd": 400.0, "motivo": "Intento no autorizado", "alcance": "SOLO_SERIAL"},
    )
    assert r_forb.status_code == 403

    # Asesora NO recibe costos ni alertas de margen en listado de equipos
    r_list = cliente.get(
        "/api/logistica/inventario/equipos",
        headers={"Authorization": f"Bearer {token_ase}"},
    )
    assert r_list.status_code == 200
    eq_ase = next((x for x in r_list.json() if x["serial"] == eq.serial), None)
    assert eq_ase is not None
    assert "costo_total_usd" not in eq_ase
    assert "alerta_margen_bajo" not in eq_ase
    assert "tipo_alerta_margen" not in eq_ase
