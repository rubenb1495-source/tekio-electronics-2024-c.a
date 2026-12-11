"""Tests de regresión: blindaje de marca/modelo de equipos en Preparación y Ficha Técnica."""
from __future__ import annotations

from decimal import Decimal
import json
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import crear_token_acceso


def _headers_rol(rol: str) -> dict[str, str]:
    with SesionLocal() as bd:
        usr = bd.query(Usuario).filter(Usuario.rol == rol, Usuario.activo.is_(True)).first()
        assert usr is not None, f"No existe usuario activo con rol {rol}"
        return {"Authorization": f"Bearer {crear_token_acceso(usr)}"}


def test_proteccion_modelo_lenovo_t495_en_preparacion_y_ficha_tecnica() -> None:
    sufijo = uuid.uuid4().hex[:6].upper()
    serial_a = f"T495-A-{sufijo}"
    serial_b = f"T495-B-{sufijo}"
    eq_ids: list[int] = []

    with TestClient(app) as client:
        headers_dir = _headers_rol(RolUsuario.DIRECCION.value)
        headers_ase = _headers_rol(RolUsuario.ASESORA.value)

        # Sembrar dos equipos Lenovo T495 en inventario
        with SesionLocal() as bd:
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None
            eq_a = Equipo(
                serial=serial_a,
                marca="Lenovo",
                modelo="Lenovo T495",
                configuracion="Ryzen 5",
                categoria="Laptop",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.EN_REVISION.value,
                costo_compra_usd=Decimal("180.00"),
                precio_promo_usd=Decimal("320.00"),
            )
            eq_b = Equipo(
                serial=serial_b,
                marca="Lenovo",
                modelo="Lenovo T495",
                configuracion="Ryzen 5",
                categoria="Laptop",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.POR_PREPARAR.value,
                costo_compra_usd=Decimal("180.00"),
                precio_promo_usd=Decimal("320.00"),
            )
            bd.add_all([eq_a, eq_b])
            bd.commit()
            bd.refresh(eq_a)
            bd.refresh(eq_b)
            eq_ids = [eq_a.id, eq_b.id]

        try:
            # 1. Pasar a POR_PREPARAR y actualizar specs (RAM 16GB, SSD 512GB) -> modelo permanece exactamente "Lenovo T495"
            r1 = client.patch(
                f"/api/inventario/equipos/{serial_a}/ficha-tecnica",
                headers=headers_dir,
                json={
                    "estado_actual": "POR_PREPARAR",
                    "ram": "16GB",
                    "almacenamiento": "512GB SSD",
                    "procesador": "Ryzen 5 Pro 3500U",
                    "especificaciones_verificadas": True,
                },
            )
            assert r1.status_code == 200, r1.text
            d1 = r1.json()
            assert d1["modelo"] == "Lenovo T495"
            assert d1["marca"] == "Lenovo"
            assert d1["estado"] == "POR_PREPARAR"
            assert d1["ram_detectada"] == "16GB"
            assert d1["disco_detectado"] == "512GB SSD"

            # 2. Intento de cambiar el modelo SIN confirmar_cambio_modelo=True -> conserva "Lenovo T495" intacto
            r2 = client.patch(
                f"/api/inventario/equipos/{serial_a}/ficha-tecnica",
                headers=headers_dir,
                json={
                    "marca": "HP",
                    "modelo": "Lenovo T490",
                    "ram": "16GB DDR4",
                },
            )
            assert r2.status_code == 200, r2.text
            d2 = r2.json()
            assert d2["modelo"] == "Lenovo T495", f"No debía sobrescribir modelo: {d2}"
            assert d2["marca"] == "Lenovo", f"No debía sobrescribir marca: {d2}"
            assert d2["ram_detectada"] == "16GB DDR4"

            # 3. Cambio intencional CON confirmar_cambio_modelo=True -> solo cambia serial_a,
            # registra CAMBIO_MODELO_EQUIPO en auditoria_sistema y NO altera serial_b
            r3 = client.patch(
                f"/api/inventario/equipos/{serial_a}/ficha-tecnica",
                headers=headers_dir,
                json={
                    "modelo": "Lenovo T495s",
                    "confirmar_cambio_modelo": True,
                },
            )
            assert r3.status_code == 200, r3.text
            assert r3.json()["modelo"] == "Lenovo T495s"

            with SesionLocal() as bd:
                eq_b_db = bd.query(Equipo).filter(Equipo.serial == serial_b).first()
                assert eq_b_db is not None
                assert eq_b_db.modelo == "Lenovo T495", "El cambio de una unidad NO debe alterar otros Lenovo T495"

                aud = (
                    bd.query(AuditoriaSistema)
                    .filter(
                        AuditoriaSistema.accion == "CAMBIO_MODELO_EQUIPO",
                        AuditoriaSistema.entidad_id == str(eq_ids[0]),
                    )
                    .order_by(AuditoriaSistema.id.desc())
                    .first()
                )
                assert aud is not None, "Debe registrarse CAMBIO_MODELO_EQUIPO en auditoria_sistema"
                ant = json.loads(aud.detalle_anterior_json or "{}")
                nvo = json.loads(aud.detalle_nuevo_json or "{}")
                assert ant.get("modelo_anterior") == "Lenovo T495"
                assert nvo.get("modelo_nuevo") == "Lenovo T495s"
                assert nvo.get("serial") == serial_a

            # 4. Endpoint de diagnóstico solo lectura: 200 para DIRECCION, 403 para ASESORA
            diag_ok = client.get(
                f"/api/inventario/equipos/diagnostico-modelos?buscar={serial_a}",
                headers=headers_dir,
            )
            assert diag_ok.status_code == 200, diag_ok.text
            diag_data = diag_ok.json()
            assert diag_data["total_cambios_auditoria"] >= 1

            diag_403 = client.get(
                "/api/inventario/equipos/diagnostico-modelos",
                headers=headers_ase,
            )
            assert diag_403.status_code == 403
        finally:
            with SesionLocal() as bd:
                bd.query(Equipo).filter(Equipo.id.in_(eq_ids)).delete(synchronize_session=False)
                bd.commit()
