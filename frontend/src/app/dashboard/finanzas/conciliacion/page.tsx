"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  FileDown,
  FileSpreadsheet,
  Plus,
  X,
} from "lucide-react";
import PanelImportacionAdmin from "@/components/PanelImportacionAdmin";
import { usePermisos } from "@/lib/permisos";
import { ErrorApi, descargarPdfApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { InstrumentoFinanciero } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";

const CATEGORIAS_CONCILIACION = [
  "COMISIONES_BANCARIAS",
  "SERVICIOS",
  "ALQUILER_TIENDA",
  "ALQUILER_ALMACEN",
  "CONDOMINIO",
  "NOMINA",
  "PUBLICIDAD",
  "MANTENIMIENTO",
  "IMPUESTOS",
  "LOGISTICA_ENVIOS",
  "OTROS",
];

type TipoRegistroConciliacion =
  | "COMISION_BANCARIA"
  | "GASTO_OPERATIVO"
  | "INGRESO_TESORERIA"
  | "EGRESO_TESORERIA";
interface PartidaConciliacion {
  id: number;
  lote_codigo: string;
  instrumento: string;
  fecha_movimiento: string;
  referencia: string;
  descripcion: string;
  monto_banco: number;
  tipo_movimiento: string;
  estado: "CONCILIADO" | "PENDIENTE_SISTEMA" | "EN_TRANSITO";
  pago_id: number | null;
}

interface PagoTransito {
  pago_id: number;
  fecha: string;
  referencia: string;
  tipo_movimiento: string;
  monto_moneda_origen: number;
  moneda: string;
  nota: string;
}

export default function PaginaConciliacionAvanzada() {
  const { esAdmin } = usePermisos();
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [instrumentoId, setInstrumentoId] = useState("");
  const [partidas, setPartidas] = useState<PartidaConciliacion[]>([]);
  const [enTransito, setEnTransito] = useState<PagoTransito[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal + Registrar y Conciliar
  const [partidaRegistrar, setPartidaRegistrar] = useState<PartidaConciliacion | null>(null);
  const [tipoRegistro, setTipoRegistro] = useState<TipoRegistroConciliacion>("COMISION_BANCARIA");
  const [categoriaReg, setCategoriaReg] = useState("COMISIONES_BANCARIAS");
  const [proveedorReg, setProveedorReg] = useState("");
  const [descripcionReg, setDescripcionReg] = useState("");
  const [registrando, setRegistrando] = useState(false);

  useEffect(() => {
    solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true")
      .then((res) => {
        setInstrumentos(res);
        if (res.length > 0) setInstrumentoId(String(res[0].id));
      })
      .catch(() => {});
  }, []);

  const cargar = useCallback(async () => {
    setError(null);
    try {
      const qs = instrumentoId ? `?instrumento_id=${instrumentoId}` : "";
      const res = await solicitarApi<{ partidas: PartidaConciliacion[]; en_transito: PagoTransito[] }>(
        `/api/finanzas/conciliacion/partidas${qs}`
      );
      setPartidas(res.partidas);
      setEnTransito(res.en_transito);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando conciliación.");
    }
  }, [instrumentoId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const marcarConciliado = async (id: number) => {
    setExito(null);
    await solicitarApi(`/api/finanzas/conciliacion/partidas/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ estado: "CONCILIADO" }),
    });
    setExito("Partida conciliada manualmente.");
    await cargar();
  };

  const abrirModalRegistrar = (p: PartidaConciliacion) => {
    setError(null);
    setExito(null);
    setPartidaRegistrar(p);
    const esDebito = p.tipo_movimiento === "DEBITO" || p.monto_banco < 0;
    setTipoRegistro(esDebito ? "COMISION_BANCARIA" : "INGRESO_TESORERIA");
    setCategoriaReg(esDebito ? "COMISIONES_BANCARIAS" : "OTROS");
    setProveedorReg(p.instrumento || "");
    setDescripcionReg(p.descripcion || "");
  };

  const enviarRegistrarYConciliar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!partidaRegistrar) return;
    setError(null);
    setExito(null);
    setRegistrando(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/finanzas/conciliacion/extractos/${partidaRegistrar.id}/registrar-y-conciliar`,
        {
          method: "POST",
          body: JSON.stringify({
            tipo_registro: tipoRegistro,
            categoria:
              tipoRegistro === "COMISION_BANCARIA"
                ? "COMISIONES_BANCARIAS"
                : categoriaReg,
            proveedor: proveedorReg.trim(),
            descripcion: descripcionReg.trim(),
          }),
        }
      );
      setPartidaRegistrar(null);
      setExito(
        res.mensaje || "Movimiento registrado y conciliado automáticamente."
      );
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar y conciliar el movimiento."
      );
    } finally {
      setRegistrando(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900 flex items-center gap-2">
            <FileSpreadsheet className="w-6 h-6 text-[#E85A28]" />
            Conciliación Bancaria Avanzada
          </h2>
          <p className="text-sm text-slate-500">
            Importa extractos bancarios (.xlsx/.csv), cruza automáticamente contra pagos y tesorería, y exporta PDF.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={instrumentoId}
            onChange={(e) => setInstrumentoId(e.target.value)}
            className="px-3 py-2.5 rounded-xl border border-slate-200 bg-white text-sm text-slate-700 font-semibold"
          >
            <option value="">Todas las cuentas</option>
            {instrumentos.map((i) => (
              <option key={i.id} value={String(i.id)}>
                {i.nombre} ({i.moneda})
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() =>
              void descargarPdfApi(
                `/api/finanzas/conciliacion/pdf${instrumentoId ? `?instrumento_id=${instrumentoId}` : ""}`,
                "Reporte_Conciliacion_Bancaria.pdf"
              )
            }
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer"
          >
            <FileDown className="w-4 h-4" /> Reporte PDF
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" /> <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <CheckCircle2 className="w-4 h-4 shrink-0" /> <span>{exito}</span>
        </div>
      )}

      <PanelImportacionAdmin
        flujoInicial="extractos_bancarios"
        instrumentoId={instrumentoId}
        alCompletar={() => void cargar()}
      />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Partidas del Extracto Bancario */}
        <div className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3">
          <h3 className="text-sm font-black text-[#191818]">
            Partidas de Extracto Bancario ({partidas.length})
          </h3>
          <div className="overflow-x-auto max-h-96 overflow-y-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                <tr>
                  <th className="px-3 py-2">Fecha / Ref.</th>
                  <th className="px-3 py-2 text-right">Monto</th>
                  <th className="px-3 py-2">Estado</th>
                  <th className="px-3 py-2 text-right">Acción</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {partidas.map((p) => (
                  <tr key={p.id}>
                    <td className="px-3 py-2">
                      <p className="font-mono font-bold">{p.referencia || "—"}</p>
                      <p className="text-[11px] text-neutral-500">{p.fecha_movimiento} · {p.descripcion}</p>
                    </td>
                    <td className="px-3 py-2 text-right font-bold">
                      {p.tipo_movimiento === "DEBITO" ? "-" : "+"}{p.monto_banco.toFixed(2)}
                    </td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${p.estado === "CONCILIADO" ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>
                        {p.estado}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        {p.estado !== "CONCILIADO" && (
                          <>
                            {esAdmin && (
                              <button
                                type="button"
                                onClick={() => abrirModalRegistrar(p)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
                              >
                                <Plus className="w-3.5 h-3.5" />
                                Registrar y Conciliar
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => void marcarConciliado(p.id)}
                              className="px-2.5 py-1.5 rounded-lg bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
                            >
                              Conciliar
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
        </div>

        {/* Partidas EN_TRANSITO en Sistema */}
        <div className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3">
          <h3 className="text-sm font-black text-[#191818]">
            En Tránsito en Sistema sin Cruzar ({enTransito.length})
          </h3>
          <div className="overflow-x-auto max-h-96 overflow-y-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                <tr>
                  <th className="px-3 py-2">Fecha / Ref.</th>
                  <th className="px-3 py-2">Tipo</th>
                  <th className="px-3 py-2 text-right">Monto</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {enTransito.map((pg) => (
                  <tr key={pg.pago_id}>
                    <td className="px-3 py-2">
                      <p className="font-mono font-bold">{pg.referencia || `#${pg.pago_id}`}</p>
                      <p className="text-[11px] text-neutral-500">{pg.fecha} · {pg.nota}</p>
                    </td>
                    <td className="px-3 py-2 text-[11px] font-semibold">{pg.tipo_movimiento}</td>
                    <td className="px-3 py-2 text-right font-bold">{formatearUsd(pg.monto_moneda_origen)} {pg.moneda}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Modal + Registrar y Conciliar */}
      {partidaRegistrar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-lg font-black text-[#191818]">
                  Registrar y Conciliar
                </h3>
                <p className="text-xs text-neutral-500">
                  Extracto #{partidaRegistrar.id} · {partidaRegistrar.instrumento}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setPartidaRegistrar(null)}
                className="p-1.5 rounded-lg hover:bg-neutral-100 text-neutral-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-3 rounded-xl bg-[#F6F6F6] border border-neutral-200 grid grid-cols-3 gap-2 text-xs">
              <div>
                <p className="text-[10px] font-bold uppercase text-neutral-500">Fecha</p>
                <p className="font-semibold text-[#191818]">{partidaRegistrar.fecha_movimiento}</p>
              </div>
              <div>
                <p className="text-[10px] font-bold uppercase text-neutral-500">Referencia</p>
                <p className="font-mono font-bold text-[#191818]">{partidaRegistrar.referencia || "—"}</p>
              </div>
              <div className="text-right">
                <p className="text-[10px] font-bold uppercase text-neutral-500">Monto</p>
                <p className="font-black text-[#E85A28] tabular-nums">
                  {partidaRegistrar.tipo_movimiento === "DEBITO" ? "-" : "+"}
                  {Math.abs(partidaRegistrar.monto_banco).toFixed(2)}
                </p>
              </div>
            </div>

            <form onSubmit={enviarRegistrarYConciliar} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Tipo de registro
                </label>
                <select
                  value={tipoRegistro}
                  onChange={(e) => {
                    const val = e.target.value as TipoRegistroConciliacion;
                    setTipoRegistro(val);
                    if (val === "COMISION_BANCARIA") {
                      setCategoriaReg("COMISIONES_BANCARIAS");
                    }
                  }}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white font-bold"
                >
                  <option value="COMISION_BANCARIA">Comisión Bancaria (Gasto + Egreso)</option>
                  <option value="GASTO_OPERATIVO">Gasto Operativo (Gasto + Egreso)</option>
                  <option value="INGRESO_TESORERIA">Ingreso Directo a Tesorería</option>
                  <option value="EGRESO_TESORERIA">Egreso Directo de Tesorería</option>
                </select>
              </div>

              {(tipoRegistro === "GASTO_OPERATIVO" || tipoRegistro === "COMISION_BANCARIA") && (
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Categoría
                  </label>
                  <select
                    value={categoriaReg}
                    onChange={(e) => setCategoriaReg(e.target.value)}
                    disabled={tipoRegistro === "COMISION_BANCARIA"}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white disabled:bg-neutral-100"
                  >
                    {CATEGORIAS_CONCILIACION.map((cat) => (
                      <option key={cat} value={cat}>
                        {cat}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Proveedor / Banco
                </label>
                <input
                  type="text"
                  maxLength={160}
                  value={proveedorReg}
                  onChange={(e) => setProveedorReg(e.target.value)}
                  placeholder="Ej. Banco Mercantil, Corpoelec..."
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
                  value={descripcionReg}
                  onChange={(e) => setDescripcionReg(e.target.value)}
                  placeholder="Concepto del movimiento bancario..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setPartidaRegistrar(null)}
                  className="px-4 py-2 rounded-xl border border-neutral-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={registrando}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {registrando ? "Procesando..." : "Registrar y Conciliar"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
