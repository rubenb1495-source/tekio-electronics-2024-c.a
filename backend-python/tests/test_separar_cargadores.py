from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func

from tests.test_fase5 import cliente  # noqa: F401
from app.base_datos import obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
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


def _headers_dir(bd) -> dict[str, str]:
    usr = bd.query(Usuario).filter(Usuario.correo == "dir.cargadores@tekio.test").first()
    if usr is None:
        suc = bd.query(Sucursal).first()
        usr = Usuario(
            nombre="Dir Cargadores",
            correo="dir.cargadores@tekio.test",
            clave_hash=generar_hash_clave("Clave123!"),
            rol=RolUsuario.DIRECCION.value,
            sucursal_id=suc.id if suc else None,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(usr)
        bd.commit()
        bd.refresh(usr)
    return {"Authorization": f"Bearer {crear_token_acceso(usr)}"}


def test_separar_cargadores_revierte_stock_costo_destilda_y_es_idempotente(cliente, sesion_bd):
    headers = _headers_dir(sesion_bd)
    suc = sesion_bd.query(Sucursal).first()

    # Crear cargador con 5 unidades en stock a $12
    carg = CatalogoArticulo(
        sku="CARG-TEST-SEP",
        descripcion="Cargador Tipo C 65W Test",
        tipo=TipoArticulo.ACCESORIO.value,
        categoria="CARGADOR",
        activo=True,
    )
    sesion_bd.add(carg)
    sesion_bd.flush()
    sesion_bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.COMPRA.value,
            articulo_id=carg.id,
            equipo_id=None,
            sucursal_id=suc.id,
            cantidad=5,
            costo_unitario_usd=Decimal("12.00"),
            documento_ref="CMP-CARG-TEST",
            motivo="Stock inicial test cargador",
        )
    )

    eq = Equipo(
        serial="SN-SEP-CARG-001",
        marca="Lenovo",
        modelo="ThinkPad T495",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        incluye_cargador=True,
        costo_compra_usd=Decimal("180.00"),
        primer_costo_usd=Decimal("180.00"),
        costo_taller_usd=Decimal("1.00"),
        costo_final_usd=Decimal("181.00"),
        precio_promo_usd=Decimal("325.00"),
    )
    sesion_bd.add(eq)
    sesion_bd.commit()
    sesion_bd.refresh(eq)
    sesion_bd.refresh(carg)

    # Adjuntar cargador al equipo (descuenta 1 -> stock queda en 4; costo_taller sube a $13)
    r_add = cliente.post(
        f"/api/taller/preparaciones/{eq.id}/componentes",
        headers=headers,
        json={"articulo_id": carg.id, "cantidad": 1, "nota": "Asignado en test"},
    )
    assert r_add.status_code == 201, r_add.text
    sesion_bd.refresh(eq)
    assert float(eq.costo_taller_usd) == 13.0

    # Ejecutar separación masiva
    r_sep1 = cliente.post("/api/inventario/equipos/separar-cargadores", headers=headers)
    assert r_sep1.status_code == 200, r_sep1.text
    d1 = r_sep1.json()
    assert d1["cargadores_devueltos_unidades"] >= 1
    assert d1["costo_revertido_usd"] >= 12.0
    assert d1["equipos_destildados"] >= 1

    sesion_bd.refresh(eq)
    assert eq.incluye_cargador is False
    assert float(eq.costo_taller_usd) == 1.0
    assert float(eq.costo_final_usd) == 181.0

    stock_final = int(
        sesion_bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.articulo_id == carg.id,
        )
        .scalar()
        or 0
    )
    assert stock_final == 5

    # Balance cuadrado
    r_aud = cliente.get("/api/finanzas/contabilidad/auditoria-asientos", headers=headers)
    assert r_aud.status_code == 200
    assert r_aud.json()["diferencia_global_usd"] == 0.0

    # Segunda ejecución es 100% idempotente
    r_sep2 = cliente.post("/api/inventario/equipos/separar-cargadores", headers=headers)
    assert r_sep2.status_code == 200
    d2 = r_sep2.json()
    assert d2["cargadores_devueltos_unidades"] == 0
    assert d2["equipos_destildados"] == 0
