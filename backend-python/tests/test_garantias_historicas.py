from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from tests.test_fase5 import cliente  # noqa: F401

from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_contabilidad import AsientoContable, AsientoLinea, PlanCuenta
from app.modelos_finanzas import Pago, Venta
from app.modelos_logistica import Equipo, EstadoEquipo
from app.rutas.tasas import obtener_fecha_hoy


def _login(cliente: TestClient, correo: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"correo": correo, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _crear_usuario(
    cliente: TestClient,
    cab_dir: dict[str, str],
    nombre: str,
    correo: str,
    rol: str,
    sucursal_id: int,
) -> dict[str, str]:
    r = cliente.post(
        "/api/usuarios",
        headers=cab_dir,
        json={
            "nombre": nombre,
            "correo": correo,
            "clave": "Password2026!",
            "rol": rol,
            "sucursal_id": sucursal_id,
        },
    )
    assert r.status_code == 201, r.text
    return _login(cliente, correo, "Password2026!")


def test_garantias_historicas_equipo_componente_cero_impacto_y_pdf(
    cliente: TestClient,
) -> None:
    cab_dir = _login(cliente, "direccion@tekioelectronics.com", "Tekio2026!")
    hoy = obtener_fecha_hoy()
    sucs = {s["nombre"]: s["id"] for s in cliente.get("/api/sucursales", headers=cab_dir).json()}
    central_id = sucs["Tekio Central"]

    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        ventas_antes = bd.query(Venta).count()
        pagos_antes = bd.query(Pago).count()
    finally:
        bd.close()

    # 1. Garantía histórica de EQUIPO (hace 90 días, dentro de 180 días -> VIGENTE)
    fecha_90 = (hoy - timedelta(days=90)).isoformat()
    r_eq = cliente.post(
        "/api/garantias",
        headers=cab_dir,
        json={
            "sucursal_id": central_id,
            "es_venta_historica": True,
            "cliente_nombre": "Carlos Mendoza",
            "cliente_documento": "V-18123456",
            "cliente_telefono": "0414-5550199",
            "tipo_item": "EQUIPO",
            "fecha_compra_original": fecha_90,
            "nro_nota_historica": "NF-2026-0088",
            "serial_historico": " pf24hist 9901 ",
            "marca_modelo_historico": "Lenovo ThinkPad T495",
            "sucursal_venta_original": "Tekio Central",
            "trae_cargador": True,
            "falla_reportada": "No enciende la pantalla al presionar encendido",
            "estado_fisico": "Carcasa en buen estado sin golpes",
        },
    )
    assert r_eq.status_code == 201, r_eq.text
    g_eq = r_eq.json()
    assert g_eq["es_venta_historica"] is True
    assert g_eq["venta_id"] is None
    assert g_eq["tipo_item"] == "EQUIPO"
    assert g_eq["serial_historico"] == "PF24HIST9901"
    assert g_eq["vigencia_garantia"] == "VIGENTE"
    assert g_eq["dias_desde_compra"] == 90
    assert g_eq["trae_cargador"] is True

    # 2. Garantía histórica de COMPONENTE sin venta_id
    r_comp = cliente.post(
        "/api/garantias",
        headers=cab_dir,
        json={
            "sucursal_id": central_id,
            "es_venta_historica": True,
            "cliente_nombre": "María Rojas",
            "cliente_telefono": "0412-9990011",
            "tipo_item": "COMPONENTE",
            "fecha_compra_original": (hoy - timedelta(days=45)).isoformat(),
            "nro_nota_historica": "NF-2026-0115",
            "descripcion_componente_historico": "Cargador USB-C 65W Lenovo",
            "sucursal_venta_original": "Gran Bazar",
            "falla_reportada": "Deja de cargar intermitentemente",
        },
    )
    assert r_comp.status_code == 201, r_comp.text
    g_comp = r_comp.json()
    assert g_comp["es_venta_historica"] is True
    assert g_comp["venta_id"] is None
    assert g_comp["tipo_item"] == "COMPONENTE"
    assert g_comp["vigencia_garantia"] == "VIGENTE"

    # 3. Cero impacto en ventas, pagos y comisiones
    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        assert bd.query(Venta).count() == ventas_antes
        assert bd.query(Pago).count() == pagos_antes
    finally:
        bd.close()

    com_resp = cliente.get(
        f"/api/finanzas/comisiones?mes={hoy.month}&anio={hoy.year}",
        headers=cab_dir,
    )
    assert com_resp.status_code == 200
    assert all(c["total_comision_usd"] == 0.0 for c in com_resp.json()["comisiones"])

    # 4. Comprobante PDF imprimible de Garantía Histórica
    r_pdf = cliente.get(
        f"/api/garantias/{g_eq['id']}/comprobante-pdf",
        headers=cab_dir,
    )
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"] == "application/pdf"
    assert r_pdf.content.startswith(b"%PDF-")


def test_garantia_historica_fuera_de_plazo_requiere_excepcion_rbac(
    cliente: TestClient,
) -> None:
    cab_dir = _login(cliente, "direccion@tekioelectronics.com", "Tekio2026!")
    hoy = obtener_fecha_hoy()
    sucs = {s["nombre"]: s["id"] for s in cliente.get("/api/sucursales", headers=cab_dir).json()}
    central_id = sucs["Tekio Central"]
    cab_asesora = _crear_usuario(
        cliente, cab_dir, "Asesora Garantias", "asesora_gh@tekioelectronics.com", "ASESORA", central_id
    )

    fecha_220 = (hoy - timedelta(days=220)).isoformat()
    payload_base = {
        "sucursal_id": central_id,
        "es_venta_historica": True,
        "cliente_nombre": "Luis Pérez",
        "tipo_item": "EQUIPO",
        "fecha_compra_original": fecha_220,
        "nro_nota_historica": "NF-2025-990",
        "serial_historico": "OLD-220-DAYS",
        "marca_modelo_historico": "HP EliteBook 840 G5",
        "falla_reportada": "Falla de teclado",
    }

    # 1. Sin excepcion_fuera_plazo -> bloquea con 400
    r_bloq = cliente.post("/api/garantias", headers=cab_dir, json=payload_base)
    assert r_bloq.status_code == 400
    assert "180" in r_bloq.text

    # 2. Con excepcion_fuera_plazo por ASESORA -> 403 Forbidden
    r_forb = cliente.post(
        "/api/garantias",
        headers=cab_asesora,
        json={**payload_base, "excepcion_fuera_plazo": True},
    )
    assert r_forb.status_code == 403

    # 3. Con excepcion_fuera_plazo por DIRECCION -> 201 Created + auditoría
    r_ok = cliente.post(
        "/api/garantias",
        headers=cab_dir,
        json={**payload_base, "excepcion_fuera_plazo": True},
    )
    assert r_ok.status_code == 201, r_ok.text
    g = r_ok.json()
    assert g["excepcion_fuera_plazo"] is True
    assert g["vigencia_garantia"] == "EXCEPCION_APROBADA"

    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        aud = (
            bd.query(AuditoriaSistema)
            .filter(
                AuditoriaSistema.accion == "GARANTIA_HISTORICA_EXCEPCION_FUERA_PLAZO",
                AuditoriaSistema.entidad_id == g["numero_caso"],
            )
            .first()
        )
        assert aud is not None
    finally:
        bd.close()


def test_garantia_historica_resolucion_cambio_equipo_hospital_stock_y_contabilidad(
    cliente: TestClient,
) -> None:
    cab_dir = _login(cliente, "direccion@tekioelectronics.com", "Tekio2026!")
    hoy = obtener_fecha_hoy()
    sucs = {s["nombre"]: s["id"] for s in cliente.get("/api/sucursales", headers=cab_dir).json()}
    central_id = sucs["Tekio Central"]

    # 1. Cargar equipo sustituto disponible en inventario ($220 costo)
    r_cmp = cliente.post(
        "/api/logistica/compras",
        headers=cab_dir,
        json={
            "origen": "NACIONAL",
            "fecha": hoy.isoformat(),
            "llega_preparada": True,
            "equipos": [
                {
                    "serial": "SUB-GAR-HIST-01",
                    "modelo": "Lenovo ThinkPad T495",
                    "ubicacion_id": central_id,
                    "costo_compra_usd": 220.0,
                    "precio_promo_usd": 360.0,
                }
            ],
        },
    )
    assert r_cmp.status_code == 201, r_cmp.text
    eqs = cliente.get("/api/logistica/inventario/equipos?busqueda=SUB-GAR-HIST-01", headers=cab_dir).json()
    eq_sub = next(e for e in eqs if e["serial"] == "SUB-GAR-HIST-01")

    # 2. Registrar garantía histórica de equipo
    r_g = cliente.post(
        "/api/garantias",
        headers=cab_dir,
        json={
            "sucursal_id": central_id,
            "es_venta_historica": True,
            "cliente_nombre": "Ana Torres",
            "tipo_item": "EQUIPO",
            "fecha_compra_original": (hoy - timedelta(days=60)).isoformat(),
            "nro_nota_historica": "NF-HIST-555",
            "serial_historico": "DANADO-HIST-555",
            "marca_modelo_historico": "Lenovo ThinkPad T495",
            "trae_cargador": True,
            "falla_reportada": "Corto en tarjeta madre",
        },
    )
    assert r_g.status_code == 201, r_g.text
    g = r_g.json()

    # 3. Resolver por CAMBIO_EQUIPO
    r_res = cliente.patch(
        f"/api/garantias/{g['id']}/resolver",
        headers=cab_dir,
        json={
            "resolucion_tipo": "CAMBIO_EQUIPO",
            "equipo_sustituto_id": eq_sub["id"],
            "diagnostico": "Tarjeta madre dañada sin reparación inmediata",
            "trabajo_realizado": "Entrega de equipo sustituto Lenovo T495",
        },
    )
    assert r_res.status_code == 200, r_res.text
    res = r_res.json()
    assert res["estado"] == "ENTREGADO"
    assert res["resolucion_tipo"] == "CAMBIO_EQUIPO"
    assert res["costo_garantia_usd"] == 220.0
    assert res["asiento_contable_id"] is not None

    # 4. Verificar equipo dañado en HOSPITAL y sustituto descontado del stock (VENDIDO)
    bd = cliente.sesion_factory()  # type: ignore[attr-defined]
    try:
        eq_hosp = bd.query(Equipo).filter(Equipo.serial == "DANADO-HIST-555").first()
        assert eq_hosp is not None
        assert eq_hosp.estado == EstadoEquipo.HOSPITAL.value
        assert "garantía histórica" in (eq_hosp.observaciones_llegada or "").lower()

        eq_sub_bd = bd.query(Equipo).filter(Equipo.id == eq_sub["id"]).first()
        assert eq_sub_bd is not None
        assert eq_sub_bd.estado == EstadoEquipo.VENDIDO.value

        # Verificar asiento en 6.2.04 (Gastos por Garantías) vs 1.1.04 (Inventario Equipos)
        asiento = bd.query(AsientoContable).filter(AsientoContable.id == res["asiento_contable_id"]).first()
        assert asiento is not None
        lineas = bd.query(AsientoLinea).filter(AsientoLinea.asiento_id == asiento.id).all()
        cuentas = {c.id: c.codigo for c in bd.query(PlanCuenta).all()}
        codigos_debe = {cuentas[l.cuenta_id] for l in lineas if float(l.debe_usd) > 0}
        codigos_haber = {cuentas[l.cuenta_id] for l in lineas if float(l.haber_usd) > 0}
        assert "6.2.04" in codigos_debe
        assert "1.1.04" in codigos_haber
        assert "4.1.01" not in codigos_haber
    finally:
        bd.close()

    # 5. Balance General sigue cuadrado exacto ($0.00)
    r_bg = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir)
    assert r_bg.status_code == 200
    assert r_bg.json()["cuadrado"] is True
    assert abs(float(r_bg.json()["diferencia_cuadre_usd"])) < 0.01
