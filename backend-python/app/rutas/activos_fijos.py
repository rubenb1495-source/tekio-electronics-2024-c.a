from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import Field
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.permisos import Permiso, require_permiso
from app.core.validacion import ModeloEntradaLimpio as BaseModel
from app.modelos import Sucursal, TasaDiaria, Usuario
from app.modelos_activos_fijos import (
    ActivoFijo,
    ActivoFijoMovimiento,
    CATEGORIAS_ACTIVOS_FIJOS,
    ESTADOS_ACTIVOS_FIJOS,
)
from app.modelos_finanzas import (
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import redondear_usd
from app.servicios.admin_finanzas_export import _cabecera_pdf_admin
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import asegurar_plan_cuentas, registrar_asiento
from app.utils.tesoreria import validar_instrumento_liquido


enrutador = APIRouter(prefix="/api/activos-fijos", tags=["Inventario de Activos Fijos"])
ZONA_CARACAS = ZoneInfo("America/Caracas")

COLUMNAS_PLANTILLA: list[str] = [
    "sucursal_o_almacen",
    "ubicacion_interna",
    "codigo_activo (opcional)",
    "categoria",
    "descripcion",
    "marca",
    "modelo",
    "serial",
    "cantidad",
    "costo_unitario_usd",
    "estado",
    "fecha_adquisicion",
    "responsable",
    "observaciones",
]


def _d2(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _norm(txt: Any) -> str:
    s = str(txt or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def _generar_codigo_activo(bd: Session, reservados: set[str] | None = None) -> str:
    existentes = {r[0] for r in bd.query(ActivoFijo.codigo_activo).all() if r[0]}
    if reservados:
        existentes |= reservados
    n = len(existentes) + 1
    while True:
        cand = f"AF-{n:04d}"
        if cand not in existentes:
            return cand
        n += 1


def _resolver_sucursal(
    bd: Session,
    sucursal_id: int | None,
    sucursal_nombre: str | None,
) -> Sucursal:
    if sucursal_id is not None:
        s = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if s is not None:
            return s
    nom_q = _norm(sucursal_nombre)
    if nom_q:
        todas = bd.query(Sucursal).all()
        for s in todas:
            if _norm(s.nombre) == nom_q:
                return s
        for s in todas:
            if nom_q in _norm(s.nombre) or _norm(s.nombre) in nom_q:
                return s
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Sede o almacén no encontrado: '{sucursal_nombre or sucursal_id}'.",
    )


def _serializar_activo(af: ActivoFijo) -> dict[str, Any]:
    return {
        "id": af.id,
        "codigo_activo": af.codigo_activo,
        "sucursal_id": af.sucursal_id,
        "sucursal": af.sucursal or (af.sucursal_rel.nombre if af.sucursal_rel else ""),
        "ubicacion_interna": af.ubicacion_interna,
        "categoria": af.categoria,
        "descripcion": af.descripcion,
        "marca": af.marca,
        "modelo": af.modelo,
        "serial": af.serial,
        "cantidad": af.cantidad,
        "costo_unitario_usd": redondear_usd(af.costo_unitario_usd),
        "valor_total_usd": redondear_usd(af.valor_total_usd),
        "estado": af.estado,
        "fecha_adquisicion": af.fecha_adquisicion.isoformat() if af.fecha_adquisicion else None,
        "responsable": af.responsable,
        "es_apertura_inicial": bool(af.es_apertura_inicial),
        "observaciones": af.observaciones,
        "creado_en": af.creado_en.isoformat() if af.creado_en else None,
        "actualizado_en": af.actualizado_en.isoformat() if af.actualizado_en else None,
        "movimientos": [
            {
                "id": m.id,
                "tipo_movimiento": m.tipo_movimiento,
                "sucursal_origen": m.sucursal_origen,
                "sucursal_destino": m.sucursal_destino,
                "usuario": m.usuario.nombre if m.usuario else "",
                "motivo": m.motivo,
                "fecha": m.fecha.isoformat() if m.fecha else None,
            }
            for m in (af.movimientos or [])[:15]
        ],
    }


# =====================================================================
# ESQUEMAS PYDANTIC
# =====================================================================


class ActivoFijoCrearEntrada(BaseModel):
    codigo_activo: str = Field(default="", max_length=30)
    sucursal_id: int | None = None
    sucursal: str = Field(default="", max_length=120)
    ubicacion_interna: str = Field(default="", max_length=160)
    categoria: str = Field(default="MOBILIARIO_EQUIPO", max_length=40)
    descripcion: str = Field(min_length=2, max_length=255)
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(default="", max_length=100)
    serial: str = Field(default="", max_length=120)
    cantidad: int = Field(default=1, ge=1)
    costo_unitario_usd: Decimal = Field(default=Decimal("0"), ge=0)
    estado: str = Field(default="OPERATIVO", max_length=30)
    fecha_adquisicion: date | None = None
    responsable: str = Field(default="", max_length=160)
    es_apertura_inicial: bool = True
    forma_pago: Literal["CONTADO", "CREDITO"] = "CONTADO"
    instrumento_id: int | None = None
    referencia_pago: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=1000)


class ActivoFijoActualizarEntrada(BaseModel):
    ubicacion_interna: str | None = Field(default=None, max_length=160)
    categoria: str | None = Field(default=None, max_length=40)
    descripcion: str | None = Field(default=None, min_length=2, max_length=255)
    marca: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=100)
    serial: str | None = Field(default=None, max_length=120)
    cantidad: int | None = Field(default=None, ge=1)
    costo_unitario_usd: Decimal | None = Field(default=None, ge=0)
    estado: str | None = Field(default=None, max_length=30)
    fecha_adquisicion: date | None = None
    responsable: str | None = Field(default=None, max_length=160)
    observaciones: str | None = Field(default=None, max_length=1000)
    motivo: str = Field(default="", max_length=500)


class ActivoFijoTrasladarEntrada(BaseModel):
    sucursal_destino_id: int | None = None
    sucursal_destino: str = Field(default="", max_length=120)
    ubicacion_interna: str = Field(default="", max_length=160)
    responsable: str = Field(default="", max_length=160)
    motivo: str = Field(min_length=3, max_length=500)


class ActivoFijoImportarFila(BaseModel):
    sucursal_o_almacen: str
    ubicacion_interna: str = ""
    codigo_activo: str = ""
    categoria: str = "MOBILIARIO_EQUIPO"
    descripcion: str
    marca: str = ""
    modelo: str = ""
    serial: str = ""
    cantidad: int = Field(default=1, ge=1)
    costo_unitario_usd: Decimal = Field(default=Decimal("0"), ge=0)
    estado: str = "OPERATIVO"
    fecha_adquisicion: date | None = None
    responsable: str = ""
    observaciones: str = ""


class ActivoFijoImportarConfirmarEntrada(BaseModel):
    filas: list[ActivoFijoImportarFila] = Field(min_length=1)


# =====================================================================
# ENDPOINTS CRUD + TRASLADO
# =====================================================================


@enrutador.get("")
def listar_activos_fijos(
    sucursal: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    categoria: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    buscar: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sucursales_bd = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()

    q = (
        bd.query(ActivoFijo)
        .options(
            joinedload(ActivoFijo.sucursal_rel),
            joinedload(ActivoFijo.movimientos).joinedload(ActivoFijoMovimiento.usuario),
        )
        .order_by(ActivoFijo.id.desc())
    )
    if sucursal_id is not None:
        q = q.filter(ActivoFijo.sucursal_id == sucursal_id)
    elif sucursal and sucursal.strip():
        s_q = _norm(sucursal)
        ids_match = [s.id for s in sucursales_bd if _norm(s.nombre) == s_q or s_q in _norm(s.nombre)]
        if ids_match:
            q = q.filter((ActivoFijo.sucursal_id.in_(ids_match)) | (ActivoFijo.sucursal.ilike(f"%{sucursal.strip()}%")))
        else:
            q = q.filter(ActivoFijo.sucursal.ilike(f"%{sucursal.strip()}%"))
    if categoria and categoria.strip():
        q = q.filter(ActivoFijo.categoria == categoria.strip().upper())
    if estado and estado.strip():
        q = q.filter(ActivoFijo.estado == estado.strip().upper())

    filas = q.all()
    if buscar and buscar.strip():
        b = buscar.strip().lower()
        filas = [
            f
            for f in filas
            if b in (f.codigo_activo or "").lower()
            or b in (f.descripcion or "").lower()
            or b in (f.serial or "").lower()
            or b in (f.marca or "").lower()
            or b in (f.modelo or "").lower()
            or b in (f.ubicacion_interna or "").lower()
            or b in (f.responsable or "").lower()
        ]

    # Resumen global y por sucursal (todos los activos no desincorporados)
    todos_activos = bd.query(ActivoFijo).filter(ActivoFijo.estado != "DESINCORPORADO").all()
    por_suc: dict[str, dict[str, Any]] = {}
    for s in sucursales_bd:
        por_suc[s.nombre] = {
            "sucursal_id": s.id,
            "sucursal": s.nombre,
            "tipo": s.tipo,
            "cantidad_items": 0,
            "cantidad_unidades": 0,
            "valor_total_usd": Decimal("0.00"),
        }
    for af in todos_activos:
        nom = af.sucursal or "Sin sede"
        if nom not in por_suc:
            por_suc[nom] = {
                "sucursal_id": af.sucursal_id,
                "sucursal": nom,
                "tipo": "TIENDA",
                "cantidad_items": 0,
                "cantidad_unidades": 0,
                "valor_total_usd": Decimal("0.00"),
            }
        por_suc[nom]["cantidad_items"] += 1
        por_suc[nom]["cantidad_unidades"] += int(af.cantidad or 1)
        por_suc[nom]["valor_total_usd"] += Decimal(str(af.valor_total_usd or 0))

    resumen_sucursales = [
        {
            "sucursal_id": v["sucursal_id"],
            "sucursal": v["sucursal"],
            "tipo": v["tipo"],
            "cantidad_items": v["cantidad_items"],
            "cantidad_unidades": v["cantidad_unidades"],
            "valor_total_usd": redondear_usd(v["valor_total_usd"]),
        }
        for v in por_suc.values()
    ]

    total_unidades = sum(int(af.cantidad or 1) for af in todos_activos)
    total_valor = sum((Decimal(str(af.valor_total_usd or 0)) for af in todos_activos), Decimal("0.00"))

    return {
        "items": [_serializar_activo(f) for f in filas],
        "resumen_global": {
            "total_registros": len(todos_activos),
            "total_unidades": total_unidades,
            "valor_total_usd": redondear_usd(total_valor),
        },
        "resumen_por_sucursal": resumen_sucursales,
        "sucursales": [{"id": s.id, "nombre": s.nombre, "tipo": s.tipo} for s in sucursales_bd],
        "categorias": list(CATEGORIAS_ACTIVOS_FIJOS),
        "estados": list(ESTADOS_ACTIVOS_FIJOS),
    }


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_activo_fijo(
    datos: ActivoFijoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    asegurar_plan_cuentas(bd)
    suc = _resolver_sucursal(bd, datos.sucursal_id, datos.sucursal)

    cat = datos.categoria.strip().upper()
    if cat not in CATEGORIAS_ACTIVOS_FIJOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Categoría inválida '{cat}'. Opciones: {', '.join(CATEGORIAS_ACTIVOS_FIJOS)}.",
        )
    est = datos.estado.strip().upper()
    if est not in ESTADOS_ACTIVOS_FIJOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Estado inválido '{est}'. Opciones: {', '.join(ESTADOS_ACTIVOS_FIJOS)}.",
        )

    codigo = datos.codigo_activo.strip().upper() or _generar_codigo_activo(bd)
    if bd.query(ActivoFijo).filter(ActivoFijo.codigo_activo == codigo).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El código de activo '{codigo}' ya existe.",
        )

    costo_u = _d2(datos.costo_unitario_usd)
    valor_tot = _d2(costo_u * Decimal(datos.cantidad))
    fecha_adq = datos.fecha_adquisicion or obtener_fecha_hoy()
    ahora_ccs = datetime.now(ZONA_CARACAS)

    # Validar instrumento si es compra nueva al contado
    inst: InstrumentoFinanciero | None = None
    if not datos.es_apertura_inicial and datos.forma_pago == "CONTADO":
        if datos.instrumento_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes seleccionar un instrumento líquido (caja/banco) para una compra nueva al contado.",
            )
        inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_id).first()
        if inst is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento/banco no encontrado.")
        validar_instrumento_liquido(inst, "la compra de un activo fijo")

    af = ActivoFijo(
        codigo_activo=codigo,
        sucursal_id=suc.id,
        sucursal=suc.nombre,
        ubicacion_interna=datos.ubicacion_interna.strip(),
        categoria=cat,
        descripcion=datos.descripcion.strip(),
        marca=datos.marca.strip(),
        modelo=datos.modelo.strip(),
        serial=datos.serial.strip(),
        cantidad=datos.cantidad,
        costo_unitario_usd=costo_u,
        valor_total_usd=valor_tot,
        estado=est,
        fecha_adquisicion=fecha_adq,
        responsable=datos.responsable.strip(),
        es_apertura_inicial=bool(datos.es_apertura_inicial),
        observaciones=datos.observaciones.strip(),
        creado_en=ahora_ccs,
        actualizado_en=ahora_ccs,
    )
    bd.add(af)
    bd.flush()

    bd.add(
        ActivoFijoMovimiento(
            activo_id=af.id,
            tipo_movimiento="ALTA",
            sucursal_origen="",
            sucursal_destino=suc.nombre,
            usuario_id=usuario_actual.id,
            motivo="Alta de inventario inicial / apertura" if datos.es_apertura_inicial else f"Compra nueva ({datos.forma_pago})",
            fecha=ahora_ccs,
        )
    )

    if valor_tot > Decimal("0.00"):
        if datos.es_apertura_inicial:
            # 1. Apertura inicial: Debe 1.2.01 / Haber 3.1.01 (no toca caja ni P&L)
            registrar_asiento(
                bd,
                fecha=fecha_adq,
                referencia=codigo,
                modulo_origen="ACTIVOS_FIJOS_APERTURA",
                entidad_id=af.id,
                descripcion=f"Alta activo fijo apertura {codigo} · {af.descripcion} ({suc.nombre})",
                lineas=[
                    {"codigo_cuenta": "1.2.01", "debe_usd": valor_tot, "descripcion": f"Activo fijo {codigo} · {af.descripcion}"},
                    {"codigo_cuenta": "3.1.01", "haber_usd": valor_tot, "descripcion": f"Saldos de apertura activo fijo {codigo}"},
                ],
                creado_por_id=usuario_actual.id,
            )
        elif datos.forma_pago == "CONTADO" and inst is not None:
            # 2a. Compra nueva al contado: Pago egreso + Debe 1.2.01 / Haber 1.1.01
            tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha <= fecha_adq).order_by(TasaDiaria.fecha.desc()).first()
            tasa_bcv = tasa.tasa_bcv if tasa else Decimal("0")
            tasa_usdt = tasa.tasa_usdt if tasa else Decimal("0")
            if inst.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0:
                monto_orig = _d2(valor_tot * tasa_bcv)
                usd_real = _d2(monto_orig / tasa_usdt) if tasa_usdt > 0 else valor_tot
            else:
                monto_orig = valor_tot
                usd_real = valor_tot
            bd.add(
                Pago(
                    venta_id=None,
                    instrumento_id=inst.id,
                    fecha=fecha_adq,
                    tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                    tipo_documento=TipoDocumentoPago.GASTO_OPERATIVO.value,
                    monto_moneda_origen=monto_orig,
                    moneda=inst.moneda,
                    tasa_bcv_dia=tasa_bcv,
                    tasa_usdt_dia=tasa_usdt,
                    usd_nominal=valor_tot,
                    usd_real=usd_real,
                    referencia=datos.referencia_pago.strip() or codigo,
                    estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                    verificado_por_id=usuario_actual.id,
                    nota=f"Compra Activo Fijo {codigo} · {af.descripcion}",
                )
            )
            registrar_asiento(
                bd,
                fecha=fecha_adq,
                referencia=datos.referencia_pago.strip() or codigo,
                modulo_origen="ACTIVOS_FIJOS_COMPRA",
                entidad_id=af.id,
                descripcion=f"Compra activo fijo {codigo} · {af.descripcion}",
                lineas=[
                    {"codigo_cuenta": "1.2.01", "debe_usd": valor_tot, "descripcion": f"Activo fijo {codigo}"},
                    {"codigo_cuenta": "1.1.01", "haber_usd": valor_tot, "descripcion": f"Desembolso {inst.nombre}"},
                ],
                creado_por_id=usuario_actual.id,
            )
        else:
            # 2b. Compra nueva a crédito: Debe 1.2.01 / Haber 2.1.01
            registrar_asiento(
                bd,
                fecha=fecha_adq,
                referencia=datos.referencia_pago.strip() or codigo,
                modulo_origen="ACTIVOS_FIJOS_COMPRA",
                entidad_id=af.id,
                descripcion=f"Compra a crédito activo fijo {codigo} · {af.descripcion}",
                lineas=[
                    {"codigo_cuenta": "1.2.01", "debe_usd": valor_tot, "descripcion": f"Activo fijo {codigo}"},
                    {"codigo_cuenta": "2.1.01", "haber_usd": valor_tot, "descripcion": f"CxP proveedor activo fijo {codigo}"},
                ],
                creado_por_id=usuario_actual.id,
            )

    registrar_auditoria(
        bd,
        usuario_actual,
        "ACTIVOS_FIJOS",
        "CREAR_ACTIVO_FIJO",
        codigo,
        {},
        {"sucursal": suc.nombre, "categoria": cat, "valor_total_usd": float(valor_tot), "apertura": datos.es_apertura_inicial},
    )
    bd.commit()
    bd.refresh(af)
    return _serializar_activo(af)


@enrutador.patch("/{activo_id}")
def actualizar_activo_fijo(
    activo_id: int,
    datos: ActivoFijoActualizarEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    af = (
        bd.query(ActivoFijo)
        .options(joinedload(ActivoFijo.sucursal_rel), joinedload(ActivoFijo.movimientos))
        .filter(ActivoFijo.id == activo_id)
        .first()
    )
    if af is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Activo fijo no encontrado.")

    estado_anterior = af.estado
    ahora_ccs = datetime.now(ZONA_CARACAS)

    if datos.estado is not None:
        est_nuevo = datos.estado.strip().upper()
        if est_nuevo not in ESTADOS_ACTIVOS_FIJOS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Estado de activo inválido.")
        if est_nuevo == "DESINCORPORADO" and estado_anterior != "DESINCORPORADO":
            if not datos.motivo.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Debes indicar el motivo obligatorio para desincorporar / dar de baja el activo.",
                )
        af.estado = est_nuevo

    if datos.categoria is not None:
        cat_n = datos.categoria.strip().upper()
        if cat_n not in CATEGORIAS_ACTIVOS_FIJOS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Categoría inválida.")
        af.categoria = cat_n
    if datos.ubicacion_interna is not None:
        af.ubicacion_interna = datos.ubicacion_interna.strip()
    if datos.descripcion is not None:
        af.descripcion = datos.descripcion.strip()
    if datos.marca is not None:
        af.marca = datos.marca.strip()
    if datos.modelo is not None:
        af.modelo = datos.modelo.strip()
    if datos.serial is not None:
        af.serial = datos.serial.strip()
    if datos.cantidad is not None:
        af.cantidad = datos.cantidad
    if datos.costo_unitario_usd is not None:
        af.costo_unitario_usd = _d2(datos.costo_unitario_usd)
    af.valor_total_usd = _d2(Decimal(str(af.costo_unitario_usd)) * Decimal(int(af.cantidad)))
    if datos.fecha_adquisicion is not None:
        af.fecha_adquisicion = datos.fecha_adquisicion
    if datos.responsable is not None:
        af.responsable = datos.responsable.strip()
    if datos.observaciones is not None:
        af.observaciones = datos.observaciones.strip()
    af.actualizado_en = ahora_ccs

    if af.estado == "DESINCORPORADO" and estado_anterior != "DESINCORPORADO":
        asegurar_plan_cuentas(bd)
        bd.add(
            ActivoFijoMovimiento(
                activo_id=af.id,
                tipo_movimiento="DESINCORPORACION",
                sucursal_origen=af.sucursal,
                sucursal_destino="",
                usuario_id=usuario_actual.id,
                motivo=datos.motivo.strip(),
                fecha=ahora_ccs,
            )
        )
        if Decimal(str(af.valor_total_usd or 0)) > Decimal("0.00"):
            registrar_asiento(
                bd,
                fecha=obtener_fecha_hoy(),
                referencia=f"BAJA-{af.codigo_activo}",
                modulo_origen="ACTIVOS_FIJOS_BAJA",
                entidad_id=af.id,
                descripcion=f"Desincorporación activo fijo {af.codigo_activo} · {datos.motivo.strip()}",
                lineas=[
                    {"codigo_cuenta": "6.2.03", "debe_usd": af.valor_total_usd, "descripcion": f"Baja activo {af.codigo_activo}"},
                    {"codigo_cuenta": "1.2.01", "haber_usd": af.valor_total_usd, "descripcion": f"Retiro Propiedad, Planta y Equipo {af.codigo_activo}"},
                ],
                creado_por_id=usuario_actual.id,
            )
    elif af.estado != estado_anterior:
        bd.add(
            ActivoFijoMovimiento(
                activo_id=af.id,
                tipo_movimiento="CAMBIO_ESTADO",
                sucursal_origen=af.sucursal,
                sucursal_destino=af.sucursal,
                usuario_id=usuario_actual.id,
                motivo=datos.motivo.strip() or f"{estado_anterior} -> {af.estado}",
                fecha=ahora_ccs,
            )
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "ACTIVOS_FIJOS",
        "ACTUALIZAR_ACTIVO_FIJO",
        af.codigo_activo,
        {"estado": estado_anterior},
        {"estado": af.estado, "valor_total_usd": float(af.valor_total_usd)},
    )
    bd.commit()
    bd.refresh(af)
    return _serializar_activo(af)


@enrutador.post("/{activo_id}/trasladar")
def trasladar_activo_fijo(
    activo_id: int,
    datos: ActivoFijoTrasladarEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    af = bd.query(ActivoFijo).filter(ActivoFijo.id == activo_id).first()
    if af is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Activo fijo no encontrado.")
    if af.estado == "DESINCORPORADO":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No se puede trasladar un activo desincorporado.")

    destino = _resolver_sucursal(bd, datos.sucursal_destino_id, datos.sucursal_destino)
    origen_nombre = af.sucursal
    if af.sucursal_id == destino.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El activo ya se encuentra en '{destino.nombre}'. Selecciona una sede o almacén distinto.",
        )

    ahora_ccs = datetime.now(ZONA_CARACAS)
    af.sucursal_id = destino.id
    af.sucursal = destino.nombre
    if datos.ubicacion_interna.strip():
        af.ubicacion_interna = datos.ubicacion_interna.strip()
    if datos.responsable.strip():
        af.responsable = datos.responsable.strip()
    af.actualizado_en = ahora_ccs

    mov = ActivoFijoMovimiento(
        activo_id=af.id,
        tipo_movimiento="TRASLADO",
        sucursal_origen=origen_nombre,
        sucursal_destino=destino.nombre,
        usuario_id=usuario_actual.id,
        motivo=datos.motivo.strip(),
        fecha=ahora_ccs,
    )
    bd.add(mov)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "ACTIVOS_FIJOS",
        "TRASLADAR_ACTIVO_FIJO",
        af.codigo_activo,
        {"sucursal": origen_nombre},
        {"sucursal": destino.nombre, "motivo": datos.motivo.strip(), "movimiento_id": mov.id},
    )
    bd.commit()
    bd.refresh(af)

    return {
        "mensaje": f"Activo {af.codigo_activo} trasladado de {origen_nombre} a {destino.nombre}.",
        "movimiento_id": mov.id,
        "activo": _serializar_activo(af),
    }


# =====================================================================
# PLANTILLA EXCEL + IMPORTACIÓN MASIVA EN 2 PASOS
# =====================================================================


@enrutador.get("/plantilla-excel")
def descargar_plantilla_activos_fijos(
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    sucursales = [s.nombre for s in bd.query(Sucursal).order_by(Sucursal.id.asc()).all()]
    if not sucursales:
        sucursales = ["Sede Principal", "Almacén"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Activos_Fijos"
    ws_cat = wb.create_sheet(title="_Catalogos")
    ws_cat.sheet_state = "hidden"

    for idx, nom in enumerate(sucursales, start=1):
        ws_cat.cell(row=idx, column=1, value=nom)
    for idx, cat in enumerate(CATEGORIAS_ACTIVOS_FIJOS, start=1):
        ws_cat.cell(row=idx, column=2, value=cat)
    for idx, est in enumerate(ESTADOS_ACTIVOS_FIJOS, start=1):
        ws_cat.cell(row=idx, column=3, value=est)

    fill_hdr = PatternFill(start_color="E85A28", end_color="E85A28", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True, size=10)
    for col_idx, titulo in enumerate(COLUMNAS_PLANTILLA, start=1):
        cell = ws.cell(row=1, column=col_idx, value=titulo)
        cell.fill = fill_hdr
        cell.font = font_hdr
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = max(18, len(titulo) + 4)

    # Fila de ejemplo
    ws.append([
        sucursales[0],
        "Caja / Recepción",
        "",
        "MOBILIARIO_EQUIPO",
        "Vitrina exhibidora de vidrio y aluminio 2m",
        "Genérica",
        "V-200",
        "",
        1,
        350.00,
        "OPERATIVO",
        obtener_fecha_hoy().isoformat(),
        "Encargado de Tienda",
        "Ejemplo de carga inicial (puedes sobrescribir o borrar esta fila)",
    ])

    dv_suc = DataValidation(type="list", formula1=f"=_Catalogos!$A$1:$A${len(sucursales)}", allow_blank=False)
    dv_cat = DataValidation(type="list", formula1=f"=_Catalogos!$B$1:$B${len(CATEGORIAS_ACTIVOS_FIJOS)}", allow_blank=False)
    dv_est = DataValidation(type="list", formula1=f"=_Catalogos!$C$1:$C${len(ESTADOS_ACTIVOS_FIJOS)}", allow_blank=False)
    ws.add_data_validation(dv_suc)
    ws.add_data_validation(dv_cat)
    ws.add_data_validation(dv_est)
    dv_suc.add("A2:A500")
    dv_cat.add("D2:D500")
    dv_est.add("K2:K500")

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Plantilla_Activos_Fijos.xlsx"'},
    )


def _leer_filas_excel_o_csv(nombre: str, contenido: bytes) -> list[dict[str, Any]]:
    if nombre.lower().endswith(".csv"):
        texto = contenido.decode("utf-8-sig", errors="replace")
        lector = csv.DictReader(io.StringIO(texto))
        return [dict(f) for f in lector]
    wb = load_workbook(io.BytesIO(contenido), data_only=True)
    ws = wb.active
    filas_raw = list(ws.iter_rows(values_only=True))
    if not filas_raw:
        return []
    encabezados = [_norm(c) for c in filas_raw[0]]
    resultado: list[dict[str, Any]] = []
    for row in filas_raw[1:]:
        if all(v is None or str(v).strip() == "" for v in row):
            continue
        item: dict[str, Any] = {}
        for idx, h in enumerate(encabezados):
            if h and idx < len(row):
                item[h] = row[idx]
        resultado.append(item)
    return resultado


@enrutador.post("/importar/preview")
async def previsualizar_importacion_activos(
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    filas_raw = _leer_filas_excel_o_csv(archivo.filename or "activos.xlsx", contenido)
    sucursales = bd.query(Sucursal).all()
    mapa_suc = {_norm(s.nombre): s for s in sucursales}
    codigos_existentes = {r[0].upper() for r in bd.query(ActivoFijo.codigo_activo).all() if r[0]}
    codigos_vistos: set[str] = set()

    preview: list[dict[str, Any]] = []
    validas = 0
    con_error = 0
    valor_total_valido = Decimal("0.00")

    for num, raw in enumerate(filas_raw, start=2):
        errores: list[str] = []
        suc_txt = str(raw.get("sucursal_o_almacen") or raw.get("sucursal") or raw.get("sede") or "").strip()
        suc_obj = mapa_suc.get(_norm(suc_txt))
        if suc_obj is None and suc_txt:
            for k, v in mapa_suc.items():
                if _norm(suc_txt) in k or k in _norm(suc_txt):
                    suc_obj = v
                    break
        if suc_obj is None:
            errores.append(f"Sede/almacén '{suc_txt}' no registrada en el sistema.")

        desc = str(raw.get("descripcion") or "").strip()
        if len(desc) < 2:
            errores.append("Descripción obligatoria.")

        cat = str(raw.get("categoria") or "MOBILIARIO_EQUIPO").strip().upper()
        if cat not in CATEGORIAS_ACTIVOS_FIJOS:
            errores.append(f"Categoría '{cat}' inválida.")

        est = str(raw.get("estado") or "OPERATIVO").strip().upper()
        if est not in ESTADOS_ACTIVOS_FIJOS:
            errores.append(f"Estado '{est}' inválido.")

        cod = str(raw.get("codigo_activo (opcional)") or raw.get("codigo_activo") or "").strip().upper()
        if cod:
            if cod in codigos_existentes or cod in codigos_vistos:
                errores.append(f"Código '{cod}' duplicado.")
            codigos_vistos.add(cod)

        try:
            cant = int(float(raw.get("cantidad") or 1))
            if cant < 1:
                errores.append("Cantidad debe ser >= 1.")
        except Exception:
            cant = 1
            errores.append("Cantidad numérica inválida.")

        try:
            costo_u = _d2(str(raw.get("costo_unitario_usd") or "0").replace(",", "."))
            if costo_u < 0:
                errores.append("Costo unitario no puede ser negativo.")
        except (InvalidOperation, ValueError):
            costo_u = Decimal("0.00")
            errores.append("Costo unitario USD inválido.")

        fecha_val = raw.get("fecha_adquisicion")
        fecha_iso: str | None = None
        if isinstance(fecha_val, datetime):
            fecha_iso = fecha_val.date().isoformat()
        elif isinstance(fecha_val, date):
            fecha_iso = fecha_val.isoformat()
        elif fecha_val and str(fecha_val).strip():
            s_f = str(fecha_val).strip()[:10]
            try:
                fecha_iso = date.fromisoformat(s_f).isoformat()
            except ValueError:
                errores.append(f"Fecha '{s_f}' inválida (usar YYYY-MM-DD).")

        val_tot = _d2(costo_u * Decimal(max(1, cant)))
        es_valida = len(errores) == 0
        if es_valida:
            validas += 1
            valor_total_valido += val_tot
        else:
            con_error += 1

        preview.append({
            "fila": num,
            "valida": es_valida,
            "errores": errores,
            "sucursal_o_almacen": suc_obj.nombre if suc_obj else suc_txt,
            "ubicacion_interna": str(raw.get("ubicacion_interna") or "").strip(),
            "codigo_activo": cod,
            "categoria": cat,
            "descripcion": desc,
            "marca": str(raw.get("marca") or "").strip(),
            "modelo": str(raw.get("modelo") or "").strip(),
            "serial": str(raw.get("serial") or "").strip(),
            "cantidad": cant,
            "costo_unitario_usd": redondear_usd(costo_u),
            "valor_total_usd": redondear_usd(val_tot),
            "estado": est,
            "fecha_adquisicion": fecha_iso,
            "responsable": str(raw.get("responsable") or "").strip(),
            "observaciones": str(raw.get("observaciones") or "").strip(),
        })

    return {
        "total_filas": len(preview),
        "validas": validas,
        "con_error": con_error,
        "valor_total_usd": redondear_usd(valor_total_valido),
        "filas": preview,
    }


@enrutador.post("/importar/confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_importacion_activos(
    datos: ActivoFijoImportarConfirmarEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    asegurar_plan_cuentas(bd)
    ahora_ccs = datetime.now(ZONA_CARACAS)
    hoy = obtener_fecha_hoy()
    reservados: set[str] = set()
    creados: list[ActivoFijo] = []
    total_apertura_usd = Decimal("0.00")

    for fila in datos.filas:
        suc = _resolver_sucursal(bd, None, fila.sucursal_o_almacen)
        cat = fila.categoria.strip().upper()
        if cat not in CATEGORIAS_ACTIVOS_FIJOS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Categoría inválida: {cat}")
        est = fila.estado.strip().upper()
        if est not in ESTADOS_ACTIVOS_FIJOS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Estado inválido: {est}")

        cod = fila.codigo_activo.strip().upper() or _generar_codigo_activo(bd, reservados)
        if cod in reservados or bd.query(ActivoFijo).filter(ActivoFijo.codigo_activo == cod).first() is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Código duplicado: {cod}")
        reservados.add(cod)

        costo_u = _d2(fila.costo_unitario_usd)
        val_tot = _d2(costo_u * Decimal(fila.cantidad))
        af = ActivoFijo(
            codigo_activo=cod,
            sucursal_id=suc.id,
            sucursal=suc.nombre,
            ubicacion_interna=fila.ubicacion_interna.strip(),
            categoria=cat,
            descripcion=fila.descripcion.strip(),
            marca=fila.marca.strip(),
            modelo=fila.modelo.strip(),
            serial=fila.serial.strip(),
            cantidad=fila.cantidad,
            costo_unitario_usd=costo_u,
            valor_total_usd=val_tot,
            estado=est,
            fecha_adquisicion=fila.fecha_adquisicion or hoy,
            responsable=fila.responsable.strip(),
            es_apertura_inicial=True,
            observaciones=fila.observaciones.strip(),
            creado_en=ahora_ccs,
            actualizado_en=ahora_ccs,
        )
        bd.add(af)
        bd.flush()
        bd.add(
            ActivoFijoMovimiento(
                activo_id=af.id,
                tipo_movimiento="ALTA",
                sucursal_origen="",
                sucursal_destino=suc.nombre,
                usuario_id=usuario_actual.id,
                motivo="Carga masiva Excel (Apertura de Activos Fijos)",
                fecha=ahora_ccs,
            )
        )
        creados.append(af)
        if est != "DESINCORPORADO":
            total_apertura_usd += val_tot

    if total_apertura_usd > Decimal("0.00"):
        registrar_asiento(
            bd,
            fecha=hoy,
            referencia=f"AF-IMP-{hoy.strftime('%Y%m%d')}",
            modulo_origen="ACTIVOS_FIJOS_APERTURA",
            entidad_id=creados[0].id,
            descripcion=f"Carga masiva apertura de {len(creados)} activos fijos",
            lineas=[
                {"codigo_cuenta": "1.2.01", "debe_usd": total_apertura_usd, "descripcion": f"Propiedad, Planta y Equipo ({len(creados)} activos)"},
                {"codigo_cuenta": "3.1.01", "haber_usd": total_apertura_usd, "descripcion": "Capital Inicial / Saldos de Apertura Activos Fijos"},
            ],
            creado_por_id=usuario_actual.id,
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "ACTIVOS_FIJOS",
        "IMPORTAR_ACTIVOS_FIJOS",
        f"LOTE-{len(creados)}",
        {},
        {"cantidad_creados": len(creados), "valor_total_usd": float(total_apertura_usd)},
    )
    bd.commit()
    return {
        "mensaje": f"Se importaron {len(creados)} activos fijos correctamente.",
        "cantidad_creados": len(creados),
        "valor_total_usd": redondear_usd(total_apertura_usd),
        "codigos": [c.codigo_activo for c in creados],
    }


# =====================================================================
# REPORTES: EXCEL + ACTA PDF POR SEDE + COMPROBANTE TRASLADO PDF
# =====================================================================


@enrutador.get("/reporte-excel")
def exportar_reporte_excel_activos(
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(ActivoFijo).order_by(ActivoFijo.sucursal.asc(), ActivoFijo.codigo_activo.asc())
    if sucursal and sucursal.strip():
        q = q.filter(ActivoFijo.sucursal.ilike(f"%{sucursal.strip()}%"))
    if categoria and categoria.strip():
        q = q.filter(ActivoFijo.categoria == categoria.strip().upper())
    if estado and estado.strip():
        q = q.filter(ActivoFijo.estado == estado.strip().upper())
    filas = q.all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Inventario_Activos_Fijos"
    headers = [
        "Código", "Sede / Almacén", "Ubicación Interna", "Categoría", "Descripción",
        "Marca", "Modelo", "Serial", "Cantidad", "Costo Unit. USD", "Valor Total USD",
        "Estado", "Fecha Adq.", "Responsable", "Observaciones",
    ]
    fill_hdr = PatternFill(start_color="E85A28", end_color="E85A28", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True, size=10)
    for idx, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=idx, value=h)
        c.fill = fill_hdr
        c.font = font_hdr
        ws.column_dimensions[get_column_letter(idx)].width = max(14, len(h) + 4)

    total_usd = Decimal("0.00")
    for f in filas:
        ws.append([
            f.codigo_activo, f.sucursal, f.ubicacion_interna, f.categoria, f.descripcion,
            f.marca, f.modelo, f.serial, f.cantidad, float(f.costo_unitario_usd),
            float(f.valor_total_usd), f.estado,
            f.fecha_adquisicion.isoformat() if f.fecha_adquisicion else "",
            f.responsable, f.observaciones,
        ])
        if f.estado != "DESINCORPORADO":
            total_usd += Decimal(str(f.valor_total_usd or 0))

    ws.append(["", "", "", "", "TOTAL ACTIVOS VIGENTES", "", "", "", sum(f.cantidad for f in filas if f.estado != "DESINCORPORADO"), "", float(total_usd), "", "", "", ""])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Reporte_Activos_Fijos_Tekio.xlsx"'},
    )


@enrutador.get("/acta-pdf")
def generar_acta_inventario_pdf(
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(ActivoFijo).filter(ActivoFijo.estado != "DESINCORPORADO").order_by(ActivoFijo.codigo_activo.asc())
    titulo_sede = "Todas las Sedes y Almacenes"
    if sucursal and sucursal.strip():
        titulo_sede = sucursal.strip()
        q = q.filter(ActivoFijo.sucursal.ilike(f"%{titulo_sede}%"))
    activos = q.all()

    ahora_ccs = datetime.now(ZONA_CARACAS).strftime("%d/%m/%Y %I:%M %p")
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    ancho, alto = letter
    y = _cabecera_pdf_admin(
        pdf,
        ancho,
        alto,
        f"ACTA DE INVENTARIO DE ACTIVOS FIJOS · {titulo_sede.upper()}",
        f"Emitido: {ahora_ccs} (America/Caracas) · {len(activos)} registros vigentes",
    )

    # Encabezados tabla
    pdf.setFillColorRGB(0.965, 0.965, 0.965)
    pdf.rect(0.50 * inch, y - 0.08 * inch, ancho - 1.0 * inch, 0.24 * inch, fill=1, stroke=0)
    pdf.setFillColorRGB(0.098, 0.094, 0.094)
    pdf.setFont("Helvetica-Bold", 7.8)
    pdf.drawString(0.54 * inch, y, "Código")
    pdf.drawString(1.22 * inch, y, "Descripción / Marca")
    pdf.drawString(3.85 * inch, y, "Ubicación")
    pdf.drawString(5.15 * inch, y, "Estado")
    pdf.drawRightString(6.35 * inch, y, "Cant.")
    pdf.drawRightString(ancho - 0.54 * inch, y, "Valor USD")
    y -= 0.26 * inch

    total_unidades = 0
    total_valor = Decimal("0.00")
    pdf.setFont("Helvetica", 7.8)
    for af in activos:
        if y < 1.85 * inch:
            pdf.showPage()
            y = alto - 0.8 * inch
            pdf.setFont("Helvetica", 7.8)
        total_unidades += int(af.cantidad or 1)
        total_valor += Decimal(str(af.valor_total_usd or 0))
        desc_linea = f"{af.descripcion} ({af.marca})" if af.marca else af.descripcion
        pdf.drawString(0.54 * inch, y, af.codigo_activo)
        pdf.drawString(1.22 * inch, y, desc_linea[:44])
        pdf.drawString(3.85 * inch, y, (af.ubicacion_interna or af.sucursal)[:22])
        pdf.drawString(5.15 * inch, y, af.estado[:14])
        pdf.drawRightString(6.35 * inch, y, str(af.cantidad))
        pdf.drawRightString(ancho - 0.54 * inch, y, f"${af.valor_total_usd:,.2f}")
        y -= 0.20 * inch

    y -= 0.12 * inch
    pdf.setFillColorRGB(0.992, 0.941, 0.922)
    pdf.roundRect(0.50 * inch, y - 0.10 * inch, ancho - 1.0 * inch, 0.30 * inch, 4, fill=1, stroke=0)
    pdf.setFillColorRGB(0.098, 0.094, 0.094)
    pdf.setFont("Helvetica-Bold", 9.2)
    pdf.drawString(0.60 * inch, y, f"TOTAL INVENTARIO ACTIVO FIJO ({total_unidades} unidades)")
    pdf.setFillColorRGB(0.910, 0.353, 0.157)
    pdf.drawRightString(ancho - 0.60 * inch, y, f"${total_valor:,.2f} USD")

    # Bloque de firmas obligatorio
    y_firma = max(1.25 * inch, y - 1.05 * inch)
    pdf.setStrokeColorRGB(0.45, 0.45, 0.45)
    pdf.line(0.80 * inch, y_firma, 3.45 * inch, y_firma)
    pdf.line(ancho - 3.45 * inch, y_firma, ancho - 0.80 * inch, y_firma)
    pdf.setFont("Helvetica-Bold", 8.4)
    pdf.setFillColorRGB(0.098, 0.094, 0.094)
    pdf.drawCentredString(2.12 * inch, y_firma - 0.16 * inch, "Encargado de Sede / Almacén")
    pdf.drawCentredString(ancho - 2.12 * inch, y_firma - 0.16 * inch, "Administración / Dirección")
    pdf.setFont("Helvetica", 7.8)
    pdf.drawCentredString(2.12 * inch, y_firma - 0.32 * inch, f"Sede: {titulo_sede} · C.I.: __________________")
    pdf.drawCentredString(ancho - 2.12 * inch, y_firma - 0.32 * inch, "TEKIO ELECTRONICS 2024, C.A. · RIF: J-50637518-4")

    pdf.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Acta_Activos_Fijos_{titulo_sede.replace(" ", "_")}.pdf"'},
    )


@enrutador.get("/movimientos/{movimiento_id}/comprobante-pdf")
def generar_comprobante_traslado_pdf(
    movimiento_id: int,
    _usuario: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    mov = (
        bd.query(ActivoFijoMovimiento)
        .options(joinedload(ActivoFijoMovimiento.activo), joinedload(ActivoFijoMovimiento.usuario))
        .filter(ActivoFijoMovimiento.id == movimiento_id)
        .first()
    )
    if mov is None or mov.activo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Movimiento de activo fijo no encontrado.")

    af = mov.activo
    fecha_str = mov.fecha.astimezone(ZONA_CARACAS).strftime("%d/%m/%Y %I:%M %p") if mov.fecha else ""
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    ancho, alto = letter
    y = _cabecera_pdf_admin(
        pdf,
        ancho,
        alto,
        f"COMPROBANTE DE TRASLADO DE ACTIVO FIJO · {af.codigo_activo}",
        f"Movimiento #{mov.id} · {fecha_str} (America/Caracas)",
    )

    pdf.setFillColorRGB(0.965, 0.965, 0.965)
    pdf.roundRect(0.50 * inch, y - 1.15 * inch, ancho - 1.0 * inch, 1.22 * inch, 6, fill=1, stroke=0)
    pdf.setFillColorRGB(0.098, 0.094, 0.094)
    pdf.setFont("Helvetica-Bold", 9.5)
    pdf.drawString(0.64 * inch, y - 0.16 * inch, f"Activo: {af.codigo_activo} — {af.descripcion}")
    pdf.setFont("Helvetica", 8.6)
    pdf.drawString(0.64 * inch, y - 0.38 * inch, f"Categoría: {af.categoria} · Marca/Modelo: {af.marca or '—'} / {af.modelo or '—'} · Serial: {af.serial or 'N/A'}")
    pdf.drawString(0.64 * inch, y - 0.60 * inch, f"Origen: {mov.sucursal_origen or '—'}  →  Destino: {mov.sucursal_destino or '—'}")
    pdf.drawString(0.64 * inch, y - 0.82 * inch, f"Cantidad: {af.cantidad} · Valorización: ${af.valor_total_usd:,.2f} USD · Responsable: {af.responsable or 'N/D'}")
    pdf.drawString(0.64 * inch, y - 1.04 * inch, f"Motivo: {mov.motivo or 'Traslado interno'} · Autorizado por: {mov.usuario.nombre if mov.usuario else 'Administración'}")

    y_firma = y - 2.35 * inch
    pdf.setStrokeColorRGB(0.45, 0.45, 0.45)
    pdf.line(0.80 * inch, y_firma, 3.45 * inch, y_firma)
    pdf.line(ancho - 3.45 * inch, y_firma, ancho - 0.80 * inch, y_firma)
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawCentredString(2.12 * inch, y_firma - 0.16 * inch, f"Entrega ({mov.sucursal_origen or 'Origen'})")
    pdf.drawCentredString(ancho - 2.12 * inch, y_firma - 0.16 * inch, f"Recepción Conforme ({mov.sucursal_destino or 'Destino'})")
    pdf.setFont("Helvetica", 8.0)
    pdf.drawCentredString(2.12 * inch, y_firma - 0.34 * inch, "Nombre y C.I.: ________________________")
    pdf.drawCentredString(ancho - 2.12 * inch, y_firma - 0.34 * inch, "Nombre y C.I.: ________________________")

    pdf.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Traslado_{af.codigo_activo}_M{mov.id}.pdf"'},
    )
