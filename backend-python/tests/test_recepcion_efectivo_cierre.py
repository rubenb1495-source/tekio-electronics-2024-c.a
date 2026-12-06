"""Pruebas del flujo de confirmación de recepción de efectivo de Cierre de Caja en Administración."""
from __future__ import annotations

import os
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_confirmacion_recepcion_efectivo_cierre_pasa_a_efectivo_divisas() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_recepcion_cierre.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

        import app.base_datos as bd_mod
        import app.main as main_mod
        from app.base_datos import Base, obtener_bd
        from app.modelos import RolUsuario, Sucursal, Usuario
        from app.modelos_finanzas import (
            InstrumentoFinanciero,
            Pago,
            TipoMovimientoPago,
        )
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
                admin = Usuario(
                    nombre="Admin Recepcion",
                    username="adminrec",
                    correo="adminrec@tekio.local",
                    clave_hash="hash_prueba",
                    rol=RolUsuario.ADMINISTRACION.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                db.add(admin)
                db.commit()
                tok_admin = crear_token_acceso(admin)
                suc_id = suc.id

            cliente = TestClient(main_mod.app)
            h_admin = {"Authorization": f"Bearer {tok_admin}"}

            # 1. Guardar cierre diario con $250 declarados en efectivo
            r_cierre = cliente.post(
                "/api/finanzas/cierre-caja",
                headers=h_admin,
                json={
                    "fecha": date(2026, 12, 5).isoformat(),
                    "sucursal_id": suc_id,
                    "efectivo_declarado_usd": 250.0,
                    "observaciones": "Cierre sábado",
                },
            )
            assert r_cierre.status_code == 201, r_cierre.text
            cierre_id = r_cierre.json()["id"]
            assert r_cierre.json().get("recepcion_administracion") is None

            # 2. Al día siguiente, Administración confirma recepción física del efectivo
            r_rec = cliente.post(
                f"/api/finanzas/cierre-caja/{cierre_id}/recibir-administracion",
                headers=h_admin,
                json={"observaciones": "Contado y recibido conforme"},
            )
            assert r_rec.status_code == 200, r_rec.text
            rec = r_rec.json()["recepcion_administracion"]
            assert rec["recibido"] is True
            assert rec["monto_usd"] == 250.0
            assert "Efectivo Tienda" in rec["origen"]
            assert rec["destino"] == "Efectivo divisas"

            # 3. Verificar traslado en tabla pagos (EGRESO de Efectivo Tienda -> INGRESO en Efectivo divisas)
            with TestingSession() as db:
                inst_tienda = (
                    db.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.nombre == "Efectivo Tienda (Por Entregar a Admin)")
                    .first()
                )
                inst_admin = (
                    db.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.nombre == "Efectivo divisas")
                    .first()
                )
                assert inst_tienda is not None and inst_admin is not None
                pagos_tras = (
                    db.query(Pago)
                    .filter(Pago.tipo_documento == "TRASLADO_CAJA_ADMIN")
                    .all()
                )
                assert len(pagos_tras) == 2
                egreso = next(p for p in pagos_tras if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value)
                ingreso = next(p for p in pagos_tras if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value)
                assert egreso.instrumento_id == inst_tienda.id
                assert ingreso.instrumento_id == inst_admin.id
                assert egreso.monto_moneda_origen == Decimal("250.00")
                assert ingreso.monto_moneda_origen == Decimal("250.00")

            # 4. Doble confirmación bloqueada con 409
            r_dup = cliente.post(
                f"/api/finanzas/cierre-caja/{cierre_id}/recibir-administracion",
                headers=h_admin,
                json={},
            )
            assert r_dup.status_code == 409
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.motor = motor_orig
            bd_mod.motor = bd_motor_orig
            engine.dispose()
