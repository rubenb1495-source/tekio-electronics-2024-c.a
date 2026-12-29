from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.configuracion import configuracion
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_admin_finanzas import AuditoriaSistema
from app.modelos_logistica import (
    ConfigSubAlmacenes,
    Equipo,
    EstadoEquipo,
    HistorialCostoEquipo,
    MovimientoInventario,
    SubAlmacenTaller,
    TabuladorComponente,
    TipoMovimientoInventario,
)
from app.servicios.contabilidad_service import asegurar_plan_cuentas, registrar_asiento

CLAVE_TOPE_DESPIECE = "tope_max_despiece_pct"
TOPE_DESPIECE_DEFAULT = Decimal("0.7000")

SEMILLA_TABULADOR_COMPONENTES: list[tuple[str, str, str, str, Decimal]] = [
    # RAM (9)
    ("RAM-DDR3-4G", "RAM", "Memoria RAM DDR3 4GB Laptop", "DESPIECE_RECEPCION", Decimal("4.50")),
    ("RAM-DDR3-8G", "RAM", "Memoria RAM DDR3 8GB Laptop", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("RAM-DDR3-16G", "RAM", "Memoria RAM DDR3 16GB Laptop", "DESPIECE_RECEPCION", Decimal("22.50")),
    ("RAM-DDR4-4G", "RAM", "Memoria RAM DDR4 4GB Laptop", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("RAM-DDR4-8G", "RAM", "Memoria RAM DDR4 8GB Laptop", "DESPIECE_RECEPCION", Decimal("24.30")),
    ("RAM-DDR4-16G", "RAM", "Memoria RAM DDR4 16GB Laptop", "DESPIECE_RECEPCION", Decimal("44.10")),
    ("RAM-DDR5-8G", "RAM", "Memoria RAM DDR5 8GB Laptop", "DESPIECE_RECEPCION", Decimal("45.00")),
    ("RAM-DDR5-16G", "RAM", "Memoria RAM DDR5 16GB Laptop", "DESPIECE_RECEPCION", Decimal("180.00")),
    ("RAM-DDR5-32G", "RAM", "Memoria RAM DDR5 32GB Laptop", "DESPIECE_RECEPCION", Decimal("405.00")),
    # DISCO (6)
    ("SSD-128-ALL", "DISCO", "Disco SSD 128GB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("SSD-256-ALL", "DISCO", "Disco SSD 256GB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("27.00")),
    ("SSD-512-ALL", "DISCO", "Disco SSD 512GB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("49.50")),
    ("SSD-1TB-ALL", "DISCO", "Disco SSD 1TB (SATA / M.2 / NVMe)", "DESPIECE_RECEPCION", Decimal("99.00")),
    ("HDD-500G", "DISCO", "Disco Duro HDD 500GB Laptop", "DESPIECE_RECEPCION", Decimal("4.50")),
    ("HDD-1TB", "DISCO", "Disco Duro HDD 1TB Laptop", "DESPIECE_RECEPCION", Decimal("9.00")),
    # CARGADOR (9)
    ("CHG-DPG", "CARGADOR", "Cargador Dell Punta Gruesa", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-DTC", "CARGADOR", "Cargador Dell Tipo C (USB-C)", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("CHG-DPF", "CARGADOR", "Cargador Dell Punta Fina", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-HPA", "CARGADOR", "Cargador HP Punta Azul", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-HPG", "CARGADOR", "Cargador HP Punta Gruesa", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-HTC", "CARGADOR", "Cargador HP Tipo C (USB-C)", "DESPIECE_RECEPCION", Decimal("10.80")),
    ("CHG-LPC", "CARGADOR", "Cargador Lenovo Punta Cuadrada", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-LPF", "CARGADOR", "Cargador Lenovo Punta Fina", "DESPIECE_RECEPCION", Decimal("7.20")),
    ("CHG-LTC", "CARGADOR", "Cargador Lenovo Tipo C (USB-C)", "DESPIECE_RECEPCION", Decimal("10.80")),
    # PANTALLA / TECLADO / BATERIA (4)
    ("PANT-HD", "PANTALLA", "Pantalla Laptop HD (1366x768)", "CEMENTERIO", Decimal("40.50")),
    ("PANT-FHD", "PANTALLA", "Pantalla Laptop Full HD (1920x1080)", "CEMENTERIO", Decimal("58.50")),
    ("TEC-USADO", "TECLADO", "Teclado Laptop Usado Funcional", "CEMENTERIO", Decimal("22.50")),
    ("BAT-USADA", "BATERIA", "Batería Laptop Usada Funcional (>=2h)", "CEMENTERIO", Decimal("18.00")),
]

ESTADOS_PERMITIDOS_EXTRACCION: frozenset[str] = frozenset({
    EstadoEquipo.LISTO.value,
    EstadoEquipo.POR_PREPARAR.value,
    EstadoEquipo.EN_PREPARACION.value,
    EstadoEquipo.EN_REVISION.value,
    EstadoEquipo.POR_INCIDENCIA.value,
    EstadoEquipo.HOSPITAL.value,
    EstadoEquipo.CEMENTERIO.value,
})

MOVIMIENTOS_ENTRADA: frozenset[str] = frozenset({
    TipoMovimientoInventario.COMPRA.value,
    TipoMovimientoInventario.TRASLADO_ENTRADA.value,
    TipoMovimientoInventario.AJUSTE_POSITIVO.value,
})

MOVIMIENTOS_SALIDA: frozenset[str] = frozenset({
    TipoMovimientoInventario.VENTA.value,
    TipoMovimientoInventario.TALLER.value,
    TipoMovimientoInventario.TRASLADO_SALIDA.value,
    TipoMovimientoInventario.AJUSTE_NEGATIVO.value,
    TipoMovimientoInventario.BAJA.value,
    TipoMovimientoInventario.COMPENSACION_CXP.value,
})


def q2(val: Decimal | float | int | str | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def hoy_caracas() -> date:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA)).date()


def ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def resolver_sub_almacen_equipo(eq: Equipo) -> str:
    if getattr(eq, "sub_almacen", None):
        return str(eq.sub_almacen)
    est = (eq.estado or "").upper()
    if est in (EstadoEquipo.LISTO.value, EstadoEquipo.RESERVADO.value):
        return SubAlmacenTaller.PRODUCTO_TERMINADO.value
    if est in (EstadoEquipo.POR_INCIDENCIA.value, EstadoEquipo.HOSPITAL.value):
        return SubAlmacenTaller.INCIDENCIAS.value
    if est == EstadoEquipo.CEMENTERIO.value:
        return SubAlmacenTaller.CEMENTERIO.value
    return SubAlmacenTaller.PREPARACION.value


def sub_almacen_por_estado(estado: str) -> str:
    est = (estado or "").upper()
    if est in (EstadoEquipo.LISTO.value, EstadoEquipo.RESERVADO.value):
        return SubAlmacenTaller.PRODUCTO_TERMINADO.value
    if est in (EstadoEquipo.POR_INCIDENCIA.value, EstadoEquipo.HOSPITAL.value):
        return SubAlmacenTaller.INCIDENCIAS.value
    if est == EstadoEquipo.CEMENTERIO.value:
        return SubAlmacenTaller.CEMENTERIO.value
    return SubAlmacenTaller.PREPARACION.value


def obtener_deposito_taller(bd: Session) -> Sucursal:
    dep = (
        bd.query(Sucursal)
        .filter(
            (Sucursal.tipo == "DEPOSITO_TALLER")
            | (Sucursal.nombre.ilike("%Depósito%"))
            | (Sucursal.nombre.ilike("%Deposito%"))
            | (Sucursal.nombre.ilike("%Support%"))
        )
        .order_by(Sucursal.id.asc())
        .first()
    )
    if dep is None:
        dep = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    if dep is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No existe una sucursal de Depósito/Taller configurada.",
        )
    return dep


def ejecutar_semilla_subalmacenes(bd: Session) -> None:
    """Siembra idempotente del Tabulador de Costos de Componentes y tope de despiece."""
    cfg = bd.query(ConfigSubAlmacenes).filter(ConfigSubAlmacenes.clave == CLAVE_TOPE_DESPIECE).first()
    if cfg is None:
        bd.add(
            ConfigSubAlmacenes(
                clave=CLAVE_TOPE_DESPIECE,
                valor_decimal=TOPE_DESPIECE_DEFAULT,
                descripcion="Porcentaje máximo del costo del equipo que puede extraerse por despiece (0.70 = 70%).",
            )
        )
    existentes = {r[0] for r in bd.query(TabuladorComponente.sku).all()}
    for sku, cat, nom, orig, costo in SEMILLA_TABULADOR_COMPONENTES:
        if sku not in existentes:
            bd.add(
                TabuladorComponente(
                    sku=sku,
                    categoria=cat,
                    nombre=nom,
                    origen_tipico=orig,
                    costo_usd=costo,
                    activo=True,
                )
            )
    bd.flush()


def obtener_tope_despiece_pct(bd: Session) -> Decimal:
    cfg = bd.query(ConfigSubAlmacenes).filter(ConfigSubAlmacenes.clave == CLAVE_TOPE_DESPIECE).first()
    if cfg is None or cfg.valor_decimal <= Decimal("0"):
        return TOPE_DESPIECE_DEFAULT
    return Decimal(str(cfg.valor_decimal))


def costo_actual_equipo(eq: Equipo) -> Decimal:
    cf = q2(eq.costo_final_usd)
    if cf > Decimal("0.00"):
        return cf
    pc = q2(eq.primer_costo_usd)
    if pc > Decimal("0.00"):
        return pc
    return q2(Decimal(str(eq.costo_compra_usd or 0)) + Decimal(str(eq.costo_flete_usd or 0)) + Decimal(str(eq.costo_taller_usd or 0)))


def asegurar_articulo_componente_por_sku(
    bd: Session,
    sku: str,
    tab_item: TabuladorComponente | None = None,
) -> CatalogoArticulo:
    sku_norm = sku.strip().upper()
    art = bd.query(CatalogoArticulo).filter(func.upper(CatalogoArticulo.sku) == sku_norm).first()
    if art is not None:
        return art
    art = CatalogoArticulo(
        sku=sku_norm,
        descripcion=tab_item.nombre if tab_item else f"Componente {sku_norm}",
        tipo=TipoArticulo.COMPONENTE.value,
        categoria=tab_item.categoria if tab_item else "COMPONENTE",
        activo=True,
        stock_minimo=2,
    )
    bd.add(art)
    bd.flush()
    return art


def obtener_stock_componente(bd: Session, articulo_id: int, sucursal_id: int | None = None) -> int:
    q = bd.query(MovimientoInventario).filter(
        MovimientoInventario.articulo_id == articulo_id,
        MovimientoInventario.equipo_id.is_(None),
    )
    if sucursal_id is not None:
        q = q.filter(MovimientoInventario.sucursal_id == sucursal_id)
    total = 0
    for mov in q.all():
        cant = int(mov.cantidad or 0)
        if mov.tipo in MOVIMIENTOS_ENTRADA:
            total += cant
        elif mov.tipo in MOVIMIENTOS_SALIDA:
            total -= cant
    return total


def calcular_despiece_con_tope(
    bd: Session,
    costo_base_usd: Decimal,
    piezas: list[dict[str, Any]],
) -> dict[str, Any]:
    ejecutar_semilla_subalmacenes(bd)
    costo_base = q2(costo_base_usd)
    tope_pct = obtener_tope_despiece_pct(bd)
    tope_usd = q2(costo_base * tope_pct)

    detalle: list[dict[str, Any]] = []
    suma_teorica = Decimal("0.00")
    for p in piezas:
        sku = str(p["sku"]).strip().upper()
        cant = int(p.get("cantidad", 1))
        tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku).first()
        costo_override = p.get("costo_unitario_usd")
        if costo_override is not None and Decimal(str(costo_override)) > Decimal("0"):
            cu = q2(costo_override)
        elif tab is not None:
            cu = q2(tab.costo_usd)
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"SKU '{sku}' no existe en el Tabulador de Componentes.",
            )
        sub = q2(cu * Decimal(cant))
        suma_teorica += sub
        detalle.append(
            {
                "sku": sku,
                "nombre": tab.nombre if tab else sku,
                "categoria": tab.categoria if tab else "COMPONENTE",
                "cantidad": cant,
                "costo_unitario_tabulador_usd": float(cu),
                "subtotal_teorico_usd": float(sub),
            }
        )

    aplico_prorrateo = suma_teorica > tope_usd and suma_teorica > Decimal("0.00")
    total_efectivo = Decimal("0.00")
    for idx, d in enumerate(detalle):
        sub_t = Decimal(str(d["subtotal_teorico_usd"]))
        if aplico_prorrateo:
            if idx == len(detalle) - 1:
                sub_ef = max(Decimal("0.00"), q2(tope_usd - total_efectivo))
            else:
                sub_ef = q2((sub_t / suma_teorica) * tope_usd)
        else:
            sub_ef = sub_t
        total_efectivo += sub_ef
        d["subtotal_efectivo_usd"] = float(sub_ef)
        d["costo_unitario_efectivo_usd"] = float(q2(sub_ef / Decimal(d["cantidad"])))

    remanente = max(Decimal("0.00"), q2(costo_base - total_efectivo))
    return {
        "costo_equipo_actual_usd": float(costo_base),
        "tope_despiece_pct": float(tope_pct),
        "tope_despiece_usd": float(tope_usd),
        "suma_teorica_usd": float(q2(suma_teorica)),
        "aplico_tope": aplico_prorrateo,
        "total_extraido_usd": float(q2(total_efectivo)),
        "costo_equipo_resultante_usd": float(remanente),
        "piezas": detalle,
    }


def extraer_componente_equipo(
    bd: Session,
    *,
    equipo_id: int,
    sku: str,
    cantidad: int,
    costo_personalizado_usd: Decimal | None,
    nuevo_estado_equipo: str | None,
    motivo: str,
    usuario: Usuario,
) -> dict[str, Any]:
    """
    Extrae un componente desde un equipo (LISTO, POR_PREPARAR, EN_PREPARACION, INCIDENCIAS, HOSPITAL o CEMENTERIO):
    1. Reingresa +cantidad al stock de componentes en Depósito/Taller.
    2. Descuenta el valor extraído de `costo_final_usd` respetando el tope (nunca < $0.00).
    3. Actualiza ficha técnica (RAM/SSD/cargador) y estado/sub_almacen (si estaba LISTO, pasa por defecto a POR_PREPARAR).
    4. Registra HistorialCostoEquipo + asiento contable cuadrado (Debe 1.1.05 / Haber 1.1.04) sin tocar 1.1.01.
    5. Registra evento en auditoria_sistema con severidad CRITICA.
    """
    ejecutar_semilla_subalmacenes(bd)
    asegurar_plan_cuentas(bd)

    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")
    if eq.estado not in ESTADOS_PERMITIDOS_EXTRACCION:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pueden extraer componentes de un equipo en estado '{eq.estado}'.",
        )

    es_admin = usuario.rol in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)
    if costo_personalizado_usd is not None and not es_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Dirección o Administración pueden modificar el costo de extracción.",
        )

    sku_norm = sku.strip().upper()
    tab = bd.query(TabuladorComponente).filter(TabuladorComponente.sku == sku_norm).first()
    if tab is None and costo_personalizado_usd is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El SKU '{sku_norm}' no existe en el Tabulador de Componentes.",
        )

    costo_ant = costo_actual_equipo(eq)
    if costo_ant <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El equipo no tiene costo remanente disponible para extraer componentes.",
        )

    preview = calcular_despiece_con_tope(
        bd,
        costo_base_usd=costo_ant,
        piezas=[
            {
                "sku": sku_norm,
                "cantidad": cantidad,
                "costo_unitario_usd": costo_personalizado_usd,
            }
        ],
    )
    pieza_res = preview["piezas"][0]
    monto_extraido = q2(pieza_res["subtotal_efectivo_usd"])
    costo_unit_ef = q2(pieza_res["costo_unitario_efectivo_usd"])
    costo_nuevo = q2(preview["costo_equipo_resultante_usd"])

    # Resolver estado y sub_almacen destino
    estado_anterior = eq.estado
    sub_anterior = resolver_sub_almacen_equipo(eq)
    if estado_anterior == EstadoEquipo.LISTO.value:
        estado_dest = (nuevo_estado_equipo or EstadoEquipo.POR_PREPARAR.value).upper()
        if estado_dest not in (
            EstadoEquipo.POR_PREPARAR.value,
            EstadoEquipo.POR_INCIDENCIA.value,
            EstadoEquipo.HOSPITAL.value,
            EstadoEquipo.CEMENTERIO.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Un equipo LISTO al que se le extrae una pieza debe pasar a POR_PREPARAR, POR_INCIDENCIA o CEMENTERIO.",
            )
    elif nuevo_estado_equipo:
        estado_dest = nuevo_estado_equipo.upper()
        if estado_dest not in ESTADOS_PERMITIDOS_EXTRACCION:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Estado destino inválido: '{estado_dest}'.",
            )
    else:
        estado_dest = estado_anterior

    sub_dest = sub_almacen_por_estado(estado_dest)

    # 1. Reingresar componente al stock (Depósito/Taller)
    dep = obtener_deposito_taller(bd)
    art = asegurar_articulo_componente_por_sku(bd, sku_norm, tab)
    ref_doc = f"EXT-{eq.serial}-{hoy_caracas().strftime('%Y%m%d')}"
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
            articulo_id=art.id,
            equipo_id=None,
            sucursal_id=dep.id,
            cantidad=cantidad,
            costo_unitario_usd=costo_unit_ef,
            documento_ref=ref_doc,
            motivo=f"Extracción desde equipo {eq.serial} ({estado_anterior} -> {estado_dest}) · {motivo.strip()}".strip(" ·"),
            usuario_id=usuario.id,
        )
    )

    # 2. Actualizar costo y ficha técnica del equipo origen
    eq.costo_final_usd = costo_nuevo
    if q2(eq.primer_costo_usd) <= Decimal("0.00"):
        eq.primer_costo_usd = costo_ant
    eq.estado = estado_dest
    eq.sub_almacen = sub_dest

    cat_comp = (tab.categoria if tab else art.categoria or "").upper()
    if cat_comp == "CARGADOR":
        eq.incluye_cargador = False
    elif cat_comp == "RAM":
        eq.ram_detectada = f"SIN RAM (Extraído {sku_norm})"
        eq.ram_gb = None
    elif cat_comp == "DISCO":
        eq.disco_detectado = f"SIN DISCO (Extraído {sku_norm})"
        eq.ssd_gb = None

    nota_ext = f"[EXTRACCIÓN {hoy_caracas().isoformat()}] -{cantidad}x {sku_norm} (${float(monto_extraido):.2f}) {motivo.strip()}".strip()
    eq.observaciones_tecnico = f"{eq.observaciones_tecnico}\n{nota_ext}".strip() if eq.observaciones_tecnico else nota_ext

    # 3. HistorialCostoEquipo
    bd.add(
        HistorialCostoEquipo(
            equipo_id=eq.id,
            fecha=ahora_caracas(),
            evento="EXTRACCION_COMPONENTE",
            descripcion=f"Extracción {cantidad}x {sku_norm} ({estado_anterior} -> {estado_dest}). {motivo.strip()}".strip(),
            sku_componente=sku_norm,
            cantidad=cantidad,
            monto_delta_usd=-monto_extraido,
            costo_resultante_usd=costo_nuevo,
            sub_almacen_destino=sub_dest,
            referencia=ref_doc,
            usuario_id=usuario.id,
        )
    )

    # 4. Asiento contable cuadrado: Debe 1.1.05 / Haber 1.1.04 (PROHIBIDO tocar 1.1.01)
    if monto_extraido > Decimal("0.00"):
        registrar_asiento(
            bd,
            fecha=hoy_caracas(),
            referencia=ref_doc,
            modulo_origen="TALLER_EXTRACCION",
            entidad_id=eq.id,
            descripcion=f"Extracción {cantidad}x {sku_norm} desde equipo {eq.serial} ({estado_anterior} -> {estado_dest})",
            lineas=[
                {
                    "codigo_cuenta": "1.1.05",
                    "debe_usd": monto_extraido,
                    "descripcion": f"Ingreso componente extraído {sku_norm} (x{cantidad}) a stock",
                },
                {
                    "codigo_cuenta": "1.1.04",
                    "haber_usd": monto_extraido,
                    "descripcion": f"Reducción costo equipo {eq.serial} por extracción {sku_norm}",
                },
            ],
            creado_por_id=usuario.id,
        )

    # 5. Auditoría CRITICA
    bd.add(
        AuditoriaSistema(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            usuario_rol=usuario.rol,
            modulo="TALLER_SUBALMACENES",
            accion="EXTRACCION_COMPONENTE_EQUIPO",
            entidad_id=eq.serial,
            detalle_anterior_json=json.dumps(
                {
                    "estado": estado_anterior,
                    "sub_almacen": sub_anterior,
                    "costo_final_usd": float(costo_ant),
                },
                ensure_ascii=False,
            ),
            detalle_nuevo_json=json.dumps(
                {
                    "severidad": "CRITICA",
                    "estado": estado_dest,
                    "sub_almacen": sub_dest,
                    "costo_final_usd": float(costo_nuevo),
                    "sku_extraido": sku_norm,
                    "cantidad": cantidad,
                    "valor_extraido_usd": float(monto_extraido),
                    "motivo": motivo.strip(),
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.flush()

    stock_nuevo = obtener_stock_componente(bd, art.id, dep.id)
    return {
        "ok": True,
        "equipo_id": eq.id,
        "serial": eq.serial,
        "sku": sku_norm,
        "articulo_id": art.id,
        "cantidad": cantidad,
        "estado_anterior": estado_anterior,
        "estado_nuevo": estado_dest,
        "sub_almacen_nuevo": sub_dest,
        "costo_anterior_usd": float(costo_ant) if es_admin else None,
        "valor_extraido_usd": float(monto_extraido) if es_admin else None,
        "costo_nuevo_usd": float(costo_nuevo) if es_admin else None,
        "stock_componente_deposito": stock_nuevo,
        "referencia": ref_doc,
    }
