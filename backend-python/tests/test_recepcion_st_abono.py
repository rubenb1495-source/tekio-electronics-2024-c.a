"""Pruebas del flujo de Pago de Revisión y Abono a Servicio Técnico en Recepción Técnica."""
from __future__ import annotations

import os
import tempfile
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_recepcion_st_pago_revision_y_conversion_a_abono() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_st_abono.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

        import app.base_datos as bd_mod
        import app.main as main_mod
        from app.base_datos import Base, obtener_bd
        from app.modelos import RolUsuario, Sucursal, Usuario
        from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento, Pago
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
                dir_u = Usuario(
                    nombre="Dirección ST",
                    username="dirst",
                    correo="dirst@tekio.local",
                    clave_hash="x",
                    rol=RolUsuario.DIRECCION.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                db.add(dir_u)
                db.commit()
                inst_usd = (
                    db.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
                    .first()
                )
                assert inst_usd is not None
                hdr = {"Authorization": f"Bearer {crear_token_acceso(dir_u)}"}
                suc_id = suc.id
                inst_id = inst_usd.id

            client = TestClient(main_mod.app)

            # 1. Crear ST con $10 de Pago de Revisión al ingreso
            r1 = client.post(
                "/api/recepcion-tecnica",
                headers=hdr,
                json={
                    "tipo_orden": "SERVICIO_TECNICO",
                    "sucursal_id": suc_id,
                    "cliente_nombre": "Cliente Prueba ST",
                    "modelo": "HP Pavilion 15",
                    "falla_declarada_cliente": "No enciende",
                    "costo_revision_usd": 10,
                    "monto_pagado_ingreso_usd": 10,
                    "tipo_pago_ingreso": "PAGO_REVISION",
                    "instrumento_pago_id": inst_id,
                    "referencia_pago_ingreso": "EF-001",
                },
            )
            assert r1.status_code == 201, r1.text
            o1 = r1.json()
            assert o1["monto_pagado_ingreso_usd"] == 10.0
            assert o1["tipo_pago_ingreso"] == "PAGO_REVISION"
            assert o1["pago_ingreso_id"] is not None

            with TestingSession() as db:
                pg1 = db.query(Pago).filter(Pago.id == o1["pago_ingreso_id"]).first()
                assert pg1 is not None
                assert pg1.tipo_documento == "REVISION_ST"
                assert pg1.usd_nominal == Decimal("10.00")

            # 2. Convertir en 1 clic a ABONO_SERVICIO (no duplica el Pago en Tesorería)
            r_conv = client.patch(
                f"/api/recepcion-tecnica/{o1['id']}/tipo-pago",
                headers=hdr,
                json={"tipo_pago": "ABONO_SERVICIO"},
            )
            assert r_conv.status_code == 200, r_conv.text
            assert r_conv.json()["tipo_pago_ingreso"] == "ABONO_SERVICIO"
            assert r_conv.json()["reparacion_aprobada"] is True

            with TestingSession() as db:
                pg1_post = db.query(Pago).filter(Pago.id == o1["pago_ingreso_id"]).first()
                assert pg1_post is not None
                assert pg1_post.tipo_documento == "ABONO_ST"

            # 3. Crear ST sin pago inicial y registrar $10 después con /registrar-pago
            r2 = client.post(
                "/api/recepcion-tecnica",
                headers=hdr,
                json={
                    "tipo_orden": "SERVICIO_TECNICO",
                    "sucursal_id": suc_id,
                    "cliente_nombre": "Cliente ST Posterior",
                    "modelo": "Dell Latitude 5410",
                    "falla_declarada_cliente": "Pantalla rota",
                    "costo_revision_usd": 10,
                },
            )
            assert r2.status_code == 201, r2.text
            o2 = r2.json()
            assert o2["monto_pagado_ingreso_usd"] == 0.0

            r_reg = client.post(
                f"/api/recepcion-tecnica/{o2['id']}/registrar-pago",
                headers=hdr,
                json={
                    "monto_usd": 10,
                    "tipo_pago": "PAGO_REVISION",
                    "instrumento_id": inst_id,
                    "referencia": "PM-9988",
                },
            )
            assert r_reg.status_code == 200, r_reg.text
            assert r_reg.json()["monto_pagado_ingreso_usd"] == 10.0
            assert r_reg.json()["tipo_pago_ingreso"] == "PAGO_REVISION"

            # Al aprobar la reparación vía PATCH /{orden_id}, pasa automáticamente a ABONO_SERVICIO
            r_ap = client.patch(
                f"/api/recepcion-tecnica/{o2['id']}",
                headers=hdr,
                json={"reparacion_aprobada": True},
            )
            assert r_ap.status_code == 200, r_ap.text
            assert r_ap.json()["tipo_pago_ingreso"] == "ABONO_SERVICIO"
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.motor = motor_orig
            bd_mod.motor = bd_motor_orig
            engine.dispose()
