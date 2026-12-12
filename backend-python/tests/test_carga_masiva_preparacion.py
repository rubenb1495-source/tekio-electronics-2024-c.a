from __future__ import annotations

from datetime import date
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    RequisicionRepuesto,
    TipoMovimientoInventario,
)
from app.rutas.preparacion_masiva import COLUMNAS_28, filtrar_usb_disco, limpiar_mojibake
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno():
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

    suc_dep = (
        bd.query(Sucursal)
        .filter(func.lower(Sucursal.nombre).like("%dep%"))
        .first()
        or bd.query(Sucursal).first()
    )
    assert suc_dep is not None

    director = Usuario(
        nombre="Director Prep Test",
        username="dir_prep_test",
        correo="dir_prep@tekio.local",
        clave_hash=generar_hash_clave("Password123!"),
        rol=RolUsuario.DIRECCION.value,
        sucursal_id=suc_dep.id,
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    bd.add(director)
    bd.flush()

    # Crear componente SSD con stock inicial en Depósito
    ssd = CatalogoArticulo(
        sku="SSD-NVME-512-TEST",
        descripcion="Disco Sólido M.2 NVMe 512GB Test",
        tipo=TipoArticulo.COMPONENTE.value,
        categoria="SSD",
        activo=True,
    )
    bd.add(ssd)
    bd.flush()
    bd.add(
        CatalogoPrecio(
            articulo_id=ssd.id,
            precio_promo_usd=Decimal("60.00"),
            costo_referencia_usd=Decimal("32.50"),
            fecha_vigencia=date(2026, 11, 30),
            creado_por_id=director.id,
        )
    )
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
            articulo_id=ssd.id,
            equipo_id=None,
            sucursal_id=suc_dep.id,
            cantidad=5,
            costo_unitario_usd=Decimal("32.50"),
            documento_ref="INI-SSD",
            motivo="Stock inicial SSD",
            usuario_id=director.id,
        )
    )

    # Crear 2 equipos en POR_PREPARAR
    eq1 = Equipo(
        serial="SN-PREP-OK-01",
        modelo="Lenovo ThinkPad T14",
        ubicacion_id=suc_dep.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("220.00"),
        costo_flete_usd=Decimal("20.00"),
        primer_costo_usd=Decimal("240.00"),
        costo_final_usd=Decimal("240.00"),
        precio_promo_usd=Decimal("390.00"),
    )
    eq2 = Equipo(
        serial="SN-PREP-INC-02",
        modelo="Dell Latitude 3190",
        ubicacion_id=suc_dep.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("140.00"),
        costo_flete_usd=Decimal("15.00"),
        primer_costo_usd=Decimal("155.00"),
        costo_final_usd=Decimal("155.00"),
        precio_promo_usd=Decimal("250.00"),
    )
    bd.add_all([eq1, eq2])
    nom_suc_dep = suc_dep.nombre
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
            yield client, Sesion, nom_suc_dep
    finally:
        app.dependency_overrides.clear()


def test_limpieza_mojibake_y_filtrado_usb_disco():
    assert limpiar_mojibake("16 GB (2 MÃ³dulo(s))") == "16 GB (2 Módulo(s))"
    disco_limpio = filtrar_usb_disco(
        "Samsung MZVLQ512HBLU NVMe 512GB | Generic Flash Disk USB Device (16GB)"
    )
    assert disco_limpio == "Samsung MZVLQ512HBLU NVMe 512GB"
    assert "Generic Flash Disk" not in disco_limpio


def test_carga_masiva_preparacion_csv_y_requisiciones_alertas(entorno):
    client, Sesion, nom_almacen = entorno

    r_log = client.post(
        "/api/auth/login",
        json={"correo": "dir_prep@tekio.local", "password": "Password123!"},
    )
    assert r_log.status_code == 200, r_log.text
    headers = {"Authorization": f"Bearer {r_log.json()['token']}"}

    # 1. Descargar plantilla de 28 columnas (CSV y XLSX)
    r_tpl = client.get("/api/preparacion/carga-masiva/plantilla?formato=csv", headers=headers)
    assert r_tpl.status_code == 200
    assert "Repuesto_Faltante" in r_tpl.text
    assert "Observaciones_Tecnico" in r_tpl.text

    # 2. Construir CSV con delimitador ';' + mojibake + USB + componente agregado + repuestos faltantes
    fila_ok = [
        "2026-11-30",
        "Carlos Técnico",
        "Lenovo",
        "ThinkPad T14",
        "SN-PREP-OK-01",
        "Windows 11 Pro",
        "OEM BIOS",
        "Intel Core i5-1145G7",
        "Intel Iris Xe",
        "16 GB (2 MÃ³dulo(s))",
        "NVMe 512GB Samsung | Generic Flash Disk USB Device (32GB)",
        "91%",
        "AA:BB:CC:DD:EE:01",
        "",
        "",
        "SSD-NVME-512-TEST",
        nom_almacen,
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "Equipo probado y aprobado.",
    ]
    fila_inc = [
        "2026-11-30",
        "Carlos Técnico",
        "Dell",
        "Latitude 3190",
        "SN-PREP-INC-02",
        "Windows 11 Pro",
        "OEM BIOS",
        "Intel Pentium N5030",
        "Intel UHD 605",
        "8 GB (1 MÃ³dulo(s))",
        "NVMe 256GB WD | Generic Flash Disk USB Device (16GB)",
        "28%",
        "AA:BB:CC:DD:EE:02",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "Batería, Teclado",
        "ALTA",
        "Batería inflada y teclas dañadas",
    ]
    csv_texto = "\ufeff" + ";".join(COLUMNAS_28) + "\n" + ";".join(fila_ok) + "\n" + ";".join(fila_inc) + "\n"
    csv_bytes = csv_texto.encode("utf-8")

    # 3. Preview
    r_prev = client.post(
        "/api/preparacion/carga-masiva/preview",
        headers=headers,
        files={"archivo": ("Inventario_Laptops.csv", csv_bytes, "text/csv")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["validas"] == 2
    assert prev["con_errores"] == 0
    assert prev["resumen"]["pasaran_a_listo"] == 1
    assert prev["resumen"]["pasaran_a_por_incidencia"] == 1
    assert prev["resumen"]["requisiciones_a_crear"] == 2
    assert prev["resumen"]["componentes_a_descontar"] == 1
    assert prev["filas"][0]["ram_detectada"] == "16 GB (2 Módulo(s))"
    assert prev["filas"][0]["disco_detectado"] == "NVMe 512GB Samsung"

    # 4. Confirmación atómica
    r_conf = client.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=headers,
        files={"archivo": ("Inventario_Laptops.csv", csv_bytes, "text/csv")},
    )
    assert r_conf.status_code == 201, r_conf.text
    conf = r_conf.json()
    assert conf["equipos_listos"] == 1
    assert conf["equipos_por_incidencia"] == 1
    assert conf["componentes_descontados"] == 1
    assert len(conf["requisiciones_creadas"]) == 2
    assert conf["asiento_id"] is not None

    # Verificar BD: estados, stock descontado, COGS actualizado y 2 requisiciones PENDIENTE
    bd = Sesion()
    eq1 = bd.query(Equipo).filter(Equipo.serial == "SN-PREP-OK-01").first()
    eq2 = bd.query(Equipo).filter(Equipo.serial == "SN-PREP-INC-02").first()
    assert eq1 is not None and eq1.estado == EstadoEquipo.LISTO.value
    assert eq1.ram_detectada == "16 GB (2 Módulo(s))"
    assert eq1.disco_detectado == "NVMe 512GB Samsung"
    # Costo taller = $32.50 componente + $1.00 comisión de preparación automática = $33.50
    assert float(eq1.costo_taller_usd) == pytest.approx(33.50, abs=0.01)
    assert float(eq1.costo_final_usd) == pytest.approx(273.50, abs=0.01)

    assert eq2 is not None and eq2.estado == EstadoEquipo.POR_INCIDENCIA.value
    assert eq2.observaciones_tecnico == "Batería inflada y teclas dañadas"

    ssd = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == "SSD-NVME-512-TEST").first()
    stock_restante = (
        bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(MovimientoInventario.articulo_id == ssd.id, MovimientoInventario.equipo_id.is_(None))
        .scalar()
    )
    assert int(stock_restante) == 4  # 5 iniciales - 1 descontado

    reqs = bd.query(RequisicionRepuesto).filter(RequisicionRepuesto.serial_equipo == "SN-PREP-INC-02").all()
    assert len(reqs) == 2
    assert all(r.estado == "PENDIENTE" and r.prioridad == "ALTA" for r in reqs)
    req_id_1 = reqs[0].id
    bd.close()

    # 5. Balance General cuadrado en $0.00
    r_bg = client.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bg.status_code == 200, r_bg.text
    assert r_bg.json()["ecuacion_cuadrada"] is True
    assert float(r_bg.json()["diferencia"]) == pytest.approx(0.0, abs=0.01)

    # 6. Listar requisiciones (vista serial + resumen agrupado)
    r_reqs = client.get("/api/compras/requisiciones-repuestos", headers=headers)
    assert r_reqs.status_code == 200, r_reqs.text
    assert r_reqs.json()["total"] == 2
    assert len(r_reqs.json()["resumen_agrupado"]) == 2

    # 7. Marcar requisición como RECIBIDO -> dispara alerta con el Serial en /api/alertas
    r_upd = client.patch(
        f"/api/compras/requisiciones-repuestos/{req_id_1}/estado",
        headers=headers,
        json={"estado": "RECIBIDO"},
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["alerta_generada"] is not None
    assert "SN-PREP-INC-02" in r_upd.json()["alerta_generada"]["mensaje"]

    r_al = client.get("/api/alertas", headers=headers)
    assert r_al.status_code == 200, r_al.text
    alertas_rep = r_al.json().get("alertas_repuestos_recibidos", [])
    assert any(a["serial_equipo"] == "SN-PREP-INC-02" for a in alertas_rep)
