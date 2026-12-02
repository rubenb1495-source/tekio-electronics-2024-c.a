from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base

ZONA_CARACAS = ZoneInfo("America/Caracas")


def ahora_caracas() -> datetime:
    return datetime.now(ZONA_CARACAS)


class DemandaSinStock(Base):
    """Registro de demanda insatisfecha (productos solicitados sin stock) para Compras y Gerencia."""

    __tablename__ = "demanda_sin_stock"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    fecha: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ahora_caracas,
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    sucursal_id: Mapped[int | None] = mapped_column(
        ForeignKey("sucursales.id"), index=True, nullable=True
    )
    sucursal: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id"), index=True, nullable=False
    )
    categoria: Mapped[str] = mapped_column(
        String(30), default="LAPTOP", nullable=False, index=True
    )
    producto_solicitado: Mapped[str] = mapped_column(String(220), nullable=False, index=True)
    producto_normalizado: Mapped[str] = mapped_column(String(220), nullable=False, index=True)
    especificaciones_o_nota: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cantidad_solicitada: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    medio_contacto: Mapped[str] = mapped_column(
        String(30), default="WHATSAPP", nullable=False, index=True
    )
    telefono_cliente: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ahora_caracas,
        server_default=func.now(),
        nullable=False,
    )

    sucursal_rel = relationship("Sucursal")
    usuario = relationship("Usuario")
