"""Pruebas integrales para Prioridad 1 de practicidad operativa:
1. Corregir venta (asesor + instrumento/referencia pago)
2. Crear / Editar / Exportar Excel CxC manual
3. Ingreso/Egreso directo, Anular y Exportar Excel de Tesorería
4. Editar y Eliminar Gastos Operativos sincronizados con Tesorería
5. Registrar y Conciliar en 1 clic desde Conciliación Bancaria
"""
from __future__ import annotations

import os
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_prioridad_1_operaciones_rapidas_y_correcciones() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_p1.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

        import app.base_datos as bd_mod
        import app.main as main_mod
        from app.base_datos import Base, obtener_bd
        from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
        from app.modelos_admin_finanzas import GastoOperativo
        from app.modelos_finanzas import (
            ExtractoBancario,
            InstrumentoFinanciero,
            Pago,
            TipoDocumentoPago,
            TipoMovimientoPago,
            Venta,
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
                db.add(
                    TasaDiaria(
                        fecha=date(2026, 12, 6),
                        tasa_bcv=Decimal("935.48"),
                        tasa_usdt=Decimal("1080.00"),
                        recargo_porcentaje=Decimal("20.00"),
                    )
                )
                dir_u = Usuario(
                    nombre="Direccion P1",
                    username="dirp1",
                    correo="dirp1@tekio.local",
                    clave_hash="x",
                    rol=RolUsuario.DIRECCION.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                asesora = Usuario(
                    nombre="Yorgely Guevara",
                    username="yorgely",
                    correo="yorgely@tekio.local",
                    clave_hash="x",
                    rol=RolUsuario.ASESORA.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                db.add_all([dir_u, asesora])
                db.flush()

                inst_merc = db.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%mercantil%")).first()
                inst_ban = db.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%punto%banesco%")).first()
                inst_bin = db.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%binance%")).first()
                assert inst_merc and inst_ban and inst_bin

                v = Venta(
                    numero_venta="N-0099",
                    sucursal_id=suc.id,
                    fecha=date(2026, 12, 6),
                    asesor_id=dir_u.id,
                    total_promo_usd=Decimal("100.00"),
                    total_regular_usd=Decimal("120.00"),
                    creado_por_id=dir_u.id,
                )
                db.add(v)
                db.flush()
                p_v = Pago(
                    venta_id=v.id,
                    instrumento_id=inst_merc.id,
                    fecha=date(2026, 12, 6),
                    tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                    tipo_documento=TipoDocumentoPago.VENTA.value,
                    monto_moneda_origen=Decimal("93548.00"),
                    moneda="BS",
                    tasa_bcv_dia=Decimal("935.48"),
                    usd_nominal=Decimal("100.00"),
                    usd_real=Decimal("100.00"),
                    referencia="REF-ORIG",
                )
                db.add(p_v)
                db.flush()

                ext = ExtractoBancario(
                    instrumento_id=inst_merc.id,
                    fecha=date(2026, 12, 6),
                    referencia="0000999888",
                    descripcion="COMISION PAGO MOVIL",
                    monto_con_signo=Decimal("-150.00"),
                    conciliado=False,
                )
                db.add(ext)
                db.flush()

                pg_gasto = Pago(
                    venta_id=None,
                    instrumento_id=inst_bin.id,
                    fecha=date(2026, 12, 6),
                    tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                    tipo_documento=TipoDocumentoPago.GASTO_OPERATIVO.value,
                    monto_moneda_origen=Decimal("20.00"),
                    moneda="USDT",
                    usd_nominal=Decimal("20.00"),
                    usd_real=Decimal("20.00"),
                    referencia="G-REF",
                )
                db.add(pg_gasto)
                db.flush()
                gasto = GastoOperativo(
                    codigo="GAS-TEST-1",
                    fecha=date(2026, 12, 6),
                    categoria="INSUMOS",
                    sucursal_id=suc.id,
                    proveedor="Prov",
                    referencia_pago="G-REF",
                    descripcion="Prueba gasto",
                    moneda="USDT",
                    monto_origen=Decimal("20.00"),
                    tasa_bcv=Decimal("935.48"),
                    monto_usd=Decimal("20.00"),
                    instrumento_id=inst_bin.id,
                    pago_egreso_id=pg_gasto.id,
                    usuario_id=dir_u.id,
                )
                db.add(gasto)
                db.commit()

                tok_dir = crear_token_acceso(dir_u)
                v_id, pv_id, asesora_id = v.id, p_v.id, asesora.id
                ban_id, bin_id, suc_id, ext_id, gasto_id = inst_ban.id, inst_bin.id, suc.id, ext.id, gasto.id

            c = TestClient(main_mod.app)
            h = {"Authorization": f"Bearer {tok_dir}"}

            # 1. Corregir venta (asesor + instrumento + ref)
            r1 = c.patch(
                f"/api/ventas/{v_id}/corregir",
                headers=h,
                json={
                    "asesor_id": asesora_id,
                    "nota": "Corregida desde panel",
                    "pagos": [{"pago_id": pv_id, "instrumento_id": ban_id, "referencia": "REF-NEW"}],
                },
            )
            assert r1.status_code == 200, r1.text

            # 2. Crear, editar y exportar CxC manual
            r2 = c.post(
                "/api/finanzas/cuentas-por-cobrar",
                headers=h,
                json={
                    "cliente_nombre": "Cliente Saldo Anterior",
                    "sucursal_id": suc_id,
                    "monto_original_usd": 150.0,
                    "nro_nota_anterior": "NOV-99",
                    "observaciones": "Saldo noviembre",
                },
            )
            assert r2.status_code == 201, r2.text
            cxc_id = r2.json()["id"]

            r2b = c.patch(
                f"/api/finanzas/cuentas-por-cobrar/{cxc_id}",
                headers=h,
                json={"saldo_pendiente_usd": 100.0, "observaciones": "Ajuste saldo"},
            )
            assert r2b.status_code == 200, r2b.text
            assert r2b.json()["saldo_pendiente_usd"] == 100.0

            r2x = c.get("/api/finanzas/cuentas-por-cobrar/excel", headers=h)
            assert r2x.status_code == 200 and r2x.content[:2] == b"PK"

            # 3. Tesorería: movimiento directo, exportar Excel y anular
            r3 = c.post(
                "/api/finanzas/tesoreria/movimiento-directo",
                headers=h,
                json={
                    "tipo_movimiento": "INGRESO",
                    "instrumento_id": bin_id,
                    "monto_moneda_origen": 45.0,
                    "referencia": "REINT-01",
                    "nota": "Reintegro de prueba",
                },
            )
            assert r3.status_code == 201, r3.text
            mov_id = r3.json()["id"]

            r3x = c.get("/api/finanzas/tesoreria/excel", headers=h)
            assert r3x.status_code == 200 and r3x.content[:2] == b"PK"

            r3d = c.delete(f"/api/finanzas/tesoreria/movimientos/{mov_id}", headers=h)
            assert r3d.status_code == 200, r3d.text

            # 4. Gasto operativo: editar y eliminar
            r4e = c.patch(
                f"/api/finanzas/gastos/{gasto_id}",
                headers=h,
                json={"monto_origen": 35.0, "descripcion": "Gasto corregido"},
            )
            assert r4e.status_code == 200, r4e.text

            r4d = c.delete(f"/api/finanzas/gastos/{gasto_id}", headers=h)
            assert r4d.status_code == 200, r4d.text

            # 5. Conciliación bancaria: registrar y conciliar en 1 clic
            r5 = c.post(
                f"/api/finanzas/conciliacion/extractos/{ext_id}/registrar-y-conciliar",
                headers=h,
                json={
                    "tipo_registro": "COMISION_BANCARIA",
                    "descripcion": "Comisión pago móvil Mercantil",
                },
            )
            assert r5.status_code == 200, r5.text
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.motor = motor_orig
            bd_mod.motor = bd_motor_orig
            engine.dispose()
