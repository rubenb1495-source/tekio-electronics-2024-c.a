from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _d2(valor: Decimal | float | int | None) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


ORIGENES_VENTA_LEADS: frozenset[str] = frozenset({"LEAD", "WHATSAPP", "INSTAGRAM"})


def resolver_porcentaje_comision_venta(
    emp: Any | None,
    origen_venta_norm: str,
    default_pct: Decimal = Decimal("1.00"),
) -> Decimal:
    """
    Resuelve dinámicamente el % de comisión desde la ficha del empleado (`NominaEmpleado`):
    - Si tiene configurada la doble escala (`comision_pasillo_pct > 0` o `comision_leads_pct > 0`):
      - Usa `comision_leads_pct` cuando `origen_venta_norm` corresponde a Leads / canales digitales.
      - Usa `comision_pasillo_pct` cuando `origen_venta_norm` es Pasillo / Tienda u otro.
    - Si no tiene doble escala aún, usa `porcentaje_comision` si es > 0, o `default_pct` (1%).
    """
    if emp is None:
        return _d2(default_pct)
    pasillo = _d2(getattr(emp, "comision_pasillo_pct", 0) or 0)
    leads = _d2(getattr(emp, "comision_leads_pct", 0) or 0)
    if pasillo > Decimal("0") or leads > Decimal("0"):
        return leads if origen_venta_norm.upper() in ORIGENES_VENTA_LEADS else pasillo
    pct_unico = _d2(getattr(emp, "porcentaje_comision", 0) or 0)
    if pct_unico > Decimal("0"):
        return pct_unico
    return _d2(default_pct)


def calcular_dias_prorrateo_quincena(
    fecha_inicio_q: date,
    fecha_fin_q: date,
    fecha_ingreso: date | None = None,
    fecha_egreso: date | None = None,
    dias_base_quincena: int = 15,
) -> tuple[Decimal, bool, str]:
    """
    Calcula los días efectivos laborados dentro de una quincena comercial (base 15 días).
    - Si fecha_ingreso cae dentro de la quincena: días desde fecha_ingreso hasta fecha_fin_q (inclusive).
    - Si fecha_egreso cae dentro de la quincena: días desde fecha_inicio_q hasta fecha_egreso (inclusive).
    - Si el empleado estuvo activo toda la quincena: retorna exactamente 15.00 días.
    """
    base = Decimal(str(dias_base_quincena))

    if fecha_ingreso is not None and fecha_ingreso > fecha_fin_q:
        return Decimal("0.00"), True, f"Ingreso posterior a la quincena ({fecha_ingreso.isoformat()})"
    if fecha_egreso is not None and fecha_egreso < fecha_inicio_q:
        return Decimal("0.00"), True, f"Egreso anterior a la quincena ({fecha_egreso.isoformat()})"

    ingreso_en_q = fecha_ingreso is not None and fecha_inicio_q < fecha_ingreso <= fecha_fin_q
    egreso_en_q = fecha_egreso is not None and fecha_inicio_q <= fecha_egreso < fecha_fin_q

    if not ingreso_en_q and not egreso_en_q:
        return _d2(base), False, ""

    eff_inicio = max(fecha_inicio_q, fecha_ingreso) if fecha_ingreso else fecha_inicio_q
    eff_fin = min(fecha_fin_q, fecha_egreso) if fecha_egreso else fecha_fin_q
    if eff_fin < eff_inicio:
        return Decimal("0.00"), True, "Rango de ingreso/egreso fuera de la quincena"

    dias_reales = (eff_fin - eff_inicio).days + 1
    dias_efectivos = min(Decimal(str(dias_reales)), base)

    motivos: list[str] = []
    if ingreso_en_q and fecha_ingreso:
        motivos.append(f"Ingreso el {fecha_ingreso.strftime('%d/%m/%Y')}")
    if egreso_en_q and fecha_egreso:
        motivos.append(f"Egreso el {fecha_egreso.strftime('%d/%m/%Y')}")

    return _d2(dias_efectivos), True, " · ".join(motivos)


def calcular_nomina_quincena(
    *,
    sueldo_base_mensual: Decimal | float,
    bono_mensual: Decimal | float = Decimal("0.00"),
    horas_jornada_diaria: Decimal | float = Decimal("8.00"),
    fecha_inicio_q: date,
    fecha_fin_q: date,
    fecha_ingreso: date | None = None,
    fecha_egreso: date | None = None,
    dias_base_quincena: int = 15,
    dias_laborados_override: Decimal | float | None = None,
    dias_extras: Decimal | float = Decimal("0.00"),
    factor_dia_extra: Decimal | float = Decimal("1.00"),
    horas_extras: Decimal | float = Decimal("0.00"),
    factor_hora_extra: Decimal | float = Decimal("1.50"),
    dias_no_trabajados: Decimal | float = Decimal("0.00"),
    descuento_adelantos_usd: Decimal | float = Decimal("0.00"),
    total_pagado_quincena: Decimal | float = Decimal("0.00"),
) -> dict[str, Any]:
    """
    Motor puro y centralizado de cálculo de nómina quincenal (mes comercial 30 días / quincena 15 días):
      - salario_diario = (sueldo_base_mensual + bono_mensual) / 30
      - salario_hora = salario_diario / horas_jornada_diaria
      - monto_prorrateado = round(salario_diario * dias_laborados_prorrateo, 2)
      - monto_dias_extras = round(dias_extras * salario_diario * factor_dia_extra, 2)
      - monto_horas_extras = round(horas_extras * salario_hora * factor_hora_extra, 2)
      - monto_descuento_faltas = round(dias_no_trabajados * salario_diario, 2)
      - sueldo_bruto_ajustado = max(0, monto_prorrateado + monto_dias_extras + monto_horas_extras - monto_descuento_faltas)
      - sueldo_neto_quincena = max(0, sueldo_bruto_ajustado - descuento_adelantos)
      - faltante_sueldo = max(0, sueldo_bruto_ajustado - total_pagado_quincena)
    """
    sueldo_m = _d2(sueldo_base_mensual)
    bono_m = _d2(bono_mensual)
    base_mensual_total = sueldo_m + bono_m
    horas_j = Decimal(str(horas_jornada_diaria or 8))
    if horas_j <= Decimal("0"):
        horas_j = Decimal("8.00")

    salario_diario_exacto = base_mensual_total / Decimal("30")
    salario_hora_exacto = salario_diario_exacto / horas_j

    dias_auto, es_prorrateado_auto, motivo_auto = calcular_dias_prorrateo_quincena(
        fecha_inicio_q=fecha_inicio_q,
        fecha_fin_q=fecha_fin_q,
        fecha_ingreso=fecha_ingreso,
        fecha_egreso=fecha_egreso,
        dias_base_quincena=dias_base_quincena,
    )

    if dias_laborados_override is not None:
        dias_lab = _d2(dias_laborados_override)
        es_prorrateado = es_prorrateado_auto or (dias_lab != _d2(dias_base_quincena))
        motivo_prorrateo = motivo_auto or ("Ajuste manual de días laborados" if es_prorrateado else "")
    else:
        dias_lab = dias_auto
        es_prorrateado = es_prorrateado_auto
        motivo_prorrateo = motivo_auto

    d_ext = _d2(dias_extras)
    f_d_ext = _d2(factor_dia_extra if factor_dia_extra is not None else Decimal("1.00"))
    h_ext = _d2(horas_extras)
    f_h_ext = _d2(factor_hora_extra if factor_hora_extra is not None else Decimal("1.50"))
    d_faltas = _d2(dias_no_trabajados)
    desc_adelantos = _d2(descuento_adelantos_usd)
    pagado_prev = _d2(total_pagado_quincena)

    monto_prorrateado = (salario_diario_exacto * dias_lab).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    monto_dias_extras = (d_ext * salario_diario_exacto * f_d_ext).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    monto_horas_extras = (h_ext * salario_hora_exacto * f_h_ext).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    monto_descuento_faltas = (d_faltas * salario_diario_exacto).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    sueldo_bruto_ajustado = max(
        Decimal("0.00"),
        (monto_prorrateado + monto_dias_extras + monto_horas_extras - monto_descuento_faltas).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
    )
    sueldo_neto_quincena = max(
        Decimal("0.00"),
        (sueldo_bruto_ajustado - desc_adelantos).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )
    faltante_sueldo = max(
        Decimal("0.00"),
        (sueldo_bruto_ajustado - pagado_prev).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )
    quincena_pagada_completa = sueldo_bruto_ajustado > Decimal("0.00") and faltante_sueldo <= Decimal("0.01")

    return {
        "sueldo_base_mensual": sueldo_m,
        "bono_mensual": bono_m,
        "horas_jornada_diaria": _d2(horas_j),
        "salario_diario_usd": salario_diario_exacto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "salario_hora_usd": salario_hora_exacto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "dias_base_quincena": dias_base_quincena,
        "dias_laborados_prorrateo": dias_lab,
        "es_prorrateado": es_prorrateado,
        "motivo_prorrateo": motivo_prorrateo,
        "dias_extras": d_ext,
        "factor_dia_extra": f_d_ext,
        "horas_extras": h_ext,
        "factor_hora_extra": f_h_ext,
        "dias_no_trabajados": d_faltas,
        "monto_prorrateado_usd": monto_prorrateado,
        "monto_dias_extras_usd": monto_dias_extras,
        "monto_horas_extras_usd": monto_horas_extras,
        "monto_descuento_faltas_usd": monto_descuento_faltas,
        "monto_descuento_adelantos_usd": desc_adelantos,
        "sueldo_bruto_ajustado_usd": sueldo_bruto_ajustado,
        "sueldo_neto_quincena_usd": sueldo_neto_quincena,
        "total_pagado_quincena": pagado_prev,
        "faltante_sueldo": faltante_sueldo,
        "quincena_pagada_completa": quincena_pagada_completa,
    }
