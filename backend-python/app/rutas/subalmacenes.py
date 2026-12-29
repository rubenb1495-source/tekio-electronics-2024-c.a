from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.validacion import ModeloEntradaLimpio as BaseModel
from app.modelos import CatalogoArticulo, RolUsuario, TipoArticulo, Usuario
from app.modelos_logistica import (
    ConfigSubAlmacenes,
    Equipo,
    EstadoEquipo,
    HistorialCostoEquipo,
    SubAlmacenTaller,
    TabuladorComponente,
)
from app.seguridad import requerir_roles
from app.servicios.subalmacenes_service import (
    CLAVE_TOPE_DESPIECE,
    ESTADOS_PERMITIDOS_EXTRACCION,
    calcular_despiece_con_tope,
    costo_actual_equipo,
    ejecutar_semilla_subalmacenes,
    extraer_componente_equipo,
    obtener_deposito_taller,
    obtener_stock_componente,
    obtener_tope_despiece_pct,
    q2,
    resolver_sub_almacen_equipo,
)

enrutador = APIRouter(tags=["Sub-Almacenes de Taller y Despiece"])

ROLES_ADMIN_TABULADOR = (RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
ROLES_TALLER_LOGISTICA = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
)


def _puede_ver_costos(usuario: Usuario) -> bool:
    return usuario.rol in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)


class TabuladorComponenteCrearEntrada(BaseModel):
    sku: str = Field(min_length=2, max_length=60)
    categoria: str = Field(min_length=2, max_length=40)
    nombre: str = Field(min_length=2, max_length=180)
    origen_tipico: str = Field(default="DESPIECE_RECEPCION", max_length=80)
    costo_usd: Decimal = Field(gt=0)


class TabuladorComponenteActualizarEntrada(BaseModel):
    categoria: str | None = Field(default=None, max_length=40)
    nombre: str | None = Field(default=None, max_length=180)
    origen_tipico: str | None = Field(default=None, max_length=80)
    costo_usd: Decimal | None = Field(default=None, gt=0)
    activo: bool | None = None


class TopeDespieceEntrada(BaseModel):
    tope_max_despiece_pct: Decimal = Field(gt=Decimal("0.05"), le=Decimal("0.95"))


class PiezaPreviewEntrada(BaseModel):
    sku: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=50)
    costo_unitario_usd: Decimal | None = Field(default=None, gt=0)


class DespiecePreviewEntrada(BaseModel):
    equipo_id: int | None = None
    costo_inicial_usd: Decimal | None = Field(default=None, gt=0)
    piezas: list[PiezaPreviewEntrada] = Field(min_length=1)


class ExtraerComponenteEntrada(BaseModel):
    sku: str = Field(min_length=2, max_length=60)
    cantidad: int = Field(default=1, ge=1, le=20)
    costo_personalizado_usd: Decimal | None = Field(default=None, gt=0)
    nuevo_estado_equipo: str | None = Field(default=None, max_length=30)
    motivo: str = Field(default="", max_length=400)


def _serializar_equipo_sub(eq: Equipo, ver_costos: bool) -> dict[str, Any]:
    sub = resolver_sub_almacen_equipo(eq)
    costo_eq = float(costo_actual_equipo(eq))
    return {
        "id": eq.id,
        "serial": eq.serial,
        "marca": eq.marca,
        "modelo": eq.modelo,
        "configuracion": eq.configuracion,
        "ram_detectada": eq.ram_detectada,
        "disco_detectado": eq.disco_detectado,
        "incluye_cargador": eq.incluye_cargador,
        "estado": eq.estado,
        "sub_almacen": sub,
        "ubicacion_id": eq.ubicacion_id,
        "ubicacion_nombre": eq.ubicacion.nombre if eq.ubicacion else "",
        "precio_promo_usd": float(eq.precio_promo_usd or 0),
        "costo_final_usd": costo_eq if ver_costos else None,
        "primer_costo_usd": float(eq.primer_costo_usd or 0) if ver_costos else None,
        "puede_extraer": eq.estado in ESTADOS_PERMITIDOS_EXTRACCION,
    }


@enrutador.get("/api/subalmacenes/resumen")
def obtener_resumen_subalmacenes(
    sub_almacen: str | None = Query(default=None),
    q: str | None = Query(default=None),
    usuario: Usuario = Depends(requerir_roles(*ROLES_TALLER_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    ver_costos = _puede_ver_costos(usuario)
    dep = obtener_deposito_taller(bd)

    equipos = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(
            Equipo.estado.notin_([
                EstadoEquipo.VENDIDO.value,
                EstadoEquipo.EN_TRANSITO.value,
                EstadoEquipo.ENTREGADO_COMPENSACION.value,
            ])
        )
        .order_by(Equipo.id.desc())
        .all()
    )

    conteos: dict[str, int] = {
        SubAlmacenTaller.COMPONENTES.value: 0,
        SubAlmacenTaller.PREPARACION.value: 0,
        SubAlmacenTaller.PRODUCTO_TERMINADO.value: 0,
        SubAlmacenTaller.INCIDENCIAS.value: 0,
        SubAlmacenTaller.CEMENTERIO.value: 0,
    }
    valor_sub: dict[str, Decimal] = {k: Decimal("0.00") for k in conteos}
    equipos_filtrados: list[dict[str, Any]] = []
    q_low = (q or "").strip().lower()

    for eq in equipos:
        sub = resolver_sub_almacen_equipo(eq)
        if sub in conteos:
            conteos[sub] += 1
            valor_sub[sub] += costo_actual_equipo(eq)
        if sub_almacen and sub_almacen.upper() != "TODOS" and sub != sub_almacen.upper():
            continue
        if q_low and q_low not in f"{eq.serial} {eq.marca} {eq.modelo} {eq.configuracion}".lower():
            continue
        equipos_filtrados.append(_serializar_equipo_sub(eq, ver_costos))

    # Stock de componentes en Depósito/Taller
    arts_comp = (
        bd.query(CatalogoArticulo)
        .filter(CatalogoArticulo.tipo == TipoArticulo.COMPONENTE.value, CatalogoArticulo.activo.is_(True))
        .order_by(CatalogoArticulo.sku.asc())
        .all()
    )
    tabs_map = {t.sku: t for t in bd.query(TabuladorComponente).all()}
    componentes_stock: list[dict[str, Any]] = []
    total_unids_comp = 0
    valor_comp_total = Decimal("0.00")
    for art in arts_comp:
        stk = obtener_stock_componente(bd, art.id, dep.id)
        if stk <= 0:
            continue
        total_unids_comp += stk
        tab = tabs_map.get(art.sku.upper())
        cu = q2(tab.costo_usd if tab else 0)
        val_t = q2(cu * Decimal(stk))
        valor_comp_total += val_t
        componentes_stock.append(
            {
                "articulo_id": art.id,
                "sku": art.sku,
                "descripcion": art.descripcion,
                "categoria": art.categoria,
                "stock_deposito": stk,
                "costo_tabulador_usd": float(cu) if ver_costos else None,
                "valor_total_usd": float(val_t) if ver_costos else None,
            }
        )

    conteos[SubAlmacenTaller.COMPONENTES.value] = total_unids_comp
    valor_sub[SubAlmacenTaller.COMPONENTES.value] = valor_comp_total

    return {
        "deposito": {"id": dep.id, "nombre": dep.nombre},
        "tope_despiece_pct": float(obtener_tope_despiece_pct(bd)),
        "conteos": conteos,
        "valores_usd": {k: float(q2(v)) for k, v in valor_sub.items()} if ver_costos else None,
        "equipos": equipos_filtrados[:300],
        "componentes": componentes_stock,
    }


@enrutador.get("/api/subalmacenes/equipos/{id_o_serial}/hoja-vida")
def obtener_hoja_vida_equipo(
    id_o_serial: str,
    usuario: Usuario = Depends(requerir_roles(*ROLES_TALLER_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ver_costos = _puede_ver_costos(usuario)
    eq: Equipo | None = None
    if id_o_serial.isdigit():
        eq = bd.query(Equipo).options(joinedload(Equipo.ubicacion)).filter(Equipo.id == int(id_o_serial)).first()
    if eq is None:
        eq = (
            bd.query(Equipo)
            .options(joinedload(Equipo.ubicacion))
            .filter(func.upper(Equipo.serial) == id_o_serial.strip().upper())
            .first()
        )
    if eq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")

    hist = (
        bd.query(HistorialCostoEquipo)
        .options(joinedload(HistorialCostoEquipo.usuario))
        .filter(HistorialCostoEquipo.equipo_id == eq.id)
        .order_by(HistorialCostoEquipo.fecha.desc(), HistorialCostoEquipo.id.desc())
        .all()
    )
    return {
        "equipo": _serializar_equipo_sub(eq, ver_costos),
        "historial": [
            {
                "id": h.id,
                "fecha": h.fecha.isoformat() if h.fecha else None,
                "evento": h.evento,
                "descripcion": h.descripcion,
                "sku_componente": h.sku_componente,
                "cantidad": h.cantidad,
                "monto_delta_usd": float(h.monto_delta_usd) if ver_costos else None,
                "costo_resultante_usd": float(h.costo_resultante_usd) if ver_costos else None,
                "sub_almacen_destino": h.sub_almacen_destino,
                "referencia": h.referencia,
                "usuario": h.usuario.nombre if h.usuario else "Sistema",
            }
            for h in hist
        ],
    }


@enrutador.get("/api/subalmacenes/tabulador-componentes")
def listar_tabulador_componentes(
    solo_activos: bool = Query(default=False),
    usuario: Usuario = Depends(requerir_roles(*ROLES_TALLER_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    bd.commit()
    ver_costos = _puede_ver_costos(usuario)
    q = bd.query(TabuladorComponente).order_by(TabuladorComponente.categoria.asc(), TabuladorComponente.sku.asc())
    if solo_activos:
        q = q.filter(TabuladorComponente.activo.is_(True))
    items = q.all()
    return {
        "tope_max_despiece_pct": float(obtener_tope_despiece_pct(bd)),
        "items": [
            {
                "id": it.id,
                "sku": it.sku,
                "categoria": it.categoria,
                "nombre": it.nombre,
                "origen_tipico": it.origen_tipico,
                "costo_usd": float(it.costo_usd) if ver_costos else None,
                "activo": it.activo,
            }
            for it in items
        ],
    }


@enrutador.post("/api/subalmacenes/tabulador-componentes", status_code=status.HTTP_201_CREATED)
def crear_tabulador_componente(
    datos: TabuladorComponenteCrearEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMIN_TABULADOR)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sku_norm = datos.sku.strip().upper()
    if bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"El SKU '{sku_norm}' ya existe en el tabulador.")
    it = TabuladorComponente(
        sku=sku_norm,
        categoria=datos.categoria.strip().upper(),
        nombre=datos.nombre.strip(),
        origen_tipico=datos.origen_tipico.strip().upper(),
        costo_usd=q2(datos.costo_usd),
        activo=True,
        updated_by=usuario.id,
    )
    bd.add(it)
    bd.commit()
    bd.refresh(it)
    return {
        "id": it.id,
        "sku": it.sku,
        "categoria": it.categoria,
        "nombre": it.nombre,
        "origen_tipico": it.origen_tipico,
        "costo_usd": float(it.costo_usd),
        "activo": it.activo,
    }


@enrutador.put("/api/subalmacenes/tabulador-componentes/{item_id}")
def actualizar_tabulador_componente(
    item_id: int,
    datos: TabuladorComponenteActualizarEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMIN_TABULADOR)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    it = bd.query(TabuladorComponente).filter(TabuladorComponente.id == item_id).first()
    if it is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Componente no encontrado en el tabulador.")
    if datos.categoria is not None:
        it.categoria = datos.categoria.strip().upper()
    if datos.nombre is not None:
        it.nombre = datos.nombre.strip()
    if datos.origen_tipico is not None:
        it.origen_tipico = datos.origen_tipico.strip().upper()
    if datos.costo_usd is not None:
        it.costo_usd = q2(datos.costo_usd)
    if datos.activo is not None:
        it.activo = datos.activo
    it.updated_by = usuario.id
    bd.commit()
    return {
        "id": it.id,
        "sku": it.sku,
        "categoria": it.categoria,
        "nombre": it.nombre,
        "origen_tipico": it.origen_tipico,
        "costo_usd": float(it.costo_usd),
        "activo": it.activo,
    }


@enrutador.put("/api/subalmacenes/config/tope-despiece")
def actualizar_tope_despiece(
    datos: TopeDespieceEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_ADMIN_TABULADOR)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    cfg = bd.query(ConfigSubAlmacenes).filter(ConfigSubAlmacenes.clave == CLAVE_TOPE_DESPIECE).first()
    cfg.valor_decimal = datos.tope_max_despiece_pct
    cfg.updated_by = usuario.id
    bd.commit()
    return {"clave": CLAVE_TOPE_DESPIECE, "tope_max_despiece_pct": float(cfg.valor_decimal)}


@enrutador.post("/api/subalmacenes/despiece-preview")
def preview_despiece(
    datos: DespiecePreviewEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_TALLER_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ver_costos = _puede_ver_costos(usuario)
    costo_base = datos.costo_inicial_usd
    if datos.equipo_id is not None:
        eq = bd.query(Equipo).filter(Equipo.id == datos.equipo_id).first()
        if eq is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")
        costo_base = costo_actual_equipo(eq)
    if costo_base is None or costo_base <= Decimal("0"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Debe indicar un equipo o costo inicial mayor a $0.")

    res = calcular_despiece_con_tope(
        bd,
        costo_base_usd=costo_base,
        piezas=[p.model_dump() for p in datos.piezas],
    )
    if not ver_costos:
        res["costo_equipo_actual_usd"] = None
        res["tope_despiece_usd"] = None
        res["suma_teorica_usd"] = None
        res["total_extraido_usd"] = None
        res["costo_equipo_resultante_usd"] = None
        for p in res["piezas"]:
            p["costo_unitario_tabulador_usd"] = None
            p["subtotal_teorico_usd"] = None
            p["subtotal_efectivo_usd"] = None
            p["costo_unitario_efectivo_usd"] = None
    return res


@enrutador.post("/api/taller/equipos/{equipo_id}/extraer-componente")
def endpoint_extraer_componente_equipo(
    equipo_id: int,
    datos: ExtraerComponenteEntrada,
    usuario: Usuario = Depends(requerir_roles(*ROLES_TALLER_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    res = extraer_componente_equipo(
        bd,
        equipo_id=equipo_id,
        sku=datos.sku,
        cantidad=datos.cantidad,
        costo_personalizado_usd=datos.costo_personalizado_usd,
        nuevo_estado_equipo=datos.nuevo_estado_equipo,
        motivo=datos.motivo,
        usuario=usuario,
    )
    bd.commit()
    return res
