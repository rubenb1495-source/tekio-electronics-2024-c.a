"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  FileDown,
  FileSpreadsheet,
  MessageCircle,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import BotonReciboEgresoPdf from "@/components/BotonReciboEgresoPdf";
import VisorComprobanteEgreso, {
  subirArchivoComprobanteEgreso,
} from "@/components/VisorComprobanteEgreso";
import ModalResumenEjecutivoPL from "@/components/ModalResumenEjecutivoPL";
import PanelImportacionAdmin from "@/components/PanelImportacionAdmin";
import { usePermisos } from "@/lib/permisos";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal, TasaHoy } from "@/tipos/dominio";
import type { InstrumentoFinanciero } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
interface GastoItem {
  id: number;
  codigo: string;
  fecha: string;
  categoria: string;
  subcategoria_servicio?: string;
  sucursal: string;
  proveedor: string;
  factura_comprobante: string;
  referencia_pago?: string;
  descripcion: string;
  moneda: string;
  monto_origen: number;
  tasa_bcv?: number;
  tipo_tasa_referencia?: string;
  tasa_referencia_aplicada?: number;
  tasa_usdt_dia?: number | null;
  equivalente_usdt?: number;
  tiene_comprobante?: boolean;
  comprobante_mime?: string | null;
  monto_usd: number;
  instrumento_id?: number;
  instrumento: string;
  usuario: string;
}

const SUBCATEGORIAS_SERVICIOS = [
  "Internet / Fibra",
  "Electricidad (Corpoelec)",
  "Agua",
  "Telefonía / Líneas WhatsApp",
  "Condominio / Aseo Urbano",
  "Alquiler / Local",
  "Software / Hosting / Dominios",
  "Mantenimiento / Otros Servicios",
];

interface EstadoResultados {
  fecha_inicio: string;
  fecha_fin: string;
  sucursal: string;
  cantidad_ventas: number;
  ingresos_ventas_usd: number;
  costo_mercancia_usd: number;
  utilidad_bruta_usd: number;
  gastos_operativos_usd: number;
  comisiones_liquidadas_usd: number;
  nomina_pagada_usd: number;
  diferencial_cambiario_usd: number;
  utilidad_neta_usd: number;
  gastos_por_categoria: { categoria: string; cantidad: number; total_usd: number }[];
}

const CATEGORIAS = [
  "ALQUILER_TIENDA",
  "ALQUILER_ALMACEN",
  "CONDOMINIO",
  "COMISIONES_BANCARIAS",
  "SERVICIOS",
  "NOMINA",
  "PUBLICIDAD",
  "MANTENIMIENTO",
  "IMPUESTOS",
  "LOGISTICA_ENVIOS",
  "OTROS",
];

export default function PaginaContabilidadPyL() {
  const { esDireccion } = usePermisos();
  const hoy = fechaHoyCaracas();
  const inicioMes = `${hoy.slice(0, 8)}01`;

  const [fechaInicio, setFechaInicio] = useState(inicioMes);
  const [fechaFin, setFechaFin] = useState(hoy);
  const [sucursalFiltro, setSucursalFiltro] = useState("");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [pyl, setPyl] = useState<EstadoResultados | null>(null);
  const [gastos, setGastos] = useState<GastoItem[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [modalResumenWa, setModalResumenWa] = useState(false);

  // Formulario gasto
  const [fechaGasto, setFechaGasto] = useState(hoy);
  const [categoria, setCategoria] = useState("ALQUILER_TIENDA");
  const [subcategoriaServicio, setSubcategoriaServicio] = useState("Internet / Fibra");
  const [otroServicioDetalle, setOtroServicioDetalle] = useState("");
  const [sucursalGasto, setSucursalGasto] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [moneda, setMoneda] = useState<"USD" | "USDT" | "BS">("USD");
  const [montoOrigen, setMontoOrigen] = useState("");
  const [tasaHoy, setTasaHoy] = useState<TasaHoy | null>(null);
  const [tipoTasaRef, setTipoTasaRef] = useState<"BCV_USD" | "BCV_EUR" | "USDT" | "MANUAL">("BCV_USD");
  const [tasaManualGasto, setTasaManualGasto] = useState("");
  const [fotoComprobanteNuevo, setFotoComprobanteNuevo] = useState<File | null>(null);
  const [proveedor, setProveedor] = useState("");
  const [factura, setFactura] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [descripcion, setDescripcion] = useState("");
  const [filtroSubServicio, setFiltroSubServicio] = useState("");

  // Modal Editar Gasto (DIRECCION)
  const [gastoEditar, setGastoEditar] = useState<GastoItem | null>(null);
  const [editFecha, setEditFecha] = useState("");
  const [editCategoria, setEditCategoria] = useState("OTROS");
  const [editProveedor, setEditProveedor] = useState("");
  const [editReferenciaPago, setEditReferenciaPago] = useState("");
  const [editDescripcion, setEditDescripcion] = useState("");
  const [editMontoOrigen, setEditMontoOrigen] = useState("");
  const [editTasaBcv, setEditTasaBcv] = useState("");
  const [editInstrumentoId, setEditInstrumentoId] = useState("");
  const [guardandoEdicion, setGuardandoEdicion] = useState(false);

  useEffect(() => {
    Promise.all([
      solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
      solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true").catch(() => []),
      solicitarApi<TasaHoy>("/api/tasas/hoy").catch(() => null),
    ]).then(([s, i, t]) => {
      setSucursales(s);
      setInstrumentos(i);
      setTasaHoy(t);
    });
  }, []);

  const tasaSeleccionadaGasto = useMemo(() => {
    const manualNum = Number(tasaManualGasto);
    if (manualNum > 0) return manualNum;
    if (tipoTasaRef === "BCV_EUR") return Number(tasaHoy?.tasa_bcv_eur || 0);
    if (tipoTasaRef === "USDT") return Number(tasaHoy?.tasa_usdt || 0);
    return Number(tasaHoy?.tasa_bcv_usd || tasaHoy?.tasa_bcv || 0);
  }, [tasaManualGasto, tipoTasaRef, tasaHoy]);

  const previewGastoMultimoneda = useMemo(() => {
    const m = Number(montoOrigen || 0);
    if (moneda !== "BS" || m <= 0) return null;
    const usdSegunTasa = tasaSeleccionadaGasto > 0 ? m / tasaSeleccionadaGasto : 0;
    const tasaUsdt = Number(tasaHoy?.tasa_usdt || 0);
    const realUsdt = tasaUsdt > 0 ? m / tasaUsdt : usdSegunTasa;
    return { usdSegunTasa, realUsdt, tasaUsdt };
  }, [moneda, montoOrigen, tasaSeleccionadaGasto, tasaHoy]);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ fecha_inicio: fechaInicio, fecha_fin: fechaFin });
      if (sucursalFiltro) qs.set("sucursal_id", sucursalFiltro);
      const [respPyl, respGastos] = await Promise.all([
        solicitarApi<EstadoResultados>(`/api/finanzas/estado-resultados?${qs.toString()}`),
        solicitarApi<GastoItem[]>(`/api/finanzas/gastos?${qs.toString()}`),
      ]);
      setPyl(respPyl);
      setGastos(respGastos);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar Contabilidad.");
    } finally {
      setCargando(false);
    }
  }, [fechaInicio, fechaFin, sucursalFiltro]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const registrarGasto = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const subcatFinal =
        categoria === "SERVICIOS"
          ? subcategoriaServicio === "Mantenimiento / Otros Servicios" && otroServicioDetalle.trim()
            ? `Mantenimiento / Otros: ${otroServicioDetalle.trim()}`
            : subcategoriaServicio
          : null;
      const res = await solicitarApi<{ id: number; codigo: string }>("/api/finanzas/gastos", {
        method: "POST",
        body: JSON.stringify({
          fecha: fechaGasto,
          categoria,
          subcategoria_servicio: subcatFinal,
          sucursal_id: sucursalGasto ? Number(sucursalGasto) : null,
          proveedor: proveedor.trim(),
          factura_comprobante: factura.trim(),
          referencia_pago: referenciaPago.trim() || null,
          descripcion: descripcion.trim(),
          moneda,
          monto_origen: Number(montoOrigen),
          tipo_tasa_referencia: moneda === "BS" ? tipoTasaRef : null,
          tasa_referencia_aplicada: moneda === "BS" && tasaSeleccionadaGasto > 0 ? tasaSeleccionadaGasto : null,
          instrumento_id: Number(instrumentoId),
        }),
      });
      let msgFoto = "";
      if (fotoComprobanteNuevo && res.id) {
        try {
          await subirArchivoComprobanteEgreso("GASTO", res.id, fotoComprobanteNuevo);
          msgFoto = " Con comprobante adjunto.";
        } catch {
          msgFoto = " (Gasto guardado; no se pudo adjuntar la foto, puedes subirla desde el historial).";
        }
      }
      setExito(`Gasto ${res.codigo} registrado y descontado del instrumento seleccionado.${msgFoto}`);
      setMontoOrigen("");
      setTasaManualGasto("");
      setFotoComprobanteNuevo(null);
      setProveedor("");
      setFactura("");
      setReferenciaPago("");
      setOtroServicioDetalle("");
      setDescripcion("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el gasto.");
    } finally {
      setGuardando(false);
    }
  };

  const abrirEditarGasto = (g: GastoItem) => {
    setError(null);
    setExito(null);
    setGastoEditar(g);
    setEditFecha(g.fecha);
    setEditCategoria(g.categoria);
    setEditProveedor(g.proveedor || "");
    setEditReferenciaPago(g.referencia_pago || g.factura_comprobante || "");
    setEditDescripcion(g.descripcion || "");
    setEditMontoOrigen(String(g.monto_origen));
    setEditTasaBcv(g.tasa_bcv ? String(g.tasa_bcv) : "");
    const instId =
      g.instrumento_id ??
      instrumentos.find((i) => i.nombre === g.instrumento)?.id;
    setEditInstrumentoId(instId ? String(instId) : "");
  };

  const guardarEdicionGasto = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!gastoEditar) return;
    setError(null);
    setExito(null);
    setGuardandoEdicion(true);
    try {
      const payload: Record<string, unknown> = {
        fecha: editFecha,
        categoria: editCategoria,
        proveedor: editProveedor.trim(),
        referencia_pago: editReferenciaPago.trim(),
        descripcion: editDescripcion.trim(),
        monto_origen: Number(editMontoOrigen),
        instrumento_id: editInstrumentoId ? Number(editInstrumentoId) : null,
      };
      if (editTasaBcv && Number(editTasaBcv) > 0) {
        payload.tasa_bcv = Number(editTasaBcv);
      }
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/finanzas/gastos/${gastoEditar.id}`,
        {
          method: "PATCH",
          body: JSON.stringify(payload),
        }
      );
      setGastoEditar(null);
      setExito(res.mensaje || `Gasto ${gastoEditar.codigo} actualizado.`);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo actualizar el gasto."
      );
    } finally {
      setGuardandoEdicion(false);
    }
  };

  const eliminarGasto = async (g: GastoItem) => {
    const ok = window.confirm(
      `¿Seguro que deseas eliminar el gasto ${g.codigo} (${formatearUsd(g.monto_usd)})? Se revertirá el saldo en Tesorería.`
    );
    if (!ok) return;
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/finanzas/gastos/${g.id}`,
        { method: "DELETE" }
      );
      setExito(
        res.mensaje || `Gasto ${g.codigo} eliminado y saldo de Tesorería revertido.`
      );
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo eliminar el gasto."
      );
    }
  };

  const gastosFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return gastos.filter((g) => {
      if (filtroSubServicio && !(g.subcategoria_servicio || "").toLowerCase().includes(filtroSubServicio.toLowerCase())) {
        return false;
      }
      if (!q) return true;
      return [
        g.codigo,
        g.categoria,
        g.subcategoria_servicio || "",
        g.proveedor,
        g.factura_comprobante,
        g.referencia_pago || "",
        g.descripcion,
        g.sucursal,
      ]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [gastos, busqueda, filtroSubServicio]);

  const qsExport = `fecha_inicio=${fechaInicio}&fecha_fin=${fechaFin}${sucursalFiltro ? `&sucursal_id=${sucursalFiltro}` : ""}`;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Contabilidad · Gastos Operativos y Estado de Resultados (P&L)
          </h2>
          <p className="text-sm text-slate-500">
            Registro de egresos administrativos por categoría y P&L en vivo exportable a PDF y Excel.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={fechaInicio}
            onChange={(e) => setFechaInicio(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs text-slate-800"
          />
          <input
            type="date"
            value={fechaFin}
            onChange={(e) => setFechaFin(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs text-slate-800"
          />
          <select
            value={sucursalFiltro}
            onChange={(e) => setSucursalFiltro(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs text-slate-800"
          >
            <option value="">Todas las sucursales</option>
            {sucursales.map((s) => (
              <option key={s.id} value={String(s.id)}>{s.nombre}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void descargarPdfApi(`/api/finanzas/estado-resultados/pdf?${qsExport}`, `Estado_Resultados_${fechaInicio}.pdf`)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 text-xs font-bold cursor-pointer"
          >
            <FileDown className="w-3.5 h-3.5 text-[#E85A28]" />
            P&L PDF
          </button>
          <button
            type="button"
            onClick={() => void descargarPdfApi(`/api/finanzas/estado-resultados/xlsx?${qsExport}`, `Estado_Resultados_${fechaInicio}.xlsx`)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            P&L Excel
          </button>
          <button
            type="button"
            onClick={() => setModalResumenWa(true)}
            className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer shadow-xs"
          >
            <MessageCircle className="w-4 h-4" />
            Resumen Ejecutivo WhatsApp
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Tarjetas Estado de Resultados (P&L) */}
      {pyl && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 tabular-nums">
          <div className="bg-white/80 backdrop-blur-md p-4 rounded-2xl border border-white/70 shadow-xs">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Ingresos Ventas ({pyl.cantidad_ventas})</p>
            <p className="text-xl font-black text-[#191818] mt-1">{formatearUsd(pyl.ingresos_ventas_usd)}</p>
            <p className="text-[11px] text-neutral-500">COGS: -{formatearUsd(pyl.costo_mercancia_usd)}</p>
          </div>
          <div className="bg-white/80 backdrop-blur-md p-4 rounded-2xl border border-white/70 shadow-xs">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Utilidad Bruta</p>
            <p className="text-xl font-black text-emerald-700 mt-1">{formatearUsd(pyl.utilidad_bruta_usd)}</p>
            <p className="text-[11px] text-neutral-500">Dif. Cambiario: {formatearUsd(pyl.diferencial_cambiario_usd)}</p>
          </div>
          <div className="bg-white/80 backdrop-blur-md p-4 rounded-2xl border border-white/70 shadow-xs">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Gastos + Comisiones + Nómina</p>
            <p className="text-xl font-black text-red-700 mt-1">
              -{formatearUsd(pyl.gastos_operativos_usd + pyl.comisiones_liquidadas_usd + pyl.nomina_pagada_usd)}
            </p>
            <p className="text-[11px] text-neutral-500">
              Gastos: {formatearUsd(pyl.gastos_operativos_usd)} · Nómina: {formatearUsd(pyl.nomina_pagada_usd)}
            </p>
          </div>
          <div className="bg-white/80 backdrop-blur-md p-4 rounded-2xl border-2 border-[#E85A28]/30 shadow-xs">
            <p className="text-[11px] font-bold uppercase text-[#E85A28]">Utilidad Neta del Período</p>
            <p className={`text-2xl font-black mt-1 ${pyl.utilidad_neta_usd >= 0 ? "text-emerald-700" : "text-red-700"}`}>
              {formatearUsd(pyl.utilidad_neta_usd)}
            </p>
            <p className="text-[11px] text-neutral-500">{pyl.sucursal}</p>
          </div>
        </div>
      )}

      {/* Registrar Gasto Operativo */}
      <form
        onSubmit={registrarGasto}
        className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3"
      >
        <h3 className="text-sm font-black text-[#191818] flex items-center gap-1.5">
          <Plus className="w-4 h-4 text-[#E85A28]" />
          Registrar Gasto Operativo (descuenta automáticamente del banco/caja)
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <input type="date" required value={fechaGasto} onChange={(e) => setFechaGasto(e.target.value)} className="px-3 py-2 rounded-xl border border-neutral-200 bg-white" />
          <select value={categoria} onChange={(e) => setCategoria(e.target.value)} className="px-3 py-2 rounded-xl border border-neutral-200 bg-white font-bold">
            {CATEGORIAS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select value={sucursalGasto} onChange={(e) => setSucursalGasto(e.target.value)} className="px-3 py-2 rounded-xl border border-neutral-200 bg-white">
            <option value="">General (Todas)</option>
            {sucursales.map((s) => <option key={s.id} value={String(s.id)}>{s.nombre}</option>)}
          </select>
          <select required value={instrumentoId} onChange={(e) => {
            setInstrumentoId(e.target.value);
            const found = instrumentos.find((i) => String(i.id) === e.target.value);
            if (found) setMoneda((found.moneda === "BS" ? "BS" : found.moneda === "USDT" ? "USDT" : "USD"));
          }} className="px-3 py-2 rounded-xl border border-neutral-200 bg-white">
            <option value="">Cuenta / Banco...</option>
            {instrumentos.map((i) => <option key={i.id} value={String(i.id)}>{i.nombre} ({i.moneda})</option>)}
          </select>
          <input type="number" step="0.01" min="0.01" required value={montoOrigen} onChange={(e) => setMontoOrigen(e.target.value)} placeholder={`Monto (${moneda})`} className="px-3 py-2 rounded-xl border border-neutral-200 bg-white tabular-nums" />
          <input type="text" value={proveedor} onChange={(e) => setProveedor(e.target.value)} placeholder="Proveedor / Beneficiario" className="px-3 py-2 rounded-xl border border-neutral-200 bg-white" />
          <input type="text" value={factura} onChange={(e) => setFactura(e.target.value)} placeholder="Nro. Factura / Comprobante" className="px-3 py-2 rounded-xl border border-neutral-200 bg-white" />
          <input type="text" value={referenciaPago} onChange={(e) => setReferenciaPago(e.target.value)} placeholder="Ref. Salida (Transf. / PM / Zelle / Caja)" className="px-3 py-2 rounded-xl border border-[#E85A28]/40 bg-white font-semibold" />

          {moneda === "BS" && (
            <div className="md:col-span-4 p-3 rounded-xl bg-orange-50/70 border border-orange-200 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] font-black text-slate-700 mr-1">Tasa de Referencia:</span>
                {(
                  [
                    { id: "BCV_USD", label: `Dólar BCV (${tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? "—"})` },
                    { id: "BCV_EUR", label: `Euro BCV (${tasaHoy?.tasa_bcv_eur ?? "—"})` },
                    { id: "USDT", label: `USDT (${tasaHoy?.tasa_usdt ?? "—"})` },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setTipoTasaRef(opt.id);
                      setTasaManualGasto("");
                    }}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaRef === opt.id && !tasaManualGasto
                        ? "bg-[#E85A28] text-white"
                        : "bg-white border border-orange-200 text-slate-700 hover:bg-orange-100"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
                <input
                  type="number"
                  step="0.0001"
                  value={tasaManualGasto}
                  onChange={(e) => {
                    setTasaManualGasto(e.target.value);
                    if (e.target.value) setTipoTasaRef("MANUAL");
                  }}
                  placeholder="Tasa manual..."
                  className="w-28 px-2 py-1 rounded-lg border border-orange-300 bg-white text-[11px] tabular-nums"
                />
              </div>
              {previewGastoMultimoneda && (
                <div className="flex flex-wrap items-center gap-3 text-xs tabular-nums">
                  <span className="font-bold text-slate-700">
                    Gasto ({tipoTasaRef}):{" "}
                    <strong className="text-[#191818]">
                      {formatearUsd(previewGastoMultimoneda.usdSegunTasa)}
                    </strong>
                  </span>
                  <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-900 font-black">
                    Costo Real USDT: {formatearUsd(previewGastoMultimoneda.realUsdt)} USDT
                  </span>
                </div>
              )}
            </div>
          )}

          <div className="md:col-span-4 flex flex-wrap items-center gap-2 text-xs">
            <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 font-bold text-slate-700 cursor-pointer">
              <span>📎 {fotoComprobanteNuevo ? `Adjunto: ${fotoComprobanteNuevo.name}` : "Adjuntar foto/PDF del comprobante (opcional)"}</span>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,application/pdf"
                className="hidden"
                onChange={(e) => setFotoComprobanteNuevo(e.target.files?.[0] || null)}
              />
            </label>
            {fotoComprobanteNuevo && (
              <button
                type="button"
                onClick={() => setFotoComprobanteNuevo(null)}
                className="text-red-600 font-bold hover:underline cursor-pointer"
              >
                Quitar
              </button>
            )}
          </div>

          {categoria === "SERVICIOS" && (
            <>
              <select
                value={subcategoriaServicio}
                onChange={(e) => setSubcategoriaServicio(e.target.value)}
                className="px-3 py-2 rounded-xl border-2 border-[#E85A28]/50 bg-[#FDF0EB]/40 font-bold text-[#191818]"
              >
                {SUBCATEGORIAS_SERVICIOS.map((sub) => (
                  <option key={sub} value={sub}>
                    Servicio: {sub}
                  </option>
                ))}
              </select>
              {subcategoriaServicio === "Mantenimiento / Otros Servicios" && (
                <input
                  type="text"
                  value={otroServicioDetalle}
                  onChange={(e) => setOtroServicioDetalle(e.target.value)}
                  placeholder="Especifica el servicio..."
                  className="px-3 py-2 rounded-xl border border-[#E85A28]/50 bg-white"
                />
              )}
            </>
          )}

          <div className="flex gap-2 md:col-span-2">
            <input type="text" value={descripcion} onChange={(e) => setDescripcion(e.target.value)} placeholder="Descripción..." className="flex-1 px-3 py-2 rounded-xl border border-neutral-200 bg-white" />
            <button type="submit" disabled={guardando} className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white font-bold cursor-pointer disabled:opacity-50">
              {guardando ? "..." : "Guardar"}
            </button>
          </div>
        </div>
      </form>

      <PanelImportacionAdmin flujoInicial="gastos_operativos" alCompletar={() => void cargar()} />

      {/* Plantillas Excel de Carga Inicial de Apertura */}
      <div className="bg-white/80 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-black text-[#191818]">
            Plantillas Excel (.xlsx) de Carga Inicial de Apertura
          </h3>
          <p className="text-xs text-neutral-500">
            Descarga las plantillas oficiales pre-configuradas (incluyendo Caja Chica $60 USD por sucursal contra Capital Inicial).
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {[
            { id: "saldos_iniciales", label: "Saldos Cajas y Bancos" },
            { id: "inventario_inicial", label: "Inventario Inicial" },
            { id: "cxc_cxp_iniciales", label: "CxC / Cashea y CxP" },
          ].map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() =>
                void descargarPdfApi(
                  `/api/finanzas/apertura/plantillas/${p.id}`,
                  `tekio_apertura_${p.id}.xlsx`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* Historial de Gastos */}
      <div className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-black text-[#191818]">Gastos Registrados ({gastosFiltrados.length})</h3>
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <select
              value={filtroSubServicio}
              onChange={(e) => setFiltroSubServicio(e.target.value)}
              className="px-3 py-2 rounded-xl border border-neutral-200 bg-white text-xs text-[#191818]"
            >
              <option value="">Todos los sub-servicios</option>
              {SUBCATEGORIAS_SERVICIOS.map((sub) => (
                <option key={sub} value={sub}>{sub}</option>
              ))}
            </select>
            <div className="w-full sm:w-72">
              <BuscadorTabla valor={busqueda} alCambiar={setBusqueda} placeholder="Buscar categoría, servicio, referencia..." />
            </div>
          </div>
        </div>
        {cargando ? (
          <div className="h-24 rounded-xl bg-neutral-100 animate-pulse" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                <tr>
                  <th className="px-3 py-2">Código / Fecha</th>
                  <th className="px-3 py-2">Categoría / Sucursal</th>
                  <th className="px-3 py-2">Proveedor / Factura</th>
                  <th className="px-3 py-2">Cuenta</th>
                  <th className="px-3 py-2 text-right">Monto USD</th>
                  <th className="px-3 py-2 text-right">Real USDT</th>
                  <th className="px-3 py-2 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100 tabular-nums">
                {gastosFiltrados.map((g) => (
                  <tr key={g.id}>
                    <td className="px-3 py-2">
                      <p className="font-mono font-bold">{g.codigo}</p>
                      <p className="text-[11px] text-neutral-500">{g.fecha}</p>
                    </td>
                    <td className="px-3 py-2">
                      <span className="px-2 py-0.5 rounded-full bg-[#FDF0EB] text-[#E85A28] font-bold text-[10px]">{g.categoria}</span>
                      {g.subcategoria_servicio && (
                        <span className="ml-1 px-2 py-0.5 rounded-full bg-neutral-100 text-[#191818] font-semibold text-[10px]">
                          {g.subcategoria_servicio}
                        </span>
                      )}
                      <p className="text-[11px] text-neutral-500 mt-0.5">{g.sucursal}</p>
                    </td>
                    <td className="px-3 py-2">
                      <p className="font-semibold">{g.proveedor || "—"}</p>
                      <p className="text-[11px] text-neutral-500">{g.factura_comprobante} · {g.descripcion}</p>
                    </td>
                    <td className="px-3 py-2">
                      <p className="font-semibold">{g.instrumento}</p>
                      <p className="text-[11px] text-neutral-500">
                        {g.moneda === "BS" ? formatearBs(g.monto_origen) : formatearUsd(g.monto_origen)}
                        {g.referencia_pago ? ` · Ref: ${g.referencia_pago}` : ""}
                      </p>
                    </td>
                    <td className="px-3 py-2 text-right font-black text-red-700">
                      -{formatearUsd(g.monto_usd)}
                    </td>
                    <td className="px-3 py-2 text-right font-bold text-emerald-800">
                      {formatearUsd(g.equivalente_usdt ?? g.monto_usd)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <VisorComprobanteEgreso
                          tipo="GASTO"
                          id={g.id}
                          tieneComprobante={Boolean(g.tiene_comprobante)}
                          comprobanteMime={g.comprobante_mime}
                          alCambiar={() => void cargar()}
                          onError={setError}
                        />
                        <BotonReciboEgresoPdf
                          tipo="GASTO"
                          id={g.id}
                          nombreArchivo={`Recibo_Egreso_${g.codigo}.pdf`}
                          onError={setError}
                        />
                        {esDireccion && (
                          <>
                            <button
                              type="button"
                              onClick={() => abrirEditarGasto(g)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer"
                            >
                              <Pencil className="w-3.5 h-3.5 text-[#E85A28]" />
                              Editar
                            </button>
                            <button
                              type="button"
                              onClick={() => void eliminarGasto(g)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                              Eliminar
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {gastoEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full max-h-[90vh] overflow-y-auto p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-lg font-black text-[#191818]">
                  Editar Gasto {gastoEditar.codigo}
                </h3>
                <p className="text-xs text-neutral-500">
                  Los cambios se sincronizan automáticamente con el movimiento de Tesorería.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setGastoEditar(null)}
                className="p-1.5 rounded-lg hover:bg-neutral-100 text-neutral-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarEdicionGasto} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Fecha
                  </label>
                  <input
                    type="date"
                    required
                    value={editFecha}
                    onChange={(e) => setEditFecha(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Categoría
                  </label>
                  <select
                    value={editCategoria}
                    onChange={(e) => setEditCategoria(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white font-bold"
                  >
                    {CATEGORIAS.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Cuenta / Instrumento
                  </label>
                  <select
                    required
                    value={editInstrumentoId}
                    onChange={(e) => setEditInstrumentoId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar cuenta...</option>
                    {instrumentos.map((i) => (
                      <option key={i.id} value={String(i.id)}>
                        {i.nombre} ({i.moneda})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Monto Origen
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={editMontoOrigen}
                    onChange={(e) => setEditMontoOrigen(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm tabular-nums"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Tasa BCV (si es en BS)
                  </label>
                  <input
                    type="number"
                    step="0.0001"
                    min="0"
                    value={editTasaBcv}
                    onChange={(e) => setEditTasaBcv(e.target.value)}
                    placeholder="Auto"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Referencia de pago
                  </label>
                  <input
                    type="text"
                    maxLength={120}
                    value={editReferenciaPago}
                    onChange={(e) => setEditReferenciaPago(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Proveedor / Beneficiario
                </label>
                <input
                  type="text"
                  maxLength={160}
                  value={editProveedor}
                  onChange={(e) => setEditProveedor(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Descripción
                </label>
                <textarea
                  rows={2}
                  maxLength={500}
                  value={editDescripcion}
                  onChange={(e) => setEditDescripcion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setGastoEditar(null)}
                  className="px-4 py-2 rounded-xl border border-neutral-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEdicion}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoEdicion ? "Guardando..." : "Guardar cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ModalResumenEjecutivoPL
        abierto={modalResumenWa}
        alCerrar={() => setModalResumenWa(false)}
        mesInicial={fechaInicio.slice(0, 7)}
        sucursalInicial={sucursalFiltro}
      />
    </div>
  );
}
