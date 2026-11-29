from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import OrigenTasa, RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas


def test_nivelacion_completa_8_modulos_tekio() -> None:
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)

    hoy = date(2026, 11, 28)  # Sábado -> fecha límite vuelto PM = Lunes 30/11
    lunes = date(2026, 11, 30)
    bd.add(
        TasaDiaria(
            fecha=hoy,
            fecha_valor_bcv=lunes,
            tasa_bcv=Decimal("55.0000"),
            tasa_usdt=Decimal("65.0000"),
            recargo_porcentaje=Decimal("20.00"),
            recargo_confirmado_hoy=True,
            origen=OrigenTasa.AUTOMATICO.value,
        )
    )

    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Tekio Central").first()
    assert suc is not None
    lider_v = Usuario(
        nombre="Lider Ventas Prueba",
        username="lider_ventas_test",
        correo="lider_ventas@tekioelectronics.com",
        clave_hash=generar_hash_clave("Lider2026!"),
        rol=RolUsuario.LIDER_VENTAS.value,
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    bd.add(lider_v)
    tec = Usuario(
        nombre="Tecnico Prueba",
        username="tec_test",
        correo="tec@tekioelectronics.com",
        clave_hash=generar_hash_clave("Tec2026!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    bd.add(tec)
    inst_usd = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "USD", InstrumentoFinanciero.activo.is_(True)).first()
    inst_bs = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "BS", InstrumentoFinanciero.activo.is_(True)).first()
    assert inst_usd is not None and inst_bs is not None
    bd.commit()

    suc_id = suc.id
    lider_id = lider_v.id
    tec_id = tec.id
    inst_usd_id = inst_usd.id
    inst_bs_id = inst_bs.id
    bd.close()

    def override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = override_bd
    try:
        with (
            patch("app.rutas.tasas.obtener_fecha_hoy", return_value=hoy),
            patch("app.servicios.tasas_service.obtener_fecha_hoy", return_value=hoy),
            patch("app.rutas.ventas.obtener_fecha_hoy", return_value=hoy),
            patch("app.rutas.nivelacion_01_12.obtener_fecha_hoy", return_value=hoy),
        ):
            client = TestClient(app)
            r_login = client.post(
                "/api/auth/login",
                json={"usuario": "direccion@tekioelectronics.com", "clave": "Tekio2026!"},
            )
            assert r_login.status_code == 200, r_login.text
            tok = r_login.json().get("token") or r_login.json().get("access_token")
            headers = {"Authorization": f"Bearer {tok}"}

            # 2. Importaciones lotes
            r_imp_c = client.post(
                "/api/importaciones/lotes",
                headers=headers,
                json={
                    "descripcion_lote": "Lote Miami Dell Latitude",
                    "cantidad_esperada": 5,
                    "monto_compra_usd": 1000.0,
                    "taxes_usd": 70.0,
                    "envio_miami_usd": 30.0,
                },
            )
            assert r_imp_c.status_code == 201, r_imp_c.text
            assert r_imp_c.json()["subtotal_miami_usd"] == 1100.0

            r_imp_l = client.get("/api/importaciones/lotes", headers=headers)
            assert r_imp_l.status_code == 200, r_imp_l.text
            assert r_imp_l.json()["total"] == 1

            # 3. Recuperación + solicitudes + regenerar-clave
            r_rec = client.post("/api/auth/solicitar-recuperacion", json={"usuario": "lider_ventas_test"})
            assert r_rec.status_code == 200
            r_sols = client.get("/api/auth/solicitudes-recuperacion", headers=headers)
            assert r_sols.status_code == 200
            assert len(r_sols.json()) >= 1

            r_reg = client.post(f"/api/usuarios/{lider_id}/regenerar-clave", headers=headers)
            assert r_reg.status_code == 200, r_reg.text
            assert r_reg.json()["password_temporal"]

            # 4. Venta con vuelto_pago_movil (tasa USDT = 65 -> $10 = Bs 650, fecha límite = Lunes 30/11)
            r_srv = client.post(
                "/api/catalogo",
                headers=headers,
                json={
                    "sku": "SRV-MANT-01",
                    "descripcion": "Mantenimiento preventivo",
                    "tipo": "SERVICIO",
                    "categoria": "Servicios",
                    "precio_promo_usd": 40.0,
                },
            )
            assert r_srv.status_code == 201, r_srv.text
            srv_id = r_srv.json()["id"]

            r_vta = client.post(
                "/api/ventas",
                headers=headers,
                json={
                    "sucursal_id": suc_id,
                    "tecnico_id": tec_id,
                    "items": [{"articulo_id": srv_id, "cantidad": 1, "precio_pactado_usd": 40.0}],
                    "pagos": [{"instrumento_id": inst_usd_id, "monto_moneda_origen": 50.0, "referencia": "EFE-50"}],
                    "vuelto_usd": 10.0,
                    "vuelto_pago_movil": {
                        "monto_usd": 10.0,
                        "banco_destino": "Mercantil",
                        "telefono_destino": "04141234567",
                        "cedula_destino": "V-20111222",
                        "cliente_nombre": "Pedro Cliente",
                    },
                },
            )
            assert r_vta.status_code == 201, r_vta.text

            r_vueltos = client.get("/api/administracion/vueltos?estado=PENDIENTE", headers=headers)
            assert r_vueltos.status_code == 200, r_vueltos.text
            vueltos = r_vueltos.json()["items"]
            assert len(vueltos) == 1
            assert vueltos[0]["monto_bs"] == 650.0
            assert vueltos[0]["fecha_limite_pago"] == lunes.isoformat()

            r_pag_v = client.patch(
                f"/api/administracion/vueltos/{vueltos[0]['id']}/pagar",
                headers=headers,
                json={"instrumento_pago_id": inst_bs_id, "referencia_pago": "PM-998877"},
            )
            assert r_pag_v.status_code == 200, r_pag_v.text
            assert r_pag_v.json()["estado"] == "PAGADO"

            # 5. POST /api/tasas/sincronizar
            with patch(
                "app.servicios.tasas_service.consultar_dolarapi_venezuela",
                return_value=(Decimal("56.0000"), Decimal("66.0000"), "ve.dolarapi.com"),
            ):
                r_sync = client.post("/api/tasas/sincronizar", headers=headers)
                assert r_sync.status_code == 200, r_sync.text
                assert r_sync.json()["fecha_valor_bcv"] == lunes.isoformat()

            # 6. Equipos metas ($20,000), Dashboard en Vivo y Reporte Excel
            r_eq = client.get("/api/ventas/equipos-metas", headers=headers)
            assert r_eq.status_code == 200, r_eq.text
            assert r_eq.json()["meta_global_usd"] == 20000.0
            assert len(r_eq.json()["equipos"]) == 2

            r_vivo = client.get("/api/ventas/dashboard-vivo", headers=headers)
            assert r_vivo.status_code == 200, r_vivo.text
            assert r_vivo.json()["ventas_hoy_cantidad"] >= 1

            r_xls = client.get("/api/ventas/reporte-excel", headers=headers)
            assert r_xls.status_code == 200
            assert r_xls.content[:2] == b"PK"  # archivo .xlsx válido

            # 7. Cashea listado con filtro orden_cashea
            r_cas = client.get("/api/finanzas/cashea?orden_cashea=TEST", headers=headers)
            assert r_cas.status_code == 200

            # 8. Balance General alias con ecuacion_cuadrada y diferencia
            r_bal = client.get("/api/contabilidad/balance-general", headers=headers)
            assert r_bal.status_code == 200, r_bal.text
            bal = r_bal.json()
            assert bal["ecuacion_cuadrada"] is True
            assert abs(float(bal["diferencia"])) <= 0.01
    finally:
        app.dependency_overrides.clear()
