"use client";

import { useMemo } from "react";
import { usarSesion } from "@/contexto/SesionContexto";
import type { RolUsuario } from "@/tipos/dominio";

export interface PermisosUsuario {
  rol: RolUsuario | null;
  esAdmin: boolean;
  esDireccion: boolean;
  esEncargado: boolean;
  puedeAnular: boolean;
  puedeAutorizarReembolso: boolean;
  puedeVerCostos: boolean;
  puedeGestionarCatalogo: boolean;
  puedeGestionarCompras: boolean;
  puedeRegistrarTraslados: boolean;
  puedeLiquidar: boolean;
  puedeVerComisiones: boolean;
  puedeVerFinanzasGlobales: boolean;
  puedeGestionarUsuarios: boolean;
  puedeGestionarPreciosExpansion: boolean;
  puedeEditarTasasManual: boolean;
  puedeTaller: boolean;
  sucursalRestringidaId: number | null;
}

export function claveEditar(clave: string): string {
  return `${clave}:editar`;
}

export function obtenerPermisos(
  rol: RolUsuario | null | undefined,
  sucursalId?: number | null,
  permisosEfectivos?: string[] | null
): PermisosUsuario {
  const r = rol ?? null;
  const esAdmin = r === "DIRECCION" || r === "ADMINISTRACION";
  const esDireccion = r === "DIRECCION";
  const esEncargado = r === "ENCARGADO";
  const esLiderVentas = r === "LIDER_VENTAS" || (r as string) === "LIDER_COMERCIAL";
  const esLogistica = esAdmin || r === "LOGISTICA";
  const ef = Array.isArray(permisosEfectivos) ? permisosEfectivos : null;

  const puedeVerCostos = tienePermisoModulo(ef, "ver_costos_margenes", esLogistica);
  const puedeGestionarCatalogo =
    puedeEditarModulo(ef, "catalogo_precios", esLogistica) ||
    tienePermisoModulo(ef, "editar_precios", false);
  const puedeGestionarCompras =
    puedeEditarModulo(ef, "compras_logistica", esLogistica) ||
    puedeEditarModulo(ef, "guias_casillero", false) ||
    puedeEditarModulo(ef, "recepcion_serial", false) ||
    puedeEditarModulo(ef, "inventario_equipos", false);
  const puedeRegistrarTraslados = puedeEditarModulo(
    ef,
    "traslados",
    esLogistica || esEncargado || r === "LIDER" || esLiderVentas
  );
  const puedeAnular = tienePermisoModulo(ef, "anular_operaciones", esAdmin);
  const puedeLiquidar =
    puedeEditarModulo(ef, "comisiones", esAdmin) ||
    puedeEditarModulo(ef, "gestion_laboral", false);
  const puedeVerComisiones =
    tienePermisoModulo(ef, "comisiones", esAdmin || esEncargado || esLiderVentas) ||
    tienePermisoModulo(ef, "panel_lider", false);
  const puedeVerFinanzasGlobales =
    esAdmin ||
    Boolean(
      ef &&
        [
          "panel_direccion",
          "tesoreria",
          "gastos",
          "cashea",
          "conciliacion_bancaria",
          "estados_financieros",
          "prestamos",
          "reparto_utilidades",
          "activos_fijos",
          "apertura_saldos",
          "gestion_fiscal",
          "gestion_laboral",
          "gestion_contable",
          "auditoria",
        ].some((k) => tienePermisoModulo(ef, k, false))
    );
  const puedeGestionarUsuarios = puedeEditarModulo(ef, "usuarios_permisos", esAdmin);
  const puedeGestionarPreciosExpansion =
    esAdmin || tienePermisoModulo(ef, "gestionar_precios_expansion", false);
  const puedeEditarTasasManual =
    puedeEditarModulo(ef, "tasas_diarias", esAdmin) ||
    tienePermisoModulo(ef, "editar_precios", false);
  const puedeTaller =
    tienePermisoModulo(ef, "taller_servicio", esLogistica || r === "TECNICO") ||
    tienePermisoModulo(ef, "taller_preparaciones", false) ||
    tienePermisoModulo(ef, "taller_repuestos", false) ||
    tienePermisoModulo(ef, "taller_recepcion", false);

  return {
    rol: r,
    esAdmin,
    esDireccion,
    esEncargado,
    puedeAnular,
    puedeAutorizarReembolso: puedeAnular,
    puedeVerCostos,
    puedeGestionarCatalogo,
    puedeGestionarCompras,
    puedeRegistrarTraslados,
    puedeLiquidar,
    puedeVerComisiones,
    puedeVerFinanzasGlobales,
    puedeGestionarUsuarios,
    puedeGestionarPreciosExpansion,
    puedeEditarTasasManual,
    puedeTaller,
    sucursalRestringidaId: esAdmin || esLiderVentas ? null : (sucursalId ?? null),
  };
}

export function tienePermisoModulo(
  permisosEfectivos: string[] | undefined | null,
  clave: string,
  fallback: boolean
): boolean {
  if (Array.isArray(permisosEfectivos)) {
    return (
      permisosEfectivos.includes(clave) ||
      permisosEfectivos.includes(claveEditar(clave))
    );
  }
  return fallback;
}

export function puedeEditarModulo(
  permisosEfectivos: string[] | undefined | null,
  clave: string,
  fallback: boolean
): boolean {
  if (Array.isArray(permisosEfectivos)) {
    return permisosEfectivos.includes(claveEditar(clave));
  }
  return fallback;
}

const RUTAS_A_PERMISO: ReadonlyArray<{ prefijo: string; clave: string }> = [
  // Operaciones y Comercial (prefijos más específicos primero)
  { prefijo: "/dashboard/ventas/nueva", clave: "ventas_pos" },
  { prefijo: "/dashboard/ventas/cotizador", clave: "cotizaciones" },
  { prefijo: "/dashboard/configuracion/precios-expansion", clave: "gestionar_precios_expansion" },
  { prefijo: "/dashboard/ventas/devoluciones", clave: "garantias" },
  { prefijo: "/dashboard/devoluciones", clave: "garantias" },
  { prefijo: "/dashboard/ventas-en-vivo", clave: "ventas_en_vivo" },
  { prefijo: "/dashboard/ventas", clave: "historial_ventas" },
  { prefijo: "/dashboard/lider/cierre-diario", clave: "cierre_diario_comercial" },
  { prefijo: "/dashboard/lider/demanda", clave: "demanda_sin_stock" },
  { prefijo: "/dashboard/lider", clave: "panel_lider" },
  { prefijo: "/dashboard/cotizaciones", clave: "cotizaciones" },
  { prefijo: "/dashboard/tasas", clave: "tasas_diarias" },
  { prefijo: "/dashboard/catalogo", clave: "catalogo_precios" },
  { prefijo: "/dashboard/tabulador-precios", clave: "catalogo_precios" },

  // Logística e Inventario
  { prefijo: "/dashboard/logistica/compras", clave: "compras_logistica" },
  { prefijo: "/dashboard/logistica/importaciones", clave: "compras_logistica" },
  { prefijo: "/dashboard/logistica/guias", clave: "guias_casillero" },
  { prefijo: "/dashboard/logistica/recepcion", clave: "recepcion_serial" },
  { prefijo: "/dashboard/logistica/traslados", clave: "traslados" },
  { prefijo: "/dashboard/logistica/inventario", clave: "inventario_equipos" },
  { prefijo: "/dashboard/logistica/trazabilidad", clave: "trazabilidad_serial" },
  { prefijo: "/dashboard/logistica/auditoria-inventario", clave: "auditoria_inventario" },

  // Taller y Servicio Técnico
  { prefijo: "/dashboard/taller/recepcion", clave: "taller_recepcion" },
  { prefijo: "/dashboard/taller/preparaciones", clave: "taller_preparaciones" },
  { prefijo: "/dashboard/subalmacenes", clave: "taller_preparaciones" },
  { prefijo: "/dashboard/control-almacen", clave: "taller_repuestos" },
  { prefijo: "/dashboard/tabulador-componentes", clave: "ver_costos_margenes" },
  { prefijo: "/dashboard/taller/casos", clave: "taller_servicio" },
  { prefijo: "/dashboard/taller/repuestos", clave: "taller_repuestos" },
  { prefijo: "/dashboard/taller/mi-resumen", clave: "taller_resumen" },

  // Gestión Administrativa
  { prefijo: "/dashboard/fiscal", clave: "gestion_fiscal" },
  { prefijo: "/dashboard/finanzas/fiscal", clave: "gestion_fiscal" },
  { prefijo: "/dashboard/laboral", clave: "gestion_laboral" },
  { prefijo: "/dashboard/finanzas/nomina", clave: "gestion_laboral" },
  { prefijo: "/dashboard/contable", clave: "gestion_contable" },
  { prefijo: "/dashboard/auditoria", clave: "auditoria" },
  { prefijo: "/dashboard/finanzas/auditoria", clave: "auditoria" },
  { prefijo: "/dashboard/usuarios", clave: "usuarios_permisos" },

  // Finanzas y Tesorería
  { prefijo: "/dashboard/direccion", clave: "panel_direccion" },
  { prefijo: "/dashboard/finanzas/tesoreria", clave: "tesoreria" },
  { prefijo: "/dashboard/finanzas/vueltos", clave: "vueltos_pago_movil" },
  { prefijo: "/dashboard/finanzas/apertura", clave: "apertura_saldos" },
  { prefijo: "/dashboard/finanzas/contabilidad", clave: "gastos" },
  { prefijo: "/dashboard/finanzas/estados-financieros", clave: "estados_financieros" },
  { prefijo: "/dashboard/finanzas/prestamos", clave: "prestamos" },
  { prefijo: "/dashboard/finanzas/utilidades", clave: "reparto_utilidades" },
  { prefijo: "/dashboard/finanzas/activos-fijos", clave: "activos_fijos" },
  { prefijo: "/dashboard/finanzas/pagos", clave: "clientes" },
  { prefijo: "/dashboard/finanzas/cashea", clave: "cashea" },
  { prefijo: "/dashboard/finanzas/conciliacion", clave: "conciliacion_bancaria" },
  { prefijo: "/dashboard/finanzas/comisiones", clave: "comisiones" },
  { prefijo: "/dashboard/finanzas/cierre-caja", clave: "cierre_diario" },
];

export function obtenerClaveModuloDeRuta(ruta: string): string | null {
  for (const item of RUTAS_A_PERMISO) {
    if (ruta === item.prefijo || ruta.startsWith(`${item.prefijo}/`)) {
      return item.clave;
    }
  }
  return null;
}

/**
 * Guardia centralizada de rutas del dashboard.
 * Retorna false si el rol/permisos del usuario autenticado no autorizan VER la ruta.
 */
export function puedeAccederRuta(
  ruta: string,
  rol: RolUsuario | null | undefined,
  permisosEfectivos?: string[] | null
): boolean {
  if (!rol) return false;
  if (ruta === "/dashboard") return true;

  // Control de Accesos y Permisos (exclusivo DIRECCION)
  if (ruta.startsWith("/dashboard/usuarios/permisos")) {
    return rol === "DIRECCION";
  }

  // Tabla de Precios de Expansión (DIRECCION, ADMINISTRACION o permiso delegable gestionar_precios_expansion)
  if (ruta.startsWith("/dashboard/configuracion/precios-expansion")) {
    return (
      rol === "DIRECCION" ||
      rol === "ADMINISTRACION" ||
      tienePermisoModulo(permisosEfectivos, "gestionar_precios_expansion", false)
    );
  }

  // Cotizador y Buscador de Stock (comercial / ventas / cotizaciones)
  if (ruta.startsWith("/dashboard/ventas/cotizador")) {
    if (Array.isArray(permisosEfectivos)) {
      return (
        tienePermisoModulo(permisosEfectivos, "cotizaciones", false) ||
        tienePermisoModulo(permisosEfectivos, "ventas_pos", false)
      );
    }
    return rol !== "TECNICO";
  }

  const clave = obtenerClaveModuloDeRuta(ruta);
  if (clave && Array.isArray(permisosEfectivos)) {
    return tienePermisoModulo(permisosEfectivos, clave, false);
  }

  // Fallback por rol si permisos_efectivos aún no viene en sesión antigua
  const p = obtenerPermisos(rol);
  if (ruta.startsWith("/dashboard/usuarios")) return p.puedeGestionarUsuarios;
  if (ruta.startsWith("/dashboard/direccion")) return p.esAdmin;
  if (ruta.startsWith("/dashboard/ventas-en-vivo") || ruta.startsWith("/dashboard/lider")) {
    return p.esAdmin || rol === "LIDER_VENTAS" || (rol as string) === "LIDER_COMERCIAL";
  }
  if (
    ruta.startsWith("/dashboard/fiscal") ||
    ruta.startsWith("/dashboard/laboral") ||
    ruta.startsWith("/dashboard/contable") ||
    ruta.startsWith("/dashboard/auditoria")
  ) {
    return p.puedeVerFinanzasGlobales;
  }
  if (ruta.startsWith("/dashboard/finanzas/cierre-caja")) return true;
  if (ruta.startsWith("/dashboard/finanzas/comisiones")) return p.puedeVerComisiones;
  if (ruta.startsWith("/dashboard/finanzas/vueltos")) {
    return p.esAdmin || rol === "ENCARGADO" || rol === "LIDER" || rol === "LIDER_VENTAS";
  }
  if (ruta.startsWith("/dashboard/finanzas")) return p.puedeVerFinanzasGlobales;
  if (
    ruta.startsWith("/dashboard/logistica/compras") ||
    ruta.startsWith("/dashboard/logistica/guias") ||
    ruta.startsWith("/dashboard/logistica/recepcion")
  ) {
    return p.puedeGestionarCompras;
  }
  if (
    ruta.startsWith("/dashboard/taller/preparaciones") ||
    ruta.startsWith("/dashboard/taller/repuestos") ||
    ruta.startsWith("/dashboard/taller/mi-resumen")
  ) {
    return p.puedeTaller;
  }
  return true;
}

/**
 * Indica si el usuario autenticado tiene permiso de EDICIÓN en la ruta actual.
 */
export function puedeEditarRuta(
  ruta: string,
  rol: RolUsuario | null | undefined,
  permisosEfectivos?: string[] | null
): boolean {
  if (!rol) return false;
  if (rol === "DIRECCION") return true;
  if (ruta === "/dashboard") return true;
  const clave = obtenerClaveModuloDeRuta(ruta);
  if (!clave) return true;
  if (Array.isArray(permisosEfectivos)) {
    return puedeEditarModulo(permisosEfectivos, clave, false);
  }
  return true;
}

export function usePermisos(): PermisosUsuario {
  const { usuario } = usarSesion();
  return useMemo(
    () =>
      obtenerPermisos(
        usuario?.rol,
        usuario?.sucursal?.id ?? null,
        usuario?.permisos_efectivos ?? null
      ),
    [usuario?.rol, usuario?.sucursal?.id, usuario?.permisos_efectivos]
  );
}
