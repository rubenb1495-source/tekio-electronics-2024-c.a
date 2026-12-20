from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.base_datos import Base


class PrecioExpansion(Base):
    """
    Tabla administrable de precios de venta para expansiones de RAM y Disco (SSD).
    Desacoplada del bloqueo de stock: el cotizador siempre lee las filas activas
    con precio_venta_usd > 0 cargadas por Administración o usuarios delegados.
    """

    __tablename__ = "precios_expansion"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo: Mapped[str] = mapped_column(String(60), unique=True, nullable=False, index=True)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # RAM | DISCO
    modalidad: Mapped[str] = mapped_column(String(20), nullable=False, default="ADICIONAL")  # ADICIONAL | CAMBIO
    etiqueta: Mapped[str] = mapped_column(String(140), nullable=False)
    descripcion: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sku_componente_referencia: Mapped[str | None] = mapped_column(String(80), nullable=True)
    precio_venta_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    orden_visual: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
