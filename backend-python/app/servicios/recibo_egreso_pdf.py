from __future__ import annotations

import base64
import io
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.core.empresa import DOMICILIO_FISCAL_CORTO, RAZON_SOCIAL, RIF
from app.modelos import Usuario
from app.modelos_admin_finanzas import GastoOperativo, NominaRecibo
from app.modelos_contabilidad import Prestamo, PrestamoCuota, RepartoUtilidadDetalle
from app.modelos_finanzas import CuentaPorCobrar, Pago
from app.modelos_logistica import Compra
from app.modelos_operaciones import DevolucionGarantia, LiquidacionComision, MovimientoTesoreria
from app.utils.recibo_prestamo_doc import (
    _dimensiones_proporcionales,
    generar_recibo_prestamo_pdf,
    normalizar_imagen_comprobante,
)

ZONA_CARACAS = ZoneInfo("America/Caracas")

TIPOS_EGRESO_VALIDOS = {
    "GASTO",
    "COMPRA_CXP",
    "NOMINA_PERSONAL",
    "ADELANTO",
    "DEVOLUCION",
    "CUENTA_CORRIENTE",
    "PRESTAMO",
}


def _d2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_usd(val: Decimal | float | int) -> str:
    return f"${float(val):,.2f}"


def _ahora_caracas_txt() -> str:
    return datetime.now(ZONA_CARACAS).strftime("%d/%m/%Y %I:%M %p")


def generar_recibo_egreso_pdf(datos: dict[str, Any]) -> bytes:
    """
    Genera un Comprobante de Egreso / Recibo de Pago en hoja Carta (8.5 x 11 in)
    clonando 1:1 el diseño, paleta, tipografía, encabezados, tablas y firmas del
    recibo de préstamos de Tekio Electronics 2024, C.A.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        HRFlowable,
        Image as RLImage,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
    from app.utils.pdf_branding import dibujar_marca_de_agua

    negro = colors.HexColor("#191818")
    naranja = colors.HexColor("#E85A28")
    gris_claro = colors.HexColor("#F7F7F7")
    gris_borde = colors.HexColor("#DCDCDC")
    crema = colors.HexColor("#FDF0EB")

    nro_recibo = str(datos.get("nro_recibo") or "EGR-0000")
    titulo_badge = str(datos.get("titulo_badge") or "COMPROBANTE DE EGRESO")
    fecha_pago = str(datos.get("fecha_pago") or "")
    beneficiario = str(datos.get("beneficiario") or "Beneficiario")
    documento_origen = str(datos.get("documento_origen") or "—")
    inst_nombre = str(datos.get("inst_nombre") or "Caja / Banco")
    moneda_pago = str(datos.get("moneda_pago") or "USD")
    referencia = str(datos.get("referencia") or "N/A")
    sede_modulo = str(datos.get("sede_modulo") or "Tekio Electronics")
    estado_saldo_txt = str(datos.get("estado_saldo_txt") or "PAGADO")
    conceptos: list[tuple[str, Decimal]] = datos.get("conceptos") or []
    total_usd = _d2(datos.get("total_usd") or 0)
    monto_bs = datos.get("monto_bs")
    tasa_bcv = datos.get("tasa_bcv")
    observaciones = str(datos.get("observaciones") or "").strip()
    pie_extra = str(datos.get("pie_extra") or "").strip()
    fecha_emision = str(datos.get("fecha_emision") or _ahora_caracas_txt())
    elaborado_por = str(datos.get("elaborado_por") or "Dirección / Administración")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.45 * inch,
        rightMargin=0.45 * inch,
        topMargin=0.40 * inch,
        bottomMargin=0.40 * inch,
        title=f"Comprobante de Egreso {nro_recibo}",
        author=RAZON_SOCIAL,
    )
    base = getSampleStyleSheet()
    st_emp = ParagraphStyle("EgEmp", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10, leading=12.5, textColor=colors.white)
    st_num = ParagraphStyle("EgNum", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=11, alignment=2, textColor=colors.white)
    st_c = ParagraphStyle("EgCell", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=10.5, textColor=negro)
    st_cb = ParagraphStyle("EgCellB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.2, leading=10.5, textColor=negro)
    st_cr = ParagraphStyle("EgCellR", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=10.5, alignment=2, textColor=negro)
    st_crb = ParagraphStyle("EgCellRB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.2, leading=11.5, alignment=2, textColor=naranja)
    st_pie = ParagraphStyle("EgPie", parent=base["Normal"], fontName="Helvetica", fontSize=7.4, leading=9.5, alignment=1, textColor=colors.HexColor("#555555"))
    st_sop = ParagraphStyle("EgSop", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.0, leading=10, alignment=1, textColor=colors.HexColor("#4B5563"))

    w_total = 7.6 * inch

    header_tbl = Table(
        [
            [
                Paragraph(
                    f"<b>{RAZON_SOCIAL}</b><br/>"
                    f"<font size='7.3' color='#E5E7EB'>RIF: {RIF} · {DOMICILIO_FISCAL_CORTO}</font>",
                    st_emp,
                ),
                Paragraph(
                    f"<font color='#E85A28'><b>{titulo_badge}</b></font><br/>"
                    f"<b>{nro_recibo}</b> · Fecha: {fecha_pago}",
                    st_num,
                ),
            ]
        ],
        colWidths=[4.6 * inch, 3.0 * inch],
    )
    header_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), negro),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LINEBELOW", (0, 0), (-1, -1), 2.0, naranja),
            ]
        )
    )

    info_tbl = Table(
        [
            [
                Paragraph("Beneficiario:", st_cb),
                Paragraph(beneficiario, st_c),
                Paragraph("Documento / Origen:", st_cb),
                Paragraph(documento_origen, st_c),
            ],
            [
                Paragraph("Cuenta / Caja:", st_cb),
                Paragraph(f"{inst_nombre} ({moneda_pago})", st_c),
                Paragraph("Referencia:", st_cb),
                Paragraph(referencia, st_c),
            ],
            [
                Paragraph("Sede / Módulo:", st_cb),
                Paragraph(sede_modulo, st_c),
                Paragraph("Estado / Saldo:", st_cb),
                Paragraph(f"<b>{estado_saldo_txt}</b>", st_c),
            ],
        ],
        colWidths=[1.25 * inch, 2.55 * inch, 1.35 * inch, 2.45 * inch],
    )
    info_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), gris_claro),
                ("BOX", (0, 0), (-1, -1), 0.5, gris_borde),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, gris_borde),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3.8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.8),
            ]
        )
    )

    filas_det: list[list[Any]] = [
        [
            Paragraph('<font color="white"><b>Concepto / Detalle del Egreso</b></font>', st_c),
            Paragraph('<font color="white"><b>Monto</b></font>', st_cr),
        ]
    ]
    for desc_item, monto_item in conceptos:
        filas_det.append(
            [
                Paragraph(str(desc_item), st_c),
                Paragraph(f"{_fmt_usd(monto_item)} USD", st_cr),
            ]
        )
    idx_total = len(filas_det)
    filas_det.append(
        [
            Paragraph("<b>TOTAL PAGADO EN ESTE COMPROBANTE</b>", st_cb),
            Paragraph(f"<b>{_fmt_usd(total_usd)} USD</b>", st_crb),
        ]
    )
    if monto_bs is not None and float(monto_bs) > 0:
        tasa_txt = f" (Tasa BCV: Bs. {float(tasa_bcv):,.4f})" if tasa_bcv and float(tasa_bcv) > 0 else ""
        filas_det.append(
            [
                Paragraph(f"Equivalente pagado en Bolívares{tasa_txt}", st_c),
                Paragraph(f"Bs. {float(monto_bs):,.2f}", st_cr),
            ]
        )

    det_tbl = Table(filas_det, colWidths=[5.4 * inch, 2.2 * inch])
    det_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), negro),
                ("BACKGROUND", (0, idx_total), (-1, idx_total), crema),
                ("BOX", (0, 0), (-1, -1), 0.6, gris_borde),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, gris_borde),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )

    firmas_tbl = Table(
        [
            [
                Paragraph(f"____________________________________<br/><b>Entregado por</b> · {RAZON_SOCIAL}", st_pie),
                Paragraph(f"____________________________________<br/><b>Recibido conforme</b> · {beneficiario}", st_pie),
            ]
        ],
        colWidths=[w_total / 2, w_total / 2],
    )

    elementos: list[Any] = [
        header_tbl,
        Spacer(1, 0.14 * inch),
        info_tbl,
        Spacer(1, 0.14 * inch),
        det_tbl,
    ]
    if observaciones:
        elementos.append(Spacer(1, 0.10 * inch))
        elementos.append(Paragraph(f"<b>Observaciones:</b> {observaciones}", st_c))

    pie_linea = f"Elaborado por: {elaborado_por} · Emitido: {fecha_emision} (America/Caracas)"
    if pie_extra:
        pie_linea = f"{pie_extra} · {pie_linea}"

    elementos.extend(
        [
            Spacer(1, 0.36 * inch),
            firmas_tbl,
            Spacer(1, 0.10 * inch),
            HRFlowable(width="100%", thickness=0.4, color=gris_borde, spaceAfter=3),
            Paragraph(pie_linea, st_pie),
        ]
    )

    img_bytes: bytes | None = datos.get("comprobante_bytes")
    if img_bytes:
        try:
            jpg_bytes, img_w, img_h = normalizar_imagen_comprobante(img_bytes)
            disp_w, disp_h = _dimensiones_proporcionales(
                img_w, img_h, max_w=7.1 * inch, max_h=4.35 * inch
            )
            rl_img = RLImage(io.BytesIO(jpg_bytes), width=disp_w, height=disp_h)
            soporte_tbl = Table(
                [
                    [Paragraph("COMPROBANTE / FOTO DE SOPORTE ADJUNTO", st_sop)],
                    [rl_img],
                ],
                colWidths=[w_total],
            )
            soporte_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (0, 0), gris_claro),
                        ("BACKGROUND", (0, 1), (0, 1), colors.white),
                        ("BOX", (0, 0), (-1, -1), 0.7, gris_borde),
                        ("LINEBELOW", (0, 0), (0, 0), 0.4, gris_borde),
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (0, 0), 4),
                        ("BOTTOMPADDING", (0, 0), (0, 0), 4),
                        ("TOPPADDING", (0, 1), (0, 1), 8),
                        ("BOTTOMPADDING", (0, 1), (0, 1), 8),
                    ]
                )
            )
            elementos.append(Spacer(1, 0.22 * inch))
            elementos.append(soporte_tbl)
        except Exception:
            pass

    doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return buf.getvalue()


def construir_recibo_egreso_por_tipo(
    bd: Session,
    *,
    tipo: str,
    movimiento_id: int,
    usuario_actual: Usuario,
) -> tuple[bytes, str]:
    """Resuelve los datos del egreso según `tipo` y devuelve (pdf_bytes, filename)."""
    tipo_norm = (tipo or "").strip().upper()
    if tipo_norm not in TIPOS_EGRESO_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tipo de egreso inválido '{tipo}'. Valores permitidos: {', '.join(sorted(TIPOS_EGRESO_VALIDOS))}.",
        )

    elaborado_por = usuario_actual.nombre or "Administración"
    emision = _ahora_caracas_txt()

    # 1. PRESTAMO (compatibilidad 100% con el generador oficial de préstamos)
    if tipo_norm == "PRESTAMO":
        cuota = (
            bd.query(PrestamoCuota)
            .filter(PrestamoCuota.id == movimiento_id)
            .first()
        )
        if cuota is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuota de préstamo no encontrada.")
        from app.rutas.contabilidad_prestamos import _preparar_datos_recibo_abono

        datos_p = _preparar_datos_recibo_abono(bd, cuota.prestamo_id, cuota.id)
        return (
            generar_recibo_prestamo_pdf(datos_p),
            f"Recibo_Egreso_PRESTAMO_{cuota.prestamo_id}_C{cuota.nro_cuota}.pdf",
        )

    # 2. GASTO (GastoOperativo)
    if tipo_norm == "GASTO":
        gasto = (
            bd.query(GastoOperativo)
            .options(joinedload(GastoOperativo.instrumento), joinedload(GastoOperativo.sucursal))
            .filter(GastoOperativo.id == movimiento_id)
            .first()
        )
        if gasto is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gasto operativo no encontrado.")
        mon = (gasto.moneda or "USD").upper()
        monto_bs = gasto.monto_origen if mon == "BS" else None
        tasa_ref = gasto.tasa_referencia_aplicada or gasto.tasa_bcv
        eq_usdt = gasto.equivalente_usdt
        pie_usdt = f"Costo Real USDT: {_fmt_usd(eq_usdt)} USDT" if eq_usdt is not None else ""
        comp_bytes = None
        if gasto.comprobante_imagen_b64 and (gasto.comprobante_mime or "image/jpeg") != "application/pdf":
            try:
                comp_bytes = base64.b64decode(gasto.comprobante_imagen_b64)
            except Exception:
                comp_bytes = None
        datos = {
            "nro_recibo": gasto.codigo or f"GAS-{gasto.id:04d}",
            "titulo_badge": "COMPROBANTE DE EGRESO · GASTO",
            "fecha_pago": gasto.fecha.strftime("%d/%m/%Y") if gasto.fecha else "",
            "beneficiario": gasto.proveedor or "Proveedor / Beneficiario General",
            "documento_origen": f"{gasto.codigo} ({gasto.categoria})",
            "inst_nombre": gasto.instrumento.nombre if gasto.instrumento else "Caja / Banco",
            "moneda_pago": mon,
            "referencia": gasto.referencia_pago or gasto.factura_comprobante or "N/A",
            "sede_modulo": gasto.sucursal.nombre if gasto.sucursal else "Administración Central",
            "estado_saldo_txt": "PAGADO · Con soporte" if gasto.comprobante_imagen_b64 else "PAGADO",
            "conceptos": [(gasto.descripcion or f"Gasto operativo {gasto.categoria}", _d2(gasto.monto_usd))],
            "total_usd": _d2(gasto.monto_usd),
            "monto_bs": monto_bs,
            "tasa_bcv": tasa_ref,
            "observaciones": f"Factura / Comprobante: {gasto.factura_comprobante}" if gasto.factura_comprobante else "",
            "pie_extra": pie_usdt,
            "comprobante_bytes": comp_bytes,
            "fecha_emision": emision,
            "elaborado_por": elaborado_por,
        }
        return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_{gasto.codigo}.pdf"

    # 3. COMPRA_CXP (Compra o Pago de compra/CxP)
    if tipo_norm == "COMPRA_CXP":
        compra = (
            bd.query(Compra)
            .options(joinedload(Compra.proveedor))
            .filter(Compra.id == movimiento_id)
            .first()
        )
        if compra is not None:
            pago_rel = (
                bd.query(Pago)
                .options(joinedload(Pago.instrumento))
                .filter(
                    Pago.anulado.is_(False),
                    Pago.nota.ilike(f"%{compra.numero_compra}%"),
                )
                .order_by(Pago.id.desc())
                .first()
            )
            inst_nom = pago_rel.instrumento.nombre if pago_rel and pago_rel.instrumento else "Caja / Banco / Compensación"
            mon = (pago_rel.moneda if pago_rel else compra.moneda or "USD").upper()
            ref = (pago_rel.referencia if pago_rel and pago_rel.referencia else compra.factura_orden) or "N/A"
            monto_pagado = _d2(pago_rel.usd_nominal) if pago_rel else _d2(compra.monto_mercancia_usd)
            monto_bs = pago_rel.monto_moneda_origen if pago_rel and mon == "BS" else None
            tasa_bcv = pago_rel.tasa_bcv_dia if pago_rel else None
            saldo_rest = _d2(compra.saldo_pendiente_usd)
            datos = {
                "nro_recibo": f"EGR-CXP-{compra.id:04d}",
                "titulo_badge": "COMPROBANTE DE EGRESO · COMPRA / CxP",
                "fecha_pago": (pago_rel.fecha if pago_rel else compra.fecha).strftime("%d/%m/%Y"),
                "beneficiario": compra.proveedor.nombre if compra.proveedor else "Proveedor",
                "documento_origen": f"{compra.numero_compra}" + (f" · Fact: {compra.factura_orden}" if compra.factura_orden else ""),
                "inst_nombre": inst_nom,
                "moneda_pago": mon,
                "referencia": ref,
                "sede_modulo": f"Compras / CxP ({compra.origen})",
                "estado_saldo_txt": "SALDADA ($0.00)" if saldo_rest <= 0 else f"Saldo CxP: {_fmt_usd(saldo_rest)}",
                "conceptos": [
                    (
                        f"Pago de Compra / Abono a CxP {compra.numero_compra}"
                        + (f" — {compra.descripcion_lote}" if compra.descripcion_lote else ""),
                        monto_pagado,
                    )
                ],
                "total_usd": monto_pagado,
                "monto_bs": monto_bs,
                "tasa_bcv": tasa_bcv,
                "observaciones": compra.nota or "",
                "pie_extra": f"Monto total compra: {_fmt_usd(compra.monto_mercancia_usd)}",
                "fecha_emision": emision,
                "elaborado_por": elaborado_por,
            }
            return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_CxP_{compra.numero_compra}.pdf"

        pago = bd.query(Pago).options(joinedload(Pago.instrumento)).filter(Pago.id == movimiento_id).first()
        if pago is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra o pago de CxP no encontrado.")
        mon = (pago.moneda or "USD").upper()
        datos = {
            "nro_recibo": f"EGR-PAGO-{pago.id:05d}",
            "titulo_badge": "COMPROBANTE DE EGRESO · COMPRA / CxP",
            "fecha_pago": pago.fecha.strftime("%d/%m/%Y") if pago.fecha else "",
            "beneficiario": "Proveedor",
            "documento_origen": f"Pago #{pago.id} ({pago.tipo_documento})",
            "inst_nombre": pago.instrumento.nombre if pago.instrumento else "Caja / Banco",
            "moneda_pago": mon,
            "referencia": pago.referencia or "N/A",
            "sede_modulo": "Compras / CxP",
            "estado_saldo_txt": "PAGADO",
            "conceptos": [(pago.nota or f"Pago a proveedor #{pago.id}", _d2(pago.usd_nominal))],
            "total_usd": _d2(pago.usd_nominal),
            "monto_bs": pago.monto_moneda_origen if mon == "BS" else None,
            "tasa_bcv": pago.tasa_bcv_dia,
            "fecha_emision": emision,
            "elaborado_por": elaborado_por,
        }
        return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_CxP_Pago_{pago.id}.pdf"

    # 4. ADELANTO (CuentaPorCobrar de adelanto personal con soporte de tasa y foto)
    if tipo_norm == "ADELANTO":
        cxc = (
            bd.query(CuentaPorCobrar)
            .options(joinedload(CuentaPorCobrar.cliente), joinedload(CuentaPorCobrar.sucursal))
            .filter(CuentaPorCobrar.id == movimiento_id)
            .first()
        )
        if cxc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Adelanto de personal no encontrado.")
        comp_bytes = None
        if cxc.comprobante_imagen_b64 and (cxc.comprobante_mime or "image/jpeg") != "application/pdf":
            try:
                comp_bytes = base64.b64decode(cxc.comprobante_imagen_b64)
            except Exception:
                comp_bytes = None
        mon = (cxc.moneda_entrega or "USD").upper()
        ref_tasa = (
            f"Bs {float(cxc.monto_bs):,.2f} @ {cxc.tipo_tasa or 'USDT'} {float(cxc.tasa_aplicada or 0):,.4f}"
            if mon == "BS" and cxc.monto_bs is not None
            else f"{_fmt_usd(cxc.monto_original_usd)} {mon}"
        )
        datos = {
            "nro_recibo": cxc.nro_nota_anterior or f"ADEL-{cxc.id:04d}",
            "titulo_badge": "COMPROBANTE DE EGRESO · ADELANTO",
            "fecha_pago": cxc.fecha_venta_original.strftime("%d/%m/%Y") if cxc.fecha_venta_original else "",
            "beneficiario": cxc.cliente.nombre if cxc.cliente else "Colaborador",
            "documento_origen": f"Adelanto Nómina #{cxc.id}",
            "inst_nombre": "Tesorería / Caja",
            "moneda_pago": mon,
            "referencia": ref_tasa,
            "sede_modulo": cxc.sucursal.nombre if cxc.sucursal else "Administración Central",
            "estado_saldo_txt": f"Saldo a descontar: {_fmt_usd(cxc.saldo_pendiente_usd)}",
            "conceptos": [(f"Adelanto de Sueldo ({ref_tasa})", _d2(cxc.monto_original_usd))],
            "total_usd": _d2(cxc.monto_original_usd),
            "monto_bs": cxc.monto_bs if mon == "BS" else None,
            "tasa_bcv": cxc.tasa_aplicada if mon == "BS" else None,
            "observaciones": cxc.observaciones or "",
            "comprobante_bytes": comp_bytes,
            "fecha_emision": emision,
            "elaborado_por": elaborado_por,
        }
        return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_Adelanto_{cxc.id}.pdf"

    # 5. NOMINA_PERSONAL (LiquidacionComision, NominaRecibo o GastoOperativo de personal)
    if tipo_norm == "NOMINA_PERSONAL":
        liq = (
            bd.query(LiquidacionComision)
            .options(joinedload(LiquidacionComision.usuario), joinedload(LiquidacionComision.instrumento))
            .filter(LiquidacionComision.id == movimiento_id)
            .first()
        )
        if liq is not None:
            datos = {
                "nro_recibo": liq.codigo or f"LIQ-COM-{liq.id:04d}",
                "titulo_badge": "COMPROBANTE DE EGRESO · COMISIONES",
                "fecha_pago": (liq.fecha_pago or liq.fecha_fin).strftime("%d/%m/%Y"),
                "beneficiario": liq.usuario.nombre if liq.usuario else "Colaborador",
                "documento_origen": f"Liquidación {liq.codigo} ({liq.fecha_inicio.strftime('%d/%m')} - {liq.fecha_fin.strftime('%d/%m/%Y')})",
                "inst_nombre": liq.instrumento.nombre if liq.instrumento else "Caja / Banco",
                "moneda_pago": (liq.instrumento.moneda if liq.instrumento else "USD").upper(),
                "referencia": liq.referencia or "N/A",
                "sede_modulo": "Nómina y Comisiones",
                "estado_saldo_txt": liq.estado or "PAGADA",
                "conceptos": [(f"Liquidación de Comisiones ({liq.fecha_inicio.strftime('%d/%m/%Y')} al {liq.fecha_fin.strftime('%d/%m/%Y')})", _d2(liq.monto_total_usd))],
                "total_usd": _d2(liq.monto_total_usd),
                "observaciones": liq.notas or "",
                "fecha_emision": emision,
                "elaborado_por": elaborado_por,
            }
            return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_Comision_{liq.codigo}.pdf"

        rec_nom = (
            bd.query(NominaRecibo)
            .options(joinedload(NominaRecibo.empleado), joinedload(NominaRecibo.periodo))
            .filter(NominaRecibo.id == movimiento_id)
            .first()
        )
        if rec_nom is not None:
            per_txt = rec_nom.periodo.codigo if rec_nom.periodo else f"Período #{rec_nom.periodo_id}"
            conceptos_nom: list[tuple[str, Decimal]] = [
                (f"Sueldo / Devengado Quincenal ({per_txt})", _d2(rec_nom.salario_base_usd)),
            ]
            if _d2(rec_nom.bonos_usd) > 0:
                conceptos_nom.append(("Bonos / Incentivos", _d2(rec_nom.bonos_usd)))
            if _d2(rec_nom.adelantos_usd) > 0:
                conceptos_nom.append(("(-) Descuento de Adelantos", -_d2(rec_nom.adelantos_usd)))
            datos = {
                "nro_recibo": f"EGR-NOM-{rec_nom.id:04d}",
                "titulo_badge": "COMPROBANTE DE EGRESO · NÓMINA",
                "fecha_pago": (rec_nom.periodo.fecha_fin if rec_nom.periodo else datetime.now(ZONA_CARACAS).date()).strftime("%d/%m/%Y"),
                "beneficiario": rec_nom.empleado.nombre if rec_nom.empleado else "Colaborador",
                "documento_origen": f"Nómina {per_txt}",
                "inst_nombre": "Tesorería / Nómina",
                "moneda_pago": "USD",
                "referencia": per_txt,
                "sede_modulo": "Nómina y Laboral",
                "estado_saldo_txt": "PAGADO",
                "conceptos": conceptos_nom,
                "total_usd": _d2(rec_nom.neto_pagar_usd),
                "observaciones": rec_nom.notas or "",
                "fecha_emision": emision,
                "elaborado_por": elaborado_por,
            }
            return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_Nomina_{rec_nom.id}.pdf"

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro de nómina o comisión no encontrado.")

    # 5. DEVOLUCION (DevolucionGarantia)
    if tipo_norm == "DEVOLUCION":
        dev = (
            bd.query(DevolucionGarantia)
            .options(joinedload(DevolucionGarantia.venta), joinedload(DevolucionGarantia.instrumento))
            .filter(DevolucionGarantia.id == movimiento_id)
            .first()
        )
        if dev is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Devolución / reembolso no encontrado.")
        cli_nom = dev.venta.cliente.nombre if dev.venta and dev.venta.cliente else "Cliente"
        num_v = dev.venta.numero_venta if dev.venta else f"Venta #{dev.venta_id}"
        monto_dev = abs(_d2(dev.diferencia_usd))
        datos = {
            "nro_recibo": dev.numero_operacion or f"DEV-{dev.id:04d}",
            "titulo_badge": "COMPROBANTE DE EGRESO · DEVOLUCIÓN",
            "fecha_pago": dev.fecha.strftime("%d/%m/%Y") if dev.fecha else "",
            "beneficiario": cli_nom,
            "documento_origen": f"{dev.numero_operacion} · Nota {num_v}",
            "inst_nombre": dev.instrumento.nombre if dev.instrumento else ("Saldo a Favor" if dev.dejar_saldo_favor else "Caja / Banco"),
            "moneda_pago": (dev.instrumento.moneda if dev.instrumento else "USD").upper(),
            "referencia": dev.referencia_pago or "N/A",
            "sede_modulo": f"Devoluciones ({dev.tipo_resolucion})",
            "estado_saldo_txt": "REEMBOLSADO",
            "conceptos": [(f"Reembolso / Devolución {dev.numero_operacion} sobre {num_v}", monto_dev)],
            "total_usd": monto_dev,
            "observaciones": dev.motivo or "",
            "fecha_emision": emision,
            "elaborado_por": elaborado_por,
        }
        return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_Devolucion_{dev.numero_operacion}.pdf"

    # 6. CUENTA_CORRIENTE (RepartoUtilidadDetalle, MovimientoTesoreria o Pago)
    rep = (
        bd.query(RepartoUtilidadDetalle)
        .options(joinedload(RepartoUtilidadDetalle.socio), joinedload(RepartoUtilidadDetalle.instrumento))
        .filter(RepartoUtilidadDetalle.id == movimiento_id)
        .first()
    )
    if rep is not None:
        datos = {
            "nro_recibo": f"EGR-SOC-{rep.id:04d}",
            "titulo_badge": "COMPROBANTE DE EGRESO · SOCIO / REPARTO",
            "fecha_pago": (rep.fecha_pago or datetime.now(ZONA_CARACAS).date()).strftime("%d/%m/%Y"),
            "beneficiario": rep.socio.nombre if rep.socio else "Socio",
            "documento_origen": f"Reparto Utilidades #{rep.reparto_id} ({rep.porcentaje_aplicado}%)",
            "inst_nombre": rep.instrumento.nombre if rep.instrumento else "Caja / Banco",
            "moneda_pago": (rep.instrumento.moneda if rep.instrumento else "USD").upper(),
            "referencia": rep.referencia_pago or "N/A",
            "sede_modulo": "Cuenta Corriente Socios / Utilidades",
            "estado_saldo_txt": rep.estado or "PAGADO",
            "conceptos": [(f"Pago / Retiro de Utilidades ({rep.porcentaje_aplicado}% participación)", _d2(rep.monto_usd))],
            "total_usd": _d2(rep.monto_usd),
            "fecha_emision": emision,
            "elaborado_por": elaborado_por,
        }
        return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_Socio_{rep.id}.pdf"

    mov_tes = (
        bd.query(MovimientoTesoreria)
        .options(joinedload(MovimientoTesoreria.instrumento_origen), joinedload(MovimientoTesoreria.instrumento_destino))
        .filter(MovimientoTesoreria.id == movimiento_id)
        .first()
    )
    if mov_tes is not None:
        mon = (mov_tes.moneda_origen or "USD").upper()
        total_u = _d2(mov_tes.monto_destino) if mov_tes.moneda_destino in ("USD", "USDT") else _d2(mov_tes.monto_origen)
        datos = {
            "nro_recibo": mov_tes.codigo or f"TES-{mov_tes.id:04d}",
            "titulo_badge": "COMPROBANTE DE EGRESO · TESORERÍA",
            "fecha_pago": mov_tes.fecha.strftime("%d/%m/%Y") if mov_tes.fecha else "",
            "beneficiario": mov_tes.instrumento_destino.nombre if mov_tes.instrumento_destino else "Contraparte / Tesorería",
            "documento_origen": f"{mov_tes.codigo} ({mov_tes.tipo})",
            "inst_nombre": mov_tes.instrumento_origen.nombre if mov_tes.instrumento_origen else "Caja / Banco",
            "moneda_pago": mon,
            "referencia": mov_tes.referencia or "N/A",
            "sede_modulo": "Tesorería / Cuenta Corriente",
            "estado_saldo_txt": "EJECUTADO",
            "conceptos": [(mov_tes.notas or f"Movimiento de tesorería {mov_tes.tipo}", total_u)],
            "total_usd": total_u,
            "monto_bs": mov_tes.monto_origen if mon == "BS" else None,
            "tasa_bcv": mov_tes.tasa_referencia_bcv,
            "fecha_emision": emision,
            "elaborado_por": elaborado_por,
        }
        return generar_recibo_egreso_pdf(datos), f"Recibo_Egreso_Tesoreria_{mov_tes.codigo}.pdf"

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Movimiento de cuenta corriente no encontrado.")
