from __future__ import annotations

import io
import zipfile
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape as xml_escape


def _fmt_usd(val: Decimal | float | int) -> str:
    return f"${float(val):,.2f}"


def generar_recibo_prestamo_pdf(datos: dict[str, Any]) -> bytes:
    """Genera un Recibo de Pago / Abono en hoja Carta (8.5 x 11 in) con diseño compacto de media carta."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.units import inch
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.utils.pdf_branding import dibujar_marca_de_agua

    negro = colors.HexColor("#191818")
    naranja = colors.HexColor("#E85A28")
    gris_claro = colors.HexColor("#F7F7F7")
    gris_borde = colors.HexColor("#DCDCDC")
    crema = colors.HexColor("#FDF0EB")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.45 * inch,
        rightMargin=0.45 * inch,
        topMargin=0.40 * inch,
        bottomMargin=0.40 * inch,
        title=f"Recibo de Pago {datos['nro_recibo']}",
        author="Tekio Electronics 2024, C.A.",
    )
    base = getSampleStyleSheet()
    st_emp = ParagraphStyle("McEmp", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10, leading=12.5, textColor=colors.white)
    st_num = ParagraphStyle("McNum", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=11, alignment=2, textColor=colors.white)
    st_c = ParagraphStyle("McCell", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=10.5, textColor=negro)
    st_cb = ParagraphStyle("McCellB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.2, leading=10.5, textColor=negro)
    st_cr = ParagraphStyle("McCellR", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=10.5, alignment=2, textColor=negro)
    st_crb = ParagraphStyle("McCellRB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.2, leading=11.5, alignment=2, textColor=naranja)
    st_pie = ParagraphStyle("McPie", parent=base["Normal"], fontName="Helvetica", fontSize=7.4, leading=9.5, alignment=1, textColor=colors.HexColor("#555555"))

    w_total = 7.6 * inch

    header_tbl = Table(
        [
            [
                Paragraph(
                    "<b>TEKIO ELECTRONICS 2024, C.A.</b><br/>"
                    "<font size='7.5' color='#E5E7EB'>RIF: J-50637518-4 · C.C. Freemarket, Naguanagua, Carabobo</font>",
                    st_emp,
                ),
                Paragraph(
                    f"<font color='#E85A28'><b>RECIBO DE ABONO</b></font><br/>"
                    f"<b>{datos['nro_recibo']}</b> · Fecha: {datos['fecha_pago']}",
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
                Paragraph("Acreedor:", st_cb),
                Paragraph(str(datos["acreedor"]), st_c),
                Paragraph("Préstamo / Cuota:", st_cb),
                Paragraph(f"#{datos['prestamo_id']} · Cuota #{datos['nro_cuota']} ({datos['cuotas_pagadas']}/{datos['cuotas_totales']})", st_c),
            ],
            [
                Paragraph("Cuenta / Banco:", st_cb),
                Paragraph(f"{datos['inst_nombre']} ({datos['moneda_pago']})", st_c),
                Paragraph("Referencia:", st_cb),
                Paragraph(str(datos["referencia"]), st_c),
            ],
            [
                Paragraph("Modalidad:", st_cb),
                Paragraph(str(datos["modalidad_txt"]), st_c),
                Paragraph("Saldo Pendiente:", st_cb),
                Paragraph(f"<b>{datos['estado_saldo_txt']}</b>", st_c),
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
            Paragraph('<font color="white"><b>Concepto del Abono</b></font>', st_c),
            Paragraph('<font color="white"><b>Monto</b></font>', st_cr),
        ],
        [
            Paragraph(f"Abono / Amortización a Capital (Cuota #{datos['nro_cuota']})", st_c),
            Paragraph(f"{_fmt_usd(datos['capital_usd'])} USD", st_cr),
        ],
        [
            Paragraph(f"Intereses Financieros del Período (Cuota #{datos['nro_cuota']})", st_c),
            Paragraph(f"{_fmt_usd(datos['interes_usd'])} USD", st_cr),
        ],
        [
            Paragraph("<b>TOTAL ABONADO EN ESTE RECIBO</b>", st_cb),
            Paragraph(f"<b>{_fmt_usd(datos['total_usd'])} USD</b>", st_crb),
        ],
    ]
    if datos.get("monto_bs") is not None:
        filas_det.append(
            [
                Paragraph(
                    f"Equivalente pagado en Bolívares (Tasa BCV: Bs. {float(datos.get('tasa_bcv') or 0):,.4f})",
                    st_c,
                ),
                Paragraph(f"Bs. {float(datos['monto_bs']):,.2f}", st_cr),
            ]
        )

    det_tbl = Table(filas_det, colWidths=[5.4 * inch, 2.2 * inch])
    det_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), negro),
                ("BACKGROUND", (0, 3), (-1, 3), crema),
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
                Paragraph("____________________________________<br/><b>Entregado por</b> · Tekio Electronics 2024, C.A.", st_pie),
                Paragraph(f"____________________________________<br/><b>Recibido conforme</b> · {datos['acreedor']}", st_pie),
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
        Spacer(1, 0.42 * inch),
        firmas_tbl,
        Spacer(1, 0.12 * inch),
        HRFlowable(width="100%", thickness=0.4, color=gris_borde, spaceAfter=3),
        Paragraph(
            f"Capital original: {_fmt_usd(datos['principal_usd'])} · Capital pagado acumulado: {_fmt_usd(datos['capital_acumulado_usd'])} · Emitido: {datos['fecha_emision']}",
            st_pie,
        ),
    ]
    doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return buf.getvalue()


def _w_p(
    text: str,
    *,
    bold: bool = False,
    size_half_pt: int = 17,
    color_hex: str = "191818",
    align: str = "left",
    space_before: int = 0,
    space_after: int = 40,
) -> str:
    jc = f'<w:jc w:val="{align}"/>' if align != "left" else ""
    b_xml = "<w:b/>" if bold else ""
    return (
        f'<w:p><w:pPr>{jc}<w:spacing w:before="{space_before}" w:after="{space_after}" w:line="220" w:lineRule="auto"/></w:pPr>'
        f'<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>{b_xml}'
        f'<w:color w:val="{color_hex}"/><w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/></w:rPr>'
        f'<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r></w:p>'
    )


def _w_tc(
    inner_xml: str,
    width_twips: int,
    *,
    fill: str | None = None,
    border_color: str = "DCDCDC",
    border_sz: int = 4,
    bottom_border: tuple[str, int] | None = None,
    pad_tb: int = 55,
    pad_lr: int = 95,
    valign: str = "center",
    no_borders: bool = False,
) -> str:
    shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
    if no_borders:
        borders = (
            '<w:tcBorders>'
            '<w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/>'
            '</w:tcBorders>'
        )
    else:
        bot_col, bot_sz = bottom_border if bottom_border else (border_color, border_sz)
        borders = (
            f'<w:tcBorders>'
            f'<w:top w:val="single" w:sz="{border_sz}" w:space="0" w:color="{border_color}"/>'
            f'<w:left w:val="single" w:sz="{border_sz}" w:space="0" w:color="{border_color}"/>'
            f'<w:bottom w:val="single" w:sz="{bot_sz}" w:space="0" w:color="{bot_col}"/>'
            f'<w:right w:val="single" w:sz="{border_sz}" w:space="0" w:color="{border_color}"/>'
            f'</w:tcBorders>'
        )
    return (
        f'<w:tc><w:tcPr>'
        f'<w:tcW w:w="{width_twips}" w:type="dxa"/>'
        f'{borders}{shd}'
        f'<w:tcMar><w:top w:w="{pad_tb}" w:type="dxa"/><w:bottom w:w="{pad_tb}" w:type="dxa"/>'
        f'<w:left w:w="{pad_lr}" w:type="dxa"/><w:right w:w="{pad_lr}" w:type="dxa"/></w:tcMar>'
        f'<w:vAlign w:val="{valign}"/>'
        f'</w:tcPr>{inner_xml}</w:tc>'
    )


def _w_table(rows_xml: list[str], total_twips: int = 10944) -> str:
    return (
        f'<w:tbl><w:tblPr>'
        f'<w:tblW w:w="{total_twips}" w:type="dxa"/>'
        f'<w:tblLayout w:type="fixed"/>'
        f'</w:tblPr>{"".join(rows_xml)}</w:tbl>'
    )


def generar_recibo_prestamo_docx(datos: dict[str, Any]) -> bytes:
    """
    Genera un Recibo de Pago / Abono editable en Microsoft Word (.docx) en formato
    Media Carta (8.5 x 5.5 in), con espacio dedicado para pegar foto del efectivo o comprobante.
    """
    # Ancho útil: 12240 - 2*648 = 10944 twips (7.6 in)
    # 1) Encabezado corporativo Tekio
    hdr_left = (
        _w_p("TEKIO ELECTRONICS 2024, C.A.", bold=True, size_half_pt=21, color_hex="FFFFFF", space_after=20)
        + _w_p("RIF: J-50637518-4 · C.C. Freemarket, Naguanagua, Carabobo", size_half_pt=15, color_hex="E5E7EB", space_after=0)
    )
    hdr_right = (
        _w_p("RECIBO DE ABONO", bold=True, size_half_pt=19, color_hex="E85A28", align="right", space_after=15)
        + _w_p(f"{datos['nro_recibo']} · Fecha: {datos['fecha_pago']}", bold=True, size_half_pt=16, color_hex="FFFFFF", align="right", space_after=0)
    )
    header_tbl = _w_table(
        [
            "<w:tr>"
            + _w_tc(hdr_left, 6644, fill="191818", border_color="191818", bottom_border=("E85A28", 18), pad_tb=80, pad_lr=120)
            + _w_tc(hdr_right, 4300, fill="191818", border_color="191818", bottom_border=("E85A28", 18), pad_tb=80, pad_lr=120)
            + "</w:tr>"
        ]
    )

    # 2) Datos del préstamo y pago
    info_rows = [
        "<w:tr>"
        + _w_tc(_w_p("Acreedor:", bold=True, size_half_pt=16, space_after=0), 1700, fill="F7F7F7")
        + _w_tc(_w_p(str(datos["acreedor"]), size_half_pt=16, space_after=0), 3772, fill="F7F7F7")
        + _w_tc(_w_p("Préstamo / Cuota:", bold=True, size_half_pt=16, space_after=0), 1900, fill="F7F7F7")
        + _w_tc(_w_p(f"#{datos['prestamo_id']} · Cuota #{datos['nro_cuota']} ({datos['cuotas_pagadas']}/{datos['cuotas_totales']})", size_half_pt=16, space_after=0), 3572, fill="F7F7F7")
        + "</w:tr>",
        "<w:tr>"
        + _w_tc(_w_p("Cuenta / Banco:", bold=True, size_half_pt=16, space_after=0), 1700, fill="F7F7F7")
        + _w_tc(_w_p(f"{datos['inst_nombre']} ({datos['moneda_pago']})", size_half_pt=16, space_after=0), 3772, fill="F7F7F7")
        + _w_tc(_w_p("Referencia:", bold=True, size_half_pt=16, space_after=0), 1900, fill="F7F7F7")
        + _w_tc(_w_p(str(datos["referencia"]), size_half_pt=16, space_after=0), 3572, fill="F7F7F7")
        + "</w:tr>",
        "<w:tr>"
        + _w_tc(_w_p("Modalidad:", bold=True, size_half_pt=16, space_after=0), 1700, fill="F7F7F7")
        + _w_tc(_w_p(str(datos["modalidad_txt"]), size_half_pt=16, space_after=0), 3772, fill="F7F7F7")
        + _w_tc(_w_p("Saldo Pendiente:", bold=True, size_half_pt=16, space_after=0), 1900, fill="F7F7F7")
        + _w_tc(_w_p(str(datos["estado_saldo_txt"]), bold=True, size_half_pt=16, space_after=0), 3572, fill="F7F7F7")
        + "</w:tr>",
    ]
    info_tbl = _w_table(info_rows)

    # 3) Detalle económico del abono
    det_rows = [
        "<w:tr>"
        + _w_tc(_w_p("Concepto del Abono", bold=True, size_half_pt=16, color_hex="FFFFFF", space_after=0), 7944, fill="191818", border_color="191818")
        + _w_tc(_w_p("Monto", bold=True, size_half_pt=16, color_hex="FFFFFF", align="right", space_after=0), 3000, fill="191818", border_color="191818")
        + "</w:tr>",
        "<w:tr>"
        + _w_tc(_w_p(f"Abono / Amortización a Capital (Cuota #{datos['nro_cuota']})", size_half_pt=16, space_after=0), 7944)
        + _w_tc(_w_p(f"{_fmt_usd(datos['capital_usd'])} USD", size_half_pt=16, align="right", space_after=0), 3000)
        + "</w:tr>",
        "<w:tr>"
        + _w_tc(_w_p(f"Intereses Financieros del Período (Cuota #{datos['nro_cuota']})", size_half_pt=16, space_after=0), 7944)
        + _w_tc(_w_p(f"{_fmt_usd(datos['interes_usd'])} USD", size_half_pt=16, align="right", space_after=0), 3000)
        + "</w:tr>",
        "<w:tr>"
        + _w_tc(_w_p("TOTAL ABONADO EN ESTE RECIBO", bold=True, size_half_pt=17, space_after=0), 7944, fill="FDF0EB")
        + _w_tc(_w_p(f"{_fmt_usd(datos['total_usd'])} USD", bold=True, size_half_pt=18, color_hex="E85A28", align="right", space_after=0), 3000, fill="FDF0EB")
        + "</w:tr>",
    ]
    if datos.get("monto_bs") is not None:
        det_rows.append(
            "<w:tr>"
            + _w_tc(
                _w_p(
                    f"Equivalente pagado en Bolívares (Tasa BCV: Bs. {float(datos.get('tasa_bcv') or 0):,.4f})",
                    size_half_pt=15,
                    space_after=0,
                ),
                7944,
            )
            + _w_tc(
                _w_p(f"Bs. {float(datos['monto_bs']):,.2f}", size_half_pt=16, align="right", space_after=0),
                3000,
            )
            + "</w:tr>"
        )
    det_tbl = _w_table(det_rows)

    # 4) Recuadro editable para pegar foto del efectivo o captura de comprobante
    soporte_inner = (
        _w_p(
            "COMPROBANTE / FOTO DEL EFECTIVO (Haga clic aquí y pegue la foto o captura con Ctrl+V):",
            bold=True,
            size_half_pt=15,
            color_hex="6B7280",
            align="center",
            space_after=40,
        )
        + _w_p("", size_half_pt=16, space_after=260)
    )
    soporte_tbl = _w_table(
        [
            "<w:tr>"
            + _w_tc(soporte_inner, 10944, fill="FAFAFA", border_color="C4C4C4", border_sz=6, pad_tb=70, pad_lr=100, valign="top")
            + "</w:tr>"
        ]
    )

    # 5) Firmas
    firmas_tbl = _w_table(
        [
            "<w:tr>"
            + _w_tc(
                _w_p("____________________________________", size_half_pt=15, align="center", space_after=15)
                + _w_p("Entregado por · Tekio Electronics 2024, C.A.", bold=True, size_half_pt=15, align="center", space_after=0),
                5472,
                no_borders=True,
                pad_tb=20,
            )
            + _w_tc(
                _w_p("____________________________________", size_half_pt=15, align="center", space_after=15)
                + _w_p(f"Recibido conforme · {datos['acreedor']}", bold=True, size_half_pt=15, align="center", space_after=0),
                5472,
                no_borders=True,
                pad_tb=20,
            )
            + "</w:tr>"
        ]
    )

    pie_p = _w_p(
        f"Capital original: {_fmt_usd(datos['principal_usd'])} · Capital pagado acumulado: {_fmt_usd(datos['capital_acumulado_usd'])} · Emitido: {datos['fecha_emision']}",
        size_half_pt=14,
        color_hex="6B7280",
        align="center",
        space_before=40,
        space_after=0,
    )

    spacer = _w_p("", size_half_pt=6, space_before=0, space_after=25)

    # Hoja Carta estándar vertical: 8.5 in (12240 twips) x 11 in (15840 twips)
    # El diseño del recibo se mantiene compacto en la mitad superior (media carta).
    sect_pr = (
        '<w:sectPr>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="540" w:right="648" w:bottom="540" w:left="648" w:header="360" w:footer="360" w:gutter="0"/>'
        '</w:sectPr>'
    )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>'
        + header_tbl
        + spacer
        + info_tbl
        + spacer
        + det_tbl
        + spacer
        + soporte_tbl
        + spacer
        + firmas_tbl
        + pie_p
        + sect_pr
        + '</w:body></w:document>'
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )

    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()
