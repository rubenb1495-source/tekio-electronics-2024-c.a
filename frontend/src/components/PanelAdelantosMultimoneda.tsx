"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, Plus, Wallet } from "lucide-react";
import BotonReciboEgresoPdf from "@/components/BotonReciboEgresoPdf";
import VisorComprobanteEgreso, {
  subirArchivoComprobanteEgreso,
} from "@/components/VisorComprobanteEgreso";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { TasaHoy } from "@/tipos/dominio";
import type { InstrumentoFinanciero } from "@/tipos/finanzas";

interface AdelantoItem {
  id: number;
  fecha: string;
  empleado: string;
  sucursal: string;
  moneda_entrega: string;
  monto_bs: number | null;
  tipo_tasa: string;
  tasa_aplicada: number | null;
  monto_usd: number;
  saldo_pendiente_usd: number;
  estado: string;
  observaciones: string;
  tiene_comprobante: boolean;
  comprobante_mime?: string | null;
}

interface EmpleadoOpcion {
  usuario_id: number;
  nombre: string;
}

export default function PanelAdelantosMultimoneda({
  empleados,
}: {
  empleados: EmpleadoOpcion[];
}) {
  const [adelantos, setAdelantos] = useState<AdelantoItem[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [tasaHoy, setTasaHoy] = useState<TasaHoy | null>(null);
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [empleadoUsuarioId, setEmpleadoUsuarioId] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [moneda, setMoneda] = useState<"USD" | "USDT" | "BS">("BS");
  const [montoOrigen, setMontoOrigen] = useState("");
  const [tipoTasa, setTipoTasa] = useState<"USDT" | "BCV_USD" | "BCV_EUR" | "MANUAL">("USDT");
  const [tasaManual, setTasaManual] = useState("");
  const [referencia, setReferencia] = useState("");
  const [obs, setObs] = useState("");
  const [foto, setFoto] = useState<File | null>(null);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    try {
      const [ads, insts, t] = await Promise.all([
        solicitarApi<AdelantoItem[]>("/api/finanzas/nomina/adelantos").catch(() => []),
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true").catch(() => []),
        solicitarApi<TasaHoy>("/api/tasas/hoy").catch(() => null),
      ]);
      setAdelantos(ads);
      setInstrumentos(insts);
      setTasaHoy(t);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const tasaEfectiva = useMemo(() => {
    const man = Number(tasaManual);
    if (man > 0) return man;
    if (tipoTasa === "BCV_USD") return Number(tasaHoy?.tasa_bcv_usd || tasaHoy?.tasa_bcv || 0);
    if (tipoTasa === "BCV_EUR") return Number(tasaHoy?.tasa_bcv_eur || 0);
    return Number(tasaHoy?.tasa_usdt || 0);
  }, [tasaManual, tipoTasa, tasaHoy]);

  const montoUsdCongelado = useMemo(() => {
    const m = Number(montoOrigen || 0);
    if (m <= 0) return 0;
    if (moneda !== "BS") return m;
    return tasaEfectiva > 0 ? m / tasaEfectiva : 0;
  }, [montoOrigen, moneda, tasaEfectiva]);

  const registrarAdelanto = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ id: number; monto_usd: number; empleado: string }>(
        "/api/finanzas/nomina/adelantos",
        {
          method: "POST",
          body: JSON.stringify({
            fecha,
            empleado_usuario_id: Number(empleadoUsuarioId),
            instrumento_id: Number(instrumentoId),
            moneda_entrega: moneda,
            monto_origen: Number(montoOrigen),
            tipo_tasa: moneda === "BS" ? tipoTasa : null,
            tasa_aplicada: moneda === "BS" && tasaEfectiva > 0 ? tasaEfectiva : null,
            referencia_pago: referencia.trim(),
            observaciones: obs.trim(),
          }),
        }
      );
      if (foto && res.id) {
        try {
          await subirArchivoComprobanteEgreso("ADELANTO", res.id, foto);
        } catch {
          // ignore
        }
      }
      setExito(
        `Adelanto #${res.id} registrado para ${res.empleado} por ${formatearUsd(res.monto_usd)} congelados para nómina.`
      );
      setMontoOrigen("");
      setTasaManual("");
      setReferencia("");
      setObs("");
      setFoto(null);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el adelanto.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-black text-[#191818] flex items-center gap-1.5">
          <Wallet className="w-4 h-4 text-[#E85A28]" />
          Adelantos de Personal en Bolívares / USD (tasa USDT por defecto + foto comprobante)
        </h3>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      <form onSubmit={registrarAdelanto} className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
        <input type="date" required value={fecha} onChange={(e) => setFecha(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-200 bg-white" />
        <select required value={empleadoUsuarioId} onChange={(e) => setEmpleadoUsuarioId(e.target.value)} className="px-3 py-2 rounded-xl border border-slate-200 bg-white font-bold">
          <option value="">Seleccionar colaborador...</option>
          {empleados.map((e) => (
            <option key={e.usuario_id} value={String(e.usuario_id)}>
              {e.nombre}
            </option>
          ))}
        </select>
        <select
          required
          value={instrumentoId}
          onChange={(e) => {
            setInstrumentoId(e.target.value);
            const f = instrumentos.find((i) => String(i.id) === e.target.value);
            if (f) setMoneda(f.moneda === "BS" ? "BS" : f.moneda === "USDT" ? "USDT" : "USD");
          }}
          className="px-3 py-2 rounded-xl border border-slate-200 bg-white"
        >
          <option value="">Cuenta / Banco salida...</option>
          {instrumentos.map((i) => (
            <option key={i.id} value={String(i.id)}>
              {i.nombre} ({i.moneda})
            </option>
          ))}
        </select>
        <input
          type="number"
          step="0.01"
          min="0.01"
          required
          value={montoOrigen}
          onChange={(e) => setMontoOrigen(e.target.value)}
          placeholder={`Monto entregado (${moneda})`}
          className="px-3 py-2 rounded-xl border border-slate-200 bg-white tabular-nums font-bold"
        />

        {moneda === "BS" && (
          <div className="md:col-span-4 p-3 rounded-xl bg-orange-50/70 border border-orange-200 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-black text-slate-700">Tasa Adelanto:</span>
              {(
                [
                  { id: "USDT", label: `USDT (${tasaHoy?.tasa_usdt ?? "—"}) ★` },
                  { id: "BCV_USD", label: `BCV USD (${tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? "—"})` },
                  { id: "BCV_EUR", label: `BCV EUR (${tasaHoy?.tasa_bcv_eur ?? "—"})` },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => {
                    setTipoTasa(opt.id);
                    setTasaManual("");
                  }}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                    tipoTasa === opt.id && !tasaManual
                      ? "bg-[#E85A28] text-white"
                      : "bg-white border border-orange-200 text-slate-700"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
              <input
                type="number"
                step="0.0001"
                value={tasaManual}
                onChange={(e) => {
                  setTasaManual(e.target.value);
                  if (e.target.value) setTipoTasa("MANUAL");
                }}
                placeholder="Tasa manual..."
                className="w-28 px-2 py-1 rounded-lg border border-orange-300 bg-white text-[11px] tabular-nums"
              />
            </div>
            <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-900 font-black tabular-nums">
              Descuento congelado en nómina: {formatearUsd(montoUsdCongelado)} USD
            </span>
          </div>
        )}

        <input type="text" value={referencia} onChange={(e) => setReferencia(e.target.value)} placeholder="Ref. Pago Móvil / Transferencia" className="px-3 py-2 rounded-xl border border-slate-200 bg-white" />
        <input type="text" value={obs} onChange={(e) => setObs(e.target.value)} placeholder="Observación (ej. Adelanto 2da Qna)" className="px-3 py-2 rounded-xl border border-slate-200 bg-white md:col-span-2" />
        <label className="inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl border border-slate-300 bg-slate-50 hover:bg-slate-100 font-bold text-slate-700 cursor-pointer">
          <span>📎 {foto ? foto.name.slice(0, 18) : "Foto comprobante"}</span>
          <input type="file" accept="image/jpeg,image/png,image/webp,application/pdf" className="hidden" onChange={(e) => setFoto(e.target.files?.[0] || null)} />
        </label>

        <div className="md:col-span-4 flex justify-end">
          <button
            type="submit"
            disabled={guardando}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            <Plus className="w-4 h-4" />
            {guardando ? "Registrando..." : "Registrar Adelanto"}
          </button>
        </div>
      </form>

      {adelantos.length > 0 && (
        <div className="overflow-x-auto border-t border-slate-100 pt-3">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
              <tr>
                <th className="px-3 py-2">Fecha / Empleado</th>
                <th className="px-3 py-2">Entrega / Tasa</th>
                <th className="px-3 py-2 text-right">Congelado USD</th>
                <th className="px-3 py-2 text-right">Saldo Pend.</th>
                <th className="px-3 py-2 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {adelantos.slice(0, 15).map((a) => (
                <tr key={a.id}>
                  <td className="px-3 py-2">
                    <p className="font-bold text-slate-900">{a.empleado}</p>
                    <p className="text-[11px] text-slate-500">{a.fecha || "—"} · #{a.id}</p>
                  </td>
                  <td className="px-3 py-2 text-slate-700">
                    {a.moneda_entrega === "BS" && a.monto_bs ? (
                      <span>
                        {formatearBs(a.monto_bs)} @ {a.tipo_tasa} ({a.tasa_aplicada})
                      </span>
                    ) : (
                      <span>{formatearUsd(a.monto_usd)} {a.moneda_entrega}</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right font-bold">{formatearUsd(a.monto_usd)}</td>
                  <td className="px-3 py-2 text-right font-black text-[#C9461A]">
                    {formatearUsd(a.saldo_pendiente_usd)}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      <VisorComprobanteEgreso
                        tipo="ADELANTO"
                        id={a.id}
                        tieneComprobante={a.tiene_comprobante}
                        comprobanteMime={a.comprobante_mime}
                        alCambiar={() => void cargar()}
                        onError={setError}
                      />
                      <BotonReciboEgresoPdf
                        tipo="ADELANTO"
                        id={a.id}
                        nombreArchivo={`Recibo_Adelanto_${a.id}.pdf`}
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
  );
}
