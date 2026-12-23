from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.utils.pdf_branding import (
    HEX_BORDE,
    HEX_CARBON,
    HEX_FONDO,
    HEX_GRIS,
    HEX_NARANJA,
    construir_encabezado_corporativo,
    dibujar_marca_de_agua,
)

ZONA_CARACAS = ZoneInfo("America/Caracas")
HEX_SUAVE = colors.HexColor("#FFF7ED")
HEX_FILA_ALT = colors.HexColor("#F8FAFC")
HEX_TEXTO = colors.HexColor("#1E293B")


def _fmt_usd(valor: Decimal | float | int) -> str:
    return f"${float(valor):,.2f}"


def _fmt_pct(parte: float, total: float) -> str:
    if total <= 0:
        return "0.0%"
    return f"{(parte / total) * 100:.1f}%"


def _es_cliente_aliado(nombre_cliente: str | None, venta_nota: str | None = None) -> bool:
    txt = f"{nombre_cliente or ''} {venta_nota or ''}".lower()
    return any(k in txt for k in ("megalaptop", "alfa import", "infot", "despacho mayor"))


def construir_datos_reporte_canales(
    filas_ventas: list[dict[str, Any]],
) -> dict[str, Any]:
    """Agrega las ventas activas por canal, detal vs aliados, sucursal, asesor y entrega."""
    por_canal: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"notas": 0, "promo": Decimal("0.00"), "regular": Decimal("0.00")}
    )
    detal_por_canal: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"notas": 0, "promo": Decimal("0.00")}
    )
    por_sucursal_canal: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"notas": 0, "promo": Decimal("0.00")}
    )
    por_asesor: dict[str, dict[str, dict[str, Any]]] = defaultdict(
        lambda: defaultdict(lambda: {"notas": 0, "promo": Decimal("0.00")})
    )
    por_entrega: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"notas": 0, "promo": Decimal("0.00")}
    )

    total_notas = 0
    total_promo = Decimal("0.00")
    total_regular = Decimal("0.00")
    aliados_notas = 0
    aliados_promo = Decimal("0.00")
    detal_notas = 0
    detal_promo = Decimal("0.00")

    for v in filas_ventas:
        canal = (v.get("canal_visita") or "").strip() or "Sin especificar"
        sucursal = (v.get("sucursal") or "").strip() or "Sin sede"
        asesor = (v.get("asesor") or "").strip() or "Tienda / Sin asesor"
        entrega_raw = (v.get("tipo_entrega") or "RETIRO_TIENDA").strip().upper()
        entrega = "Envío Nacional" if entrega_raw == "ENVIO_NACIONAL" else "Retiro en Tienda"
        promo = Decimal(str(v.get("total_promo_usd") or 0))
        regular = Decimal(str(v.get("total_regular_usd") or 0))
        es_aliado = bool(v.get("es_aliado")) or _es_cliente_aliado(
            v.get("cliente"), v.get("nota")
        )

        total_notas += 1
        total_promo += promo
        total_regular += regular

        por_canal[canal]["notas"] += 1
        por_canal[canal]["promo"] += promo
        por_canal[canal]["regular"] += regular

        if es_aliado:
            aliados_notas += 1
            aliados_promo += promo
        else:
            detal_notas += 1
            detal_promo += promo
            detal_por_canal[canal]["notas"] += 1
            detal_por_canal[canal]["promo"] += promo

        por_sucursal_canal[(sucursal, canal)]["notas"] += 1
        por_sucursal_canal[(sucursal, canal)]["promo"] += promo

        por_asesor[asesor][canal]["notas"] += 1
        por_asesor[asesor][canal]["promo"] += promo

        por_entrega[entrega]["notas"] += 1
        por_entrega[entrega]["promo"] += promo

    canales_orden = sorted(
        por_canal.items(), key=lambda kv: (kv[1]["promo"], kv[1]["notas"]), reverse=True
    )
    detal_orden = sorted(
        detal_por_canal.items(), key=lambda kv: (kv[1]["promo"], kv[1]["notas"]), reverse=True
    )
    sucursal_orden = sorted(
        por_sucursal_canal.items(),
        key=lambda kv: (kv[0][0], -float(kv[1]["promo"])),
    )

    asesores_lista = []
    for asesor_nombre, canales_map in por_asesor.items():
        tot_n = sum(x["notas"] for x in canales_map.values())
        tot_p = sum((x["promo"] for x in canales_map.values()), Decimal("0.00"))
        asesores_lista.append((asesor_nombre, canales_map, tot_n, tot_p))
    asesores_lista.sort(key=lambda x: (x[3], x[2]), reverse=True)

    digital_ref_notas = sum(
        d["notas"] for c, d in detal_por_canal.items() if c.lower() != "tienda"
    )
    digital_ref_promo = sum(
        (d["promo"] for c, d in detal_por_canal.items() if c.lower() != "tienda"),
        Decimal("0.00"),
    )

    return {
        "total_notas": total_notas,
        "total_promo": total_promo,
        "total_regular": total_regular,
        "aliados_notas": aliados_notas,
        "aliados_promo": aliados_promo,
        "detal_notas": detal_notas,
        "detal_promo": detal_promo,
        "digital_ref_notas": digital_ref_notas,
        "digital_ref_promo": digital_ref_promo,
        "canales_orden": canales_orden,
        "detal_orden": detal_orden,
        "sucursal_orden": sucursal_orden,
        "asesores_lista": asesores_lista,
        "por_entrega": por_entrega,
    }


def generar_pdf_reporte_canales(
    filas_ventas: list[dict[str, Any]],
    *,
    fecha_desde: date,
    fecha_hasta: date,
    sede_nombre: str | None = None,
    generado_por: str = "Dirección Tekio",
) -> bytes:
    """Genera el PDF ejecutivo con branding oficial Tekio Electronics del Reporte de Ventas por Canal."""
    datos = construir_datos_reporte_canales(filas_ventas)
    buffer = BytesIO()
    margen_x = 0.58 * inch
    ancho_util = letter[0] - 2 * margen_x

    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=margen_x,
        rightMargin=margen_x,
        topMargin=0.40 * inch,
        bottomMargin=0.68 * inch,
        title=f"Reporte Ventas por Canal {fecha_desde} a {fecha_hasta}",
    )

    st_sec = ParagraphStyle(
        "TekioSec",
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=HEX_CARBON,
        spaceBefore=6,
        spaceAfter=4,
    )
    st_meta = ParagraphStyle(
        "TekioMeta",
        fontName="Helvetica",
        fontSize=7.5,
        leading=10,
        textColor=HEX_GRIS,
    )
    st_cell = ParagraphStyle(
        "TekioCell",
        fontName="Helvetica",
        fontSize=7.6,
        leading=9.5,
        textColor=HEX_TEXTO,
    )
    st_cell_b = ParagraphStyle(
        "TekioCellB",
        fontName="Helvetica-Bold",
        fontSize=7.6,
        leading=9.5,
        textColor=HEX_CARBON,
    )
    st_th = ParagraphStyle(
        "TekioTh",
        fontName="Helvetica-Bold",
        fontSize=7.4,
        leading=9,
        textColor=colors.white,
    )
    st_kpi_lbl = ParagraphStyle(
        "TekioKpiLbl",
        fontName="Helvetica-Bold",
        fontSize=6.8,
        leading=8.5,
        textColor=HEX_GRIS,
    )
    st_kpi_val = ParagraphStyle(
        "TekioKpiVal",
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=13.5,
        textColor=HEX_CARBON,
    )
    st_kpi_sub = ParagraphStyle(
        "TekioKpiSub",
        fontName="Helvetica",
        fontSize=6.8,
        leading=8.5,
        textColor=HEX_NARANJA,
    )

    ahora_ve = datetime.now(ZONA_CARACAS).strftime("%d/%m/%Y %I:%M %p")
    periodo_txt = f"Período: {fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}"
    sede_txt = sede_nombre or "Todas las Sedes"

    elementos: list[Any] = []
    elementos.extend(
        construir_encabezado_corporativo(
            "REPORTE DE VENTAS POR CANAL DE ADQUISICIÓN",
            subtitulo=f"{periodo_txt} · Sede: {sede_txt} · Emitido: {ahora_ve} ({generado_por})",
            sede=sede_nombre,
            tipo_documento="FINANZAS",
            ancho_util=ancho_util,
        )
    )
    elementos.append(Spacer(1, 4))

    # Tarjetas KPI Ejecutivas
    pct_dig = _fmt_pct(float(datos["digital_ref_promo"]), float(datos["detal_promo"]))
    kpi_data = [
        [
            [
                Paragraph("TOTAL VENTAS ACTIVAS", st_kpi_lbl),
                Paragraph(_fmt_usd(datos["total_promo"]), st_kpi_val),
                Paragraph(f"{datos['total_notas']} notas (excl. anuladas)", st_kpi_sub),
            ],
            [
                Paragraph("VENTAS AL DETAL (CLIENTES)", st_kpi_lbl),
                Paragraph(_fmt_usd(datos["detal_promo"]), st_kpi_val),
                Paragraph(f"{datos['detal_notas']} notas · {_fmt_pct(float(datos['detal_promo']), float(datos['total_promo']))} del total", st_kpi_sub),
            ],
            [
                Paragraph("DESPACHOS ALIADOS / MAYOR", st_kpi_lbl),
                Paragraph(_fmt_usd(datos["aliados_promo"]), st_kpi_val),
                Paragraph(f"{datos['aliados_notas']} notas · {_fmt_pct(float(datos['aliados_promo']), float(datos['total_promo']))} del total", st_kpi_sub),
            ],
            [
                Paragraph("DIGITAL + REFERIDOS (DETAL)", st_kpi_lbl),
                Paragraph(_fmt_usd(datos["digital_ref_promo"]), st_kpi_val),
                Paragraph(f"{datos['digital_ref_notas']} notas · {pct_dig} del detal", st_kpi_sub),
            ],
        ]
    ]
    t_kpi = Table(kpi_data, colWidths=[ancho_util / 4.0] * 4)
    t_kpi.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), HEX_FONDO),
                ("BOX", (0, 0), (0, 0), 0.7, HEX_BORDE),
                ("BOX", (1, 0), (1, 0), 0.7, HEX_BORDE),
                ("BOX", (2, 0), (2, 0), 0.7, HEX_BORDE),
                ("BOX", (3, 0), (3, 0), 0.7, HEX_NARANJA),
                ("BACKGROUND", (3, 0), (3, 0), HEX_SUAVE),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    elementos.append(t_kpi)
    elementos.append(Spacer(1, 8))

    if datos["total_notas"] == 0:
        elementos.append(
            Paragraph(
                "No se registraron ventas activas en el período y sede seleccionados.",
                st_sec,
            )
        )
        doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
        return buffer.getvalue()

    def _tabla_estandar(encabezados: list[str], filas: list[list[Any]], col_widths: list[float], tiene_total: bool = True) -> Table:
        data = [[Paragraph(h, st_th) for h in encabezados]] + filas
        t = Table(data, colWidths=col_widths, repeatRows=1)
        estilos = [
            ("BACKGROUND", (0, 0), (-1, 0), HEX_CARBON),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, HEX_BORDE),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2 if tiene_total else -1), [colors.white, HEX_FILA_ALT]),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]
        if tiene_total and len(data) > 1:
            estilos.extend(
                [
                    ("BACKGROUND", (0, -1), (-1, -1), HEX_SUAVE),
                    ("LINEABOVE", (0, -1), (-1, -1), 1.0, HEX_NARANJA),
                ]
            )
        t.setStyle(TableStyle(estilos))
        return t

    # SECCIÓN 1: Resumen General por Canal
    elementos.append(Paragraph("1. Resumen General por Canal (Todas las Ventas Activas)", st_sec))
    filas_1 = []
    for canal, info in datos["canales_orden"]:
        filas_1.append(
            [
                Paragraph(canal, st_cell_b),
                Paragraph(str(info["notas"]), st_cell),
                Paragraph(_fmt_pct(info["notas"], datos["total_notas"]), st_cell),
                Paragraph(_fmt_usd(info["promo"]), st_cell_b),
                Paragraph(_fmt_pct(float(info["promo"]), float(datos["total_promo"])), st_cell),
            ]
        )
    filas_1.append(
        [
            Paragraph("TOTAL GENERAL", st_cell_b),
            Paragraph(str(datos["total_notas"]), st_cell_b),
            Paragraph("100.0%", st_cell_b),
            Paragraph(_fmt_usd(datos["total_promo"]), st_cell_b),
            Paragraph("100.0%", st_cell_b),
        ]
    )
    elementos.append(
        _tabla_estandar(
            ["Canal de Venta", "Notas", "% Notas", "Monto Promo (USD)", "% Monto"],
            filas_1,
            [ancho_util * 0.38, ancho_util * 0.12, ancho_util * 0.14, ancho_util * 0.22, ancho_util * 0.14],
        )
    )
    elementos.append(Spacer(1, 8))

    # SECCIÓN 2: Solo Ventas al Detal (Clientes Finales)
    elementos.append(
        Paragraph("2. Ventas al Detal — Clientes Finales (Excluyendo Despachos Aliados / Mayor)", st_sec)
    )
    filas_2 = []
    for canal, info in datos["detal_orden"]:
        filas_2.append(
            [
                Paragraph(canal, st_cell_b),
                Paragraph(str(info["notas"]), st_cell),
                Paragraph(_fmt_pct(info["notas"], datos["detal_notas"]), st_cell),
                Paragraph(_fmt_usd(info["promo"]), st_cell_b),
                Paragraph(_fmt_pct(float(info["promo"]), float(datos["detal_promo"])), st_cell),
            ]
        )
    filas_2.append(
        [
            Paragraph("TOTAL DETAL", st_cell_b),
            Paragraph(str(datos["detal_notas"]), st_cell_b),
            Paragraph("100.0%" if datos["detal_notas"] > 0 else "0.0%", st_cell_b),
            Paragraph(_fmt_usd(datos["detal_promo"]), st_cell_b),
            Paragraph("100.0%" if datos["detal_promo"] > 0 else "0.0%", st_cell_b),
        ]
    )
    elementos.append(
        _tabla_estandar(
            ["Canal (Detal)", "Notas", "% Notas", "Monto Promo (USD)", "% Monto"],
            filas_2,
            [ancho_util * 0.38, ancho_util * 0.12, ancho_util * 0.14, ancho_util * 0.22, ancho_util * 0.14],
        )
    )
    elementos.append(Spacer(1, 8))

    # SECCIÓN 3: Desglose por Sucursal y Canal
    elementos.append(Paragraph("3. Desglose por Sede y Canal", st_sec))
    filas_3 = []
    for (suc, canal), info in datos["sucursal_orden"]:
        filas_3.append(
            [
                Paragraph(suc, st_cell_b),
                Paragraph(canal, st_cell),
                Paragraph(str(info["notas"]), st_cell),
                Paragraph(_fmt_usd(info["promo"]), st_cell_b),
                Paragraph(_fmt_pct(float(info["promo"]), float(datos["total_promo"])), st_cell),
            ]
        )
    elementos.append(
        _tabla_estandar(
            ["Sede / Sucursal", "Canal", "Notas", "Monto Promo (USD)", "% Total"],
            filas_3,
            [ancho_util * 0.36, ancho_util * 0.20, ancho_util * 0.10, ancho_util * 0.20, ancho_util * 0.14],
            tiene_total=False,
        )
    )
    elementos.append(Spacer(1, 8))

    # SECCIÓN 4: Desglose por Asesor y Canal
    elementos.append(Paragraph("4. Desglose por Asesor y Canal", st_sec))
    filas_4 = []
    for asesor_nombre, canales_map, tot_n, tot_p in datos["asesores_lista"]:
        detalle_canales = " · ".join(
            f"{c}: {d['notas']} ({_fmt_usd(d['promo'])})"
            for c, d in sorted(canales_map.items(), key=lambda kv: kv[1]["promo"], reverse=True)
        )
        filas_4.append(
            [
                Paragraph(asesor_nombre, st_cell_b),
                Paragraph(detalle_canales, st_cell),
                Paragraph(str(tot_n), st_cell),
                Paragraph(_fmt_usd(tot_p), st_cell_b),
            ]
        )
    elementos.append(
        _tabla_estandar(
            ["Asesor", "Desglose por Canal", "Notas", "Total Promo (USD)"],
            filas_4,
            [ancho_util * 0.24, ancho_util * 0.48, ancho_util * 0.10, ancho_util * 0.18],
            tiene_total=False,
        )
    )
    elementos.append(Spacer(1, 6))

    # Resumen de Modalidad de Entrega
    entregas_txt = "  |  ".join(
        f"<b>{k}:</b> {v['notas']} notas ({_fmt_usd(v['promo'])})"
        for k, v in datos["por_entrega"].items()
    )
    elementos.append(
        Paragraph(f"<b>Modalidad de Entrega:</b> {entregas_txt}", st_meta)
    )

    doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return buffer.getvalue()
