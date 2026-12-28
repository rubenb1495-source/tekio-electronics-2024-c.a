from decimal import Decimal

from app.servicios.recibo_egreso_pdf import (
    TIPOS_EGRESO_VALIDOS,
    generar_recibo_egreso_pdf,
)


def test_generar_recibo_egreso_pdf_usd_y_bs():
    pdf_bytes = generar_recibo_egreso_pdf(
        {
            "nro_recibo": "GAS-0070",
            "titulo_badge": "COMPROBANTE DE EGRESO · GASTO",
            "fecha_pago": "23/12/2026",
            "beneficiario": "Cristihan Soto",
            "documento_origen": "GAS-0070 (NOMINA)",
            "inst_nombre": "Banesco",
            "moneda_pago": "BS",
            "referencia": "382308",
            "sede_modulo": "Tekio Central",
            "estado_saldo_txt": "PAGADO",
            "conceptos": [("Adelanto 2da Quincena Dic 2026", Decimal("6.00"))],
            "total_usd": Decimal("6.00"),
            "monto_bs": Decimal("6510.66"),
            "tasa_bcv": Decimal("948.9664"),
            "observaciones": "Tasa Binance 1.085,11",
            "elaborado_por": "RUBEN BONILLA",
        }
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 2500


def test_tipos_egreso_soportados_completos():
    esperados = {
        "GASTO",
        "COMPRA_CXP",
        "NOMINA_PERSONAL",
        "ADELANTO",
        "DEVOLUCION",
        "CUENTA_CORRIENTE",
        "PRESTAMO",
    }
    assert TIPOS_EGRESO_VALIDOS == esperados
