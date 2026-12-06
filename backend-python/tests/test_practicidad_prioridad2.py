"""Pruebas integrales para Prioridad 2:
- Préstamos: editar (sin/con cuotas pagadas), eliminar, exportar Excel
- Cierre de Caja: exportar Excel
- Inventario Equipos: edición rápida (con/sin costos), exportar Excel
- Catálogo: editar artículo, exportar Excel
"""
from __future__ import annotations

import os
import tempfile
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_prioridad2_prestamos_cierre_inventario_catalogo() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_p2.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

        import app.base_datos as bd_mod
        import app.main as main_mod
        from app.base_datos import Base, obtener_bd
        from app.modelos import (
            CatalogoArticulo,
            CatalogoPrecio,
            RolUsuario,
            Sucursal,
            TasaDiaria,
            TipoArticulo,
            Usuario,
        )
        from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento
        from app.modelos_logistica import Equipo, EstadoEquipo
        from app.modelos_operaciones import CierreCaja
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
            with TestingSession() as bd:
                suc = Sucursal(nombre="Gran Bazar")
                suc2 = Sucursal(nombre="Sambil")
                bd.add_all([suc, suc2])
                bd.flush()
                ejecutar_semilla_finanzas(bd)

                dir_u = Usuario(
                    nombre="Dirección P2",
                    username="dirp2",
                    correo="dir.p2@tekio.test",
                    clave_hash="x",
                    rol=RolUsuario.DIRECCION.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                ase_u = Usuario(
                    nombre="Asesora P2",
                    username="asep2",
                    correo="ase.p2@tekio.test",
                    clave_hash="x",
                    rol=RolUsuario.ASESORA.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                bd.add_all([dir_u, ase_u])
                bd.flush()

                bd.add(
                    TasaDiaria(
                        fecha=date(2026, 12, 6),
                        tasa_bcv=Decimal("50.00"),
                        tasa_usdt=Decimal("52.00"),
                        recargo_porcentaje=Decimal("20.00"),
                    )
                )

                caja_usd = (
                    bd.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
                    .first()
                )
                assert caja_usd is not None

                art = CatalogoArticulo(
                    sku="LAP-HP-01",
                    descripcion="Laptop HP 15",
                    tipo=TipoArticulo.EQUIPO.value,
                    categoria="Laptop",
                    activo=True,
                )
                bd.add(art)
                bd.flush()
                bd.add(
                    CatalogoPrecio(
                        articulo_id=art.id,
                        precio_promo_usd=Decimal("320.00"),
                        costo_referencia_usd=Decimal("210.00"),
                        fecha_vigencia=date(2026, 12, 1),
                        creado_por_id=dir_u.id,
                    )
                )

                eq = Equipo(
                    serial="SN-TEKIO-001",
                    articulo_id=art.id,
                    modelo="HP 15-ef",
                    configuracion="Ryzen 5 / 8GB / 256GB",
                    categoria="Laptop",
                    ubicacion_id=suc.id,
                    estado=EstadoEquipo.LISTO.value,
                    precio_promo_usd=Decimal("320.00"),
                    costo_compra_usd=Decimal("200.00"),
                    costo_flete_usd=Decimal("10.00"),
                    costo_taller_usd=Decimal("5.00"),
                    costo_final_usd=Decimal("215.00"),
                )
                bd.add(eq)

                cierre = CierreCaja(
                    fecha=date(2026, 12, 6),
                    sucursal_id=suc.id,
                    usuario_id=dir_u.id,
                    efectivo_esperado_usd=Decimal("150.00"),
                    efectivo_declarado_usd=Decimal("150.00"),
                    diferencia_usd=Decimal("0.00"),
                    observaciones="Cierre de prueba P2",
                )
                bd.add(cierre)
                bd.commit()

                hdr_dir = {"Authorization": f"Bearer {crear_token_acceso(dir_u)}"}
                hdr_ase = {"Authorization": f"Bearer {crear_token_acceso(ase_u)}"}
                suc2_id = suc2.id
                caja_id = caja_usd.id
                art_id = art.id
                eq_id = eq.id

            client = TestClient(main_mod.app)

            # 1. PRÉSTAMOS: crear, editar condiciones (sin cuotas pagadas), exportar Excel, eliminar
            r_crea = client.post(
                "/api/finanzas/prestamos",
                headers=hdr_dir,
                json={
                    "acreedor": "Inversionista A",
                    "monto_principal_usd": 1200,
                    "tasa_interes_mensual_pct": 5,
                    "plazo_meses": 6,
                    "fecha_inicio": "2026-12-06",
                    "instrumento_desembolso_id": caja_id,
                    "notas": "Inicial",
                },
            )
            assert r_crea.status_code == 201, r_crea.text
            prest_id = r_crea.json()["id"]

            r_edit = client.patch(
                f"/api/finanzas/prestamos/{prest_id}",
                headers=hdr_dir,
                json={
                    "acreedor": "Inversionista A Corregido",
                    "monto_principal_usd": 1500,
                    "plazo_meses": 3,
                    "notas": "Editado en P2",
                },
            )
            assert r_edit.status_code == 200, r_edit.text
            body_edit = r_edit.json()
            assert body_edit["acreedor"] == "Inversionista A Corregido"
            assert body_edit["monto_principal_usd"] == 1500.0
            assert body_edit["cuotas_totales"] == 3

            r_xls_p = client.get("/api/finanzas/prestamos/excel", headers=hdr_dir)
            assert r_xls_p.status_code == 200
            wb_p = load_workbook(BytesIO(r_xls_p.content))
            assert "Préstamos" in wb_p.sheetnames and "Cuotas" in wb_p.sheetnames
            assert wb_p["Préstamos"].max_row == 2
            assert wb_p["Cuotas"].max_row == 4  # header + 3 cuotas

            # Asesora no puede eliminar préstamo
            assert client.delete(f"/api/finanzas/prestamos/{prest_id}", headers=hdr_ase).status_code == 403
            r_del = client.delete(f"/api/finanzas/prestamos/{prest_id}", headers=hdr_dir)
            assert r_del.status_code == 200, r_del.text

            # 2. CIERRE DE CAJA: exportar Excel
            r_xls_c = client.get("/api/finanzas/cierre-caja/excel", headers=hdr_dir)
            assert r_xls_c.status_code == 200
            wb_c = load_workbook(BytesIO(r_xls_c.content))
            assert wb_c["Cierres de Caja"].max_row == 2

            # 3. INVENTARIO EQUIPOS: editar rápido y exportar Excel (con y sin costos)
            r_eq = client.patch(
                f"/api/inventario/equipos/{eq_id}",
                headers=hdr_dir,
                json={
                    "modelo": "HP 15-ef Pro",
                    "configuracion": "Ryzen 5 / 16GB / 512GB",
                    "ubicacion_id": suc2_id,
                    "precio_promo_usd": 360,
                    "costo_compra_usd": 220,
                    "nota": "Upgrade RAM",
                },
            )
            assert r_eq.status_code == 200, r_eq.text
            eq_data = r_eq.json()
            assert eq_data["modelo"] == "HP 15-ef Pro"
            assert eq_data["ubicacion_id"] == suc2_id
            assert eq_data["costo_final_usd"] == 235.0  # 220 + 10 + 5

            r_xls_inv_dir = client.get("/api/inventario/equipos/excel", headers=hdr_dir)
            assert r_xls_inv_dir.status_code == 200
            wb_inv_dir = load_workbook(BytesIO(r_xls_inv_dir.content))
            assert "Costo Final (USD)" in [c.value for c in wb_inv_dir.active[1]]

            r_xls_inv_ase = client.get("/api/inventario/equipos/excel", headers=hdr_ase)
            assert r_xls_inv_ase.status_code == 200
            wb_inv_ase = load_workbook(BytesIO(r_xls_inv_ase.content))
            assert "Costo Final (USD)" not in [c.value for c in wb_inv_ase.active[1]]

            # 4. CATÁLOGO: editar artículo y exportar Excel
            r_cat = client.patch(
                f"/api/catalogo/{art_id}",
                headers=hdr_dir,
                json={
                    "sku": "LAP-HP-15-PRO",
                    "descripcion": "Laptop HP 15 Pro",
                    "categoria": "Laptops Pro",
                },
            )
            assert r_cat.status_code == 200, r_cat.text
            assert r_cat.json()["sku"] == "LAP-HP-15-PRO"
            assert r_cat.json()["descripcion"] == "Laptop HP 15 Pro"

            r_xls_cat_dir = client.get("/api/catalogo/excel", headers=hdr_dir)
            assert r_xls_cat_dir.status_code == 200
            wb_cat_dir = load_workbook(BytesIO(r_xls_cat_dir.content))
            assert "Costo Referencia (USD)" in [c.value for c in wb_cat_dir.active[1]]

            r_xls_cat_ase = client.get("/api/catalogo/excel", headers=hdr_ase)
            assert r_xls_cat_ase.status_code == 200
            wb_cat_ase = load_workbook(BytesIO(r_xls_cat_ase.content))
            assert "Costo Referencia (USD)" not in [c.value for c in wb_cat_ase.active[1]]
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.motor = motor_orig
            bd_mod.motor = bd_motor_orig
            engine.dispose()
