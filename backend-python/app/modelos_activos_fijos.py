from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


CATEGORIAS_ACTIVOS_FIJOS: tuple[str, ...] = (
    "MOBILIARIO_EQUIPO",
    "COMPUTACION_OFICINA",
    "HERRAMIENTAS_TALLER",
    "AIRE_REFRIGERACION",
    "SEGURIDAD_CAMARAS",
    "TV_SENALIZACION",
    "VEHICULOS",
    "OTROS",
)

ESTADOS_ACTIVOS_FIJOS: tuple[str, ...] = (
    "OPERATIVO",
    "EN_MANTENIMIENTO",
    "DANADO",
    "DESINCORPORADO",
)


class ActivoFijo(Base):
    __tablename__ = "activos_fijos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo_activo: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    sucursal_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), index=True, nullable=True)
    sucursal: Mapped[str] = mapped_column(String(120), default="", index=True, nullable=False)
    ubicacion_interna: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    categoria: Mapped[str] = mapped_column(String(40), default="MOBILIARIO_EQUIPO", index=True, nullable=False)
    descripcion: Mapped[str] = mapped_column(String(255), nullable=False)
    marca: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    modelo: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    serial: Mapped[str] = mapped_column(String(120), default="", index=True, nullable=False)
    cantidad: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    costo_unitario_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    valor_total_usd: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    estado: Mapped[str] = mapped_column(String(30), default="OPERATIVO", index=True, nullable=False)
    fecha_adquisicion: Mapped[date | None] = mapped_column(Date, nullable=True)
    responsable: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    es_apertura_inicial: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    observaciones: Mapped[str] = mapped_column(Text, default="", nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    sucursal_rel = relationship("Sucursal")
    movimientos: Mapped[list["ActivoFijoMovimiento"]] = relationship(
        "ActivoFijoMovimiento",
        back_populates="activo",
        cascade="all, delete-orphan",
        order_by="desc(ActivoFijoMovimiento.id)",
    )


class ActivoFijoMovimiento(Base):
    __tablename__ = "activos_fijos_movimientos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    activo_id: Mapped[int] = mapped_column(
        ForeignKey("activos_fijos.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    tipo_movimiento: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    sucursal_origen: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    sucursal_destino: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    motivo: Mapped[str] = mapped_column(Text, default="", nullable=False)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    activo = relationship("ActivoFijo", back_populates="movimientos")
    usuario = relationship("Usuario")
