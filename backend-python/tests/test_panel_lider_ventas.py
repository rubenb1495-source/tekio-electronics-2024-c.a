from __future__ import annotations

import io
import sys
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.main import app  # noqa: E402
from app.modelos import RolUsuario, Sucursal, Usuario  # noqa: E402
from app.modelos_finanzas import EstadoVenta, Venta, VentaDetalle  # noqa: E402
from app.modelos_logistica import Equipo, EstadoEquipo  # noqa: E402
from app.modelos_taller import (  # noqa: E402
    CasoPostventa,
    EstadoCasoPostventa,
    TipoCasoPostventa,
)
from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from app.seguridad import crear_token_acceso, generar_hash_clave  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _sesion_prueba():
    return next(app.dependency_overrides[obtener_bd]())


def _crear_usuario_y_headers(
    correo: str,
    nombre: str,
    rol: str,
    sucursal_id: int | None,
) -> tuple[int, dict[str, str]]:
    bd = _sesion_prueba()
    try:
        u = Usuario(
            nombre=nombre,
            correo=correo,
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=rol,
            sucursal_id=sucursal_id,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(u)
        bd.commit()
        bd.refresh(u)
        token = crear_token_acceso(u)
        return u.id, {"Authorization": f"Bearer {token}"}
    finally:
        bd.close()


def test_panel_lider_ventas_rbac_comisiones_cierre_mas_vendidos_y_demanda(
    cliente: TestClient,  # noqa: F811
) -> None:
    _preparar_escenario_base(cliente)
    hoy = obtener_fecha_hoy()

    bd = _sesion_prueba()
    try:
        sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
        suc1 = sucs[0]
        suc2 = sucs[1] if len(sucs) > 1 else sucs[0]
        suc1_id, suc2_id = suc1.id, suc2.id
    finally:
        bd.close()

    lider_id, h_lider = _crear_usuario_y_headers(
        "lider.ventas@tekio.test", "Lider Comercial", RolUsuario.LIDER_VENTAS.value, suc1_id
    )
    asesor_id, h_asesor = _crear_usuario_y_headers(
        "asesora.panel@tekio.test", "Asesora Panel", RolUsuario.ASESORA.value, suc2_id
    )

    # Sembrar equipos, ventas (LEAD y PASILLO), garantías y servicios técnicos
    bd = _sesion_prueba()
    try:
        eq1 = Equipo(
            serial="SN-LID-001",
            modelo="Lenovo ThinkPad T14",
            configuracion="i5 / 16GB / 512GB",
            ubicacion_id=suc1_id,
            estado=EstadoEquipo.VENDIDO.value,
            costo_compra_usd=Decimal("220.00"),
            costo_final_usd=Decimal("250.00"),
            precio_promo_usd=Decimal("400.00"),
        )
        eq2 = Equipo(
            serial="SN-LID-002",
            modelo="Lenovo ThinkPad T14",
            configuracion="i5 / 16GB / 512GB",
            ubicacion_id=suc2_id,
            estado=EstadoEquipo.VENDIDO.value,
            costo_compra_usd=Decimal("220.00"),
            costo_final_usd=Decimal("250.00"),
            precio_promo_usd=Decimal("420.00"),
        )
        eq3 = Equipo(
            serial="SN-LID-003",
            modelo="HP EliteBook 840",
            configuracion="i7 / 16GB / 512GB",
            ubicacion_id=suc1_id,
            estado=EstadoEquipo.VENDIDO.value,
            costo_compra_usd=Decimal("260.00"),
            costo_final_usd=Decimal("290.00"),
            precio_promo_usd=Decimal("500.00"),
        )
        # Stock disponible de HP EliteBook 840 (1 unidad -> STOCK_BAJO), Lenovo T14 queda en 0 -> SIN_STOCK
        eq4_disp = Equipo(
            serial="SN-LID-004",
            modelo="HP EliteBook 840",
            configuracion="i7 / 16GB / 512GB",
            ubicacion_id=suc1_id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("260.00"),
            costo_final_usd=Decimal("290.00"),
            precio_promo_usd=Decimal("500.00"),
        )
        bd.add_all([eq1, eq2, eq3, eq4_disp])
        bd.flush()

        v1 = Venta(
            numero_venta="N-LID-001",
            sucursal_id=suc1_id,
            fecha=hoy,
            asesor_id=asesor_id,
            canal_visita="Lead",
            origen_venta="LEAD",
            total_promo_usd=Decimal("400.00"),
            total_regular_usd=Decimal("440.00"),
            estado=EstadoVenta.CUADRADA.value,
            creado_por_id=lider_id,
        )
        v2 = Venta(
            numero_venta="N-LID-002",
            sucursal_id=suc2_id,
            fecha=hoy,
            asesor_id=asesor_id,
            canal_visita="Tienda",
            origen_venta="PASILLO",
            total_promo_usd=Decimal("920.00"),
            total_regular_usd=Decimal("1000.00"),
            estado=EstadoVenta.CUADRADA.value,
            creado_por_id=lider_id,
        )
        bd.add_all([v1, v2])
        bd.flush()

        bd.add_all([
            VentaDetalle(
                venta_id=v1.id,
                equipo_id=eq1.id,
                descripcion="Lenovo ThinkPad T14",
                cantidad=1,
                precio_promo_usd=Decimal("400.00"),
                precio_regular_usd=Decimal("440.00"),
                costo_total_snapshot_usd=Decimal("250.00"),
            ),
            VentaDetalle(
                venta_id=v2.id,
                equipo_id=eq2.id,
                descripcion="Lenovo ThinkPad T14",
                cantidad=1,
                precio_promo_usd=Decimal("420.00"),
                precio_regular_usd=Decimal("460.00"),
                costo_total_snapshot_usd=Decimal("250.00"),
            ),
            VentaDetalle(
                venta_id=v2.id,
                equipo_id=eq3.id,
                descripcion="HP EliteBook 840",
                cantidad=1,
                precio_promo_usd=Decimal("500.00"),
                precio_regular_usd=Decimal("540.00"),
                costo_total_snapshot_usd=Decimal("290.00"),
            ),
        ])

        # Garantías y Servicios Técnicos (pendientes y entregados)
        bd.add_all([
            CasoPostventa(
                numero_caso="GT-9001",
                tipo=TipoCasoPostventa.GARANTIA.value,
                sucursal_id=suc1_id,
                descripcion_equipo="Lenovo T14",
                falla_reportada="Batería",
                estado=EstadoCasoPostventa.EN_DIAGNOSTICO.value,
            ),
            CasoPostventa(
                numero_caso="GT-9002",
                tipo=TipoCasoPostventa.GARANTIA.value,
                sucursal_id=suc2_id,
                descripcion_equipo="Dell Latitude 5420",
                falla_reportada="Cargador",
                estado=EstadoCasoPostventa.ENTREGADO.value,
            ),
            CasoPostventa(
                numero_caso="ST-9001",
                tipo=TipoCasoPostventa.SERVICIO.value,
                sucursal_id=suc1_id,
                descripcion_equipo="HP ProBook",
                falla_reportada="Mantenimiento",
                estado=EstadoCasoPostventa.RECIBIDO.value,
            ),
            CasoPostventa(
                numero_caso="ST-9002",
                tipo=TipoCasoPostventa.SERVICIO.value,
                sucursal_id=suc2_id,
                descripcion_equipo="MacBook Air",
                falla_reportada="Teclado",
                estado=EstadoCasoPostventa.ENTREGADO.value,
            ),
        ])
        bd.commit()
    finally:
        bd.close()

    # 1. RBAC: LIDER_VENTAS consulta ventas globales sin costos/márgenes
    r_ventas = cliente.get("/api/ventas", headers=h_lider)
    assert r_ventas.status_code == 200
    ventas_data = r_ventas.json()
    assert len(ventas_data) >= 2
    for v_item in ventas_data:
        assert "costo_total_usd" not in v_item
        assert "margen_neto_real_usd" not in v_item
        assert "origen_venta" in v_item

    # Garantías pendientes vs entregadas
    r_gt_pend = cliente.get("/api/taller/casos?tipo=GARANTIA&grupo_estado=PENDIENTES", headers=h_lider)
    assert r_gt_pend.status_code == 200
    assert any(c["numero_caso"] == "GT-9001" for c in r_gt_pend.json())
    assert all(c["estado"] != "ENTREGADO" for c in r_gt_pend.json())

    r_gt_ent = cliente.get("/api/taller/casos?tipo=GARANTIA&grupo_estado=ENTREGADOS", headers=h_lider)
    assert r_gt_ent.status_code == 200
    assert any(c["numero_caso"] == "GT-9002" for c in r_gt_ent.json())

    # Servicios técnicos pendientes vs entregados
    r_st_pend = cliente.get("/api/taller/casos?tipo=SERVICIO&grupo_estado=PENDIENTES", headers=h_lider)
    assert r_st_pend.status_code == 200
    assert any(c["numero_caso"] == "ST-9001" for c in r_st_pend.json())

    r_st_ent = cliente.get("/api/taller/casos?tipo=SERVICIO&grupo_estado=ENTREGADOS", headers=h_lider)
    assert r_st_ent.status_code == 200
    assert any(c["numero_caso"] == "ST-9002" for c in r_st_ent.json())

    # Bloqueo 403 en endpoints restringidos de costos/tesorería/finanzas globales
    assert cliente.get("/api/finanzas/gastos", headers=h_lider).status_code == 403
    assert cliente.get("/api/activos-fijos", headers=h_lider).status_code == 403
    assert cliente.get("/api/logistica/compras", headers=h_lider).status_code == 403

    # 2. Comisiones filtradas por origen_venta (LEAD vs PASILLO)
    r_com_lead = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&origen_venta=LEAD",
        headers=h_lider,
    )
    assert r_com_lead.status_code == 200
    d_lead = r_com_lead.json()
    assert d_lead["totales"]["cantidad_ventas"] == 1
    assert d_lead["totales"]["monto_total_usd"] == 400.0
    assert d_lead["totales"]["comision_acumulada_usd"] == 8.0

    r_com_pas = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&origen_venta=PASILLO",
        headers=h_lider,
    )
    assert r_com_pas.status_code == 200
    d_pas = r_com_pas.json()
    assert d_pas["totales"]["cantidad_ventas"] == 1
    assert d_pas["totales"]["monto_total_usd"] == 920.0
    assert d_pas["totales"]["comision_acumulada_usd"] == 18.4

    # 3. Cierre Diario Comercial: JSON, PDF y Excel
    r_cierre = cliente.get(f"/api/ventas/lider/cierre-diario?fecha={hoy.isoformat()}", headers=h_lider)
    assert r_cierre.status_code == 200
    cierre = r_cierre.json()
    assert cierre["totales"]["cantidad_ventas"] >= 2
    assert cierre["totales"]["unidades_vendidas"] >= 3
    assert "CIERRE DIARIO COMERCIAL" in cierre["texto_whatsapp"]

    r_cierre_pdf = cliente.get(f"/api/ventas/lider/cierre-diario/pdf?fecha={hoy.isoformat()}", headers=h_lider)
    assert r_cierre_pdf.status_code == 200
    assert "application/pdf" in r_cierre_pdf.headers.get("content-type", "")
    assert r_cierre_pdf.content.startswith(b"%PDF")

    r_cierre_xls = cliente.get(f"/api/ventas/lider/cierre-diario/excel?fecha={hoy.isoformat()}", headers=h_lider)
    assert r_cierre_xls.status_code == 200
    wb_cierre = load_workbook(io.BytesIO(r_cierre_xls.content))
    assert "Resumen por Asesor" in wb_cierre.sheetnames
    assert "Detalle de Ventas y Equipos" in wb_cierre.sheetnames

    # 4. Ranking de Más Vendidos
    r_mv = cliente.get(
        f"/api/ventas/lider/mas-vendidos?desde={hoy.isoformat()}&hasta={hoy.isoformat()}",
        headers=h_lider,
    )
    assert r_mv.status_code == 200
    mv = r_mv.json()
    assert mv["items"][0]["producto_modelo"].startswith("Lenovo ThinkPad T14")
    assert mv["items"][0]["unidades_vendidas"] == 2
    assert mv["items"][0]["alerta_stock"] == "SIN_STOCK"
    assert mv["items"][1]["producto_modelo"].startswith("HP EliteBook 840")
    assert mv["items"][1]["stock_actual"] == 1
    assert mv["items"][1]["alerta_stock"] == "STOCK_BAJO"

    r_mv_xls = cliente.get(
        f"/api/ventas/lider/mas-vendidos/excel?desde={hoy.isoformat()}&hasta={hoy.isoformat()}",
        headers=h_lider,
    )
    assert r_mv_xls.status_code == 200

    # 5. Demanda Insatisfecha: 3 solicitudes por distintos medios (WHATSAPP, PASILLO_TIENDA, INSTAGRAM)
    for medio, qty in [("WHATSAPP", 1), ("PASILLO_TIENDA", 2), ("INSTAGRAM", 1)]:
        r_dem = cliente.post(
            "/api/ventas/demanda-sin-stock",
            headers=h_asesor,
            json={
                "sucursal_id": suc1_id,
                "categoria": "LAPTOP",
                "producto_solicitado": "  Lenovo ThinkPad T14 i5 16GB ",
                "cantidad_solicitada": qty,
                "medio_contacto": medio,
                "especificaciones_o_nota": "Busca 512GB SSD",
            },
        )
        assert r_dem.status_code == 201

    r_rep_dem = cliente.get("/api/ventas/demanda-sin-stock/reporte", headers=h_lider)
    assert r_rep_dem.status_code == 200
    rep_dem = r_rep_dem.json()
    assert rep_dem["total_solicitudes"] == 3
    assert rep_dem["total_unidades"] == 4
    assert len(rep_dem["items"]) == 1
    top_dem = rep_dem["items"][0]
    assert top_dem["veces_pedido"] == 3
    assert top_dem["unidades_totales"] == 4
    assert top_dem["desglose_medios"]["WHATSAPP"] == 1
    assert top_dem["desglose_medios"]["PASILLO_TIENDA"] == 1
    assert top_dem["desglose_medios"]["INSTAGRAM"] == 1

    # Exportaciones Excel y PDF de demanda sin stock
    r_dem_xls = cliente.get("/api/ventas/demanda-sin-stock/reporte/excel", headers=h_lider)
    assert r_dem_xls.status_code == 200
    r_dem_pdf = cliente.get("/api/ventas/demanda-sin-stock/reporte/pdf", headers=h_lider)
    assert r_dem_pdf.status_code == 200
    assert r_dem_pdf.content.startswith(b"%PDF")
