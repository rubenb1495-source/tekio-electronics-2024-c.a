"""Pruebas integrales del flujo de Etiquetas por Serial (Cédula Única),
edición de ficha técnica en preparación y reimpresión de etiquetas PDF.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_flujo_etiquetas_por_serial_recepcion_preparacion_y_reimpresion() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = Path(tmpdir) / "test_etiquetas_serial.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

        import app.base_datos as bd_mod
        import app.main as main_mod
        from app.base_datos import Base, obtener_bd
        from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
        from app.modelos_admin_finanzas import AuditoriaSistema
        from app.modelos_logistica import Compra, Equipo, EstadoCompra, OrigenCompra, Tercero, TipoTercero
        from app.seguridad import crear_token_acceso
        from app.semilla_finanzas import ejecutar_semilla_finanzas

        engine = create_engine(
            os.environ["DATABASE_URL"],
            connect_args={"check_same_thread": False},
        )
        TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        motor_orig = main_mod.motor
        bd_motor_orig = bd_mod.motor
        main_mod.motor = engine
        bd_mod.motor = engine
        Base.metadata.create_all(bind=engine)
        main_mod.asegurar_columnas_compatibles()

        def _override_bd():
            db = TestingSession()
            try:
                yield db
            finally:
                db.close()

        main_mod.app.dependency_overrides[obtener_bd] = _override_bd
        try:
            with TestingSession() as db:
                suc = Sucursal(nombre="Tekio Central")
                db.add(suc)
                db.flush()
                ejecutar_semilla_finanzas(db)
                db.add(
                    TasaDiaria(
                        fecha=date(2026, 12, 8),
                        tasa_bcv=Decimal("935.48"),
                        tasa_usdt=Decimal("1080.00"),
                        recargo_porcentaje=Decimal("20.00"),
                    )
                )
                prov = Tercero(
                    tipo=TipoTercero.PROVEEDOR.value,
                    nombre="Importadora Miami Tech",
                    documento="J-12345678-9",
                )
                db.add(prov)
                db.flush()

                compra = Compra(
                    numero_compra="CMP-2026-ETQ-01",
                    origen=OrigenCompra.IMPORTACION.value,
                    proveedor_id=prov.id,
                    fecha=date(2026, 12, 8),
                    estado=EstadoCompra.PENDIENTE.value,
                    monto_mercancia_usd=Decimal("600.00"),
                    gastos_envio_venezuela_usd=Decimal("40.00"),
                    cantidad_esperada=2,
                )
                db.add(compra)
                db.flush()

                u_log = Usuario(
                    nombre="Logistica Test",
                    username="log_etq",
                    correo="log_etq@tekio.local",
                    clave_hash="x",
                    rol=RolUsuario.LOGISTICA.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                u_tec = Usuario(
                    nombre="Tecnico Test",
                    username="tec_etq",
                    correo="tec_etq@tekio.local",
                    clave_hash="x",
                    rol=RolUsuario.TECNICO.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                db.add_all([u_log, u_tec])
                db.commit()

                suc_id = suc.id
                compra_id = compra.id
                tok_log = crear_token_acceso(u_log)
                tok_tec = crear_token_acceso(u_tec)

            hdr_log = {"Authorization": f"Bearer {tok_log}"}
            hdr_tec = {"Authorization": f"Bearer {tok_tec}"}

            with TestClient(main_mod.app) as client:
                # 1. Recepción con serial real y specs vacías + etiqueta individual y en lote
                resp_rec1 = client.post(
                    f"/api/compras/{compra_id}/recepcion-confirmar",
                    headers=hdr_log,
                    json={
                        "sucursal_destino_id": suc_id,
                        "equipos": [
                            {
                                "serial": "  sn hp 9901  ",
                                "marca": "HP",
                                "sku_o_modelo": "HP EliteBook 840 G8",
                                "especificaciones_verificadas": False,
                                "proceso_inicial": "POR_PREPARAR",
                                "condicion_llegada": "BUENO",
                                "incluye_cargador": True,
                            }
                        ],
                    },
                )
                assert resp_rec1.status_code == 201, resp_rec1.text
                data_rec1 = resp_rec1.json()
                assert data_rec1["equipos_recibidos"] == 1
                eq1 = data_rec1["equipos"][0]
                assert eq1["serial"] == "SNHP9901"
                assert eq1["serial_provisional"] is False
                assert eq1["especificaciones_verificadas"] is False
                assert eq1["version_etiqueta"] == 1

                # Etiqueta individual térmica (primera impresión -> v1)
                pdf_ind = client.get(
                    "/api/inventario/equipos/SNHP9901/etiqueta-pdf?formato=termica",
                    headers=hdr_log,
                )
                assert pdf_ind.status_code == 200
                assert pdf_ind.headers["content-type"].startswith("application/pdf")
                assert pdf_ind.content.startswith(b"%PDF-")
                assert pdf_ind.headers.get("X-Etiqueta-Version") == "1"

                # Etiqueta en lote carta (reimpresión para eq1 -> sube a v2)
                pdf_lote = client.get(
                    f"/api/compras/{compra_id}/etiquetas-pdf?formato=carta",
                    headers=hdr_log,
                )
                assert pdf_lote.status_code == 200
                assert pdf_lote.headers["content-type"].startswith("application/pdf")
                assert pdf_lote.content.startswith(b"%PDF-")

                # 2. Recepción excepcional con serial_provisional == True
                resp_rec2 = client.post(
                    f"/api/compras/{compra_id}/recepcion-confirmar",
                    headers=hdr_log,
                    json={
                        "sucursal_destino_id": suc_id,
                        "equipos": [
                            {
                                "serial": "",
                                "generar_serial_provisional": True,
                                "marca": "Lenovo",
                                "sku_o_modelo": "ThinkPad T14 Gen 2",
                                "especificaciones_verificadas": False,
                                "proceso_inicial": "POR_PREPARAR",
                            }
                        ],
                    },
                )
                assert resp_rec2.status_code == 201, resp_rec2.text
                eq2 = resp_rec2.json()["equipos"][0]
                prov_serial = eq2["serial"]
                assert prov_serial.startswith("PROV-")
                assert eq2["serial_provisional"] is True
                assert eq2["especificaciones_verificadas"] is False

                # No se puede pasar a LISTO mientras sea provisional (rol TECNICO)
                resp_bloq = client.patch(
                    f"/api/inventario/equipos/{prov_serial}/ficha-tecnica",
                    headers=hdr_tec,
                    json={"estado_actual": "LISTO"},
                )
                assert resp_bloq.status_code == 400

                # Validación de unicidad al intentar asignar un serial ya existente
                resp_dup = client.patch(
                    f"/api/inventario/equipos/{prov_serial}/ficha-tecnica",
                    headers=hdr_tec,
                    json={"serial": "snhp9901"},
                )
                assert resp_dup.status_code == 409

                # Reemplazo de serial provisional por serial real del BIOS + specs verificadas
                resp_ficha = client.patch(
                    f"/api/inventario/equipos/{prov_serial}/ficha-tecnica",
                    headers=hdr_tec,
                    json={
                        "serial": "  bio len 7788 ",
                        "marca": "Lenovo",
                        "modelo": "ThinkPad T14 Gen 2",
                        "procesador": "Core i5-1145G7",
                        "ram": "16GB DDR4",
                        "almacenamiento": "512GB NVMe",
                        "trae_cargador": True,
                        "estado_actual": "LISTO",
                        "especificaciones_verificadas": True,
                        "observaciones": "Verificado en BIOS",
                    },
                )
                assert resp_ficha.status_code == 200, resp_ficha.text
                eq2_act = resp_ficha.json()
                assert eq2_act["serial"] == "BIOLEN7788"
                assert eq2_act["serial_provisional"] is False
                assert eq2_act["especificaciones_verificadas"] is True
                assert eq2_act["procesador"] == "Core i5-1145G7"
                assert eq2_act["ram_detectada"] == "16GB DDR4"
                assert eq2_act["disco_detectado"] == "512GB NVMe"
                assert eq2_act["estado"] == "LISTO"

                # 3. Reimpresión tras completar specs -> incrementa version_etiqueta
                pdf_v1 = client.get(
                    "/api/inventario/equipos/BIOLEN7788/etiqueta-pdf?formato=termica",
                    headers=hdr_tec,
                )
                assert pdf_v1.status_code == 200
                assert pdf_v1.content.startswith(b"%PDF-")
                assert pdf_v1.headers.get("X-Etiqueta-Version") == "1"

                pdf_v2 = client.get(
                    "/api/inventario/equipos/BIOLEN7788/etiqueta-pdf?formato=carta",
                    headers=hdr_tec,
                )
                assert pdf_v2.status_code == 200
                assert pdf_v2.content.startswith(b"%PDF-")
                assert pdf_v2.headers.get("X-Etiqueta-Version") == "2"

                # 4. Verificación QR en Ventas POS (no listo vs listo) + puente móvil -> Windows
                resp_no_listo = client.get(
                    "/api/ventas/buscar-serial/SNHP9901",
                    headers=hdr_log,
                )
                assert resp_no_listo.status_code == 200, resp_no_listo.text
                d_nl = resp_no_listo.json()
                assert d_nl["encontrado"] is True
                assert d_nl["listo_para_venta"] is False
                assert d_nl["estado"] == "POR_PREPARAR"
                assert "técnico" in d_nl["motivo_bloqueo"].lower()

                resp_listo_url = client.get(
                    "/api/ventas/buscar-serial/https%3A%2F%2Ftekio-admin-two.vercel.app%2Fescaner%3Fserial%3DBIOLEN7788",
                    headers=hdr_log,
                )
                assert resp_listo_url.status_code == 200, resp_listo_url.text
                d_ok = resp_listo_url.json()
                assert d_ok["encontrado"] is True
                assert d_ok["listo_para_venta"] is True
                assert d_ok["serial"] == "BIOLEN7788"

                resp_ses = client.post("/api/ventas/escaner-sesion", headers=hdr_log)
                assert resp_ses.status_code == 201, resp_ses.text
                ses = resp_ses.json()
                assert ses["codigo"].startswith("SCN-")
                assert "<svg" in ses["qr_svg"]

                # Sesión permanente: mi-sesion devuelve el mismo código
                resp_mi_ses = client.get("/api/ventas/escaner-sesion/mi-sesion", headers=hdr_log)
                assert resp_mi_ses.status_code == 200, resp_mi_ses.text
                assert resp_mi_ses.json()["codigo"] == ses["codigo"]

                resp_env = client.post(
                    f"/api/ventas/escaner-sesion/{ses['codigo']}/enviar",
                    json={"serial": "https://tekio-admin-two.vercel.app/escaner?serial=BIOLEN7788"},
                )
                assert resp_env.status_code == 200, resp_env.text
                assert resp_env.json()["listo_para_venta"] is True
                assert resp_env.json()["evento_id"] == 1

                resp_est = client.get(
                    f"/api/ventas/escaner-sesion/{ses['codigo']}/estado",
                    headers=hdr_log,
                )
                assert resp_est.status_code == 200, resp_est.text
                assert resp_est.json()["ultimo_evento_id"] == 1
                assert resp_est.json()["ultimo_serial"] == "BIOLEN7788"

            # Verificar auditoría del cambio de serial y persistencia de version_etiqueta
            with TestingSession() as db:
                eq_bd = db.query(Equipo).filter(Equipo.serial == "BIOLEN7788").first()
                assert eq_bd is not None
                assert eq_bd.compra_id == compra_id
                assert eq_bd.version_etiqueta == 2
                assert eq_bd.etiqueta_impresa_en is not None

                aud = (
                    db.query(AuditoriaSistema)
                    .filter(
                        AuditoriaSistema.modulo == "INVENTARIO_EQUIPOS",
                        AuditoriaSistema.accion == "CORRECCION_SERIAL_Y_FICHA",
                    )
                    .first()
                )
                assert aud is not None
                det_nuevo = json.loads(aud.detalle_nuevo_json or "{}")
                assert det_nuevo.get("serial_anterior") == prov_serial
                assert det_nuevo.get("serial_nuevo") == "BIOLEN7788"
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.motor = motor_orig
            bd_mod.motor = bd_motor_orig
            engine.dispose()
