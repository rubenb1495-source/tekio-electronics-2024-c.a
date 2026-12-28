"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  FileText,
  Printer,
  RefreshCw,
  Search,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import BotonReciboEgresoPdf from "@/components/BotonReciboEgresoPdf";

interface TerceroResumenEstado {
  tercero_id: number;
  nombre: string;
  rif_cedula: string;
  cxc_pendiente_usd: number;
  cxp_pendiente_usd: number;
  saldo_neto_usd: number;
  total_cxc_docs: number;
  total_cxp_docs: number;
  total_operaciones: number;
}

interface DetalleEstadoCuentaTercero {
  tercero: {
    id: number;
    nombre: string;
    rif_cedula: string;
    telefono: string;
  };
  resumen: {
    cxc_pendiente_usd: number;
    cxp_pendiente_usd: number;
    saldo_neto_usd: number;
    total_cxc_historicas_usd: number;
    total_cxp_historicas_usd: number;
  };
  compras_cxp: {
    id: number;
    numero_compra: string;
    fecha: string;
    factura_orden: string;
    monto_usd: number;
    saldo_pendiente_usd: number;
    estado: string;
    nota: string;
  }[];
  cuentas_por_cobrar: {
    id: number;
    numero_venta: string;
    fecha: string;
    tipo: string;
    monto_original_usd: number;
    saldo_pendiente_usd: number;
    estado: string;
    observaciones: string;
  }[];
  movimientos_contables: {
    asiento_id: number;
    fecha: string;
    referencia: string;
    modulo: string;
    descripcion: string;
    lineas: {
      cuenta_codigo: string;
      cuenta_nombre: string;
      debe_usd: number;
      haber_usd: number;
      descripcion: string;
    }[];
  }[];
}

export default function PanelEstadoCuentaTerceros() {
  const [terceros, setTerceros] = useState<TerceroResumenEstado[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [seleccionadoId, setSeleccionadoId] = useState<number | null>(null);
  const [detalle, setDetalle] = useState<DetalleEstadoCuentaTercero | null>(null);
  const [cargandoLista, setCargandoLista] = useState(true);
  const [cargandoDetalle, setCargandoDetalle] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const cargarLista = useCallback(async () => {
    setCargandoLista(true);
    setError(null);
    try {
      const lista = await solicitarApi<TerceroResumenEstado[]>(
        "/api/finanzas/estado-cuenta-terceros"
      );
      setTerceros(lista);
      if (lista.length > 0 && seleccionadoId === null) {
        const mega = lista.find((t) =>
          t.nombre.toLowerCase().includes("megalaptop")
        );
        setSeleccionadoId(mega ? mega.tercero_id : lista[0].tercero_id);
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la lista de terceros."
      );
    } finally {
      setCargandoLista(false);
    }
  }, [seleccionadoId]);

  const cargarDetalle = useCallback(async (id: number) => {
    setCargandoDetalle(true);
    setError(null);
    try {
      const data = await solicitarApi<DetalleEstadoCuentaTercero>(
        `/api/finanzas/estado-cuenta-terceros/${id}`
      );
      setDetalle(data);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el estado de cuenta del tercero."
      );
    } finally {
      setCargandoDetalle(false);
    }
  }, []);

  useEffect(() => {
    void cargarLista();
  }, [cargarLista]);

  useEffect(() => {
    if (seleccionadoId !== null) {
      void cargarDetalle(seleccionadoId);
    }
  }, [seleccionadoId, cargarDetalle]);

  const tercerosFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return terceros;
    return terceros.filter((t) =>
      `${t.nombre} ${t.rif_cedula}`.toLowerCase().includes(q)
    );
  }, [terceros, busqueda]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
      {/* Panel izquierdo: Lista de terceros */}
      <div className="lg:col-span-4 bg-white rounded-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[760px]">
        <div className="p-4 border-b border-slate-200 space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-black text-slate-900 flex items-center gap-1.5">
              <BookOpen className="w-4 h-4 text-[#E85A28]" />
              Terceros con Historial ({terceros.length})
            </h3>
            <button
              type="button"
              onClick={() => void cargarLista()}
              className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              title="Actualizar"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar MegaLaptop, Alfa, empleado..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 text-xs"
            />
          </div>
        </div>

        <div className="overflow-y-auto divide-y divide-slate-100 flex-1">
          {cargandoLista ? (
            <div className="p-6 text-center text-xs text-slate-500">
              Cargando terceros...
            </div>
          ) : tercerosFiltrados.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500">
              No hay terceros con historial de CxC o CxP.
            </div>
          ) : (
            tercerosFiltrados.map((t) => {
              const activo = t.tercero_id === seleccionadoId;
              return (
                <button
                  key={t.tercero_id}
                  type="button"
                  onClick={() => setSeleccionadoId(t.tercero_id)}
                  className={`w-full text-left p-3.5 transition cursor-pointer ${
                    activo
                      ? "bg-orange-50/80 border-l-4 border-l-[#E85A28]"
                      : "hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-bold text-slate-900">
                        {t.nombre}
                      </p>
                      <p className="text-[11px] text-slate-500">
                        {t.rif_cedula || "Sin RIF"} · {t.total_cxc_docs} CxC ·{" "}
                        {t.total_cxp_docs} CxP
                      </p>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-black tabular-nums whitespace-nowrap ${
                        t.saldo_neto_usd > 0
                          ? "bg-emerald-100 text-emerald-800"
                          : t.saldo_neto_usd < 0
                            ? "bg-indigo-100 text-indigo-800"
                            : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {t.saldo_neto_usd > 0
                        ? `+${formatearUsd(t.saldo_neto_usd)}`
                        : formatearUsd(t.saldo_neto_usd)}
                    </span>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>

      {/* Panel derecho: Estado de cuenta detallado */}
      <div className="lg:col-span-8 space-y-4">
        {error && (
          <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {cargandoDetalle || !detalle ? (
          <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-sm text-slate-500">
            {cargandoDetalle
              ? "Cargando estado de cuenta completo..."
              : "Selecciona un tercero a la izquierda para ver su historial completo de CxC, CxP y cruces."}
          </div>
        ) : (
          <>
            {/* Encabezado y KPIs del Tercero */}
            <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-black text-slate-900">
                    Estado de Cuenta · {detalle.tercero.nombre}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {detalle.tercero.rif_cedula || "Sin documento"}
                    {detalle.tercero.telefono
                      ? ` · Tel: ${detalle.tercero.telefono}`
                      : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Imprimir / PDF
                </button>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3 rounded-xl bg-orange-50 border border-orange-200">
                  <p className="text-[11px] font-bold text-slate-600 uppercase">
                    CxC Pendiente
                  </p>
                  <p className="text-lg font-black text-[#C9461A] tabular-nums">
                    {formatearUsd(detalle.resumen.cxc_pendiente_usd)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200">
                  <p className="text-[11px] font-bold text-slate-600 uppercase">
                    CxP Pendiente
                  </p>
                  <p className="text-lg font-black text-indigo-800 tabular-nums">
                    {formatearUsd(detalle.resumen.cxp_pendiente_usd)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200">
                  <p className="text-[11px] font-bold text-slate-600 uppercase">
                    Saldo Neto
                  </p>
                  <p className="text-lg font-black text-emerald-800 tabular-nums">
                    {formatearUsd(detalle.resumen.saldo_neto_usd)}
                  </p>
                  <p className="text-[10px] font-semibold text-emerald-700">
                    {detalle.resumen.saldo_neto_usd > 0
                      ? "A favor de Tekio"
                      : detalle.resumen.saldo_neto_usd < 0
                        ? "Por pagar al tercero"
                        : "Cuenta saldada"}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-[11px] font-bold text-slate-600 uppercase">
                    Histórico CxP / CxC
                  </p>
                  <p className="text-xs font-bold text-slate-800 mt-1 tabular-nums">
                    CxP: {formatearUsd(detalle.resumen.total_cxp_historicas_usd)}
                  </p>
                  <p className="text-xs font-bold text-slate-800 tabular-nums">
                    CxC: {formatearUsd(detalle.resumen.total_cxc_historicas_usd)}
                  </p>
                </div>
              </div>
            </div>

            {/* 1. Compras y Cuentas por Pagar (Pendientes y Saldadas) */}
            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 font-bold text-xs uppercase text-slate-700">
                1. Compras y Cuentas por Pagar ({detalle.compras_cxp.length})
              </div>
              {detalle.compras_cxp.length === 0 ? (
                <p className="p-5 text-xs text-slate-500">
                  Sin compras ni CxP registradas para este tercero.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50/70 border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="px-3.5 py-2.5">Fecha / Código</th>
                        <th className="px-3.5 py-2.5">Detalle / Observación</th>
                        <th className="px-3.5 py-2.5 text-right">Monto</th>
                        <th className="px-3.5 py-2.5 text-right">Saldo Pend.</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {detalle.compras_cxp.map((c) => (
                        <tr key={c.id}>
                          <td className="px-3.5 py-2.5 align-top whitespace-nowrap">
                            <span className="font-mono font-bold text-slate-900">
                              {c.numero_compra}
                            </span>
                            <span className="block text-[11px] text-slate-500">
                              {c.fecha}
                              {c.factura_orden ? ` · ${c.factura_orden}` : ""}
                            </span>
                          </td>
                          <td className="px-3.5 py-2.5 text-slate-700 align-top">
                            {c.nota || "—"}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-bold tabular-nums align-top">
                            {formatearUsd(c.monto_usd)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right align-top whitespace-nowrap space-y-1.5">
                            <span
                              className={`inline-block px-2 py-0.5 rounded-full font-black tabular-nums ${
                                c.saldo_pendiente_usd > 0
                                  ? "bg-indigo-100 text-indigo-800"
                                  : "bg-emerald-100 text-emerald-800"
                              }`}
                            >
                              {c.saldo_pendiente_usd > 0
                                ? formatearUsd(c.saldo_pendiente_usd)
                                : "$0.00 · SALDADA"}
                            </span>
                            <div>
                              <BotonReciboEgresoPdf
                                tipo="COMPRA_CXP"
                                id={c.id}
                                nombreArchivo={`Recibo_Egreso_CxP_${c.numero_compra}.pdf`}
                                onError={setError}
                              />
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* 2. Notas y Cuentas por Cobrar (Pendientes y Cruzadas/Pagadas) */}
            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 font-bold text-xs uppercase text-slate-700">
                2. Notas y Cuentas por Cobrar ({detalle.cuentas_por_cobrar.length})
              </div>
              {detalle.cuentas_por_cobrar.length === 0 ? (
                <p className="p-5 text-xs text-slate-500">
                  Sin cuentas por cobrar registradas para este tercero.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50/70 border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="px-3.5 py-2.5">Nota / Fecha</th>
                        <th className="px-3.5 py-2.5">Estado / Observación</th>
                        <th className="px-3.5 py-2.5 text-right">Original</th>
                        <th className="px-3.5 py-2.5 text-right">Saldo Pend.</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {detalle.cuentas_por_cobrar.map((c) => (
                        <tr key={c.id}>
                          <td className="px-3.5 py-2.5 whitespace-nowrap align-top">
                            <span className="font-mono font-bold text-slate-900">
                              {c.numero_venta}
                            </span>
                            <span className="block text-[11px] text-slate-500">
                              {c.fecha || "—"} · CxC #{c.id}
                            </span>
                          </td>
                          <td className="px-3.5 py-2.5 text-slate-700 align-top">
                            <span
                              className={`inline-block mr-1.5 px-1.5 py-0.5 rounded text-[10px] font-black ${
                                c.estado === "PAGADA" || c.estado === "COBRADA"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-orange-100 text-[#C9461A]"
                              }`}
                            >
                              {c.estado}
                            </span>
                            {c.observaciones || "—"}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-bold tabular-nums align-top">
                            {formatearUsd(c.monto_original_usd)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-black tabular-nums align-top">
                            <span
                              className={
                                c.saldo_pendiente_usd > 0
                                  ? "text-[#C9461A]"
                                  : "text-emerald-700"
                              }
                            >
                              {formatearUsd(c.saldo_pendiente_usd)}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* 3. Cruces y Asientos Contables Cronológicos */}
            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 font-bold text-xs uppercase text-slate-700 flex items-center gap-1.5">
                <FileText className="w-3.5 h-3.5 text-[#E85A28]" />
                3. Historial Cronológico de Cruces y Asientos Contables (
                {detalle.movimientos_contables.length})
              </div>
              {detalle.movimientos_contables.length === 0 ? (
                <p className="p-5 text-xs text-slate-500">
                  Sin asientos contables vinculados.
                </p>
              ) : (
                <div className="divide-y divide-slate-100">
                  {detalle.movimientos_contables.map((m) => (
                    <div key={m.asiento_id} className="p-3.5 space-y-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[11px] font-black px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                            #{m.asiento_id} · {m.fecha}
                          </span>
                          <span className="text-xs font-bold text-slate-900">
                            {m.descripcion}
                          </span>
                        </div>
                        <span className="text-[10px] font-mono text-slate-500">
                          {m.referencia}
                        </span>
                      </div>
                      <div className="pl-2 space-y-0.5">
                        {m.lineas.map((l, idx) => (
                          <div
                            key={idx}
                            className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600"
                          >
                            <span>
                              <strong className="font-mono text-slate-800">
                                {l.cuenta_codigo}
                              </strong>{" "}
                              {l.cuenta_nombre} — {l.descripcion}
                            </span>
                            <span className="font-mono font-bold tabular-nums">
                              {l.debe_usd > 0
                                ? `Debe ${formatearUsd(l.debe_usd)}`
                                : `Haber ${formatearUsd(l.haber_usd)}`}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
