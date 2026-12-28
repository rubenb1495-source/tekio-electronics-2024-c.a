from __future__ import annotations

import json
import os
import re
import ssl
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.configuracion import configuracion
from app.modelos import OrigenTasa, TasaDiaria
from app.rutas.tasas import obtener_fecha_hoy, obtener_ultimo_recargo


URL_BCV_OFICIAL = "https://www.bcv.org.ve/"
URL_DOLARAPI_VE = "https://ve.dolarapi.com/v1/dolares"
URL_DOLARAPI_EUR_VE = "https://ve.dolarapi.com/v1/euros/oficial"
HORAS_REFRESCO_AUTO = 4
ALERTA_VERIFICAR_PROXIMO_HABIL = "Verificar tasa BCV del próximo día hábil"

_DIAS_SEMANA_CORTO = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")

# Feriados bancarios / nacionales fijos de Venezuela (mes, día)
FERIADOS_FIJOS_VE: set[tuple[int, int]] = {
    (1, 1),    # Año Nuevo
    (4, 19),   # Declaración de la Independencia
    (5, 1),    # Día del Trabajador
    (6, 24),   # Batalla de Carabobo
    (7, 5),    # Día de la Independencia
    (7, 24),   # Natalicio del Libertador
    (10, 12),  # Día de la Resistencia Indígena
    (12, 24),  # Víspera de Navidad (bancario)
    (12, 25),  # Navidad
    (12, 31),  # Fin de Año (bancario)
}

# Feriados bancarios móviles / lunes bancarios conocidos de Venezuela (SUDEBAN)
FERIADOS_MOVILES_VE: set[date] = {
    # 2025
    date(2025, 1, 6), date(2025, 3, 3), date(2025, 3, 4), date(2025, 4, 17),
    date(2025, 4, 18), date(2025, 5, 26), date(2025, 6, 16), date(2025, 6, 23),
    date(2025, 8, 18), date(2025, 9, 15), date(2025, 10, 27), date(2025, 11, 24),
    date(2025, 12, 8),
    # 2026
    date(2026, 1, 12), date(2026, 2, 16), date(2026, 2, 17), date(2026, 3, 23),
    date(2026, 4, 2), date(2026, 4, 3), date(2026, 5, 18), date(2026, 6, 8),
    date(2026, 6, 15), date(2026, 6, 29), date(2026, 8, 17), date(2026, 9, 14),
    date(2026, 10, 26), date(2026, 11, 2), date(2026, 11, 23), date(2026, 12, 7),
    # 2027
    date(2027, 1, 11), date(2027, 2, 8), date(2027, 2, 9), date(2027, 3, 25),
    date(2027, 3, 26), date(2027, 5, 10), date(2027, 5, 31), date(2027, 6, 28),
    date(2027, 8, 16), date(2027, 9, 13), date(2027, 11, 1), date(2027, 12, 6),
}


def _obtener_feriados_extra_env() -> set[date]:
    raw = os.getenv("FERIADOS_BANCARIOS_VE", "").strip()
    if not raw:
        return set()
    res: set[date] = set()
    for token in raw.split(","):
        t = token.strip()
        if not t:
            continue
        try:
            res.add(date.fromisoformat(t))
        except ValueError:
            continue
    return res


def es_fin_de_semana(fecha: date) -> bool:
    """True si es sábado (5) o domingo (6)."""
    return fecha.weekday() >= 5


def es_feriado_bancario_ve(fecha: date, feriados: set[date] | None = None) -> bool:
    if feriados is not None:
        return fecha in feriados
    if (fecha.month, fecha.day) in FERIADOS_FIJOS_VE:
        return True
    if fecha in FERIADOS_MOVILES_VE:
        return True
    if fecha in _obtener_feriados_extra_env():
        return True
    return False


def es_dia_habil_bancario(fecha: date, feriados: set[date] | None = None) -> bool:
    """Lunes a viernes que no sea feriado bancario en Venezuela."""
    return fecha.weekday() < 5 and not es_feriado_bancario_ve(fecha, feriados=feriados)


def obtener_fecha_valor_bcv_esperada(
    fecha_operacion: date,
    feriados: set[date] | None = None,
) -> date:
    """
    Regla oficial BCV Venezuela (America/Caracas):
    - Lunes a Viernes hábil: usa la tasa oficial vigente de ese mismo día (`fecha_operacion`).
    - A partir del Sábado (00:00) y todo el Domingo (o día no hábil):
      avanza hasta el próximo día hábil bancario (lunes, o martes si el lunes es feriado).
    """
    if es_dia_habil_bancario(fecha_operacion, feriados=feriados):
        return fecha_operacion
    cursor = fecha_operacion + timedelta(days=1)
    for _ in range(15):
        if es_dia_habil_bancario(cursor, feriados=feriados):
            return cursor
        cursor += timedelta(days=1)
    return cursor


def formatear_etiqueta_vigencia_bcv(
    fecha_operacion: date,
    fecha_valor_bcv: date | None,
) -> str | None:
    """
    Devuelve la etiqueta visible para UI/WhatsApp cuando se aplica tasa del próximo día hábil
    (ej. 'Próximo día hábil: Lun 30/11'). En días hábiles normales devuelve None.
    """
    if fecha_valor_bcv is None:
        return None
    if es_fin_de_semana(fecha_operacion) or fecha_valor_bcv > fecha_operacion:
        dia_txt = _DIAS_SEMANA_CORTO[fecha_valor_bcv.weekday()]
        return f"Próximo día hábil: {dia_txt} {fecha_valor_bcv.strftime('%d/%m')}"
    return None


def _a_decimal_4(valor: Any) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _parsear_fecha_api(valor: Any) -> date | None:
    if not valor:
        return None
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    txt = str(valor).strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(ZoneInfo(configuracion.ZONA_HORARIA))
        return dt.date()
    except Exception:
        try:
            return date.fromisoformat(txt[:10])
        except Exception:
            return None


def consultar_dolarapi_venezuela(timeout: float = 5.0) -> tuple[Decimal, Decimal, str]:
    """
    Consulta la API pública ve.dolarapi.com/v1/dolares (timeout 5s) y devuelve
    (tasa_bcv, tasa_usdt, fuente). Lanza excepción si no responde o datos inválidos.
    """
    req = urllib.request.Request(
        URL_DOLARAPI_VE,
        headers={"Accept": "application/json", "User-Agent": "TekioAdmin/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        datos = json.loads(raw)

    if not isinstance(datos, list):
        raise ValueError("Respuesta inesperada de ve.dolarapi.com")

    tasa_bcv = Decimal("0")
    tasa_usdt = Decimal("0")

    for entrada in datos:
        if not isinstance(entrada, dict):
            continue
        fuente_item = str(entrada.get("fuente") or "").strip().lower()
        nombre_item = str(entrada.get("nombre") or "").strip().lower()
        promedio = entrada.get("promedio")
        if promedio is None:
            continue
        try:
            valor = _a_decimal_4(promedio)
        except Exception:
            continue
        if valor <= 0:
            continue

        if fuente_item == "oficial" or "oficial" in nombre_item or "bcv" in nombre_item:
            tasa_bcv = valor
        elif fuente_item == "paralelo" or "paralelo" in nombre_item or "usdt" in nombre_item:
            tasa_usdt = valor

    if tasa_bcv <= 0:
        raise ValueError("No se obtuvo tasa BCV válida desde ve.dolarapi.com")
    if tasa_usdt <= 0:
        tasa_usdt = tasa_bcv

    return tasa_bcv, tasa_usdt, "ve.dolarapi.com"


_MESES_ES: dict[str, int] = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


def _parsear_fecha_espanol_bcv(texto: str) -> date | None:
    """Parsea fechas como 'Martes, 15 Diciembre 2026' publicadas en bcv.org.ve."""
    m = re.search(
        r"(\d{1,2})\s+(?:de\s+)?([a-záéíóúñ]+)\s+(?:de\s+)?(\d{4})",
        (texto or "").strip().lower(),
        flags=re.IGNORECASE,
    )
    if not m:
        return None
    dia = int(m.group(1))
    mes = _MESES_ES.get(m.group(2).strip())
    anio = int(m.group(3))
    if not mes:
        return None
    try:
        return date(anio, mes, dia)
    except ValueError:
        return None


def consultar_bcv_oficial_directo(timeout: float = 12.0) -> tuple[Decimal, date | None]:
    """
    Consulta directamente la página oficial del Banco Central de Venezuela (bcv.org.ve)
    extrayendo la tasa oficial USD y la fecha valor publicada (atributo `content="YYYY-MM-DD"`
    o texto en español como `Martes, 15 Diciembre 2026`).
    """
    req = urllib.request.Request(
        URL_BCV_OFICIAL,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        },
    )
    html = ""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except Exception:
        # El certificado raíz de bcv.org.ve suele fallar en algunos contenedores Linux/Vercel
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            html = resp.read().decode("utf-8", errors="replace")

    m_usd = re.search(
        r'id=["\']dolar["\'].*?<strong[^>]*>\s*([0-9.,]+)\s*</strong>',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not m_usd:
        raise ValueError("No se encontró el bloque de tasa USD en bcv.org.ve")

    raw_val = m_usd.group(1).strip().replace(".", "").replace(",", ".")
    tasa_bcv = _a_decimal_4(raw_val)
    if tasa_bcv <= 0:
        raise ValueError("Tasa BCV inválida desde bcv.org.ve")

    fecha_valor: date | None = None
    m_fecha = re.search(
        r'class=["\'][^"\']*date-display-single[^"\']*["\'][^>]*content=["\'](\d{4}-\d{2}-\d{2})',
        html,
        flags=re.IGNORECASE,
    )
    if m_fecha:
        try:
            fecha_valor = date.fromisoformat(m_fecha.group(1))
        except ValueError:
            fecha_valor = None

    if fecha_valor is None:
        m_fecha_txt = re.search(
            r'class=["\'][^"\']*date-display-single[^"\']*["\'][^>]*>\s*([^<]+?)\s*<',
            html,
            flags=re.IGNORECASE,
        )
        if m_fecha_txt:
            fecha_valor = _parsear_fecha_espanol_bcv(m_fecha_txt.group(1))

    return tasa_bcv, fecha_valor


def consultar_bcv_euro_oficial(timeout: float = 8.0) -> Decimal | None:
    """Consulta la tasa oficial EUR del BCV (bcv.org.ve #euro o fallback ve.dolarapi.com/v1/euros/oficial)."""
    try:
        req = urllib.request.Request(
            URL_BCV_OFICIAL,
            headers={
                "Accept": "text/html,application/xhtml+xml",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                html = resp.read().decode("utf-8", errors="replace")
        except Exception:
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                html = resp.read().decode("utf-8", errors="replace")
        m_eur = re.search(
            r'id=["\']euro["\'].*?<strong[^>]*>\s*([0-9.,]+)\s*</strong>',
            html,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if m_eur:
            val = _a_decimal_4(m_eur.group(1).strip().replace(".", "").replace(",", "."))
            if val > 0:
                return val
    except Exception:
        pass
    try:
        req2 = urllib.request.Request(
            URL_DOLARAPI_EUR_VE,
            headers={"Accept": "application/json", "User-Agent": "TekioAdmin/1.0"},
        )
        with urllib.request.urlopen(req2, timeout=min(timeout, 5.0)) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("promedio"):
            val = _a_decimal_4(data["promedio"])
            if val > 0:
                return val
    except Exception:
        pass
    return None


def consultar_fuente_bcv_con_fecha_valor(
    timeout: float = 12.0,
) -> tuple[Decimal, Decimal, str, date | None]:
    """
    Obtiene Tasa BCV (priorizando consulta directa a bcv.org.ve con su fecha_valor oficial)
    y Tasa USDT vigente desde ve.dolarapi.com. Mantiene 100% compatibilidad con mocks
    unitarios de `consultar_dolarapi_venezuela`.
    """
    bcv_directo: Decimal | None = None
    fv_directo: date | None = None
    try:
        bcv_directo, fv_directo = consultar_bcv_oficial_directo(timeout=timeout)
    except Exception:
        bcv_directo = None
        fv_directo = None

    try:
        res = consultar_dolarapi_venezuela(timeout=timeout)
        if isinstance(res, tuple) and len(res) >= 4:
            bcv_api, usdt_api, fuente_api, fv_api = res[0], res[1], str(res[2]), _parsear_fecha_api(res[3])
        else:
            bcv_api, usdt_api, fuente_api, fv_api = res[0], res[1], str(res[2]), None
    except Exception:
        if bcv_directo is not None:
            return bcv_directo, bcv_directo, "bcv.org.ve", fv_directo
        raise

    if bcv_directo is not None:
        return bcv_directo, usdt_api, "bcv.org.ve+dolarapi", fv_directo or fv_api
    return bcv_api, usdt_api, fuente_api, fv_api


def _buscar_tasa_proximo_dia_habil_en_bd(
    bd: Session,
    fecha_valor_esperada: date,
) -> TasaDiaria | None:
    """
    Busca si ya existe en BD una tasa publicada para `fecha_valor_esperada`
    (ya sea registrada directamente con `fecha == fecha_valor_esperada` o con
    `fecha_valor_bcv == fecha_valor_esperada` y verificada).
    """
    directa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == fecha_valor_esperada).first()
    if directa is not None:
        return directa
    por_valor = (
        bd.query(TasaDiaria)
        .filter(
            TasaDiaria.fecha_valor_bcv == fecha_valor_esperada,
            TasaDiaria.verificar_proximo_dia_habil.is_(False),
        )
        .order_by(TasaDiaria.fecha.desc(), TasaDiaria.id.desc())
        .first()
    )
    return por_valor


def _obtener_tasa_dia_habil_anterior(bd: Session, fecha_operacion: date) -> TasaDiaria | None:
    """Devuelve la última tasa registrada antes de `fecha_operacion` (ej. viernes)."""
    return (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha < fecha_operacion)
        .order_by(TasaDiaria.fecha.desc(), TasaDiaria.id.desc())
        .first()
    )


def sincronizar_tasas_dia(
    bd: Session,
    forzar: bool = False,
    *,
    fecha_actual: date | None = None,
    feriados: set[date] | None = None,
) -> TasaDiaria | None:
    """
    Obtiene o sincroniza el registro de tasas para hoy (America/Caracas).
    - Lunes a Viernes hábil: usa la tasa BCV vigente del día (`fecha_valor_bcv = hoy`).
    - A partir del Sábado (00:00) y todo el Domingo:
      resuelve automáticamente la tasa del próximo día hábil (`fecha_valor_esperada`,
      ej. lunes o martes si el lunes es feriado), priorizando una tasa ya publicada
      para esa fecha valor o la tasa actualizada de la fuente externa.
      Si la fuente falla o sigue devolviendo la misma tasa congelada del viernes sin
      confirmación de fecha valor futura, activa `verificar_proximo_dia_habil = True`
      para alertar en el modal de apertura/tasas.
    """
    hoy = fecha_actual or obtener_fecha_hoy()
    ahora_utc = datetime.now(timezone.utc)
    fecha_valor_esperada = obtener_fecha_valor_bcv_esperada(hoy, feriados=feriados)
    requiere_proximo_habil = es_fin_de_semana(hoy) or fecha_valor_esperada > hoy

    tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first()

    es_tasa_manual_hoy = (
        tasa is not None
        and (
            tasa.origen == OrigenTasa.MANUAL.value
            or (getattr(tasa, "fuente", "") or "").lower() in ("manual", "manual_emergencia")
        )
    )

    necesita_sync = forzar or tasa is None
    if tasa is not None and not necesita_sync:
        if es_tasa_manual_hoy:
            necesita_sync = False  # nunca sobrescribir automáticamente una tasa fijada manualmente hoy
        else:
            ultima_sync = tasa.ultima_sincronizacion
            if ultima_sync is None:
                necesita_sync = False  # tasa cargada manualmente hoy sin forzar
            else:
                if ultima_sync.tzinfo is None:
                    ultima_sync = ultima_sync.replace(tzinfo=timezone.utc)
                if ahora_utc - ultima_sync >= timedelta(hours=HORAS_REFRESCO_AUTO):
                    necesita_sync = True

    if not necesita_sync:
        # Asegurar fecha_valor_bcv coherente si faltaba en registros antiguos
        if tasa is not None and tasa.fecha_valor_bcv is None:
            tasa.fecha_valor_bcv = fecha_valor_esperada
            bd.commit()
            bd.refresh(tasa)
        return tasa

    tasa_bcv: Decimal | None = None
    tasa_usdt: Decimal | None = None
    fuente = "ve.dolarapi.com"
    fecha_valor_final: date = fecha_valor_esperada
    verificar_proximo = False

    # 1. En fin de semana / feriado, verificar primero si ya existe tasa publicada del próximo día hábil en BD
    tasa_habil_bd = (
        _buscar_tasa_proximo_dia_habil_en_bd(bd, fecha_valor_esperada)
        if requiere_proximo_habil
        else None
    )
    tasa_anterior = _obtener_tasa_dia_habil_anterior(bd, hoy)

    if tasa_habil_bd is not None:
        tasa_bcv = tasa_habil_bd.tasa_bcv
        tasa_usdt = tasa_habil_bd.tasa_usdt
        fuente = f"bcv_proximo_habil ({fecha_valor_esperada.isoformat()})"
        verificar_proximo = False
        # Refrescar USDT en vivo si es posible, sin pisar la BCV del próximo día hábil
        try:
            _bcv_api, usdt_api, _f_api, _fv_api = consultar_fuente_bcv_con_fecha_valor(timeout=12.0)
            if usdt_api > 0:
                tasa_usdt = usdt_api
        except Exception:
            pass
    else:
        try:
            bcv_api, usdt_api, fuente_api, fecha_valor_api = consultar_fuente_bcv_con_fecha_valor(timeout=12.0)

            # Blindaje vespertino (lunes-viernes): cuando BCV publica en la tarde la tasa del
            # próximo día hábil (`fecha_valor_api > hoy`), NO sobrescribir la tasa BCV oficial
            # vigente de hoy; pre-guardar la nueva tasa directamente en la fecha futura.
            if (
                not requiere_proximo_habil
                and fecha_valor_api is not None
                and fecha_valor_api > hoy
                and bcv_api > 0
            ):
                tasa_futura = bd.query(TasaDiaria).filter(TasaDiaria.fecha == fecha_valor_api).first()
                if tasa_futura is None:
                    recargo_fut = (
                        tasa.recargo_porcentaje
                        if tasa is not None
                        else (tasa_anterior.recargo_porcentaje if tasa_anterior is not None else Decimal("30.00"))
                    )
                    bd.add(
                        TasaDiaria(
                            fecha=fecha_valor_api,
                            tasa_bcv=bcv_api,
                            tasa_usdt=usdt_api,
                            recargo_porcentaje=recargo_fut,
                            origen=OrigenTasa.AUTOMATICO.value,
                            fuente=fuente_api,
                            fecha_valor_bcv=fecha_valor_api,
                            verificar_proximo_dia_habil=False,
                            ultima_sincronizacion=ahora_utc,
                            recargo_confirmado_hoy=False,
                            nota=f"Pre-publicación oficial BCV para {fecha_valor_api.isoformat()}",
                        )
                    )
                elif tasa_futura.origen != OrigenTasa.MANUAL.value:
                    tasa_futura.tasa_bcv = bcv_api
                    tasa_futura.tasa_usdt = usdt_api
                    tasa_futura.fuente = fuente_api
                    tasa_futura.fecha_valor_bcv = fecha_valor_api
                    tasa_futura.ultima_sincronizacion = ahora_utc

                if tasa is not None and _a_decimal_4(tasa.tasa_bcv) > 0:
                    tasa_bcv = tasa.tasa_bcv
                    fuente = getattr(tasa, "fuente", fuente_api) or fuente_api
                elif tasa_anterior is not None and _a_decimal_4(tasa_anterior.tasa_bcv) > 0:
                    tasa_bcv = tasa_anterior.tasa_bcv
                    fuente = fuente_api
                else:
                    tasa_bcv = bcv_api
                    fuente = fuente_api
                tasa_usdt = usdt_api
            elif es_tasa_manual_hoy and tasa is not None and "bcv.org.ve" not in fuente_api:
                tasa_bcv = tasa.tasa_bcv
                fuente = getattr(tasa, "fuente", "manual") or "manual"
                tasa_usdt = usdt_api
            else:
                tasa_bcv = bcv_api
                fuente = fuente_api
                tasa_usdt = usdt_api

            if requiere_proximo_habil:
                # Si la API informa fecha valor explícita anterior al próximo día hábil,
                # o devolvió exactamente la misma tasa del viernes sin confirmar fecha valor futura,
                # alertamos para verificar la tasa del próximo día hábil.
                misma_que_viernes = (
                    tasa_anterior is not None
                    and _a_decimal_4(tasa_anterior.tasa_bcv) == _a_decimal_4(bcv_api)
                )
                if fecha_valor_api is not None and fecha_valor_api >= fecha_valor_esperada:
                    fecha_valor_final = fecha_valor_api
                    verificar_proximo = False
                elif fecha_valor_api is not None and fecha_valor_api < fecha_valor_esperada:
                    verificar_proximo = True
                elif misma_que_viernes:
                    verificar_proximo = True
                else:
                    # La tasa publicada cambió respecto al viernes -> es la nueva tasa del próximo día hábil
                    verificar_proximo = False
        except Exception:
            # Fallback seguro al último registro guardado en BD
            if tasa_anterior is not None:
                tasa_bcv = tasa_anterior.tasa_bcv
                tasa_usdt = tasa_anterior.tasa_usdt
                fuente = "fallback_db"
                if requiere_proximo_habil:
                    verificar_proximo = True
            else:
                return tasa

    assert tasa_bcv is not None and tasa_usdt is not None

    tasa_bcv_eur: Decimal | None = None
    try:
        tasa_bcv_eur = consultar_bcv_euro_oficial(timeout=6.0)
    except Exception:
        tasa_bcv_eur = None
    if tasa_bcv_eur is None and tasa is not None and tasa.tasa_bcv_eur is not None:
        tasa_bcv_eur = tasa.tasa_bcv_eur
    elif tasa_bcv_eur is None and tasa_anterior is not None and tasa_anterior.tasa_bcv_eur is not None:
        tasa_bcv_eur = tasa_anterior.tasa_bcv_eur

    nota_sync = (
        f"Tasa BCV próximo día hábil ({fecha_valor_final.isoformat()})"
        if requiere_proximo_habil
        else "Sincronización automática diaria"
    )

    if tasa is None:
        recargo_heredado = obtener_ultimo_recargo(bd)
        tasa = TasaDiaria(
            fecha=hoy,
            fecha_valor_bcv=fecha_valor_final,
            tasa_bcv=tasa_bcv,
            tasa_bcv_eur=tasa_bcv_eur,
            tasa_usdt=tasa_usdt,
            recargo_porcentaje=recargo_heredado if recargo_heredado is not None else Decimal("0"),
            origen=OrigenTasa.AUTOMATICO.value,
            recargo_confirmado_hoy=False,
            verificar_proximo_dia_habil=verificar_proximo,
            fuente=fuente,
            ultima_sincronizacion=ahora_utc,
            nota=nota_sync,
        )
        bd.add(tasa)
    else:
        tasa.fecha_valor_bcv = fecha_valor_final
        tasa.tasa_bcv = tasa_bcv
        if tasa_bcv_eur is not None:
            tasa.tasa_bcv_eur = tasa_bcv_eur
        tasa.tasa_usdt = tasa_usdt
        tasa.fuente = fuente
        tasa.verificar_proximo_dia_habil = verificar_proximo
        tasa.ultima_sincronizacion = ahora_utc
        if requiere_proximo_habil and not tasa.nota:
            tasa.nota = nota_sync

    bd.commit()
    bd.refresh(tasa)
    return tasa
