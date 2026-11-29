from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modelos import CatalogoArticulo

PALABRAS_CONECTORAS = frozenset(
    {
        "DE",
        "DEL",
        "LA",
        "LAS",
        "EL",
        "LOS",
        "PARA",
        "CON",
        "EN",
        "Y",
    }
)

PREFIJOS_CATEGORIA: dict[str, str] = {
    "RAM": "RAM",
    "MEMORIA": "RAM",
    "MEMORIA RAM": "RAM",
    "SSD": "SSD",
    "DISCO": "SSD",
    "DISCO SOLIDO": "SSD",
    "ALMACENAMIENTO": "SSD",
    "CARG": "CARG",
    "CARGADOR": "CARG",
    "CARGADORES": "CARG",
    "ADAPTADOR": "CARG",
    "BAT": "BAT",
    "BATERIA": "BAT",
    "BATERIAS": "BAT",
    "ACC": "ACC",
    "ACCESORIO": "ACC",
    "ACCESORIOS": "ACC",
    "REP": "REP",
    "REPUESTO": "REP",
    "REPUESTOS": "REP",
    "TEC": "TEC",
    "TECLADO": "TEC",
    "PANT": "PANT",
    "PANTALLA": "PANT",
}

CATEGORIAS_GENERICAS = frozenset({"GENERAL", "COMPONENTE", "COMPONENTES", "OTRO", "OTROS", ""})


def _quitar_acentos_mayus(texto: str) -> str:
    nfd = unicodedata.normalize("NFD", str(texto or ""))
    sin_tildes = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    return sin_tildes.upper()


def _tokenizar(texto: str) -> list[str]:
    limpio = _quitar_acentos_mayus(texto)
    limpio = re.sub(r"[^A-Z0-9]+", " ", limpio).strip()
    if not limpio:
        return []
    return [t for t in limpio.split() if t and t not in PALABRAS_CONECTORAS]


def _resolver_prefijo_categoria(categoria: str | None) -> str | None:
    if not categoria:
        return None
    norm = re.sub(r"[^A-Z0-9 ]+", " ", _quitar_acentos_mayus(categoria)).strip()
    norm = re.sub(r"\s+", " ", norm)
    if norm in CATEGORIAS_GENERICAS:
        return None
    if norm in PREFIJOS_CATEGORIA:
        return PREFIJOS_CATEGORIA[norm]
    primer_token = norm.split()[0]
    if primer_token in PREFIJOS_CATEGORIA:
        return PREFIJOS_CATEGORIA[primer_token]
    return primer_token[:6]


def construir_sku_base(
    descripcion: str,
    categoria: str | None = None,
    max_longitud: int = 32,
) -> str:
    """Construye un SKU base limpio y legible a partir de la descripción y categoría."""
    tokens = _tokenizar(descripcion)
    prefijo = _resolver_prefijo_categoria(categoria)

    # Normalizar inicios comunes de descripción para evitar redundancias (ej. "Memoria RAM" -> "RAM", "Batería" -> "BAT", "Cargador" -> "CARG")
    if len(tokens) >= 2 and tokens[0] == "MEMORIA" and tokens[1] == "RAM":
        tokens = tokens[1:]
        if prefijo is None:
            prefijo = "RAM"
    elif tokens:
        primero = tokens[0]
        if primero in ("BATERIA", "BATERIAS"):
            tokens = ["BAT"] + tokens[1:]
            if prefijo is None:
                prefijo = "BAT"
        elif primero in ("CARGADOR", "CARGADORES"):
            tokens = ["CARG"] + tokens[1:]
            if prefijo is None:
                prefijo = "CARG"

    if prefijo:
        if not tokens:
            tokens = [prefijo]
        elif tokens[0] == prefijo:
            pass
        elif PREFIJOS_CATEGORIA.get(tokens[0]) == prefijo:
            tokens[0] = prefijo
        else:
            tokens = [prefijo] + tokens

    if not tokens:
        return "ITEM"

    base = "-".join(tokens)
    base = re.sub(r"-{2,}", "-", base).strip("-")

    if len(base) > max_longitud:
        base = base[:max_longitud].rstrip("-")

    return base or "ITEM"


def generar_sku_desde_descripcion(
    db: Session,
    descripcion: str,
    categoria: str | None = None,
    skus_reservados: Iterable[str] | None = None,
    max_longitud: int = 32,
) -> str:
    """Genera un SKU único y normalizado a partir de la descripción (y categoría opcional).

    Si el SKU base ya existe en `catalogo_articulos` (o en `skus_reservados`), agrega
    automáticamente un sufijo correlativo (`-02`, `-03`, ...) hasta garantizar unicidad.
    """
    base = construir_sku_base(descripcion, categoria=categoria, max_longitud=max_longitud)

    existentes: set[str] = {
        str(r[0]).strip().upper()
        for r in db.query(CatalogoArticulo.sku)
        .filter(func.upper(CatalogoArticulo.sku).like(f"{base[: max(1, max_longitud - 4)]}%"))
        .all()
        if r[0]
    }
    if skus_reservados:
        existentes.update(str(s).strip().upper() for s in skus_reservados if s)

    if base not in existentes:
        return base

    correlativo = 2
    while True:
        sufijo = f"-{correlativo:02d}"
        corte = max(1, max_longitud - len(sufijo))
        candidato = f"{base[:corte].rstrip('-')}{sufijo}"
        if candidato not in existentes:
            return candidato
        correlativo += 1
