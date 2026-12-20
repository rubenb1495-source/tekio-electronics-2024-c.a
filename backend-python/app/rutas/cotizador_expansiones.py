from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import CatalogoArticulo, Sucursal, TasaDiaria, Usuario
from app.modelos_cotizador import PrecioExpansion
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario
from app.seguridad import obtener_usuario_actual
from app.servicios.auditoria_service import registrar_auditoria
from app.utils.permisos import obtener_permisos_efectivos

enrutador = APIRouter(prefix="/api", tags=["Cotizador y Expansiones"])

ROLES_ADMIN_EXPANSION = {"DIRECCION", "ADMINISTRACION", "ADMIN", "DIRECTOR"}
ROLES_COTIZADOR = {
    "ASESORA",
    "ASESOR",
    "ASESOR_ONLINE",
    "ENCARGADO",
    "ENCARGADO_TIENDA",
    "LIDER",
    "LIDER_VENTAS",
    "LIDER_COMERCIAL",
    "LOGISTICA",
    "DIRECCION",
    "DIRECTOR",
    "ADMINISTRACION",
    "ADMIN",
}
ESTADOS_DISPONIBLES_COTIZADOR = {EstadoEquipo.LISTO.value, "DISPONIBLE"}
NOTA_TRASLADO_EXPANSION = (
    "Si el cliente aprueba la expansión, el componente se traslada desde "
    "Depósito / Tekio Support a la tienda solicitante."
)


def _q2(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _es_admin_directo(usuario: Usuario) -> bool:
    return (usuario.rol or "").strip().upper() in ROLES_ADMIN_EXPANSION


def _exigir_acceso_cotizador(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
) -> Usuario:
    rol = (usuario_actual.rol or "").strip().upper()
    efectivos = set(obtener_permisos_efectivos(usuario_actual))
    if rol in ROLES_COTIZADOR or bool(
        efectivos.intersection({"ventas_pos", "ventas_pos:editar", "cotizaciones", "cotizaciones:editar"})
    ):
        return usuario_actual
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No tienes permisos para acceder al Cotizador y Buscador de Stock.",
    )


def _exigir_gestion_precios_expansion(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
) -> Usuario:
    if _es_admin_directo(usuario_actual):
        return usuario_actual
    efectivos = set(obtener_permisos_efectivos(usuario_actual))
    if "gestionar_precios_expansion" in efectivos:
        return usuario_actual
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Acceso denegado: requiere rol Dirección/Administración o permiso 'gestionar_precios_expansion'.",
    )


def _obtener_tasa_vigente(bd: Session) -> tuple[Decimal, Decimal, str | None]:
    hoy = datetime.now(ZoneInfo(configuracion.ZONA_HORARIA)).date()
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= hoy)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    if tasa is None:
        tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    if tasa is None:
        return Decimal("0.00"), Decimal("0.00"), None
    return (
        Decimal(tasa.tasa_bcv or 0),
        Decimal(tasa.recargo_porcentaje or 0),
        tasa.fecha.isoformat() if tasa.fecha else None,
    )


def _extraer_marca(eq: Equipo) -> str:
    marca_art = getattr(eq.articulo, "marca", None) if eq.articulo else None
    if marca_art and str(marca_art).strip():
        return str(marca_art).strip()
    mod = (eq.modelo or "").strip()
    if not mod:
        return "Laptop"
    primera = mod.split()[0].upper()
    if primera in ("HP", "DELL", "LENOVO", "ASUS", "ACER", "APPLE", "MSI", "TOSHIBA", "SAMSUNG"):
        return primera if primera in ("HP", "MSI") else primera.title()
    up = mod.upper()
    for marca_kw, label in (
        ("THINKPAD", "Lenovo"),
        ("IDEAPAD", "Lenovo"),
        ("YOGA", "Lenovo"),
        ("V330", "Lenovo"),
        ("LATITUDE", "Dell"),
        ("INSPIRON", "Dell"),
        ("VOSTRO", "Dell"),
        ("XPS", "Dell"),
        ("PROBOOK", "HP"),
        ("ELITEBOOK", "HP"),
        ("ZBOOK", "HP"),
        ("PAVILION", "HP"),
        ("MACBOOK", "Apple"),
        ("IPAD", "Apple"),
    ):
        if marca_kw in up:
            return label
    return "Laptop"


def _formatear_cpu(eq: Equipo) -> str:
    if (eq.procesador or "").strip():
        return eq.procesador.strip()
    partes = [
        (eq.marca_cpu or "").strip(),
        (eq.familia_cpu or "").replace("_", " ").strip(),
        (eq.generacion_cpu or "").strip(),
    ]
    txt = " ".join(p for p in partes if p).strip()
    return txt or "Estándar"


def _formatear_ram(eq: Equipo) -> str:
    if eq.ram_gb and int(eq.ram_gb) > 0:
        tipo = f" {eq.tipo_ram.strip()}" if (eq.tipo_ram or "").strip() else ""
        return f"{int(eq.ram_gb)}GB{tipo}"
    if (eq.ram_detectada or "").strip():
        return eq.ram_detectada.strip()
    return "8GB"


def _formatear_disco(eq: Equipo) -> str:
    if eq.ssd_gb and int(eq.ssd_gb) > 0:
        gb = int(eq.ssd_gb)
        return "1TB SSD" if gb >= 1000 else f"{gb}GB SSD"
    if (eq.disco_detectado or "").strip():
        return eq.disco_detectado.strip()[:40]
    return "256GB SSD"


def _serializar_expansion_publica(row: PrecioExpansion) -> dict[str, Any]:
    """Serialización para asesores/cotizador: jamás incluye costos internos ni márgenes."""
    return {
        "id": row.id,
        "codigo": row.codigo,
        "tipo": row.tipo,
        "modalidad": row.modalidad,
        "etiqueta": row.etiqueta,
        "descripcion": row.descripcion or "",
        "sku_componente_referencia": row.sku_componente_referencia,
        "precio_venta_usd": float(_q2(row.precio_venta_usd)),
        "activo": bool(row.activo),
        "orden_visual": int(row.orden_visual or 0),
    }


def _obtener_costos_referenciales_skus(
    bd: Session, skus: list[str]
) -> dict[str, float]:
    limpios = list({s.strip().upper() for s in skus if s and s.strip()})
    if not limpios:
        return {}
    articulos = (
        bd.query(CatalogoArticulo)
        .filter(func.upper(CatalogoArticulo.sku).in_(limpios))
        .all()
    )
    resultado: dict[str, float] = {}
    for art in articulos:
        sku_up = (art.sku or "").strip().upper()
        # Buscar último movimiento de entrada/ajuste con costo unitario > 0
        ult_mov = (
            bd.query(MovimientoInventario)
            .filter(
                MovimientoInventario.articulo_id == art.id,
                MovimientoInventario.equipo_id.is_(None),
                MovimientoInventario.costo_unitario_usd > Decimal("0.00"),
            )
            .order_by(MovimientoInventario.id.desc())
            .first()
        )
        if ult_mov is not None and ult_mov.costo_unitario_usd is not None:
            resultado[sku_up] = float(_q2(ult_mov.costo_unitario_usd))
    return resultado


# ---------------------------------------------------------------------------
# 1. ENDPOINTS DEL COTIZADOR (ASESORES + COMERCIAL + ADMIN)
# ---------------------------------------------------------------------------


@enrutador.get("/ventas/cotizador/modelos-disponibles")
def listar_modelos_disponibles_cotizador(
    q: str = Query(default="", max_length=120),
    sucursal_id: int | None = Query(default=None),
    ram: str = Query(default="", max_length=40),
    disco: str = Query(default="", max_length=40),
    precio_min: float | None = Query(default=None, ge=0),
    precio_max: float | None = Query(default=None, ge=0),
    _usuario: Usuario = Depends(_exigir_acceso_cotizador),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Agrupa equipos LISTO/DISPONIBLE por (marca, modelo, cpu, ram, disco, precio_contado_usd)
    con desglose de stock por sede. Blindado: jamás expone costos ni márgenes.
    """
    sucursales = {s.id: s.nombre for s in bd.query(Sucursal).all()}

    consulta = (
        bd.query(Equipo)
        .options(joinedload(Equipo.articulo), joinedload(Equipo.ubicacion))
        .filter(Equipo.estado.in_(list(ESTADOS_DISPONIBLES_COTIZADOR)))
    )
    if sucursal_id is not None:
        consulta = consulta.filter(Equipo.ubicacion_id == sucursal_id)

    equipos = consulta.order_by(Equipo.modelo.asc(), Equipo.id.asc()).all()

    q_norm = q.strip().lower()
    ram_norm = ram.strip().lower()
    disco_norm = disco.strip().lower()

    grupos: dict[tuple[str, str, str, str, str, float], dict[str, Any]] = {}

    for eq in equipos:
        precio_contado = float(_q2(eq.precio_promo_usd or eq.precio_tabulador_usd or 0))
        if precio_min is not None and precio_contado < precio_min:
            continue
        if precio_max is not None and precio_contado > precio_max:
            continue

        marca = _extraer_marca(eq)
        modelo = (eq.modelo or (eq.articulo.descripcion if eq.articulo else "") or "Equipo").strip()
        cpu = _formatear_cpu(eq)
        ram_lbl = _formatear_ram(eq)
        disco_lbl = _formatear_disco(eq)
        pantalla_lbl = (eq.pantalla_pulgadas or '14"').strip()

        if q_norm:
            blob = f"{marca} {modelo} {cpu} {eq.configuracion or ''} {eq.serial or ''}".lower()
            if q_norm not in blob:
                continue
        if ram_norm and ram_norm not in ram_lbl.lower():
            continue
        if disco_norm and disco_norm not in disco_lbl.lower():
            continue

        clave = (marca, modelo, cpu, ram_lbl, disco_lbl, precio_contado)
        if clave not in grupos:
            grupos[clave] = {
                "clave_grupo": f"{marca}|{modelo}|{cpu}|{ram_lbl}|{disco_lbl}|{precio_contado:.2f}",
                "marca": marca,
                "modelo": modelo,
                "cpu": cpu,
                "ram": ram_lbl,
                "disco": disco_lbl,
                "pantalla": pantalla_lbl,
                "precio_contado_usd": precio_contado,
                "stock_total": 0,
                "_sedes": {},
            }

        g = grupos[clave]
        g["stock_total"] += 1
        sid = eq.ubicacion_id
        snombre = (
            eq.ubicacion.nombre
            if eq.ubicacion is not None
            else sucursales.get(sid, f"Sede #{sid}")
        )
        if sid not in g["_sedes"]:
            g["_sedes"][sid] = {"sucursal_id": sid, "sucursal_nombre": snombre, "cantidad": 0}
        g["_sedes"][sid]["cantidad"] += 1

    tasa_bcv, recargo_pct, fecha_tasa = _obtener_tasa_vigente(bd)
    factor_regular = Decimal("1") + (recargo_pct / Decimal("100"))

    elementos: list[dict[str, Any]] = []
    for g in grupos.values():
        sedes_lista = sorted(g.pop("_sedes").values(), key=lambda x: x["sucursal_nombre"])
        g["por_sede"] = sedes_lista
        p_contado_dec = _q2(g["precio_contado_usd"])
        p_reg_dec = _q2(p_contado_dec * factor_regular)
        g["precio_regular_usd"] = float(p_reg_dec)
        g["precio_bs_ref"] = float(_q2(p_reg_dec * tasa_bcv)) if tasa_bcv > 0 else 0.0
        elementos.append(g)

    elementos.sort(key=lambda x: (x["marca"], x["modelo"], x["precio_contado_usd"]))

    return {
        "total_modelos": len(elementos),
        "total_unidades": sum(e["stock_total"] for e in elementos),
        "tasa_bcv": float(tasa_bcv),
        "porcentaje_recargo": float(recargo_pct),
        "fecha_tasa": fecha_tasa,
        "sucursales": [{"id": k, "nombre": v} for k, v in sorted(sucursales.items())],
        "modelos": elementos,
    }


@enrutador.get("/ventas/cotizador/expansiones")
def listar_expansiones_cotizador(
    _usuario: Usuario = Depends(_exigir_acceso_cotizador),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Devuelve todas las expansiones activas con precio_venta_usd > 0 agrupadas en `ram` y `disco`.
    Desacoplado del bloqueo de stock: siempre seleccionables para cotizar.
    """
    filas = (
        bd.query(PrecioExpansion)
        .filter(
            PrecioExpansion.activo.is_(True),
            PrecioExpansion.precio_venta_usd > Decimal("0.00"),
        )
        .order_by(PrecioExpansion.orden_visual.asc(), PrecioExpansion.id.asc())
        .all()
    )
    ram_items = [_serializar_expansion_publica(f) for f in filas if (f.tipo or "").upper() == "RAM"]
    disco_items = [_serializar_expansion_publica(f) for f in filas if (f.tipo or "").upper() == "DISCO"]
    return {
        "ram": ram_items,
        "disco": disco_items,
        "nota_traslado": NOTA_TRASLADO_EXPANSION,
    }


class CotizadorCalcularEntrada(BaseModel):
    precio_base_usd: float = Field(ge=0)
    expansion_ram_id: int | None = None
    expansion_ssd_id: int | None = None
    incluir_cashea: bool = True


@enrutador.post("/ventas/cotizador/calcular")
def calcular_cotizacion_con_expansiones(
    datos: CotizadorCalcularEntrada,
    _usuario: Usuario = Depends(_exigir_acceso_cotizador),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Calcula precio total contado USD, precio regular + Bs (BCV + recargo vigente) y referencia Cashea.
    Nunca bloquea por stock del componente de expansión.
    """
    precio_base = _q2(datos.precio_base_usd)
    precio_ram = Decimal("0.00")
    precio_ssd = Decimal("0.00")
    exp_ram_info: dict[str, Any] | None = None
    exp_ssd_info: dict[str, Any] | None = None

    if datos.expansion_ram_id is not None:
        exp_ram = (
            bd.query(PrecioExpansion)
            .filter(
                PrecioExpansion.id == datos.expansion_ram_id,
                PrecioExpansion.tipo == "RAM",
                PrecioExpansion.activo.is_(True),
                PrecioExpansion.precio_venta_usd > Decimal("0.00"),
            )
            .first()
        )
        if exp_ram is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La expansión de RAM seleccionada no existe o no está activa.",
            )
        precio_ram = _q2(exp_ram.precio_venta_usd)
        exp_ram_info = _serializar_expansion_publica(exp_ram)

    if datos.expansion_ssd_id is not None:
        exp_ssd = (
            bd.query(PrecioExpansion)
            .filter(
                PrecioExpansion.id == datos.expansion_ssd_id,
                PrecioExpansion.tipo == "DISCO",
                PrecioExpansion.activo.is_(True),
                PrecioExpansion.precio_venta_usd > Decimal("0.00"),
            )
            .first()
        )
        if exp_ssd is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La expansión de Disco seleccionada no existe o no está activa.",
            )
        precio_ssd = _q2(exp_ssd.precio_venta_usd)
        exp_ssd_info = _serializar_expansion_publica(exp_ssd)

    total_contado = _q2(precio_base + precio_ram + precio_ssd)
    tasa_bcv, recargo_pct, fecha_tasa = _obtener_tasa_vigente(bd)
    factor_regular = Decimal("1") + (recargo_pct / Decimal("100"))
    total_regular = _q2(total_contado * factor_regular)
    total_bs_ref = _q2(total_regular * tasa_bcv) if tasa_bcv > 0 else Decimal("0.00")

    cashea_ref: dict[str, Any] | None = None
    if datos.incluir_cashea:
        inicial_40 = _q2(total_regular * Decimal("0.40"))
        inicial_50 = _q2(total_regular * Decimal("0.50"))
        inicial_60 = _q2(total_regular * Decimal("0.60"))
        cashea_ref = {
            "total_cashea_usd": float(total_regular),
            "total_cashea_bs": float(total_bs_ref),
            "inicial_40_usd": float(inicial_40),
            "cuota_40_x3_usd": float(_q2((total_regular - inicial_40) / Decimal("3"))),
            "inicial_50_usd": float(inicial_50),
            "cuota_50_x3_usd": float(_q2((total_regular - inicial_50) / Decimal("3"))),
            "inicial_60_usd": float(inicial_60),
            "cuota_60_x3_usd": float(_q2((total_regular - inicial_60) / Decimal("3"))),
        }

    return {
        "precio_base_usd": float(precio_base),
        "precio_expansion_ram_usd": float(precio_ram),
        "precio_expansion_ssd_usd": float(precio_ssd),
        "precio_total_contado_usd": float(total_contado),
        "precio_total_regular_usd": float(total_regular),
        "tasa_bcv": float(tasa_bcv),
        "porcentaje_recargo": float(recargo_pct),
        "fecha_tasa": fecha_tasa,
        "precio_total_bs_ref": float(total_bs_ref),
        "expansion_ram": exp_ram_info,
        "expansion_ssd": exp_ssd_info,
        "cashea": cashea_ref,
        "nota_traslado": NOTA_TRASLADO_EXPANSION,
    }


# ---------------------------------------------------------------------------
# 2. CRUD ADMINISTRATIVO DE TABLA DE PRECIOS DE EXPANSIÓN
# ---------------------------------------------------------------------------


class PrecioExpansionCrearEntrada(BaseModel):
    codigo: str = Field(min_length=2, max_length=60)
    tipo: str = Field(min_length=3, max_length=20)
    modalidad: str = Field(default="ADICIONAL", max_length=20)
    etiqueta: str = Field(min_length=2, max_length=140)
    descripcion: str = Field(default="", max_length=255)
    sku_componente_referencia: str | None = Field(default=None, max_length=80)
    precio_venta_usd: float = Field(default=0.0, ge=0)
    activo: bool = False
    orden_visual: int = Field(default=0, ge=0, le=9999)

    @field_validator("tipo")
    @classmethod
    def validar_tipo(cls, v: str) -> str:
        up = v.strip().upper()
        if up not in ("RAM", "DISCO"):
            raise ValueError("El tipo debe ser 'RAM' o 'DISCO'.")
        return up

    @field_validator("modalidad")
    @classmethod
    def validar_modalidad(cls, v: str) -> str:
        up = v.strip().upper()
        if up not in ("ADICIONAL", "CAMBIO"):
            raise ValueError("La modalidad debe ser 'ADICIONAL' o 'CAMBIO'.")
        return up


class PrecioExpansionActualizarEntrada(BaseModel):
    codigo: str | None = Field(default=None, min_length=2, max_length=60)
    tipo: str | None = Field(default=None, max_length=20)
    modalidad: str | None = Field(default=None, max_length=20)
    etiqueta: str | None = Field(default=None, min_length=2, max_length=140)
    descripcion: str | None = Field(default=None, max_length=255)
    sku_componente_referencia: str | None = Field(default=None, max_length=80)
    precio_venta_usd: float | None = Field(default=None, ge=0)
    activo: bool | None = None
    orden_visual: int | None = Field(default=None, ge=0, le=9999)

    @field_validator("tipo")
    @classmethod
    def validar_tipo(cls, v: str | None) -> str | None:
        if v is None:
            return None
        up = v.strip().upper()
        if up not in ("RAM", "DISCO"):
            raise ValueError("El tipo debe ser 'RAM' o 'DISCO'.")
        return up

    @field_validator("modalidad")
    @classmethod
    def validar_modalidad(cls, v: str | None) -> str | None:
        if v is None:
            return None
        up = v.strip().upper()
        if up not in ("ADICIONAL", "CAMBIO"):
            raise ValueError("La modalidad debe ser 'ADICIONAL' o 'CAMBIO'.")
        return up


def _serializar_expansion_admin(
    row: PrecioExpansion,
    *,
    incluir_costo_ref: bool,
    mapa_costos: dict[str, float],
    mapa_usuarios: dict[int, str],
) -> dict[str, Any]:
    out = _serializar_expansion_publica(row)
    out["updated_by"] = row.updated_by
    out["updated_by_nombre"] = mapa_usuarios.get(row.updated_by, "") if row.updated_by else ""
    out["updated_at"] = row.updated_at.isoformat() if row.updated_at else None
    if incluir_costo_ref:
        sku_up = (row.sku_componente_referencia or "").strip().upper()
        out["costo_referencial_almacen_usd"] = mapa_costos.get(sku_up)
    return out


@enrutador.get("/admin/precios-expansion")
def listar_precios_expansion_admin(
    tipo: str | None = Query(default=None),
    solo_activos: bool = Query(default=False),
    usuario_actual: Usuario = Depends(_exigir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = bd.query(PrecioExpansion)
    if tipo and tipo.strip().upper() in ("RAM", "DISCO"):
        q = q.filter(PrecioExpansion.tipo == tipo.strip().upper())
    if solo_activos:
        q = q.filter(PrecioExpansion.activo.is_(True))
    filas = q.order_by(
        PrecioExpansion.tipo.asc(),
        PrecioExpansion.orden_visual.asc(),
        PrecioExpansion.id.asc(),
    ).all()

    puede_ver_costo_ref = _es_admin_directo(usuario_actual)
    mapa_costos = (
        _obtener_costos_referenciales_skus(
            bd, [f.sku_componente_referencia or "" for f in filas]
        )
        if puede_ver_costo_ref
        else {}
    )
    ids_usr = list({f.updated_by for f in filas if f.updated_by})
    mapa_usuarios = (
        {u.id: u.nombre for u in bd.query(Usuario).filter(Usuario.id.in_(ids_usr)).all()}
        if ids_usr
        else {}
    )

    return {
        "puede_ver_costo_referencial": puede_ver_costo_ref,
        "elementos": [
            _serializar_expansion_admin(
                f,
                incluir_costo_ref=puede_ver_costo_ref,
                mapa_costos=mapa_costos,
                mapa_usuarios=mapa_usuarios,
            )
            for f in filas
        ],
    }


@enrutador.post("/admin/precios-expansion", status_code=status.HTTP_201_CREATED)
def crear_precio_expansion(
    datos: PrecioExpansionCrearEntrada,
    usuario_actual: Usuario = Depends(_exigir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    codigo_norm = datos.codigo.strip().upper().replace(" ", "_")
    existente = (
        bd.query(PrecioExpansion)
        .filter(func.upper(PrecioExpansion.codigo) == codigo_norm)
        .first()
    )
    if existente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una expansión con el código '{codigo_norm}'.",
        )

    sku_ref = (datos.sku_componente_referencia or "").strip().upper() or None
    nuevo = PrecioExpansion(
        codigo=codigo_norm,
        tipo=datos.tipo,
        modalidad=datos.modalidad,
        etiqueta=datos.etiqueta.strip(),
        descripcion=datos.descripcion.strip(),
        sku_componente_referencia=sku_ref,
        precio_venta_usd=_q2(datos.precio_venta_usd),
        activo=bool(datos.activo),
        orden_visual=int(datos.orden_visual),
        updated_by=usuario_actual.id,
    )
    bd.add(nuevo)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="COTIZADOR_EXPANSIONES",
        accion="CREAR_PRECIO_EXPANSION",
        entidad_id=str(nuevo.id),
        detalle_nuevo={
            "codigo": nuevo.codigo,
            "tipo": nuevo.tipo,
            "modalidad": nuevo.modalidad,
            "etiqueta": nuevo.etiqueta,
            "precio_venta_usd": float(nuevo.precio_venta_usd),
            "activo": nuevo.activo,
        },
    )
    bd.commit()
    bd.refresh(nuevo)

    puede_ver_costo_ref = _es_admin_directo(usuario_actual)
    mapa_costos = (
        _obtener_costos_referenciales_skus(bd, [nuevo.sku_componente_referencia or ""])
        if puede_ver_costo_ref
        else {}
    )
    return _serializar_expansion_admin(
        nuevo,
        incluir_costo_ref=puede_ver_costo_ref,
        mapa_costos=mapa_costos,
        mapa_usuarios={usuario_actual.id: usuario_actual.nombre},
    )


def _aplicar_actualizacion_expansion(
    bd: Session,
    item_id: int,
    datos: PrecioExpansionActualizarEntrada,
    usuario_actual: Usuario,
) -> dict[str, Any]:
    row = bd.query(PrecioExpansion).filter(PrecioExpansion.id == item_id).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Registro de precio de expansión no encontrado.",
        )

    antes = {
        "codigo": row.codigo,
        "etiqueta": row.etiqueta,
        "precio_venta_usd": float(row.precio_venta_usd),
        "activo": row.activo,
    }

    if datos.codigo is not None:
        codigo_norm = datos.codigo.strip().upper().replace(" ", "_")
        dup = (
            bd.query(PrecioExpansion)
            .filter(
                func.upper(PrecioExpansion.codigo) == codigo_norm,
                PrecioExpansion.id != row.id,
            )
            .first()
        )
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe otra expansión con el código '{codigo_norm}'.",
            )
        row.codigo = codigo_norm
    if datos.tipo is not None:
        row.tipo = datos.tipo
    if datos.modalidad is not None:
        row.modalidad = datos.modalidad
    if datos.etiqueta is not None:
        row.etiqueta = datos.etiqueta.strip()
    if datos.descripcion is not None:
        row.descripcion = datos.descripcion.strip()
    if datos.sku_componente_referencia is not None:
        row.sku_componente_referencia = datos.sku_componente_referencia.strip().upper() or None
    if datos.precio_venta_usd is not None:
        row.precio_venta_usd = _q2(datos.precio_venta_usd)
    if datos.activo is not None:
        row.activo = bool(datos.activo)
    if datos.orden_visual is not None:
        row.orden_visual = int(datos.orden_visual)

    row.updated_by = usuario_actual.id

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="COTIZADOR_EXPANSIONES",
        accion="ACTUALIZAR_PRECIO_EXPANSION",
        entidad_id=str(row.id),
        detalle_anterior=antes,
        detalle_nuevo={
            "codigo": row.codigo,
            "etiqueta": row.etiqueta,
            "precio_venta_usd": float(row.precio_venta_usd),
            "activo": row.activo,
        },
    )
    bd.commit()
    bd.refresh(row)

    puede_ver_costo_ref = _es_admin_directo(usuario_actual)
    mapa_costos = (
        _obtener_costos_referenciales_skus(bd, [row.sku_componente_referencia or ""])
        if puede_ver_costo_ref
        else {}
    )
    return _serializar_expansion_admin(
        row,
        incluir_costo_ref=puede_ver_costo_ref,
        mapa_costos=mapa_costos,
        mapa_usuarios={usuario_actual.id: usuario_actual.nombre},
    )


@enrutador.put("/admin/precios-expansion/{item_id}")
def reemplazar_precio_expansion(
    item_id: int,
    datos: PrecioExpansionActualizarEntrada,
    usuario_actual: Usuario = Depends(_exigir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _aplicar_actualizacion_expansion(bd, item_id, datos, usuario_actual)


@enrutador.patch("/admin/precios-expansion/{item_id}")
def actualizar_precio_expansion_parcial(
    item_id: int,
    datos: PrecioExpansionActualizarEntrada,
    usuario_actual: Usuario = Depends(_exigir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _aplicar_actualizacion_expansion(bd, item_id, datos, usuario_actual)


@enrutador.delete("/admin/precios-expansion/{item_id}")
def eliminar_precio_expansion(
    item_id: int,
    usuario_actual: Usuario = Depends(_exigir_gestion_precios_expansion),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    row = bd.query(PrecioExpansion).filter(PrecioExpansion.id == item_id).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Registro de precio de expansión no encontrado.",
        )
    codigo = row.codigo
    etiqueta = row.etiqueta
    bd.delete(row)
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="COTIZADOR_EXPANSIONES",
        accion="ELIMINAR_PRECIO_EXPANSION",
        entidad_id=str(item_id),
        detalle_anterior={"codigo": codigo, "etiqueta": etiqueta},
    )
    bd.commit()
    return {"ok": True, "id": item_id, "codigo": codigo}
