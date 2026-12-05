"use client";

import React from "react";
import { FileSpreadsheet, FileText, RefreshCw } from "lucide-react";
import { usarAutoRefresco } from "@/lib/autoSync";

export interface KpiModuloItem {
  etiqueta: string;
  valor: string;
  subtitulo?: string;
  tono?: "default" | "acento" | "verde" | "ambar" | "rojo";
  icono?: React.ReactNode;
}

export interface TabModuloItem {
  id: string;
  etiqueta: string;
  icono?: React.ReactNode;
  contador?: number;
}

export interface SucursalOpcion {
  id: number;
  nombre: string;
}

interface ModulePanelLayoutProps {
  titulo: string;
  subtitulo: string;
  iconoTitulo?: React.ReactNode;
  sucursales?: SucursalOpcion[];
  sucursalSeleccionada?: string;
  onSucursalChange?: (val: string) => void;
  fechaDesde?: string;
  fechaHasta?: string;
  onFechaDesdeChange?: (val: string) => void;
  onFechaHastaChange?: (val: string) => void;
  accionPrincipal?: {
    etiqueta: string;
    onClick: () => void;
    icono?: React.ReactNode;
    deshabilitado?: boolean;
  };
  onExportarPdf?: () => void;
  onExportarExcel?: () => void;
  onActualizar?: () => void;
  cargando?: boolean;
  kpis: KpiModuloItem[];
  tabs: TabModuloItem[];
  tabActiva: string;
  onTabChange: (id: string) => void;
  error?: string | null;
  exito?: string | null;
  children: React.ReactNode;
}

export function EstadoBadge({
  estado,
  variante,
}: {
  estado: string;
  variante?: "ok" | "pendiente" | "alerta" | "neutro";
}) {
  const estUp = estado.toUpperCase();
  const tipo =
    variante ||
    (estUp.includes("PAGAD") || estUp.includes("CUADRAD") || estUp.includes("ACTIV") || estUp === "OK"
      ? "ok"
      : estUp.includes("PEND") || estUp.includes("BORRAD") || estUp.includes("PROCES")
      ? "pendiente"
      : estUp.includes("BLOQ") || estUp.includes("ANUL") || estUp.includes("ALERT") || estUp.includes("ERROR") || estUp.includes("DESCUAD")
      ? "alerta"
      : "neutro");

  const clases =
    tipo === "ok"
      ? "bg-emerald-100 text-emerald-800 border-emerald-200"
      : tipo === "pendiente"
      ? "bg-amber-100 text-amber-800 border-amber-200"
      : tipo === "alerta"
      ? "bg-red-100 text-red-700 border-red-200"
      : "bg-neutral-100 text-neutral-700 border-neutral-200";

  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-bold border ${clases}`}>
      {estado}
    </span>
  );
}

export default function ModulePanelLayout({
  titulo,
  subtitulo,
  iconoTitulo,
  sucursales,
  sucursalSeleccionada,
  onSucursalChange,
  fechaDesde,
  fechaHasta,
  onFechaDesdeChange,
  onFechaHastaChange,
  accionPrincipal,
  onExportarPdf,
  onExportarExcel,
  onActualizar,
  cargando,
  kpis,
  tabs,
  tabActiva,
  onTabChange,
  error,
  exito,
  children,
}: ModulePanelLayoutProps) {
  usarAutoRefresco(onActualizar, { deshabilitado: !onActualizar });

  return (
    <div className="space-y-5">
      {/* 1. Encabezado Unificado */}
      <div className="bg-white rounded-2xl border border-neutral-200 p-4 sm:p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl sm:text-2xl font-black text-[#191818] tracking-tight flex items-center gap-2">
              {iconoTitulo && <span className="text-[#E85A28]">{iconoTitulo}</span>}
              {titulo}
            </h1>
            <p className="text-xs sm:text-sm text-neutral-500 mt-0.5">{subtitulo}</p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {accionPrincipal && (
              <button
                type="button"
                onClick={accionPrincipal.onClick}
                disabled={accionPrincipal.deshabilitado}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm transition disabled:opacity-50 cursor-pointer"
              >
                {accionPrincipal.icono}
                {accionPrincipal.etiqueta}
              </button>
            )}
            {onExportarPdf && (
              <button
                type="button"
                onClick={onExportarPdf}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold shadow-sm transition cursor-pointer"
              >
                <FileText className="w-3.5 h-3.5" />
                Exportar PDF
              </button>
            )}
            {onExportarExcel && (
              <button
                type="button"
                onClick={onExportarExcel}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-[#191818] text-xs font-bold transition cursor-pointer"
              >
                <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-700" />
                Exportar Excel
              </button>
            )}
            {onActualizar && (
              <button
                type="button"
                onClick={onActualizar}
                disabled={cargando}
                title="Actualizar"
                className="p-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-neutral-700 transition cursor-pointer"
              >
                <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
              </button>
            )}
          </div>
        </div>

        {(sucursales || onFechaDesdeChange || onFechaHastaChange) && (
          <div className="flex flex-wrap items-end gap-3 pt-2 border-t border-neutral-100">
            {sucursales && onSucursalChange && (
              <div>
                <label className="block text-[10px] font-bold uppercase text-neutral-500 mb-1">
                  Sucursal / Almacén
                </label>
                <select
                  value={sucursalSeleccionada ?? ""}
                  onChange={(e) => onSucursalChange(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-semibold bg-white min-w-[180px]"
                >
                  <option value="">Todas las sedes</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {onFechaDesdeChange && (
              <div>
                <label className="block text-[10px] font-bold uppercase text-neutral-500 mb-1">
                  Desde
                </label>
                <input
                  type="date"
                  value={fechaDesde ?? ""}
                  onChange={(e) => onFechaDesdeChange(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-semibold bg-white"
                />
              </div>
            )}
            {onFechaHastaChange && (
              <div>
                <label className="block text-[10px] font-bold uppercase text-neutral-500 mb-1">
                  Hasta
                </label>
                <input
                  type="date"
                  value={fechaHasta ?? ""}
                  onChange={(e) => onFechaHastaChange(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-semibold bg-white"
                />
              </div>
            )}
          </div>
        )}
      </div>

      {/* 2. Fila de 4 Tarjetas KPI */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {kpis.slice(0, 4).map((kpi, idx) => {
          const colorVal =
            kpi.tono === "acento"
              ? "text-[#E85A28]"
              : kpi.tono === "verde"
              ? "text-emerald-700"
              : kpi.tono === "ambar"
              ? "text-amber-700"
              : kpi.tono === "rojo"
              ? "text-red-700"
              : "text-[#191818]";
          return (
            <div
              key={`${kpi.etiqueta}-${idx}`}
              className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm flex flex-col justify-between min-h-[104px]"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-bold uppercase tracking-wide text-neutral-500">
                  {kpi.etiqueta}
                </span>
                {kpi.icono && <span className="text-neutral-400">{kpi.icono}</span>}
              </div>
              <p className={`text-2xl font-black tabular-nums mt-1.5 ${colorVal}`}>
                {kpi.valor}
              </p>
              {kpi.subtitulo && (
                <p className="text-xs text-neutral-500 mt-1 truncate">{kpi.subtitulo}</p>
              )}
            </div>
          );
        })}
      </div>

      {/* 3. Pestañas Internas (Tabs) */}
      <div className="flex flex-wrap gap-2 border-b border-neutral-200 pb-2.5">
        {tabs.map((t) => {
          const activa = t.id === tabActiva;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => onTabChange(t.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
                activa
                  ? "bg-[#191818] text-white shadow-sm"
                  : "bg-white border border-neutral-200 text-neutral-700 hover:bg-neutral-50"
              }`}
            >
              {t.icono}
              <span>{t.etiqueta}</span>
              {t.contador !== undefined && (
                <span
                  className={`px-1.5 py-0.5 rounded-full text-[10px] font-black tabular-nums ${
                    activa ? "bg-[#E85A28] text-white" : "bg-neutral-100 text-neutral-600"
                  }`}
                >
                  {t.contador}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm font-medium">
          {error}
        </div>
      )}
      {exito && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm font-medium">
          {exito}
        </div>
      )}

      {/* 4. Contenido del módulo */}
      <div>{children}</div>
    </div>
  );
}
