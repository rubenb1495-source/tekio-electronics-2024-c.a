from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status


TIPOS_NO_LIQUIDOS: set[str] = {"CASHEA", "CXC", "PARTE_DE_PAGO"}


def es_instrumento_no_liquido(inst: Any) -> bool:
    """Determina si un InstrumentoFinanciero representa financiamiento/CxC
    (ej. 'Cashea · financiado', 'Cuenta por cobrar', 'Equipo como parte de pago')
    en lugar de dinero líquido en caja o banco.

    NOTA: Cuentas bancarias reales que reciben liquidaciones de Cashea
    (ej. 'Bnc Juridico Recibe Pagos Cashea 7756 (Bs)') SÍ son líquidas.
    """
    if inst is None:
        return False
    tipo = str(getattr(inst, "tipo_instrumento", "") or "").strip().upper()
    if tipo in TIPOS_NO_LIQUIDOS:
        return True
    nombre = str(getattr(inst, "nombre", "") or "").strip().lower()
    if not nombre:
        return False
    if "cuenta por cobrar" in nombre or nombre == "cxc":
        return True
    if "parte de pago" in nombre:
        return True
    # Cashea como financiamiento (no un banco receptor real como BNC/Banesco/Mercantil)
    if (
        nombre == "cashea"
        or nombre.startswith("cashea ")
        or nombre.startswith("cashea·")
        or "cashea · financiado" in nombre
        or "cashea financiado" in nombre
    ):
        return True
    return False


def validar_instrumento_liquido(inst: Any, contexto: str = "esta operación de tesorería") -> None:
    """Rechaza con 400 Bad Request cualquier intento de usar CASHEA o CXC
    como instrumento líquido en gastos, compras, nómina, comisiones, CxP o traslados."""
    if inst is None:
        return
    if es_instrumento_no_liquido(inst):
        nombre = getattr(inst, "nombre", "Instrumento no líquido")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"El instrumento '{nombre}' no es dinero líquido (corresponde a Cuenta por Cobrar / "
                f"Financiamiento) y no puede utilizarse en {contexto}. Selecciona una caja o banco líquido."
            ),
        )
