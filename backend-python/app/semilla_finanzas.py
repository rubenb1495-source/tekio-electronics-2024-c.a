from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

_RAIZ_BACKEND = Path(__file__).resolve().parent.parent
if str(_RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(_RAIZ_BACKEND))

from sqlalchemy.orm import Session

from app.modelos import Sucursal
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
    TipoPrecioInstrumento,
)


# Renombres seguros de nombres anteriores -> nombres oficiales definitivos (sin borrar historial)
RENOMBRES_INSTRUMENTOS: dict[str, str] = {
    "Efectivo USD": "Efectivo divisas Tekio Central",
    "Efectivo divisas": "Efectivo divisas Tekio Central",
    "Punto de venta Banesco": "Punto de venta Banesco (Bs)",
    "Pago móvil Mercantil": "Pago móvil Mercantil (Bs)",
    "BNC Jurídico": "BNC Jurídico Facturacion 7740(Bs)",
    "BNC Jurídico (Bs)": "BNC Jurídico Facturacion 7740(Bs)",
    "Bancamiga Pago Móvil": "Bancamiga Juridico (Bs)",
    "Bancamiga (Bs)": "Bancamiga Juridico (Bs)",
    "Bancamiga  (Bs)": "Bancamiga Juridico (Bs)",
    "Bancamiga (USD)": "Bancamiga Juridico (USD)",
    "Bancamiga  (USD)": "Bancamiga Juridico (USD)",
}

# ==============================================================================
# CATÁLOGO OFICIAL DE 23 INSTRUMENTOS FINANCIEROS — TEKIO ELECTRONICS 2024, C.A.
# Estructura:
#   (nombre, moneda, tipo_precio, req_verif, liq_bs, tipo_instrumento, cuenta_contable, sede_nombre, saldo_inicial_defecto)
# ==============================================================================
INSTRUMENTOS_INICIALES: list[
    tuple[str, str, str, bool, bool, str, str, str | None, Decimal]
] = [
    # 1. Cajas Principales (Efectivo por sede y administración)
    ("Efectivo divisas Tekio Central", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Efectivo", "Caja principal", "Tekio Central", Decimal("0.00")),
    ("Efectivo bolívares Tekio Central", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, False, True, "Efectivo", "Caja principal", "Tekio Central", Decimal("0.00")),
    ("Efectivo divisas Tekio Gran Bazar", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Efectivo", "Caja principal", "Tekio Gran Bazar", Decimal("0.00")),
    ("Efectivo bolívares Tekio Gran Bazar", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, False, True, "Efectivo", "Caja principal", "Tekio Gran Bazar", Decimal("0.00")),
    ("Efectivo divisas Administración", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Efectivo", "Caja principal", None, Decimal("0.00")),
    ("Efectivo bolívares Administración", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, False, True, "Efectivo", "Caja principal", None, Decimal("0.00")),
    # 2. Cajas Chicas (Fondo fijo gastos menores)
    ("Caja Chica USD Tekio Central", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Caja Chica", "Caja chica", "Tekio Central", Decimal("60.00")),
    ("Caja Chica USD Tekio Gran Bazar", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Caja Chica", "Caja chica", "Tekio Gran Bazar", Decimal("100.00")),
    ("Caja Chica USD Administración", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Caja Chica", "Caja chica", None, Decimal("0.00")),
    # 3. Billeteras Digitales y Bancos USD
    ("Binance (USDT)", MonedaInstrumento.USDT.value, TipoPrecioInstrumento.PROMO.value, True, False, "Digital", "Billeteras digitales · Aracelis Ferrer", None, Decimal("0.00")),
    ("Zelle", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, True, False, "Digital", "Billeteras digitales", None, Decimal("0.00")),
    ("Zinli", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, True, False, "Digital", "Billeteras digitales", None, Decimal("0.00")),
    ("PayPal", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, True, False, "Digital", "Billeteras digitales", None, Decimal("0.00")),
    ("Banesco Panamá", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, True, False, "Banco", "Bancos USD · Yeremy Bonilla", None, Decimal("0.00")),
    ("Bancamiga Juridico (USD)", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, True, False, "Banco", "Bancos USD · Tekio Electronics", None, Decimal("0.00")),
    # 4. Bancos, Puntos de Venta y Pago Móvil en Bs
    ("Punto de venta Banesco (Bs)", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, True, True, "Punto", "Punto de venta · Yeremy Bonilla", None, Decimal("0.00")),
    ("Pago móvil Mercantil (Bs)", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, True, True, "Banco", "Pago móvil · Yeremy Bonilla", None, Decimal("0.00")),
    ("BNC Jurídico Facturacion 7740(Bs)", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, True, True, "Banco", "Bancos nacionales Bs · Tekio Electronics", None, Decimal("0.00")),
    ("Bancamiga Juridico (Bs)", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, True, True, "Banco", "Bancos nacionales Bs · Tekio Electronics", None, Decimal("0.00")),
    ("Bnc Juridico Recibe Pagos Cashea 7756 (Bs)", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, True, True, "Banco", "Bancos nacionales Bs · Cashea Tekio Electronics", None, Decimal("0.00")),
    # 5. Financiamiento y Especiales
    ("Cashea · financiado", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, True, True, "Financiadora", "Financiadoras por liquidar · Tekio Electronics", None, Decimal("0.00")),
    ("Equipo como parte de pago", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Transitoria", "Cuentas transitorias · Tekio Electronics", None, Decimal("0.00")),
    ("Cuenta por cobrar", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, False, False, "Financiadora", "Cuentas por cobrar · Tekio Electronics", None, Decimal("0.00")),
]


def ejecutar_semilla_finanzas(bd: Session) -> None:
    """Sincroniza de forma idempotente los 23 instrumentos oficiales de Tekio Electronics sin borrar historial."""
    # Mapa de sucursales por nombre
    sucs_por_nombre = {s.nombre: s.id for s in bd.query(Sucursal).all()}

    # 1. Renombrar instrumentos previos en sitio si aún no existe el nombre destino
    for nombre_viejo, nombre_nuevo in RENOMBRES_INSTRUMENTOS.items():
        viejo = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == nombre_viejo).first()
        nuevo = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == nombre_nuevo).first()
        if viejo is not None and nuevo is None:
            viejo.nombre = nombre_nuevo
    bd.flush()

    nombres_oficiales = {item[0] for item in INSTRUMENTOS_INICIALES}

    # 2. Crear o actualizar propiedades de los 23 instrumentos oficiales
    for (
        nombre,
        moneda,
        tipo_precio,
        req_verif,
        liq_bs,
        tipo_inst,
        cta_contable,
        sede_nombre,
        saldo_defecto,
    ) in INSTRUMENTOS_INICIALES:
        suc_id = sucs_por_nombre.get(sede_nombre) if sede_nombre else None
        existente = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.nombre == nombre)
            .first()
        )
        if existente is None:
            bd.add(
                InstrumentoFinanciero(
                    nombre=nombre,
                    moneda=moneda,
                    tipo_precio=tipo_precio,
                    tipo_instrumento=tipo_inst,
                    cuenta_contable=cta_contable,
                    sucursal_id=suc_id,
                    requiere_verificacion=req_verif,
                    liquida_en_bs=liq_bs,
                    saldo_inicial=saldo_defecto,
                    activo=True,
                )
            )
        else:
            existente.moneda = moneda
            existente.tipo_precio = tipo_precio
            existente.tipo_instrumento = tipo_inst
            existente.cuenta_contable = cta_contable
            existente.sucursal_id = suc_id
            existente.requiere_verificacion = req_verif
            existente.liquida_en_bs = liq_bs
            existente.activo = True

    # 3. Desactivar lógicamente cualquier instrumento heredado fuera de los 23 oficiales (nunca DELETE)
    for inst in bd.query(InstrumentoFinanciero).all():
        if inst.nombre not in nombres_oficiales and inst.activo:
            inst.activo = False

    bd.commit()


if __name__ == "__main__":
    import app.main  # noqa: F401 - registra todos los modelos ORM
    from app.base_datos import Base, SesionLocal, motor

    Base.metadata.create_all(bind=motor)
    bd = SesionLocal()
    try:
        ejecutar_semilla_finanzas(bd)
        activos = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.activo.is_(True))
            .order_by(InstrumentoFinanciero.id.asc())
            .all()
        )
        print(f"Semilla de instrumentos Tekio completada ({len(activos)} activos):")
        for idx, inst in enumerate(activos, 1):
            print(f"  {idx:2d}. {inst.nombre} ({inst.moneda} | {inst.tipo_instrumento} | saldo={inst.saldo_inicial})")
    finally:
        bd.close()
