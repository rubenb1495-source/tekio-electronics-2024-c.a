from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import OrigenTasa, RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin_finanzas import NominaEmpleado
from app.modelos_contabilidad import AsientoLinea, PlanCuenta
from app.modelos_finanzas import InstrumentoFinanciero, Pago
from app.seguridad import crear_token_acceso, generar_hash_clave


def _crear_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (40, 40), color=(232, 90, 40))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _preparar_entorno():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

    def _override_bd():
        bd = SessionLocal()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = _override_bd

    bd = SessionLocal()
    suc = Sucursal(nombre="Tekio Central", direccion="Freemarket", telefono="0412-5284961", tipo="TIENDA")
    bd.add(suc)
    bd.flush()

    u_dir = Usuario(
        nombre="Admin Test",
        username="admin_mm",
        correo="admin_mm@tekio.test",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.DIRECCION.value,
        sucursal_id=suc.id,
        activo=True,
    )
    u_ase = Usuario(
        nombre="Asesora Test",
        username="ase_mm",
        correo="ase_mm@tekio.test",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add_all([u_dir, u_ase])
    bd.flush()

    inst_bs = InstrumentoFinanciero(nombre="Banesco", moneda="BS", tipo_precio="BCV", activo=True)
    bd.add(inst_bs)
    bd.flush()

    for cod, nom, tipo in [
        ("1.1.01", "Caja y Bancos", "ACTIVO"),
        ("1.1.02", "Cuentas por Cobrar", "ACTIVO"),
        ("4.2.01", "Ganancia por Diferencial Cambiario", "INGRESO"),
        ("6.2.01", "Gastos Operativos Administrativos", "GASTO"),
        ("6.2.02", "Gastos de Nómina y Personal", "GASTO"),
        ("2.1.03", "Préstamos por Pagar", "PASIVO"),
        ("6.3.01", "Intereses Financieros", "GASTO"),
        ("6.3.02", "Pérdida por Diferencial Cambiario", "GASTO"),
    ]:
        bd.add(PlanCuenta(codigo=cod, nombre=nom, tipo=tipo))

    tasa = TasaDiaria(
        fecha=date(2026, 12, 28),
        fecha_valor_bcv=date(2026, 12, 28),
        tasa_bcv=Decimal("950.0000"),
        tasa_bcv_eur=Decimal("1020.0000"),
        tasa_usdt=Decimal("1100.0000"),
        recargo_porcentaje=Decimal("30.00"),
        origen=OrigenTasa.MANUAL.value,
        publicado_por_id=u_dir.id,
    )
    bd.add(tasa)
    bd.commit()
    return SessionLocal, u_dir, u_ase, inst_bs, suc


def test_multimoneda_gastos_adelantos_comprobantes_y_partida_doble():
    SessionLocal, u_dir, u_ase, inst_bs, suc = _preparar_entorno()
    try:
        client = TestClient(app)
        hdr_dir = {"Authorization": f"Bearer {crear_token_acceso(u_dir)}"}
        hdr_ase = {"Authorization": f"Bearer {crear_token_acceso(u_ase)}"}

        # 1. Gasto en Bs a BCV_USD (950) -> 9500 / 950 = $10.00, Real USDT = 9500 / 1100 = $8.64
        r_g1 = client.post(
            "/api/finanzas/gastos",
            headers=hdr_dir,
            json={
                "fecha": "2026-12-28",
                "categoria": "SERVICIOS",
                "sucursal_id": suc.id,
                "proveedor": "Corpoelec",
                "descripcion": "Luz tienda",
                "moneda": "BS",
                "monto_origen": 9500.00,
                "tipo_tasa_referencia": "BCV_USD",
                "instrumento_id": inst_bs.id,
            },
        )
        assert r_g1.status_code == 201, r_g1.text
        d_g1 = r_g1.json()
        assert d_g1["monto_usd"] == 10.00
        assert d_g1["tasa_referencia_aplicada"] == 950.0
        assert d_g1["equivalente_usdt"] == 8.64

        # 2. Gasto en Bs a BCV_EUR (1020) -> 10200 / 1020 = $10.00, Real USDT = 10200 / 1100 = $9.27
        r_g2 = client.post(
            "/api/finanzas/gastos",
            headers=hdr_dir,
            json={
                "fecha": "2026-12-28",
                "categoria": "LOGISTICA_ENVIOS",
                "sucursal_id": suc.id,
                "proveedor": "Delivery",
                "descripcion": "Envío en Euro BCV",
                "moneda": "BS",
                "monto_origen": 10200.00,
                "tipo_tasa_referencia": "BCV_EUR",
                "instrumento_id": inst_bs.id,
            },
        )
        assert r_g2.status_code == 201, r_g2.text
        d_g2 = r_g2.json()
        assert d_g2["monto_usd"] == 10.00
        assert d_g2["tasa_referencia_aplicada"] == 1020.0
        assert d_g2["equivalente_usdt"] == 9.27

        # 3. Adelanto en Bs por defecto a tasa USDT del día (1100) -> 22000 / 1100 = $20.00 congelados
        r_ad = client.post(
            "/api/finanzas/nomina/adelantos",
            headers=hdr_dir,
            json={
                "fecha": "2026-12-28",
                "empleado_usuario_id": u_ase.id,
                "sucursal_id": suc.id,
                "instrumento_id": inst_bs.id,
                "moneda_entrega": "BS",
                "monto_origen": 22000.00,
                "referencia_pago": "PM-998877",
                "observaciones": "Adelanto 2da quincena",
            },
        )
        assert r_ad.status_code == 201, r_ad.text
        d_ad = r_ad.json()
        assert d_ad["tipo_tasa"] == "USDT"
        assert d_ad["tasa_aplicada"] == 1100.0
        assert d_ad["monto_usd"] == 20.00

        # 4. Comprobante foto en GASTO, ADELANTO y PAGO + RBAC 403 para ASESORA + rechazo formato inválido
        png_bytes = _crear_png_bytes()

        r_403 = client.post(
            f"/api/egresos/comprobante?tipo=GASTO&id={d_g1['id']}",
            headers=hdr_ase,
            files={"archivo": ("cap.png", png_bytes, "image/png")},
        )
        assert r_403.status_code == 403

        r_bad = client.post(
            f"/api/egresos/comprobante?tipo=GASTO&id={d_g1['id']}",
            headers=hdr_dir,
            files={"archivo": ("malo.txt", b"no es imagen", "text/plain")},
        )
        assert r_bad.status_code == 400

        for tipo_c, cid in [
            ("GASTO", d_g1["id"]),
            ("ADELANTO", d_ad["id"]),
            ("PAGO", d_g1["pago_egreso_id"]),
        ]:
            r_up = client.post(
                f"/api/egresos/comprobante?tipo={tipo_c}&id={cid}",
                headers=hdr_dir,
                files={"archivo": ("capture.png", png_bytes, "image/png")},
            )
            assert r_up.status_code == 200, r_up.text
            assert r_up.json()["tiene_comprobante"] is True

            r_get = client.get(
                f"/api/egresos/comprobante?tipo={tipo_c}&id={cid}",
                headers=hdr_dir,
            )
            assert r_get.status_code == 200
            assert r_get.headers["content-type"].startswith("image/")

        # Recibo PDF de gasto y adelanto con comprobante embebido
        r_pdf_g = client.get(f"/api/egresos/recibo-pdf?tipo=GASTO&id={d_g1['id']}", headers=hdr_dir)
        assert r_pdf_g.status_code == 200 and r_pdf_g.content.startswith(b"%PDF-")

        r_pdf_a = client.get(f"/api/egresos/recibo-pdf?tipo=ADELANTO&id={d_ad['id']}", headers=hdr_dir)
        assert r_pdf_a.status_code == 200 and r_pdf_a.content.startswith(b"%PDF-")

        # 5. Nómina pago-rapido: Adelanto en Banesco (BS) por defecto USDT + Quincena en Bs a BCV_EUR
        with SessionLocal() as bd_emp:
            emp = NominaEmpleado(
                usuario_id=u_ase.id,
                sucursal_id=suc.id,
                cedula="V-27851309",
                cargo="Asesora",
                salario_base_usd=Decimal("200.00"),
                bono_cestaticket_usd=Decimal("40.00"),
                activo=True,
            )
            bd_emp.add(emp)
            bd_emp.commit()
            emp_id = emp.id

        r_adl_rap = client.post(
            "/api/finanzas/nomina/pago-rapido",
            headers=hdr_dir,
            json={
                "empleado_id": emp_id,
                "tipo_pago": "ADELANTO_SUELDO",
                "monto_bs": 11000.00,
                "instrumento_id": inst_bs.id,
                "fecha_pago": "2026-12-28",
                "referencia_pago": "PM-ADL-01",
                "notas": "Adelanto rápido Bs",
            },
        )
        assert r_adl_rap.status_code == 201, r_adl_rap.text
        d_adl_rap = r_adl_rap.json()
        assert d_adl_rap["tipo_tasa"] == "USDT"
        assert d_adl_rap["tasa_aplicada"] == 1100.0
        assert d_adl_rap["monto_usd"] == 10.00
        assert d_adl_rap["equivalente_usdt"] == 10.00

        r_qnc_rap = client.post(
            "/api/finanzas/nomina/pago-rapido",
            headers=hdr_dir,
            json={
                "empleado_id": emp_id,
                "tipo_pago": "QUINCENA",
                "quincena": "2026-12-Q2",
                "monto_usd": 50.00,
                "tipo_tasa": "BCV_EUR",
                "instrumento_id": inst_bs.id,
                "fecha_pago": "2026-12-28",
                "referencia_pago": "PM-QNC-01",
            },
        )
        assert r_qnc_rap.status_code == 201, r_qnc_rap.text
        d_qnc_rap = r_qnc_rap.json()
        assert d_qnc_rap["tipo_tasa"] == "BCV_EUR"
        assert d_qnc_rap["tasa_aplicada"] == 1020.0
        assert d_qnc_rap["monto_bs"] == 51000.0
        assert d_qnc_rap["equivalente_usdt"] == 46.36

        # 6. Préstamo desembolso en Bs (BCV_EUR) + Pago de cuota en Bs (BCV_USD) + comprobante desembolso
        r_pr = client.post(
            "/api/finanzas/prestamos",
            headers=hdr_dir,
            json={
                "acreedor": "Inversionista Test",
                "monto_principal_usd": 100.00,
                "tasa_interes_mensual_pct": 5.0,
                "plazo_meses": 2,
                "fecha_inicio": "2026-12-28",
                "instrumento_desembolso_id": inst_bs.id,
                "tipo_tasa_referencia": "BCV_EUR",
            },
        )
        assert r_pr.status_code == 201, r_pr.text
        d_pr = r_pr.json()
        assert d_pr["desembolso_tipo_tasa"] == "BCV_EUR"
        assert d_pr["desembolso_monto_bs"] == 102000.0
        assert d_pr["desembolso_equivalente_usdt"] == 92.73
        assert d_pr["pago_desembolso_id"] is not None

        r_up_des = client.post(
            f"/api/egresos/comprobante?tipo=PAGO&id={d_pr['pago_desembolso_id']}",
            headers=hdr_dir,
            files={"archivo": ("desembolso.png", png_bytes, "image/png")},
        )
        assert r_up_des.status_code == 200 and r_up_des.json()["tiene_comprobante"] is True

        primera_cuota_id = d_pr["cuotas"][0]["id"]
        r_pag_c = client.post(
            f"/api/finanzas/prestamos/{d_pr['id']}/cuotas/{primera_cuota_id}/pagar",
            headers=hdr_dir,
            json={
                "instrumento_id": inst_bs.id,
                "fecha_pago": "2026-12-28",
                "referencia_pago": "PM-CUOTA-1",
                "modalidad_pago": "SOLO_INTERES",
                "tipo_tasa_referencia": "BCV_USD",
            },
        )
        assert r_pag_c.status_code == 200, r_pag_c.text
        cuota_pagada = next(c for c in r_pag_c.json()["cuotas"] if c["id"] == primera_cuota_id)
        assert cuota_pagada["tipo_tasa_referencia"] == "BCV_USD"
        assert cuota_pagada["equivalente_usdt"] is not None

        # 7. Partida Doble Global == $0.00
        with SessionLocal() as bd_chk:
            lineas = bd_chk.query(AsientoLinea).all()
            tot_d = sum((Decimal(str(l.debe_usd)) for l in lineas), Decimal("0.00"))
            tot_h = sum((Decimal(str(l.haber_usd)) for l in lineas), Decimal("0.00"))
            assert tot_d == tot_h, f"Partida doble descuadrada: {tot_d} != {tot_h}"
            assert tot_d > Decimal("0.00")
    finally:
        app.dependency_overrides.clear()
