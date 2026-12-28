from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    JSON,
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class EstadoSucursal(str, Enum):
    ACTIVA = "ACTIVA"
    CERRADA = "CERRADA"


class RolUsuario(str, Enum):
    DIRECCION = "DIRECCION"
    ADMINISTRACION = "ADMINISTRACION"
    LOGISTICA = "LOGISTICA"
    ENCARGADO = "ENCARGADO"
    LIDER = "LIDER"
    LIDER_VENTAS = "LIDER_VENTAS"
    ASESORA = "ASESORA"
    TECNICO = "TECNICO"


class OrigenTasa(str, Enum):
    AUTOMATICO = "AUTOMATICO"
    MANUAL = "MANUAL"


class TipoArticulo(str, Enum):
    EQUIPO = "EQUIPO"
    COMPONENTE = "COMPONENTE"
    ACCESORIO = "ACCESORIO"
    SERVICIO = "SERVICIO"


class Sucursal(Base):
    __tablename__ = "sucursales"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    direccion: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    telefono: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    tipo: Mapped[str] = mapped_column(String(30), default="TIENDA", nullable=False)
    estado: Mapped[str] = mapped_column(String(20), default=EstadoSucursal.ACTIVA.value, nullable=False)
    fecha_cierre: Mapped[date | None] = mapped_column(Date, nullable=True)

    usuarios: Mapped[list["Usuario"]] = relationship("Usuario", back_populates="sucursal")


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    username: Mapped[str | None] = mapped_column(String(80), unique=True, index=True, nullable=True)
    correo: Mapped[str | None] = mapped_column(String(180), unique=True, index=True, nullable=True)
    clave_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rol: Mapped[str] = mapped_column(String(30), nullable=False)
    modalidad: Mapped[str] = mapped_column(String(20), default="PRESENCIAL", nullable=False)
    telefono: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    cedula: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    tiene_acceso: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    intentos_fallidos_login: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bloqueado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cuenta_bloqueada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    debe_cambiar_clave: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recuperacion_token_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recuperacion_expira_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    ultimo_acceso_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sucursal_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True)
    equipo_venta_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    motivo_estado: Mapped[str | None] = mapped_column(String(255), nullable=True)
    permisos_personalizados: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=True,
    )
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    sucursal: Mapped[Sucursal | None] = relationship("Sucursal", back_populates="usuarios")

    @property
    def tiene_acceso_sistema(self) -> bool:
        return bool(self.tiene_acceso)

    @property
    def debe_cambiar_password(self) -> bool:
        return bool(self.debe_cambiar_clave)

    @property
    def permisos_efectivos(self) -> list[str]:
        from app.utils.permisos import obtener_permisos_efectivos

        return obtener_permisos_efectivos(self)

    @property
    def es_permisos_personalizados(self) -> bool:
        from app.utils.permisos import parsear_permisos_personalizados

        return parsear_permisos_personalizados(self.permisos_personalizados) is not None


class UsuarioPasskey(Base):
    """Credenciales WebAuthn / Passkey (FaceID, Huella, Windows Hello) por usuario."""

    __tablename__ = "usuario_passkeys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True, nullable=False)
    credential_id: Mapped[str] = mapped_column(String(512), unique=True, index=True, nullable=False)
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    nombre_dispositivo: Mapped[str] = mapped_column(String(160), default="Dispositivo Passkey", nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ultimo_uso_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    usuario: Mapped[Usuario] = relationship("Usuario")


class AuthMagicLink(Base):
    """Tokens de un solo uso (SHA-256, expiración 5 min) para Magic Link del Creador."""

    __tablename__ = "auth_magic_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(180), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    expira_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    usado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TasaDiaria(Base):
    __tablename__ = "tasas_diarias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    fecha: Mapped[date] = mapped_column(Date, unique=True, index=True, nullable=False)
    fecha_valor_bcv: Mapped[date | None] = mapped_column(Date, nullable=True)
    tasa_bcv: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    tasa_bcv_eur: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    tasa_usdt: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    recargo_porcentaje: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    recargo_confirmado_hoy: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    verificar_proximo_dia_habil: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    origen: Mapped[str] = mapped_column(String(20), default=OrigenTasa.MANUAL.value, nullable=False)
    fuente: Mapped[str] = mapped_column(String(80), default="manual", nullable=False)
    ultima_sincronizacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    publicado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    nota: Mapped[str] = mapped_column(Text, default="", nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    publicado_por: Mapped[Usuario | None] = relationship("Usuario")


class CatalogoArticulo(Base):
    __tablename__ = "catalogo_articulos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sku: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    descripcion: Mapped[str] = mapped_column(String(255), nullable=False)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)
    categoria: Mapped[str] = mapped_column(String(100), default="General", nullable=False)
    stock_minimo: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    precios: Mapped[list["CatalogoPrecio"]] = relationship(
        "CatalogoPrecio",
        back_populates="articulo",
        order_by="desc(CatalogoPrecio.fecha_vigencia), desc(CatalogoPrecio.id)",
    )


class CatalogoPrecio(Base):
    __tablename__ = "catalogo_precios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    articulo_id: Mapped[int] = mapped_column(ForeignKey("catalogo_articulos.id"), index=True, nullable=False)
    precio_promo_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    precio_regular_fijo_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    costo_referencia_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    fecha_vigencia: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    articulo: Mapped[CatalogoArticulo] = relationship("CatalogoArticulo", back_populates="precios")
    creado_por: Mapped[Usuario | None] = relationship("Usuario")
