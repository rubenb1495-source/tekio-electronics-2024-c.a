from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.permisos import Permiso, require_permiso
from app.core.validacion import ModeloEntradaLimpio as BaseModel
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.seguridad import requerir_roles
from app.modelos_admin_finanzas import GastoOperativo, NominaPeriodo, ObligacionFiscal
from app.modelos_contabilidad import (
    AsientoContable,
    AsientoLinea,
    PlanCuenta,
    Prestamo,
    PrestamoCuota,
    RepartoUtilidad,
    RepartoUtilidadDetalle,
    Socio,
)
from app.modelos_finanzas import (
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoCuentaPorCobrar,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import Compra, Equipo, EstadoEquipo, MovimientoInventario
from app.modelos_operaciones import LiquidacionComision, MovimientoTesoreria
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import redondear_usd
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import asegurar_plan_cuentas, registrar_asiento
from app.servicios.estados_financieros_export import (
    generar_pdf_balance_general,
    generar_pdf_pl_escalonado,
    generar_plantilla_apertura_xlsx,
    generar_xlsx_balance_general,
    generar_xlsx_pl_escalonado,
)
from app.utils.tesoreria import es_instrumento_no_liquido, validar_instrumento_liquido


enrutador = APIRouter(prefix="/api/finanzas", tags=["Motor Contable, Préstamos y Estados Financieros"])
enrutador_contabilidad = APIRouter(prefix="/api", tags=["Contabilidad · Reclasificación Parte de Pago"])


# =====================================================================
# ESQUEMAS PYDANTIC
# =====================================================================

class PrestamoCrearEntrada(BaseModel):
    acreedor: str = Field(min_length=2, max_length=160)
    monto_principal_usd: Decimal = Field(gt=0)
    tasa_interes_mensual_pct: Decimal | None = Field(default=None, ge=0, le=100)
    tasa_interes_anual_pct: Decimal = Field(default=Decimal("0"), ge=0, le=1200)
    plazo_meses: int = Field(ge=1, le=120)
    fecha_inicio: date | None = None
    instrumento_desembolso_id: int | None = None
    monto_bs: Decimal | None = Field(default=None, gt=0)
    tipo_tasa_referencia: Literal["USDT", "BCV_USD", "BCV_EUR", "MANUAL"] | None = None
    tasa_referencia_aplicada: Decimal | None = Field(default=None, gt=0)
    notas: str = Field(default="", max_length=1000)


class PrestamoCuotaPagarEntrada(BaseModel):
    instrumento_id: int
    fecha_pago: date | None = None
    referencia_pago: str = Field(default="", max_length=120)
    modalidad_pago: Literal["CUOTA_COMPLETA", "SOLO_INTERES", "ABONO_CAPITAL"] = "CUOTA_COMPLETA"
    monto_capital_usd: Decimal | None = Field(default=None, ge=0)
    monto_bs: Decimal | None = Field(default=None, gt=0)
    tipo_tasa_referencia: Literal["USDT", "BCV_USD", "BCV_EUR", "MANUAL"] | None = None
    tasa_referencia_aplicada: Decimal | None = Field(default=None, gt=0)


def _sumar_meses(fecha_base: date, meses: int) -> date:
    total_meses = (fecha_base.month - 1) + meses
    anio = fecha_base.year + total_meses // 12
    mes = (total_meses % 12) + 1
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    return date(anio, mes, min(fecha_base.day, ultimo_dia))


def _generar_tabla_amortizacion(
    monto_principal: Decimal,
    tasa_anual_pct: Decimal,
    plazo_meses: int,
    fecha_inicio: date,
) -> list[dict[str, Any]]:
    """Calcula tabla de amortización francesa (o cuota fija de capital si tasa == 0)."""
    cuotas: list[dict[str, Any]] = []
    saldo = monto_principal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if tasa_anual_pct <= Decimal("0"):
        capital_base = (monto_principal / Decimal(plazo_meses)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        for n in range(1, plazo_meses + 1):
            cap = saldo if n == plazo_meses else min(saldo, capital_base)
            saldo = (saldo - cap).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cuotas.append(
                {
                    "nro_cuota": n,
                    "fecha_vencimiento": _sumar_meses(fecha_inicio, n),
                    "capital_usd": cap,
                    "interes_usd": Decimal("0.00"),
                    "cuota_total_usd": cap,
                }
            )
        return cuotas

    tasa_mensual = float(tasa_anual_pct) / 100.0 / 12.0
    factor = (1.0 + tasa_mensual) ** plazo_meses
    cuota_fija = Decimal(
        str(float(monto_principal) * (tasa_mensual * factor) / (factor - 1.0))
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    for n in range(1, plazo_meses + 1):
        interes = (saldo * Decimal(str(tasa_mensual))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if n == plazo_meses:
            capital = saldo
            total_c = (capital + interes).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            capital = max(Decimal("0.00"), (cuota_fija - interes).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if capital > saldo:
                capital = saldo
            total_c = (capital + interes).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        saldo = (saldo - capital).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cuotas.append(
            {
                "nro_cuota": n,
                "fecha_vencimiento": _sumar_meses(fecha_inicio, n),
                "capital_usd": capital,
                "interes_usd": interes,
                "cuota_total_usd": total_c,
            }
        )
    return cuotas


def _tasa_bcv_usdt_corte(bd: Session, fecha_ref: date) -> tuple[Decimal, Decimal]:
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_ref)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    if tasa is None:
        return Decimal("0"), Decimal("0")
    return tasa.tasa_bcv, tasa.tasa_usdt


def _tasas_3_corte(bd: Session, fecha_ref: date) -> tuple[Decimal, Decimal, Decimal]:
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_ref)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    if tasa is None:
        return Decimal("0"), Decimal("0"), Decimal("0")
    bcv_usd = Decimal(str(tasa.tasa_bcv or 0))
    bcv_eur = Decimal(str(tasa.tasa_bcv_eur or 0)) if tasa.tasa_bcv_eur else bcv_usd
    usdt = Decimal(str(tasa.tasa_usdt or 0))
    return bcv_usd, bcv_eur, usdt


def _resolver_tasa_prestamo_bs(
    tipo_tasa: str | None,
    tasa_manual: Decimal | None,
    tasa_bcv: Decimal,
    tasa_bcv_eur: Decimal,
    tasa_usdt: Decimal,
) -> tuple[str, Decimal]:
    tipo = tipo_tasa or "BCV_USD"
    if tasa_manual is not None and tasa_manual > Decimal("0"):
        return tipo, tasa_manual
    if tipo == "USDT":
        return tipo, tasa_usdt or tasa_bcv
    if tipo == "BCV_EUR":
        return tipo, tasa_bcv_eur or tasa_bcv
    return tipo, tasa_bcv or tasa_usdt


# =====================================================================
# 1. PLAN DE CUENTAS Y LIBRO DIARIO (ASIENTOS)
# =====================================================================

@enrutador.get("/contabilidad/plan-cuentas")
def listar_plan_cuentas(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    asegurar_plan_cuentas(bd)
    bd.commit()
    cuentas = bd.query(PlanCuenta).order_by(PlanCuenta.codigo.asc()).all()
    return [
        {
            "id": c.id,
            "codigo": c.codigo,
            "nombre": c.nombre,
            "tipo": c.tipo,
            "activa": c.activa,
        }
        for c in cuentas
    ]


@enrutador.get("/contabilidad/asientos")
def listar_asientos_contables(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    modulo: str | None = Query(default=None),
    limite: int = Query(default=100, ge=1, le=500),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = (
        bd.query(AsientoContable)
        .options(
            joinedload(AsientoContable.lineas).joinedload(AsientoLinea.cuenta),
            joinedload(AsientoContable.creado_por),
        )
        .order_by(AsientoContable.fecha.desc(), AsientoContable.id.desc())
    )
    if fecha_inicio:
        q = q.filter(AsientoContable.fecha >= fecha_inicio)
    if fecha_fin:
        q = q.filter(AsientoContable.fecha <= fecha_fin)
    if modulo and modulo.strip():
        q = q.filter(AsientoContable.modulo_origen == modulo.strip().upper())

    asientos = q.limit(limite).all()
    salida: list[dict[str, Any]] = []
    for a in asientos:
        tot_debe = sum((l.debe_usd for l in a.lineas), Decimal("0.00"))
        tot_haber = sum((l.haber_usd for l in a.lineas), Decimal("0.00"))
        salida.append(
            {
                "id": a.id,
                "fecha": a.fecha.isoformat(),
                "referencia": a.referencia,
                "modulo_origen": a.modulo_origen,
                "entidad_id": a.entidad_id,
                "descripcion": a.descripcion,
                "creado_por": a.creado_por.nombre if a.creado_por else "Sistema",
                "total_debe_usd": redondear_usd(tot_debe),
                "total_haber_usd": redondear_usd(tot_haber),
                "cuadrado": tot_debe == tot_haber,
                "lineas": [
                    {
                        "id": l.id,
                        "cuenta_codigo": l.cuenta.codigo if l.cuenta else "",
                        "cuenta_nombre": l.cuenta.nombre if l.cuenta else "",
                        "cuenta_tipo": l.cuenta.tipo if l.cuenta else "",
                        "debe_usd": redondear_usd(l.debe_usd),
                        "haber_usd": redondear_usd(l.haber_usd),
                        "descripcion": l.descripcion,
                    }
                    for l in a.lineas
                ],
            }
        )
    return salida


# =====================================================================
# 2. MÓDULO DE PRÉSTAMOS Y TABLA DE AMORTIZACIÓN
# =====================================================================

def _serializar_prestamo(p: Prestamo, bd: Session | None = None) -> dict[str, Any]:
    capital_pagado = sum(
        (c.capital_usd for c in p.cuotas if c.estado == "PAGADA"), Decimal("0.00")
    )
    intereses_pagados = sum(
        (c.interes_usd for c in p.cuotas if c.estado == "PAGADA"), Decimal("0.00")
    )
    saldo_capital = max(Decimal("0.00"), p.monto_principal_usd - capital_pagado)
    proxima = next((c for c in p.cuotas if c.estado == "PENDIENTE"), None)
    pago_desemb: Pago | None = None
    if bd is not None:
        pago_desemb = (
            bd.query(Pago)
            .filter(
                Pago.tipo_documento == "PRESTAMO_DESEMBOLSO",
                Pago.referencia == f"PREST-{p.id}",
            )
            .order_by(Pago.id.desc())
            .first()
        )
    return {
        "id": p.id,
        "acreedor": p.acreedor,
        "monto_principal_usd": redondear_usd(p.monto_principal_usd),
        "tasa_interes_mensual_pct": round(float(p.tasa_interes_anual_pct) / 12.0, 4),
        "tasa_interes_anual_pct": float(p.tasa_interes_anual_pct),
        "plazo_meses": p.plazo_meses,
        "fecha_inicio": p.fecha_inicio.isoformat(),
        "estado": p.estado,
        "instrumento_desembolso_id": p.instrumento_desembolso_id,
        "instrumento_desembolso": p.instrumento_desembolso.nombre if p.instrumento_desembolso else None,
        "pago_desembolso_id": pago_desemb.id if pago_desemb else None,
        "desembolso_moneda": pago_desemb.moneda if pago_desemb else None,
        "desembolso_monto_bs": (
            float(pago_desemb.monto_moneda_origen)
            if pago_desemb and pago_desemb.moneda == MonedaInstrumento.BS.value
            else None
        ),
        "desembolso_tipo_tasa": pago_desemb.tipo_tasa_referencia if pago_desemb else None,
        "desembolso_tasa_aplicada": (
            float(pago_desemb.tasa_referencia_aplicada)
            if pago_desemb and pago_desemb.tasa_referencia_aplicada
            else None
        ),
        "desembolso_equivalente_usdt": (
            float(pago_desemb.equivalente_usdt)
            if pago_desemb and pago_desemb.equivalente_usdt is not None
            else None
        ),
        "desembolso_tiene_comprobante": bool(pago_desemb and pago_desemb.comprobante_imagen_b64),
        "notas": p.notas,
        "capital_pagado_usd": redondear_usd(capital_pagado),
        "intereses_pagados_usd": redondear_usd(intereses_pagados),
        "saldo_capital_usd": redondear_usd(saldo_capital),
        "cuotas_pagadas": sum(1 for c in p.cuotas if c.estado == "PAGADA"),
        "cuotas_totales": len(p.cuotas),
        "proxima_cuota": (
            {
                "id": proxima.id,
                "nro_cuota": proxima.nro_cuota,
                "fecha_vencimiento": proxima.fecha_vencimiento.isoformat(),
                "cuota_total_usd": redondear_usd(proxima.cuota_total_usd),
            }
            if proxima
            else None
        ),
        "cuotas": [
            {
                "id": c.id,
                "nro_cuota": c.nro_cuota,
                "fecha_vencimiento": c.fecha_vencimiento.isoformat(),
                "capital_usd": redondear_usd(c.capital_usd),
                "interes_usd": redondear_usd(c.interes_usd),
                "cuota_total_usd": redondear_usd(c.cuota_total_usd),
                "estado": c.estado,
                "fecha_pago": c.fecha_pago.isoformat() if c.fecha_pago else None,
                "pago_egreso_id": c.pago_egreso_id,
                "referencia_pago": c.referencia_pago,
                "tiene_comprobante": bool(c.comprobante_imagen_b64 or (c.pago_egreso and c.pago_egreso.comprobante_imagen_b64)),
                "moneda_pago": c.pago_egreso.moneda if c.pago_egreso else None,
                "monto_bs": (
                    float(c.pago_egreso.monto_moneda_origen)
                    if c.pago_egreso and c.pago_egreso.moneda == MonedaInstrumento.BS.value
                    else None
                ),
                "tipo_tasa_referencia": c.pago_egreso.tipo_tasa_referencia if c.pago_egreso else None,
                "tasa_referencia_aplicada": (
                    float(c.pago_egreso.tasa_referencia_aplicada)
                    if c.pago_egreso and c.pago_egreso.tasa_referencia_aplicada
                    else None
                ),
                "equivalente_usdt": (
                    float(c.pago_egreso.equivalente_usdt)
                    if c.pago_egreso and c.pago_egreso.equivalente_usdt is not None
                    else None
                ),
            }
            for c in p.cuotas
        ],
    }


@enrutador.get("/prestamos")
def listar_prestamos(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    prestamos = (
        bd.query(Prestamo)
        .options(
            joinedload(Prestamo.cuotas).joinedload(PrestamoCuota.pago_egreso),
            joinedload(Prestamo.instrumento_desembolso),
        )
        .order_by(Prestamo.id.desc())
        .all()
    )
    return [_serializar_prestamo(p, bd) for p in prestamos]


@enrutador.post("/prestamos", status_code=status.HTTP_201_CREATED)
def crear_prestamo(
    datos: PrestamoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_ini = datos.fecha_inicio or obtener_fecha_hoy()
    inst: InstrumentoFinanciero | None = None
    if datos.instrumento_desembolso_id is not None:
        inst = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id == datos.instrumento_desembolso_id)
            .first()
        )
        if inst is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Instrumento de desembolso no encontrado.",
            )
        validar_instrumento_liquido(inst, contexto="desembolsar un préstamo")

    tasa_anual_efectiva = (
        (datos.tasa_interes_mensual_pct * Decimal("12")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if datos.tasa_interes_mensual_pct is not None
        else datos.tasa_interes_anual_pct
    )

    prestamo = Prestamo(
        acreedor=datos.acreedor.strip(),
        monto_principal_usd=datos.monto_principal_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        tasa_interes_anual_pct=tasa_anual_efectiva,
        plazo_meses=datos.plazo_meses,
        fecha_inicio=fecha_ini,
        estado="ACTIVO",
        instrumento_desembolso_id=inst.id if inst else None,
        notas=datos.notas.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(prestamo)
    bd.flush()

    tabla = _generar_tabla_amortizacion(
        monto_principal=prestamo.monto_principal_usd,
        tasa_anual_pct=prestamo.tasa_interes_anual_pct,
        plazo_meses=prestamo.plazo_meses,
        fecha_inicio=fecha_ini,
    )
    for fila in tabla:
        bd.add(
            PrestamoCuota(
                prestamo_id=prestamo.id,
                nro_cuota=fila["nro_cuota"],
                fecha_vencimiento=fila["fecha_vencimiento"],
                capital_usd=fila["capital_usd"],
                interes_usd=fila["interes_usd"],
                cuota_total_usd=fila["cuota_total_usd"],
                estado="PENDIENTE",
            )
        )

    if inst is not None:
        tasa_bcv, tasa_bcv_eur, tasa_usdt = _tasas_3_corte(bd, fecha_ini)
        es_bs_des = inst.moneda == MonedaInstrumento.BS.value
        tipo_tasa_des: str | None = None
        tasa_ref_des = Decimal("0")
        if es_bs_des:
            tipo_tasa_des, tasa_ref_des = _resolver_tasa_prestamo_bs(
                datos.tipo_tasa_referencia,
                datos.tasa_referencia_aplicada,
                tasa_bcv,
                tasa_bcv_eur,
                tasa_usdt,
            )
            if datos.monto_bs is not None:
                monto_orig = datos.monto_bs.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            elif tasa_ref_des > 0:
                monto_orig = (prestamo.monto_principal_usd * tasa_ref_des).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                monto_orig = prestamo.monto_principal_usd
            usd_real = (
                (monto_orig / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if tasa_usdt > 0
                else prestamo.monto_principal_usd
            )
        else:
            monto_orig = prestamo.monto_principal_usd
            usd_real = prestamo.monto_principal_usd
        bd.add(
            Pago(
                venta_id=None,
                instrumento_id=inst.id,
                fecha=fecha_ini,
                tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                tipo_documento="PRESTAMO_DESEMBOLSO",
                monto_moneda_origen=monto_orig,
                moneda=inst.moneda,
                tasa_bcv_dia=tasa_bcv,
                tasa_usdt_dia=tasa_usdt,
                tipo_tasa_referencia=tipo_tasa_des if es_bs_des else None,
                tasa_referencia_aplicada=tasa_ref_des if es_bs_des and tasa_ref_des > 0 else None,
                equivalente_usdt=usd_real,
                usd_nominal=prestamo.monto_principal_usd,
                usd_real=usd_real,
                referencia=f"PREST-{prestamo.id}",
                estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                verificado_por_id=usuario_actual.id,
                nota=f"Desembolso de préstamo #{prestamo.id} · {prestamo.acreedor}",
            )
        )

    registrar_asiento(
        bd,
        fecha=fecha_ini,
        referencia=f"PREST-{prestamo.id}",
        modulo_origen="PRESTAMOS",
        entidad_id=prestamo.id,
        descripcion=f"Registro de préstamo #{prestamo.id} con {prestamo.acreedor}",
        lineas=[
            {
                "codigo_cuenta": "1.1.01",
                "debe_usd": prestamo.monto_principal_usd,
                "descripcion": f"Ingreso desembolso préstamo #{prestamo.id}",
            },
            {
                "codigo_cuenta": "2.1.03",
                "haber_usd": prestamo.monto_principal_usd,
                "descripcion": f"Obligación préstamo {prestamo.acreedor}",
            },
        ],
        creado_por_id=usuario_actual.id,
    )
    registrar_auditoria(
        bd,
        usuario_actual,
        "PRESTAMOS",
        "CREAR_PRESTAMO",
        f"PREST-{prestamo.id}",
        {},
        {
            "acreedor": prestamo.acreedor,
            "monto_principal_usd": float(prestamo.monto_principal_usd),
            "plazo_meses": prestamo.plazo_meses,
        },
    )
    bd.commit()

    prestamo_full = (
        bd.query(Prestamo)
        .options(
            joinedload(Prestamo.cuotas).joinedload(PrestamoCuota.pago_egreso),
            joinedload(Prestamo.instrumento_desembolso),
        )
        .filter(Prestamo.id == prestamo.id)
        .first()
    )
    return _serializar_prestamo(prestamo_full, bd)


@enrutador.post("/prestamos/{prestamo_id}/cuotas/{cuota_id}/pagar")
def pagar_cuota_prestamo(
    prestamo_id: int,
    cuota_id: int,
    datos: PrestamoCuotaPagarEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cuota = (
        bd.query(PrestamoCuota)
        .options(joinedload(PrestamoCuota.prestamo).joinedload(Prestamo.cuotas))
        .filter(
            PrestamoCuota.id == cuota_id,
            PrestamoCuota.prestamo_id == prestamo_id,
        )
        .first()
    )
    if cuota is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cuota de préstamo no encontrada.",
        )
    if cuota.estado == "PAGADA":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La cuota #{cuota.nro_cuota} ya fue pagada.",
        )

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id)
        .first()
    )
    if inst is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Instrumento/banco no encontrado.",
        )
    from app.utils.tesoreria import validar_instrumento_liquido
    validar_instrumento_liquido(inst, "el pago de cuotas de préstamos")

    prestamo = cuota.prestamo
    capital_pagado_previo = sum(
        (Decimal(str(c.capital_usd)) for c in prestamo.cuotas if c.estado == "PAGADA"),
        Decimal("0.00"),
    )
    saldo_capital_actual = max(
        Decimal("0.00"),
        (Decimal(str(prestamo.monto_principal_usd)) - capital_pagado_previo).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
    )
    interes_mes = Decimal(str(cuota.interes_usd)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    modalidad = datos.modalidad_pago

    pendientes_futuras = sorted(
        [c for c in prestamo.cuotas if c.estado == "PENDIENTE" and c.id != cuota.id],
        key=lambda c: c.nro_cuota,
    )
    max_nro_cuota = max((c.nro_cuota for c in prestamo.cuotas), default=cuota.nro_cuota)

    if modalidad == "SOLO_INTERES":
        if interes_mes <= Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Esta cuota no tiene intereses por pagar; seleccione Cuota Programada o Abono a Capital.",
            )
        cuota.capital_usd = Decimal("0.00")
        cuota.interes_usd = interes_mes
        cuota.cuota_total_usd = interes_mes
        nuevo_saldo = saldo_capital_actual
        etiqueta_modalidad = "Solo intereses"
    elif modalidad == "ABONO_CAPITAL":
        if datos.monto_capital_usd is None or datos.monto_capital_usd <= Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debe indicar un monto de abono a capital mayor a $0.00.",
            )
        abono_cap = datos.monto_capital_usd.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if abono_cap > saldo_capital_actual:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El abono a capital (${abono_cap:.2f}) excede el saldo "
                    f"pendiente de capital (${saldo_capital_actual:.2f})."
                ),
            )
        cuota.capital_usd = abono_cap
        cuota.interes_usd = interes_mes
        cuota.cuota_total_usd = (abono_cap + interes_mes).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        nuevo_saldo = (saldo_capital_actual - abono_cap).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        etiqueta_modalidad = "Abono a capital"
    else:
        nuevo_saldo = max(
            Decimal("0.00"),
            (saldo_capital_actual - Decimal(str(cuota.capital_usd))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
        )
        etiqueta_modalidad = "Cuota programada"

    fecha_pago = datos.fecha_pago or obtener_fecha_hoy()
    tasa_bcv, tasa_bcv_eur, tasa_usdt = _tasas_3_corte(bd, fecha_pago)
    es_bs_pago = inst.moneda == MonedaInstrumento.BS.value
    tipo_tasa_pago: str | None = None
    tasa_ref_pago = Decimal("0")
    if es_bs_pago:
        tipo_tasa_pago, tasa_ref_pago = _resolver_tasa_prestamo_bs(
            datos.tipo_tasa_referencia,
            datos.tasa_referencia_aplicada,
            tasa_bcv,
            tasa_bcv_eur,
            tasa_usdt,
        )
        if datos.monto_bs is not None:
            monto_orig = datos.monto_bs.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif tasa_ref_pago > 0:
            monto_orig = (cuota.cuota_total_usd * tasa_ref_pago).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            monto_orig = cuota.cuota_total_usd
        usd_real = (
            (monto_orig / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_usdt > 0
            else cuota.cuota_total_usd
        )
    else:
        monto_orig = cuota.cuota_total_usd
        usd_real = cuota.cuota_total_usd

    ref = datos.referencia_pago.strip() or f"PREST-{prestamo_id}-C{cuota.nro_cuota}"
    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_pago,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento="PRESTAMO_CUOTA",
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_usdt,
        tipo_tasa_referencia=tipo_tasa_pago if es_bs_pago else None,
        tasa_referencia_aplicada=tasa_ref_pago if es_bs_pago and tasa_ref_pago > 0 else None,
        equivalente_usdt=usd_real,
        usd_nominal=cuota.cuota_total_usd,
        usd_real=usd_real,
        referencia=ref,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=f"Pago cuota #{cuota.nro_cuota} ({etiqueta_modalidad}) préstamo {prestamo.acreedor}",
    )
    bd.add(pago)
    bd.flush()

    cuota.estado = "PAGADA"
    cuota.fecha_pago = fecha_pago
    cuota.pago_egreso_id = pago.id
    cuota.instrumento_pago_id = inst.id
    cuota.referencia_pago = ref

    # Recalcular cuotas futuras cuando la modalidad altera el capital programado
    if modalidad in ("SOLO_INTERES", "ABONO_CAPITAL"):
        if nuevo_saldo <= Decimal("0.00"):
            for pf in pendientes_futuras:
                bd.delete(pf)
            prestamo.estado = "PAGADO"
        elif pendientes_futuras:
            tabla_nueva = _generar_tabla_amortizacion(
                monto_principal=nuevo_saldo,
                tasa_anual_pct=Decimal(str(prestamo.tasa_interes_anual_pct)),
                plazo_meses=len(pendientes_futuras),
                fecha_inicio=cuota.fecha_vencimiento,
            )
            for pf, fila in zip(pendientes_futuras, tabla_nueva):
                pf.capital_usd = fila["capital_usd"]
                pf.interes_usd = fila["interes_usd"]
                pf.cuota_total_usd = fila["cuota_total_usd"]
        else:
            # Era la última cuota pendiente y queda saldo de capital: extender 1 mes
            tabla_extra = _generar_tabla_amortizacion(
                monto_principal=nuevo_saldo,
                tasa_anual_pct=Decimal(str(prestamo.tasa_interes_anual_pct)),
                plazo_meses=1,
                fecha_inicio=cuota.fecha_vencimiento,
            )
            fila_extra = tabla_extra[0]
            bd.add(
                PrestamoCuota(
                    prestamo_id=prestamo.id,
                    nro_cuota=max_nro_cuota + 1,
                    fecha_vencimiento=_sumar_meses(cuota.fecha_vencimiento, 1),
                    capital_usd=fila_extra["capital_usd"],
                    interes_usd=fila_extra["interes_usd"],
                    cuota_total_usd=fila_extra["cuota_total_usd"],
                    estado="PENDIENTE",
                )
            )
            prestamo.plazo_meses = int(prestamo.plazo_meses) + 1

    # Asiento automático: Debe Préstamos por Pagar (capital) + Intereses Financieros (interés) / Haber Caja y Bancos
    lineas_pago: list[dict[str, Any]] = []
    if cuota.capital_usd > Decimal("0.00"):
        lineas_pago.append(
            {
                "codigo_cuenta": "2.1.03",
                "debe_usd": cuota.capital_usd,
                "descripcion": f"Amortización capital cuota #{cuota.nro_cuota} ({prestamo.acreedor})",
            }
        )
    if cuota.interes_usd > Decimal("0.00"):
        lineas_pago.append(
            {
                "codigo_cuenta": "6.3.01",
                "debe_usd": cuota.interes_usd,
                "descripcion": f"Intereses cuota #{cuota.nro_cuota} ({prestamo.acreedor})",
            }
        )
    lineas_pago.append(
        {
            "codigo_cuenta": "1.1.01",
            "haber_usd": cuota.cuota_total_usd,
            "descripcion": f"Egreso desde {inst.nombre} ({ref})",
        }
    )
    registrar_asiento(
        bd,
        fecha=fecha_pago,
        referencia=ref,
        modulo_origen="PRESTAMOS_PAGO",
        entidad_id=cuota.id,
        descripcion=f"Pago cuota #{cuota.nro_cuota} ({etiqueta_modalidad}) préstamo #{prestamo_id} ({prestamo.acreedor})",
        lineas=lineas_pago,
        creado_por_id=usuario_actual.id,
    )

    bd.flush()
    pendientes_restantes = (
        bd.query(PrestamoCuota)
        .filter(
            PrestamoCuota.prestamo_id == prestamo_id,
            PrestamoCuota.estado == "PENDIENTE",
        )
        .count()
    )
    if pendientes_restantes == 0 or nuevo_saldo <= Decimal("0.00"):
        prestamo.estado = "PAGADO"

    registrar_auditoria(
        bd,
        usuario_actual,
        "PRESTAMOS",
        "PAGAR_CUOTA",
        ref,
        {"estado": "PENDIENTE", "saldo_capital_usd": float(saldo_capital_actual)},
        {
            "estado": "PAGADA",
            "modalidad_pago": modalidad,
            "capital_usd": float(cuota.capital_usd),
            "interes_usd": float(cuota.interes_usd),
            "nuevo_saldo_capital_usd": float(nuevo_saldo),
            "pago_egreso_id": pago.id,
        },
    )
    bd.commit()
    bd.expire_all()

    prestamo_full = (
        bd.query(Prestamo)
        .options(
            joinedload(Prestamo.cuotas).joinedload(PrestamoCuota.pago_egreso),
            joinedload(Prestamo.instrumento_desembolso),
        )
        .filter(Prestamo.id == prestamo_id)
        .first()
    )
    return _serializar_prestamo(prestamo_full, bd)


def _preparar_datos_recibo_abono(
    bd: Session,
    prestamo_id: int,
    cuota_id: int,
) -> dict[str, Any]:
    cuota = (
        bd.query(PrestamoCuota)
        .options(
            joinedload(PrestamoCuota.prestamo).joinedload(Prestamo.cuotas),
        )
        .filter(
            PrestamoCuota.id == cuota_id,
            PrestamoCuota.prestamo_id == prestamo_id,
        )
        .first()
    )
    if cuota is None or cuota.prestamo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cuota de préstamo no encontrada.",
        )
    if cuota.estado != "PAGADA":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La cuota #{cuota.nro_cuota} aún está pendiente de pago; registra el abono antes de generar el recibo.",
        )

    prestamo = cuota.prestamo
    pago_obj = (
        bd.query(Pago).filter(Pago.id == cuota.pago_egreso_id).first()
        if cuota.pago_egreso_id
        else None
    )
    inst_obj = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == cuota.instrumento_pago_id)
        .first()
        if cuota.instrumento_pago_id
        else None
    )

    capital_pagado_cuota = Decimal(str(cuota.capital_usd or 0)).quantize(Decimal("0.01"))
    interes_pagado_cuota = Decimal(str(cuota.interes_usd or 0)).quantize(Decimal("0.01"))
    total_abonado = Decimal(str(cuota.cuota_total_usd or 0)).quantize(Decimal("0.01"))

    if capital_pagado_cuota <= Decimal("0.00") and interes_pagado_cuota > Decimal("0.00"):
        modalidad_txt = "Pago de Solo Intereses"
    elif interes_pagado_cuota <= Decimal("0.00") and capital_pagado_cuota > Decimal("0.00"):
        modalidad_txt = "Abono Directo a Capital"
    else:
        modalidad_txt = "Abono a Capital + Intereses"

    capital_pagado_total = sum(
        (Decimal(str(c.capital_usd or 0)) for c in prestamo.cuotas if c.estado == "PAGADA"),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    saldo_pendiente = max(
        Decimal("0.00"),
        (Decimal(str(prestamo.monto_principal_usd or 0)) - capital_pagado_total).quantize(Decimal("0.01")),
    )
    cuotas_pagadas = sum(1 for c in prestamo.cuotas if c.estado == "PAGADA")
    cuotas_totales = len(prestamo.cuotas)

    nro_recibo = f"REC-PREST-{prestamo.id:03d}-C{cuota.nro_cuota:02d}"
    fecha_pago_str = cuota.fecha_pago.isoformat() if cuota.fecha_pago else obtener_fecha_hoy().isoformat()
    fecha_emision_str = obtener_fecha_hoy().isoformat()
    ref_str = (cuota.referencia_pago or "").strip() or f"PREST-{prestamo.id}-C{cuota.nro_cuota}"
    inst_nombre = inst_obj.nombre if inst_obj else "Caja / Banco"
    moneda_pago = pago_obj.moneda if pago_obj else (inst_obj.moneda if inst_obj else "USD")
    estado_saldo_txt = (
        "LIQUIDADO ($0.00)"
        if saldo_pendiente <= Decimal("0.00")
        else f"${float(saldo_pendiente):,.2f} USD"
    )

    monto_bs = None
    tasa_bcv = None
    if pago_obj is not None and str(pago_obj.moneda).upper() == "BS":
        monto_bs = Decimal(str(pago_obj.monto_moneda_origen or 0)).quantize(Decimal("0.01"))
        tasa_bcv = Decimal(str(pago_obj.tasa_bcv_dia or 0))

    comprobante_bytes: bytes | None = None
    if cuota.comprobante_imagen_b64:
        import base64
        try:
            b64_raw = cuota.comprobante_imagen_b64
            if "," in b64_raw:
                b64_raw = b64_raw.split(",", 1)[1]
            comprobante_bytes = base64.b64decode(b64_raw)
        except Exception:
            comprobante_bytes = None

    return {
        "nro_recibo": nro_recibo,
        "prestamo_id": prestamo.id,
        "nro_cuota": cuota.nro_cuota,
        "acreedor": str(prestamo.acreedor),
        "principal_usd": Decimal(str(prestamo.monto_principal_usd or 0)).quantize(Decimal("0.01")),
        "capital_usd": capital_pagado_cuota,
        "interes_usd": interes_pagado_cuota,
        "total_usd": total_abonado,
        "capital_acumulado_usd": capital_pagado_total,
        "saldo_pendiente_usd": saldo_pendiente,
        "estado_saldo_txt": estado_saldo_txt,
        "cuotas_pagadas": cuotas_pagadas,
        "cuotas_totales": cuotas_totales,
        "modalidad_txt": modalidad_txt,
        "fecha_pago": fecha_pago_str,
        "fecha_emision": fecha_emision_str,
        "referencia": ref_str,
        "inst_nombre": inst_nombre,
        "moneda_pago": moneda_pago,
        "monto_bs": monto_bs,
        "tasa_bcv": tasa_bcv,
        "comprobante_bytes": comprobante_bytes,
    }


@enrutador.post("/prestamos/{prestamo_id}/cuotas/{cuota_id}/comprobante")
async def subir_comprobante_abono_prestamo(
    prestamo_id: int,
    cuota_id: int,
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Adjunta o reemplaza la foto del efectivo o comprobante de pago de un abono para embeberlo en el recibo PDF/Word."""
    import base64
    from app.utils.recibo_prestamo_doc import normalizar_imagen_comprobante

    cuota = (
        bd.query(PrestamoCuota)
        .filter(
            PrestamoCuota.id == cuota_id,
            PrestamoCuota.prestamo_id == prestamo_id,
        )
        .first()
    )
    if cuota is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cuota de préstamo no encontrada.",
        )

    raw = await archivo.read()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo de imagen está vacío.",
        )
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="La imagen supera el límite máximo de 10 MB.",
        )

    try:
        jpg_bytes, img_w, img_h = normalizar_imagen_comprobante(raw)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Formato de imagen no válido. Sube una foto JPG, PNG o WEBP.",
        )

    cuota.comprobante_imagen_b64 = base64.b64encode(jpg_bytes).decode("ascii")
    registrar_auditoria(
        bd,
        usuario_actual,
        "PRESTAMOS",
        "ADJUNTAR_COMPROBANTE_ABONO",
        f"PREST-{prestamo_id}-C{cuota.nro_cuota}",
        {},
        {"cuota_id": cuota.id, "bytes_jpg": len(jpg_bytes), "dimensiones": f"{img_w}x{img_h}"},
    )
    bd.commit()
    return {
        "ok": True,
        "cuota_id": cuota.id,
        "tiene_comprobante": True,
        "bytes_jpg": len(jpg_bytes),
    }


@enrutador.delete("/prestamos/{prestamo_id}/cuotas/{cuota_id}/comprobante")
def eliminar_comprobante_abono_prestamo(
    prestamo_id: int,
    cuota_id: int,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cuota = (
        bd.query(PrestamoCuota)
        .filter(
            PrestamoCuota.id == cuota_id,
            PrestamoCuota.prestamo_id == prestamo_id,
        )
        .first()
    )
    if cuota is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cuota de préstamo no encontrada.",
        )
    cuota.comprobante_imagen_b64 = None
    registrar_auditoria(
        bd,
        usuario_actual,
        "PRESTAMOS",
        "ELIMINAR_COMPROBANTE_ABONO",
        f"PREST-{prestamo_id}-C{cuota.nro_cuota}",
        {},
        {"cuota_id": cuota.id},
    )
    bd.commit()
    return {"ok": True, "cuota_id": cuota.id, "tiene_comprobante": False}


@enrutador.get("/prestamos/{prestamo_id}/cuotas/{cuota_id}/recibo-pdf")
def descargar_recibo_abono_prestamo_pdf(
    prestamo_id: int,
    cuota_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera un Recibo de Pago / Abono en PDF tamaño Media Carta (8.5 x 5.5 in)."""
    from app.utils.recibo_prestamo_doc import generar_recibo_prestamo_pdf

    datos = _preparar_datos_recibo_abono(bd, prestamo_id, cuota_id)
    pdf_bytes = generar_recibo_prestamo_pdf(datos)
    nombre_archivo = f"Recibo_Prestamo_{datos['prestamo_id']}_Cuota_{datos['nro_cuota']}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )


@enrutador.get("/prestamos/{prestamo_id}/cuotas/{cuota_id}/recibo-word")
def descargar_recibo_abono_prestamo_word(
    prestamo_id: int,
    cuota_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera un Recibo de Pago / Abono editable en Word (.docx) tamaño Media Carta con espacio para foto."""
    from app.utils.recibo_prestamo_doc import generar_recibo_prestamo_docx

    datos = _preparar_datos_recibo_abono(bd, prestamo_id, cuota_id)
    docx_bytes = generar_recibo_prestamo_docx(datos)
    nombre_archivo = f"Recibo_Prestamo_{datos['prestamo_id']}_Cuota_{datos['nro_cuota']}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )


# =====================================================================
# 3. ESTADO DE RESULTADOS (P&L) ESCALONADO Y BALANCE GENERAL
# =====================================================================

def _calcular_pl_escalonado(
    bd: Session,
    *,
    fecha_inicio: date,
    fecha_fin: date,
    sucursal_id: int | None = None,
) -> dict[str, Any]:
    suc_nom = "Consolidado (Todas las sucursales)"
    if sucursal_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if suc:
            suc_nom = suc.nombre

    q_ventas = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles).joinedload(VentaDetalle.articulo))
        .filter(
            Venta.fecha >= fecha_inicio,
            Venta.fecha <= fecha_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
    )
    if sucursal_id is not None:
        q_ventas = q_ventas.filter(Venta.sucursal_id == sucursal_id)
    ventas = q_ventas.all()

    ing_equipos_comp = Decimal("0.00")
    ing_servicios = Decimal("0.00")
    costo_ventas = Decimal("0.00")
    comisiones_devengadas = Decimal("0.00")

    for v in ventas:
        base_com = Decimal("0.00")
        base_serv = Decimal("0.00")
        for d in v.detalles:
            sub = (d.precio_promo_usd * d.cantidad).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            costo_ventas += (d.costo_total_snapshot_usd * d.cantidad).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if d.articulo is not None and d.articulo.tipo == TipoArticulo.SERVICIO.value:
                ing_servicios += sub
                base_serv += sub
            else:
                ing_equipos_comp += sub
                base_com += sub
        if v.asesor_id is not None:
            comisiones_devengadas += (base_com * Decimal("0.02")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        comisiones_devengadas += (base_com * Decimal("0.005")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if v.tecnico_id is not None:
            comisiones_devengadas += (base_serv * Decimal("0.50")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    ingresos_netos = (ing_equipos_comp + ing_servicios).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    utilidad_bruta = (ingresos_netos - costo_ventas).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # Comisiones: usar el mayor entre liquidadas y devengadas para reflejar impacto real de ventas
    comisiones_liquidadas = sum(
        (
            l.monto_total_usd
            for l in bd.query(LiquidacionComision)
            .filter(
                LiquidacionComision.estado != "ANULADA",
                LiquidacionComision.fecha_pago >= fecha_inicio,
                LiquidacionComision.fecha_pago <= fecha_fin,
            )
            .all()
        ),
        Decimal("0.00"),
    )
    comisiones_venta = max(comisiones_devengadas, comisiones_liquidadas).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    q_gastos = bd.query(GastoOperativo).filter(
        GastoOperativo.fecha >= fecha_inicio,
        GastoOperativo.fecha <= fecha_fin,
    )
    if sucursal_id is not None:
        q_gastos = q_gastos.filter(
            (GastoOperativo.sucursal_id == sucursal_id) | (GastoOperativo.sucursal_id.is_(None))
        )
    gastos_operativos = sum((g.monto_usd for g in q_gastos.all()), Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    gastos_nomina = sum(
        (
            p.total_neto_usd
            for p in bd.query(NominaPeriodo)
            .filter(
                NominaPeriodo.estado == "PAGADA",
                NominaPeriodo.fecha_pago >= fecha_inicio,
                NominaPeriodo.fecha_pago <= fecha_fin,
            )
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    utilidad_operativa = (
        utilidad_bruta - comisiones_venta - gastos_operativos - gastos_nomina
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    diferencial_cambiario = sum(
        (
            m.diferencia_usd
            for m in bd.query(MovimientoTesoreria)
            .filter(
                MovimientoTesoreria.tipo == "CAMBIO_DIVISA",
                MovimientoTesoreria.fecha >= fecha_inicio,
                MovimientoTesoreria.fecha <= fecha_fin,
            )
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    intereses_prestamos = sum(
        (
            c.interes_usd
            for c in bd.query(PrestamoCuota)
            .filter(
                PrestamoCuota.estado == "PAGADA",
                PrestamoCuota.fecha_pago >= fecha_inicio,
                PrestamoCuota.fecha_pago <= fecha_fin,
            )
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    comisiones_cashea = sum(
        (getattr(v, "total_deducciones_cashea_usd", Decimal("0.00")) or Decimal("0.00") for v in ventas),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    utilidad_neta = (
        utilidad_operativa + diferencial_cambiario - intereses_prestamos - comisiones_cashea
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def _pct(num: Decimal) -> float:
        if ingresos_netos <= Decimal("0.00"):
            return 0.0
        return float((num / ingresos_netos * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    return {
        "fecha_inicio": fecha_inicio.isoformat(),
        "fecha_fin": fecha_fin.isoformat(),
        "sucursal_id": sucursal_id,
        "sucursal": suc_nom,
        "cantidad_ventas": len(ventas),
        "ingresos_equipos_componentes_usd": redondear_usd(ing_equipos_comp),
        "ingresos_servicios_usd": redondear_usd(ing_servicios),
        "ingresos_netos_usd": redondear_usd(ingresos_netos),
        "costo_ventas_usd": redondear_usd(costo_ventas),
        "utilidad_bruta_usd": redondear_usd(utilidad_bruta),
        "margen_bruto_pct": _pct(utilidad_bruta),
        "comisiones_venta_usd": redondear_usd(comisiones_venta),
        "gastos_operativos_usd": redondear_usd(gastos_operativos),
        "gastos_nomina_usd": redondear_usd(gastos_nomina),
        "utilidad_operativa_ebit_usd": redondear_usd(utilidad_operativa),
        "margen_operativo_pct": _pct(utilidad_operativa),
        "diferencial_cambiario_usd": redondear_usd(diferencial_cambiario),
        "intereses_prestamos_usd": redondear_usd(intereses_prestamos),
        "comisiones_cashea_usd": redondear_usd(comisiones_cashea),
        "utilidad_neta_usd": redondear_usd(utilidad_neta),
        "margen_neto_pct": _pct(utilidad_neta),
    }


def _calcular_balance_general(bd: Session, fecha_corte: date) -> dict[str, Any]:
    tasa_bcv, tasa_usdt = _tasa_bcv_usdt_corte(bd, fecha_corte)
    tasa_conv = tasa_usdt if tasa_usdt > 0 else tasa_bcv

    # 1. Cajas y Bancos (equivalente USD a fecha de corte, excluyendo Cashea/CxC/no líquidos)
    from app.utils.tesoreria import es_instrumento_no_liquido

    instrumentos = [
        i
        for i in bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True)).all()
        if not es_instrumento_no_liquido(i)
    ]
    pagos = (
        bd.query(Pago)
        .filter(Pago.anulado.is_(False), Pago.fecha <= fecha_corte)
        .all()
    )
    saldos_inst: dict[int, Decimal] = {i.id: Decimal("0.00") for i in instrumentos}
    for p in pagos:
        if p.instrumento_id not in saldos_inst:
            continue
        signo = Decimal("1") if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value else Decimal("-1")
        saldos_inst[p.instrumento_id] += signo * p.monto_moneda_origen

    cajas_bancos = Decimal("0.00")
    for inst in instrumentos:
        s_orig = saldos_inst.get(inst.id, Decimal("0.00"))
        if inst.moneda == MonedaInstrumento.BS.value:
            equiv = (s_orig / tasa_conv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tasa_conv > 0 else Decimal("0.00")
        else:
            equiv = s_orig.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cajas_bancos += equiv

    # 2. CxC Clientes y Cashea por Cobrar (excluyendo ventas ANULADA / DEVUELTA para cuadrar exacto con Conciliación Cashea)
    cxcs_raw = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.venta))
        .filter(
            CuentaPorCobrar.estado == EstadoCuentaPorCobrar.PENDIENTE.value,
            CuentaPorCobrar.saldo_pendiente_usd > Decimal("0"),
        )
        .all()
    )
    cxcs = [
        c
        for c in cxcs_raw
        if c.venta is None
        or c.venta.estado not in (EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value)
    ]
    cxc_clientes = sum(
        (c.saldo_pendiente_usd for c in cxcs if c.tipo != TipoCuentaPorCobrar.CASHEA.value),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    cashea_cobrar = sum(
        (c.saldo_pendiente_usd for c in cxcs if c.tipo == TipoCuentaPorCobrar.CASHEA.value),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 3. Inventario de Equipos (propios, no vendidos ni cementerio)
    # Separando estrictamente Inventario Físico Disponible vs Inventario en Tránsito (1.1.06)
    equipos_activos = (
        bd.query(Equipo)
        .filter(
            Equipo.estado.notin_([EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]),
            Equipo.es_consignacion.is_(False),
        )
        .all()
    )
    inv_equipos = sum(
        (
            e.costo_compra_usd + e.costo_flete_usd + e.costo_taller_usd
            for e in equipos_activos
            if e.estado != EstadoEquipo.EN_TRANSITO.value
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    inv_en_transito = sum(
        (
            e.costo_compra_usd + e.costo_flete_usd + e.costo_taller_usd
            for e in equipos_activos
            if e.estado == EstadoEquipo.EN_TRANSITO.value
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 4. Inventario de Componentes (Kardex por SKU: equipo_id IS NULL)
    saldos_comp = (
        bd.query(
            MovimientoInventario.articulo_id,
            func.sum(MovimientoInventario.cantidad).label("stock"),
        )
        .filter(
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.articulo_id.isnot(None),
        )
        .group_by(MovimientoInventario.articulo_id)
        .all()
    )
    inv_componentes = Decimal("0.00")
    for art_id, stock in saldos_comp:
        cant = int(stock or 0)
        if cant <= 0 or art_id is None:
            continue
        ultimo = (
            bd.query(MovimientoInventario.costo_unitario_usd)
            .filter(
                MovimientoInventario.articulo_id == art_id,
                MovimientoInventario.cantidad > 0,
                MovimientoInventario.costo_unitario_usd > Decimal("0"),
            )
            .order_by(MovimientoInventario.id.desc())
            .first()
        )
        costo_u = ultimo[0] if ultimo else Decimal("0.00")
        inv_componentes += (costo_u * cant).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 4b. Propiedad, Planta y Equipo (Activos Fijos activos, no desincorporados)
    from app.modelos_activos_fijos import ActivoFijo

    activos_fijos_usd = sum(
        (
            Decimal(str(af.valor_total_usd or 0))
            for af in bd.query(ActivoFijo)
            .filter(ActivoFijo.estado != "DESINCORPORADO")
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    total_activos = (
        cajas_bancos
        + cxc_clientes
        + cashea_cobrar
        + inv_equipos
        + inv_en_transito
        + inv_componentes
        + activos_fijos_usd
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 5. Pasivos: CxP Proveedores + Préstamos por Pagar + Obligaciones Fiscales
    cxp_proveedores = sum(
        (
            c.saldo_pendiente_usd
            for c in bd.query(Compra)
            .filter(Compra.saldo_pendiente_usd > Decimal("0"), Compra.fecha <= fecha_corte)
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    prestamos_pagar = sum(
        (
            cu.capital_usd
            for cu in bd.query(PrestamoCuota)
            .join(Prestamo, Prestamo.id == PrestamoCuota.prestamo_id)
            .filter(
                Prestamo.estado == "ACTIVO",
                Prestamo.fecha_inicio <= fecha_corte,
                PrestamoCuota.estado == "PENDIENTE",
            )
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    obligaciones_fiscales = sum(
        (
            o.monto_estimado_usd
            for o in bd.query(ObligacionFiscal)
            .filter(ObligacionFiscal.estado != "PAGADO")
            .all()
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    total_pasivos = (cxp_proveedores + prestamos_pagar + obligaciones_fiscales).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    # 6. Patrimonio: Resultado del Ejercicio (YTD) + Capital Social y Resultados Acumulados
    inicio_anio = date(fecha_corte.year, 1, 1)
    pl_ytd = _calcular_pl_escalonado(bd, fecha_inicio=inicio_anio, fecha_fin=fecha_corte)
    resultado_ejercicio = Decimal(str(pl_ytd["utilidad_neta_usd"])).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    capital_y_reservas = (total_activos - total_pasivos - resultado_ejercicio).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    total_patrimonio = (capital_y_reservas + resultado_ejercicio).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    total_pasivo_patrimonio = (total_pasivos + total_patrimonio).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    diferencia = (total_activos - total_pasivo_patrimonio).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return {
        "fecha_corte": fecha_corte.isoformat(),
        "activos": {
            "cajas_bancos_usd": redondear_usd(cajas_bancos),
            "cxc_clientes_usd": redondear_usd(cxc_clientes),
            "cashea_por_cobrar_usd": redondear_usd(cashea_cobrar),
            "inventario_equipos_usd": redondear_usd(inv_equipos),
            "inventario_en_transito_usd": redondear_usd(inv_en_transito),
            "inventario_componentes_usd": redondear_usd(inv_componentes),
            "activos_fijos_usd": redondear_usd(activos_fijos_usd),
            "total_activos_usd": redondear_usd(total_activos),
        },
        "pasivos": {
            "cxp_proveedores_usd": redondear_usd(cxp_proveedores),
            "prestamos_por_pagar_usd": redondear_usd(prestamos_pagar),
            "obligaciones_fiscales_usd": redondear_usd(obligaciones_fiscales),
            "total_pasivos_usd": redondear_usd(total_pasivos),
        },
        "patrimonio": {
            "capital_social_y_reservas_usd": redondear_usd(capital_y_reservas),
            "resultado_ejercicio_usd": redondear_usd(resultado_ejercicio),
            "total_patrimonio_usd": redondear_usd(total_patrimonio),
        },
        "total_pasivo_mas_patrimonio_usd": redondear_usd(total_pasivo_patrimonio),
        "diferencia_cuadre_usd": redondear_usd(diferencia),
        "cuadrado": abs(diferencia) <= Decimal("0.01"),
    }


@enrutador.get("/estados/pl-escalonado")
def obtener_pl_escalonado(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or date(hoy.year, hoy.month, 1)
    f_fin = fecha_fin or hoy
    return _calcular_pl_escalonado(
        bd, fecha_inicio=f_ini, fecha_fin=f_fin, sucursal_id=sucursal_id
    )


@enrutador.get("/estados/pl-escalonado/export")
def exportar_pl_escalonado(
    formato: str = Query(default="pdf", pattern="^(pdf|xlsx)$"),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or date(hoy.year, hoy.month, 1)
    f_fin = fecha_fin or hoy
    pl = _calcular_pl_escalonado(bd, fecha_inicio=f_ini, fecha_fin=f_fin, sucursal_id=sucursal_id)
    if formato == "xlsx":
        return Response(
            content=generar_xlsx_pl_escalonado(pl),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="tekio_pl_escalonado_{f_ini}_{f_fin}.xlsx"'},
        )
    return Response(
        content=generar_pdf_pl_escalonado(pl),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="tekio_pl_escalonado_{f_ini}_{f_fin}.pdf"'},
    )


from app.utils.permisos import require_permission


@enrutador.get("/estados/balance-general")
def obtener_balance_general(
    fecha_corte: date | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gestion_contable")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    corte = fecha_corte or obtener_fecha_hoy()
    return _calcular_balance_general(bd, corte)


@enrutador.get("/estados/balance-general/export")
def exportar_balance_general(
    formato: str = Query(default="pdf", pattern="^(pdf|xlsx)$"),
    fecha_corte: date | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    corte = fecha_corte or obtener_fecha_hoy()
    bal = _calcular_balance_general(bd, corte)
    if formato == "xlsx":
        return Response(
            content=generar_xlsx_balance_general(bal),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="tekio_balance_general_{corte}.xlsx"'},
        )
    return Response(
        content=generar_pdf_balance_general(bal),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="tekio_balance_general_{corte}.pdf"'},
    )


# =====================================================================
# 4. SOCIOS Y REPARTO DE UTILIDADES A SOCIOS
# =====================================================================

class SocioCrearEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=160)
    porcentaje_participacion: Decimal = Field(gt=0, le=100)
    activo: bool = True


class RepartoUtilidadCrearEntrada(BaseModel):
    periodo_mes: str = Field(pattern=r"^\d{4}-\d{2}$")
    utilidad_neta_base_usd: Decimal | None = Field(default=None, ge=0)
    monto_distribuido_usd: Decimal = Field(gt=0)
    fecha_pago: date | None = None
    instrumento_id: int
    referencia_base: str = Field(default="", max_length=100)
    notas: str = Field(default="", max_length=1000)


@enrutador.get("/socios")
def listar_socios(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    socios = bd.query(Socio).order_by(Socio.id.asc()).all()
    return [
        {
            "id": s.id,
            "nombre": s.nombre,
            "porcentaje_participacion": float(s.porcentaje_participacion),
            "activo": s.activo,
        }
        for s in socios
    ]


@enrutador.post("/socios", status_code=status.HTTP_201_CREATED)
def crear_socio(
    datos: SocioCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    total_actual = sum(
        (s.porcentaje_participacion for s in bd.query(Socio).filter(Socio.activo.is_(True)).all()),
        Decimal("0.00"),
    )
    if datos.activo and (total_actual + datos.porcentaje_participacion) > Decimal("100.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La suma de participación de socios activos excedería el 100% (actual: {float(total_actual):.2f}%).",
        )
    socio = Socio(
        nombre=datos.nombre.strip(),
        porcentaje_participacion=datos.porcentaje_participacion,
        activo=datos.activo,
    )
    bd.add(socio)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "UTILIDADES",
        "CREAR_SOCIO",
        str(socio.id),
        {},
        {"nombre": socio.nombre, "porcentaje_participacion": float(socio.porcentaje_participacion)},
    )
    bd.commit()
    return {
        "id": socio.id,
        "nombre": socio.nombre,
        "porcentaje_participacion": float(socio.porcentaje_participacion),
        "activo": socio.activo,
    }


@enrutador.put("/socios/{socio_id}")
def actualizar_socio(
    socio_id: int,
    datos: SocioCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    socio = bd.query(Socio).filter(Socio.id == socio_id).first()
    if socio is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Socio no encontrado.")
    otros_activos = sum(
        (
            s.porcentaje_participacion
            for s in bd.query(Socio).filter(Socio.activo.is_(True), Socio.id != socio_id).all()
        ),
        Decimal("0.00"),
    )
    if datos.activo and (otros_activos + datos.porcentaje_participacion) > Decimal("100.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La suma de participación de socios activos excedería el 100% (otros socios: {float(otros_activos):.2f}%).",
        )
    socio.nombre = datos.nombre.strip()
    socio.porcentaje_participacion = datos.porcentaje_participacion
    socio.activo = datos.activo
    bd.commit()
    return {
        "id": socio.id,
        "nombre": socio.nombre,
        "porcentaje_participacion": float(socio.porcentaje_participacion),
        "activo": socio.activo,
    }


def _serializar_reparto(r: RepartoUtilidad) -> dict[str, Any]:
    return {
        "id": r.id,
        "periodo_mes": r.periodo_mes,
        "utilidad_neta_base_usd": redondear_usd(r.utilidad_neta_base_usd),
        "monto_distribuido_usd": redondear_usd(r.monto_distribuido_usd),
        "fecha_pago": r.fecha_pago.isoformat(),
        "instrumento_id": r.instrumento_id,
        "instrumento": r.instrumento.nombre if r.instrumento else "",
        "pago_egreso_id": r.pago_egreso_id,
        "notas": r.notas,
        "creado_por": r.creado_por.nombre if r.creado_por else "",
        "detalles": [
            {
                "id": d.id,
                "socio_id": d.socio_id,
                "socio_nombre": d.socio.nombre if d.socio else "",
                "porcentaje_aplicado": float(d.porcentaje_aplicado),
                "monto_usd": redondear_usd(d.monto_usd),
                "referencia": d.referencia,
            }
            for d in r.detalles
        ],
    }


@enrutador.get("/utilidades/simular")
def simular_reparto_utilidades(
    periodo_mes: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    monto_distribuir_usd: Decimal | None = Query(default=None, ge=0),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    mes_str = periodo_mes or f"{hoy.year:04d}-{hoy.month:02d}"
    anio, mes = int(mes_str.split("-")[0]), int(mes_str.split("-")[1])
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    pl = _calcular_pl_escalonado(
        bd, fecha_inicio=date(anio, mes, 1), fecha_fin=date(anio, mes, ultimo_dia)
    )
    utilidad_disponible = max(Decimal("0.00"), Decimal(str(pl["utilidad_neta_usd"])))
    base_reparto = monto_distribuir_usd if monto_distribuir_usd is not None else utilidad_disponible
    socios = bd.query(Socio).filter(Socio.activo.is_(True)).order_by(Socio.id.asc()).all()
    distribucion = [
        {
            "socio_id": s.id,
            "socio_nombre": s.nombre,
            "porcentaje_participacion": float(s.porcentaje_participacion),
            "monto_usd": redondear_usd(
                (base_reparto * s.porcentaje_participacion / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            ),
        }
        for s in socios
    ]
    return {
        "periodo_mes": mes_str,
        "utilidad_neta_mes_usd": redondear_usd(utilidad_disponible),
        "monto_a_distribuir_usd": redondear_usd(base_reparto),
        "porcentaje_total_socios": float(sum((s.porcentaje_participacion for s in socios), Decimal("0"))),
        "distribucion": distribucion,
    }


@enrutador.get("/utilidades/repartos")
def listar_repartos_utilidades(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    repartos = (
        bd.query(RepartoUtilidad)
        .options(
            joinedload(RepartoUtilidad.instrumento),
            joinedload(RepartoUtilidad.creado_por),
            joinedload(RepartoUtilidad.detalles).joinedload(RepartoUtilidadDetalle.socio),
        )
        .order_by(RepartoUtilidad.id.desc())
        .all()
    )
    return [_serializar_reparto(r) for r in repartos]


@enrutador.post("/utilidades/repartos", status_code=status.HTTP_201_CREATED)
def registrar_reparto_utilidades(
    datos: RepartoUtilidadCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    socios = bd.query(Socio).filter(Socio.activo.is_(True)).order_by(Socio.id.asc()).all()
    if not socios:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes registrar al menos un socio activo antes de distribuir utilidades.",
        )

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id)
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento/banco no encontrado.")
    from app.utils.tesoreria import validar_instrumento_liquido
    validar_instrumento_liquido(inst, "el reparto de utilidades a socios")

    fecha_pago = datos.fecha_pago or obtener_fecha_hoy()
    anio, mes = int(datos.periodo_mes.split("-")[0]), int(datos.periodo_mes.split("-")[1])
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    pl = _calcular_pl_escalonado(
        bd, fecha_inicio=date(anio, mes, 1), fecha_fin=date(anio, mes, ultimo_dia)
    )
    utilidad_base = (
        datos.utilidad_neta_base_usd
        if datos.utilidad_neta_base_usd is not None
        else max(Decimal("0.00"), Decimal(str(pl["utilidad_neta_usd"])))
    )

    # Calcular montos exactos por socio
    detalles_calc: list[tuple[Socio, Decimal]] = []
    total_repartido = Decimal("0.00")
    for s in socios:
        monto_s = (
            datos.monto_distribuido_usd * s.porcentaje_participacion / Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if monto_s > Decimal("0.00"):
            detalles_calc.append((s, monto_s))
            total_repartido += monto_s

    if total_repartido <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El monto calculado a distribuir entre los socios debe ser mayor que 0.",
        )

    tasa_bcv, tasa_usdt = _tasa_bcv_usdt_corte(bd, fecha_pago)
    if inst.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0:
        monto_orig = (total_repartido * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        usd_real = (monto_orig / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tasa_usdt > 0 else total_repartido
    else:
        monto_orig = total_repartido
        usd_real = total_repartido

    ref_base = datos.referencia_base.strip() or f"DIV-{datos.periodo_mes}"
    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_pago,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento="REPARTO_UTILIDADES",
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_usdt,
        usd_nominal=total_repartido,
        usd_real=usd_real,
        referencia=ref_base,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=f"Reparto de utilidades período {datos.periodo_mes}. {datos.notas.strip()}".strip(),
    )
    bd.add(pago)
    bd.flush()

    reparto = RepartoUtilidad(
        periodo_mes=datos.periodo_mes,
        utilidad_neta_base_usd=utilidad_base,
        monto_distribuido_usd=total_repartido,
        fecha_pago=fecha_pago,
        instrumento_id=inst.id,
        pago_egreso_id=pago.id,
        notas=datos.notas.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(reparto)
    bd.flush()

    for idx, (s, monto_s) in enumerate(detalles_calc, start=1):
        bd.add(
            RepartoUtilidadDetalle(
                reparto_id=reparto.id,
                socio_id=s.id,
                porcentaje_aplicado=s.porcentaje_participacion,
                monto_usd=monto_s,
                referencia=f"{ref_base}-S{idx}",
            )
        )

    # Asiento automático: Debe Utilidades Distribuidas / Patrimonio (3.1.03) / Haber Caja y Bancos (1.1.01)
    registrar_asiento(
        bd,
        fecha=fecha_pago,
        referencia=ref_base,
        modulo_origen="REPARTO_UTILIDADES",
        entidad_id=reparto.id,
        descripcion=f"Distribución de utilidades a socios ({datos.periodo_mes})",
        lineas=[
            {
                "codigo_cuenta": "3.1.03",
                "debe_usd": total_repartido,
                "descripcion": f"Utilidades distribuidas período {datos.periodo_mes}",
            },
            {
                "codigo_cuenta": "1.1.01",
                "haber_usd": total_repartido,
                "descripcion": f"Pago dividendos desde {inst.nombre}",
            },
        ],
        creado_por_id=usuario_actual.id,
    )
    registrar_auditoria(
        bd,
        usuario_actual,
        "UTILIDADES",
        "REGISTRAR_REPARTO",
        f"REPARTO-{reparto.id}",
        {},
        {
            "periodo_mes": datos.periodo_mes,
            "monto_distribuido_usd": float(total_repartido),
            "socios": len(detalles_calc),
        },
    )
    bd.commit()

    rep_full = (
        bd.query(RepartoUtilidad)
        .options(
            joinedload(RepartoUtilidad.instrumento),
            joinedload(RepartoUtilidad.creado_por),
            joinedload(RepartoUtilidad.detalles).joinedload(RepartoUtilidadDetalle.socio),
        )
        .filter(RepartoUtilidad.id == reparto.id)
        .first()
    )
    return _serializar_reparto(rep_full)


@enrutador.get("/utilidades/repartos/{reparto_id}/pdf")
def descargar_pdf_reparto_utilidades(
    reparto_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    import io
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.utils.pdf_branding import dibujar_marca_de_agua

    rep = (
        bd.query(RepartoUtilidad)
        .options(
            joinedload(RepartoUtilidad.instrumento),
            joinedload(RepartoUtilidad.creado_por),
            joinedload(RepartoUtilidad.detalles).joinedload(RepartoUtilidadDetalle.socio),
        )
        .filter(RepartoUtilidad.id == reparto_id)
        .first()
    )
    if rep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reparto de utilidades no encontrado.")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
    )
    base = getSampleStyleSheet()
    st_sub = ParagraphStyle("RepSub", parent=base["Normal"], fontSize=9, textColor=colors.HexColor("#555555"), spaceAfter=4)
    st_tit = ParagraphStyle("RepTit", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=colors.HexColor("#191818"), spaceAfter=8)

    elementos: list[Any] = [
        Paragraph("TEKIO ELECTRONICS 2024, C.A. · RIF J-50637518-4", st_sub),
        Paragraph(f"Comprobante de Reparto de Utilidades #{rep.id}", st_tit),
        Paragraph(
            f"Período: {rep.periodo_mes} · Fecha de pago: {rep.fecha_pago.isoformat()} · "
            f"Banco/Instrumento: {rep.instrumento.nombre if rep.instrumento else 'N/D'}",
            st_sub,
        ),
        Paragraph(
            f"Utilidad Neta Base: ${float(rep.utilidad_neta_base_usd):,.2f} USD · "
            f"Total Distribuido: ${float(rep.monto_distribuido_usd):,.2f} USD",
            st_sub,
        ),
        Spacer(1, 0.3 * cm),
    ]

    filas = [["Socio / Accionista", "% Participación", "Referencia", "Monto (USD)"]]
    for d in rep.detalles:
        filas.append(
            [
                d.socio.nombre if d.socio else f"Socio #{d.socio_id}",
                f"{float(d.porcentaje_aplicado):.2f}%",
                d.referencia,
                f"${float(d.monto_usd):,.2f}",
            ]
        )
    filas.append(["TOTAL DISTRIBUIDO", "", "", f"${float(rep.monto_distribuido_usd):,.2f}"])

    tabla = Table(filas, colWidths=[6.8 * cm, 3.2 * cm, 4.2 * cm, 3.6 * cm])
    tabla.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#191818")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E85A28")),
                ("TEXTCOLOR", (0, -1), (-1, -1), colors.white),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("ALIGN", (3, 0), (3, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#DDDDDD")),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elementos.append(tabla)
    doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="reparto_utilidades_{rep.periodo_mes}_{rep.id}.pdf"'},
    )


# =====================================================================
# 5. AUDITORÍA DE ASIENTOS Y PLANTILLAS EXCEL DE APERTURA
# =====================================================================

@enrutador.get("/contabilidad/auditoria-asientos")
def auditar_asientos_contables(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Audita todos los asientos contables registrados verificando sum(debe) == sum(haber)."""
    asientos = (
        bd.query(AsientoContable)
        .options(joinedload(AsientoContable.lineas))
        .order_by(AsientoContable.id.asc())
        .all()
    )
    descuadrados: list[dict[str, Any]] = []
    total_debe_global = Decimal("0.00")
    total_haber_global = Decimal("0.00")

    for a in asientos:
        debe_a = sum((l.debe_usd for l in a.lineas), Decimal("0.00"))
        haber_a = sum((l.haber_usd for l in a.lineas), Decimal("0.00"))
        total_debe_global += debe_a
        total_haber_global += haber_a
        if debe_a != haber_a or len(a.lineas) < 2:
            descuadrados.append(
                {
                    "asiento_id": a.id,
                    "referencia": a.referencia,
                    "modulo_origen": a.modulo_origen,
                    "debe_usd": redondear_usd(debe_a),
                    "haber_usd": redondear_usd(haber_a),
                    "lineas": len(a.lineas),
                }
            )

    return {
        "total_asientos": len(asientos),
        "asientos_cuadrados": len(asientos) - len(descuadrados),
        "asientos_descuadrados": len(descuadrados),
        "total_debe_global_usd": redondear_usd(total_debe_global),
        "total_haber_global_usd": redondear_usd(total_haber_global),
        "diferencia_global_usd": redondear_usd(total_debe_global - total_haber_global),
        "integridad_ok": len(descuadrados) == 0 and total_debe_global == total_haber_global,
        "detalle_descuadrados": descuadrados,
    }


@enrutador.get("/apertura/plantillas/{tipo}")
def descargar_plantilla_apertura(
    tipo: str,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
) -> Response:
    if tipo not in ("saldos_iniciales", "inventario_inicial", "cxc_cxp_iniciales"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tipo de plantilla inválido. Usa: saldos_iniciales, inventario_inicial o cxc_cxp_iniciales.",
        )
    contenido = generar_plantilla_apertura_xlsx(tipo)
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="tekio_apertura_{tipo}.xlsx"'
        },
    )


# =====================================================================
# 6. DIAGNÓSTICO Y RECLASIFICACIÓN CONTABLE DE PARTE DE PAGO (DIRECCIÓN)
# =====================================================================

def _analizar_ventas_parte_pago(bd: Session) -> dict[str, Any]:
    """Inspecciona en solo lectura todas las ventas históricas con Equipo como parte de pago."""
    from app.modelos_contabilidad import AsientoLinea, PlanCuenta
    from app.modelos_finanzas import (
        EstadoVenta,
        InstrumentoFinanciero,
        Pago,
        TipoDocumentoPago,
        Venta,
    )

    pagos_pp = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento), joinedload(Pago.venta))
        .filter(Pago.anulado.is_(False), Pago.venta_id.isnot(None))
        .all()
    )

    por_venta: dict[int, dict[str, Any]] = {}
    for p in pagos_pp:
        inst = p.instrumento
        es_pp = (
            (p.tipo_documento or "").upper() == TipoDocumentoPago.PARTE_DE_PAGO.value
            or (inst is not None and "parte de pago" in (inst.nombre or "").lower())
        )
        if not es_pp or p.venta is None:
            continue
        if p.venta.estado == EstadoVenta.ANULADA.value:
            continue
        rec = por_venta.setdefault(
            p.venta_id,
            {
                "venta_id": p.venta_id,
                "numero_venta": p.venta.numero_venta,
                "fecha": p.venta.fecha.isoformat() if p.venta.fecha else None,
                "monto_parte_pago_usd": Decimal("0.00"),
            },
        )
        rec["monto_parte_pago_usd"] += Decimal(p.usd_nominal or 0).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    # Cargar asientos de VENTAS y RECLASIFICACION_PARTE_PAGO
    cuenta_1101 = bd.query(PlanCuenta).filter(PlanCuenta.codigo == "1.1.01").first()
    cuenta_1104 = bd.query(PlanCuenta).filter(PlanCuenta.codigo == "1.1.04").first()
    id_1101 = cuenta_1101.id if cuenta_1101 else -1
    id_1104 = cuenta_1104.id if cuenta_1104 else -1

    asientos_reclasif = (
        bd.query(AsientoContable)
        .options(joinedload(AsientoContable.lineas))
        .filter(AsientoContable.modulo_origen == "RECLASIFICACION_PARTE_PAGO")
        .all()
    )
    texto_reclasif = " ".join(
        f"{a.referencia} {a.descripcion} " + " ".join(l.descripcion or "" for l in a.lineas)
        for a in asientos_reclasif
    )

    detalle: list[dict[str, Any]] = []
    monto_total = Decimal("0.00")
    monto_pendiente = Decimal("0.00")
    pendientes = 0

    for vid, info in sorted(por_venta.items()):
        monto_v = info["monto_parte_pago_usd"]
        num_v = info["numero_venta"]
        monto_total += monto_v

        asiento_vta = (
            bd.query(AsientoContable)
            .options(joinedload(AsientoContable.lineas))
            .filter(
                AsientoContable.modulo_origen == "VENTAS",
                AsientoContable.entidad_id == vid,
            )
            .first()
        )
        debe_1104 = Decimal("0.00")
        debe_1101 = Decimal("0.00")
        if asiento_vta is not None:
            for l in asiento_vta.lineas:
                if l.cuenta_id == id_1104:
                    debe_1104 += Decimal(l.debe_usd or 0)
                if l.cuenta_id == id_1101:
                    debe_1101 += Decimal(l.debe_usd or 0)

        ya_reclasificada = f"[{num_v}]" in texto_reclasif
        cargo_en_1101_por_error = (
            asiento_vta is not None
            and debe_1104 < monto_v
            and debe_1101 > Decimal("0.00")
        )
        requiere_reclasif = cargo_en_1101_por_error and not ya_reclasificada
        monto_ajustar = (
            min(monto_v - debe_1104, debe_1101).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if requiere_reclasif
            else Decimal("0.00")
        )
        if requiere_reclasif and monto_ajustar > Decimal("0.00"):
            pendientes += 1
            monto_pendiente += monto_ajustar
        else:
            requiere_reclasif = False

        detalle.append(
            {
                "venta_id": vid,
                "numero_venta": num_v,
                "fecha": info["fecha"],
                "monto_parte_pago_usd": redondear_usd(monto_v),
                "debe_1104_asiento_original_usd": redondear_usd(debe_1104),
                "debe_1101_asiento_original_usd": redondear_usd(debe_1101),
                "cargo_en_1101_por_error": cargo_en_1101_por_error,
                "ya_reclasificada": ya_reclasificada,
                "requiere_reclasificacion": requiere_reclasif,
                "monto_a_reclasificar_usd": redondear_usd(monto_ajustar),
            }
        )

    return {
        "total_ventas_parte_pago": len(detalle),
        "monto_total_parte_pago_usd": redondear_usd(monto_total),
        "pendientes_reclasificar": pendientes,
        "monto_pendiente_reclasificar_usd": redondear_usd(monto_pendiente),
        "ya_correctas_o_reclasificadas": len(detalle) - pendientes,
        "detalle": detalle,
    }


@enrutador_contabilidad.get("/contabilidad/diagnostico-parte-pago")
@enrutador.get("/contabilidad/diagnostico-parte-pago")
def diagnostico_parte_pago_contabilidad(
    _usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista en solo lectura ventas históricas con PARTE_DE_PAGO y detecta si cargaron a 1.1.01 en vez de 1.1.04."""
    return _analizar_ventas_parte_pago(bd)


@enrutador_contabilidad.post("/contabilidad/reclasificar-parte-pago")
@enrutador.post("/contabilidad/reclasificar-parte-pago")
def reclasificar_parte_pago_contabilidad(
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Genera un asiento de reclasificación idempotente (Débito 1.1.04 / Crédito 1.1.01) sin alterar ventas históricas."""
    from app.rutas.tasas import obtener_fecha_hoy
    from app.servicios.auditoria_service import registrar_auditoria
    from app.servicios.contabilidad_service import registrar_asiento

    diag = _analizar_ventas_parte_pago(bd)
    pendientes = [d for d in diag["detalle"] if d["requiere_reclasificacion"]]
    if not pendientes:
        return {
            "ok": True,
            "reclasificadas": 0,
            "monto_reclasificado_usd": 0.0,
            "asiento_id": None,
            "ventas_afectadas": [],
            "mensaje": "No existen ventas históricas con Equipo como parte de pago pendientes por reclasificar.",
        }

    fecha_hoy = obtener_fecha_hoy()
    total_recl = Decimal("0.00")
    lineas: list[dict[str, Any]] = []
    ventas_refs: list[str] = []

    for item in pendientes:
        monto_i = Decimal(str(item["monto_a_reclasificar_usd"])).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        num_v = item["numero_venta"]
        total_recl += monto_i
        ventas_refs.append(num_v)
        lineas.append(
            {
                "codigo_cuenta": "1.1.04",
                "debe_usd": monto_i,
                "descripcion": f"Reclasificación equipo parte de pago [{num_v}]",
            }
        )

    lineas.append(
        {
            "codigo_cuenta": "1.1.01",
            "haber_usd": total_recl,
            "descripcion": f"Reclasificación desde Caja y Bancos a Inventario ({', '.join(f'[{v}]' for v in ventas_refs)})",
        }
    )

    asiento = registrar_asiento(
        bd,
        fecha=fecha_hoy,
        referencia=f"RECL-PP-{fecha_hoy.isoformat()}",
        modulo_origen="RECLASIFICACION_PARTE_PAGO",
        entidad_id=None,
        descripcion=f"Reclasificación contable histórica PARTE_DE_PAGO: {', '.join(f'[{v}]' for v in ventas_refs)}",
        lineas=lineas,
        creado_por_id=usuario_actual.id,
    )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="CONTABILIDAD",
        accion="RECLASIFICACION_PARTE_PAGO",
        entidad_id=str(asiento.id),
        detalle_anterior={"pendientes": len(pendientes), "ventas": ventas_refs},
        detalle_nuevo={
            "asiento_id": asiento.id,
            "monto_reclasificado_usd": redondear_usd(total_recl),
            "ventas_afectadas": ventas_refs,
        },
    )
    bd.commit()
    return {
        "ok": True,
        "reclasificadas": len(pendientes),
        "monto_reclasificado_usd": redondear_usd(total_recl),
        "asiento_id": asiento.id,
        "ventas_afectadas": ventas_refs,
        "mensaje": (
            f"Reclasificación completada: {len(pendientes)} venta(s) por "
            f"${redondear_usd(total_recl):,.2f} movidas de 1.1.01 a 1.1.04 (Asiento #{asiento.id})."
        ),
    }
