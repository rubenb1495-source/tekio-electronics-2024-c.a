from __future__ import annotations

import calendar
import io
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.modelos_admin_finanzas import NominaEmpleado, NominaPeriodo, NominaRecibo
from app.modelos_finanzas import (
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    TipoCuentaPorCobrar,
)
from app.rutas.finanzas import calcular_reporte_comisiones_rango
from app.seguridad import requerir_roles
from app.servicios.nomina_calculo import calcular_nomina_quincena

enrutador = APIRouter(prefix="/api/nomina", tags=["Nómina · Exportación Integral"])
ZONA_CARACAS = ZoneInfo("America/Caracas")


def _d2(val: Any) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rango_quincena_actual() -> tuple[date, date]:
    hoy = datetime.now(ZONA_CARACAS).date()
    if hoy.day <= 15:
        return date(hoy.year, hoy.month, 1), date(hoy.year, hoy.month, 15)
    ultimo_dia = calendar.monthrange(hoy.year, hoy.month)[1]
    return date(hoy.year, hoy.month, 16), date(hoy.year, hoy.month, ultimo_dia)


def _estilizar_hoja(
    ws: Any,
    titulo: str,
    subtitulo: str,
    encabezados: list[str],
    filas: list[list[Any]],
    *,
    cols_moneda: set[int] | None = None,
    cols_porcentaje: set[int] | None = None,
    cols_suma_total: set[int] | None = None,
    formulas_por_fila: dict[int, str] | None = None,
) -> None:
    cols_moneda = cols_moneda or set()
    cols_porcentaje = cols_porcentaje or set()
    cols_suma_total = cols_suma_total or set()
    formulas_por_fila = formulas_por_fila or {}

    fill_hdr = PatternFill(start_color="191818", end_color="191818", fill_type="solid")
    fill_tot = PatternFill(start_color="FDF0EB", end_color="FDF0EB", fill_type="solid")
    fill_zebra = PatternFill(start_color="F7F7F7", end_color="F7F7F7", fill_type="solid")
    font_tit = Font(name="Calibri", size=13, bold=True, color="E85A28")
    font_sub = Font(name="Calibri", size=9.5, italic=True, color="4B5563")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_body = Font(name="Calibri", size=10, color="191818")
    font_tot = Font(name="Calibri", size=10.5, bold=True, color="191818")
    borde_fino = Border(
        left=Side(style="thin", color="DCDCDC"),
        right=Side(style="thin", color="DCDCDC"),
        top=Side(style="thin", color="DCDCDC"),
        bottom=Side(style="thin", color="DCDCDC"),
    )
    borde_tot = Border(
        top=Side(style="medium", color="E85A28"),
        bottom=Side(style="double", color="191818"),
        left=Side(style="thin", color="DCDCDC"),
        right=Side(style="thin", color="DCDCDC"),
    )

    n_cols = len(encabezados)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n_cols)
    ws.cell(row=1, column=1, value=titulo).font = font_tit
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n_cols)
    ws.cell(row=2, column=1, value=subtitulo).font = font_sub

    fila_hdr = 4
    for c_idx, texto in enumerate(encabezados, start=1):
        cel = ws.cell(row=fila_hdr, column=c_idx, value=texto)
        cel.fill = fill_hdr
        cel.font = font_hdr
        cel.alignment = Alignment(
            horizontal="right" if (c_idx in cols_moneda or c_idx in cols_porcentaje) else "left",
            vertical="center",
            wrap_text=True,
        )
        cel.border = borde_fino
    ws.row_dimensions[fila_hdr].height = 24
    ws.freeze_panes = "A5"

    fila_inicio_datos = 5
    for idx_f, fila_vals in enumerate(filas):
        r = fila_inicio_datos + idx_f
        es_par = idx_f % 2 == 1
        for c_idx, val in enumerate(fila_vals, start=1):
            cel = ws.cell(row=r, column=c_idx)
            if c_idx in formulas_por_fila:
                cel.value = formulas_por_fila[c_idx].format(r=r)
            else:
                cel.value = float(val) if isinstance(val, Decimal) else val
            cel.font = font_body
            cel.border = borde_fino
            if es_par:
                cel.fill = fill_zebra
            if c_idx in cols_moneda:
                cel.number_format = "$#,##0.00"
                cel.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in cols_porcentaje:
                cel.number_format = '0.00"%"'
                cel.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cel.alignment = Alignment(horizontal="left", vertical="center")

    fila_fin_datos = fila_inicio_datos + len(filas) - 1
    fila_tot = (fila_fin_datos + 1) if filas else fila_inicio_datos

    ws.cell(row=fila_tot, column=1, value="TOTALES").font = font_tot
    for c_idx in range(1, n_cols + 1):
        cel = ws.cell(row=fila_tot, column=c_idx)
        cel.fill = fill_tot
        cel.font = font_tot
        cel.border = borde_tot
        if c_idx in cols_suma_total:
            col_l = get_column_letter(c_idx)
            if filas:
                cel.value = f"=SUM({col_l}{fila_inicio_datos}:{col_l}{fila_fin_datos})"
            else:
                cel.value = 0.0
            cel.number_format = "$#,##0.00"
            cel.alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[fila_tot].height = 22

    # Autoajuste limpio de anchos de columna
    for c_idx in range(1, n_cols + 1):
        col_l = get_column_letter(c_idx)
        max_len = len(str(encabezados[c_idx - 1]))
        for r in range(fila_inicio_datos, fila_tot + 1):
            v = ws.cell(row=r, column=c_idx).value
            if v is not None:
                s = str(v)
                if s.startswith("="):
                    max_len = max(max_len, 14)
                else:
                    max_len = max(max_len, len(s))
        ws.column_dimensions[col_l].width = min(max(max_len + 4, 13), 46)


def _clasificar_tipo_comision(op: dict[str, Any]) -> str:
    tipo_raw = str(op.get("tipo") or "").upper()
    origen = str(op.get("origen_venta") or "").upper()
    if "LIDER" in tipo_raw or "0.5" in tipo_raw:
        return "Liderazgo (Multi-tienda)"
    if "ENCARGAD" in tipo_raw:
        return "Encargado"
    if "UPGRADE" in tipo_raw:
        return "Ajuste Upgrade"
    if "DOWNGRADE" in tipo_raw:
        return "Ajuste Downgrade"
    if origen in ("LEAD", "WHATSAPP", "INSTAGRAM"):
        return "Lead"
    return "Pasillo"


@enrutador.get("/exportar-detalle-integral-excel")
def exportar_detalle_integral_personal_excel(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    empleado_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    solo_pendientes: bool = Query(default=True),
    _usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """
    Exporta en Excel (.xlsx) el Reporte Integral de Personal (5 pestañas):
    1) Resumen a Pagar (consolidado por persona con fórmulas =SUM y Neto a Pagar)
    2) Detalle Nómina
    3) Comisiones Ventas
    4) Servicio Técnico y Prep
    5) Adelantos y Por Cobrar
    Exclusivo para DIRECCION y ADMINISTRACION (HTTP 403 para el resto de roles).
    """
    f_ini_def, f_fin_def = _rango_quincena_actual()
    f_desde = fecha_desde or f_ini_def
    f_hasta = fecha_hasta or f_fin_def
    if f_hasta < f_desde:
        f_desde, f_hasta = f_hasta, f_desde

    # 1. Cargar empleados activos (y usuarios) aplicando filtros de empleado_id / sucursal_id
    empleados_all = (
        bd.query(NominaEmpleado)
        .options(joinedload(NominaEmpleado.usuario), joinedload(NominaEmpleado.sucursal))
        .filter(NominaEmpleado.activo.is_(True))
        .order_by(NominaEmpleado.id.asc())
        .all()
    )
    usuario_filtro_id: int | None = None
    emp_filtro: NominaEmpleado | None = None
    if empleado_id is not None:
        emp_filtro = next((e for e in empleados_all if e.id == empleado_id), None)
        if emp_filtro is None:
            emp_filtro = next((e for e in empleados_all if e.usuario_id == empleado_id), None)
        if emp_filtro is not None:
            usuario_filtro_id = emp_filtro.usuario_id
        else:
            usuario_filtro_id = empleado_id

    empleados_filtrados = [
        e
        for e in empleados_all
        if (usuario_filtro_id is None or e.usuario_id == usuario_filtro_id)
        and (sucursal_id is None or e.sucursal_id == sucursal_id)
    ]

    # Mapa maestro de personas a consolidar en Pestaña 1 (clave = usuario_id)
    personas: dict[int, dict[str, Any]] = {}
    for e in empleados_filtrados:
        u = e.usuario
        personas[e.usuario_id] = {
            "usuario_id": e.usuario_id,
            "empleado_id": e.id,
            "nombre": (u.nombre if u else f"Empleado #{e.id}").strip(),
            "rol": (u.rol if u else e.cargo or "").strip(),
            "sede": e.sucursal.nombre if e.sucursal else (u.sucursal.nombre if u and u.sucursal else "General"),
            "cedula": (e.cedula or "").strip(),
            "nomina_usd": Decimal("0.00"),
            "comisiones_usd": Decimal("0.00"),
            "st_prep_usd": Decimal("0.00"),
            "adelantos_usd": Decimal("0.00"),
        }

    def _asegurar_persona(uid: int, nombre: str = "", rol: str = "", sede: str = "") -> dict[str, Any]:
        if uid not in personas:
            u_db = bd.query(Usuario).options(joinedload(Usuario.sucursal)).filter(Usuario.id == uid).first()
            personas[uid] = {
                "usuario_id": uid,
                "empleado_id": None,
                "nombre": nombre or (u_db.nombre if u_db else f"Usuario #{uid}"),
                "rol": rol or (u_db.rol if u_db else ""),
                "sede": sede or (u_db.sucursal.nombre if u_db and u_db.sucursal else "General"),
                "cedula": "",
                "nomina_usd": Decimal("0.00"),
                "comisiones_usd": Decimal("0.00"),
                "st_prep_usd": Decimal("0.00"),
                "adelantos_usd": Decimal("0.00"),
            }
        return personas[uid]

    # -----------------------------------------------------------------
    # PESTAÑA 2: DETALLE NÓMINA (recibos en el rango + estimación vigente si no hay recibo)
    # -----------------------------------------------------------------
    filas_nomina: list[list[Any]] = []
    recibos_periodo = (
        bd.query(NominaRecibo)
        .join(NominaPeriodo, NominaRecibo.periodo_id == NominaPeriodo.id)
        .options(
            joinedload(NominaRecibo.periodo),
            joinedload(NominaRecibo.empleado).joinedload(NominaEmpleado.usuario),
            joinedload(NominaRecibo.empleado).joinedload(NominaEmpleado.sucursal),
        )
        .filter(
            NominaPeriodo.fecha_fin >= f_desde,
            NominaPeriodo.fecha_inicio <= f_hasta,
        )
        .order_by(NominaPeriodo.fecha_inicio.asc(), NominaRecibo.id.asc())
        .all()
    )

    usuarios_con_recibo_en_rango: set[int] = set()
    for rec in recibos_periodo:
        per = rec.periodo
        emp = rec.empleado
        if usuario_filtro_id is not None and rec.usuario_id != usuario_filtro_id:
            continue
        if sucursal_id is not None and (emp is None or emp.sucursal_id != sucursal_id):
            continue
        estado_rec = "PAGADO" if (per and per.estado == "PAGADA") else "PENDIENTE"
        usuarios_con_recibo_en_rango.add(rec.usuario_id)
        if solo_pendientes and estado_rec == "PAGADO":
            continue

        monto_bruto_nomina = _d2(
            Decimal(str(rec.sueldo_neto_quincena_usd or 0))
            if Decimal(str(rec.sueldo_neto_quincena_usd or 0)) > 0
            else (
                Decimal(str(rec.salario_base_usd or 0))
                + Decimal(str(rec.bonos_usd or 0))
                + Decimal(str(rec.otros_ingresos_usd or 0))
            )
        )
        p_info = _asegurar_persona(
            rec.usuario_id,
            nombre=emp.usuario.nombre if emp and emp.usuario else "",
            rol=emp.usuario.rol if emp and emp.usuario else (emp.cargo if emp else ""),
            sede=emp.sucursal.nombre if emp and emp.sucursal else "General",
        )
        p_info["nomina_usd"] = _d2(p_info["nomina_usd"] + monto_bruto_nomina)
        periodo_txt = f"{per.codigo} ({per.fecha_inicio.isoformat()} a {per.fecha_fin.isoformat()})" if per else f"{f_desde} a {f_hasta}"
        concepto_txt = f"Sueldo ({float(rec.dias_laborados_prorrateo or 15):g} días)"
        if Decimal(str(rec.bonos_usd or 0)) > 0:
            concepto_txt += f" + Bono ${float(rec.bonos_usd):.2f}"
        obs_txt = (rec.detalle_novedades or rec.notas or "").strip()
        filas_nomina.append(
            [
                periodo_txt,
                p_info["nombre"],
                p_info["sede"],
                concepto_txt,
                monto_bruto_nomina,
                estado_rec,
                obs_txt,
            ]
        )

    # Empleados activos con sueldo/bono configurado que aún no tienen recibo emitido en el rango
    for emp in empleados_filtrados:
        if emp.usuario_id in usuarios_con_recibo_en_rango:
            continue
        if Decimal(str(emp.salario_base_usd or 0)) <= 0 and Decimal(str(emp.bono_cestaticket_usd or 0)) <= 0:
            continue
        calc_q = calcular_nomina_quincena(
            sueldo_base_mensual=Decimal(str(emp.salario_base_usd or 0)),
            bono_mensual=Decimal(str(emp.bono_cestaticket_usd or 0)),
            fecha_inicio_q=f_desde,
            fecha_fin_q=f_hasta,
            fecha_ingreso=emp.fecha_ingreso,
            fecha_egreso=emp.fecha_egreso,
            horas_jornada_diaria=Decimal(str(emp.horas_jornada_diaria or 8)),
        )
        monto_est = _d2(calc_q["sueldo_neto_quincena_usd"])
        if monto_est <= Decimal("0.00"):
            continue
        p_info = personas[emp.usuario_id]
        p_info["nomina_usd"] = _d2(p_info["nomina_usd"] + monto_est)
        dias_lab = float(calc_q["dias_laborados_prorrateo"])
        concepto_est = f"Sueldo base prorrateado ({dias_lab:g} días)"
        if Decimal(str(emp.bono_cestaticket_usd or 0)) > 0:
            concepto_est += " + Bono"
        filas_nomina.append(
            [
                f"{f_desde.isoformat()} a {f_hasta.isoformat()}",
                p_info["nombre"],
                p_info["sede"],
                concepto_est,
                monto_est,
                "PENDIENTE",
                calc_q.get("motivo_prorrateo") or "Cálculo quincenal vigente sin recibo emitido",
            ]
        )

    # -----------------------------------------------------------------
    # PESTAÑAS 3 y 4: COMISIONES VENTAS + SERVICIO TÉCNICO Y PREP
    # -----------------------------------------------------------------
    estado_com = "PENDIENTE" if solo_pendientes else "TODAS"
    _resumen_com, ops_com = calcular_reporte_comisiones_rango(
        bd,
        fecha_inicio=f_desde,
        fecha_fin=f_hasta,
        sucursal_id=sucursal_id,
        usuario_id=usuario_filtro_id,
        estado=estado_com,
    )

    filas_comisiones: list[list[Any]] = []
    filas_st_prep: list[list[Any]] = []

    for op in ops_com:
        uid = int(op.get("usuario_id") or 0)
        if uid <= 0:
            continue
        if usuario_filtro_id is not None and uid != usuario_filtro_id:
            continue
        tipo_op = str(op.get("tipo") or "").upper()
        monto_op = _d2(op.get("comision_usd") or 0)
        est_op = "PAGADO" if str(op.get("estado_pago") or "").upper() == "PAGADA" else "PENDIENTE"
        p_info = _asegurar_persona(
            uid,
            nombre=str(op.get("usuario_nombre") or ""),
            rol=str(op.get("rol") or ""),
            sede=str(op.get("sucursal") or ""),
        )

        if tipo_op in ("PREPARACION", "SERVICIO_TECNICO_50%"):
            p_info["st_prep_usd"] = _d2(p_info["st_prep_usd"] + monto_op)
            tipo_lbl = "Preparación" if tipo_op == "PREPARACION" else "Servicio Técnico"
            ref_serial = str(op.get("numero_nota") or "")
            desc_st = str(op.get("cliente") or "")
            filas_st_prep.append(
                [
                    str(op.get("fecha") or ""),
                    p_info["nombre"],
                    ref_serial,
                    tipo_lbl,
                    desc_st,
                    monto_op,
                    est_op,
                ]
            )
        else:
            p_info["comisiones_usd"] = _d2(p_info["comisiones_usd"] + monto_op)
            base_promo = _d2(op.get("base_promo_usd") or 0)
            pct_ap = Decimal(str(op.get("porcentaje_aplicado") or 0))
            if pct_ap <= 0 and base_promo > 0:
                pct_ap = _d2((monto_op / base_promo) * Decimal("100"))
            filas_comisiones.append(
                [
                    str(op.get("fecha") or ""),
                    str(op.get("numero_nota") or ""),
                    p_info["nombre"],
                    _clasificar_tipo_comision(op),
                    base_promo,
                    pct_ap,
                    monto_op,
                    est_op,
                ]
            )

    # -----------------------------------------------------------------
    # PESTAÑA 5: ADELANTOS Y POR COBRAR
    # -----------------------------------------------------------------
    todas_cxc = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente))
        .filter(CuentaPorCobrar.tipo == TipoCuentaPorCobrar.CLIENTE.value)
        .order_by(CuentaPorCobrar.id.desc())
        .all()
    )

    filas_adelantos: list[list[Any]] = []
    cxc_asignadas: set[int] = set()

    for uid, p_info in personas.items():
        nom_low = p_info["nombre"].strip().lower()
        ced_low = p_info["cedula"].strip().lower()
        for c in todas_cxc:
            if c.id in cxc_asignadas:
                continue
            obs = (c.observaciones or "").strip()
            obs_up = obs.upper()
            obs_low = obs.lower()
            cli_nom = (c.cliente.nombre if c.cliente else "").strip().lower()
            es_etiqueta_personal = (
                "[PRÉSTAMO EMPLEADO]" in obs_up
                or "[PRESTAMO EMPLEADO]" in obs_up
                or "[ADELANTO SUELDO]" in obs_up
                or "[DESCUENTO" in obs_up
            )
            coincide_persona = (
                (nom_low and (cli_nom == nom_low or nom_low in obs_low))
                or (ced_low and len(ced_low) >= 4 and ced_low in obs_low)
            )
            if not coincide_persona:
                continue
            if not es_etiqueta_personal and cli_nom != nom_low:
                continue

            orig = _d2(c.monto_original_usd or 0)
            pend = _d2(c.saldo_pendiente_usd or 0) if c.estado == EstadoCuentaPorCobrar.PENDIENTE.value else Decimal("0.00")
            abonado = max(Decimal("0.00"), _d2(orig - pend))
            estado_c = "PENDIENTE" if c.estado == EstadoCuentaPorCobrar.PENDIENTE.value and pend > 0 else "PAGADO"

            if solo_pendientes and estado_c != "PENDIENTE":
                continue

            cxc_asignadas.add(c.id)
            p_info["adelantos_usd"] = _d2(p_info["adelantos_usd"] + pend)

            if "PRÉSTAMO" in obs_up or "PRESTAMO" in obs_up:
                tipo_cxc_lbl = "Préstamo"
            elif "ADELANTO" in obs_up:
                tipo_cxc_lbl = "Adelanto Nómina"
            elif "DESCUENTO" in obs_up:
                tipo_cxc_lbl = "Descuento"
            else:
                tipo_cxc_lbl = "CxC Personal"

            fecha_c = (
                c.fecha_venta_original.isoformat()
                if getattr(c, "fecha_venta_original", None)
                else (c.creado_en.date().isoformat() if getattr(c, "creado_en", None) else f_desde.isoformat())
            )
            filas_adelantos.append(
                [
                    fecha_c,
                    p_info["nombre"],
                    tipo_cxc_lbl,
                    obs or (c.nro_nota_anterior or f"CxC #{c.id}"),
                    orig,
                    abonado,
                    pend,
                    estado_c,
                ]
            )

    # -----------------------------------------------------------------
    # PESTAÑA 1: RESUMEN A PAGAR (consolidado por persona)
    # -----------------------------------------------------------------
    filas_resumen: list[list[Any]] = []
    for p_info in sorted(personas.values(), key=lambda x: x["nombre"].lower()):
        tiene_mov = (
            p_info["nomina_usd"] != 0
            or p_info["comisiones_usd"] != 0
            or p_info["st_prep_usd"] != 0
            or p_info["adelantos_usd"] != 0
        )
        if not tiene_mov and empleado_id is None:
            continue
        filas_resumen.append(
            [
                p_info["nombre"],
                p_info["rol"],
                p_info["sede"],
                p_info["nomina_usd"],
                p_info["comisiones_usd"],
                p_info["st_prep_usd"],
                Decimal("0.00"),  # Fórmula =SUM(D{r}:F{r})
                p_info["adelantos_usd"],
                Decimal("0.00"),  # Fórmula =G{r}-H{r}
            ]
        )

    # Construir libro Excel con las 5 pestañas oficiales
    wb = Workbook()
    alcance_txt = "Solo pendientes" if solo_pendientes else "Pendientes y pagados"
    sub = (
        f"Tekio Electronics 2024, C.A. · Período: {f_desde.isoformat()} al {f_hasta.isoformat()} · "
        f"Alcance: {alcance_txt} · Generado: {datetime.now(ZONA_CARACAS).strftime('%Y-%m-%d %H:%M')}"
    )

    ws1 = wb.active
    ws1.title = "Resumen a Pagar"
    _estilizar_hoja(
        ws1,
        "REPORTE INTEGRAL DE PERSONAL — RESUMEN A PAGAR",
        sub,
        [
            "Empleado",
            "Rol",
            "Sede",
            "Nómina / Días (USD)",
            "Comisiones Ventas (USD)",
            "Servicio Técnico / Prep. (USD)",
            "Total Generado (USD)",
            "(-) Adelantos y Por Cobrar (USD)",
            "Neto a Pagar (USD)",
        ],
        filas_resumen,
        cols_moneda={4, 5, 6, 7, 8, 9},
        cols_suma_total={4, 5, 6, 7, 8, 9},
        formulas_por_fila={7: "=SUM(D{r}:F{r})", 9: "=G{r}-H{r}"},
    )

    ws2 = wb.create_sheet(title="Detalle Nómina")
    _estilizar_hoja(
        ws2,
        "DETALLE DE NÓMINA Y DÍAS LABORADOS",
        sub,
        [
            "Fecha / Período",
            "Empleado",
            "Sede",
            "Concepto (Sueldo base / Días / Bono)",
            "Monto USD",
            "Estado",
            "Observación",
        ],
        filas_nomina,
        cols_moneda={5},
        cols_suma_total={5},
    )

    ws3 = wb.create_sheet(title="Comisiones Ventas")
    _estilizar_hoja(
        ws3,
        "DETALLE DE COMISIONES POR VENTAS",
        sub,
        [
            "Fecha",
            "N° Venta",
            "Empleado",
            "Tipo Comisión",
            "Base Promo USD",
            "% Aplicado",
            "Monto Comisión USD",
            "Estado",
        ],
        filas_comisiones,
        cols_moneda={5, 7},
        cols_porcentaje={6},
        cols_suma_total={5, 7},
    )

    ws4 = wb.create_sheet(title="Servicio Técnico y Prep")
    _estilizar_hoja(
        ws4,
        "DETALLE DE SERVICIO TÉCNICO Y PREPARACIONES",
        sub,
        [
            "Fecha",
            "Empleado / Técnico",
            "Serial / Equipo",
            "Tipo",
            "Descripción",
            "Monto USD",
            "Estado",
        ],
        filas_st_prep,
        cols_moneda={6},
        cols_suma_total={6},
    )

    ws5 = wb.create_sheet(title="Adelantos y Por Cobrar")
    _estilizar_hoja(
        ws5,
        "DETALLE DE ADELANTOS, PRÉSTAMOS Y POR COBRAR",
        sub,
        [
            "Fecha",
            "Empleado",
            "Tipo",
            "Concepto / Motivo",
            "Monto Original USD",
            "Abonado / Descontado USD",
            "Saldo Pendiente USD",
            "Estado",
        ],
        filas_adelantos,
        cols_moneda={5, 6, 7},
        cols_suma_total={5, 6, 7},
    )

    buf = io.BytesIO()
    wb.save(buf)
    nombre_archivo = f"Reporte_Integral_Personal_{f_desde.isoformat()}_al_{f_hasta.isoformat()}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )
