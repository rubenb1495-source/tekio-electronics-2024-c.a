from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import io
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_admin_finanzas import NominaEmpleado
from app.modelos_finanzas import (
    EquipoVentas,
    EstadoVenta,
    Pago,
    Venta,
    VentaDetalle,
)
from app.modelos_lider import DemandaSinStock, ZONA_CARACAS, ahora_caracas
from app.modelos_logistica import Equipo, EstadoEquipo
from app.modelos_operaciones import LiquidacionComision, LiquidacionComisionDetalle
from app.modelos_taller import CasoPostventa, EstadoCasoPostventa, TipoCasoPostventa
from app.rutas.logistica import calcular_stock_componente
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import ORIGENES_VENTA_VALIDOS, normalizar_origen_venta
from app.seguridad import obtener_usuario_actual, requerir_roles


enrutador = APIRouter(prefix="/api/ventas", tags=["Panel Líder de Ventas y Demanda"])

ROLES_LIDER: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
    "LIDER_COMERCIAL",
)

ROLES_DEMANDA_REGISTRO: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
    "LIDER_COMERCIAL",
    RolUsuario.LIDER.value,
    RolUsuario.ENCARGADO.value,
    RolUsuario.ASESORA.value,
)

ROLES_DEMANDA_REPORTE_EXPORT: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
    "LIDER_COMERCIAL",
    RolUsuario.LOGISTICA.value,
)

CATEGORIAS_DEMANDA: tuple[str, ...] = (
    "LAPTOP",
    "IPAD_TABLET",
    "COMPONENTE",
    "ACCESORIO",
    "OTRO",
)

MEDIOS_CONTACTO_DEMANDA: tuple[str, ...] = (
    "WHATSAPP",
    "INSTAGRAM",
    "PASILLO_TIENDA",
    "TIKTOK",
    "FACEBOOK",
    "LLAMADA",
    "REFERIDO",
    "OTRO",
)

ETIQUETAS_MEDIO: dict[str, str] = {
    "WHATSAPP": "WhatsApp",
    "INSTAGRAM": "Instagram",
    "PASILLO_TIENDA": "Pasillo / Tienda",
    "TIKTOK": "TikTok",
    "FACEBOOK": "Facebook",
    "LLAMADA": "Llamada",
    "REFERIDO": "Referido",
    "OTRO": "Otro",
}


def _r2(val: Decimal | float | int | None) -> float:
    d = Decimal(str(val or 0))
    return float(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _normalizar_texto_producto(texto: str) -> str:
    limpio = re.sub(r"\s+", " ", (texto or "").strip())
    return limpio.lower()


def _resolver_sucursal_filtro(bd: Session, sucursal: str | None, sucursal_id: int | None = None) -> Sucursal | None:
    if sucursal_id is not None:
        return bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
    if sucursal and sucursal.strip():
        s = sucursal.strip()
        if s.isdigit():
            return bd.query(Sucursal).filter(Sucursal.id == int(s)).first()
        return bd.query(Sucursal).filter(func.lower(Sucursal.nombre) == s.lower()).first()
    return None


def _estilo_encabezado_xlsx(ws, row_idx: int, col_count: int, color_hex: str = "191818") -> None:
    fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
    font = Font(color="FFFFFF", bold=True, size=10)
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = fill
        cell.font = font
        cell.alignment = align
    ws.row_dimensions[row_idx].height = 22


def _autoajustar_columnas_xlsx(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 48)


def _truncar_pdf(texto: str, max_chars: int) -> str:
    txt = (texto or "").replace("\n", " ").strip()
    return txt if len(txt) <= max_chars else txt[: max_chars - 1] + "…"


# ============================================================================
# 1. RESUMEN DE SEGUIMIENTO GLOBAL PARA EL LÍDER DE VENTAS
# ============================================================================


@enrutador.get("/lider/resumen-seguimiento")
def obtener_resumen_seguimiento_lider(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    inicio_mes = hoy.replace(day=1)

    ventas_mes = (
        bd.query(Venta)
        .filter(
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
            Venta.fecha >= inicio_mes,
            Venta.fecha <= hoy,
        )
        .all()
    )
    ventas_hoy = [v for v in ventas_mes if v.fecha == hoy]

    estados_cerrados = {
        EstadoCasoPostventa.ENTREGADO.value,
        EstadoCasoPostventa.RECHAZADO.value,
    }
    casos = bd.query(CasoPostventa).all()
    gt_pendientes = sum(1 for c in casos if c.tipo == TipoCasoPostventa.GARANTIA.value and c.estado not in estados_cerrados)
    gt_entregadas = sum(1 for c in casos if c.tipo == TipoCasoPostventa.GARANTIA.value and c.estado in estados_cerrados)
    st_pendientes = sum(1 for c in casos if c.tipo == TipoCasoPostventa.SERVICIO.value and c.estado not in estados_cerrados)
    st_entregados = sum(1 for c in casos if c.tipo == TipoCasoPostventa.SERVICIO.value and c.estado in estados_cerrados)

    demandas_mes = (
        bd.query(func.count(DemandaSinStock.id))
        .filter(DemandaSinStock.fecha >= datetime(inicio_mes.year, inicio_mes.month, inicio_mes.day, tzinfo=ZONA_CARACAS))
        .scalar()
        or 0
    )

    sucursales = bd.query(Sucursal).order_by(Sucursal.nombre.asc()).all()
    asesores = (
        bd.query(Usuario)
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    equipos_venta = bd.query(EquipoVentas).filter(EquipoVentas.activo.is_(True)).order_by(EquipoVentas.nombre.asc()).all()

    return {
        "fecha_hoy": hoy.isoformat(),
        "ventas_hoy_cantidad": len(ventas_hoy),
        "ventas_hoy_usd": _r2(sum((v.total_promo_usd for v in ventas_hoy), Decimal("0"))),
        "ventas_mes_cantidad": len(ventas_mes),
        "ventas_mes_usd": _r2(sum((v.total_promo_usd for v in ventas_mes), Decimal("0"))),
        "garantias_pendientes": gt_pendientes,
        "garantias_entregadas": gt_entregadas,
        "servicios_pendientes": st_pendientes,
        "servicios_entregados": st_entregados,
        "demandas_sin_stock_mes": int(demandas_mes),
        "sucursales": [{"id": s.id, "nombre": s.nombre, "tipo": s.tipo} for s in sucursales],
        "asesores": [
            {
                "id": u.id,
                "nombre": u.nombre,
                "rol": u.rol,
                "sucursal_id": u.sucursal_id,
                "equipo_venta_id": u.equipo_venta_id,
            }
            for u in asesores
            if u.rol in ("ASESORA", "LIDER_VENTAS", "LIDER", "ENCARGADO", "DIRECCION", "ADMINISTRACION")
        ],
        "equipos_venta": [
            {"id": eq.id, "nombre": eq.nombre, "sucursal_id": eq.sucursal_id, "meta_mensual_usd": _r2(eq.meta_mensual_usd)}
            for eq in equipos_venta
        ],
    }


# ============================================================================
# 2. HISTORIAL DE COMISIONES POR ASESOR CON FILTRO POR ORIGEN DE VENTA
# ============================================================================


@enrutador.get("/lider/comisiones")
def obtener_comisiones_lider(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    equipo_venta_id: int | None = Query(default=None),
    origen_venta: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_hasta = hasta or hoy
    f_desde = desde or f_hasta.replace(day=1)

    suc_obj = _resolver_sucursal_filtro(bd, sucursal, sucursal_id)

    consulta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
            Venta.fecha >= f_desde,
            Venta.fecha <= f_hasta,
        )
        .order_by(Venta.fecha.desc(), Venta.id.desc())
    )
    if suc_obj is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_obj.id)
    if asesor_id is not None:
        consulta = consulta.filter(Venta.asesor_id == asesor_id)

    ventas = consulta.all()

    # Mapear fichas laborales para doble escala (Pasillo / Leads)
    from app.servicios.nomina_calculo import resolver_porcentaje_comision_venta

    nominas = bd.query(NominaEmpleado).all()
    nomina_por_usuario: dict[int, NominaEmpleado] = {n.usuario_id: n for n in nominas}

    # Mapear equipos de venta
    equipos_map = {e.id: e.nombre for e in bd.query(EquipoVentas).all()}

    # Mapear ventas ya liquidadas activamente por (venta_id, usuario_id)
    liq_detalles = (
        bd.query(LiquidacionComisionDetalle)
        .join(LiquidacionComision, LiquidacionComision.id == LiquidacionComisionDetalle.liquidacion_id)
        .filter(LiquidacionComision.estado == "ACTIVA")
        .all()
    )
    liquidadas_map: dict[tuple[int, int], Decimal] = {}
    for d in liq_detalles:
        if d.venta_id is not None:
            k = (d.venta_id, d.usuario_id)
            liquidadas_map[k] = liquidadas_map.get(k, Decimal("0")) + (d.monto_comision_usd or Decimal("0"))

    origen_filtro_norm = (
        normalizar_origen_venta(origen_venta)
        if origen_venta and origen_venta.strip() and origen_venta.strip().upper() != "TODOS"
        else None
    )

    resumen_map: dict[int, dict[str, Any]] = {}
    detalle_filas: list[dict[str, Any]] = []

    for v in ventas:
        if v.asesor_id is None:
            continue
        asesor = v.asesor
        if equipo_venta_id is not None:
            if not asesor or asesor.equipo_venta_id != equipo_venta_id:
                continue

        origen_norm = normalizar_origen_venta(getattr(v, "origen_venta", "") or v.canal_visita)
        if origen_filtro_norm and origen_norm != origen_filtro_norm:
            continue

        # Base comisionable (excluyendo TipoArticulo.SERVICIO, igual que finanzas.py)
        if not v.detalles:
            base_promo = v.total_promo_usd or Decimal("0")
            equipos_desc = ["Venta general"]
        else:
            base_promo = Decimal("0")
            equipos_desc = []
            for det in v.detalles:
                es_servicio = det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value
                if not es_servicio:
                    base_promo += (det.precio_promo_usd or Decimal("0")) * Decimal(det.cantidad or 1)
                if det.equipo is not None:
                    eq_txt = f"{det.equipo.modelo} ({det.equipo.serial})".strip()
                    equipos_desc.append(eq_txt)
                elif det.descripcion:
                    equipos_desc.append(det.descripcion)
                elif det.articulo is not None:
                    equipos_desc.append(det.articulo.descripcion or det.articulo.sku)

        if base_promo <= 0:
            continue

        pct = resolver_porcentaje_comision_venta(nomina_por_usuario.get(v.asesor_id), origen_norm)
        comision = (base_promo * pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        liq_monto = liquidadas_map.get((v.id, v.asesor_id), Decimal("0"))
        es_liquidada = liq_monto > 0
        com_liq = min(comision, liq_monto) if es_liquidada else Decimal("0")
        com_pend = max(Decimal("0"), comision - com_liq)

        uid = v.asesor_id
        if uid not in resumen_map:
            resumen_map[uid] = {
                "asesor_id": uid,
                "asesor_nombre": asesor.nombre if asesor else f"Asesor #{uid}",
                "sucursal": v.sucursal.nombre if v.sucursal else "",
                "equipo_venta": equipos_map.get(asesor.equipo_venta_id, "Sin equipo") if asesor and asesor.equipo_venta_id else "Sin equipo",
                "porcentaje_aplicado": float(pct),
                "cantidad_ventas": 0,
                "monto_total_usd": Decimal("0"),
                "ventas_lead": 0,
                "ventas_pasillo": 0,
                "ventas_otros": 0,
                "desglose_origenes": {o: 0 for o in ORIGENES_VENTA_VALIDOS},
                "comision_acumulada_usd": Decimal("0"),
                "comision_liquidada_usd": Decimal("0"),
                "comision_pendiente_usd": Decimal("0"),
            }

        r = resumen_map[uid]
        r["cantidad_ventas"] += 1
        r["monto_total_usd"] += base_promo
        r["desglose_origenes"][origen_norm] = r["desglose_origenes"].get(origen_norm, 0) + 1
        if origen_norm == "LEAD":
            r["ventas_lead"] += 1
        elif origen_norm == "PASILLO":
            r["ventas_pasillo"] += 1
        else:
            r["ventas_otros"] += 1
        r["comision_acumulada_usd"] += comision
        r["comision_liquidada_usd"] += com_liq
        r["comision_pendiente_usd"] += com_pend

        detalle_filas.append(
            {
                "venta_id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "sucursal": v.sucursal.nombre if v.sucursal else "",
                "asesor_id": uid,
                "asesor_nombre": asesor.nombre if asesor else f"Asesor #{uid}",
                "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                "equipo": ", ".join(equipos_desc) if equipos_desc else "Producto",
                "origen_venta": origen_norm,
                "canal_original": v.canal_visita,
                "base_promo_usd": _r2(base_promo),
                "porcentaje_comision": float(pct),
                "comision_usd": _r2(comision),
                "estado_liquidacion": "LIQUIDADA" if es_liquidada else "PENDIENTE",
            }
        )

    resumen_lista = []
    for item in sorted(resumen_map.values(), key=lambda x: x["monto_total_usd"], reverse=True):
        resumen_lista.append(
            {
                **item,
                "monto_total_usd": _r2(item["monto_total_usd"]),
                "comision_acumulada_usd": _r2(item["comision_acumulada_usd"]),
                "comision_liquidada_usd": _r2(item["comision_liquidada_usd"]),
                "comision_pendiente_usd": _r2(item["comision_pendiente_usd"]),
            }
        )

    return {
        "desde": f_desde.isoformat(),
        "hasta": f_hasta.isoformat(),
        "origen_filtro": origen_filtro_norm or "TODOS",
        "origenes_disponibles": list(ORIGENES_VENTA_VALIDOS),
        "totales": {
            "cantidad_ventas": len(detalle_filas),
            "monto_total_usd": _r2(sum((Decimal(str(x["base_promo_usd"])) for x in detalle_filas), Decimal("0"))),
            "comision_acumulada_usd": _r2(sum((Decimal(str(x["comision_acumulada_usd"])) for x in resumen_lista), Decimal("0"))),
            "comision_liquidada_usd": _r2(sum((Decimal(str(x["comision_liquidada_usd"])) for x in resumen_lista), Decimal("0"))),
            "comision_pendiente_usd": _r2(sum((Decimal(str(x["comision_pendiente_usd"])) for x in resumen_lista), Decimal("0"))),
            "ventas_lead": sum(x["ventas_lead"] for x in resumen_lista),
            "ventas_pasillo": sum(x["ventas_pasillo"] for x in resumen_lista),
            "ventas_otros": sum(x["ventas_otros"] for x in resumen_lista),
        },
        "resumen_asesores": resumen_lista,
        "detalle": detalle_filas,
    }


# ============================================================================
# 3. CIERRE DIARIO COMERCIAL (JSON, WHATSAPP, PDF Y EXCEL)
# ============================================================================


def _construir_cierre_diario_data(
    bd: Session,
    fecha_ref: date,
    sucursal: str | None = None,
) -> dict[str, Any]:
    suc_obj = _resolver_sucursal_filtro(bd, sucursal)

    consulta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
            Venta.fecha == fecha_ref,
        )
        .order_by(Venta.id.asc())
    )
    if suc_obj is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_obj.id)

    ventas = consulta.all()

    # Meta diaria estimada por equipo/asesor (meta_mensual_usd / 26 días hábiles)
    equipos_map = {e.id: e for e in bd.query(EquipoVentas).filter(EquipoVentas.activo.is_(True)).all()}
    miembros_por_equipo: dict[int, int] = {}
    for u in bd.query(Usuario).filter(Usuario.activo.is_(True), Usuario.equipo_venta_id.isnot(None)).all():
        miembros_por_equipo[u.equipo_venta_id] = miembros_por_equipo.get(u.equipo_venta_id, 0) + 1

    unidades_totales = 0
    monto_total = Decimal("0")
    por_origen_exacto: dict[str, int] = {o: 0 for o in ORIGENES_VENTA_VALIDOS}
    por_origen_resumen = {"LEAD": 0, "PASILLO": 0, "OTROS": 0}
    metodos_map: dict[str, dict[str, Any]] = {}
    asesores_map: dict[str, dict[str, Any]] = {}
    detalle_lineas: list[dict[str, Any]] = []

    for v in ventas:
        origen_norm = normalizar_origen_venta(getattr(v, "origen_venta", "") or v.canal_visita)
        por_origen_exacto[origen_norm] = por_origen_exacto.get(origen_norm, 0) + 1
        if origen_norm == "LEAD":
            por_origen_resumen["LEAD"] += 1
        elif origen_norm == "PASILLO":
            por_origen_resumen["PASILLO"] += 1
        else:
            por_origen_resumen["OTROS"] += 1

        monto_v = v.total_promo_usd or Decimal("0")
        monto_total += monto_v

        # Métodos de pago de la venta
        metodos_v: list[str] = []
        for p in (v.pagos or []):
            if p.anulado:
                continue
            nom_inst = p.instrumento.nombre if p.instrumento else "Pago"
            metodos_v.append(nom_inst)
            if nom_inst not in metodos_map:
                metodos_map[nom_inst] = {
                    "metodo": nom_inst,
                    "moneda": p.moneda or "USD",
                    "cantidad": 0,
                    "monto_usd": Decimal("0"),
                }
            metodos_map[nom_inst]["cantidad"] += 1
            metodos_map[nom_inst]["monto_usd"] += p.cubre_promo_usd or p.usd_real or Decimal("0")

        metodos_str = ", ".join(dict.fromkeys(metodos_v)) if metodos_v else ("Cashea" if (v.monto_financiado_cashea_usd or 0) > 0 else "Por confirmar")

        # Asesor
        asesor_key = str(v.asesor_id) if v.asesor_id else "TIENDA"
        asesor_nom = v.asesor.nombre if v.asesor else "Tienda (Sin asesor)"
        if asesor_key not in asesores_map:
            meta_dia = Decimal("0")
            if v.asesor and v.asesor.equipo_venta_id and v.asesor.equipo_venta_id in equipos_map:
                eq_v = equipos_map[v.asesor.equipo_venta_id]
                n_miembros = max(1, miembros_por_equipo.get(eq_v.id, 1))
                meta_dia = (eq_v.meta_mensual_usd / Decimal("26") / Decimal(n_miembros)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            asesores_map[asesor_key] = {
                "asesor_id": v.asesor_id,
                "asesor_nombre": asesor_nom,
                "sucursal": v.sucursal.nombre if v.sucursal else "",
                "cantidad_ventas": 0,
                "unidades_vendidas": 0,
                "monto_total_usd": Decimal("0"),
                "ventas_lead": 0,
                "ventas_pasillo": 0,
                "ventas_otros": 0,
                "meta_dia_usd": meta_dia,
            }

        a_rec = asesores_map[asesor_key]
        a_rec["cantidad_ventas"] += 1
        a_rec["monto_total_usd"] += monto_v
        if origen_norm == "LEAD":
            a_rec["ventas_lead"] += 1
        elif origen_norm == "PASILLO":
            a_rec["ventas_pasillo"] += 1
        else:
            a_rec["ventas_otros"] += 1

        # Detalle línea por línea
        if not v.detalles:
            unidades_totales += 1
            a_rec["unidades_vendidas"] += 1
            detalle_lineas.append(
                {
                    "venta_id": v.id,
                    "numero_venta": v.numero_venta,
                    "sucursal": v.sucursal.nombre if v.sucursal else "",
                    "asesor": asesor_nom,
                    "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                    "producto": "Venta general",
                    "configuracion": "",
                    "serial": "",
                    "cantidad": 1,
                    "origen_venta": origen_norm,
                    "metodos_pago": metodos_str,
                    "monto_usd": _r2(monto_v),
                }
            )
        else:
            for det in v.detalles:
                qty = int(det.cantidad or 1)
                unidades_totales += qty
                a_rec["unidades_vendidas"] += qty
                subtotal = (det.precio_promo_usd or Decimal("0")) * Decimal(qty)
                if det.equipo is not None:
                    prod_nom = det.equipo.modelo or det.descripcion or "Equipo"
                    cfg = det.equipo.configuracion or ""
                    serial = det.equipo.serial or ""
                elif det.articulo is not None:
                    prod_nom = det.articulo.descripcion or det.descripcion or det.articulo.sku or "Artículo"
                    cfg = det.articulo.sku or ""
                    serial = ""
                else:
                    prod_nom = det.descripcion or det.descripcion_servicio or "Item"
                    cfg = ""
                    serial = ""

                detalle_lineas.append(
                    {
                        "venta_id": v.id,
                        "numero_venta": v.numero_venta,
                        "sucursal": v.sucursal.nombre if v.sucursal else "",
                        "asesor": asesor_nom,
                        "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                        "producto": prod_nom,
                        "configuracion": cfg,
                        "serial": serial,
                        "cantidad": qty,
                        "origen_venta": origen_norm,
                        "metodos_pago": metodos_str,
                        "monto_usd": _r2(subtotal),
                    }
                )

    resumen_asesores = []
    for rec in sorted(asesores_map.values(), key=lambda x: x["monto_total_usd"], reverse=True):
        meta_d = rec["meta_dia_usd"]
        avance = float(((rec["monto_total_usd"] / meta_d) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if meta_d > 0 else None
        resumen_asesores.append(
            {
                "asesor_id": rec["asesor_id"],
                "asesor_nombre": rec["asesor_nombre"],
                "sucursal": rec["sucursal"],
                "cantidad_ventas": rec["cantidad_ventas"],
                "unidades_vendidas": rec["unidades_vendidas"],
                "monto_total_usd": _r2(rec["monto_total_usd"]),
                "ventas_lead": rec["ventas_lead"],
                "ventas_pasillo": rec["ventas_pasillo"],
                "ventas_otros": rec["ventas_otros"],
                "meta_dia_usd": _r2(meta_d),
                "avance_meta_pct": avance,
            }
        )

    por_metodo_pago = [
        {
            "metodo": m["metodo"],
            "moneda": m["moneda"],
            "cantidad": m["cantidad"],
            "monto_usd": _r2(m["monto_usd"]),
            "es_canje_inventario": "parte de pago" in (m["metodo"] or "").lower(),
        }
        for m in sorted(metodos_map.values(), key=lambda x: x["monto_usd"], reverse=True)
    ]
    cobros_liquidos = [m for m in por_metodo_pago if not m["es_canje_inventario"]]
    canjes_no_liquidos = [m for m in por_metodo_pago if m["es_canje_inventario"]]
    total_cobros_liquidos_usd = _r2(
        sum((Decimal(str(m["monto_usd"])) for m in cobros_liquidos), Decimal("0"))
    )
    total_canjes_inventario_usd = _r2(
        sum((Decimal(str(m["monto_usd"])) for m in canjes_no_liquidos), Decimal("0"))
    )

    suc_label = suc_obj.nombre if suc_obj else "Todas las sedes"
    lineas_wa = [
        f"*CIERRE DIARIO COMERCIAL - TEKIO ELECTRONICS*",
        f"Fecha: {fecha_ref.strftime('%d/%m/%Y')} | Sede: {suc_label}",
        "",
        f"*RESUMEN DEL DÍA*",
        f"- Ventas: {len(ventas)} | Unidades: {unidades_totales}",
        f"- Total Facturado: ${_r2(monto_total):,.2f}",
        f"- Origen: Leads ({por_origen_resumen['LEAD']}) | Pasillo ({por_origen_resumen['PASILLO']}) | Otros ({por_origen_resumen['OTROS']})",
    ]
    if cobros_liquidos:
        lineas_wa.append("")
        lineas_wa.append(f"*COBROS LÍQUIDOS (EFECTIVO / BANCOS / CASHEA) · ${total_cobros_liquidos_usd:,.2f}*")
        for mp in cobros_liquidos:
            lineas_wa.append(f"- {mp['metodo']}: ${mp['monto_usd']:,.2f} ({mp['cantidad']})")
    if canjes_no_liquidos:
        lineas_wa.append("")
        lineas_wa.append(f"*CANJES / NO LÍQUIDOS (ENTRAN A INVENTARIO) · ${total_canjes_inventario_usd:,.2f}*")
        for mp in canjes_no_liquidos:
            lineas_wa.append(f"- {mp['metodo']}: ${mp['monto_usd']:,.2f} ({mp['cantidad']})")
    if resumen_asesores:
        lineas_wa.append("")
        lineas_wa.append("*RESUMEN POR ASESOR*")
        for a in resumen_asesores:
            lineas_wa.append(
                f"- {a['asesor_nombre']}: {a['unidades_vendidas']} uds | ${a['monto_total_usd']:,.2f} "
                f"(Leads: {a['ventas_lead']} / Pasillo: {a['ventas_pasillo']})"
            )
    if detalle_lineas:
        lineas_wa.append("")
        lineas_wa.append("*DETALLE DE EQUIPOS VENDIDOS*")
        for d in detalle_lineas[:30]:
            cfg_txt = f" · {d['configuracion']}" if d["configuracion"] else ""
            ser_txt = f" [S/N: {d['serial']}]" if d["serial"] else ""
            lineas_wa.append(
                f"- {d['numero_venta']} | {d['asesor']} | {d['producto']}{cfg_txt}{ser_txt} | {d['origen_venta']} | ${d['monto_usd']:,.2f}"
            )

    return {
        "fecha": fecha_ref.isoformat(),
        "sucursal_filtro": suc_label,
        "generado_en": ahora_caracas().isoformat(),
        "totales": {
            "cantidad_ventas": len(ventas),
            "unidades_vendidas": unidades_totales,
            "monto_total_usd": _r2(monto_total),
            "por_origen": por_origen_resumen,
            "por_origen_exacto": por_origen_exacto,
            "por_metodo_pago": por_metodo_pago,
            "cobros_liquidos": cobros_liquidos,
            "canjes_no_liquidos": canjes_no_liquidos,
            "total_cobros_liquidos_usd": total_cobros_liquidos_usd,
            "total_canjes_inventario_usd": total_canjes_inventario_usd,
        },
        "resumen_asesores": resumen_asesores,
        "detalle": detalle_lineas,
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/lider/cierre-diario")
def obtener_cierre_diario_lider(
    fecha: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_ref = fecha or obtener_fecha_hoy()
    return _construir_cierre_diario_data(bd, fecha_ref, sucursal)


@enrutador.get("/lider/cierre-diario/excel")
def exportar_cierre_diario_excel(
    fecha: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_ref = fecha or obtener_fecha_hoy()
    data = _construir_cierre_diario_data(bd, fecha_ref, sucursal)

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Resumen por Asesor"

    ws1.append(["TEKIO ELECTRONICS — CIERRE DIARIO COMERCIAL"])
    ws1["A1"].font = Font(bold=True, size=13, color="191818")
    ws1.append([
        f"Fecha: {data['fecha']}",
        f"Sede: {data['sucursal_filtro']}",
        f"Ventas: {data['totales']['cantidad_ventas']}",
        f"Unidades: {data['totales']['unidades_vendidas']}",
        f"Total USD: ${data['totales']['monto_total_usd']:,.2f}",
        f"Cobros Líquidos: ${data['totales'].get('total_cobros_liquidos_usd', 0):,.2f}",
        f"Canjes a Inventario: ${data['totales'].get('total_canjes_inventario_usd', 0):,.2f}",
    ])
    ws1.append([])

    headers1 = ["Asesor", "Sucursal", "Ventas", "Unidades", "Total USD", "Leads", "Pasillo", "Otros", "Meta Día USD", "Avance %"]
    ws1.append(headers1)
    _estilo_encabezado_xlsx(ws1, 4, len(headers1))

    for a in data["resumen_asesores"]:
        ws1.append([
            a["asesor_nombre"],
            a["sucursal"],
            a["cantidad_ventas"],
            a["unidades_vendidas"],
            a["monto_total_usd"],
            a["ventas_lead"],
            a["ventas_pasillo"],
            a["ventas_otros"],
            a["meta_dia_usd"],
            f"{a['avance_meta_pct']}%" if a["avance_meta_pct"] is not None else "—",
        ])

    _autoajustar_columnas_xlsx(ws1)

    ws2 = wb.create_sheet("Detalle de Ventas y Equipos")
    headers2 = ["N° Nota", "Sucursal", "Asesor", "Cliente", "Producto / Equipo", "Configuración", "Serial", "Cant.", "Origen", "Métodos de Pago", "Monto USD"]
    ws2.append(headers2)
    _estilo_encabezado_xlsx(ws2, 1, len(headers2), color_hex="E85A28")

    for d in data["detalle"]:
        ws2.append([
            d["numero_venta"],
            d["sucursal"],
            d["asesor"],
            d["cliente"],
            d["producto"],
            d["configuracion"],
            d["serial"],
            d["cantidad"],
            d["origen_venta"],
            d["metodos_pago"],
            d["monto_usd"],
        ])

    _autoajustar_columnas_xlsx(ws2)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"Cierre_Diario_Comercial_{data['fecha']}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@enrutador.get("/lider/cierre-diario/pdf")
def exportar_cierre_diario_pdf(
    fecha: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_ref = fecha or obtener_fecha_hoy()
    data = _construir_cierre_diario_data(bd, fecha_ref, sucursal)

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    margen = 0.55 * inch

    def dibujar_cabecera() -> float:
        pdf.setFillColor(colors.HexColor("#191818"))
        pdf.rect(0, h - 0.95 * inch, w, 0.95 * inch, fill=1, stroke=0)
        pdf.setFillColor(colors.HexColor("#E85A28"))
        pdf.rect(0, h - 1.00 * inch, w, 0.05 * inch, fill=1, stroke=0)

        pdf.setFillColor(colors.white)
        pdf.setFont("Helvetica-Bold", 15)
        pdf.drawString(margen, h - 0.45 * inch, "TEKIO ELECTRONICS · CIERRE DIARIO COMERCIAL")
        pdf.setFont("Helvetica", 9)
        pdf.drawString(
            margen,
            h - 0.72 * inch,
            f"Fecha: {data['fecha']}   |   Sede: {data['sucursal_filtro']}   |   Zona: America/Caracas",
        )
        return h - 1.28 * inch

    y = dibujar_cabecera()

    # KPI Box
    tot = data["totales"]
    pdf.setFillColor(colors.HexColor("#F6F6F6"))
    pdf.roundRect(margen, y - 0.52 * inch, w - 2 * margen, 0.52 * inch, 6, fill=1, stroke=0)
    pdf.setFillColor(colors.HexColor("#191818"))
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(margen + 12, y - 0.22 * inch, f"Ventas: {tot['cantidad_ventas']}   |   Unidades: {tot['unidades_vendidas']}   |   Total Facturado: ${tot['monto_total_usd']:,.2f}")
    pdf.setFont("Helvetica", 8.5)
    pdf.setFillColor(colors.HexColor("#525252"))
    pdf.drawString(
        margen + 12,
        y - 0.40 * inch,
        (
            f"Cobros Líquidos (Efec./Bancos/Cashea): ${tot.get('total_cobros_liquidos_usd', 0):,.2f}   |   "
            f"Canjes / No Líquidos (Inventario): ${tot.get('total_canjes_inventario_usd', 0):,.2f}   |   "
            f"Leads ({tot['por_origen']['LEAD']}) · Pasillo ({tot['por_origen']['PASILLO']})"
        ),
    )
    y -= 0.78 * inch

    # Resumen por Asesor
    pdf.setFillColor(colors.HexColor("#191818"))
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawString(margen, y, "1. Resumen por Asesor")
    y -= 0.22 * inch

    pdf.setFillColor(colors.HexColor("#191818"))
    pdf.rect(margen, y - 0.18 * inch, w - 2 * margen, 0.22 * inch, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(margen + 6, y - 0.12 * inch, "Asesor")
    pdf.drawString(margen + 165, y - 0.12 * inch, "Sede")
    pdf.drawRightString(margen + 270, y - 0.12 * inch, "Uds")
    pdf.drawRightString(margen + 335, y - 0.12 * inch, "Leads/Pas.")
    pdf.drawRightString(margen + 425, y - 0.12 * inch, "Total USD")
    pdf.drawRightString(w - margen - 6, y - 0.12 * inch, "Meta Día")
    y -= 0.28 * inch

    pdf.setFont("Helvetica", 8)
    for idx, a in enumerate(data["resumen_asesores"]):
        if y < 1.0 * inch:
            pdf.showPage()
            y = dibujar_cabecera()
        if idx % 2 == 1:
            pdf.setFillColor(colors.HexColor("#FAFAFA"))
            pdf.rect(margen, y - 0.05 * inch, w - 2 * margen, 0.20 * inch, fill=1, stroke=0)
        pdf.setFillColor(colors.HexColor("#191818"))
        pdf.drawString(margen + 6, y, _truncar_pdf(a["asesor_nombre"], 28))
        pdf.drawString(margen + 165, y, _truncar_pdf(a["sucursal"], 16))
        pdf.drawRightString(margen + 270, y, str(a["unidades_vendidas"]))
        pdf.drawRightString(margen + 335, y, f"{a['ventas_lead']}/{a['ventas_pasillo']}")
        pdf.drawRightString(margen + 425, y, f"${a['monto_total_usd']:,.2f}")
        pdf.drawRightString(w - margen - 6, y, f"${a['meta_dia_usd']:,.2f}")
        y -= 0.21 * inch

    y -= 0.18 * inch
    if y < 1.5 * inch:
        pdf.showPage()
        y = dibujar_cabecera()

    # Detalle de Ventas
    pdf.setFillColor(colors.HexColor("#191818"))
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawString(margen, y, "2. Detalle de Ventas y Equipos")
    y -= 0.22 * inch

    pdf.setFillColor(colors.HexColor("#E85A28"))
    pdf.rect(margen, y - 0.18 * inch, w - 2 * margen, 0.22 * inch, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 7.5)
    pdf.drawString(margen + 4, y - 0.12 * inch, "Nota")
    pdf.drawString(margen + 52, y - 0.12 * inch, "Asesor")
    pdf.drawString(margen + 135, y - 0.12 * inch, "Cliente")
    pdf.drawString(margen + 225, y - 0.12 * inch, "Equipo / Producto")
    pdf.drawString(margen + 390, y - 0.12 * inch, "Origen")
    pdf.drawRightString(w - margen - 4, y - 0.12 * inch, "Monto USD")
    y -= 0.28 * inch

    pdf.setFont("Helvetica", 7.5)
    for idx, d in enumerate(data["detalle"]):
        if y < 0.85 * inch:
            pdf.showPage()
            y = dibujar_cabecera()
        if idx % 2 == 1:
            pdf.setFillColor(colors.HexColor("#FAFAFA"))
            pdf.rect(margen, y - 0.05 * inch, w - 2 * margen, 0.20 * inch, fill=1, stroke=0)
        pdf.setFillColor(colors.HexColor("#191818"))
        prod_full = d["producto"] + (f" ({d['serial']})" if d["serial"] else "")
        pdf.drawString(margen + 4, y, _truncar_pdf(d["numero_venta"], 10))
        pdf.drawString(margen + 52, y, _truncar_pdf(d["asesor"], 15))
        pdf.drawString(margen + 135, y, _truncar_pdf(d["cliente"], 16))
        pdf.drawString(margen + 225, y, _truncar_pdf(prod_full, 30))
        pdf.drawString(margen + 390, y, _truncar_pdf(d["origen_venta"], 12))
        pdf.drawRightString(w - margen - 4, y, f"${d['monto_usd']:,.2f}")
        y -= 0.20 * inch

    pdf.save()
    buf.seek(0)
    filename = f"Cierre_Diario_Comercial_{data['fecha']}.pdf"
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ============================================================================
# 4. RANKING DE EQUIPOS Y PRODUCTOS MÁS VENDIDOS
# ============================================================================


def _construir_mas_vendidos_data(
    bd: Session,
    desde: date | None,
    hasta: date | None,
    sucursal: str | None,
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_hasta = hasta or hoy
    f_desde = desde or (f_hasta - timedelta(days=30))
    suc_obj = _resolver_sucursal_filtro(bd, sucursal)

    consulta = (
        bd.query(VentaDetalle)
        .join(Venta, Venta.id == VentaDetalle.venta_id)
        .options(
            joinedload(VentaDetalle.equipo),
            joinedload(VentaDetalle.articulo),
            joinedload(VentaDetalle.venta),
        )
        .filter(
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
            Venta.fecha >= f_desde,
            Venta.fecha <= f_hasta,
        )
    )
    if suc_obj is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_obj.id)

    detalles = consulta.all()

    # Precalcular stock actual disponible de equipos LISTO agrupados por (modelo_norm, config_norm)
    eq_q = bd.query(Equipo).filter(Equipo.estado == EstadoEquipo.LISTO.value)
    if suc_obj is not None:
        eq_q = eq_q.filter(Equipo.ubicacion_id == suc_obj.id)
    stock_equipos_map: dict[str, int] = {}
    for eq in eq_q.all():
        clave_eq = _normalizar_texto_producto(f"{eq.modelo} {eq.configuracion}")
        stock_equipos_map[clave_eq] = stock_equipos_map.get(clave_eq, 0) + 1

    sucursales_activas = bd.query(Sucursal).all()
    suc_ids_stock = [suc_obj.id] if suc_obj else [s.id for s in sucursales_activas]

    grupos: dict[str, dict[str, Any]] = {}
    total_unidades = 0
    total_facturado = Decimal("0")

    for det in detalles:
        qty = int(det.cantidad or 1)
        subtotal = (det.precio_promo_usd or Decimal("0")) * Decimal(qty)
        total_unidades += qty
        total_facturado += subtotal

        if det.equipo is not None:
            modelo_txt = (det.equipo.modelo or det.descripcion or "Equipo").strip()
            cfg_txt = (det.equipo.configuracion or "").strip()
            clave = f"EQ::{_normalizar_texto_producto(f'{modelo_txt} {cfg_txt}')}"
            etiqueta = f"{modelo_txt} · {cfg_txt}".strip(" ·")
            tipo_item = "EQUIPO"
            stock_clave = _normalizar_texto_producto(f"{modelo_txt} {cfg_txt}")
            art_id = None
        elif det.articulo is not None:
            sku_txt = (det.articulo.sku or "").strip()
            nom_txt = (det.articulo.descripcion or det.descripcion or sku_txt or "Artículo").strip()
            clave = f"ART::{det.articulo.id}"
            etiqueta = nom_txt
            cfg_txt = sku_txt
            tipo_item = det.articulo.tipo or "COMPONENTE"
            stock_clave = ""
            art_id = det.articulo.id
        else:
            nom_txt = (det.descripcion or det.descripcion_servicio or "Producto").strip()
            clave = f"TXT::{_normalizar_texto_producto(nom_txt)}"
            etiqueta = nom_txt
            cfg_txt = ""
            tipo_item = "OTRO"
            stock_clave = ""
            art_id = None

        if clave not in grupos:
            if tipo_item == "EQUIPO":
                stock_disp = stock_equipos_map.get(stock_clave, 0)
            elif art_id is not None and tipo_item != TipoArticulo.SERVICIO.value:
                stock_disp = sum(calcular_stock_componente(bd, art_id, sid) for sid in suc_ids_stock)
            else:
                stock_disp = None

            grupos[clave] = {
                "tipo": tipo_item,
                "producto_modelo": etiqueta,
                "configuracion_o_sku": cfg_txt,
                "unidades_vendidas": 0,
                "total_facturado_usd": Decimal("0"),
                "stock_actual": stock_disp,
            }

        grupos[clave]["unidades_vendidas"] += qty
        grupos[clave]["total_facturado_usd"] += subtotal

    ordenados = sorted(
        grupos.values(),
        key=lambda x: (x["unidades_vendidas"], x["total_facturado_usd"]),
        reverse=True,
    )

    ranking = []
    for idx, g in enumerate(ordenados, start=1):
        part_pct = (
            round((g["unidades_vendidas"] / total_unidades) * 100.0, 2)
            if total_unidades > 0
            else 0.0
        )
        stock_val = g["stock_actual"]
        if stock_val is None:
            alerta = "NA"
        elif stock_val <= 0:
            alerta = "SIN_STOCK"
        elif stock_val <= 2:
            alerta = "STOCK_BAJO"
        else:
            alerta = "OK"

        ranking.append(
            {
                "ranking": idx,
                "tipo": g["tipo"],
                "producto_modelo": g["producto_modelo"],
                "configuracion_o_sku": g["configuracion_o_sku"],
                "unidades_vendidas": g["unidades_vendidas"],
                "participacion_pct": part_pct,
                "total_facturado_usd": _r2(g["total_facturado_usd"]),
                "stock_actual": stock_val,
                "alerta_stock": alerta,
            }
        )

    return {
        "desde": f_desde.isoformat(),
        "hasta": f_hasta.isoformat(),
        "sucursal_filtro": suc_obj.nombre if suc_obj else "Todas las sedes",
        "total_unidades": total_unidades,
        "total_facturado_usd": _r2(total_facturado),
        "productos_sin_stock_en_ranking": sum(1 for r in ranking if r["alerta_stock"] == "SIN_STOCK"),
        "productos_stock_bajo_en_ranking": sum(1 for r in ranking if r["alerta_stock"] == "STOCK_BAJO"),
        "items": ranking,
    }


@enrutador.get("/lider/mas-vendidos")
def obtener_mas_vendidos_lider(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _construir_mas_vendidos_data(bd, desde, hasta, sucursal)


@enrutador.get("/lider/mas-vendidos/excel")
def exportar_mas_vendidos_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    data = _construir_mas_vendidos_data(bd, desde, hasta, sucursal)
    wb = Workbook()
    ws = wb.active
    ws.title = "Ranking Más Vendidos"

    ws.append(["TEKIO ELECTRONICS — RANKING DE EQUIPOS Y PRODUCTOS MÁS VENDIDOS"])
    ws["A1"].font = Font(bold=True, size=13, color="191818")
    ws.append([f"Período: {data['desde']} al {data['hasta']}", f"Sede: {data['sucursal_filtro']}", f"Total Unidades: {data['total_unidades']}", f"Total Facturado: ${data['total_facturado_usd']:,.2f}"])
    ws.append([])

    headers = ["Ranking", "Tipo", "Producto / Modelo", "Configuración / SKU", "Unidades Vendidas", "% Participación", "Total Facturado USD", "Stock Actual", "Alerta Stock"]
    ws.append(headers)
    _estilo_encabezado_xlsx(ws, 4, len(headers))

    for r in data["items"]:
        ws.append([
            r["ranking"],
            r["tipo"],
            r["producto_modelo"],
            r["configuracion_o_sku"],
            r["unidades_vendidas"],
            f"{r['participacion_pct']}%",
            r["total_facturado_usd"],
            r["stock_actual"] if r["stock_actual"] is not None else "—",
            r["alerta_stock"],
        ])

    _autoajustar_columnas_xlsx(ws)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"Mas_Vendidos_{data['desde']}_a_{data['hasta']}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ============================================================================
# 5. DEMANDA INSATISFECHA (PRODUCTOS MÁS PEDIDOS SIN STOCK)
# ============================================================================


class DemandaSinStockCrearEntrada(BaseModel):
    sucursal: str | None = Field(default=None, max_length=120)
    sucursal_id: int | None = None
    categoria: str = Field(default="LAPTOP", max_length=30)
    producto_solicitado: str = Field(min_length=2, max_length=220)
    especificaciones_o_nota: str = Field(default="", max_length=1000)
    cantidad_solicitada: int = Field(default=1, ge=1, le=500)
    medio_contacto: str = Field(default="WHATSAPP", max_length=30)
    telefono_cliente: str = Field(default="", max_length=40)


def _serializar_demanda(d: DemandaSinStock) -> dict[str, Any]:
    return {
        "id": d.id,
        "fecha": d.fecha.isoformat() if d.fecha else None,
        "sucursal_id": d.sucursal_id,
        "sucursal": d.sucursal,
        "usuario_id": d.usuario_id,
        "usuario_nombre": d.usuario.nombre if d.usuario else "",
        "categoria": d.categoria,
        "producto_solicitado": d.producto_solicitado,
        "especificaciones_o_nota": d.especificaciones_o_nota,
        "cantidad_solicitada": d.cantidad_solicitada,
        "medio_contacto": d.medio_contacto,
        "medio_etiqueta": ETIQUETAS_MEDIO.get(d.medio_contacto, d.medio_contacto),
        "telefono_cliente": d.telefono_cliente,
    }


@enrutador.post("/demanda-sin-stock", status_code=status.HTTP_201_CREATED)
def registrar_demanda_sin_stock(
    datos: DemandaSinStockCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_REGISTRO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cat = datos.categoria.strip().upper()
    if cat not in CATEGORIAS_DEMANDA:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Categoría inválida. Permitidas: {', '.join(CATEGORIAS_DEMANDA)}.",
        )
    medio = datos.medio_contacto.strip().upper()
    if medio not in MEDIOS_CONTACTO_DEMANDA:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Medio de contacto inválido. Permitidos: {', '.join(MEDIOS_CONTACTO_DEMANDA)}.",
        )

    suc_obj = _resolver_sucursal_filtro(bd, datos.sucursal, datos.sucursal_id)
    if suc_obj is None and usuario_actual.sucursal_id:
        suc_obj = bd.query(Sucursal).filter(Sucursal.id == usuario_actual.sucursal_id).first()

    suc_nombre = suc_obj.nombre if suc_obj else (datos.sucursal.strip() if datos.sucursal else "General")
    prod_limpio = re.sub(r"\s+", " ", datos.producto_solicitado.strip())
    prod_norm = _normalizar_texto_producto(prod_limpio)

    registro = DemandaSinStock(
        fecha=ahora_caracas(),
        sucursal_id=suc_obj.id if suc_obj else None,
        sucursal=suc_nombre,
        usuario_id=usuario_actual.id,
        categoria=cat,
        producto_solicitado=prod_limpio,
        producto_normalizado=prod_norm,
        especificaciones_o_nota=datos.especificaciones_o_nota.strip(),
        cantidad_solicitada=datos.cantidad_solicitada,
        medio_contacto=medio,
        telefono_cliente=datos.telefono_cliente.strip(),
    )
    bd.add(registro)
    bd.commit()
    bd.refresh(registro)
    registro = (
        bd.query(DemandaSinStock)
        .options(joinedload(DemandaSinStock.usuario))
        .filter(DemandaSinStock.id == registro.id)
        .first()
    )
    return _serializar_demanda(registro)


@enrutador.get("/demanda-sin-stock/sugerencias")
def listar_sugerencias_demanda(
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_REGISTRO)),
    bd: Session = Depends(obtener_bd),
) -> list[str]:
    consulta = (
        bd.query(DemandaSinStock.producto_solicitado, func.count(DemandaSinStock.id).label("cnt"))
        .group_by(DemandaSinStock.producto_solicitado)
        .order_by(func.count(DemandaSinStock.id).desc())
    )
    if q and q.strip():
        consulta = consulta.filter(DemandaSinStock.producto_normalizado.ilike(f"%{q.strip().lower()}%"))
    return [row[0] for row in consulta.limit(25).all()]


def _filtrar_query_demanda(
    bd: Session,
    desde: date | None = None,
    hasta: date | None = None,
    sucursal: str | None = None,
    categoria: str | None = None,
    medio_contacto: str | None = None,
    q: str | None = None,
):
    consulta = bd.query(DemandaSinStock).options(joinedload(DemandaSinStock.usuario))
    if desde is not None:
        consulta = consulta.filter(
            DemandaSinStock.fecha >= datetime(desde.year, desde.month, desde.day, 0, 0, 0, tzinfo=ZONA_CARACAS)
        )
    if hasta is not None:
        consulta = consulta.filter(
            DemandaSinStock.fecha <= datetime(hasta.year, hasta.month, hasta.day, 23, 59, 59, tzinfo=ZONA_CARACAS)
        )
    if sucursal and sucursal.strip():
        suc_obj = _resolver_sucursal_filtro(bd, sucursal)
        if suc_obj:
            consulta = consulta.filter(
                (DemandaSinStock.sucursal_id == suc_obj.id)
                | (func.lower(DemandaSinStock.sucursal) == suc_obj.nombre.lower())
            )
        else:
            consulta = consulta.filter(func.lower(DemandaSinStock.sucursal) == sucursal.strip().lower())
    if categoria and categoria.strip() and categoria.strip().upper() != "TODAS":
        consulta = consulta.filter(DemandaSinStock.categoria == categoria.strip().upper())
    if medio_contacto and medio_contacto.strip() and medio_contacto.strip().upper() != "TODOS":
        consulta = consulta.filter(DemandaSinStock.medio_contacto == medio_contacto.strip().upper())
    if q and q.strip():
        consulta = consulta.filter(DemandaSinStock.producto_normalizado.ilike(f"%{q.strip().lower()}%"))
    return consulta.order_by(DemandaSinStock.fecha.desc(), DemandaSinStock.id.desc())


@enrutador.get("/demanda-sin-stock")
def listar_demanda_sin_stock(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_REGISTRO)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    registros = _filtrar_query_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto, q).limit(300).all()
    return [_serializar_demanda(d) for d in registros]


def _construir_reporte_demanda(
    bd: Session,
    desde: date | None = None,
    hasta: date | None = None,
    sucursal: str | None = None,
    categoria: str | None = None,
    medio_contacto: str | None = None,
) -> dict[str, Any]:
    registros = _filtrar_query_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto).all()

    agrupado: dict[str, dict[str, Any]] = {}
    resumen_medios: dict[str, int] = {}

    for r in registros:
        key = r.producto_normalizado or _normalizar_texto_producto(r.producto_solicitado)
        resumen_medios[r.medio_contacto] = resumen_medios.get(r.medio_contacto, 0) + 1
        if key not in agrupado:
            agrupado[key] = {
                "producto_solicitado": r.producto_solicitado,
                "producto_normalizado": key,
                "categoria": r.categoria,
                "veces_pedido": 0,
                "unidades_totales": 0,
                "desglose_medios": {},
                "ultima_fecha": r.fecha.isoformat() if r.fecha else None,
                "notas": [],
                "telefonos_clientes": [],
            }
        g = agrupado[key]
        g["veces_pedido"] += 1
        g["unidades_totales"] += int(r.cantidad_solicitada or 1)
        g["desglose_medios"][r.medio_contacto] = g["desglose_medios"].get(r.medio_contacto, 0) + 1
        if r.especificaciones_o_nota and r.especificaciones_o_nota not in g["notas"] and len(g["notas"]) < 5:
            g["notas"].append(r.especificaciones_o_nota)
        if r.telefono_cliente and r.telefono_cliente not in g["telefonos_clientes"]:
            g["telefonos_clientes"].append(r.telefono_cliente)

    items = sorted(
        agrupado.values(),
        key=lambda x: (x["veces_pedido"], x["unidades_totales"]),
        reverse=True,
    )

    total_solicitudes = len(registros)
    total_unidades = sum(int(r.cantidad_solicitada or 1) for r in registros)

    lineas_wa = [
        "*REPORTE DE DEMANDA INSATISFECHA (SIN STOCK) - TEKIO*",
        f"Solicitudes: {total_solicitudes} | Unidades pedidas: {total_unidades}",
        "",
        "*TOP PRODUCTOS MÁS PEDIDOS*",
    ]
    for idx, it in enumerate(items[:15], start=1):
        medios_txt = ", ".join(
            f"{ETIQUETAS_MEDIO.get(m, m)}: {cnt}" for m, cnt in it["desglose_medios"].items()
        )
        lineas_wa.append(
            f"{idx}. {it['producto_solicitado']} — {it['veces_pedido']} veces ({it['unidades_totales']} uds) [{medios_txt}]"
        )

    return {
        "desde": desde.isoformat() if desde else None,
        "hasta": hasta.isoformat() if hasta else None,
        "sucursal_filtro": sucursal or "Todas las sedes",
        "total_solicitudes": total_solicitudes,
        "total_unidades": total_unidades,
        "productos_unicos": len(items),
        "resumen_medios": resumen_medios,
        "items": items,
        "detalle": [_serializar_demanda(r) for r in registros],
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/demanda-sin-stock/reporte")
def obtener_reporte_demanda(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_REGISTRO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _construir_reporte_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto)


@enrutador.get("/demanda-sin-stock/reporte/excel")
def exportar_reporte_demanda_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_REPORTE_EXPORT)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    data = _construir_reporte_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto)

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Resumen Compras Futuras"
    ws1.append(["TEKIO ELECTRONICS — DEMANDA INSATISFECHA (PRODUCTOS SIN STOCK)"])
    ws1["A1"].font = Font(bold=True, size=13, color="191818")
    ws1.append([f"Total solicitudes: {data['total_solicitudes']}", f"Unidades pedidas: {data['total_unidades']}", f"Sede: {data['sucursal_filtro']}"])
    ws1.append([])

    headers1 = ["#", "Producto Solicitado", "Categoría", "Veces Pedido", "Unidades Totales", "Desglose por Medio", "Última Solicitud", "Notas / Specs"]
    ws1.append(headers1)
    _estilo_encabezado_xlsx(ws1, 4, len(headers1))

    for idx, it in enumerate(data["items"], start=1):
        medios_str = ", ".join(f"{ETIQUETAS_MEDIO.get(k, k)}: {v}" for k, v in it["desglose_medios"].items())
        ws1.append([
            idx,
            it["producto_solicitado"],
            it["categoria"],
            it["veces_pedido"],
            it["unidades_totales"],
            medios_str,
            (it["ultima_fecha"] or "")[:10],
            " | ".join(it["notas"]),
        ])
    _autoajustar_columnas_xlsx(ws1)

    ws2 = wb.create_sheet("Detalle Solicitudes")
    headers2 = ["Fecha", "Sede", "Registrado por", "Categoría", "Producto", "Cant.", "Medio", "Teléfono Cliente", "Especificaciones / Nota"]
    ws2.append(headers2)
    _estilo_encabezado_xlsx(ws2, 1, len(headers2), color_hex="E85A28")

    for d in data["detalle"]:
        ws2.append([
            (d["fecha"] or "")[:16].replace("T", " "),
            d["sucursal"],
            d["usuario_nombre"],
            d["categoria"],
            d["producto_solicitado"],
            d["cantidad_solicitada"],
            d["medio_etiqueta"],
            d["telefono_cliente"],
            d["especificaciones_o_nota"],
        ])
    _autoajustar_columnas_xlsx(ws2)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Demanda_Sin_Stock_Tekio.xlsx"'},
    )


@enrutador.get("/demanda-sin-stock/reporte/pdf")
def exportar_reporte_demanda_pdf(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_REPORTE_EXPORT)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    data = _construir_reporte_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto)

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    margen = 0.55 * inch

    def dibujar_cabecera() -> float:
        pdf.setFillColor(colors.HexColor("#191818"))
        pdf.rect(0, h - 0.95 * inch, w, 0.95 * inch, fill=1, stroke=0)
        pdf.setFillColor(colors.HexColor("#E85A28"))
        pdf.rect(0, h - 1.00 * inch, w, 0.05 * inch, fill=1, stroke=0)
        pdf.setFillColor(colors.white)
        pdf.setFont("Helvetica-Bold", 14)
        pdf.drawString(margen, h - 0.45 * inch, "TEKIO ELECTRONICS · DEMANDA INSATISFECHA (SIN STOCK)")
        pdf.setFont("Helvetica", 9)
        pdf.drawString(
            margen,
            h - 0.72 * inch,
            f"Sede: {data['sucursal_filtro']}   |   Solicitudes: {data['total_solicitudes']}   |   Unidades: {data['total_unidades']}",
        )
        return h - 1.30 * inch

    y = dibujar_cabecera()

    # Distribución por medio
    if data["resumen_medios"]:
        medios_txt = "   ·   ".join(
            f"{ETIQUETAS_MEDIO.get(k, k)}: {v}" for k, v in data["resumen_medios"].items()
        )
        pdf.setFillColor(colors.HexColor("#F6F6F6"))
        pdf.roundRect(margen, y - 0.36 * inch, w - 2 * margen, 0.36 * inch, 5, fill=1, stroke=0)
        pdf.setFillColor(colors.HexColor("#191818"))
        pdf.setFont("Helvetica-Bold", 8.5)
        pdf.drawString(margen + 10, y - 0.22 * inch, f"Por Medio: {_truncar_pdf(medios_txt, 95)}")
        y -= 0.58 * inch

    pdf.setFillColor(colors.HexColor("#191818"))
    pdf.rect(margen, y - 0.18 * inch, w - 2 * margen, 0.22 * inch, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(margen + 6, y - 0.12 * inch, "#")
    pdf.drawString(margen + 26, y - 0.12 * inch, "Producto Solicitado")
    pdf.drawRightString(margen + 265, y - 0.12 * inch, "Veces")
    pdf.drawRightString(margen + 310, y - 0.12 * inch, "Uds")
    pdf.drawString(margen + 325, y - 0.12 * inch, "Desglose por Medio")
    y -= 0.28 * inch

    pdf.setFont("Helvetica", 8)
    for idx, it in enumerate(data["items"], start=1):
        if y < 0.85 * inch:
            pdf.showPage()
            y = dibujar_cabecera()
        if idx % 2 == 0:
            pdf.setFillColor(colors.HexColor("#FAFAFA"))
            pdf.rect(margen, y - 0.05 * inch, w - 2 * margen, 0.20 * inch, fill=1, stroke=0)
        medios_str = ", ".join(f"{ETIQUETAS_MEDIO.get(k, k)}:{v}" for k, v in it["desglose_medios"].items())
        pdf.setFillColor(colors.HexColor("#191818"))
        pdf.drawString(margen + 6, y, str(idx))
        pdf.drawString(margen + 26, y, _truncar_pdf(it["producto_solicitado"], 38))
        pdf.drawRightString(margen + 265, y, str(it["veces_pedido"]))
        pdf.drawRightString(margen + 310, y, str(it["unidades_totales"]))
        pdf.drawString(margen + 325, y, _truncar_pdf(medios_str, 40))
        y -= 0.21 * inch

    pdf.save()
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="Demanda_Sin_Stock_Tekio.pdf"'},
    )
