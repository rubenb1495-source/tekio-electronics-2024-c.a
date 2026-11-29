from __future__ import annotations

import io
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.utils.sku import construir_sku_base, generar_sku_desde_descripcion
from utils.sku import generar_sku_desde_descripcion as generar_sku_shim


@pytest.fixture
def cliente():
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

    suc = bd.query(Sucursal).first()
    director = (
        bd.query(Usuario)
        .filter(Usuario.correo == "director@tekio.local")
        .first()
    )
    if director is None:
        director = Usuario(
            nombre="Director SKU Test",
            username="director_sku_test",
            correo="director@tekio.local",
            clave_hash=generar_hash_clave("Password123!"),
            rol=RolUsuario.DIRECCION.value,
            sucursal_id=suc.id if suc else None,
            activo=True,
            tiene_acceso=True,
            debe_cambiar_clave=False,
        )
        bd.add(director)
        bd.commit()
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _login_director(cliente):
    r = cliente.post(
        "/api/auth/login",
        json={"correo": "director@tekio.local", "password": "Password123!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_generacion_sku_limpia_tildes_simbolos_y_categorias():
    assert construir_sku_base("Batería Dell 3190 Original") == "BAT-DELL-3190-ORIGINAL"
    assert construir_sku_base("Batería Dell 3190 Original", categoria="BAT") == "BAT-DELL-3190-ORIGINAL"
    assert construir_sku_base("Memoria RAM DDR4 8GB Kingston", categoria="RAM") == "RAM-DDR4-8GB-KINGSTON"
    assert construir_sku_base("Cargador Lenovo 65W Tipo C", categoria="CARG") == "CARG-LENOVO-65W-TIPO-C"
    assert construir_sku_base("Cargador de la Laptop HP 45W (Punta Azul)!", categoria="CARGADOR") == "CARG-LAPTOP-HP-45W-PUNTA-AZUL"

    largo = construir_sku_base(
        "Adaptador de corriente universal para portátil con múltiples puntas y cable de poder",
        categoria="ACC",
    )
    assert len(largo) <= 32
    assert not largo.endswith("-")
    assert generar_sku_shim is generar_sku_desde_descripcion


def test_sku_duplicado_genera_correlativo_02_y_respeta_manual(cliente):
    headers = _login_director(cliente)

    # 1. Crear primer componente sin SKU -> genera BAT-DELL-3190-ORIGINAL
    r1 = cliente.post(
        "/api/inventario/componentes",
        headers=headers,
        json={
            "descripcion": "Batería Dell 3190 Original",
            "tipo": "COMPONENTE",
            "categoria": "BATERIA",
            "precio_promo_usd": 45.0,
            "costo_referencia_usd": 22.0,
        },
    )
    assert r1.status_code == 201, r1.text
    assert r1.json()["sku"] == "BAT-DELL-3190-ORIGINAL"

    # 2. Endpoint de vista previa detecta duplicado y sugiere -02
    rs = cliente.get(
        "/api/inventario/componentes/sugerir-sku",
        headers=headers,
        params={"descripcion": "Batería Dell 3190 Original", "categoria": "BATERIA"},
    )
    assert rs.status_code == 200, rs.text
    assert rs.json()["sku_sugerido"] == "BAT-DELL-3190-ORIGINAL-02"
    assert rs.json()["es_correlativo"] is True

    # 3. Crear segundo componente equivalente sin SKU -> guarda -02 automáticamente
    r2 = cliente.post(
        "/api/inventario/componentes",
        headers=headers,
        json={
            "sku": "",
            "descripcion": "Batería Dell 3190 Original",
            "tipo": "COMPONENTE",
            "categoria": "BATERIA",
            "precio_promo_usd": 48.0,
            "costo_referencia_usd": 23.0,
        },
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["sku"] == "BAT-DELL-3190-ORIGINAL-02"

    # 4. Respetar SKU manual cuando el usuario lo envía y rechazar duplicado manual (409)
    r3 = cliente.post(
        "/api/inventario/componentes",
        headers=headers,
        json={
            "sku": "MI-CODIGO-MANUAL-99",
            "descripcion": "Cargador Especial 90W",
            "tipo": "ACCESORIO",
            "categoria": "CARGADOR",
            "precio_promo_usd": 35.0,
        },
    )
    assert r3.status_code == 201, r3.text
    assert r3.json()["sku"] == "MI-CODIGO-MANUAL-99"

    r3_dup = cliente.post(
        "/api/inventario/componentes",
        headers=headers,
        json={
            "sku": "mi codigo manual 99",
            "descripcion": "Otro cargador",
            "tipo": "ACCESORIO",
            "categoria": "CARGADOR",
            "precio_promo_usd": 35.0,
        },
    )
    assert r3_dup.status_code == 409, r3_dup.text


def test_carga_masiva_xlsx_sin_sku_genera_codigos_unicos(cliente):
    headers = _login_director(cliente)

    # Plantilla de apertura 03_Inventario_Componentes_Accesorios.xlsx con columna sku vacía
    wb = Workbook()
    ws = wb.active
    ws.append(
        [
            "sucursal",
            "sku",
            "nombre",
            "categoria",
            "cantidad_inicial",
            "stock_minimo",
            "costo_unitario_usd",
            "precio_venta_usd",
            "observaciones",
        ]
    )
    ws.append(["Tekio Central", "", "Memoria RAM DDR4 8GB Kingston", "RAM", 5, 2, 18.0, 35.0, "Lote A"])
    ws.append(["Tekio Central", "", "Memoria RAM DDR4 8GB Kingston", "RAM", 3, 2, 19.0, 36.0, "Lote B"])
    ws.append(["Tekio Central", "MANUAL-SSD-1TB", "Disco SSD NVMe 1TB Crucial", "SSD", 4, 1, 55.0, 95.0, "Manual"])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    r_prev = cliente.post(
        "/api/finanzas/apertura/importar/inventario_componentes/preview",
        headers=headers,
        files={
            "archivo": (
                "03_Inventario_Componentes_Accesorios.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["validas"] == 3
    assert prev["con_errores"] == 0

    skus_prev = [f["datos"]["sku"] for f in prev["filas"]]
    assert skus_prev[0] == "RAM-DDR4-8GB-KINGSTON"
    assert skus_prev[1] == "RAM-DDR4-8GB-KINGSTON-02"
    assert skus_prev[2] == "MANUAL-SSD-1TB"
    assert len(set(skus_prev)) == 3

    # Confirmar carga y verificar que todos queden persistidos con SKU único en catálogo
    r_conf = cliente.post(
        "/api/finanzas/apertura/importar/inventario_componentes/confirmar",
        headers=headers,
        files={
            "archivo": (
                "03_Inventario_Componentes_Accesorios.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_conf.status_code == 201, r_conf.text

    r_cat = cliente.get("/api/catalogo?por_pagina=100", headers=headers)
    assert r_cat.status_code == 200, r_cat.text
    skus_cat = {a["sku"] for a in r_cat.json()["elementos"]}
    assert "RAM-DDR4-8GB-KINGSTON" in skus_cat
    assert "RAM-DDR4-8GB-KINGSTON-02" in skus_cat
    assert "MANUAL-SSD-1TB" in skus_cat
