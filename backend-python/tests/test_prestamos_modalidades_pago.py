from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from test_fase5 import (  # noqa: E402
    _preparar_escenario_base,
    cliente,  # noqa: F401
)


def _verificar_balance_cuadrado(cliente: TestClient, headers: dict[str, str]) -> None:
    resp = cliente.get("/api/finanzas/estados/balance-general", headers=headers)
    assert resp.status_code == 200, resp.text
    bg = resp.json()
    assert bg["cuadrado"] is True, f"Balance descuadrado: {bg}"
    assert abs(float(bg["diferencia_cuadre_usd"])) < 0.01, f"Diferencia contable: {bg}"


def test_prestamos_modalidades_solo_interes_y_abono_capital(cliente: TestClient) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]
    hoy_str = obtener_fecha_hoy().isoformat()

    r_inst = cliente.get("/api/finanzas/instrumentos", headers=cab_dir)
    assert r_inst.status_code == 200, r_inst.text
    instrumentos = r_inst.json()
    inst_usd = next(i for i in instrumentos if i["moneda"] == "USD")

    # 1. Crear préstamo de $1,000 al 5% mensual en 4 cuotas
    r_crear = cliente.post(
        "/api/finanzas/prestamos",
        headers=cab_dir,
        json={
            "acreedor": "Inversionista Modalidades",
            "monto_principal_usd": 1000.00,
            "tasa_interes_mensual_pct": 5.0,
            "plazo_meses": 4,
            "fecha_inicio": hoy_str,
            "instrumento_desembolso_id": inst_usd["id"],
            "notas": "Prueba de modalidades mensuales",
        },
    )
    assert r_crear.status_code == 201, r_crear.text
    prestamo = r_crear.json()
    prestamo_id = prestamo["id"]
    assert prestamo["saldo_capital_usd"] == 1000.0
    assert len(prestamo["cuotas"]) == 4
    assert prestamo["cuotas"][0]["interes_usd"] == 50.0
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 2. Cuota #1: SOLO_INTERES ($50 interés, $0 capital -> capital sigue en $1,000)
    cuota_1 = prestamo["cuotas"][0]
    r_c1 = cliente.post(
        f"/api/finanzas/prestamos/{prestamo_id}/cuotas/{cuota_1['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_id": inst_usd["id"],
            "fecha_pago": hoy_str,
            "referencia_pago": "SOLO-INT-01",
            "modalidad_pago": "SOLO_INTERES",
        },
    )
    assert r_c1.status_code == 200, r_c1.text
    p1 = r_c1.json()
    c1_pagada = next(c for c in p1["cuotas"] if c["id"] == cuota_1["id"])
    assert c1_pagada["estado"] == "PAGADA"
    assert c1_pagada["capital_usd"] == 0.0
    assert c1_pagada["interes_usd"] == 50.0
    assert c1_pagada["cuota_total_usd"] == 50.0
    assert p1["saldo_capital_usd"] == 1000.0
    assert p1["estado"] == "ACTIVO"
    pendientes_1 = [c for c in p1["cuotas"] if c["estado"] == "PENDIENTE"]
    assert len(pendientes_1) == 3
    assert round(sum(c["capital_usd"] for c in pendientes_1), 2) == 1000.0
    assert pendientes_1[0]["interes_usd"] == 50.0
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 3. Cuota #2: ABONO_CAPITAL parcial ($400 capital + $50 interés = $450)
    cuota_2 = pendientes_1[0]
    r_c2 = cliente.post(
        f"/api/finanzas/prestamos/{prestamo_id}/cuotas/{cuota_2['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_id": inst_usd["id"],
            "fecha_pago": hoy_str,
            "referencia_pago": "ABONO-CAP-02",
            "modalidad_pago": "ABONO_CAPITAL",
            "monto_capital_usd": 400.00,
        },
    )
    assert r_c2.status_code == 200, r_c2.text
    p2 = r_c2.json()
    c2_pagada = next(c for c in p2["cuotas"] if c["id"] == cuota_2["id"])
    assert c2_pagada["estado"] == "PAGADA"
    assert c2_pagada["capital_usd"] == 400.0
    assert c2_pagada["interes_usd"] == 50.0
    assert c2_pagada["cuota_total_usd"] == 450.0
    assert p2["saldo_capital_usd"] == 600.0
    assert p2["estado"] == "ACTIVO"
    pendientes_2 = [c for c in p2["cuotas"] if c["estado"] == "PENDIENTE"]
    assert len(pendientes_2) == 2
    assert round(sum(c["capital_usd"] for c in pendientes_2), 2) == 600.0
    # 5% mensual sobre $600 de nuevo saldo = $30.00 de interés
    assert pendientes_2[0]["interes_usd"] == 30.0
    _verificar_balance_cuadrado(cliente, cab_dir)

    # 4. Error 400 si el abono a capital excede el saldo pendiente ($650 > $600)
    cuota_3 = pendientes_2[0]
    r_exceso = cliente.post(
        f"/api/finanzas/prestamos/{prestamo_id}/cuotas/{cuota_3['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_id": inst_usd["id"],
            "fecha_pago": hoy_str,
            "referencia_pago": "EXCESO-03",
            "modalidad_pago": "ABONO_CAPITAL",
            "monto_capital_usd": 650.00,
        },
    )
    assert r_exceso.status_code == 400, r_exceso.text

    # 5. Liquidación total en Cuota #3 ($600 capital + $30 interés = $630 -> PAGADO)
    r_liq = cliente.post(
        f"/api/finanzas/prestamos/{prestamo_id}/cuotas/{cuota_3['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_id": inst_usd["id"],
            "fecha_pago": hoy_str,
            "referencia_pago": "LIQ-TOTAL-03",
            "modalidad_pago": "ABONO_CAPITAL",
            "monto_capital_usd": 600.00,
        },
    )
    assert r_liq.status_code == 200, r_liq.text
    p3 = r_liq.json()
    assert p3["saldo_capital_usd"] == 0.0
    assert p3["estado"] == "PAGADO"
    assert all(c["estado"] == "PAGADA" for c in p3["cuotas"])
    assert len(p3["cuotas"]) == 3  # La cuota #4 futura fue eliminada al liquidar
    _verificar_balance_cuadrado(cliente, cab_dir)


def test_prestamo_solo_interes_en_ultima_cuota_extiende_plazo(cliente: TestClient) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]
    hoy_str = obtener_fecha_hoy().isoformat()

    r_inst = cliente.get("/api/finanzas/instrumentos", headers=cab_dir)
    inst_usd = next(i for i in r_inst.json() if i["moneda"] == "USD")

    # Préstamo de 1 cuota: $500 al 4% mensual ($20 interés)
    r_crear = cliente.post(
        "/api/finanzas/prestamos",
        headers=cab_dir,
        json={
            "acreedor": "Acreedor Corto Plazo",
            "monto_principal_usd": 500.00,
            "tasa_interes_mensual_pct": 4.0,
            "plazo_meses": 1,
            "fecha_inicio": hoy_str,
            "instrumento_desembolso_id": inst_usd["id"],
        },
    )
    assert r_crear.status_code == 201, r_crear.text
    p = r_crear.json()
    cuota_1 = p["cuotas"][0]

    r_pago = cliente.post(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{cuota_1['id']}/pagar",
        headers=cab_dir,
        json={
            "instrumento_id": inst_usd["id"],
            "fecha_pago": hoy_str,
            "referencia_pago": "EXT-SOLO-INT",
            "modalidad_pago": "SOLO_INTERES",
        },
    )
    assert r_pago.status_code == 200, r_pago.text
    p_ext = r_pago.json()
    assert p_ext["estado"] == "ACTIVO"
    assert p_ext["saldo_capital_usd"] == 500.0
    assert p_ext["plazo_meses"] == 2
    pendientes = [c for c in p_ext["cuotas"] if c["estado"] == "PENDIENTE"]
    assert len(pendientes) == 1
    assert pendientes[0]["nro_cuota"] == 2
    assert pendientes[0]["capital_usd"] == 500.0
    assert pendientes[0]["interes_usd"] == 20.0
    _verificar_balance_cuadrado(cliente, cab_dir)

    # Recibo PDF: 400 si está pendiente, 200 application/pdf si ya fue pagada
    r_pdf_pend = cliente.get(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{pendientes[0]['id']}/recibo-pdf",
        headers=cab_dir,
    )
    assert r_pdf_pend.status_code == 400

    r_pdf_ok = cliente.get(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{cuota_1['id']}/recibo-pdf",
        headers=cab_dir,
    )
    assert r_pdf_ok.status_code == 200, r_pdf_ok.text
    assert r_pdf_ok.headers["content-type"].startswith("application/pdf")
    assert r_pdf_ok.content.startswith(b"%PDF")

    # Recibo Word (.docx Media Carta editable para adjuntar foto/comprobante)
    import io
    import zipfile

    r_word_ok = cliente.get(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{cuota_1['id']}/recibo-word",
        headers=cab_dir,
    )
    assert r_word_ok.status_code == 200, r_word_ok.text
    assert "wordprocessingml.document" in r_word_ok.headers["content-type"]
    with zipfile.ZipFile(io.BytesIO(r_word_ok.content), "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert 'w:w="12240" w:h="15840"' in doc_xml
    assert "FOTO DEL EFECTIVO" in doc_xml

    # Subir foto de comprobante y verificar que se embebe tanto en PDF como en Word (.docx)
    from PIL import Image

    buf_img = io.BytesIO()
    Image.new("RGB", (320, 200), color=(232, 90, 40)).save(buf_img, format="PNG")
    r_up = cliente.post(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{cuota_1['id']}/comprobante",
        headers=cab_dir,
        files={"archivo": ("efectivo.png", buf_img.getvalue(), "image/png")},
    )
    assert r_up.status_code == 200, r_up.text
    assert r_up.json()["tiene_comprobante"] is True

    r_pdf_img = cliente.get(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{cuota_1['id']}/recibo-pdf",
        headers=cab_dir,
    )
    assert r_pdf_img.status_code == 200
    assert r_pdf_img.content.startswith(b"%PDF")
    assert len(r_pdf_img.content) > len(r_pdf_ok.content)

    r_word_img = cliente.get(
        f"/api/finanzas/prestamos/{p['id']}/cuotas/{cuota_1['id']}/recibo-word",
        headers=cab_dir,
    )
    assert r_word_img.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_word_img.content), "r") as zf_img:
        assert "word/media/comprobante.jpg" in zf_img.namelist()
        doc_xml_img = zf_img.read("word/document.xml").decode("utf-8")
        assert "COMPROBANTE / FOTO DE SOPORTE ADJUNTO" in doc_xml_img
