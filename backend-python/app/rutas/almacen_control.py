from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.validacion import ModeloEntradaLimpio as BaseModel
from app.modelos import CatalogoArticulo, RolUsuario, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    EstadoRequisicionComponente,
    EstadoRequisicionItem,
    HistorialCostoEquipo,
    MovimientoInventario,
    RequisicionComponente,
    RequisicionComponenteItem,
    TabuladorComponente,
    TipoMovimientoInventario,
)
from app.seguridad import requerir_roles
from app.servicios.contabilidad_service import asegurar_plan_cuentas, registrar_asiento
from app.servicios.subalmacenes_service import (
    ahora_caracas,
    asegurar_articulo_componente_por_sku,
    costo_actual_equipo,
    ejecutar_semilla_subalmacenes,
    hoy_caracas,
    obtener_deposito_taller,
    obtener_stock_componente,
    q2,
    resolver_sub_almacen_equipo,
)

enrutador = APIRouter(prefix="/api/almacen-control", tags=["Control de Almacén y Requisiciones por Serial"])

ROLES_SOLICITANTES = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
)

ROLES_APROBADORES = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
)


def _puede_ver_costos(usuario: Usuario) -> bool:
    return usuario.rol in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)


class RequisicionItemCrearEntrada(BaseModel):
    equipo_id: int | None = None
    serial: str | None = Field(default=None, max_length=100)
    sku_componente: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=20)


class RequisicionCrearEntrada(BaseModel):
    observaciones: str = Field(default="", max_length=500)
    items: list[RequisicionItemCrearEntrada] = Field(min_length=1)


class RequisicionRechazarEntrada(BaseModel):
    motivo: str = Field(min_length=3, max_length=400)


class DevolverItemEntrada(BaseModel):
    item_id: int
    motivo: str = Field(default="Pieza sobrante sana devuelta al stock", max_length=300)


class RequisicionDevolverItemsEntrada(BaseModel):
    items: list[DevolverItemEntrada] = Field(min_length=1)


def _generar_codigo_req(bd: Session) -> str:
    pref = f"REQ-{hoy_caracas().strftime('%Y%m%d')}-"
    existentes = (
        bd.query(func.count(RequisicionComponente.id))
        .filter(RequisicionComponente.codigo.like(f"{pref}%"))
        .scalar()
        or 0
    )
    seq = int(existentes) + 1
    while True:
        cand = f"{pref}{seq:03d}"
        if not bd.query(RequisicionComponente.id).filter(RequisicionComponente.codigo == cand).first():
            return cand
        seq += 1


def _serializar_requisicion(req: RequisicionComponente, ver_costos: bool) -> dict[str, Any]:
    total = sum(
        (q2(Decimal(str(it.costo_unitario_usd or 0)) * Decimal(int(it.cantidad or 1))) for it in req.items),
        Decimal("0.00"),
    )
    return {
        "id": req.id,
        "codigo": req.codigo,
        "estado": req.estado,
        "tecnico_id": req.tecnico_id,
        "tecnico_nombre": req.tecnico.nombre if req.tecnico else "",
        "responsable_almacen_id": req.responsable_almacen_id,
        "responsable_almacen_nombre": req.responsable_almacen.nombre if req.responsable_almacen else None,
        "observaciones": req.observaciones,
        "motivo_rechazo": req.motivo_rechazo,
        "created_at": req.created_at.isoformat() if req.created_at else None,
        "despachada_en": req.despachada_en.isoformat() if req.despachada_en else None,
        "total_usd": float(total) if ver_costos else None,
        "items": [
            {
                "id": it.id,
                "equipo_id": it.equipo_id,
                "serial": it.serial,
                "modelo": it.equipo.modelo if it.equipo else "",
                "sku_componente": it.sku_componente,
                "cantidad": it.cantidad,
                "costo_unitario_usd": float(it.costo_unitario_usd) if ver_costos else None,
                "subtotal_usd": float(q2(Decimal(str(it.costo_unitario_usd or 0)) * Decimal(int(it.cantidad or 1))))
                if ver_costos
                else None,
                "estado_item": it.estado_item,
                "motivo_resolucion": it.motivo_resolucion,
            }
            for it in req.items
        ],
    }


@enrutador.get("/requisiciones")
def listar_requisiciones(
    estado: str | None = Query(default=None),
    serial: str | None = Query(default=None),
    usuario: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    ver_costos = _puede_ver_costos(usuario)
    q = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .order_by(RequisicionComponente.id.desc())
    )
    if estado and estado.upper() != "TODOS":
        q = q.filter(RequisicionComponente.estado == estado.upper())
    reqs = q.limit(200).all()
    serial_low = (serial or "").strip().lower()
    salida: list[dict[str, Any]] = []
    for r in reqs:
        if serial_low and not any(serial_low in (it.serial or "").lower() for it in r.items):
            continue
        salida.append(_serializar_requisicion(r, ver_costos))
    return salida


@enrutador.post("/requisiciones", status_code=status.HTTP_201_CREATED)
def crear_requisicion(
    datos: RequisicionCrearEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_SOLICITANTES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    req = RequisicionComponente(
        codigo=_generar_codigo_req(bd),
        tecnico_id=usuario.id,
        estado=EstadoRequisicionComponente.PENDIENTE_APROBACION.value,
        observaciones=datos.observaciones.strip(),
        created_at=ahora_caracas(),
    )
    bd.add(req)
    bd.flush()

    for it_in in datos.items:
        eq: Equipo | None = None
        if it_in.equipo_id is not None:
            eq = bd.query(Equipo).filter(Equipo.id == it_in.equipo_id).first()
        elif it_in.serial:
            eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == it_in.serial.strip().upper()).first()
        if eq is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Equipo/serial no encontrado ({it_in.serial or it_in.equipo_id}).",
            )
        if eq.estado == EstadoEquipo.VENDIDO.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El equipo {eq.serial} ya está VENDIDO.",
            )
        sku_norm = it_in.sku_componente.strip().upper()
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first()
        cu = q2(tab.costo_usd if tab else 0)
        bd.add(
            RequisicionComponenteItem(
                requisicion_id=req.id,
                equipo_id=eq.id,
                serial=eq.serial,
                sku_componente=sku_norm,
                cantidad=it_in.cantidad,
                costo_unitario_usd=cu,
                estado_item=EstadoRequisicionItem.SOLICITADO.value,
            )
        )

    bd.commit()
    req_full = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req.id)
        .first()
    )
    return _serializar_requisicion(req_full, _puede_ver_costos(usuario))


@enrutador.post("/requisiciones/{req_id}/aprobar")
def aprobar_requisicion(
    req_id: int,
    usuario: Usuario = Depends(requerir_roles(*ROLES_APROBADORES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Despacha desde stock de componentes, suma costo al equipo y genera asiento Debe 1.1.04 / Haber 1.1.05."""
    ejecutar_semilla_subalmacenes(bd)
    asegurar_plan_cuentas(bd)
    req = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requisición no encontrada.")
    if req.estado != EstadoRequisicionComponente.PENDIENTE_APROBACION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La requisición {req.codigo} ya se encuentra en estado {req.estado}.",
        )

    dep = obtener_deposito_taller(bd)
    total_despacho = Decimal("0.00")

    for it in req.items:
        sku_norm = it.sku_componente.strip().upper()
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first()
        art = asegurar_articulo_componente_por_sku(bd, sku_norm, tab)
        stk = obtener_stock_componente(bd, art.id, dep.id)
        if stk < it.cantidad:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente de '{sku_norm}' en {dep.nombre} (disponible: {stk}, solicitado: {it.cantidad}).",
            )
        cu = q2(it.costo_unitario_usd if q2(it.costo_unitario_usd) > 0 else (tab.costo_usd if tab else 0))
        it.costo_unitario_usd = cu
        subtotal = q2(cu * Decimal(it.cantidad))
        total_despacho += subtotal

        # Descontar stock de componentes
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=dep.id,
                cantidad=it.cantidad,
                costo_unitario_usd=cu,
                documento_ref=req.codigo,
                motivo=f"Despacho requisición {req.codigo} para serial {it.serial}",
                usuario_id=usuario.id,
            )
        )

        # Sumar costo al equipo
        eq = it.equipo
        costo_ant = costo_actual_equipo(eq)
        costo_nuevo = q2(costo_ant + subtotal)
        eq.costo_taller_usd = q2(Decimal(str(eq.costo_taller_usd or 0)) + subtotal)
        eq.costo_final_usd = costo_nuevo
        if q2(eq.primer_costo_usd) <= Decimal("0.00"):
            eq.primer_costo_usd = costo_ant

        it.estado_item = EstadoRequisicionItem.INSTALADO.value
        bd.add(
            HistorialCostoEquipo(
                equipo_id=eq.id,
                fecha=ahora_caracas(),
                evento="REQUISICION_DESPACHADA",
                descripcion=f"Despacho {it.cantidad}x {sku_norm} ({req.codigo})",
                sku_componente=sku_norm,
                cantidad=it.cantidad,
                monto_delta_usd=subtotal,
                costo_resultante_usd=costo_nuevo,
                sub_almacen_destino=resolver_sub_almacen_equipo(eq),
                referencia=req.codigo,
                usuario_id=usuario.id,
            )
        )

    req.estado = EstadoRequisicionComponente.APROBADA_DESPACHADA.value
    req.responsable_almacen_id = usuario.id
    req.despachada_en = ahora_caracas()

    if total_despacho > Decimal("0.00"):
        registrar_asiento(
            bd,
            fecha=hoy_caracas(),
            referencia=req.codigo,
            modulo_origen="TALLER_REQUISICION",
            entidad_id=req.id,
            descripcion=f"Despacho requisición de componentes {req.codigo}",
            lineas=[
                {
                    "codigo_cuenta": "1.1.04",
                    "debe_usd": total_despacho,
                    "descripcion": f"Instalación componentes en equipos ({req.codigo})",
                },
                {
                    "codigo_cuenta": "1.1.05",
                    "haber_usd": total_despacho,
                    "descripcion": f"Salida stock componentes ({req.codigo})",
                },
            ],
            creado_por_id=usuario.id,
        )

    bd.add(
        AuditoriaSistema(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            usuario_rol=usuario.rol,
            modulo="ALMACEN_CONTROL",
            accion="APROBAR_REQUISICION_COMPONENTES",
            entidad_id=req.codigo,
            detalle_anterior_json=json.dumps({"estado": "PENDIENTE_APROBACION"}, ensure_ascii=False),
            detalle_nuevo_json=json.dumps(
                {"severidad": "ALTA", "estado": req.estado, "total_usd": float(total_despacho)},
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    bd.refresh(req)
    return _serializar_requisicion(req, _puede_ver_costos(usuario))


@enrutador.post("/requisiciones/{req_id}/rechazar")
def rechazar_requisicion(
    req_id: int,
    datos: RequisicionRechazarEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_APROBADORES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    req = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requisición no encontrada.")
    if req.estado != EstadoRequisicionComponente.PENDIENTE_APROBACION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Solo se pueden rechazar requisiciones pendientes (estado actual: {req.estado}).",
        )
    req.estado = EstadoRequisicionComponente.RECHAZADA.value
    req.responsable_almacen_id = usuario.id
    req.motivo_rechazo = datos.motivo.strip()
    bd.commit()
    return _serializar_requisicion(req, _puede_ver_costos(usuario))


@enrutador.post("/requisiciones/{req_id}/devolver-items")
def devolver_items_requisicion(
    req_id: int,
    datos: RequisicionDevolverItemsEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_APROBADORES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve piezas sobrantes sanas al stock, revierte costo en equipo y genera asiento inverso Debe 1.1.05 / Haber 1.1.04."""
    asegurar_plan_cuentas(bd)
    req = (
        bd.query(RequisicionComponente)
        .options(
            joinedload(RequisicionComponente.tecnico),
            joinedload(RequisicionComponente.responsable_almacen),
            joinedload(RequisicionComponente.items).joinedload(RequisicionComponenteItem.equipo),
        )
        .filter(RequisicionComponente.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requisición no encontrada.")
    if req.estado not in (
        EstadoRequisicionComponente.APROBADA_DESPACHADA.value,
        EstadoRequisicionComponente.CERRADA.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Solo se pueden devolver piezas de requisiciones aprobadas/despachadas.",
        )

    dep = obtener_deposito_taller(bd)
    items_map = {it.id: it for it in req.items}
    total_devuelto = Decimal("0.00")

    for dev in datos.items:
        it = items_map.get(dev.item_id)
        if it is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Ítem #{dev.item_id} no pertenece a {req.codigo}.")
        if it.estado_item != EstadoRequisicionItem.INSTALADO.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El ítem {it.sku_componente} ({it.serial}) ya fue procesado (estado: {it.estado_item}).",
            )
        sku_norm = it.sku_componente.strip().upper()
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first()
        art = asegurar_articulo_componente_por_sku(bd, sku_norm, tab)
        cu = q2(it.costo_unitario_usd)
        subtotal = q2(cu * Decimal(it.cantidad))
        total_devuelto += subtotal

        # Reingresar pieza sana al stock
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=dep.id,
                cantidad=it.cantidad,
                costo_unitario_usd=cu,
                documento_ref=f"{req.codigo}-DEV",
                motivo=f"Devolución sana desde serial {it.serial} ({req.codigo}) · {dev.motivo.strip()}".strip(" ·"),
                usuario_id=usuario.id,
            )
        )

        # Revertir costo en el equipo
        eq = it.equipo
        costo_ant = costo_actual_equipo(eq)
        costo_nuevo = max(Decimal("0.00"), q2(costo_ant - subtotal))
        eq.costo_taller_usd = max(Decimal("0.00"), q2(Decimal(str(eq.costo_taller_usd or 0)) - subtotal))
        eq.costo_final_usd = costo_nuevo

        it.estado_item = EstadoRequisicionItem.DEVUELTO_SANO.value
        it.motivo_resolucion = dev.motivo.strip()
        it.devolucion_confirmada_por_id = usuario.id
        it.devolucion_confirmada_en = ahora_caracas()

        bd.add(
            HistorialCostoEquipo(
                equipo_id=eq.id,
                fecha=ahora_caracas(),
                evento="DEVOLUCION_COMPONENTE_SANO",
                descripcion=f"Devolución {it.cantidad}x {sku_norm} a stock ({req.codigo}). {dev.motivo.strip()}".strip(),
                sku_componente=sku_norm,
                cantidad=it.cantidad,
                monto_delta_usd=-subtotal,
                costo_resultante_usd=costo_nuevo,
                sub_almacen_destino=resolver_sub_almacen_equipo(eq),
                referencia=f"{req.codigo}-DEV",
                usuario_id=usuario.id,
            )
        )

    if total_devuelto > Decimal("0.00"):
        registrar_asiento(
            bd,
            fecha=hoy_caracas(),
            referencia=f"{req.codigo}-DEV",
            modulo_origen="TALLER_DEVOLUCION_COMPONENTE",
            entidad_id=req.id,
            descripcion=f"Devolución de componentes sanos a stock ({req.codigo})",
            lineas=[
                {
                    "codigo_cuenta": "1.1.05",
                    "debe_usd": total_devuelto,
                    "descripcion": f"Reingreso componentes sanos ({req.codigo})",
                },
                {
                    "codigo_cuenta": "1.1.04",
                    "haber_usd": total_devuelto,
                    "descripcion": f"Reversión costo en equipos ({req.codigo})",
                },
            ],
            creado_por_id=usuario.id,
        )

    bd.add(
        AuditoriaSistema(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            usuario_rol=usuario.rol,
            modulo="ALMACEN_CONTROL",
            accion="DEVOLVER_ITEMS_REQUISICION",
            entidad_id=req.codigo,
            detalle_anterior_json=json.dumps({"requisicion": req.codigo}, ensure_ascii=False),
            detalle_nuevo_json=json.dumps(
                {"severidad": "ALTA", "total_devuelto_usd": float(total_devuelto)},
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    return _serializar_requisicion(req, _puede_ver_costos(usuario))
