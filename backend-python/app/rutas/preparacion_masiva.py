from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.empresa import RAZON_SOCIAL, RIF
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, Usuario
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    RequisicionRepuesto,
    TipoMovimientoInventario,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import puede_ver_costos, requerir_roles
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.contabilidad_service import registrar_asiento

ZONA_CARACAS = ZoneInfo("America/Caracas")

enrutador = APIRouter(tags=["Preparación Masiva y Requisiciones de Repuestos"])

ROLES_PREPARACION_MASIVA = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
)

ROLES_VER_REQUISICIONES = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.ENCARGADO,
)

ROLES_GESTIONAR_REQUISICIONES = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
)

COLUMNAS_28: list[str] = [
    # 1. Diagnóstico Hardware (13)
    "Fecha",
    "Tecnico",
    "Marca",
    "Modelo",
    "Serial",
    "Windows",
    "Licencia_BIOS",
    "Procesador",
    "GPU_Video",
    "RAM_Detectada_Placa",
    "Disco_Detectado_Placa",
    "Bateria_Salud_Real",
    "MAC_Address",
    # 2. Componentes/Repuestos Instalados (12 en pares — orden original intacto)
    "RAM_Agregada",
    "RAM_Almacen",
    "Disco_Agregado",
    "Disco_Almacen",
    "Bateria_Agregada",
    "Bateria_Almacen",
    "Pantalla_Agregada",
    "Pantalla_Almacen",
    "Teclado_Agregado",
    "Teclado_Almacen",
    "Otros_Agregado",
    "Otros_Almacen",
    # 3. Incidencia y Requisición de Compras (3)
    "Repuesto_Faltante",
    "Prioridad",
    "Observaciones_Tecnico",
    # 4. Cantidades de Componentes y Reparaciones Especiales (opcionales, al final)
    "RAM_Cantidad",
    "Disco_Cantidad",
    "Bateria_Cantidad",
    "Pantalla_Cantidad",
    "Teclado_Cantidad",
    "Otros_Cantidad",
    "Reparacion_Especial",
    "Pago_Reparacion_Especial_USD",
]

PARES_COMPONENTES: list[tuple[str, str, str, str]] = [
    ("RAM", "ram_agregada", "ram_almacen", "ram_cantidad"),
    ("Disco", "disco_agregado", "disco_almacen", "disco_cantidad"),
    ("Batería", "bateria_agregada", "bateria_almacen", "bateria_cantidad"),
    ("Pantalla", "pantalla_agregada", "pantalla_almacen", "pantalla_cantidad"),
    ("Teclado", "teclado_agregado", "teclado_almacen", "teclado_cantidad"),
    ("Otros", "otros_agregado", "otros_almacen", "otros_cantidad"),
]

VALORES_VACIOS = frozenset({"", "0", "NO", "N/A", "NA", "NONE", "NULL", "NINGUNO", "NINGUNA", "-"})
PRIORIDADES_VALIDAS = frozenset({"ALTA", "MEDIA", "BAJA"})
ESTADOS_REQUISICION_VALIDOS = frozenset({"PENDIENTE", "EN_COMPRA", "RECIBIDO", "INSTALADO", "CANCELADO"})

PATRONES_USB_DIAGNOSTICO = (
    "generic flash disk",
    "usb device",
    "flash disk",
    "usb flash",
    "mass storage",
    "sandisk cruzer",
    "kingston datatraveler",
    "removable",
)


def _d2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int) -> float:
    return float(_d2(val))


def limpiar_mojibake(texto: Any) -> str:
    """Corrige secuencias UTF-8 mal decodificadas como Latin-1/CP1252 (ej. 'MÃ³dulo(s)' -> 'Módulo(s)')."""
    s = str(texto if texto is not None else "").strip()
    if not s:
        return ""
    if any(m in s for m in ("Ã", "Â", "â€")):
        try:
            reparado = s.encode("latin-1").decode("utf-8")
            if reparado:
                s = reparado
        except (UnicodeEncodeError, UnicodeDecodeError):
            reemplazos = {
                "Ã¡": "á",
                "Ã©": "é",
                "Ã­": "í",
                "Ã³": "ó",
                "Ãº": "ú",
                "Ã±": "ñ",
                "Ã": "Á",
                "Ã‰": "É",
                "Ã": "Í",
                "Ã“": "Ó",
                "Ãš": "Ú",
                "Ã‘": "Ñ",
                "Â°": "°",
                "Â·": "·",
            }
            for malo, bueno in reemplazos.items():
                s = s.replace(malo, bueno)
    return re.sub(r"\s+", " ", s).strip()


def filtrar_usb_disco(texto: Any) -> str:
    """Filtra memorias USB de diagnóstico en Disco_Detectado_Placa conservando solo el disco real."""
    limpio = limpiar_mojibake(texto)
    if not limpio:
        return ""
    partes = [p.strip() for p in re.split(r"\s*\|\s*", limpio) if p.strip()]
    reales: list[str] = []
    for parte in partes:
        low = parte.lower()
        if any(pat in low for pat in PATRONES_USB_DIAGNOSTICO):
            continue
        reales.append(parte)
    return " | ".join(reales)


def _norm_header(texto: Any) -> str:
    s = limpiar_mojibake(texto).lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _parse_fecha(valor: Any, default: date) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = limpiar_mojibake(valor)
    if not txt:
        return default
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return default


def _leer_archivo_28_cols(contenido: bytes, nombre: str) -> list[dict[str, str]]:
    ext = (nombre or "").lower()
    if ext.endswith(".xlsx") or ext.endswith(".xlsm"):
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
        ws = wb.active
        todas = list(ws.iter_rows(values_only=True))
        if not todas:
            return []
        idx_h = 0
        for i, row in enumerate(todas[:8]):
            norm_row = [_norm_header(c) for c in row]
            if "serial" in norm_row:
                idx_h = i
                break
        headers = [_norm_header(h) for h in todas[idx_h]]
        salida: list[dict[str, str]] = []
        for row in todas[idx_h + 1 :]:
            if not any(c is not None and str(c).strip() for c in row):
                continue
            salida.append(
                {
                    headers[i]: limpiar_mojibake(row[i] if i < len(row) else "")
                    for i in range(len(headers))
                    if headers[i]
                }
            )
        return salida

    # CSV: decodificación UTF-8 con/sin BOM y detección automática de delimitador ; o ,
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("latin-1", errors="replace")

    muestra = texto[:4096]
    primera_linea = muestra.splitlines()[0] if muestra.splitlines() else muestra
    delim = ";" if primera_linea.count(";") >= primera_linea.count(",") and ";" in primera_linea else ","

    lector = list(csv.reader(io.StringIO(texto), delimiter=delim))
    if not lector:
        return []
    idx_h = 0
    for i, row in enumerate(lector[:6]):
        if "serial" in [_norm_header(c) for c in row]:
            idx_h = i
            break
    headers = [_norm_header(h) for h in lector[idx_h]]
    salida = []
    for row in lector[idx_h + 1 :]:
        if not any(str(c or "").strip() for c in row):
            continue
        salida.append(
            {
                headers[i]: limpiar_mojibake(row[i] if i < len(row) else "")
                for i in range(len(headers))
                if headers[i]
            }
        )
    return salida


def _resolver_sucursal_almacen(sucursales: list[Sucursal], nombre_raw: str, default_suc: Sucursal | None) -> Sucursal | None:
    txt = limpiar_mojibake(nombre_raw).lower()
    if not txt:
        return default_suc
    for s in sucursales:
        if s.nombre.strip().lower() == txt:
            return s
    for s in sucursales:
        sn = s.nombre.strip().lower()
        if txt in sn or sn in txt:
            return s
    if any(k in txt for k in ("bodega", "deposito", "depósito", "taller", "support", "almacen", "almacén")):
        for s in sucursales:
            sn = s.nombre.strip().lower()
            if any(k in sn for k in ("deposito", "depósito", "bodega", "support", "taller")):
                return s
    return default_suc


def _resolver_articulo_componente(articulos: list[CatalogoArticulo], texto_raw: str) -> CatalogoArticulo | None:
    txt = limpiar_mojibake(texto_raw)
    if not txt or txt.upper() in VALORES_VACIOS:
        return None
    up = txt.upper()
    # 1. Coincidencia exacta por SKU
    for a in articulos:
        if a.sku.strip().upper() == up:
            return a
    # 2. Coincidencia exacta por descripción
    for a in articulos:
        if a.descripcion.strip().upper() == up:
            return a
    # 3. Coincidencia parcial por SKU o descripción
    for a in articulos:
        if up in a.sku.strip().upper() or up in a.descripcion.strip().upper() or a.sku.strip().upper() in up:
            return a
    # 4. Coincidencia por tokens significativos
    tokens = [t for t in re.split(r"[^A-Z0-9]+", up) if len(t) >= 2]
    if tokens:
        mejor: tuple[int, CatalogoArticulo] | None = None
        for a in articulos:
            haystack = f"{a.sku} {a.descripcion}".upper()
            hits = sum(1 for t in tokens if t in haystack)
            if hits >= max(2, len(tokens) - 1):
                if mejor is None or hits > mejor[0]:
                    mejor = (hits, a)
        if mejor is not None:
            return mejor[1]
    return None


def _stock_componente_sucursal(bd: Session, articulo_id: int, sucursal_id: int) -> int:
    total = (
        bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(
            MovimientoInventario.articulo_id == articulo_id,
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.sucursal_id == sucursal_id,
        )
        .scalar()
    )
    return int(total or 0)


def _costo_unitario_componente(bd: Session, articulo_id: int) -> Decimal:
    mov = (
        bd.query(MovimientoInventario)
        .filter(
            MovimientoInventario.articulo_id == articulo_id,
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.cantidad > 0,
            MovimientoInventario.costo_unitario_usd > 0,
        )
        .order_by(MovimientoInventario.id.desc())
        .first()
    )
    if mov is not None and Decimal(mov.costo_unitario_usd or 0) > 0:
        return _d2(mov.costo_unitario_usd)
    precio = (
        bd.query(CatalogoPrecio)
        .filter(CatalogoPrecio.articulo_id == articulo_id)
        .order_by(CatalogoPrecio.fecha_vigencia.desc(), CatalogoPrecio.id.desc())
        .first()
    )
    if precio is not None and precio.costo_referencia_usd is not None:
        return _d2(precio.costo_referencia_usd)
    return Decimal("0.00")


def _siguiente_codigo_requisicion(bd: Session) -> str:
    ultimo = (
        bd.query(RequisicionRepuesto.codigo)
        .order_by(RequisicionRepuesto.id.desc())
        .first()
    )
    num = 1
    if ultimo and ultimo[0]:
        m = re.search(r"(\d+)$", str(ultimo[0]))
        if m:
            num = int(m.group(1)) + 1
    return f"REQ-{num:04d}"


def _evaluar_filas_masivas(
    bd: Session,
    filas_raw: list[dict[str, str]],
    ver_costos: bool,
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    sucursales = bd.query(Sucursal).all()
    default_almacen = _resolver_sucursal_almacen(sucursales, "deposito", sucursales[0] if sucursales else None)
    articulos = bd.query(CatalogoArticulo).filter(CatalogoArticulo.activo.is_(True)).all()

    equipos_todos = bd.query(Equipo).all()
    mapa_equipos = {e.serial.strip().upper(): e for e in equipos_todos}

    stock_simulado: dict[tuple[int, int], int] = {}
    filas_out: list[dict[str, Any]] = []
    validas = 0
    con_errores = 0
    total_listos = 0
    total_incidencias = 0
    total_requisiciones = 0
    total_componentes_desc = 0

    for idx, raw in enumerate(filas_raw, start=1):
        errores: list[str] = []
        advertencias: list[str] = []

        serial_raw = raw.get("serial") or ""
        sn = normalizar_serial(serial_raw) if serial_raw else ""
        equipo = mapa_equipos.get(sn) if sn else None
        if not sn:
            errores.append("Serial obligatorio.")
        elif equipo is None:
            errores.append(f"Serial '{sn}' no existe en el inventario.")

        fecha_rev = _parse_fecha(raw.get("fecha"), hoy)
        tecnico_nom = limpiar_mojibake(raw.get("tecnico") or "")
        marca = limpiar_mojibake(raw.get("marca") or "")
        modelo = limpiar_mojibake(raw.get("modelo") or "")
        windows_os = limpiar_mojibake(raw.get("windows") or "")
        licencia_bios = limpiar_mojibake(raw.get("licencia_bios") or "")
        procesador = limpiar_mojibake(raw.get("procesador") or "")
        gpu_video = limpiar_mojibake(raw.get("gpu_video") or "")
        ram_detectada = limpiar_mojibake(raw.get("ram_detectada_placa") or "")
        disco_detectado = filtrar_usb_disco(raw.get("disco_detectado_placa") or "")
        bateria_salud = limpiar_mojibake(raw.get("bateria_salud_real") or "")
        mac_address = limpiar_mojibake(raw.get("mac_address") or "")
        obs_tecnico = limpiar_mojibake(raw.get("observaciones_tecnico") or "")

        # Componentes instalados (pares *_Agregado / *_Cantidad / *_Almacen)
        # Soporta columna *_Cantidad explícita, multiplicadores ("2x RAM-DDR3-4GB", "RAM-DDR3-4GB x2")
        # y múltiples ítems separados por "+" o "," (ej. "RAM-DDR3-4GB + RAM-DDR3-4GB")
        componentes_descontar: list[dict[str, Any]] = []
        for etiqueta, col_comp, col_alm, col_cant in PARES_COMPONENTES:
            val_comp = limpiar_mojibake(raw.get(col_comp) or "")
            if not val_comp or val_comp.upper() in VALORES_VACIOS:
                continue

            # Cantidad explícita desde columna *_Cantidad (si se especificó)
            cant_col = 0
            raw_cant = limpiar_mojibake(raw.get(col_cant) or "")
            if raw_cant and raw_cant.upper() not in VALORES_VACIOS:
                try:
                    cant_col = int(Decimal(raw_cant.replace(",", ".")))
                    if cant_col < 1 or cant_col > 20:
                        errores.append(f"Cantidad inválida '{raw_cant}' para {etiqueta} (debe ser entre 1 y 20).")
                        continue
                except Exception:
                    errores.append(f"Cantidad inválida '{raw_cant}' para {etiqueta}.")
                    continue

            val_alm = limpiar_mojibake(raw.get(col_alm) or "")
            suc_alm = _resolver_sucursal_almacen(sucursales, val_alm, default_almacen)
            if suc_alm is None:
                errores.append(f"Almacén '{val_alm}' no reconocido para {etiqueta}.")
                continue

            sub_items = [s.strip() for s in re.split(r"[+,]", val_comp) if s.strip() and s.strip().upper() not in VALORES_VACIOS]
            for sub in sub_items:
                cant_comp = cant_col if cant_col > 0 else 1
                sub_limpio = sub.strip()
                art = None

                # Parsear multiplicador PRIMERO (antes de búsqueda parcial) para que "2x RAM-DDR3-4GB" tome cantidad=2
                m_pref = re.match(r"^\s*(\d+)\s*(?:[xX×]\s*|\s+)(.+)$", sub_limpio)
                m_suf = re.match(r"^(.+?)\s*(?:\(\s*[xX×]?\s*(\d+)\s*\)|[xX×]\s*(\d+))\s*$", sub_limpio)
                if m_pref:
                    c_tmp = int(m_pref.group(1))
                    if 1 <= c_tmp <= 20:
                        art_tmp = _resolver_articulo_componente(articulos, m_pref.group(2).strip())
                        if art_tmp is not None:
                            art = art_tmp
                            if cant_col == 0:
                                cant_comp = c_tmp
                if art is None and m_suf:
                    c_tmp = int(m_suf.group(2) or m_suf.group(3))
                    if 1 <= c_tmp <= 20:
                        art_tmp = _resolver_articulo_componente(articulos, m_suf.group(1).strip())
                        if art_tmp is not None:
                            art = art_tmp
                            if cant_col == 0:
                                cant_comp = c_tmp
                if art is None:
                    art = _resolver_articulo_componente(articulos, sub_limpio)

                if art is None:
                    errores.append(f"{etiqueta} '{sub}' no encontrado en el catálogo de componentes.")
                    continue

                clave_st = (art.id, suc_alm.id)
                if clave_st not in stock_simulado:
                    stock_simulado[clave_st] = _stock_componente_sucursal(bd, art.id, suc_alm.id)
                disponible = stock_simulado[clave_st]
                if disponible < cant_comp:
                    errores.append(
                        f"Stock insuficiente de '{art.sku}' en '{suc_alm.nombre}' (disponible: {disponible}, requerido: {cant_comp})."
                    )
                    continue
                stock_simulado[clave_st] = disponible - cant_comp
                costo_u = _costo_unitario_componente(bd, art.id)
                comp_info: dict[str, Any] = {
                    "tipo_slot": etiqueta,
                    "articulo_id": art.id,
                    "sku": art.sku,
                    "descripcion": art.descripcion,
                    "sucursal_id": suc_alm.id,
                    "almacen": suc_alm.nombre,
                    "cantidad": cant_comp,
                    "stock_disponible": disponible,
                }
                if ver_costos:
                    comp_info["costo_unitario_usd"] = _r2(costo_u)
                componentes_descontar.append(comp_info)

        # Repuestos faltantes -> Requisiciones de Compras casadas por Serial
        rep_raw = limpiar_mojibake(raw.get("repuesto_faltante") or "")
        repuestos_lista: list[str] = []
        if rep_raw and rep_raw.upper() not in VALORES_VACIOS:
            repuestos_lista = [p.strip() for p in rep_raw.split(",") if p.strip() and p.strip().upper() not in VALORES_VACIOS]

        prioridad_raw = limpiar_mojibake(raw.get("prioridad") or "").upper()
        if repuestos_lista:
            if not prioridad_raw:
                prioridad = "MEDIA"
            elif prioridad_raw in PRIORIDADES_VALIDAS:
                prioridad = prioridad_raw
            else:
                advertencias.append(f"Prioridad '{prioridad_raw}' no reconocida; se aplicará MEDIA.")
                prioridad = "MEDIA"
            estado_resultante = EstadoEquipo.POR_INCIDENCIA.value
        else:
            prioridad = prioridad_raw if prioridad_raw in PRIORIDADES_VALIDAS else "MEDIA"
            estado_resultante = EstadoEquipo.LISTO.value

        es_valida = len(errores) == 0
        if es_valida:
            validas += 1
            if estado_resultante == EstadoEquipo.LISTO.value:
                total_listos += 1
            else:
                total_incidencias += 1
            total_requisiciones += len(repuestos_lista)
            total_componentes_desc += len(componentes_descontar)
        else:
            con_errores += 1

        rep_esp_txt = limpiar_mojibake(raw.get("reparacion_especial") or "")
        if rep_esp_txt.upper() in VALORES_VACIOS:
            rep_esp_txt = ""
        pago_esp_raw = limpiar_mojibake(raw.get("pago_reparacion_especial_usd") or "").replace("$", "").replace(",", ".")
        pago_esp_usd = Decimal("0.00")
        if pago_esp_raw and pago_esp_raw.upper() not in VALORES_VACIOS:
            try:
                pago_esp_usd = _d2(Decimal(pago_esp_raw))
                if pago_esp_usd < Decimal("0.00"):
                    errores.append("Pago_Reparacion_Especial_USD no puede ser negativo.")
            except Exception:
                errores.append(f"Pago_Reparacion_Especial_USD inválido: '{pago_esp_raw}'.")

        marca_modelo = f"{marca} {modelo}".strip() or (equipo.modelo if equipo else "")
        filas_out.append(
            {
                "fila": idx,
                "valida": es_valida,
                "errores": errores,
                "advertencias": advertencias,
                "serial": sn,
                "equipo_id": equipo.id if equipo else None,
                "existe_en_inventario": equipo is not None,
                "estado_actual": equipo.estado if equipo else None,
                "estado_resultante": estado_resultante,
                "fecha": fecha_rev.isoformat(),
                "tecnico": tecnico_nom,
                "marca": marca,
                "modelo": modelo,
                "marca_modelo": marca_modelo,
                "windows_os": windows_os,
                "licencia_bios": licencia_bios,
                "procesador": procesador,
                "gpu_video": gpu_video,
                "ram_detectada": ram_detectada,
                "disco_detectado": disco_detectado,
                "bateria_salud_real": bateria_salud,
                "mac_address": mac_address,
                "observaciones_tecnico": obs_tecnico,
                "reparacion_especial": rep_esp_txt,
                "pago_reparacion_especial_usd": float(pago_esp_usd),
                "componentes_descontar": componentes_descontar,
                "requisiciones_crear": [
                    {
                        "repuesto_solicitado": r,
                        "prioridad": prioridad,
                        "observaciones_tecnico": obs_tecnico,
                    }
                    for r in repuestos_lista
                ],
                "prioridad": prioridad,
            }
        )

    return {
        "total_filas": len(filas_out),
        "validas": validas,
        "con_errores": con_errores,
        "resumen": {
            "pasaran_a_listo": total_listos,
            "pasaran_a_por_incidencia": total_incidencias,
            "requisiciones_a_crear": total_requisiciones,
            "componentes_a_descontar": total_componentes_desc,
        },
        "filas": filas_out,
    }


@enrutador.get("/api/preparacion/carga-masiva/plantilla")
def descargar_plantilla_preparacion_28(
    formato: Literal["xlsx", "csv"] = Query(default="xlsx"),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
) -> StreamingResponse:
    """Descarga la plantilla oficial de 28 columnas (CSV o XLSX) para Carga Masiva de Preparación."""
    hoy_str = obtener_fecha_hoy().isoformat()
    ejemplos = [
        [
            hoy_str,
            "Carlos Técnico",
            "Lenovo",
            "ThinkPad T14 Gen 2",
            "SN-EJEMPLO-001",
            "Windows 11 Pro",
            "OEM Digital BIOS",
            "Intel Core i5-1145G7",
            "Intel Iris Xe",
            "16 GB (2 Módulos)",
            "NVMe 512GB Samsung",
            "89% (44.5 Wh / 50 Wh)",
            "A4:5E:60:11:22:33",
            "RAM-DDR3-4GB",
            "Depósito / Tekio Support",
            "SSD-NVME-512",
            "Depósito / Tekio Support",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "Equipo verificado, pruebas de estrés OK.",
            "2",
            "1",
            "",
            "",
            "",
            "",
            "Reconstrucción de bisagra",
            "5.00",
        ],
        [
            hoy_str,
            "Carlos Técnico",
            "Dell",
            "Latitude 3190",
            "SN-EJEMPLO-002",
            "Windows 11 Pro",
            "OEM Digital BIOS",
            "Intel Pentium N5030",
            "Intel UHD 605",
            "8 GB (1 Módulo)",
            "NVMe 256GB WD",
            "32% (Desgaste severo)",
            "B8:27:EB:44:55:66",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "Batería Dell 3190, Teclado Español",
            "ALTA",
            "Batería inflada y teclas Q/W no responden.",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
    ]

    if formato == "csv":
        buf_txt = io.StringIO()
        writer = csv.writer(buf_txt, delimiter=";")
        writer.writerow(COLUMNAS_28)
        for ej in ejemplos:
            writer.writerow(ej)
        data_bytes = ("\ufeff" + buf_txt.getvalue()).encode("utf-8")
        return StreamingResponse(
            io.BytesIO(data_bytes),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="tekio_plantilla_preparacion_28cols.csv"'
            },
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Preparacion_28_Columnas"
    fill_banner = PatternFill(start_color="E85A28", end_color="E85A28", fill_type="solid")
    fill_hdr = PatternFill(start_color="F6F6F6", end_color="F6F6F6", fill_type="solid")
    font_banner = Font(bold=True, color="FFFFFF", size=11)
    font_hdr = Font(bold=True, color="191818", size=10)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(COLUMNAS_28))
    ws["A1"] = f"{RAZON_SOCIAL} (RIF {RIF}) — Plantilla Oficial de Revisión y Preparación de Equipos (28 Columnas)"
    ws["A1"].fill = fill_banner
    ws["A1"].font = font_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    ws.append(COLUMNAS_28)
    for col_idx in range(1, len(COLUMNAS_28) + 1):
        c = ws.cell(row=2, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = 22
    ws.row_dimensions[2].height = 20

    for ej in ejemplos:
        ws.append(ej)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="tekio_plantilla_preparacion_28cols.xlsx"'
        },
    )


@enrutador.post("/api/preparacion/carga-masiva/preview")
async def preview_carga_masiva_preparacion(
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Valida archivo CSV/XLSX de 28 columnas y devuelve vista previa sin modificar BD."""
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío.")
    try:
        filas_raw = _leer_archivo_28_cols(contenido, archivo.filename or "preparacion.csv")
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
    return _evaluar_filas_masivas(bd, filas_raw, ver_costos=puede_ver_costos(usuario_actual.rol))


@enrutador.post("/api/preparacion/carga-masiva/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_carga_masiva_preparacion(
    archivo: UploadFile = File(...),
    reparaciones_especiales_json: str | None = Form(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Ejecuta la carga masiva de preparación en una sola transacción atómica."""
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío.")
    overrides_esp: dict[str, dict[str, Any]] = {}
    if reparaciones_especiales_json:
        try:
            raw_ov = json.loads(reparaciones_especiales_json)
            if isinstance(raw_ov, dict):
                overrides_esp = {str(k).strip().upper(): v for k, v in raw_ov.items() if isinstance(v, dict)}
        except Exception:
            overrides_esp = {}
    try:
        filas_raw = _leer_archivo_28_cols(contenido, archivo.filename or "preparacion.csv")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo leer el archivo: {exc}",
        ) from exc

    prev = _evaluar_filas_masivas(bd, filas_raw, ver_costos=True)
    if prev["con_errores"] > 0 or prev["validas"] == 0:
        detalles = [f"Fila {f['fila']} ({f['serial']}): {'; '.join(f['errores'])}" for f in prev["filas"] if not f["valida"]]
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede confirmar la carga masiva porque existen errores: " + " | ".join(detalles[:5]),
        )

    hoy = obtener_fecha_hoy()
    equipos_actualizados = 0
    equipos_listos = 0
    equipos_incidencia = 0
    componentes_descontados = 0
    requisiciones_creadas: list[dict[str, Any]] = []
    costo_total_componentes = Decimal("0.00")

    try:
        for fila in prev["filas"]:
            equipo = bd.query(Equipo).filter(Equipo.id == fila["equipo_id"]).first()
            if equipo is None:
                raise HTTPException(status_code=404, detail=f"Equipo {fila['serial']} no encontrado.")

            # 1. Actualizar ficha técnica completa (BLINDAJE: nunca sobrescribir modelo real ya cargado)
            _modelo_actual_norm = (equipo.modelo or "").strip().lower()
            _es_modelo_generico = _modelo_actual_norm in {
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
            if fila["marca_modelo"] and _es_modelo_generico:
                equipo.modelo = fila["marca_modelo"][:160]
            partes_cfg = [p for p in [fila["procesador"], fila["ram_detectada"], fila["disco_detectado"]] if p]
            if partes_cfg:
                equipo.configuracion = " / ".join(partes_cfg)[:255]
            equipo.windows_os = fila["windows_os"][:120]
            equipo.licencia_bios = fila["licencia_bios"][:120]
            equipo.procesador = fila["procesador"][:160]
            equipo.gpu_video = fila["gpu_video"][:160]
            equipo.ram_detectada = fila["ram_detectada"][:160]
            equipo.disco_detectado = fila["disco_detectado"][:255]
            equipo.bateria_salud_real = fila["bateria_salud_real"][:120]
            equipo.mac_address = fila["mac_address"][:80]
            equipo.observaciones_tecnico = fila["observaciones_tecnico"]
            equipo.fecha_revision_tecnica = _parse_fecha(fila["fecha"], hoy)
            equipo.tecnico_revision = (fila["tecnico"] or usuario_actual.nombre)[:120]

            # 2. Descontar componentes agregados y sumar costo al COGS del equipo
            costo_comps_equipo = Decimal("0.00")
            for comp in fila["componentes_descontar"]:
                costo_u = _d2(comp.get("costo_unitario_usd", 0))
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.TALLER.value,
                        articulo_id=comp["articulo_id"],
                        equipo_id=None,
                        sucursal_id=comp["sucursal_id"],
                        cantidad=-int(comp["cantidad"]),
                        costo_unitario_usd=costo_u,
                        documento_ref=f"PREP-{equipo.serial}",
                        motivo=f"Preparación masiva {equipo.serial} ({comp['tipo_slot']})",
                        usuario_id=usuario_actual.id,
                    )
                )
                costo_comps_equipo += costo_u * Decimal(comp["cantidad"])
                componentes_descontados += int(comp["cantidad"])

            # 2b. Resolver reparación especial (desde columna Excel o edición inline en el modal)
            ov_fila = overrides_esp.get(str(fila["serial"]).strip().upper(), {})
            rep_esp_final = str(
                ov_fila.get("reparacion_especial")
                if "reparacion_especial" in ov_fila
                else (fila.get("reparacion_especial") or "")
            ).strip()
            pago_esp_final = _d2(
                ov_fila.get("pago_reparacion_especial_usd")
                if "pago_reparacion_especial_usd" in ov_fila
                else (fila.get("pago_reparacion_especial_usd") or 0)
            )
            es_rep_especial = bool(rep_esp_final) or pago_esp_final > Decimal("0.00")
            pago_prep_objetivo = pago_esp_final if pago_esp_final > Decimal("0.00") else Decimal("1.00")

            if es_rep_especial:
                etiqueta_esp = f"[REPARACIÓN ESPECIAL: {rep_esp_final or 'Especial'} (${pago_prep_objetivo:,.2f})]"
                if etiqueta_esp not in (equipo.observaciones_tecnico or ""):
                    equipo.observaciones_tecnico = f"{(equipo.observaciones_tecnico or '').strip()} | {etiqueta_esp}".strip(" |")

            # Sumar costo de componentes/cargadores + comisión de preparación ($1.00 estándar o monto especial) al costo del equipo
            comision_actual = _d2(equipo.comision_preparacion_usd or 0)
            comision_nueva = (
                pago_prep_objetivo
                if comision_actual <= Decimal("0.00")
                else max(Decimal("0.00"), _d2(pago_prep_objetivo - comision_actual))
            )
            if comision_nueva > Decimal("0.00"):
                equipo.comision_preparacion_usd = _d2(comision_actual + comision_nueva)
            incremento_taller = _d2(costo_comps_equipo + comision_nueva)
            if incremento_taller > Decimal("0.00"):
                equipo.costo_taller_usd = _d2(
                    Decimal(equipo.costo_taller_usd or 0) + incremento_taller
                )
                costo_total_componentes += costo_comps_equipo
            base_primer = Decimal(equipo.primer_costo_usd or 0)
            if base_primer <= Decimal("0.00"):
                base_primer = _d2(
                    Decimal(equipo.costo_compra_usd or 0)
                    + Decimal(equipo.costo_flete_usd or 0)
                )
                equipo.primer_costo_usd = base_primer
            equipo.costo_final_usd = _d2(
                base_primer + Decimal(equipo.costo_taller_usd or 0)
            )

            # 2.5 Aplicar automáticamente el Tabulador de Precios 2026 desde el diagnóstico
            from app.servicios.tabulador_precios import poblar_y_aplicar_tabulador_a_equipo

            poblar_y_aplicar_tabulador_a_equipo(
                bd,
                equipo,
                sobrescribir_specs=not bool(equipo.precio_personalizado),
            )

            # 3. Requisiciones de repuestos o pase a LISTO
            if fila["requisiciones_crear"]:
                equipo.estado = EstadoEquipo.POR_INCIDENCIA.value
                equipos_incidencia += 1
                for req_item in fila["requisiciones_crear"]:
                    codigo_req = _siguiente_codigo_requisicion(bd)
                    nueva_req = RequisicionRepuesto(
                        codigo=codigo_req,
                        equipo_id=equipo.id,
                        serial_equipo=equipo.serial,
                        marca_modelo=equipo.modelo,
                        repuesto_solicitado=req_item["repuesto_solicitado"][:255],
                        prioridad=req_item["prioridad"],
                        observaciones_tecnico=req_item["observaciones_tecnico"],
                        tecnico_nombre=equipo.tecnico_revision,
                        sucursal_id=equipo.ubicacion_id,
                        estado="PENDIENTE",
                    )
                    bd.add(nueva_req)
                    bd.flush()
                    requisiciones_creadas.append(
                        {
                            "id": nueva_req.id,
                            "codigo": nueva_req.codigo,
                            "serial_equipo": nueva_req.serial_equipo,
                            "repuesto_solicitado": nueva_req.repuesto_solicitado,
                            "prioridad": nueva_req.prioridad,
                            "estado": nueva_req.estado,
                        }
                    )
            else:
                equipo.estado = EstadoEquipo.LISTO.value
                equipos_listos += 1

            # 4. Registrar Preparacion, PreparacionComponente y MovimientoInventario del equipo para trazabilidad completa
            from app.modelos_taller import (
                Preparacion,
                PreparacionComponente,
                ResultadoPreparacion,
                TipoPreparacion,
            )

            tec_obj = None
            if equipo.tecnico_revision:
                tec_obj = (
                    bd.query(Usuario)
                    .filter(Usuario.nombre.ilike(f"%{equipo.tecnico_revision.strip()}%"))
                    .first()
                )
            tec_id_final = tec_obj.id if tec_obj else usuario_actual.id
            res_prep = (
                ResultadoPreparacion.HOSPITAL.value
                if fila["requisiciones_crear"]
                else ResultadoPreparacion.LISTO.value
            )
            prep_existente = (
                bd.query(Preparacion)
                .filter(
                    Preparacion.equipo_id == equipo.id,
                    Preparacion.fecha == equipo.fecha_revision_tecnica,
                )
                .first()
            )
            if prep_existente is None:
                prep_nueva = Preparacion(
                    equipo_id=equipo.id,
                    tecnico_id=tec_id_final,
                    fecha=equipo.fecha_revision_tecnica or hoy,
                    tipo=TipoPreparacion.ESPECIAL.value if es_rep_especial else TipoPreparacion.ESTANDAR.value,
                    pago_tecnico_usd=pago_prep_objetivo,
                    resultado=res_prep,
                    nota=(equipo.observaciones_tecnico or "Carga masiva de preparación")[:500],
                )
                bd.add(prep_nueva)
                bd.flush()
                for comp in fila["componentes_descontar"]:
                    bd.add(
                        PreparacionComponente(
                            preparacion_id=prep_nueva.id,
                            articulo_id=comp["articulo_id"],
                            cantidad=int(comp["cantidad"]),
                            costo_unitario_snapshot_usd=_d2(comp.get("costo_unitario_usd", 0)),
                        )
                    )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TALLER.value,
                    articulo_id=equipo.articulo_id,
                    equipo_id=equipo.id,
                    sucursal_id=equipo.ubicacion_id,
                    cantidad=0,
                    costo_unitario_usd=costo_comps_equipo,
                    documento_ref="CARGA-MASIVA-PREP",
                    motivo=f"Preparación técnica (Carga Masiva) por {equipo.tecnico_revision} -> {equipo.estado}"
                    + (f" | {equipo.observaciones_tecnico}" if equipo.observaciones_tecnico else ""),
                    usuario_id=tec_id_final,
                )
            )

            equipos_actualizados += 1

        # Asiento contable cuadrado de reclasificación de componentes -> inventario equipos (1.1.04 / 1.1.05)
        asiento_id: int | None = None
        if costo_total_componentes > Decimal("0.00"):
            asiento = registrar_asiento(
                bd,
                fecha=hoy,
                referencia=f"PREP-MASIVA-{hoy.isoformat()}",
                modulo_origen="PREPARACION_MASIVA",
                entidad_id=str(equipos_actualizados),
                descripcion=f"Reclasificación componentes instalados en preparación masiva ({componentes_descontados} ítems)",
                creado_por_id=usuario_actual.id,
                lineas=[
                    {
                        "codigo_cuenta": "1.1.04",
                        "debe_usd": _d2(costo_total_componentes),
                        "descripcion": "Capitalización de repuestos instalados en equipos (COGS)",
                    },
                    {
                        "codigo_cuenta": "1.1.05",
                        "haber_usd": _d2(costo_total_componentes),
                        "descripcion": "Salida de inventario de componentes por preparación",
                    },
                ],
            )
            asiento_id = asiento.id

        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="TALLER_PREPARACION",
            accion="CARGA_MASIVA_PREPARACION",
            entidad_id=archivo.filename or "carga_masiva",
            detalle_anterior={},
            detalle_nuevo={
                "equipos_actualizados": equipos_actualizados,
                "equipos_listos": equipos_listos,
                "equipos_por_incidencia": equipos_incidencia,
                "componentes_descontados": componentes_descontados,
                "requisiciones_creadas": len(requisiciones_creadas),
                "asiento_id": asiento_id,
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
            detail=f"Error atómico en carga masiva de preparación: {exc}",
        ) from exc

    resp: dict[str, Any] = {
        "mensaje": (
            f"Carga masiva aplicada: {equipos_actualizados} equipo(s) actualizados "
            f"({equipos_listos} LISTO, {equipos_incidencia} POR_INCIDENCIA), "
            f"{componentes_descontados} componente(s) descontados y {len(requisiciones_creadas)} requisición(es) creadas."
        ),
        "equipos_actualizados": equipos_actualizados,
        "equipos_listos": equipos_listos,
        "equipos_por_incidencia": equipos_incidencia,
        "componentes_descontados": componentes_descontados,
        "requisiciones_creadas": requisiciones_creadas,
        "asiento_id": asiento_id,
    }
    if puede_ver_costos(usuario_actual.rol):
        resp["costo_total_componentes_usd"] = _r2(costo_total_componentes)
    return resp


# =============================================================================
# REQUISICIONES DE COMPRAS DE REPUESTOS CASADAS POR SERIAL
# =============================================================================


class ActualizarEstadoRequisicionEntrada(BaseModel):
    estado: Literal["PENDIENTE", "EN_COMPRA", "RECIBIDO", "INSTALADO", "CANCELADO"]
    compra_id: int | None = None
    observaciones: str | None = Field(default=None, max_length=500)


def _serializar_requisicion(r: RequisicionRepuesto) -> dict[str, Any]:
    return {
        "id": r.id,
        "codigo": r.codigo,
        "equipo_id": r.equipo_id,
        "serial_equipo": r.serial_equipo,
        "marca_modelo": r.marca_modelo,
        "repuesto_solicitado": r.repuesto_solicitado,
        "prioridad": r.prioridad,
        "observaciones_tecnico": r.observaciones_tecnico,
        "tecnico_nombre": r.tecnico_nombre,
        "sucursal_id": r.sucursal_id,
        "sucursal": r.sucursal.nombre if r.sucursal else None,
        "estado": r.estado,
        "fecha_solicitud": r.fecha_solicitud.isoformat() if r.fecha_solicitud else None,
        "fecha_actualizacion": r.fecha_actualizacion.isoformat() if r.fecha_actualizacion else None,
        "compra_id": r.compra_id,
    }


@enrutador.get("/api/compras/requisiciones-repuestos")
def listar_requisiciones_repuestos(
    estado: str | None = Query(default=None),
    prioridad: str | None = Query(default=None),
    serial_equipo: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VER_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista requisiciones de repuestos casadas por serial + resumen agrupado para compras."""
    q = bd.query(RequisicionRepuesto).options(joinedload(RequisicionRepuesto.sucursal))
    if estado and estado.strip().upper() != "TODOS":
        q = q.filter(RequisicionRepuesto.estado == estado.strip().upper())
    if prioridad and prioridad.strip().upper() != "TODAS":
        q = q.filter(RequisicionRepuesto.prioridad == prioridad.strip().upper())
    if serial_equipo and serial_equipo.strip():
        q = q.filter(RequisicionRepuesto.serial_equipo.ilike(f"%{serial_equipo.strip()}%"))
    if busqueda and busqueda.strip():
        termino = f"%{busqueda.strip()}%"
        q = q.filter(
            or_(
                RequisicionRepuesto.codigo.ilike(termino),
                RequisicionRepuesto.serial_equipo.ilike(termino),
                RequisicionRepuesto.marca_modelo.ilike(termino),
                RequisicionRepuesto.repuesto_solicitado.ilike(termino),
                RequisicionRepuesto.observaciones_tecnico.ilike(termino),
            )
        )

    filas = q.order_by(RequisicionRepuesto.id.desc()).all()

    # Resumen agrupado por repuesto (para facilitar la compra consolidada al proveedor)
    agrupado: dict[str, dict[str, Any]] = {}
    orden_prio = {"ALTA": 0, "MEDIA": 1, "BAJA": 2}
    for r in filas:
        clave = r.repuesto_solicitado.strip().lower()
        if clave not in agrupado:
            agrupado[clave] = {
                "repuesto": r.repuesto_solicitado.strip(),
                "cantidad": 0,
                "prioridad_max": r.prioridad,
                "seriales": [],
                "codigos": [],
                "estados": [],
            }
        g = agrupado[clave]
        g["cantidad"] += 1
        if orden_prio.get(r.prioridad, 1) < orden_prio.get(g["prioridad_max"], 1):
            g["prioridad_max"] = r.prioridad
        if r.serial_equipo not in g["seriales"]:
            g["seriales"].append(r.serial_equipo)
        g["codigos"].append(r.codigo)
        if r.estado not in g["estados"]:
            g["estados"].append(r.estado)

    resumen_agrupado = sorted(
        agrupado.values(),
        key=lambda x: (orden_prio.get(x["prioridad_max"], 1), -x["cantidad"], x["repuesto"]),
    )

    todas = bd.query(RequisicionRepuesto).all()
    return {
        "total": len(filas),
        "kpis": {
            "pendientes": sum(1 for x in todas if x.estado == "PENDIENTE"),
            "en_compra": sum(1 for x in todas if x.estado == "EN_COMPRA"),
            "recibidos": sum(1 for x in todas if x.estado == "RECIBIDO"),
            "instalados": sum(1 for x in todas if x.estado == "INSTALADO"),
            "alta_prioridad_pendiente": sum(
                1 for x in todas if x.estado in ("PENDIENTE", "EN_COMPRA") and x.prioridad == "ALTA"
            ),
        },
        "items": [_serializar_requisicion(r) for r in filas],
        "resumen_agrupado": resumen_agrupado,
    }


@enrutador.patch("/api/compras/requisiciones-repuestos/{requisicion_id}/estado")
def actualizar_estado_requisicion(
    requisicion_id: int,
    datos: ActualizarEstadoRequisicionEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_GESTIONAR_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Avanza el estado de una requisición (EN_COMPRA -> RECIBIDO -> INSTALADO) y dispara alerta al técnico en RECIBIDO."""
    req = (
        bd.query(RequisicionRepuesto)
        .options(joinedload(RequisicionRepuesto.sucursal))
        .filter(RequisicionRepuesto.id == requisicion_id)
        .first()
    )
    if req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Requisición de repuesto no encontrada.",
        )

    estado_anterior = req.estado
    req.estado = datos.estado
    if datos.compra_id is not None:
        req.compra_id = datos.compra_id
    if datos.observaciones is not None and datos.observaciones.strip():
        req.observaciones_tecnico = (
            f"{req.observaciones_tecnico} | {datos.observaciones.strip()}".strip(" |")
        )
    req.fecha_actualizacion = datetime.now(ZONA_CARACAS)

    alerta_generada: dict[str, Any] | None = None
    if datos.estado == "RECIBIDO":
        mensaje_alerta = (
            f"Repuesto RECIBIDO en almacén para Serial {req.serial_equipo} "
            f"({req.marca_modelo}): {req.repuesto_solicitado} [{req.codigo}]."
        )
        alerta_generada = {
            "tipo": "REPUESTO_RECIBIDO",
            "codigo": req.codigo,
            "serial_equipo": req.serial_equipo,
            "repuesto_solicitado": req.repuesto_solicitado,
            "mensaje": mensaje_alerta,
        }
        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="TALLER_ALERTAS",
            accion="REPUESTO_RECIBIDO_ALERTA",
            entidad_id=req.serial_equipo,
            detalle_anterior={"estado": estado_anterior},
            detalle_nuevo=alerta_generada,
        )
    else:
        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="COMPRAS_REQUISICIONES",
            accion="ACTUALIZAR_ESTADO_REQUISICION",
            entidad_id=req.codigo,
            detalle_anterior={"estado": estado_anterior},
            detalle_nuevo={"estado": req.estado, "serial_equipo": req.serial_equipo},
        )

    bd.commit()
    bd.refresh(req)
    return {
        "requisicion": _serializar_requisicion(req),
        "alerta_generada": alerta_generada,
    }
