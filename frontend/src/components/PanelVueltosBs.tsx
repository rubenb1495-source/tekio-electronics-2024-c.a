"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Loader2,
  RefreshCw,
  Send,
  Smartphone,
  X,
} from "lucide-react";
import {
  ErrorApi,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface CuentaBsItem {
  id: number;
  nombre: string;
  moneda: string;
}

interface VueltoItem {
  id: number;
  venta_id: number;
  numero_venta: string | null;
  sucursal_id: number;
  sucursal: string | null;
  cliente_nombre: string;
  banco_destino: string;
  telefono_destino: string;
  cedula_destino: string;
  monto_usd: number;
  tasa_usdt_aplicada: number;
  monto_bs: number;
  fecha_creacion: string;
  fecha_limite_pago: string;
  estado: string;
  instrumento_pago_id: number | null;
  instrumento_pago: string | null;
  referencia_pago: string;
  pagado_en: string | null;
  nota: string;
}

interface RespuestaVueltos {
  total: number;
  pendientes: number;
  vencidos: number;
  pagados_hoy: number;
  pagado_hoy_bs: number;
  total_pendiente_usd: number;
  total_pendiente_bs: number;
  tasa_bcv_hoy?: number;
  tasa_usdt_hoy?: number;
  cuentas_bs_disponibles: CuentaBsItem[];
  items: VueltoItem[];
}

type TipoTasaVuelto = "ORIGINAL" | "USDT" | "BCV" | "BS_EXACTO";

export default function PanelVueltosBs({ esAdmin }: { esAdmin: boolean }) {
  const [data, setData] = useState<RespuestaVueltos | null>(null);
  const [cargando, setCargando] = useState(true);
  const [filtroEstado, setFiltroEstado] = useState<"PENDIENTE" | "PAGADO" | "TODOS">("PENDIENTE");
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [vueltoSel, setVueltoSel] = useState<VueltoItem | null>(null);
  const [tipoTasaPago, setTipoTasaPago] = useState<TipoTasaVuelto>("ORIGINAL");
  const [montoBsManual, setMontoBsManual] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [notaPago, setNotaPago] = useState("");
  const [pagando, setPagando] = useState(false);
  const [copiadoId, setCopiadoId] = useState<number | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = filtroEstado === "TODOS" ? "" : `?estado=${filtroEstado}`;
      const res = await solicitarApi<RespuestaVueltos>(
        `/api/administracion/vueltos${qs}`
      );
      setData(res);
      if (res.cuentas_bs_disponibles.length > 0 && !instrumentoId) {
        setInstrumentoId(String(res.cuentas_bs_disponibles[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las solicitudes de vueltos en Bs."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, instrumentoId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const copiarDatosPm = (v: VueltoItem, montoBsPersonalizado?: number) => {
    const montoFinal = montoBsPersonalizado ?? v.monto_bs;
    const texto = [
      `Nota: ${v.numero_venta || `#${v.venta_id}`}`,
      `Titular: ${v.cliente_nombre}`,
      `Banco: ${v.banco_destino}`,
      `Teléfono: ${v.telefono_destino}`,
      `Cédula/RIF: ${v.cedula_destino}`,
      `Monto Bs: ${montoFinal.toFixed(2)}`,
    ].join("\n");
    void navigator.clipboard.writeText(texto);
    setCopiadoId(v.id);
    setTimeout(() => setCopiadoId(null), 2500);
  };

  const abrirPago = (v: VueltoItem) => {
    setVueltoSel(v);
    setTipoTasaPago("ORIGINAL");
    setMontoBsManual(v.monto_bs.toFixed(2));
    setReferenciaPago("");
    setNotaPago("");
    setError(null);
    if (data && data.cuentas_bs_disponibles.length > 0 && !instrumentoId) {
      setInstrumentoId(String(data.cuentas_bs_disponibles[0].id));
    }
  };

  const calcularMontoBsModal = (v: VueltoItem): { montoBs: number; tasaUsada: number } => {
    const tasaUsdtHoy = data?.tasa_usdt_hoy || v.tasa_usdt_aplicada;
    const tasaBcvHoy = data?.tasa_bcv_hoy || v.tasa_usdt_aplicada;
    if (tipoTasaPago === "USDT") {
      return {
        montoBs: Math.round(v.monto_usd * tasaUsdtHoy * 100) / 100,
        tasaUsada: tasaUsdtHoy,
      };
    }
    if (tipoTasaPago === "BCV") {
      return {
        montoBs: Math.round(v.monto_usd * tasaBcvHoy * 100) / 100,
        tasaUsada: tasaBcvHoy,
      };
    }
    if (tipoTasaPago === "BS_EXACTO") {
      const m = Math.max(0, Number(montoBsManual) || 0);
      return {
        montoBs: Math.round(m * 100) / 100,
        tasaUsada: v.monto_usd > 0 ? m / v.monto_usd : 0,
      };
    }
    return { montoBs: v.monto_bs, tasaUsada: v.tasa_usdt_aplicada };
  };

  const confirmarPago = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!vueltoSel) return;
    if (!instrumentoId) {
      setError("Selecciona el banco en Bolívares de salida.");
      return;
    }
    if (referenciaPago.trim().length < 2) {
      setError("Ingresa el número de referencia del Pago Móvil.");
      return;
    }
    const { montoBs: montoBsFinal } = calcularMontoBsModal(vueltoSel);
    if (tipoTasaPago === "BS_EXACTO" && montoBsFinal <= 0) {
      setError("Indica un monto exacto en Bs mayor a 0.");
      return;
    }
    setPagando(true);
    setError(null);
    setExito(null);
    try {
      const payload: Record<string, unknown> = {
        instrumento_pago_id: Number(instrumentoId),
        referencia_pago: referenciaPago.trim(),
        nota: notaPago.trim(),
        tipo_tasa: tipoTasaPago,
      };
      if (tipoTasaPago === "BS_EXACTO") {
        payload.monto_bs_override = montoBsFinal;
      }
      await solicitarApi(`/api/administracion/vueltos/${vueltoSel.id}/pagar`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      setExito(
        `Vuelto ${vueltoSel.numero_venta || `#${vueltoSel.venta_id}`} marcado como PAGADO (${formatearBs(montoBsFinal)}) con impacto en tesorería y contabilidad.`
      );
      setVueltoSel(null);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar el pago del vuelto."
      );
    } finally {
      setPagando(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* KPIs */}
      {data && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="rounded-2xl border border-[#E85A28]/30 bg-[#FDF0EB] p-4">
            <p className="text-[11px] font-bold uppercase text-[#C9461A]">
              Pendientes por Pagar
            </p>
            <p className="text-2xl font-black text-[#191818] mt-1 tabular-nums">
              {data.pendientes}
            </p>
            <p className="text-xs text-[#7A2E14] mt-0.5 tabular-nums">
              {formatearUsd(data.total_pendiente_usd)} · {formatearBs(data.total_pendiente_bs)}
            </p>
          </div>
          <div
            className={`rounded-2xl border p-4 ${
              data.vencidos > 0
                ? "border-red-300 bg-red-50"
                : "border-neutral-200 bg-white"
            }`}
          >
            <p className="text-[11px] font-bold uppercase text-red-700">
              Vencidos (plazo excedido)
            </p>
            <p className="text-2xl font-black text-red-800 mt-1 tabular-nums">
              {data.vencidos}
            </p>
            <p className="text-xs text-neutral-500 mt-0.5 tabular-nums">
              En plazo: {Math.max(0, data.pendientes - data.vencidos)}
            </p>
          </div>
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4">
            <p className="text-[11px] font-bold uppercase text-emerald-800">
              Pagados Hoy
            </p>
            <p className="text-2xl font-black text-emerald-950 mt-1 tabular-nums">
              {data.pagados_hoy}
            </p>
            <p className="text-xs text-emerald-800 mt-0.5 tabular-nums">
              {formatearBs(data.pagado_hoy_bs)}
            </p>
          </div>
          <div className="rounded-2xl border border-neutral-200 bg-white p-4">
            <p className="text-[11px] font-bold uppercase text-neutral-500">
              Regla de Tasa y Plazo
            </p>
            <p className="text-xs font-medium text-neutral-700 mt-1 leading-relaxed">
              Calculado a <strong>Tasa USDT</strong>. Plazo al siguiente día hábil
              (lunes si ocurre en fin de semana).
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-red-50 border border-red-200 p-3 text-xs text-red-700 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Filtros */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {(
            [
              ["PENDIENTE", "Pendientes"],
              ["PAGADO", "Pagados"],
              ["TODOS", "Todos"],
            ] as const
          ).map(([val, lbl]) => (
            <button
              key={val}
              type="button"
              onClick={() => setFiltroEstado(val)}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer transition-colors ${
                filtroEstado === val
                  ? "bg-[#E85A28] text-white"
                  : "bg-white border border-neutral-200 text-neutral-700 hover:bg-neutral-100"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void cargar()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs font-bold text-[#191818] hover:bg-neutral-50 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
          Actualizar
        </button>
      </div>

      {/* Tabla */}
      <div className="bg-white rounded-2xl border border-neutral-200 overflow-hidden">
        {cargando ? (
          <div className="p-8 text-center text-xs text-neutral-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[#E85A28]" />
            Cargando vueltos por Pago Móvil...
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="p-10 text-center text-sm text-neutral-500">
            No hay solicitudes de vueltos en Bs para el filtro seleccionado.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                <tr>
                  <th className="px-4 py-3">Nota / Sede</th>
                  <th className="px-4 py-3">Datos Pago Móvil</th>
                  <th className="px-4 py-3 text-right">Monto USD</th>
                  <th className="px-4 py-3 text-right">Tasa USDT</th>
                  <th className="px-4 py-3 text-right">Monto Bs</th>
                  <th className="px-4 py-3">Fecha Límite</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.items.map((v) => (
                  <tr key={v.id} className="hover:bg-[#F6F6F6]/60">
                    <td className="px-4 py-3">
                      <p className="font-bold text-[#191818] font-mono">
                        {v.numero_venta || `Venta #${v.venta_id}`}
                      </p>
                      <p className="text-[11px] text-neutral-500">{v.sucursal || "—"}</p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-[#191818]">{v.cliente_nombre}</p>
                      <p className="text-[11px] text-neutral-600 font-mono">
                        {v.banco_destino} · {v.telefono_destino} · {v.cedula_destino}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">
                      {formatearUsd(v.monto_usd)}
                    </td>
                    <td className="px-4 py-3 text-right text-neutral-600 tabular-nums">
                      Bs {v.tasa_usdt_aplicada.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right font-black text-[#E85A28] tabular-nums">
                      {formatearBs(v.monto_bs)}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px]">
                      <span className="inline-flex items-center gap-1 text-neutral-700">
                        <Clock className="w-3 h-3 text-[#E85A28]" />
                        {v.fecha_limite_pago}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      {v.estado === "PAGADO" ? (
                        <div>
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800">
                            PAGADO
                          </span>
                          {v.referencia_pago && (
                            <p className="text-[10px] text-neutral-500 font-mono mt-0.5">
                              Ref: {v.referencia_pago}
                            </p>
                          )}
                        </div>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-900">
                          PENDIENTE
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => copiarDatosPm(v)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-neutral-300 bg-white text-[11px] font-semibold text-[#191818] hover:bg-neutral-50 cursor-pointer"
                        >
                          {copiadoId === v.id ? (
                            <Check className="w-3 h-3 text-emerald-600" />
                          ) : (
                            <Copy className="w-3 h-3" />
                          )}
                          {copiadoId === v.id ? "Copiado" : "Copiar PM"}
                        </button>
                        {esAdmin && v.estado === "PENDIENTE" && (
                          <button
                            type="button"
                            onClick={() => abrirPago(v)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#E85A28] text-white text-[11px] font-bold hover:bg-[#C9461A] cursor-pointer"
                          >
                            <Send className="w-3 h-3" />
                            Pagar
                          </button>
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

      {/* Modal confirmar pago */}
      {vueltoSel && (() => {
        const { montoBs: montoBsFinal, tasaUsada } = calcularMontoBsModal(vueltoSel);
        const tasaUsdtHoy = data?.tasa_usdt_hoy || vueltoSel.tasa_usdt_aplicada;
        const tasaBcvHoy = data?.tasa_bcv_hoy || 0;

        return (
          <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-neutral-200 space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Smartphone className="w-5 h-5 text-[#E85A28]" />
                  <h3 className="text-base font-black text-[#191818]">
                    Confirmar Pago Móvil de Vuelto
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => setVueltoSel(null)}
                  className="p-1 rounded-lg text-neutral-500 hover:bg-neutral-100 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="p-3 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30 text-xs space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <p className="font-bold text-[#191818]">
                    {vueltoSel.cliente_nombre} · {vueltoSel.numero_venta}
                  </p>
                  <button
                    type="button"
                    onClick={() => copiarDatosPm(vueltoSel, montoBsFinal)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border border-[#E85A28]/40 bg-white text-[11px] font-bold text-[#E85A28] hover:bg-[#FDF0EB] cursor-pointer"
                  >
                    {copiadoId === vueltoSel.id ? (
                      <Check className="w-3 h-3 text-emerald-600" />
                    ) : (
                      <Copy className="w-3 h-3" />
                    )}
                    {copiadoId === vueltoSel.id ? "Copiado" : "Copiar PM"}
                  </button>
                </div>
                <p className="font-mono text-neutral-700">
                  {vueltoSel.banco_destino} · {vueltoSel.telefono_destino} · {vueltoSel.cedula_destino}
                </p>
                <p className="text-base font-black text-[#E85A28] tabular-nums">
                  {formatearBs(montoBsFinal)}{" "}
                  <span className="text-xs font-semibold text-neutral-600">
                    ({formatearUsd(vueltoSel.monto_usd)} · Tasa {tasaUsada.toFixed(2)})
                  </span>
                </p>
              </div>

              {/* Selector rápido de tasa / monto exacto en Bs */}
              <div className="space-y-2">
                <p className="text-[11px] font-bold uppercase text-neutral-500">
                  Tasa de devolución
                </p>
                <div className="grid grid-cols-4 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setTipoTasaPago("ORIGINAL")}
                    className={`px-2 py-1.5 rounded-xl border text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaPago === "ORIGINAL"
                        ? "bg-[#E85A28] border-[#E85A28] text-white"
                        : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                    }`}
                  >
                    Original
                  </button>
                  <button
                    type="button"
                    onClick={() => setTipoTasaPago("USDT")}
                    className={`px-2 py-1.5 rounded-xl border text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaPago === "USDT"
                        ? "bg-[#E85A28] border-[#E85A28] text-white"
                        : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                    }`}
                  >
                    USDT
                    {tasaUsdtHoy > 0 && (
                      <span className="block text-[9px] font-normal opacity-80 tabular-nums">
                        {tasaUsdtHoy.toFixed(2)}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    disabled={tasaBcvHoy <= 0}
                    onClick={() => setTipoTasaPago("BCV")}
                    className={`px-2 py-1.5 rounded-xl border text-[11px] font-bold cursor-pointer transition disabled:opacity-40 ${
                      tipoTasaPago === "BCV"
                        ? "bg-[#E85A28] border-[#E85A28] text-white"
                        : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                    }`}
                  >
                    BCV
                    {tasaBcvHoy > 0 && (
                      <span className="block text-[9px] font-normal opacity-80 tabular-nums">
                        {tasaBcvHoy.toFixed(2)}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => setTipoTasaPago("BS_EXACTO")}
                    className={`px-2 py-1.5 rounded-xl border text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaPago === "BS_EXACTO"
                        ? "bg-[#E85A28] border-[#E85A28] text-white"
                        : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                    }`}
                  >
                    Bs exacto
                  </button>
                </div>

                {tipoTasaPago === "BS_EXACTO" && (
                  <div>
                    <label className="block text-[11px] font-bold text-[#191818] mb-1">
                      Monto exacto en Bs a devolver *
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      required
                      value={montoBsManual}
                      onChange={(e) => setMontoBsManual(e.target.value)}
                      placeholder="Ej. 450.00"
                      className="w-full px-3 py-2 rounded-xl border border-[#E85A28]/50 bg-white text-xs font-mono tabular-nums"
                    />
                  </div>
                )}
              </div>

              <form onSubmit={confirmarPago} className="space-y-3">
                <div>
                  <label className="block text-xs font-bold text-[#191818] mb-1">
                    Banco en Bs de salida *
                  </label>
                  <select
                    required
                    value={instrumentoId}
                    onChange={(e) => setInstrumentoId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                  >
                    {(data?.cuentas_bs_disponibles || []).map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-[#191818] mb-1">
                    N° de Referencia Pago Móvil *
                  </label>
                  <input
                    type="text"
                    required
                    value={referenciaPago}
                    onChange={(e) => setReferenciaPago(e.target.value)}
                    placeholder="Ej. 00459182"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-xs font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-[#191818] mb-1">
                    Nota (opcional)
                  </label>
                  <input
                    type="text"
                    value={notaPago}
                    onChange={(e) => setNotaPago(e.target.value)}
                    placeholder="Observación de tesorería..."
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-xs"
                  />
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setVueltoSel(null)}
                    className="px-4 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={pagando}
                    className="px-4 py-2 rounded-xl bg-[#E85A28] text-white text-xs font-bold hover:bg-[#C9461A] disabled:opacity-50 cursor-pointer"
                  >
                    {pagando ? "Registrando..." : "Confirmar Pago"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
