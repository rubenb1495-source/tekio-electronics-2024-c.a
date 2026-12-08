from __future__ import annotations

import io
import json
from datetime import timezone
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.configuracion import configuracion
from app.core.empresa import DOMICILIO_FISCAL_CORTO, RAZON_SOCIAL, RIF, TELEFONO_SOPORTE
from app.modelos_taller import OrdenRecepcionTecnica, TipoOrdenRecepcion

NARANJA_TEKIO = colors.HexColor("#E85A28")
NARANJA_SUAVE = colors.HexColor("#FDF0EB")
CARBON_TEKIO = colors.HexColor("#191818")
AMBAR_BORDE = colors.HexColor("#D97706")
AMBAR_FONDO = colors.HexColor("#FFFBEB")
ROJO_ALERTA = colors.HexColor("#B91C1C")
VERDE_OK = colors.HexColor("#15803D")
GRIS_BORDE = colors.HexColor("#CBD5E1")
GRIS_TEXTO = colors.HexColor("#525252")
NEGRO = colors.HexColor("#191818")


def _wrap_text(c: canvas.Canvas, texto: str, font: str, size: int, max_width: float) -> list[str]:
    if not texto:
        return ["-"]
    lineas: list[str] = []
    for parrafo in str(texto).splitlines():
        palabras = parrafo.split()
        if not palabras:
            lineas.append("")
            continue
        actual = palabras[0]
        for pal in palabras[1:]:
            prueba = f"{actual} {pal}"
            if c.stringWidth(prueba, font, size) <= max_width:
                actual = prueba
            else:
                lineas.append(actual)
                actual = pal
        lineas.append(actual)
    return lineas or ["-"]


def _dibujar_seccion(c: canvas.Canvas, titulo: str, x: float, y: float, w: float) -> float:
    c.setFillColor(NARANJA_SUAVE)
    c.setStrokeColor(GRIS_BORDE)
    c.setLineWidth(0.6)
    c.rect(x, y - 16, w, 16, fill=1, stroke=1)
    c.setFillColor(NARANJA_TEKIO)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(x + 6, y - 11.5, titulo.upper())
    c.setFillColor(NEGRO)
    return y - 26


def generar_pdf_recepcion_tecnica(orden: OrdenRecepcionTecnica) -> bytes:
    """Genera el Comprobante Oficial de Recepción Técnica (Garantía / Servicio Técnico) de Tekio Electronics."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    ancho, alto = letter
    margen_x = 40
    ancho_util = ancho - 2 * margen_x

    es_garantia = orden.tipo_orden == TipoOrdenRecepcion.GARANTIA.value
    titulo_doc = (
        "COMPROBANTE DE RECEPCIÓN DE GARANTÍA"
        if es_garantia
        else "COMPROBANTE DE RECEPCIÓN DE SERVICIO TÉCNICO"
    )

    # Encabezado Tekio
    c.setFillColor(CARBON_TEKIO)
    c.rect(0, alto - 78, ancho, 78, fill=1, stroke=0)
    c.setFillColor(NARANJA_TEKIO)
    c.rect(0, alto - 82, ancho, 4, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(margen_x, alto - 30, RAZON_SOCIAL)
    c.setFont("Helvetica", 8)
    c.drawString(margen_x, alto - 44, f"RIF: {RIF}  ·  Soporte Técnico: {TELEFONO_SOPORTE}")
    c.drawString(margen_x, alto - 56, DOMICILIO_FISCAL_CORTO[:95])

    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(ancho - margen_x, alto - 30, orden.codigo)
    c.setFont("Helvetica", 8.5)
    c.drawRightString(ancho - margen_x, alto - 44, f"Estado: {orden.estado.replace('_', ' ')}")
    if orden.fecha_recepcion:
        dt = orden.fecha_recepcion
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        fecha_str = dt.astimezone(ZoneInfo(getattr(configuracion, "ZONA_HORARIA", "America/Caracas"))).strftime("%d/%m/%Y %I:%M %p")
    else:
        fecha_str = "-"
    c.drawRightString(ancho - margen_x, alto - 56, f"Fecha: {fecha_str}")

    y = alto - 102
    c.setFillColor(CARBON_TEKIO)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(margen_x, y, titulo_doc)
    y -= 18

    # 1. Datos del Cliente y Recepción
    y = _dibujar_seccion(c, "1. Datos del Cliente y Recepción", margen_x, y, ancho_util)
    c.setFont("Helvetica", 8.5)
    suc_nom = orden.sucursal.nombre if orden.sucursal else "-"
    rec_nom = orden.recibido_por.nombre if orden.recibido_por else "-"
    tec_nom = orden.tecnico_asignado.nombre if orden.tecnico_asignado else "Por asignar"
    c.drawString(margen_x, y, f"Cliente: {orden.cliente_nombre}   |   Cédula/RIF: {orden.cliente_documento or '-'}")
    y -= 13
    c.drawString(margen_x, y, f"Teléfono: {orden.cliente_telefono or '-'}   |   Sede: {suc_nom}")
    y -= 13
    c.drawString(margen_x, y, f"Recibido por: {rec_nom}   |   Técnico asignado: {tec_nom}")
    y -= 16

    if es_garantia:
        dias = orden.dias_transcurridos_garantia
        vig_txt = "VIGENTE" if (dias is not None and dias <= 90) else "FUERA DE PLAZO / VERIFICAR"
        c.setFont("Helvetica-Bold", 8.5)
        c.setFillColor(VERDE_OK if vig_txt == "VIGENTE" else ROJO_ALERTA)
        c.drawString(
            margen_x,
            y,
            f"Nota de Venta: {orden.numero_nota_venta or '-'}  ·  Fecha Venta: {orden.fecha_venta or '-'}  ·  Días transcurridos: {dias if dias is not None else '-'} ({vig_txt})",
        )
        c.setFillColor(NEGRO)
        y -= 16

    # 2. Datos del Equipo
    y = _dibujar_seccion(c, "2. Datos del Equipo", margen_x, y, ancho_util)
    c.setFont("Helvetica", 8.5)
    c.drawString(margen_x, y, f"Marca / Modelo: {(orden.marca + ' ' + orden.modelo).strip()}   |   Serial: {orden.serial or '-'}")
    y -= 13
    c.drawString(margen_x, y, f"Especificaciones: {orden.especificaciones or '-'}   |   Clave acceso: {orden.clave_acceso or 'No suministrada'}")
    y -= 13
    try:
        acc_list = json.loads(orden.accesorios_entregados_json or "[]")
    except Exception:
        acc_list = []
    acc_txt = ", ".join(acc_list) if acc_list else "Ninguno"
    if orden.accesorios_otros:
        acc_txt = f"{acc_txt} · Otros: {orden.accesorios_otros}"
    c.drawString(margen_x, y, f"Accesorios entregados: {acc_txt[:105]}")
    y -= 18

    # 3. Falla declarada y Checklists
    y = _dibujar_seccion(c, "3. Falla Reportada y Condiciones de Ingreso", margen_x, y, ancho_util)
    for etiqueta, contenido in [
        ("Falla declarada por el cliente", orden.falla_declarada_cliente),
        ("Detalles estéticos al recibir", orden.detalles_esteticos or "Sin observaciones"),
        ("Revisión de sistema al recibir", orden.detalles_sistema_recepcion or "Sin observaciones"),
    ]:
        c.setFont("Helvetica-Bold", 8)
        c.drawString(margen_x, y, f"{etiqueta}:")
        y -= 11
        c.setFont("Helvetica", 8)
        for linea in _wrap_text(c, contenido, "Helvetica", 8, ancho_util)[:4]:
            c.drawString(margen_x + 6, y, linea)
            y -= 11
        y -= 4

    if orden.equipo_llega_apagado:
        c.setFillColor(AMBAR_FONDO)
        c.setStrokeColor(AMBAR_BORDE)
        c.rect(margen_x, y - 24, ancho_util, 24, fill=1, stroke=1)
        c.setFillColor(ROJO_ALERTA)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(
            margen_x + 8,
            y - 15,
            "AVISO: El equipo ingresa APAGADO / SIN ENCENDER. No es posible validar pantalla, teclado o componentes hasta diagnóstico.",
        )
        c.setFillColor(NEGRO)
        y -= 34

    if not es_garantia:
        y = _dibujar_seccion(c, "4. Costo de Revisión y Condiciones de Servicio Técnico", margen_x, y, ancho_util)
        costo = float(orden.costo_revision_usd or 0)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(
            margen_x,
            y,
            f"Costo de revisión técnica: ${costo:,.2f} USD (exonerado si se aprueba la reparación).",
        )
        y -= 14

    if orden.diagnostico_tecnico or orden.solucion_aplicada:
        y = _dibujar_seccion(c, "Diagnóstico Técnico y Solución", margen_x, y, ancho_util)
        c.setFont("Helvetica", 8)
        if orden.diagnostico_tecnico:
            for linea in _wrap_text(c, f"Diagnóstico: {orden.diagnostico_tecnico}", "Helvetica", 8, ancho_util)[:3]:
                c.drawString(margen_x, y, linea)
                y -= 11
        if orden.solucion_aplicada:
            for linea in _wrap_text(c, f"Solución: {orden.solucion_aplicada}", "Helvetica", 8, ancho_util)[:3]:
                c.drawString(margen_x, y, linea)
                y -= 11

    # Cláusula legal breve y firmas
    y_firmas = max(72, min(y - 36, 120))
    c.setFont("Helvetica", 7)
    c.setFillColor(GRIS_TEXTO)
    c.drawString(
        margen_x,
        y_firmas + 32,
        "El cliente declara haber respaldado su información. Tekio Electronics no se hace responsable por pérdida de datos durante el diagnóstico.",
    )
    c.setStrokeColor(CARBON_TEKIO)
    c.setLineWidth(0.8)
    c.line(margen_x, y_firmas, margen_x + 200, y_firmas)
    c.line(ancho - margen_x - 200, y_firmas, ancho - margen_x, y_firmas)
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(CARBON_TEKIO)
    c.drawCentredString(margen_x + 100, y_firmas - 12, f"Cliente: {orden.cliente_nombre[:32]}")
    c.drawCentredString(ancho - margen_x - 100, y_firmas - 12, f"Recibido por: {rec_nom[:32]}")

    c.showPage()
    c.save()
    return buf.getvalue()
