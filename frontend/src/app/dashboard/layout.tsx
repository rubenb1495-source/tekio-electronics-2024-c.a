"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeftRight,
  Award,
  BarChart3,
  Boxes,
  Building2,
  CheckSquare,
  ClipboardList,
  Cpu,
  CreditCard,
  Eye,
  FileSpreadsheet,
  LogOut,
  Menu,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Plane,
  Plus,
  Receipt,
  RefreshCw,
  RotateCcw,
  ScanBarcode,
  Shield,
  ShoppingBag,
  ShoppingCart,
  Sliders,
  Truck,
  Users,
  Wallet,
  Wrench,
  X,
} from "lucide-react";
import LogoTekio from "@/components/LogoTekio";
import ModalRecargoDiario from "@/components/ModalRecargoDiario";
import ModalCambiarPassword from "@/components/ModalCambiarPassword";
import InstaladorPwa from "@/components/InstaladorPwa";
import CampanaAlertas from "@/components/CampanaAlertas";
import EscanerGlobalTopbar from "@/components/EscanerGlobalTopbar";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  EVENTO_SYNC_GLOBAL,
  inicializarPuenteSync,
  procesarVersionServidor,
  type DetalleSyncGlobal,
} from "@/lib/autoSync";
import { puedeAccederRuta, puedeEditarRuta, tienePermisoModulo, usePermisos } from "@/lib/permisos";
import {
  formatearBs,
  formatearPorcentaje,
  solicitarApi,
} from "@/servicios/api";

interface EnlaceNav {
  href: string;
  etiqueta: string;
  icono: React.ReactNode;
  visible: boolean;
}

interface GrupoNav {
  titulo: string;
  enlaces: EnlaceNav[];
}

export default function DisenoDashboard({
  children,
}: {
  children: React.ReactNode;
}) {
  const {
    usuario,
    cargandoSesion,
    tasaHoy,
    cargandoTasa,
    cerrarSesion,
    sincronizarTasaHoy,
  } = usarSesion();
  const router = useRouter();
  const rutaActual = usePathname();
  const permisos = usePermisos();
  const [menuMovilAbierto, setMenuMovilAbierto] = useState(false);
  const [sidebarColapsado, setSidebarColapsado] = useState(false);
  const [avisoPermiso, setAvisoPermiso] = useState<string | null>(null);
  const [modalPassword, setModalPassword] = useState(false);
  const [menuRapidoAbierto, setMenuRapidoAbierto] = useState(false);
  const [syncReciente, setSyncReciente] = useState(false);

  // Sincronización automática en tiempo real entre módulos, pestañas y dispositivos
  useEffect(() => {
    if (!usuario) return;
    const limpiarPuente = inicializarPuenteSync();
    let activo = true;
    let timerFlash: ReturnType<typeof setTimeout> | null = null;

    const verificarVersionServidor = async () => {
      if (!activo || document.visibilityState === "hidden") return;
      try {
        const res = await solicitarApi<{
          version: number;
          ultimo_modulo: string;
          huella?: string;
        }>("/api/sistema/sync-version");
        procesarVersionServidor(res.version, res.ultimo_modulo, res.huella || "");
      } catch {
        // Silencioso si hay corte temporal de red
      }
    };

    const manejarEventoSync = (ev: Event) => {
      const detalle = (ev as CustomEvent<DetalleSyncGlobal>).detail;
      setSyncReciente(true);
      if (timerFlash) clearTimeout(timerFlash);
      timerFlash = setTimeout(() => setSyncReciente(false), 2500);
      if (detalle?.modulo?.startsWith("tasas")) {
        void sincronizarTasaHoy();
      }
    };

    const manejarFoco = () => {
      if (document.visibilityState === "visible") {
        void verificarVersionServidor();
      }
    };

    void verificarVersionServidor();
    const intervalo = setInterval(() => {
      void verificarVersionServidor();
    }, 12000);

    window.addEventListener(EVENTO_SYNC_GLOBAL, manejarEventoSync);
    window.addEventListener("focus", manejarFoco);
    window.addEventListener("online", manejarFoco);
    window.addEventListener("pageshow", manejarFoco);
    document.addEventListener("visibilitychange", manejarFoco);

    return () => {
      activo = false;
      clearInterval(intervalo);
      if (timerFlash) clearTimeout(timerFlash);
      window.removeEventListener(EVENTO_SYNC_GLOBAL, manejarEventoSync);
      window.removeEventListener("focus", manejarFoco);
      window.removeEventListener("online", manejarFoco);
      window.removeEventListener("pageshow", manejarFoco);
      document.removeEventListener("visibilitychange", manejarFoco);
      limpiarPuente();
    };
  }, [usuario, sincronizarTasaHoy]);

  useEffect(() => {
    if (!cargandoSesion && !usuario) {
      router.replace("/login");
    }
  }, [usuario, cargandoSesion, router]);

  const rutaAutorizada = usuario
    ? puedeAccederRuta(rutaActual, usuario.rol, usuario.permisos_efectivos)
    : true;
  const puedeEditarActual = usuario
    ? puedeEditarRuta(rutaActual, usuario.rol, usuario.permisos_efectivos)
    : true;

  useEffect(() => {
    if (!avisoPermiso) return;
    const timer = setTimeout(() => setAvisoPermiso(null), 6000);
    return () => clearTimeout(timer);
  }, [avisoPermiso]);

  if (cargandoSesion || !usuario) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="space-y-3 text-center">
          <LogoTekio variante="isotipo" tema="claro" tamano="md" />
          <p className="text-xs font-medium text-neutral-500">
            Verificando sesión...
          </p>
        </div>
      </div>
    );
  }

  const esAdmin = permisos.esAdmin;
  const esLogistica = permisos.puedeGestionarCompras;
  const esTallerOAdmin = permisos.puedeTaller;
  const tieneMod = (clave: string, fallback: boolean) =>
    tienePermisoModulo(usuario.permisos_efectivos, clave, fallback);

  const grupos: GrupoNav[] = [
    {
      titulo: "Operaciones",
      enlaces: [
        {
          href: "/escaner",
          etiqueta: "Escáner QR (Cámara)",
          icono: <ScanBarcode className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: true,
        },
        {
          href: "/dashboard/ventas/nueva",
          etiqueta: "POS · Nueva Venta",
          icono: <ShoppingCart className="w-4 h-4 shrink-0" />,
          visible: tieneMod("ventas_pos", true),
        },
        {
          href: "/dashboard/ventas",
          etiqueta: "Historial de Ventas",
          icono: <Receipt className="w-4 h-4 shrink-0" />,
          visible: tieneMod("historial_ventas", true),
        },
        {
          href: "/dashboard/ventas-en-vivo",
          etiqueta: "Ventas en Vivo",
          icono: <BarChart3 className="w-4 h-4 shrink-0" />,
          visible: tieneMod("ventas_en_vivo", esAdmin || usuario.rol === "LIDER_VENTAS"),
        },
        {
          href: "/dashboard/lider",
          etiqueta: "Panel Líder Comercial",
          icono: <Award className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("panel_lider", esAdmin || usuario.rol === "LIDER_VENTAS"),
        },
        {
          href: "/dashboard/lider/cierre-diario",
          etiqueta: "Cierre Diario Comercial",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cierre_diario_comercial", esAdmin || usuario.rol === "LIDER_VENTAS"),
        },
        {
          href: "/dashboard/lider/demanda",
          etiqueta: "Demanda sin Stock",
          icono: <AlertTriangle className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "demanda_sin_stock",
            esAdmin ||
              usuario.rol === "LIDER_VENTAS" ||
              usuario.rol === "ASESORA" ||
              usuario.rol === "LIDER" ||
              usuario.rol === "ENCARGADO"
          ),
        },
        {
          href: "/dashboard/cotizaciones",
          etiqueta: "Cotizaciones",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cotizaciones", true),
        },
        {
          href: "/dashboard/ventas/cotizador",
          etiqueta: "Cotizador y Stock",
          icono: <Cpu className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("cotizaciones", true) || tieneMod("ventas_pos", true),
        },
        {
          href: "/dashboard/ventas/devoluciones",
          etiqueta: "Devoluciones y Garantías",
          icono: <RotateCcw className="w-4 h-4 shrink-0" />,
          visible: tieneMod("garantias", true),
        },
        {
          href: "/dashboard/tasas",
          etiqueta: "Tasas Diarias",
          icono: <ArrowLeftRight className="w-4 h-4 shrink-0" />,
          visible: tieneMod("tasas_diarias", true),
        },
        {
          href: "/dashboard/catalogo",
          etiqueta: "Catálogo y Precios",
          icono: <Package className="w-4 h-4 shrink-0" />,
          visible: tieneMod("catalogo_precios", true),
        },
        {
          href: "/dashboard/tabulador-precios",
          etiqueta: "Tabulador de Precios",
          icono: <Cpu className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: usuario.rol === "DIRECCION",
        },
        {
          href: "/dashboard/configuracion/precios-expansion",
          etiqueta: "Precios de Expansión",
          icono: <Cpu className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: permisos.puedeGestionarPreciosExpansion,
        },
      ],
    },
    {
      titulo: "Logística",
      enlaces: [
        {
          href: "/dashboard/logistica/compras",
          etiqueta: "Compras e Importación",
          icono: <ShoppingBag className="w-4 h-4 shrink-0" />,
          visible: tieneMod("compras_logistica", esLogistica),
        },
        {
          href: "/dashboard/logistica/guias",
          etiqueta: "Guías de Casillero",
          icono: <Plane className="w-4 h-4 shrink-0" />,
          visible: tieneMod("guias_casillero", esLogistica),
        },
        {
          href: "/dashboard/logistica/recepcion",
          etiqueta: "Recepción por Serial",
          icono: <ScanBarcode className="w-4 h-4 shrink-0" />,
          visible: tieneMod("recepcion_serial", esLogistica),
        },
        {
          href: "/dashboard/logistica/traslados",
          etiqueta: "Traslados (2 Pasos)",
          icono: <Truck className="w-4 h-4 shrink-0" />,
          visible: tieneMod("traslados", true),
        },
        {
          href: "/dashboard/logistica/inventario",
          etiqueta: "Inventario y Ajustes",
          icono: <Boxes className="w-4 h-4 shrink-0" />,
          visible: tieneMod("inventario_equipos", true),
        },
        {
          href: "/dashboard/logistica/trazabilidad",
          etiqueta: "Trazabilidad por Serial",
          icono: <ScanBarcode className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("trazabilidad_serial", true),
        },
        {
          href: "/dashboard/logistica/auditoria-inventario",
          etiqueta: "Auditoría Semanal y 80/20",
          icono: <CheckSquare className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod(
            "auditoria_inventario",
            esLogistica || usuario.rol === "ENCARGADO" || usuario.rol === "LIDER" || usuario.rol === "LIDER_VENTAS"
          ),
        },
      ],
    },
    {
      titulo: "Taller",
      enlaces: [
        {
          href: "/dashboard/taller/recepcion",
          etiqueta: "Recepción GT / ST",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_recepcion", true),
        },
        {
          href: "/dashboard/taller/preparaciones",
          etiqueta: "Preparaciones",
          icono: <Wrench className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_preparaciones", esTallerOAdmin),
        },
        {
          href: "/dashboard/subalmacenes",
          etiqueta: "Sub-Almacenes / Despiece",
          icono: <Boxes className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_preparaciones", esTallerOAdmin),
        },
        {
          href: "/dashboard/control-almacen",
          etiqueta: "Control Almacén / Req.",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_repuestos", esTallerOAdmin),
        },
        {
          href: "/dashboard/tabulador-componentes",
          etiqueta: "Tabulador Componentes",
          icono: <Sliders className="w-4 h-4 shrink-0" />,
          visible: usuario.rol === "DIRECCION" || usuario.rol === "ADMINISTRACION",
        },
        {
          href: "/dashboard/taller/casos",
          etiqueta: "Casos GT / ST",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_servicio", true),
        },
        {
          href: "/dashboard/taller/repuestos",
          etiqueta: "Repuestos Solicitados",
          icono: <Cpu className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_repuestos", esTallerOAdmin),
        },
        {
          href: "/dashboard/taller/mi-resumen",
          etiqueta: "Mi Resumen Técnico",
          icono: <Award className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_resumen", esTallerOAdmin),
        },
      ],
    },
    {
      titulo: "Gestión Administrativa",
      enlaces: [
        {
          href: "/dashboard/fiscal",
          etiqueta: "Gestión Fiscal",
          icono: <Receipt className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("gestion_fiscal", esAdmin),
        },
        {
          href: "/dashboard/laboral",
          etiqueta: "Gestión Laboral",
          icono: <Users className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("gestion_laboral", esAdmin),
        },
        {
          href: "/dashboard/contable",
          etiqueta: "Gestión Contable",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("gestion_contable", esAdmin),
        },
        {
          href: "/dashboard/auditoria",
          etiqueta: "Auditoría",
          icono: <Shield className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("auditoria", esAdmin),
        },
      ],
    },
    {
      titulo: "Finanzas",
      enlaces: [
        {
          href: "/dashboard/direccion",
          etiqueta: "Panel Dirección",
          icono: <BarChart3 className="w-4 h-4 shrink-0" />,
          visible: tieneMod("panel_direccion", esAdmin),
        },
        {
          href: "/dashboard/finanzas/tesoreria",
          etiqueta: "Tesorería y Divisas",
          icono: <ArrowLeftRight className="w-4 h-4 shrink-0" />,
          visible: tieneMod("tesoreria", esAdmin),
        },
        {
          href: "/dashboard/finanzas/pagos",
          etiqueta: "CxC, CxP y Pagos",
          icono: <CheckSquare className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("clientes", esAdmin),
        },
        {
          href: "/dashboard/finanzas/vueltos",
          etiqueta: "Vueltos Pago Móvil",
          icono: <Wallet className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod(
            "vueltos_pago_movil",
            esAdmin || ["ENCARGADO", "LIDER", "LIDER_VENTAS"].includes(usuario.rol)
          ),
        },
        {
          href: "/dashboard/finanzas/apertura",
          etiqueta: "Apertura 01/12/2026",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("apertura_saldos", esAdmin),
        },
        {
          href: "/dashboard/finanzas/contabilidad",
          etiqueta: "Contabilidad y P&L",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0" />,
          visible: tieneMod("gastos", esAdmin),
        },
        {
          href: "/dashboard/finanzas/estados-financieros",
          etiqueta: "Estados Financieros",
          icono: <BarChart3 className="w-4 h-4 shrink-0" />,
          visible: tieneMod("estados_financieros", esAdmin),
        },
        {
          href: "/dashboard/finanzas/prestamos",
          etiqueta: "Préstamos",
          icono: <CreditCard className="w-4 h-4 shrink-0" />,
          visible: tieneMod("prestamos", esAdmin),
        },
        {
          href: "/dashboard/finanzas/utilidades",
          etiqueta: "Reparto Utilidades",
          icono: <Award className="w-4 h-4 shrink-0" />,
          visible: tieneMod("reparto_utilidades", esAdmin),
        },
        {
          href: "/dashboard/finanzas/fiscal",
          etiqueta: "Fiscal · SENIAT",
          icono: <Receipt className="w-4 h-4 shrink-0" />,
          visible: tieneMod("gestion_fiscal", esAdmin),
        },
        {
          href: "/dashboard/finanzas/nomina",
          etiqueta: "Nómina y Laboral",
          icono: <Users className="w-4 h-4 shrink-0" />,
          visible: tieneMod("gestion_laboral", esAdmin),
        },
        {
          href: "/dashboard/finanzas/activos-fijos",
          etiqueta: "Activos Fijos",
          icono: <Building2 className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: tieneMod("activos_fijos", esAdmin),
        },
        {
          href: "/dashboard/finanzas/auditoria",
          etiqueta: "Auditoría Interna",
          icono: <Shield className="w-4 h-4 shrink-0" />,
          visible: tieneMod("auditoria", esAdmin),
        },
        {
          href: "/dashboard/finanzas/cashea",
          etiqueta: "Cashea",
          icono: <CreditCard className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cashea", esAdmin),
        },
        {
          href: "/dashboard/finanzas/conciliacion",
          etiqueta: "Conciliación",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0" />,
          visible: tieneMod("conciliacion_bancaria", esAdmin),
        },
        {
          href: "/dashboard/finanzas/comisiones",
          etiqueta: permisos.puedeLiquidar ? "Comisiones y Cierre" : "Mis Comisiones",
          icono: <BarChart3 className="w-4 h-4 shrink-0" />,
          visible: tieneMod("comisiones", permisos.puedeVerComisiones),
        },
        {
          href: "/dashboard/finanzas/cierre-caja",
          etiqueta: "Cierre de Caja",
          icono: <Receipt className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cierre_diario", true),
        },
      ],
    },
    {
      titulo: "Administración",
      enlaces: [
        {
          href: "/dashboard/usuarios",
          etiqueta: "Personal y Usuarios",
          icono: <Users className="w-4 h-4 shrink-0" />,
          visible: tieneMod("usuarios_permisos", esAdmin),
        },
        {
          href: "/dashboard/usuarios/permisos",
          etiqueta: "Control de Accesos",
          icono: <Shield className="w-4 h-4 shrink-0 text-[#E85A28]" />,
          visible: usuario.rol === "DIRECCION",
        },
      ],
    },
  ]
    .map((g) => ({
      ...g,
      enlaces: g.enlaces.filter((e) => e.visible),
    }))
    .filter((g) => g.enlaces.length > 0);

  const manejarSalir = () => {
    cerrarSesion();
    router.replace("/login");
  };

  return (
    <div className="min-h-screen flex text-[#191818] relative isolate">
      {/* Sidebar escritorio claro translúcido (glassmorphism) */}
      <aside
        className={`hidden lg:flex lg:flex-col bg-white/80 backdrop-blur-lg border-r border-gray-200/70 shadow-[0_8px_30px_rgb(0,0,0,0.04)] shrink-0 z-20 transition-all duration-200 ${
          sidebarColapsado ? "w-[74px]" : "w-64"
        }`}
      >
        {/* Cabecera del Sidebar */}
        <div
          className={`h-16 px-3.5 border-b border-gray-200/70 flex items-center ${
            sidebarColapsado ? "justify-center" : "justify-between"
          }`}
        >
          {sidebarColapsado ? (
            <button
              type="button"
              onClick={() => setSidebarColapsado(false)}
              title="Expandir menú"
              className="cursor-pointer"
            >
              <LogoTekio variante="isotipo" tema="claro" tamano="sm" />
            </button>
          ) : (
            <>
              <LogoTekio variante="horizontal" tema="claro" tamano="sm" />
              <button
                type="button"
                onClick={() => setSidebarColapsado(true)}
                title="Colapsar menú"
                aria-label="Colapsar menú"
                className="p-1.5 rounded-lg text-gray-400 hover:text-[#191818] hover:bg-gray-100/80 transition-colors cursor-pointer"
              >
                <PanelLeftClose className="w-4 h-4" />
              </button>
            </>
          )}
        </div>

        {/* Navegación agrupada por módulos */}
        <nav className="flex-1 overflow-y-auto px-2.5 py-4 space-y-5">
          {grupos.map((grupo) => (
            <div key={grupo.titulo} className="space-y-1">
              {!sidebarColapsado && (
                <p className="px-3 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-gray-400">
                  {grupo.titulo}
                </p>
              )}
              {grupo.enlaces.map((enlace) => {
                const activo = rutaActual === enlace.href;
                return (
                  <Link
                    key={enlace.href}
                    href={enlace.href}
                    title={sidebarColapsado ? enlace.etiqueta : undefined}
                    className={`flex items-center rounded-xl text-[13px] transition-colors ${
                      sidebarColapsado
                        ? "justify-center px-2 py-2.5"
                        : "gap-2.5 px-3 py-2"
                    } ${
                      activo
                        ? "bg-[#FDF0EB] text-[#E85A28] font-bold border-l-[3px] border-[#E85A28]"
                        : "text-[#4B5563] font-medium hover:bg-gray-100/80 hover:text-[#191818]"
                    }`}
                  >
                    {enlace.icono}
                    {!sidebarColapsado && (
                      <span className="truncate">{enlace.etiqueta}</span>
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Pie del Sidebar */}
        <div className="p-3 border-t border-gray-200/70 bg-white/50 space-y-2.5">
          {sidebarColapsado ? (
            <div className="flex flex-col items-center gap-2">
              <button
                type="button"
                onClick={() => setSidebarColapsado(false)}
                title="Expandir menú"
                className="p-2 rounded-lg text-gray-500 hover:text-[#191818] hover:bg-gray-100 cursor-pointer"
              >
                <PanelLeftOpen className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={manejarSalir}
                title="Cerrar sesión"
                className="p-2 rounded-lg text-gray-500 hover:text-[#E85A28] hover:bg-[#FDF0EB] cursor-pointer"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          ) : (
            <>
              <div className="text-xs px-1">
                <p className="font-bold text-[#191818] truncate">
                  {usuario.nombre}
                </p>
                <p className="text-[11px] text-gray-500 truncate">
                  {usuario.correo}
                </p>
              </div>
              <button
                type="button"
                onClick={manejarSalir}
                className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-xl text-xs font-semibold text-[#4B5563] bg-white/80 border border-gray-200 hover:border-[#E85A28] hover:text-[#E85A28] hover:bg-[#FDF0EB]/60 transition-colors cursor-pointer"
              >
                <LogOut className="w-3.5 h-3.5" />
                Cerrar sesión
              </button>
            </>
          )}
        </div>
      </aside>

      {/* Menú móvil claro translúcido */}
      {menuMovilAbierto && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/30 backdrop-blur-xs"
            onClick={() => setMenuMovilAbierto(false)}
          />
          <div className="relative w-72 bg-white/95 backdrop-blur-xl text-[#191818] flex flex-col z-10 shadow-2xl border-r border-gray-200">
            <div className="h-16 px-4 border-b border-gray-200/80 flex items-center justify-between">
              <LogoTekio variante="horizontal" tema="claro" tamano="sm" />
              <button
                type="button"
                onClick={() => setMenuMovilAbierto(false)}
                className="p-1.5 rounded-lg text-gray-500 hover:text-[#191818] hover:bg-gray-100"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <nav className="flex-1 overflow-y-auto p-3 space-y-4">
              {grupos.map((grupo) => (
                <div key={grupo.titulo} className="space-y-1">
                  <p className="px-3 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-gray-400">
                    {grupo.titulo}
                  </p>
                  {grupo.enlaces.map((enlace) => (
                    <Link
                      key={enlace.href}
                      href={enlace.href}
                      onClick={() => setMenuMovilAbierto(false)}
                      className={`flex items-center gap-2.5 px-3 py-2 rounded-xl text-sm ${
                        rutaActual === enlace.href
                          ? "bg-[#FDF0EB] text-[#E85A28] font-bold border-l-[3px] border-[#E85A28]"
                          : "text-[#4B5563] font-medium hover:bg-gray-100 hover:text-[#191818]"
                      }`}
                    >
                      {enlace.icono}
                      <span>{enlace.etiqueta}</span>
                    </Link>
                  ))}
                </div>
              ))}
            </nav>
            <div className="p-4 border-t border-gray-200/80">
              <button
                type="button"
                onClick={manejarSalir}
                className="w-full flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl text-xs font-bold text-white bg-[#E85A28] hover:bg-[#D14D1F]"
              >
                <LogOut className="w-3.5 h-3.5" />
                Cerrar sesión
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Área principal + Topbar translúcida + Marca de agua fija */}
      <div className="flex-1 flex flex-col min-w-0 relative">
        {/* Marca de agua sutil fija detrás del contenido del dashboard */}
        <div
          aria-hidden="true"
          className="marca-agua-tekio pointer-events-none select-none fixed inset-0 lg:left-64 -z-10 flex items-center justify-center opacity-[0.04]"
        >
          <img
            src="/brand/tekio-isotipo.png"
            alt=""
            className="w-[420px] h-[420px] object-contain"
          />
        </div>

        <header className="sticky top-0 z-30 bg-white/75 backdrop-blur-md border-b border-white/60 shadow-[0_4px_20px_rgb(0,0,0,0.03)] px-4 lg:px-6 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Izquierda: botón móvil + píldoras de tasas */}
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => setMenuMovilAbierto(true)}
                aria-label="Abrir menú"
                className="lg:hidden p-2 rounded-xl border border-gray-200/80 bg-white/80 text-[#191818] hover:bg-gray-50"
              >
                <Menu className="w-5 h-5" />
              </button>

              {cargandoTasa ? (
                <div className="h-7 w-72 rounded-lg bg-gray-200/70 animate-pulse" />
              ) : tasaHoy && tasaHoy.permite_bolivares ? (
                <div className="flex flex-wrap items-center gap-1.5 text-xs cifra-tabular">
                  <span
                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border font-bold ${
                      tasaHoy.alerta_proximo_dia_habil
                        ? "bg-amber-50 border-amber-300 text-amber-900"
                        : "bg-white/80 border-gray-200/80 text-[#191818]"
                    }`}
                    title={tasaHoy.alerta_proximo_dia_habil || undefined}
                  >
                    <span className="text-gray-500 font-medium">Tasa BCV:</span>
                    {formatearBs(tasaHoy.tasa_bcv)}
                    {tasaHoy.etiqueta_vigencia_bcv && (
                      <span className="text-[10px] font-semibold text-[#E85A28] ml-0.5">
                        ({tasaHoy.etiqueta_vigencia_bcv})
                      </span>
                    )}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/80 border border-gray-200/80 text-[#191818] font-bold">
                    <span className="text-gray-500 font-medium">USDT</span>
                    {formatearBs(tasaHoy.tasa_usdt)}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#FDF0EB] border border-[#E85A28]/25 text-[#E85A28] font-bold">
                    Recargo {formatearPorcentaje(tasaHoy.recargo_porcentaje)}
                  </span>
                </div>
              ) : (
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-bold">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>
                    {tasaHoy?.alerta ||
                      "Sin tasa del día — Cobros en Bs bloqueados"}
                  </span>
                </div>
              )}

              <button
                type="button"
                onClick={() => void sincronizarTasaHoy()}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-medium text-gray-500 hover:text-[#191818] hover:bg-white/80 transition-colors cursor-pointer"
                title="Sincronizar tasas BCV y USDT ahora"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${cargandoTasa ? "animate-spin" : ""}`} />
                <span className="hidden sm:inline">Actualizar</span>
              </button>
            </div>

            {/* Derecha: Acción Rápida + Escáner QR + En vivo + PWA + Sucursal activa + Perfil de usuario + Campanita de Alertas */}
            <div className="flex items-center gap-2 text-xs ml-auto">
              <EscanerGlobalTopbar />
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setMenuRapidoAbierto((prev) => !prev)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold shadow-xs transition-colors cursor-pointer"
                  title="Accesos rápidos para registrar movimientos o ver reportes"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">Acción Rápida</span>
                </button>
                {menuRapidoAbierto && (
                  <>
                    <div
                      className="fixed inset-0 z-40"
                      onClick={() => setMenuRapidoAbierto(false)}
                    />
                    <div className="absolute right-0 mt-2 w-60 z-50 bg-white rounded-2xl border border-neutral-200 shadow-xl py-2 overflow-hidden">
                      <p className="px-3.5 py-1.5 text-[10px] font-black uppercase tracking-wider text-neutral-400">
                        Registrar movimiento
                      </p>
                      {[
                        { href: "/dashboard/ventas/nueva", label: "Nueva Venta (POS)", perm: "ventas_pos", fb: true },
                        { href: "/dashboard/finanzas/contabilidad", label: "Nuevo Gasto Operativo", perm: "gastos", fb: esAdmin },
                        { href: "/dashboard/finanzas/tesoreria", label: "Tesorería (Ingreso / Egreso / Cambio)", perm: "tesoreria", fb: esAdmin },
                        { href: "/dashboard/finanzas/pagos", label: "Pagos y Nueva CxC", perm: "clientes", fb: esAdmin },
                        { href: "/dashboard/logistica/traslados", label: "Nuevo Traslado de Inventario", perm: "traslados", fb: true },
                        { href: "/dashboard/finanzas/cierre-caja", label: "Cierre de Caja Diario", perm: "cierre_diario", fb: true },
                        { href: "/dashboard/finanzas/conciliacion", label: "Conciliación Bancaria", perm: "conciliacion_bancaria", fb: esAdmin },
                        { href: "/dashboard/logistica/auditoria-inventario", label: "Auditoría Semanal y 80/20", perm: "auditoria_inventario", fb: esLogistica },
                      ]
                        .filter((item) => tieneMod(item.perm, item.fb))
                        .map((item) => (
                          <Link
                            key={item.href}
                            href={item.href}
                            onClick={() => setMenuRapidoAbierto(false)}
                            className="flex items-center gap-2 px-3.5 py-2 text-xs font-semibold text-[#191818] hover:bg-[#FDF0EB] hover:text-[#E85A28] transition-colors"
                          >
                            <Plus className="w-3.5 h-3.5 text-[#E85A28] shrink-0" />
                            <span className="truncate">{item.label}</span>
                          </Link>
                        ))}
                    </div>
                  </>
                )}
              </div>
              <span
                title="Sincronización automática activa: cualquier traslado o movimiento actualiza el sistema sin reiniciar"
                className={`hidden sm:inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border text-[11px] font-semibold transition-colors ${
                  syncReciente
                    ? "bg-emerald-50 border-emerald-300 text-emerald-800"
                    : "bg-white/80 border-gray-200/80 text-gray-600"
                }`}
              >
                <span
                  className={`w-2 h-2 rounded-full ${
                    syncReciente ? "bg-emerald-500 animate-ping" : "bg-emerald-500"
                  }`}
                />
                {syncReciente ? "Actualizado" : "En vivo"}
              </span>
              <InstaladorPwa />
              {usuario.sucursal && (
                <span className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/80 border border-gray-200/80 text-[#191818] font-semibold">
                  <Building2 className="w-3.5 h-3.5 text-[#E85A28]" />
                  {usuario.sucursal.nombre}
                </span>
              )}
              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-white/80 border border-gray-200/80">
                <span className="font-bold text-[#191818] max-w-[140px] truncate">
                  {usuario.nombre}
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#FDF0EB] text-[#E85A28] font-bold text-[10px] tracking-wide">
                  <Shield className="w-2.5 h-2.5" />
                  {usuario.rol}
                </span>
                <button
                  type="button"
                  onClick={() => setModalPassword(true)}
                  className="ml-1 px-2 py-0.5 rounded-md bg-neutral-100 hover:bg-neutral-200 text-[10px] font-bold text-neutral-700 cursor-pointer"
                  title="Cambiar contraseña"
                >
                  Cambiar contraseña
                </button>
              </div>
              <CampanaAlertas />
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-5 lg:p-7 max-w-[1480px] w-full mx-auto min-w-0">
          {avisoPermiso && (
            <div className="mb-4 flex items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50/90 backdrop-blur-md px-4 py-3 text-xs font-semibold text-amber-900 shadow-sm">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                <span>{avisoPermiso}</span>
              </div>
              <button
                type="button"
                onClick={() => setAvisoPermiso(null)}
                className="p-1 rounded-lg hover:bg-amber-100 text-amber-700 cursor-pointer"
                aria-label="Cerrar aviso"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
          {rutaAutorizada ? (
            <>
              {!puedeEditarActual && (
                <div className="mb-4 px-4 py-2.5 rounded-xl bg-sky-50 border border-sky-200 text-sky-900 text-xs font-medium flex items-center gap-2">
                  <Eye className="w-4 h-4 text-sky-600 shrink-0" />
                  <span>
                    <strong>Modo Solo Lectura:</strong> tienes permiso para <strong>VER</strong> este panel, pero la edición está deshabilitada por Dirección.
                  </span>
                </div>
              )}
              {children}
            </>
          ) : (
            <div className="max-w-lg mx-auto my-12 bg-white rounded-2xl border border-red-200 p-8 text-center shadow-sm space-y-4">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-red-50 flex items-center justify-center text-red-600">
                <Shield className="w-7 h-7" />
              </div>
              <div>
                <p className="text-xs font-black uppercase tracking-widest text-red-600">
                  Error 403 · Acceso Restringido
                </p>
                <h2 className="text-xl font-black text-[#191818] mt-1">
                  No tienes permiso para acceder a este módulo
                </h2>
                <p className="text-sm text-neutral-500 mt-1">
                  Si necesitas acceso a esta sección, solicítalo a Dirección desde el Panel de Control de Accesos.
                </p>
              </div>
              <Link
                href="/dashboard"
                className="inline-flex items-center justify-center px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm"
              >
                Volver al Inicio
              </Link>
            </div>
          )}
        </main>
      </div>

      {/* Modal bloqueante de confirmación de recargo diario */}
      <ModalRecargoDiario />
      <ModalCambiarPassword
        abierto={modalPassword || Boolean(usuario?.debe_cambiar_clave)}
        obligatorio={Boolean(usuario?.debe_cambiar_clave)}
        alCerrar={() => {
          if (!usuario?.debe_cambiar_clave) setModalPassword(false);
        }}
        alCompletar={() => {
          setModalPassword(false);
          if (usuario?.debe_cambiar_clave && typeof window !== "undefined") {
            window.location.reload();
          }
        }}
      />
    </div>
  );
}
