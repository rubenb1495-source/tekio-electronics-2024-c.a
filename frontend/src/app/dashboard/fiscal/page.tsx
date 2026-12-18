"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeftRight,
  Building2,
  CreditCard,
  ExternalLink,
  FileText,
  Landmark,
  Receipt,
  Search,
} from "lucide-react";
import ModulePanelLayout, { EstadoBadge } from "@/components/ModulePanelLayout";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal, TasaDiaria } from "@/tipos/dominio";

interface DocumentoFiscalItem {
  id: number;
  tipo_libro: string;
  fecha: string;
  numero_factura: string;
  rif_tercero: string;
  nombre_tercero: string;
  base_imponible: number;
  iva_monto: number;
  igtf_monto: number;
  retencion_iva_monto: number;
  retencion_islr_monto: number;
  total_documento: number;
  moneda: string;
}

interface ObligacionFiscalItem {
  id: number;
  tipo: string;
  periodo: string;
  descripcion: string;
  fecha_vencimiento: string;
  monto_estimado_usd: number;
  estado: string;
}

interface CasheaResumenResp {
  resumen?: {
    total_ventas_cashea?: number;
    total_financiado_usd?: number;
    total_deducciones_usd?: number;
    iva_cashea_usd?: number;
    islr_cashea_usd?: number;
  };
  ventas?: Array<{
    venta_id: number;
    numero_venta: string;
    fecha: string;
    cliente: string;
    cashea_numero_orden: string | null;
    monto_financiado_usd: number;
    iva_cashea_usd: number;
    islr_cashea_usd: number;
    total_deducciones_usd: number;
    estado_conciliacion: string;
  }>;
}

export default function PaginaGestionFiscal() {
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("empresa");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [sucursalSel, setSucursalSel] = useState("");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [tasaHoy, setTasaHoy] = useState<TasaDiaria | null>(null);
  const [historialTasas, setHistorialTasas] = useState<TasaDiaria[]>([]);
  const [documentos, setDocumentos] = useState<DocumentoFiscalItem[]>([]);
  const [obligaciones, setObligaciones] = useState<ObligacionFiscalItem[]>([]);
  const [cashea, setCashea] = useState<CasheaResumenResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [sucs, tHoy, tHist, docs, obls, casheaRes] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<TasaDiaria>("/api/tasas/hoy").catch(() => null),
        solicitarApi<TasaDiaria[]>("/api/tasas").catch(() => []),
        solicitarApi<DocumentoFiscalItem[]>("/api/finanzas/fiscal/documentos").catch(() => []),
        solicitarApi<ObligacionFiscalItem[]>("/api/finanzas/fiscal/obligaciones").catch(() => []),
        solicitarApi<CasheaResumenResp>("/api/finanzas/cashea/resumen").catch(() => null),
      ]);
      setSucursales(sucs);
      setTasaHoy(tHoy);
      setHistorialTasas(tHist);
      setDocumentos(docs);
      setObligaciones(obls);
      setCashea(casheaRes);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Fiscal.");
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const docsFiltrados = documentos.filter((d) => {
    if (desde && d.fecha < desde) return false;
    if (hasta && d.fecha > hasta) return false;
    if (busqueda.trim()) {
      const q = busqueda.toLowerCase();
      return (
        d.numero_factura.toLowerCase().includes(q) ||
        d.nombre_tercero.toLowerCase().includes(q) ||
        d.rif_tercero.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const totalIva = docsFiltrados.reduce((acc, d) => acc + (d.iva_monto || 0), 0);
  const totalRetenciones = docsFiltrados.reduce(
    (acc, d) => acc + (d.retencion_iva_monto || 0) + (d.retencion_islr_monto || 0),
    0
  );
  const obligPend = obligaciones.filter((o) => o.estado !== "PAGADO").length;

  const exportarFiscal = async (formato: "pdf" | "excel") => {
    const ext = formato === "pdf" ? "pdf" : "xlsx";
    const endpoint =
      formato === "pdf"
        ? `/api/finanzas/fiscal/libro-pdf?tipo_libro=VENTA`
        : `/api/finanzas/fiscal/libro-excel?tipo_libro=VENTA`;
    try {
      await descargarPdfApi(endpoint, `Libro_Fiscal_Tekio_${hoy}.${ext}`);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo exportar el reporte fiscal.");
    }
  };

  return (
    <ModulePanelLayout
      titulo="Gestión Fiscal"
      subtitulo="Razón social, RIF, tasas BCV/USDT, retenciones (IVA 16%, ISLR 2%, IGTF), Cashea y libros fiscales."
      iconoTitulo={<Landmark className="w-6 h-6" />}
      sucursales={sucursales}
      sucursalSeleccionada={sucursalSel}
      onSucursalChange={setSucursalSel}
      fechaDesde={desde}
      fechaHasta={hasta}
      onFechaDesdeChange={setDesde}
      onFechaHastaChange={setHasta}
      onActualizar={() => void cargar()}
      onExportarPdf={() => void exportarFiscal("pdf")}
      onExportarExcel={() => void exportarFiscal("excel")}
      cargando={cargando}
      error={error}
      kpis={[
        {
          etiqueta: "Tasa BCV Vigente",
          valor: tasaHoy ? formatearBs(tasaHoy.tasa_bcv) : "—",
          subtitulo: tasaHoy ? `USDT: ${formatearBs(tasaHoy.tasa_usdt)}` : "Sin sincronizar",
          tono: "acento",
          icono: <ArrowLeftRight className="w-4 h-4" />,
        },
        {
          etiqueta: "IVA Registrado",
          valor: formatearUsd(totalIva),
          subtitulo: `${docsFiltrados.length} documentos en rango`,
          icono: <Receipt className="w-4 h-4" />,
        },
        {
          etiqueta: "Retenciones IVA / ISLR",
          valor: formatearUsd(totalRetenciones),
          subtitulo: "IVA 16% · ISLR 2% · IGTF",
          tono: "verde",
          icono: <FileText className="w-4 h-4" />,
        },
        {
          etiqueta: "Obligaciones Pendientes",
          valor: String(obligPend),
          subtitulo: `De ${obligaciones.length} obligaciones fiscales`,
          tono: obligPend > 0 ? "ambar" : "verde",
          icono: <Building2 className="w-4 h-4" />,
        },
      ]}
      tabs={[
        { id: "empresa", etiqueta: "Empresa y Tasas (BCV/USDT)", icono: <Building2 className="w-3.5 h-3.5" /> },
        { id: "impuestos", etiqueta: "Impuestos y Libros", icono: <Receipt className="w-3.5 h-3.5" />, contador: docsFiltrados.length },
        { id: "cashea", etiqueta: "Desglose Fiscal Cashea", icono: <CreditCard className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onTabChange={setTab}
    >
      {tab === "empresa" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm space-y-3">
            <h3 className="text-sm font-black text-[#191818]">Identidad Fiscal de la Empresa</h3>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="p-3 rounded-xl bg-neutral-50 border border-neutral-200">
                <p className="text-neutral-500 font-bold uppercase text-[10px]">Razón Social</p>
                <p className="font-black text-[#191818] mt-0.5">TEKIO ELECTRONICS 2024, C.A.</p>
              </div>
              <div className="p-3 rounded-xl bg-neutral-50 border border-neutral-200">
                <p className="text-neutral-500 font-bold uppercase text-[10px]">RIF</p>
                <p className="font-black text-[#191818] mt-0.5">J-50637518-4</p>
              </div>
              <div className="p-3 rounded-xl bg-neutral-50 border border-neutral-200 col-span-2">
                <p className="text-neutral-500 font-bold uppercase text-[10px]">Sedes Activas ({sucursales.length})</p>
                <p className="font-semibold text-neutral-700 mt-0.5">
                  {sucursales.map((s) => s.nombre).join(" · ") || "—"}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 pt-2">
              <Link
                href="/dashboard/tasas"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#191818] text-white text-xs font-bold"
              >
                Gestionar Tasas BCV / USDT <ExternalLink className="w-3.5 h-3.5" />
              </Link>
              <Link
                href="/dashboard/finanzas/fiscal"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 hover:bg-neutral-50"
              >
                Abrir Editor Fiscal Completo <ExternalLink className="w-3.5 h-3.5" />
              </Link>
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm overflow-x-auto">
            <h3 className="text-sm font-black text-[#191818] mb-3">Historial Reciente BCV / USDT</h3>
            <table className="w-full text-xs tabular-nums">
              <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold">
                <tr>
                  <th className="px-3 py-2 text-left">Fecha</th>
                  <th className="px-3 py-2 text-right">BCV (Bs)</th>
                  <th className="px-3 py-2 text-right">USDT (Bs)</th>
                  <th className="px-3 py-2 text-right">Recargo %</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {historialTasas.slice(0, 8).map((t) => (
                  <tr key={t.id}>
                    <td className="px-3 py-2 font-bold text-[#191818]">{t.fecha}</td>
                    <td className="px-3 py-2 text-right">{formatearBs(t.tasa_bcv)}</td>
                    <td className="px-3 py-2 text-right">{formatearBs(t.tasa_usdt)}</td>
                    <td className="px-3 py-2 text-right font-bold text-[#E85A28]">
                      {Number(t.recargo_porcentaje || 0).toFixed(2)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "impuestos" && (
        <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
          <div className="p-3.5 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-2">
            <div className="relative flex-1 min-w-[220px] max-w-sm">
              <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar factura, RIF o tercero..."
                className="w-full pl-9 pr-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
              />
            </div>
            <Link
              href="/dashboard/finanzas/fiscal"
              className="text-xs font-bold text-[#E85A28] hover:underline inline-flex items-center gap-1"
            >
              Registrar Documento / Obligación <ExternalLink className="w-3.5 h-3.5" />
            </Link>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs tabular-nums">
              <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold">
                <tr>
                  <th className="px-3 py-2.5 text-left">Fecha</th>
                  <th className="px-3 py-2.5 text-left">Libro</th>
                  <th className="px-3 py-2.5 text-left">Factura</th>
                  <th className="px-3 py-2.5 text-left">Tercero / RIF</th>
                  <th className="px-3 py-2.5 text-right">Base</th>
                  <th className="px-3 py-2.5 text-right">IVA</th>
                  <th className="px-3 py-2.5 text-right">Ret. IVA/ISLR</th>
                  <th className="px-3 py-2.5 text-right">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {docsFiltrados.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-neutral-400">
                      Sin documentos fiscales en el rango seleccionado.
                    </td>
                  </tr>
                ) : (
                  docsFiltrados.map((d) => (
                    <tr key={d.id} className="hover:bg-neutral-50/70">
                      <td className="px-3 py-2">{d.fecha}</td>
                      <td className="px-3 py-2"><EstadoBadge estado={d.tipo_libro} variante="neutro" /></td>
                      <td className="px-3 py-2 font-bold text-[#191818]">{d.numero_factura}</td>
                      <td className="px-3 py-2">
                        <span className="font-semibold">{d.nombre_tercero}</span>
                        <span className="block text-[10px] text-neutral-500">{d.rif_tercero}</span>
                      </td>
                      <td className="px-3 py-2 text-right">{formatearUsd(d.base_imponible)}</td>
                      <td className="px-3 py-2 text-right">{formatearUsd(d.iva_monto)}</td>
                      <td className="px-3 py-2 text-right text-amber-700 font-bold">
                        {formatearUsd((d.retencion_iva_monto || 0) + (d.retencion_islr_monto || 0))}
                      </td>
                      <td className="px-3 py-2 text-right font-black text-[#191818]">
                        {formatearUsd(d.total_documento)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "cashea" && (
        <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-black text-[#191818]">Desglose Fiscal de Liquidaciones Cashea</h3>
              <p className="text-xs text-neutral-500">IVA 16% sobre comisión, retención ISLR 2% y conciliación de lotes.</p>
            </div>
            <Link
              href="/dashboard/finanzas/cashea"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#E85A28] text-white text-xs font-bold"
            >
              Ir a Conciliación Cashea <ExternalLink className="w-3.5 h-3.5" />
            </Link>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs tabular-nums">
            <div className="p-3.5 rounded-xl bg-neutral-50 border border-neutral-200">
              <p className="text-neutral-500 font-bold uppercase text-[10px]">Financiado Cashea</p>
              <p className="text-lg font-black text-[#191818] mt-1">
                {formatearUsd(cashea?.resumen?.total_financiado_usd ?? 0)}
              </p>
            </div>
            <div className="p-3.5 rounded-xl bg-neutral-50 border border-neutral-200">
              <p className="text-neutral-500 font-bold uppercase text-[10px]">IVA + ISLR Cashea</p>
              <p className="text-lg font-black text-amber-700 mt-1">
                {formatearUsd((cashea?.resumen?.iva_cashea_usd ?? 0) + (cashea?.resumen?.islr_cashea_usd ?? 0))}
              </p>
            </div>
            <div className="p-3.5 rounded-xl bg-neutral-50 border border-neutral-200">
              <p className="text-neutral-500 font-bold uppercase text-[10px]">Total Deducciones</p>
              <p className="text-lg font-black text-[#E85A28] mt-1">
                {formatearUsd(cashea?.resumen?.total_deducciones_usd ?? 0)}
              </p>
            </div>
          </div>
        </div>
      )}
    </ModulePanelLayout>
  );
}
