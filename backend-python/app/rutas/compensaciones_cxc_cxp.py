from __future__ import annotations

import io
import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_contabilidad import AsientoContable, AsientoLinea, PlanCuenta
from app.modelos_finanzas import CuentaPorCobrar, EstadoCuentaPorCobrar, Venta
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoMovimientoInventario,
)
from app.rutas.finanzas import verificar_mes_abierto
from app.seguridad import requerir_roles
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import registrar_asiento

enrutador = APIRouter(prefix="/api/finanzas", tags=["Finanzas · Compensaciones CxC / CxP"])
ZONA_CARACAS = ZoneInfo("America/Caracas")
ROLES_COMPENSACION = (RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)


def _d2(valor: Any) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _hoy_caracas() -> date:
    return datetime.now(ZONA_CARACAS).date()


def _sucursal_default_id(bd: Session, preferida_id: int | None = None) -> int:
    if preferida_id is not None:
        s = bd.query(Sucursal).filter(Sucursal.id == preferida_id).first()
        if s:
            return s.id
    s = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    if s is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No existe ninguna sucursal configurada para ingresar inventario.",
        )
    return s.id


def _siguiente_numero_compra_comp(bd: Session, fecha_op: date, prefijo: str = "CMP-CXC") -> str:
    base = f"{prefijo}-{fecha_op.strftime('%Y%m%d')}"
    existentes = (
        bd.query(Compra.numero_compra)
        .filter(Compra.numero_compra.like(f"{base}-%"))
        .all()
    )
    max_seq = 0
    for (num,) in existentes:
        try:
            max_seq = max(max_seq, int(str(num).rsplit("-", 1)[-1]))
        except ValueError:
            pass
    return f"{base}-{max_seq + 1:04d}"


# =====================================================================
# ESQUEMAS PYDANTIC
# =====================================================================


class EquipoRecibidoCompensacion(BaseModel):
    marca: str = Field(..., min_length=1, max_length=100)
    modelo: str = Field(..., min_length=1, max_length=160)
    serial: str = Field(..., min_length=2, max_length=100)
    trae_cargador: bool = False
    valor_acordado_usd: Decimal = Field(..., gt=Decimal("0"))
    observaciones: str = ""


class CobrarCxcMercanciaEntrada(BaseModel):
    equipos: list[EquipoRecibidoCompensacion] = Field(..., min_length=1)
    generar_saldo_a_favor: bool = False
    sucursal_id: int | None = None
    fecha: date | None = None
    observacion_general: str = ""


class EquipoEntregadoCompensacion(BaseModel):
    equipo_id: int | None = None
    serial: str | None = None
    modo: Literal["AL_COSTO", "PRECIO_ACORDADO"] = "AL_COSTO"
    valor_acordado_usd: Decimal | None = None


class AbonarCxpMercanciaEntrada(BaseModel):
    equipos: list[EquipoEntregadoCompensacion] = Field(..., min_length=1)
    fecha: date | None = None
    observacion: str = ""


class CruzarCxcCxpEntrada(BaseModel):
    cxc_id: int
    cxp_id: int
    monto_usd: Decimal = Field(..., gt=Decimal("0"))
    motivo: str = Field(..., min_length=3, max_length=300)
    fecha: date | None = None


# =====================================================================
# CONSULTAS DE APOYO PARA MODALES (SOLO DIRECCION / ADMINISTRACION)
# =====================================================================


@enrutador.get("/cxp-pendientes")
def listar_cxp_pendientes(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista las Compras existentes con saldo_pendiente_usd > 0 (CxP vigentes)."""
    compras = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor))
        .filter(Compra.saldo_pendiente_usd > Decimal("0.00"))
        .order_by(Compra.fecha.desc(), Compra.id.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "fecha": c.fecha.isoformat(),
            "fecha_vencimiento": c.fecha_vencimiento.isoformat() if c.fecha_vencimiento else None,
            "proveedor": c.proveedor.nombre if c.proveedor else "Proveedor general",
            "proveedor_id": c.proveedor_id,
            "factura_orden": c.factura_orden or "",
            "origen": c.origen,
            "monto_mercancia_usd": float(_d2(c.monto_mercancia_usd)),
            "saldo_pendiente_usd": float(_d2(c.saldo_pendiente_usd)),
            "nota": c.nota or "",
        }
        for c in compras
    ]


@enrutador.get("/equipos-disponibles-compensacion")
def listar_equipos_disponibles_compensacion(
    q: str = Query(default=""),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista equipos LISTO o POR_PREPARAR disponibles para entregar en abono de CxP."""
    consulta = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.estado.in_([EstadoEquipo.LISTO.value, EstadoEquipo.POR_PREPARAR.value]))
    )
    q_norm = q.strip().lower()
    if q_norm:
        like = f"%{q_norm}%"
        consulta = consulta.filter(
            func.lower(Equipo.serial).like(like)
            | func.lower(Equipo.modelo).like(like)
            | func.lower(Equipo.marca).like(like)
        )
    equipos = consulta.order_by(Equipo.estado.asc(), Equipo.id.desc()).limit(250).all()
    salida: list[dict[str, Any]] = []
    for e in equipos:
        costo_base = _d2(e.costo_final_usd) if _d2(e.costo_final_usd) > Decimal("0.00") else _d2(e.costo_compra_usd)
        salida.append(
            {
                "id": e.id,
                "serial": e.serial,
                "marca": e.marca or "",
                "modelo": e.modelo or "",
                "estado": e.estado,
                "sucursal": e.ubicacion.nombre if e.ubicacion else "General",
                "costo_compra_usd": float(_d2(e.costo_compra_usd)),
                "costo_final_usd": float(_d2(e.costo_final_usd)),
                "costo_sugerido_usd": float(costo_base),
            }
        )
    return salida


# =====================================================================
# 1. COBRAR CXC RECIBIENDO MERCANCÍA (NO LÍQUIDO · PROHIBIDO 1.1.01)
# =====================================================================


@enrutador.post("/cxc/{cxc_id}/cobrar-con-mercancia", status_code=status.HTTP_201_CREATED)
def cobrar_cxc_con_mercancia(
    cxc_id: int,
    datos: CobrarCxcMercanciaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or _hoy_caracas()
    verificar_mes_abierto(bd, fecha_op)

    cxc = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente), joinedload(CuentaPorCobrar.venta))
        .filter(CuentaPorCobrar.id == cxc_id)
        .first()
    )
    if cxc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por cobrar no encontrada.")
    if cxc.estado != EstadoCuentaPorCobrar.PENDIENTE.value or _d2(cxc.saldo_pendiente_usd) <= Decimal("0.00"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Esta Cuenta por Cobrar ya no tiene saldo pendiente.")

    # Validar seriales únicos en payload y en BD (HTTP 409 si duplicado)
    seriales_vistos: set[str] = set()
    seriales_norm: list[str] = []
    for item in datos.equipos:
        sn = item.serial.strip().upper()
        if not sn:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Todos los equipos deben tener un serial válido.")
        if sn in seriales_vistos:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Serial duplicado en la solicitud: {sn}")
        seriales_vistos.add(sn)
        seriales_norm.append(sn)

    existentes = (
        bd.query(Equipo.serial)
        .filter(func.upper(Equipo.serial).in_(seriales_norm))
        .all()
    )
    if existentes:
        dup_txt = ", ".join(sorted({str(r[0]) for r in existentes}))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El/los serial(es) ya existen en inventario: {dup_txt}",
        )

    saldo_cxc_antes = _d2(cxc.saldo_pendiente_usd)
    total_acordado = sum((_d2(it.valor_acordado_usd) for it in datos.equipos), Decimal("0.00"))
    if total_acordado <= Decimal("0.00"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="El valor acordado total debe ser mayor a cero.")

    excedente_cxp = Decimal("0.00")
    if total_acordado > saldo_cxc_antes:
        if not datos.generar_saldo_a_favor:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El valor total de la mercancía (${total_acordado:,.2f}) excede el saldo pendiente de la CxC "
                    f"(${saldo_cxc_antes:,.2f}). Marca 'Generar saldo a favor (CxP)' si deseas crear una CxP por el excedente."
                ),
            )
        excedente_cxp = _d2(total_acordado - saldo_cxc_antes)

    monto_aplicado_cxc = min(total_acordado, saldo_cxc_antes)
    nuevo_saldo_cxc = _d2(saldo_cxc_antes - monto_aplicado_cxc)
    sucursal_destino_id = _sucursal_default_id(bd, datos.sucursal_id or cxc.sucursal_id)
    contraparte_nombre = (cxc.cliente.nombre if cxc.cliente else None) or (
        cxc.venta.cliente.nombre if cxc.venta and cxc.venta.cliente else "Cliente CxC"
    )
    ref_cxc = (cxc.venta.numero_venta if cxc.venta else None) or cxc.nro_nota_anterior or f"CXC-{cxc.id}"

    # 1. Crear Compra (origen = COMPENSACION_CXC) — si hay excedente, queda como CxP en esta misma Compra
    numero_compra = _siguiente_numero_compra_comp(bd, fecha_op, "CMP-CXC")
    nota_compra = (
        f"Compensación CxC #{cxc.id} ({ref_cxc}) · {contraparte_nombre} · "
        f"Aplicado a CxC: ${monto_aplicado_cxc:,.2f}"
        + (f" · Saldo a favor (CxP): ${excedente_cxp:,.2f}" if excedente_cxp > 0 else "")
        + (f" · {datos.observacion_general.strip()}" if datos.observacion_general.strip() else "")
    )
    compra = Compra(
        numero_compra=numero_compra,
        origen=OrigenCompra.COMPENSACION_CXC.value,
        tipo_compra="NACIONAL",
        moneda="USD",
        proveedor_id=cxc.cliente_id,
        fecha=fecha_op,
        saldo_pendiente_usd=excedente_cxp,
        factura_orden=f"COMP-{ref_cxc}",
        monto_mercancia_usd=total_acordado,
        cantidad_esperada=len(datos.equipos),
        descripcion_lote=f"Recepción de {len(datos.equipos)} equipo(s) en cobro de CxC #{cxc.id} ({ref_cxc})",
        estado=EstadoCompra.RECIBIDA.value,
        nota=nota_compra,
        creado_por_id=usuario_actual.id,
    )
    bd.add(compra)
    bd.flush()

    # 2. Ingresar cada equipo en POR_PREPARAR con costos iniciales iguales al valor acordado
    equipos_creados: list[dict[str, Any]] = []
    for item in datos.equipos:
        val = _d2(item.valor_acordado_usd)
        sn = item.serial.strip().upper()
        eq = Equipo(
            serial=sn,
            compra_id=compra.id,
            marca=item.marca.strip(),
            modelo=item.modelo.strip(),
            ubicacion_id=sucursal_destino_id,
            estado=EstadoEquipo.POR_PREPARAR.value,
            costo_compra_usd=val,
            primer_costo_usd=val,
            costo_final_usd=val,
            fecha_recepcion=fecha_op,
            recibido_por_id=usuario_actual.id,
            incluye_cargador=bool(item.trae_cargador),
            observaciones_llegada=(
                item.observaciones.strip()
                or f"Recibido como cobro de CxC #{cxc.id} ({ref_cxc}) · {contraparte_nombre}"
            ),
            nota=f"COMPENSACION_CXC #{cxc.id} ({numero_compra})",
        )
        bd.add(eq)
        bd.flush()
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                equipo_id=eq.id,
                sucursal_id=sucursal_destino_id,
                cantidad=1,
                costo_unitario_usd=val,
                documento_ref=numero_compra,
                motivo=f"Ingreso por cobro de CxC #{cxc.id} ({ref_cxc}) con mercancía",
                usuario_id=usuario_actual.id,
            )
        )
        equipos_creados.append(
            {
                "equipo_id": eq.id,
                "serial": sn,
                "marca": eq.marca,
                "modelo": eq.modelo,
                "trae_cargador": eq.incluye_cargador,
                "valor_acordado_usd": float(val),
                "costo_final_usd": float(val),
            }
        )

    # 3. Rebajar CxC con abono no líquido tipo MERCANCIA (marca COBRADA si llega a $0.00)
    estado_anterior = cxc.estado
    cxc.saldo_pendiente_usd = nuevo_saldo_cxc
    if nuevo_saldo_cxc <= Decimal("0.00"):
        cxc.saldo_pendiente_usd = Decimal("0.00")
        cxc.estado = EstadoCuentaPorCobrar.COBRADA.value
    sello_abono = (
        f"[ABONO MERCANCIA {fecha_op.strftime('%d/%m/%Y')}] -${monto_aplicado_cxc:,.2f} "
        f"({len(equipos_creados)} eq · {numero_compra} · seriales: {', '.join(seriales_norm)})"
    )
    cxc.observaciones = f"{(cxc.observaciones or '').strip()} | {sello_abono}".strip(" |")

    # 4. Asiento Contable en Partida Doble (PROHIBIDO tocar 1.1.01)
    lineas_asiento: list[dict[str, Any]] = [
        {
            "codigo_cuenta": "1.1.04",
            "debe_usd": total_acordado,
            "descripcion": f"Ingreso mercancía compensación CxC #{cxc.id} ({ref_cxc}) · {numero_compra}",
        },
        {
            "codigo_cuenta": "1.1.02",
            "haber_usd": monto_aplicado_cxc,
            "descripcion": f"Cancelación/Abono CxC #{cxc.id} ({ref_cxc}) con mercancía ({contraparte_nombre})",
        },
    ]
    if excedente_cxp > Decimal("0.00"):
        lineas_asiento.append(
            {
                "codigo_cuenta": "2.1.01",
                "haber_usd": excedente_cxp,
                "descripcion": f"Saldo a favor (CxP {numero_compra}) por excedente mercancía en CxC #{cxc.id}",
            }
        )

    asiento = registrar_asiento(
        bd,
        fecha=fecha_op,
        referencia=numero_compra,
        modulo_origen="COMPENSACION_CXC",
        entidad_id=cxc.id,
        descripcion=f"Cobro CxC #{cxc.id} ({ref_cxc}) con mercancía · {contraparte_nombre}",
        lineas=lineas_asiento,
        creado_por_id=usuario_actual.id,
    )

    # 5. Auditoría CRITICA
    detalle_comp = {
        "severidad": "CRITICA",
        "tipo_operacion": "COBRO_CXC_MERCANCIA",
        "asiento_id": asiento.id,
        "fecha": fecha_op.isoformat(),
        "cxc_id": cxc.id,
        "referencia_documento": ref_cxc,
        "contraparte": contraparte_nombre,
        "compra_id": compra.id,
        "numero_compra": numero_compra,
        "monto_total_mercancia_usd": float(total_acordado),
        "monto_aplicado_cxc_usd": float(monto_aplicado_cxc),
        "excedente_cxp_usd": float(excedente_cxp),
        "saldo_anterior_usd": float(saldo_cxc_antes),
        "saldo_nuevo_usd": float(cxc.saldo_pendiente_usd),
        "estado_nuevo": cxc.estado,
        "equipos": equipos_creados,
        "observacion": datos.observacion_general.strip(),
    }
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="FINANZAS_COMPENSACIONES",
        accion="COBRO_CXC_MERCANCIA",
        entidad_id=f"ASIENTO:{asiento.id}",
        detalle_anterior={
            "cxc_id": cxc.id,
            "saldo_pendiente_usd": float(saldo_cxc_antes),
            "estado": estado_anterior,
        },
        detalle_nuevo=detalle_comp,
    )

    bd.commit()
    return {
        "ok": True,
        "asiento_id": asiento.id,
        "cxc_id": cxc.id,
        "compra_id": compra.id,
        "numero_compra": numero_compra,
        "monto_aplicado_cxc_usd": float(monto_aplicado_cxc),
        "excedente_cxp_usd": float(excedente_cxp),
        "saldo_cxc_nuevo_usd": float(cxc.saldo_pendiente_usd),
        "estado_cxc": cxc.estado,
        "equipos_creados": equipos_creados,
        "comprobante_pdf_url": f"/api/finanzas/compensaciones/{asiento.id}/pdf",
    }


# =====================================================================
# 2. ABONAR CXP ENTREGANDO MERCANCÍA (NO LÍQUIDO · PROHIBIDO 1.1.01)
# =====================================================================


@enrutador.post("/cxp/{cxp_id}/abonar-con-mercancia", status_code=status.HTTP_201_CREATED)
def abonar_cxp_con_mercancia(
    cxp_id: int,
    datos: AbonarCxpMercanciaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or _hoy_caracas()
    verificar_mes_abierto(bd, fecha_op)

    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor))
        .filter(Compra.id == cxp_id)
        .first()
    )
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por pagar (Compra) no encontrada.")
    saldo_cxp_antes = _d2(compra.saldo_pendiente_usd)
    if saldo_cxp_antes <= Decimal("0.00"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Esta Cuenta por Pagar ya está pagada ($0.00).")

    equipos_procesados: list[tuple[Equipo, Decimal, Decimal, str]] = []
    ids_vistos: set[int] = set()
    total_acordado = Decimal("0.00")
    total_costo_real = Decimal("0.00")

    for item in datos.equipos:
        eq: Equipo | None = None
        if item.equipo_id is not None:
            eq = bd.query(Equipo).filter(Equipo.id == item.equipo_id).first()
        elif item.serial:
            eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == item.serial.strip().upper()).first()
        if eq is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado en inventario.")
        if eq.id in ids_vistos:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Equipo duplicado en la solicitud: {eq.serial}")
        if eq.estado not in (EstadoEquipo.LISTO.value, EstadoEquipo.POR_PREPARAR.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El equipo {eq.serial} está en estado {eq.estado}; solo se pueden entregar equipos LISTO o POR_PREPARAR.",
            )
        ids_vistos.add(eq.id)

        costo_real = _d2(eq.costo_final_usd) if _d2(eq.costo_final_usd) > Decimal("0.00") else _d2(eq.costo_compra_usd)
        if item.modo == "AL_COSTO":
            valor_acordado = costo_real
            if valor_acordado <= Decimal("0.00"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El equipo {eq.serial} tiene costo $0.00; usa modo PRECIO_ACORDADO para indicar su valor.",
                )
        else:
            if item.valor_acordado_usd is None or _d2(item.valor_acordado_usd) <= Decimal("0.00"):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Debes indicar un valor acordado > 0 para el equipo {eq.serial}.",
                )
            valor_acordado = _d2(item.valor_acordado_usd)

        total_acordado = _d2(total_acordado + valor_acordado)
        total_costo_real = _d2(total_costo_real + costo_real)
        equipos_procesados.append((eq, costo_real, valor_acordado, item.modo))

    if total_acordado > saldo_cxp_antes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"El valor total acordado (${total_acordado:,.2f}) excede el saldo pendiente de la CxP "
                f"(${saldo_cxp_antes:,.2f})."
            ),
        )

    contraparte_nombre = compra.proveedor.nombre if compra.proveedor else "Proveedor"
    equipos_resumen: list[dict[str, Any]] = []

    # 1. Cambiar estado a ENTREGADO_COMPENSACION y registrar MovimientoInventario de salida
    for eq, costo_real, valor_acordado, modo in equipos_procesados:
        estado_prev = eq.estado
        eq.estado = EstadoEquipo.ENTREGADO_COMPENSACION.value
        eq.nota = (
            f"{(eq.nota or '').strip()} | Entregado en compensación CxP {compra.numero_compra} "
            f"({fecha_op.isoformat()}, {modo}, acordado ${valor_acordado:,.2f})"
        ).strip(" |")
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPENSACION_CXP.value,
                equipo_id=eq.id,
                sucursal_id=eq.ubicacion_id,
                cantidad=-1,
                costo_unitario_usd=costo_real,
                documento_ref=compra.numero_compra,
                motivo=f"Salida por abono con mercancía a CxP {compra.numero_compra} ({contraparte_nombre} · {modo})",
                usuario_id=usuario_actual.id,
            )
        )
        equipos_resumen.append(
            {
                "equipo_id": eq.id,
                "serial": eq.serial,
                "marca": eq.marca,
                "modelo": eq.modelo,
                "estado_anterior": estado_prev,
                "modo": modo,
                "costo_real_usd": float(costo_real),
                "valor_acordado_usd": float(valor_acordado),
            }
        )

    # 2. Rebajar saldo pendiente de la CxP (Compra)
    nuevo_saldo_cxp = _d2(saldo_cxp_antes - total_acordado)
    if nuevo_saldo_cxp < Decimal("0.00"):
        nuevo_saldo_cxp = Decimal("0.00")
    compra.saldo_pendiente_usd = nuevo_saldo_cxp
    estado_cxp_nuevo = "PAGADA" if nuevo_saldo_cxp <= Decimal("0.00") else "PENDIENTE"
    seriales_txt = ", ".join(e["serial"] for e in equipos_resumen)
    sello_cxp = (
        f"[ABONO MERCANCIA {fecha_op.strftime('%d/%m/%Y')}] -${total_acordado:,.2f} "
        f"({len(equipos_resumen)} eq · seriales: {seriales_txt}) -> Saldo ${nuevo_saldo_cxp:,.2f} ({estado_cxp_nuevo})"
    )
    compra.nota = f"{(compra.nota or '').strip()} | {sello_cxp}".strip(" |")

    # 3. Asiento Contable en Partida Doble (PROHIBIDO tocar 1.1.01)
    #    Debe 2.1.01 (CxP) = total_acordado
    #    Haber 1.1.04 (Inventario) = total_costo_real
    #    Diferencia (acordado - costo_real):
    #      > 0 -> Haber 4.2.02 (Ganancia por Compensación)
    #      < 0 -> Debe  6.3.04 (Pérdida / Ajuste por Compensación)
    diferencia_comp = _d2(total_acordado - total_costo_real)
    lineas_asiento: list[dict[str, Any]] = [
        {
            "codigo_cuenta": "2.1.01",
            "debe_usd": total_acordado,
            "descripcion": f"Abono CxP {compra.numero_compra} ({contraparte_nombre}) entregando mercancía",
        }
    ]
    if total_costo_real > Decimal("0.00"):
        lineas_asiento.append(
            {
                "codigo_cuenta": "1.1.04",
                "haber_usd": total_costo_real,
                "descripcion": f"Baja inventario por entrega en compensación CxP {compra.numero_compra} ({seriales_txt})",
            }
        )
    if diferencia_comp > Decimal("0.00"):
        lineas_asiento.append(
            {
                "codigo_cuenta": "4.2.02",
                "haber_usd": diferencia_comp,
                "descripcion": f"Ganancia por compensación de mercancía CxP {compra.numero_compra}",
            }
        )
    elif diferencia_comp < Decimal("0.00"):
        lineas_asiento.append(
            {
                "codigo_cuenta": "6.3.04",
                "debe_usd": abs(diferencia_comp),
                "descripcion": f"Ajuste/pérdida por compensación de mercancía CxP {compra.numero_compra}",
            }
        )

    asiento = registrar_asiento(
        bd,
        fecha=fecha_op,
        referencia=compra.numero_compra,
        modulo_origen="COMPENSACION_CXP",
        entidad_id=compra.id,
        descripcion=f"Abono CxP {compra.numero_compra} ({contraparte_nombre}) con mercancía ({len(equipos_resumen)} eq)",
        lineas=lineas_asiento,
        creado_por_id=usuario_actual.id,
    )

    # 4. Auditoría CRITICA
    detalle_comp = {
        "severidad": "CRITICA",
        "tipo_operacion": "ABONO_CXP_MERCANCIA",
        "asiento_id": asiento.id,
        "fecha": fecha_op.isoformat(),
        "cxp_id": compra.id,
        "referencia_documento": compra.numero_compra,
        "contraparte": contraparte_nombre,
        "monto_acordado_usd": float(total_acordado),
        "costo_real_total_usd": float(total_costo_real),
        "diferencia_compensacion_usd": float(diferencia_comp),
        "saldo_anterior_usd": float(saldo_cxp_antes),
        "saldo_nuevo_usd": float(nuevo_saldo_cxp),
        "estado_nuevo": estado_cxp_nuevo,
        "equipos": equipos_resumen,
        "observacion": datos.observacion.strip(),
    }
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="FINANZAS_COMPENSACIONES",
        accion="ABONO_CXP_MERCANCIA",
        entidad_id=f"ASIENTO:{asiento.id}",
        detalle_anterior={
            "cxp_id": compra.id,
            "saldo_pendiente_usd": float(saldo_cxp_antes),
        },
        detalle_nuevo=detalle_comp,
    )

    bd.commit()
    return {
        "ok": True,
        "asiento_id": asiento.id,
        "cxp_id": compra.id,
        "numero_compra": compra.numero_compra,
        "monto_aplicado_cxp_usd": float(total_acordado),
        "costo_real_total_usd": float(total_costo_real),
        "diferencia_compensacion_usd": float(diferencia_comp),
        "saldo_cxp_nuevo_usd": float(nuevo_saldo_cxp),
        "estado_cxp": estado_cxp_nuevo,
        "equipos_entregados": equipos_resumen,
        "comprobante_pdf_url": f"/api/finanzas/compensaciones/{asiento.id}/pdf",
    }


# =====================================================================
# 3. CRUZAR CXC CONTRA CXP (NO LÍQUIDO · PROHIBIDO 1.1.01)
# =====================================================================


@enrutador.post("/cruzar-cxc-cxp", status_code=status.HTTP_201_CREATED)
def cruzar_cxc_contra_cxp(
    datos: CruzarCxcCxpEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or _hoy_caracas()
    verificar_mes_abierto(bd, fecha_op)

    cxc = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente), joinedload(CuentaPorCobrar.venta))
        .filter(CuentaPorCobrar.id == datos.cxc_id)
        .first()
    )
    if cxc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por cobrar no encontrada.")
    if cxc.estado != EstadoCuentaPorCobrar.PENDIENTE.value or _d2(cxc.saldo_pendiente_usd) <= Decimal("0.00"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La Cuenta por Cobrar no está pendiente.")

    cxp = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor))
        .filter(Compra.id == datos.cxp_id)
        .first()
    )
    if cxp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por pagar (Compra) no encontrada.")
    saldo_cxc_antes = _d2(cxc.saldo_pendiente_usd)
    saldo_cxp_antes = _d2(cxp.saldo_pendiente_usd)
    if saldo_cxp_antes <= Decimal("0.00"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La Cuenta por Pagar ya está saldada ($0.00).")

    monto = _d2(datos.monto_usd)
    max_cruzar = min(saldo_cxc_antes, saldo_cxp_antes)
    if monto > max_cruzar:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El monto a cruzar (${monto:,.2f}) supera el máximo permitido (${max_cruzar:,.2f} = min(CxC, CxP)).",
        )

    ref_cxc = (cxc.venta.numero_venta if cxc.venta else None) or cxc.nro_nota_anterior or f"CXC-{cxc.id}"
    cliente_nom = (cxc.cliente.nombre if cxc.cliente else None) or "Cliente CxC"
    prov_nom = cxp.proveedor.nombre if cxp.proveedor else "Proveedor CxP"

    # Rebajar ambas cuentas
    nuevo_saldo_cxc = _d2(saldo_cxc_antes - monto)
    cxc.saldo_pendiente_usd = nuevo_saldo_cxc
    if nuevo_saldo_cxc <= Decimal("0.00"):
        cxc.saldo_pendiente_usd = Decimal("0.00")
        cxc.estado = EstadoCuentaPorCobrar.COBRADA.value
    cxc.observaciones = (
        f"{(cxc.observaciones or '').strip()} | [CRUCE CXC/CXP {fecha_op.strftime('%d/%m/%Y')}] "
        f"-${monto:,.2f} contra CxP {cxp.numero_compra} ({prov_nom}) · {datos.motivo.strip()}"
    ).strip(" |")

    nuevo_saldo_cxp = _d2(saldo_cxp_antes - monto)
    cxp.saldo_pendiente_usd = nuevo_saldo_cxp
    estado_cxp_nuevo = "PAGADA" if nuevo_saldo_cxp <= Decimal("0.00") else "PENDIENTE"
    cxp.nota = (
        f"{(cxp.nota or '').strip()} | [CRUCE CXC/CXP {fecha_op.strftime('%d/%m/%Y')}] "
        f"-${monto:,.2f} contra CxC #{cxc.id} ({ref_cxc} · {cliente_nom}) · {datos.motivo.strip()}"
    ).strip(" |")

    # Partida doble: Debe 2.1.01 (CxP) / Haber 1.1.02 (CxC) — PROHIBIDO 1.1.01
    asiento = registrar_asiento(
        bd,
        fecha=fecha_op,
        referencia=f"CRUCE-{cxc.id}-{cxp.id}",
        modulo_origen="CRUCE_CXC_CXP",
        entidad_id=f"{cxc.id}:{cxp.id}",
        descripcion=f"Cruce CxC #{cxc.id} ({ref_cxc}) vs CxP {cxp.numero_compra} · {datos.motivo.strip()}",
        lineas=[
            {
                "codigo_cuenta": "2.1.01",
                "debe_usd": monto,
                "descripcion": f"Rebaja CxP {cxp.numero_compra} ({prov_nom}) por cruce con CxC #{cxc.id}",
            },
            {
                "codigo_cuenta": "1.1.02",
                "haber_usd": monto,
                "descripcion": f"Rebaja CxC #{cxc.id} ({ref_cxc} · {cliente_nom}) por cruce con CxP {cxp.numero_compra}",
            },
        ],
        creado_por_id=usuario_actual.id,
    )

    detalle_comp = {
        "severidad": "CRITICA",
        "tipo_operacion": "CRUCE_CXC_CXP",
        "asiento_id": asiento.id,
        "fecha": fecha_op.isoformat(),
        "cxc_id": cxc.id,
        "cxp_id": cxp.id,
        "referencia_documento": f"{ref_cxc} ↔ {cxp.numero_compra}",
        "contraparte": f"{cliente_nom} / {prov_nom}",
        "monto_cruzado_usd": float(monto),
        "saldo_cxc_anterior_usd": float(saldo_cxc_antes),
        "saldo_cxc_nuevo_usd": float(cxc.saldo_pendiente_usd),
        "estado_cxc_nuevo": cxc.estado,
        "saldo_cxp_anterior_usd": float(saldo_cxp_antes),
        "saldo_cxp_nuevo_usd": float(cxp.saldo_pendiente_usd),
        "estado_cxp_nuevo": estado_cxp_nuevo,
        "equipos": [],
        "observacion": datos.motivo.strip(),
    }
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="FINANZAS_COMPENSACIONES",
        accion="CRUCE_CXC_CXP",
        entidad_id=f"ASIENTO:{asiento.id}",
        detalle_anterior={
            "cxc_id": cxc.id,
            "saldo_cxc_usd": float(saldo_cxc_antes),
            "cxp_id": cxp.id,
            "saldo_cxp_usd": float(saldo_cxp_antes),
        },
        detalle_nuevo=detalle_comp,
    )

    bd.commit()
    return {
        "ok": True,
        "asiento_id": asiento.id,
        "cxc_id": cxc.id,
        "cxp_id": cxp.id,
        "monto_cruzado_usd": float(monto),
        "saldo_cxc_nuevo_usd": float(cxc.saldo_pendiente_usd),
        "estado_cxc": cxc.estado,
        "saldo_cxp_nuevo_usd": float(cxp.saldo_pendiente_usd),
        "estado_cxp": estado_cxp_nuevo,
        "comprobante_pdf_url": f"/api/finanzas/compensaciones/{asiento.id}/pdf",
    }


# =====================================================================
# 4. COMPROBANTE PDF DE COMPENSACIÓN / CRUCE
# =====================================================================


@enrutador.get("/compensaciones/{asiento_id}/pdf")
def descargar_comprobante_compensacion_pdf(
    asiento_id: int,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    asiento = (
        bd.query(AsientoContable)
        .options(joinedload(AsientoContable.lineas).joinedload(AsientoLinea.cuenta))
        .filter(AsientoContable.id == asiento_id)
        .first()
    )
    if asiento is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comprobante de compensación no encontrado.")

    aud = (
        bd.query(AuditoriaSistema)
        .filter(
            AuditoriaSistema.modulo == "FINANZAS_COMPENSACIONES",
            AuditoriaSistema.entidad_id == f"ASIENTO:{asiento_id}",
        )
        .order_by(AuditoriaSistema.id.desc())
        .first()
    )
    meta: dict[str, Any] = {}
    if aud and aud.detalle_nuevo_json:
        try:
            meta = json.loads(aud.detalle_nuevo_json)
        except Exception:
            meta = {}

    tipo_op = meta.get("tipo_operacion") or asiento.modulo_origen
    titulo_map = {
        "COBRO_CXC_MERCANCIA": "COMPROBANTE DE COBRO DE CxC CON MERCANCÍA",
        "ABONO_CXP_MERCANCIA": "COMPROBANTE DE ABONO DE CxP CON MERCANCÍA",
        "CRUCE_CXC_CXP": "COMPROBANTE DE CRUCE CONTABLE CxC vs. CxP",
    }
    titulo_doc = titulo_map.get(tipo_op, "COMPROBANTE DE COMPENSACIÓN CONTABLE")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.4 * cm,
        title=titulo_doc,
    )
    styles = getSampleStyleSheet()
    st_titulo = ParagraphStyle("TitComp", parent=styles["Heading1"], fontSize=13, textColor=colors.white, leading=16)
    st_sub = ParagraphStyle("SubComp", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), leading=12)
    st_sec = ParagraphStyle("SecComp", parent=styles["Heading2"], fontSize=10, textColor=colors.HexColor("#E85A28"), spaceBefore=10, spaceAfter=4)
    st_norm = ParagraphStyle("NormComp", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#0F172A"), leading=12)

    ahora_ccs = datetime.now(ZONA_CARACAS).strftime("%d/%m/%Y %I:%M %p")
    elems: list[Any] = []

    banner = Table(
        [[Paragraph(f"<b>TEKIO ELECTRONICS 2024, C.A.</b><br/>{titulo_doc}", st_titulo)]],
        colWidths=[18.5 * cm],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#E85A28")),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    elems.append(banner)
    elems.append(Spacer(1, 0.35 * cm))

    info_rows = [
        ["Fecha Operación:", str(meta.get("fecha") or asiento.fecha.isoformat()), "Asiento Contable:", f"#{asiento.id}"],
        ["Documento / Ref:", str(meta.get("referencia_documento") or asiento.referencia), "Emitido (Caracas):", ahora_ccs],
        ["Contraparte:", str(meta.get("contraparte") or "—"), "Naturaleza:", "NO LÍQUIDO (Sin afectar 1.1.01)"],
    ]
    t_info = Table(info_rows, colWidths=[3.3 * cm, 6.2 * cm, 3.5 * cm, 5.5 * cm])
    t_info.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8FAFC")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F8FAFC")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elems.append(t_info)

    equipos = meta.get("equipos") or []
    if equipos:
        elems.append(Paragraph("1. Detalle de Equipos / Mercancía", st_sec))
        eq_rows = [["#", "Serial", "Marca / Modelo", "Detalle / Modo", "Valor Acordado USD"]]
        total_eq = Decimal("0.00")
        for idx, e in enumerate(equipos, start=1):
            val = _d2(e.get("valor_acordado_usd", 0))
            total_eq += val
            det = e.get("modo") or ("Con cargador" if e.get("trae_cargador") else "Sin cargador")
            eq_rows.append(
                [
                    str(idx),
                    str(e.get("serial", "")),
                    f"{e.get('marca', '')} {e.get('modelo', '')}".strip(),
                    str(det),
                    f"${val:,.2f}",
                ]
            )
        eq_rows.append(["", "", "", "TOTAL MERCANCÍA", f"${total_eq:,.2f}"])
        t_eq = Table(eq_rows, colWidths=[1.0 * cm, 3.8 * cm, 6.5 * cm, 3.7 * cm, 3.5 * cm])
        t_eq.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FFF3E8")),
                    ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("ALIGN", (0, 0), (0, -1), "CENTER"),
                    ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elems.append(t_eq)

    elems.append(Paragraph("2. Resumen de Saldos", st_sec))
    saldos_rows = [["Cuenta / Concepto", "Saldo Anterior", "Monto Aplicado", "Nuevo Saldo", "Estado"]]
    if tipo_op == "CRUCE_CXC_CXP":
        m_cruz = _d2(meta.get("monto_cruzado_usd", 0))
        saldos_rows.append(
            [
                f"CxC #{meta.get('cxc_id')}",
                f"${_d2(meta.get('saldo_cxc_anterior_usd')):,.2f}",
                f"-${m_cruz:,.2f}",
                f"${_d2(meta.get('saldo_cxc_nuevo_usd')):,.2f}",
                str(meta.get("estado_cxc_nuevo", "")),
            ]
        )
        saldos_rows.append(
            [
                f"CxP #{meta.get('cxp_id')}",
                f"${_d2(meta.get('saldo_cxp_anterior_usd')):,.2f}",
                f"-${m_cruz:,.2f}",
                f"${_d2(meta.get('saldo_cxp_nuevo_usd')):,.2f}",
                str(meta.get("estado_cxp_nuevo", "")),
            ]
        )
    else:
        monto_ap = _d2(meta.get("monto_aplicado_cxc_usd") or meta.get("monto_acordado_usd") or 0)
        lbl = f"CxC #{meta.get('cxc_id')}" if tipo_op == "COBRO_CXC_MERCANCIA" else f"CxP #{meta.get('cxp_id')}"
        saldos_rows.append(
            [
                lbl,
                f"${_d2(meta.get('saldo_anterior_usd')):,.2f}",
                f"-${monto_ap:,.2f}",
                f"${_d2(meta.get('saldo_nuevo_usd')):,.2f}",
                str(meta.get("estado_nuevo", "")),
            ]
        )
        if _d2(meta.get("excedente_cxp_usd", 0)) > Decimal("0.00"):
            saldos_rows.append(
                [
                    f"Nueva CxP a Favor ({meta.get('numero_compra', '')})",
                    "$0.00",
                    f"+${_d2(meta.get('excedente_cxp_usd')):,.2f}",
                    f"${_d2(meta.get('excedente_cxp_usd')):,.2f}",
                    "PENDIENTE",
                ]
            )
    t_sal = Table(saldos_rows, colWidths=[5.8 * cm, 3.2 * cm, 3.2 * cm, 3.3 * cm, 3.0 * cm])
    t_sal.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (1, 0), (3, -1), "RIGHT"),
                ("ALIGN", (4, 0), (4, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elems.append(t_sal)

    elems.append(Paragraph("3. Asiento Contable (Partida Doble)", st_sec))
    as_rows = [["Cuenta", "Descripción", "Debe USD", "Haber USD"]]
    tot_debe = Decimal("0.00")
    tot_haber = Decimal("0.00")
    for ln in asiento.lineas:
        d_v = _d2(ln.debe_usd)
        h_v = _d2(ln.haber_usd)
        tot_debe += d_v
        tot_haber += h_v
        cta_lbl = f"{ln.cuenta.codigo} · {ln.cuenta.nombre}" if ln.cuenta else str(ln.cuenta_id)
        as_rows.append([cta_lbl, ln.descripcion or "", f"${d_v:,.2f}", f"${h_v:,.2f}"])
    as_rows.append(["TOTALES", "Asiento cuadrado (Diferencia $0.00)", f"${tot_debe:,.2f}", f"${tot_haber:,.2f}"])
    t_as = Table(as_rows, colWidths=[5.2 * cm, 7.3 * cm, 3.0 * cm, 3.0 * cm])
    t_as.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#DCFCE7")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elems.append(t_as)

    if meta.get("observacion"):
        elems.append(Spacer(1, 0.3 * cm))
        elems.append(Paragraph(f"<b>Observación / Motivo:</b> {meta['observacion']}", st_norm))

    elems.append(Spacer(1, 1.0 * cm))
    t_firm = Table(
        [["_______________________________", "_______________________________"], ["Autorizado por (Dirección / Admin)", "Recibido / Conforme Contraparte"]],
        colWidths=[9.25 * cm, 9.25 * cm],
    )
    t_firm.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("TEXTCOLOR", (0, 1), (-1, 1), colors.HexColor("#475569")),
            ]
        )
    )
    elems.append(t_firm)
    elems.append(Spacer(1, 0.2 * cm))
    elems.append(Paragraph("Documento generado automáticamente por Tekio Admin · Operación 100% no líquida.", st_sub))

    doc.build(elems)
    pdf_bytes = buf.getvalue()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Comprobante_Compensacion_{asiento_id}.pdf"'
        },
    )


# =====================================================================
# ESTADO DE CUENTA INTEGRAL POR TERCERO (CxC + CxP + CRUCES HISTÓRICOS)
# =====================================================================


@enrutador.get("/estado-cuenta-terceros")
def listar_estado_cuenta_terceros(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista todos los terceros (aliados, proveedores, clientes) con historial de CxC o CxP."""
    ids_cxc = {
        r[0]
        for r in bd.query(CuentaPorCobrar.cliente_id)
        .filter(CuentaPorCobrar.cliente_id.isnot(None), CuentaPorCobrar.tipo == "CLIENTE")
        .distinct()
        .all()
    }
    ids_cxp = {
        r[0]
        for r in bd.query(Compra.proveedor_id)
        .filter(Compra.proveedor_id.isnot(None))
        .distinct()
        .all()
    }
    todos_ids = sorted(ids_cxc | ids_cxp)
    if not todos_ids:
        return []

    terceros = bd.query(Tercero).filter(Tercero.id.in_(todos_ids)).all()
    resultado: list[dict[str, Any]] = []

    for t in terceros:
        cxcs = (
            bd.query(CuentaPorCobrar)
            .filter(CuentaPorCobrar.cliente_id == t.id, CuentaPorCobrar.tipo == "CLIENTE")
            .all()
        )
        compras = bd.query(Compra).filter(Compra.proveedor_id == t.id).all()
        cxc_pend = sum((_d2(c.saldo_pendiente_usd) for c in cxcs if _d2(c.saldo_pendiente_usd) > 0), Decimal("0.00"))
        cxp_pend = sum((_d2(c.saldo_pendiente_usd) for c in compras if _d2(c.saldo_pendiente_usd) > 0), Decimal("0.00"))
        saldo_neto = _d2(cxc_pend - cxp_pend)
        resultado.append(
            {
                "tercero_id": t.id,
                "nombre": t.nombre,
                "rif_cedula": t.rif_cedula or "",
                "cxc_pendiente_usd": float(cxc_pend),
                "cxp_pendiente_usd": float(cxp_pend),
                "saldo_neto_usd": float(saldo_neto),
                "total_cxc_docs": len(cxcs),
                "total_cxp_docs": len(compras),
                "total_operaciones": len(cxcs) + len(compras),
            }
        )

    resultado.sort(
        key=lambda x: (
            -(abs(x["cxc_pendiente_usd"]) + abs(x["cxp_pendiente_usd"])),
            -x["total_operaciones"],
            x["nombre"].lower(),
        )
    )
    return resultado


@enrutador.get("/estado-cuenta-terceros/{tercero_id}")
def detalle_estado_cuenta_tercero(
    tercero_id: int,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_COMPENSACION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve el historial completo de CxC, CxP (pendientes y saldadas) y asientos/cruces de un tercero."""
    tercero = bd.query(Tercero).filter(Tercero.id == tercero_id).first()
    if tercero is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tercero no encontrado.")

    compras = (
        bd.query(Compra)
        .filter(Compra.proveedor_id == tercero.id)
        .order_by(Compra.fecha.desc(), Compra.id.desc())
        .all()
    )
    cxcs = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.venta))
        .filter(CuentaPorCobrar.cliente_id == tercero.id)
        .order_by(CuentaPorCobrar.id.desc())
        .all()
    )

    compra_ids = [str(c.id) for c in compras]
    cxc_ids = [str(c.id) for c in cxcs]

    filtros_asiento = []
    if compra_ids:
        filtros_asiento.append(
            (AsientoContable.modulo_origen.in_(["COMPRAS", "COMPENSACION_CXC_CXP"]))
            & (AsientoContable.entidad_id.in_(compra_ids))
        )
    if cxc_ids:
        filtros_asiento.append(
            (AsientoContable.modulo_origen.in_(["COBRANZA_CXC", "COMPENSACION_CXC_CXP"]))
            & (AsientoContable.entidad_id.in_(cxc_ids))
        )
    token_nombre = (tercero.nombre or "").strip().split(" ")[0]
    if len(token_nombre) >= 4:
        filtros_asiento.append(AsientoContable.descripcion.ilike(f"%{token_nombre}%"))

    asientos: list[AsientoContable] = []
    if filtros_asiento:
        asientos = (
            bd.query(AsientoContable)
            .options(joinedload(AsientoContable.lineas).joinedload(AsientoLinea.cuenta))
            .filter(or_(*filtros_asiento))
            .order_by(AsientoContable.fecha.asc(), AsientoContable.id.asc())
            .all()
        )

    cxc_pend = sum((_d2(c.saldo_pendiente_usd) for c in cxcs if _d2(c.saldo_pendiente_usd) > 0), Decimal("0.00"))
    cxp_pend = sum((_d2(c.saldo_pendiente_usd) for c in compras if _d2(c.saldo_pendiente_usd) > 0), Decimal("0.00"))
    tot_cxc_hist = sum((_d2(c.monto_original_usd) for c in cxcs), Decimal("0.00"))
    tot_cxp_hist = sum((_d2(c.monto_mercancia_usd) for c in compras), Decimal("0.00"))

    return {
        "tercero": {
            "id": tercero.id,
            "nombre": tercero.nombre,
            "rif_cedula": tercero.rif_cedula or "",
            "telefono": getattr(tercero, "telefono", "") or "",
        },
        "resumen": {
            "cxc_pendiente_usd": float(cxc_pend),
            "cxp_pendiente_usd": float(cxp_pend),
            "saldo_neto_usd": float(_d2(cxc_pend - cxp_pend)),
            "total_cxc_historicas_usd": float(tot_cxc_hist),
            "total_cxp_historicas_usd": float(tot_cxp_hist),
        },
        "compras_cxp": [
            {
                "id": c.id,
                "numero_compra": c.numero_compra,
                "fecha": c.fecha.isoformat() if c.fecha else "",
                "factura_orden": c.factura_orden or "",
                "monto_usd": float(_d2(c.monto_mercancia_usd)),
                "saldo_pendiente_usd": float(_d2(c.saldo_pendiente_usd)),
                "estado": c.estado,
                "nota": c.nota or "",
            }
            for c in compras
        ],
        "cuentas_por_cobrar": [
            {
                "id": c.id,
                "numero_venta": (
                    c.venta.numero_venta
                    if c.venta is not None
                    else (c.nro_nota_anterior or f"CXC-{c.id}")
                ),
                "fecha": (
                    c.venta.fecha.date().isoformat()
                    if c.venta is not None and hasattr(c.venta.fecha, "date")
                    else (
                        c.venta.fecha.isoformat()
                        if c.venta is not None and c.venta.fecha
                        else (c.fecha_venta_original.isoformat() if c.fecha_venta_original else "")
                    )
                ),
                "tipo": c.tipo,
                "monto_original_usd": float(_d2(c.monto_original_usd)),
                "saldo_pendiente_usd": float(_d2(c.saldo_pendiente_usd)),
                "estado": c.estado,
                "observaciones": c.observaciones or "",
            }
            for c in cxcs
        ],
        "movimientos_contables": [
            {
                "asiento_id": a.id,
                "fecha": a.fecha.isoformat() if a.fecha else "",
                "referencia": a.referencia or "",
                "modulo": a.modulo_origen or "",
                "descripcion": a.descripcion or "",
                "lineas": [
                    {
                        "cuenta_codigo": l.cuenta.codigo if l.cuenta else "",
                        "cuenta_nombre": l.cuenta.nombre if l.cuenta else "",
                        "debe_usd": float(_d2(l.debe_usd)),
                        "haber_usd": float(_d2(l.haber_usd)),
                        "descripcion": l.descripcion or "",
                    }
                    for l in a.lineas
                ],
            }
            for a in asientos
        ],
    }
