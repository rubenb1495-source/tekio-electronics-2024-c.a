from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, status

from app.configuracion import configuracion
from app.modelos import RolUsuario, Usuario
from app.seguridad import obtener_usuario_actual


CATALOGO_GRUPOS_PERMISOS: list[dict[str, Any]] = [
    {
        "grupo": "comercial",
        "titulo": "Comercial",
        "permisos": [
            {"clave": "ventas_pos", "nombre": "Ventas / POS", "descripcion": "Registrar ventas, emitir notas de entrega y consultar historial."},
            {"clave": "ventas_en_vivo", "nombre": "Panel Ventas en Vivo", "descripcion": "Tablero de metas, avance comercial y modo TV en vivo."},
            {"clave": "panel_lider", "nombre": "Panel Líder de Ventas y Cierre Comercial", "descripcion": "Seguimiento global, comisiones por origen, cierre diario comercial y más vendidos."},
            {"clave": "demanda_sin_stock", "nombre": "Productos Más Pedidos (Sin Stock)", "descripcion": "Registrar demanda insatisfecha y consultar reporte de compras futuras."},
            {"clave": "clientes", "nombre": "Clientes y CxC", "descripcion": "Gestión de clientes, apartados y cuentas por cobrar."},
        ],
    },
    {
        "grupo": "operaciones",
        "titulo": "Operaciones y Logística",
        "permisos": [
            {"clave": "inventario_equipos", "nombre": "Inventario Laptops / Equipos", "descripcion": "Consultar stock de equipos por sede, seriales y trazabilidad."},
            {"clave": "inventario_componentes", "nombre": "Componentes y Accesorios", "descripcion": "Consultar catálogo de componentes, accesorios y ajustes de inventario."},
            {"clave": "compras_logistica", "nombre": "Compras, Importaciones y Traslados", "descripcion": "Registrar compras, guías de casillero, recepción por serial y traslados."},
            {"clave": "taller_servicio", "nombre": "Servicio Técnico (Taller)", "descripcion": "Recepción, diagnóstico, preparaciones y entrega de casos de servicio técnico."},
            {"clave": "garantias", "nombre": "Garantías y Devoluciones", "descripcion": "Seguimiento y gestión de garantías, cambios y devoluciones."},
        ],
    },
    {
        "grupo": "finanzas",
        "titulo": "Finanzas y Tesorería",
        "permisos": [
            {"clave": "tesoreria", "nombre": "Cajas, Bancos y Cambios", "descripcion": "Saldos de cajas/bancos, transferencias, cambios de divisa y conciliación."},
            {"clave": "gastos", "nombre": "Gastos y Proveedores", "descripcion": "Registrar y consultar gastos operativos y pagos a proveedores."},
            {"clave": "cashea", "nombre": "Conciliación Cashea", "descripcion": "Control 1:1 de órdenes Cashea, deducciones fiscales y liquidación de lotes."},
            {"clave": "cierre_diario", "nombre": "Cierre Diario de Caja", "descripcion": "Arqueo diario de caja, ingresos, egresos y diferencias."},
        ],
    },
    {
        "grupo": "gestion",
        "titulo": "Gestión y Administración",
        "permisos": [
            {"clave": "gestion_fiscal", "nombre": "Gestión Fiscal", "descripcion": "Libros de IVA/ISLR/IGTF, tasas BCV/USDT y obligaciones fiscales."},
            {"clave": "gestion_laboral", "nombre": "Gestión Laboral / Nómina / Comisiones", "descripcion": "Fichas de empleados, nómina quincenal, prorrateos, adelantos y liquidación de comisiones."},
            {"clave": "gestion_contable", "nombre": "Gestión Contable / Balance / P&L / Activos Fijos", "descripcion": "Plan de cuentas, libro diario, Balance General, Estado de Resultados y Activos Fijos."},
            {"clave": "auditoria", "nombre": "Auditoría y Respaldos", "descripcion": "Bitácora inmutable de seguridad/operaciones y descarga de respaldos BD."},
            {"clave": "usuarios_permisos", "nombre": "Gestión de Usuarios y Permisos", "descripcion": "Crear usuarios, gestionar accesos, desbloqueos y control granular de permisos."},
        ],
    },
    {
        "grupo": "sensibles",
        "titulo": "Acciones Sensibles",
        "permisos": [
            {"clave": "ver_costos_margenes", "nombre": "Ver Costos de Compra y Márgenes", "descripcion": "Visualizar costos unitarios, márgenes netos y proveedores."},
            {"clave": "editar_precios", "nombre": "Modificar Precios de Venta", "descripcion": "Editar catálogo de precios, promociones y tasas manuales."},
            {"clave": "anular_operaciones", "nombre": "Anular Ventas o Movimientos", "descripcion": "Anular notas de venta, liquidaciones o movimientos financieros."},
            {"clave": "exportar_reportes", "nombre": "Exportar PDF / Excel", "descripcion": "Descargar reportes gerenciales en formato PDF y Excel."},
        ],
    },
]

TODAS_CLAVES_PERMISOS: list[str] = [
    p["clave"]
    for grupo in CATALOGO_GRUPOS_PERMISOS
    for p in grupo["permisos"]
]
CONJUNTO_CLAVES_VALIDAS: frozenset[str] = frozenset(TODAS_CLAVES_PERMISOS)

PERMISOS_POR_ROL: dict[str, list[str]] = {
    RolUsuario.DIRECCION.value: list(TODAS_CLAVES_PERMISOS),
    RolUsuario.ADMINISTRACION.value: [
        c for c in TODAS_CLAVES_PERMISOS if c != "usuarios_permisos"
    ] + ["usuarios_permisos"],
    RolUsuario.LOGISTICA.value: [
        "ventas_pos",
        "clientes",
        "inventario_equipos",
        "inventario_componentes",
        "compras_logistica",
        "taller_servicio",
        "garantias",
        "ver_costos_margenes",
        "editar_precios",
        "exportar_reportes",
    ],
    RolUsuario.LIDER_VENTAS.value: [
        "ventas_pos",
        "ventas_en_vivo",
        "panel_lider",
        "demanda_sin_stock",
        "clientes",
        "inventario_equipos",
        "inventario_componentes",
        "taller_servicio",
        "garantias",
        "cierre_diario",
        "exportar_reportes",
    ],
    "LIDER_COMERCIAL": [
        "ventas_pos",
        "ventas_en_vivo",
        "panel_lider",
        "demanda_sin_stock",
        "clientes",
        "inventario_equipos",
        "inventario_componentes",
        "taller_servicio",
        "garantias",
        "cierre_diario",
        "exportar_reportes",
    ],
    RolUsuario.LIDER.value: [
        "ventas_pos",
        "demanda_sin_stock",
        "clientes",
        "inventario_equipos",
        "inventario_componentes",
        "taller_servicio",
        "garantias",
        "cierre_diario",
    ],
    RolUsuario.ENCARGADO.value: [
        "ventas_pos",
        "demanda_sin_stock",
        "clientes",
        "inventario_equipos",
        "inventario_componentes",
        "taller_servicio",
        "garantias",
        "cierre_diario",
    ],
    RolUsuario.ASESORA.value: [
        "ventas_pos",
        "demanda_sin_stock",
        "clientes",
        "inventario_equipos",
        "inventario_componentes",
        "garantias",
        "cierre_diario",
    ],
    RolUsuario.TECNICO.value: [
        "inventario_equipos",
        "inventario_componentes",
        "taller_servicio",
        "garantias",
    ],
}


def es_cuenta_protegida_direccion(usuario: Usuario) -> bool:
    """Anti-bloqueo: CREATOR_EMAIL y DIRECCION siempre conservan acceso a usuarios_permisos."""
    if usuario.rol == RolUsuario.DIRECCION.value:
        return True
    creator = configuracion.creator_email_efectivo
    if creator and usuario.correo and usuario.correo.strip().lower() == creator:
        return True
    return False


def parsear_permisos_personalizados(valor: Any) -> list[str] | None:
    """Devuelve lista de claves válidas si está personalizado, o None si hereda del rol."""
    if valor is None:
        return None
    if isinstance(valor, list):
        return [str(c) for c in valor if str(c) in CONJUNTO_CLAVES_VALIDAS]
    if isinstance(valor, str):
        txt = valor.strip()
        if not txt:
            return None
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, list):
                return [str(c) for c in parsed if str(c) in CONJUNTO_CLAVES_VALIDAS]
        except Exception:
            return None
    return None


def obtener_permisos_por_defecto_rol(rol: str) -> list[str]:
    return list(PERMISOS_POR_ROL.get((rol or "").upper(), []))


def obtener_permisos_efectivos(usuario: Usuario) -> list[str]:
    """
    Calcula la lista efectiva de claves de permisos de un usuario:
    - Si `permisos_personalizados` es None -> hereda la plantilla de su `rol`.
    - Si está configurado -> aplica exactamente las claves guardadas.
    - Anti-bloqueo: DIRECCION y CREATOR_EMAIL siempre incluyen `usuarios_permisos`.
    """
    personalizados = parsear_permisos_personalizados(
        getattr(usuario, "permisos_personalizados", None)
    )
    if personalizados is None:
        resultado = obtener_permisos_por_defecto_rol(usuario.rol)
    else:
        resultado = list(dict.fromkeys(personalizados))

    if es_cuenta_protegida_direccion(usuario) and "usuarios_permisos" not in resultado:
        resultado.append("usuarios_permisos")

    return resultado


def usuario_tiene_permiso(usuario: Usuario, clave: str) -> bool:
    return clave in obtener_permisos_efectivos(usuario)


def require_permission(
    clave: str,
    mensaje: str | None = None,
) -> Callable[[Usuario], Usuario]:
    """Dependencia reutilizable de FastAPI que valida un permiso granular por usuario."""
    detalle = mensaje or f"Acceso restringido: no tienes permiso habilitado para '{clave}'."

    def _validador(usuario_actual: Usuario = Depends(obtener_usuario_actual)) -> Usuario:
        if not usuario_tiene_permiso(usuario_actual, clave):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detalle,
            )
        return usuario_actual

    return _validador
