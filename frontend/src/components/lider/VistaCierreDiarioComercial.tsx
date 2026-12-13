"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Check,
  Copy,
  FileSpreadsheet,
  FileText,
  MessageCircle,
  RefreshCw,
  ShoppingBag,
  TrendingUp,
  Users,
} from "lucide-react";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

import { usarAutoRefresco } from "@/lib/autoSync";
interface CierreDiarioResp {
  fecha: string;
  sucursal_filtro: string;
  generado_en: string;
  totales: {
    cantidad_ventas: number;
    unidades_vendidas: number;
    monto_total_usd: number;
    por_origen: { LEAD: number; PASILLO: number; OTROS: number };
    por_origen_exacto: Record<string, number>;
    por_metodo_pago: Array<{
      metodo: string;
      moneda: string;
      cantidad: number;
      monto_usd: number;
      es_canje_inventario?: boolean;
    }>;
    cobros_liquidos?: Array<{
      metodo: string;
      moneda: string;
      cantidad: number;
      monto_usd: number;
    }>;
    canjes_no_liquidos?: Array<{
      metodo: string;
      moneda: string;
      cantidad: number;
      monto_usd: number;
    }>;
    total_cobros_liquidos_usd?: number;
    total_canjes_inventario_usd?: number;
  };
  resumen_asesores: Array<{
    asesor_id: number | null;
    asesor_nombre: string;
    sucursal: string;
    cantidad_ventas: number;
    unidades_vendidas: number;
    monto_total_usd: number;
    ventas_lead: number;
    ventas_pasillo: number;
    ventas_otros: number;
    meta_dia_usd: number;
    avance_meta_pct: number | null;
  }>;
  detalle: Array<{
    venta_id: number;
    numero_venta: string;
    sucursal: string;
    asesor: string;
    cliente: string;
    producto: string;
    configuracion: string;
    serial: string;
    cantidad: number;
    origen_venta: string;
    metodos_pago: string;
    monto_usd: number;
  }>;
  texto_whatsapp: string;
}

export default function VistaCierreDiarioComercial() {
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [sucursal, setSucursal] = useState("");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [datos, setDatos] = useState<CierreDiarioResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);
  const [descargando, setDescargando] = useState<"pdf" | "excel" | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (fecha) params.set("fecha", fecha);
      if (sucursal) params.set("sucursal", sucursal);
      const qs = params.toString() ? `?${params.toString()}` : "";
      const [resp, sucs] = await Promise.all([
        solicitarApi<CierreDiarioResp>(`/api/ventas/lider/cierre-diario${qs}`),
        solicitarApi<Sucursal[]>("/api/sucursales"),
      ]);
      setDatos(resp);
      setSucursales(sucs);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el cierre diario comercial."
      );
    } finally {
      setCargando(false);
    }
  }, [fecha, sucursal]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const copiarWhatsapp = async () => {
    if (!datos?.texto_whatsapp) return;
    try {
      await navigator.clipboard.writeText(datos.texto_whatsapp);
      setCopiado(true);
      setTimeout(() => setCopiado(false), 3000);
    } catch {
      setError("No se pudo copiar al portapapeles.");
    }
  };

  const abrirWhatsapp = () => {
    if (!datos?.texto_whatsapp) return;
    const url = `https://wa.me/?text=${encodeURIComponent(datos.texto_whatsapp)}`;
    window.open(url, "_blank", "noopener,noreferrer");
  };

  const descargarArchivo = async (tipo: "pdf" | "excel") => {
    setDescargando(tipo);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (fecha) params.set("fecha", fecha);
      if (sucursal) params.set("sucursal", sucursal);
      const qs = params.toString() ? `?${params.toString()}` : "";
      const ext = tipo === "pdf" ? "pdf" : "xlsx";
      await descargarPdfApi(
        `/api/ventas/lider/cierre-diario/${tipo}${qs}`,
        `Cierre_Diario_Comercial_${fecha}.${ext}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : `No se pudo descargar el ${tipo.toUpperCase()}.`
      );
    } finally {
      setDescargando(null);
    }
  };

  return (
    <div className="space-y-5">
      {/* Barra de filtros y acciones de entrega */}
      <div className="bg-white rounded-2xl border border-neutral-200 p-4 flex flex-wrap items-end justify-between gap-3 shadow-sm">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
              Fecha (Caracas)
            </label>
            <input
              type="date"
              value={fecha}
              onChange={(e) => setFecha(e.target.value)}
              className="px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            />
          </div>
          <div>
            <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
              Sede / Sucursal
            </label>
            <select
              value={sucursal}
              onChange={(e) => setSucursal(e.target.value)}
              className="px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white min-w-[180px]"
            >
              <option value="">Todas las sedes</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            onClick={() => void cargar()}
            disabled={cargando}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 text-sm font-semibold text-neutral-700 hover:bg-neutral-50"
          >
            <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>

        {/* 3 Botones de entrega */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void copiarWhatsapp()}
            disabled={!datos}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm disabled:opacity-50"
          >
            {copiado ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
            {copiado ? "Copiado para WhatsApp" : "Copiar WhatsApp"}
          </button>
          <button
            type="button"
            onClick={abrirWhatsapp}
            disabled={!datos}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-emerald-600 text-emerald-700 hover:bg-emerald-50 text-xs font-bold disabled:opacity-50"
          >
            <MessageCircle className="w-4 h-4" />
            Abrir wa.me
          </button>
          <button
            type="button"
            onClick={() => void descargarArchivo("pdf")}
            disabled={!datos || descargando !== null}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold shadow-sm disabled:opacity-50"
          >
            <FileText className="w-4 h-4" />
            {descargando === "pdf" ? "Generando..." : "Descargar PDF"}
          </button>
          <button
            type="button"
            onClick={() => void descargarArchivo("excel")}
            disabled={!datos || descargando !== null}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm disabled:opacity-50"
          >
            <FileSpreadsheet className="w-4 h-4" />
            {descargando === "excel" ? "Generando..." : "Descargar Excel"}
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm font-medium">
          {error}
        </div>
      )}

      {cargando && !datos ? (
        <div className="p-10 text-center text-sm text-neutral-500 bg-white rounded-2xl border border-neutral-200">
          Generando cierre diario comercial...
        </div>
      ) : datos ? (
        <>
          {/* KPIs Globales */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm">
              <div className="flex items-center justify-between text-neutral-500 text-xs font-bold uppercase">
                <span>Facturado Hoy</span>
                <TrendingUp className="w-4 h-4 text-[#E85A28]" />
              </div>
              <p className="text-2xl font-black text-[#191818] mt-1">
                {formatearUsd(datos.totales.monto_total_usd)}
              </p>
              <p className="text-xs text-neutral-500 mt-0.5">
                {datos.totales.cantidad_ventas} ventas registradas
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm">
              <div className="flex items-center justify-between text-neutral-500 text-xs font-bold uppercase">
                <span>Unidades Vendidas</span>
                <ShoppingBag className="w-4 h-4 text-[#E85A28]" />
              </div>
              <p className="text-2xl font-black text-[#191818] mt-1">
                {datos.totales.unidades_vendidas}
              </p>
              <p className="text-xs text-neutral-500 mt-0.5">
                Sede: {datos.sucursal_filtro}
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm">
              <div className="flex items-center justify-between text-neutral-500 text-xs font-bold uppercase">
                <span>Leads vs. Pasillo</span>
                <Users className="w-4 h-4 text-[#E85A28]" />
              </div>
              <div className="flex items-baseline gap-3 mt-1">
                <span className="text-xl font-black text-sky-700">
                  {datos.totales.por_origen.LEAD} <span className="text-xs font-semibold">Leads</span>
                </span>
                <span className="text-xl font-black text-amber-700">
                  {datos.totales.por_origen.PASILLO} <span className="text-xs font-semibold">Pasillo</span>
                </span>
              </div>
              <p className="text-xs text-neutral-500 mt-0.5">
                Otros canales: {datos.totales.por_origen.OTROS}
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm">
              <p className="text-neutral-500 text-xs font-bold uppercase">
                Cobros Líquidos (Efec. / Bancos / Cashea)
              </p>
              <div className="mt-1.5 space-y-1 max-h-20 overflow-y-auto">
                {(() => {
                  const liquidos =
                    datos.totales.cobros_liquidos ??
                    datos.totales.por_metodo_pago.filter(
                      (m) => !m.metodo.toLowerCase().includes("parte de pago")
                    );
                  const canjes =
                    datos.totales.canjes_no_liquidos ??
                    datos.totales.por_metodo_pago.filter((m) =>
                      m.metodo.toLowerCase().includes("parte de pago")
                    );
                  return (
                    <>
                      {liquidos.length === 0 && canjes.length === 0 ? (
                        <p className="text-xs text-neutral-400">Sin pagos registrados</p>
                      ) : (
                        <>
                          {liquidos.slice(0, 3).map((m) => (
                            <div key={m.metodo} className="flex items-center justify-between text-xs">
                              <span className="truncate text-neutral-700 pr-2">{m.metodo}</span>
                              <span className="font-bold text-[#191818] shrink-0">
                                {formatearUsd(m.monto_usd)}
                              </span>
                            </div>
                          ))}
                          {canjes.length > 0 && (
                            <div className="pt-1.5 mt-1.5 border-t border-amber-200">
                              <p className="text-[10px] font-black uppercase text-amber-800">
                                Canjes / No Líquidos (Entran a Inventario)
                              </p>
                              {canjes.map((c) => (
                                <div key={c.metodo} className="flex items-center justify-between text-xs">
                                  <span className="truncate text-amber-900 pr-2">{c.metodo}</span>
                                  <span className="font-bold text-amber-900 shrink-0">
                                    {formatearUsd(c.monto_usd)}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>
          </div>

          {/* Resumen por Asesor */}
          <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
            <div className="px-4 py-3 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818]">
                Resumen por Asesor ({datos.resumen_asesores.length})
              </h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                  <tr>
                    <th className="px-4 py-2.5 text-left">Asesor</th>
                    <th className="px-3 py-2.5 text-left">Sede</th>
                    <th className="px-3 py-2.5 text-right">Ventas</th>
                    <th className="px-3 py-2.5 text-right">Unidades</th>
                    <th className="px-3 py-2.5 text-right">Leads</th>
                    <th className="px-3 py-2.5 text-right">Pasillo</th>
                    <th className="px-3 py-2.5 text-right">Otros</th>
                    <th className="px-3 py-2.5 text-right">Total USD</th>
                    <th className="px-4 py-2.5 text-right">Meta Día</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {datos.resumen_asesores.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-4 py-8 text-center text-neutral-400">
                        No hay ventas registradas para esta fecha.
                      </td>
                    </tr>
                  ) : (
                    datos.resumen_asesores.map((a, idx) => (
                      <tr key={`${a.asesor_id ?? "t"}-${idx}`} className="hover:bg-neutral-50/70">
                        <td className="px-4 py-2.5 font-bold text-[#191818]">
                          {a.asesor_nombre}
                        </td>
                        <td className="px-3 py-2.5 text-neutral-600">{a.sucursal || "—"}</td>
                        <td className="px-3 py-2.5 text-right font-semibold">{a.cantidad_ventas}</td>
                        <td className="px-3 py-2.5 text-right font-semibold">{a.unidades_vendidas}</td>
                        <td className="px-3 py-2.5 text-right text-sky-700 font-bold">{a.ventas_lead}</td>
                        <td className="px-3 py-2.5 text-right text-amber-700 font-bold">{a.ventas_pasillo}</td>
                        <td className="px-3 py-2.5 text-right text-neutral-600">{a.ventas_otros}</td>
                        <td className="px-3 py-2.5 text-right font-black text-[#191818]">
                          {formatearUsd(a.monto_total_usd)}
                        </td>
                        <td className="px-4 py-2.5 text-right text-xs">
                          {a.meta_dia_usd > 0 ? (
                            <span className="font-semibold text-neutral-700">
                              {formatearUsd(a.meta_dia_usd)}{" "}
                              {a.avance_meta_pct !== null && (
                                <span
                                  className={`ml-1 px-1.5 py-0.5 rounded-full text-[10px] font-bold ${
                                    a.avance_meta_pct >= 100
                                      ? "bg-emerald-100 text-emerald-700"
                                      : "bg-orange-100 text-[#E85A28]"
                                  }`}
                                >
                                  {a.avance_meta_pct}%
                                </span>
                              )}
                            </span>
                          ) : (
                            <span className="text-neutral-400">—</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Detalle línea por línea */}
          <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
            <div className="px-4 py-3 border-b border-neutral-100">
              <h3 className="text-sm font-black text-[#191818]">
                Detalle de Ventas y Equipos ({datos.detalle.length} líneas)
              </h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                  <tr>
                    <th className="px-3 py-2.5 text-left">Nota</th>
                    <th className="px-3 py-2.5 text-left">Asesor</th>
                    <th className="px-3 py-2.5 text-left">Cliente</th>
                    <th className="px-3 py-2.5 text-left">Equipo / Producto</th>
                    <th className="px-3 py-2.5 text-left">Serial</th>
                    <th className="px-3 py-2.5 text-left">Origen</th>
                    <th className="px-3 py-2.5 text-left">Pago</th>
                    <th className="px-3 py-2.5 text-right">Monto USD</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {datos.detalle.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="px-4 py-8 text-center text-neutral-400">
                        Sin movimientos en la fecha seleccionada.
                      </td>
                    </tr>
                  ) : (
                    datos.detalle.map((d, i) => (
                      <tr key={`${d.venta_id}-${i}`} className="hover:bg-neutral-50/70">
                        <td className="px-3 py-2 font-bold text-[#191818]">{d.numero_venta}</td>
                        <td className="px-3 py-2 text-neutral-700">{d.asesor}</td>
                        <td className="px-3 py-2 text-neutral-700">{d.cliente}</td>
                        <td className="px-3 py-2">
                          <span className="font-semibold text-[#191818]">{d.producto}</span>
                          {d.configuracion && (
                            <span className="block text-[11px] text-neutral-500">
                              {d.configuracion}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono text-neutral-600">{d.serial || "—"}</td>
                        <td className="px-3 py-2">
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-neutral-100 text-neutral-700">
                            {d.origen_venta}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-neutral-600">{d.metodos_pago}</td>
                        <td className="px-3 py-2 text-right font-bold text-[#191818]">
                          {formatearUsd(d.monto_usd)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
