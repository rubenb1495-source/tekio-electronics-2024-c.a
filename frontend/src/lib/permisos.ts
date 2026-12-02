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
  puedeEditarTasasManual: boolean;
  puedeTaller: boolean;
  sucursalRestringidaId: number | null;
}

export function obtenerPermisos(
  rol: RolUsuario | null | undefined,
  sucursalId?: number | null
): PermisosUsuario {
  const r = rol ?? null;
  const esAdmin = r === "DIRECCION" || r === "ADMINISTRACION";
  const esDireccion = r === "DIRECCION";
  const esEncargado = r === "ENCARGADO";
  const esLiderVentas = r === "LIDER_VENTAS" || (r as string) === "LIDER_COMERCIAL";
  const esLogistica = esAdmin || r === "LOGISTICA";

  return {
    rol: r,
    esAdmin,
    esDireccion,
    esEncargado,
    puedeAnular: esAdmin,
    puedeAutorizarReembolso: esAdmin,
    puedeVerCostos: esLogistica,
    puedeGestionarCatalogo: esLogistica,
    puedeGestionarCompras: esLogistica,
    puedeRegistrarTraslados: esLogistica || esEncargado || r === "LIDER" || esLiderVentas,
    puedeLiquidar: esAdmin,
    puedeVerComisiones: esAdmin || esEncargado || esLiderVentas,
    puedeVerFinanzasGlobales: esAdmin,
    puedeGestionarUsuarios: esAdmin,
    puedeEditarTasasManual: esAdmin,
    puedeTaller: esLogistica || r === "TECNICO",
    sucursalRestringidaId: esAdmin || esLiderVentas ? null : (sucursalId ?? null),
  };
}

/**
 * Guardia centralizada de rutas del dashboard.
 * Retorna false si el rol autenticado no tiene permiso para visitar la ruta.
 */
export function puedeAccederRuta(
  ruta: string,
  rol: RolUsuario | null | undefined
): boolean {
  if (!rol) return false;
  const p = obtenerPermisos(rol);

  // Administración y usuarios
  if (ruta.startsWith("/dashboard/usuarios")) {
    return p.puedeGestionarUsuarios;
  }

  // Panel Ejecutivo de Dirección
  if (ruta.startsWith("/dashboard/direccion")) {
    return p.esAdmin;
  }

  // Ventas en Vivo (exclusivo Dirección, Administración y Líder de Ventas)
  if (ruta.startsWith("/dashboard/ventas-en-vivo")) {
    return p.esAdmin || rol === "LIDER_VENTAS" || (rol as string) === "LIDER_COMERCIAL";
  }

  // Demanda Insatisfecha (equipo comercial completo + Dirección/Admin)
  if (ruta.startsWith("/dashboard/lider/demanda")) {
    return (
      p.esAdmin ||
      rol === "LIDER_VENTAS" ||
      (rol as string) === "LIDER_COMERCIAL" ||
      rol === "LIDER" ||
      rol === "ENCARGADO" ||
      rol === "ASESORA"
    );
  }

  // Panel del Líder y Cierre Diario Comercial
  if (ruta.startsWith("/dashboard/lider")) {
    return p.esAdmin || rol === "LIDER_VENTAS" || (rol as string) === "LIDER_COMERCIAL";
  }

  // 4 Módulos Independientes de Administración/Dirección (Fiscal, Laboral, Contable, Auditoría)
  if (
    ruta.startsWith("/dashboard/fiscal") ||
    ruta.startsWith("/dashboard/laboral") ||
    ruta.startsWith("/dashboard/contable") ||
    ruta.startsWith("/dashboard/auditoria")
  ) {
    return p.puedeVerFinanzasGlobales;
  }

  // Finanzas globales (bancos, pagos, CxC, Cashea, conciliación, tesorería, contabilidad, fiscal, nómina, auditoría)
  if (
    ruta.startsWith("/dashboard/finanzas/pagos") ||
    ruta.startsWith("/dashboard/finanzas/cashea") ||
    ruta.startsWith("/dashboard/finanzas/conciliacion") ||
    ruta.startsWith("/dashboard/finanzas/tesoreria") ||
    ruta.startsWith("/dashboard/finanzas/contabilidad") ||
    ruta.startsWith("/dashboard/finanzas/estados-financieros") ||
    ruta.startsWith("/dashboard/finanzas/prestamos") ||
    ruta.startsWith("/dashboard/finanzas/utilidades") ||
    ruta.startsWith("/dashboard/finanzas/fiscal") ||
    ruta.startsWith("/dashboard/finanzas/nomina") ||
    ruta.startsWith("/dashboard/finanzas/activos-fijos") ||
    ruta.startsWith("/dashboard/finanzas/auditoria")
  ) {
    return p.puedeVerFinanzasGlobales;
  }

  // Comisiones (Admin: total + liquidar; Encargado/Líder Ventas: lectura de su sucursal/propias)
  if (ruta.startsWith("/dashboard/finanzas/comisiones")) {
    return p.puedeVerComisiones;
  }

  // Vueltos en Bs por Pago Móvil
  if (ruta.startsWith("/dashboard/finanzas/vueltos")) {
    return p.esAdmin || rol === "ENCARGADO" || rol === "LIDER" || rol === "LIDER_VENTAS";
  }

  // Compras, guías y recepción por serial (exclusivo logística/admin, bloqueado para ENCARGADO)
  if (
    ruta.startsWith("/dashboard/logistica/compras") ||
    ruta.startsWith("/dashboard/logistica/guias") ||
    ruta.startsWith("/dashboard/logistica/recepcion")
  ) {
    return p.puedeGestionarCompras;
  }

  // Taller técnico especializado
  if (
    ruta.startsWith("/dashboard/taller/preparaciones") ||
    ruta.startsWith("/dashboard/taller/repuestos") ||
    ruta.startsWith("/dashboard/taller/mi-resumen")
  ) {
    return p.puedeTaller;
  }

  return true;
}

export function usePermisos(): PermisosUsuario {
  const { usuario } = usarSesion();
  return useMemo(
    () => obtenerPermisos(usuario?.rol, usuario?.sucursal?.id ?? null),
    [usuario?.rol, usuario?.sucursal?.id]
  );
}
