from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.test_fase5 import cliente  # noqa: F401
from app.base_datos import obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_contabilidad import AsientoContable, PlanCuenta
from app.modelos_finanzas import (
    EstadoVenta,
    InstrumentoFinanciero,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
)
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero
from app.seguridad import crear_token_acceso, generar_hash_clave
from app.servicios.contabilidad_service import registrar_asiento


@pytest.fixture()
def sesion_bd(cliente):  # noqa: F811
    gen = app.dependency_overrides[obtener_bd]()
    bd = next(gen)
    try:
        yield bd
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def _headers_dir(bd) -> dict[str, str]:
    usr = bd.query(Usuario).filter(Usuario.correo == "dir.partepago@tekio.test").first()
    if usr is None:
        suc = bd.query(Sucursal).first()
        usr = Usuario(
            nombre="Dir Parte Pago",
            correo="dir.partepago@tekio.test",
            clave_hash=generar_hash_clave("Clave123!"),
            rol=RolUsuario.DIRECCION.value,
            sucursal_id=suc.id if suc else None,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(usr)
        bd.commit()
        bd.refresh(usr)
    return {"Authorization": f"Bearer {crear_token_acceso(usr)}"}


def test_venta_parte_pago_partida_doble_costos_y_cierre_comercial(cliente, sesion_bd):
    headers = _headers_dir(sesion_bd)
    suc = sesion_bd.query(Sucursal).first()

    # Asegurar tasa del día
    cliente.post(
        "/api/tasas/hoy",
        headers=headers,
        json={"tasa_bcv": 55.0, "tasa_usdt": 60.0, "recargo_porcentaje": 10.0},
    )

    cli = Tercero(nombre="Cliente Trade-In Test", tipo="CLIENTE", activo=True)
    sesion_bd.add(cli)
    sesion_bd.flush()

    eq_venta = Equipo(
        serial="SN-VTA-PP-350",
        marca="Dell",
        modelo="Latitude 5420",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("200.00"),
        primer_costo_usd=Decimal("200.00"),
        costo_final_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("350.00"),
    )
    sesion_bd.add(eq_venta)
    sesion_bd.commit()
    sesion_bd.refresh(eq_venta)
    sesion_bd.refresh(cli)

    inst_efectivo = (
        sesion_bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.activo.is_(True),
            InstrumentoFinanciero.moneda == "USD",
            InstrumentoFinanciero.nombre.ilike("%efectivo%"),
        )
        .first()
    )
    inst_pp = (
        sesion_bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.activo.is_(True),
            InstrumentoFinanciero.nombre.ilike("%parte de pago%"),
        )
        .first()
    )
    assert inst_efectivo is not None and inst_pp is not None

    # Venta de $350 pagada con $250 efectivo + $100 Equipo como parte de pago
    r = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc.id,
            "cliente_id": cli.id,
            "sin_cargador": True,
            "motivo_sin_cargador": "Test venta con parte de pago",
            "items": [{"equipo_id": eq_venta.id, "cantidad": 1, "precio_pactado_usd": 350.0}],
            "pagos": [
                {
                    "instrumento_id": inst_efectivo.id,
                    "monto_moneda_origen": 250.0,
                    "referencia": "EFEC-250",
                },
                {
                    "instrumento_id": inst_pp.id,
                    "monto_moneda_origen": 100.0,
                    "referencia": "CANJE-100",
                    "parte_pago_marca": "Lenovo",
                    "parte_pago_modelo": "ThinkPad T495",
                    "parte_pago_serial": "SN-CANJE-T495-01",
                    "parte_pago_trae_cargador": True,
                    "parte_pago_observacion": "Buen estado general",
                },
            ],
        },
    )
    assert r.status_code == 201, r.text
    venta_data = r.json()
    venta_id = venta_data["id"]

    # 1. Verificar equipo creado en POR_PREPARAR con marca, modelo, serial y los 3 costos = $100
    eq_recibido = (
        sesion_bd.query(Equipo)
        .filter(Equipo.serial == "SN-CANJE-T495-01")
        .first()
    )
    assert eq_recibido is not None
    assert eq_recibido.estado == EstadoEquipo.POR_PREPARAR.value
    assert eq_recibido.marca == "Lenovo"
    assert eq_recibido.modelo == "ThinkPad T495"
    assert float(eq_recibido.costo_compra_usd) == 100.0
    assert float(eq_recibido.primer_costo_usd) == 100.0
    assert float(eq_recibido.costo_final_usd) == 100.0
    assert eq_recibido.incluye_cargador is True

    # 2. Verificar asiento contable: Debe 1.1.01 = $250, Debe 1.1.04 = $100, Haber 4.1.01 = $350
    c_1101 = sesion_bd.query(PlanCuenta).filter(PlanCuenta.codigo == "1.1.01").first()
    c_1104 = sesion_bd.query(PlanCuenta).filter(PlanCuenta.codigo == "1.1.04").first()
    asiento_vta = (
        sesion_bd.query(AsientoContable)
        .filter(AsientoContable.modulo_origen == "VENTAS", AsientoContable.entidad_id == venta_id)
        .first()
    )
    assert asiento_vta is not None
    debe_1101 = sum((Decimal(l.debe_usd) for l in asiento_vta.lineas if l.cuenta_id == c_1101.id), Decimal("0"))
    debe_1104 = sum((Decimal(l.debe_usd) for l in asiento_vta.lineas if l.cuenta_id == c_1104.id), Decimal("0"))
    assert float(debe_1101) == 250.0
    assert float(debe_1104) == 100.0
    assert any("SN-CANJE-T495-01" in (l.descripcion or "") for l in asiento_vta.lineas if l.cuenta_id == c_1104.id)

    # 3. Balance General cuadrado ($0.00)
    r_aud = cliente.get("/api/finanzas/contabilidad/auditoria-asientos", headers=headers)
    assert r_aud.status_code == 200
    assert r_aud.json()["diferencia_global_usd"] == 0.0
    assert r_aud.json()["integridad_ok"] is True

    # 4. Cierre Diario Comercial separa Cobros Líquidos ($250) vs Canjes a Inventario ($100)
    r_cierre = cliente.get("/api/ventas/lider/cierre-diario", headers=headers)
    assert r_cierre.status_code == 200, r_cierre.text
    tot = r_cierre.json()["totales"]
    assert tot["total_canjes_inventario_usd"] >= 100.0
    assert "CANJES / NO LÍQUIDOS (ENTRAN A INVENTARIO)" in r_cierre.json()["texto_whatsapp"]


def test_reclasificacion_historica_parte_pago_idempotente(cliente, sesion_bd):
    headers = _headers_dir(sesion_bd)
    suc = sesion_bd.query(Sucursal).first()
    inst_pp = (
        sesion_bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre.ilike("%parte de pago%"))
        .first()
    )
    assert inst_pp is not None

    # Simular una venta histórica antigua que cargó por error $150 de PARTE_DE_PAGO a 1.1.01
    usr_dir = sesion_bd.query(Usuario).filter(Usuario.correo == "dir.partepago@tekio.test").first()
    v_hist = Venta(
        numero_venta="N-HIST-PP-999",
        fecha=date(2026, 12, 10),
        sucursal_id=suc.id,
        total_promo_usd=Decimal("400.00"),
        total_regular_usd=Decimal("440.00"),
        estado=EstadoVenta.CUADRADA.value,
        creado_por_id=usr_dir.id,
    )
    sesion_bd.add(v_hist)
    sesion_bd.flush()

    sesion_bd.add(
        Pago(
            venta_id=v_hist.id,
            instrumento_id=inst_pp.id,
            fecha=date(2026, 12, 10),
            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
            tipo_documento=TipoDocumentoPago.PARTE_DE_PAGO.value,
            monto_moneda_origen=Decimal("150.00"),
            moneda="USD",
            tasa_bcv_dia=Decimal("55.00"),
            tasa_usdt_dia=Decimal("60.00"),
            usd_nominal=Decimal("150.00"),
            usd_real=Decimal("150.00"),
            cubre_promo_usd=Decimal("150.00"),
            referencia="HIST-PP",
            estado_verificacion="CONFIRMADO",
        )
    )
    registrar_asiento(
        sesion_bd,
        fecha=date(2026, 12, 10),
        referencia="N-HIST-PP-999",
        modulo_origen="VENTAS",
        entidad_id=v_hist.id,
        descripcion="Venta histórica con error 1.1.01",
        lineas=[
            {"codigo_cuenta": "1.1.01", "debe_usd": Decimal("400.00"), "descripcion": "Cobro histórico"},
            {"codigo_cuenta": "4.1.01", "haber_usd": Decimal("400.00"), "descripcion": "Ingreso histórico"},
        ],
    )
    sesion_bd.commit()

    # 1. Diagnóstico detecta la venta histórica pendiente
    r_diag = cliente.get("/api/contabilidad/diagnostico-parte-pago", headers=headers)
    assert r_diag.status_code == 200, r_diag.text
    d = r_diag.json()
    assert d["pendientes_reclasificar"] >= 1
    assert any(x["numero_venta"] == "N-HIST-PP-999" and x["requiere_reclasificacion"] for x in d["detalle"])

    # 2. Primera ejecución de reclasificación crea asiento Debe 1.1.04 / Haber 1.1.01 por $150 y audita
    r_recl1 = cliente.post("/api/contabilidad/reclasificar-parte-pago", headers=headers)
    assert r_recl1.status_code == 200, r_recl1.text
    d1 = r_recl1.json()
    assert d1["reclasificadas"] >= 1
    assert d1["monto_reclasificado_usd"] >= 150.0
    assert "N-HIST-PP-999" in d1["ventas_afectadas"]

    aud = (
        sesion_bd.query(AuditoriaSistema)
        .filter(AuditoriaSistema.accion == "RECLASIFICACION_PARTE_PAGO")
        .first()
    )
    assert aud is not None

    # 3. Segunda ejecución es 100% idempotente (0 pendientes, no duplica)
    r_recl2 = cliente.post("/api/contabilidad/reclasificar-parte-pago", headers=headers)
    assert r_recl2.status_code == 200, r_recl2.text
    d2 = r_recl2.json()
    assert d2["reclasificadas"] == 0
    assert d2["monto_reclasificado_usd"] == 0.0
