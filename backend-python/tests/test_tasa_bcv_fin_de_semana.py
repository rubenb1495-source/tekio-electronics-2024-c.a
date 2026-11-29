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
from app.modelos import CatalogoArticulo, OrigenTasa, Sucursal, TasaDiaria, TipoArticulo
from app.modelos_contabilidad import AsientoContable, AsientoLinea
from app.modelos_finanzas import InstrumentoFinanciero
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios.tasas_service import (
    ALERTA_VERIFICAR_PROXIMO_HABIL,
    formatear_etiqueta_vigencia_bcv,
    obtener_fecha_valor_bcv_esperada,
    sincronizar_tasas_dia,
)


def _crear_bd_en_memoria():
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
    return Sesion, bd


def test_tasa_bcv_viernes_sabado_domingo_y_lunes_feriado() -> None:
    _Sesion, bd = _crear_bd_en_memoria()
    try:
        viernes = date(2026, 11, 27)   # Viernes hábil
        sabado = date(2026, 11, 28)    # Sábado
        domingo = date(2026, 11, 29)   # Domingo
        lunes = date(2026, 11, 30)     # Lunes hábil
        martes = date(2026, 12, 1)     # Martes

        # 1. Viernes hábil -> usa la tasa del viernes
        assert obtener_fecha_valor_bcv_esperada(viernes, feriados=set()) == viernes
        assert formatear_etiqueta_vigencia_bcv(viernes, viernes) is None

        with patch(
            "app.servicios.tasas_service.consultar_dolarapi_venezuela",
            return_value=(Decimal("50.0000"), Decimal("60.0000"), "ve.dolarapi.com"),
        ):
            t_vie = sincronizar_tasas_dia(bd, forzar=True, fecha_actual=viernes, feriados=set())
            assert t_vie is not None
            assert t_vie.fecha == viernes
            assert t_vie.fecha_valor_bcv == viernes
            assert Decimal(t_vie.tasa_bcv) == Decimal("50.0000")
            assert t_vie.verificar_proximo_dia_habil is False

        # 2. Sábado -> selecciona la tasa del próximo día hábil (Lunes), NO congela la del viernes
        assert obtener_fecha_valor_bcv_esperada(sabado, feriados=set()) == lunes
        assert formatear_etiqueta_vigencia_bcv(sabado, lunes) == "Próximo día hábil: Lun 30/11"

        with patch(
            "app.servicios.tasas_service.consultar_dolarapi_venezuela",
            return_value=(Decimal("52.5000"), Decimal("63.0000"), "ve.dolarapi.com"),
        ):
            t_sab = sincronizar_tasas_dia(bd, forzar=True, fecha_actual=sabado, feriados=set())
            assert t_sab is not None
            assert t_sab.fecha == sabado
            assert t_sab.fecha_valor_bcv == lunes
            assert Decimal(t_sab.tasa_bcv) == Decimal("52.5000")
            assert t_sab.verificar_proximo_dia_habil is False

        # 3. Domingo -> mantiene/toma la tasa del próximo día hábil (Lunes) ya publicada
        assert obtener_fecha_valor_bcv_esperada(domingo, feriados=set()) == lunes
        with patch(
            "app.servicios.tasas_service.consultar_dolarapi_venezuela",
            side_effect=RuntimeError("Red caída domingo temprano"),
        ):
            t_dom = sincronizar_tasas_dia(bd, forzar=True, fecha_actual=domingo, feriados=set())
            assert t_dom is not None
            assert t_dom.fecha == domingo
            assert t_dom.fecha_valor_bcv == lunes
            assert Decimal(t_dom.tasa_bcv) == Decimal("52.5000")
            assert t_dom.verificar_proximo_dia_habil is False

        # 4. Simulación de Lunes FERIADO -> debe saltar al Martes 01/12
        feriados_lunes = {lunes}
        assert obtener_fecha_valor_bcv_esperada(sabado, feriados=feriados_lunes) == martes
        assert obtener_fecha_valor_bcv_esperada(domingo, feriados=feriados_lunes) == martes
        assert formatear_etiqueta_vigencia_bcv(sabado, martes) == "Próximo día hábil: Mar 01/12"

        # 5. Fallback seguro en sábado cuando la API falla y NO hay tasa de lunes en BD
        bd.query(TasaDiaria).filter(TasaDiaria.fecha >= sabado).delete()
        bd.commit()
        with patch(
            "app.servicios.tasas_service.consultar_dolarapi_venezuela",
            side_effect=RuntimeError("Timeout BCV"),
        ):
            t_fallback = sincronizar_tasas_dia(bd, forzar=True, fecha_actual=sabado, feriados=set())
            assert t_fallback is not None
            assert t_fallback.fecha == sabado
            assert t_fallback.fecha_valor_bcv == lunes
            assert t_fallback.fuente == "fallback_db"
            assert t_fallback.verificar_proximo_dia_habil is True
    finally:
        bd.close()


def test_venta_y_cotizacion_sabado_usan_tasa_lunes_y_balance_cuadra_cero() -> None:
    Sesion, bd = _crear_bd_en_memoria()
    sabado = date(2026, 11, 28)
    lunes = date(2026, 11, 30)

    # Sembrar tasa del viernes (50 Bs) y tasa del sábado ya resuelta con fecha valor del lunes (55 Bs, recargo 20%)
    bd.add(
        TasaDiaria(
            fecha=date(2026, 11, 27),
            fecha_valor_bcv=date(2026, 11, 27),
            tasa_bcv=Decimal("50.0000"),
            tasa_usdt=Decimal("60.0000"),
            recargo_porcentaje=Decimal("20.00"),
            recargo_confirmado_hoy=True,
            origen=OrigenTasa.AUTOMATICO.value,
        )
    )
    bd.add(
        TasaDiaria(
            fecha=sabado,
            fecha_valor_bcv=lunes,
            tasa_bcv=Decimal("55.0000"),
            tasa_usdt=Decimal("66.0000"),
            recargo_porcentaje=Decimal("20.00"),
            recargo_confirmado_hoy=True,
            verificar_proximo_dia_habil=False,
            origen=OrigenTasa.AUTOMATICO.value,
        )
    )

    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Tekio Central").first()
    assert suc is not None
    bd.commit()
    suc_id = suc.id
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
            patch("app.rutas.tasas.obtener_fecha_hoy", return_value=sabado),
            patch("app.servicios.tasas_service.obtener_fecha_hoy", return_value=sabado),
            patch("app.rutas.finanzas.obtener_fecha_hoy", return_value=sabado),
            patch("app.rutas.ventas.obtener_fecha_hoy", return_value=sabado),
            patch("app.rutas.operaciones.obtener_fecha_hoy", return_value=sabado),
        ):
            client = TestClient(app)
            r_login = client.post(
                "/api/auth/login",
                json={"usuario": "direccion@tekioelectronics.com", "clave": "Tekio2026!"},
            )
            assert r_login.status_code == 200, r_login.text
            tok = r_login.json().get("token") or r_login.json().get("access_token")
            headers = {"Authorization": f"Bearer {tok}"}

            # 1. Endpoint /api/finanzas/tasas/hoy en sábado expone fecha_valor_bcv del lunes y etiqueta
            r_tasa = client.get("/api/finanzas/tasas/hoy", headers=headers)
            assert r_tasa.status_code == 200, r_tasa.text
            dt = r_tasa.json()
            assert dt["fecha_operacion"] == sabado.isoformat()
            assert dt["fecha_valor_bcv"] == lunes.isoformat()
            assert dt["es_fin_de_semana"] is True
            assert dt["etiqueta_vigencia_bcv"] == "Próximo día hábil: Lun 30/11"
            assert dt["tasa_bcv"] == 55.0

            # 2. Crear artículo en catálogo y emitir Cotización en sábado -> Regular USD ($120) y Bs ($120 * 55 = Bs 6,600)
            r_art = client.post(
                "/api/catalogo",
                headers=headers,
                json={
                    "sku": "ACC-TEST-SAB",
                    "descripcion": "Cargador USB-C 65W",
                    "tipo": "ACCESORIO",
                    "categoria": "Accesorios",
                    "precio_promo_usd": 100.0,
                },
            )
            assert r_art.status_code == 201, r_art.text
            art_id = r_art.json()["id"]

            r_cot = client.post(
                "/api/cotizaciones",
                headers=headers,
                json={
                    "sucursal_id": suc_id,
                    "cliente_nombre": "Cliente Sábado",
                    "modalidad_precio": "REGULAR",
                    "items": [{"articulo_id": art_id, "cantidad": 1, "precio_pactado_usd": 100.0}],
                },
            )
            assert r_cot.status_code == 201, r_cot.text
            cot = r_cot.json()
            assert cot["tasa_bcv_snapshot"] == 55.0
            assert cot["total_regular_usd"] == 120.0
            assert cot["total_regular_bs"] == 6600.0

            # 3. Verificar que todos los asientos contables existentes cuadren en $0.00 (Debe == Haber)
            s_chk = Sesion()
            try:
                asientos = s_chk.query(AsientoContable).all()
                for a in asientos:
                    detalles = s_chk.query(AsientoLinea).filter(AsientoLinea.asiento_id == a.id).all()
                    debe = sum((Decimal(d.debe_usd or 0) for d in detalles), Decimal("0"))
                    haber = sum((Decimal(d.haber_usd or 0) for d in detalles), Decimal("0"))
                    assert abs(debe - haber) <= Decimal("0.01")
            finally:
                s_chk.close()

            # 4. Balance General vía API cuadra en $0.00
            r_bal = client.get("/api/finanzas/estados/balance-general", headers=headers)
            assert r_bal.status_code == 200, r_bal.text
            bal = r_bal.json()
            if "diferencia_usd" in bal:
                assert abs(float(bal["diferencia_usd"])) <= 0.01
            if "cuadrado" in bal:
                assert bal["cuadrado"] is True
    finally:
        app.dependency_overrides.clear()
