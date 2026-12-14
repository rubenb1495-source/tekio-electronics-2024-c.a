from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.modelos import CatalogoArticulo, Sucursal, Usuario
from app.modelos_contabilidad import ComponenteInstaladoEquipo
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.modelos_taller import Preparacion, PreparacionComponente
from app.rutas.tasas import obtener_fecha_hoy
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import registrar_asiento


def _es_articulo_cargador(art: CatalogoArticulo | None) -> bool:
    if art is None:
        return False
    desc = (art.descripcion or "").lower()
    sku = (art.sku or "").upper()
    cat = (art.categoria or "").upper()
    return (
        "cargador" in desc
        or "charger" in desc
        or sku.startswith("CARG")
        or cat == "CARGADOR"
    )


def _obtener_deposito(bd: Session) -> Sucursal | None:
    sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
    for s in sucs:
        if (getattr(s, "tipo", "") or "").upper() == "DEPOSITO":
            return s
    for s in sucs:
        nom = (s.nombre or "").lower()
        if "depósito" in nom or "deposito" in nom or "bodega" in nom or "taller" in nom:
            return s
    return sucs[0] if sucs else None


def separar_cargadores_de_equipos(
    bd: Session,
    usuario: Usuario | None = None,
    *,
    accion_auditoria: str = "SEPARAR_CARGADORES_EQUIPOS",
) -> dict[str, Any]:
    """
    Revierte los cargadores adjuntados/sumados al costo de equipos NO vendidos y destilda
    `incluye_cargador = False` en todos los equipos activos (no vendidos):
    - Devuelve el stock de cada cargador al Depósito en `movimientos_inventario`.
    - Resta el costo del cargador de `costo_taller_usd` y recalcula `costo_final_usd`.
    - Genera un asiento contable de reclasificación cuadrado:
      Debe 1.1.05 (Inventario de Componentes) / Haber 1.1.04 (Inventario de Equipos).
    - 100% idempotente: al eliminar el vínculo del cargador, una segunda ejecución no duplica nada.
    """
    deposito = _obtener_deposito(bd)
    deposito_id = deposito.id if deposito else None
    fecha_hoy = obtener_fecha_hoy()

    equipos_activos = (
        bd.query(Equipo)
        .filter(Equipo.estado != EstadoEquipo.VENDIDO.value)
        .all()
    )
    equipos_map = {eq.id: eq for eq in equipos_activos}
    ids_activos = list(equipos_map.keys())

    cargadores_devueltos = 0
    costo_revertido_total = Decimal("0.00")
    detalle_por_sku: dict[str, dict[str, Any]] = {}
    equipos_costo_ajustado: set[int] = set()

    def _devolver_cargador(
        eq: Equipo,
        art: CatalogoArticulo,
        cantidad: int,
        costo_unit: Decimal,
        costo_tot: Decimal,
        origen_tag: str,
    ) -> None:
        nonlocal cargadores_devueltos, costo_revertido_total
        cant = max(1, int(cantidad or 1))
        c_unit = Decimal(costo_unit or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        c_tot = Decimal(costo_tot or (c_unit * Decimal(cant))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        suc_destino = deposito_id or eq.ubicacion_id
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=suc_destino,
                cantidad=cant,
                costo_unitario_usd=c_unit,
                documento_ref="SEP-CARG",
                motivo=f"Devolución de cargador separado del equipo {eq.serial} ({origen_tag})",
                usuario_id=usuario.id if usuario else None,
            )
        )

        taller_actual = Decimal(eq.costo_taller_usd or 0)
        nuevo_taller = max(Decimal("0.00"), (taller_actual - c_tot).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        eq.costo_taller_usd = nuevo_taller
        primer_base = (
            Decimal(eq.primer_costo_usd or 0)
            if Decimal(eq.primer_costo_usd or 0) > Decimal("0")
            else Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)
        )
        eq.costo_final_usd = (primer_base + nuevo_taller).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        cargadores_devueltos += cant
        costo_revertido_total += c_tot
        equipos_costo_ajustado.add(eq.id)
        rec = detalle_por_sku.setdefault(
            art.sku,
            {"sku": art.sku, "descripcion": art.descripcion, "unidades": 0, "costo_usd": 0.0},
        )
        rec["unidades"] += cant
        rec["costo_usd"] = round(rec["costo_usd"] + float(c_tot), 2)

    if ids_activos:
        # 1. Revertir cargadores en equipo_componentes_instalados (asignados en Inventario / Preparación)
        comp_inst = (
            bd.query(ComponenteInstaladoEquipo)
            .options(joinedload(ComponenteInstaladoEquipo.articulo))
            .filter(ComponenteInstaladoEquipo.equipo_id.in_(ids_activos))
            .all()
        )
        for ci in comp_inst:
            if not _es_articulo_cargador(ci.articulo):
                continue
            eq = equipos_map.get(ci.equipo_id)
            if eq is None:
                continue
            _devolver_cargador(
                eq,
                ci.articulo,
                ci.cantidad,
                ci.costo_unitario_usd,
                ci.costo_total_usd,
                "ComponenteInstalado",
            )
            bd.delete(ci)

        # 2. Revertir cargadores en preparacion_componentes (adjuntados al cerrar preparación)
        preps_comp = (
            bd.query(PreparacionComponente)
            .join(Preparacion, PreparacionComponente.preparacion_id == Preparacion.id)
            .options(
                joinedload(PreparacionComponente.articulo),
                joinedload(PreparacionComponente.preparacion),
            )
            .filter(Preparacion.equipo_id.in_(ids_activos))
            .all()
        )
        for pc in preps_comp:
            if not _es_articulo_cargador(pc.articulo):
                continue
            eq = equipos_map.get(pc.preparacion.equipo_id) if pc.preparacion else None
            if eq is None:
                continue
            c_tot = Decimal(pc.costo_unitario_snapshot_usd or 0) * Decimal(pc.cantidad or 1)
            _devolver_cargador(
                eq,
                pc.articulo,
                pc.cantidad,
                pc.costo_unitario_snapshot_usd,
                c_tot,
                f"PREP-{pc.preparacion_id}",
            )
            bd.delete(pc)

    # 3. Destildar `incluye_cargador = False` en todos los equipos activos (no vendidos)
    equipos_destildados = 0
    for eq in equipos_activos:
        if bool(eq.incluye_cargador):
            eq.incluye_cargador = False
            equipos_destildados += 1

    # 4. Asiento contable cuadrado (Debe 1.1.05 Componentes / Haber 1.1.04 Equipos)
    asiento_id = None
    if costo_revertido_total > Decimal("0.00"):
        asiento = registrar_asiento(
            bd,
            fecha=fecha_hoy,
            referencia=f"SEP-CARG-{fecha_hoy.isoformat()}",
            modulo_origen="INVENTARIO_SEPARAR_CARGADORES",
            entidad_id=None,
            descripcion=(
                f"Reversión de {cargadores_devueltos} cargador(es) separados de "
                f"{len(equipos_costo_ajustado)} equipo(s) hacia Depósito"
            ),
            lineas=[
                {
                    "codigo_cuenta": "1.1.05",
                    "debe_usd": costo_revertido_total,
                    "descripcion": f"Reingreso de {cargadores_devueltos} cargador(es) a Inventario de Componentes",
                },
                {
                    "codigo_cuenta": "1.1.04",
                    "haber_usd": costo_revertido_total,
                    "descripcion": f"Descarga de costo de cargadores separados de {len(equipos_costo_ajustado)} equipo(s)",
                },
            ],
            creado_por_id=usuario.id if usuario else None,
        )
        asiento_id = asiento.id

    resumen = {
        "ok": True,
        "equipos_destildados": equipos_destildados,
        "equipos_con_costo_revertido": len(equipos_costo_ajustado),
        "cargadores_devueltos_unidades": cargadores_devueltos,
        "costo_revertido_usd": float(costo_revertido_total),
        "deposito_destino": deposito.nombre if deposito else None,
        "asiento_id": asiento_id,
        "detalle_por_sku": list(detalle_por_sku.values()),
    }

    if equipos_destildados > 0 or cargadores_devueltos > 0 or accion_auditoria.endswith("_1412"):
        registrar_auditoria(
            bd,
            usuario=usuario,
            modulo="INVENTARIO_EQUIPOS",
            accion=accion_auditoria,
            entidad_id="GLOBAL",
            detalle_anterior={"operacion": "separar_cargadores_equipos_activos"},
            detalle_nuevo=resumen,
        )

    bd.commit()
    return resumen


def trasladar_cargadores_a_tekio_central_1412(bd: Session) -> dict[str, Any]:
    """
    Traslado idempotente único (14/12/2026) solicitado por Dirección:
    Mueve 2x CARG-TIPO-C y 1x CARG-DELL-PUNTA-GRUESA desde Depósito / Tekio Support (Taller)
    hacia Tekio Central con traslado RECIBIDO (2 pasos completos) y movimientos Kardex exactos.
    """
    from datetime import datetime, timezone
    from sqlalchemy import func
    from app.modelos import RolUsuario
    from app.modelos_logistica import EstadoTraslado, Traslado, TrasladoDetalle

    deposito = _obtener_deposito(bd)
    central = (
        bd.query(Sucursal)
        .filter(func.lower(Sucursal.nombre).like("%central%"))
        .order_by(Sucursal.id.asc())
        .first()
    )
    if deposito is None or central is None:
        return {"ok": False, "error": "No se encontró Depósito o Tekio Central."}

    usr_dir = (
        bd.query(Usuario)
        .filter(Usuario.rol == RolUsuario.DIRECCION.value, Usuario.activo.is_(True))
        .order_by(Usuario.id.asc())
        .first()
    )
    if usr_dir is None:
        usr_dir = bd.query(Usuario).order_by(Usuario.id.asc()).first()

    items_req = [
        ("CARG-TIPO-C", 2),
        ("CARG-DELL-PUNTA-GRUESA", 1),
    ]
    numero_trs = "TRS-20261214-CARG-CENTRAL"
    ya_trs = bd.query(Traslado).filter(Traslado.numero_traslado == numero_trs).first()
    if ya_trs is not None:
        return {"ok": True, "ya_aplicado": True, "numero_traslado": numero_trs}

    ahora = datetime.now(timezone.utc)
    trs = Traslado(
        numero_traslado=numero_trs,
        origen_id=deposito.id,
        destino_id=central.id,
        estado=EstadoTraslado.RECIBIDO.value,
        enviado_por_id=usr_dir.id,
        recibido_por_id=usr_dir.id,
        fecha_envio=ahora,
        fecha_recepcion=ahora,
        nota="Cuadre de cargadores separados de equipos hacia Tekio Central (2 Tipo C + 1 Dell Punta Gruesa)",
        nota_recepcion="Recepción confirmada automáticamente para cuadre de auditoría Tekio Central",
    )
    bd.add(trs)
    bd.flush()

    detalle_res: list[dict[str, Any]] = []
    for sku, cant in items_req:
        art = bd.query(CatalogoArticulo).filter(func.upper(CatalogoArticulo.sku) == sku).first()
        if art is None:
            continue
        bd.add(
            TrasladoDetalle(
                traslado_id=trs.id,
                equipo_id=None,
                articulo_id=art.id,
                cantidad=cant,
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TRASLADO_SALIDA.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=deposito.id,
                cantidad=-cant,
                costo_unitario_usd=Decimal("0.00"),
                documento_ref=numero_trs,
                motivo=f"Traslado cuadre cargadores a {central.nombre}",
                usuario_id=usr_dir.id,
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TRASLADO_ENTRADA.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=central.id,
                cantidad=cant,
                costo_unitario_usd=Decimal("0.00"),
                documento_ref=numero_trs,
                motivo=f"Recepción cuadre cargadores desde {deposito.nombre}",
                usuario_id=usr_dir.id,
            )
        )
        bd.flush()
        stk_central = int(
            bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
            .filter(
                MovimientoInventario.equipo_id.is_(None),
                MovimientoInventario.articulo_id == art.id,
                MovimientoInventario.sucursal_id == central.id,
            )
            .scalar()
            or 0
        )
        stk_dep = int(
            bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
            .filter(
                MovimientoInventario.equipo_id.is_(None),
                MovimientoInventario.articulo_id == art.id,
                MovimientoInventario.sucursal_id == deposito.id,
            )
            .scalar()
            or 0
        )
        detalle_res.append(
            {
                "sku": art.sku,
                "descripcion": art.descripcion,
                "trasladadas": cant,
                "stock_tekio_central": stk_central,
                "stock_deposito": stk_dep,
            }
        )

    resumen = {
        "ok": True,
        "numero_traslado": numero_trs,
        "origen": deposito.nombre,
        "destino": central.nombre,
        "estado": EstadoTraslado.RECIBIDO.value,
        "items": detalle_res,
    }
    registrar_auditoria(
        bd,
        usuario=usr_dir,
        modulo="LOGISTICA_TRASLADOS",
        accion="TRASLADO_CARGADORES_CENTRAL_1412",
        entidad_id=str(trs.id),
        detalle_anterior={"origen": deposito.nombre, "destino": central.nombre},
        detalle_nuevo=resumen,
    )
    bd.commit()
    return resumen


def corregir_auditoria_central_y_revertir_trs_1412(bd: Session) -> dict[str, Any]:
    """
    Corrección idempotente única (14/12/2026) solicitada por Dirección:
    1) Revierte el traslado duplicado `TRS-20261214-CARG-CENTRAL` (-2 CARG-TIPO-C y -1 CARG-DELL-PUNTA-GRUESA
       de Tekio Central de regreso a Depósito) porque el cierre de AUD-INV-2026-S51-02 ya había dejado
       Tekio Central en su conteo físico real (6 Tipo C y 3 Dell Punta Gruesa).
    2) Actualiza en `AUD-INV-2026-S51-02` las filas de `CARG-TIPO-C` y `CARG-DELL-PUNTA-GRUESA`
       para reflejar que ya estaban en tienda (`cantidad_teorica = cantidad_contada`, `diferencia = 0`,
       `estado_verificacion = 'CONFIRMADO'`).
    """
    from sqlalchemy import func
    from app.modelos import RolUsuario
    from app.modelos_logistica import (
        AuditoriaInventario,
        AuditoriaInventarioDetalle,
        EstadoTraslado,
        Traslado,
    )

    deposito = _obtener_deposito(bd)
    central = (
        bd.query(Sucursal)
        .filter(func.lower(Sucursal.nombre).like("%central%"))
        .order_by(Sucursal.id.asc())
        .first()
    )
    usr_dir = (
        bd.query(Usuario)
        .filter(Usuario.rol == RolUsuario.DIRECCION.value, Usuario.activo.is_(True))
        .order_by(Usuario.id.asc())
        .first()
    )
    if usr_dir is None:
        usr_dir = bd.query(Usuario).order_by(Usuario.id.asc()).first()

    # 1. Revertir traslado TRS-20261214-CARG-CENTRAL si está RECIBIDO
    trs = (
        bd.query(Traslado)
        .filter(Traslado.numero_traslado == "TRS-20261214-CARG-CENTRAL")
        .first()
    )
    traslado_revertido = False
    saldos_finales: list[dict[str, Any]] = []
    if trs is not None and trs.estado != EstadoTraslado.ANULADO.value and deposito and central:
        for sku, cant in (("CARG-TIPO-C", 2), ("CARG-DELL-PUNTA-GRUESA", 1)):
            art = bd.query(CatalogoArticulo).filter(func.upper(CatalogoArticulo.sku) == sku).first()
            if art is None:
                continue
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TRASLADO_SALIDA.value,
                    articulo_id=art.id,
                    equipo_id=None,
                    sucursal_id=central.id,
                    cantidad=-cant,
                    costo_unitario_usd=Decimal("0.00"),
                    documento_ref="REV-TRS-20261214-CARG-CENTRAL",
                    motivo="Reversión de traslado excedente tras cierre de AUD-INV-2026-S51-02",
                    usuario_id=usr_dir.id if usr_dir else None,
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TRASLADO_ENTRADA.value,
                    articulo_id=art.id,
                    equipo_id=None,
                    sucursal_id=deposito.id,
                    cantidad=cant,
                    costo_unitario_usd=Decimal("0.00"),
                    documento_ref="REV-TRS-20261214-CARG-CENTRAL",
                    motivo="Reingreso a Depósito por reversión de TRS-20261214-CARG-CENTRAL",
                    usuario_id=usr_dir.id if usr_dir else None,
                )
            )
            bd.flush()
            stk_c = int(
                bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
                .filter(
                    MovimientoInventario.equipo_id.is_(None),
                    MovimientoInventario.articulo_id == art.id,
                    MovimientoInventario.sucursal_id == central.id,
                )
                .scalar()
                or 0
            )
            stk_d = int(
                bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
                .filter(
                    MovimientoInventario.equipo_id.is_(None),
                    MovimientoInventario.articulo_id == art.id,
                    MovimientoInventario.sucursal_id == deposito.id,
                )
                .scalar()
                or 0
            )
            saldos_finales.append(
                {"sku": art.sku, "stock_tekio_central": stk_c, "stock_deposito": stk_d}
            )
        trs.estado = EstadoTraslado.ANULADO.value
        trs.motivo_anulacion = "Revertido: AUD-INV-2026-S51-02 ya reflejaba el conteo físico real (6 Tipo C y 3 Dell Punta Gruesa)."
        traslado_revertido = True

    # 2. Cuadrar AUD-INV-2026-S51-02 (CARG-TIPO-C y CARG-DELL-PUNTA-GRUESA como ya existentes / CONFIRMADO)
    aud = (
        bd.query(AuditoriaInventario)
        .filter(AuditoriaInventario.codigo == "AUD-INV-2026-S51-02")
        .first()
    )
    detalles_corregidos: list[dict[str, Any]] = []
    if aud is not None:
        dets = (
            bd.query(AuditoriaInventarioDetalle)
            .filter(AuditoriaInventarioDetalle.auditoria_id == aud.id)
            .all()
        )
        for d in dets:
            sku_up = (d.sku or "").strip().upper()
            if sku_up in ("CARG-TIPO-C", "CARG-DELL-PUNTA-GRUESA") and d.cantidad_contada is not None:
                teor_ant = int(d.cantidad_teorica or 0)
                cont = int(d.cantidad_contada)
                d.cantidad_teorica = cont
                d.diferencia = 0
                d.estado_verificacion = "CONFIRMADO"
                detalles_corregidos.append(
                    {"sku": sku_up, "teorico_anterior": teor_ant, "nuevo_teorico_y_contado": cont}
                )

    resumen = {
        "ok": True,
        "traslado_revertido": traslado_revertido,
        "saldos_finales": saldos_finales,
        "auditoria_codigo": aud.codigo if aud else None,
        "detalles_corregidos": detalles_corregidos,
    }
    registrar_auditoria(
        bd,
        usuario=usr_dir,
        modulo="LOGISTICA_AUDITORIA",
        accion="CORRECCION_AUD_CENTRAL_1412",
        entidad_id=str(aud.id) if aud else "GLOBAL",
        detalle_anterior={"auditoria": "AUD-INV-2026-S51-02"},
        detalle_nuevo=resumen,
    )
    bd.commit()
    return resumen
