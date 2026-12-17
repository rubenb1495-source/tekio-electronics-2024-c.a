"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowLeftRight,
  CheckCircle2,
  FileDown,
  Laptop,
  PackageCheck,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

export interface CxcObjetivo {
  id: number;
  numero_venta: string;
  cliente: string;
  saldo_pendiente_usd: number;
}

export interface CxpObjetivo {
  id: number;
  numero_compra: string;
  proveedor: string;
  saldo_pendiente_usd: number;
}

interface CxpPendienteItem {
  id: number;
  numero_compra: string;
  fecha: string;
  proveedor: string;
  factura_orden: string;
  saldo_pendiente_usd: number;
}

interface EquipoDisponibleItem {
  id: number;
  serial: string;
  marca: string;
  modelo: string;
  estado: string;
  sucursal: string;
  costo_compra_usd: number;
  costo_final_usd: number;
  costo_sugerido_usd: number;
}

interface FilaEquipoRecibido {
  marca: string;
  modelo: string;
  serial: string;
  trae_cargador: boolean;
  valor_acordado_usd: string;
  observaciones: string;
}

interface EquipoSeleccionadoCxp {
  equipo: EquipoDisponibleItem;
  modo: "AL_COSTO" | "PRECIO_ACORDADO";
  valor_acordado_usd: string;
}

// ============================================================================
// 1. MODAL COBRAR CXC CON MERCANCÍA
// ============================================================================

export function ModalCobrarCxcMercancia({
  cxc,
  todasCxc,
  sucursales,
  alCerrar,
  alCompletar,
}: {
  cxc: CxcObjetivo;
  todasCxc?: CxcObjetivo[];
  sucursales: Sucursal[];
  alCerrar: () => void;
  alCompletar: () => void;
}) {
  const [cxcActiva, setCxcActiva] = useState<CxcObjetivo>(cxc);
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [sucursalId, setSucursalId] = useState(
    sucursales[0] ? String(sucursales[0].id) : ""
  );
  const [generarSaldoFavor, setGenerarSaldoFavor] = useState(false);
  const [observacionGeneral, setObservacionGeneral] = useState("");
  const [filas, setFilas] = useState<FilaEquipoRecibido[]>([
    {
      marca: "",
      modelo: "",
      serial: "",
      trae_cargador: false,
      valor_acordado_usd: String(cxc.saldo_pendiente_usd),
      observaciones: "",
    },
  ]);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<{
    asiento_id: number;
    numero_compra: string;
    saldo_cxc_nuevo_usd: number;
    estado_cxc: string;
    excedente_cxp_usd: number;
    comprobante_pdf_url: string;
  } | null>(null);

  const totalAcordado = useMemo(
    () =>
      filas.reduce((acc, f) => acc + (Number(f.valor_acordado_usd) || 0), 0),
    [filas]
  );
  const excedeSaldo = totalAcordado > Number(cxcActiva.saldo_pendiente_usd) + 0.001;

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (filas.some((f) => !f.marca.trim() || !f.modelo.trim() || !f.serial.trim())) {
      setError("Completa Marca, Modelo y Serial en todos los equipos.");
      return;
    }
    if (totalAcordado <= 0) {
      setError("El valor acordado total debe ser mayor a $0.00.");
      return;
    }
    if (excedeSaldo && !generarSaldoFavor) {
      setError(
        "El total excede el saldo de la CxC. Marca 'Generar saldo a favor (CxP)' si deseas crear una CxP por la diferencia."
      );
      return;
    }
    setGuardando(true);
    try {
      const resp = await solicitarApi<{
        asiento_id: number;
        numero_compra: string;
        saldo_cxc_nuevo_usd: number;
        estado_cxc: string;
        excedente_cxp_usd: number;
        comprobante_pdf_url: string;
      }>(`/api/finanzas/cxc/${cxcActiva.id}/cobrar-con-mercancia`, {
        method: "POST",
        body: JSON.stringify({
          fecha,
          sucursal_id: sucursalId ? Number(sucursalId) : null,
          generar_saldo_a_favor: generarSaldoFavor,
          observacion_general: observacionGeneral.trim(),
          equipos: filas.map((f) => ({
            marca: f.marca.trim(),
            modelo: f.modelo.trim(),
            serial: f.serial.trim().toUpperCase(),
            trae_cargador: f.trae_cargador,
            valor_acordado_usd: Number(f.valor_acordado_usd),
            observaciones: f.observaciones.trim(),
          })),
        }),
      });
      setResultado(resp);
      alCompletar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el cobro con mercancía."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-3xl w-full max-h-[92vh] overflow-y-auto p-6 shadow-xl space-y-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-lg font-black text-[#191818] flex items-center gap-2">
              <PackageCheck className="w-5 h-5 text-[#E85A28]" />
              Cobrar CxC con Mercancía (No Líquido)
            </h3>
            <p className="text-xs text-slate-500">
              {cxcActiva.numero_venta} · <strong>{cxcActiva.cliente}</strong> · Saldo pendiente:{" "}
              <strong className="text-[#C9461A]">
                {formatearUsd(cxcActiva.saldo_pendiente_usd)}
              </strong>
            </p>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {todasCxc && todasCxc.length > 1 && !resultado && (
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Seleccionar Cuenta por Cobrar (CxC)
            </label>
            <select
              value={cxcActiva.id}
              onChange={(e) => {
                const found = todasCxc.find((x) => String(x.id) === e.target.value);
                if (found) {
                  setCxcActiva(found);
                  setFilas((prev) =>
                    prev.length === 1
                      ? [{ ...prev[0], valor_acordado_usd: String(found.saldo_pendiente_usd) }]
                      : prev
                  );
                }
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-semibold"
            >
              {todasCxc.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.numero_venta} · {x.cliente} · Saldo: {formatearUsd(x.saldo_pendiente_usd)}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {resultado ? (
          <div className="space-y-4">
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 space-y-1">
              <p className="font-black text-sm flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Cobro con mercancía registrado (Asiento #{resultado.asiento_id})
              </p>
              <p className="text-xs">
                Compra generada: <strong>{resultado.numero_compra}</strong> · Equipos
                ingresados en <strong>POR_PREPARAR</strong> · Nuevo saldo CxC:{" "}
                <strong>{formatearUsd(resultado.saldo_cxc_nuevo_usd)}</strong> (
                {resultado.estado_cxc})
                {resultado.excedente_cxp_usd > 0
                  ? ` · CxP a favor creada: ${formatearUsd(resultado.excedente_cxp_usd)}`
                  : ""}
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    resultado.comprobante_pdf_url,
                    `Comprobante_Compensacion_${resultado.asiento_id}.pdf`
                  )
                }
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
              >
                <FileDown className="w-4 h-4" />
                Descargar Comprobante PDF
              </button>
              <button
                type="button"
                onClick={alCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={enviar} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Fecha (Caracas)
                </label>
                <input
                  type="date"
                  value={fecha}
                  onChange={(e) => setFecha(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  required
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Sucursal destino de equipos
                </label>
                <select
                  value={sucursalId}
                  onChange={(e) => setSucursalId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                >
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <p className="text-xs font-black uppercase text-slate-600">
                  Equipos recibidos ({filas.length})
                </p>
                <button
                  type="button"
                  onClick={() =>
                    setFilas((prev) => [
                      ...prev,
                      {
                        marca: "",
                        modelo: "",
                        serial: "",
                        trae_cargador: false,
                        valor_acordado_usd: "",
                        observaciones: "",
                      },
                    ])
                  }
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-bold cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  Agregar equipo
                </button>
              </div>

              {filas.map((f, idx) => (
                <div
                  key={idx}
                  className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 space-y-2"
                >
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                    <input
                      type="text"
                      placeholder="Marca *"
                      value={f.marca}
                      onChange={(e) => {
                        const c = [...filas];
                        c[idx] = { ...c[idx], marca: e.target.value };
                        setFilas(c);
                      }}
                      className="sm:col-span-3 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                      required
                    />
                    <input
                      type="text"
                      placeholder="Modelo *"
                      value={f.modelo}
                      onChange={(e) => {
                        const c = [...filas];
                        c[idx] = { ...c[idx], modelo: e.target.value };
                        setFilas(c);
                      }}
                      className="sm:col-span-3 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                      required
                    />
                    <input
                      type="text"
                      placeholder="Serial *"
                      value={f.serial}
                      onChange={(e) => {
                        const c = [...filas];
                        c[idx] = {
                          ...c[idx],
                          serial: e.target.value.toUpperCase(),
                        };
                        setFilas(c);
                      }}
                      className="sm:col-span-3 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-mono bg-white"
                      required
                    />
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      placeholder="Valor USD *"
                      value={f.valor_acordado_usd}
                      onChange={(e) => {
                        const c = [...filas];
                        c[idx] = {
                          ...c[idx],
                          valor_acordado_usd: e.target.value,
                        };
                        setFilas(c);
                      }}
                      className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-bold bg-white"
                      required
                    />
                    <div className="sm:col-span-1 flex justify-end items-center">
                      {filas.length > 1 && (
                        <button
                          type="button"
                          onClick={() =>
                            setFilas((prev) => prev.filter((_, i) => i !== idx))
                          }
                          className="p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center">
                    <label className="sm:col-span-4 inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={f.trae_cargador}
                        onChange={(e) => {
                          const c = [...filas];
                          c[idx] = {
                            ...c[idx],
                            trae_cargador: e.target.checked,
                          };
                          setFilas(c);
                        }}
                      />
                      ¿Trae cargador?
                    </label>
                    <input
                      type="text"
                      placeholder="Observaciones del equipo (opcional)"
                      value={f.observaciones}
                      onChange={(e) => {
                        const c = [...filas];
                        c[idx] = { ...c[idx], observaciones: e.target.value };
                        setFilas(c);
                      }}
                      className="sm:col-span-8 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                    />
                  </div>
                </div>
              ))}
            </div>

            <div className="p-3 rounded-xl bg-amber-50/70 border border-amber-200 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span>
                Total Mercancía: <strong>{formatearUsd(totalAcordado)}</strong> ·
                Saldo CxC: <strong>{formatearUsd(cxcActiva.saldo_pendiente_usd)}</strong>
              </span>
              <span className="text-slate-600">
                Asiento: Debe <code>1.1.04</code> / Haber <code>1.1.02</code> (sin tocar{" "}
                <code>1.1.01</code>)
              </span>
            </div>

            {excedeSaldo && (
              <label className="flex items-start gap-2 p-3 rounded-xl bg-orange-50 border border-orange-200 text-xs text-orange-900 cursor-pointer">
                <input
                  type="checkbox"
                  checked={generarSaldoFavor}
                  onChange={(e) => setGenerarSaldoFavor(e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  <strong>Generar saldo a favor (CxP):</strong> crear automáticamente
                  una Cuenta por Pagar por el excedente de{" "}
                  <strong>
                    {formatearUsd(totalAcordado - Number(cxcActiva.saldo_pendiente_usd))}
                  </strong>
                  .
                </span>
              </label>
            )}

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Observación general (opcional)
              </label>
              <input
                type="text"
                value={observacionGeneral}
                onChange={(e) => setObservacionGeneral(e.target.value)}
                placeholder="Ej: Acuerdo de compensación con tienda/cliente"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={alCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
              >
                {guardando ? "Procesando..." : "Confirmar Cobro con Mercancía"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// 2. MODAL CRUZAR CXC CONTRA CXP
// ============================================================================

export function ModalCruzarCxcCxp({
  cxc,
  todasCxc,
  alCerrar,
  alCompletar,
}: {
  cxc: CxcObjetivo;
  todasCxc?: CxcObjetivo[];
  alCerrar: () => void;
  alCompletar: () => void;
}) {
  const [cxcActiva, setCxcActiva] = useState<CxcObjetivo>(cxc);
  const [cxps, setCxps] = useState<CxpPendienteItem[]>([]);
  const [cargando, setCargando] = useState(true);
  const [cxpId, setCxpId] = useState("");
  const [monto, setMonto] = useState("");
  const [motivo, setMotivo] = useState("");
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<{
    asiento_id: number;
    monto_cruzado_usd: number;
    saldo_cxc_nuevo_usd: number;
    saldo_cxp_nuevo_usd: number;
    comprobante_pdf_url: string;
  } | null>(null);

  useEffect(() => {
    let activo = true;
    solicitarApi<CxpPendienteItem[]>("/api/finanzas/cxp-pendientes")
      .then((lista) => {
        if (!activo) return;
        setCxps(lista);
        if (lista[0]) {
          setCxpId(String(lista[0].id));
          const maxInit = Math.min(
            Number(cxc.saldo_pendiente_usd),
            Number(lista[0].saldo_pendiente_usd)
          );
          setMonto(maxInit.toFixed(2));
        }
      })
      .catch((err) => {
        if (activo) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudieron cargar las CxP pendientes."
          );
        }
      })
      .finally(() => {
        if (activo) setCargando(false);
      });
    return () => {
      activo = false;
    };
  }, [cxc.saldo_pendiente_usd]);

  const cxpSeleccionada = cxps.find((x) => String(x.id) === cxpId) || null;
  const maxCruzar = cxpSeleccionada
    ? Math.min(
        Number(cxcActiva.saldo_pendiente_usd),
        Number(cxpSeleccionada.saldo_pendiente_usd)
      )
    : 0;

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!cxpSeleccionada) {
      setError("Selecciona una Cuenta por Pagar.");
      return;
    }
    const m = Number(monto);
    if (!m || m <= 0 || m > maxCruzar + 0.001) {
      setError(`El monto debe ser mayor a $0.00 y máximo ${formatearUsd(maxCruzar)}.`);
      return;
    }
    if (motivo.trim().length < 3) {
      setError("Indica el motivo del cruce contable.");
      return;
    }
    setGuardando(true);
    try {
      const resp = await solicitarApi<{
        asiento_id: number;
        monto_cruzado_usd: number;
        saldo_cxc_nuevo_usd: number;
        saldo_cxp_nuevo_usd: number;
        comprobante_pdf_url: string;
      }>("/api/finanzas/cruzar-cxc-cxp", {
        method: "POST",
        body: JSON.stringify({
          cxc_id: cxcActiva.id,
          cxp_id: cxpSeleccionada.id,
          monto_usd: m,
          motivo: motivo.trim(),
          fecha,
        }),
      });
      setResultado(resp);
      alCompletar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo ejecutar el cruce CxC vs. CxP."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full max-h-[90vh] overflow-y-auto p-6 shadow-xl space-y-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-lg font-black text-[#191818] flex items-center gap-2">
              <ArrowLeftRight className="w-5 h-5 text-indigo-600" />
              Cruzar CxC contra CxP
            </h3>
            <p className="text-xs text-slate-500">
              {cxcActiva.numero_venta} · <strong>{cxcActiva.cliente}</strong> · Saldo CxC:{" "}
              <strong className="text-[#C9461A]">
                {formatearUsd(cxcActiva.saldo_pendiente_usd)}
              </strong>
            </p>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {todasCxc && todasCxc.length > 1 && !resultado && (
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Cuenta por Cobrar (CxC) a cruzar
            </label>
            <select
              value={cxcActiva.id}
              onChange={(e) => {
                const found = todasCxc.find((x) => String(x.id) === e.target.value);
                if (found) {
                  setCxcActiva(found);
                  if (cxpSeleccionada) {
                    setMonto(
                      Math.min(
                        Number(found.saldo_pendiente_usd),
                        Number(cxpSeleccionada.saldo_pendiente_usd)
                      ).toFixed(2)
                    );
                  }
                }
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-semibold"
            >
              {todasCxc.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.numero_venta} · {x.cliente} · Saldo: {formatearUsd(x.saldo_pendiente_usd)}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {resultado ? (
          <div className="space-y-4">
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 space-y-1">
              <p className="font-black text-sm flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Cruce aplicado (Asiento #{resultado.asiento_id})
              </p>
              <p className="text-xs">
                Monto cruzado: <strong>{formatearUsd(resultado.monto_cruzado_usd)}</strong>{" "}
                · Nuevo saldo CxC:{" "}
                <strong>{formatearUsd(resultado.saldo_cxc_nuevo_usd)}</strong> · Nuevo
                saldo CxP:{" "}
                <strong>{formatearUsd(resultado.saldo_cxp_nuevo_usd)}</strong>
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    resultado.comprobante_pdf_url,
                    `Comprobante_Cruce_${resultado.asiento_id}.pdf`
                  )
                }
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
              >
                <FileDown className="w-4 h-4" />
                Descargar Comprobante PDF
              </button>
              <button
                type="button"
                onClick={alCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : cargando ? (
          <p className="text-xs text-slate-500 py-6 text-center">
            Cargando Cuentas por Pagar pendientes...
          </p>
        ) : cxps.length === 0 ? (
          <p className="text-xs text-slate-500 py-6 text-center">
            No existen Cuentas por Pagar (Compras) con saldo pendiente para cruzar.
          </p>
        ) : (
          <form onSubmit={enviar} className="space-y-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Cuenta por Pagar (CxP) a cruzar
              </label>
              <select
                value={cxpId}
                onChange={(e) => {
                  setCxpId(e.target.value);
                  const sel = cxps.find((x) => String(x.id) === e.target.value);
                  if (sel) {
                    setMonto(
                      Math.min(
                        Number(cxc.saldo_pendiente_usd),
                        Number(sel.saldo_pendiente_usd)
                      ).toFixed(2)
                    );
                  }
                }}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                required
              >
                {cxps.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.numero_compra} · {x.proveedor} · Saldo:{" "}
                    {formatearUsd(x.saldo_pendiente_usd)}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Monto a cruzar USD (máx. {formatearUsd(maxCruzar)})
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  max={maxCruzar}
                  value={monto}
                  onChange={(e) => setMonto(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold"
                  required
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Fecha (Caracas)
                </label>
                <input
                  type="date"
                  value={fecha}
                  onChange={(e) => setFecha(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  required
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Motivo del cruce *
              </label>
              <input
                type="text"
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej: Compensación de saldos entre tiendas / proveedor"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                required
              />
            </div>

            <div className="p-2.5 rounded-xl bg-indigo-50/70 border border-indigo-200 text-[11px] text-indigo-900">
              Asiento no líquido: <strong>Debe 2.1.01 (CxP)</strong> /{" "}
              <strong>Haber 1.1.02 (CxC)</strong> · Sin tocar <code>1.1.01</code>.
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={alCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-bold cursor-pointer"
              >
                {guardando ? "Cruzando..." : "Confirmar Cruce"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// 3. MODAL ABONAR CXP ENTREGANDO MERCANCÍA
// ============================================================================

export function ModalAbonarCxpMercancia({
  cxp,
  todasCxp,
  alCerrar,
  alCompletar,
}: {
  cxp: CxpObjetivo;
  todasCxp?: CxpObjetivo[];
  alCerrar: () => void;
  alCompletar: () => void;
}) {
  const [cxpActiva, setCxpActiva] = useState<CxpObjetivo>(cxp);
  const [disponibles, setDisponibles] = useState<EquipoDisponibleItem[]>([]);
  const [cargando, setCargando] = useState(true);
  const [busqueda, setBusqueda] = useState("");
  const [modoGlobal, setModoGlobal] = useState<"AL_COSTO" | "PRECIO_ACORDADO">(
    "AL_COSTO"
  );
  const [seleccionados, setSeleccionados] = useState<EquipoSeleccionadoCxp[]>(
    []
  );
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [observacion, setObservacion] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<{
    asiento_id: number;
    monto_aplicado_cxp_usd: number;
    diferencia_compensacion_usd: number;
    saldo_cxp_nuevo_usd: number;
    estado_cxp: string;
    comprobante_pdf_url: string;
  } | null>(null);

  useEffect(() => {
    let activo = true;
    solicitarApi<EquipoDisponibleItem[]>(
      "/api/finanzas/equipos-disponibles-compensacion"
    )
      .then((lista) => {
        if (activo) setDisponibles(lista);
      })
      .catch((err) => {
        if (activo) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudieron cargar los equipos disponibles."
          );
        }
      })
      .finally(() => {
        if (activo) setCargando(false);
      });
    return () => {
      activo = false;
    };
  }, []);

  const filtrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    const selIds = new Set(seleccionados.map((s) => s.equipo.id));
    return disponibles
      .filter((e) => !selIds.has(e.id))
      .filter(
        (e) =>
          !q ||
          e.serial.toLowerCase().includes(q) ||
          e.modelo.toLowerCase().includes(q) ||
          e.marca.toLowerCase().includes(q)
      )
      .slice(0, 30);
  }, [disponibles, busqueda, seleccionados]);

  const agregarEquipo = (eq: EquipoDisponibleItem) => {
    setSeleccionados((prev) => [
      ...prev,
      {
        equipo: eq,
        modo: modoGlobal,
        valor_acordado_usd: String(eq.costo_sugerido_usd || ""),
      },
    ]);
  };

  const cambiarModoGlobal = (m: "AL_COSTO" | "PRECIO_ACORDADO") => {
    setModoGlobal(m);
    setSeleccionados((prev) =>
      prev.map((s) => ({
        ...s,
        modo: m,
        valor_acordado_usd:
          m === "AL_COSTO"
            ? String(s.equipo.costo_sugerido_usd)
            : s.valor_acordado_usd || String(s.equipo.costo_sugerido_usd),
      }))
    );
  };

  const totalAcordado = useMemo(
    () =>
      seleccionados.reduce(
        (acc, s) =>
          acc +
          (s.modo === "AL_COSTO"
            ? Number(s.equipo.costo_sugerido_usd)
            : Number(s.valor_acordado_usd) || 0),
        0
      ),
    [seleccionados]
  );
  const totalCosto = useMemo(
    () =>
      seleccionados.reduce(
        (acc, s) => acc + Number(s.equipo.costo_sugerido_usd),
        0
      ),
    [seleccionados]
  );

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (seleccionados.length === 0) {
      setError("Selecciona al menos un equipo disponible para entregar.");
      return;
    }
    if (totalAcordado <= 0) {
      setError("El monto total acordado debe ser mayor a $0.00.");
      return;
    }
    if (totalAcordado > Number(cxpActiva.saldo_pendiente_usd) + 0.001) {
      setError(
        `El total (${formatearUsd(totalAcordado)}) excede el saldo pendiente de la CxP (${formatearUsd(cxpActiva.saldo_pendiente_usd)}).`
      );
      return;
    }
    setGuardando(true);
    try {
      const resp = await solicitarApi<{
        asiento_id: number;
        monto_aplicado_cxp_usd: number;
        diferencia_compensacion_usd: number;
        saldo_cxp_nuevo_usd: number;
        estado_cxp: string;
        comprobante_pdf_url: string;
      }>(`/api/finanzas/cxp/${cxpActiva.id}/abonar-con-mercancia`, {
        method: "POST",
        body: JSON.stringify({
          fecha,
          observacion: observacion.trim(),
          equipos: seleccionados.map((s) => ({
            equipo_id: s.equipo.id,
            modo: s.modo,
            valor_acordado_usd:
              s.modo === "PRECIO_ACORDADO"
                ? Number(s.valor_acordado_usd)
                : null,
          })),
        }),
      });
      setResultado(resp);
      alCompletar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el abono con mercancía."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-3xl w-full max-h-[92vh] overflow-y-auto p-6 shadow-xl space-y-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-lg font-black text-[#191818] flex items-center gap-2">
              <Laptop className="w-5 h-5 text-[#E85A28]" />
              Abonar CxP con Mercancía (No Líquido)
            </h3>
            <p className="text-xs text-slate-500">
              {cxpActiva.numero_compra} · <strong>{cxpActiva.proveedor}</strong> · Saldo por
              pagar:{" "}
              <strong className="text-amber-700">
                {formatearUsd(cxpActiva.saldo_pendiente_usd)}
              </strong>
            </p>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {todasCxp && todasCxp.length > 1 && !resultado && (
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Seleccionar Cuenta por Pagar (CxP)
            </label>
            <select
              value={cxpActiva.id}
              onChange={(e) => {
                const found = todasCxp.find((x) => String(x.id) === e.target.value);
                if (found) setCxpActiva(found);
              }}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-semibold"
            >
              {todasCxp.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.numero_compra} · {x.proveedor} · Por pagar: {formatearUsd(x.saldo_pendiente_usd)}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {resultado ? (
          <div className="space-y-4">
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 space-y-1">
              <p className="font-black text-sm flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Abono con mercancía registrado (Asiento #{resultado.asiento_id})
              </p>
              <p className="text-xs">
                Aplicado a CxP:{" "}
                <strong>{formatearUsd(resultado.monto_aplicado_cxp_usd)}</strong> ·
                Nuevo saldo CxP:{" "}
                <strong>{formatearUsd(resultado.saldo_cxp_nuevo_usd)}</strong> (
                {resultado.estado_cxp}) · Resultado compensación:{" "}
                <strong>{formatearUsd(resultado.diferencia_compensacion_usd)}</strong>
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    resultado.comprobante_pdf_url,
                    `Comprobante_Compensacion_${resultado.asiento_id}.pdf`
                  )
                }
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
              >
                <FileDown className="w-4 h-4" />
                Descargar Comprobante PDF
              </button>
              <button
                type="button"
                onClick={alCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={enviar} className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold">
                <button
                  type="button"
                  onClick={() => cambiarModoGlobal("AL_COSTO")}
                  className={`px-3 py-1.5 rounded-lg cursor-pointer ${
                    modoGlobal === "AL_COSTO"
                      ? "bg-[#E85A28] text-white"
                      : "text-slate-600"
                  }`}
                >
                  Al Costo
                </button>
                <button
                  type="button"
                  onClick={() => cambiarModoGlobal("PRECIO_ACORDADO")}
                  className={`px-3 py-1.5 rounded-lg cursor-pointer ${
                    modoGlobal === "PRECIO_ACORDADO"
                      ? "bg-[#E85A28] text-white"
                      : "text-slate-600"
                  }`}
                >
                  Precio Acordado
                </button>
              </div>
              <input
                type="date"
                value={fecha}
                onChange={(e) => setFecha(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
                required
              />
            </div>

            {/* Buscador de seriales disponibles */}
            <div className="space-y-2">
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="Buscar serial, marca o modelo disponible (LISTO / POR_PREPARAR)..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
              </div>
              <div className="max-h-40 overflow-y-auto border border-slate-200 rounded-xl divide-y divide-slate-100">
                {cargando ? (
                  <p className="p-3 text-xs text-slate-500 text-center">
                    Cargando inventario disponible...
                  </p>
                ) : filtrados.length === 0 ? (
                  <p className="p-3 text-xs text-slate-500 text-center">
                    No hay equipos disponibles con ese filtro.
                  </p>
                ) : (
                  filtrados.map((eq) => (
                    <div
                      key={eq.id}
                      className="px-3 py-2 flex items-center justify-between gap-2 text-xs hover:bg-slate-50"
                    >
                      <div className="min-w-0">
                        <span className="font-mono font-bold text-slate-900">
                          {eq.serial}
                        </span>{" "}
                        · {eq.marca} {eq.modelo}{" "}
                        <span className="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-bold">
                          {eq.estado}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-slate-600">
                          Costo: <strong>{formatearUsd(eq.costo_sugerido_usd)}</strong>
                        </span>
                        <button
                          type="button"
                          onClick={() => agregarEquipo(eq)}
                          className="px-2.5 py-1 rounded-lg bg-slate-900 hover:bg-[#E85A28] text-white text-[11px] font-bold cursor-pointer"
                        >
                          + Agregar
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Equipos seleccionados */}
            {seleccionados.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-black uppercase text-slate-600">
                  Equipos a entregar ({seleccionados.length})
                </p>
                {seleccionados.map((s, idx) => (
                  <div
                    key={s.equipo.id}
                    className="p-2.5 rounded-xl border border-orange-200 bg-orange-50/40 flex flex-wrap items-center justify-between gap-2 text-xs"
                  >
                    <div>
                      <span className="font-mono font-bold">
                        {s.equipo.serial}
                      </span>{" "}
                      · {s.equipo.marca} {s.equipo.modelo}{" "}
                      <span className="text-slate-500">
                        (Costo real: {formatearUsd(s.equipo.costo_sugerido_usd)})
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {s.modo === "PRECIO_ACORDADO" ? (
                        <input
                          type="number"
                          step="0.01"
                          min="0.01"
                          value={s.valor_acordado_usd}
                          onChange={(e) => {
                            const c = [...seleccionados];
                            c[idx] = {
                              ...c[idx],
                              valor_acordado_usd: e.target.value,
                            };
                            setSeleccionados(c);
                          }}
                          className="w-24 px-2 py-1 rounded-lg border border-slate-300 text-xs font-bold bg-white text-right"
                          required
                        />
                      ) : (
                        <span className="font-black text-[#C9461A]">
                          {formatearUsd(s.equipo.costo_sugerido_usd)}
                        </span>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          setSeleccionados((prev) =>
                            prev.filter((_, i) => i !== idx)
                          )
                        }
                        className="p-1 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="p-3 rounded-xl bg-amber-50/70 border border-amber-200 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span>
                Valor acordado: <strong>{formatearUsd(totalAcordado)}</strong> ·
                Costo inventario: <strong>{formatearUsd(totalCosto)}</strong> · Dif.:{" "}
                <strong>{formatearUsd(totalAcordado - totalCosto)}</strong>
              </span>
              <span className="text-slate-600">
                Sin tocar <code>1.1.01</code>
              </span>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Observación (opcional)
              </label>
              <input
                type="text"
                value={observacion}
                onChange={(e) => setObservacion(e.target.value)}
                placeholder="Ej: Entrega de equipos al proveedor como abono parcial"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={alCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando || seleccionados.length === 0}
                className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
              >
                {guardando ? "Procesando..." : "Confirmar Abono con Mercancía"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
