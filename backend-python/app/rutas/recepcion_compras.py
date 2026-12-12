from __future__ import annotations

import csv
import io
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.empresa import RAZON_SOCIAL, RIF
from app.core.validacion import ModeloEntradaLimpio
from app.esquemas import normalizar_sku
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, CatalogoPrecio, Sucursal, TipoArticulo, Usuario
from app.utils.sku import generar_sku_desde_descripcion
from app.modelos_logistica import (
    Compra,
    CompraComponente,
    CompraTracking,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.logistica import ROLES_LOGISTICA
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import puede_ver_costos, requerir_roles
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import registrar_asiento


enrutador = APIRouter(prefix="/api/logistica", tags=["Recepción de Compras (Escáner y Masiva)"])

CONDICIONES_VALIDAS = frozenset({"EXCELENTE", "BUENO", "CON_DETALLES", "CON_FALLA"})
ESTADOS_INICIALES_VALIDOS = frozenset(
    {
        EstadoEquipo.EN_REVISION.value,
        EstadoEquipo.POR_PREPARAR.value,
        EstadoEquipo.EN_PREPARACION.value,
        EstadoEquipo.HOSPITAL.value,
        EstadoEquipo.CEMENTERIO.value,
        EstadoEquipo.LISTO.value,
    }
)

MAPA_PROCESO_A_ESTADO: dict[str, str] = {
    "REVISION": EstadoEquipo.EN_REVISION.value,
    "REVISIÓN": EstadoEquipo.EN_REVISION.value,
    "EN_REVISION": EstadoEquipo.EN_REVISION.value,
    "PREPARACION": EstadoEquipo.POR_PREPARAR.value,
    "PREPARACIÓN": EstadoEquipo.POR_PREPARAR.value,
    "POR_PREPARAR": EstadoEquipo.POR_PREPARAR.value,
    "EN_PREPARACION": EstadoEquipo.EN_PREPARACION.value,
    "HOSPITAL": EstadoEquipo.HOSPITAL.value,
    "CEMENTERIO": EstadoEquipo.CEMENTERIO.value,
    "LISTO": EstadoEquipo.LISTO.value,
    "DISPONIBLE": EstadoEquipo.LISTO.value,
}


def _d2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int) -> float:
    return float(_d2(val))


def _norm_header(texto: Any) -> str:
    s = str(texto or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _parse_bool(valor: Any, default: bool = True) -> bool:
    if isinstance(valor, bool):
        return valor
    s = str(valor or "").strip().lower()
    if not s:
        return default
    if s in ("no", "n", "false", "0", "falso"):
        return False
    return True


class EquipoRecepcionEntrada(ModeloEntradaLimpio):
    serial: str = Field(default="", max_length=100)
    serial_provisional: bool = False
    generar_serial_provisional: bool = False
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(default="", max_length=160)
    confirmar_cambio_modelo: bool = False
    descripcion: str = Field(default="", max_length=255)
    articulo_id: int | None = None
    procesador: str = Field(default="", max_length=160)
    ram: str = Field(default="", max_length=60)
    almacenamiento: str = Field(default="", max_length=60)
    categoria: str = Field(default="Laptop", max_length=100)
    condicion_llegada: Literal["EXCELENTE", "BUENO", "CON_DETALLES", "CON_FALLA"] = "BUENO"
    incluye_cargador: bool = True
    trae_cargador: bool | None = None
    especificaciones_verificadas: bool | None = None
    observaciones_llegada: str = Field(default="", max_length=500)
    estado_inicial: Literal[
        "EN_REVISION", "POR_PREPARAR", "EN_PREPARACION", "HOSPITAL", "CEMENTERIO", "LISTO"
    ] = "POR_PREPARAR"
    proceso_inicial: str | None = Field(default=None, max_length=30)
    costo_compra_usd: Decimal | None = Field(default=None, ge=0)
    primer_costo_usd: Decimal | None = Field(default=None, ge=0)
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)


class ComponenteRecepcionEntrada(ModeloEntradaLimpio):
    articulo_id: int | None = None
    sku: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    categoria: str = Field(default="REPUESTO", max_length=100)
    tipo: Literal["COMPONENTE", "ACCESORIO"] = "COMPONENTE"
    cantidad: int = Field(gt=0)
    costo_unitario_usd: Decimal = Field(default=Decimal("0"), ge=0)
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)


class RecepcionCompraEntrada(ModeloEntradaLimpio):
    sucursal_destino_id: int
    tracking_id: int | None = None
    gastos_envio_venezuela_usd: Decimal | None = Field(default=None, ge=0)
    instrumento_envio_id: int | None = None
    referencia_envio: str = Field(default="", max_length=120)
    nota_envio: str = Field(default="", max_length=300)
    monto_envio_moneda_origen: Decimal | None = Field(default=None, ge=0)
    cerrar_compra: bool = False
    equipos: list[EquipoRecepcionEntrada] = Field(default_factory=list)
    componentes: list[ComponenteRecepcionEntrada] = Field(default_factory=list)


@enrutador.get("/compras/pendientes-recepcion")
def listar_compras_pendientes_recepcion(
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista compras en estado PENDIENTE, PENDIENTE_RECEPCION, EN_TRANSITO o RECIBIDA_PARCIAL."""
    estados_abiertos = [
        EstadoCompra.PENDIENTE.value,
        "PENDIENTE_RECEPCION",
        "EN_TRANSITO",
        EstadoCompra.RECIBIDA_PARCIAL.value,
    ]
    compras = (
        bd.query(Compra)
        .options(
            joinedload(Compra.proveedor),
            joinedload(Compra.equipos),
            joinedload(Compra.componentes),
            joinedload(Compra.trackings),
        )
        .filter(Compra.estado.in_(estados_abiertos))
        .order_by(Compra.id.desc())
        .all()
    )
    ver_costos = puede_ver_costos(usuario_actual.rol)
    salida: list[dict[str, Any]] = []
    for c in compras:
        recibidos_eq = len(c.equipos or [])
        esperada = int(getattr(c, "cantidad_esperada", 0) or 0)
        if esperada <= 0:
            esperada = max(recibidos_eq, 1)
        fila: dict[str, Any] = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "origen": c.origen,
            "tipo_compra": getattr(c, "tipo_compra", "NACIONAL"),
            "proveedor": c.proveedor.nombre if c.proveedor else "Sin proveedor",
            "fecha": c.fecha.isoformat(),
            "factura_orden": c.factura_orden,
            "numero_guia": getattr(c, "numero_guia", ""),
            "estado": c.estado,
            "equipos_recibidos": recibidos_eq,
            "cantidad_esperada": esperada,
            "trackings": [
                {
                    "id": t.id,
                    "numero_tracking": t.numero_tracking,
                    "courier": t.courier,
                    "estado": t.estado,
                }
                for t in (c.trackings or [])
            ],
        }
        if ver_costos:
            fila["monto_mercancia_usd"] = _r2(c.monto_mercancia_usd or 0)
            fila["taxes_usd"] = _r2(getattr(c, "taxes_usd", 0) or 0)
            fila["envio_miami_usd"] = _r2(getattr(c, "envio_miami_usd", 0) or 0)
            fila["subtotal_miami_usd"] = _r2(
                getattr(c, "subtotal_miami_usd", 0)
                or ((c.monto_mercancia_usd or 0) + (getattr(c, "taxes_usd", 0) or 0) + (getattr(c, "envio_miami_usd", 0) or 0))
            )
            fila["gastos_envio_venezuela_usd"] = _r2(getattr(c, "gastos_envio_venezuela_usd", 0) or 0)
            fila["envio_usd"] = _r2(c.envio_usd or 0)
            fila["aduana_usd"] = _r2(getattr(c, "aduana_usd", 0) or 0)
            fila["otros_gastos_usd"] = _r2(c.otros_gastos_usd or 0)
        fila["descripcion_lote"] = getattr(c, "descripcion_lote", "") or c.nota or ""
        salida.append(fila)
    return salida


@enrutador.get("/compras/plantilla-recepcion.xlsx")
def descargar_plantilla_recepcion_xlsx(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
) -> StreamingResponse:
    """Descarga la plantilla Excel (.xlsx) oficial de Tekio para recepción masiva de compras."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Recepción Compras"

    fill_banner = PatternFill(start_color="E85A28", end_color="E85A28", fill_type="solid")
    fill_hdr = PatternFill(start_color="F6F6F6", end_color="F6F6F6", fill_type="solid")
    font_banner = Font(bold=True, color="FFFFFF", size=11)
    font_hdr = Font(bold=True, color="191818", size=10)

    ws.merge_cells("A1:K1")
    ws["A1"] = f"{RAZON_SOCIAL} (RIF {RIF}) — Plantilla Oficial de Recepción Masiva de Compras"
    ws["A1"].fill = fill_banner
    ws["A1"].font = font_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    headers = [
        "serial",
        "sku",
        "sku_o_modelo",
        "categoria",
        "ram",
        "almacenamiento",
        "condicion_llegada",
        "incluye_cargador",
        "observaciones_llegada",
        "estado_inicial",
        "cantidad",
    ]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    instrucciones = [
        "Serial único (dejar vacío para componentes/accesorios)",
        "Opcional: dejar vacío para generar automáticamente desde la descripción",
        "Modelo del equipo o descripción del componente/accesorio",
        "Laptop | RAM | SSD | CARGADOR | BATERIA | ACCESORIO | REPUESTO",
        "Solo equipos (ej. 16GB)",
        "Solo equipos (ej. 512GB SSD)",
        "EXCELENTE | BUENO | CON_DETALLES | CON_FALLA",
        "SI | NO",
        "Detalles de llegada",
        "POR_PREPARAR | EN_REVISION | HOSPITAL | LISTO",
        "Entero >= 1",
    ]
    ws.append(instrucciones)
    fill_inst = PatternFill(start_color="FDF0EB", end_color="FDF0EB", fill_type="solid")
    font_inst = Font(italic=True, color="7A2E14", size=9)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=3, column=col_idx)
        c.fill = fill_inst
        c.font = font_inst
        c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[3].height = 26

    ws.append(["SN-EJEMPLO-001", "", "Lenovo ThinkPad T14", "Laptop", "16GB", "512GB SSD", "EXCELENTE", "SI", "Sin detalles", "POR_PREPARAR", 1])
    ws.append(["SN-EJEMPLO-002", "", "Dell Latitude 5420", "Laptop", "8GB", "256GB SSD", "CON_DETALLES", "NO", "Rayón leve en tapa, sin cargador", "POR_PREPARAR", 1])
    ws.append(["", "", "Memoria RAM DDR4 8GB Kingston", "RAM", "", "", "EXCELENTE", "NO", "Accesorio/Componente con SKU automático", "LISTO", 5])

    for idx_col, col in enumerate(ws.iter_cols(min_row=2, max_row=6, min_col=1, max_col=len(headers)), start=1):
        max_len = max((len(str(cell.value or "")) for cell in col), default=12)
        ws.column_dimensions[get_column_letter(idx_col)].width = min(max(max_len + 3, 16), 38)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="tekio_plantilla_recepcion_compras.xlsx"'},
    )


def _ejecutar_recepcion_compra_atomica(
    bd: Session,
    *,
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario,
    modo: str,
) -> dict[str, Any]:
    if not datos.equipos and not datos.componentes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes incluir al menos un equipo serializado o un componente para recibir.",
        )

    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.equipos), joinedload(Compra.trackings))
        .filter(Compra.id == compra_id)
        .first()
    )
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
    if sucursal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sede destino no encontrada.")

    hoy = obtener_fecha_hoy()

    # Validar seriales duplicados en lote y contra la BD (normalizados en mayúsculas y sin espacios)
    prefijo_prov = f"PROV-{hoy.strftime('%Y%m')}-"
    existentes_prov = {
        r[0].upper()
        for r in bd.query(Equipo.serial)
        .filter(func.upper(Equipo.serial).like(f"{prefijo_prov}%"))
        .all()
        if r[0]
    }
    contador_prov = len(existentes_prov)

    seriales_lote: set[str] = set()
    seriales_norm: list[str] = []
    es_provisional_flags: list[bool] = []
    for eq_in in datos.equipos:
        quiere_prov = bool(eq_in.serial_provisional or eq_in.generar_serial_provisional)
        sn_raw = re.sub(r"\s+", "", (eq_in.serial or "")).upper()
        if quiere_prov and not sn_raw:
            while True:
                contador_prov += 1
                cand = f"{prefijo_prov}{contador_prov:04d}"
                if cand not in existentes_prov and cand not in seriales_lote:
                    sn = cand
                    existentes_prov.add(cand)
                    break
            es_prov = True
        else:
            if len(sn_raw) < 2:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cada equipo recibido requiere un serial válido (o activar 'Sin serial legible' para generar provisional).",
                )
            sn = normalizar_serial(sn_raw)
            es_prov = quiere_prov or sn.startswith("PROV-")
        if sn in seriales_lote:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Serial duplicado dentro del mismo lote de recepción: '{sn}'.",
            )
        seriales_lote.add(sn)
        seriales_norm.append(sn)
        es_provisional_flags.append(es_prov)

    mapa_en_transito_compra: dict[str, Equipo] = {}
    if seriales_norm:
        existentes_objs = (
            bd.query(Equipo)
            .filter(func.upper(Equipo.serial).in_(seriales_norm))
            .all()
        )
        dups_bloqueados: list[str] = []
        for eq_ex in existentes_objs:
            if eq_ex.compra_id == compra.id and eq_ex.estado == EstadoEquipo.EN_TRANSITO.value:
                mapa_en_transito_compra[eq_ex.serial.upper()] = eq_ex
            else:
                dups_bloqueados.append(eq_ex.serial)
        if dups_bloqueados:
            dups = ", ".join(dups_bloqueados[:5])
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Los siguientes seriales ya existen en el inventario: {dups}.",
            )

    # Sumar acumulativamente el envío de esta recepción parcial/total a los gastos de envío a Venezuela
    envio_parcial_ingresado = Decimal("0.00")
    if datos.gastos_envio_venezuela_usd is not None and _d2(datos.gastos_envio_venezuela_usd) > Decimal("0.00"):
        envio_parcial_ingresado = _d2(datos.gastos_envio_venezuela_usd)
        compra.gastos_envio_venezuela_usd = _d2(
            Decimal(getattr(compra, "gastos_envio_venezuela_usd", 0) or 0) + envio_parcial_ingresado
        )

    # Prorrateo automático del Primer Costo (Costo Aterrizado):
    # (Monto compra + Taxes + Envío a Miami + Gastos envío a Venezuela + envío/aduana/otros) / Cantidad de equipos
    gastos_log = _d2(
        Decimal(getattr(compra, "taxes_usd", 0) or 0)
        + Decimal(getattr(compra, "envio_miami_usd", 0) or 0)
        + Decimal(getattr(compra, "gastos_envio_venezuela_usd", 0) or 0)
        + Decimal(compra.envio_usd or 0)
        + Decimal(getattr(compra, "aduana_usd", 0) or 0)
        + Decimal(compra.otros_gastos_usd or 0)
    )
    costo_total_lote = _d2(Decimal(compra.monto_mercancia_usd or 0) + gastos_log)
    total_unidades_base = max(
        int(getattr(compra, "cantidad_esperada", 0) or 0),
        len(compra.equipos or []) + len(datos.equipos),
        1,
    )
    flete_unitario = _d2(gastos_log / Decimal(total_unidades_base)) if gastos_log > 0 else Decimal("0.00")
    costo_base_auto = (
        _d2(Decimal(compra.monto_mercancia_usd or 0) / Decimal(total_unidades_base))
        if Decimal(compra.monto_mercancia_usd or 0) > 0
        else Decimal("0.00")
    )
    primer_costo_auto = _d2(costo_total_lote / Decimal(total_unidades_base)) if costo_total_lote > 0 else Decimal("0.00")

    # Validar cuadre exacto de costos manuales SOLO al cerrar la compra (nunca en recepciones parciales con equipos EN_TRANSITO)
    ya_recibidos_compra = [
        e for e in (compra.equipos or []) if e.estado != EstadoEquipo.EN_TRANSITO.value
    ]
    tiene_manual_todos = (
        datos.cerrar_compra
        and len(datos.equipos) > 0
        and all(eq_in.primer_costo_usd is not None for eq_in in datos.equipos)
        and costo_total_lote > Decimal("0.00")
    )
    if tiene_manual_todos:
        ya_asignado = sum(
            (Decimal(e.primer_costo_usd or (e.costo_compra_usd + e.costo_flete_usd)) for e in ya_recibidos_compra),
            Decimal("0.00"),
        )
        suma_manual = _d2(ya_asignado + sum((_d2(eq_in.primer_costo_usd or 0) for eq_in in datos.equipos), Decimal("0.00")))
        if abs(suma_manual - costo_total_lote) > Decimal("0.05"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"La suma de los costos manuales por serial (${float(suma_manual):,.2f}) no cuadra con el "
                    f"costo total aterrizado del lote (${float(costo_total_lote):,.2f})."
                ),
            )

    equipos_creados: list[Equipo] = []
    valor_total_equipos = Decimal("0.00")
    valor_total_componentes = Decimal("0.00")

    try:
        for eq_in, sn, es_prov in zip(datos.equipos, seriales_norm, es_provisional_flags):
            art: CatalogoArticulo | None = None
            if eq_in.articulo_id is not None:
                art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == eq_in.articulo_id).first()

            modelo_final = (
                eq_in.modelo.strip()
                or eq_in.descripcion.strip()
                or (art.descripcion if art else "")
                or sn
            )
            marca_final = eq_in.marca.strip()
            cpu_final = eq_in.procesador.strip()
            ram_final = eq_in.ram.strip()
            disco_final = eq_in.almacenamiento.strip()
            specs_partes = [p for p in [cpu_final, ram_final, disco_final] if p]
            config_final = " / ".join(specs_partes)
            incluye_carg = (
                bool(eq_in.trae_cargador)
                if eq_in.trae_cargador is not None
                else bool(eq_in.incluye_cargador)
            )
            if eq_in.especificaciones_verificadas is not None:
                specs_verif = bool(eq_in.especificaciones_verificadas)
            else:
                specs_verif = bool(cpu_final and ram_final and disco_final)

            if eq_in.primer_costo_usd is not None:
                primer_costo_eq = _d2(eq_in.primer_costo_usd)
                costo_compra = max(Decimal("0.00"), _d2(primer_costo_eq - flete_unitario))
                flete_eq = _d2(primer_costo_eq - costo_compra)
            else:
                costo_compra = _d2(eq_in.costo_compra_usd) if eq_in.costo_compra_usd is not None else costo_base_auto
                flete_eq = flete_unitario
                primer_costo_eq = _d2(costo_compra + flete_eq)

            precio_promo = _d2(eq_in.precio_promo_usd) if eq_in.precio_promo_usd is not None else Decimal("0.00")
            proc_txt = (eq_in.proceso_inicial or "").strip().upper()
            estado_resuelto = MAPA_PROCESO_A_ESTADO.get(proc_txt, eq_in.estado_inicial)
            estado_dest = (
                EstadoEquipo.LISTO.value
                if (
                    compra.llega_preparada
                    and estado_resuelto == EstadoEquipo.POR_PREPARAR.value
                    and not proc_txt
                    and not es_prov
                )
                else estado_resuelto
            )
            if es_prov and estado_dest == EstadoEquipo.LISTO.value:
                estado_dest = EstadoEquipo.POR_PREPARAR.value
            proceso_guardado = proc_txt or (
                "REVISION"
                if estado_dest == EstadoEquipo.EN_REVISION.value
                else "HOSPITAL"
                if estado_dest == EstadoEquipo.HOSPITAL.value
                else "CEMENTERIO"
                if estado_dest == EstadoEquipo.CEMENTERIO.value
                else "PREPARACION"
            )

            eq_precargado = mapa_en_transito_compra.get(sn)
            if eq_precargado is not None:
                if art is not None:
                    eq_precargado.articulo_id = art.id
                _marca_prev = (eq_precargado.marca or "").strip()
                _modelo_prev = (eq_precargado.modelo or "").strip()
                _modelo_prev_gen = _modelo_prev.lower() in {
                    "",
                    "equipo",
                    "laptop",
                    "pc",
                    "sin modelo",
                    "generico",
                    "genérico",
                    "n/a",
                    "por verificar",
                }
                if marca_final and (not _marca_prev or eq_in.confirmar_cambio_modelo):
                    eq_precargado.marca = marca_final
                if (eq_in.modelo.strip() or eq_in.descripcion.strip()) and (
                    _modelo_prev_gen or eq_in.confirmar_cambio_modelo
                ):
                    eq_precargado.modelo = modelo_final
                if cpu_final:
                    eq_precargado.procesador = cpu_final
                if ram_final:
                    eq_precargado.ram_detectada = ram_final
                if disco_final:
                    eq_precargado.disco_detectado = disco_final
                if config_final:
                    eq_precargado.configuracion = config_final
                if eq_in.categoria.strip():
                    eq_precargado.categoria = eq_in.categoria.strip()
                eq_precargado.ubicacion_id = sucursal.id
                eq_precargado.estado = estado_dest
                eq_precargado.proceso_inicial = proceso_guardado
                if eq_in.costo_compra_usd is not None or eq_in.primer_costo_usd is not None:
                    eq_precargado.costo_compra_usd = costo_compra
                    eq_precargado.costo_flete_usd = flete_eq
                    eq_precargado.primer_costo_usd = primer_costo_eq
                    eq_precargado.costo_final_usd = primer_costo_eq
                if eq_in.precio_promo_usd is not None:
                    eq_precargado.precio_promo_usd = precio_promo
                eq_precargado.recibido_por_id = usuario_actual.id
                eq_precargado.fecha_recepcion = hoy
                eq_precargado.condicion_llegada = eq_in.condicion_llegada
                eq_precargado.incluye_cargador = incluye_carg
                if eq_in.observaciones_llegada.strip():
                    eq_precargado.observaciones_llegada = eq_in.observaciones_llegada.strip()
                eq_precargado.especificaciones_verificadas = specs_verif
                nuevo_eq = eq_precargado
            else:
                nuevo_eq = Equipo(
                    serial=sn,
                    articulo_id=art.id if art else None,
                    compra_id=compra.id,
                    marca=marca_final,
                    modelo=modelo_final,
                    configuracion=config_final,
                    procesador=cpu_final,
                    ram_detectada=ram_final,
                    disco_detectado=disco_final,
                    categoria=eq_in.categoria.strip() or "Laptop",
                    ubicacion_id=sucursal.id,
                    estado=estado_dest,
                    proceso_inicial=proceso_guardado,
                    costo_compra_usd=costo_compra,
                    costo_flete_usd=flete_eq,
                    costo_taller_usd=Decimal("0.00"),
                    primer_costo_usd=primer_costo_eq,
                    comision_preparacion_usd=Decimal("0.00"),
                    costo_final_usd=primer_costo_eq,
                    precio_promo_usd=precio_promo,
                    recibido_por_id=usuario_actual.id,
                    fecha_recepcion=hoy,
                    condicion_llegada=eq_in.condicion_llegada,
                    incluye_cargador=incluye_carg,
                    serial_provisional=es_prov,
                    especificaciones_verificadas=specs_verif,
                    version_etiqueta=1,
                    observaciones_llegada=eq_in.observaciones_llegada.strip(),
                    nota=eq_in.observaciones_llegada.strip(),
                )
                bd.add(nuevo_eq)
            bd.flush()

            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=nuevo_eq.id,
                    articulo_id=nuevo_eq.articulo_id,
                    cantidad=1,
                    costo_unitario_usd=primer_costo_eq,
                    sucursal_id=sucursal.id,
                    documento_ref=compra.numero_compra,
                    usuario_id=usuario_actual.id,
                    motivo=f"Recepción {modo} compra {compra.numero_compra} → {proceso_guardado} ({eq_in.condicion_llegada})",
                )
            )
            equipos_creados.append(nuevo_eq)
            valor_total_equipos += primer_costo_eq

        componentes_recibidos = 0
        componentes_detalle: list[dict[str, Any]] = []
        for comp_in in datos.componentes:
            art: CatalogoArticulo | None = None
            if comp_in.articulo_id is not None:
                art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == comp_in.articulo_id).first()
                if art is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Artículo/componente ID {comp_in.articulo_id} no encontrado.",
                    )
            else:
                sku_raw = (comp_in.sku or "").strip()
                desc_comp = (comp_in.descripcion or "").strip()
                cat_comp = (comp_in.categoria or "REPUESTO").strip() or "REPUESTO"
                if sku_raw:
                    sku_norm = normalizar_sku(sku_raw)
                    art = (
                        bd.query(CatalogoArticulo)
                        .filter(func.upper(CatalogoArticulo.sku) == sku_norm.upper())
                        .first()
                    )
                    if art is None:
                        if not desc_comp:
                            raise HTTPException(
                                status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"SKU '{sku_norm}' no existe en el catálogo y falta la descripción para crearlo.",
                            )
                        tipo_val = (
                            TipoArticulo.ACCESORIO.value
                            if comp_in.tipo == "ACCESORIO" or cat_comp.upper() == "ACCESORIO"
                            else TipoArticulo.COMPONENTE.value
                        )
                        art = CatalogoArticulo(
                            sku=sku_norm,
                            descripcion=desc_comp,
                            tipo=tipo_val,
                            categoria=cat_comp,
                            activo=True,
                        )
                        bd.add(art)
                        bd.flush()
                        bd.add(
                            CatalogoPrecio(
                                articulo_id=art.id,
                                fecha_vigencia=hoy,
                                costo_referencia_usd=_d2(comp_in.costo_unitario_usd),
                                precio_promo_usd=_d2(comp_in.precio_promo_usd or comp_in.costo_unitario_usd),
                                creado_por_id=usuario_actual.id,
                            )
                        )
                else:
                    if not desc_comp:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Cada componente nuevo debe incluir articulo_id o una descripción para generar su SKU automáticamente.",
                        )
                    sku_auto = generar_sku_desde_descripcion(bd, desc_comp, categoria=cat_comp)
                    tipo_val = (
                        TipoArticulo.ACCESORIO.value
                        if comp_in.tipo == "ACCESORIO" or cat_comp.upper() == "ACCESORIO"
                        else TipoArticulo.COMPONENTE.value
                    )
                    art = CatalogoArticulo(
                        sku=sku_auto,
                        descripcion=desc_comp,
                        tipo=tipo_val,
                        categoria=cat_comp,
                        activo=True,
                    )
                    bd.add(art)
                    bd.flush()
                    bd.add(
                        CatalogoPrecio(
                            articulo_id=art.id,
                            fecha_vigencia=hoy,
                            costo_referencia_usd=_d2(comp_in.costo_unitario_usd),
                            precio_promo_usd=_d2(comp_in.precio_promo_usd or comp_in.costo_unitario_usd),
                            creado_por_id=usuario_actual.id,
                        )
                    )

            bd.add(
                CompraComponente(
                    compra_id=compra.id,
                    articulo_id=art.id,
                    cantidad=comp_in.cantidad,
                    cantidad_recibida=comp_in.cantidad,
                    costo_unitario_usd=_d2(comp_in.costo_unitario_usd),
                    costo_flete_unitario_usd=Decimal("0.00"),
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=None,
                    articulo_id=art.id,
                    cantidad=comp_in.cantidad,
                    sucursal_id=sucursal.id,
                    documento_ref=compra.numero_compra,
                    usuario_id=usuario_actual.id,
                    motivo=f"Recepción {modo} componente compra {compra.numero_compra}",
                )
            )
            componentes_recibidos += comp_in.cantidad
            valor_total_componentes += _d2(comp_in.costo_unitario_usd) * Decimal(comp_in.cantidad)
            componentes_detalle.append(
                {
                    "articulo_id": art.id,
                    "sku": art.sku,
                    "descripcion": art.descripcion,
                    "categoria": art.categoria,
                    "cantidad": comp_in.cantidad,
                }
            )

        # Actualizar estado de compra (RECIBIDA_PARCIAL vs RECIBIDA) contando SOLO los equipos realmente recibidos (no EN_TRANSITO)
        total_eq_compra = (
            bd.query(Equipo)
            .filter(
                Equipo.compra_id == compra.id,
                Equipo.estado != EstadoEquipo.EN_TRANSITO.value,
            )
            .count()
        )
        en_transito_restantes = (
            bd.query(Equipo)
            .filter(
                Equipo.compra_id == compra.id,
                Equipo.estado == EstadoEquipo.EN_TRANSITO.value,
            )
            .count()
        )
        esperada = int(getattr(compra, "cantidad_esperada", 0) or 0)
        estado_anterior = compra.estado
        if datos.cerrar_compra or (
            en_transito_restantes == 0 and esperada > 0 and total_eq_compra >= esperada
        ):
            compra.estado = EstadoCompra.RECIBIDA.value
        else:
            compra.estado = EstadoCompra.RECIBIDA_PARCIAL.value

        # Cuando se completa la recepción total de la compra (RECIBIDA),
        # prorratear el TOTAL acumulado de envíos/gastos logísticos entre TODOS los equipos de la compra.
        flete_unitario_final = flete_unitario
        if compra.estado == EstadoCompra.RECIBIDA.value and gastos_log > Decimal("0.00"):
            todos_eq_compra = bd.query(Equipo).filter(Equipo.compra_id == compra.id).all()
            if todos_eq_compra:
                flete_unitario_final = _d2(gastos_log / Decimal(len(todos_eq_compra)))
                for eq_c in todos_eq_compra:
                    if eq_c.estado == EstadoEquipo.VENDIDO.value:
                        continue
                    eq_c.costo_flete_usd = flete_unitario_final
                    eq_c.primer_costo_usd = _d2(Decimal(eq_c.costo_compra_usd or 0) + flete_unitario_final)
                    eq_c.costo_final_usd = _d2(
                        eq_c.primer_costo_usd
                        + Decimal(eq_c.costo_taller_usd or 0)
                        + Decimal(eq_c.comision_preparacion_usd or 0)
                    )

        # Marcar tracking asociado como RECIBIDO_ALMACEN si se seleccionó
        if datos.tracking_id is not None:
            trk = (
                bd.query(CompraTracking)
                .filter(CompraTracking.id == datos.tracking_id, CompraTracking.compra_id == compra.id)
                .first()
            )
            if trk is not None:
                trk.estado = "RECIBIDO_ALMACEN"

        # Asiento contable de reclasificación cuadrado (Debe == Haber)
        total_asiento = _d2(valor_total_equipos + valor_total_componentes)
        asiento_id: int | None = None
        if total_asiento > Decimal("0.00"):
            lineas: list[dict[str, Any]] = []
            if valor_total_equipos > Decimal("0.00"):
                lineas.append(
                    {
                        "codigo_cuenta": "1.1.04",
                        "debe_usd": _d2(valor_total_equipos),
                        "descripcion": f"Ingreso inventario equipos recepción {compra.numero_compra}",
                    }
                )
            if valor_total_componentes > Decimal("0.00"):
                lineas.append(
                    {
                        "codigo_cuenta": "1.1.05",
                        "debe_usd": _d2(valor_total_componentes),
                        "descripcion": f"Ingreso componentes recepción {compra.numero_compra}",
                    }
                )
            lineas.append(
                {
                    "codigo_cuenta": "1.1.04",
                    "haber_usd": total_asiento,
                    "descripcion": f"Reclasificación tránsito/recepción {compra.numero_compra}",
                }
            )
            asiento = registrar_asiento(
                bd,
                fecha=hoy,
                referencia=f"REC-{compra.numero_compra}",
                modulo_origen="RECEPCION_COMPRA",
                entidad_id=str(compra.id),
                descripcion=f"Recepción {modo} de compra {compra.numero_compra} ({len(equipos_creados)} equipos)",
                creado_por_id=usuario_actual.id,
                lineas=lineas,
            )
            asiento_id = asiento.id

        # Pago parcial de envío desde Banco / Caja (opcional, cuando envio_parcial_ingresado > 0 y se elige instrumento)
        pago_envio_id: int | None = None
        asiento_envio_id: int | None = None
        if envio_parcial_ingresado > Decimal("0.00") and datos.instrumento_envio_id is not None:
            from app.modelos import TasaDiaria
            from app.modelos_finanzas import (
                EstadoVerificacionPago,
                InstrumentoFinanciero,
                MonedaInstrumento,
                Pago,
                TipoDocumentoPago,
                TipoMovimientoPago,
            )

            inst_envio = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.id == datos.instrumento_envio_id)
                .first()
            )
            if inst_envio is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Instrumento financiero (Banco/Caja) para pago de envío no encontrado.",
                )

            tasa_bcv_val = Decimal("0")
            tasa_usdt_val = Decimal("0")
            tasa_hoy = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
            if tasa_hoy is not None:
                tasa_bcv_val = Decimal(tasa_hoy.tasa_bcv or 0)
                tasa_usdt_val = Decimal(tasa_hoy.tasa_usdt or 0)

            es_bs_envio = inst_envio.moneda == MonedaInstrumento.BS.value
            if datos.monto_envio_moneda_origen is not None and _d2(datos.monto_envio_moneda_origen) > Decimal("0"):
                monto_origen_envio = _d2(datos.monto_envio_moneda_origen)
            elif es_bs_envio and tasa_bcv_val > 0:
                monto_origen_envio = _d2(envio_parcial_ingresado * tasa_bcv_val)
            else:
                monto_origen_envio = envio_parcial_ingresado

            usd_real_envio = (
                _d2(monto_origen_envio / tasa_usdt_val)
                if es_bs_envio and tasa_usdt_val > 0
                else envio_parcial_ingresado
            )
            ref_envio_final = (datos.referencia_envio or "").strip() or f"ENV-{compra.numero_compra}"
            nota_extra = (datos.nota_envio or "").strip()
            nota_envio_final = (
                f"Pago envío parcial compra {compra.numero_compra} "
                f"({len(equipos_creados)} eq., {componentes_recibidos} comp.)"
                + (f" · {nota_extra}" if nota_extra else "")
            )
            pago_envio = Pago(
                venta_id=None,
                instrumento_id=inst_envio.id,
                fecha=hoy,
                tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                tipo_documento=TipoDocumentoPago.COMPRA.value,
                monto_moneda_origen=monto_origen_envio,
                moneda=inst_envio.moneda,
                tasa_bcv_dia=tasa_bcv_val,
                tasa_usdt_dia=tasa_usdt_val,
                usd_nominal=envio_parcial_ingresado,
                usd_real=usd_real_envio,
                cubre_promo_usd=Decimal("0.00"),
                referencia=ref_envio_final,
                estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                verificado_por_id=usuario_actual.id,
                nota=nota_envio_final,
            )
            bd.add(pago_envio)
            bd.flush()
            pago_envio_id = pago_envio.id

            asiento_envio = registrar_asiento(
                bd,
                fecha=hoy,
                referencia=ref_envio_final,
                modulo_origen="RECEPCION_COMPRA",
                entidad_id=f"ENV-{compra.id}-{pago_envio.id}",
                descripcion=nota_envio_final,
                creado_por_id=usuario_actual.id,
                lineas=[
                    {
                        "codigo_cuenta": "1.1.04",
                        "debe_usd": envio_parcial_ingresado,
                        "descripcion": f"Capitalización flete/envío parcial {compra.numero_compra}",
                    },
                    {
                        "codigo_cuenta": "1.1.01",
                        "haber_usd": envio_parcial_ingresado,
                        "descripcion": f"Egreso pago envío parcial ({inst_envio.nombre})",
                    },
                ],
            )
            asiento_envio_id = asiento_envio.id

        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="LOGISTICA_RECEPCION",
            accion="RECEPCION_COMPRA",
            entidad_id=compra.numero_compra,
            detalle_anterior={"estado_compra": estado_anterior},
            detalle_nuevo={
                "modo": modo,
                "estado_compra": compra.estado,
                "sucursal_destino": sucursal.nombre,
                "equipos_recibidos": len(equipos_creados),
                "componentes_recibidos": componentes_recibidos,
                "seriales": seriales_norm[:20],
                "envio_parcial_usd": float(envio_parcial_ingresado),
                "pago_envio_id": pago_envio_id,
                "asiento_id": asiento_id,
                "asiento_envio_id": asiento_envio_id,
            },
        )
        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Error al procesar la recepción: {exc}",
        ) from exc

    ver_costos = puede_ver_costos(usuario_actual.rol)
    respuesta: dict[str, Any] = {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "estado_compra": compra.estado,
        "sucursal_destino": sucursal.nombre,
        "equipos_recibidos": len(equipos_creados),
        "componentes_recibidos": componentes_recibidos,
        "componentes": componentes_detalle,
        "total_equipos_compra": total_eq_compra,
        "envio_parcial_registrado_usd": _r2(envio_parcial_ingresado),
        "gastos_envio_venezuela_acumulado_usd": _r2(getattr(compra, "gastos_envio_venezuela_usd", 0)),
        "flete_unitario_prorrateado_usd": _r2(flete_unitario_final),
        "pago_envio_id": pago_envio_id,
        "asiento_envio_id": asiento_envio_id,
        "asiento_id": asiento_id,
        "equipos": [
            {
                "id": e.id,
                "serial": e.serial,
                "marca": e.marca,
                "modelo": e.modelo,
                "procesador": e.procesador,
                "ram_detectada": e.ram_detectada,
                "disco_detectado": e.disco_detectado,
                "configuracion": e.configuracion,
                "estado": e.estado,
                "proceso_inicial": e.proceso_inicial,
                "condicion_llegada": e.condicion_llegada,
                "incluye_cargador": e.incluye_cargador,
                "observaciones_llegada": e.observaciones_llegada,
                "serial_provisional": bool(e.serial_provisional),
                "especificaciones_verificadas": bool(e.especificaciones_verificadas),
                "version_etiqueta": int(e.version_etiqueta or 1),
                **(
                    {
                        "costo_compra_usd": _r2(e.costo_compra_usd),
                        "costo_flete_usd": _r2(e.costo_flete_usd),
                        "primer_costo_usd": _r2(e.primer_costo_usd),
                        "costo_final_usd": _r2(e.costo_final_usd),
                        "costo_total_usd": _r2(e.costo_compra_usd + e.costo_flete_usd),
                    }
                    if ver_costos
                    else {}
                ),
            }
            for e in equipos_creados
        ],
    }
    return respuesta


@enrutador.post("/compras/{compra_id}/recibir", status_code=status.HTTP_201_CREATED)
def recibir_compra_uno_a_uno(
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Modo 1: Recepción uno a uno (escáner / manual) parcial o total de una compra."""
    return _ejecutar_recepcion_compra_atomica(
        bd,
        compra_id=compra_id,
        datos=datos,
        usuario_actual=usuario_actual,
        modo="UNO_A_UNO",
    )


def _leer_archivo_recepcion(contenido: bytes, nombre: str) -> list[dict[str, Any]]:
    ext = (nombre or "").lower()
    if ext.endswith(".csv"):
        texto = contenido.decode("utf-8-sig", errors="replace")
        delim = ";" if texto[:2048].count(";") > texto[:2048].count(",") else ","
        filas_raw = list(csv.reader(io.StringIO(texto), delimiter=delim))
        if not filas_raw:
            return []
        headers = [_norm_header(h) for h in filas_raw[0]]
        salida: list[dict[str, Any]] = []
        for row in filas_raw[1:]:
            if not any(str(c or "").strip() for c in row):
                continue
            salida.append({headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))})
        return salida

    wb = load_workbook(io.BytesIO(contenido), data_only=True)
    ws = wb.active
    todas = list(ws.iter_rows(values_only=True))
    if not todas:
        return []
    idx_h = 0
    for i, row in enumerate(todas[:8]):
        norm_row = [_norm_header(c) for c in row]
        if "serial" in norm_row or "sku_o_modelo" in norm_row or "modelo" in norm_row:
            idx_h = i
            break
    headers = [_norm_header(h) for h in todas[idx_h]]
    salida = []
    for row in todas[idx_h + 1 :]:
        if not any(c is not None and str(c).strip() for c in row):
            continue
        primera_celda = str(row[0] or "").strip().lower()
        segunda_celda = str(row[1] or "").strip().lower() if len(row) > 1 else ""
        if primera_celda.startswith("serial único") or segunda_celda.startswith("opcional:"):
            continue
        salida.append({headers[i]: (row[i] if i < len(row) else None) for i in range(len(headers))})
    return salida


@enrutador.post("/compras/{compra_id}/recibir/preview")
async def preview_recepcion_masiva_compra(
    compra_id: int,
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Modo 2 — Paso 1: Valida archivo .xlsx/.csv de recepción masiva contra inventario y catálogo."""
    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío.")

    try:
        filas_raw = _leer_archivo_recepcion(contenido, archivo.filename or "recepcion.xlsx")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo leer el archivo: {exc}",
        ) from exc

    if not filas_raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo no contiene filas de datos.",
        )

    articulos = bd.query(CatalogoArticulo).all()
    mapa_sku = {a.sku.strip().upper(): a for a in articulos}

    seriales_bd = {r[0].upper() for r in bd.query(Equipo.serial).all()}
    seriales_archivo: set[str] = set()
    skus_generados_archivo: set[str] = set()

    filas_validacion: list[dict[str, Any]] = []
    validas = 0
    con_errores = 0

    for idx, row in enumerate(filas_raw, start=1):
        errores: list[str] = []
        serial_crudo = str(row.get("serial") or "").strip()
        sku_col = str(row.get("sku") or row.get("codigo") or "").strip()
        desc_col = str(row.get("descripcion") or row.get("nombre") or "").strip()
        sku_o_modelo = str(row.get("sku_o_modelo") or row.get("modelo") or desc_col or sku_col or "").strip()
        categoria_col = str(row.get("categoria") or "").strip()
        ram = str(row.get("ram") or "").strip()
        almacenamiento = str(row.get("almacenamiento") or row.get("ssd") or "").strip()
        cond = str(row.get("condicion_llegada") or "BUENO").strip().upper() or "BUENO"
        incluye_cargador = _parse_bool(row.get("incluye_cargador"), True)
        obs = str(row.get("observaciones_llegada") or row.get("observaciones") or "").strip()
        estado_ini = str(row.get("estado_inicial") or "POR_PREPARAR").strip().upper() or "POR_PREPARAR"
        try:
            cantidad = int(float(row.get("cantidad") or 1))
        except (TypeError, ValueError):
            cantidad = 1

        if cond not in CONDICIONES_VALIDAS:
            errores.append(f"Condición inválida '{cond}' (usa EXCELENTE, BUENO, CON_DETALLES o CON_FALLA).")
            cond = "BUENO"
        if estado_ini not in ESTADOS_INICIALES_VALIDOS:
            errores.append(f"Estado inicial inválido '{estado_ini}' (usa POR_PREPARAR o HOSPITAL).")
            estado_ini = "POR_PREPARAR"

        clave_lookup = (sku_col or sku_o_modelo).upper()
        art_match = mapa_sku.get(clave_lookup) if clave_lookup else None
        sku_sugerido = art_match.sku if art_match else ""
        sku_auto = False

        if serial_crudo:
            sn = normalizar_serial(serial_crudo)
            if sn in seriales_bd:
                errores.append(f"Serial '{sn}' ya existe en inventario.")
            if sn in seriales_archivo:
                errores.append(f"Serial '{sn}' repetido en este archivo.")
            seriales_archivo.add(sn)
            if not sku_o_modelo:
                errores.append("Falta sku_o_modelo.")
            tipo_fila = "EQUIPO"
        else:
            sn = ""
            tipo_fila = "COMPONENTE"
            if art_match is None:
                desc_efectiva = desc_col or sku_o_modelo
                if sku_col:
                    sku_sugerido = normalizar_sku(sku_col)
                    if not desc_efectiva or desc_efectiva.upper() == sku_col.upper():
                        errores.append(
                            f"SKU '{sku_col}' no encontrado en el catálogo; agrega descripción para crearlo automáticamente."
                        )
                elif desc_efectiva:
                    sku_sugerido = generar_sku_desde_descripcion(
                        bd,
                        desc_efectiva,
                        categoria=categoria_col or "REPUESTO",
                        skus_reservados=skus_generados_archivo,
                    )
                    sku_auto = True
                    skus_generados_archivo.add(sku_sugerido.upper())
                else:
                    errores.append("Falta SKU o descripción para el componente/accesorio.")
            if cantidad <= 0:
                errores.append("La cantidad debe ser mayor a 0.")

        es_valida = len(errores) == 0
        if es_valida:
            validas += 1
        else:
            con_errores += 1

        filas_validacion.append(
            {
                "fila": idx,
                "tipo": tipo_fila,
                "valida": es_valida,
                "errores": errores,
                "serial": sn,
                "sku": sku_sugerido,
                "sku_generado_auto": sku_auto,
                "sku_o_modelo": sku_o_modelo,
                "descripcion": desc_col or sku_o_modelo,
                "categoria": categoria_col or ("Laptop" if tipo_fila == "EQUIPO" else "REPUESTO"),
                "articulo_id": art_match.id if art_match else None,
                "ram": ram,
                "almacenamiento": almacenamiento,
                "condicion_llegada": cond,
                "incluye_cargador": incluye_cargador,
                "observaciones_llegada": obs,
                "estado_inicial": estado_ini,
                "cantidad": cantidad,
            }
        )

    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "total_filas": len(filas_validacion),
        "validas": validas,
        "con_errores": con_errores,
        "filas": filas_validacion,
    }


@enrutador.post("/compras/{compra_id}/recibir/confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_recepcion_masiva_compra(
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Modo 2 — Paso 2: Confirmación atómica de recepción masiva (rollback completo si falla cualquier fila)."""
    return _ejecutar_recepcion_compra_atomica(
        bd,
        compra_id=compra_id,
        datos=datos,
        usuario_actual=usuario_actual,
        modo="MASIVA_XLSX",
    )


class PagoEnvioParcialEntrada(ModeloEntradaLimpio):
    monto_usd: Decimal = Field(gt=0)
    instrumento_id: int | None = None
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=300)
    monto_moneda_origen: Decimal | None = Field(default=None, ge=0)


@enrutador.post(
    "/compras/{compra_id}/pago-envio-parcial",
    status_code=status.HTTP_201_CREATED,
)
def registrar_pago_envio_parcial_compra(
    compra_id: int,
    datos: PagoEnvioParcialEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Registra un pago parcial de envío para una compra de forma independiente:
    1) Suma el monto a `compra.gastos_envio_venezuela_usd`.
    2) Recalcula y suma el flete prorrateado al costo (`costo_flete_usd`, `primer_costo_usd`,
       `costo_final_usd`) de los equipos de la compra.
    3) Si se indica `instrumento_id` (Caja o Banco), registra el EGRESO en `pagos` y el asiento
       contable cuadrado (Debe 1.1.04 Inventario / Haber 1.1.01 Caja y Bancos).
    """
    from app.modelos import TasaDiaria
    from app.modelos_finanzas import (
        EstadoVerificacionPago,
        InstrumentoFinanciero,
        MonedaInstrumento,
        Pago,
        TipoDocumentoPago,
        TipoMovimientoPago,
    )

    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Compra no encontrada.",
        )

    hoy = obtener_fecha_hoy()
    monto_envio = _d2(datos.monto_usd)
    envio_anterior = _d2(Decimal(getattr(compra, "gastos_envio_venezuela_usd", 0) or 0))
    compra.gastos_envio_venezuela_usd = _d2(envio_anterior + monto_envio)

    gastos_log = _d2(
        Decimal(getattr(compra, "taxes_usd", 0) or 0)
        + Decimal(getattr(compra, "envio_miami_usd", 0) or 0)
        + Decimal(getattr(compra, "gastos_envio_venezuela_usd", 0) or 0)
        + Decimal(compra.envio_usd or 0)
        + Decimal(getattr(compra, "aduana_usd", 0) or 0)
        + Decimal(compra.otros_gastos_usd or 0)
    )
    todos_eq = bd.query(Equipo).filter(Equipo.compra_id == compra.id).all()
    total_base = max(
        int(getattr(compra, "cantidad_esperada", 0) or 0),
        len(todos_eq),
        1,
    )
    flete_unitario = _d2(gastos_log / Decimal(total_base))

    equipos_actualizados = 0
    for eq_c in todos_eq:
        if eq_c.estado == EstadoEquipo.VENDIDO.value:
            continue
        eq_c.costo_flete_usd = flete_unitario
        eq_c.primer_costo_usd = _d2(Decimal(eq_c.costo_compra_usd or 0) + flete_unitario)
        eq_c.costo_final_usd = _d2(
            eq_c.primer_costo_usd
            + Decimal(eq_c.costo_taller_usd or 0)
            + Decimal(eq_c.comision_preparacion_usd or 0)
        )
        equipos_actualizados += 1

    pago_envio_id: int | None = None
    asiento_envio_id: int | None = None
    instrumento_nombre: str | None = None

    if datos.instrumento_id is not None:
        inst = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id == datos.instrumento_id)
            .first()
        )
        if inst is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Caja o Banco seleccionado no encontrado.",
            )
        instrumento_nombre = inst.nombre
        tasa_bcv_val = Decimal("0")
        tasa_usdt_val = Decimal("0")
        tasa_hoy = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
        if tasa_hoy is not None:
            tasa_bcv_val = Decimal(tasa_hoy.tasa_bcv or 0)
            tasa_usdt_val = Decimal(tasa_hoy.tasa_usdt or 0)

        es_bs = inst.moneda == MonedaInstrumento.BS.value
        if datos.monto_moneda_origen is not None and _d2(datos.monto_moneda_origen) > Decimal("0"):
            monto_origen = _d2(datos.monto_moneda_origen)
        elif es_bs and tasa_bcv_val > 0:
            monto_origen = _d2(monto_envio * tasa_bcv_val)
        else:
            monto_origen = monto_envio

        usd_real = _d2(monto_origen / tasa_usdt_val) if es_bs and tasa_usdt_val > 0 else monto_envio
        ref_final = (datos.referencia or "").strip() or f"ENV-{compra.numero_compra}"
        nota_extra = (datos.nota or "").strip()
        nota_final = (
            f"Pago envío parcial compra {compra.numero_compra}"
            + (f" · {nota_extra}" if nota_extra else "")
        )
        pago_envio = Pago(
            venta_id=None,
            instrumento_id=inst.id,
            fecha=hoy,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.COMPRA.value,
            monto_moneda_origen=monto_origen,
            moneda=inst.moneda,
            tasa_bcv_dia=tasa_bcv_val,
            tasa_usdt_dia=tasa_usdt_val,
            usd_nominal=monto_envio,
            usd_real=usd_real,
            cubre_promo_usd=Decimal("0.00"),
            referencia=ref_final,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            nota=nota_final,
        )
        bd.add(pago_envio)
        bd.flush()
        pago_envio_id = pago_envio.id

        asiento_envio = registrar_asiento(
            bd,
            fecha=hoy,
            referencia=ref_final,
            modulo_origen="RECEPCION_COMPRA",
            entidad_id=f"ENV-{compra.id}-{pago_envio.id}",
            descripcion=nota_final,
            creado_por_id=usuario_actual.id,
            lineas=[
                {
                    "codigo_cuenta": "1.1.04",
                    "debe_usd": monto_envio,
                    "descripcion": f"Capitalización flete/envío parcial {compra.numero_compra}",
                },
                {
                    "codigo_cuenta": "1.1.01",
                    "haber_usd": monto_envio,
                    "descripcion": f"Egreso pago envío parcial ({inst.nombre})",
                },
            ],
        )
        asiento_envio_id = asiento_envio.id

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="LOGISTICA_RECEPCION",
        accion="PAGO_ENVIO_PARCIAL_COMPRA",
        entidad_id=compra.numero_compra,
        detalle_anterior={"gastos_envio_venezuela_usd": float(envio_anterior)},
        detalle_nuevo={
            "monto_envio_usd": float(monto_envio),
            "gastos_envio_venezuela_acumulado_usd": float(compra.gastos_envio_venezuela_usd),
            "flete_unitario_prorrateado_usd": float(flete_unitario),
            "equipos_actualizados": equipos_actualizados,
            "instrumento": instrumento_nombre,
            "pago_envio_id": pago_envio_id,
            "asiento_envio_id": asiento_envio_id,
        },
    )
    bd.commit()
    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "monto_envio_registrado_usd": _r2(monto_envio),
        "gastos_envio_venezuela_acumulado_usd": _r2(compra.gastos_envio_venezuela_usd),
        "flete_unitario_prorrateado_usd": _r2(flete_unitario),
        "equipos_actualizados": equipos_actualizados,
        "instrumento": instrumento_nombre,
        "pago_envio_id": pago_envio_id,
        "asiento_envio_id": asiento_envio_id,
    }
