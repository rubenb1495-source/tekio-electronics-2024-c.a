from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_contabilidad import AsientoContable, AsientoLinea, PlanCuenta
from app.modelos_finanzas import (
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    TipoCuentaPorCobrar,
    Venta,
)
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
)
from app.seguridad import crear_token_acceso, generar_hash_clave


def _crear_usuario_y_token(bd, *, nombre: str, username: str, rol: str) -> tuple[Usuario, dict[str, str]]:
    u = Usuario(
        nombre=nombre,
        username=username,
        correo=f"{username}@tekio.test",
        clave_hash=generar_hash_clave("Clave1234!"),
        rol=rol,
        sucursal_id=1,
        activo=True,
        tiene_acceso=True,
    )
    bd.add(u)
    bd.flush()
    return u, {"Authorization": f"Bearer {crear_token_acceso(u)}"}


def _verificar_asiento_sin_caja(bd, asiento_id: int) -> dict[str, tuple[Decimal, Decimal]]:
    asiento = bd.query(AsientoContable).filter(AsientoContable.id == asiento_id).first()
    assert asiento is not None
    lineas = (
        bd.query(AsientoLinea, PlanCuenta.codigo)
        .join(PlanCuenta, PlanCuenta.id == AsientoLinea.cuenta_id)
        .filter(AsientoLinea.asiento_id == asiento_id)
        .all()
    )
    tot_d = Decimal("0.00")
    tot_h = Decimal("0.00")
    por_cta: dict[str, tuple[Decimal, Decimal]] = {}
    for ln, cod in lineas:
        assert cod != "1.1.01", f"PROHIBIDO tocar 1.1.01 en compensaciones (asiento #{asiento_id})"
        d = Decimal(str(ln.debe_usd))
        h = Decimal(str(ln.haber_usd))
        tot_d += d
        tot_h += h
        prev_d, prev_h = por_cta.get(cod, (Decimal("0.00"), Decimal("0.00")))
        por_cta[cod] = (prev_d + d, prev_h + h)
    assert tot_d > Decimal("0.00")
    assert tot_d == tot_h, f"Asiento #{asiento_id} descuadrado: debe={tot_d} haber={tot_h}"
    return por_cta


def test_compensaciones_cxc_cxp_flujos_completos_y_rbac() -> None:
    suf = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as cliente:
        with SesionLocal() as bd:
            _, hdr_dir = _crear_usuario_y_token(bd, nombre="Dir Comp", username=f"dir_c_{suf}", rol=RolUsuario.DIRECCION.value)
            _, hdr_adm = _crear_usuario_y_token(bd, nombre="Adm Comp", username=f"adm_c_{suf}", rol=RolUsuario.ADMINISTRACION.value)
            _, hdr_ase = _crear_usuario_y_token(bd, nombre="Ase Comp", username=f"ase_c_{suf}", rol=RolUsuario.ASESORA.value)
            _, hdr_tec = _crear_usuario_y_token(bd, nombre="Tec Comp", username=f"tec_c_{suf}", rol=RolUsuario.TECNICO.value)

            terc = Tercero(
                tipo=TipoTercero.AMBOS.value,
                nombre=f"Tienda Aliada {suf}",
                documento=f"J-{suf}",
                telefono="04140001122",
            )
            bd.add(terc)
            bd.flush()

            venta_ref = bd.query(Venta.id).order_by(Venta.id.asc()).first()
            venta_ref_id = venta_ref[0] if venta_ref else 1

            # CxC #1 para cobrar con mercancía ($300)
            cxc1 = CuentaPorCobrar(
                venta_id=venta_ref_id,
                sucursal_id=1,
                tipo=TipoCuentaPorCobrar.CLIENTE.value,
                cliente_id=terc.id,
                nro_nota_anterior=f"CXC-M-{suf}",
                fecha_venta_original=date(2026, 12, 10),
                monto_original_usd=Decimal("300.00"),
                saldo_pendiente_usd=Decimal("300.00"),
                estado=EstadoCuentaPorCobrar.PENDIENTE.value,
                observaciones="CxC prueba cobro mercancía",
            )
            # CxC #2 para cruce con CxP ($200)
            cxc2 = CuentaPorCobrar(
                venta_id=venta_ref_id,
                sucursal_id=1,
                tipo=TipoCuentaPorCobrar.CLIENTE.value,
                cliente_id=terc.id,
                nro_nota_anterior=f"CXC-CR-{suf}",
                fecha_venta_original=date(2026, 12, 10),
                monto_original_usd=Decimal("200.00"),
                saldo_pendiente_usd=Decimal("200.00"),
                estado=EstadoCuentaPorCobrar.PENDIENTE.value,
                observaciones="CxC prueba cruce",
            )
            bd.add_all([cxc1, cxc2])

            # CxP (Compra) con saldo $600 para abonos con mercancía + cruce
            cxp = Compra(
                numero_compra=f"CMP-CXP-{suf}",
                origen=OrigenCompra.NACIONAL.value,
                tipo_compra="NACIONAL",
                moneda="USD",
                proveedor_id=terc.id,
                fecha=date(2026, 12, 10),
                saldo_pendiente_usd=Decimal("600.00"),
                factura_orden=f"FAC-{suf}",
                monto_mercancia_usd=Decimal("600.00"),
                estado=EstadoCompra.RECIBIDA.value,
            )
            bd.add(cxp)
            bd.flush()

            # 2 equipos disponibles para entregar en abono de CxP
            eq_costo = Equipo(
                serial=f"SER-COSTO-{suf}",
                compra_id=cxp.id,
                marca="Dell",
                modelo="Latitude 5400",
                ubicacion_id=1,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("150.00"),
                primer_costo_usd=Decimal("150.00"),
                costo_final_usd=Decimal("170.00"),
            )
            eq_acord = Equipo(
                serial=f"SER-ACORD-{suf}",
                compra_id=cxp.id,
                marca="HP",
                modelo="ProBook 440 G5",
                ubicacion_id=1,
                estado=EstadoEquipo.POR_PREPARAR.value,
                costo_compra_usd=Decimal("180.00"),
                primer_costo_usd=Decimal("180.00"),
                costo_final_usd=Decimal("180.00"),
            )
            bd.add_all([eq_costo, eq_acord])
            bd.commit()
            cxc1_id, cxc2_id, cxp_id = cxc1.id, cxc2.id, cxp.id
            eq_costo_id, eq_acord_id = eq_costo.id, eq_acord.id

        # ------------------------------------------------------------------
        # 1. RBAC: HTTP 403 para ASESORA y TECNICO
        # ------------------------------------------------------------------
        for hdr_bloq in (hdr_ase, hdr_tec):
            assert cliente.get("/api/finanzas/cxp-pendientes", headers=hdr_bloq).status_code == 403
            assert cliente.get("/api/finanzas/equipos-disponibles-compensacion", headers=hdr_bloq).status_code == 403
            assert cliente.post(
                f"/api/finanzas/cxc/{cxc1_id}/cobrar-con-mercancia",
                headers=hdr_bloq,
                json={"equipos": [{"marca": "Dell", "modelo": "E5470", "serial": f"NO-{suf}", "valor_acordado_usd": 100}]},
            ).status_code == 403
            assert cliente.post(
                f"/api/finanzas/cxp/{cxp_id}/abonar-con-mercancia",
                headers=hdr_bloq,
                json={"equipos": [{"equipo_id": eq_costo_id, "modo": "AL_COSTO"}]},
            ).status_code == 403
            assert cliente.post(
                "/api/finanzas/cruzar-cxc-cxp",
                headers=hdr_bloq,
                json={"cxc_id": cxc2_id, "cxp_id": cxp_id, "monto_usd": 50, "motivo": "Intento no autorizado"},
            ).status_code == 403

        # ------------------------------------------------------------------
        # 2. COBRAR CXC CON MERCANCÍA (409 duplicado + éxito + PDF)
        # ------------------------------------------------------------------
        # Serial ya existente -> HTTP 409
        r_dup = cliente.post(
            f"/api/finanzas/cxc/{cxc1_id}/cobrar-con-mercancia",
            headers=hdr_dir,
            json={
                "equipos": [
                    {"marca": "Dell", "modelo": "5400", "serial": f"SER-COSTO-{suf}", "valor_acordado_usd": 150}
                ]
            },
        )
        assert r_dup.status_code == 409

        # Cobro total de CxC #1 ($300) con 1 equipo nuevo
        serial_nuevo = f"REC-CXC-{suf}"
        r_cob = cliente.post(
            f"/api/finanzas/cxc/{cxc1_id}/cobrar-con-mercancia",
            headers=hdr_adm,
            json={
                "fecha": "2026-12-16",
                "equipos": [
                    {
                        "marca": "Lenovo",
                        "modelo": "ThinkPad T480",
                        "serial": serial_nuevo,
                        "trae_cargador": True,
                        "valor_acordado_usd": 300,
                        "observaciones": "Recibido excelente estado",
                    }
                ],
                "observacion_general": "Compensación total CxC",
            },
        )
        assert r_cob.status_code == 201, r_cob.text
        d_cob = r_cob.json()
        assert d_cob["saldo_cxc_nuevo_usd"] == 0.0
        assert d_cob["estado_cxc"] == EstadoCuentaPorCobrar.COBRADA.value

        with SesionLocal() as bd:
            ctas = _verificar_asiento_sin_caja(bd, d_cob["asiento_id"])
            assert ctas["1.1.04"] == (Decimal("300.00"), Decimal("0.00"))
            assert ctas["1.1.02"] == (Decimal("0.00"), Decimal("300.00"))

            eq_db = bd.query(Equipo).filter(Equipo.serial == serial_nuevo).first()
            assert eq_db is not None
            assert eq_db.estado == EstadoEquipo.POR_PREPARAR.value
            assert eq_db.costo_compra_usd == Decimal("300.00")
            assert eq_db.primer_costo_usd == Decimal("300.00")
            assert eq_db.costo_final_usd == Decimal("300.00")

            comp_db = bd.query(Compra).filter(Compra.id == d_cob["compra_id"]).first()
            assert comp_db is not None and comp_db.origen == OrigenCompra.COMPENSACION_CXC.value

            aud = (
                bd.query(AuditoriaSistema)
                .filter(AuditoriaSistema.accion == "COBRO_CXC_MERCANCIA", AuditoriaSistema.entidad_id == f"ASIENTO:{d_cob['asiento_id']}")
                .first()
            )
            assert aud is not None and '"CRITICA"' in aud.detalle_nuevo_json

        # PDF comprobante
        r_pdf1 = cliente.get(d_cob["comprobante_pdf_url"], headers=hdr_adm)
        assert r_pdf1.status_code == 200
        assert r_pdf1.content.startswith(b"%PDF")

        # ------------------------------------------------------------------
        # 3. ABONAR CXP CON MERCANCÍA: AL_COSTO ($170) Y PRECIO_ACORDADO ($220 vs costo $180 -> +$40 a 4.2.02)
        # ------------------------------------------------------------------
        r_ab1 = cliente.post(
            f"/api/finanzas/cxp/{cxp_id}/abonar-con-mercancia",
            headers=hdr_dir,
            json={
                "fecha": "2026-12-16",
                "equipos": [{"equipo_id": eq_costo_id, "modo": "AL_COSTO"}],
                "observacion": "Entrega al costo",
            },
        )
        assert r_ab1.status_code == 201, r_ab1.text
        d_ab1 = r_ab1.json()
        assert d_ab1["monto_aplicado_cxp_usd"] == 170.0
        assert d_ab1["diferencia_compensacion_usd"] == 0.0
        assert d_ab1["saldo_cxp_nuevo_usd"] == 430.0

        with SesionLocal() as bd:
            ctas1 = _verificar_asiento_sin_caja(bd, d_ab1["asiento_id"])
            assert ctas1["2.1.01"] == (Decimal("170.00"), Decimal("0.00"))
            assert ctas1["1.1.04"] == (Decimal("0.00"), Decimal("170.00"))
            eq1 = bd.query(Equipo).filter(Equipo.id == eq_costo_id).first()
            assert eq1 is not None and eq1.estado == EstadoEquipo.ENTREGADO_COMPENSACION.value
            mov1 = (
                bd.query(MovimientoInventario)
                .filter(MovimientoInventario.equipo_id == eq_costo_id, MovimientoInventario.tipo == TipoMovimientoInventario.COMPENSACION_CXP.value)
                .first()
            )
            assert mov1 is not None and mov1.cantidad == -1

        r_ab2 = cliente.post(
            f"/api/finanzas/cxp/{cxp_id}/abonar-con-mercancia",
            headers=hdr_dir,
            json={
                "fecha": "2026-12-16",
                "equipos": [
                    {"equipo_id": eq_acord_id, "modo": "PRECIO_ACORDADO", "valor_acordado_usd": 220}
                ],
                "observacion": "Entrega a precio acordado",
            },
        )
        assert r_ab2.status_code == 201, r_ab2.text
        d_ab2 = r_ab2.json()
        assert d_ab2["monto_aplicado_cxp_usd"] == 220.0
        assert d_ab2["costo_real_total_usd"] == 180.0
        assert d_ab2["diferencia_compensacion_usd"] == 40.0
        assert d_ab2["saldo_cxp_nuevo_usd"] == 210.0

        with SesionLocal() as bd:
            ctas2 = _verificar_asiento_sin_caja(bd, d_ab2["asiento_id"])
            assert ctas2["2.1.01"] == (Decimal("220.00"), Decimal("0.00"))
            assert ctas2["1.1.04"] == (Decimal("0.00"), Decimal("180.00"))
            assert ctas2["4.2.02"] == (Decimal("0.00"), Decimal("40.00"))

        # ------------------------------------------------------------------
        # 4. CRUZAR CXC #2 ($200) CONTRA CXP ($210 restantes) POR $200
        # ------------------------------------------------------------------
        r_cr = cliente.post(
            "/api/finanzas/cruzar-cxc-cxp",
            headers=hdr_dir,
            json={
                "cxc_id": cxc2_id,
                "cxp_id": cxp_id,
                "monto_usd": 200,
                "motivo": "Cruce bilateral de cuentas",
                "fecha": "2026-12-16",
            },
        )
        assert r_cr.status_code == 201, r_cr.text
        d_cr = r_cr.json()
        assert d_cr["saldo_cxc_nuevo_usd"] == 0.0
        assert d_cr["estado_cxc"] == EstadoCuentaPorCobrar.COBRADA.value
        assert d_cr["saldo_cxp_nuevo_usd"] == 10.0

        with SesionLocal() as bd:
            ctas_cr = _verificar_asiento_sin_caja(bd, d_cr["asiento_id"])
            assert ctas_cr["2.1.01"] == (Decimal("200.00"), Decimal("0.00"))
            assert ctas_cr["1.1.02"] == (Decimal("0.00"), Decimal("200.00"))

        r_pdf_cr = cliente.get(d_cr["comprobante_pdf_url"], headers=hdr_dir)
        assert r_pdf_cr.status_code == 200
        assert r_pdf_cr.content.startswith(b"%PDF")
