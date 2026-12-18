from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy.orm import Session

from app.modelos_logistica import Equipo
from app.modelos_tabulador import TabuladorPrecioAdicional, TabuladorPrecioCpu

FAMILIAS_PANTALLA_BASE = {"CELERON_PENTIUM", "ATHLON_A_SERIES"}
GENERACIONES_DDR3_INTEL = {"3ra", "4ta", "5ta"}

# Semilla definitiva del Tabulador 2026 (Intel + AMD Ryzen/Athlon · base 8GB RAM · 128GB SSD · 14")
SEMILLA_TABULADOR_CPU_2026: list[tuple[str, str, str, str, str | None, str | None, str]] = [
    # Intel Celeron / Pentium
    ("INTEL", "CELERON_PENTIUM", '13"', '13"', None, "Yoga 11e / Celeron 13\"", "140.00"),
    ("INTEL", "CELERON_PENTIUM", '14"', '14"', None, "Celeron / Pentium 14\"", "150.00"),
    ("INTEL", "CELERON_PENTIUM", '15.6"', '15.6"', None, "Celeron / Pentium 15.6\"", "160.00"),
    # Intel Core i3 (14")
    ("INTEL", "CORE_I3", "3ra", '14"', None, "i3-3xxx", "140.00"),
    ("INTEL", "CORE_I3", "4ta", '14"', None, "i3-4xxx", "140.00"),
    ("INTEL", "CORE_I3", "5ta", '14"', None, "i3-5xxx", "150.00"),
    ("INTEL", "CORE_I3", "6ta", '14"', None, "i3-6xxx", "160.00"),
    ("INTEL", "CORE_I3", "7ma", '14"', None, "i3-7xxx", "170.00"),
    ("INTEL", "CORE_I3", "8va", '14"', None, "i3-8xxx", "190.00"),
    ("INTEL", "CORE_I3", "9na", '14"', None, "i3-9xxx", "250.00"),
    ("INTEL", "CORE_I3", "10ma", '14"', None, "i3-10xxx", "260.00"),
    ("INTEL", "CORE_I3", "11va", '14"', None, "i3-11xxx", "270.00"),
    ("INTEL", "CORE_I3", "12va", '14"', None, "i3-12xxx", "280.00"),
    ("INTEL", "CORE_I3", "13va", '14"', None, "i3-13xxx", "330.00"),
    # Intel Core i5 (14")
    ("INTEL", "CORE_I5", "3ra", '14"', None, "i5-3xxx", "130.00"),
    ("INTEL", "CORE_I5", "4ta", '14"', None, "i5-4xxx", "140.00"),
    ("INTEL", "CORE_I5", "5ta", '14"', None, "i5-5xxx", "170.00"),
    ("INTEL", "CORE_I5", "6ta", '14"', None, "i5-6xxx", "190.00"),
    ("INTEL", "CORE_I5", "7ma", '14"', None, "i5-7xxx", "210.00"),
    ("INTEL", "CORE_I5", "8va", '14"', None, "i5-8xxx", "220.00"),
    ("INTEL", "CORE_I5", "9na", '14"', None, "i5-9xxx", "260.00"),
    ("INTEL", "CORE_I5", "10ma", '14"', None, "i5-10xxx", "280.00"),
    ("INTEL", "CORE_I5", "11va", '14"', None, "i5-11xxx", "320.00"),
    ("INTEL", "CORE_I5", "12va", '14"', None, "i5-12xxx", "340.00"),
    ("INTEL", "CORE_I5", "13va", '14"', None, "i5-13xxx", "350.00"),
    # Intel Core i7 (14")
    ("INTEL", "CORE_I7", "3ra", '14"', None, "i7-3xxx", "170.00"),
    ("INTEL", "CORE_I7", "4ta", '14"', None, "i7-4xxx", "180.00"),
    ("INTEL", "CORE_I7", "5ta", '14"', None, "i7-5xxx", "210.00"),
    ("INTEL", "CORE_I7", "6ta", '14"', None, "i7-6xxx", "220.00"),
    ("INTEL", "CORE_I7", "7ma", '14"', None, "i7-7xxx", "260.00"),
    ("INTEL", "CORE_I7", "8va", '14"', None, "i7-8xxx", "280.00"),
    ("INTEL", "CORE_I7", "9na", '14"', None, "i7-9xxx", "310.00"),
    ("INTEL", "CORE_I7", "10ma", '14"', None, "i7-10xxx", "340.00"),
    ("INTEL", "CORE_I7", "11va", '14"', None, "i7-11xxx", "350.00"),
    ("INTEL", "CORE_I7", "12va", '14"', None, "i7-12xxx", "370.00"),
    ("INTEL", "CORE_I7", "13va", '14"', None, "i7-13xxx", "380.00"),
    # AMD Athlon / A-Series
    ("AMD", "ATHLON_A_SERIES", '13"', '13"', "Celeron / Pentium 13\"", "Athlon / A-Series 13\"", "140.00"),
    ("AMD", "ATHLON_A_SERIES", '14"', '14"', "Celeron / Pentium 14\"", "Athlon / A-Series 14\"", "150.00"),
    ("AMD", "ATHLON_A_SERIES", '15.6"', '15.6"', "Celeron / Pentium 15.6\"", "Athlon / A-Series 15.6\"", "160.00"),
    # AMD Ryzen 3 (14")
    ("AMD", "RYZEN_3", "2000", '14"', "Core i3 8va", "Ryzen 3 2200U / 2300U", "190.00"),
    ("AMD", "RYZEN_3", "3000", '14"', "Core i3 9na", "Ryzen 3 3200U / 3250U", "250.00"),
    ("AMD", "RYZEN_3", "4000", '14"', "Core i3 10ma", "Ryzen 3 4300U", "260.00"),
    ("AMD", "RYZEN_3", "5000", '14"', "Core i3 11va", "Ryzen 3 5300U / 5425U", "270.00"),
    ("AMD", "RYZEN_3", "6000/7020", '14"', "Core i3 12va", "Ryzen 3 7320U / Serie 6000", "280.00"),
    ("AMD", "RYZEN_3", "7000", '14"', "Core i3 13va", "Ryzen 3 7330U / 7335U", "330.00"),
    # AMD Ryzen 5 (14")
    ("AMD", "RYZEN_5", "2000", '14"', "Core i5 8va", "Ryzen 5 2500U", "220.00"),
    ("AMD", "RYZEN_5", "3000", '14"', "Core i5 9na", "Ryzen 5 3500U / PRO 3500U (T495)", "260.00"),
    ("AMD", "RYZEN_5", "4000", '14"', "Core i5 10ma", "Ryzen 5 4500U / 4600H", "280.00"),
    ("AMD", "RYZEN_5", "5000", '14"', "Core i5 11va", "Ryzen 5 5500U / 5600H", "320.00"),
    ("AMD", "RYZEN_5", "6000", '14"', "Core i5 12va", "Ryzen 5 6600U / 6600H", "340.00"),
    ("AMD", "RYZEN_5", "7000", '14"', "Core i5 13va", "Ryzen 5 7530U / 7535HS", "350.00"),
    # AMD Ryzen 7 (14")
    ("AMD", "RYZEN_7", "2000", '14"', "Core i7 8va", "Ryzen 7 2700U", "280.00"),
    ("AMD", "RYZEN_7", "3000", '14"', "Core i7 9na", "Ryzen 7 3700U", "310.00"),
    ("AMD", "RYZEN_7", "4000", '14"', "Core i7 10ma", "Ryzen 7 4700U / 4800H", "340.00"),
    ("AMD", "RYZEN_7", "5000", '14"', "Core i7 11va", "Ryzen 7 5700U / 5800H", "350.00"),
    ("AMD", "RYZEN_7", "6000", '14"', "Core i7 12va", "Ryzen 7 6800U / 6800H", "370.00"),
    ("AMD", "RYZEN_7", "7000", '14"', "Core i7 13va", "Ryzen 7 7730U / 7840HS", "380.00"),
]


def _q2(valor: Decimal | float | int | str) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def asegurar_semilla_tabulador(bd: Session) -> None:
    """Siembra de forma 100% idempotente el Tabulador 2026 (CPU + Adicionales) sin sobrescribir ediciones."""
    existentes = {
        (r.marca_cpu, r.familia, r.generacion_serie, r.pantalla_base)
        for r in bd.query(TabuladorPrecioCpu).all()
    }
    cambios = False
    for marca, fam, gen, pant, eq_intel, ej, precio in SEMILLA_TABULADOR_CPU_2026:
        clave = (marca, fam, gen, pant)
        if clave not in existentes:
            bd.add(
                TabuladorPrecioCpu(
                    marca_cpu=marca,
                    familia=fam,
                    generacion_serie=gen,
                    pantalla_base=pant,
                    equivalente_intel=eq_intel,
                    ejemplos=ej,
                    precio_base_usd=Decimal(precio),
                    activo=True,
                )
            )
            cambios = True

    adic = bd.query(TabuladorPrecioAdicional).first()
    if adic is None:
        bd.add(TabuladorPrecioAdicional())
        cambios = True

    if cambios:
        bd.commit()


def obtener_adicionales(bd: Session) -> TabuladorPrecioAdicional:
    adic = bd.query(TabuladorPrecioAdicional).first()
    if adic is None:
        asegurar_semilla_tabulador(bd)
        adic = bd.query(TabuladorPrecioAdicional).first()
    assert adic is not None
    return adic


def detectar_serie_h(procesador_texto: str | None) -> bool:
    """Detecta automáticamente procesadores de alto rendimiento terminados en H, HQ o HK (ej. i7-10750H, Ryzen 5 5600H)."""
    if not procesador_texto:
        return False
    return bool(re.search(r"\d{3,5}\s*(?:HQ|HK|H)\b", procesador_texto.strip(), flags=re.IGNORECASE))


def normalizar_pantalla(pantalla: str | None) -> str:
    txt = (pantalla or '14"').strip().replace("''", '"').replace("”", '"').replace(" ", "")
    if not txt:
        return '14"'
    if txt in ("12.5", '12.5"', "12,5", '12,5"'):
        return '12.5"'
    if txt in ("13", '13"', "13.3", '13.3"'):
        return '13"'
    if txt in ("14", '14"'):
        return '14"'
    if txt in ("15", "15.6", '15.6"', "15,6", '15,6"'):
        return '15.6"'
    if txt in ("17", "17.3", '17.3"', "17,3", '17,3"'):
        return '17.3"'
    return txt if txt.endswith('"') else f'{txt}"'


def calcular_precio_tabulador(
    bd: Session,
    *,
    marca_cpu: str,
    familia_cpu: str,
    generacion_cpu: str,
    ram_gb: int = 8,
    tipo_ram: str | None = None,
    ssd_gb: int = 128,
    pantalla_pulgadas: str = '14"',
    es_serie_h: bool = False,
    es_tactil: bool = False,
    tiene_grafica_dedicada: bool = False,
    procesador_texto: str | None = None,
) -> dict[str, Any]:
    """
    Calcula el precio oficial del Tabulador 2026 con desglose completo.
    Fórmula:
      precio_base_cpu
      + adicional_ssd
      + max(0, (ram_gb - 8) / 8) * tarifa_bloque_8gb
      + adicional_pantalla (0 si la familia ya cotiza por pantalla base 13"/14"/15.6")
      + (procesador_serie_h if es_serie_h else 0)
      + (pantalla_tactil if es_tactil else 0)
      + (grafica_dedicada if tiene_grafica_dedicada else 0)
    """
    asegurar_semilla_tabulador(bd)
    adic = obtener_adicionales(bd)

    marca_norm = (marca_cpu or "").strip().upper()
    fam_norm = (familia_cpu or "").strip().upper()
    gen_norm = (generacion_cpu or "").strip()
    pant_norm = normalizar_pantalla(pantalla_pulgadas)

    # Detección automática de Serie H si viene texto del procesador
    serie_h_efectiva = bool(es_serie_h) or detectar_serie_h(procesador_texto)

    # Buscar fila en tabulador_precios_cpu
    q = bd.query(TabuladorPrecioCpu).filter(
        TabuladorPrecioCpu.marca_cpu == marca_norm,
        TabuladorPrecioCpu.familia == fam_norm,
        TabuladorPrecioCpu.activo.is_(True),
    )
    if fam_norm in FAMILIAS_PANTALLA_BASE:
        pant_lookup = pant_norm if pant_norm in ('13"', '14"', '15.6"') else '14"'
        fila_cpu = q.filter(TabuladorPrecioCpu.pantalla_base == pant_lookup).first()
        if fila_cpu is None and gen_norm:
            fila_cpu = q.filter(TabuladorPrecioCpu.generacion_serie == gen_norm).first()
    else:
        fila_cpu = q.filter(TabuladorPrecioCpu.generacion_serie == gen_norm).first()

    if fila_cpu is None:
        return {
            "encontrado": False,
            "precio_tabulador_usd": None,
            "es_serie_h": serie_h_efectiva,
            "desglose": {},
            "mensaje": f"No se encontró tarifa base para {marca_norm} {fam_norm} {gen_norm or pant_norm}.",
        }

    precio_base = _q2(fila_cpu.precio_base_usd)

    # 1. Adicional SSD
    ssd_val = int(ssd_gb or 128)
    if ssd_val <= 128:
        adicional_ssd = _q2(adic.ssd_128)
    elif ssd_val <= 256:
        adicional_ssd = _q2(adic.ssd_256)
    elif ssd_val <= 512:
        adicional_ssd = _q2(adic.ssd_480_512)
    else:
        adicional_ssd = _q2(adic.ssd_1tb)

    # 2. Adicional RAM por bloques de 8GB sobre base 8GB
    tipo_ram_efectivo = (tipo_ram or "").strip().upper()
    if tipo_ram_efectivo not in ("DDR3", "DDR4"):
        tipo_ram_efectivo = (
            "DDR3"
            if (marca_norm == "INTEL" and gen_norm in GENERACIONES_DDR3_INTEL)
            else "DDR4"
        )
    tarifa_ram = _q2(adic.ram_bloque_8gb_ddr3 if tipo_ram_efectivo == "DDR3" else adic.ram_bloque_8gb_ddr4)
    ram_val = max(0, int(ram_gb or 8))
    bloques_extra = max(Decimal("0"), Decimal(ram_val - 8) / Decimal("8"))
    adicional_ram = _q2(bloques_extra * tarifa_ram)

    # 3. Adicional Pantalla (evitar doble cobro si familia ya incluye 13"/14"/15.6")
    if fam_norm in FAMILIAS_PANTALLA_BASE and pant_norm in ('13"', '14"', '15.6"'):
        adicional_pantalla = Decimal("0.00")
    elif pant_norm == '12.5"':
        adicional_pantalla = _q2(adic.pantalla_12_5)
    elif pant_norm == '13"':
        adicional_pantalla = _q2(adic.pantalla_13)
    elif pant_norm == '14"':
        adicional_pantalla = _q2(adic.pantalla_14)
    elif pant_norm == '15.6"':
        adicional_pantalla = _q2(adic.pantalla_15_6)
    elif pant_norm == '17.3"':
        adicional_pantalla = _q2(adic.pantalla_17_3)
    else:
        adicional_pantalla = Decimal("0.00")

    # 4. Acumulables: Serie H, Táctil, Gráfica Dedicada
    adicional_serie_h = _q2(adic.procesador_serie_h) if serie_h_efectiva else Decimal("0.00")
    adicional_tactil = _q2(adic.pantalla_tactil) if es_tactil else Decimal("0.00")
    adicional_grafica = _q2(adic.grafica_dedicada) if tiene_grafica_dedicada else Decimal("0.00")

    total = _q2(
        precio_base
        + adicional_ssd
        + adicional_ram
        + adicional_pantalla
        + adicional_serie_h
        + adicional_tactil
        + adicional_grafica
    )

    return {
        "encontrado": True,
        "cpu_id": fila_cpu.id,
        "marca_cpu": marca_norm,
        "familia_cpu": fam_norm,
        "generacion_cpu": fila_cpu.generacion_serie,
        "tipo_ram": tipo_ram_efectivo,
        "pantalla_pulgadas": pant_norm,
        "es_serie_h": serie_h_efectiva,
        "precio_tabulador_usd": float(total),
        "desglose": {
            "precio_base_cpu": float(precio_base),
            "adicional_ssd": float(adicional_ssd),
            "adicional_ram": float(adicional_ram),
            "adicional_pantalla": float(adicional_pantalla),
            "adicional_serie_h": float(adicional_serie_h),
            "adicional_tactil": float(adicional_tactil),
            "adicional_grafica": float(adicional_grafica),
        },
    }


def evaluar_alerta_margen(
    precio_venta_usd: Decimal | float | None,
    costo_total_usd: Decimal | float | None,
    umbral_alerta_margen_pct: Decimal | float = Decimal("15.00"),
) -> tuple[str | None, bool, float | None]:
    """
    Evalúa la alerta pasiva de costo/margen (NUNCA bloquea).
    Devuelve (tipo_alerta: 'BAJO_COSTO'|'MARGEN_BAJO'|None, alerta_activa: bool, margen_pct: float|None).
    """
    pv = _q2(precio_venta_usd or 0)
    ct = _q2(costo_total_usd or 0)
    umbral = _q2(umbral_alerta_margen_pct or 15)
    if pv <= 0 or ct <= 0:
        return None, False, None
    margen_pct = float(((pv - ct) / pv * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    if pv <= ct:
        return "BAJO_COSTO", True, margen_pct
    if Decimal(str(margen_pct)) < umbral:
        return "MARGEN_BAJO", True, margen_pct
    return None, False, margen_pct


def calcular_costo_total_equipo(equipo: Equipo) -> Decimal:
    """Calcula el costo total real del equipo (compra + flete + repuestos taller + preparación)."""
    suma = _q2(
        Decimal(equipo.costo_compra_usd or 0)
        + Decimal(equipo.costo_flete_usd or 0)
        + Decimal(equipo.costo_taller_usd or 0)
        + Decimal(equipo.comision_preparacion_usd or 0)
    )
    if suma > 0:
        return suma
    return _q2(equipo.costo_final_usd or 0)


def aplicar_tabulador_a_equipo(bd: Session, equipo: Equipo) -> dict[str, Any]:
    """
    Recalcula `precio_tabulador_usd` para el equipo usando sus specs estructuradas:
    - Si `precio_personalizado == False`, asigna automáticamente `precio_promo_usd = precio_tabulador_usd`.
    - Si `precio_personalizado == True`, conserva el precio manual y solo actualiza `precio_tabulador_usd`.
    - Evalúa siempre la alerta pasiva `alerta_margen_bajo` sin bloquear.
    """
    adic = obtener_adicionales(bd)
    res_calc: dict[str, Any] = {"encontrado": False, "precio_tabulador_usd": None, "desglose": {}}

    if equipo.marca_cpu and equipo.familia_cpu and (
        equipo.generacion_cpu or equipo.familia_cpu in FAMILIAS_PANTALLA_BASE
    ):
        res_calc = calcular_precio_tabulador(
            bd,
            marca_cpu=equipo.marca_cpu,
            familia_cpu=equipo.familia_cpu,
            generacion_cpu=equipo.generacion_cpu or equipo.pantalla_pulgadas or '14"',
            ram_gb=int(equipo.ram_gb or 8),
            tipo_ram=equipo.tipo_ram or None,
            ssd_gb=int(equipo.ssd_gb or 128),
            pantalla_pulgadas=equipo.pantalla_pulgadas or '14"',
            es_serie_h=bool(equipo.es_serie_h),
            es_tactil=bool(equipo.es_tactil),
            tiene_grafica_dedicada=bool(equipo.tiene_grafica_dedicada),
            procesador_texto=equipo.procesador or None,
        )
        if res_calc["encontrado"] and res_calc["precio_tabulador_usd"] is not None:
            equipo.es_serie_h = bool(res_calc["es_serie_h"])
            equipo.tipo_ram = str(res_calc["tipo_ram"])
            equipo.pantalla_pulgadas = str(res_calc["pantalla_pulgadas"])
            equipo.precio_tabulador_usd = _q2(res_calc["precio_tabulador_usd"])
            if not bool(equipo.precio_personalizado):
                equipo.precio_promo_usd = equipo.precio_tabulador_usd

    costo_total = calcular_costo_total_equipo(equipo)
    tipo_alerta, alerta_activa, margen_pct = evaluar_alerta_margen(
        equipo.precio_promo_usd,
        costo_total,
        adic.umbral_alerta_margen_pct,
    )
    equipo.alerta_margen_bajo = alerta_activa
    res_calc["tipo_alerta_margen"] = tipo_alerta
    res_calc["alerta_margen_bajo"] = alerta_activa
    res_calc["margen_bruto_pct"] = margen_pct
    res_calc["costo_total_usd"] = float(costo_total)
    return res_calc


_MAPA_GEN_INTEL = {
    3: "3ra",
    4: "4ta",
    5: "5ta",
    6: "6ta",
    7: "7ma",
    8: "8va",
    9: "9na",
    10: "10ma",
    11: "11va",
    12: "12va",
    13: "13va",
}


def _inferir_cpu(texto_cpu: str) -> tuple[str | None, str | None, str | None]:
    txt = (texto_cpu or "").strip()
    if not txt:
        return None, None, None
    up = txt.upper()

    # 1. Intel Core i3 / i5 / i7
    m_core = re.search(r"\bI([357])[\s\-]+(\d{4,5})([A-Z0-9]*)", up)
    if m_core:
        fam = f"CORE_I{m_core.group(1)}"
        num_str = m_core.group(2)
        if len(num_str) == 5 or num_str.startswith(("10", "11", "12", "13")):
            gen_num = int(num_str[:2])
        else:
            gen_num = int(num_str[0])
        gen = _MAPA_GEN_INTEL.get(gen_num)
        return "INTEL", fam, gen

    # Intel Core con generación explícita sin código (ej. "11th Gen Intel Core i5")
    m_core_gen = re.search(r"\bI([357])\b", up)
    if m_core_gen and ("INTEL" in up or "CORE" in up):
        fam = f"CORE_I{m_core_gen.group(1)}"
        m_gen = re.search(r"\b(1[0-3]|[3-9])\s*(?:TH|RD|ND|ST|RA|TA|MA|VA|NA)\b", up)
        gen = _MAPA_GEN_INTEL.get(int(m_gen.group(1))) if m_gen else None
        return "INTEL", fam, gen

    # 2. Intel Celeron / Pentium
    if "CELERON" in up or "PENTIUM" in up or re.search(r"\bINTEL\b.*\b[NJ]\d{4}\b", up):
        return "INTEL", "CELERON_PENTIUM", None

    # 3. AMD Ryzen 3 / 5 / 7 (incluye PRO)
    m_ryzen = re.search(r"RYZEN\s*([357])(?:\s+PRO)?[\s\-]+(\d{4})[A-Z0-9]*", up)
    if m_ryzen:
        serie_fam = f"RYZEN_{m_ryzen.group(1)}"
        modelo_num = int(m_ryzen.group(2))
        digito = modelo_num // 1000
        if serie_fam == "RYZEN_3" and (digito == 6 or modelo_num in (7020, 7320)):
            gen = "6000/7020"
        elif digito in (2, 3, 4, 5, 6, 7):
            gen = f"{digito}000"
        else:
            gen = None
        return "AMD", serie_fam, gen

    # 4. AMD Athlon / A-Series / E-Series
    if (
        "ATHLON" in up
        or re.search(r"\bAMD\b.*\b(?:A(?:4|6|8|9|10|12)|E[12])[\-\s]?\d{3,4}", up)
        or re.search(r"\b(?:A(?:4|6|8|9|10|12)|E[12])\-\d{4}\b", up)
    ):
        return "AMD", "ATHLON_A_SERIES", None

    return None, None, None


def _inferir_ram(ram_texto: str, configuracion: str) -> tuple[int | None, str | None]:
    txt = (ram_texto or "").strip()
    tipo_ram: str | None = None
    up = f"{txt} {configuracion or ''}".upper()
    if "DDR3" in up:
        tipo_ram = "DDR3"
    elif "DDR4" in up or "DDR5" in up or "LPDDR4" in up:
        tipo_ram = "DDR4"
    else:
        m_mhz = re.search(r"(\d{3,4})\s*MHZ", up)
        if m_mhz:
            mhz = int(m_mhz.group(1))
            if 1000 <= mhz <= 1866:
                tipo_ram = "DDR3"
            elif mhz >= 2133:
                tipo_ram = "DDR4"

    # Prioridad 1: "(X GB Total)" en ram_detectada
    m_tot = re.search(r"\(\s*(\d+)\s*GB\s*TOTAL\s*\)", txt, flags=re.IGNORECASE)
    if m_tot:
        return int(m_tot.group(1)), tipo_ram

    # Prioridad 2: módulos explícitos en ram_detectada
    mods = re.findall(r"(\d+)\s*GB", txt, flags=re.IGNORECASE)
    if mods:
        vals = [int(x) for x in mods if 1 <= int(x) <= 128]
        if vals:
            return sum(vals) if len(vals) <= 4 and "+" in txt else max(vals), tipo_ram

    # Prioridad 3: configuracion (ej. "8GB RAM / 256GB SSD")
    m_cfg = re.search(r"(\d+)\s*GB\s*(?:DDR[345]\s*)?RAM\b", configuracion or "", flags=re.IGNORECASE)
    if m_cfg:
        return int(m_cfg.group(1)), tipo_ram

    return None, tipo_ram


def _inferir_ssd(disco_texto: str, configuracion: str) -> int | None:
    def _a_escalon(gb: int) -> int:
        if gb <= 145:
            return 128
        if gb <= 300:
            return 256
        if gb <= 600:
            return 512
        return 1000

    txt = (disco_texto or "").strip()
    if txt:
        segmentos = [s.strip() for s in txt.split("|") if s.strip()]
        internos = [
            s
            for s in segmentos
            if not re.search(
                r"\b(USB|JMICRON|EXTERNAL|MASS\s*STORAGE|FLASH|PENDRIVE|SD\s*CARD)\b",
                s,
                flags=re.IGNORECASE,
            )
        ]
        # Si hay varios y alguno es SCSI junto a SATA/NVMe/SSD, preferir no-SCSI
        no_scsi = [s for s in internos if "SCSI" not in s.upper()]
        candidatos = no_scsi or internos or segmentos
        capacidades: list[int] = []
        for seg in candidatos:
            m_paren_tb = re.search(r"\(\s*(\d+(?:\.\d+)?)\s*TB\s*\)", seg, flags=re.IGNORECASE)
            if m_paren_tb:
                capacidades.append(int(round(float(m_paren_tb.group(1)) * 1000)))
                continue
            m_paren_gb = re.search(r"\(\s*(\d+)\s*GB\s*\)", seg, flags=re.IGNORECASE)
            if m_paren_gb and int(m_paren_gb.group(1)) >= 60:
                capacidades.append(int(m_paren_gb.group(1)))
                continue
            m_tb = re.search(r"\b(\d+(?:\.\d+)?)\s*TB\b", seg, flags=re.IGNORECASE)
            if m_tb:
                capacidades.append(int(round(float(m_tb.group(1)) * 1000)))
                continue
            gbs = [int(x) for x in re.findall(r"\b(\d+)\s*GB\b", seg, flags=re.IGNORECASE) if int(x) >= 60]
            if gbs:
                capacidades.append(max(gbs))
        if capacidades:
            return _a_escalon(max(capacidades))

    m_cfg_tb = re.search(r"(\d+)\s*TB\s*(?:SSD|NVME|M\.2)?", configuracion or "", flags=re.IGNORECASE)
    if m_cfg_tb:
        return 1000
    m_cfg = re.search(r"(120|128|240|250|256|480|500|512|1000)\s*GB", configuracion or "", flags=re.IGNORECASE)
    if m_cfg:
        return _a_escalon(int(m_cfg.group(1)))

    return None


def _inferir_pantalla(modelo: str, configuracion: str) -> str:
    up = f"{modelo or ''} {configuracion or ''}".upper()
    if re.search(r'17\.3|17"|INSPIRON\s*5748|\b5748\b', up):
        return '17.3"'
    if re.search(
        r'15\.6|15"|15U|ZBOOK\s*15|V330[\-\s]*15|\bV15\b|'
        r'\b(?:650|450|455|250|255|3510|3520|3570|3580|3590|5559|5580|5590|E560|E570|E580|T560|T570|T580|L560|L580)\b',
        up,
    ):
        return '15.6"'
    if re.search(r'12\.5|\b(?:E?7240|E?7250|E?7270|7280|7290|X240|X250|X260|X270|X280)\b', up):
        return '12.5"'
    if re.search(r'13\.3|13"|\b(?:3380|3390|5300|5310|5320|7390|X390|X395|X13)\b', up):
        return '13"'
    return '14"'


def _inferir_gpu_dedicada(gpu_texto: str) -> bool:
    txt = (gpu_texto or "").strip()
    if not txt:
        return False
    for seg in txt.split("|"):
        up = seg.strip().upper()
        if not up:
            continue
        if any(
            kw in up
            for kw in (
                "NVIDIA",
                "GEFORCE",
                "QUADRO",
                "RTX",
                "GTX",
                "FIREPRO",
                "RADEON PRO",
                "RADEON RX",
                "RADEON R7 M",
                "RADEON R5 M",
                "RADEON 530",
                "RADEON 520",
            )
        ):
            return True
        if re.search(r"\bMX\s*[1-5]\d{2}\b", up):
            return True
    return False


def poblar_y_aplicar_tabulador_a_equipo(
    bd: Session,
    equipo: Equipo,
    *,
    sobrescribir_specs: bool = False,
) -> dict[str, Any]:
    """
    Extrae automáticamente las specs estructuradas del Tabulador 2026 desde los campos de
    diagnóstico de taller (`procesador`, `ram_detectada`, `disco_detectado`, `gpu_video`,
    `modelo`, `configuracion`) y ejecuta `aplicar_tabulador_a_equipo(bd, equipo)`.
    Nunca sobrescribe un precio manual (`precio_personalizado == True`).
    """
    texto_cpu = f"{equipo.procesador or ''} {equipo.configuracion or ''}".strip()
    marca_cpu, familia_cpu, generacion_cpu = _inferir_cpu(texto_cpu)
    ram_gb, tipo_ram = _inferir_ram(equipo.ram_detectada or "", equipo.configuracion or "")
    ssd_gb = _inferir_ssd(equipo.disco_detectado or "", equipo.configuracion or "")
    pantalla = _inferir_pantalla(equipo.modelo or "", equipo.configuracion or "")
    gpu_ded = _inferir_gpu_dedicada(equipo.gpu_video or "")

    if marca_cpu and (sobrescribir_specs or not equipo.marca_cpu):
        equipo.marca_cpu = marca_cpu
    if familia_cpu and (sobrescribir_specs or not equipo.familia_cpu):
        equipo.familia_cpu = familia_cpu
    if generacion_cpu and (sobrescribir_specs or not equipo.generacion_cpu):
        equipo.generacion_cpu = generacion_cpu
    if ram_gb is not None and (sobrescribir_specs or not equipo.ram_gb):
        equipo.ram_gb = ram_gb
    if tipo_ram and (sobrescribir_specs or not equipo.tipo_ram):
        equipo.tipo_ram = tipo_ram
    if ssd_gb is not None and (sobrescribir_specs or not equipo.ssd_gb):
        equipo.ssd_gb = ssd_gb
    if pantalla and (
        sobrescribir_specs
        or not equipo.pantalla_pulgadas
        or (equipo.pantalla_pulgadas == '14"' and pantalla != '14"' and not equipo.precio_tabulador_usd)
    ):
        equipo.pantalla_pulgadas = pantalla
    if gpu_ded and (sobrescribir_specs or not equipo.tiene_grafica_dedicada):
        equipo.tiene_grafica_dedicada = True
    if detectar_serie_h(equipo.procesador):
        equipo.es_serie_h = True

    return aplicar_tabulador_a_equipo(bd, equipo)
