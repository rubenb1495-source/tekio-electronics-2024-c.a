from datetime import date
from decimal import Decimal

from app.servicios.pdf_reporte_canales import (
    construir_datos_reporte_canales,
    generar_pdf_reporte_canales,
)


def test_construir_datos_reporte_canales_separa_detal_y_aliados():
    filas = [
        {
            "canal_visita": "Tienda",
            "sucursal": "Tekio Central",
            "asesor": "ALEJANDRA PINEDA",
            "cliente": "JUAN PEREZ",
            "tipo_entrega": "RETIRO_TIENDA",
            "total_promo_usd": Decimal("250.00"),
            "total_regular_usd": Decimal("325.00"),
            "nota": "",
        },
        {
            "canal_visita": "Tienda",
            "sucursal": "Depósito / Tekio Support (Taller)",
            "asesor": "",
            "cliente": "MEGALAPTOP C.A.",
            "tipo_entrega": "RETIRO_TIENDA",
            "total_promo_usd": Decimal("1000.00"),
            "total_regular_usd": Decimal("1300.00"),
            "nota": "",
        },
        {
            "canal_visita": "TikTok",
            "sucursal": "Tekio Central",
            "asesor": "Yorgely Guevara",
            "cliente": "MARIA GOMEZ",
            "tipo_entrega": "ENVIO_NACIONAL",
            "total_promo_usd": Decimal("320.00"),
            "total_regular_usd": Decimal("416.00"),
            "nota": "",
        },
    ]

    datos = construir_datos_reporte_canales(filas)
    assert datos["total_notas"] == 3
    assert datos["total_promo"] == Decimal("1570.00")
    assert datos["aliados_notas"] == 1
    assert datos["aliados_promo"] == Decimal("1000.00")
    assert datos["detal_notas"] == 2
    assert datos["detal_promo"] == Decimal("570.00")
    assert datos["digital_ref_notas"] == 1
    assert datos["digital_ref_promo"] == Decimal("320.00")

    pdf_bytes = generar_pdf_reporte_canales(
        filas,
        fecha_desde=date(2026, 12, 1),
        fecha_hasta=date(2026, 12, 23),
        generado_por="Test",
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 2000


def test_generar_pdf_reporte_canales_vacio():
    pdf_bytes = generar_pdf_reporte_canales(
        [],
        fecha_desde=date(2026, 12, 1),
        fecha_hasta=date(2026, 12, 23),
        generado_por="Test",
    )
    assert pdf_bytes.startswith(b"%PDF-")
