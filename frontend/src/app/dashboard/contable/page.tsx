"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  BookOpen,
  Boxes,
  CheckCircle2,
  ExternalLink,
  Scale,
  Search,
  TrendingUp,
} from "lucide-react";
import ModulePanelLayout, { EstadoBadge } from "@/components/ModulePanelLayout";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface BalanceResp {
  ecuacion_cuadrada: boolean;
  diferencia_usd: number;
  activos: { total_usd: number; activos_fijos_usd?: number };
  pasivos: { total_usd: number };
  patrimonio: { total_usd: number };
}

interface EstadoResultadosResp {
  ingresos_totales_usd?: number;
  costos_ventas_usd?: number;
  gastos_operativos_usd?: number;
  utilidad_neta_usd?: number;
}

interface AsientoItem {
  id: number;
  numero: string;
  fecha: string;
  modulo_origen: string;
  descripcion: string;
  total_debe_usd: number;
  total_haber_usd: number;
  cuadrado: boolean;
}

export default function PaginaGestionContable() {
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("balance");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [sucursalSel, setSucursalSel] = useState("");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [balance, setBalance] = useState<BalanceResp | null>(null);
  const [pnl, setPnl] = useState<EstadoResultadosResp | null>(null);
  const [asientos, setAsientos] = useState<AsientoItem[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (desde) qs.set("fecha_inicio", desde);
      if (hasta) qs.set("fecha_fin", hasta);
      const [sucs, bal, er, asis] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<BalanceResp>("/api/finanzas/estados/balance-general").catch(() => null),
        solicitarApi<EstadoResultadosResp>(
          `/api/finanzas/estado-resultados?${qs.toString()}`
        ).catch(() => null),
        solicitarApi<AsientoItem[]>("/api/finanzas/contabilidad/asientos").catch(() => []),
      ]);
      setSucursales(sucs);
      setBalance(bal);
      setPnl(er);
      setAsientos(asis);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Contable.");
    } finally {
      setCargando(false);
    }
  }, [desde, hasta]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const asientosFiltrados = asientos.filter((a) => {
    if (desde && a.fecha < desde) return false;
    if (hasta && a.fecha > hasta) return false;
    if (busqueda.trim()) {
      const q = busqueda.toLowerCase();
      return (
        a.numero.toLowerCase().includes(q) ||
        a.modulo_origen.toLowerCase().includes(q) ||
        a.descripcion.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const exportarPnl = async (formato: "pdf" | "excel") => {
    const ext = formato === "pdf" ? "pdf" : "xlsx";
    const endpoint =
      formato === "pdf"
        ? `/api/finanzas/estado-resultados/pdf?fecha_inicio=${desde}&fecha_fin=${hasta}`
        : `/api/finanzas/estado-resultados/excel?fecha_inicio=${desde}&fecha_fin=${hasta}`;
    try {
      await descargarPdfApi(endpoint, `Estado_Resultados_Tekio_${hoy}.${ext}`);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo exportar el reporte.");
    }
  };

  return (
    <ModulePanelLayout
      titulo="Gestión Contable"
      subtitulo="Plan de cuentas, libro diario en partida doble, Balance General en vivo, Estado de Resultados (P&L) y Activos Fijos."
      iconoTitulo={<Scale className="w-6 h-6" />}
      sucursales={sucursales}
      sucursalSeleccionada={sucursalSel}
      onSucursalChange={setSucursalSel}
      fechaDesde={desde}
      fechaHasta={hasta}
      onFechaDesdeChange={setDesde}
      onFechaHastaChange={setHasta}
      onActualizar={() => void cargar()}
      onExportarPdf={() => void exportarPnl("pdf")}
      onExportarExcel={() => void exportarPnl("excel")}
      cargando={cargando}
      error={error}
      kpis={[
        {
          etiqueta: "Activos Totales",
          valor: formatearUsd(balance?.activos?.total_usd ?? 0),
          subtitulo: `Activos Fijos: ${formatearUsd(balance?.activos?.activos_fijos_usd ?? 0)}`,
          icono: <Scale className="w-4 h-4" />,
        },
        {
          etiqueta: "Pasivos + Patrimonio",
          valor: formatearUsd((balance?.pasivos?.total_usd ?? 0) + (balance?.patrimonio?.total_usd ?? 0)),
          subtitulo: `Pasivo: ${formatearUsd(balance?.pasivos?.total_usd ?? 0)}`,
          icono: <BookOpen className="w-4 h-4" />,
        },
        {
          etiqueta: "Ecuación Contable",
          valor: balance?.ecuacion_cuadrada ? "CUADRADO" : "DESCUADRE",
          subtitulo: `Varianza: ${formatearUsd(balance?.diferencia_usd ?? 0)}`,
          tono: balance?.ecuacion_cuadrada ? "verde" : "rojo",
          icono: <CheckCircle2 className="w-4 h-4" />,
        },
        {
          etiqueta: "Utilidad Neta (P&L)",
          valor: formatearUsd(pnl?.utilidad_neta_usd ?? 0),
          subtitulo: `Ingresos: ${formatearUsd(pnl?.ingresos_totales_usd ?? 0)}`,
          tono: (pnl?.utilidad_neta_usd ?? 0) >= 0 ? "acento" : "rojo",
          icono: <TrendingUp className="w-4 h-4" />,
        },
      ]}
      tabs={[
        { id: "balance", etiqueta: "Balance General y P&L", icono: <Scale className="w-3.5 h-3.5" /> },
        { id: "diario", etiqueta: "Libro Diario y Asientos", icono: <BookOpen className="w-3.5 h-3.5" />, contador: asientosFiltrados.length },
        { id: "activos", etiqueta: "Activos Fijos y Apertura", icono: <Boxes className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onTabChange={setTab}
    >
      {tab === "balance" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818]">Balance General (Partida Doble)</h3>
              <EstadoBadge
                estado={balance?.ecuacion_cuadrada ? "CUADRADO · $0.00" : "REVISAR"}
                variante={balance?.ecuacion_cuadrada ? "ok" : "alerta"}
              />
            </div>
            <div className="space-y-2 text-xs tabular-nums">
              <div className="flex justify-between p-2.5 rounded-xl bg-neutral-50">
                <span className="font-semibold text-neutral-700">Total Activos</span>
                <span className="font-black text-[#191818]">{formatearUsd(balance?.activos?.total_usd ?? 0)}</span>
              </div>
              <div className="flex justify-between p-2.5 rounded-xl bg-neutral-50">
                <span className="font-semibold text-neutral-700">Total Pasivos</span>
                <span className="font-black text-[#191818]">{formatearUsd(balance?.pasivos?.total_usd ?? 0)}</span>
              </div>
              <div className="flex justify-between p-2.5 rounded-xl bg-neutral-50">
                <span className="font-semibold text-neutral-700">Total Patrimonio</span>
                <span className="font-black text-[#191818]">{formatearUsd(balance?.patrimonio?.total_usd ?? 0)}</span>
              </div>
            </div>
            <Link
              href="/dashboard/finanzas/estados-financieros"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#191818] text-white text-xs font-bold"
            >
              Ver Estados Financieros Detallados <ExternalLink className="w-3.5 h-3.5" />
            </Link>
          </div>

          <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm space-y-3">
            <h3 className="text-sm font-black text-[#191818]">Estado de Resultados (P&L)</h3>
            <div className="space-y-2 text-xs tabular-nums">
              <div className="flex justify-between p-2.5 rounded-xl bg-neutral-50">
                <span className="font-semibold text-neutral-700">Ingresos Operativos</span>
                <span className="font-black text-emerald-700">{formatearUsd(pnl?.ingresos_totales_usd ?? 0)}</span>
              </div>
              <div className="flex justify-between p-2.5 rounded-xl bg-neutral-50">
                <span className="font-semibold text-neutral-700">Costo de Ventas</span>
                <span className="font-black text-neutral-800">{formatearUsd(pnl?.costos_ventas_usd ?? 0)}</span>
              </div>
              <div className="flex justify-between p-2.5 rounded-xl bg-neutral-50">
                <span className="font-semibold text-neutral-700">Gastos Operativos</span>
                <span className="font-black text-red-700">{formatearUsd(pnl?.gastos_operativos_usd ?? 0)}</span>
              </div>
              <div className="flex justify-between p-2.5 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30">
                <span className="font-black text-[#191818]">Utilidad Neta</span>
                <span className="font-black text-[#E85A28]">{formatearUsd(pnl?.utilidad_neta_usd ?? 0)}</span>
              </div>
            </div>
            <Link
              href="/dashboard/finanzas/contabilidad"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 hover:bg-neutral-50"
            >
              Ir a Gastos y Contabilidad <ExternalLink className="w-3.5 h-3.5" />
            </Link>
          </div>
        </div>
      )}

      {tab === "diario" && (
        <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
          <div className="p-3.5 border-b border-neutral-100 flex items-center justify-between gap-2">
            <div className="relative flex-1 max-w-sm">
              <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar asiento, módulo o descripción..."
                className="w-full pl-9 pr-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
              />
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs tabular-nums">
              <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold">
                <tr>
                  <th className="px-3 py-2.5 text-left">Asiento</th>
                  <th className="px-3 py-2.5 text-left">Fecha</th>
                  <th className="px-3 py-2.5 text-left">Módulo</th>
                  <th className="px-3 py-2.5 text-left">Descripción</th>
                  <th className="px-3 py-2.5 text-right">Debe</th>
                  <th className="px-3 py-2.5 text-right">Haber</th>
                  <th className="px-3 py-2.5 text-right">Estado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {asientosFiltrados.slice(0, 50).map((a) => (
                  <tr key={a.id} className="hover:bg-neutral-50/70">
                    <td className="px-3 py-2 font-bold text-[#191818]">{a.numero}</td>
                    <td className="px-3 py-2">{a.fecha}</td>
                    <td className="px-3 py-2"><EstadoBadge estado={a.modulo_origen} variante="neutro" /></td>
                    <td className="px-3 py-2 text-neutral-700 max-w-md truncate">{a.descripcion}</td>
                    <td className="px-3 py-2 text-right font-bold">{formatearUsd(a.total_debe_usd)}</td>
                    <td className="px-3 py-2 text-right font-bold">{formatearUsd(a.total_haber_usd)}</td>
                    <td className="px-3 py-2 text-right">
                      <EstadoBadge estado={a.cuadrado ? "CUADRADO" : "DESCUADRE"} variante={a.cuadrado ? "ok" : "alerta"} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "activos" && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm flex flex-col justify-between gap-3">
            <div>
              <h3 className="text-sm font-black text-[#191818]">Inventario de Activos Fijos por Sede y Almacén</h3>
              <p className="text-xs text-neutral-600 mt-1">
                Registro individual, plantilla Excel oficial, carga masiva en 2 pasos, traslados con acta PDF y asiento contable automático en cuenta 1.2.01.
              </p>
            </div>
            <Link
              href="/dashboard/finanzas/activos-fijos"
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] text-white text-xs font-bold"
            >
              Abrir Activos Fijos <ExternalLink className="w-4 h-4" />
            </Link>
          </div>
          <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm flex flex-col justify-between gap-3">
            <div>
              <h3 className="text-sm font-black text-[#191818]">Saldos Iniciales, Tesorería y Préstamos</h3>
              <p className="text-xs text-neutral-600 mt-1">
                Gestión de cajas/bancos, conciliación bancaria, cambios de divisa y préstamos por pagar/cobrar.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                href="/dashboard/finanzas/tesoreria"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#191818] text-white text-xs font-bold"
              >
                Tesorería <ExternalLink className="w-3.5 h-3.5" />
              </Link>
              <Link
                href="/dashboard/finanzas/prestamos"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700"
              >
                Préstamos <ExternalLink className="w-3.5 h-3.5" />
              </Link>
            </div>
          </div>
        </div>
      )}
    </ModulePanelLayout>
  );
}
