"""Endpoints de practicidad operativa (Prioridad 1):
- Corregir Venta (asesor, instrumento/referencia de pago, nota)
- Crear / Editar / Exportar Excel de Cuentas por Cobrar (CxC)
- Ingreso/Egreso directo, Anular movimiento y Exportar Excel de Tesorería
- Editar / Eliminar Gastos Operativos sincronizados con Tesorería
- Registrar y Conciliar en 1 clic desde Conciliación Bancaria
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin_finanzas import GastoOperativo
from app.modelos_finanzas import (
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoCuentaPorCobrar,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
)
from app.modelos_logistica import Tercero, TipoTercero
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import ROLES_ADMINISTRATIVOS, requerir_roles
from app.servicios.auditoria_service import registrar_auditoria

enrutador = APIRouter(prefix="/api", tags=["Operaciones Rápidas y Correcciones"])


def _r2(valor: Decimal | float | int | None) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _obtener_tasa_bcv_fecha(bd: Session, fecha_ref: date) -> tuple[Decimal, Decimal]:
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_ref)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    bcv = tasa.tasa_bcv if tasa and tasa.tasa_bcv and tasa.tasa_bcv > 0 else Decimal("1")
    usdt = tasa.tasa_usdt if tasa and tasa.tasa_usdt and tasa.tasa_usdt > 0 else bcv
    return bcv, usdt


def _estilo_encabezado_xlsx(ws, columnas: list[str], color_hex: str = "E85A28") -> None:
    ws.append(columnas)
    fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=10)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _autoajustar_xlsx(ws) -> None:
    for col in ws.columns:
        max_len = 10
        col_letter = col[0].column_letter
        for cell in col:
            val = str(cell.value or "")
            if len(val) > max_len:
                max_len = min(len(val), 48)
        ws.column_dimensions[col_letter].width = max_len + 3


# ==============================================================================
# 1. CORREGIR VENTA (DIRECCION): Asesor, Nota e Instrumento/Referencia de Pagos
# ==============================================================================

class PagoCorreccionEntrada(BaseModel):
    pago_id: int
    instrumento_id: int | None = None
    referencia: str | None = Field(default=None, max_length=120)
    fecha: date | None = None


class VentaCorreccionEntrada(BaseModel):
    asesor_id: int | None = None
    limpiar_asesor: bool = False
    nota: str | None = Field(default=None, max_length=1000)
    pagos: list[PagoCorreccionEntrada] = Field(default_factory=list)


@enrutador.patch("/ventas/{venta_id}/corregir")
def corregir_venta_direccion(
    venta_id: int,
    datos: VentaCorreccionEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    venta = (
        bd.query(Venta)
        .options(joinedload(Venta.asesor), joinedload(Venta.pagos).joinedload(Pago.instrumento))
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")
    if venta.estado == EstadoVenta.ANULADA.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede corregir una venta que ya está anulada.",
        )

    anterior: dict[str, Any] = {
        "asesor_id": venta.asesor_id,
        "nota": venta.nota,
        "pagos": [
            {
                "pago_id": p.id,
                "instrumento_id": p.instrumento_id,
                "referencia": p.referencia,
                "fecha": p.fecha.isoformat(),
            }
            for p in venta.pagos
            if not p.anulado
        ],
    }

    if datos.limpiar_asesor:
        venta.asesor_id = None
    elif datos.asesor_id is not None:
        asesor = bd.query(Usuario).filter(Usuario.id == datos.asesor_id).first()
        if asesor is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asesor no encontrado.")
        venta.asesor_id = asesor.id

    if datos.nota is not None:
        venta.nota = datos.nota.strip()

    pagos_map = {p.id: p for p in venta.pagos if not p.anulado}
    for item in datos.pagos:
        pago = pagos_map.get(item.pago_id)
        if pago is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Pago #{item.pago_id} no pertenece a la venta {venta.numero_venta}.",
            )
        if item.instrumento_id is not None and item.instrumento_id != pago.instrumento_id:
            inst = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.id == item.instrumento_id, InstrumentoFinanciero.activo.is_(True))
                .first()
            )
            if inst is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Instrumento financiero destino no encontrado o inactivo.",
                )
            if inst.moneda != pago.moneda:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El instrumento '{inst.nombre}' ({inst.moneda}) debe tener la misma moneda que el pago original ({pago.moneda}).",
                )
            pago.instrumento_id = inst.id
        if item.referencia is not None:
            pago.referencia = item.referencia.strip()
        if item.fecha is not None:
            pago.fecha = item.fecha

    nuevo: dict[str, Any] = {
        "asesor_id": venta.asesor_id,
        "nota": venta.nota,
        "pagos": [
            {
                "pago_id": p.id,
                "instrumento_id": p.instrumento_id,
                "referencia": p.referencia,
                "fecha": p.fecha.isoformat(),
            }
            for p in venta.pagos
            if not p.anulado
        ],
    }

    registrar_auditoria(
        bd,
        usuario_actual,
        "VENTAS",
        "CORREGIR_VENTA",
        venta.numero_venta,
        anterior,
        nuevo,
    )
    bd.commit()
    return {
        "ok": True,
        "venta_id": venta.id,
        "numero_venta": venta.numero_venta,
        "mensaje": f"Nota {venta.numero_venta} corregida correctamente.",
    }


# ==============================================================================
# 2. CUENTAS POR COBRAR (CxC): Crear Manual, Editar/Anular y Exportar Excel
# ==============================================================================

class CxcCrearManualEntrada(BaseModel):
    cliente_id: int | None = None
    cliente_nombre: str = Field(default="", max_length=160)
    sucursal_id: int | None = None
    monto_original_usd: Decimal = Field(gt=0)
    nro_nota_anterior: str = Field(default="", max_length=60)
    fecha_venta_original: date | None = None
    fecha_vencimiento: date | None = None
    observaciones: str = Field(default="", max_length=500)


class CxcEditarEntrada(BaseModel):
    monto_original_usd: Decimal | None = Field(default=None, gt=0)
    saldo_pendiente_usd: Decimal | None = Field(default=None, ge=0)
    nro_nota_anterior: str | None = Field(default=None, max_length=60)
    fecha_vencimiento: date | None = None
    observaciones: str | None = Field(default=None, max_length=500)
    estado: Literal["PENDIENTE", "PAGADA", "ANULADA"] | None = None


@enrutador.post("/finanzas/cuentas-por-cobrar", status_code=status.HTTP_201_CREATED)
def crear_cxc_manual(
    datos: CxcCrearManualEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cliente: Tercero | None = None
    if datos.cliente_id:
        cliente = bd.query(Tercero).filter(Tercero.id == datos.cliente_id).first()
        if cliente is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")
    elif datos.cliente_nombre.strip():
        nom = datos.cliente_nombre.strip()
        cliente = bd.query(Tercero).filter(Tercero.nombre.ilike(nom)).first()
        if cliente is None:
            cliente = Tercero(
                tipo=TipoTercero.CLIENTE.value,
                nombre=nom,
                rif_cedula="",
                telefono="",
                direccion="",
            )
            bd.add(cliente)
            bd.flush()
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes seleccionar un cliente o escribir el nombre del cliente.",
        )

    suc_id = datos.sucursal_id or usuario_actual.sucursal_id
    if suc_id is None:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        suc_id = suc.id if suc else None

    monto = _r2(datos.monto_original_usd)
    cxc = CuentaPorCobrar(
        venta_id=None,
        sucursal_id=suc_id,
        tipo=TipoCuentaPorCobrar.CLIENTE.value,
        cliente_id=cliente.id,
        nro_nota_anterior=datos.nro_nota_anterior.strip(),
        fecha_venta_original=datos.fecha_venta_original or obtener_fecha_hoy(),
        fecha_vencimiento=datos.fecha_vencimiento,
        monto_original_usd=monto,
        saldo_pendiente_usd=monto,
        observaciones=datos.observaciones.strip(),
        estado=EstadoCuentaPorCobrar.PENDIENTE.value,
    )
    bd.add(cxc)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "FINANZAS",
        "CREAR_CXC_MANUAL",
        f"CXC-{cxc.id}",
        {},
        {
            "cliente": cliente.nombre,
            "monto_usd": float(monto),
            "nro_nota_anterior": cxc.nro_nota_anterior,
        },
    )
    bd.commit()
    return {
        "id": cxc.id,
        "cliente": cliente.nombre,
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "mensaje": f"Cuenta por cobrar #{cxc.id} registrada para {cliente.nombre}.",
    }


@enrutador.patch("/finanzas/cuentas-por-cobrar/{cxc_id}")
def editar_cxc_direccion(
    cxc_id: int,
    datos: CxcEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxc = bd.query(CuentaPorCobrar).filter(CuentaPorCobrar.id == cxc_id).first()
    if cxc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por cobrar no encontrada.")

    anterior = {
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "nro_nota_anterior": cxc.nro_nota_anterior,
        "observaciones": cxc.observaciones,
    }

    if datos.monto_original_usd is not None:
        cxc.monto_original_usd = _r2(datos.monto_original_usd)
    if datos.saldo_pendiente_usd is not None:
        cxc.saldo_pendiente_usd = _r2(datos.saldo_pendiente_usd)
    if datos.nro_nota_anterior is not None:
        cxc.nro_nota_anterior = datos.nro_nota_anterior.strip()
    if datos.fecha_vencimiento is not None:
        cxc.fecha_vencimiento = datos.fecha_vencimiento
    if datos.observaciones is not None:
        cxc.observaciones = datos.observaciones.strip()
    if datos.estado is not None:
        cxc.estado = datos.estado
        if datos.estado in (EstadoCuentaPorCobrar.PAGADA.value, EstadoCuentaPorCobrar.ANULADA.value):
            cxc.saldo_pendiente_usd = Decimal("0.00")
    elif cxc.saldo_pendiente_usd == Decimal("0.00") and cxc.estado == EstadoCuentaPorCobrar.PENDIENTE.value:
        cxc.estado = EstadoCuentaPorCobrar.PAGADA.value

    nuevo = {
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "nro_nota_anterior": cxc.nro_nota_anterior,
        "observaciones": cxc.observaciones,
    }
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "EDITAR_CXC", f"CXC-{cxc.id}", anterior, nuevo)
    bd.commit()
    return {"ok": True, "id": cxc.id, **nuevo, "mensaje": f"Cuenta por cobrar #{cxc.id} actualizada."}


@enrutador.get("/finanzas/cuentas-por-cobrar/excel")
def exportar_cxc_excel(
    estado: str | None = Query(default=None),
    tipo: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(CuentaPorCobrar).options(
        joinedload(CuentaPorCobrar.cliente),
        joinedload(CuentaPorCobrar.venta),
        joinedload(CuentaPorCobrar.sucursal),
    )
    if estado:
        q = q.filter(CuentaPorCobrar.estado == estado.upper())
    if tipo:
        q = q.filter(CuentaPorCobrar.tipo == tipo.upper())
    filas = q.order_by(CuentaPorCobrar.estado.asc(), CuentaPorCobrar.id.desc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Cuentas por Cobrar"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Tipo",
            "Cliente",
            "Sucursal",
            "Nota / Ref",
            "Fecha Original",
            "Vencimiento",
            "Monto Original USD",
            "Saldo Pendiente USD",
            "Estado",
            "Observaciones",
        ],
    )
    for c in filas:
        nota = c.venta.numero_venta if c.venta else (c.nro_nota_anterior or c.cashea_numero_orden or "")
        ws.append(
            [
                c.id,
                c.tipo,
                c.cliente.nombre if c.cliente else "Sin cliente",
                c.sucursal.nombre if c.sucursal else "",
                nota,
                c.fecha_venta_original.isoformat() if c.fecha_venta_original else "",
                c.fecha_vencimiento.isoformat() if c.fecha_vencimiento else "",
                float(c.monto_original_usd or 0),
                float(c.saldo_pendiente_usd or 0),
                c.estado,
                c.observaciones or "",
            ]
        )
    _autoajustar_xlsx(ws)
    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Cuentas_por_Cobrar_Tekio.xlsx"'},
    )


# ==============================================================================
# 3. TESORERÍA: Ingreso/Egreso Directo, Anular Movimiento y Exportar Excel
# ==============================================================================

class MovimientoDirectoTesoreriaEntrada(BaseModel):
    tipo_movimiento: Literal["INGRESO", "EGRESO"]
    instrumento_id: int
    fecha: date | None = None
    monto_moneda_origen: Decimal = Field(gt=0)
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(min_length=3, max_length=500)


@enrutador.post("/finanzas/tesoreria/movimiento-directo", status_code=status.HTTP_201_CREATED)
def registrar_movimiento_directo_tesoreria(
    datos: MovimientoDirectoTesoreriaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id, InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento no encontrado o inactivo.")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    bcv, usdt = _obtener_tasa_bcv_fecha(bd, fecha_op)
    monto_orig = _r2(datos.monto_moneda_origen)
    monto_usd = (
        _r2(monto_orig / bcv) if inst.moneda == MonedaInstrumento.BS.value else monto_orig
    )

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=datos.tipo_movimiento,
        tipo_documento=TipoDocumentoPago.TESORERIA.value,
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=bcv,
        tasa_usdt_dia=usdt,
        usd_nominal=monto_usd,
        usd_real=monto_usd,
        cubre_promo_usd=Decimal("0.00"),
        referencia=datos.referencia.strip(),
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=datos.nota.strip(),
    )
    bd.add(pago)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "TESORERIA",
        f"MOVIMIENTO_DIRECTO_{datos.tipo_movimiento}",
        f"PAGO-{pago.id}",
        {},
        {
            "instrumento": inst.nombre,
            "monto": float(monto_orig),
            "moneda": inst.moneda,
            "referencia": pago.referencia,
            "nota": pago.nota,
        },
    )
    bd.commit()
    return {
        "id": pago.id,
        "tipo_movimiento": pago.tipo_movimiento,
        "instrumento": inst.nombre,
        "monto_moneda_origen": float(pago.monto_moneda_origen),
        "moneda": pago.moneda,
        "usd_real": float(pago.usd_real),
        "mensaje": f"{datos.tipo_movimiento.title()} registrado en {inst.nombre}.",
    }


@enrutador.delete("/finanzas/tesoreria/movimientos/{pago_id}")
def anular_movimiento_tesoreria(
    pago_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    pago = bd.query(Pago).filter(Pago.id == pago_id).first()
    if pago is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Movimiento no encontrado.")
    if pago.venta_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este pago pertenece a una Venta. Corrígelo o anúlalo desde Historial de Ventas.",
        )
    if pago.anulado:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Este movimiento ya está anulado.")

    if pago.extracto_id:
        ext = bd.query(ExtractoBancario).filter(ExtractoBancario.id == pago.extracto_id).first()
        if ext:
            ext.conciliado = False
        pago.extracto_id = None
        pago.conciliado = False

    pago.anulado = True
    registrar_auditoria(
        bd,
        usuario_actual,
        "TESORERIA",
        "ANULAR_MOVIMIENTO",
        f"PAGO-{pago.id}",
        {"anulado": False, "monto": float(pago.monto_moneda_origen), "nota": pago.nota},
        {"anulado": True},
    )
    bd.commit()
    return {"ok": True, "pago_id": pago.id, "mensaje": f"Movimiento #{pago.id} anulado correctamente."}


@enrutador.get("/finanzas/tesoreria/excel")
def exportar_tesoreria_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    instrumento_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    wb = Workbook()
    ws_saldos = wb.active
    ws_saldos.title = "Saldos Actuales"
    _estilo_encabezado_xlsx(ws_saldos, ["ID", "Instrumento", "Moneda", "Saldo Inicial", "Ingresos", "Egresos", "Saldo Actual"])

    insts = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.id.asc())
        .all()
    )
    todos_pagos = bd.query(Pago).filter(Pago.anulado.is_(False)).all()
    ing_map: dict[int, Decimal] = {}
    egr_map: dict[int, Decimal] = {}
    for p in todos_pagos:
        if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value:
            ing_map[p.instrumento_id] = ing_map.get(p.instrumento_id, Decimal("0")) + p.monto_moneda_origen
        elif p.tipo_movimiento == TipoMovimientoPago.EGRESO.value:
            egr_map[p.instrumento_id] = egr_map.get(p.instrumento_id, Decimal("0")) + p.monto_moneda_origen

    for inst in insts:
        si = inst.saldo_inicial or Decimal("0")
        ing = ing_map.get(inst.id, Decimal("0"))
        egr = egr_map.get(inst.id, Decimal("0"))
        ws_saldos.append([inst.id, inst.nombre, inst.moneda, float(si), float(ing), float(egr), float(si + ing - egr)])
    _autoajustar_xlsx(ws_saldos)

    ws_mov = wb.create_sheet("Movimientos")
    _estilo_encabezado_xlsx(
        ws_mov,
        ["ID", "Fecha", "Instrumento", "Movimiento", "Tipo Doc", "Monto Origen", "Moneda", "USD Real", "Referencia", "Conciliado", "Nota"],
        color_hex="191818",
    )
    q_mov = bd.query(Pago).options(joinedload(Pago.instrumento)).filter(Pago.anulado.is_(False))
    if desde:
        q_mov = q_mov.filter(Pago.fecha >= desde)
    if hasta:
        q_mov = q_mov.filter(Pago.fecha <= hasta)
    if instrumento_id:
        q_mov = q_mov.filter(Pago.instrumento_id == instrumento_id)
    for m in q_mov.order_by(Pago.fecha.desc(), Pago.id.desc()).limit(1000).all():
        ws_mov.append(
            [
                m.id,
                m.fecha.isoformat(),
                m.instrumento.nombre if m.instrumento else "",
                m.tipo_movimiento,
                m.tipo_documento,
                float(m.monto_moneda_origen or 0),
                m.moneda,
                float(m.usd_real or 0),
                m.referencia or "",
                "SI" if m.conciliado else "NO",
                m.nota or "",
            ]
        )
    _autoajustar_xlsx(ws_mov)

    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Tesoreria_Tekio.xlsx"'},
    )


# ==============================================================================
# 4. GASTOS OPERATIVOS: Editar y Eliminar (DIRECCION) sincronizado con Tesorería
# ==============================================================================

class GastoEditarEntrada(BaseModel):
    fecha: date | None = None
    categoria: str | None = Field(default=None, max_length=40)
    sucursal_id: int | None = None
    proveedor: str | None = Field(default=None, max_length=160)
    referencia_pago: str | None = Field(default=None, max_length=120)
    descripcion: str | None = Field(default=None, max_length=500)
    monto_origen: Decimal | None = Field(default=None, gt=0)
    tasa_bcv: Decimal | None = Field(default=None, gt=0)
    instrumento_id: int | None = None


@enrutador.patch("/finanzas/gastos/{gasto_id}")
def editar_gasto_operativo(
    gasto_id: int,
    datos: GastoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    gasto = bd.query(GastoOperativo).filter(GastoOperativo.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gasto operativo no encontrado.")

    anterior = {
        "fecha": gasto.fecha.isoformat(),
        "categoria": gasto.categoria,
        "proveedor": gasto.proveedor,
        "monto_origen": float(gasto.monto_origen),
        "monto_usd": float(gasto.monto_usd),
        "instrumento_id": gasto.instrumento_id,
        "referencia_pago": gasto.referencia_pago,
    }

    if datos.fecha is not None:
        gasto.fecha = datos.fecha
    if datos.categoria is not None and datos.categoria.strip():
        gasto.categoria = datos.categoria.strip().upper()
    if datos.sucursal_id is not None:
        gasto.sucursal_id = datos.sucursal_id
    if datos.proveedor is not None:
        gasto.proveedor = datos.proveedor.strip()
    if datos.referencia_pago is not None:
        gasto.referencia_pago = datos.referencia_pago.strip()
        gasto.factura_comprobante = datos.referencia_pago.strip()
    if datos.descripcion is not None:
        gasto.descripcion = datos.descripcion.strip()

    if datos.instrumento_id is not None:
        inst = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id == datos.instrumento_id, InstrumentoFinanciero.activo.is_(True))
            .first()
        )
        if inst is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento no encontrado.")
        gasto.instrumento_id = inst.id
        gasto.moneda = inst.moneda

    if datos.tasa_bcv is not None:
        gasto.tasa_bcv = datos.tasa_bcv
    if datos.monto_origen is not None:
        gasto.monto_origen = _r2(datos.monto_origen)

    if gasto.moneda == MonedaInstrumento.BS.value:
        tasa_eff = gasto.tasa_bcv if gasto.tasa_bcv and gasto.tasa_bcv > 0 else _obtener_tasa_bcv_fecha(bd, gasto.fecha)[0]
        gasto.tasa_bcv = tasa_eff
        gasto.monto_usd = _r2(gasto.monto_origen / tasa_eff)
    else:
        gasto.monto_usd = _r2(gasto.monto_origen)

    # Sincronizar Pago de Tesorería vinculado
    if gasto.pago_egreso_id:
        pago = bd.query(Pago).filter(Pago.id == gasto.pago_egreso_id).first()
        if pago:
            pago.fecha = gasto.fecha
            pago.instrumento_id = gasto.instrumento_id
            pago.moneda = gasto.moneda
            pago.monto_moneda_origen = gasto.monto_origen
            pago.tasa_bcv_dia = gasto.tasa_bcv
            pago.usd_nominal = gasto.monto_usd
            pago.usd_real = gasto.monto_usd
            pago.referencia = gasto.referencia_pago or ""
            pago.nota = f"{gasto.codigo} · {gasto.categoria} · {gasto.descripcion}"

    nuevo = {
        "fecha": gasto.fecha.isoformat(),
        "categoria": gasto.categoria,
        "proveedor": gasto.proveedor,
        "monto_origen": float(gasto.monto_origen),
        "monto_usd": float(gasto.monto_usd),
        "instrumento_id": gasto.instrumento_id,
        "referencia_pago": gasto.referencia_pago,
    }
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "EDITAR_GASTO", gasto.codigo, anterior, nuevo)
    bd.commit()
    return {"ok": True, "id": gasto.id, "codigo": gasto.codigo, "mensaje": f"Gasto {gasto.codigo} actualizado."}


@enrutador.delete("/finanzas/gastos/{gasto_id}")
def eliminar_gasto_operativo(
    gasto_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    gasto = bd.query(GastoOperativo).filter(GastoOperativo.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gasto operativo no encontrado.")

    codigo = gasto.codigo
    pago_id = gasto.pago_egreso_id
    detalle_ant = {
        "codigo": codigo,
        "categoria": gasto.categoria,
        "monto_origen": float(gasto.monto_origen),
        "monto_usd": float(gasto.monto_usd),
        "descripcion": gasto.descripcion,
    }

    gasto.pago_egreso_id = None
    bd.flush()

    if pago_id:
        pago = bd.query(Pago).filter(Pago.id == pago_id).first()
        if pago:
            if pago.extracto_id:
                ext = bd.query(ExtractoBancario).filter(ExtractoBancario.id == pago.extracto_id).first()
                if ext:
                    ext.conciliado = False
                pago.extracto_id = None
                pago.conciliado = False
            pago.anulado = True

    bd.delete(gasto)
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "ELIMINAR_GASTO", codigo, detalle_ant, {"eliminado": True})
    bd.commit()
    return {"ok": True, "codigo": codigo, "mensaje": f"Gasto {codigo} eliminado y saldo de Tesorería revertido."}


# ==============================================================================
# 5. CONCILIACIÓN BANCARIA: "+ Registrar y Conciliar" en 1 clic desde Extracto
# ==============================================================================

class RegistrarYConciliarEntrada(BaseModel):
    tipo_registro: Literal["COMISION_BANCARIA", "GASTO_OPERATIVO", "INGRESO_TESORERIA", "EGRESO_TESORERIA"]
    categoria: str = Field(default="OTROS", max_length=40)
    proveedor: str = Field(default="", max_length=160)
    descripcion: str = Field(default="", max_length=500)
    sucursal_id: int | None = None


@enrutador.post("/finanzas/conciliacion/extractos/{extracto_id}/registrar-y-conciliar")
def registrar_y_conciliar_desde_extracto(
    extracto_id: int,
    datos: RegistrarYConciliarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ext = (
        bd.query(ExtractoBancario)
        .options(joinedload(ExtractoBancario.instrumento))
        .filter(ExtractoBancario.id == extracto_id)
        .first()
    )
    if ext is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Línea de extracto no encontrada.")
    if ext.conciliado:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta línea del extracto ya está conciliada.")

    inst = ext.instrumento
    moneda = inst.moneda if inst else MonedaInstrumento.BS.value
    monto_abs = _r2(abs(ext.monto_con_signo))
    bcv, usdt = _obtener_tasa_bcv_fecha(bd, ext.fecha)
    monto_usd = _r2(monto_abs / bcv) if moneda == MonedaInstrumento.BS.value else monto_abs
    es_ingreso = ext.monto_con_signo > 0
    desc = datos.descripcion.strip() or ext.descripcion or "Movimiento bancario conciliado"
    prov = datos.proveedor.strip() or (inst.nombre if inst else "Banco")

    if datos.tipo_registro in ("COMISION_BANCARIA", "GASTO_OPERATIVO"):
        if es_ingreso:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Una línea positiva (crédito) del banco debe registrarse como INGRESO_TESORERIA.",
            )
        cat = "COMISIONES_BANCARIAS" if datos.tipo_registro == "COMISION_BANCARIA" else (datos.categoria.strip().upper() or "OTROS")
        cod = f"CONC-{ext.id}"
        pago = Pago(
            venta_id=None,
            instrumento_id=ext.instrumento_id,
            fecha=ext.fecha,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.GASTO_OPERATIVO.value,
            monto_moneda_origen=monto_abs,
            moneda=moneda,
            tasa_bcv_dia=bcv,
            tasa_usdt_dia=usdt,
            usd_nominal=monto_usd,
            usd_real=monto_usd,
            cubre_promo_usd=Decimal("0.00"),
            referencia=ext.referencia or "",
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            conciliado=True,
            extracto_id=ext.id,
            nota=f"{cod} · {cat} · {desc}",
        )
        bd.add(pago)
        bd.flush()
        bd.add(
            GastoOperativo(
                codigo=cod,
                fecha=ext.fecha,
                categoria=cat,
                sucursal_id=datos.sucursal_id or usuario_actual.sucursal_id,
                proveedor=prov,
                factura_comprobante=ext.referencia or "",
                referencia_pago=ext.referencia or "",
                descripcion=desc,
                moneda=moneda,
                monto_origen=monto_abs,
                tasa_bcv=bcv,
                monto_usd=monto_usd,
                instrumento_id=ext.instrumento_id,
                pago_egreso_id=pago.id,
                usuario_id=usuario_actual.id,
            )
        )
    else:
        mov_tipo = TipoMovimientoPago.INGRESO.value if es_ingreso else TipoMovimientoPago.EGRESO.value
        pago = Pago(
            venta_id=None,
            instrumento_id=ext.instrumento_id,
            fecha=ext.fecha,
            tipo_movimiento=mov_tipo,
            tipo_documento=TipoDocumentoPago.TESORERIA.value,
            monto_moneda_origen=monto_abs,
            moneda=moneda,
            tasa_bcv_dia=bcv,
            tasa_usdt_dia=usdt,
            usd_nominal=monto_usd,
            usd_real=monto_usd,
            cubre_promo_usd=Decimal("0.00"),
            referencia=ext.referencia or "",
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            conciliado=True,
            extracto_id=ext.id,
            nota=desc,
        )
        bd.add(pago)
        bd.flush()

    ext.conciliado = True
    registrar_auditoria(
        bd,
        usuario_actual,
        "CONCILIACION",
        "REGISTRAR_Y_CONCILIAR",
        f"EXT-{ext.id}",
        {"conciliado": False},
        {"conciliado": True, "pago_id": pago.id, "tipo_registro": datos.tipo_registro, "monto": float(monto_abs)},
    )
    bd.commit()
    return {
        "ok": True,
        "extracto_id": ext.id,
        "pago_id": pago.id,
        "mensaje": f"Movimiento registrado y conciliado automáticamente (Ref {ext.referencia or ext.id}).",
    }
