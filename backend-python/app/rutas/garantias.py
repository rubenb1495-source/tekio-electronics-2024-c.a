from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
)
from app.modelos_taller import (
    CasoPostventa,
    CasoRepuestoUsado,
    EstadoCasoPostventa,
    TipoCasoPostventa,
)
from app.modelos_finanzas import Venta
from app.rutas.logistica import calcular_stock_componente
from app.rutas.taller import generar_numero_caso, serializar_caso
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import asegurar_plan_cuentas, registrar_asiento

enrutador = APIRouter(prefix="/api/garantias", tags=["Garantías e Históricas"])

ZONA_CARACAS = ZoneInfo("America/Caracas")
DIAS_LIMITE_GARANTIA = 180
ROLES_EXCEPCION_FUERA_PLAZO = {
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
}


def _normalizar_serial(valor: str | None) -> str | None:
    if valor is None:
        return None
    limpio = "".join(str(valor).strip().upper().split())
    return limpio or None


def _q2(valor: Decimal | float | int | str) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class GarantiaCrearEntrada(BaseModel):
    sucursal_id: int
    es_venta_historica: bool = False
    venta_id: int | None = None
    numero_nota_entrega: str | None = Field(default=None, max_length=60)
    cliente_id: int | None = None
    cliente_nombre: str | None = Field(default=None, max_length=160)
    cliente_documento: str | None = Field(default=None, max_length=50)
    cliente_telefono: str | None = Field(default=None, max_length=40)

    tipo_item: Literal["EQUIPO", "COMPONENTE"] = "EQUIPO"
    fecha_compra_original: date | None = None
    nro_nota_historica: str | None = Field(default=None, max_length=80)
    serial_historico: str | None = Field(default=None, max_length=120)
    marca_modelo_historico: str | None = Field(default=None, max_length=180)
    descripcion_componente_historico: str | None = Field(default=None, max_length=500)
    sucursal_venta_original: str | None = Field(default=None, max_length=120)
    trae_cargador: bool = False
    excepcion_fuera_plazo: bool = False

    # Campos generales / flujo estándar
    serial_o_codigo: str | None = Field(default=None, max_length=120)
    descripcion_equipo: str | None = Field(default=None, max_length=255)
    accesorios_recibidos: str = Field(default="", max_length=500)
    estado_fisico: str = Field(default="", max_length=500)
    clave_equipo: str = Field(default="", max_length=100)
    falla_reportada: str = Field(min_length=3, max_length=1000)

    @field_validator("serial_historico", "serial_o_codigo", mode="before")
    @classmethod
    def _val_serial(cls, v: Any) -> str | None:
        return _normalizar_serial(v)


class GarantiaResolverEntrada(BaseModel):
    resolucion_tipo: Literal[
        "REPARADO",
        "MANTENIMIENTO",
        "CAMBIO_EQUIPO",
        "CAMBIO_COMPONENTE",
    ]
    diagnostico: str = Field(default="", max_length=1000)
    trabajo_realizado: str = Field(default="", max_length=1000)
    observaciones: str = Field(default="", max_length=1000)

    # Para REPARADO / MANTENIMIENTO con repuesto de stock
    repuesto_articulo_id: int | None = None
    repuesto_cantidad: int = Field(default=1, ge=1)

    # Para CAMBIO_EQUIPO
    equipo_sustituto_id: int | None = None
    serial_sustituto: str | None = Field(default=None, max_length=120)

    # Para CAMBIO_COMPONENTE
    articulo_sustituto_id: int | None = None
    cantidad_sustituto: int = Field(default=1, ge=1)
    sucursal_stock_id: int | None = None

    @field_validator("serial_sustituto", mode="before")
    @classmethod
    def _val_ser_sub(cls, v: Any) -> str | None:
        return _normalizar_serial(v)


@enrutador.get("")
def listar_garantias(
    es_venta_historica: bool | None = Query(default=None),
    estado: EstadoCasoPostventa | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    consulta = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.sucursal),
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.tecnico),
            joinedload(CasoPostventa.presupuestos),
        )
        .filter(CasoPostventa.tipo == TipoCasoPostventa.GARANTIA.value)
    )
    if es_venta_historica is not None:
        consulta = consulta.filter(CasoPostventa.es_venta_historica.is_(es_venta_historica))
    if estado is not None:
        consulta = consulta.filter(CasoPostventa.estado == estado.value)
    if sucursal_id is not None:
        consulta = consulta.filter(CasoPostventa.sucursal_id == sucursal_id)
    if busqueda and busqueda.strip():
        txt = busqueda.strip()
        consulta = consulta.filter(
            or_(
                CasoPostventa.numero_caso.ilike(f"%{txt}%"),
                CasoPostventa.serial_o_codigo.ilike(f"%{txt}%"),
                CasoPostventa.serial_historico.ilike(f"%{txt}%"),
                CasoPostventa.nro_nota_historica.ilike(f"%{txt}%"),
                CasoPostventa.descripcion_equipo.ilike(f"%{txt}%"),
                CasoPostventa.cliente_nombre_manual.ilike(f"%{txt}%"),
            )
        )
    casos = consulta.order_by(CasoPostventa.id.desc()).all()
    return [serializar_caso(c, hoy) for c in casos]


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_garantia(
    datos: GarantiaCrearEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
    if sucursal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sucursal no encontrada.",
        )

    hoy = obtener_fecha_hoy()

    # Resolver o crear cliente rápido si aplica
    cliente_id_final = datos.cliente_id
    cliente_nombre_manual = (datos.cliente_nombre or "").strip()
    cliente_telefono_manual = (datos.cliente_telefono or "").strip()
    if cliente_id_final is not None:
        cli = bd.query(Tercero).filter(Tercero.id == cliente_id_final).first()
        if cli is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cliente no encontrado.",
            )
    elif cliente_nombre_manual:
        doc_limpio = (datos.cliente_documento or "").strip().upper()
        cli_existente = None
        if doc_limpio:
            cli_existente = (
                bd.query(Tercero)
                .filter(Tercero.documento == doc_limpio, Tercero.tipo == TipoTercero.CLIENTE.value)
                .first()
            )
        if cli_existente is not None:
            cliente_id_final = cli_existente.id
        else:
            nuevo_cli = Tercero(
                tipo=TipoTercero.CLIENTE.value,
                nombre=cliente_nombre_manual,
                documento=doc_limpio or "",
                telefono=cliente_telefono_manual,
                direccion="",
                activo=True,
            )
            bd.add(nuevo_cli)
            bd.flush()
            cliente_id_final = nuevo_cli.id

    alerta_garantia: str | None = None
    equipo_id_final: int | None = None
    venta_id_final: int | None = None
    fecha_compra_orig: date | None = datos.fecha_compra_original
    serial_final = datos.serial_historico or datos.serial_o_codigo or ""
    descripcion_final = (datos.descripcion_equipo or "").strip()
    excepcion_aprobada = False

    if datos.es_venta_historica:
        # 1. Validaciones obligatorias de Garantía Histórica (SIN venta_id)
        if fecha_compra_orig is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="En garantías históricas es obligatoria la fecha_compra_original.",
            )
        dias_transcurridos = (hoy - fecha_compra_orig).days
        if dias_transcurridos < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La fecha de compra original no puede ser posterior al día de hoy.",
            )

        if datos.tipo_item == "EQUIPO":
            if not datos.serial_historico:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Para garantía histórica de EQUIPO el serial_historico es obligatorio.",
                )
            serial_final = datos.serial_historico
            if not descripcion_final:
                descripcion_final = (
                    (datos.marca_modelo_historico or "").strip()
                    or f"Equipo histórico {serial_final}"
                )
        else:
            desc_comp = (datos.descripcion_componente_historico or "").strip()
            if not desc_comp and not descripcion_final:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Para garantía histórica de COMPONENTE debe indicar descripcion_componente_historico.",
                )
            descripcion_final = desc_comp or descripcion_final
            serial_final = datos.serial_historico or datos.serial_o_codigo or "COMP-HIST"

        # 2. Regla de 180 días (6 meses) en America/Caracas
        if dias_transcurridos <= DIAS_LIMITE_GARANTIA:
            alerta_garantia = f"VIGENTE ({dias_transcurridos} días desde compra original)"
        else:
            if not datos.excepcion_fuera_plazo:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"La compra original superó el límite de {DIAS_LIMITE_GARANTIA} días "
                        f"({dias_transcurridos} días transcurridos). Requiere aprobación de "
                        "excepcion_fuera_plazo por Dirección o Administración."
                    ),
                )
            if usuario_actual.rol not in ROLES_EXCEPCION_FUERA_PLAZO:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "Solo DIRECCION o ADMINISTRACION puede aprobar una garantía histórica "
                        "con excepcion_fuera_plazo (> 180 días)."
                    ),
                )
            excepcion_aprobada = True
            alerta_garantia = (
                f"EXCEPCIÓN FUERA DE PLAZO APROBADA ({dias_transcurridos} días · "
                f"autorizó {usuario_actual.nombre})"
            )
    else:
        # Flujo estándar vinculado a venta existente en el sistema
        venta_obj: Venta | None = None
        if datos.venta_id is not None:
            venta_obj = bd.query(Venta).filter(Venta.id == datos.venta_id).first()
            if venta_obj is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Venta no encontrada en el sistema.",
                )
        elif datos.numero_nota_entrega:
            venta_obj = (
                bd.query(Venta)
                .filter(Venta.numero_nota == datos.numero_nota_entrega.strip())
                .first()
            )
        if venta_obj is not None:
            venta_id_final = venta_obj.id
            if fecha_compra_orig is None:
                fecha_compra_orig = venta_obj.fecha
            if cliente_id_final is None:
                cliente_id_final = venta_obj.cliente_id
        if serial_final:
            eq_bd = bd.query(Equipo).filter(Equipo.serial == serial_final).first()
            if eq_bd is not None:
                equipo_id_final = eq_bd.id
                if not descripcion_final:
                    descripcion_final = eq_bd.modelo
        if not descripcion_final:
            descripcion_final = (
                (datos.marca_modelo_historico or "").strip()
                or (datos.descripcion_componente_historico or "").strip()
                or serial_final
                or "Equipo en garantía"
            )
        if fecha_compra_orig is not None:
            dias_std = max(0, (hoy - fecha_compra_orig).days)
            if dias_std <= DIAS_LIMITE_GARANTIA:
                alerta_garantia = f"VIGENTE ({dias_std} días)"
            else:
                alerta_garantia = f"FUERA DE PLAZO ({dias_std} días)"

    accesorios_texto = datos.accesorios_recibidos.strip()
    if datos.trae_cargador and "cargador" not in accesorios_texto.lower():
        accesorios_texto = f"Cargador{', ' + accesorios_texto if accesorios_texto else ''}"

    numero_caso = generar_numero_caso(bd, TipoCasoPostventa.GARANTIA)
    caso = CasoPostventa(
        numero_caso=numero_caso,
        tipo=TipoCasoPostventa.GARANTIA.value,
        sucursal_id=datos.sucursal_id,
        cliente_id=cliente_id_final,
        equipo_id=equipo_id_final,
        venta_id=venta_id_final,
        numero_nota_entrega=(datos.numero_nota_entrega or datos.nro_nota_historica or "").strip(),
        serial_o_codigo=serial_final,
        descripcion_equipo=descripcion_final,
        tipo_marca_color=(datos.marca_modelo_historico or "").strip(),
        accesorios_recibidos=accesorios_texto,
        estado_fisico=datos.estado_fisico.strip(),
        clave_equipo=datos.clave_equipo.strip(),
        falla_reportada=datos.falla_reportada.strip(),
        estado=EstadoCasoPostventa.RECIBIDO.value,
        alerta_garantia=alerta_garantia,
        recibido_por_id=usuario_actual.id,
        cliente_nombre_manual=cliente_nombre_manual,
        cliente_telefono_manual=cliente_telefono_manual,
        es_venta_historica=datos.es_venta_historica,
        tipo_item=datos.tipo_item,
        fecha_compra_original=fecha_compra_orig,
        nro_nota_historica=(datos.nro_nota_historica or "").strip() or None,
        serial_historico=datos.serial_historico,
        marca_modelo_historico=(datos.marca_modelo_historico or "").strip() or None,
        descripcion_componente_historico=(datos.descripcion_componente_historico or "").strip() or None,
        sucursal_venta_original=(datos.sucursal_venta_original or "").strip() or None,
        trae_cargador=bool(datos.trae_cargador),
        excepcion_fuera_plazo=excepcion_aprobada,
        costo_garantia_usd=Decimal("0.00"),
    )
    bd.add(caso)
    bd.flush()

    if datos.es_venta_historica:
        accion_aud = (
            "GARANTIA_HISTORICA_EXCEPCION_FUERA_PLAZO"
            if excepcion_aprobada
            else "CREAR_GARANTIA_HISTORICA"
        )
        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="GARANTIAS",
            accion=accion_aud,
            entidad_id=caso.numero_caso,
            detalle_nuevo={
                "caso_id": caso.id,
                "es_venta_historica": True,
                "tipo_item": caso.tipo_item,
                "serial_historico": caso.serial_historico,
                "fecha_compra_original": (
                    caso.fecha_compra_original.isoformat()
                    if caso.fecha_compra_original
                    else None
                ),
                "nro_nota_historica": caso.nro_nota_historica,
                "excepcion_fuera_plazo": excepcion_aprobada,
            },
        )

    bd.commit()
    caso_full = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.sucursal),
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.tecnico),
            joinedload(CasoPostventa.presupuestos),
        )
        .filter(CasoPostventa.id == caso.id)
        .first()
    )
    return serializar_caso(caso_full, hoy)


@enrutador.patch("/{garantia_id}/resolver")
def resolver_garantia(
    garantia_id: int,
    datos: GarantiaResolverEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    caso = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.sucursal),
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.tecnico),
            joinedload(CasoPostventa.presupuestos),
        )
        .filter(
            CasoPostventa.id == garantia_id,
            CasoPostventa.tipo == TipoCasoPostventa.GARANTIA.value,
        )
        .first()
    )
    if caso is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Garantía no encontrada.",
        )

    hoy = obtener_fecha_hoy()
    suc_stock_id = datos.sucursal_stock_id or caso.sucursal_id
    costo_gasto_total = Decimal("0.00")
    equipo_hospital_id: int | None = None
    asiento_id: int | None = None

    if datos.diagnostico.strip():
        caso.diagnostico = datos.diagnostico.strip()
    if datos.trabajo_realizado.strip():
        caso.trabajo_realizado = datos.trabajo_realizado.strip()
    elif datos.observaciones.strip():
        caso.trabajo_realizado = datos.observaciones.strip()

    if datos.resolucion_tipo in ("REPARADO", "MANTENIMIENTO"):
        if datos.repuesto_articulo_id is not None:
            art = (
                bd.query(CatalogoArticulo)
                .options(joinedload(CatalogoArticulo.precios))
                .filter(CatalogoArticulo.id == datos.repuesto_articulo_id)
                .first()
            )
            if art is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Repuesto no encontrado en catálogo.",
                )
            stock_disp = calcular_stock_componente(bd, art.id, suc_stock_id)
            if stock_disp < datos.repuesto_cantidad:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Stock insuficiente de {art.sku} en la sucursal (disponible: {stock_disp}).",
                )
            precio_vig = art.precios[0] if art.precios else None
            costo_u = (
                precio_vig.costo_referencia_usd
                if precio_vig and precio_vig.costo_referencia_usd is not None
                else Decimal("0.00")
            )
            costo_gasto_total = _q2(costo_u * datos.repuesto_cantidad)
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.SALIDA_TALLER.value,
                    articulo_id=art.id,
                    equipo_id=None,
                    sucursal_id=suc_stock_id,
                    cantidad=-int(datos.repuesto_cantidad),
                    costo_unitario_usd=costo_u,
                    documento_ref=caso.numero_caso,
                    motivo=f"Repuesto usado en garantía {caso.numero_caso} ({datos.resolucion_tipo})",
                    usuario_id=usuario_actual.id,
                )
            )
            bd.add(
                CasoRepuestoUsado(
                    caso_id=caso.id,
                    articulo_id=art.id,
                    cantidad=int(datos.repuesto_cantidad),
                    costo_unitario_snapshot_usd=costo_u,
                )
            )
            if costo_gasto_total > 0:
                asegurar_plan_cuentas(bd)
                asiento = registrar_asiento(
                    bd,
                    fecha=hoy,
                    referencia=caso.numero_caso,
                    modulo_origen="GARANTIAS",
                    entidad_id=caso.id,
                    descripcion=f"Gasto por garantía {caso.numero_caso} · Repuesto {art.sku} x{datos.repuesto_cantidad}",
                    lineas=[
                        {
                            "codigo_cuenta": "6.2.04",
                            "debe_usd": costo_gasto_total,
                            "haber_usd": Decimal("0.00"),
                            "descripcion": f"Gasto por garantías ({caso.numero_caso})",
                        },
                        {
                            "codigo_cuenta": "1.1.05",
                            "debe_usd": Decimal("0.00"),
                            "haber_usd": costo_gasto_total,
                            "descripcion": f"Salida de componente {art.sku} por garantía",
                        },
                    ],
                    creado_por_id=usuario_actual.id,
                )
                asiento_id = asiento.id

    elif datos.resolucion_tipo == "CAMBIO_EQUIPO":
        # 1. Ingresar el equipo defectuoso al inventario en estado HOSPITAL
        serial_danado = _normalizar_serial(caso.serial_historico or caso.serial_o_codigo)
        if not serial_danado:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La garantía no tiene serial del equipo dañado para ingresar a HOSPITAL.",
            )
        nota_hospital = f"Ingreso por cambio de garantía histórica ({caso.numero_caso})"
        eq_danado = bd.query(Equipo).filter(Equipo.serial == serial_danado).first()
        if eq_danado is None:
            eq_danado = Equipo(
                serial=serial_danado,
                modelo=(caso.marca_modelo_historico or caso.descripcion_equipo or f"Equipo {serial_danado}")[:160],
                configuracion="",
                ubicacion_id=caso.sucursal_id,
                estado=EstadoEquipo.HOSPITAL.value,
                costo_compra_usd=Decimal("0.00"),
                costo_flete_usd=Decimal("0.00"),
                costo_taller_usd=Decimal("0.00"),
                primer_costo_usd=Decimal("0.00"),
                comision_preparacion_usd=Decimal("0.00"),
                costo_final_usd=Decimal("0.00"),
                precio_promo_usd=Decimal("0.00"),
                incluye_cargador=bool(caso.trae_cargador),
                observaciones_llegada=nota_hospital,
            )
            bd.add(eq_danado)
            bd.flush()
        else:
            eq_danado.estado = EstadoEquipo.HOSPITAL.value
            eq_danado.ubicacion_id = caso.sucursal_id
            prev_obs = (eq_danado.observaciones_llegada or "").strip()
            if nota_hospital not in prev_obs:
                eq_danado.observaciones_llegada = (
                    f"{prev_obs} | {nota_hospital}" if prev_obs else nota_hospital
                )
        equipo_hospital_id = eq_danado.id
        caso.equipo_id = eq_danado.id

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=None,
                equipo_id=eq_danado.id,
                sucursal_id=caso.sucursal_id,
                cantidad=1,
                costo_unitario_usd=Decimal("0.00"),
                documento_ref=caso.numero_caso,
                motivo=nota_hospital,
                usuario_id=usuario_actual.id,
            )
        )

        # 2. Descontar del inventario actual el equipo sustituto entregado
        eq_sub: Equipo | None = None
        if datos.equipo_sustituto_id is not None:
            eq_sub = bd.query(Equipo).filter(Equipo.id == datos.equipo_sustituto_id).first()
        elif datos.serial_sustituto:
            eq_sub = bd.query(Equipo).filter(Equipo.serial == datos.serial_sustituto).first()

        if eq_sub is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Para CAMBIO_EQUIPO debe seleccionar un equipo sustituto válido (equipo_sustituto_id o serial_sustituto).",
            )
        if eq_sub.id == eq_danado.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El equipo sustituto no puede ser el mismo equipo dañado.",
            )
        if eq_sub.estado in (EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El equipo sustituto {eq_sub.serial} no está disponible en stock (estado: {eq_sub.estado}).",
            )

        costo_sub = _q2(
            eq_sub.costo_final_usd
            if (eq_sub.costo_final_usd or Decimal("0")) > 0
            else (
                (eq_sub.costo_compra_usd or Decimal("0"))
                + (eq_sub.costo_flete_usd or Decimal("0"))
                + (eq_sub.costo_taller_usd or Decimal("0"))
                + (eq_sub.comision_preparacion_usd or Decimal("0"))
            )
        )
        eq_sub.estado = EstadoEquipo.VENDIDO.value
        caso.equipo_sustituto_id = eq_sub.id
        costo_gasto_total = costo_sub

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_NEGATIVO.value,
                articulo_id=None,
                equipo_id=eq_sub.id,
                sucursal_id=eq_sub.ubicacion_id,
                cantidad=-1,
                costo_unitario_usd=costo_sub,
                documento_ref=caso.numero_caso,
                motivo=f"Entrega de equipo sustituto por cambio de garantía histórica {caso.numero_caso}",
                usuario_id=usuario_actual.id,
            )
        )

        # 3. Contabilidad por partida doble: Gasto por Garantías (6.2.04) vs Inventario Equipos (1.1.04)
        if costo_gasto_total > 0:
            asegurar_plan_cuentas(bd)
            asiento = registrar_asiento(
                bd,
                fecha=hoy,
                referencia=caso.numero_caso,
                modulo_origen="GARANTIAS",
                entidad_id=caso.id,
                descripcion=(
                    f"Cambio de equipo por garantía histórica {caso.numero_caso} "
                    f"(sale {eq_sub.serial}, entra a HOSPITAL {eq_danado.serial})"
                ),
                lineas=[
                    {
                        "codigo_cuenta": "6.2.04",
                        "debe_usd": costo_gasto_total,
                        "haber_usd": Decimal("0.00"),
                        "descripcion": f"Gasto por garantía · Cambio equipo {caso.numero_caso}",
                    },
                    {
                        "codigo_cuenta": "1.1.04",
                        "debe_usd": Decimal("0.00"),
                        "haber_usd": costo_gasto_total,
                        "descripcion": f"Baja de inventario por sustitución {eq_sub.serial}",
                    },
                ],
                creado_por_id=usuario_actual.id,
            )
            asiento_id = asiento.id

    elif datos.resolucion_tipo == "CAMBIO_COMPONENTE":
        if datos.articulo_sustituto_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Para CAMBIO_COMPONENTE debe indicar articulo_sustituto_id.",
            )
        art_sub = (
            bd.query(CatalogoArticulo)
            .options(joinedload(CatalogoArticulo.precios))
            .filter(CatalogoArticulo.id == datos.articulo_sustituto_id)
            .first()
        )
        if art_sub is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Componente sustituto no encontrado en catálogo.",
            )
        stock_disp = calcular_stock_componente(bd, art_sub.id, suc_stock_id)
        if stock_disp < datos.cantidad_sustituto:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente de {art_sub.sku} en la sucursal (disponible: {stock_disp}).",
            )
        precio_vig = art_sub.precios[0] if art_sub.precios else None
        costo_u = (
            precio_vig.costo_referencia_usd
            if precio_vig and precio_vig.costo_referencia_usd is not None
            else Decimal("0.00")
        )
        costo_gasto_total = _q2(costo_u * datos.cantidad_sustituto)
        caso.articulo_sustituto_id = art_sub.id

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_NEGATIVO.value,
                articulo_id=art_sub.id,
                equipo_id=None,
                sucursal_id=suc_stock_id,
                cantidad=-int(datos.cantidad_sustituto),
                costo_unitario_usd=costo_u,
                documento_ref=caso.numero_caso,
                motivo=f"Entrega de componente sustituto por garantía histórica {caso.numero_caso}",
                usuario_id=usuario_actual.id,
            )
        )

        # Enviar componente dañado recibido al Cementerio / Cuarentena de Componentes Dañados
        try:
            from app.modelos_operaciones import OrigenComponenteDanado
            from app.rutas.componentes_danados import registrar_componente_danado

            registrar_componente_danado(
                bd,
                articulo_id=art_sub.id,
                sucursal_id=caso.sucursal_id,
                cantidad=int(datos.cantidad_sustituto),
                motivo_falla=f"Garantía histórica {caso.numero_caso}: {caso.falla_reportada}",
                usuario_id=usuario_actual.id,
                origen=OrigenComponenteDanado.GARANTIA.value,
                documento_ref=caso.numero_caso,
                observaciones=datos.observaciones.strip() or "Ingreso por cambio de garantía histórica",
                descontar_inventario=False,
            )
        except Exception:
            pass

        if costo_gasto_total > 0:
            asegurar_plan_cuentas(bd)
            asiento = registrar_asiento(
                bd,
                fecha=hoy,
                referencia=caso.numero_caso,
                modulo_origen="GARANTIAS",
                entidad_id=caso.id,
                descripcion=f"Cambio de componente por garantía histórica {caso.numero_caso} ({art_sub.sku} x{datos.cantidad_sustituto})",
                lineas=[
                    {
                        "codigo_cuenta": "6.2.04",
                        "debe_usd": costo_gasto_total,
                        "haber_usd": Decimal("0.00"),
                        "descripcion": f"Gasto por garantía · Cambio componente {caso.numero_caso}",
                    },
                    {
                        "codigo_cuenta": "1.1.05",
                        "debe_usd": Decimal("0.00"),
                        "haber_usd": costo_gasto_total,
                        "descripcion": f"Salida de componente {art_sub.sku} por garantía",
                    },
                ],
                creado_por_id=usuario_actual.id,
            )
            asiento_id = asiento.id

    caso.resolucion_tipo = datos.resolucion_tipo
    caso.costo_garantia_usd = _q2((caso.costo_garantia_usd or Decimal("0.00")) + costo_gasto_total)
    caso.estado = EstadoCasoPostventa.ENTREGADO.value
    caso.fecha_cierre = datetime.now(ZONA_CARACAS)

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="GARANTIAS",
        accion=f"RESOLVER_GARANTIA_{datos.resolucion_tipo}",
        entidad_id=caso.numero_caso,
        detalle_nuevo={
            "caso_id": caso.id,
            "resolucion_tipo": datos.resolucion_tipo,
            "costo_garantia_usd": float(costo_gasto_total),
            "equipo_hospital_id": equipo_hospital_id,
            "equipo_sustituto_id": caso.equipo_sustituto_id,
            "articulo_sustituto_id": caso.articulo_sustituto_id,
            "asiento_contable_id": asiento_id,
        },
    )

    bd.commit()
    res = serializar_caso(caso, hoy)
    res["equipo_hospital_id"] = equipo_hospital_id
    res["asiento_contable_id"] = asiento_id
    return res


@enrutador.get("/{garantia_id}/comprobante-pdf")
def descargar_comprobante_garantia_pdf(
    garantia_id: int,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    caso = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.sucursal),
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.recibido_por),
        )
        .filter(
            CasoPostventa.id == garantia_id,
            CasoPostventa.tipo == TipoCasoPostventa.GARANTIA.value,
        )
        .first()
    )
    if caso is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Garantía no encontrada.",
        )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.4 * cm,
    )
    estilos = getSampleStyleSheet()
    naranja = colors.HexColor("#E85A28")
    oscuro = colors.HexColor("#111827")
    gris = colors.HexColor("#4B5563")
    fondo_suave = colors.HexColor("#FFF7ED")

    st_titulo = ParagraphStyle(
        "TitGar", parent=estilos["Heading1"], fontSize=15, textColor=naranja, spaceAfter=2
    )
    st_sub = ParagraphStyle(
        "SubGar", parent=estilos["Normal"], fontSize=9, textColor=gris, spaceAfter=6
    )
    st_cell = ParagraphStyle("CellGar", parent=estilos["Normal"], fontSize=9, leading=12, textColor=oscuro)
    st_bold = ParagraphStyle("BoldGar", parent=estilos["Normal"], fontSize=9, leading=12, fontName="Helvetica-Bold", textColor=oscuro)

    etiqueta_tipo = "GARANTÍA HISTÓRICA (VENTA PREVIA AL SISTEMA)" if caso.es_venta_historica else "GARANTÍA OFICIAL"
    cliente_nom = caso.cliente.nombre if caso.cliente else (caso.cliente_nombre_manual or "Cliente general")
    cliente_doc = (caso.cliente.documento if caso.cliente else "") or "N/A"
    cliente_tel = ((caso.cliente.telefono if caso.cliente else "") or caso.cliente_telefono_manual or "N/A")
    fecha_compra_txt = caso.fecha_compra_original.strftime("%d/%m/%Y") if caso.fecha_compra_original else "No indicada"
    serial_txt = caso.serial_historico or caso.serial_o_codigo or "N/A"
    nota_prev = caso.nro_nota_historica or caso.numero_nota_entrega or "N/A"
    sede_orig = caso.sucursal_venta_original or (caso.sucursal.nombre if caso.sucursal else "Tekio Central")
    fecha_ing = caso.fecha_ingreso.astimezone(ZONA_CARACAS).strftime("%d/%m/%Y %I:%M %p") if caso.fecha_ingreso else ""

    elementos: list[Any] = [
        Paragraph("TEKIO ELECTRONICS 2024, C.A. · RIF J-50637518-4", st_titulo),
        Paragraph(f"COMPROBANTE DE RECEPCIÓN DE GARANTÍA · {caso.numero_caso}", st_bold),
        Paragraph(f"Modalidad: <b>{etiqueta_tipo}</b> · Sede recepción: {caso.sucursal.nombre if caso.sucursal else 'Tekio'} · Ingreso: {fecha_ing}", st_sub),
        Spacer(1, 0.25 * cm),
    ]

    datos_tabla = [
        [Paragraph("<b>Cliente:</b>", st_bold), Paragraph(cliente_nom, st_cell), Paragraph("<b>Cédula / RIF:</b>", st_bold), Paragraph(cliente_doc, st_cell)],
        [Paragraph("<b>Teléfono:</b>", st_bold), Paragraph(cliente_tel, st_cell), Paragraph("<b>Tipo de ítem:</b>", st_bold), Paragraph(caso.tipo_item or "EQUIPO", st_cell)],
        [Paragraph("<b>Serial / Código:</b>", st_bold), Paragraph(serial_txt, st_bold), Paragraph("<b>Fecha compra original:</b>", st_bold), Paragraph(fecha_compra_txt, st_cell)],
        [Paragraph("<b>Equipo / Componente:</b>", st_bold), Paragraph(caso.descripcion_equipo or "N/A", st_cell), Paragraph("<b>Nota / Ref. previa:</b>", st_bold), Paragraph(nota_prev, st_cell)],
        [Paragraph("<b>Sede de compra:</b>", st_bold), Paragraph(sede_orig, st_cell), Paragraph("<b>¿Trae cargador?:</b>", st_bold), Paragraph("SÍ" if caso.trae_cargador else "NO", st_cell)],
        [Paragraph("<b>Vigencia / Estado:</b>", st_bold), Paragraph(caso.alerta_garantia or caso.estado, st_cell), Paragraph("<b>Resolución:</b>", st_bold), Paragraph(caso.resolucion_tipo or caso.estado, st_cell)],
    ]
    tabla = Table(datos_tabla, colWidths=[3.4 * cm, 5.9 * cm, 3.6 * cm, 5.6 * cm])
    tabla.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), fondo_suave),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elementos.append(tabla)
    elementos.append(Spacer(1, 0.35 * cm))

    obs_tabla = Table(
        [
            [Paragraph("<b>Falla reportada por el cliente</b>", st_bold)],
            [Paragraph(caso.falla_reportada or "Sin detalle", st_cell)],
            [Paragraph("<b>Observaciones físicas / Accesorios recibidos</b>", st_bold)],
            [Paragraph(f"Estado físico: {caso.estado_fisico or 'Sin observaciones'} | Accesorios: {caso.accesorios_recibidos or 'Ninguno'}", st_cell)],
        ],
        colWidths=[18.5 * cm],
    )
    obs_tabla.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), fondo_suave),
                ("BACKGROUND", (0, 2), (-1, 2), fondo_suave),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elementos.append(obs_tabla)
    elementos.append(Spacer(1, 0.35 * cm))
    elementos.append(
        Paragraph(
            "Política de Garantía Tekio Electronics: Cobertura de 180 días (6 meses) por defectos de fábrica. "
            "No cubre golpes, derrames de líquido, variaciones eléctricas ni manipulación externa.",
            st_sub,
        )
    )
    elementos.append(Spacer(1, 0.9 * cm))

    firmas = Table(
        [
            [
                Paragraph("____________________________<br/><b>Recibido por (Tekio)</b>", st_cell),
                Paragraph("____________________________<br/><b>Firma del Cliente (Recepción)</b>", st_cell),
                Paragraph("____________________________<br/><b>Firma del Cliente (Entrega)</b>", st_cell),
            ]
        ],
        colWidths=[6.1 * cm, 6.2 * cm, 6.2 * cm],
    )
    firmas.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER")]))
    elementos.append(firmas)

    doc.build(elementos)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="comprobante_garantia_{caso.numero_caso}.pdf"'},
    )
