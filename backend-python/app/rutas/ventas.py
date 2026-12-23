from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas_finanzas import (
    DevolucionCrearEntrada,
    VentaAnularEntrada,
    VentaCrearEntrada,
    VentaSimularEntrada,
)
from app.esquemas_logistica import ClienteRapidoCrearEntrada, TerceroSalida, normalizar_serial
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    EstadoSucursal,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_finanzas import (
    CierreMensual,
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    NotaCredito,
    Pago,
    TipoCuentaPorCobrar,
    TipoDocumentoPago,
    TipoMovimientoPago,
    TipoPrecioInstrumento,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoMovimientoInventario,
    TipoPersona,
    TipoTercero,
)
from app.rutas.logistica import calcular_stock_componente, generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.core.permisos import Permiso, require_permiso, sanear_respuesta_costos
from app.seguridad import obtener_usuario_actual, puede_ver_costos
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.pdf_etiqueta_envio import (
    extraer_datos_envio_entrada,
    generar_pdf_etiqueta_envio,
    normalizar_tipo_entrega,
)
from app.servicios.pdf_nota import generar_pdf_nota_entrega
from app.servicios.pdf_reporte_canales import generar_pdf_reporte_canales


enrutador = APIRouter(prefix="/api", tags=["Ventas y Devoluciones"])


ORIGENES_VENTA_VALIDOS: tuple[str, ...] = (
    "LEAD",
    "PASILLO",
    "REFERIDO",
    "INSTAGRAM",
    "WHATSAPP",
    "RECOMPRA",
    "OTRO",
)


def normalizar_origen_venta(valor: str | None) -> str:
    txt = (valor or "").strip().upper()
    if not txt:
        return "PASILLO"
    if "LEAD" in txt:
        return "LEAD"
    if any(k in txt for k in ("PASILLO", "TIENDA", "LOCAL", "WALK")):
        return "PASILLO"
    if "REFER" in txt or "RECOMEND" in txt:
        return "REFERIDO"
    if "INSTAGRAM" in txt or txt == "IG":
        return "INSTAGRAM"
    if "WHATSAPP" in txt or txt == "WA":
        return "WHATSAPP"
    if "RECOMPRA" in txt or "RECURRENTE" in txt:
        return "RECOMPRA"
    return "OTRO"


def redondear_usd(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def verificar_mes_abierto(bd: Session, fecha_op: date) -> None:
    cierre = (
        bd.query(CierreMensual)
        .filter(
            CierreMensual.anio == fecha_op.year,
            CierreMensual.mes == fecha_op.month,
            CierreMensual.bloqueado.is_(True),
        )
        .first()
    )
    if cierre is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"El período {fecha_op.month:02d}/{fecha_op.year} está cerrado y bloqueado. No se permiten cambios.",
        )


def generar_correlativo_corto(bd: Session, modelo: type, columna: Any, prefijo: str) -> str:
    cantidad = bd.query(func.count(modelo.id)).scalar() or 0
    secuencia = int(cantidad) + 1
    while True:
        candidato = f"{prefijo}-{secuencia:04d}"
        if not bd.query(modelo.id).filter(columna == candidato).first():
            return candidato
        secuencia += 1


def obtener_precio_y_costo_articulo(
    bd: Session, articulo_id: int, fecha_ref: date
) -> tuple[Decimal, Decimal | None, Decimal]:
    precio = (
        bd.query(CatalogoPrecio)
        .filter(
            CatalogoPrecio.articulo_id == articulo_id,
            CatalogoPrecio.fecha_vigencia <= fecha_ref,
        )
        .order_by(CatalogoPrecio.fecha_vigencia.desc(), CatalogoPrecio.id.desc())
        .first()
    )
    if precio is None:
        return Decimal("0"), None, Decimal("0")
    return (
        precio.precio_promo_usd,
        precio.precio_regular_fijo_usd,
        precio.costo_referencia_usd or Decimal("0"),
    )


def evaluar_venta(
    bd: Session,
    sucursal_id: int,
    fecha_op: date,
    items: list[Any],
    pagos: list[Any],
    recargo_especial: Decimal | None,
    vuelto_usd: Decimal,
    validar_disponibilidad: bool,
) -> dict[str, Any]:
    sucursal = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
    if sucursal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sucursal no encontrada.")
    if sucursal.estado != EstadoSucursal.ACTIVA.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"La sucursal '{sucursal.nombre}' está CERRADA. No se permiten nuevas ventas.",
        )

    tasa_dia = bd.query(TasaDiaria).filter(TasaDiaria.fecha == fecha_op).first()
    ultima_tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()

    tasa_bcv = tasa_dia.tasa_bcv if tasa_dia else Decimal("0")
    tasa_usdt = tasa_dia.tasa_usdt if tasa_dia else Decimal("0")
    recargo_base = (
        tasa_dia.recargo_porcentaje
        if tasa_dia
        else (ultima_tasa.recargo_porcentaje if ultima_tasa else Decimal("0"))
    )
    recargo_pct = recargo_especial if recargo_especial is not None else recargo_base
    factor_regular = Decimal("1") + (recargo_pct / Decimal("100"))

    # Resolver instrumentos de pagos
    instrumentos_ids = [p.instrumento_id for p in pagos]
    instrumentos_map = (
        {
            i.id: i
            for i in bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id.in_(instrumentos_ids))
            .all()
        }
        if instrumentos_ids
        else {}
    )

    usa_bs_o_cashea = False
    usa_cashea = False
    for p in pagos:
        inst = instrumentos_map.get(p.instrumento_id)
        if inst is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Instrumento financiero ID {p.instrumento_id} no encontrado.",
            )
        if inst.moneda == MonedaInstrumento.BS.value or "cashea" in inst.nombre.lower():
            usa_bs_o_cashea = True
        if "cashea" in inst.nombre.lower():
            usa_cashea = True

    if usa_bs_o_cashea and tasa_dia is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No existe tasa del día registrada. Los cobros en bolívares y Cashea están bloqueados.",
        )
    if usa_bs_o_cashea and tasa_dia is not None and not getattr(tasa_dia, "recargo_confirmado_hoy", True):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes confirmar el porcentaje de recargo del día antes de emitir ventas a Precio Regular (Bs o Cashea).",
        )

    # Evaluar ítems
    detalles_calc: list[dict[str, Any]] = []
    total_promo = Decimal("0")
    total_regular = Decimal("0")
    tiene_servicio_tecnico = False

    for it in items:
        if it.equipo_id is not None:
            equipo = bd.query(Equipo).filter(Equipo.id == it.equipo_id).first()
            if equipo is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Equipo ID {it.equipo_id} no encontrado.",
                )
            if validar_disponibilidad:
                if equipo.estado != EstadoEquipo.LISTO.value:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"El serial '{equipo.serial}' no está disponible para venta (estado actual: {equipo.estado}).",
                    )
                if equipo.ubicacion_id != sucursal_id:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"El serial '{equipo.serial}' pertenece a otra sucursal y no puede venderse aquí.",
                    )
            promo_unit = it.precio_pactado_usd if it.precio_pactado_usd is not None else equipo.precio_promo_usd
            reg_unit = (promo_unit * factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            costo_total = (
                Decimal("0")
                if getattr(equipo, "es_consignacion", False)
                else equipo.costo_compra_usd + equipo.costo_flete_usd + equipo.costo_taller_usd
            )
            detalles_calc.append(
                {
                    "equipo": equipo,
                    "articulo": None,
                    "articulo_id": equipo.articulo_id,
                    "descripcion": equipo.modelo or equipo.serial,
                    "descripcion_servicio": (getattr(it, "descripcion_servicio", "") or "").strip(),
                    "cantidad": 1,
                    "precio_promo_usd": promo_unit,
                    "precio_regular_usd": reg_unit,
                    "precio_pactado_usd": it.precio_pactado_usd,
                    "costo_total_snapshot_usd": costo_total,
                }
            )
            total_promo += promo_unit
            total_regular += reg_unit
        elif it.articulo_id is not None:
            art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == it.articulo_id).first()
            if art is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Artículo ID {it.articulo_id} no encontrado en catálogo.",
                )
            if art.tipo == TipoArticulo.SERVICIO.value:
                tiene_servicio_tecnico = True
            if validar_disponibilidad and art.tipo != TipoArticulo.SERVICIO.value:
                stock = calcular_stock_componente(bd, art.id, sucursal_id)
                if stock < it.cantidad:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Stock insuficiente de '{art.sku}' en esta sucursal (disponible: {stock}).",
                    )
            promo_cat, reg_fijo, costo_ref = obtener_precio_y_costo_articulo(bd, art.id, fecha_op)
            promo_unit = it.precio_pactado_usd if it.precio_pactado_usd is not None else promo_cat
            reg_unit = (
                reg_fijo
                if (reg_fijo is not None and it.precio_pactado_usd is None)
                else (promo_unit * factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            )
            detalles_calc.append(
                {
                    "equipo": None,
                    "articulo": art,
                    "articulo_id": art.id,
                    "descripcion": f"{art.sku} - {art.descripcion}",
                    "descripcion_servicio": (getattr(it, "descripcion_servicio", "") or "").strip(),
                    "cantidad": it.cantidad,
                    "precio_promo_usd": promo_unit,
                    "precio_regular_usd": reg_unit,
                    "precio_pactado_usd": it.precio_pactado_usd,
                    "costo_total_snapshot_usd": costo_ref * Decimal(it.cantidad),
                    "costo_unitario_kardex_usd": costo_ref,
                }
            )
            total_promo += promo_unit * Decimal(it.cantidad)
            total_regular += reg_unit * Decimal(it.cantidad)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cada ítem debe indicar equipo_id o articulo_id.",
            )

    # Imputación de costo de obsequios ($0) al equipo principal sin duplicar costos en utilidad total
    lineas_equipo = [d for d in detalles_calc if d["equipo"] is not None]
    lineas_obsequio = [
        d
        for d in detalles_calc
        if d["equipo"] is None
        and d["articulo"] is not None
        and d["articulo"].tipo != TipoArticulo.SERVICIO.value
        and d["precio_promo_usd"] == Decimal("0")
    ]
    if lineas_equipo and lineas_obsequio:
        costo_total_obsequios = sum(
            (d["costo_total_snapshot_usd"] for d in lineas_obsequio), Decimal("0")
        )
        if costo_total_obsequios > 0:
            cantidad_equipos = len(lineas_equipo)
            cuota_base = (costo_total_obsequios / Decimal(cantidad_equipos)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            acumulado = Decimal("0")
            for idx_eq, det_eq in enumerate(lineas_equipo):
                if idx_eq == cantidad_equipos - 1:
                    ajuste = costo_total_obsequios - acumulado
                else:
                    ajuste = cuota_base
                    acumulado += cuota_base
                det_eq["costo_total_snapshot_usd"] = (
                    det_eq["costo_total_snapshot_usd"] + ajuste
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        for det_obs in lineas_obsequio:
            det_obs["costo_total_snapshot_usd"] = Decimal("0")

    # Evaluar pagos mixtos
    pagos_calc: list[dict[str, Any]] = []
    cubierto_promo = Decimal("0")
    cubierto_regular = Decimal("0")
    iniciales_regular_usd = Decimal("0")
    total_cashea_usd = Decimal("0")

    for p in pagos:
        inst = instrumentos_map[p.instrumento_id]
        monto = p.monto_moneda_origen
        es_cashea_fila = "cashea" in inst.nombre.lower()

        if es_cashea_fila:
            # Cashea se registra en USD Regular (monto financiado) y se liquida en Bs a tasa BCV
            usd_nominal = monto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            usd_real = (
                ((usd_nominal * tasa_bcv) / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if (tasa_bcv > 0 and tasa_usdt > 0)
                else usd_nominal
            )
            cubre_promo = (usd_nominal / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif inst.moneda == MonedaInstrumento.BS.value:
            usd_nominal = (monto / tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            usd_real = (
                (monto / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if tasa_usdt > 0
                else usd_nominal
            )
            cubre_promo = (usd_nominal / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            usd_nominal = monto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            usd_real = usd_nominal
            if usa_cashea or inst.tipo_precio == TipoPrecioInstrumento.REGULAR.value:
                cubre_promo = (usd_nominal / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                cubre_promo = usd_nominal

        if es_cashea_fila:
            total_cashea_usd += usd_nominal
        else:
            iniciales_regular_usd += usd_nominal

        cubierto_promo += cubre_promo
        cubierto_regular += usd_nominal
        pagos_calc.append(
            {
                "entrada": p,
                "instrumento": inst,
                "usd_nominal": usd_nominal,
                "usd_real": usd_real,
                "cubre_promo_usd": cubre_promo,
            }
        )

    if usa_cashea:
        # Regla estricta Cashea: toda la venta se calcula exclusivamente a Precio Regular,
        # sin importar el método de la inicial (divisas/USDT descuentan 1:1 y Bs a tasa BCV sobre Total Regular).
        cubierto_regular_neto = cubierto_regular - vuelto_usd
        diferencia_regular = total_regular - cubierto_regular_neto
        falta_regular = max(Decimal("0"), diferencia_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sobra_regular = max(Decimal("0"), -diferencia_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        falta_promo = falta_regular
        sobra_promo = sobra_regular
        cubierto_neto = (
            (cubierto_regular_neto / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if factor_regular > 0
            else cubierto_regular_neto
        )
        falta_bs = (
            (falta_regular * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_bcv > 0
            else None
        )
        cashea_sugerido_usd = max(
            Decimal("0"), total_regular - (iniciales_regular_usd - vuelto_usd)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cashea_sugerido_bs = (
            (cashea_sugerido_usd * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_bcv > 0
            else None
        )
        estado = (
            EstadoVenta.CUADRADA.value
            if falta_regular <= Decimal("0.50")
            else EstadoVenta.CON_SALDO.value
        )
    else:
        cubierto_neto = cubierto_promo - vuelto_usd
        cubierto_regular_neto = cubierto_regular - vuelto_usd
        diferencia = total_promo - cubierto_neto
        falta_promo = max(Decimal("0"), diferencia).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sobra_promo = max(Decimal("0"), -diferencia).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        falta_regular = (falta_promo * factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        falta_bs = (
            (falta_regular * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_bcv > 0
            else None
        )
        cashea_sugerido_usd = Decimal("0")
        cashea_sugerido_bs = None
        estado = (
            EstadoVenta.CUADRADA.value
            if falta_promo <= Decimal("0.50")
            else EstadoVenta.CON_SALDO.value
        )

    precio_regular_bs = (
        (total_regular * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if tasa_bcv > 0
        else Decimal("0.00")
    )
    if usa_cashea and total_cashea_usd > Decimal("0.00"):
        com_cashea_venta_total = (total_regular * Decimal("0.04")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        com_cashea_financiado = (total_cashea_usd * Decimal("0.04")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        iva_cashea = (com_cashea_venta_total * Decimal("0.16")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        islr_cashea = (com_cashea_venta_total * Decimal("0.02")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        # ISLR 2% es retenido por el aliado (Tekio) para enterarlo al SENIAT,
        # por lo que RESTA de lo que Cashea descuenta (Reporte Factoring Casa de Bolsa).
        total_deducciones_cashea = (
            com_cashea_venta_total + com_cashea_financiado + iva_cashea - islr_cashea
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        neto_esperado_cashea = max(
            Decimal("0.00"),
            (total_cashea_usd - total_deducciones_cashea).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
        )
    else:
        com_cashea_venta_total = Decimal("0.00")
        com_cashea_financiado = Decimal("0.00")
        iva_cashea = Decimal("0.00")
        islr_cashea = Decimal("0.00")
        total_deducciones_cashea = Decimal("0.00")
        neto_esperado_cashea = Decimal("0.00")

    return {
        "sucursal": sucursal,
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "recargo_pct": recargo_pct,
        "usa_cashea": usa_cashea,
        "total_promo_usd": total_promo,
        "total_regular_usd": total_regular,
        "precio_regular_bs": precio_regular_bs,
        "cubierto_promo_usd": cubierto_neto,
        "cubierto_regular_usd": cubierto_regular_neto,
        "falta_usd_promo": falta_promo,
        "sobra_usd_promo": sobra_promo,
        "falta_usd_regular": falta_regular,
        "falta_bs": falta_bs,
        "total_cashea_usd": total_cashea_usd,
        "comision_cashea_venta_total_usd": com_cashea_venta_total,
        "comision_cashea_financiado_usd": com_cashea_financiado,
        "iva_cashea_usd": iva_cashea,
        "islr_cashea_usd": islr_cashea,
        "total_deducciones_cashea_usd": total_deducciones_cashea,
        "neto_esperado_cashea_usd": neto_esperado_cashea,
        "cashea_financiado_sugerido_usd": cashea_sugerido_usd,
        "cashea_financiado_sugerido_bs": cashea_sugerido_bs,
        "tiene_servicio_tecnico": tiene_servicio_tecnico,
        "estado": estado,
        "detalles": detalles_calc,
        "pagos": pagos_calc,
    }


def serializar_venta(venta: Venta, incluir_costos: bool) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "id": venta.id,
        "numero_venta": venta.numero_venta,
        "sucursal_id": venta.sucursal_id,
        "sucursal": venta.sucursal.nombre if venta.sucursal else None,
        "fecha": venta.fecha.isoformat(),
        "cliente_id": venta.cliente_id,
        "cliente": venta.cliente.nombre if venta.cliente else "Cliente general",
        "cliente_rif": (
            f"{venta.cliente.tipo_documento}-{venta.cliente.documento}"
            if venta.cliente and venta.cliente.tipo_documento and venta.cliente.documento
            else (venta.cliente.rif_cedula if venta.cliente and venta.cliente.rif_cedula else "")
        ),
        "cliente_telefono": venta.cliente.telefono if venta.cliente and venta.cliente.telefono else "",
        "cliente_direccion": venta.cliente.direccion if venta.cliente and venta.cliente.direccion else "",
        "cliente_tipo_persona": (
            venta.cliente.tipo_persona
            if venta.cliente and getattr(venta.cliente, "tipo_persona", None)
            else "NATURAL"
        ),
        "asesor_id": venta.asesor_id,
        "asesor": venta.asesor.nombre if venta.asesor else "Tienda",
        "tecnico_id": venta.tecnico_id,
        "tecnico": venta.tecnico.nombre if venta.tecnico else None,
        "canal_visita": venta.canal_visita,
        "origen_venta": normalizar_origen_venta(getattr(venta, "origen_venta", "") or venta.canal_visita),
        "tipo_entrega": normalizar_tipo_entrega(venta.tipo_entrega),
        "datos_entrega": (
            json.loads(venta.datos_entrega_json)
            if getattr(venta, "datos_entrega_json", "")
            else None
        ),
        "envio_destinatario_nombre": getattr(venta, "envio_destinatario_nombre", "") or "",
        "envio_destinatario_documento": getattr(venta, "envio_destinatario_documento", "") or "",
        "envio_destinatario_telefono": getattr(venta, "envio_destinatario_telefono", "") or "",
        "envio_agencia_courier": getattr(venta, "envio_agencia_courier", "") or "",
        "envio_direccion_o_agencia": getattr(venta, "envio_direccion_o_agencia", "") or "",
        "envio_ciudad_estado": getattr(venta, "envio_ciudad_estado", "") or "",
        "envio_referencia": getattr(venta, "envio_referencia", "") or "",
        "envio_modalidad_pago": getattr(venta, "envio_modalidad_pago", "") or "",
        "envio_notas": getattr(venta, "envio_notas", "") or "",
        "tasa_bcv_snapshot": float(venta.tasa_bcv_snapshot),
        "tasa_usdt_snapshot": float(venta.tasa_usdt_snapshot),
        "recargo_porcentaje_snapshot": float(venta.recargo_porcentaje_snapshot),
        "total_promo_usd": redondear_usd(venta.total_promo_usd),
        "total_regular_usd": redondear_usd(venta.total_regular_usd),
        "vuelto_caja_chica_usd": redondear_usd(venta.vuelto_caja_chica_usd),
        "creado_en": venta.creado_en.isoformat() if venta.creado_en else None,
        "estado": venta.estado,
        "motivo_anulacion": venta.motivo_anulacion,
        "sin_cargador": bool(getattr(venta, "sin_cargador", False)),
        "motivo_sin_cargador": getattr(venta, "motivo_sin_cargador", "") or "",
        "nota": venta.nota,
        "detalles": [
            {
                "id": d.id,
                "equipo_id": d.equipo_id,
                "serial": d.equipo.serial if d.equipo else None,
                "articulo_id": d.articulo_id,
                "descripcion": d.descripcion,
                "descripcion_servicio": d.descripcion_servicio or "",
                "es_servicio_tecnico": bool(d.articulo and d.articulo.tipo == TipoArticulo.SERVICIO.value),
                "cantidad": d.cantidad,
                "precio_promo_usd": redondear_usd(d.precio_promo_usd),
                "precio_regular_usd": redondear_usd(d.precio_regular_usd),
                **(
                    {"costo_total_snapshot_usd": redondear_usd(d.costo_total_snapshot_usd)}
                    if incluir_costos
                    else {}
                ),
            }
            for d in venta.detalles
        ],
        "pagos": [
            {
                "id": p.id,
                "instrumento": p.instrumento.nombre if p.instrumento else None,
                "monto_moneda_origen": redondear_usd(p.monto_moneda_origen),
                "moneda": p.moneda,
                "usd_nominal": redondear_usd(p.usd_nominal),
                "usd_real": redondear_usd(p.usd_real),
                "cubre_promo_usd": redondear_usd(p.cubre_promo_usd),
                "referencia": p.referencia,
                "estado_verificacion": p.estado_verificacion,
                "anulado": p.anulado,
            }
            for p in venta.pagos
        ],
    }
    if incluir_costos:
        total_costo = sum((d.costo_total_snapshot_usd for d in venta.detalles), Decimal("0"))
        total_real = sum((p.usd_real for p in venta.pagos if not p.anulado), Decimal("0"))

        base_comercial = Decimal("0")
        base_servicios = Decimal("0")
        for d in venta.detalles:
            sub = (d.precio_promo_usd * d.cantidad).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if d.articulo is not None and d.articulo.tipo == TipoArticulo.SERVICIO.value:
                base_servicios += sub
            else:
                base_comercial += sub

        from app.modelos_admin_finanzas import NominaEmpleado as _NomEmpVta
        from app.servicios.nomina_calculo import resolver_porcentaje_comision_venta

        pct_asesor_vta = Decimal("2.00")
        if venta.asesor_id is not None:
            _sess_v = Session.object_session(venta)
            _emp_v = (
                _sess_v.query(_NomEmpVta)
                .filter(_NomEmpVta.usuario_id == venta.asesor_id)
                .first()
                if _sess_v is not None
                else None
            )
            pct_asesor_vta = resolver_porcentaje_comision_venta(
                _emp_v, getattr(venta, "origen_venta", "PASILLO") or "PASILLO"
            )

        com_asesor = (
            (base_comercial * pct_asesor_vta / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if venta.asesor_id is not None
            else Decimal("0.00")
        )
        com_lider = (base_comercial * Decimal("0.005")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        com_tecnico = (
            (base_servicios * Decimal("0.50")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if venta.tecnico_id is not None
            else Decimal("0.00")
        )
        comision_total = (com_asesor + com_lider + com_tecnico).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        precio_neto = venta.total_promo_usd
        margen_neto_real = (precio_neto - total_costo - comision_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        margen_pct = (
            float((margen_neto_real / precio_neto * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if precio_neto > Decimal("0")
            else 0.0
        )

        datos["costo_total_usd"] = redondear_usd(total_costo)
        datos["costo_equipo_final_usd"] = redondear_usd(total_costo)
        datos["comision_asesora_usd"] = redondear_usd(com_asesor)
        datos["comision_total_venta_usd"] = redondear_usd(comision_total)
        datos["margen_neto_real_usd"] = redondear_usd(margen_neto_real)
        datos["margen_neto_real_pct"] = margen_pct
        datos["utilidad_real_usd"] = redondear_usd(total_real - total_costo - com_asesor)
        datos["precio_regular_bs"] = redondear_usd(getattr(venta, "precio_regular_bs", Decimal("0")) or Decimal("0"))
        datos["monto_financiado_cashea_usd"] = redondear_usd(getattr(venta, "monto_financiado_cashea_usd", Decimal("0")) or Decimal("0"))
        datos["comision_cashea_venta_total_usd"] = redondear_usd(getattr(venta, "comision_cashea_venta_total_usd", Decimal("0")) or Decimal("0"))
        datos["comision_cashea_financiado_usd"] = redondear_usd(getattr(venta, "comision_cashea_financiado_usd", Decimal("0")) or Decimal("0"))
        datos["iva_cashea_usd"] = redondear_usd(getattr(venta, "iva_cashea_usd", Decimal("0")) or Decimal("0"))
        datos["islr_cashea_usd"] = redondear_usd(getattr(venta, "islr_cashea_usd", Decimal("0")) or Decimal("0"))
        datos["total_deducciones_cashea_usd"] = redondear_usd(getattr(venta, "total_deducciones_cashea_usd", Decimal("0")) or Decimal("0"))
        datos["neto_esperado_cashea_usd"] = redondear_usd(getattr(venta, "neto_esperado_cashea_usd", Decimal("0")) or Decimal("0"))
    datos["cashea_numero_orden"] = getattr(venta, "cashea_numero_orden", None)
    datos["cashea_estado_conciliacion"] = getattr(venta, "cashea_estado_conciliacion", "PENDIENTE")
    return datos


@enrutador.get("/clientes", response_model=list[TerceroSalida])
def listar_clientes(
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[TerceroSalida]:
    """Lista clientes activos (accesible para todos los roles del POS)."""
    consulta = bd.query(Tercero).filter(
        Tercero.activo.is_(True),
        Tercero.tipo == TipoTercero.CLIENTE.value,
    )
    if busqueda and busqueda.strip():
        patron = f"%{busqueda.strip()}%"
        consulta = consulta.filter(
            Tercero.nombre.ilike(patron)
            | Tercero.documento.ilike(patron)
            | Tercero.rif_cedula.ilike(patron)
            | Tercero.telefono.ilike(patron)
        )
    filas = consulta.order_by(Tercero.nombre.asc()).all()
    return [TerceroSalida.model_validate(f) for f in filas]


def _registrar_cliente_rapido(
    datos: ClienteRapidoCrearEntrada,
    bd: Session,
) -> TerceroSalida:
    tipo_persona = datos.tipo_persona.value
    tipo_doc = datos.tipo_documento.value
    doc_limpio = datos.documento

    if tipo_persona == TipoPersona.NATURAL.value and tipo_doc not in ("V", "E", "P"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Para Persona Natural el tipo de documento debe ser V, E o P.",
        )
    if tipo_persona == TipoPersona.JURIDICO.value and tipo_doc not in ("J", "G"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Para Persona Jurídica el tipo de documento debe ser J o G.",
        )

    rif_completo = f"{tipo_doc}-{doc_limpio}"
    existente = (
        bd.query(Tercero)
        .filter(
            Tercero.tipo == TipoTercero.CLIENTE.value,
            (
                ((Tercero.tipo_documento == tipo_doc) & (Tercero.documento == doc_limpio))
                | (Tercero.rif_cedula == rif_completo)
            ),
        )
        .first()
    )
    if existente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe un cliente registrado con el documento {rif_completo}: '{existente.nombre}'.",
        )

    nuevo = Tercero(
        nombre=datos.nombre.strip(),
        tipo=TipoTercero.CLIENTE.value,
        tipo_persona=tipo_persona,
        tipo_documento=tipo_doc,
        documento=doc_limpio,
        rif_cedula=rif_completo,
        telefono=datos.telefono.strip(),
        direccion=datos.direccion.strip(),
        activo=True,
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)
    return TerceroSalida.model_validate(nuevo)


@enrutador.post("/clientes", response_model=TerceroSalida, status_code=status.HTTP_201_CREATED)
@enrutador.post("/terceros", response_model=TerceroSalida, status_code=status.HTTP_201_CREATED)
def crear_cliente_rapido(
    datos: ClienteRapidoCrearEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> TerceroSalida:
    """Crea un cliente Natural o Jurídico desde el POS (accesible para ASESORA, LIDER, TECNICO, LOGISTICA, ADMIN y DIRECCION)."""
    return _registrar_cliente_rapido(datos, bd)


@enrutador.post("/ventas/simular")
def simular_venta(
    datos: VentaSimularEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    calc = evaluar_venta(
        bd=bd,
        sucursal_id=datos.sucursal_id,
        fecha_op=hoy,
        items=datos.items,
        pagos=datos.pagos,
        recargo_especial=datos.recargo_especial,
        vuelto_usd=datos.vuelto_usd,
        validar_disponibilidad=False,
    )
    return {
        "total_promo_usd": redondear_usd(calc["total_promo_usd"]),
        "total_regular_usd": redondear_usd(calc["total_regular_usd"]),
        "cubierto_promo_usd": redondear_usd(calc["cubierto_promo_usd"]),
        "cubierto_regular_usd": redondear_usd(calc["cubierto_regular_usd"]),
        "falta_usd_promo": redondear_usd(calc["falta_usd_promo"]),
        "sobra_usd_promo": redondear_usd(calc["sobra_usd_promo"]),
        "falta_usd_regular": redondear_usd(calc["falta_usd_regular"]),
        "falta_bs": redondear_usd(calc["falta_bs"]) if calc["falta_bs"] is not None else None,
        "cashea_financiado_sugerido_usd": redondear_usd(calc["cashea_financiado_sugerido_usd"]),
        "cashea_financiado_sugerido_bs": (
            redondear_usd(calc["cashea_financiado_sugerido_bs"])
            if calc["cashea_financiado_sugerido_bs"] is not None
            else None
        ),
        "usa_cashea": calc["usa_cashea"],
        "tasa_bcv": float(calc["tasa_bcv"]),
        "recargo_porcentaje": float(calc["recargo_pct"]),
        "estado": calc["estado"],
    }


@enrutador.get("/ventas")
def listar_ventas(
    sucursal_id: int | None = Query(default=None),
    estado: EstadoVenta | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    origen_venta: str | None = Query(default=None),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    limite: int = Query(default=100, ge=1, le=500),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    consulta = bd.query(Venta).options(
        joinedload(Venta.sucursal),
        joinedload(Venta.cliente),
        joinedload(Venta.asesor),
        joinedload(Venta.tecnico),
        joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
        joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        joinedload(Venta.pagos).joinedload(Pago.instrumento),
    )
    if sucursal_id is not None:
        consulta = consulta.filter(Venta.sucursal_id == sucursal_id)
    if estado is not None:
        consulta = consulta.filter(Venta.estado == estado.value)
    if asesor_id is not None:
        consulta = consulta.filter(Venta.asesor_id == asesor_id)
    if fecha_desde is not None:
        consulta = consulta.filter(Venta.fecha >= fecha_desde)
    if fecha_hasta is not None:
        consulta = consulta.filter(Venta.fecha <= fecha_hasta)

    ventas = consulta.order_by(Venta.id.desc()).limit(limite).all()
    if origen_venta and origen_venta.strip():
        origen_norm = normalizar_origen_venta(origen_venta)
        ventas = [
            v
            for v in ventas
            if normalizar_origen_venta(getattr(v, "origen_venta", "") or v.canal_visita) == origen_norm
        ]
    return sanear_respuesta_costos(
        [serializar_venta(v, incluir_costos) for v in ventas],
        usuario_actual.rol,
    )


@enrutador.post("/ventas", status_code=status.HTTP_201_CREATED)
def crear_venta(
    datos: VentaCrearEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or obtener_fecha_hoy()
    verificar_mes_abierto(bd, fecha_op)

    calc = evaluar_venta(
        bd=bd,
        sucursal_id=datos.sucursal_id,
        fecha_op=fecha_op,
        items=datos.items,
        pagos=datos.pagos,
        recargo_especial=datos.recargo_especial,
        vuelto_usd=datos.vuelto_usd,
        validar_disponibilidad=True,
    )

    if calc["tiene_servicio_tecnico"]:
        if datos.tecnico_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes seleccionar un Técnico responsable cuando la venta incluye Servicio Técnico / Mano de Obra.",
            )
        tecnico_obj = (
            bd.query(Usuario)
            .filter(Usuario.id == datos.tecnico_id, Usuario.activo.is_(True))
            .first()
        )
        if tecnico_obj is None or tecnico_obj.rol != RolUsuario.TECNICO.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El técnico seleccionado no existe o no tiene rol TECNICO activo.",
            )

    if calc["estado"] == EstadoVenta.CON_SALDO.value and not datos.queda_con_saldo:
        if calc["usa_cashea"]:
            mensaje_faltante = (
                f"Faltan ${redondear_usd(calc['falta_usd_regular']):.2f} USD Regular para cuadrar la venta con Cashea. "
                "Completa el pago o marca 'queda_con_saldo: true'."
            )
        else:
            mensaje_faltante = (
                f"Faltan ${redondear_usd(calc['falta_usd_promo']):.2f} USD Promo para cuadrar la venta. "
                "Completa el pago o marca 'queda_con_saldo: true'."
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=mensaje_faltante,
        )

    cashea_orden_norm: str | None = None
    if calc["usa_cashea"]:
        orden_cruda = (datos.cashea_numero_orden or datos.numero_orden_cashea or "").strip()
        if not orden_cruda:
            for p_calc in calc["pagos"]:
                if "cashea" in p_calc["instrumento"].nombre.lower():
                    ref_p = (p_calc["entrada"].referencia or "").strip()
                    if ref_p:
                        orden_cruda = ref_p
                        break
        cashea_orden_norm = re.sub(r"\s+", "", orden_cruda).upper()
        if not cashea_orden_norm:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="El número de orden de Cashea es obligatorio.",
            )
        dup_cashea = (
            bd.query(Venta)
            .filter(
                func.upper(Venta.cashea_numero_orden) == cashea_orden_norm,
                Venta.estado != EstadoVenta.ANULADA.value,
            )
            .first()
        )
        if dup_cashea is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ese número de orden de Cashea ya está registrado en la nota {dup_cashea.numero_venta}.",
            )

    # Validación obligatoria de cargador al vender equipos
    tiene_equipo_en_venta = False
    tiene_cargador_en_venta = False
    articulos_ids_vta = [d["articulo_id"] for d in calc["detalles"] if d.get("articulo_id")]
    mapa_art_vta: dict[int, CatalogoArticulo] = (
        {
            a.id: a
            for a in bd.query(CatalogoArticulo)
            .filter(CatalogoArticulo.id.in_(articulos_ids_vta))
            .all()
        }
        if articulos_ids_vta
        else {}
    )
    for det in calc["detalles"]:
        art_obj = mapa_art_vta.get(det["articulo_id"]) if det.get("articulo_id") else None
        if det.get("equipo") is not None or (art_obj is not None and art_obj.tipo == TipoArticulo.EQUIPO.value):
            tiene_equipo_en_venta = True
        sku_txt = (art_obj.sku if art_obj else "") or ""
        cat_txt = (art_obj.categoria if art_obj else "") or ""
        desc_txt = (det.get("descripcion") or "") + " " + ((art_obj.descripcion if art_obj else "") or "")
        if (
            sku_txt.strip().upper().startswith(("AC-CARG", "CARG-", "CARGADOR"))
            or "cargador" in cat_txt.lower()
            or "cargador" in desc_txt.lower()
        ):
            tiene_cargador_en_venta = True

    if tiene_equipo_en_venta and not tiene_cargador_en_venta:
        equipos_ids_v = [
            det["equipo"].id for det in calc["detalles"] if det.get("equipo") is not None
        ]
        if equipos_ids_v:
            from app.modelos_contabilidad import ComponenteInstaladoEquipo as _CompInstV
            from app.modelos_taller import Preparacion as _PrepV, PreparacionComponente as _PrepCompV

            eqs_con_carg = set()
            for ci_v in (
                bd.query(_CompInstV)
                .options(joinedload(_CompInstV.articulo))
                .filter(_CompInstV.equipo_id.in_(equipos_ids_v))
                .all()
            ):
                blob_ci = f"{ci_v.articulo.sku if ci_v.articulo else ''} {ci_v.articulo.descripcion if ci_v.articulo else ''}".lower()
                if "cargador" in blob_ci or "carg-" in blob_ci or "charger" in blob_ci:
                    eqs_con_carg.add(ci_v.equipo_id)
            for pr_v in (
                bd.query(_PrepV)
                .options(joinedload(_PrepV.componentes).joinedload(_PrepCompV.articulo))
                .filter(_PrepV.equipo_id.in_(equipos_ids_v))
                .all()
            ):
                for pc_v in pr_v.componentes or []:
                    blob_pc = f"{pc_v.articulo.sku if pc_v.articulo else ''} {pc_v.articulo.descripcion if pc_v.articulo else ''}".lower()
                    if "cargador" in blob_pc or "carg-" in blob_pc or "charger" in blob_pc:
                        eqs_con_carg.add(pr_v.equipo_id)
            if all(eid in eqs_con_carg for eid in equipos_ids_v):
                tiene_cargador_en_venta = True

    if tiene_equipo_en_venta and not tiene_cargador_en_venta and not datos.sin_cargador:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "¡Atención! Estás vendiendo un equipo sin cargador en el carrito. "
                "Agrega el cargador correspondiente o autoriza el desbloqueo (sin_cargador = true) antes de finalizar la venta."
            ),
        )

    tipo_entrega_norm = normalizar_tipo_entrega(datos.entrega)
    campos_envio = extraer_datos_envio_entrada(
        tipo_entrega_norm,
        datos.datos_entrega,
        envio_destinatario_nombre=datos.envio_destinatario_nombre,
        envio_destinatario_documento=datos.envio_destinatario_documento,
        envio_destinatario_telefono=datos.envio_destinatario_telefono,
        envio_agencia_courier=datos.envio_agencia_courier,
        envio_direccion_o_agencia=datos.envio_direccion_o_agencia,
        envio_ciudad_estado=datos.envio_ciudad_estado,
        envio_referencia=datos.envio_referencia,
        envio_modalidad_pago=datos.envio_modalidad_pago,
        envio_notas=datos.envio_notas,
    )

    numero_venta = generar_correlativo_corto(bd, Venta, Venta.numero_venta, "N")
    venta = Venta(
        numero_venta=numero_venta,
        sucursal_id=datos.sucursal_id,
        fecha=fecha_op,
        cliente_id=datos.cliente_id,
        asesor_id=datos.asesor_id,
        tecnico_id=datos.tecnico_id,
        canal_visita=datos.canal_visita.strip(),
        origen_venta=normalizar_origen_venta(datos.origen_venta or datos.canal_visita),
        tipo_entrega=tipo_entrega_norm,
        datos_entrega_json=(
            json.dumps(datos.datos_entrega, ensure_ascii=False)
            if datos.datos_entrega
            else ""
        ),
        **campos_envio,
        origen_equipo=datos.origen_equipo.strip(),
        tasa_bcv_snapshot=calc["tasa_bcv"],
        tasa_usdt_snapshot=calc["tasa_usdt"],
        recargo_porcentaje_snapshot=calc["recargo_pct"],
        recargo_especial_porcentaje=datos.recargo_especial,
        total_promo_usd=calc["total_promo_usd"],
        total_regular_usd=calc["total_regular_usd"],
        precio_regular_bs=calc["precio_regular_bs"],
        monto_financiado_cashea_usd=calc["total_cashea_usd"],
        comision_cashea_venta_total_usd=calc["comision_cashea_venta_total_usd"],
        comision_cashea_financiado_usd=calc["comision_cashea_financiado_usd"],
        iva_cashea_usd=calc["iva_cashea_usd"],
        islr_cashea_usd=calc["islr_cashea_usd"],
        total_deducciones_cashea_usd=calc["total_deducciones_cashea_usd"],
        neto_esperado_cashea_usd=calc["neto_esperado_cashea_usd"],
        cashea_numero_orden=cashea_orden_norm,
        cashea_estado_conciliacion="PENDIENTE",
        vuelto_caja_chica_usd=datos.vuelto_usd,
        es_factura=datos.es_factura,
        numero_control=datos.numero_control.strip(),
        estado=calc["estado"],
        sin_cargador=bool(datos.sin_cargador),
        motivo_sin_cargador=(datos.motivo_sin_cargador or "").strip() if datos.sin_cargador else "",
        nota=datos.nota.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(venta)
    bd.flush()

    if datos.vuelto_pago_movil is not None and (
        (datos.vuelto_pago_movil.monto_usd or Decimal("0")) > Decimal("0")
        or (datos.vuelto_pago_movil.monto_bs or Decimal("0")) > Decimal("0")
    ):
        from datetime import timedelta as _td
        from app.modelos_finanzas import VueltoPagoMovil
        from app.servicios.tasas_service import obtener_fecha_valor_bcv_esperada

        vpm = datos.vuelto_pago_movil
        tasa_usdt_ref = calc["tasa_usdt"] if calc["tasa_usdt"] > 0 else calc["tasa_bcv"]
        tasa_bcv_ref = calc["tasa_bcv"] if calc["tasa_bcv"] > 0 else tasa_usdt_ref
        if tasa_usdt_ref <= 0 and tasa_bcv_ref <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No existe tasa vigente para calcular el vuelto por Pago Móvil.",
            )

        nota_vpm = vpm.nota.strip()
        if vpm.tipo_tasa == "BS_EXACTO":
            if vpm.monto_bs is None or vpm.monto_bs <= Decimal("0"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Indica el monto exacto en Bs a devolver.",
                )
            monto_bs_v = vpm.monto_bs.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if vpm.monto_usd is not None and vpm.monto_usd > Decimal("0"):
                monto_usd_v = vpm.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                tasa_aplicada_v = (monto_bs_v / monto_usd_v).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP
                )
            else:
                tasa_aplicada_v = tasa_usdt_ref
                monto_usd_v = (monto_bs_v / tasa_usdt_ref).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            etiqueta_tasa = "[Bs exacto]"
        elif vpm.tipo_tasa == "BCV":
            if vpm.monto_usd is None or vpm.monto_usd <= Decimal("0"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Indica el monto del vuelto en USD.",
                )
            monto_usd_v = vpm.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tasa_aplicada_v = tasa_bcv_ref
            monto_bs_v = (monto_usd_v * tasa_bcv_ref).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            etiqueta_tasa = "[Tasa BCV]"
        else:
            if vpm.monto_usd is None or vpm.monto_usd <= Decimal("0"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Indica el monto del vuelto en USD.",
                )
            monto_usd_v = vpm.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tasa_aplicada_v = tasa_usdt_ref
            monto_bs_v = (monto_usd_v * tasa_usdt_ref).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            etiqueta_tasa = ""

        if etiqueta_tasa and etiqueta_tasa not in nota_vpm:
            nota_vpm = f"{etiqueta_tasa} {nota_vpm}".strip()

        fecha_limite_v = obtener_fecha_valor_bcv_esperada(fecha_op + _td(days=1))
        cliente_nom = vpm.cliente_nombre.strip()
        if not cliente_nom and venta.cliente_id:
            cli_obj = bd.query(Tercero).filter(Tercero.id == venta.cliente_id).first()
            if cli_obj:
                cliente_nom = cli_obj.nombre
        bd.add(
            VueltoPagoMovil(
                venta_id=venta.id,
                sucursal_id=venta.sucursal_id,
                cliente_nombre=cliente_nom or "Cliente general",
                banco_destino=vpm.banco_destino.strip(),
                telefono_destino=vpm.telefono_destino.strip(),
                cedula_destino=vpm.cedula_destino.strip(),
                monto_usd=monto_usd_v,
                tasa_usdt_aplicada=tasa_aplicada_v,
                monto_bs=monto_bs_v,
                fecha_creacion=fecha_op,
                fecha_limite_pago=fecha_limite_v,
                estado="PENDIENTE",
                nota=nota_vpm,
            )
        )

    for det in calc["detalles"]:
        bd.add(
            VentaDetalle(
                venta_id=venta.id,
                equipo_id=det["equipo"].id if det["equipo"] else None,
                articulo_id=det["articulo_id"],
                descripcion=det["descripcion"],
                descripcion_servicio=det["descripcion_servicio"],
                cantidad=det["cantidad"],
                precio_promo_usd=det["precio_promo_usd"],
                precio_regular_usd=det["precio_regular_usd"],
                precio_pactado_usd=det["precio_pactado_usd"],
                costo_total_snapshot_usd=det["costo_total_snapshot_usd"],
            )
        )
        if det["equipo"] is not None:
            eq = det["equipo"]
            eq.estado = EstadoEquipo.VENDIDO.value
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.VENTA.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=datos.sucursal_id,
                    cantidad=-1,
                    costo_unitario_usd=det["costo_total_snapshot_usd"],
                    documento_ref=numero_venta,
                    motivo=f"Venta {numero_venta}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif det["articulo"] is not None and det["articulo"].tipo != TipoArticulo.SERVICIO.value:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.VENTA.value,
                    articulo_id=det["articulo"].id,
                    equipo_id=None,
                    sucursal_id=datos.sucursal_id,
                    cantidad=-det["cantidad"],
                    costo_unitario_usd=det.get("costo_unitario_kardex_usd", det["costo_total_snapshot_usd"]),
                    documento_ref=numero_venta,
                    motivo=f"Venta {numero_venta}" + (" (Obsequio)" if det["precio_promo_usd"] == Decimal("0") else ""),
                    usuario_id=usuario_actual.id,
                )
            )

    parte_pago_total_usd = Decimal("0.00")
    parte_pago_seriales: list[str] = []

    for p_calc in calc["pagos"]:
        inst: InstrumentoFinanciero = p_calc["instrumento"]
        ent = p_calc["entrada"]
        es_parte_pago = "parte de pago" in inst.nombre.lower()

        if es_parte_pago:
            if (
                not ent.parte_pago_serial
                or not ent.parte_pago_modelo
                or not (ent.parte_pago_marca and ent.parte_pago_marca.strip())
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Para 'Equipo como parte de pago' debes indicar parte_pago_marca, parte_pago_modelo y parte_pago_serial.",
                )
            serial_pp = normalizar_serial(ent.parte_pago_serial)
            if bd.query(Equipo.id).filter(Equipo.serial == serial_pp).first():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"El serial de parte de pago '{serial_pp}' ya existe en el inventario.",
                )
            num_cmp = generar_correlativo(bd, Compra, Compra.numero_compra, "CMP")
            monto_pp = p_calc["usd_nominal"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            parte_pago_total_usd += monto_pp
            parte_pago_seriales.append(serial_pp)

            compra_pp = Compra(
                numero_compra=num_cmp,
                origen=OrigenCompra.PARTE_DE_PAGO.value,
                fecha=fecha_op,
                factura_orden=numero_venta,
                monto_mercancia_usd=monto_pp,
                estado=EstadoCompra.RECIBIDA.value,
                nota=f"Equipo recibido como parte de pago en {numero_venta}",
                creado_por_id=usuario_actual.id,
            )
            bd.add(compra_pp)
            bd.flush()

            obs_pp = (ent.parte_pago_observacion or "").strip()
            eq_pp = Equipo(
                serial=serial_pp,
                compra_id=compra_pp.id,
                marca=ent.parte_pago_marca.strip(),
                modelo=ent.parte_pago_modelo.strip(),
                ubicacion_id=datos.sucursal_id,
                estado=EstadoEquipo.POR_PREPARAR.value,
                costo_compra_usd=monto_pp,
                primer_costo_usd=monto_pp,
                costo_final_usd=monto_pp,
                incluye_cargador=bool(ent.parte_pago_trae_cargador),
                observaciones_llegada=obs_pp,
                nota=obs_pp or f"Recibido como parte de pago en {numero_venta}",
                recibido_por_id=usuario_actual.id,
                fecha_recepcion=fecha_op,
            )
            bd.add(eq_pp)
            bd.flush()
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=eq_pp.id,
                    sucursal_id=datos.sucursal_id,
                    cantidad=1,
                    costo_unitario_usd=monto_pp,
                    documento_ref=numero_venta,
                    motivo=f"Ingreso por parte de pago ({numero_venta})",
                    usuario_id=usuario_actual.id,
                )
            )

        estado_verif = (
            EstadoVerificacionPago.PENDIENTE.value
            if inst.requiere_verificacion
            else EstadoVerificacionPago.CONFIRMADO.value
        )
        tipo_doc = (
            TipoDocumentoPago.PARTE_DE_PAGO.value
            if es_parte_pago
            else (TipoDocumentoPago.CASHEA.value if "cashea" in inst.nombre.lower() else TipoDocumentoPago.VENTA.value)
        )
        bd.add(
            Pago(
                venta_id=venta.id,
                instrumento_id=inst.id,
                fecha=fecha_op,
                tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                tipo_documento=tipo_doc,
                monto_moneda_origen=ent.monto_moneda_origen,
                moneda=inst.moneda,
                tasa_bcv_dia=calc["tasa_bcv"],
                tasa_usdt_dia=calc["tasa_usdt"],
                usd_nominal=p_calc["usd_nominal"],
                usd_real=p_calc["usd_real"],
                cubre_promo_usd=p_calc["cubre_promo_usd"],
                referencia=ent.referencia.strip(),
                estado_verificacion=estado_verif,
            )
        )

    if calc["total_cashea_usd"] > 0:
        bd.add(
            CuentaPorCobrar(
                venta_id=venta.id,
                tipo=TipoCuentaPorCobrar.CASHEA.value,
                cliente_id=datos.cliente_id,
                monto_original_usd=calc["total_cashea_usd"],
                saldo_pendiente_usd=calc["total_cashea_usd"],
                estado=EstadoCuentaPorCobrar.PENDIENTE.value,
            )
        )

    if calc["estado"] == EstadoVenta.CON_SALDO.value and calc["falta_usd_promo"] > 0:
        bd.add(
            CuentaPorCobrar(
                venta_id=venta.id,
                tipo=TipoCuentaPorCobrar.CLIENTE.value,
                cliente_id=datos.cliente_id,
                monto_original_usd=calc["falta_usd_promo"],
                saldo_pendiente_usd=calc["falta_usd_promo"],
                estado=EstadoCuentaPorCobrar.PENDIENTE.value,
            )
        )

    if datos.cotizacion_id is not None:
        from app.modelos_operaciones import Cotizacion, EstadoCotizacion

        cot_origen = bd.query(Cotizacion).filter(Cotizacion.id == datos.cotizacion_id).first()
        if cot_origen is not None:
            cot_origen.estado = EstadoCotizacion.CONVERTIDA.value
            cot_origen.venta_id = venta.id

    # Asientos automáticos por partida doble (Venta POS: Ingreso + Costo de Ventas)
    from app.servicios.contabilidad_service import registrar_asiento

    ing_equipos_comp = Decimal("0.00")
    ing_servicios = Decimal("0.00")
    cogs_equipos = Decimal("0.00")
    cogs_componentes = Decimal("0.00")
    for det in calc["detalles"]:
        es_serv = det["articulo"] is not None and det["articulo"].tipo == TipoArticulo.SERVICIO.value
        sub_ing = (det["precio_promo_usd"] * det["cantidad"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if es_serv:
            ing_servicios += sub_ing
        else:
            ing_equipos_comp += sub_ing
            if det["equipo"] is not None:
                cogs_equipos += det["costo_total_snapshot_usd"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            elif det["articulo"] is not None:
                cogs_componentes += (
                    det.get("costo_unitario_kardex_usd", det["costo_total_snapshot_usd"]) * det["cantidad"]
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    total_ing_asiento = (ing_equipos_comp + ing_servicios).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if total_ing_asiento > Decimal("0.00"):
        cashea_asiento = min(total_ing_asiento, calc["total_cashea_usd"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        cxc_asiento = (
            min(
                (total_ing_asiento - cashea_asiento).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                calc["falta_usd_promo"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            )
            if calc["estado"] == EstadoVenta.CON_SALDO.value and calc["falta_usd_promo"] > 0
            else Decimal("0.00")
        )
        parte_pago_asiento = min(
            max(Decimal("0.00"), (total_ing_asiento - cashea_asiento - cxc_asiento).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            parte_pago_total_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        )
        caja_asiento = max(
            Decimal("0.00"),
            (total_ing_asiento - cashea_asiento - cxc_asiento - parte_pago_asiento).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        )
        lineas_vta: list[dict[str, Any]] = []
        if caja_asiento > Decimal("0.00"):
            lineas_vta.append({"codigo_cuenta": "1.1.01", "debe_usd": caja_asiento, "descripcion": f"Cobro POS {numero_venta}"})
        if parte_pago_asiento > Decimal("0.00"):
            seriales_glosa = ", ".join(parte_pago_seriales) if parte_pago_seriales else "N/A"
            lineas_vta.append(
                {
                    "codigo_cuenta": "1.1.04",
                    "debe_usd": parte_pago_asiento,
                    "descripcion": f"Ingreso de equipo como parte de pago - Venta {numero_venta} - Serial {seriales_glosa}",
                }
            )
        if cashea_asiento > Decimal("0.00"):
            lineas_vta.append({"codigo_cuenta": "1.1.03", "debe_usd": cashea_asiento, "descripcion": f"Cashea por cobrar {numero_venta}"})
        if cxc_asiento > Decimal("0.00"):
            lineas_vta.append({"codigo_cuenta": "1.1.02", "debe_usd": cxc_asiento, "descripcion": f"CxC cliente {numero_venta}"})
        if ing_equipos_comp > Decimal("0.00"):
            lineas_vta.append({"codigo_cuenta": "4.1.01", "haber_usd": ing_equipos_comp, "descripcion": f"Ingreso equipos/comp {numero_venta}"})
        if ing_servicios > Decimal("0.00"):
            lineas_vta.append({"codigo_cuenta": "4.1.02", "haber_usd": ing_servicios, "descripcion": f"Ingreso servicios {numero_venta}"})
        if len(lineas_vta) >= 2:
            registrar_asiento(
                bd,
                fecha=fecha_op,
                referencia=numero_venta,
                modulo_origen="VENTAS",
                entidad_id=venta.id,
                descripcion=f"Venta POS {numero_venta}",
                lineas=lineas_vta,
                creado_por_id=usuario_actual.id,
            )

    total_cogs = (cogs_equipos + cogs_componentes).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if total_cogs > Decimal("0.00"):
        lineas_cogs: list[dict[str, Any]] = [
            {"codigo_cuenta": "5.1.01", "debe_usd": total_cogs, "descripcion": f"Costo de ventas {numero_venta}"}
        ]
        if cogs_equipos > Decimal("0.00"):
            lineas_cogs.append({"codigo_cuenta": "1.1.04", "haber_usd": cogs_equipos, "descripcion": f"Descarga equipos {numero_venta}"})
        if cogs_componentes > Decimal("0.00"):
            lineas_cogs.append({"codigo_cuenta": "1.1.05", "haber_usd": cogs_componentes, "descripcion": f"Descarga componentes {numero_venta}"})
        registrar_asiento(
            bd,
            fecha=fecha_op,
            referencia=numero_venta,
            modulo_origen="VENTAS_COGS",
            entidad_id=venta.id,
            descripcion=f"Descarga de inventario a costo de ventas {numero_venta}",
            lineas=lineas_cogs,
            creado_por_id=usuario_actual.id,
        )

    # Doble Momento Contable Cashea:
    # Momento 1 (aquí al emitir venta): Debe 1.1.01 (inicial líquida) + Debe 1.1.03 (100% financiado Cashea) / Haber 4.1.01/4.1.02.
    # Momento 2 (en cashea_conciliacion.py al liquidar lote): Debe 1.1.01 (neto depositado) + Debe 6.3.03 (comisiones reales) / Haber 1.1.03 (100% financiado).
    # Por lo tanto, NO se registra gasto de comisiones Cashea (6.3.03) al momento de la venta.

    bd.commit()

    venta_completa = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.tecnico),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(Venta.id == venta.id)
        .first()
    )
    return sanear_respuesta_costos(
        serializar_venta(venta_completa, puede_ver_costos(usuario_actual.rol)),
        usuario_actual.rol,
    )


@enrutador.get("/ventas/reporte-canales-pdf")
def descargar_reporte_ventas_canales_pdf(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    roles_permitidos = {
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
        RolUsuario.LIDER.value,
        RolUsuario.LIDER_VENTAS.value,
        RolUsuario.ENCARGADO.value,
    }
    if usuario_actual.rol not in roles_permitidos:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para descargar el reporte de ventas por canal.",
        )

    hoy = obtener_fecha_hoy()
    fin = fecha_hasta or hoy
    inicio = fecha_desde or fin.replace(day=1)
    if inicio > fin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha de inicio no puede ser mayor que la fecha de fin.",
        )

    sede_nombre: str | None = None
    if sucursal_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if suc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sucursal no encontrada.")
        sede_nombre = suc.nombre

    q = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            func.date(Venta.fecha) >= inicio,
            func.date(Venta.fecha) <= fin,
        )
    )
    if sucursal_id is not None:
        q = q.filter(Venta.sucursal_id == sucursal_id)

    ventas = q.order_by(Venta.fecha.asc(), Venta.id.asc()).all()
    filas = [
        {
            "canal_visita": v.canal_visita,
            "sucursal": v.sucursal.nombre if v.sucursal else "Sin sede",
            "asesor": v.asesor.nombre if v.asesor else "Tienda / Sin asesor",
            "cliente": v.cliente.nombre if v.cliente else "",
            "tipo_entrega": v.tipo_entrega,
            "total_promo_usd": v.total_promo_usd,
            "total_regular_usd": v.total_regular_usd,
            "nota": v.nota,
        }
        for v in ventas
    ]

    pdf_bytes = generar_pdf_reporte_canales(
        filas,
        fecha_desde=inicio,
        fecha_hasta=fin,
        sede_nombre=sede_nombre,
        generado_por=usuario_actual.nombre,
    )
    nombre_archivo = f"Tekio_Reporte_Ventas_Canales_{inicio.isoformat()}_al_{fin.isoformat()}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )


@enrutador.get("/ventas/{venta_id}/nota-pdf")
def descargar_nota_entrega_pdf(
    venta_id: int,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.tecnico),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")

    pdf_bytes = generar_pdf_nota_entrega(venta)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Nota_{venta.numero_venta}.pdf"'},
    )


@enrutador.get("/ventas/{venta_id}/etiqueta-envio-pdf")
def descargar_etiqueta_envio_pdf(
    venta_id: int,
    bultos: int | None = Query(default=None, ge=1, le=99),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")

    tipo_norm = normalizar_tipo_entrega(venta.tipo_entrega)
    if tipo_norm not in ("DELIVERY", "ENVIO_NACIONAL"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Esta venta es de retiro en tienda y no tiene envío ni delivery asociado.",
        )

    pdf_bytes = generar_pdf_etiqueta_envio(venta, bultos=bultos)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="Etiqueta_Envio_{venta.numero_venta}.pdf"'
        },
    )


@enrutador.post("/ventas/{venta_id}/anular")
def anular_venta(
    venta_id: int,
    datos: VentaAnularEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.ANULAR_VENTA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.pagos),
            joinedload(Venta.cuentas_por_cobrar),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")
    if venta.estado == EstadoVenta.ANULADA.value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La venta ya está anulada.")

    verificar_mes_abierto(bd, venta.fecha)

    venta.estado = EstadoVenta.ANULADA.value
    venta.motivo_anulacion = datos.motivo.strip()

    for det in venta.detalles:
        if det.equipo is not None:
            det.equipo.estado = EstadoEquipo.LISTO.value
            det.equipo.ubicacion_id = venta.sucursal_id
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    articulo_id=det.articulo_id,
                    equipo_id=det.equipo.id,
                    sucursal_id=venta.sucursal_id,
                    cantidad=1,
                    costo_unitario_usd=det.costo_total_snapshot_usd,
                    documento_ref=venta.numero_venta,
                    motivo=f"Reverso por anulación de {venta.numero_venta}: {datos.motivo.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif det.articulo_id is not None:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    articulo_id=det.articulo_id,
                    equipo_id=None,
                    sucursal_id=venta.sucursal_id,
                    cantidad=det.cantidad,
                    costo_unitario_usd=det.costo_total_snapshot_usd,
                    documento_ref=venta.numero_venta,
                    motivo=f"Reverso por anulación de {venta.numero_venta}",
                    usuario_id=usuario_actual.id,
                )
            )

    for p in venta.pagos:
        p.anulado = True
    for cxc in venta.cuentas_por_cobrar:
        cxc.estado = EstadoCuentaPorCobrar.ANULADA.value
        cxc.saldo_pendiente_usd = Decimal("0")

    registrar_auditoria(
        bd,
        usuario_actual,
        "VENTAS",
        "ANULAR_VENTA",
        venta.numero_venta,
        {"estado": "CUADRADA", "total_promo_usd": float(venta.total_promo_usd)},
        {"estado": venta.estado, "motivo_anulacion": venta.motivo_anulacion},
    )
    bd.commit()
    return {
        "id": venta.id,
        "numero_venta": venta.numero_venta,
        "estado": venta.estado,
        "motivo_anulacion": venta.motivo_anulacion,
    }


# ---------------- Devoluciones (Notas de Crédito) ----------------

@enrutador.get("/devoluciones")
def listar_devoluciones(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    notas = (
        bd.query(NotaCredito)
        .options(
            joinedload(NotaCredito.venta_original),
            joinedload(NotaCredito.equipo),
            joinedload(NotaCredito.articulo),
            joinedload(NotaCredito.autorizado_por),
        )
        .order_by(NotaCredito.id.desc())
        .all()
    )
    return [
        {
            "id": n.id,
            "numero_nc": n.numero_nc,
            "venta_original_id": n.venta_original_id,
            "numero_venta": n.venta_original.numero_venta if n.venta_original else None,
            "serial": n.equipo.serial if n.equipo else None,
            "sku": n.articulo.sku if n.articulo else None,
            "cantidad": n.cantidad,
            "monto_reconocido_promo_usd": redondear_usd(n.monto_reconocido_promo_usd),
            "motivo": n.motivo,
            "estado_reingreso": n.estado_reingreso,
            "autorizado_por": n.autorizado_por.nombre if n.autorizado_por else None,
            "fecha": n.fecha.isoformat(),
        }
        for n in notas
    ]


@enrutador.post("/devoluciones", status_code=status.HTTP_201_CREATED)
def registrar_devolucion(
    datos: DevolucionCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.AUTORIZAR_REEMBOLSO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    verificar_mes_abierto(bd, hoy)

    venta = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles))
        .filter(Venta.id == datos.venta_original_id)
        .first()
    )
    if venta is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Venta original no encontrada.",
        )

    detalle_match = next(
        (
            d
            for d in venta.detalles
            if (datos.equipo_id and d.equipo_id == datos.equipo_id)
            or (datos.articulo_id and d.articulo_id == datos.articulo_id)
        ),
        None,
    )
    monto_reconocido = (
        detalle_match.precio_promo_usd * Decimal(datos.cantidad)
        if detalle_match
        else Decimal("0")
    )

    if datos.equipo_id is not None:
        eq = bd.query(Equipo).filter(Equipo.id == datos.equipo_id).first()
        if eq is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")
        eq.estado = datos.estado_reingreso.value
        eq.ubicacion_id = venta.sucursal_id
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=eq.articulo_id,
                equipo_id=eq.id,
                sucursal_id=venta.sucursal_id,
                cantidad=1,
                costo_unitario_usd=eq.costo_compra_usd,
                documento_ref=venta.numero_venta,
                motivo=f"Devolución (NC) → {datos.estado_reingreso.value}: {datos.motivo.strip()}",
                usuario_id=usuario_actual.id,
            )
        )
    elif datos.articulo_id is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=datos.articulo_id,
                equipo_id=None,
                sucursal_id=venta.sucursal_id,
                cantidad=datos.cantidad,
                costo_unitario_usd=Decimal("0"),
                documento_ref=venta.numero_venta,
                motivo=f"Devolución de artículo (NC): {datos.motivo.strip()}",
                usuario_id=usuario_actual.id,
            )
        )

    numero_nc = generar_correlativo_corto(bd, NotaCredito, NotaCredito.numero_nc, "NC")
    nc = NotaCredito(
        numero_nc=numero_nc,
        venta_original_id=venta.id,
        equipo_id=datos.equipo_id,
        articulo_id=datos.articulo_id,
        cantidad=datos.cantidad,
        monto_reconocido_promo_usd=monto_reconocido,
        motivo=datos.motivo.strip(),
        estado_reingreso=datos.estado_reingreso.value,
        autorizado_por_id=usuario_actual.id,
        fecha=hoy,
    )
    bd.add(nc)
    bd.commit()
    bd.refresh(nc)

    return {
        "id": nc.id,
        "numero_nc": nc.numero_nc,
        "venta_original_id": venta.id,
        "estado_reingreso": nc.estado_reingreso,
        "monto_reconocido_promo_usd": redondear_usd(nc.monto_reconocido_promo_usd),
    }
