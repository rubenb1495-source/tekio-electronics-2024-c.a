from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas import normalizar_sku
from app.esquemas_logistica import (
    AjusteCrearEntrada,
    AjusteRevisarEntrada,
    CompraCrearEntrada,
    CompraTrackingCrearEntrada,
    CompraTrackingEstadoEntrada,
    EquipoEstadoIndividualEntrada,
    EquipoEstadoMasivoEntrada,
    FilaValidacionArchivo,
    GuiaCrearEntrada,
    GuiaRecibirEntrada,
    TerceroCrearEntrada,
    TerceroSalida,
    TrasladoAnularEntrada,
    TrasladoConfirmarEntrada,
    TrasladoCrearEntrada,
    ValidacionArchivoSalida,
    normalizar_serial,
)
from app.modelos import CatalogoArticulo, EstadoSucursal, RolUsuario, Sucursal, Usuario
from app.modelos_logistica import (
    AjusteInventario,
    Compra,
    CompraComponente,
    CompraTracking,
    Equipo,
    EstadoAjusteInventario,
    EstadoCompra,
    EstadoEquipo,
    EstadoGuia,
    EstadoTraslado,
    GuiaImportacion,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoAjusteInventario,
    TipoMovimientoInventario,
    Traslado,
    TrasladoDetalle,
)
from app.core.permisos import (
    Permiso,
    require_permiso,
    sanear_respuesta_costos,
    tiene_permiso,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual, puede_ver_costos, requerir_roles
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import registrar_asiento
from app.servicios.logistica_masiva import (
    confirmar_importacion_atomica,
    generar_plantilla_xlsx,
    previsualizar_importacion,
)

enrutador_inventario = APIRouter(prefix="/api/inventario", tags=["Inventario y Estados"])


enrutador = APIRouter(prefix="/api/logistica", tags=["Logística e Inventario"])

ROLES_LOGISTICA: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
)

ROLES_SOLICITAR_AJUSTE: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.LIDER.value,
    RolUsuario.TECNICO.value,
)


def redondear_usd(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def generar_correlativo(bd: Session, modelo: type, columna: Any, prefijo: str) -> str:
    hoy_str = obtener_fecha_hoy().strftime("%Y%m%d")
    base = f"{prefijo}-{hoy_str}-"
    cantidad = bd.query(func.count(modelo.id)).filter(columna.like(f"{base}%")).scalar() or 0
    secuencia = int(cantidad) + 1
    while True:
        candidato = f"{base}{secuencia:04d}"
        existe = bd.query(modelo.id).filter(columna == candidato).first()
        if not existe:
            return candidato
        secuencia += 1


def obtener_bodega(bd: Session) -> Sucursal:
    bodega = bd.query(Sucursal).filter(Sucursal.nombre == "Bodega").first()
    if bodega is None:
        bodega = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    if bodega is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No existe una sucursal Bodega activa en el sistema.",
        )
    return bodega


def calcular_stock_componente(bd: Session, articulo_id: int, sucursal_id: int) -> int:
    total = (
        bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(
            MovimientoInventario.articulo_id == articulo_id,
            MovimientoInventario.sucursal_id == sucursal_id,
            MovimientoInventario.equipo_id.is_(None),
        )
        .scalar()
    )
    return int(total or 0)


def serializar_equipo(equipo: Equipo, incluir_costos: bool) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "id": equipo.id,
        "serial": equipo.serial,
        "articulo_id": equipo.articulo_id,
        "sku": equipo.articulo.sku if equipo.articulo else None,
        "compra_id": equipo.compra_id,
        "numero_compra": equipo.compra.numero_compra if equipo.compra else None,
        "guia_id": equipo.guia_id,
        "numero_guia": equipo.guia.numero_guia if equipo.guia else None,
        "modelo": equipo.modelo,
        "marca": getattr(equipo, "marca", "") or "",
        "procesador": getattr(equipo, "procesador", "") or "",
        "ram_detectada": getattr(equipo, "ram_detectada", "") or "",
        "disco_detectado": getattr(equipo, "disco_detectado", "") or "",
        "incluye_cargador": bool(getattr(equipo, "incluye_cargador", True)),
        "serial_provisional": bool(getattr(equipo, "serial_provisional", False)),
        "especificaciones_verificadas": bool(getattr(equipo, "especificaciones_verificadas", False)),
        "version_etiqueta": int(getattr(equipo, "version_etiqueta", 1) or 1),
        "etiqueta_impresa_en": (
            equipo.etiqueta_impresa_en.isoformat()
            if getattr(equipo, "etiqueta_impresa_en", None)
            else None
        ),
        "configuracion": equipo.configuracion,
        "categoria": equipo.categoria,
        "ubicacion_id": equipo.ubicacion_id,
        "ubicacion": equipo.ubicacion.nombre if equipo.ubicacion else None,
        "estado": equipo.estado,
        "proceso_inicial": getattr(equipo, "proceso_inicial", "") or "",
        "precio_promo_usd": redondear_usd(equipo.precio_promo_usd),
        "precio_tabulador_usd": (
            redondear_usd(equipo.precio_tabulador_usd)
            if getattr(equipo, "precio_tabulador_usd", None) is not None
            else None
        ),
        "precio_personalizado": bool(getattr(equipo, "precio_personalizado", False)),
        "motivo_precio_personalizado": getattr(equipo, "motivo_precio_personalizado", None),
        "marca_cpu": getattr(equipo, "marca_cpu", None),
        "familia_cpu": getattr(equipo, "familia_cpu", None),
        "generacion_cpu": getattr(equipo, "generacion_cpu", None),
        "es_serie_h": bool(getattr(equipo, "es_serie_h", False)),
        "ram_gb": getattr(equipo, "ram_gb", None),
        "tipo_ram": getattr(equipo, "tipo_ram", "DDR4") or "DDR4",
        "ssd_gb": getattr(equipo, "ssd_gb", None),
        "pantalla_pulgadas": getattr(equipo, "pantalla_pulgadas", '14"') or '14"',
        "es_tactil": bool(getattr(equipo, "es_tactil", False)),
        "tiene_grafica_dedicada": bool(getattr(equipo, "tiene_grafica_dedicada", False)),
        "es_consignacion": bool(getattr(equipo, "es_consignacion", False)),
        "recibido_por": equipo.recibido_por.nombre if equipo.recibido_por else None,
        "verificado_por": equipo.verificado_por.nombre if equipo.verificado_por else None,
        "fecha_recepcion": equipo.fecha_recepcion.isoformat() if equipo.fecha_recepcion else None,
        "nota": equipo.nota,
    }
    if incluir_costos:
        from app.servicios.tabulador_precios import (
            calcular_costo_total_equipo,
            evaluar_alerta_margen,
        )

        costo_total = equipo.costo_compra_usd + equipo.costo_flete_usd + equipo.costo_taller_usd
        primer_costo = (
            equipo.primer_costo_usd
            if (getattr(equipo, "primer_costo_usd", None) or Decimal("0")) > Decimal("0")
            else (equipo.costo_compra_usd + equipo.costo_flete_usd)
        )
        costo_final = (
            equipo.costo_final_usd
            if (getattr(equipo, "costo_final_usd", None) or Decimal("0")) > Decimal("0")
            else costo_total
        )
        datos["costo_compra_usd"] = redondear_usd(equipo.costo_compra_usd)
        datos["costo_flete_usd"] = redondear_usd(equipo.costo_flete_usd)
        datos["costo_taller_usd"] = redondear_usd(equipo.costo_taller_usd)
        datos["primer_costo_usd"] = redondear_usd(primer_costo)
        datos["comision_preparacion_usd"] = redondear_usd(
            getattr(equipo, "comision_preparacion_usd", Decimal("0")) or Decimal("0")
        )
        datos["costo_final_usd"] = redondear_usd(costo_final)
        datos["costo_total_usd"] = redondear_usd(costo_total)
        costo_eval = calcular_costo_total_equipo(equipo)
        tipo_alerta, alerta_activa, margen_pct = evaluar_alerta_margen(
            equipo.precio_promo_usd,
            costo_eval,
        )
        datos["alerta_margen_bajo"] = bool(
            getattr(equipo, "alerta_margen_bajo", False) or alerta_activa
        )
        datos["tipo_alerta_margen"] = tipo_alerta
        datos["margen_bruto_pct"] = margen_pct
        datos["proveedor_consignacion_id"] = equipo.proveedor_consignacion_id
        datos["proveedor_consignacion"] = (
            equipo.proveedor_consignacion.nombre if equipo.proveedor_consignacion else None
        )
    return datos


# ---------------- Terceros y Verificadores ----------------

@enrutador.get("/terceros", response_model=list[TerceroSalida])
def listar_terceros(
    tipo: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[TerceroSalida]:
    puede_proveedores = tiene_permiso(usuario_actual.rol, Permiso.GESTIONAR_PROVEEDORES)
    if tipo == "PROVEEDOR" and not puede_proveedores:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permisos para consultar proveedores.",
        )
    consulta = bd.query(Tercero).filter(Tercero.activo.is_(True))
    if tipo:
        consulta = consulta.filter(Tercero.tipo == tipo)
    elif not puede_proveedores:
        consulta = consulta.filter(Tercero.tipo != "PROVEEDOR")
    filas = consulta.order_by(Tercero.nombre.asc()).all()
    return [TerceroSalida.model_validate(f) for f in filas]


@enrutador.post("/terceros", response_model=TerceroSalida, status_code=status.HTTP_201_CREATED)
def crear_tercero(
    datos: TerceroCrearEntrada,
    _usuario: Usuario = Depends(require_permiso(Permiso.GESTIONAR_PROVEEDORES)),
    bd: Session = Depends(obtener_bd),
) -> TerceroSalida:
    nuevo = Tercero(
        nombre=datos.nombre.strip(),
        tipo=datos.tipo.value,
        rif_cedula=datos.rif_cedula.strip().upper(),
        telefono=datos.telefono.strip(),
        activo=True,
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)
    return TerceroSalida.model_validate(nuevo)


@enrutador.get("/verificadores")
def listar_verificadores(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    usuarios = (
        bd.query(Usuario)
        .filter(Usuario.activo.is_(True), Usuario.id != usuario_actual.id)
        .order_by(Usuario.nombre.asc())
        .all()
    )
    return [{"id": u.id, "nombre": u.nombre, "rol": u.rol} for u in usuarios]


# ---------------- Compras y Validación Excel/CSV ----------------

@enrutador.get("/compras")
def listar_compras(
    origen: OrigenCompra | None = Query(default=None),
    estado: EstadoCompra | None = Query(default=None),
    pagina: int = Query(default=1, ge=1),
    por_pagina: int = Query(default=50, ge=1, le=500),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    consulta = bd.query(Compra).options(
        joinedload(Compra.proveedor),
        joinedload(Compra.creado_por),
        joinedload(Compra.equipos),
        joinedload(Compra.componentes),
    )
    if origen is not None:
        consulta = consulta.filter(Compra.origen == origen.value)
    if estado is not None:
        consulta = consulta.filter(Compra.estado == estado.value)

    total = consulta.count()
    filas = (
        consulta.order_by(Compra.fecha.desc(), Compra.id.desc())
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
        .all()
    )

    elementos = []
    for c in filas:
        item: dict[str, Any] = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "origen": c.origen,
            "proveedor_id": c.proveedor_id,
            "proveedor": c.proveedor.nombre if c.proveedor else "Sin proveedor",
            "fecha": c.fecha.isoformat(),
            "factura_orden": c.factura_orden,
            "llega_preparada": c.llega_preparada,
            "estado": c.estado,
            "nota": c.nota,
            "creado_por": c.creado_por.nombre if c.creado_por else None,
            "total_equipos": len(c.equipos),
            "total_componentes": sum(comp.cantidad for comp in c.componentes),
        }
        if incluir_costos:
            item["monto_mercancia_usd"] = redondear_usd(c.monto_mercancia_usd)
            item["envio_usd"] = redondear_usd(c.envio_usd)
            item["aduana_usd"] = redondear_usd(c.aduana_usd)
            item["gastos_envio_venezuela_usd"] = redondear_usd(c.gastos_envio_venezuela_usd)
            item["otros_gastos_usd"] = redondear_usd(c.otros_gastos_usd)
            item["subtotal_miami_usd"] = redondear_usd(c.subtotal_miami_usd)
            item["saldo_pendiente_usd"] = redondear_usd(c.saldo_pendiente_usd)
        elementos.append(item)

    return {
        "elementos": elementos,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
    }


@enrutador.post("/compras", status_code=status.HTTP_201_CREATED)
def crear_compra(
    datos: CompraCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if datos.proveedor_id is not None:
        prov = bd.query(Tercero).filter(Tercero.id == datos.proveedor_id).first()
        if prov is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El proveedor seleccionado no existe.",
            )

    # Validar seriales duplicados en el mismo envío y en la base de datos
    vistos: set[str] = set()
    for eq in datos.equipos:
        if eq.serial in vistos:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El serial '{eq.serial}' está repetido dentro de la misma compra.",
            )
        vistos.add(eq.serial)
        existe = bd.query(Equipo.id).filter(Equipo.serial == eq.serial).first()
        if existe is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El serial '{eq.serial}' ya existe en el inventario. No se permiten duplicados.",
            )

        if datos.origen == OrigenCompra.INVENTARIO_EXISTENTE:
            if eq.costo_compra_usd is None or eq.ubicacion_id is None or eq.estado is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Para INVENTARIO_EXISTENTE, el serial '{eq.serial}' requiere "
                        "costo_compra_usd, ubicacion_id y estado obligatorios."
                    ),
                )

    componentes_resueltos: list[tuple[Any, CatalogoArticulo]] = []
    for comp in datos.componentes:
        art: CatalogoArticulo | None = None
        if comp.articulo_id is not None:
            art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == comp.articulo_id).first()
            if art is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"El artículo ID {comp.articulo_id} no existe en el catálogo.",
                )
        else:
            desc_c = (comp.descripcion or "").strip()
            sku_c = (comp.sku or "").strip().upper()
            if not desc_c and not sku_c:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cada componente debe seleccionar un artículo del catálogo o indicar una descripción.",
                )
            if sku_c:
                art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku_c).first()
            if art is None and desc_c:
                art = (
                    bd.query(CatalogoArticulo)
                    .filter(CatalogoArticulo.descripcion.ilike(desc_c))
                    .first()
                )
            if art is None:
                tipo_art = (comp.tipo or "COMPONENTE").strip().upper()
                if tipo_art not in ("COMPONENTE", "ACCESORIO"):
                    tipo_art = "COMPONENTE"
                if not sku_c:
                    pref = "ACC" if tipo_art == "ACCESORIO" else "COMP"
                    base_cnt = bd.query(CatalogoArticulo.id).count() + 1
                    sku_c = f"{pref}-{base_cnt:04d}"
                    while bd.query(CatalogoArticulo.id).filter(CatalogoArticulo.sku == sku_c).first() is not None:
                        base_cnt += 1
                        sku_c = f"{pref}-{base_cnt:04d}"
                art = CatalogoArticulo(
                    sku=sku_c,
                    descripcion=desc_c or sku_c,
                    tipo=tipo_art,
                    categoria=(comp.categoria or "Componentes").strip() or "Componentes",
                    stock_minimo=2,
                    activo=True,
                )
                bd.add(art)
                bd.flush()

        if datos.origen == OrigenCompra.INVENTARIO_EXISTENTE:
            if comp.costo_unitario_usd is None or comp.ubicacion_id is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Para INVENTARIO_EXISTENTE, el componente '{art.sku}' requiere "
                        "costo_unitario_usd y ubicacion_id obligatorios."
                    ),
                )
        componentes_resueltos.append((comp, art))

    bodega = obtener_bodega(bd)
    tipo_efectivo = (
        datos.tipo_compra.strip().upper()
        if datos.tipo_compra and datos.tipo_compra.strip()
        else (
            "INTERNACIONAL"
            if datos.origen in (OrigenCompra.INTERNACIONAL, OrigenCompra.IMPORTACION)
            else "CONSIGNACION"
            if (datos.origen == OrigenCompra.CONSIGNACION or datos.es_consignacion)
            else "NACIONAL"
        )
    )
    if datos.recibida is False:
        es_lote_en_transito = True
    elif datos.recibida is True:
        es_lote_en_transito = False
    else:
        es_lote_en_transito = (
            datos.origen == OrigenCompra.IMPORTACION
            or (tipo_efectivo == "INTERNACIONAL" and len(datos.equipos) == 0 and len(datos.componentes) == 0)
        )
    es_inmediata = not es_lote_en_transito
    estado_compra = "EN_TRANSITO" if es_lote_en_transito else EstadoCompra.RECIBIDA.value
    es_consignacion = (
        datos.es_consignacion
        or datos.origen == OrigenCompra.CONSIGNACION
        or tipo_efectivo == "CONSIGNACION"
    )
    subtotal_miami = (
        datos.monto_mercancia_usd + datos.taxes_usd + datos.envio_miami_usd
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # Prorrateo automático de flete + aduana + otros gastos en compras INTERNACIONAL
    gastos_prorrateo = (
        datos.taxes_usd
        + datos.envio_miami_usd
        + datos.gastos_envio_venezuela_usd
        + datos.envio_usd
        + datos.aduana_usd
        + datos.otros_gastos_usd
        if tipo_efectivo == "INTERNACIONAL"
        else Decimal("0")
    )
    total_unidades_compra = len(datos.equipos) + sum(c.cantidad for c in datos.componentes)
    total_base_compra = sum(
        (eq.costo_compra_usd or Decimal("0") for eq in datos.equipos), Decimal("0")
    ) + sum(
        ((c.costo_unitario_usd or Decimal("0")) * c.cantidad for c in datos.componentes),
        Decimal("0"),
    )

    numero_compra = generar_correlativo(bd, Compra, Compra.numero_compra, "CMP")
    compra = Compra(
        numero_compra=numero_compra,
        origen=datos.origen.value,
        tipo_compra=tipo_efectivo,
        moneda=(datos.moneda or "USD").strip().upper() or "USD",
        proveedor_id=datos.proveedor_id,
        fecha=datos.fecha,
        fecha_vencimiento=datos.fecha_vencimiento,
        saldo_pendiente_usd=datos.saldo_pendiente_usd,
        factura_orden=datos.factura_orden.strip(),
        numero_guia=datos.numero_guia.strip(),
        monto_mercancia_usd=datos.monto_mercancia_usd,
        taxes_usd=datos.taxes_usd,
        envio_miami_usd=datos.envio_miami_usd,
        subtotal_miami_usd=subtotal_miami,
        gastos_envio_venezuela_usd=datos.gastos_envio_venezuela_usd,
        envio_usd=datos.envio_usd,
        aduana_usd=datos.aduana_usd,
        otros_gastos_usd=datos.otros_gastos_usd,
        cantidad_esperada=datos.cantidad_esperada or total_unidades_compra,
        descripcion_lote=datos.descripcion_lote.strip(),
        llega_preparada=datos.llega_preparada,
        estado=estado_compra,
        nota=datos.nota.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(compra)
    bd.flush()

    equipos_creados: list[Equipo] = []
    for eq in datos.equipos:
        ubicacion_id = eq.ubicacion_id or bodega.id
        if es_lote_en_transito:
            estado_eq = EstadoEquipo.EN_TRANSITO.value
        elif datos.origen == OrigenCompra.INVENTARIO_EXISTENTE and eq.estado is not None:
            estado_eq = eq.estado.value
        else:
            estado_eq = (
                EstadoEquipo.LISTO.value if datos.llega_preparada else EstadoEquipo.POR_PREPARAR.value
            )

        costo_eq = Decimal("0") if es_consignacion else (eq.costo_compra_usd or Decimal("0"))
        if gastos_prorrateo > Decimal("0") and not es_consignacion:
            if total_base_compra > Decimal("0"):
                flete_eq = (gastos_prorrateo * costo_eq / total_base_compra).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            elif total_unidades_compra > 0:
                flete_eq = (gastos_prorrateo / Decimal(total_unidades_compra)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            else:
                flete_eq = Decimal("0")
        else:
            flete_eq = Decimal("0")

        nuevo_eq = Equipo(
            serial=eq.serial,
            articulo_id=eq.articulo_id,
            compra_id=compra.id,
            modelo=eq.modelo.strip(),
            configuracion=eq.configuracion.strip(),
            categoria=eq.categoria.strip() or "Laptop",
            ubicacion_id=ubicacion_id,
            estado=estado_eq,
            costo_compra_usd=costo_eq,
            costo_flete_usd=flete_eq,
            costo_taller_usd=Decimal("0"),
            precio_promo_usd=eq.precio_promo_usd,
            es_consignacion=es_consignacion,
            proveedor_consignacion_id=datos.proveedor_id if es_consignacion else None,
            recibido_por_id=usuario_actual.id if es_inmediata else None,
            fecha_recepcion=datos.fecha if es_inmediata else None,
            nota=eq.nota.strip(),
        )
        bd.add(nuevo_eq)
        bd.flush()
        equipos_creados.append(nuevo_eq)

        if es_inmediata:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    articulo_id=nuevo_eq.articulo_id,
                    equipo_id=nuevo_eq.id,
                    sucursal_id=ubicacion_id,
                    cantidad=1,
                    costo_unitario_usd=Decimal("0") if es_consignacion else (costo_eq + flete_eq),
                    documento_ref=numero_compra,
                    motivo=f"Ingreso por {datos.origen.value}",
                    usuario_id=usuario_actual.id,
                )
            )

    from app.modelos import CatalogoPrecio

    costo_comp_total = Decimal("0.00")
    for comp, art in componentes_resueltos:
        ubicacion_id = comp.ubicacion_id or bodega.id
        costo_unit = Decimal("0") if es_consignacion else (comp.costo_unitario_usd or Decimal("0"))
        if gastos_prorrateo > Decimal("0") and not es_consignacion:
            if total_base_compra > Decimal("0"):
                flete_comp = (gastos_prorrateo * costo_unit / total_base_compra).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            elif total_unidades_compra > 0:
                flete_comp = (gastos_prorrateo / Decimal(total_unidades_compra)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            else:
                flete_comp = Decimal("0")
        else:
            flete_comp = Decimal("0")

        costo_unit_total = (costo_unit + flete_comp).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not es_consignacion:
            costo_comp_total += (costo_unit_total * Decimal(comp.cantidad)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        bd.add(
            CompraComponente(
                compra_id=compra.id,
                articulo_id=art.id,
                cantidad=comp.cantidad,
                cantidad_recibida=comp.cantidad if es_inmediata else 0,
                costo_unitario_usd=costo_unit,
                costo_flete_unitario_usd=flete_comp,
            )
        )
        if comp.precio_promo_usd is not None and comp.precio_promo_usd > Decimal("0"):
            bd.add(
                CatalogoPrecio(
                    articulo_id=art.id,
                    precio_promo_usd=comp.precio_promo_usd,
                    costo_referencia_usd=costo_unit_total if costo_unit_total > 0 else None,
                    fecha_vigencia=datos.fecha,
                    creado_por_id=usuario_actual.id,
                )
            )
        if es_inmediata:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    articulo_id=art.id,
                    equipo_id=None,
                    sucursal_id=ubicacion_id,
                    cantidad=comp.cantidad,
                    costo_unitario_usd=costo_unit_total,
                    documento_ref=numero_compra,
                    motivo=f"Ingreso de componentes ({datos.origen.value})",
                    usuario_id=usuario_actual.id,
                )
            )

    # Asiento automático por partida doble (Compras)
    costo_eq_total = sum(
        (e.costo_compra_usd + e.costo_flete_usd for e in equipos_creados if not e.es_consignacion),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    costo_comp_total = costo_comp_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_inv_compra = (costo_eq_total + costo_comp_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if total_inv_compra == Decimal("0.00") and not es_consignacion:
        total_inv_compra = (datos.monto_mercancia_usd + gastos_prorrateo).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    if total_inv_compra > Decimal("0.00") and not es_consignacion:
        lineas_compra: list[dict[str, Any]] = []
        if es_lote_en_transito:
            lineas_compra.append(
                {
                    "codigo_cuenta": "1.1.06",
                    "debe_usd": total_inv_compra,
                    "descripcion": f"Inventario en tránsito {numero_compra}",
                }
            )
        else:
            if costo_eq_total > Decimal("0.00"):
                lineas_compra.append(
                    {"codigo_cuenta": "1.1.04", "debe_usd": costo_eq_total, "descripcion": f"Ingreso equipos {numero_compra}"}
                )
            if costo_comp_total > Decimal("0.00"):
                lineas_compra.append(
                    {"codigo_cuenta": "1.1.05", "debe_usd": costo_comp_total, "descripcion": f"Ingreso componentes {numero_compra}"}
                )
            if not lineas_compra:
                lineas_compra.append(
                    {"codigo_cuenta": "1.1.04", "debe_usd": total_inv_compra, "descripcion": f"Ingreso compra {numero_compra}"}
                )

        if datos.pagos_compra:
            from app.modelos_contabilidad import Prestamo
            from app.modelos_finanzas import (
                EstadoVerificacionPago,
                InstrumentoFinanciero,
                Pago,
                TipoMovimientoPago,
            )

            suma_pagos = sum(
                (p.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for p in datos.pagos_compra),
                Decimal("0.00"),
            )
            if suma_pagos > total_inv_compra + Decimal("0.01"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"La suma de los pagos/financiamientos (${suma_pagos:,.2f}) "
                        f"supera el total de la compra (${total_inv_compra:,.2f})."
                    ),
                )

            saldo_cxp_total = Decimal("0.00")
            resumen_pagos: list[str] = []
            for p_item in datos.pagos_compra:
                tipo_p = (p_item.tipo or "CONTADO").strip().upper()
                monto_p = p_item.monto_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if tipo_p == "CREDITO":
                    saldo_cxp_total += monto_p
                    desc_c = (p_item.descripcion or f"Crédito proveedor {numero_compra}").strip()
                    lineas_compra.append(
                        {"codigo_cuenta": "2.1.01", "haber_usd": monto_p, "descripcion": desc_c[:250]}
                    )
                    resumen_pagos.append(f"Crédito (${monto_p:,.2f}{': ' + p_item.descripcion.strip() if p_item.descripcion.strip() else ''})")
                elif tipo_p == "PRESTAMO":
                    etiqueta_prest = "Préstamo"
                    if p_item.prestamo_id is not None:
                        prest = bd.query(Prestamo).filter(Prestamo.id == p_item.prestamo_id).first()
                        if prest is None:
                            raise HTTPException(
                                status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"El préstamo ID {p_item.prestamo_id} no existe.",
                            )
                        etiqueta_prest = f"Préstamo #{prest.id} ({prest.acreedor})"
                    desc_p = (p_item.descripcion or f"Pagado con {etiqueta_prest} · {numero_compra}").strip()
                    lineas_compra.append(
                        {"codigo_cuenta": "1.1.01", "haber_usd": monto_p, "descripcion": desc_p[:250]}
                    )
                    resumen_pagos.append(f"{etiqueta_prest} (${monto_p:,.2f})")
                else:
                    # CONTADO (efectivo / banco)
                    etiqueta_inst = "Caja/Banco Tekio"
                    if p_item.instrumento_id is not None:
                        inst = (
                            bd.query(InstrumentoFinanciero)
                            .filter(InstrumentoFinanciero.id == p_item.instrumento_id)
                            .first()
                        )
                        if inst is None:
                            raise HTTPException(
                                status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"El instrumento de pago ID {p_item.instrumento_id} no existe.",
                            )
                        from app.utils.tesoreria import validar_instrumento_liquido
                        validar_instrumento_liquido(inst, "el pago de compras a proveedores")
                        etiqueta_inst = inst.nombre
                        bd.add(
                            Pago(
                                venta_id=None,
                                instrumento_id=inst.id,
                                fecha=datos.fecha,
                                tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                                tipo_documento="COMPRA",
                                monto_moneda_origen=monto_p,
                                moneda=inst.moneda,
                                usd_nominal=monto_p,
                                usd_real=monto_p,
                                cubre_promo_usd=monto_p,
                                referencia=(p_item.referencia or numero_compra).strip()[:120],
                                estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                                nota=(p_item.descripcion or f"Pago compra {numero_compra}").strip()[:500],
                            )
                        )
                    desc_cont = (p_item.descripcion or f"Desembolso {etiqueta_inst} {numero_compra}").strip()
                    lineas_compra.append(
                        {"codigo_cuenta": "1.1.01", "haber_usd": monto_p, "descripcion": desc_cont[:250]}
                    )
                    ref_txt = f" ref {p_item.referencia.strip()}" if p_item.referencia.strip() else ""
                    resumen_pagos.append(f"{etiqueta_inst} (${monto_p:,.2f}{ref_txt})")

            diferencia = (total_inv_compra - suma_pagos).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if diferencia > Decimal("0.00"):
                saldo_cxp_total += diferencia
                lineas_compra.append(
                    {
                        "codigo_cuenta": "2.1.01",
                        "haber_usd": diferencia,
                        "descripcion": f"Saldo pendiente por pagar {numero_compra}",
                    }
                )
                resumen_pagos.append(f"Pendiente CxP (${diferencia:,.2f})")

            compra.saldo_pendiente_usd = saldo_cxp_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if resumen_pagos:
                texto_fin = "Financiamiento: " + " + ".join(resumen_pagos)
                compra.nota = f"{compra.nota} | {texto_fin}".strip(" |") if compra.nota else texto_fin
        else:
            saldo_cxp = min(
                total_inv_compra,
                (datos.saldo_pendiente_usd or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            )
            pagado_contado = (total_inv_compra - saldo_cxp).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if saldo_cxp > Decimal("0.00"):
                lineas_compra.append(
                    {"codigo_cuenta": "2.1.01", "haber_usd": saldo_cxp, "descripcion": f"CxP proveedor {numero_compra}"}
                )
            if pagado_contado > Decimal("0.00"):
                lineas_compra.append(
                    {"codigo_cuenta": "1.1.01", "haber_usd": pagado_contado, "descripcion": f"Desembolso compra {numero_compra}"}
                )

        registrar_asiento(
            bd,
            fecha=datos.fecha,
            referencia=numero_compra,
            modulo_origen="COMPRAS",
            entidad_id=compra.id,
            descripcion=f"Registro de compra {numero_compra} ({datos.origen.value}{' · EN TRÁNSITO' if es_lote_en_transito else ''})",
            lineas=lineas_compra,
            creado_por_id=usuario_actual.id,
        )

    bd.commit()
    return {
        "id": compra.id,
        "numero_compra": compra.numero_compra,
        "origen": compra.origen,
        "tipo_compra": compra.tipo_compra,
        "estado": compra.estado,
        "cantidad_esperada": compra.cantidad_esperada,
        "descripcion_lote": compra.descripcion_lote,
        "monto_mercancia_usd": redondear_usd(compra.monto_mercancia_usd),
        "taxes_usd": redondear_usd(compra.taxes_usd),
        "envio_miami_usd": redondear_usd(compra.envio_miami_usd),
        "subtotal_miami_usd": redondear_usd(compra.subtotal_miami_usd),
        "gastos_envio_venezuela_usd": redondear_usd(compra.gastos_envio_venezuela_usd),
        "aduana_usd": redondear_usd(compra.aduana_usd),
        "saldo_pendiente_usd": redondear_usd(compra.saldo_pendiente_usd),
        "nota": compra.nota,
        "total_equipos": len(equipos_creados),
        "total_componentes": sum(c.cantidad for c in datos.componentes),
    }


@enrutador.post("/compras/{compra_id}/recibir")
def recibir_compra_en_transito(
    compra_id: int,
    datos: dict[str, Any] | None = Body(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> Any:
    """Confirma la recepción física de una compra EN_TRANSITO.
    - Si recibe payload detallado (`equipos`, `componentes` o `sucursal_id`), delega a la recepción unificada (201).
    - Si se invoca sin body (botón rápido 'Marcar Recibida'), reclasifica 1.1.06 -> 1.1.04/1.1.05 (200)."""
    if datos and any(k in datos for k in ("equipos", "componentes", "sucursal_id")):
        from fastapi.responses import JSONResponse
        from app.rutas.recepcion_compras import (
            RecepcionCompraEntrada,
            _ejecutar_recepcion_compra_atomica,
        )

        payload = RecepcionCompraEntrada.model_validate(datos)
        res = _ejecutar_recepcion_compra_atomica(
            bd,
            compra_id=compra_id,
            datos=payload,
            usuario_actual=usuario_actual,
            modo="MANUAL",
        )
        return JSONResponse(status_code=status.HTTP_201_CREATED, content=res)

    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.equipos), joinedload(Compra.componentes))
        .filter(Compra.id == compra_id)
        .first()
    )
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")
    if compra.estado == EstadoCompra.RECIBIDA.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Esta compra ya fue recibida anteriormente.",
        )

    bodega = obtener_bodega(bd)
    hoy = obtener_fecha_hoy()
    equipos_recibidos = [e for e in compra.equipos if e.estado == EstadoEquipo.EN_TRANSITO.value]
    nuevo_estado_eq = EstadoEquipo.LISTO.value if compra.llega_preparada else EstadoEquipo.POR_PREPARAR.value

    costo_eq_rec = Decimal("0.00")
    for eq in equipos_recibidos:
        eq.estado = nuevo_estado_eq
        eq.ubicacion_id = eq.ubicacion_id or bodega.id
        eq.recibido_por_id = usuario_actual.id
        eq.fecha_recepcion = hoy
        if not eq.es_consignacion:
            costo_eq_rec += (eq.costo_compra_usd + eq.costo_flete_usd)
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                articulo_id=eq.articulo_id,
                equipo_id=eq.id,
                sucursal_id=eq.ubicacion_id,
                cantidad=1,
                costo_unitario_usd=Decimal("0") if eq.es_consignacion else (eq.costo_compra_usd + eq.costo_flete_usd),
                documento_ref=compra.numero_compra,
                motivo=f"Recepción física de compra en tránsito {compra.numero_compra}",
                usuario_id=usuario_actual.id,
            )
        )

    costo_comp_rec = Decimal("0.00")
    total_comp_rec = 0
    for cc in compra.componentes:
        faltante = max(0, int(cc.cantidad) - int(cc.cantidad_recibida or 0))
        if faltante > 0:
            cc.cantidad_recibida = cc.cantidad
            total_comp_rec += faltante
            costo_unit = (cc.costo_unitario_usd or Decimal("0")) + (cc.costo_flete_unitario_usd or Decimal("0"))
            costo_comp_rec += costo_unit * Decimal(faltante)
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    articulo_id=cc.articulo_id,
                    equipo_id=None,
                    sucursal_id=bodega.id,
                    cantidad=faltante,
                    costo_unitario_usd=costo_unit,
                    documento_ref=compra.numero_compra,
                    motivo=f"Recepción física de componentes {compra.numero_compra}",
                    usuario_id=usuario_actual.id,
                )
            )

    compra.estado = EstadoCompra.RECIBIDA.value

    costo_eq_rec = costo_eq_rec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    costo_comp_rec = costo_comp_rec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_reclasif = (costo_eq_rec + costo_comp_rec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if total_reclasif > Decimal("0.00"):
        lineas_rec: list[dict[str, Any]] = []
        if costo_eq_rec > Decimal("0.00"):
            lineas_rec.append(
                {
                    "codigo_cuenta": "1.1.04",
                    "debe_usd": costo_eq_rec,
                    "descripcion": f"Ingreso físico equipos {compra.numero_compra}",
                }
            )
        if costo_comp_rec > Decimal("0.00"):
            lineas_rec.append(
                {
                    "codigo_cuenta": "1.1.05",
                    "debe_usd": costo_comp_rec,
                    "descripcion": f"Ingreso físico componentes {compra.numero_compra}",
                }
            )
        lineas_rec.append(
            {
                "codigo_cuenta": "1.1.06",
                "haber_usd": total_reclasif,
                "descripcion": f"Salida de inventario en tránsito {compra.numero_compra}",
            }
        )
        registrar_asiento(
            bd,
            fecha=hoy,
            referencia=f"REC-{compra.numero_compra}",
            modulo_origen="COMPRAS_RECEPCION",
            entidad_id=compra.id,
            descripcion=f"Recepción física y reclasificación de inventario en tránsito {compra.numero_compra}",
            lineas=lineas_rec,
            creado_por_id=usuario_actual.id,
        )

    bd.commit()
    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "estado": compra.estado,
        "equipos_recibidos": len(equipos_recibidos),
        "componentes_recibidos": total_comp_rec,
        "reclasificado_usd": redondear_usd(total_reclasif),
    }


def _leer_filas_archivo(nombre: str, contenido: bytes) -> list[dict[str, str]]:
    extension = nombre.lower().rsplit(".", 1)[-1] if "." in nombre else ""
    if extension == "csv":
        texto = contenido.decode("utf-8-sig", errors="replace")
        muestra = texto[:2048]
        delimitador = ";" if muestra.count(";") > muestra.count(",") else ","
        lector = csv.DictReader(io.StringIO(texto), delimiter=delimitador)
        filas: list[dict[str, str]] = []
        for fila in lector:
            normalizada = {
                (k or "").strip().lower(): (str(v).strip() if v is not None else "")
                for k, v in fila.items()
            }
            if any(normalizada.values()):
                filas.append(normalizada)
        return filas

    if extension in ("xlsx", "xlsm"):
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        hoja = libro.active
        iter_filas = hoja.iter_rows(values_only=True)
        encabezados_raw = next(iter_filas, None)
        if not encabezados_raw:
            return []
        encabezados = [str(c).strip().lower() if c is not None else "" for c in encabezados_raw]
        filas = []
        for valores in iter_filas:
            fila_dict: dict[str, str] = {}
            for idx, col in enumerate(encabezados):
                if not col:
                    continue
                val = valores[idx] if idx < len(valores) else None
                fila_dict[col] = str(val).strip() if val is not None else ""
            if any(fila_dict.values()):
                filas.append(fila_dict)
        return filas

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Formato no soportado. Sube un archivo .xlsx o .csv.",
    )


@enrutador.post("/compras/validar-archivo", response_model=ValidacionArchivoSalida)
async def validar_archivo_compras(
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> ValidacionArchivoSalida:
    nombre = archivo.filename or "carga.csv"
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo está vacío.",
        )

    filas_raw = _leer_filas_archivo(nombre, contenido)
    seriales_en_bd = {s[0] for s in bd.query(Equipo.serial).all()}
    skus_en_bd = {s[0] for s in bd.query(CatalogoArticulo.sku).all()}
    seriales_archivo: set[str] = set()

    resultados: list[FilaValidacionArchivo] = []
    validas = 0

    for indice, fila in enumerate(filas_raw, start=2):
        errores: list[str] = []
        raw_serial = fila.get("serial") or fila.get("nro_serial") or ""
        raw_sku = fila.get("sku") or fila.get("codigo") or ""
        modelo = fila.get("modelo") or fila.get("descripcion") or ""
        configuracion = fila.get("configuracion") or ""
        categoria = fila.get("categoria") or "Laptop"
        ubicacion = fila.get("ubicacion") or fila.get("sucursal") or None
        estado_fila = fila.get("estado") or None

        serial_norm: str | None = None
        if raw_serial:
            serial_norm = normalizar_serial(raw_serial)
            if serial_norm in seriales_en_bd:
                errores.append(f"Serial '{serial_norm}' ya existe en inventario.")
            elif serial_norm in seriales_archivo:
                errores.append(f"Serial '{serial_norm}' repetido en el archivo.")
            seriales_archivo.add(serial_norm)

        sku_norm: str | None = None
        if raw_sku:
            try:
                sku_norm = normalizar_sku(raw_sku)
                if sku_norm not in skus_en_bd:
                    errores.append(f"SKU '{sku_norm}' no existe en el catálogo maestro.")
            except ValueError:
                errores.append("SKU inválido.")

        if not serial_norm and not sku_norm:
            errores.append("La fila debe indicar un serial o un SKU.")

        raw_costo = fila.get("costo_compra_usd") or fila.get("costo") or fila.get("costo_usd") or ""
        costo_val: float | None = None
        if not raw_costo:
            errores.append("Falta costo_compra_usd.")
        else:
            try:
                costo_val = float(raw_costo.replace(",", "."))
                if costo_val < 0:
                    errores.append("El costo no puede ser negativo.")
            except ValueError:
                errores.append(f"Costo inválido: '{raw_costo}'.")

        raw_promo = fila.get("precio_promo_usd") or fila.get("precio_promo") or "0"
        try:
            promo_val = float(raw_promo.replace(",", ".")) if raw_promo else 0.0
        except ValueError:
            promo_val = 0.0
            errores.append(f"Precio promo inválido: '{raw_promo}'.")

        raw_cant = fila.get("cantidad") or "1"
        try:
            cantidad_val = int(float(raw_cant))
            if cantidad_val <= 0:
                errores.append("La cantidad debe ser mayor a 0.")
        except ValueError:
            cantidad_val = 1
            errores.append(f"Cantidad inválida: '{raw_cant}'.")

        es_valida = len(errores) == 0
        if es_valida:
            validas += 1

        resultados.append(
            FilaValidacionArchivo(
                fila=indice,
                serial=serial_norm,
                sku=sku_norm,
                modelo=modelo,
                configuracion=configuracion,
                categoria=categoria,
                cantidad=cantidad_val,
                costo_compra_usd=costo_val,
                precio_promo_usd=promo_val,
                ubicacion=ubicacion,
                estado=estado_fila,
                valida=es_valida,
                errores=errores,
            )
        )

    con_error = len(resultados) - validas
    return ValidacionArchivoSalida(
        nombre_archivo=nombre,
        total_filas=len(resultados),
        filas_validas=validas,
        filas_con_error=con_error,
        puede_confirmar=len(resultados) > 0 and con_error == 0,
        filas=resultados,
    )


# ---------------- Guías y Recepción con Prorrateo ----------------

@enrutador.get("/guias")
def listar_guias(
    estado: EstadoGuia | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    consulta = bd.query(GuiaImportacion).options(
        joinedload(GuiaImportacion.compras).joinedload(Compra.equipos)
    )
    if estado is not None:
        consulta = consulta.filter(GuiaImportacion.estado == estado.value)
    guias = consulta.order_by(GuiaImportacion.id.desc()).all()

    salida = []
    for g in guias:
        equipos_guia = [
            e
            for c in g.compras
            for e in c.equipos
            if e.guia_id is None or e.guia_id == g.id
        ]
        item: dict[str, Any] = {
            "id": g.id,
            "numero_guia": g.numero_guia,
            "casillero": g.casillero,
            "modalidad": g.modalidad,
            "fecha_salida": g.fecha_salida.isoformat() if g.fecha_salida else None,
            "fecha_llegada_estimada": g.fecha_llegada_estimada.isoformat() if g.fecha_llegada_estimada else None,
            "fecha_llegada_real": g.fecha_llegada_real.isoformat() if g.fecha_llegada_real else None,
            "estado": g.estado,
            "nota": g.nota,
            "compras": [{"id": c.id, "numero_compra": c.numero_compra} for c in g.compras],
            "seriales_esperados": [e.serial for e in equipos_guia],
        }
        if incluir_costos:
            item["flete_usd"] = redondear_usd(g.flete_usd)
            item["otros_gastos_usd"] = redondear_usd(g.otros_gastos_usd)
            item["costo_total_guia_usd"] = redondear_usd(g.flete_usd + g.otros_gastos_usd)
        salida.append(item)
    return salida


@enrutador.post("/guias", status_code=status.HTTP_201_CREATED)
def crear_guia(
    datos: GuiaCrearEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    existente = (
        bd.query(GuiaImportacion)
        .filter(GuiaImportacion.numero_guia == datos.numero_guia)
        .first()
    )
    if existente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La guía '{datos.numero_guia}' ya existe.",
        )

    compras = (
        bd.query(Compra)
        .options(joinedload(Compra.equipos))
        .filter(Compra.id.in_(datos.compras_ids))
        .all()
    )
    if len(compras) != len(set(datos.compras_ids)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Una o más compras indicadas no existen.",
        )

    guia = GuiaImportacion(
        numero_guia=datos.numero_guia,
        casillero=datos.casillero.strip(),
        modalidad=datos.modalidad.value,
        fecha_salida=datos.fecha_salida,
        fecha_llegada_estimada=datos.fecha_llegada_estimada,
        flete_usd=datos.flete_usd,
        otros_gastos_usd=datos.otros_gastos_usd,
        estado=EstadoGuia.EN_TRANSITO.value,
        nota=datos.nota.strip(),
    )
    guia.compras = compras
    bd.add(guia)
    bd.flush()

    for compra in compras:
        for eq in compra.equipos:
            if eq.guia_id is None:
                eq.guia_id = guia.id

    bd.commit()
    return {
        "id": guia.id,
        "numero_guia": guia.numero_guia,
        "estado": guia.estado,
        "flete_usd": redondear_usd(guia.flete_usd),
        "otros_gastos_usd": redondear_usd(guia.otros_gastos_usd),
        "compras_asociadas": len(compras),
    }


@enrutador.post("/guias/{guia_id}/recibir")
def recibir_guia(
    guia_id: int,
    datos: GuiaRecibirEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    # Regla estricta: Doble verificación obligatoria
    if datos.verificado_por_id == usuario_actual.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Doble control obligatorio: el usuario que recibe y el verificador deben ser personas distintas.",
        )

    verificador = (
        bd.query(Usuario)
        .filter(Usuario.id == datos.verificado_por_id, Usuario.activo.is_(True))
        .first()
    )
    if verificador is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El usuario verificador seleccionado no existe o está inactivo.",
        )

    guia = (
        bd.query(GuiaImportacion)
        .options(
            joinedload(GuiaImportacion.compras).joinedload(Compra.equipos),
            joinedload(GuiaImportacion.compras).joinedload(Compra.componentes),
        )
        .filter(GuiaImportacion.id == guia_id)
        .first()
    )
    if guia is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guía no encontrada.")
    if guia.estado == EstadoGuia.RECIBIDA.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Esta guía ya fue recibida anteriormente.",
        )

    bodega = obtener_bodega(bd)
    mapa_compras = {c.id: c for c in guia.compras}
    equipos_candidatos = [
        e for c in guia.compras for e in c.equipos if e.estado == EstadoEquipo.EN_TRANSITO.value
    ]

    if datos.seriales_recibidos:
        conjunto_seriales = set(datos.seriales_recibidos)
        equipos_recibidos = [e for e in equipos_candidatos if e.serial in conjunto_seriales]
        faltantes = conjunto_seriales - {e.serial for e in equipos_recibidos}
        if faltantes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Seriales no encontrados en tránsito para esta guía: {', '.join(sorted(faltantes))}.",
            )
    else:
        equipos_recibidos = equipos_candidatos

    # Componentes a recibir
    componentes_recibidos_pares: list[tuple[CompraComponente, int]] = []
    if datos.componentes_recibidos:
        comp_por_articulo = {
            cc.articulo_id: cc for c in guia.compras for cc in c.componentes
        }
        for item_comp in datos.componentes_recibidos:
            cc = comp_por_articulo.get(item_comp.articulo_id)
            if cc is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El artículo ID {item_comp.articulo_id} no pertenece a las compras de esta guía.",
                )
            componentes_recibidos_pares.append((cc, item_comp.cantidad))

    # Prorrateo de flete por valor: costo_total_guia * (costo_item / suma_costos_guia)
    costo_total_guia = guia.flete_usd + guia.otros_gastos_usd
    suma_costos_equipos = sum((e.costo_compra_usd for e in equipos_recibidos), Decimal("0"))
    suma_costos_componentes = sum(
        (cc.costo_unitario_usd * Decimal(cant) for cc, cant in componentes_recibidos_pares),
        Decimal("0"),
    )
    suma_costos_guia = suma_costos_equipos + suma_costos_componentes

    detalle_prorrateo: list[dict[str, Any]] = []

    for eq in equipos_recibidos:
        if suma_costos_guia > 0:
            flete_asignado = (costo_total_guia * eq.costo_compra_usd / suma_costos_guia).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            flete_asignado = Decimal("0.00")

        compra_eq = mapa_compras.get(eq.compra_id) if eq.compra_id else None
        nuevo_estado = (
            EstadoEquipo.LISTO.value
            if (compra_eq and compra_eq.llega_preparada)
            else EstadoEquipo.POR_PREPARAR.value
        )

        eq.guia_id = guia.id
        eq.ubicacion_id = bodega.id
        eq.costo_flete_usd = flete_asignado
        eq.estado = nuevo_estado
        eq.recibido_por_id = usuario_actual.id
        eq.verificado_por_id = verificador.id
        eq.fecha_recepcion = datos.fecha_llegada_real

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                articulo_id=eq.articulo_id,
                equipo_id=eq.id,
                sucursal_id=bodega.id,
                cantidad=1,
                costo_unitario_usd=eq.costo_compra_usd + flete_asignado,
                documento_ref=guia.numero_guia,
                motivo=f"Recepción de guía {guia.numero_guia} (verificado por {verificador.nombre})",
                usuario_id=usuario_actual.id,
            )
        )
        detalle_prorrateo.append(
            {
                "serial": eq.serial,
                "estado": eq.estado,
                "costo_compra_usd": redondear_usd(eq.costo_compra_usd),
                "costo_flete_usd": redondear_usd(flete_asignado),
            }
        )

    for cc, cant in componentes_recibidos_pares:
        valor_linea = cc.costo_unitario_usd * Decimal(cant)
        if suma_costos_guia > 0:
            flete_linea = (costo_total_guia * valor_linea / suma_costos_guia).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            flete_unitario = (flete_linea / Decimal(cant)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            flete_unitario = Decimal("0.00")

        cc.cantidad_recibida += cant
        cc.costo_flete_unitario_usd = flete_unitario
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                articulo_id=cc.articulo_id,
                equipo_id=None,
                sucursal_id=bodega.id,
                cantidad=cant,
                costo_unitario_usd=cc.costo_unitario_usd + flete_unitario,
                documento_ref=guia.numero_guia,
                motivo=f"Recepción de componentes guía {guia.numero_guia}",
                usuario_id=usuario_actual.id,
            )
        )

    guia.fecha_llegada_real = datos.fecha_llegada_real
    guia.estado = EstadoGuia.RECIBIDA.value

    for compra in guia.compras:
        pendientes_eq = any(e.estado == EstadoEquipo.EN_TRANSITO.value for e in compra.equipos)
        pendientes_comp = any(cc.cantidad_recibida < cc.cantidad for cc in compra.componentes)
        compra.estado = (
            EstadoCompra.RECIBIDA_PARCIAL.value
            if (pendientes_eq or pendientes_comp)
            else EstadoCompra.RECIBIDA.value
        )

    # Reclasificar inventario recibido desde 1.1.06 Inventario en Tránsito -> 1.1.04/1.1.05
    reclasif_eq = sum(
        (e.costo_compra_usd for e in equipos_recibidos if not e.es_consignacion),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    reclasif_comp = sum(
        (cc.costo_unitario_usd * Decimal(cant) for cc, cant in componentes_recibidos_pares),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_reclasif_guia = (reclasif_eq + reclasif_comp).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if total_reclasif_guia > Decimal("0.00"):
        lineas_guia: list[dict[str, Any]] = []
        if reclasif_eq > Decimal("0.00"):
            lineas_guia.append(
                {
                    "codigo_cuenta": "1.1.04",
                    "debe_usd": reclasif_eq,
                    "descripcion": f"Ingreso físico equipos guía {guia.numero_guia}",
                }
            )
        if reclasif_comp > Decimal("0.00"):
            lineas_guia.append(
                {
                    "codigo_cuenta": "1.1.05",
                    "debe_usd": reclasif_comp,
                    "descripcion": f"Ingreso físico componentes guía {guia.numero_guia}",
                }
            )
        lineas_guia.append(
            {
                "codigo_cuenta": "1.1.06",
                "haber_usd": total_reclasif_guia,
                "descripcion": f"Salida inventario en tránsito guía {guia.numero_guia}",
            }
        )
        registrar_asiento(
            bd,
            fecha=datos.fecha_llegada_real,
            referencia=guia.numero_guia,
            modulo_origen="COMPRAS_RECEPCION",
            entidad_id=guia.id,
            descripcion=f"Recepción de guía {guia.numero_guia} · reclasificación de inventario en tránsito",
            lineas=lineas_guia,
            creado_por_id=usuario_actual.id,
        )

    bd.commit()
    return {
        "guia_id": guia.id,
        "numero_guia": guia.numero_guia,
        "estado": guia.estado,
        "equipos_recibidos": len(equipos_recibidos),
        "componentes_recibidos": sum(cant for _, cant in componentes_recibidos_pares),
        "verificado_por": verificador.nombre,
        "prorrateo": detalle_prorrateo,
    }


# ---------------- Traslados en 2 Pasos ----------------

@enrutador.get("/traslados")
def listar_traslados(
    estado: EstadoTraslado | None = Query(default=None),
    destino_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    consulta = bd.query(Traslado).options(
        joinedload(Traslado.origen),
        joinedload(Traslado.destino),
        joinedload(Traslado.enviado_por),
        joinedload(Traslado.recibido_por),
        joinedload(Traslado.detalles).joinedload(TrasladoDetalle.equipo),
        joinedload(Traslado.detalles).joinedload(TrasladoDetalle.articulo),
    )
    if estado is not None:
        consulta = consulta.filter(Traslado.estado == estado.value)
    if destino_id is not None:
        consulta = consulta.filter(Traslado.destino_id == destino_id)

    filas = consulta.order_by(Traslado.id.desc()).all()
    return [
        {
            "id": t.id,
            "numero_traslado": t.numero_traslado,
            "origen_id": t.origen_id,
            "origen": t.origen.nombre if t.origen else None,
            "destino_id": t.destino_id,
            "destino": t.destino.nombre if t.destino else None,
            "estado": t.estado,
            "enviado_por": t.enviado_por.nombre if t.enviado_por else None,
            "recibido_por": t.recibido_por.nombre if t.recibido_por else None,
            "fecha_envio": t.fecha_envio.isoformat(),
            "fecha_recepcion": t.fecha_recepcion.isoformat() if t.fecha_recepcion else None,
            "nota": t.nota,
            "nota_recepcion": t.nota_recepcion,
            "motivo_anulacion": t.motivo_anulacion,
            "detalles": [
                {
                    "id": d.id,
                    "equipo_id": d.equipo_id,
                    "serial": d.equipo.serial if d.equipo else None,
                    "modelo": d.equipo.modelo if d.equipo else None,
                    "articulo_id": d.articulo_id,
                    "sku": d.articulo.sku if d.articulo else None,
                    "descripcion": d.articulo.descripcion if d.articulo else None,
                    "tipo_articulo": d.articulo.tipo if d.articulo else None,
                    "cantidad": d.cantidad,
                }
                for d in t.detalles
            ],
        }
        for t in filas
    ]


@enrutador.post("/traslados", status_code=status.HTTP_201_CREATED)
def crear_traslado(
    datos: TrasladoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.REGISTRAR_TRASLADO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol == RolUsuario.ENCARGADO.value:
        if usuario_actual.sucursal_id is None or (
            datos.origen_id != usuario_actual.sucursal_id
            and datos.destino_id != usuario_actual.sucursal_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Como Encargado solo puedes registrar traslados desde o hacia tu sucursal asignada.",
            )
    if datos.origen_id == datos.destino_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La sucursal de origen y destino deben ser distintas.",
        )
    if not datos.equipos_ids and not datos.componentes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes incluir al menos un equipo o componente en el traslado.",
        )

    origen = bd.query(Sucursal).filter(Sucursal.id == datos.origen_id).first()
    destino = bd.query(Sucursal).filter(Sucursal.id == datos.destino_id).first()
    if origen is None or destino is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sucursal de origen o destino no encontrada.",
        )
    if destino.estado != EstadoSucursal.ACTIVA.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pueden enviar traslados a la sucursal cerrada '{destino.nombre}'.",
        )

    equipos = (
        bd.query(Equipo).filter(Equipo.id.in_(datos.equipos_ids)).all()
        if datos.equipos_ids
        else []
    )
    if len(equipos) != len(set(datos.equipos_ids)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Uno o más equipos seleccionados no existen.",
        )

    estados_bloqueados = {
        EstadoEquipo.EN_TRANSITO.value,
        EstadoEquipo.VENDIDO.value,
        EstadoEquipo.CEMENTERIO.value,
    }
    for eq in equipos:
        if eq.ubicacion_id != datos.origen_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El equipo '{eq.serial}' no se encuentra en la sucursal de origen.",
            )
        if eq.estado in estados_bloqueados:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El equipo '{eq.serial}' está en estado '{eq.estado}' y no puede trasladarse.",
            )

    for comp in datos.componentes:
        disponible = calcular_stock_componente(bd, comp.articulo_id, datos.origen_id)
        if disponible < comp.cantidad:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente en '{origen.nombre}' para el artículo ID {comp.articulo_id} (disponible: {disponible}).",
            )

    numero_traslado = generar_correlativo(bd, Traslado, Traslado.numero_traslado, "TRS")
    traslado = Traslado(
        numero_traslado=numero_traslado,
        origen_id=datos.origen_id,
        destino_id=datos.destino_id,
        estado=EstadoTraslado.EN_TRANSITO.value,
        enviado_por_id=usuario_actual.id,
        nota=datos.nota.strip(),
    )
    bd.add(traslado)
    bd.flush()

    for eq in equipos:
        eq.estado_previo_traslado = eq.estado
        eq.estado = EstadoEquipo.EN_TRANSITO.value
        bd.add(TrasladoDetalle(traslado_id=traslado.id, equipo_id=eq.id, cantidad=1))
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TRASLADO_SALIDA.value,
                articulo_id=eq.articulo_id,
                equipo_id=eq.id,
                sucursal_id=datos.origen_id,
                cantidad=-1,
                costo_unitario_usd=eq.costo_compra_usd + eq.costo_flete_usd + eq.costo_taller_usd,
                documento_ref=numero_traslado,
                motivo=f"Salida en tránsito hacia {destino.nombre}",
                usuario_id=usuario_actual.id,
            )
        )

    for comp in datos.componentes:
        bd.add(
            TrasladoDetalle(
                traslado_id=traslado.id,
                articulo_id=comp.articulo_id,
                cantidad=comp.cantidad,
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TRASLADO_SALIDA.value,
                articulo_id=comp.articulo_id,
                equipo_id=None,
                sucursal_id=datos.origen_id,
                cantidad=-comp.cantidad,
                costo_unitario_usd=Decimal("0"),
                documento_ref=numero_traslado,
                motivo=f"Salida de componentes hacia {destino.nombre}",
                usuario_id=usuario_actual.id,
            )
        )

    bd.commit()
    traslado_completo = (
        bd.query(Traslado)
        .options(
            joinedload(Traslado.origen),
            joinedload(Traslado.destino),
            joinedload(Traslado.enviado_por),
            joinedload(Traslado.recibido_por),
            joinedload(Traslado.detalles).joinedload(TrasladoDetalle.equipo),
            joinedload(Traslado.detalles).joinedload(TrasladoDetalle.articulo),
        )
        .filter(Traslado.id == traslado.id)
        .first()
    )
    t_out = traslado_completo or traslado
    return {
        "id": t_out.id,
        "numero_traslado": t_out.numero_traslado,
        "origen_id": t_out.origen_id,
        "origen": t_out.origen.nombre if t_out.origen else origen.nombre,
        "destino_id": t_out.destino_id,
        "destino": t_out.destino.nombre if t_out.destino else destino.nombre,
        "estado": t_out.estado,
        "enviado_por": t_out.enviado_por.nombre if t_out.enviado_por else usuario_actual.nombre,
        "recibido_por": t_out.recibido_por.nombre if t_out.recibido_por else None,
        "fecha_envio": t_out.fecha_envio.isoformat() if t_out.fecha_envio else datetime.now(timezone.utc).isoformat(),
        "fecha_recepcion": t_out.fecha_recepcion.isoformat() if t_out.fecha_recepcion else None,
        "nota": t_out.nota,
        "nota_recepcion": t_out.nota_recepcion,
        "motivo_anulacion": t_out.motivo_anulacion,
        "detalles": [
            {
                "id": d.id,
                "equipo_id": d.equipo_id,
                "serial": d.equipo.serial if d.equipo else None,
                "modelo": d.equipo.modelo if d.equipo else None,
                "articulo_id": d.articulo_id,
                "sku": d.articulo.sku if d.articulo else None,
                "descripcion": d.articulo.descripcion if d.articulo else None,
                "tipo_articulo": d.articulo.tipo if d.articulo else None,
                "cantidad": d.cantidad,
            }
            for d in (t_out.detalles or [])
        ],
        "equipos_en_transito": len(equipos),
        "componentes_en_transito": sum(c.cantidad for c in datos.componentes),
    }


@enrutador.post("/traslados/{traslado_id}/confirmar")
@enrutador.post("/traslados/{traslado_id}/confirmar-recepcion")
def confirmar_traslado(
    traslado_id: int,
    datos: TrasladoConfirmarEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    traslado = (
        bd.query(Traslado)
        .options(
            joinedload(Traslado.origen),
            joinedload(Traslado.destino),
            joinedload(Traslado.detalles).joinedload(TrasladoDetalle.equipo),
        )
        .filter(Traslado.id == traslado_id)
        .first()
    )
    if traslado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traslado no encontrado.")
    if (
        usuario_actual.rol not in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)
        and usuario_actual.sucursal_id is not None
        and traslado.destino_id != usuario_actual.sucursal_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo la sucursal destino o Dirección/Administración pueden confirmar la recepción de este traslado.",
        )
    if traslado.estado != EstadoTraslado.EN_TRANSITO.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Solo se pueden confirmar traslados EN_TRANSITO (estado actual: {traslado.estado}).",
        )

    ahora = datetime.now(timezone.utc)
    traslado.estado = EstadoTraslado.RECIBIDO.value
    traslado.recibido_por_id = usuario_actual.id
    traslado.fecha_recepcion = ahora
    traslado.nota_recepcion = datos.nota_recepcion.strip()

    for det in traslado.detalles:
        if det.equipo is not None:
            eq = det.equipo
            eq.ubicacion_id = traslado.destino_id
            eq.estado = eq.estado_previo_traslado or EstadoEquipo.LISTO.value
            eq.estado_previo_traslado = None
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TRASLADO_ENTRADA.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=traslado.destino_id,
                    cantidad=1,
                    costo_unitario_usd=eq.costo_compra_usd + eq.costo_flete_usd + eq.costo_taller_usd,
                    documento_ref=traslado.numero_traslado,
                    motivo=f"Recepción confirmada en {traslado.destino.nombre}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif det.articulo_id is not None:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TRASLADO_ENTRADA.value,
                    articulo_id=det.articulo_id,
                    equipo_id=None,
                    sucursal_id=traslado.destino_id,
                    cantidad=det.cantidad,
                    costo_unitario_usd=Decimal("0"),
                    documento_ref=traslado.numero_traslado,
                    motivo=f"Recepción de componentes en {traslado.destino.nombre}",
                    usuario_id=usuario_actual.id,
                )
            )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="LOGISTICA",
        accion="CONFIRMAR_RECEPCION_TRASLADO",
        entidad_id=traslado.numero_traslado,
        detalle_anterior={"estado": EstadoTraslado.EN_TRANSITO.value},
        detalle_nuevo={
            "estado": EstadoTraslado.RECIBIDO.value,
            "destino": traslado.destino.nombre if traslado.destino else str(traslado.destino_id),
            "nota_recepcion": traslado.nota_recepcion,
            "total_items": len(traslado.detalles),
        },
    )
    bd.commit()
    return {
        "id": traslado.id,
        "numero_traslado": traslado.numero_traslado,
        "estado": traslado.estado,
        "recibido_por": usuario_actual.nombre,
    }


@enrutador.get("/traslados/{traslado_id}/pdf")
def descargar_planilla_traslado_pdf(
    traslado_id: int,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera la Planilla Imprimible de Traslado PDF con marca de agua y espacios de firma física (sin costos USD)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.utils.pdf_branding import construir_encabezado_corporativo, dibujar_marca_de_agua

    traslado = (
        bd.query(Traslado)
        .options(
            joinedload(Traslado.origen),
            joinedload(Traslado.destino),
            joinedload(Traslado.enviado_por),
            joinedload(Traslado.recibido_por),
            joinedload(Traslado.detalles).joinedload(TrasladoDetalle.equipo),
            joinedload(Traslado.detalles).joinedload(TrasladoDetalle.articulo),
        )
        .filter(Traslado.id == traslado_id)
        .first()
    )
    if traslado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traslado no encontrado.")

    fecha_caracas = (
        traslado.fecha_envio.astimezone(ZoneInfo("America/Caracas")).strftime("%d/%m/%Y %I:%M %p")
        if traslado.fecha_envio and traslado.fecha_envio.tzinfo
        else datetime.now(ZoneInfo("America/Caracas")).strftime("%d/%m/%Y %I:%M %p")
    )
    origen_nom = traslado.origen.nombre if traslado.origen else f"Sucursal #{traslado.origen_id}"
    destino_nom = traslado.destino.nombre if traslado.destino else f"Sucursal #{traslado.destino_id}"
    enviado_nom = traslado.enviado_por.nombre if traslado.enviado_por else "Equipo Logística"
    recibido_nom = traslado.recibido_por.nombre if traslado.recibido_por else "Pendiente de recepción"

    from xml.sax.saxutils import escape as _xml_escape

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=1.4 * cm,
        rightMargin=1.4 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
    )
    base = getSampleStyleSheet()
    st_sub = ParagraphStyle(
        "TrSub",
        parent=base["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#555555"),
        spaceAfter=4,
    )
    st_hdr = ParagraphStyle(
        "TrHdr",
        parent=base["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=10.5,
        textColor=colors.white,
    )
    st_hdr_c = ParagraphStyle("TrHdrC", parent=st_hdr, alignment=1)
    st_hdr_r = ParagraphStyle("TrHdrR", parent=st_hdr, alignment=2)
    st_celda = ParagraphStyle(
        "TrCelda",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#191818"),
        wordWrap="LTR",
        splitLongWords=1,
    )
    st_celda_c = ParagraphStyle("TrCeldaC", parent=st_celda, alignment=1)
    st_celda_r = ParagraphStyle("TrCeldaR", parent=st_celda, alignment=2)
    st_serial = ParagraphStyle(
        "TrSerial",
        parent=st_celda,
        fontName="Helvetica-Bold",
        fontSize=7.8,
        leading=10,
    )
    st_firma = ParagraphStyle(
        "TrFirma",
        parent=base["Normal"],
        fontSize=8,
        leading=10.5,
        alignment=1,
        textColor=colors.HexColor("#191818"),
    )

    elementos: list[Any] = [
        *construir_encabezado_corporativo(
            f"NOTA DE DESPACHO · TRASLADO {traslado.numero_traslado}",
            subtitulo=f"Fecha/Hora (America/Caracas): {fecha_caracas} · Estado: {traslado.estado}",
            sede=origen_nom,
            tipo_documento="LOGISTICA",
            ancho_util=18.6 * cm,
        ),
        Paragraph(
            f"Sucursal Origen: <b>{_xml_escape(origen_nom)}</b> → Sucursal Destino: <b>{_xml_escape(destino_nom)}</b> · Despachado por: <b>{_xml_escape(enviado_nom)}</b>",
            st_sub,
        ),
    ]
    if traslado.nota:
        elementos.append(Paragraph(f"Observaciones de envío: {_xml_escape(traslado.nota)}", st_sub))
    if traslado.nota_recepcion:
        elementos.append(
            Paragraph(
                f"Observaciones de recepción ({_xml_escape(recibido_nom)}): {_xml_escape(traslado.nota_recepcion)}",
                st_sub,
            )
        )
    elementos.append(Spacer(1, 0.25 * cm))

    filas: list[list[Any]] = [
        [
            Paragraph("#", st_hdr_c),
            Paragraph("Tipo", st_hdr),
            Paragraph("Serial / SKU", st_hdr),
            Paragraph("Descripción / Configuración", st_hdr),
            Paragraph("Cant.", st_hdr_r),
        ]
    ]
    for idx, det in enumerate(traslado.detalles, start=1):
        if det.equipo is not None:
            modelo_txt = _xml_escape((det.equipo.modelo or "Equipo").strip())
            conf_txt = _xml_escape((det.equipo.configuracion or "").strip())
            desc_html = (
                f"<b>{modelo_txt}</b><br/><font color='#555555' size='7.3'>{conf_txt}</font>"
                if conf_txt
                else f"<b>{modelo_txt}</b>"
            )
            filas.append(
                [
                    Paragraph(str(idx), st_celda_c),
                    Paragraph("EQUIPO", st_celda),
                    Paragraph(_xml_escape(det.equipo.serial or ""), st_serial),
                    Paragraph(desc_html, st_celda),
                    Paragraph("1", st_celda_r),
                ]
            )
        elif det.articulo is not None:
            filas.append(
                [
                    Paragraph(str(idx), st_celda_c),
                    Paragraph(_xml_escape(det.articulo.tipo or ""), st_celda),
                    Paragraph(_xml_escape(det.articulo.sku or ""), st_serial),
                    Paragraph(_xml_escape(det.articulo.descripcion or ""), st_celda),
                    Paragraph(str(det.cantidad), st_celda_r),
                ]
            )

    tabla = Table(
        filas,
        colWidths=[0.9 * cm, 2.2 * cm, 3.6 * cm, 10.5 * cm, 1.4 * cm],
        repeatRows=1,
    )
    estilos_tabla: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#191818")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#DDDDDD")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    for r_idx in range(1, len(filas)):
        if r_idx % 2 == 0:
            estilos_tabla.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#F8F8F8")))
    tabla.setStyle(TableStyle(estilos_tabla))
    elementos.append(tabla)
    total_unidades = sum(int(d.cantidad or 1) for d in (traslado.detalles or []))
    elementos.append(Spacer(1, 0.25 * cm))
    elementos.append(
        Paragraph(
            f"<b>Total ítems:</b> {len(traslado.detalles or [])} · <b>Total unidades despachadas:</b> {total_unidades}",
            st_sub,
        )
    )
    elementos.append(Spacer(1, 0.8 * cm))

    firmas = Table(
        [
            [
                Paragraph("______________________", st_firma),
                Paragraph("______________________", st_firma),
                Paragraph("______________________", st_firma),
            ],
            [
                Paragraph(f"<b>Despachado por:</b><br/>{_xml_escape(enviado_nom)}", st_firma),
                Paragraph("<b>Transportado por:</b><br/>(Nombre y Cédula)", st_firma),
                Paragraph(f"<b>Recibido conforme por:</b><br/>{_xml_escape(recibido_nom)}", st_firma),
            ],
        ],
        colWidths=[6.2 * cm, 6.2 * cm, 6.2 * cm],
    )
    firmas.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elementos.append(firmas)
    doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="planilla_traslado_{traslado.numero_traslado}.pdf"'},
    )


@enrutador.post("/traslados/{traslado_id}/anular")
def anular_traslado(
    traslado_id: int,
    datos: TrasladoAnularEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    traslado = (
        bd.query(Traslado)
        .options(
            joinedload(Traslado.origen),
            joinedload(Traslado.detalles).joinedload(TrasladoDetalle.equipo),
        )
        .filter(Traslado.id == traslado_id)
        .first()
    )
    if traslado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traslado no encontrado.")
    if usuario_actual.rol == RolUsuario.ENCARGADO.value and traslado.destino_id != usuario_actual.sucursal_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo puedes confirmar la recepción de traslados dirigidos a tu sucursal asignada.",
        )
    if traslado.estado != EstadoTraslado.EN_TRANSITO.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Solo se pueden anular traslados EN_TRANSITO (estado actual: {traslado.estado}).",
        )

    traslado.estado = EstadoTraslado.ANULADO.value
    traslado.motivo_anulacion = datos.motivo.strip()

    for det in traslado.detalles:
        if det.equipo is not None:
            eq = det.equipo
            eq.ubicacion_id = traslado.origen_id
            eq.estado = eq.estado_previo_traslado or EstadoEquipo.POR_PREPARAR.value
            eq.estado_previo_traslado = None
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TRASLADO_ENTRADA.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=traslado.origen_id,
                    cantidad=1,
                    costo_unitario_usd=eq.costo_compra_usd + eq.costo_flete_usd + eq.costo_taller_usd,
                    documento_ref=traslado.numero_traslado,
                    motivo=f"Reverso por anulación: {datos.motivo.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif det.articulo_id is not None:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TRASLADO_ENTRADA.value,
                    articulo_id=det.articulo_id,
                    equipo_id=None,
                    sucursal_id=traslado.origen_id,
                    cantidad=det.cantidad,
                    costo_unitario_usd=Decimal("0"),
                    documento_ref=traslado.numero_traslado,
                    motivo=f"Reverso componentes por anulación: {datos.motivo.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )

    bd.commit()
    return {
        "id": traslado.id,
        "numero_traslado": traslado.numero_traslado,
        "estado": traslado.estado,
        "motivo_anulacion": traslado.motivo_anulacion,
    }


# ---------------- Inventario, Kardex, Trazabilidad y Ajustes ----------------

@enrutador.get("/inventario/equipos")
def listar_inventario_equipos(
    sucursal_id: int | None = Query(default=None),
    estado: EstadoEquipo | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    consulta = bd.query(Equipo).options(
        joinedload(Equipo.articulo),
        joinedload(Equipo.compra),
        joinedload(Equipo.guia),
        joinedload(Equipo.ubicacion),
        joinedload(Equipo.proveedor_consignacion),
        joinedload(Equipo.recibido_por),
        joinedload(Equipo.verificado_por),
    )
    if sucursal_id is not None:
        consulta = consulta.filter(Equipo.ubicacion_id == sucursal_id)
    if estado is not None:
        consulta = consulta.filter(Equipo.estado == estado.value)
    if busqueda and busqueda.strip():
        texto = busqueda.strip()
        consulta = consulta.filter(
            or_(
                Equipo.serial.ilike(f"%{texto.upper()}%"),
                Equipo.modelo.ilike(f"%{texto}%"),
                Equipo.configuracion.ilike(f"%{texto}%"),
            )
        )

    equipos = consulta.order_by(Equipo.id.desc()).all()
    return sanear_respuesta_costos(
        [serializar_equipo(e, incluir_costos) for e in equipos],
        usuario_actual.rol,
    )


@enrutador.get("/inventario/kardex")
def consultar_kardex_componentes(
    sucursal_id: int | None = Query(default=None),
    articulo_id: int | None = Query(default=None),
    tipo: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    from app.utils.permisos import usuario_tiene_permiso

    incluir_costos = puede_ver_costos(usuario_actual.rol) or usuario_tiene_permiso(
        usuario_actual, "ver_costos_margenes", modo="ver"
    )

    consulta_saldos = (
        bd.query(
            MovimientoInventario.articulo_id,
            MovimientoInventario.sucursal_id,
            func.coalesce(func.sum(MovimientoInventario.cantidad), 0).label("stock"),
        )
        .filter(
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.articulo_id.isnot(None),
        )
        .group_by(MovimientoInventario.articulo_id, MovimientoInventario.sucursal_id)
    )
    if sucursal_id is not None:
        consulta_saldos = consulta_saldos.filter(MovimientoInventario.sucursal_id == sucursal_id)
    if articulo_id is not None:
        consulta_saldos = consulta_saldos.filter(MovimientoInventario.articulo_id == articulo_id)

    articulos_map = {
        a.id: a
        for a in bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .all()
    }
    sucursales_map = {s.id: s for s in bd.query(Sucursal).all()}

    tipo_filtro = (tipo or "").strip().upper()
    q_filtro = (busqueda or "").strip().lower()

    saldos = []
    for art_id, suc_id, stock in consulta_saldos.all():
        art = articulos_map.get(art_id)
        suc = sucursales_map.get(suc_id)
        if tipo_filtro and (not art or (art.tipo or "").upper() != tipo_filtro):
            continue
        if q_filtro:
            texto = f"{art.sku if art else ''} {art.descripcion if art else ''} {art.categoria if art else ''} {suc.nombre if suc else ''}".lower()
            if q_filtro not in texto:
                continue
        precio_vig = art.precios[0] if art and art.precios else None
        fila_saldo: dict[str, Any] = {
            "articulo_id": art_id,
            "sku": art.sku if art else "",
            "descripcion": art.descripcion if art else "",
            "tipo": art.tipo if art else "COMPONENTE",
            "categoria": art.categoria if art else "General",
            "precio_promo_usd": redondear_usd(precio_vig.precio_promo_usd) if precio_vig else 0.0,
            "precio_regular_usd": (
                redondear_usd(precio_vig.precio_regular_fijo_usd)
                if precio_vig and precio_vig.precio_regular_fijo_usd is not None
                else None
            ),
            "sucursal_id": suc_id,
            "sucursal": suc.nombre if suc else "",
            "stock_actual": int(stock),
        }
        if incluir_costos and precio_vig is not None and precio_vig.costo_referencia_usd is not None:
            fila_saldo["costo_referencia_usd"] = redondear_usd(precio_vig.costo_referencia_usd)
        saldos.append(fila_saldo)

    saldos.sort(key=lambda s: (s["sucursal"], s["tipo"], s["descripcion"]))

    consulta_movs = (
        bd.query(MovimientoInventario)
        .options(
            joinedload(MovimientoInventario.articulo),
            joinedload(MovimientoInventario.sucursal),
            joinedload(MovimientoInventario.usuario),
        )
        .filter(MovimientoInventario.equipo_id.is_(None))
    )
    if sucursal_id is not None:
        consulta_movs = consulta_movs.filter(MovimientoInventario.sucursal_id == sucursal_id)
    if articulo_id is not None:
        consulta_movs = consulta_movs.filter(MovimientoInventario.articulo_id == articulo_id)

    movimientos = []
    for m in consulta_movs.order_by(MovimientoInventario.fecha.desc(), MovimientoInventario.id.desc()).limit(100).all():
        item: dict[str, Any] = {
            "id": m.id,
            "fecha": m.fecha.isoformat(),
            "tipo": m.tipo,
            "sku": m.articulo.sku if m.articulo else None,
            "descripcion": m.articulo.descripcion if m.articulo else None,
            "sucursal": m.sucursal.nombre if m.sucursal else None,
            "cantidad": m.cantidad,
            "documento_ref": m.documento_ref,
            "motivo": m.motivo,
            "usuario": m.usuario.nombre if m.usuario else None,
        }
        if incluir_costos:
            item["costo_unitario_usd"] = redondear_usd(m.costo_unitario_usd)
        movimientos.append(item)

    if incluir_costos:
        return {"saldos": saldos, "movimientos": movimientos}
    return sanear_respuesta_costos({"saldos": saldos, "movimientos": movimientos}, usuario_actual.rol)


from pydantic import BaseModel as _BaseModelLog, Field as _FieldLog


class EditarStockComponenteEntrada(_BaseModelLog):
    articulo_id: int
    sucursal_id: int
    nuevo_stock: int = _FieldLog(ge=0)
    motivo: str = _FieldLog(default="Ajuste manual de stock desde Inventario", min_length=3, max_length=300)


@enrutador.patch("/inventario/componentes/stock")
def editar_stock_componente_directo(
    datos: EditarStockComponenteEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    articulo = (
        bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .filter(CatalogoArticulo.id == datos.articulo_id)
        .first()
    )
    if articulo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artículo no encontrado en el catálogo.")
    sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
    if sucursal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sucursal no encontrada.")

    actual = calcular_stock_componente(bd, datos.articulo_id, datos.sucursal_id)
    delta = int(datos.nuevo_stock) - int(actual)
    if delta == 0:
        return {
            "articulo_id": articulo.id,
            "sku": articulo.sku,
            "descripcion": articulo.descripcion,
            "sucursal_id": sucursal.id,
            "sucursal": sucursal.nombre,
            "stock_anterior": actual,
            "stock_actual": actual,
            "delta": 0,
            "mensaje": "El stock ya coincide con la cantidad indicada.",
        }

    tipo_mov = (
        TipoMovimientoInventario.AJUSTE_POSITIVO.value
        if delta > 0
        else TipoMovimientoInventario.AJUSTE_NEGATIVO.value
    )
    precio_vig = articulo.precios[0] if articulo.precios else None
    costo_ref = (
        precio_vig.costo_referencia_usd
        if precio_vig and precio_vig.costo_referencia_usd is not None
        else Decimal("0")
    )
    bd.add(
        MovimientoInventario(
            tipo=tipo_mov,
            articulo_id=articulo.id,
            equipo_id=None,
            sucursal_id=sucursal.id,
            cantidad=delta,
            costo_unitario_usd=costo_ref,
            documento_ref=f"ADJ-STK-{articulo.sku}",
            motivo=datos.motivo.strip(),
            usuario_id=usuario_actual.id,
        )
    )
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="EDITAR_STOCK_COMPONENTE",
        entidad_id=f"{articulo.sku}@SUC-{sucursal.id}",
        detalle_anterior={"stock_actual": actual, "sucursal": sucursal.nombre},
        detalle_nuevo={"stock_actual": datos.nuevo_stock, "delta": delta, "motivo": datos.motivo.strip()},
    )
    bd.commit()
    return {
        "articulo_id": articulo.id,
        "sku": articulo.sku,
        "descripcion": articulo.descripcion,
        "sucursal_id": sucursal.id,
        "sucursal": sucursal.nombre,
        "stock_anterior": actual,
        "stock_actual": datos.nuevo_stock,
        "delta": delta,
        "mensaje": f"Stock de {articulo.descripcion} en {sucursal.nombre} actualizado de {actual} a {datos.nuevo_stock}.",
    }


@enrutador_inventario.get("/trazabilidad/{serial}")
@enrutador.get("/trazabilidad/{serial}")
def obtener_trazabilidad_serial(
    serial: str,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    from app.modelos_admin_finanzas import AuditoriaSistema
    from app.modelos_contabilidad import ComponenteInstaladoEquipo as EquipoComponenteInstalado
    from app.modelos_finanzas import Venta, VentaDetalle
    from app.modelos_operaciones import DevolucionGarantia
    from app.modelos_taller import CasoPostventa, Preparacion, PreparacionComponente

    serial_norm = normalizar_serial(serial)
    incluir_costos = puede_ver_costos(usuario_actual.rol)

    equipo = (
        bd.query(Equipo)
        .options(
            joinedload(Equipo.articulo),
            joinedload(Equipo.compra).joinedload(Compra.proveedor),
            joinedload(Equipo.guia),
            joinedload(Equipo.ubicacion),
            joinedload(Equipo.recibido_por),
            joinedload(Equipo.verificado_por),
        )
        .filter(Equipo.serial == serial_norm)
        .first()
    )
    if equipo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No existe ningún equipo registrado con el serial '{serial_norm}'.",
        )

    movimientos = (
        bd.query(MovimientoInventario)
        .options(
            joinedload(MovimientoInventario.sucursal),
            joinedload(MovimientoInventario.usuario),
        )
        .filter(MovimientoInventario.equipo_id == equipo.id)
        .order_by(MovimientoInventario.fecha.asc(), MovimientoInventario.id.asc())
        .all()
    )

    linea_tiempo = []
    for m in movimientos:
        evento: dict[str, Any] = {
            "fecha": m.fecha.isoformat(),
            "tipo": m.tipo,
            "sucursal": m.sucursal.nombre if m.sucursal else None,
            "documento_ref": m.documento_ref,
            "motivo": m.motivo,
            "usuario": m.usuario.nombre if m.usuario else None,
        }
        if incluir_costos:
            evento["costo_unitario_usd"] = redondear_usd(m.costo_unitario_usd)
        linea_tiempo.append(evento)

    # 1. Compra Internacional / Origen
    compra_info: dict[str, Any] | None = None
    if equipo.compra is not None:
        c = equipo.compra
        compra_info = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "fecha": c.fecha.isoformat() if c.fecha else None,
            "tipo_compra": c.tipo_compra,
            "origen": c.origen,
            "proveedor": c.proveedor.nombre if c.proveedor else "Sin proveedor",
            "factura_orden": c.factura_orden or "",
            "descripcion_lote": getattr(c, "descripcion_lote", "") or c.nota or "",
            "cantidad_esperada": int(getattr(c, "cantidad_esperada", 0) or 0),
        }
        if incluir_costos:
            compra_info["monto_mercancia_usd"] = redondear_usd(c.monto_mercancia_usd)
            compra_info["taxes_usd"] = redondear_usd(getattr(c, "taxes_usd", Decimal("0")) or Decimal("0"))
            compra_info["envio_miami_usd"] = redondear_usd(getattr(c, "envio_miami_usd", Decimal("0")) or Decimal("0"))
            compra_info["subtotal_miami_usd"] = redondear_usd(
                getattr(c, "subtotal_miami_usd", Decimal("0")) or Decimal("0")
            )
            compra_info["gastos_envio_venezuela_usd"] = redondear_usd(
                (getattr(c, "gastos_envio_venezuela_usd", Decimal("0")) or Decimal("0"))
                + (c.envio_usd or Decimal("0"))
                + (getattr(c, "aduana_usd", Decimal("0")) or Decimal("0"))
            )

    # 2. Recepción
    primer_costo = (
        equipo.primer_costo_usd
        if (getattr(equipo, "primer_costo_usd", None) or Decimal("0")) > Decimal("0")
        else (equipo.costo_compra_usd + equipo.costo_flete_usd)
    )
    recepcion_info: dict[str, Any] = {
        "fecha_recepcion": equipo.fecha_recepcion.isoformat() if equipo.fecha_recepcion else None,
        "ubicacion": equipo.ubicacion.nombre if equipo.ubicacion else None,
        "recibido_por": equipo.recibido_por.nombre if equipo.recibido_por else None,
        "condicion_llegada": getattr(equipo, "condicion_llegada", "BUENO") or "BUENO",
        "incluye_cargador": bool(getattr(equipo, "incluye_cargador", True)),
        "observaciones_llegada": getattr(equipo, "observaciones_llegada", "") or equipo.nota or "",
        "proceso_inicial": getattr(equipo, "proceso_inicial", "") or equipo.estado,
    }
    if incluir_costos:
        recepcion_info["primer_costo_usd"] = redondear_usd(primer_costo)

    # 3. Historial de Procesos (Movimientos + Auditoría)
    auditorias = (
        bd.query(AuditoriaSistema)
        .filter(AuditoriaSistema.entidad_id == equipo.serial)
        .order_by(AuditoriaSistema.id.asc())
        .all()
    )
    historial_procesos: list[dict[str, Any]] = [
        {
            "fecha": m.fecha.isoformat(),
            "evento": m.tipo,
            "usuario": m.usuario.nombre if m.usuario else None,
            "sucursal": m.sucursal.nombre if m.sucursal else None,
            "notas": m.motivo,
        }
        for m in movimientos
    ]
    for aud in auditorias:
        ts_aud = getattr(aud, "fecha", None) or getattr(aud, "fecha_hora", None) or getattr(aud, "creado_en", None)
        historial_procesos.append(
            {
                "fecha": ts_aud.isoformat() if ts_aud else None,
                "evento": aud.accion,
                "usuario": aud.usuario_nombre,
                "sucursal": None,
                "notas": getattr(aud, "detalle_nuevo_json", "") or "",
            }
        )
    historial_procesos.sort(key=lambda x: str(x.get("fecha") or ""))

    # 4. Preparación y Desglose de Costo Final (componentes + comisión)
    componentes_inst = (
        bd.query(EquipoComponenteInstalado)
        .options(
            joinedload(EquipoComponenteInstalado.articulo),
            joinedload(EquipoComponenteInstalado.instalado_por),
        )
        .filter(EquipoComponenteInstalado.equipo_id == equipo.id)
        .order_by(EquipoComponenteInstalado.id.asc())
        .all()
    )
    preparaciones = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(Preparacion.equipo_id == equipo.id)
        .order_by(Preparacion.fecha.asc(), Preparacion.id.asc())
        .all()
    )
    componentes_lista: list[dict[str, Any]] = []
    articulos_comp_vistos: set[int] = set()
    total_comp_usd = Decimal("0.00")
    for ci in componentes_inst:
        if ci.articulo_id is not None:
            if ci.articulo_id in articulos_comp_vistos:
                continue
            articulos_comp_vistos.add(ci.articulo_id)
        sub = (ci.costo_unitario_usd or Decimal("0")) * Decimal(ci.cantidad or 1)
        total_comp_usd += sub
        ts_ci = getattr(ci, "creado_en", None) or getattr(ci, "fecha", None)
        fila_c: dict[str, Any] = {
            "sku": ci.articulo.sku if ci.articulo else None,
            "descripcion": ci.articulo.descripcion if ci.articulo else "Componente",
            "cantidad": ci.cantidad,
            "fecha": ts_ci.isoformat() if ts_ci else None,
            "tecnico": ci.instalado_por.nombre if ci.instalado_por else None,
        }
        if incluir_costos:
            fila_c["costo_unitario_usd"] = redondear_usd(ci.costo_unitario_usd)
            fila_c["costo_total_usd"] = redondear_usd(sub)
        componentes_lista.append(fila_c)

    for pr in preparaciones:
        for pc in pr.componentes:
            if pc.articulo_id is not None:
                if pc.articulo_id in articulos_comp_vistos:
                    continue
                articulos_comp_vistos.add(pc.articulo_id)
            sub = (pc.costo_unitario_snapshot_usd or Decimal("0")) * Decimal(pc.cantidad or 1)
            total_comp_usd += sub
            fila_pc: dict[str, Any] = {
                "sku": pc.articulo.sku if pc.articulo else None,
                "descripcion": pc.articulo.descripcion if pc.articulo else "Componente",
                "cantidad": pc.cantidad,
                "fecha": pr.fecha.isoformat() if pr.fecha else None,
                "tecnico": pr.tecnico.nombre if pr.tecnico else None,
            }
            if incluir_costos:
                fila_pc["costo_unitario_usd"] = redondear_usd(pc.costo_unitario_snapshot_usd)
                fila_pc["costo_total_usd"] = redondear_usd(sub)
            componentes_lista.append(fila_pc)

    comision_prep = getattr(equipo, "comision_preparacion_usd", Decimal("0")) or Decimal("0")
    if comision_prep == Decimal("0") and preparaciones:
        comision_prep = sum((p.pago_tecnico_usd or Decimal("0") for p in preparaciones), Decimal("0.00"))
    costo_calculado_componentes = (primer_costo + total_comp_usd + comision_prep).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    costo_final_calc = (
        costo_calculado_componentes
        if (total_comp_usd > Decimal("0") or comision_prep > Decimal("0"))
        else (
            equipo.costo_final_usd
            if (getattr(equipo, "costo_final_usd", None) or Decimal("0")) > Decimal("0")
            else primer_costo
        )
    )

    # Incluir preparación registrada por Carga Masiva (28 cols) si existe fecha_revision_tecnica o tecnico_revision
    fecha_rev_tec = getattr(equipo, "fecha_revision_tecnica", None)
    tecnico_rev = (getattr(equipo, "tecnico_revision", None) or "").strip()
    obs_tec = (getattr(equipo, "observaciones_tecnico", None) or "").strip()
    bat_salud = (getattr(equipo, "bateria_salud_real", None) or "").strip()
    tiene_prep_masiva = bool(fecha_rev_tec or tecnico_rev)
    fechas_prep_db = {p.fecha for p in preparaciones if p.fecha}
    mostrar_prep_masiva = tiene_prep_masiva and (
        not preparaciones or (fecha_rev_tec is not None and fecha_rev_tec not in fechas_prep_db)
    )

    if mostrar_prep_masiva:
        fecha_iso_prep = (
            f"{fecha_rev_tec.isoformat()}T12:00:00"
            if fecha_rev_tec
            else (equipo.creado_en.isoformat() if equipo.creado_en else "")
        )
        partes_nota_prep = [
            f"Preparación técnica (Carga Masiva) · Estado: {equipo.estado}",
            f"Specs: {equipo.configuracion}" if equipo.configuracion else "",
            f"Batería: {bat_salud}" if bat_salud else "",
            f"Obs: {obs_tec}" if obs_tec else "",
        ]
        motivo_prep = " | ".join(p for p in partes_nota_prep if p)
        ya_en_movs = any(
            (m.documento_ref or "").upper() == "CARGA-MASIVA-PREP" for m in movimientos
        )
        if not ya_en_movs:
            linea_tiempo.append(
                {
                    "fecha": fecha_iso_prep,
                    "tipo": "PREPARACION",
                    "sucursal": equipo.ubicacion.nombre if equipo.ubicacion else None,
                    "documento_ref": "CARGA-MASIVA-PREP",
                    "motivo": motivo_prep,
                    "usuario": tecnico_rev or "Técnico",
                }
            )
            linea_tiempo.sort(key=lambda x: str(x.get("fecha") or ""))
            historial_procesos.append(
                {
                    "fecha": fecha_iso_prep,
                    "evento": "PREPARACION_MASIVA",
                    "usuario": tecnico_rev or "Técnico",
                    "sucursal": equipo.ubicacion.nombre if equipo.ubicacion else None,
                    "notas": motivo_prep,
                }
            )
            historial_procesos.sort(key=lambda x: str(x.get("fecha") or ""))

    preparacion_info: dict[str, Any] = {
        "componentes_agregados": componentes_lista,
        "cantidad_preparaciones": len(preparaciones) + (1 if mostrar_prep_masiva else 0),
        "estado_actual": equipo.estado,
        "tecnico_revision": tecnico_rev or (preparaciones[-1].tecnico.nombre if preparaciones and preparaciones[-1].tecnico else None),
        "fecha_revision_tecnica": fecha_rev_tec.isoformat() if fecha_rev_tec else (preparaciones[-1].fecha.isoformat() if preparaciones and preparaciones[-1].fecha else None),
        "observaciones_tecnico": obs_tec or (preparaciones[-1].nota if preparaciones else ""),
    }
    if incluir_costos:
        preparacion_info["primer_costo_usd"] = redondear_usd(primer_costo)
        preparacion_info["total_componentes_usd"] = redondear_usd(total_comp_usd)
        preparacion_info["comision_preparacion_usd"] = redondear_usd(comision_prep)
        preparacion_info["costo_final_usd"] = redondear_usd(costo_final_calc)

    # 5. Traslados entre almacén/taller y tiendas
    traslados_det = (
        bd.query(TrasladoDetalle)
        .options(
            joinedload(TrasladoDetalle.traslado).joinedload(Traslado.origen),
            joinedload(TrasladoDetalle.traslado).joinedload(Traslado.destino),
        )
        .filter(TrasladoDetalle.equipo_id == equipo.id)
        .order_by(TrasladoDetalle.id.asc())
        .all()
    )
    traslados_lista = [
        {
            "numero_traslado": td.traslado.numero_traslado,
            "fecha_envio": td.traslado.fecha_envio.isoformat() if td.traslado.fecha_envio else None,
            "fecha_recepcion": td.traslado.fecha_recepcion.isoformat() if td.traslado.fecha_recepcion else None,
            "origen": td.traslado.origen.nombre if td.traslado.origen else None,
            "destino": td.traslado.destino.nombre if td.traslado.destino else None,
            "estado": td.traslado.estado,
        }
        for td in traslados_det
        if td.traslado is not None
    ]

    # 6. Venta y Ganancia Real (vs Costo Final)
    det_venta = (
        bd.query(VentaDetalle)
        .options(
            joinedload(VentaDetalle.venta).joinedload(Venta.sucursal),
            joinedload(VentaDetalle.venta).joinedload(Venta.asesor),
            joinedload(VentaDetalle.venta).joinedload(Venta.cliente),
        )
        .join(Venta, Venta.id == VentaDetalle.venta_id)
        .filter(VentaDetalle.equipo_id == equipo.id, Venta.estado != "ANULADA")
        .order_by(Venta.id.desc())
        .first()
    )
    venta_info: dict[str, Any] | None = None
    if det_venta is not None and det_venta.venta is not None:
        from app.modelos import CatalogoPrecio as _CatPreTraz
        from app.modelos_admin_finanzas import NominaEmpleado as _NomEmpTraz
        from app.servicios.nomina_calculo import resolver_porcentaje_comision_venta

        v = det_venta.venta
        # 6a. Detectar cargador(es) entregados en la misma venta (si no estaban ya en componentes instalados)
        ya_tiene_cargador_en_comp = any(
            "cargador" in (c.get("descripcion") or "").lower()
            or "carg-" in (c.get("sku") or "").lower()
            for c in componentes_lista
        )
        if not ya_tiene_cargador_en_comp:
            cant_equipos_en_venta = (
                bd.query(func.count(VentaDetalle.id))
                .filter(VentaDetalle.venta_id == v.id, VentaDetalle.equipo_id.isnot(None))
                .scalar()
                or 1
            )
            otras_lineas = (
                bd.query(VentaDetalle)
                .options(joinedload(VentaDetalle.articulo))
                .filter(
                    VentaDetalle.venta_id == v.id,
                    VentaDetalle.equipo_id.is_(None),
                )
                .all()
            )
            costo_cargador_venta = Decimal("0.00")
            for ol in otras_lineas:
                sku_ol = (ol.articulo.sku if ol.articulo else "") or ""
                cat_ol = (ol.articulo.categoria if ol.articulo else "") or ""
                desc_ol = (
                    (ol.articulo.descripcion if ol.articulo else "")
                    or getattr(ol, "descripcion", "")
                    or ""
                )
                blob_ol = f"{sku_ol} {cat_ol} {desc_ol}".lower()
                if "cargador" in blob_ol or "charger" in blob_ol or "carg-" in blob_ol:
                    sub_ol = Decimal(str(getattr(ol, "costo_total_snapshot_usd", 0) or 0))
                    if sub_ol <= Decimal("0.00") and ol.articulo_id is not None:
                        pre_art = (
                            bd.query(_CatPreTraz)
                            .filter(_CatPreTraz.articulo_id == ol.articulo_id)
                            .order_by(_CatPreTraz.fecha_vigencia.desc(), _CatPreTraz.id.desc())
                            .first()
                        )
                        if pre_art and pre_art.costo_referencia_usd:
                            sub_ol = Decimal(str(pre_art.costo_referencia_usd)) * Decimal(ol.cantidad or 1)
                    if sub_ol > Decimal("0.00"):
                        parte_eq = (sub_ol / Decimal(max(1, int(cant_equipos_en_venta)))).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                        costo_cargador_venta += parte_eq
                        fila_carg_vta: dict[str, Any] = {
                            "sku": sku_ol or "CARGADOR",
                            "descripcion": f"{desc_ol} (cargador en venta {v.numero_venta})",
                            "cantidad": 1,
                            "fecha": v.fecha.isoformat() if v.fecha else None,
                            "tecnico": v.asesor.nombre if v.asesor else None,
                        }
                        if incluir_costos:
                            fila_carg_vta["costo_unitario_usd"] = redondear_usd(parte_eq)
                            fila_carg_vta["costo_total_usd"] = redondear_usd(parte_eq)
                        componentes_lista.append(fila_carg_vta)

            if costo_cargador_venta > Decimal("0.00"):
                total_comp_usd += costo_cargador_venta
                costo_final_calc = Decimal(costo_final_calc) + costo_cargador_venta
                if incluir_costos:
                    preparacion_info["total_componentes_usd"] = redondear_usd(total_comp_usd)
                    preparacion_info["costo_final_usd"] = redondear_usd(costo_final_calc)

        precio_vta = Decimal(
            str(
                det_venta.precio_pactado_usd
                if det_venta.precio_pactado_usd is not None
                else det_venta.precio_promo_usd
            )
        )

        # 6b. Comisión automática por venta de la asesora (según ficha NominaEmpleado y origen PASILLO/LEAD)
        com_venta_pct = Decimal("0.00")
        com_venta_usd = Decimal("0.00")
        if v.asesor_id is not None and precio_vta > Decimal("0.00"):
            emp_as = (
                bd.query(_NomEmpTraz)
                .filter(_NomEmpTraz.usuario_id == v.asesor_id)
                .first()
            )
            com_venta_pct = resolver_porcentaje_comision_venta(
                emp_as, getattr(v, "origen_venta", "PASILLO") or "PASILLO"
            )
            com_venta_usd = (precio_vta * com_venta_pct / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        costo_total_con_com = (Decimal(costo_final_calc) + com_venta_usd).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        venta_info = {
            "venta_id": v.id,
            "numero_venta": v.numero_venta,
            "fecha": v.fecha.isoformat() if v.fecha else None,
            "sede": v.sucursal.nombre if v.sucursal else None,
            "asesor": v.asesor.nombre if v.asesor else "Tienda",
            "cliente": v.cliente.nombre if v.cliente else "Cliente general",
            "precio_venta_usd": redondear_usd(precio_vta),
            "estado": v.estado,
        }
        if incluir_costos:
            venta_info["costo_final_usd"] = redondear_usd(costo_final_calc)
            venta_info["comision_venta_pct"] = float(com_venta_pct)
            venta_info["comision_venta_asesora_usd"] = redondear_usd(com_venta_usd)
            venta_info["costo_total_con_comision_usd"] = redondear_usd(costo_total_con_com)
            venta_info["ganancia_real_usd"] = redondear_usd(precio_vta - costo_total_con_com)

    # 7. Incidentes Futuros (Post-venta: Garantías, Servicio Técnico y Devoluciones)
    casos = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.tecnico))
        .filter(
            (CasoPostventa.equipo_id == equipo.id)
            | (func.upper(CasoPostventa.serial_o_codigo) == equipo.serial.upper())
        )
        .order_by(CasoPostventa.id.asc())
        .all()
    )
    devoluciones = (
        bd.query(DevolucionGarantia)
        .filter(
            (DevolucionGarantia.equipo_origen_id == equipo.id)
            | (DevolucionGarantia.equipo_destino_id == equipo.id)
        )
        .order_by(DevolucionGarantia.id.asc())
        .all()
    )
    incidentes_lista: list[dict[str, Any]] = []
    for cp in casos:
        f_cp = getattr(cp, "fecha_ingreso", None) or getattr(cp, "creado_en", None)
        incidentes_lista.append(
            {
                "origen": "POSTVENTA",
                "codigo": getattr(cp, "codigo", None) or getattr(cp, "numero_caso", f"CASO-{cp.id}"),
                "tipo": cp.tipo,
                "fecha": f_cp.isoformat()[:10] if f_cp else None,
                "falla_reportada": getattr(cp, "falla_reportada", "") or "",
                "tecnico": cp.tecnico.nombre if cp.tecnico else None,
                "estado": cp.estado,
                "resolucion": getattr(cp, "diagnostico", "") or getattr(cp, "nota", "") or "",
            }
        )
    for dv in devoluciones:
        incidentes_lista.append(
            {
                "origen": "DEVOLUCION_GARANTIA",
                "codigo": dv.numero_documento,
                "tipo": dv.escenario,
                "fecha": dv.creado_en.date().isoformat() if dv.creado_en else None,
                "falla_reportada": dv.motivo or "",
                "tecnico": None,
                "estado": dv.estado,
                "resolucion": dv.observaciones or "",
            }
        )

    return sanear_respuesta_costos(
        {
            "equipo": serializar_equipo(equipo, incluir_costos),
            "compra_internacional": compra_info,
            "recepcion": recepcion_info,
            "historial_procesos": historial_procesos,
            "preparacion": preparacion_info,
            "traslados": traslados_lista,
            "venta": venta_info,
            "incidentes_postventa": incidentes_lista,
            "linea_tiempo": linea_tiempo,
        },
        usuario_actual.rol,
    )


@enrutador.get("/ajustes")
def listar_ajustes(
    estado: EstadoAjusteInventario | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    consulta = bd.query(AjusteInventario).options(
        joinedload(AjusteInventario.sucursal),
        joinedload(AjusteInventario.equipo),
        joinedload(AjusteInventario.articulo),
        joinedload(AjusteInventario.solicitado_por),
        joinedload(AjusteInventario.revisado_por),
    )
    if estado is not None:
        consulta = consulta.filter(AjusteInventario.estado == estado.value)

    filas = consulta.order_by(AjusteInventario.id.desc()).all()
    return [
        {
            "id": a.id,
            "numero_ajuste": a.numero_ajuste,
            "sucursal_id": a.sucursal_id,
            "sucursal": a.sucursal.nombre if a.sucursal else None,
            "tipo": a.tipo,
            "equipo_id": a.equipo_id,
            "serial": a.equipo.serial if a.equipo else None,
            "articulo_id": a.articulo_id,
            "sku": a.articulo.sku if a.articulo else None,
            "cantidad": a.cantidad,
            "motivo": a.motivo,
            "estado": a.estado,
            "solicitado_por": a.solicitado_por.nombre if a.solicitado_por else None,
            "revisado_por": a.revisado_por.nombre if a.revisado_por else None,
            "fecha_revision": a.fecha_revision.isoformat() if a.fecha_revision else None,
            "comentario_revision": a.comentario_revision,
            "creado_en": a.creado_en.isoformat(),
        }
        for a in filas
    ]


@enrutador.post("/ajustes", status_code=status.HTTP_201_CREATED)
def crear_ajuste_inventario(
    datos: AjusteCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_SOLICITAR_AJUSTE)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if datos.tipo == TipoAjusteInventario.BAJA_EQUIPO and datos.equipo_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Para BAJA_EQUIPO debes indicar el equipo_id.",
        )
    if datos.tipo != TipoAjusteInventario.BAJA_EQUIPO and datos.articulo_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Para correcciones de stock debes indicar el articulo_id.",
        )

    numero_ajuste = generar_correlativo(bd, AjusteInventario, AjusteInventario.numero_ajuste, "AJU")
    ajuste = AjusteInventario(
        numero_ajuste=numero_ajuste,
        sucursal_id=datos.sucursal_id,
        tipo=datos.tipo.value,
        equipo_id=datos.equipo_id,
        articulo_id=datos.articulo_id,
        cantidad=datos.cantidad,
        motivo=datos.motivo.strip(),
        estado=EstadoAjusteInventario.PENDIENTE.value,
        solicitado_por_id=usuario_actual.id,
    )
    bd.add(ajuste)
    bd.commit()
    bd.refresh(ajuste)
    return {
        "id": ajuste.id,
        "numero_ajuste": ajuste.numero_ajuste,
        "estado": ajuste.estado,
    }


@enrutador.patch("/ajustes/{ajuste_id}/revisar")
def revisar_ajuste_inventario(
    ajuste_id: int,
    datos: AjusteRevisarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ajuste = (
        bd.query(AjusteInventario)
        .options(joinedload(AjusteInventario.equipo))
        .filter(AjusteInventario.id == ajuste_id)
        .first()
    )
    if ajuste is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ajuste no encontrado.")
    if ajuste.estado != EstadoAjusteInventario.PENDIENTE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Este ajuste ya fue procesado (estado actual: {ajuste.estado}).",
        )

    ajuste.estado = datos.decision
    ajuste.revisado_por_id = usuario_actual.id
    ajuste.fecha_revision = datetime.now(timezone.utc)
    ajuste.comentario_revision = datos.comentario.strip()

    if datos.decision == EstadoAjusteInventario.APROBADO.value:
        if ajuste.tipo == TipoAjusteInventario.BAJA_EQUIPO.value and ajuste.equipo is not None:
            ajuste.equipo.estado = EstadoEquipo.CEMENTERIO.value
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.BAJA.value,
                    articulo_id=ajuste.equipo.articulo_id,
                    equipo_id=ajuste.equipo.id,
                    sucursal_id=ajuste.sucursal_id,
                    cantidad=-1,
                    costo_unitario_usd=ajuste.equipo.costo_compra_usd,
                    documento_ref=ajuste.numero_ajuste,
                    motivo=f"Baja aprobada por Dirección: {ajuste.motivo}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif ajuste.articulo_id is not None:
            es_positivo = ajuste.tipo == TipoAjusteInventario.CORRECCION_MAS.value
            delta = ajuste.cantidad if es_positivo else -ajuste.cantidad
            tipo_mov = (
                TipoMovimientoInventario.AJUSTE_POSITIVO.value
                if es_positivo
                else TipoMovimientoInventario.AJUSTE_NEGATIVO.value
            )
            bd.add(
                MovimientoInventario(
                    tipo=tipo_mov,
                    articulo_id=ajuste.articulo_id,
                    equipo_id=None,
                    sucursal_id=ajuste.sucursal_id,
                    cantidad=delta,
                    costo_unitario_usd=Decimal("0"),
                    documento_ref=ajuste.numero_ajuste,
                    motivo=f"Ajuste aprobado por Dirección: {ajuste.motivo}",
                    usuario_id=usuario_actual.id,
                )
            )

    bd.commit()
    return {
        "id": ajuste.id,
        "numero_ajuste": ajuste.numero_ajuste,
        "estado": ajuste.estado,
        "revisado_por": usuario_actual.nombre,
    }


# ---------------- Cambio de Estado Individual y Masivo, Plantillas e Importación Atómica ----------------

ROLES_CAMBIO_ESTADO_EQUIPO: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.LIDER.value,
    RolUsuario.TECNICO.value,
    RolUsuario.ENCARGADO.value,
)


def _aplicar_cambio_estado_equipos(
    bd: Session,
    usuario_actual: Usuario,
    equipos: list[Equipo],
    nuevo_estado: EstadoEquipo,
    motivo: str,
    sucursal_id: int | None,
    documento_ref: str,
) -> dict[str, Any]:
    if nuevo_estado == EstadoEquipo.VENDIDO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede asignar manualmente el estado VENDIDO. Registra la operación desde Ventas/POS.",
        )

    if sucursal_id is not None:
        sucursal_dest = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if sucursal_dest is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La sucursal indicada no existe.",
            )
        if (
            usuario_actual.rol == RolUsuario.ENCARGADO.value
            and usuario_actual.sucursal_id is not None
            and sucursal_id != usuario_actual.sucursal_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Un Encargado solo puede asignar equipos dentro de su propia sucursal.",
            )

    motivo_limpio = motivo.strip() or "Actualización operativa de estado"
    ahora_caracas = datetime.now(ZoneInfo("America/Caracas")).isoformat()
    seriales_actualizados: list[str] = []
    equipos_actualizados: list[dict[str, Any]] = []

    for eq in equipos:
        if eq.estado == EstadoEquipo.VENDIDO.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El equipo '{eq.serial}' ya está VENDIDO y solo puede cambiar de estado mediante una devolución/garantía.",
            )
        if (
            usuario_actual.rol == RolUsuario.ENCARGADO.value
            and usuario_actual.sucursal_id is not None
            and eq.ubicacion_id != usuario_actual.sucursal_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"No tienes permisos para modificar el equipo '{eq.serial}' de otra sucursal.",
            )

        estado_anterior = eq.estado
        ubicacion_anterior = eq.ubicacion_id
        eq.estado = nuevo_estado.value
        if (
            estado_anterior == EstadoEquipo.EN_TRANSITO.value
            and nuevo_estado.value != EstadoEquipo.EN_TRANSITO.value
        ):
            if eq.fecha_recepcion is None:
                eq.fecha_recepcion = datetime.now(ZoneInfo("America/Caracas")).date()
            if eq.recibido_por_id is None:
                eq.recibido_por_id = usuario_actual.id
        if sucursal_id is not None:
            eq.ubicacion_id = sucursal_id

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=eq.articulo_id,
                equipo_id=eq.id,
                sucursal_id=eq.ubicacion_id,
                cantidad=0,
                costo_unitario_usd=Decimal("0"),
                documento_ref=documento_ref,
                motivo=f"Cambio de estado {estado_anterior} -> {nuevo_estado.value}: {motivo_limpio}",
                usuario_id=usuario_actual.id,
            )
        )
        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="INVENTARIO",
            accion="CAMBIAR_ESTADO_EQUIPO",
            entidad_id=eq.serial,
            detalle_anterior={
                "equipo_id": eq.id,
                "serial": eq.serial,
                "estado": estado_anterior,
                "ubicacion_id": ubicacion_anterior,
            },
            detalle_nuevo={
                "equipo_id": eq.id,
                "serial": eq.serial,
                "estado": nuevo_estado.value,
                "ubicacion_id": eq.ubicacion_id,
                "motivo": motivo_limpio,
                "fecha_hora_caracas": ahora_caracas,
            },
        )
        seriales_actualizados.append(eq.serial)
        equipos_actualizados.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "estado_anterior": estado_anterior,
                "estado": eq.estado,
                "ubicacion_id": eq.ubicacion_id,
            }
        )

    bd.commit()
    return {
        "actualizados": len(seriales_actualizados),
        "nuevo_estado": nuevo_estado.value,
        "usuario": usuario_actual.nombre,
        "fecha_hora_caracas": ahora_caracas,
        "seriales": seriales_actualizados,
        "equipos": equipos_actualizados,
    }


@enrutador.patch("/equipos/{equipo_id}/estado")
@enrutador_inventario.patch("/equipos/{equipo_id}/estado")
def cambiar_estado_equipo_individual(
    equipo_id: int,
    datos: EquipoEstadoIndividualEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_CAMBIO_ESTADO_EQUIPO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El equipo indicado no existe.",
        )
    return _aplicar_cambio_estado_equipos(
        bd=bd,
        usuario_actual=usuario_actual,
        equipos=[eq],
        nuevo_estado=datos.nuevo_estado,
        motivo=datos.motivo,
        sucursal_id=datos.sucursal_id,
        documento_ref="ESTADO-INDIVIDUAL",
    )


@enrutador.post("/equipos/estado-masivo")
@enrutador.patch("/equipos/estado-masivo")
@enrutador_inventario.patch("/equipos/estado-masivo")
def cambiar_estado_equipos_masivo(
    datos: EquipoEstadoMasivoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_CAMBIO_ESTADO_EQUIPO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ids_unicos = list(dict.fromkeys(datos.equipo_ids))
    equipos = bd.query(Equipo).filter(Equipo.id.in_(ids_unicos)).all()
    if len(equipos) != len(ids_unicos):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Uno o más equipos seleccionados no existen.",
        )

    return _aplicar_cambio_estado_equipos(
        bd=bd,
        usuario_actual=usuario_actual,
        equipos=equipos,
        nuevo_estado=datos.nuevo_estado,
        motivo=datos.motivo,
        sucursal_id=datos.sucursal_id,
        documento_ref="ESTADO-MASIVO",
    )


@enrutador.get("/plantillas/{flujo}")
def descargar_plantilla_logistica(
    flujo: str,
    _usuario: Usuario = Depends(obtener_usuario_actual),
) -> Response:
    contenido = generar_plantilla_xlsx(flujo)
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="plantilla_tekio_{flujo}.xlsx"'
        },
    )


@enrutador.post("/importar/preview")
async def preview_importacion_logistica(
    flujo: str = Form(...),
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if flujo in {"compras_nacionales", "compras_internacionales", "consignacion"}:
        if not tiene_permiso(usuario_actual.rol, Permiso.GESTIONAR_COMPRAS):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tienes permisos para importar compras o consignaciones.",
            )
    elif flujo == "traslados_universales":
        if not tiene_permiso(usuario_actual.rol, Permiso.REGISTRAR_TRASLADO):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tienes permisos para importar traslados.",
            )

    contenido = await archivo.read()
    resultado = previsualizar_importacion(
        bd,
        flujo=flujo,
        contenido=contenido,
        nombre_archivo=archivo.filename or "archivo.xlsx",
    )
    return sanear_respuesta_costos(resultado, usuario_actual.rol)


@enrutador.post("/importar/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_importacion_logistica(
    flujo: str = Form(...),
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if flujo in {"compras_nacionales", "compras_internacionales", "consignacion"}:
        if not tiene_permiso(usuario_actual.rol, Permiso.GESTIONAR_COMPRAS):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tienes permisos para confirmar compras o consignaciones.",
            )
    elif flujo == "traslados_universales":
        if not tiene_permiso(usuario_actual.rol, Permiso.REGISTRAR_TRASLADO):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tienes permisos para confirmar traslados.",
            )

    contenido = await archivo.read()
    return confirmar_importacion_atomica(
        bd,
        flujo=flujo,
        contenido=contenido,
        nombre_archivo=archivo.filename or "archivo.xlsx",
        usuario=usuario_actual,
    )


# ---------------- Control de Trackings en Compras Internacionales ----------------

def _serializar_tracking(t: CompraTracking) -> dict[str, Any]:
    return {
        "id": t.id,
        "compra_id": t.compra_id,
        "numero_compra": t.compra.numero_compra if t.compra else "",
        "origen": t.compra.origen if t.compra else "",
        "proveedor": t.compra.proveedor.nombre if t.compra and t.compra.proveedor else "Sin proveedor",
        "numero_tracking": t.numero_tracking,
        "courier": t.courier,
        "estado": t.estado,
        "peso_lb": float(t.peso_lb),
        "fecha_estimada": t.fecha_estimada.isoformat() if t.fecha_estimada else None,
        "notas": t.notas,
        "actualizado_en": t.actualizado_en.isoformat() if t.actualizado_en else None,
    }


@enrutador.get("/trackings")
def listar_trackings_internacionales(
    compra_id: int | None = Query(default=None),
    estado: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permiso(Permiso.GESTIONAR_COMPRAS)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = (
        bd.query(CompraTracking)
        .options(joinedload(CompraTracking.compra).joinedload(Compra.proveedor))
        .order_by(CompraTracking.id.desc())
    )
    if compra_id is not None:
        q = q.filter(CompraTracking.compra_id == compra_id)
    if estado and estado.strip():
        q = q.filter(CompraTracking.estado == estado.strip().upper())
    if busqueda and busqueda.strip():
        patron = f"%{busqueda.strip()}%"
        q = q.filter(
            or_(
                CompraTracking.numero_tracking.ilike(patron),
                CompraTracking.courier.ilike(patron),
                CompraTracking.notas.ilike(patron),
            )
        )
    return [_serializar_tracking(t) for t in q.limit(300).all()]


@enrutador.post("/compras/{compra_id}/trackings", status_code=status.HTTP_201_CREATED)
def crear_tracking_compra(
    compra_id: int,
    datos: CompraTrackingCrearEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.GESTIONAR_COMPRAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor))
        .filter(Compra.id == compra_id)
        .first()
    )
    if compra is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Compra no encontrada.",
        )

    num_norm = datos.numero_tracking.strip().upper()
    trk = CompraTracking(
        compra_id=compra.id,
        numero_tracking=num_norm,
        courier=datos.courier.strip(),
        estado=datos.estado,
        peso_lb=datos.peso_lb,
        fecha_estimada=datos.fecha_estimada,
        notas=datos.notas.strip(),
    )
    bd.add(trk)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="LOGISTICA",
        accion="REGISTRAR_TRACKING",
        entidad_id=num_norm,
        detalle_anterior={},
        detalle_nuevo={
            "compra_id": compra.id,
            "numero_compra": compra.numero_compra,
            "courier": trk.courier,
            "estado": trk.estado,
        },
    )
    bd.commit()
    bd.refresh(trk)
    trk.compra = compra
    return _serializar_tracking(trk)


@enrutador.patch("/trackings/{tracking_id}/estado")
def actualizar_estado_tracking(
    tracking_id: int,
    datos: CompraTrackingEstadoEntrada,
    usuario_actual: Usuario = Depends(require_permiso(Permiso.GESTIONAR_COMPRAS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    trk = (
        bd.query(CompraTracking)
        .options(joinedload(CompraTracking.compra).joinedload(Compra.proveedor))
        .filter(CompraTracking.id == tracking_id)
        .first()
    )
    if trk is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tracking no encontrado.",
        )

    estado_anterior = trk.estado
    trk.estado = datos.estado
    if datos.courier is not None:
        trk.courier = datos.courier.strip()
    if datos.peso_lb is not None:
        trk.peso_lb = datos.peso_lb
    if datos.fecha_estimada is not None:
        trk.fecha_estimada = datos.fecha_estimada
    if datos.notas is not None:
        trk.notas = datos.notas.strip()

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="LOGISTICA",
        accion="ACTUALIZAR_ESTADO_TRACKING",
        entidad_id=trk.numero_tracking,
        detalle_anterior={"estado": estado_anterior},
        detalle_nuevo={"estado": trk.estado, "courier": trk.courier, "peso_lb": float(trk.peso_lb)},
    )
    bd.commit()
    bd.refresh(trk)
    return _serializar_tracking(trk)
