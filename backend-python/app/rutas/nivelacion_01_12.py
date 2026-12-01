from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.permisos import Permiso, es_rol_admin, puede_ver_costos, require_permiso
from app.esquemas import ModeloEntradaLimpio
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_finanzas import (
    EquipoVentas,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VueltoPagoMovil,
)
from app.modelos_logistica import Compra, Equipo, EstadoCompra, OrigenCompra
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import ROLES_ADMINISTRATIVOS, obtener_usuario_actual, requerir_roles
from app.servicios.tasas_service import obtener_fecha_valor_bcv_esperada


enrutador = APIRouter(tags=["Nivelación 01/12/2026"])

META_GLOBAL_INICIAL_USD = Decimal("20000.00")


def _r2(val: Decimal | float | int | None) -> float:
    return float(Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _asegurar_equipos_ventas_iniciales(bd: Session) -> list[EquipoVentas]:
    """Crea de forma idempotente los 2 Equipos de Ventas oficiales con meta global de $20,000.00."""
    equipos = bd.query(EquipoVentas).filter(EquipoVentas.activo.is_(True)).order_by(EquipoVentas.id.asc()).all()
    if len(equipos) >= 2:
        return equipos

    sucs = {s.nombre: s.id for s in bd.query(Sucursal).all()}
    definiciones = [
        ("Equipo Ventas Central", sucs.get("Tekio Central"), Decimal("10000.00")),
        ("Equipo Ventas Gran Bazar", sucs.get("Tekio Gran Bazar"), Decimal("10000.00")),
    ]
    for nombre, suc_id, meta in definiciones:
        ex = bd.query(EquipoVentas).filter(EquipoVentas.nombre == nombre).first()
        if ex is None:
            bd.add(
                EquipoVentas(
                    nombre=nombre,
                    sucursal_id=suc_id,
                    meta_mensual_usd=meta,
                    activo=True,
                )
            )
    bd.commit()
    return bd.query(EquipoVentas).filter(EquipoVentas.activo.is_(True)).order_by(EquipoVentas.id.asc()).all()


# =============================================================================
# 1. VUELTOS EN BS POR PAGO MÓVIL (TASA USDT)
# =============================================================================


class PagarVueltoEntrada(BaseModel):
    instrumento_pago_id: int
    referencia_pago: str = Field(min_length=2, max_length=120)
    nota: str = Field(default="", max_length=500)
    tipo_tasa: Literal["ORIGINAL", "USDT", "BCV", "BS_EXACTO"] = "ORIGINAL"
    monto_bs_override: Decimal | None = Field(default=None, gt=0)


def _serializar_vuelto(v: VueltoPagoMovil) -> dict[str, Any]:
    return {
        "id": v.id,
        "venta_id": v.venta_id,
        "numero_venta": v.venta.numero_venta if v.venta else None,
        "sucursal_id": v.sucursal_id,
        "sucursal": v.sucursal.nombre if v.sucursal else None,
        "cliente_nombre": v.cliente_nombre,
        "banco_destino": v.banco_destino,
        "telefono_destino": v.telefono_destino,
        "cedula_destino": v.cedula_destino,
        "monto_usd": _r2(v.monto_usd),
        "tasa_usdt_aplicada": float(v.tasa_usdt_aplicada or 0),
        "monto_bs": _r2(v.monto_bs),
        "fecha_creacion": v.fecha_creacion.isoformat(),
        "fecha_limite_pago": v.fecha_limite_pago.isoformat(),
        "estado": v.estado,
        "instrumento_pago_id": v.instrumento_pago_id,
        "instrumento_pago": v.instrumento_pago.nombre if v.instrumento_pago else None,
        "referencia_pago": v.referencia_pago,
        "pagado_en": v.pagado_en.isoformat() if v.pagado_en else None,
        "nota": v.nota,
    }


@enrutador.get("/api/administracion/vueltos")
def listar_vueltos_pago_movil(
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION,
            RolUsuario.ADMINISTRACION,
            RolUsuario.ENCARGADO,
            RolUsuario.LIDER,
            RolUsuario.LIDER_VENTAS,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = bd.query(VueltoPagoMovil).options(
        joinedload(VueltoPagoMovil.venta),
        joinedload(VueltoPagoMovil.sucursal),
        joinedload(VueltoPagoMovil.instrumento_pago),
    )
    if estado and estado.strip().upper() != "TODOS":
        q = q.filter(VueltoPagoMovil.estado == estado.strip().upper())
    if not es_rol_admin(usuario_actual.rol) and usuario_actual.sucursal_id is not None:
        q = q.filter(VueltoPagoMovil.sucursal_id == usuario_actual.sucursal_id)
    elif sucursal_id is not None:
        q = q.filter(VueltoPagoMovil.sucursal_id == sucursal_id)

    filas = q.order_by(VueltoPagoMovil.id.desc()).all()
    hoy = obtener_fecha_hoy()
    pendientes = [f for f in filas if f.estado == "PENDIENTE"]
    vencidos = [f for f in pendientes if f.fecha_limite_pago and f.fecha_limite_pago < hoy]
    pagados_hoy = [
        f
        for f in filas
        if f.estado == "PAGADO" and f.pagado_en is not None and f.pagado_en.date() == hoy
    ]
    cuentas_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.moneda == "BS",
            InstrumentoFinanciero.activo.is_(True),
        )
        .order_by(InstrumentoFinanciero.nombre.asc())
        .all()
    )
    tasa_vigente = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= hoy)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    return {
        "total": len(filas),
        "pendientes": len(pendientes),
        "vencidos": len(vencidos),
        "pagados_hoy": len(pagados_hoy),
        "pagado_hoy_bs": _r2(sum((Decimal(f.monto_bs or 0) for f in pagados_hoy), Decimal("0"))),
        "total_pendiente_usd": _r2(sum((Decimal(f.monto_usd or 0) for f in pendientes), Decimal("0"))),
        "total_pendiente_bs": _r2(sum((Decimal(f.monto_bs or 0) for f in pendientes), Decimal("0"))),
        "tasa_bcv_hoy": float(tasa_vigente.tasa_bcv) if tasa_vigente and tasa_vigente.tasa_bcv else 0.0,
        "tasa_usdt_hoy": float(tasa_vigente.tasa_usdt) if tasa_vigente and tasa_vigente.tasa_usdt else 0.0,
        "cuentas_bs_disponibles": [
            {"id": c.id, "nombre": c.nombre, "moneda": c.moneda} for c in cuentas_bs
        ],
        "items": [_serializar_vuelto(f) for f in filas],
    }


@enrutador.post("/api/administracion/vueltos/{vuelto_id}/pagar")
@enrutador.patch("/api/administracion/vueltos/{vuelto_id}/pagar")
def marcar_vuelto_pagado(
    vuelto_id: int,
    datos: PagarVueltoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    vuelto = (
        bd.query(VueltoPagoMovil)
        .options(
            joinedload(VueltoPagoMovil.venta),
            joinedload(VueltoPagoMovil.sucursal),
            joinedload(VueltoPagoMovil.instrumento_pago),
        )
        .filter(VueltoPagoMovil.id == vuelto_id)
        .first()
    )
    if vuelto is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vuelto por Pago Móvil no encontrado.")
    if vuelto.estado != "PENDIENTE":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Este vuelto ya fue procesado.")

    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_pago_id).first()
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento bancario no encontrado.")

    hoy = obtener_fecha_hoy()
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= hoy)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    tasa_bcv = tasa.tasa_bcv if tasa and tasa.tasa_bcv else vuelto.tasa_usdt_aplicada
    tasa_usdt = tasa.tasa_usdt if tasa and tasa.tasa_usdt else vuelto.tasa_usdt_aplicada

    etiqueta_pago = ""
    if datos.tipo_tasa == "USDT":
        if tasa_usdt <= Decimal("0"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No existe tasa USDT vigente para recalcular el vuelto.",
            )
        vuelto.tasa_usdt_aplicada = tasa_usdt
        vuelto.monto_bs = (Decimal(str(vuelto.monto_usd)) * tasa_usdt).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        etiqueta_pago = "[Pagado a USDT]"
    elif datos.tipo_tasa == "BCV":
        if tasa_bcv <= Decimal("0"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No existe tasa BCV vigente para recalcular el vuelto.",
            )
        vuelto.tasa_usdt_aplicada = tasa_bcv
        vuelto.monto_bs = (Decimal(str(vuelto.monto_usd)) * tasa_bcv).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        etiqueta_pago = "[Pagado a BCV]"
    elif datos.tipo_tasa == "BS_EXACTO":
        if datos.monto_bs_override is None or datos.monto_bs_override <= Decimal("0"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Indica el monto exacto en Bs transferido al cliente.",
            )
        monto_bs_exacto = datos.monto_bs_override.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        vuelto.monto_bs = monto_bs_exacto
        if Decimal(str(vuelto.monto_usd)) > Decimal("0"):
            vuelto.tasa_usdt_aplicada = (
                monto_bs_exacto / Decimal(str(vuelto.monto_usd))
            ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        etiqueta_pago = "[Pagado Bs exacto]"

    usd_real_egreso = (
        (Decimal(str(vuelto.monto_bs)) / tasa_usdt).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if inst.moneda == MonedaInstrumento.BS.value and tasa_usdt > Decimal("0")
        else vuelto.monto_usd
    )

    # Registrar egreso de tesorería en Pago
    bd.add(
        Pago(
            venta_id=vuelto.venta_id,
            instrumento_id=inst.id,
            fecha=hoy,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento="VUELTO_PM",
            monto_moneda_origen=vuelto.monto_bs if inst.moneda == MonedaInstrumento.BS.value else vuelto.monto_usd,
            moneda=inst.moneda,
            tasa_bcv_dia=tasa_bcv,
            tasa_usdt_dia=tasa_usdt,
            usd_nominal=vuelto.monto_usd,
            usd_real=usd_real_egreso,
            cubre_promo_usd=Decimal("0.00"),
            referencia=datos.referencia_pago.strip(),
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        )
    )

    # Asiento contable en partida doble (Debe: Vueltos/CxP Clientes 2.1.01 -> Haber: Bancos 1.1.01)
    from app.servicios.contabilidad_service import registrar_asiento

    registrar_asiento(
        bd,
        fecha=hoy,
        referencia=datos.referencia_pago.strip(),
        modulo_origen="VUELTOS_PM",
        entidad_id=vuelto.id,
        descripcion=f"Pago vuelto Pago Móvil #{vuelto.id} ({vuelto.cliente_nombre or 'Cliente'}) {etiqueta_pago}".strip(),
        lineas=[
            {"codigo_cuenta": "2.1.01", "debe_usd": vuelto.monto_usd, "descripcion": f"Liquidación vuelto PM #{vuelto.id}"},
            {"codigo_cuenta": "1.1.01", "haber_usd": vuelto.monto_usd, "descripcion": f"Egreso {inst.nombre} Bs {vuelto.monto_bs}"},
        ],
        creado_por_id=usuario_actual.id,
    )

    vuelto.estado = "PAGADO"
    vuelto.instrumento_pago_id = inst.id
    vuelto.referencia_pago = datos.referencia_pago.strip()
    vuelto.pagado_por_id = usuario_actual.id
    vuelto.pagado_en = datetime.now(timezone.utc)
    nota_extra = " ".join(p for p in (etiqueta_pago, datos.nota.strip()) if p).strip()
    if nota_extra:
        vuelto.nota = f"{vuelto.nota} · {nota_extra}".strip(" ·")

    bd.commit()
    bd.refresh(vuelto)
    return _serializar_vuelto(vuelto)


# =============================================================================
# 2. IMPORTACIONES — LOTES INTERNACIONALES (PRIMER COSTO -> COSTO FINAL -> TRAZABILIDAD)
# =============================================================================


class ImportacionLoteCrearEntrada(BaseModel):
    fecha: date | None = None
    proveedor_id: int | None = None
    descripcion_lote: str = Field(min_length=2, max_length=255)
    cantidad_esperada: int = Field(ge=1)
    monto_compra_usd: Decimal = Field(gt=0)
    taxes_usd: Decimal = Field(default=Decimal("0"), ge=0)
    envio_miami_usd: Decimal = Field(default=Decimal("0"), ge=0)
    nota: str = Field(default="", max_length=500)


@enrutador.get("/api/importaciones/lotes")
def listar_lotes_importacion(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ver_costos = puede_ver_costos(usuario_actual.rol)
    compras = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor), joinedload(Compra.equipos))
        .filter(Compra.origen == OrigenCompra.INTERNACIONAL.value)
        .order_by(Compra.id.desc())
        .all()
    )
    items: list[dict[str, Any]] = []
    for c in compras:
        equipos_lista = []
        for eq in c.equipos:
            eq_dict: dict[str, Any] = {
                "id": eq.id,
                "serial": eq.serial,
                "modelo": eq.modelo,
                "estado": eq.estado,
                "proceso_inicial": getattr(eq, "proceso_inicial", None),
                "sucursal_id": eq.ubicacion_id,
            }
            if ver_costos:
                eq_dict["primer_costo_usd"] = _r2(getattr(eq, "primer_costo_usd", eq.costo_compra_usd))
                eq_dict["comision_preparacion_usd"] = _r2(getattr(eq, "comision_preparacion_usd", 0))
                eq_dict["costo_final_usd"] = _r2(getattr(eq, "costo_final_usd", eq.costo_total_usd))
            equipos_lista.append(eq_dict)

        fila: dict[str, Any] = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "fecha": c.fecha.isoformat(),
            "estado": c.estado,
            "descripcion_lote": getattr(c, "descripcion_lote", "") or c.nota or c.numero_compra,
            "cantidad_esperada": c.cantidad_esperada,
            "cantidad_recibida": len(c.equipos),
            "equipos": equipos_lista,
        }
        if ver_costos:
            fila["proveedor"] = c.proveedor.nombre if c.proveedor else "Proveedor Internacional"
            fila["monto_compra_usd"] = _r2(c.monto_mercancia_usd)
            fila["taxes_usd"] = _r2(getattr(c, "taxes_usd", 0))
            fila["envio_miami_usd"] = _r2(getattr(c, "envio_miami_usd", 0))
            fila["subtotal_miami_usd"] = _r2(getattr(c, "subtotal_miami_usd", c.monto_mercancia_usd))
            fila["gastos_envio_venezuela_usd"] = _r2(getattr(c, "gastos_envio_venezuela_usd", 0))
            total_lote = Decimal(str(getattr(c, "subtotal_miami_usd", 0) or c.monto_mercancia_usd or 0)) + Decimal(
                str(getattr(c, "gastos_envio_venezuela_usd", 0) or 0)
            )
            cant = max(1, int(c.cantidad_esperada or len(c.equipos) or 1))
            fila["primer_costo_unitario_est_usd"] = _r2(total_lote / Decimal(cant))
        items.append(fila)

    return {"total": len(items), "items": items}


@enrutador.post("/api/importaciones/lotes", status_code=status.HTTP_201_CREATED)
def crear_lote_importacion(
    datos: ImportacionLoteCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or obtener_fecha_hoy()
    subtotal_miami = (datos.monto_compra_usd + datos.taxes_usd + datos.envio_miami_usd).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    correlativo = bd.query(Compra).count() + 1
    compra = Compra(
        numero_compra=f"IMP-{correlativo:04d}",
        proveedor_id=datos.proveedor_id,
        origen=OrigenCompra.INTERNACIONAL.value,
        fecha=fecha_op,
        cantidad_esperada=datos.cantidad_esperada,
        monto_mercancia_usd=datos.monto_compra_usd,
        taxes_usd=datos.taxes_usd,
        envio_miami_usd=datos.envio_miami_usd,
        subtotal_miami_usd=subtotal_miami,
        descripcion_lote=datos.descripcion_lote.strip(),
        estado=EstadoCompra.PENDIENTE.value,
        nota=datos.nota.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(compra)
    bd.commit()
    bd.refresh(compra)
    return {
        "id": compra.id,
        "numero_compra": compra.numero_compra,
        "estado": compra.estado,
        "subtotal_miami_usd": _r2(subtotal_miami),
        "cantidad_esperada": compra.cantidad_esperada,
    }


# =============================================================================
# 3. SOLICITUDES DE RECUPERACIÓN DE CLAVE (DIRECCIÓN / ADMINISTRACIÓN)
# =============================================================================


@enrutador.get("/api/auth/solicitudes-recuperacion")
def listar_solicitudes_recuperacion(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    logs = (
        bd.query(AuditoriaSistema)
        .filter(AuditoriaSistema.accion == "SOLICITUD_RECUPERACION_CLAVE")
        .order_by(AuditoriaSistema.id.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": l.id,
            "usuario": l.entidad_id,
            "modulo": l.modulo,
            "accion": l.accion,
            "detalle": l.detalle_nuevo_json,
            "creado_en": (
                (getattr(l, "fecha_hora", None) or getattr(l, "creado_en", None)).isoformat()
                if (getattr(l, "fecha_hora", None) or getattr(l, "creado_en", None))
                else None
            ),
        }
        for l in logs
    ]


# =============================================================================
# 4. EQUIPOS DE VENTAS, METAS ($20,000), DASHBOARD EN VIVO Y REPORTE EXCEL
# =============================================================================


class ActualizarMetaEquipoEntrada(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=120)
    meta_mensual_usd: Decimal | None = Field(default=None, ge=0)
    lider_id: int | None = None
    sucursal_id: int | None = None


def _calcular_resumen_equipos_y_ventas(bd: Session, anio: int, mes: int) -> dict[str, Any]:
    equipos = _asegurar_equipos_ventas_iniciales(bd)
    inicio_mes = date(anio, mes, 1)
    if mes == 12:
        fin_mes = date(anio + 1, 1, 1) - timedelta(days=1)
    else:
        fin_mes = date(anio, mes + 1, 1) - timedelta(days=1)

    hoy = obtener_fecha_hoy()
    ventas_mes = (
        bd.query(Venta)
        .options(joinedload(Venta.sucursal), joinedload(Venta.asesor), joinedload(Venta.cliente))
        .filter(
            Venta.fecha >= inicio_mes,
            Venta.fecha <= fin_mes,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
        .order_by(Venta.id.desc())
        .all()
    )

    ventas_hoy = [v for v in ventas_mes if v.fecha == hoy]
    meta_global = sum((Decimal(e.meta_mensual_usd or 0) for e in equipos), Decimal("0.00"))
    if meta_global <= 0:
        meta_global = META_GLOBAL_INICIAL_USD

    total_mes_usd = sum((Decimal(v.total_promo_usd or 0) for v in ventas_mes), Decimal("0.00"))
    total_hoy_usd = sum((Decimal(v.total_promo_usd or 0) for v in ventas_hoy), Decimal("0.00"))

    equipos_out: list[dict[str, Any]] = []
    for idx, eq in enumerate(equipos):
        v_eq = [
            v
            for v in ventas_mes
            if (v.asesor is not None and getattr(v.asesor, "equipo_venta_id", None) == eq.id)
            or (eq.sucursal_id is not None and v.sucursal_id == eq.sucursal_id and (v.asesor is None or getattr(v.asesor, "equipo_venta_id", None) is None))
        ]
        logrado = sum((Decimal(v.total_promo_usd or 0) for v in v_eq), Decimal("0.00"))
        meta = Decimal(eq.meta_mensual_usd or 0)
        pct = float((logrado / meta * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if meta > 0 else 0.0
        equipos_out.append(
            {
                "id": eq.id,
                "numero": idx + 1,
                "nombre": eq.nombre,
                "sucursal_id": eq.sucursal_id,
                "sucursal": eq.sucursal.nombre if eq.sucursal else "General",
                "lider_id": eq.lider_id,
                "lider": eq.lider.nombre if eq.lider else "Sin líder asignado",
                "meta_mensual_usd": _r2(meta),
                "vendido_mes_usd": _r2(logrado),
                "cantidad_ventas_mes": len(v_eq),
                "avance_porcentaje": pct,
                "faltante_usd": _r2(max(Decimal("0"), meta - logrado)),
            }
        )

    # Ranking asesores
    por_asesor: dict[str, dict[str, Any]] = {}
    for v in ventas_mes:
        nom = v.asesor.nombre if v.asesor else "Sin asesor"
        if nom not in por_asesor:
            por_asesor[nom] = {"asesor": nom, "cantidad": 0, "total_usd": Decimal("0")}
        por_asesor[nom]["cantidad"] += 1
        por_asesor[nom]["total_usd"] += Decimal(v.total_promo_usd or 0)

    ranking = sorted(
        [
            {"asesor": a["asesor"], "cantidad_ventas": a["cantidad"], "total_usd": _r2(a["total_usd"])}
            for a in por_asesor.values()
        ],
        key=lambda x: x["total_usd"],
        reverse=True,
    )

    avance_global = float((total_mes_usd / meta_global * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if meta_global > 0 else 0.0

    return {
        "periodo": f"{anio}-{mes:02d}",
        "fecha_hoy": hoy.isoformat(),
        "meta_global_usd": _r2(meta_global),
        "vendido_mes_usd": _r2(total_mes_usd),
        "avance_global_porcentaje": avance_global,
        "faltante_global_usd": _r2(max(Decimal("0"), meta_global - total_mes_usd)),
        "ventas_hoy_cantidad": len(ventas_hoy),
        "ventas_hoy_usd": _r2(total_hoy_usd),
        "ventas_mes_cantidad": len(ventas_mes),
        "equipos": equipos_out,
        "ranking_asesores": ranking[:10],
        "ultimas_ventas": [
            {
                "id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "sucursal": v.sucursal.nombre if v.sucursal else "—",
                "asesor": v.asesor.nombre if v.asesor else "—",
                "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                "total_promo_usd": _r2(v.total_promo_usd),
                "estado": v.estado,
            }
            for v in ventas_mes[:12]
        ],
    }


@enrutador.get("/api/ventas/equipos-metas")
def obtener_equipos_metas(
    anio: int | None = Query(default=None),
    mes: int | None = Query(default=None),
    _usuario: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LIDER_VENTAS)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    res = _calcular_resumen_equipos_y_ventas(bd, anio or hoy.year, mes or hoy.month)
    return {
        "periodo": res["periodo"],
        "meta_global_usd": res["meta_global_usd"],
        "vendido_mes_usd": res["vendido_mes_usd"],
        "avance_global_porcentaje": res["avance_global_porcentaje"],
        "equipos": res["equipos"],
    }


@enrutador.put("/api/ventas/equipos-metas/{equipo_id}")
def actualizar_meta_equipo(
    equipo_id: int,
    datos: ActualizarMetaEquipoEntrada,
    _usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LIDER_VENTAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    eq = bd.query(EquipoVentas).filter(EquipoVentas.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo de ventas no encontrado.")
    if datos.nombre is not None:
        eq.nombre = datos.nombre.strip()
    if datos.meta_mensual_usd is not None:
        eq.meta_mensual_usd = datos.meta_mensual_usd
    if datos.lider_id is not None:
        eq.lider_id = datos.lider_id
    if datos.sucursal_id is not None:
        eq.sucursal_id = datos.sucursal_id
    bd.commit()
    bd.refresh(eq)
    return {
        "id": eq.id,
        "nombre": eq.nombre,
        "meta_mensual_usd": _r2(eq.meta_mensual_usd),
        "lider_id": eq.lider_id,
        "sucursal_id": eq.sucursal_id,
    }


@enrutador.get("/api/ventas/dashboard-vivo")
def dashboard_ventas_en_vivo(
    anio: int | None = Query(default=None),
    mes: int | None = Query(default=None),
    _usuario: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LIDER_VENTAS)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    return _calcular_resumen_equipos_y_ventas(bd, anio or hoy.year, mes or hoy.month)


@enrutador.get("/api/ventas/reporte-excel")
def exportar_reporte_ventas_excel(
    anio: int | None = Query(default=None),
    mes: int | None = Query(default=None),
    _usuario: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION,
            RolUsuario.ADMINISTRACION,
            RolUsuario.LIDER_VENTAS,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    hoy = obtener_fecha_hoy()
    a = anio or hoy.year
    m = mes or hoy.month
    res = _calcular_resumen_equipos_y_ventas(bd, a, m)

    wb = Workbook()
    ws = wb.active
    ws.title = "Equipos_y_Metas"

    fill_head = PatternFill("solid", fgColor="E85A28")
    fill_soft = PatternFill("solid", fgColor="F6F6F6")
    font_head = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=11, bold=True, color="191818")
    thin = Side(style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:G1")
    ws["A1"] = f"TEKIO ELECTRONICS 2024, C.A. — REPORTE DE VENTAS Y METAS ({res['periodo']})"
    ws["A1"].font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = fill_head
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    ws.append(["Meta Global USD", res["meta_global_usd"], "Vendido Mes USD", res["vendido_mes_usd"], "Avance %", res["avance_global_porcentaje"], f"Ventas Hoy: {res['ventas_hoy_cantidad']}"])
    for c in ws[2]:
        c.fill = fill_soft
        c.font = font_bold

    ws.append([])
    headers = ["Equipo", "Sucursal", "Líder", "Meta Mensual USD", "Vendido USD", "Avance %", "Cant. Ventas"]
    ws.append(headers)
    for c in ws[4]:
        c.fill = fill_head
        c.font = font_head
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border

    for eq in res["equipos"]:
        ws.append([
            eq["nombre"],
            eq["sucursal"],
            eq["lider"],
            eq["meta_mensual_usd"],
            eq["vendido_mes_usd"],
            eq["avance_porcentaje"],
            eq["cantidad_ventas_mes"],
        ])

    for col_idx in range(1, 8):
        ws.column_dimensions[get_column_letter(col_idx)].width = 22

    # Hoja 2: Detalle de Ventas del Periodo
    ws2 = wb.create_sheet("Detalle_Ventas")
    h2 = ["Nota", "Fecha", "Sucursal", "Asesor", "Cliente", "Total Promo USD", "Estado"]
    ws2.append(h2)
    for c in ws2[1]:
        c.fill = fill_head
        c.font = font_head
        c.border = border
    for v in res["ultimas_ventas"]:
        ws2.append([v["numero_venta"], v["fecha"], v["sucursal"], v["asesor"], v["cliente"], v["total_promo_usd"], v["estado"]])
    for col_idx in range(1, 8):
        ws2.column_dimensions[get_column_letter(col_idx)].width = 22

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="reporte_ventas_tekio_{a}_{m:02d}.xlsx"'},
    )


# =============================================================================
# 5. ALIAS DIRECTO BALANCE GENERAL (/api/contabilidad/balance-general)
# =============================================================================


@enrutador.get("/api/contabilidad/balance-general")
def balance_general_compat(
    fecha_corte: date | None = Query(default=None),
    usuario_actual: Usuario = Depends(require_permiso(Permiso.VER_FINANZAS_GLOBALES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    from app.rutas.contabilidad_prestamos import obtener_balance_general

    bal = obtener_balance_general(fecha_corte=fecha_corte, _usuario=usuario_actual, bd=bd)
    dif = float(bal.get("diferencia_ecuacion_usd", bal.get("diferencia_usd", 0.0)) or 0.0)
    cuadrada = bool(bal.get("cuadrado", abs(dif) <= 0.01))
    return {
        **bal,
        "ecuacion_cuadrada": cuadrada,
        "diferencia": round(dif, 2),
    }


# =============================================================================
# 6. GENERACIÓN AUTOMÁTICA DE SKU PARA COMPONENTES / REPUESTOS / ACCESORIOS
# =============================================================================


class ComponenteCrearEntrada(ModeloEntradaLimpio):
    sku: str | None = Field(default=None, max_length=80)
    descripcion: str = Field(min_length=2, max_length=255)
    tipo: str = Field(default="COMPONENTE", max_length=30)
    categoria: str = Field(default="General", min_length=1, max_length=100)
    precio_promo_usd: Decimal = Field(default=Decimal("0"), ge=0)
    precio_regular_fijo_usd: Decimal | None = Field(default=None, ge=0)
    costo_referencia_usd: Decimal | None = Field(default=None, ge=0)


@enrutador.get("/api/inventario/componentes/sugerir-sku")
def sugerir_sku_componente(
    descripcion: str = Query(..., min_length=1, max_length=255),
    categoria: str | None = Query(default=None, max_length=100),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve en tiempo real el SKU sugerido y único a partir de la descripción y categoría."""
    from app.utils.sku import construir_sku_base, generar_sku_desde_descripcion

    sku_base = construir_sku_base(descripcion, categoria=categoria)
    sku_sugerido = generar_sku_desde_descripcion(bd, descripcion, categoria=categoria)
    return {
        "sku_sugerido": sku_sugerido,
        "sku_base": sku_base,
        "es_correlativo": sku_sugerido != sku_base,
    }


@enrutador.post("/api/inventario/componentes", status_code=status.HTTP_201_CREATED)
def crear_componente_inventario(
    datos: ComponenteCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.GESTIONAR_CATALOGO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Crea un componente, repuesto o accesorio en el catálogo con SKU opcional (autogenerado si viene vacío)."""
    from app.esquemas import ArticuloCrearEntrada
    from app.modelos import TipoArticulo
    from app.rutas.catalogo import crear_articulo_catalogo

    tipo_norm = (datos.tipo or "COMPONENTE").strip().upper()
    if tipo_norm not in ("COMPONENTE", "ACCESORIO", "EQUIPO", "SERVICIO"):
        tipo_norm = "COMPONENTE"

    entrada = ArticuloCrearEntrada(
        sku=datos.sku,
        descripcion=datos.descripcion,
        tipo=TipoArticulo(tipo_norm),
        categoria=datos.categoria,
        precio_promo_usd=datos.precio_promo_usd,
        precio_regular_fijo_usd=datos.precio_regular_fijo_usd,
        costo_referencia_usd=datos.costo_referencia_usd,
    )
    return crear_articulo_catalogo(datos=entrada, usuario_actual=usuario_actual, bd=bd)

