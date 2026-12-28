"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowLeftRight,
  ArrowUpRight,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  Eye,
  FileSpreadsheet,
  Landmark,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  Wallet,
  X,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import BotonReciboEgresoPdf from "@/components/BotonReciboEgresoPdf";
import ModalEditarDescripcion, {
  type ObjetivoEdicionDescripcion,
} from "@/componentes/ModalEditarDescripcion";
import { usarSesion } from "@/contexto/SesionContexto";
import { usePermisos } from "@/lib/permisos";
import { copiarTextoPortapapeles } from "@/lib/whatsapp";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { InstrumentoFinanciero, PagoBandeja } from "@/tipos/finanzas";
import { usarAutoRefresco } from "@/lib/autoSync";

interface MovimientoTesoreriaResumen {
  id: number;
  codigo: string;
  tipo: "TRANSFERENCIA" | "CAMBIO_DIVISA";
  fecha: string;
  instrumento_origen_id: number;
  instrumento_origen: string;
  monto_origen: number;
  moneda_origen: string;
  instrumento_destino_id: number;
  instrumento_destino: string;
  monto_destino: number;
  moneda_destino: string;
  tasa_pactada: number;
  tasa_referencia_bcv: number;
  tasa_referencia_usdt: number;
  diferencia_usd: number;
  diferencia_pct: number;
  referencia: string;
  notas: string;
  usuario: string;
}

interface SaldoCuentaLibro {
  id: number;
  nombre: string;
  moneda: string;
  tipo_instrumento: string;
  sucursal_id: number | null;
  saldo_moneda_origen: number;
  saldo_usd: number;
  cantidad_movimientos: number;
}

interface MovimientoLibro {
  id: number;
  fecha: string;
  tipo_movimiento: "INGRESO" | "EGRESO";
  tipo_documento: string;
  instrumento_id: number;
  instrumento: string;
  moneda: string;
  monto_moneda_origen: number;
  monto_firmado: number;
  usd_nominal: number;
  usd_real: number;
  usd_firmado: number;
  tasa_bcv_dia: number;
  tasa_usdt_dia: number;
  referencia: string;
  nota: string;
  tercero_nombre: string;
  venta_id: number | null;
  numero_venta: string | null;
  asesor: string;
  sucursal: string;
  categoria_gasto: string;
  estado_verificacion: string;
  conciliado: boolean;
  verificado_por: string;
}

interface ResumenLibro {
  total_registros: number;
  mostrados: number;
  cantidad_entradas: number;
  cantidad_salidas: number;
  total_entradas_usd: number;
  total_salidas_usd: number;
  neto_usd: number;
  total_entradas_bs: number;
  total_salidas_bs: number;
  neto_bs: number;
}

interface RespuestaLibroMovimientos {
  saldos_cuentas: SaldoCuentaLibro[];
  movimientos: MovimientoLibro[];
  resumen: ResumenLibro;
}

type PestanaTesoreria = "libro" | "cambios";

function formatearMontoConMoneda(monto: number, moneda: string): string {
  const abs = Math.abs(monto);
  if (moneda === "BS") return formatearBs(abs);
  if (moneda === "USD") return formatearUsd(abs);
  return `${formatearUsd(abs)} ${moneda}`;
}

function formatearSaldoConMoneda(monto: number, moneda: string): string {
  if (moneda === "BS") return formatearBs(monto);
  if (moneda === "USD") return formatearUsd(monto);
  return `${formatearUsd(monto)} ${moneda}`;
}

export default function PaginaTesoreriaDivisas() {
  const { tasaHoy } = usarSesion();
  const { esAdmin, esDireccion } = usePermisos();

  // Pestaña activa (Libro Detallado por defecto)
  const [pestana, setPestana] = useState<PestanaTesoreria>("libro");

  // Datos generales de Tesorería (instrumentos, cambios y directos)
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [movimientos, setMovimientos] = useState<MovimientoTesoreriaResumen[]>([]);
  const [pagosCuentas, setPagosCuentas] = useState<PagoBandeja[]>([]);
  const [cargando, setCargando] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [copiadoId, setCopiadoId] = useState<number | null>(null);

  // Estado del Libro Detallado de Bancos y Cajas
  const [libro, setLibro] = useState<RespuestaLibroMovimientos | null>(null);
  const [editDescObj, setEditDescObj] = useState<ObjetivoEdicionDescripcion | null>(null);
  const [cargandoLibro, setCargandoLibro] = useState(true);
  const [filtroInstrumentoId, setFiltroInstrumentoId] = useState("");
  const [filtroTipoMovimiento, setFiltroTipoMovimiento] = useState<"" | "INGRESO" | "EGRESO">("");
  const [filtroFechaDesde, setFiltroFechaDesde] = useState("");
  const [filtroFechaHasta, setFiltroFechaHasta] = useState("");
  const [filtroBusqueda, setFiltroBusqueda] = useState("");
  const [filtroBusquedaAplicada, setFiltroBusquedaAplicada] = useState("");
  const [detalleMovimiento, setDetalleMovimiento] = useState<MovimientoLibro | null>(null);

  // Modal + Ingreso / Egreso directo
  const [modalDirecto, setModalDirecto] = useState(false);
  const [dirTipo, setDirTipo] = useState<"INGRESO" | "EGRESO">("INGRESO");
  const [dirInstrumentoId, setDirInstrumentoId] = useState("");
  const [dirFecha, setDirFecha] = useState(fechaHoyCaracas());
  const [dirMonto, setDirMonto] = useState("");
  const [dirReferencia, setDirReferencia] = useState("");
  const [dirNota, setDirNota] = useState("");
  const [guardandoDirecto, setGuardandoDirecto] = useState(false);

  // Formulario de Cambios de Divisa y Traslados
  const [tipo, setTipo] = useState<"TRANSFERENCIA" | "CAMBIO_DIVISA">("CAMBIO_DIVISA");
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [origenId, setOrigenId] = useState("");
  const [montoOrigen, setMontoOrigen] = useState("");
  const [destinoId, setDestinoId] = useState("");
  const [montoDestino, setMontoDestino] = useState("");
  const [tasaPactada, setTasaPactada] = useState("");
  const [referencia, setReferencia] = useState("");
  const [notas, setNotas] = useState("");

  // Debounce para la búsqueda del libro detallado
  useEffect(() => {
    const timer = setTimeout(() => {
      setFiltroBusquedaAplicada(filtroBusqueda.trim());
    }, 280);
    return () => clearTimeout(timer);
  }, [filtroBusqueda]);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [insts, movs, pagosResp] = await Promise.all([
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true"),
        solicitarApi<MovimientoTesoreriaResumen[]>("/api/finanzas/tesoreria"),
        solicitarApi<PagoBandeja[]>("/api/finanzas/pagos").catch(() => []),
      ]);
      setInstrumentos(insts);
      setMovimientos(movs);
      setPagosCuentas(pagosResp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el módulo de Tesorería."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  const cargarLibro = useCallback(async () => {
    setCargandoLibro(true);
    try {
      const params = new URLSearchParams();
      params.set("limite", "500");
      if (filtroInstrumentoId) params.set("instrumento_id", filtroInstrumentoId);
      if (filtroTipoMovimiento) params.set("tipo_movimiento", filtroTipoMovimiento);
      if (filtroFechaDesde) params.set("fecha_desde", filtroFechaDesde);
      if (filtroFechaHasta) params.set("fecha_hasta", filtroFechaHasta);
      if (filtroBusquedaAplicada) params.set("busqueda", filtroBusquedaAplicada);

      const resp = await solicitarApi<RespuestaLibroMovimientos>(
        `/api/finanzas/tesoreria/libro-movimientos?${params.toString()}`
      );
      setLibro(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el libro detallado de bancos y cajas."
      );
    } finally {
      setCargandoLibro(false);
    }
  }, [
    filtroInstrumentoId,
    filtroTipoMovimiento,
    filtroFechaDesde,
    filtroFechaHasta,
    filtroBusquedaAplicada,
  ]);

  const recargarTodo = useCallback(async () => {
    await Promise.all([cargar(), cargarLibro()]);
  }, [cargar, cargarLibro]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  useEffect(() => {
    void cargarLibro();
  }, [cargarLibro]);

  usarAutoRefresco(recargarTodo);

  const hayFiltrosLibro = Boolean(
    filtroInstrumentoId ||
      filtroTipoMovimiento ||
      filtroFechaDesde ||
      filtroFechaHasta ||
      filtroBusqueda.trim()
  );

  const limpiarFiltrosLibro = () => {
    setFiltroInstrumentoId("");
    setFiltroTipoMovimiento("");
    setFiltroFechaDesde("");
    setFiltroFechaHasta("");
    setFiltroBusqueda("");
    setFiltroBusquedaAplicada("");
  };

  const instOrig = instrumentos.find((i) => String(i.id) === origenId);
  const instDest = instrumentos.find((i) => String(i.id) === destinoId);

  // Vista previa en vivo del diferencial cambiario
  const previewDiferencial = useMemo(() => {
    if (tipo !== "CAMBIO_DIVISA" || !instOrig || !instDest) return null;
    const mOrig = Number(montoOrigen || 0);
    const mDest = Number(montoDestino || 0);
    if (mOrig <= 0 || mDest <= 0) return null;

    const tasaRef = Number(tasaHoy?.tasa_usdt || tasaHoy?.tasa_bcv || 0);
    const esBsOrig = instOrig.moneda === "BS";
    const esBsDest = instDest.moneda === "BS";

    let difUsd = 0;
    let difPct = 0;
    if (esBsOrig && !esBsDest && tasaRef > 0) {
      const entregadoUsd = mOrig / tasaRef;
      difUsd = mDest - entregadoUsd;
      difPct = entregadoUsd > 0 ? (difUsd / entregadoUsd) * 100 : 0;
    } else if (!esBsOrig && esBsDest && tasaRef > 0) {
      const recibidoUsd = mDest / tasaRef;
      difUsd = recibidoUsd - mOrig;
      difPct = (difUsd / mOrig) * 100;
    } else if (!esBsOrig && !esBsDest) {
      difUsd = mDest - mOrig;
      difPct = (difUsd / mOrig) * 100;
    } else {
      return null;
    }
    return {
      difUsd: Number(difUsd.toFixed(2)),
      difPct: Number(difPct.toFixed(2)),
    };
  }, [tipo, instOrig, instDest, montoOrigen, montoDestino, tasaHoy]);

  const registrar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    setGuardando(true);
    try {
      const creado = await solicitarApi<MovimientoTesoreriaResumen>(
        "/api/finanzas/tesoreria",
        {
          method: "POST",
          body: JSON.stringify({
            tipo,
            fecha,
            instrumento_origen_id: Number(origenId),
            monto_origen: Number(montoOrigen),
            instrumento_destino_id: Number(destinoId),
            monto_destino: Number(montoDestino),
            tasa_pactada: Number(tasaPactada || 0),
            referencia: referencia.trim(),
            notas: notas.trim(),
          }),
        }
      );
      setExito(`Movimiento ${creado.codigo} registrado atómicamente en ambas cuentas.`);
      setMontoOrigen("");
      setMontoDestino("");
      setTasaPactada("");
      setReferencia("");
      setNotas("");
      await recargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el movimiento de tesorería."
      );
    } finally {
      setGuardando(false);
    }
  };

  const copiarWa = async (m: MovimientoTesoreriaResumen) => {
    const origTxt =
      m.moneda_origen === "BS"
        ? formatearBs(m.monto_origen)
        : `${formatearUsd(m.monto_origen)} ${m.moneda_origen}`;
    const destTxt =
      m.moneda_destino === "BS"
        ? formatearBs(m.monto_destino)
        : `${formatearUsd(m.monto_destino)} ${m.moneda_destino}`;
    const texto = [
      `💱 *TESORERÍA · TEKIO ELECTRONICS (${m.codigo})*`,
      `📅 Fecha: *${m.fecha}* · Tipo: *${m.tipo === "CAMBIO_DIVISA" ? "Cambio de Divisa" : "Transferencia"}*`,
      `📤 Salida: *${m.instrumento_origen}* — ${origTxt}`,
      `📥 Entrada: *${m.instrumento_destino}* — ${destTxt}`,
      m.tipo === "CAMBIO_DIVISA"
        ? `📊 Tasa pactada: *${m.tasa_pactada.toFixed(2)}* · Diferencial: *${m.diferencia_usd >= 0 ? "+" : ""}${formatearUsd(m.diferencia_usd)} (${m.diferencia_pct >= 0 ? "+" : ""}${m.diferencia_pct.toFixed(2)}%)*`
        : "",
      m.referencia ? `🔖 Ref: ${m.referencia}` : "",
      m.notas ? `📝 Notas: ${m.notas}` : "",
    ]
      .filter(Boolean)
      .join("\n");
    await copiarTextoPortapapeles(texto);
    setCopiadoId(m.id);
    setTimeout(() => setCopiadoId(null), 2000);
  };

  const filtrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return movimientos;
    return movimientos.filter((m) =>
      [m.codigo, m.tipo, m.instrumento_origen, m.instrumento_destino, m.referencia, m.notas]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [movimientos, busqueda]);

  const pagosDirectosFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    const base = pagosCuentas.filter((m) => !m.venta_id && m.tipo_documento !== "VENTA");
    if (!q) return base;
    return base.filter((m) =>
      [m.tipo_documento, m.instrumento || "", m.referencia || "", m.nota || "", m.fecha]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [pagosCuentas, busqueda]);

  const registrarMovimientoDirecto = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    setGuardandoDirecto(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        "/api/finanzas/tesoreria/movimiento-directo",
        {
          method: "POST",
          body: JSON.stringify({
            tipo_movimiento: dirTipo,
            instrumento_id: Number(dirInstrumentoId),
            fecha: dirFecha || null,
            monto_moneda_origen: Number(dirMonto),
            referencia: dirReferencia.trim(),
            nota: dirNota.trim(),
          }),
        }
      );
      setModalDirecto(false);
      setDirMonto("");
      setDirReferencia("");
      setDirNota("");
      setExito(res.mensaje || "Movimiento directo registrado correctamente.");
      await recargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el movimiento directo."
      );
    } finally {
      setGuardandoDirecto(false);
    }
  };

  const anularMovimiento = async (m: {
    id: number;
    instrumento?: string | null;
    monto_moneda_origen: number;
    moneda: string;
  }) => {
    const ok = window.confirm(
      `¿Seguro que deseas anular el movimiento #${m.id} (${m.instrumento || "Cuenta"} · ${m.monto_moneda_origen} ${m.moneda})? Esta acción revertirá su impacto en el saldo.`
    );
    if (!ok) return;
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/finanzas/tesoreria/movimientos/${m.id}`,
        { method: "DELETE" }
      );
      if (detalleMovimiento?.id === m.id) {
        setDetalleMovimiento(null);
      }
      setExito(res.mensaje || `Movimiento #${m.id} anulado correctamente.`);
      await recargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo anular el movimiento."
      );
    }
  };

  const exportarTesoreriaExcel = async () => {
    setError(null);
    try {
      await descargarPdfApi(
        "/api/finanzas/tesoreria/excel",
        "Tesoreria_Tekio.xlsx"
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo exportar Tesorería a Excel."
      );
    }
  };

  const instDirSeleccionado = instrumentos.find((i) => String(i.id) === dirInstrumentoId);
  const saldosCuentas = libro?.saldos_cuentas ?? [];
  const movimientosLibro = libro?.movimientos ?? [];
  const resumenLibro = libro?.resumen ?? {
    total_registros: 0,
    mostrados: 0,
    cantidad_entradas: 0,
    cantidad_salidas: 0,
    total_entradas_usd: 0,
    total_salidas_usd: 0,
    neto_usd: 0,
    total_entradas_bs: 0,
    total_salidas_bs: 0,
    neto_bs: 0,
  };
  const cuentaActiva = saldosCuentas.find((c) => String(c.id) === filtroInstrumentoId);

  return (
    <div className="space-y-6">
      {/* Encabezado principal */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
            <Landmark className="w-6 h-6 text-[#E85A28]" />
            Tesorería · Bancos, Cajas y Divisas
          </h2>
          <p className="text-sm text-neutral-500">
            Consulta cada entrada y salida de bancos y cajas, o registra traslados y cambios de divisa con diferencial automático.
          </p>
        </div>

        {esAdmin && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void exportarTesoreriaExcel()}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer transition-colors"
            >
              <FileSpreadsheet className="w-4 h-4" />
              Exportar Excel
            </button>
            <button
              type="button"
              onClick={() => {
                if (!dirInstrumentoId && instrumentos[0]) {
                  setDirInstrumentoId(String(instrumentos[0].id));
                }
                setModalDirecto(true);
              }}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer transition-colors"
            >
              <Plus className="w-4 h-4" />
              Ingreso / Egreso
            </button>
          </div>
        )}
      </div>

      {/* Pestañas superiores en pastilla (estilo Panel de Ventas Tekio) */}
      <div className="inline-flex flex-wrap items-center gap-1.5 p-1.5 rounded-2xl bg-[#F6F6F6] border border-neutral-200/80">
        <button
          type="button"
          onClick={() => setPestana("libro")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-bold transition-all cursor-pointer ${
            pestana === "libro"
              ? "bg-[#191818] text-white shadow-sm"
              : "text-neutral-600 hover:text-[#191818] hover:bg-white/80"
          }`}
        >
          <BookOpen className="w-4 h-4" />
          Libro Detallado de Bancos y Cajas
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-black tabular-nums ${
              pestana === "libro"
                ? "bg-[#E85A28] text-white"
                : "bg-neutral-200 text-neutral-700"
            }`}
          >
            {resumenLibro.total_registros}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setPestana("cambios")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-bold transition-all cursor-pointer ${
            pestana === "cambios"
              ? "bg-[#191818] text-white shadow-sm"
              : "text-neutral-600 hover:text-[#191818] hover:bg-white/80"
          }`}
        >
          <ArrowLeftRight className="w-4 h-4" />
          Cambios de Divisa y Traslados
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-black tabular-nums ${
              pestana === "cambios"
                ? "bg-[#E85A28] text-white"
                : "bg-neutral-200 text-neutral-700"
            }`}
          >
            {movimientos.length}
          </span>
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-4 rounded-2xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-4 rounded-2xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-800">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* ==================== PESTAÑA 1: LIBRO DETALLADO ==================== */}
      {pestana === "libro" && (
        <div className="space-y-5">
          {/* Tarjetas clickeables de Bancos y Cajas */}
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Wallet className="w-4 h-4 text-[#E85A28]" />
                <h3 className="text-sm font-black uppercase tracking-wide text-[#191818]">
                  Bancos y Cajas ({saldosCuentas.length})
                </h3>
                {cuentaActiva && (
                  <span className="px-2.5 py-0.5 rounded-full bg-[#FDF0EB] text-[#E85A28] text-xs font-bold">
                    Filtrado: {cuentaActiva.nombre}
                  </span>
                )}
              </div>
              {filtroInstrumentoId && (
                <button
                  type="button"
                  onClick={() => setFiltroInstrumentoId("")}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white hover:bg-[#F6F6F6] text-xs font-bold text-[#191818] cursor-pointer transition-colors"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  Ver todas las cuentas
                </button>
              )}
            </div>

            {cargandoLibro && saldosCuentas.length === 0 ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {[1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-24 rounded-2xl bg-neutral-100 animate-pulse" />
                ))}
              </div>
            ) : saldosCuentas.length === 0 ? (
              <div className="bg-white rounded-2xl border border-neutral-200/80 p-5 text-sm text-neutral-500 text-center">
                No hay cuentas bancarias o cajas disponibles.
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {saldosCuentas.map((cuenta) => {
                  const activa = String(cuenta.id) === filtroInstrumentoId;
                  return (
                    <button
                      key={cuenta.id}
                      type="button"
                      onClick={() =>
                        setFiltroInstrumentoId(activa ? "" : String(cuenta.id))
                      }
                      className={`text-left rounded-2xl p-4 transition-all cursor-pointer border-2 ${
                        activa
                          ? "bg-[#FFF8F5] border-[#E85A28] shadow-[0_6px_20px_rgba(232,90,40,0.12)]"
                          : "bg-white border-neutral-200/80 hover:border-[#E85A28]/50 hover:shadow-sm"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2 mb-2">
                        <div className="min-w-0">
                          <p className="text-sm font-black text-[#191818] truncate">
                            {cuenta.nombre}
                          </p>
                          <p className="text-[11px] font-medium text-neutral-500 truncate">
                            {cuenta.tipo_instrumento}
                          </p>
                        </div>
                        <span
                          className={`shrink-0 px-2 py-0.5 rounded-full text-[10px] font-black uppercase ${
                            activa
                              ? "bg-[#E85A28] text-white"
                              : "bg-[#F6F6F6] text-neutral-700 border border-neutral-200"
                          }`}
                        >
                          {cuenta.moneda}
                        </span>
                      </div>

                      <p
                        className={`text-lg font-black tabular-nums leading-tight ${
                          cuenta.saldo_moneda_origen < 0
                            ? "text-red-600"
                            : "text-[#191818]"
                        }`}
                      >
                        {formatearSaldoConMoneda(
                          cuenta.saldo_moneda_origen,
                          cuenta.moneda
                        )}
                      </p>

                      <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-neutral-500 tabular-nums">
                        <span>
                          {cuenta.moneda === "BS"
                            ? `≈ ${formatearUsd(cuenta.saldo_usd)}`
                            : `Equiv. ${formatearUsd(cuenta.saldo_usd)}`}
                        </span>
                        <span className="font-semibold text-neutral-600">
                          {cuenta.cantidad_movimientos}{" "}
                          {cuenta.cantidad_movimientos === 1 ? "mov." : "movs."}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Barra de búsqueda y filtros en 1 bloque limpio */}
          <div className="bg-white border border-neutral-200/80 rounded-2xl p-4 shadow-[0_4px_20px_rgb(0,0,0,0.03)] space-y-3">
            <div className="flex flex-col lg:flex-row gap-3">
              {/* Buscador amplio */}
              <div className="relative flex-1 min-w-0">
                <Search className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={filtroBusqueda}
                  onChange={(e) => setFiltroBusqueda(e.target.value)}
                  placeholder="Buscar por referencia, nombre (cliente/proveedor), monto, fecha (2026-12-05 o 05/12/2026), nota o venta..."
                  className="w-full pl-10 pr-9 py-2.5 rounded-xl border border-neutral-200 bg-[#F6F6F6] focus:bg-white focus:border-[#E85A28] focus:outline-none text-sm text-[#191818] placeholder:text-neutral-400 transition-colors"
                />
                {filtroBusqueda && (
                  <button
                    type="button"
                    onClick={() => setFiltroBusqueda("")}
                    aria-label="Borrar búsqueda"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg hover:bg-neutral-200/70 text-neutral-500 cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {/* Selector de Banco / Caja */}
              <div className="w-full lg:w-64">
                <select
                  value={filtroInstrumentoId}
                  onChange={(e) => setFiltroInstrumentoId(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl border border-neutral-200 bg-white text-sm font-semibold text-[#191818] focus:border-[#E85A28] focus:outline-none"
                >
                  <option value="">Todas las cuentas</option>
                  {saldosCuentas.map((c) => (
                    <option key={c.id} value={String(c.id)}>
                      {c.nombre} ({c.moneda})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1 border-t border-neutral-100">
              {/* Botones pill Todos / Entradas / Salidas */}
              <div className="inline-flex items-center gap-1 p-1 rounded-xl bg-[#F6F6F6] border border-neutral-200/70">
                <button
                  type="button"
                  onClick={() => setFiltroTipoMovimiento("")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    filtroTipoMovimiento === ""
                      ? "bg-[#191818] text-white"
                      : "text-neutral-600 hover:text-[#191818]"
                  }`}
                >
                  Todos
                </button>
                <button
                  type="button"
                  onClick={() => setFiltroTipoMovimiento("INGRESO")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    filtroTipoMovimiento === "INGRESO"
                      ? "bg-emerald-600 text-white"
                      : "text-emerald-700 hover:bg-emerald-50"
                  }`}
                >
                  ↑ Entradas
                </button>
                <button
                  type="button"
                  onClick={() => setFiltroTipoMovimiento("EGRESO")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    filtroTipoMovimiento === "EGRESO"
                      ? "bg-red-600 text-white"
                      : "text-red-700 hover:bg-red-50"
                  }`}
                >
                  ↓ Salidas
                </button>
              </div>

              {/* Fechas + Limpiar */}
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-1.5">
                  <label className="text-[11px] font-bold uppercase text-neutral-500">
                    Desde
                  </label>
                  <input
                    type="date"
                    value={filtroFechaDesde}
                    onChange={(e) => setFiltroFechaDesde(e.target.value)}
                    className="px-2.5 py-1.5 rounded-xl border border-neutral-200 bg-white text-xs font-medium text-[#191818] focus:border-[#E85A28] focus:outline-none"
                  />
                </div>
                <div className="flex items-center gap-1.5">
                  <label className="text-[11px] font-bold uppercase text-neutral-500">
                    Hasta
                  </label>
                  <input
                    type="date"
                    value={filtroFechaHasta}
                    onChange={(e) => setFiltroFechaHasta(e.target.value)}
                    className="px-2.5 py-1.5 rounded-xl border border-neutral-200 bg-white text-xs font-medium text-[#191818] focus:border-[#E85A28] focus:outline-none"
                  />
                </div>
                {hayFiltrosLibro && (
                  <button
                    type="button"
                    onClick={limpiarFiltrosLibro}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#FDF0EB] hover:bg-[#FCE2D7] text-[#E85A28] text-xs font-bold cursor-pointer transition-colors"
                  >
                    <X className="w-3.5 h-3.5" />
                    Limpiar
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* 3 KPIs en vivo del filtro */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {/* Entradas */}
            <div className="bg-white border border-emerald-200/80 rounded-2xl p-4 shadow-[0_4px_20px_rgb(0,0,0,0.03)]">
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-black uppercase tracking-wide text-emerald-700">
                  Entradas (Ingresos)
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[11px] font-bold tabular-nums">
                  <ArrowUpRight className="w-3 h-3" />
                  {resumenLibro.cantidad_entradas} movs.
                </span>
              </div>
              <p className="text-2xl font-black text-emerald-700 tabular-nums">
                +{formatearUsd(resumenLibro.total_entradas_usd)}
              </p>
              {resumenLibro.total_entradas_bs > 0 && (
                <p className="text-xs font-semibold text-emerald-700/80 mt-1 tabular-nums">
                  En Bs: +{formatearBs(resumenLibro.total_entradas_bs)}
                </p>
              )}
            </div>

            {/* Salidas */}
            <div className="bg-white border border-red-200/80 rounded-2xl p-4 shadow-[0_4px_20px_rgb(0,0,0,0.03)]">
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-black uppercase tracking-wide text-red-700">
                  Salidas (Egresos)
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-red-50 text-red-700 text-[11px] font-bold tabular-nums">
                  <ArrowDownLeft className="w-3 h-3" />
                  {resumenLibro.cantidad_salidas} movs.
                </span>
              </div>
              <p className="text-2xl font-black text-red-700 tabular-nums">
                -{formatearUsd(resumenLibro.total_salidas_usd)}
              </p>
              {resumenLibro.total_salidas_bs > 0 && (
                <p className="text-xs font-semibold text-red-700/80 mt-1 tabular-nums">
                  En Bs: -{formatearBs(resumenLibro.total_salidas_bs)}
                </p>
              )}
            </div>

            {/* Flujo Neto */}
            <div
              className={`rounded-2xl p-4 shadow-[0_4px_20px_rgb(0,0,0,0.03)] border ${
                resumenLibro.neto_usd > 0
                  ? "bg-emerald-950 text-white border-emerald-900"
                  : resumenLibro.neto_usd < 0
                    ? "bg-red-950 text-white border-red-900"
                    : "bg-[#191818] text-white border-neutral-800"
              }`}
            >
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-black uppercase tracking-wide text-white/75">
                  Flujo Neto del Filtro
                </span>
                <span className="px-2 py-0.5 rounded-full bg-white/15 text-white text-[11px] font-bold tabular-nums">
                  {resumenLibro.mostrados} / {resumenLibro.total_registros}
                </span>
              </div>
              <p
                className={`text-2xl font-black tabular-nums ${
                  resumenLibro.neto_usd > 0
                    ? "text-emerald-300"
                    : resumenLibro.neto_usd < 0
                      ? "text-red-300"
                      : "text-white"
                }`}
              >
                {resumenLibro.neto_usd > 0 ? "+" : ""}
                {formatearUsd(resumenLibro.neto_usd)}
              </p>
              {(resumenLibro.total_entradas_bs > 0 || resumenLibro.total_salidas_bs > 0) && (
                <p className="text-xs font-semibold text-white/75 mt-1 tabular-nums">
                  Neto Bs: {resumenLibro.neto_bs > 0 ? "+" : ""}
                  {formatearBs(resumenLibro.neto_bs)}
                </p>
              )}
            </div>
          </div>

          {/* Tabla completa de Entradas y Salidas */}
          <div className="bg-white border border-neutral-200/80 rounded-2xl p-5 shadow-[0_8px_30px_rgb(0,0,0,0.04)] space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-black text-[#191818]">
                  Libro de Entradas y Salidas ({resumenLibro.mostrados}
                  {resumenLibro.total_registros > resumenLibro.mostrados
                    ? ` de ${resumenLibro.total_registros}`
                    : ""}
                  )
                </h3>
                <p className="text-xs text-neutral-500">
                  Movimientos cronológicos de todas las cuentas bancarias y cajas con trazabilidad completa.
                </p>
              </div>
            </div>

            {cargandoLibro ? (
              <div className="space-y-2">
                {[1, 2, 3, 4, 5].map((i) => (
                  <div key={i} className="h-12 rounded-xl bg-neutral-100 animate-pulse" />
                ))}
              </div>
            ) : movimientosLibro.length === 0 ? (
              <div className="py-10 text-center space-y-2">
                <p className="text-sm font-semibold text-neutral-600">
                  No se encontraron movimientos con los filtros actuales.
                </p>
                {hayFiltrosLibro && (
                  <button
                    type="button"
                    onClick={limpiarFiltrosLibro}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Limpiar filtros
                  </button>
                )}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-[#F6F6F6] border-y border-neutral-200 uppercase text-[10px] font-bold text-neutral-500">
                    <tr>
                      <th className="px-3 py-2.5 whitespace-nowrap">Fecha / ID</th>
                      <th className="px-3 py-2.5 whitespace-nowrap">Banco / Caja</th>
                      <th className="px-3 py-2.5 whitespace-nowrap">Tipo / Documento</th>
                      <th className="px-3 py-2.5">Nombre / Referencia / Detalle</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Monto Origen</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Equiv. USD</th>
                      <th className="px-3 py-2.5 text-center whitespace-nowrap">Estado</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100 tabular-nums">
                    {movimientosLibro.map((m) => {
                      const esEntrada = m.tipo_movimiento === "INGRESO";
                      const puedeAnular =
                        esDireccion && !m.venta_id && m.tipo_documento !== "VENTA";
                      return (
                        <tr
                          key={m.id}
                          className="hover:bg-[#F6F6F6]/70 transition-colors"
                        >
                          {/* Fecha / ID */}
                          <td className="px-3 py-2.5 whitespace-nowrap align-top">
                            <p className="font-bold text-[#191818]">{m.fecha}</p>
                            <p className="font-mono text-[11px] text-neutral-400">
                              #{m.id}
                            </p>
                          </td>

                          {/* Banco / Caja */}
                          <td className="px-3 py-2.5 align-top">
                            <p className="font-bold text-[#191818] whitespace-nowrap">
                              {m.instrumento || "—"}
                            </p>
                            <div className="flex items-center gap-1.5 mt-0.5">
                              <span className="px-1.5 py-0.5 rounded bg-neutral-100 text-neutral-600 font-bold text-[10px]">
                                {m.moneda}
                              </span>
                              {m.sucursal && (
                                <span className="text-[11px] text-neutral-500 truncate max-w-[120px]">
                                  {m.sucursal}
                                </span>
                              )}
                            </div>
                          </td>

                          {/* Tipo / Documento */}
                          <td className="px-3 py-2.5 whitespace-nowrap align-top">
                            <div className="flex flex-col items-start gap-1">
                              <span
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-black text-[10px] ${
                                  esEntrada
                                    ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                    : "bg-red-50 text-red-700 border border-red-200"
                                }`}
                              >
                                {esEntrada ? "↑ ENTRADA" : "↓ SALIDA"}
                              </span>
                              <span className="inline-block px-2 py-0.5 rounded-full bg-[#FDF0EB] text-[#E85A28] font-bold text-[10px]">
                                {m.tipo_documento}
                              </span>
                            </div>
                          </td>

                          {/* Nombre / Referencia / Detalle */}
                          <td className="px-3 py-2.5 align-top max-w-[320px]">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {m.tercero_nombre && (
                                <span className="font-bold text-[#191818]">
                                  {m.tercero_nombre}
                                </span>
                              )}
                              {m.numero_venta && (
                                <span className="px-1.5 py-0.5 rounded bg-neutral-900 text-white font-mono text-[10px] font-bold">
                                  {m.numero_venta}
                                </span>
                              )}
                              {m.categoria_gasto && (
                                <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 text-[10px] font-semibold">
                                  {m.categoria_gasto}
                                </span>
                              )}
                            </div>
                            {m.referencia && (
                              <p className="font-mono text-[11px] text-neutral-700 mt-0.5 truncate">
                                Ref: {m.referencia}
                              </p>
                            )}
                            {m.nota ? (
                              <p className="text-[11px] text-neutral-500 mt-0.5 line-clamp-2">
                                {m.nota}
                              </p>
                            ) : (
                              !m.tercero_nombre &&
                              !m.referencia && (
                                <span className="text-neutral-400">—</span>
                              )
                            )}
                          </td>

                          {/* Monto Origen */}
                          <td
                            className={`px-3 py-2.5 text-right whitespace-nowrap font-black align-top ${
                              esEntrada ? "text-emerald-700" : "text-red-700"
                            }`}
                          >
                            {esEntrada ? "+" : "-"}
                            {formatearMontoConMoneda(
                              m.monto_moneda_origen,
                              m.moneda
                            )}
                          </td>

                          {/* Equiv. USD */}
                          <td
                            className={`px-3 py-2.5 text-right whitespace-nowrap font-bold align-top ${
                              esEntrada ? "text-emerald-700" : "text-red-700"
                            }`}
                          >
                            {m.usd_firmado >= 0 ? "+" : "-"}
                            {formatearUsd(Math.abs(m.usd_firmado))}
                          </td>

                          {/* Estado */}
                          <td className="px-3 py-2.5 text-center whitespace-nowrap align-top">
                            <span
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                m.conciliado
                                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                  : "bg-amber-50 text-amber-700 border border-amber-200"
                              }`}
                            >
                              {m.conciliado ? "Conciliado" : "Pendiente"}
                            </span>
                          </td>

                          {/* Acciones */}
                          <td className="px-3 py-2.5 text-right whitespace-nowrap align-top">
                            <div className="inline-flex items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => setDetalleMovimiento(m)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-neutral-200 bg-white hover:bg-[#F6F6F6] text-[#191818] text-xs font-bold cursor-pointer transition-colors"
                              >
                                <Eye className="w-3.5 h-3.5 text-[#E85A28]" />
                                Ver
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  setEditDescObj({
                                    tipo_entidad: "PAGO",
                                    entidad_id: m.id,
                                    titulo: `Movimiento #${m.id} · ${m.tipo_documento} (${m.fecha})`,
                                    descripcionActual: m.nota || "",
                                    referenciaActual: m.referencia || "",
                                  })
                                }
                                title="Editar descripción o referencia"
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-bold cursor-pointer transition-colors"
                              >
                                <Pencil className="w-3.5 h-3.5" />
                                Editar
                              </button>
                              {puedeAnular && (
                                <button
                                  type="button"
                                  onClick={() => void anularMovimiento(m)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer transition-colors"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                  Anular
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ==================== PESTAÑA 2: CAMBIOS DE DIVISA Y TRASLADOS ==================== */}
      {pestana === "cambios" && (
        <div className="space-y-6">
          {/* Formulario interactivo */}
          <form
            onSubmit={registrar}
            className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-[0_8px_30px_rgb(0,0,0,0.04)] space-y-4"
          >
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Operación
                </label>
                <select
                  value={tipo}
                  onChange={(e) => setTipo(e.target.value as "TRANSFERENCIA" | "CAMBIO_DIVISA")}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm font-bold"
                >
                  <option value="CAMBIO_DIVISA">Cambio de Divisa</option>
                  <option value="TRANSFERENCIA">Transferencia (Misma Moneda)</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Fecha
                </label>
                <input
                  type="date"
                  required
                  value={fecha}
                  onChange={(e) => setFecha(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Cuenta Origen (Salida)
                </label>
                <select
                  required
                  value={origenId}
                  onChange={(e) => setOrigenId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm"
                >
                  <option value="">Seleccionar...</option>
                  {instrumentos.map((i) => (
                    <option key={i.id} value={String(i.id)}>
                      {i.nombre} ({i.moneda})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Monto Salida ({instOrig?.moneda || "—"})
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  required
                  value={montoOrigen}
                  onChange={(e) => setMontoOrigen(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm tabular-nums"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Cuenta Destino (Entrada)
                </label>
                <select
                  required
                  value={destinoId}
                  onChange={(e) => setDestinoId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm"
                >
                  <option value="">Seleccionar...</option>
                  {instrumentos.map((i) => (
                    <option key={i.id} value={String(i.id)}>
                      {i.nombre} ({i.moneda})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Monto Entrada ({instDest?.moneda || "—"})
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  required
                  value={montoDestino}
                  onChange={(e) => setMontoDestino(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm tabular-nums"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Tasa Pactada (Opcional)
                </label>
                <input
                  type="number"
                  step="0.0001"
                  min="0"
                  value={tasaPactada}
                  onChange={(e) => setTasaPactada(e.target.value)}
                  placeholder="Auto si vacío"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm tabular-nums"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Referencia
                </label>
                <input
                  type="text"
                  value={referencia}
                  onChange={(e) => setReferencia(e.target.value)}
                  placeholder="Nro. ref / comprobante"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-sm"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex-1 min-w-[220px]">
                <input
                  type="text"
                  value={notas}
                  onChange={(e) => setNotas(e.target.value)}
                  placeholder="Observaciones de la operación..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-200 bg-white text-xs"
                />
              </div>

              {previewDiferencial && (
                <div
                  className={`px-3.5 py-2 rounded-xl text-xs font-black tabular-nums border ${
                    previewDiferencial.difUsd >= 0
                      ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                      : "bg-red-50 border-red-200 text-red-700"
                  }`}
                >
                  {previewDiferencial.difUsd >= 0 ? "Ganancia" : "Pérdida"} cambiaria:{" "}
                  {previewDiferencial.difUsd >= 0 ? "+" : ""}
                  {formatearUsd(previewDiferencial.difUsd)} (
                  {previewDiferencial.difPct >= 0 ? "+" : ""}
                  {previewDiferencial.difPct.toFixed(2)}%)
                </div>
              )}

              <button
                type="submit"
                disabled={guardando}
                className="px-5 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                {guardando ? "Registrando..." : "Registrar Movimiento"}
              </button>
            </div>
          </form>

          {/* Historial de Cambios y Traslados */}
          <div className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-[0_8px_30px_rgb(0,0,0,0.04)] space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-base font-bold text-[#191818]">
                Historial de Tesorería ({filtrados.length})
              </h3>
              <div className="w-full sm:w-80">
                <BuscadorTabla
                  valor={busqueda}
                  alCambiar={setBusqueda}
                  placeholder="Buscar por código, cuenta o referencia..."
                />
              </div>
            </div>

            {cargando ? (
              <div className="h-24 rounded-xl bg-neutral-100 animate-pulse" />
            ) : filtrados.length === 0 ? (
              <p className="text-sm text-neutral-500 py-6 text-center">
                No hay movimientos de tesorería registrados.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                    <tr>
                      <th className="px-3 py-2.5">Código / Fecha</th>
                      <th className="px-3 py-2.5">Origen → Destino</th>
                      <th className="px-3 py-2.5 text-right">Salida</th>
                      <th className="px-3 py-2.5 text-right">Entrada</th>
                      <th className="px-3 py-2.5 text-right">Diferencial</th>
                      <th className="px-3 py-2.5 text-right">WhatsApp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100 tabular-nums">
                    {filtrados.map((m) => (
                      <tr key={m.id} className="hover:bg-white/60">
                        <td className="px-3 py-2.5">
                          <p className="font-mono font-bold text-[#191818]">{m.codigo}</p>
                          <p className="text-[11px] text-neutral-500">
                            {m.fecha} · {m.tipo === "CAMBIO_DIVISA" ? "Cambio" : "Traslado"}
                          </p>
                        </td>
                        <td className="px-3 py-2.5">
                          <p className="font-semibold text-[#191818]">
                            {m.instrumento_origen} → {m.instrumento_destino}
                          </p>
                          <p className="text-[11px] text-neutral-500">
                            {m.referencia || "—"} {m.notas ? `· ${m.notas}` : ""}
                          </p>
                        </td>
                        <td className="px-3 py-2.5 text-right font-semibold text-red-700">
                          {m.moneda_origen === "BS"
                            ? formatearBs(m.monto_origen)
                            : formatearUsd(m.monto_origen)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-semibold text-emerald-700">
                          {m.moneda_destino === "BS"
                            ? formatearBs(m.monto_destino)
                            : formatearUsd(m.monto_destino)}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          {m.tipo === "CAMBIO_DIVISA" ? (
                            <span
                              className={`inline-block px-2 py-0.5 rounded-full font-black text-[11px] ${
                                m.diferencia_usd >= 0
                                  ? "bg-emerald-50 text-emerald-700"
                                  : "bg-red-50 text-red-700"
                              }`}
                            >
                              {m.diferencia_usd >= 0 ? "+" : ""}
                              {formatearUsd(m.diferencia_usd)} ({m.diferencia_pct >= 0 ? "+" : ""}
                              {m.diferencia_pct.toFixed(2)}%)
                            </span>
                          ) : (
                            <span className="text-neutral-400">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            <BotonReciboEgresoPdf
                              tipo="CUENTA_CORRIENTE"
                              id={m.id}
                              nombreArchivo={`Recibo_Egreso_${m.codigo}.pdf`}
                              onError={setError}
                            />
                            <button
                              type="button"
                              onClick={() => void copiarWa(m)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold cursor-pointer"
                            >
                              {copiadoId === m.id ? (
                                <Check className="w-3.5 h-3.5" />
                              ) : (
                                <Copy className="w-3.5 h-3.5" />
                              )}
                              {copiadoId === m.id ? "¡Copiado!" : "Copiar"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Movimientos Directos y Otros Movimientos de Tesorería */}
          <div className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-[0_8px_30px_rgb(0,0,0,0.04)] space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-bold text-[#191818]">
                  Movimientos Directos y Ajustes de Cuentas ({pagosDirectosFiltrados.length})
                </h3>
                <p className="text-xs text-neutral-500">
                  Ingresos, egresos directos, abonos y movimientos no vinculados a notas de venta.
                </p>
              </div>
            </div>

            {cargando ? (
              <div className="h-20 rounded-xl bg-neutral-100 animate-pulse" />
            ) : pagosDirectosFiltrados.length === 0 ? (
              <p className="text-sm text-neutral-500 py-5 text-center">
                No hay movimientos directos registrados.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                    <tr>
                      <th className="px-3 py-2.5">ID / Fecha</th>
                      <th className="px-3 py-2.5">Instrumento / Tipo</th>
                      <th className="px-3 py-2.5">Referencia / Nota</th>
                      <th className="px-3 py-2.5 text-right">Monto</th>
                      {esDireccion && <th className="px-3 py-2.5 text-right">Acciones</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100 tabular-nums">
                    {pagosDirectosFiltrados.map((m) => (
                      <tr key={m.id} className="hover:bg-white/60">
                        <td className="px-3 py-2.5">
                          <p className="font-mono font-bold text-[#191818]">#{m.id}</p>
                          <p className="text-[11px] text-neutral-500">{m.fecha}</p>
                        </td>
                        <td className="px-3 py-2.5">
                          <p className="font-semibold text-[#191818]">{m.instrumento || "—"}</p>
                          <span className="inline-block px-2 py-0.5 rounded-full bg-[#FDF0EB] text-[#E85A28] font-bold text-[10px]">
                            {m.tipo_documento}
                          </span>
                        </td>
                        <td className="px-3 py-2.5">
                          <p className="font-mono text-[#191818]">{m.referencia || "—"}</p>
                          <p className="text-[11px] text-neutral-500">{m.nota || "—"}</p>
                        </td>
                        <td className="px-3 py-2.5 text-right font-bold text-[#191818]">
                          {m.moneda === "BS"
                            ? formatearBs(m.monto_moneda_origen)
                            : `${formatearUsd(m.monto_moneda_origen)} ${m.moneda}`}
                        </td>
                        {esDireccion && (
                          <td className="px-3 py-2.5 text-right">
                            <div className="flex flex-wrap items-center justify-end gap-1.5">
                              {!m.venta_id && m.tipo_documento !== "VENTA" && (
                                <button
                                  type="button"
                                  onClick={() => void anularMovimiento(m)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                  Anular
                                </button>
                              )}
                            </div>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ==================== MODAL: DETALLE COMPLETO DEL MOVIMIENTO ==================== */}
      {detalleMovimiento && (
        <div
          className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4"
          onClick={() => setDetalleMovimiento(null)}
        >
          <div
            className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-6 shadow-2xl space-y-5"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Cabecera del modal */}
            <div className="flex items-start justify-between gap-3 border-b border-neutral-100 pb-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-lg font-black text-[#191818]">
                    Detalle Completo del Movimiento #{detalleMovimiento.id}
                  </h3>
                  <span
                    className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-black ${
                      detalleMovimiento.tipo_movimiento === "INGRESO"
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-red-50 text-red-700 border border-red-200"
                    }`}
                  >
                    {detalleMovimiento.tipo_movimiento === "INGRESO"
                      ? "↑ ENTRADA"
                      : "↓ SALIDA"}
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full bg-[#FDF0EB] text-[#E85A28] text-[11px] font-bold">
                    {detalleMovimiento.tipo_documento}
                  </span>
                </div>
                <p className="text-xs text-neutral-500 mt-1">
                  Fecha: <span className="font-bold text-[#191818]">{detalleMovimiento.fecha}</span> ·{" "}
                  {detalleMovimiento.instrumento} ({detalleMovimiento.moneda})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDetalleMovimiento(null)}
                className="p-1.5 rounded-lg hover:bg-neutral-100 text-neutral-500 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Bloque destacado de montos */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="rounded-xl bg-[#F6F6F6] p-3.5 border border-neutral-200/70">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Monto Moneda Origen
                </p>
                <p
                  className={`text-lg font-black tabular-nums mt-0.5 ${
                    detalleMovimiento.tipo_movimiento === "INGRESO"
                      ? "text-emerald-700"
                      : "text-red-700"
                  }`}
                >
                  {detalleMovimiento.tipo_movimiento === "INGRESO" ? "+" : "-"}
                  {formatearMontoConMoneda(
                    detalleMovimiento.monto_moneda_origen,
                    detalleMovimiento.moneda
                  )}
                </p>
              </div>

              <div className="rounded-xl bg-[#F6F6F6] p-3.5 border border-neutral-200/70">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Equivalente USD Real
                </p>
                <p
                  className={`text-lg font-black tabular-nums mt-0.5 ${
                    detalleMovimiento.usd_firmado >= 0
                      ? "text-emerald-700"
                      : "text-red-700"
                  }`}
                >
                  {detalleMovimiento.usd_firmado >= 0 ? "+" : "-"}
                  {formatearUsd(Math.abs(detalleMovimiento.usd_real))}
                </p>
              </div>

              <div className="rounded-xl bg-[#F6F6F6] p-3.5 border border-neutral-200/70">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Equivalente USD Nominal
                </p>
                <p className="text-lg font-black tabular-nums text-[#191818] mt-0.5">
                  {formatearUsd(detalleMovimiento.usd_nominal)}
                </p>
              </div>
            </div>

            {/* Cuadrícula de campos detallados */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">ID / Fecha</p>
                <p className="font-bold text-[#191818] mt-0.5 font-mono">
                  #{detalleMovimiento.id} · {detalleMovimiento.fecha}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">Banco / Caja</p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.instrumento} ({detalleMovimiento.moneda})
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Cliente / Proveedor
                </p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.tercero_nombre || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">Nro. Venta</p>
                <p className="font-bold text-[#191818] font-mono mt-0.5">
                  {detalleMovimiento.numero_venta || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">Asesor</p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.asesor || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">Sucursal</p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.sucursal || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Categoría de Gasto
                </p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.categoria_gasto || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">Referencia</p>
                <p className="font-bold text-[#191818] font-mono mt-0.5 break-all">
                  {detalleMovimiento.referencia || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Tasas del Día (BCV / USDT)
                </p>
                <p className="font-bold text-[#191818] tabular-nums mt-0.5">
                  BCV: {detalleMovimiento.tasa_bcv_dia > 0 ? detalleMovimiento.tasa_bcv_dia.toFixed(2) : "—"} ·{" "}
                  USDT: {detalleMovimiento.tasa_usdt_dia > 0 ? detalleMovimiento.tasa_usdt_dia.toFixed(2) : "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Estado de Verificación
                </p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.estado_verificacion || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Conciliado Bancariamente
                </p>
                <p className="mt-0.5">
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold ${
                      detalleMovimiento.conciliado
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-amber-50 text-amber-700 border border-amber-200"
                    }`}
                  >
                    {detalleMovimiento.conciliado ? "Sí · Conciliado" : "No · Pendiente"}
                  </span>
                </p>
              </div>

              <div className="rounded-xl border border-neutral-200/80 p-3">
                <p className="text-[10px] font-bold uppercase text-neutral-500">
                  Verificado por
                </p>
                <p className="font-bold text-[#191818] mt-0.5">
                  {detalleMovimiento.verificado_por || "—"}
                </p>
              </div>
            </div>

            {/* Nota completa */}
            <div className="rounded-xl bg-[#F6F6F6] border border-neutral-200/80 p-3.5">
              <p className="text-[10px] font-bold uppercase text-neutral-500 mb-1">
                Nota / Concepto Completo
              </p>
              <p className="text-sm text-[#191818] whitespace-pre-wrap break-words">
                {detalleMovimiento.nota || "Sin nota registrada."}
              </p>
            </div>

            {/* Pie del modal */}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-neutral-100">
              <div>
                {esDireccion &&
                  !detalleMovimiento.venta_id &&
                  detalleMovimiento.tipo_documento !== "VENTA" && (
                    <button
                      type="button"
                      onClick={() => void anularMovimiento(detalleMovimiento)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Anular Movimiento
                    </button>
                  )}
              </div>
              <button
                type="button"
                onClick={() => setDetalleMovimiento(null)}
                className="px-4 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== MODAL: + INGRESO / EGRESO DIRECTO ==================== */}
      {modalDirecto && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-black text-[#191818]">
                Registrar Ingreso / Egreso Directo
              </h3>
              <button
                type="button"
                onClick={() => setModalDirecto(false)}
                className="p-1.5 rounded-lg hover:bg-neutral-100 text-neutral-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={registrarMovimientoDirecto} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Tipo de movimiento
                  </label>
                  <select
                    value={dirTipo}
                    onChange={(e) =>
                      setDirTipo(e.target.value as "INGRESO" | "EGRESO")
                    }
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white font-bold"
                  >
                    <option value="INGRESO">INGRESO (+)</option>
                    <option value="EGRESO">EGRESO (-)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Fecha
                  </label>
                  <input
                    type="date"
                    required
                    value={dirFecha}
                    onChange={(e) => setDirFecha(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Instrumento / Cuenta *
                </label>
                <select
                  required
                  value={dirInstrumentoId}
                  onChange={(e) => setDirInstrumentoId(e.target.value)}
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
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Monto ({instDirSeleccionado?.moneda || "Moneda"}) *
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={dirMonto}
                    onChange={(e) => setDirMonto(e.target.value)}
                    placeholder="0.00"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Referencia
                  </label>
                  <input
                    type="text"
                    maxLength={120}
                    value={dirReferencia}
                    onChange={(e) => setDirReferencia(e.target.value)}
                    placeholder="Nro. ref / recibo"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Concepto / Nota *
                </label>
                <textarea
                  rows={2}
                  required
                  minLength={3}
                  maxLength={500}
                  value={dirNota}
                  onChange={(e) => setDirNota(e.target.value)}
                  placeholder="Ej. Aporte de capital, ajuste de caja, comisión bancaria..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalDirecto(false)}
                  className="px-4 py-2 rounded-xl border border-neutral-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoDirecto}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoDirecto ? "Guardando..." : "Registrar"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      <ModalEditarDescripcion
        objetivo={editDescObj}
        alCerrar={() => setEditDescObj(null)}
        alGuardar={async (msg) => {
          setExito(msg);
          await Promise.all([cargar(), cargarLibro()]);
        }}
      />
    </div>
  );
}
