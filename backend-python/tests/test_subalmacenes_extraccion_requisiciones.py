from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_contabilidad import AsientoLinea, PlanCuenta
from app.modelos_logistica import Equipo, EstadoEquipo, HistorialCostoEquipo
from app.seguridad import crear_token_acceso, generar_hash_clave


def _preparar_bd():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

    def _override():
        bd = SessionLocal()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = _override

    bd = SessionLocal()
    dep = Sucursal(
        nombre="Depósito / Tekio Support (Taller)",
        direccion="Freemarket",
        telefono="0422-5284961",
        tipo="DEPOSITO_TALLER",
    )
    bd.add(dep)
    bd.flush()

    u_dir = Usuario(
        nombre="Dir Sub",
        username="dir_sub",
        correo="dir_sub@tekio.test",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.DIRECCION.value,
        sucursal_id=dep.id,
        activo=True,
    )
    u_tec = Usuario(
        nombre="Tec Sub",
        username="tec_sub",
        correo="tec_sub@tekio.test",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=dep.id,
        activo=True,
    )
    u_ase = Usuario(
        nombre="Asesora Sub",
        username="ase_sub",
        correo="ase_sub@tekio.test",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=dep.id,
        activo=True,
    )
    bd.add_all([u_dir, u_tec, u_ase])
    bd.flush()

    for cod, nom, tipo in [
        ("1.1.01", "Caja y Bancos", "ACTIVO"),
        ("1.1.04", "Inventario de Equipos", "ACTIVO"),
        ("1.1.05", "Inventario de Componentes y Repuestos", "ACTIVO"),
    ]:
        bd.add(PlanCuenta(codigo=cod, nombre=nom, tipo=tipo))

    eq_listo = Equipo(
        serial="SN-LISTO-EXT-001",
        marca="Dell",
        modelo="Latitude 5420",
        configuracion="i5 11th / 8GB / 256GB SSD",
        ram_detectada="8GB DDR4",
        disco_detectado="256GB SSD",
        ubicacion_id=dep.id,
        estado=EstadoEquipo.LISTO.value,
        sub_almacen="PRODUCTO_TERMINADO",
        costo_compra_usd=Decimal("180.00"),
        primer_costo_usd=Decimal("180.00"),
        costo_final_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("320.00"),
    )
    eq_destino = Equipo(
        serial="SN-PREP-REQ-002",
        marca="Lenovo",
        modelo="ThinkPad T14",
        configuracion="i5 10th / 8GB / SIN DISCO",
        ubicacion_id=dep.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        sub_almacen="PREPARACION",
        costo_compra_usd=Decimal("150.00"),
        primer_costo_usd=Decimal("150.00"),
        costo_final_usd=Decimal("150.00"),
        precio_promo_usd=Decimal("280.00"),
    )
    bd.add_all([eq_listo, eq_destino])
    bd.commit()
    bd.close()
    return SessionLocal, u_dir, u_tec, u_ase, eq_listo, eq_destino


def test_subalmacenes_extraccion_desde_listo_requisiciones_devolucion_y_rbac():
    SessionLocal, u_dir, u_tec, u_ase, eq_listo, eq_destino = _preparar_bd()
    try:
        client = TestClient(app)
        hdr_dir = {"Authorization": f"Bearer {crear_token_acceso(u_dir)}"}
        hdr_tec = {"Authorization": f"Bearer {crear_token_acceso(u_tec)}"}
        hdr_ase = {"Authorization": f"Bearer {crear_token_acceso(u_ase)}"}

        # 1. RBAC: ASESORA recibe 403 en gestión de tabulador y despiece
        assert client.post(
            "/api/subalmacenes/tabulador-componentes",
            headers=hdr_ase,
            json={"sku": "TEST-1", "categoria": "RAM", "nombre": "Test", "costo_usd": 10},
        ).status_code == 403
        assert client.post(
            f"/api/taller/equipos/{eq_listo.id}/extraer-componente",
            headers=hdr_ase,
            json={"sku": "SSD-256-ALL", "cantidad": 1},
        ).status_code == 403

        # 2. Tabulador de componentes sembrado + preview de despiece sobre equipo LISTO ($200)
        r_tab = client.get("/api/subalmacenes/tabulador-componentes", headers=hdr_dir)
        assert r_tab.status_code == 200
        assert any(i["sku"] == "SSD-256-ALL" for i in r_tab.json()["items"])

        r_prev = client.post(
            "/api/subalmacenes/despiece-preview",
            headers=hdr_dir,
            json={"equipo_id": eq_listo.id, "piezas": [{"sku": "SSD-256-ALL", "cantidad": 1}]},
        )
        assert r_prev.status_code == 200, r_prev.text
        assert r_prev.json()["total_extraido_usd"] == 27.00
        assert r_prev.json()["costo_equipo_resultante_usd"] == 173.00

        # 3. Extracción de SSD-256-ALL desde equipo LISTO -> baja costo $200 -> $173, pasa a POR_PREPARAR, stock=1
        r_ext = client.post(
            f"/api/taller/equipos/{eq_listo.id}/extraer-componente",
            headers=hdr_dir,
            json={
                "sku": "SSD-256-ALL",
                "cantidad": 1,
                "nuevo_estado_equipo": "POR_PREPARAR",
                "motivo": "Urgencia en taller",
            },
        )
        assert r_ext.status_code == 200, r_ext.text
        d_ext = r_ext.json()
        assert d_ext["estado_anterior"] == "LISTO"
        assert d_ext["estado_nuevo"] == "POR_PREPARAR"
        assert d_ext["costo_nuevo_usd"] == 173.00
        assert d_ext["stock_componente_deposito"] == 1

        # Verificar auditoría CRITICA + HistorialCostoEquipo
        with SessionLocal() as bd_c:
            aud = bd_c.query(AuditoriaSistema).filter(AuditoriaSistema.accion == "EXTRACCION_COMPONENTE_EQUIPO").first()
            assert aud is not None and '"severidad": "CRITICA"' in aud.detalle_nuevo_json
            hist = bd_c.query(HistorialCostoEquipo).filter(HistorialCostoEquipo.equipo_id == eq_listo.id).first()
            assert hist is not None and Decimal(str(hist.monto_delta_usd)) == Decimal("-27.00")

        # 4. Técnico crea requisición atada a serial SN-PREP-REQ-002 por SSD-256-ALL (stock=1)
        r_req = client.post(
            "/api/almacen-control/requisiciones",
            headers=hdr_tec,
            json={
                "observaciones": "Necesita SSD 256GB",
                "items": [{"serial": eq_destino.serial, "sku_componente": "SSD-256-ALL", "cantidad": 1}],
            },
        )
        assert r_req.status_code == 201, r_req.text
        req_id = r_req.json()["id"]
        item_id = r_req.json()["items"][0]["id"]

        # Dirección aprueba y despacha contra stock -> costo de eq_destino sube $150 -> $177
        r_ap = client.post(f"/api/almacen-control/requisiciones/{req_id}/aprobar", headers=hdr_dir)
        assert r_ap.status_code == 200, r_ap.text
        assert r_ap.json()["estado"] == "APROBADA_DESPACHADA"

        with SessionLocal() as bd_c:
            eq_d = bd_c.query(Equipo).filter(Equipo.id == eq_destino.id).first()
            assert Decimal(str(eq_d.costo_final_usd)) == Decimal("177.00")

        # 5. Devolución de pieza sobrante sana -> vuelve a stock y costo de eq_destino vuelve a $150
        r_dev = client.post(
            f"/api/almacen-control/requisiciones/{req_id}/devolver-items",
            headers=hdr_dir,
            json={"items": [{"item_id": item_id, "motivo": "No se requirió al final"}]},
        )
        assert r_dev.status_code == 200, r_dev.text
        assert r_dev.json()["items"][0]["estado_item"] == "DEVUELTO_SANO"

        with SessionLocal() as bd_c:
            eq_d = bd_c.query(Equipo).filter(Equipo.id == eq_destino.id).first()
            assert Decimal(str(eq_d.costo_final_usd)) == Decimal("150.00")

            # Verificar Partida Doble Global == $0.00 y 1.1.01 NUNCA tocado
            lineas = bd_c.query(AsientoLinea).all()
            tot_d = sum((Decimal(str(l.debe_usd)) for l in lineas), Decimal("0.00"))
            tot_h = sum((Decimal(str(l.haber_usd)) for l in lineas), Decimal("0.00"))
            assert tot_d == tot_h and tot_d > Decimal("0.00")
            cuentas_tocadas = {l.cuenta.codigo for l in lineas}
            assert "1.1.01" not in cuentas_tocadas
            assert cuentas_tocadas == {"1.1.04", "1.1.05"}
    finally:
        app.dependency_overrides.clear()
