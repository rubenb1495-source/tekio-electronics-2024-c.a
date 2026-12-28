from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.permisos import Permiso, require_permiso
from app.core.validacion import ModeloEntradaLimpio as BaseModel
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin_finanzas import (
    AuditoriaSistema,
    ConciliacionBancaria,
    DocumentoFiscal,
    GastoOperativo,
    NominaEmpleado,
    NominaPeriodo,
    NominaRecibo,
    ObligacionFiscal,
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
)
from app.modelos_logistica import Compra, Tercero
from app.modelos_operaciones import LiquidacionComision, MovimientoTesoreria
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import generar_correlativo_corto, redondear_usd
from app.seguridad import requerir_roles
from app.servicios.admin_finanzas_export import (
    confirmar_importacion_admin_atomica,
    generar_pdf_auditoria,
    generar_pdf_comprobante_nomina,
    generar_pdf_conciliacion,
    generar_pdf_estado_resultados,
    generar_pdf_libro_fiscal,
    generar_pdf_recibo_nomina,
    generar_plantilla_admin_xlsx,
    generar_xlsx_auditoria,
    generar_xlsx_estado_resultados,
    generar_xlsx_libro_fiscal,
    previsualizar_importacion_admin,
)
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.nomina_calculo import calcular_nomina_quincena
from app.utils.permisos import require_permission


enrutador = APIRouter(prefix="/api/finanzas", tags=["Administración, Contabilidad, Fiscal, Nómina y Auditoría"])


# =====================================================================
# ESQUEMAS PYDANTIC
# =====================================================================

class GastoCrearEntrada(BaseModel):
    fecha: date | None = None
    categoria: str = Field(min_length=2, max_length=40)
    sucursal_id: int | None = None
    proveedor: str = Field(default="", max_length=160)
    factura_comprobante: str = Field(default="", max_length=100)
    referencia_pago: str | None = Field(default=None, max_length=120)
    subcategoria_servicio: str | None = Field(default=None, max_length=120)
    descripcion: str = Field(default="", max_length=500)
    moneda: str = Field(default="USD", pattern="^(USD|USDT|BS)$")
    monto_origen: Decimal = Field(gt=0)
    tipo_tasa_referencia: str | None = Field(default=None, pattern="^(BCV_USD|BCV_EUR|USDT|MANUAL)$")
    tasa_referencia_aplicada: Decimal | None = Field(default=None, gt=0)
    instrumento_id: int


class AdelantoPersonalCrearEntrada(BaseModel):
    fecha: date | None = None
    empleado_usuario_id: int | None = None
    empleado_nombre: str = Field(default="", max_length=160)
    sucursal_id: int | None = None
    instrumento_id: int
    moneda_entrega: str = Field(default="USD", pattern="^(USD|USDT|BS)$")
    monto_origen: Decimal = Field(gt=0)
    tipo_tasa: str | None = Field(default=None, pattern="^(USDT|BCV_USD|BCV_EUR|MANUAL)$")
    tasa_aplicada: Decimal | None = Field(default=None, gt=0)
    referencia_pago: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=500)


class DocumentoFiscalCrearEntrada(BaseModel):
    tipo_libro: str = Field(pattern="^(COMPRA|VENTA)$")
    fecha: date | None = None
    numero_factura: str = Field(min_length=1, max_length=80)
    numero_control: str = Field(default="", max_length=80)
    rif_tercero: str = Field(min_length=3, max_length=40)
    nombre_tercero: str = Field(min_length=2, max_length=180)
    base_imponible: Decimal = Field(default=Decimal("0"), ge=0)
    monto_exento: Decimal = Field(default=Decimal("0"), ge=0)
    iva_pct: Decimal = Field(default=Decimal("16.00"), ge=0, le=100)
    igtf_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    retencion_iva_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    comprobante_ret_iva: str = Field(default="", max_length=80)
    retencion_islr_monto: Decimal = Field(default=Decimal("0.00"), ge=0)
    comprobante_ret_islr: str = Field(default="", max_length=80)
    moneda: str = Field(default="BS", pattern="^(USD|USDT|BS)$")
    notas: str = Field(default="", max_length=500)


class ObligacionFiscalCrearEntrada(BaseModel):
    tipo: str = Field(min_length=2, max_length=40)
    periodo: str = Field(min_length=2, max_length=40)
    descripcion: str = Field(default="", max_length=255)
    fecha_vencimiento: date
    monto_estimado_usd: Decimal = Field(default=Decimal("0"), ge=0)
    notas: str = Field(default="", max_length=500)


class ObligacionEstadoEntrada(BaseModel):
    estado: str = Field(pattern="^(PENDIENTE|DECLARADO|PAGADO)$")
    referencia_pago: str = Field(default="", max_length=100)


CATEGORIAS_LABORALES_NOMINA: tuple[str, ...] = (
    "ASESOR",
    "LIDER_ENCARGADO",
    "ADMINISTRADORA",
    "ACCIONISTA",
    "CHOFER_MENSAJERO",
)

CATEGORIAS_GASTOS_DETALLADAS: list[dict[str, str]] = [
    {"codigo": "ALQUILER_TIENDA", "nombre": "Alquiler de Tienda", "tipo": "FIJO"},
    {"codigo": "ALQUILER_ALMACEN", "nombre": "Alquiler de Almacén", "tipo": "FIJO"},
    {"codigo": "CONDOMINIO", "nombre": "Condominio", "tipo": "FIJO"},
    {"codigo": "COMISIONES_BANCARIAS", "nombre": "Comisiones Bancarias", "tipo": "VARIABLE"},
    {"codigo": "SERVICIOS", "nombre": "Servicios (Luz, Internet, Agua)", "tipo": "FIJO"},
    {"codigo": "NOMINA", "nombre": "Nómina", "tipo": "FIJO"},
    {"codigo": "PUBLICIDAD", "nombre": "Publicidad y Marketing", "tipo": "VARIABLE"},
    {"codigo": "MANTENIMIENTO", "nombre": "Mantenimiento", "tipo": "VARIABLE"},
    {"codigo": "IMPUESTOS", "nombre": "Impuestos y Tasas", "tipo": "FIJO"},
    {"codigo": "LOGISTICA_ENVIOS", "nombre": "Logística / Envíos", "tipo": "VARIABLE"},
    {"codigo": "OTROS", "nombre": "Otros Gastos", "tipo": "VARIABLE"},
]


class NominaEmpleadoEntrada(BaseModel):
    usuario_id: int
    cedula: str = Field(default="", max_length=40)
    cargo: str = Field(default="", max_length=100)
    categoria_laboral: str = Field(
        default="ASESOR",
        pattern="^(ASESOR|LIDER_ENCARGADO|ADMINISTRADORA|ACCIONISTA|CHOFER_MENSAJERO)$",
    )
    sucursal_id: int | None = None
    fecha_ingreso: date | None = None
    fecha_egreso: date | None = None
    horas_jornada_diaria: Decimal = Field(default=Decimal("8.00"), gt=0, le=24)
    salario_base_usd: Decimal = Field(default=Decimal("0"), ge=0)
    sueldo_base_usd: Decimal | None = Field(default=None, ge=0)
    bono_cestaticket_usd: Decimal = Field(default=Decimal("0"), ge=0)
    esquema_comision: str = Field(default="", max_length=120)
    porcentaje_comision: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    comision_pasillo_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    comision_leads_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    datos_bancarios: str = Field(default="", max_length=255)
    notas_laborales: str = Field(default="", max_length=1000)


class NuevoIngresoPersonalEntrada(BaseModel):
    usuario_id: int | None = None
    nombre: str = Field(min_length=2, max_length=150)
    cedula: str = Field(default="", max_length=40)
    telefono: str = Field(default="", max_length=40)
    rol: str = Field(default="ASESORA", max_length=30)
    modalidad: str = Field(default="PRESENCIAL", pattern="^(PRESENCIAL|ONLINE)$")
    sucursal_id: int | None = None
    tiene_acceso: bool = False
    username: str = Field(default="", max_length=80)
    correo: str = Field(default="", max_length=180)
    clave: str = Field(default="", max_length=128)
    cargo: str = Field(default="", max_length=100)
    categoria_laboral: str = Field(
        default="ASESOR",
        pattern="^(ASESOR|LIDER_ENCARGADO|ADMINISTRADORA|ACCIONISTA|CHOFER_MENSAJERO)$",
    )
    fecha_ingreso: date | None = None
    fecha_egreso: date | None = None
    horas_jornada_diaria: Decimal = Field(default=Decimal("8.00"), gt=0, le=24)
    salario_base_usd: Decimal = Field(default=Decimal("0"), ge=0)
    sueldo_base_usd: Decimal | None = Field(default=None, ge=0)
    bono_cestaticket_usd: Decimal = Field(default=Decimal("0"), ge=0)
    esquema_comision: str = Field(default="", max_length=120)
    porcentaje_comision: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    comision_pasillo_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    comision_leads_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    datos_bancarios: str = Field(default="", max_length=255)
    notas_laborales: str = Field(default="", max_length=1000)


class NominaReciboAjusteEntrada(BaseModel):
    empleado_id: int
    otros_ingresos_usd: Decimal = Field(default=Decimal("0"), ge=0)
    adelantos_usd: Decimal = Field(default=Decimal("0"), ge=0)
    deduccion_ivss_usd: Decimal = Field(default=Decimal("0"), ge=0)
    deduccion_faov_usd: Decimal = Field(default=Decimal("0"), ge=0)
    deduccion_rpe_usd: Decimal = Field(default=Decimal("0"), ge=0)
    otras_deducciones_usd: Decimal = Field(default=Decimal("0"), ge=0)
    notas: str = Field(default="", max_length=300)


class NominaPeriodoCrearEntrada(BaseModel):
    tipo_periodo: str = Field(default="QUINCENAL", pattern="^(QUINCENAL|MENSUAL)$")
    fecha_inicio: date
    fecha_fin: date
    porcentaje_ivss: Decimal = Field(default=Decimal("4.00"), ge=0, le=50)
    porcentaje_faov: Decimal = Field(default=Decimal("1.00"), ge=0, le=50)
    porcentaje_rpe: Decimal = Field(default=Decimal("0.50"), ge=0, le=50)
    ajustes: list[NominaReciboAjusteEntrada] = Field(default_factory=list)
    notas: str = Field(default="", max_length=500)


class NominaAprobarPagarEntrada(BaseModel):
    instrumento_id: int
    referencia_pago: str = Field(default="", max_length=120)
    notas: str = Field(default="", max_length=500)


class ConciliacionManualEntrada(BaseModel):
    pago_id: int | None = None
    tesoreria_id: int | None = None
    estado: str = Field(default="CONCILIADO", pattern="^(CONCILIADO|PENDIENTE_SISTEMA|EN_TRANSITO)$")


def _tasa_bcv_usdt(bd: Session, fecha_ref: date) -> tuple[Decimal, Decimal]:
    tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha <= fecha_ref).order_by(TasaDiaria.fecha.desc()).first()
    if tasa is None:
        return Decimal("0"), Decimal("0")
    return tasa.tasa_bcv, tasa.tasa_usdt


def _tasas_3_dia(bd: Session, fecha_ref: date) -> tuple[Decimal, Decimal, Decimal]:
    tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha <= fecha_ref).order_by(TasaDiaria.fecha.desc()).first()
    if tasa is None:
        return Decimal("0"), Decimal("0"), Decimal("0")
    bcv_usd = Decimal(str(tasa.tasa_bcv or 0))
    bcv_eur = Decimal(str(tasa.tasa_bcv_eur or 0)) if tasa.tasa_bcv_eur else bcv_usd
    usdt = Decimal(str(tasa.tasa_usdt or 0))
    return bcv_usd, bcv_eur, usdt


# =====================================================================
# 1. CONTABILIDAD: GASTOS OPERATIVOS Y ESTADO DE RESULTADOS (P&L)
# =====================================================================

@enrutador.get("/gastos/categorias")
def listar_categorias_gastos(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
) -> list[dict[str, str]]:
    return CATEGORIAS_GASTOS_DETALLADAS


@enrutador.get("/gastos")
def listar_gastos_operativos(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    categoria: str | None = Query(default=None),
    subcategoria_servicio: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gastos")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = (
        bd.query(GastoOperativo)
        .options(
            joinedload(GastoOperativo.sucursal),
            joinedload(GastoOperativo.instrumento),
            joinedload(GastoOperativo.usuario),
        )
        .order_by(GastoOperativo.fecha.desc(), GastoOperativo.id.desc())
    )
    if fecha_inicio:
        q = q.filter(GastoOperativo.fecha >= fecha_inicio)
    if fecha_fin:
        q = q.filter(GastoOperativo.fecha <= fecha_fin)
    if categoria:
        q = q.filter(GastoOperativo.categoria == categoria.upper())
    if subcategoria_servicio:
        q = q.filter(GastoOperativo.subcategoria_servicio == subcategoria_servicio.strip())
    if sucursal_id is not None:
        q = q.filter(GastoOperativo.sucursal_id == sucursal_id)
    return [
        {
            "id": g.id,
            "codigo": g.codigo,
            "fecha": g.fecha.isoformat(),
            "categoria": g.categoria,
            "subcategoria_servicio": g.subcategoria_servicio or "",
            "sucursal_id": g.sucursal_id,
            "sucursal": g.sucursal.nombre if g.sucursal else "General",
            "proveedor": g.proveedor,
            "factura_comprobante": g.factura_comprobante,
            "referencia_pago": g.referencia_pago or "",
            "descripcion": g.descripcion,
            "moneda": g.moneda,
            "monto_origen": redondear_usd(g.monto_origen),
            "tasa_bcv": float(g.tasa_bcv),
            "tipo_tasa_referencia": g.tipo_tasa_referencia or ("BCV_USD" if g.moneda == "BS" else "USD"),
            "tasa_referencia_aplicada": float(g.tasa_referencia_aplicada) if g.tasa_referencia_aplicada is not None else float(g.tasa_bcv or 0),
            "tasa_usdt_dia": float(g.tasa_usdt_dia) if g.tasa_usdt_dia is not None else None,
            "equivalente_usdt": redondear_usd(g.equivalente_usdt) if g.equivalente_usdt is not None else redondear_usd(g.monto_usd),
            "tiene_comprobante": bool(g.comprobante_imagen_b64),
            "comprobante_mime": g.comprobante_mime or None,
            "monto_usd": redondear_usd(g.monto_usd),
            "instrumento_id": g.instrumento_id,
            "instrumento": g.instrumento.nombre if g.instrumento else "",
            "pago_egreso_id": g.pago_egreso_id,
            "usuario": g.usuario.nombre if g.usuario else "",
        }
        for g in q.limit(300).all()
    ]


@enrutador.post("/gastos", status_code=status.HTTP_201_CREATED)
def crear_gasto_operativo(
    datos: GastoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gastos")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_id).first()
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento/banco no encontrado.")
    from app.utils.tesoreria import validar_instrumento_liquido
    validar_instrumento_liquido(inst, "el pago de gastos operativos")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa_reg = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_op)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    tasa_bcv = Decimal(str(tasa_reg.tasa_bcv)) if tasa_reg else Decimal("0")
    tasa_bcv_eur = (
        Decimal(str(tasa_reg.tasa_bcv_eur))
        if tasa_reg and tasa_reg.tasa_bcv_eur is not None
        else Decimal("0")
    )
    tasa_usdt = Decimal(str(tasa_reg.tasa_usdt)) if tasa_reg else Decimal("0")

    tipo_tasa_ref: str | None = None
    tasa_ref_aplicada: Decimal | None = None
    if datos.moneda == "BS":
        tipo_tasa_ref = (datos.tipo_tasa_referencia or "BCV_USD").upper()
        if datos.tasa_referencia_aplicada is not None and datos.tasa_referencia_aplicada > 0:
            tasa_ref_aplicada = Decimal(str(datos.tasa_referencia_aplicada))
        elif tipo_tasa_ref == "BCV_EUR":
            tasa_ref_aplicada = tasa_bcv_eur
        elif tipo_tasa_ref == "USDT":
            tasa_ref_aplicada = tasa_usdt
        else:
            tasa_ref_aplicada = tasa_bcv
        if tasa_ref_aplicada <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No hay tasa {tipo_tasa_ref} registrada para convertir el gasto en Bs.",
            )
        monto_usd = (datos.monto_origen / tasa_ref_aplicada).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        usd_real = (
            (datos.monto_origen / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_usdt > 0
            else monto_usd
        )
    else:
        monto_usd = datos.monto_origen.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        usd_real = monto_usd
        tipo_tasa_ref = datos.moneda
        tasa_ref_aplicada = Decimal("1.0000")

    codigo = generar_correlativo_corto(bd, GastoOperativo, GastoOperativo.codigo, "GAS")
    ref_pago = (datos.referencia_pago or "").strip() or None
    subcat_serv = (datos.subcategoria_servicio or "").strip() or None
    cat_norm = datos.categoria.strip().upper()
    etiqueta_cat = f"{cat_norm} ({subcat_serv})" if subcat_serv else cat_norm

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.GASTO_OPERATIVO.value,
        monto_moneda_origen=datos.monto_origen,
        moneda=datos.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_usdt,
        usd_nominal=monto_usd,
        usd_real=usd_real,
        tipo_tasa_referencia=tipo_tasa_ref,
        tasa_referencia_aplicada=tasa_ref_aplicada,
        equivalente_usdt=usd_real,
        referencia=ref_pago or datos.factura_comprobante.strip() or codigo,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=f"{codigo} · {etiqueta_cat} · {datos.descripcion.strip()}".strip(" ·"),
    )
    bd.add(pago)
    bd.flush()

    gasto = GastoOperativo(
        codigo=codigo,
        fecha=fecha_op,
        categoria=cat_norm,
        sucursal_id=datos.sucursal_id,
        proveedor=datos.proveedor.strip(),
        factura_comprobante=datos.factura_comprobante.strip(),
        referencia_pago=ref_pago,
        subcategoria_servicio=subcat_serv,
        descripcion=datos.descripcion.strip(),
        moneda=datos.moneda,
        monto_origen=datos.monto_origen,
        tasa_bcv=tasa_bcv,
        tipo_tasa_referencia=tipo_tasa_ref,
        tasa_referencia_aplicada=tasa_ref_aplicada,
        tasa_usdt_dia=tasa_usdt if tasa_usdt > 0 else None,
        equivalente_usdt=usd_real,
        monto_usd=monto_usd,
        instrumento_id=inst.id,
        pago_egreso_id=pago.id,
        usuario_id=usuario_actual.id,
    )
    bd.add(gasto)
    registrar_auditoria(
        bd,
        usuario_actual,
        "CONTABILIDAD",
        "REGISTRAR_GASTO",
        codigo,
        {},
        {
            "categoria": gasto.categoria,
            "subcategoria_servicio": subcat_serv or "",
            "referencia_pago": ref_pago or "",
            "monto_usd": float(monto_usd),
            "equivalente_usdt": float(usd_real),
            "tipo_tasa_referencia": tipo_tasa_ref or "",
            "instrumento": inst.nombre,
        },
    )
    if monto_usd > Decimal("0.00"):
        from app.servicios.contabilidad_service import registrar_asiento

        lineas_gasto = [
            {"codigo_cuenta": "6.2.01", "debe_usd": monto_usd, "descripcion": f"Gasto {etiqueta_cat}"},
            {"codigo_cuenta": "1.1.01", "haber_usd": usd_real, "descripcion": f"Egreso real USDT desde {inst.nombre}"},
        ]
        diff_camb = (monto_usd - usd_real).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if diff_camb > Decimal("0.00"):
            lineas_gasto.append(
                {"codigo_cuenta": "4.2.01", "haber_usd": diff_camb, "descripcion": f"Ganancia diferencial cambiario {codigo} ({tipo_tasa_ref} vs USDT)"}
            )
        elif diff_camb < Decimal("0.00"):
            lineas_gasto.append(
                {"codigo_cuenta": "6.3.02", "debe_usd": abs(diff_camb), "descripcion": f"Pérdida diferencial cambiario {codigo} ({tipo_tasa_ref} vs USDT)"}
            )

        registrar_asiento(
            bd,
            fecha=fecha_op,
            referencia=ref_pago or codigo,
            modulo_origen="GASTOS",
            entidad_id=gasto.id,
            descripcion=f"Gasto operativo {codigo} · {etiqueta_cat}",
            lineas=lineas_gasto,
            creado_por_id=usuario_actual.id,
        )
    bd.commit()
    return {
        "id": gasto.id,
        "codigo": gasto.codigo,
        "fecha": gasto.fecha.isoformat(),
        "categoria": gasto.categoria,
        "subcategoria_servicio": gasto.subcategoria_servicio or "",
        "referencia_pago": gasto.referencia_pago or "",
        "tipo_tasa_referencia": tipo_tasa_ref or "",
        "tasa_referencia_aplicada": float(tasa_ref_aplicada or 0),
        "tasa_usdt_dia": float(tasa_usdt or 0),
        "equivalente_usdt": redondear_usd(usd_real),
        "monto_usd": redondear_usd(gasto.monto_usd),
        "tiene_comprobante": False,
        "pago_egreso_id": pago.id,
    }


@enrutador.get("/nomina/adelantos")
def listar_adelantos_personal(
    _usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    cxcs = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente), joinedload(CuentaPorCobrar.sucursal))
        .filter(
            CuentaPorCobrar.tipo == "CLIENTE",
            CuentaPorCobrar.observaciones.ilike("%ADELANTO%") | CuentaPorCobrar.observaciones.ilike("%PRÉSTAMO EMPLEADO%") | CuentaPorCobrar.observaciones.ilike("%PRESTAMO EMPLEADO%"),
        )
        .order_by(CuentaPorCobrar.id.desc())
        .limit(200)
        .all()
    )
    return [
        {
            "id": c.id,
            "fecha": c.fecha_venta_original.isoformat() if c.fecha_venta_original else "",
            "empleado": c.cliente.nombre if c.cliente else "Colaborador",
            "sucursal": c.sucursal.nombre if c.sucursal else "General",
            "moneda_entrega": c.moneda_entrega or "USD",
            "monto_bs": float(c.monto_bs) if c.monto_bs is not None else None,
            "tipo_tasa": c.tipo_tasa or "USD",
            "tasa_aplicada": float(c.tasa_aplicada) if c.tasa_aplicada is not None else None,
            "monto_usd": redondear_usd(c.monto_original_usd),
            "saldo_pendiente_usd": redondear_usd(c.saldo_pendiente_usd),
            "estado": c.estado,
            "observaciones": c.observaciones or "",
            "tiene_comprobante": bool(c.comprobante_imagen_b64),
            "comprobante_mime": c.comprobante_mime or None,
        }
        for c in cxcs
    ]


@enrutador.post("/nomina/adelantos", status_code=status.HTTP_201_CREATED)
def crear_adelanto_personal(
    datos: AdelantoPersonalCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra un adelanto de sueldo en BS (por defecto a tasa USDT del día) o USD, congelando monto_usd para nómina."""
    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_id).first()
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento financiero no encontrado.")
    from app.utils.tesoreria import validar_instrumento_liquido
    validar_instrumento_liquido(inst, "el pago de adelanto de personal")

    nombre_emp = datos.empleado_nombre.strip()
    if datos.empleado_usuario_id is not None:
        u_emp = bd.query(Usuario).filter(Usuario.id == datos.empleado_usuario_id).first()
        if u_emp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empleado no encontrado.")
        nombre_emp = u_emp.nombre
    if not nombre_emp:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Debe indicar el empleado beneficiario del adelanto.")

    tercero = bd.query(Tercero).filter(func.lower(Tercero.nombre) == nombre_emp.lower()).first()
    if tercero is None:
        tercero = Tercero(nombre=nombre_emp, tipo="CLIENTE", rif_cedula="")
        bd.add(tercero)
        bd.flush()

    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa_reg = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_op)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    tasa_bcv = Decimal(str(tasa_reg.tasa_bcv)) if tasa_reg else Decimal("0")
    tasa_bcv_eur = Decimal(str(tasa_reg.tasa_bcv_eur)) if tasa_reg and tasa_reg.tasa_bcv_eur else Decimal("0")
    tasa_usdt = Decimal(str(tasa_reg.tasa_usdt)) if tasa_reg else Decimal("0")

    mon = datos.moneda_entrega.upper()
    if mon == "BS":
        tipo_tasa = (datos.tipo_tasa or "USDT").upper()
        if datos.tasa_aplicada is not None and datos.tasa_aplicada > 0:
            tasa_ap = Decimal(str(datos.tasa_aplicada))
        elif tipo_tasa == "BCV_USD":
            tasa_ap = tasa_bcv
        elif tipo_tasa == "BCV_EUR":
            tasa_ap = tasa_bcv_eur
        else:
            tasa_ap = tasa_usdt
        if tasa_ap <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No hay tasa {tipo_tasa} disponible para calcular el adelanto en Bs.",
            )
        monto_bs = datos.monto_origen.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        monto_usd = (monto_bs / tasa_ap).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        eq_usdt = (monto_bs / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tasa_usdt > 0 else monto_usd
        ref_tasa_txt = f"Bs {float(monto_bs):,.2f} @ {tipo_tasa} {float(tasa_ap):,.4f}"
    else:
        tipo_tasa = mon
        tasa_ap = Decimal("1.0000")
        monto_bs = None
        monto_usd = datos.monto_origen.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        eq_usdt = monto_usd
        ref_tasa_txt = f"${float(monto_usd):,.2f} {mon}"

    obs_completa = f"[ADELANTO SUELDO] {nombre_emp} · {ref_tasa_txt}"
    if datos.observaciones.strip():
        obs_completa += f" · {datos.observaciones.strip()}"

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.GASTO_OPERATIVO.value,
        monto_moneda_origen=datos.monto_origen.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        moneda=mon,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_usdt,
        usd_nominal=monto_usd,
        usd_real=eq_usdt,
        tipo_tasa_referencia=tipo_tasa,
        tasa_referencia_aplicada=tasa_ap,
        equivalente_usdt=eq_usdt,
        referencia=datos.referencia_pago.strip() or f"ADEL-{fecha_op.strftime('%Y%m%d')}",
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=obs_completa,
    )
    bd.add(pago)
    bd.flush()

    cxc = CuentaPorCobrar(
        venta_id=None,
        sucursal_id=datos.sucursal_id,
        tipo="CLIENTE",
        cliente_id=tercero.id,
        nro_nota_anterior=f"ADEL-{pago.id}",
        fecha_venta_original=fecha_op,
        monto_original_usd=monto_usd,
        saldo_pendiente_usd=monto_usd,
        observaciones=obs_completa,
        estado="PENDIENTE",
        moneda_entrega=mon,
        monto_bs=monto_bs,
        tipo_tasa=tipo_tasa,
        tasa_aplicada=tasa_ap,
    )
    bd.add(cxc)
    bd.flush()

    from app.servicios.contabilidad_service import registrar_asiento
    lineas_ad = [
        {"codigo_cuenta": "1.1.02", "debe_usd": monto_usd, "descripcion": f"Adelanto sueldo {nombre_emp} ({ref_tasa_txt})"},
        {"codigo_cuenta": "1.1.01", "haber_usd": eq_usdt, "descripcion": f"Egreso adelanto desde {inst.nombre}"},
    ]
    diff_ad = (monto_usd - eq_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if diff_ad > Decimal("0.00"):
        lineas_ad.append({"codigo_cuenta": "4.2.01", "haber_usd": diff_ad, "descripcion": f"Ganancia diferencial cambiario adelanto #{cxc.id}"})
    elif diff_ad < Decimal("0.00"):
        lineas_ad.append({"codigo_cuenta": "6.3.02", "debe_usd": abs(diff_ad), "descripcion": f"Pérdida diferencial cambiario adelanto #{cxc.id}"})

    registrar_asiento(
        bd,
        fecha=fecha_op,
        referencia=pago.referencia,
        modulo_origen="NOMINA_ADELANTO",
        entidad_id=cxc.id,
        descripcion=f"Adelanto de sueldo {nombre_emp} · {ref_tasa_txt}",
        lineas=lineas_ad,
        creado_por_id=usuario_actual.id,
    )
    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "REGISTRAR_ADELANTO",
        f"ADEL-{cxc.id}",
        {},
        {"empleado": nombre_emp, "moneda": mon, "monto_usd": float(monto_usd), "equivalente_usdt": float(eq_usdt)},
    )
    bd.commit()
    return {
        "id": cxc.id,
        "pago_id": pago.id,
        "empleado": nombre_emp,
        "moneda_entrega": mon,
        "monto_bs": float(monto_bs) if monto_bs is not None else None,
        "tipo_tasa": tipo_tasa,
        "tasa_aplicada": float(tasa_ap),
        "monto_usd": redondear_usd(monto_usd),
        "equivalente_usdt": redondear_usd(eq_usdt),
        "tiene_comprobante": False,
    }


def _calcular_pyl(
    bd: Session,
    *,
    fecha_inicio: date,
    fecha_fin: date,
    sucursal_id: int | None = None,
) -> dict[str, Any]:
    suc_nom = "Todas las sucursales"
    if sucursal_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if suc:
            suc_nom = suc.nombre

    q_v = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles))
        .filter(
            Venta.fecha >= fecha_inicio,
            Venta.fecha <= fecha_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
    )
    if sucursal_id is not None:
        q_v = q_v.filter(Venta.sucursal_id == sucursal_id)
    ventas = q_v.all()

    ingresos_ventas = sum((v.total_promo_usd for v in ventas), Decimal("0"))
    costo_mercancia = sum(
        (sum((d.costo_total_snapshot_usd for d in v.detalles), Decimal("0")) for v in ventas),
        Decimal("0"),
    )
    utilidad_bruta = ingresos_ventas - costo_mercancia

    q_g = bd.query(GastoOperativo).filter(
        GastoOperativo.fecha >= fecha_inicio,
        GastoOperativo.fecha <= fecha_fin,
    )
    if sucursal_id is not None:
        q_g = q_g.filter(
            (GastoOperativo.sucursal_id == sucursal_id) | (GastoOperativo.sucursal_id.is_(None))
        )
    gastos = q_g.all()
    gastos_total = sum((g.monto_usd for g in gastos), Decimal("0"))
    por_cat: dict[str, dict[str, Any]] = {}
    for g in gastos:
        if g.categoria not in por_cat:
            por_cat[g.categoria] = {"categoria": g.categoria, "cantidad": 0, "total_usd": Decimal("0")}
        por_cat[g.categoria]["cantidad"] += 1
        por_cat[g.categoria]["total_usd"] += g.monto_usd

    liqs = (
        bd.query(LiquidacionComision)
        .filter(
            LiquidacionComision.fecha_pago >= fecha_inicio,
            LiquidacionComision.fecha_pago <= fecha_fin,
            LiquidacionComision.estado != "ANULADA",
        )
        .all()
    )
    comisiones_liq = sum((l.monto_total_usd for l in liqs), Decimal("0"))

    nominas = (
        bd.query(NominaPeriodo)
        .filter(
            NominaPeriodo.estado == "PAGADA",
            NominaPeriodo.fecha_pago >= fecha_inicio,
            NominaPeriodo.fecha_pago <= fecha_fin,
        )
        .all()
    )
    nomina_pagada = sum((n.total_neto_usd for n in nominas), Decimal("0"))

    movs_tes = (
        bd.query(MovimientoTesoreria)
        .filter(
            MovimientoTesoreria.fecha >= fecha_inicio,
            MovimientoTesoreria.fecha <= fecha_fin,
            MovimientoTesoreria.tipo == "CAMBIO_DIVISA",
        )
        .all()
    )
    dif_cambiario = sum((m.diferencia_usd for m in movs_tes), Decimal("0"))

    utilidad_neta = utilidad_bruta - gastos_total - comisiones_liq - nomina_pagada + dif_cambiario

    return {
        "fecha_inicio": fecha_inicio.isoformat(),
        "fecha_fin": fecha_fin.isoformat(),
        "sucursal_id": sucursal_id,
        "sucursal": suc_nom,
        "cantidad_ventas": len(ventas),
        "ingresos_ventas_usd": redondear_usd(ingresos_ventas),
        "costo_mercancia_usd": redondear_usd(costo_mercancia),
        "utilidad_bruta_usd": redondear_usd(utilidad_bruta),
        "gastos_operativos_usd": redondear_usd(gastos_total),
        "comisiones_liquidadas_usd": redondear_usd(comisiones_liq),
        "nomina_pagada_usd": redondear_usd(nomina_pagada),
        "diferencial_cambiario_usd": redondear_usd(dif_cambiario),
        "utilidad_neta_usd": redondear_usd(utilidad_neta),
        "gastos_por_categoria": [
            {
                "categoria": c["categoria"],
                "cantidad": c["cantidad"],
                "total_usd": redondear_usd(c["total_usd"]),
            }
            for c in sorted(por_cat.values(), key=lambda x: x["total_usd"], reverse=True)
        ],
    }


@enrutador.get("/estado-resultados")
def obtener_estado_resultados(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or date(hoy.year, hoy.month, 1)
    f_fin = fecha_fin or hoy
    return _calcular_pyl(bd, fecha_inicio=f_ini, fecha_fin=f_fin, sucursal_id=sucursal_id)


@enrutador.get("/estado-resultados/pdf")
def descargar_pdf_estado_resultados(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    hoy = obtener_fecha_hoy()
    pyl = _calcular_pyl(bd, fecha_inicio=fecha_inicio or date(hoy.year, hoy.month, 1), fecha_fin=fecha_fin or hoy, sucursal_id=sucursal_id)
    return Response(
        content=generar_pdf_estado_resultados(pyl),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Estado_Resultados_{pyl["fecha_inicio"]}_{pyl["fecha_fin"]}.pdf"'},
    )


@enrutador.get("/estado-resultados/xlsx")
def descargar_xlsx_estado_resultados(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    hoy = obtener_fecha_hoy()
    pyl = _calcular_pyl(bd, fecha_inicio=fecha_inicio or date(hoy.year, hoy.month, 1), fecha_fin=fecha_fin or hoy, sucursal_id=sucursal_id)
    return Response(
        content=generar_xlsx_estado_resultados(pyl),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Estado_Resultados_{pyl["fecha_inicio"]}_{pyl["fecha_fin"]}.xlsx"'},
    )


@enrutador.get("/estado-resultados/resumen-ejecutivo")
def obtener_resumen_ejecutivo_pl(
    mes: str | None = Query(default=None, description="Formato YYYY-MM"),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    if mes and mes.strip():
        try:
            anio_str, mes_str = mes.strip().split("-")
            anio_obj = int(anio_str)
            mes_obj = int(mes_str)
            if not (1 <= mes_obj <= 12):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El parámetro 'mes' debe tener formato YYYY-MM.",
            ) from exc
    else:
        anio_obj, mes_obj = hoy.year, hoy.month

    ultimo_dia = calendar.monthrange(anio_obj, mes_obj)[1]
    f_ini = date(anio_obj, mes_obj, 1)
    f_fin = date(anio_obj, mes_obj, ultimo_dia)

    # Mes anterior para comparativo automático
    if mes_obj == 1:
        anio_ant, mes_ant = anio_obj - 1, 12
    else:
        anio_ant, mes_ant = anio_obj, mes_obj - 1
    f_ini_ant = date(anio_ant, mes_ant, 1)
    f_fin_ant = date(anio_ant, mes_ant, calendar.monthrange(anio_ant, mes_ant)[1])

    pyl_actual = _calcular_pyl(bd, fecha_inicio=f_ini, fecha_fin=f_fin, sucursal_id=sucursal_id)
    pyl_ant = _calcular_pyl(bd, fecha_inicio=f_ini_ant, fecha_fin=f_fin_ant, sucursal_id=sucursal_id)

    ing = Decimal(str(pyl_actual["ingresos_ventas_usd"]))
    ub = Decimal(str(pyl_actual["utilidad_bruta_usd"]))
    un = Decimal(str(pyl_actual["utilidad_neta_usd"]))
    un_ant = Decimal(str(pyl_ant["utilidad_neta_usd"]))

    margen_bruto_pct = float(((ub / ing) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if ing > 0 else 0.0
    margen_neto_pct = float(((un / ing) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if ing > 0 else 0.0
    if un_ant != 0:
        variacion_neta_pct = float(
            (((un - un_ant) / abs(un_ant)) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        )
    else:
        variacion_neta_pct = 100.0 if un > 0 else (-100.0 if un < 0 else 0.0)

    # Desglose rápido por sucursal (excluyendo ANULADA y DEVUELTA)
    q_v_suc = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles), joinedload(Venta.sucursal))
        .filter(
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
    )
    if sucursal_id is not None:
        q_v_suc = q_v_suc.filter(Venta.sucursal_id == sucursal_id)
    por_suc: dict[str, dict[str, Any]] = {}
    for v in q_v_suc.all():
        s_nom = v.sucursal.nombre if v.sucursal else "Sin sucursal"
        if s_nom not in por_suc:
            por_suc[s_nom] = {"sucursal": s_nom, "cantidad_ventas": 0, "ventas_usd": Decimal("0"), "contribucion_usd": Decimal("0")}
        costo_v = sum((d.costo_total_snapshot_usd for d in v.detalles), Decimal("0"))
        por_suc[s_nom]["cantidad_ventas"] += 1
        por_suc[s_nom]["ventas_usd"] += v.total_promo_usd
        por_suc[s_nom]["contribucion_usd"] += (v.total_promo_usd - costo_v)

    desglose_sucursales = [
        {
            "sucursal": d["sucursal"],
            "cantidad_ventas": d["cantidad_ventas"],
            "ventas_usd": redondear_usd(d["ventas_usd"]),
            "contribucion_usd": redondear_usd(d["contribucion_usd"]),
        }
        for d in sorted(por_suc.values(), key=lambda x: x["ventas_usd"], reverse=True)
    ]

    # Salud de caja al cierre: liquidez consolidada USD, CxC (clientes + Cashea) y CxP
    tasa_bcv, tasa_usdt = _tasa_bcv_usdt(bd, hoy)
    tasa_conv = tasa_usdt if tasa_usdt > 0 else tasa_bcv
    insts = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True)).all()
    pagos_ok = bd.query(Pago).filter(Pago.anulado.is_(False)).all()
    saldos_inst: dict[int, Decimal] = {}
    for p in pagos_ok:
        sig = Decimal("-1") if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value else Decimal("1")
        saldos_inst[p.instrumento_id] = saldos_inst.get(p.instrumento_id, Decimal("0")) + (sig * p.monto_moneda_origen)
    liquidez_usd = Decimal("0")
    for inst in insts:
        s_orig = saldos_inst.get(inst.id, Decimal("0"))
        if inst.moneda == MonedaInstrumento.BS.value:
            liquidez_usd += (s_orig / tasa_conv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tasa_conv > 0 else Decimal("0")
        else:
            liquidez_usd += s_orig.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    cxcs = (
        bd.query(CuentaPorCobrar)
        .filter(
            CuentaPorCobrar.estado == EstadoCuentaPorCobrar.PENDIENTE.value,
            CuentaPorCobrar.saldo_pendiente_usd > Decimal("0"),
        )
        .all()
    )
    cxc_clientes = sum((c.saldo_pendiente_usd for c in cxcs if c.tipo != TipoCuentaPorCobrar.CASHEA.value), Decimal("0"))
    cxc_cashea = sum((c.saldo_pendiente_usd for c in cxcs if c.tipo == TipoCuentaPorCobrar.CASHEA.value), Decimal("0"))
    cxp_total = sum(
        (c.saldo_pendiente_usd for c in bd.query(Compra).filter(Compra.saldo_pendiente_usd > Decimal("0")).all()),
        Decimal("0"),
    )

    # Destinatarios Directores con teléfono
    directores_db = (
        bd.query(Usuario)
        .filter(
            Usuario.activo.is_(True),
            Usuario.rol == RolUsuario.DIRECCION.value,
        )
        .order_by(Usuario.nombre.asc())
        .all()
    )
    directores = [
        {"id": u.id, "nombre": u.nombre, "telefono": (u.telefono or "").strip()}
        for u in directores_db
        if (u.telefono or "").strip()
    ]

    ahora_ccs = datetime.now(ZoneInfo("America/Caracas")).strftime("%d/%m/%Y %H:%M")

    return {
        "mes": f"{anio_obj:04d}-{mes_obj:02d}",
        "mes_anterior": f"{anio_ant:04d}-{mes_ant:02d}",
        "fecha_inicio": f_ini.isoformat(),
        "fecha_fin": f_fin.isoformat(),
        "sucursal_id": sucursal_id,
        "sucursal": pyl_actual["sucursal"],
        "emitido_en": ahora_ccs,
        "resultados": {
            **pyl_actual,
            "margen_bruto_pct": margen_bruto_pct,
            "margen_neto_pct": margen_neto_pct,
            "utilidad_neta_mes_anterior_usd": redondear_usd(un_ant),
            "variacion_neta_pct": variacion_neta_pct,
            "top_gastos": pyl_actual["gastos_por_categoria"][:3],
        },
        "desglose_sucursales": desglose_sucursales,
        "salud_caja": {
            "liquidez_total_usd": redondear_usd(liquidez_usd),
            "cxc_clientes_usd": redondear_usd(cxc_clientes),
            "cxc_cashea_usd": redondear_usd(cxc_cashea),
            "cxc_total_usd": redondear_usd(cxc_clientes + cxc_cashea),
            "cxp_total_usd": redondear_usd(cxp_total),
        },
        "directores": directores,
    }


# =====================================================================
# 2. GESTIÓN FISCAL — VENEZUELA / SENIAT
# =====================================================================

@enrutador.get("/fiscal/documentos")
def listar_documentos_fiscales(
    tipo_libro: str | None = Query(default=None),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gestion_fiscal")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(DocumentoFiscal).order_by(DocumentoFiscal.fecha.desc(), DocumentoFiscal.id.desc())
    if tipo_libro:
        q = q.filter(DocumentoFiscal.tipo_libro == tipo_libro.upper())
    if fecha_inicio:
        q = q.filter(DocumentoFiscal.fecha >= fecha_inicio)
    if fecha_fin:
        q = q.filter(DocumentoFiscal.fecha <= fecha_fin)
    return [
        {
            "id": d.id,
            "tipo_libro": d.tipo_libro,
            "fecha": d.fecha.isoformat(),
            "numero_factura": d.numero_factura,
            "numero_control": d.numero_control,
            "rif_tercero": d.rif_tercero,
            "nombre_tercero": d.nombre_tercero,
            "base_imponible": redondear_usd(d.base_imponible),
            "monto_exento": redondear_usd(d.monto_exento),
            "iva_pct": float(d.iva_pct),
            "iva_monto": redondear_usd(d.iva_monto),
            "igtf_pct": float(d.igtf_pct),
            "igtf_monto": redondear_usd(d.igtf_monto),
            "total_documento": redondear_usd(d.total_documento),
            "retencion_iva_pct": float(d.retencion_iva_pct),
            "retencion_iva_monto": redondear_usd(d.retencion_iva_monto),
            "comprobante_ret_iva": d.comprobante_ret_iva,
            "retencion_islr_monto": redondear_usd(d.retencion_islr_monto),
            "comprobante_ret_islr": d.comprobante_ret_islr,
            "moneda": d.moneda,
            "tasa_bcv": float(d.tasa_bcv),
            "notas": d.notas,
        }
        for d in q.limit(300).all()
    ]


@enrutador.post("/fiscal/documentos", status_code=status.HTTP_201_CREATED)
def crear_documento_fiscal(
    datos: DocumentoFiscalCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa_bcv, _ = _tasa_bcv_usdt(bd, fecha_op)
    iva_monto = (datos.base_imponible * datos.iva_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    subtotal = datos.base_imponible + datos.monto_exento + iva_monto
    igtf_monto = (subtotal * datos.igtf_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_doc = (subtotal + igtf_monto).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    ret_iva_monto = (iva_monto * datos.retencion_iva_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    doc = DocumentoFiscal(
        tipo_libro=datos.tipo_libro,
        fecha=fecha_op,
        numero_factura=datos.numero_factura.strip(),
        numero_control=datos.numero_control.strip(),
        rif_tercero=datos.rif_tercero.strip().upper(),
        nombre_tercero=datos.nombre_tercero.strip(),
        base_imponible=datos.base_imponible,
        monto_exento=datos.monto_exento,
        iva_pct=datos.iva_pct,
        iva_monto=iva_monto,
        igtf_pct=datos.igtf_pct,
        igtf_monto=igtf_monto,
        total_documento=total_doc,
        retencion_iva_pct=datos.retencion_iva_pct,
        retencion_iva_monto=ret_iva_monto,
        comprobante_ret_iva=datos.comprobante_ret_iva.strip(),
        retencion_islr_monto=datos.retencion_islr_monto,
        comprobante_ret_islr=datos.comprobante_ret_islr.strip(),
        moneda=datos.moneda,
        tasa_bcv=tasa_bcv,
        notas=datos.notas.strip(),
        usuario_id=usuario_actual.id,
    )
    bd.add(doc)
    bd.commit()
    return {
        "id": doc.id,
        "tipo_libro": doc.tipo_libro,
        "numero_factura": doc.numero_factura,
        "iva_monto": redondear_usd(iva_monto),
        "igtf_monto": redondear_usd(igtf_monto),
        "total_documento": redondear_usd(total_doc),
        "retencion_iva_monto": redondear_usd(ret_iva_monto),
    }


@enrutador.get("/fiscal/libro/{tipo_libro}/{formato}")
def exportar_libro_fiscal(
    tipo_libro: str,
    formato: str,
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    tipo_norm = tipo_libro.upper()
    if tipo_norm not in {"COMPRA", "VENTA"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="tipo_libro debe ser COMPRA o VENTA.")
    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or date(hoy.year, hoy.month, 1)
    f_fin = fecha_fin or hoy
    docs = (
        bd.query(DocumentoFiscal)
        .filter(
            DocumentoFiscal.tipo_libro == tipo_norm,
            DocumentoFiscal.fecha >= f_ini,
            DocumentoFiscal.fecha <= f_fin,
        )
        .order_by(DocumentoFiscal.fecha.asc(), DocumentoFiscal.id.asc())
        .all()
    )
    periodo_txt = f"{f_ini.isoformat()} al {f_fin.isoformat()}"
    if formato.lower() == "xlsx":
        return Response(
            content=generar_xlsx_libro_fiscal(tipo_norm, docs),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="Libro_{tipo_norm}_{f_ini.isoformat()}.xlsx"'},
        )
    if formato.lower() == "pdf":
        return Response(
            content=generar_pdf_libro_fiscal(tipo_norm, docs, periodo_txt),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="Libro_{tipo_norm}_{f_ini.isoformat()}.pdf"'},
        )
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Formato debe ser xlsx o pdf.")


@enrutador.get("/fiscal/obligaciones")
def listar_obligaciones_fiscales(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    filas = bd.query(ObligacionFiscal).order_by(ObligacionFiscal.fecha_vencimiento.asc()).all()
    return [
        {
            "id": o.id,
            "tipo": o.tipo,
            "periodo": o.periodo,
            "descripcion": o.descripcion,
            "fecha_vencimiento": o.fecha_vencimiento.isoformat(),
            "monto_estimado_usd": redondear_usd(o.monto_estimado_usd),
            "estado": o.estado,
            "referencia_pago": o.referencia_pago,
            "notas": o.notas,
        }
        for o in filas
    ]


@enrutador.post("/fiscal/obligaciones", status_code=status.HTTP_201_CREATED)
def crear_obligacion_fiscal(
    datos: ObligacionFiscalCrearEntrada,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ob = ObligacionFiscal(
        tipo=datos.tipo.strip().upper(),
        periodo=datos.periodo.strip(),
        descripcion=datos.descripcion.strip(),
        fecha_vencimiento=datos.fecha_vencimiento,
        monto_estimado_usd=datos.monto_estimado_usd,
        estado="PENDIENTE",
        notas=datos.notas.strip(),
    )
    bd.add(ob)
    bd.commit()
    return {"id": ob.id, "tipo": ob.tipo, "estado": ob.estado}


@enrutador.patch("/fiscal/obligaciones/{ob_id}/estado")
def actualizar_estado_obligacion(
    ob_id: int,
    datos: ObligacionEstadoEntrada,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ob = bd.query(ObligacionFiscal).filter(ObligacionFiscal.id == ob_id).first()
    if ob is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Obligación fiscal no encontrada.")
    ob.estado = datos.estado
    if datos.referencia_pago.strip():
        ob.referencia_pago = datos.referencia_pago.strip()
    bd.commit()
    return {"id": ob.id, "estado": ob.estado, "referencia_pago": ob.referencia_pago}


# =====================================================================
# 3. GESTIÓN LABORAL Y NÓMINA
# =====================================================================

def _obtener_deudas_empleado_cxc(
    bd: Session,
    nombre: str,
    cedula: str = "",
) -> list[Any]:
    """Retorna las CxC abiertas de préstamos o adelantos de sueldo del colaborador (FIFO)."""
    from app.modelos_finanzas import CuentaPorCobrar, EstadoCuentaPorCobrar, TipoCuentaPorCobrar
    from app.modelos_logistica import Tercero

    nom_norm = (nombre or "").strip().lower()
    ced_digits = "".join(ch for ch in (cedula or "") if ch.isdigit())
    cxcs = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente))
        .filter(
            CuentaPorCobrar.tipo == TipoCuentaPorCobrar.CLIENTE.value,
            CuentaPorCobrar.estado == EstadoCuentaPorCobrar.PENDIENTE.value,
            CuentaPorCobrar.saldo_pendiente_usd > Decimal("0"),
        )
        .order_by(CuentaPorCobrar.id.asc())
        .all()
    )
    resultado = []
    for c in cxcs:
        obs_u = (c.observaciones or "").upper()
        es_deuda_personal = any(
            k in obs_u
            for k in ("PRÉSTAMO EMPLEADO", "PRESTAMO EMPLEADO", "ADELANTO SUELDO")
        )
        if not es_deuda_personal:
            continue
        cli: Tercero | None = c.cliente
        if cli is None:
            continue
        cli_nom = (cli.nombre or "").strip().lower()
        cli_ced = "".join(ch for ch in (cli.rif_cedula or "") if ch.isdigit())
        coincide_nom = bool(nom_norm and cli_nom == nom_norm)
        coincide_ced = bool(ced_digits and len(ced_digits) >= 6 and cli_ced == ced_digits)
        if coincide_nom or coincide_ced:
            resultado.append(c)
    return resultado


@enrutador.get("/nomina/empleados")
def listar_nomina_empleados(
    _usuario: Usuario = Depends(require_permission("gestion_laboral")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    filas = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .order_by(NominaEmpleado.id.asc())
        .all()
    )
    salida = []
    for e in filas:
        nom = e.usuario.nombre if e.usuario else ""
        deudas = _obtener_deudas_empleado_cxc(bd, nom, e.cedula or "")
        saldo_deudas = sum(
            (Decimal(str(d.saldo_pendiente_usd or 0)) for d in deudas), Decimal("0.00")
        )
        salida.append(
            {
                "id": e.id,
                "usuario_id": e.usuario_id,
                "usuario_nombre": nom,
                "usuario_rol": e.usuario.rol if e.usuario else "",
                "usuario_telefono": getattr(e.usuario, "telefono", "") or "" if e.usuario else "",
                "cedula": e.cedula,
                "cargo": e.cargo,
                "categoria_laboral": getattr(e, "categoria_laboral", "ASESOR") or "ASESOR",
                "sucursal_id": e.sucursal_id,
                "sucursal": e.sucursal.nombre if e.sucursal else "General",
                "fecha_ingreso": e.fecha_ingreso.isoformat() if e.fecha_ingreso else None,
                "fecha_egreso": e.fecha_egreso.isoformat() if getattr(e, "fecha_egreso", None) else None,
                "horas_jornada_diaria": float(getattr(e, "horas_jornada_diaria", None) or Decimal("8.00")),
                "salario_base_usd": redondear_usd(e.salario_base_usd),
                "sueldo_base_usd": redondear_usd(e.salario_base_usd),
                "bono_cestaticket_usd": redondear_usd(e.bono_cestaticket_usd),
                "esquema_comision": getattr(e, "esquema_comision", "") or "",
                "porcentaje_comision": float(getattr(e, "porcentaje_comision", 0) or 0),
                "comision_pasillo_pct": float(getattr(e, "comision_pasillo_pct", 0) or 0),
                "comision_leads_pct": float(getattr(e, "comision_leads_pct", 0) or 0),
                "datos_bancarios": e.datos_bancarios,
                "activo": e.activo,
                "saldo_prestamos_adelantos_usd": redondear_usd(saldo_deudas),
                "deudas_pendientes": [
                    {
                        "cxc_id": d.id,
                        "monto_original_usd": redondear_usd(d.monto_original_usd),
                        "saldo_pendiente_usd": redondear_usd(d.saldo_pendiente_usd),
                        "fecha": d.fecha_venta_original.isoformat() if d.fecha_venta_original else None,
                        "observaciones": d.observaciones or "",
                    }
                    for d in deudas
                ],
            }
        )
    return salida


@enrutador.post("/nomina/empleados", status_code=status.HTTP_201_CREATED)
def guardar_ficha_laboral(
    datos: NominaEmpleadoEntrada,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    usr = bd.query(Usuario).filter(Usuario.id == datos.usuario_id).first()
    if usr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario/personal no encontrado.")
    emp = bd.query(NominaEmpleado).filter(NominaEmpleado.usuario_id == datos.usuario_id).first()
    if emp is None:
        emp = NominaEmpleado(usuario_id=datos.usuario_id)
        bd.add(emp)
    emp.cedula = datos.cedula.strip()
    emp.cargo = datos.cargo.strip() or usr.rol
    emp.categoria_laboral = datos.categoria_laboral.strip().upper()
    emp.sucursal_id = datos.sucursal_id if datos.sucursal_id is not None else usr.sucursal_id
    emp.fecha_ingreso = datos.fecha_ingreso
    emp.fecha_egreso = datos.fecha_egreso
    emp.horas_jornada_diaria = datos.horas_jornada_diaria
    emp.salario_base_usd = datos.sueldo_base_usd if datos.sueldo_base_usd is not None else datos.salario_base_usd
    emp.bono_cestaticket_usd = datos.bono_cestaticket_usd
    emp.esquema_comision = datos.esquema_comision.strip()
    emp.porcentaje_comision = datos.porcentaje_comision
    emp.comision_pasillo_pct = datos.comision_pasillo_pct
    emp.comision_leads_pct = datos.comision_leads_pct
    emp.datos_bancarios = datos.datos_bancarios.strip()
    emp.notas_laborales = datos.notas_laborales.strip()
    emp.activo = True
    bd.commit()
    return {
        "id": emp.id,
        "usuario_id": emp.usuario_id,
        "categoria_laboral": emp.categoria_laboral,
        "salario_base_usd": redondear_usd(emp.salario_base_usd),
        "sueldo_base_usd": redondear_usd(emp.salario_base_usd),
        "esquema_comision": emp.esquema_comision,
        "porcentaje_comision": float(emp.porcentaje_comision or 0),
        "comision_pasillo_pct": float(emp.comision_pasillo_pct or 0),
        "comision_leads_pct": float(emp.comision_leads_pct or 0),
    }


def _esquema_comision_por_defecto(rol: str) -> tuple[str, Decimal]:
    r = (rol or "").upper()
    if r == "ASESORA":
        return ("Comisión Asesora por Ventas (2% sobre ventas)", Decimal("2.00"))
    if r == "TECNICO":
        return ("Comisión Servicio Técnico (50% mano de obra)", Decimal("50.00"))
    if r in ("ENCARGADO", "LIDER", "LIDER_VENTAS"):
        return ("Comisión Supervisión / Tienda (2% ventas propias + 0,5% equipo)", Decimal("2.00"))
    return ("Sin esquema de comisiones (Sueldo fijo)", Decimal("0.00"))


@enrutador.post("/nomina/nuevo-ingreso", status_code=status.HTTP_201_CREATED)
def registrar_nuevo_ingreso_unificado(
    datos: NuevoIngresoPersonalEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Registro unificado de Nuevo Ingreso de Personal:
    Crea o actualiza el Usuario (datos personales + rol + sucursal + acceso al sistema)
    y su Ficha Laboral completa (sueldo, bonos, esquema de comisiones, cuenta bancaria)
    en una sola operación atómica.
    """
    from sqlalchemy import func as _func
    from app.rutas.usuarios import generar_username_unico
    from app.seguridad import generar_hash_clave

    roles_validos = {r.value for r in RolUsuario}
    rol_norm = datos.rol.strip().upper()
    if rol_norm not in roles_validos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Rol inválido '{rol_norm}'.",
        )

    correo_limpio = datos.correo.strip().lower() or None
    if datos.usuario_id is not None:
        usr = bd.query(Usuario).filter(Usuario.id == datos.usuario_id).first()
        if usr is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado.")
        usr.nombre = datos.nombre.strip()
        usr.rol = rol_norm
        usr.modalidad = datos.modalidad
        usr.telefono = datos.telefono.strip()
        usr.cedula = datos.cedula.strip()
        usr.sucursal_id = datos.sucursal_id
        usr.tiene_acceso = bool(datos.tiene_acceso)
        if correo_limpio:
            dup = (
                bd.query(Usuario.id)
                .filter(_func.lower(Usuario.correo) == correo_limpio, Usuario.id != usr.id)
                .first()
            )
            if dup:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ya existe otro usuario con ese correo.")
            usr.correo = correo_limpio
        if datos.tiene_acceso:
            if not usr.username:
                usr.username = generar_username_unico(
                    bd, deseado=datos.username or None, correo=usr.correo, nombre=usr.nombre, excluir_id=usr.id
                )
            if datos.clave.strip():
                if len(datos.clave.strip()) < 6:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La contraseña debe tener al menos 6 caracteres.")
                usr.clave_hash = generar_hash_clave(datos.clave.strip())
    else:
        if correo_limpio:
            dup = bd.query(Usuario.id).filter(_func.lower(Usuario.correo) == correo_limpio).first()
            if dup:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ya existe un usuario registrado con ese correo.")
        if datos.tiene_acceso and len(datos.clave.strip()) < 6:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Si habilitas acceso al sistema, debes indicar una contraseña de al menos 6 caracteres.",
            )
        username_final = (
            generar_username_unico(bd, deseado=datos.username or None, correo=correo_limpio, nombre=datos.nombre.strip())
            if datos.tiene_acceso
            else None
        )
        usr = Usuario(
            nombre=datos.nombre.strip(),
            username=username_final,
            correo=correo_limpio,
            clave_hash=generar_hash_clave(datos.clave.strip()) if datos.tiene_acceso else None,
            rol=rol_norm,
            modalidad=datos.modalidad,
            telefono=datos.telefono.strip(),
            cedula=datos.cedula.strip(),
            tiene_acceso=bool(datos.tiene_acceso),
            sucursal_id=datos.sucursal_id,
            activo=True,
        )
        bd.add(usr)
        bd.flush()

    emp = bd.query(NominaEmpleado).filter(NominaEmpleado.usuario_id == usr.id).first()
    if emp is None:
        emp = NominaEmpleado(usuario_id=usr.id)
        bd.add(emp)

    esq_def, pct_def = _esquema_comision_por_defecto(rol_norm)
    emp.cedula = datos.cedula.strip()
    emp.cargo = datos.cargo.strip() or rol_norm
    emp.categoria_laboral = datos.categoria_laboral.strip().upper()
    emp.sucursal_id = datos.sucursal_id
    emp.fecha_ingreso = datos.fecha_ingreso or obtener_fecha_hoy()
    emp.fecha_egreso = datos.fecha_egreso
    emp.horas_jornada_diaria = datos.horas_jornada_diaria
    emp.salario_base_usd = datos.sueldo_base_usd if datos.sueldo_base_usd is not None else datos.salario_base_usd
    emp.bono_cestaticket_usd = datos.bono_cestaticket_usd
    emp.comision_pasillo_pct = datos.comision_pasillo_pct
    emp.comision_leads_pct = datos.comision_leads_pct
    if datos.comision_pasillo_pct > Decimal("0") or datos.comision_leads_pct > Decimal("0"):
        emp.esquema_comision = (
            datos.esquema_comision.strip()
            or f"Pasillo {float(datos.comision_pasillo_pct):g}% · Leads {float(datos.comision_leads_pct):g}%"
        )
        emp.porcentaje_comision = datos.comision_pasillo_pct
    else:
        emp.esquema_comision = datos.esquema_comision.strip() or esq_def
        emp.porcentaje_comision = datos.porcentaje_comision if datos.esquema_comision.strip() else pct_def
    emp.datos_bancarios = datos.datos_bancarios.strip()
    emp.notas_laborales = datos.notas_laborales.strip()
    emp.activo = True
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "PERSONAL_NOMINA",
        "NUEVO_INGRESO_UNIFICADO",
        f"EMP-{emp.id}",
        {},
        {
            "usuario_id": usr.id,
            "empleado_id": emp.id,
            "nombre": usr.nombre,
            "rol": usr.rol,
            "salario_base_usd": float(emp.salario_base_usd),
            "bono_cestaticket_usd": float(emp.bono_cestaticket_usd),
            "esquema_comision": emp.esquema_comision,
        },
    )
    bd.commit()
    return _construir_expediente_empleado(bd, usr, emp)


def _construir_expediente_empleado(
    bd: Session,
    usr: Usuario,
    emp: NominaEmpleado | None,
) -> dict[str, Any]:
    suc_nom = "General"
    if emp and emp.sucursal:
        suc_nom = emp.sucursal.nombre
    elif usr.sucursal:
        suc_nom = usr.sucursal.nombre
    elif usr.sucursal_id:
        s_obj = bd.query(Sucursal).filter(Sucursal.id == usr.sucursal_id).first()
        if s_obj:
            suc_nom = s_obj.nombre

    sal_m = Decimal(str(emp.salario_base_usd if emp else 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    bono_m = Decimal(str(emp.bono_cestaticket_usd if emp else 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sal_q = (sal_m / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    bono_q = (bono_m / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tot_m = (sal_m + bono_m).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tot_q = (sal_q + bono_q).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    esq_def, pct_def = _esquema_comision_por_defecto(usr.rol)
    esquema_com = (emp.esquema_comision if emp and getattr(emp, "esquema_comision", "") else "") or esq_def
    pct_com = float(emp.porcentaje_comision) if (emp and getattr(emp, "esquema_comision", "")) else float(pct_def)

    estado_quincena = (
        _calcular_estado_quincena_empleado(bd, emp)
        if emp is not None
        else None
    )

    # Deudas y adelantos del colaborador
    deudas_todas = listar_deudas_y_adelantos_empleados(usr, bd) if emp is not None else []
    deuda_emp = next((d for d in deudas_todas if emp is not None and d["empleado_id"] == emp.id), None)

    # Últimas comisiones liquidadas del colaborador
    liqs = (
        bd.query(LiquidacionComision)
        .filter(LiquidacionComision.usuario_id == usr.id, LiquidacionComision.estado != "ANULADA")
        .order_by(LiquidacionComision.id.desc())
        .limit(10)
        .all()
    )
    total_comisiones_liquidadas = sum((Decimal(str(l.monto_total_usd or 0)) for l in liqs), Decimal("0.00"))

    # Últimos recibos de nómina
    recibos_hist: list[dict[str, Any]] = []
    if emp is not None:
        recs = (
            bd.query(NominaRecibo)
            .options(joinedload(NominaRecibo.periodo))
            .filter(NominaRecibo.empleado_id == emp.id)
            .order_by(NominaRecibo.id.desc())
            .limit(12)
            .all()
        )
        for r in recs:
            p = r.periodo
            recibos_hist.append(
                {
                    "recibo_id": r.id,
                    "codigo": p.codigo if p else f"NOM-{r.id:04d}",
                    "fecha_pago": p.fecha_pago.isoformat() if p and p.fecha_pago else None,
                    "periodo": f"{p.fecha_inicio.isoformat()} al {p.fecha_fin.isoformat()}" if p else "",
                    "bruto_usd": redondear_usd(Decimal(str(r.salario_base_usd or 0)) + Decimal(str(r.bonos_usd or 0))),
                    "descuento_usd": redondear_usd(r.adelantos_usd),
                    "neto_usd": redondear_usd(r.neto_pagar_usd),
                    "referencia": p.referencia_pago if p else "",
                }
            )

    return {
        "usuario_id": usr.id,
        "empleado_id": emp.id if emp else None,
        "tiene_ficha_laboral": emp is not None,
        "datos_personales": {
            "nombre": usr.nombre,
            "username": usr.username or "",
            "correo": usr.correo or "",
            "telefono": usr.telefono or "",
            "cedula": (emp.cedula if emp and emp.cedula else usr.cedula) or "",
            "rol": usr.rol,
            "modalidad": usr.modalidad,
            "sucursal_id": emp.sucursal_id if emp and emp.sucursal_id is not None else usr.sucursal_id,
            "sucursal": suc_nom,
            "tiene_acceso": bool(usr.tiene_acceso),
            "activo": bool(usr.activo),
            "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp and emp.fecha_ingreso else None,
            "fecha_egreso": emp.fecha_egreso.isoformat() if emp and getattr(emp, "fecha_egreso", None) else None,
            "horas_jornada_diaria": float(getattr(emp, "horas_jornada_diaria", None) or Decimal("8.00")) if emp else 8.0,
            "ultimo_acceso_en": usr.ultimo_acceso_en.isoformat() if usr.ultimo_acceso_en else None,
        },
        "compensacion": {
            "cargo": (emp.cargo if emp else usr.rol) or usr.rol,
            "categoria_laboral": (emp.categoria_laboral if emp else "ASESOR"),
            "salario_base_mensual_usd": redondear_usd(sal_m),
            "sueldo_base_usd": redondear_usd(sal_m),
            "salario_quincenal_usd": redondear_usd(sal_q),
            "bono_mensual_usd": redondear_usd(bono_m),
            "bono_quincenal_usd": redondear_usd(bono_q),
            "total_mensual_usd": redondear_usd(tot_m),
            "total_quincenal_usd": redondear_usd(tot_q),
            "esquema_comision": esquema_com,
            "porcentaje_comision": pct_com,
            "comision_pasillo_pct": float(getattr(emp, "comision_pasillo_pct", 0) or 0) if emp else 0.0,
            "comision_leads_pct": float(getattr(emp, "comision_leads_pct", 0) or 0) if emp else 0.0,
            "datos_bancarios": emp.datos_bancarios if emp else "",
            "notas_laborales": emp.notas_laborales if emp else "",
        },
        "estado_quincena_actual": estado_quincena,
        "deudas_y_adelantos": {
            "total_otorgado_usd": deuda_emp["total_adelantos_otorgados_usd"] if deuda_emp else 0.0,
            "total_descontado_usd": deuda_emp["total_descontado_usd"] if deuda_emp else 0.0,
            "saldo_pendiente_usd": deuda_emp["saldo_pendiente_usd"] if deuda_emp else 0.0,
            "historial": deuda_emp["historial"] if deuda_emp else [],
        },
        "comisiones": {
            "total_liquidadas_recientes_usd": redondear_usd(total_comisiones_liquidadas),
            "liquidaciones": [
                {
                    "id": l.id,
                    "codigo": l.codigo,
                    "fecha_pago": l.fecha_pago.isoformat() if l.fecha_pago else None,
                    "rango": f"{l.fecha_inicio.isoformat()} al {l.fecha_fin.isoformat()}",
                    "monto_usd": redondear_usd(l.monto_total_usd),
                    "referencia": l.referencia or "",
                }
                for l in liqs
            ],
        },
        "ultimos_pagos_nomina": recibos_hist,
    }


@enrutador.get("/nomina/ficha-empleado/{usuario_id}")
def obtener_expediente_por_usuario(
    usuario_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    usr = bd.query(Usuario).options(joinedload(Usuario.sucursal)).filter(Usuario.id == usuario_id).first()
    if usr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Colaborador no encontrado.")
    emp = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .filter(NominaEmpleado.usuario_id == usr.id)
        .first()
    )
    return _construir_expediente_empleado(bd, usr, emp)


@enrutador.get("/nomina/empleados/{empleado_id}/ficha")
def obtener_expediente_por_empleado(
    empleado_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    emp = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario).joinedload(Usuario.sucursal), joinedload(NominaEmpleado.sucursal))
        .filter(NominaEmpleado.id == empleado_id)
        .first()
    )
    if emp is None or emp.usuario is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ficha de empleado no encontrada.")
    return _construir_expediente_empleado(bd, emp.usuario, emp)


@enrutador.get("/nomina/resumen-categorias")
def resumen_nomina_por_categoria(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    empleados = bd.query(NominaEmpleado).filter(NominaEmpleado.activo.is_(True)).all()
    acum: dict[str, dict[str, Any]] = {
        cat: {"categoria_laboral": cat, "cantidad_empleados": 0, "total_salario_base_usd": Decimal("0"), "total_bonos_usd": Decimal("0")}
        for cat in CATEGORIAS_LABORALES_NOMINA
    }
    for e in empleados:
        cat = (getattr(e, "categoria_laboral", "ASESOR") or "ASESOR").upper()
        if cat not in acum:
            acum[cat] = {"categoria_laboral": cat, "cantidad_empleados": 0, "total_salario_base_usd": Decimal("0"), "total_bonos_usd": Decimal("0")}
        acum[cat]["cantidad_empleados"] += 1
        acum[cat]["total_salario_base_usd"] += e.salario_base_usd
        acum[cat]["total_bonos_usd"] += e.bono_cestaticket_usd
    return [
        {
            "categoria_laboral": v["categoria_laboral"],
            "cantidad_empleados": v["cantidad_empleados"],
            "total_salario_base_usd": redondear_usd(v["total_salario_base_usd"]),
            "total_bonos_usd": redondear_usd(v["total_bonos_usd"]),
            "total_mensual_usd": redondear_usd(v["total_salario_base_usd"] + v["total_bonos_usd"]),
        }
        for v in acum.values()
    ]


@enrutador.get("/nomina/periodos")
def listar_periodos_nomina(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    periodos = (
        bd.query(NominaPeriodo)
        .options(
            joinedload(NominaPeriodo.instrumento),
            joinedload(NominaPeriodo.aprobado_por),
            joinedload(NominaPeriodo.recibos).joinedload(NominaRecibo.usuario),
            joinedload(NominaPeriodo.recibos).joinedload(NominaRecibo.empleado),
        )
        .order_by(NominaPeriodo.id.desc())
        .all()
    )
    return [
        {
            "id": p.id,
            "codigo": p.codigo,
            "tipo_periodo": p.tipo_periodo,
            "fecha_inicio": p.fecha_inicio.isoformat(),
            "fecha_fin": p.fecha_fin.isoformat(),
            "estado": p.estado,
            "total_neto_usd": redondear_usd(p.total_neto_usd),
            "instrumento": p.instrumento.nombre if p.instrumento else "",
            "pago_egreso_id": p.pago_egreso_id,
            "referencia_pago": p.referencia_pago,
            "aprobado_por": p.aprobado_por.nombre if p.aprobado_por else None,
            "fecha_pago": p.fecha_pago.isoformat() if p.fecha_pago else None,
            "recibos": [
                {
                    "id": r.id,
                    "empleado_id": r.empleado_id,
                    "usuario_id": r.usuario_id,
                    "usuario_nombre": r.usuario.nombre if r.usuario else "",
                    "usuario_telefono": getattr(r.usuario, "telefono", "") or "" if r.usuario else "",
                    "cargo": r.empleado.cargo if r.empleado else "",
                    "salario_base_usd": redondear_usd(r.salario_base_usd),
                    "bonos_usd": redondear_usd(r.bonos_usd),
                    "otros_ingresos_usd": redondear_usd(r.otros_ingresos_usd),
                    "adelantos_usd": redondear_usd(r.adelantos_usd),
                    "deduccion_ivss_usd": redondear_usd(r.deduccion_ivss_usd),
                    "deduccion_faov_usd": redondear_usd(r.deduccion_faov_usd),
                    "deduccion_rpe_usd": redondear_usd(r.deduccion_rpe_usd),
                    "otras_deducciones_usd": redondear_usd(r.otras_deducciones_usd),
                    "neto_pagar_usd": redondear_usd(r.neto_pagar_usd),
                    "comisiones_informativas_usd": redondear_usd(r.comisiones_informativas_usd),
                }
                for r in p.recibos
            ],
        }
        for p in periodos
    ]


@enrutador.post("/nomina/periodos", status_code=status.HTTP_201_CREATED)
def generar_periodo_nomina(
    datos: NominaPeriodoCrearEntrada,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    empleados = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario))
        .filter(NominaEmpleado.activo.is_(True))
        .all()
    )
    if not empleados:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No existen empleados activos registrados en la ficha laboral.",
        )

    ajustes_map = {a.empleado_id: a for a in datos.ajustes}
    factor = Decimal("0.5") if datos.tipo_periodo == "QUINCENAL" else Decimal("1.0")
    codigo = generar_correlativo_corto(bd, NominaPeriodo, NominaPeriodo.codigo, "NOM")

    periodo = NominaPeriodo(
        codigo=codigo,
        tipo_periodo=datos.tipo_periodo,
        fecha_inicio=datos.fecha_inicio,
        fecha_fin=datos.fecha_fin,
        estado="BORRADOR",
        notas=datos.notas.strip(),
    )
    bd.add(periodo)
    bd.flush()

    total_neto = Decimal("0")
    for emp in empleados:
        sal_base = (emp.salario_base_usd * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        bonos = (emp.bono_cestaticket_usd * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        aj = ajustes_map.get(emp.id)
        otros_ing = aj.otros_ingresos_usd if aj else Decimal("0")
        adelantos = aj.adelantos_usd if aj else Decimal("0")
        ivss = (
            aj.deduccion_ivss_usd
            if (aj and aj.deduccion_ivss_usd > 0)
            else (sal_base * datos.porcentaje_ivss / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )
        faov = (
            aj.deduccion_faov_usd
            if (aj and aj.deduccion_faov_usd > 0)
            else (sal_base * datos.porcentaje_faov / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )
        rpe = (
            aj.deduccion_rpe_usd
            if (aj and aj.deduccion_rpe_usd > 0)
            else (sal_base * datos.porcentaje_rpe / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )
        otras_ded = aj.otras_deducciones_usd if aj else Decimal("0")
        neto = max(
            Decimal("0"),
            (sal_base + bonos + otros_ing - adelantos - ivss - faov - rpe - otras_ded).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
        )

        # Comisiones liquidadas en el período (solo informativo, no duplica pago)
        com_info = sum(
            (
                l.monto_total_usd
                for l in bd.query(LiquidacionComision)
                .filter(
                    LiquidacionComision.usuario_id == emp.usuario_id,
                    LiquidacionComision.estado != "ANULADA",
                    LiquidacionComision.fecha_pago >= datos.fecha_inicio,
                    LiquidacionComision.fecha_pago <= datos.fecha_fin,
                )
                .all()
            ),
            Decimal("0"),
        )

        bd.add(
            NominaRecibo(
                periodo_id=periodo.id,
                empleado_id=emp.id,
                usuario_id=emp.usuario_id,
                salario_base_usd=sal_base,
                bonos_usd=bonos,
                otros_ingresos_usd=otros_ing,
                adelantos_usd=adelantos,
                deduccion_ivss_usd=ivss,
                deduccion_faov_usd=faov,
                deduccion_rpe_usd=rpe,
                otras_deducciones_usd=otras_ded,
                neto_pagar_usd=neto,
                comisiones_informativas_usd=com_info,
                notas=aj.notas.strip() if aj else "",
            )
        )
        total_neto += neto

    periodo.total_neto_usd = total_neto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    bd.commit()
    return {
        "id": periodo.id,
        "codigo": periodo.codigo,
        "estado": periodo.estado,
        "total_neto_usd": redondear_usd(periodo.total_neto_usd),
        "cantidad_recibos": len(empleados),
    }


@enrutador.post("/nomina/periodos/{periodo_id}/pagar")
def aprobar_y_pagar_nomina(
    periodo_id: int,
    datos: NominaAprobarPagarEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    periodo = bd.query(NominaPeriodo).filter(NominaPeriodo.id == periodo_id).first()
    if periodo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Período de nómina no encontrado.")
    if periodo.estado == "PAGADA":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"La nómina {periodo.codigo} ya fue pagada.")

    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_id).first()
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento/banco no encontrado.")
    from app.utils.tesoreria import validar_instrumento_liquido
    validar_instrumento_liquido(inst, "el pago de gastos operativos")

    hoy = obtener_fecha_hoy()
    tasa_bcv, tasa_usdt = _tasa_bcv_usdt(bd, hoy)
    if inst.moneda == MonedaInstrumento.BS.value:
        monto_orig = (periodo.total_neto_usd * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tasa_bcv > 0 else periodo.total_neto_usd
        usd_real = (monto_orig / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tasa_usdt > 0 else periodo.total_neto_usd
    else:
        monto_orig = periodo.total_neto_usd
        usd_real = periodo.total_neto_usd

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=hoy,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.NOMINA.value,
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        usd_nominal=periodo.total_neto_usd,
        usd_real=usd_real,
        referencia=datos.referencia_pago.strip() or periodo.codigo,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=f"Pago Nómina {periodo.codigo} ({periodo.fecha_inicio} al {periodo.fecha_fin}). {datos.notas.strip()}".strip(),
    )
    bd.add(pago)
    bd.flush()

    periodo.estado = "PAGADA"
    periodo.instrumento_id = inst.id
    periodo.pago_egreso_id = pago.id
    periodo.referencia_pago = datos.referencia_pago.strip() or periodo.codigo
    periodo.aprobado_por_id = usuario_actual.id
    periodo.fecha_pago = hoy

    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "APROBAR_PAGAR_NOMINA",
        periodo.codigo,
        {"estado": "BORRADOR"},
        {"estado": "PAGADA", "total_neto_usd": float(periodo.total_neto_usd), "pago_egreso_id": pago.id},
    )
    if periodo.total_neto_usd > Decimal("0.00"):
        from app.servicios.contabilidad_service import registrar_asiento

        registrar_asiento(
            bd,
            fecha=hoy,
            referencia=periodo.codigo,
            modulo_origen="NOMINA",
            entidad_id=periodo.id,
            descripcion=f"Pago de nómina {periodo.codigo} ({periodo.fecha_inicio} al {periodo.fecha_fin})",
            lineas=[
                {"codigo_cuenta": "6.2.02", "debe_usd": periodo.total_neto_usd, "descripcion": f"Gasto nómina {periodo.codigo}"},
                {"codigo_cuenta": "1.1.01", "haber_usd": periodo.total_neto_usd, "descripcion": f"Desembolso {inst.nombre}"},
            ],
            creado_por_id=usuario_actual.id,
        )
    bd.commit()
    return {
        "id": periodo.id,
        "codigo": periodo.codigo,
        "estado": periodo.estado,
        "total_neto_usd": redondear_usd(periodo.total_neto_usd),
        "pago_egreso_id": pago.id,
    }


_MESES_ES: dict[int, str] = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}


def _parsear_quincena(quincena: str | None, fecha_ref: date) -> tuple[str, date, date, str]:
    """Devuelve (codigo_quincena, fecha_inicio, fecha_fin, etiqueta_legible).
    Acepta formato YYYY-MM-Q1 / YYYY-MM-Q2 o la deduce de fecha_ref.
    """
    q_raw = (quincena or "").strip().upper()
    if q_raw:
        partes = q_raw.split("-")
        if len(partes) == 3 and partes[2] in ("Q1", "Q2"):
            try:
                anio = int(partes[0])
                mes = int(partes[1])
                q_num = partes[2]
                ultimo_dia = calendar.monthrange(anio, mes)[1]
                if q_num == "Q1":
                    f_ini, f_fin = date(anio, mes, 1), date(anio, mes, 15)
                    pref = "1ra Quincena"
                else:
                    f_ini, f_fin = date(anio, mes, 16), date(anio, mes, ultimo_dia)
                    pref = "2da Quincena"
                cod = f"{anio:04d}-{mes:02d}-{q_num}"
                return cod, f_ini, f_fin, f"{pref} de {_MESES_ES.get(mes, str(mes))} {anio}"
            except Exception:
                pass
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Formato de quincena inválido. Usa YYYY-MM-Q1 o YYYY-MM-Q2 (ej. 2026-12-Q1).",
        )

    ultimo_dia = calendar.monthrange(fecha_ref.year, fecha_ref.month)[1]
    if fecha_ref.day <= 15:
        f_ini, f_fin = fecha_ref.replace(day=1), fecha_ref.replace(day=15)
        q_num, pref = "Q1", "1ra Quincena"
    else:
        f_ini, f_fin = fecha_ref.replace(day=16), fecha_ref.replace(day=ultimo_dia)
        q_num, pref = "Q2", "2da Quincena"
    cod = f"{fecha_ref.year:04d}-{fecha_ref.month:02d}-{q_num}"
    return cod, f_ini, f_fin, f"{pref} de {_MESES_ES.get(fecha_ref.month, str(fecha_ref.month))} {fecha_ref.year}"


def _calcular_estado_quincena_empleado(
    bd: Session,
    emp: NominaEmpleado,
    quincena: str | None = None,
    fecha_ref: date | None = None,
    *,
    dias_laborados_prorrateo: Decimal | None = None,
    dias_extras: Decimal = Decimal("0.00"),
    factor_dia_extra: Decimal = Decimal("1.00"),
    horas_extras: Decimal = Decimal("0.00"),
    factor_hora_extra: Decimal = Decimal("1.50"),
    dias_no_trabajados: Decimal = Decimal("0.00"),
    descuento_adelantos_usd: Decimal = Decimal("0.00"),
) -> dict[str, Any]:
    hoy = fecha_ref or obtener_fecha_hoy()
    q_cod, f_ini, f_fin, q_label = _parsear_quincena(quincena, hoy)
    emp_nombre = emp.usuario.nombre if emp.usuario else f"Empleado #{emp.id}"

    sueldo_base_mensual = Decimal(str(emp.salario_base_usd or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    bono_mensual = Decimal(str(emp.bono_cestaticket_usd or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    horas_jornada = Decimal(str(getattr(emp, "horas_jornada_diaria", None) or Decimal("8.00")))

    recibos_q = (
        bd.query(NominaRecibo)
        .join(NominaPeriodo, NominaRecibo.periodo_id == NominaPeriodo.id)
        .options(joinedload(NominaRecibo.periodo))
        .filter(
            NominaRecibo.empleado_id == emp.id,
            NominaPeriodo.estado == "PAGADA",
            NominaPeriodo.fecha_inicio == f_ini,
            NominaPeriodo.fecha_fin == f_fin,
        )
        .order_by(NominaRecibo.id.asc())
        .all()
    )

    total_pagado = Decimal("0.00")
    pagos_previos: list[dict[str, Any]] = []
    ultimo_recibo_con_novedades: NominaRecibo | None = None
    for r in recibos_q:
        bruto_r = (
            Decimal(str(r.salario_base_usd or 0))
            + Decimal(str(r.bonos_usd or 0))
            + Decimal(str(r.otros_ingresos_usd or 0))
            - Decimal(str(r.otras_deducciones_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if bruto_r < Decimal("0.00"):
            bruto_r = Decimal("0.00")
        total_pagado += bruto_r
        if Decimal(str(getattr(r, "sueldo_neto_quincena_usd", 0) or 0)) > Decimal("0.00"):
            ultimo_recibo_con_novedades = r
        pagos_previos.append(
            {
                "recibo_id": r.id,
                "periodo_id": r.periodo_id,
                "codigo": r.periodo.codigo if r.periodo else f"NOM-{r.id:04d}",
                "fecha_pago": r.periodo.fecha_pago.isoformat() if r.periodo and r.periodo.fecha_pago else None,
                "monto_bruto_usd": redondear_usd(bruto_r),
                "adelantos_descontados_usd": redondear_usd(r.adelantos_usd),
                "neto_pagar_usd": redondear_usd(r.neto_pagar_usd),
                "referencia_pago": r.periodo.referencia_pago if r.periodo else "",
            }
        )

    total_pagado = total_pagado.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # Si no se pasaron novedades en la consulta pero ya existe un recibo guardado con novedades en esta quincena,
    # usar sus novedades para reflejar el tope real de esa quincena (prorrateo/extras/faltas).
    hay_novedades_entrada = (
        dias_laborados_prorrateo is not None
        or dias_extras > Decimal("0")
        or horas_extras > Decimal("0")
        or dias_no_trabajados > Decimal("0")
    )
    if not hay_novedades_entrada and ultimo_recibo_con_novedades is not None:
        dias_lab_eval = Decimal(str(getattr(ultimo_recibo_con_novedades, "dias_laborados_prorrateo", 15) or 15))
        d_ext_eval = Decimal(str(getattr(ultimo_recibo_con_novedades, "dias_extras", 0) or 0))
        f_d_ext_eval = Decimal(str(getattr(ultimo_recibo_con_novedades, "factor_dia_extra", 1) or 1))
        h_ext_eval = Decimal(str(getattr(ultimo_recibo_con_novedades, "horas_extras", 0) or 0))
        f_h_ext_eval = Decimal(str(getattr(ultimo_recibo_con_novedades, "factor_hora_extra", Decimal("1.50")) or Decimal("1.50")))
        d_faltas_eval = Decimal(str(getattr(ultimo_recibo_con_novedades, "dias_no_trabajados", 0) or 0))
    else:
        dias_lab_eval = dias_laborados_prorrateo
        d_ext_eval = dias_extras
        f_d_ext_eval = factor_dia_extra
        h_ext_eval = horas_extras
        f_h_ext_eval = factor_hora_extra
        d_faltas_eval = dias_no_trabajados

    calc = calcular_nomina_quincena(
        sueldo_base_mensual=sueldo_base_mensual,
        bono_mensual=bono_mensual,
        horas_jornada_diaria=horas_jornada,
        fecha_inicio_q=f_ini,
        fecha_fin_q=f_fin,
        fecha_ingreso=emp.fecha_ingreso,
        fecha_egreso=getattr(emp, "fecha_egreso", None),
        dias_laborados_override=dias_lab_eval,
        dias_extras=d_ext_eval,
        factor_dia_extra=f_d_ext_eval,
        horas_extras=h_ext_eval,
        factor_hora_extra=f_h_ext_eval,
        dias_no_trabajados=d_faltas_eval,
        descuento_adelantos_usd=descuento_adelantos_usd,
        total_pagado_quincena=total_pagado,
    )

    deudas_emp = _obtener_deudas_empleado_cxc(bd, emp_nombre, emp.cedula or "")
    adelantos_pendientes = sum(
        (Decimal(str(d.saldo_pendiente_usd or 0)) for d in deudas_emp), Decimal("0.00")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "empleado_id": emp.id,
        "empleado_nombre": emp_nombre,
        "cedula": emp.cedula or "",
        "cargo": emp.cargo or "",
        "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp.fecha_ingreso else None,
        "fecha_egreso": emp.fecha_egreso.isoformat() if getattr(emp, "fecha_egreso", None) else None,
        "horas_jornada_diaria": float(calc["horas_jornada_diaria"]),
        "quincena": q_cod,
        "etiqueta_quincena": q_label,
        "fecha_inicio": f_ini.isoformat(),
        "fecha_fin": f_fin.isoformat(),
        "sueldo_base_mensual": redondear_usd(sueldo_base_mensual),
        "bono_mensual": redondear_usd(bono_mensual),
        "salario_diario_usd": redondear_usd(calc["salario_diario_usd"]),
        "salario_hora_usd": redondear_usd(calc["salario_hora_usd"]),
        "dias_base_quincena": calc["dias_base_quincena"],
        "dias_laborados_prorrateo": float(calc["dias_laborados_prorrateo"]),
        "es_prorrateado": calc["es_prorrateado"],
        "motivo_prorrateo": calc["motivo_prorrateo"],
        "dias_extras": float(calc["dias_extras"]),
        "factor_dia_extra": float(calc["factor_dia_extra"]),
        "horas_extras": float(calc["horas_extras"]),
        "factor_hora_extra": float(calc["factor_hora_extra"]),
        "dias_no_trabajados": float(calc["dias_no_trabajados"]),
        "monto_prorrateado_usd": redondear_usd(calc["monto_prorrateado_usd"]),
        "monto_dias_extras_usd": redondear_usd(calc["monto_dias_extras_usd"]),
        "monto_horas_extras_usd": redondear_usd(calc["monto_horas_extras_usd"]),
        "monto_descuento_faltas_usd": redondear_usd(calc["monto_descuento_faltas_usd"]),
        "monto_descuento_adelantos_usd": redondear_usd(calc["monto_descuento_adelantos_usd"]),
        "sueldo_quincenal_asignado": redondear_usd(calc["sueldo_bruto_ajustado_usd"]),
        "sueldo_neto_quincena_usd": redondear_usd(calc["sueldo_neto_quincena_usd"]),
        "total_pagado_quincena": redondear_usd(total_pagado),
        "faltante_sueldo": redondear_usd(calc["faltante_sueldo"]),
        "adelantos_pendientes": redondear_usd(adelantos_pendientes),
        "quincena_pagada_completa": calc["quincena_pagada_completa"],
        "pagos_previos": pagos_previos,
    }


@enrutador.get("/nomina/estado-quincena")
def obtener_estado_quincena_empleado(
    empleado_id: int = Query(..., gt=0),
    quincena: str | None = Query(default=None),
    dias_laborados_prorrateo: Decimal | None = Query(default=None, ge=0, le=30),
    dias_extras: Decimal = Query(default=Decimal("0.00"), ge=0, le=30),
    factor_dia_extra: Decimal = Query(default=Decimal("1.00"), gt=0, le=5),
    horas_extras: Decimal = Query(default=Decimal("0.00"), ge=0, le=200),
    factor_hora_extra: Decimal = Query(default=Decimal("1.50"), gt=0, le=5),
    dias_no_trabajados: Decimal = Query(default=Decimal("0.00"), ge=0, le=30),
    descuento_adelantos_usd: Decimal = Query(default=Decimal("0.00"), ge=0),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    emp = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .filter(NominaEmpleado.id == empleado_id)
        .first()
    )
    if emp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ficha de empleado no encontrada.")
    return _calcular_estado_quincena_empleado(
        bd,
        emp,
        quincena=quincena,
        dias_laborados_prorrateo=dias_laborados_prorrateo,
        dias_extras=dias_extras,
        factor_dia_extra=factor_dia_extra,
        horas_extras=horas_extras,
        factor_hora_extra=factor_hora_extra,
        dias_no_trabajados=dias_no_trabajados,
        descuento_adelantos_usd=descuento_adelantos_usd,
    )


@enrutador.get("/nomina/deudas-empleados")
def listar_deudas_y_adelantos_empleados(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Relación completa de adelantos y préstamos otorgados, descontados y saldo pendiente por empleado."""
    from app.modelos_finanzas import CuentaPorCobrar, TipoCuentaPorCobrar

    empleados = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .filter(NominaEmpleado.activo.is_(True))
        .order_by(NominaEmpleado.id.asc())
        .all()
    )
    todas_cxc = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente))
        .filter(CuentaPorCobrar.tipo == TipoCuentaPorCobrar.CLIENTE.value)
        .order_by(CuentaPorCobrar.id.desc())
        .all()
    )
    cxc_personal = [
        c
        for c in todas_cxc
        if "[PRÉSTAMO EMPLEADO]" in (c.observaciones or "").upper()
        or "[PRESTAMO EMPLEADO]" in (c.observaciones or "").upper()
        or "[ADELANTO SUELDO]" in (c.observaciones or "").upper()
    ]

    resultado: list[dict[str, Any]] = []
    for emp in empleados:
        emp_nombre = (emp.usuario.nombre if emp.usuario else "").strip()
        nom_low = emp_nombre.lower()
        ced_low = (emp.cedula or "").strip().lower()

        propias: list[CuentaPorCobrar] = []
        for c in cxc_personal:
            cli_nom = (c.cliente.nombre if c.cliente else "").strip().lower()
            obs_low = (c.observaciones or "").lower()
            if (
                (nom_low and (cli_nom == nom_low or nom_low in obs_low))
                or (ced_low and len(ced_low) >= 4 and ced_low in obs_low)
            ):
                propias.append(c)

        total_otorgado = sum((Decimal(str(c.monto_original_usd or 0)) for c in propias), Decimal("0.00"))
        saldo_pend = sum(
            (
                Decimal(str(c.saldo_pendiente_usd or 0))
                for c in propias
                if c.estado == EstadoCuentaPorCobrar.PENDIENTE.value
            ),
            Decimal("0.00"),
        )
        total_descontado = max(Decimal("0.00"), total_otorgado - saldo_pend)

        historial: list[dict[str, Any]] = []
        for c in propias:
            orig = Decimal(str(c.monto_original_usd or 0))
            pend = Decimal(str(c.saldo_pendiente_usd or 0)) if c.estado == EstadoCuentaPorCobrar.PENDIENTE.value else Decimal("0.00")
            desc = max(Decimal("0.00"), orig - pend)
            pago_rel = (
                bd.query(Pago.id)
                .filter(
                    Pago.tipo_documento == TipoDocumentoPago.NOMINA.value,
                    Pago.referencia == (c.nro_nota_anterior or ""),
                )
                .order_by(Pago.id.desc())
                .first()
            )
            historial.append(
                {
                    "cxc_id": c.id,
                    "fecha": c.fecha_venta_original.isoformat() if c.fecha_venta_original else None,
                    "tipo": "PRESTAMO" if "PRÉSTAMO" in (c.observaciones or "").upper() or "PRESTAMO" in (c.observaciones or "").upper() else "ADELANTO_SUELDO",
                    "referencia": c.nro_nota_anterior or f"ADL-{c.id}",
                    "monto_original_usd": redondear_usd(orig),
                    "descontado_usd": redondear_usd(desc),
                    "saldo_pendiente_usd": redondear_usd(pend),
                    "estado": c.estado,
                    "observaciones": c.observaciones or "",
                    "pago_egreso_id": pago_rel[0] if pago_rel else None,
                }
            )

        resultado.append(
            {
                "empleado_id": emp.id,
                "usuario_id": emp.usuario_id,
                "empleado_nombre": emp_nombre or f"Empleado #{emp.id}",
                "cedula": emp.cedula or "",
                "cargo": emp.cargo or "",
                "sucursal": emp.sucursal.nombre if emp.sucursal else "General",
                "total_adelantos_otorgados_usd": redondear_usd(total_otorgado),
                "total_descontado_usd": redondear_usd(total_descontado),
                "saldo_pendiente_usd": redondear_usd(saldo_pend),
                "historial": historial,
            }
        )

    resultado.sort(key=lambda x: (-x["saldo_pendiente_usd"], -x["total_adelantos_otorgados_usd"], x["empleado_nombre"]))
    return resultado


class NominaPagoRapidoEntrada(BaseModel):
    empleado_id: int
    tipo_pago: Literal["QUINCENA", "ADELANTO", "ADELANTO_SUELDO", "PRESTAMO"] = "QUINCENA"
    quincena: str | None = Field(default=None, max_length=20)
    monto_usd: Decimal | None = Field(default=None, gt=0)
    monto_bs: Decimal | None = Field(default=None, gt=0)
    tipo_tasa: Literal["USDT", "BCV_USD", "BCV_EUR", "MANUAL"] | None = None
    tasa_aplicada: Decimal | None = Field(default=None, gt=0)
    descuento_deuda_usd: Decimal = Field(default=Decimal("0"), ge=0)
    dias_laborados_prorrateo: Decimal | None = Field(default=None, ge=0, le=30)
    dias_extras: Decimal = Field(default=Decimal("0.00"), ge=0, le=30)
    factor_dia_extra: Decimal = Field(default=Decimal("1.00"), gt=0, le=5)
    horas_extras: Decimal = Field(default=Decimal("0.00"), ge=0, le=200)
    factor_hora_extra: Decimal = Field(default=Decimal("1.50"), gt=0, le=5)
    dias_no_trabajados: Decimal = Field(default=Decimal("0.00"), ge=0, le=30)
    detalle_novedades: str = Field(default="", max_length=1000)
    instrumento_id: int
    referencia_pago: str = Field(default="", max_length=120)
    fecha_pago: date | None = None
    notas: str = Field(default="", max_length=500)


@enrutador.post("/nomina/pago-rapido", status_code=status.HTTP_201_CREATED)
@enrutador.post("/nomina/pagos", status_code=status.HTTP_201_CREATED)
def registrar_pago_rapido_nomina(
    datos: NominaPagoRapidoEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Pago rápido de Nómina Quincenal (con descuento total/parcial de préstamos o adelantos),
    Adelanto de Sueldo o Préstamo al Personal alimentado desde `NominaEmpleado`:
    - QUINCENA: registra Pago(EGRESO/NOMINA) por el neto desembolsado, aplica descuento FIFO
      a CxC del empleado si `descuento_deuda_usd > 0`, crea período+recibo PDF y asiento
      balanceado (Debe 6.2.02 = bruto / Haber 1.1.01 = neto + Haber 1.1.02 = descuento).
    - ADELANTO / PRESTAMO: registra Pago(EGRESO/NOMINA), crea CxC `[ADELANTO SUELDO]` o
      `[PRÉSTAMO EMPLEADO]` al colaborador y asiento balanceado (Debe 1.1.02 / Haber 1.1.01).
    """
    from sqlalchemy import func as _func
    from app.modelos_finanzas import (
        CuentaPorCobrar,
        EstadoCuentaPorCobrar,
        TipoCuentaPorCobrar,
    )
    from app.modelos_logistica import Tercero, TipoTercero
    from app.servicios.contabilidad_service import asegurar_plan_cuentas, registrar_asiento

    asegurar_plan_cuentas(bd)
    emp = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .filter(NominaEmpleado.id == datos.empleado_id, NominaEmpleado.activo.is_(True))
        .first()
    )
    if emp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ficha de empleado no encontrada o inactiva.",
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
    validar_instrumento_liquido(inst, "el pago rápido de nómina, adelanto o préstamo")

    tipo_pago_norm = "ADELANTO" if datos.tipo_pago == "ADELANTO_SUELDO" else datos.tipo_pago
    fecha_op = datos.fecha_pago or obtener_fecha_hoy()
    q_cod, f_ini_q, f_fin_q, q_label = _parsear_quincena(datos.quincena, fecha_op)
    emp_nombre = emp.usuario.nombre if emp.usuario else f"Empleado #{emp.id}"

    estado_q = _calcular_estado_quincena_empleado(
        bd,
        emp,
        quincena=q_cod,
        fecha_ref=fecha_op,
        dias_laborados_prorrateo=datos.dias_laborados_prorrateo,
        dias_extras=datos.dias_extras,
        factor_dia_extra=datos.factor_dia_extra,
        horas_extras=datos.horas_extras,
        factor_hora_extra=datos.factor_hora_extra,
        dias_no_trabajados=datos.dias_no_trabajados,
        descuento_adelantos_usd=datos.descuento_deuda_usd,
    )
    faltante_q = Decimal(str(estado_q["faltante_sueldo"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    tasa_bcv, tasa_bcv_eur, tasa_usdt = _tasas_3_dia(bd, fecha_op)
    es_bs = inst.moneda == MonedaInstrumento.BS.value
    tipo_tasa_ef: str | None = None
    tasa_usada = Decimal("0")
    if es_bs:
        tipo_tasa_ef = datos.tipo_tasa or ("USDT" if tipo_pago_norm in ("ADELANTO", "PRESTAMO") else "BCV_USD")
        if datos.tasa_aplicada is not None and datos.tasa_aplicada > Decimal("0"):
            tasa_usada = datos.tasa_aplicada
        elif tipo_tasa_ef == "USDT":
            tasa_usada = tasa_usdt or tasa_bcv
        elif tipo_tasa_ef == "BCV_EUR":
            tasa_usada = tasa_bcv_eur or tasa_bcv
        else:
            tasa_usada = tasa_bcv or tasa_usdt

    if tipo_pago_norm == "QUINCENA":
        if estado_q["quincena_pagada_completa"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"La quincena {q_label} ({q_cod}) ya está pagada al 100% para {emp_nombre}. "
                    "Solo puedes registrar un ADELANTO_SUELDO o seleccionar la siguiente quincena."
                ),
            )
        if datos.monto_usd is not None:
            monto_bruto_usd = datos.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif es_bs and datos.monto_bs is not None and tasa_usada > Decimal("0"):
            monto_bruto_usd = (datos.monto_bs / tasa_usada).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif faltante_q > Decimal("0.00"):
            monto_bruto_usd = faltante_q
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El empleado tiene sueldo/bono en $0.00; indica el monto a pagar.",
            )
        if (
            Decimal(str(estado_q["sueldo_quincenal_asignado"])) > Decimal("0.00")
            and monto_bruto_usd > faltante_q + Decimal("0.01")
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El monto (${monto_bruto_usd:.2f}) excede el faltante de sueldo de {q_label} "
                    f"(${faltante_q:.2f}). Si deseas entregar dinero adicional, regístralo como ADELANTO_SUELDO."
                ),
            )
    else:
        if datos.monto_usd is not None:
            monto_bruto_usd = datos.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif es_bs and datos.monto_bs is not None and tasa_usada > Decimal("0"):
            monto_bruto_usd = (datos.monto_bs / tasa_usada).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            et_req = "préstamo al personal" if tipo_pago_norm == "PRESTAMO" else "adelanto de sueldo"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Indica el monto en USD o en Bs del {et_req}.",
            )

    descuento_usd = Decimal("0.00")
    deudas_emp: list[Any] = []
    if tipo_pago_norm == "QUINCENA" and datos.descuento_deuda_usd > Decimal("0"):
        descuento_usd = datos.descuento_deuda_usd.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if descuento_usd > monto_bruto_usd:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El descuento (${descuento_usd:.2f}) no puede superar el monto "
                    f"de la quincena (${monto_bruto_usd:.2f})."
                ),
            )
        deudas_emp = _obtener_deudas_empleado_cxc(bd, emp_nombre, emp.cedula or "")
        saldo_deuda_total = sum(
            (Decimal(str(d.saldo_pendiente_usd or 0)) for d in deudas_emp), Decimal("0.00")
        )
        if descuento_usd > saldo_deuda_total:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El descuento (${descuento_usd:.2f}) excede la deuda pendiente "
                    f"del empleado (${saldo_deuda_total:.2f})."
                ),
            )

    neto_desembolsar_usd = (monto_bruto_usd - descuento_usd).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    if es_bs:
        if datos.monto_bs is not None and descuento_usd == Decimal("0.00"):
            monto_orig = datos.monto_bs.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif tasa_usada > Decimal("0"):
            monto_orig = (neto_desembolsar_usd * tasa_usada).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            monto_orig = neto_desembolsar_usd
        usd_real = (
            (monto_orig / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_usdt > Decimal("0")
            else neto_desembolsar_usd
        )
    else:
        monto_orig = neto_desembolsar_usd
        usd_real = neto_desembolsar_usd

    if tipo_pago_norm == "PRESTAMO":
        etiqueta = "Préstamo al personal"
        prefijo_cod = "PRE"
    elif tipo_pago_norm == "ADELANTO":
        etiqueta = "Adelanto de sueldo"
        prefijo_cod = "ADL"
    else:
        etiqueta = "Pago quincenal"
        prefijo_cod = "NOM"

    seq = bd.query(NominaPeriodo).count() + 1
    codigo_auto = f"{prefijo_cod}-{fecha_op.strftime('%Y%m%d')}-{seq:03d}"
    ref = datos.referencia_pago.strip() or codigo_auto

    pago_id: int | None = None
    if neto_desembolsar_usd > Decimal("0.00"):
        pago = Pago(
            venta_id=None,
            instrumento_id=inst.id,
            fecha=fecha_op,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.NOMINA.value,
            monto_moneda_origen=monto_orig,
            moneda=inst.moneda,
            tasa_bcv_dia=tasa_bcv,
            tasa_usdt_dia=tasa_usdt,
            tipo_tasa_referencia=tipo_tasa_ef if es_bs else None,
            tasa_referencia_aplicada=tasa_usada if es_bs and tasa_usada > 0 else None,
            equivalente_usdt=usd_real,
            usd_nominal=neto_desembolsar_usd,
            usd_real=usd_real,
            referencia=ref,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            nota=f"{etiqueta} · {q_cod} · {emp_nombre} ({emp.cedula or 'S/C'}) · {datos.notas.strip()}".strip(" ·"),
        )
        bd.add(pago)
        bd.flush()
        pago_id = pago.id

    recibo_id: int | None = None
    cxc_id: int | None = None
    nuevo_saldo_deuda_usd: Decimal | None = None

    if tipo_pago_norm == "QUINCENA":
        # Aplicar descuento FIFO a las deudas de préstamos/adelantos del empleado
        if descuento_usd > Decimal("0.00"):
            restante_desc = descuento_usd
            for d in deudas_emp:
                if restante_desc <= Decimal("0.00"):
                    break
                saldo_d = Decimal(str(d.saldo_pendiente_usd or 0))
                aplicar = min(saldo_d, restante_desc)
                nuevo_s = (saldo_d - aplicar).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                d.saldo_pendiente_usd = nuevo_s
                if nuevo_s <= Decimal("0.00"):
                    d.estado = EstadoCuentaPorCobrar.PAGADA.value
                restante_desc = (restante_desc - aplicar).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            nuevo_saldo_deuda_usd = sum(
                (Decimal(str(d.saldo_pendiente_usd or 0)) for d in deudas_emp), Decimal("0.00")
            )

        periodo = NominaPeriodo(
            codigo=codigo_auto,
            tipo_periodo="QUINCENAL",
            fecha_inicio=f_ini_q,
            fecha_fin=f_fin_q,
            estado="PAGADA",
            total_neto_usd=neto_desembolsar_usd,
            instrumento_id=inst.id,
            pago_egreso_id=pago_id,
            referencia_pago=ref,
            aprobado_por_id=usuario_actual.id,
            fecha_pago=fecha_op,
            notas=f"Quincena {q_cod} ({q_label})",
        )
        bd.add(periodo)
        bd.flush()

        monto_prorr_dec = Decimal(str(estado_q["monto_prorrateado_usd"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        monto_d_ext_dec = Decimal(str(estado_q["monto_dias_extras_usd"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        monto_h_ext_dec = Decimal(str(estado_q["monto_horas_extras_usd"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        monto_faltas_dec = Decimal(str(estado_q["monto_descuento_faltas_usd"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        hay_novedades = (
            bool(estado_q["es_prorrateado"])
            or monto_d_ext_dec > Decimal("0")
            or monto_h_ext_dec > Decimal("0")
            or monto_faltas_dec > Decimal("0")
        )
        if hay_novedades and monto_bruto_usd == Decimal(str(estado_q["sueldo_quincenal_asignado"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
            rec_salario_base = monto_prorr_dec
            rec_bonos = Decimal("0.00")
            rec_otros_ing = (monto_d_ext_dec + monto_h_ext_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rec_otras_ded = monto_faltas_dec
        else:
            sal_q = (Decimal(str(emp.salario_base_usd or 0)) / Decimal("2")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            bono_q = (Decimal(str(emp.bono_cestaticket_usd or 0)) / Decimal("2")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            rec_salario_base = sal_q if (sal_q + bono_q) == monto_bruto_usd else monto_bruto_usd
            rec_bonos = bono_q if (sal_q + bono_q) == monto_bruto_usd else Decimal("0.00")
            rec_otros_ing = Decimal("0.00")
            rec_otras_ded = Decimal("0.00")

        recibo = NominaRecibo(
            periodo_id=periodo.id,
            empleado_id=emp.id,
            usuario_id=emp.usuario_id,
            salario_base_usd=rec_salario_base,
            bonos_usd=rec_bonos,
            otros_ingresos_usd=rec_otros_ing,
            adelantos_usd=descuento_usd,
            deduccion_ivss_usd=Decimal("0.00"),
            deduccion_faov_usd=Decimal("0.00"),
            deduccion_rpe_usd=Decimal("0.00"),
            otras_deducciones_usd=rec_otras_ded,
            neto_pagar_usd=neto_desembolsar_usd,
            comisiones_informativas_usd=Decimal("0.00"),
            dias_base_quincena=int(estado_q["dias_base_quincena"]),
            dias_laborados_prorrateo=Decimal(str(estado_q["dias_laborados_prorrateo"])),
            dias_extras=Decimal(str(estado_q["dias_extras"])),
            factor_dia_extra=Decimal(str(estado_q["factor_dia_extra"])),
            horas_extras=Decimal(str(estado_q["horas_extras"])),
            factor_hora_extra=Decimal(str(estado_q["factor_hora_extra"])),
            dias_no_trabajados=Decimal(str(estado_q["dias_no_trabajados"])),
            monto_prorrateado_usd=monto_prorr_dec,
            monto_dias_extras_usd=monto_d_ext_dec,
            monto_horas_extras_usd=monto_h_ext_dec,
            monto_descuento_faltas_usd=monto_faltas_dec,
            sueldo_neto_quincena_usd=Decimal(str(estado_q["sueldo_quincenal_asignado"])),
            detalle_novedades=datos.detalle_novedades.strip(),
            notas=datos.notas.strip()
            or (
                f"Pago quincenal ({ref}) · Descuento préstamo/adelanto ${float(descuento_usd):.2f}"
                if descuento_usd > 0
                else f"Pago quincenal rápido ({ref})"
            ),
        )
        bd.add(recibo)
        bd.flush()
        recibo_id = recibo.id

        lineas_qnc: list[dict[str, Any]] = [
            {
                "codigo_cuenta": "6.2.02",
                "debe_usd": monto_bruto_usd,
                "descripcion": f"Pago quincenal · {emp_nombre}",
            }
        ]
        if neto_desembolsar_usd > Decimal("0.00"):
            lineas_qnc.append(
                {
                    "codigo_cuenta": "1.1.01",
                    "haber_usd": neto_desembolsar_usd,
                    "descripcion": f"Desembolso {inst.nombre} ({ref})",
                }
            )
        if descuento_usd > Decimal("0.00"):
            lineas_qnc.append(
                {
                    "codigo_cuenta": "1.1.02",
                    "haber_usd": descuento_usd,
                    "descripcion": f"Descuento préstamo/adelanto · {emp_nombre}",
                }
            )
        registrar_asiento(
            bd,
            fecha=fecha_op,
            referencia=ref,
            modulo_origen="NOMINA",
            entidad_id=periodo.id,
            descripcion=f"Pago quincenal {emp_nombre} ({codigo_auto})",
            lineas=lineas_qnc,
            creado_por_id=usuario_actual.id,
        )
    else:
        # ADELANTO o PRESTAMO: crear CxC al empleado + asiento 1.1.02 / 1.1.01
        tercero = (
            bd.query(Tercero)
            .filter(_func.lower(Tercero.nombre) == emp_nombre.lower())
            .first()
        )
        if tercero is None:
            tercero = Tercero(
                nombre=emp_nombre,
                tipo=TipoTercero.CLIENTE.value,
                rif_cedula=emp.cedula or "",
                activo=True,
            )
            bd.add(tercero)
            bd.flush()

        suc_id_emp = emp.sucursal_id or (emp.usuario.sucursal_id if emp.usuario else None)
        if suc_id_emp is None:
            suc_prim = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            suc_id_emp = suc_prim.id if suc_prim else 1

        tag_obs = "[PRÉSTAMO EMPLEADO]" if datos.tipo_pago == "PRESTAMO" else "[ADELANTO SUELDO]"
        cxc = CuentaPorCobrar(
            venta_id=None,
            sucursal_id=suc_id_emp,
            tipo=TipoCuentaPorCobrar.CLIENTE.value,
            cliente_id=tercero.id,
            nro_nota_anterior=ref,
            cashea_numero_orden="",
            fecha_venta_original=fecha_op,
            fecha_vencimiento=None,
            monto_original_usd=monto_bruto_usd,
            neto_esperado_usd=monto_bruto_usd,
            saldo_pendiente_usd=monto_bruto_usd,
            moneda_entrega=inst.moneda,
            monto_bs=monto_orig if es_bs else None,
            tipo_tasa=tipo_tasa_ef if es_bs else None,
            tasa_aplicada=tasa_usada if es_bs and tasa_usada > 0 else None,
            observaciones=f"{tag_obs} {emp_nombre} ({emp.cedula or 'S/C'}) · {datos.notas.strip()}".strip(" ·"),
            estado=EstadoCuentaPorCobrar.PENDIENTE.value,
        )
        bd.add(cxc)
        bd.flush()
        cxc_id = cxc.id

        registrar_asiento(
            bd,
            fecha=fecha_op,
            referencia=ref,
            modulo_origen="NOMINA_PRESTAMO" if datos.tipo_pago == "PRESTAMO" else "NOMINA_ADELANTO",
            entidad_id=cxc.id,
            descripcion=f"{etiqueta} · {emp_nombre} ({ref})",
            lineas=[
                {
                    "codigo_cuenta": "1.1.02",
                    "debe_usd": monto_bruto_usd,
                    "descripcion": f"{etiqueta} a descontar · {emp_nombre}",
                },
                {
                    "codigo_cuenta": "1.1.01",
                    "haber_usd": monto_bruto_usd,
                    "descripcion": f"Desembolso {inst.nombre} ({ref})",
                },
            ],
            creado_por_id=usuario_actual.id,
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        f"PAGO_RAPIDO_{datos.tipo_pago}",
        ref,
        {},
        {
            "empleado": emp_nombre,
            "cedula": emp.cedula,
            "tipo_pago": datos.tipo_pago,
            "monto_bruto_usd": float(monto_bruto_usd),
            "descuento_deuda_usd": float(descuento_usd),
            "neto_desembolsado_usd": float(neto_desembolsar_usd),
            "instrumento": inst.nombre,
            "pago_egreso_id": pago_id,
            "recibo_id": recibo_id,
            "cxc_id": cxc_id,
        },
    )
    bd.commit()
    return {
        "mensaje": f"{etiqueta} registrado para {emp_nombre} (Neto: ${float(neto_desembolsar_usd):.2f}).",
        "tipo_pago": tipo_pago_norm,
        "quincena": q_cod,
        "etiqueta_quincena": q_label,
        "empleado_nombre": emp_nombre,
        "cedula": emp.cedula,
        "monto_usd": redondear_usd(neto_desembolsar_usd),
        "monto_bruto_usd": redondear_usd(monto_bruto_usd),
        "descuento_deuda_usd": redondear_usd(descuento_usd),
        "nuevo_saldo_deuda_usd": redondear_usd(nuevo_saldo_deuda_usd) if nuevo_saldo_deuda_usd is not None else None,
        "monto_origen": redondear_usd(monto_orig),
        "moneda": inst.moneda,
        "moneda_entrega": inst.moneda,
        "monto_bs": float(monto_orig) if es_bs else None,
        "tipo_tasa": tipo_tasa_ef if es_bs else None,
        "tasa_aplicada": float(tasa_usada) if es_bs and tasa_usada > 0 else None,
        "tasa_usdt_dia": float(tasa_usdt) if tasa_usdt > 0 else None,
        "equivalente_usdt": redondear_usd(usd_real),
        "instrumento": inst.nombre,
        "referencia_pago": ref,
        "pago_egreso_id": pago_id,
        "recibo_id": recibo_id,
        "comprobante_id": pago_id or recibo_id,
        "cxc_id": cxc_id,
        "dias_laborados_prorrateo": estado_q["dias_laborados_prorrateo"],
        "monto_prorrateado_usd": estado_q["monto_prorrateado_usd"],
        "monto_dias_extras_usd": estado_q["monto_dias_extras_usd"],
        "monto_horas_extras_usd": estado_q["monto_horas_extras_usd"],
        "monto_descuento_faltas_usd": estado_q["monto_descuento_faltas_usd"],
        "sueldo_neto_quincena_usd": estado_q["sueldo_neto_quincena_usd"],
    }


@enrutador.get("/nomina/pagos/{pago_id}/comprobante-pdf")
def descargar_comprobante_pdf_pago_nomina(
    pago_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """
    Genera el comprobante PDF imprimible con firma de recibido para cualquier pago de nómina
    o adelanto de sueldo. Acepta tanto `Pago.id` como `NominaRecibo.id`.
    """
    ahora_ccs = datetime.now(ZoneInfo("America/Caracas")).strftime("%d/%m/%Y %I:%M %p")

    # 1. Buscar primero por Pago.id -> asociado a un NominaPeriodo o a un Adelanto/Préstamo
    pago = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento))
        .filter(Pago.id == pago_id, Pago.tipo_documento == TipoDocumentoPago.NOMINA.value)
        .first()
    )

    recibo: NominaRecibo | None = None
    if pago is not None:
        periodo_por_pago = (
            bd.query(NominaPeriodo)
            .options(joinedload(NominaPeriodo.instrumento), joinedload(NominaPeriodo.recibos))
            .filter(NominaPeriodo.pago_egreso_id == pago.id)
            .first()
        )
        if periodo_por_pago is not None and periodo_por_pago.recibos:
            recibo = (
                bd.query(NominaRecibo)
                .options(
                    joinedload(NominaRecibo.periodo).joinedload(NominaPeriodo.instrumento),
                    joinedload(NominaRecibo.empleado).joinedload(NominaEmpleado.sucursal),
                    joinedload(NominaRecibo.usuario),
                )
                .filter(NominaRecibo.id == periodo_por_pago.recibos[0].id)
                .first()
            )
    else:
        # Fallback: permitir pasar directamente recibo_id
        recibo = (
            bd.query(NominaRecibo)
            .options(
                joinedload(NominaRecibo.periodo).joinedload(NominaPeriodo.instrumento),
                joinedload(NominaRecibo.empleado).joinedload(NominaEmpleado.sucursal),
                joinedload(NominaRecibo.usuario),
            )
            .filter(NominaRecibo.id == pago_id)
            .first()
        )

    if recibo is not None:
        per = recibo.periodo
        emp = recibo.empleado
        emp_nombre = recibo.usuario.nombre if recibo.usuario else f"Empleado #{emp.id}"
        q_cod, _fi, _ff, q_label = _parsear_quincena(None, per.fecha_inicio)
        estado_q = _calcular_estado_quincena_empleado(bd, emp, quincena=q_cod, fecha_ref=per.fecha_inicio)
        bruto_rec = (
            Decimal(str(recibo.salario_base_usd or 0))
            + Decimal(str(recibo.bonos_usd or 0))
            + Decimal(str(recibo.otros_ingresos_usd or 0))
            - Decimal(str(recibo.otras_deducciones_usd or 0))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        pagos_previos = max(
            Decimal("0.00"),
            Decimal(str(estado_q["total_pagado_quincena"])) - bruto_rec,
        )
        rec_monto_prorr = Decimal(str(getattr(recibo, "monto_prorrateado_usd", 0) or 0))
        rec_dias_lab = Decimal(str(getattr(recibo, "dias_laborados_prorrateo", 15) or 15))
        pdf_bytes = generar_pdf_comprobante_nomina(
            correlativo=per.codigo or f"NOM-{recibo.id:04d}",
            tipo_comprobante="PAGO DE NÓMINA",
            quincena_etiqueta=f"{q_label} ({q_cod})",
            fecha_hora_caracas=ahora_ccs,
            empleado_nombre=emp_nombre,
            empleado_cedula=emp.cedula or "",
            empleado_cargo=emp.cargo or "",
            empleado_rol=recibo.usuario.rol if recibo.usuario else "",
            sucursal_nombre=emp.sucursal.nombre if emp.sucursal else "General",
            sueldo_quincenal_asignado=Decimal(str(estado_q["sueldo_quincenal_asignado"])),
            pagos_previos_quincena=pagos_previos,
            monto_bruto_operacion=bruto_rec,
            descuento_adelanto_aplicado=Decimal(str(recibo.adelantos_usd or 0)),
            monto_neto_pagado=Decimal(str(recibo.neto_pagar_usd or 0)),
            faltante_sueldo_restante=Decimal(str(estado_q["faltante_sueldo"])),
            deuda_pendiente_actual=Decimal(str(estado_q["adelantos_pendientes"])),
            instrumento_nombre=(per.instrumento.nombre if per.instrumento else (pago.instrumento.nombre if pago and pago.instrumento else "Caja / Banco")),
            referencia_pago=per.referencia_pago or (pago.referencia if pago else ""),
            notas=recibo.notas or "",
            sueldo_base_mensual=Decimal(str(emp.salario_base_usd or 0)),
            dias_laborados_prorrateo=rec_dias_lab if rec_monto_prorr > Decimal("0") else None,
            es_prorrateado=bool(estado_q.get("es_prorrateado")) or rec_dias_lab != Decimal("15.00"),
            motivo_prorrateo=str(estado_q.get("motivo_prorrateo") or ""),
            monto_prorrateado_usd=rec_monto_prorr if rec_monto_prorr > Decimal("0") else None,
            dias_extras=Decimal(str(getattr(recibo, "dias_extras", 0) or 0)),
            factor_dia_extra=Decimal(str(getattr(recibo, "factor_dia_extra", 1) or 1)),
            monto_dias_extras_usd=Decimal(str(getattr(recibo, "monto_dias_extras_usd", 0) or 0)),
            horas_extras=Decimal(str(getattr(recibo, "horas_extras", 0) or 0)),
            factor_hora_extra=Decimal(str(getattr(recibo, "factor_hora_extra", Decimal("1.50")) or Decimal("1.50"))),
            monto_horas_extras_usd=Decimal(str(getattr(recibo, "monto_horas_extras_usd", 0) or 0)),
            dias_no_trabajados=Decimal(str(getattr(recibo, "dias_no_trabajados", 0) or 0)),
            monto_descuento_faltas_usd=Decimal(str(getattr(recibo, "monto_descuento_faltas_usd", 0) or 0)),
            detalle_novedades=str(getattr(recibo, "detalle_novedades", "") or ""),
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="Comprobante_{per.codigo or recibo.id}.pdf"'},
        )

    if pago is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pago o recibo de nómina no encontrado.")

    # Es un pago de ADELANTO DE SUELDO o PRÉSTAMO AL PERSONAL
    es_prestamo = "préstamo" in (pago.nota or "").lower() or "prestamo" in (pago.nota or "").lower()
    tipo_comp = "PRÉSTAMO AL PERSONAL" if es_prestamo else "ADELANTO DE SUELDO"
    q_cod, _fi, _ff, q_label = _parsear_quincena(None, pago.fecha)

    # Intentar localizar al empleado por nombre/cédula en la nota
    emp_match: NominaEmpleado | None = None
    nota_low = (pago.nota or "").lower()
    for candidato in (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .all()
    ):
        nom_c = (candidato.usuario.nombre if candidato.usuario else "").strip().lower()
        ced_c = (candidato.cedula or "").strip().lower()
        if (nom_c and nom_c in nota_low) or (ced_c and len(ced_c) >= 4 and ced_c in nota_low):
            emp_match = candidato
            break

    emp_nombre = emp_match.usuario.nombre if (emp_match and emp_match.usuario) else "Colaborador"
    emp_ced = emp_match.cedula if emp_match else ""
    emp_cargo = emp_match.cargo if emp_match else ""
    emp_rol = emp_match.usuario.rol if (emp_match and emp_match.usuario) else ""
    suc_nom = emp_match.sucursal.nombre if (emp_match and emp_match.sucursal) else "General"

    sueldo_q = Decimal("0.00")
    faltante_q = Decimal("0.00")
    deuda_act = Decimal(str(pago.usd_nominal or 0))
    if emp_match is not None:
        estado_q = _calcular_estado_quincena_empleado(bd, emp_match, quincena=q_cod, fecha_ref=pago.fecha)
        sueldo_q = Decimal(str(estado_q["sueldo_quincenal_asignado"]))
        faltante_q = Decimal(str(estado_q["faltante_sueldo"]))
        deuda_act = Decimal(str(estado_q["adelantos_pendientes"]))

    correl = f"NOM-{pago.id:04d}"
    pdf_bytes = generar_pdf_comprobante_nomina(
        correlativo=correl,
        tipo_comprobante=tipo_comp,
        quincena_etiqueta=f"{q_label} ({q_cod})",
        fecha_hora_caracas=ahora_ccs,
        empleado_nombre=emp_nombre,
        empleado_cedula=emp_ced,
        empleado_cargo=emp_cargo,
        empleado_rol=emp_rol,
        sucursal_nombre=suc_nom,
        sueldo_quincenal_asignado=sueldo_q,
        pagos_previos_quincena=Decimal("0.00"),
        monto_bruto_operacion=Decimal(str(pago.usd_nominal or 0)),
        descuento_adelanto_aplicado=Decimal("0.00"),
        monto_neto_pagado=Decimal(str(pago.usd_nominal or 0)),
        faltante_sueldo_restante=faltante_q,
        deuda_pendiente_actual=deuda_act,
        instrumento_nombre=pago.instrumento.nombre if pago.instrumento else "Caja / Banco",
        referencia_pago=pago.referencia or correl,
        notas=pago.nota or "",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Comprobante_{correl}.pdf"'},
    )


@enrutador.get("/nomina/recibos/{recibo_id}/pdf")
def descargar_pdf_recibo_nomina(
    recibo_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    recibo = (
        bd.query(NominaRecibo)
        .options(
            joinedload(NominaRecibo.periodo),
            joinedload(NominaRecibo.empleado),
            joinedload(NominaRecibo.usuario),
        )
        .filter(NominaRecibo.id == recibo_id)
        .first()
    )
    if recibo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recibo de nómina no encontrado.")
    pdf_bytes = generar_pdf_recibo_nomina(recibo, recibo.periodo, recibo.empleado)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Recibo_{recibo.periodo.codigo}_{recibo.id}.pdf"'},
    )


# =====================================================================
# 4. CONCILIACIÓN BANCARIA AVANZADA
# =====================================================================

@enrutador.get("/conciliacion/partidas")
def listar_partidas_conciliacion(
    instrumento_id: int | None = Query(default=None),
    estado: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = (
        bd.query(ConciliacionBancaria)
        .options(joinedload(ConciliacionBancaria.instrumento), joinedload(ConciliacionBancaria.conciliado_por))
        .order_by(ConciliacionBancaria.fecha_movimiento.desc(), ConciliacionBancaria.id.desc())
    )
    if instrumento_id is not None:
        q = q.filter(ConciliacionBancaria.instrumento_id == instrumento_id)
    if estado:
        q = q.filter(ConciliacionBancaria.estado == estado.upper())
    partidas = q.limit(300).all()

    # Detectar partidas EN_TRANSITO (están en pagos del sistema sin conciliar para ese instrumento)
    q_tr = bd.query(Pago).filter(Pago.anulado.is_(False), Pago.conciliado.is_(False))
    if instrumento_id is not None:
        q_tr = q_tr.filter(Pago.instrumento_id == instrumento_id)
    en_transito = q_tr.order_by(Pago.fecha.desc()).limit(100).all()

    return {
        "partidas": [
            {
                "id": p.id,
                "lote_codigo": p.lote_codigo,
                "instrumento_id": p.instrumento_id,
                "instrumento": p.instrumento.nombre if p.instrumento else "",
                "fecha_movimiento": p.fecha_movimiento.isoformat(),
                "referencia": p.referencia,
                "descripcion": p.descripcion,
                "monto_banco": redondear_usd(p.monto_banco),
                "tipo_movimiento": p.tipo_movimiento,
                "estado": p.estado,
                "pago_id": p.pago_id,
                "tesoreria_id": p.tesoreria_id,
                "conciliado_por": p.conciliado_por.nombre if p.conciliado_por else None,
            }
            for p in partidas
        ],
        "en_transito": [
            {
                "pago_id": pg.id,
                "fecha": pg.fecha.isoformat(),
                "referencia": pg.referencia,
                "tipo_movimiento": pg.tipo_movimiento,
                "monto_moneda_origen": redondear_usd(pg.monto_moneda_origen),
                "moneda": pg.moneda,
                "nota": pg.nota,
            }
            for pg in en_transito
        ],
    }


@enrutador.patch("/conciliacion/partidas/{partida_id}")
def conciliar_partida_manual(
    partida_id: int,
    datos: ConciliacionManualEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    partida = bd.query(ConciliacionBancaria).filter(ConciliacionBancaria.id == partida_id).first()
    if partida is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Partida de conciliación no encontrada.")
    partida.estado = datos.estado
    if datos.pago_id is not None:
        pago = bd.query(Pago).filter(Pago.id == datos.pago_id).first()
        if pago:
            pago.conciliado = datos.estado == "CONCILIADO"
            partida.pago_id = pago.id
    if datos.tesoreria_id is not None:
        partida.tesoreria_id = datos.tesoreria_id
    partida.conciliado_por_id = usuario_actual.id
    partida.fecha_conciliacion = datetime.now(timezone.utc)
    bd.commit()
    return {"id": partida.id, "estado": partida.estado, "pago_id": partida.pago_id}


@enrutador.get("/conciliacion/pdf")
def descargar_pdf_conciliacion(
    instrumento_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(ConciliacionBancaria).order_by(ConciliacionBancaria.fecha_movimiento.desc())
    inst_nom = "Todas las cuentas"
    if instrumento_id is not None:
        q = q.filter(ConciliacionBancaria.instrumento_id == instrumento_id)
        inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == instrumento_id).first()
        if inst:
            inst_nom = inst.nombre
    partidas = q.limit(300).all()
    return Response(
        content=generar_pdf_conciliacion(partidas, inst_nom),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="Reporte_Conciliacion_Bancaria.pdf"'},
    )


# =====================================================================
# 5. AUDITORÍA INTERNA INMUTABLE
# =====================================================================

@enrutador.get("/auditoria")
def listar_auditoria(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    modulo: str | None = Query(default=None),
    accion: str | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("auditoria")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(AuditoriaSistema).order_by(AuditoriaSistema.id.desc())
    if modulo:
        q = q.filter(AuditoriaSistema.modulo == modulo.upper())
    if accion:
        q = q.filter(AuditoriaSistema.accion.ilike(f"%{accion.strip()}%"))
    if usuario_id is not None:
        q = q.filter(AuditoriaSistema.usuario_id == usuario_id)
    filas = q.limit(400).all()
    res = []
    for r in filas:
        f_reg = r.fecha.date() if r.fecha else None
        if fecha_inicio and f_reg and f_reg < fecha_inicio:
            continue
        if fecha_fin and f_reg and f_reg > fecha_fin:
            continue
        try:
            ant = json.loads(r.detalle_anterior_json or "{}")
        except Exception:
            ant = {}
        try:
            nvo = json.loads(r.detalle_nuevo_json or "{}")
        except Exception:
            nvo = {}
        res.append(
            {
                "id": r.id,
                "fecha": r.fecha.isoformat() if r.fecha else "",
                "usuario_id": r.usuario_id,
                "usuario_nombre": r.usuario_nombre,
                "usuario_rol": r.usuario_rol,
                "modulo": r.modulo,
                "accion": r.accion,
                "entidad_id": r.entidad_id,
                "detalle_anterior": ant,
                "detalle_nuevo": nvo,
            }
        )
    return res


@enrutador.get("/auditoria/exportar/{formato}")
def exportar_auditoria(
    formato: str,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    filas = bd.query(AuditoriaSistema).order_by(AuditoriaSistema.id.desc()).limit(500).all()
    if formato.lower() == "xlsx":
        return Response(
            content=generar_xlsx_auditoria(filas),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="Auditoria_Sistema_Tekio.xlsx"'},
        )
    if formato.lower() == "pdf":
        return Response(
            content=generar_pdf_auditoria(filas),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="Auditoria_Sistema_Tekio.pdf"'},
        )
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Formato debe ser xlsx o pdf.")


# =====================================================================
# 6. CARGA MASIVA ADMINISTRATIVA (.XLSX / .CSV)
# =====================================================================

@enrutador.get("/admin-plantillas/{flujo}")
def descargar_plantilla_admin(
    flujo: str,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
) -> Response:
    contenido = generar_plantilla_admin_xlsx(flujo)
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="plantilla_admin_{flujo}.xlsx"'},
    )


@enrutador.post("/admin-importar/preview")
async def preview_importacion_admin_endpoint(
    flujo: str = Form(...),
    instrumento_id: int | None = Form(default=None),
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    return previsualizar_importacion_admin(
        bd,
        flujo=flujo,
        contenido=contenido,
        nombre_archivo=archivo.filename or "archivo.xlsx",
        instrumento_id=instrumento_id,
    )


@enrutador.post("/admin-importar/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_importacion_admin_endpoint(
    flujo: str = Form(...),
    instrumento_id: int | None = Form(default=None),
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    return confirmar_importacion_admin_atomica(
        bd,
        flujo=flujo,
        contenido=contenido,
        nombre_archivo=archivo.filename or "archivo.xlsx",
        usuario=usuario_actual,
        instrumento_id=instrumento_id,
    )
