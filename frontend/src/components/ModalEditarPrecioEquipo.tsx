"use client";

import React, { useState } from "react";
import { AlertTriangle, Lock, RotateCcw, X } from "lucide-react";
import { extraerMensajeError, formatearUsd, solicitarApi } from "@/servicios/api";
import type { EquipoInventario } from "@/tipos/logistica";

interface Props {
  equipo: EquipoInventario;
  onCerrar: () => void;
  onActualizado: (mensaje: string) => void;
}

export default function ModalEditarPrecioEquipo({
  equipo,
  onCerrar,
  onActualizado,
}: Props) {
  const [precioVenta, setPrecioVenta] = useState(
    String(equipo.precio_promo_usd ?? equipo.precio_tabulador_usd ?? 0)
  );
  const [motivo, setMotivo] = useState(equipo.motivo_precio_personalizado || "");
  const [alcance, setAlcance] = useState<"SOLO_SERIAL" | "LOTE_MISMO_MODELO">(
    "SOLO_SERIAL"
  );
  const [guardando, setGuardando] = useState(false);
  const [restaurando, setRestaurando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const precioNum = Number(precioVenta || 0);
  const costoTotal = Number(equipo.costo_total_usd ?? 0);
  const margenEst =
    precioNum > 0 && costoTotal > 0
      ? ((precioNum - costoTotal) / precioNum) * 100
      : null;

  const manejarGuardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!Number.isFinite(precioNum) || precioNum <= 0) {
      setError("Ingresa un precio de venta válido mayor a $0.");
      return;
    }
    if (motivo.trim().length < 3) {
      setError("El motivo del precio manual es obligatorio (mínimo 3 caracteres).");
      return;
    }
    setGuardando(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/inventario/equipos/${equipo.id}/precio-manual`,
        {
          method: "PATCH",
          body: JSON.stringify({
            precio_venta_usd: precioNum,
            motivo: motivo.trim(),
            alcance,
          }),
        }
      );
      onActualizado(res.mensaje || "Precio manual aplicado correctamente.");
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo guardar el precio manual."));
    } finally {
      setGuardando(false);
    }
  };

  const manejarRestaurar = async () => {
    setError(null);
    setRestaurando(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/inventario/equipos/${equipo.id}/restaurar-precio-tabulador`,
        { method: "POST" }
      );
      onActualizado(
        res.mensaje || "Equipo restaurado al precio automático del Tabulador."
      );
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo restaurar el precio del tabulador.")
      );
    } finally {
      setRestaurando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-2xl space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-lg font-black text-[#191818] flex items-center gap-2">
              <Lock className="w-4 h-4 text-[#E85A28]" />
              Editar Precio · {equipo.serial}
            </h3>
            <p className="text-xs text-neutral-500">
              {equipo.modelo}
              {equipo.numero_compra ? ` · Lote ${equipo.numero_compra}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-neutral-500 hover:bg-neutral-100 cursor-pointer"
            aria-label="Cerrar modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Resumen Tabulador vs Costo Total */}
        <div className="grid grid-cols-3 gap-2 p-3 rounded-xl bg-[#F6F6F6] border border-neutral-200 text-center">
          <div>
            <p className="text-[10px] font-bold uppercase text-neutral-500">
              Tabulador 2026
            </p>
            <p className="text-sm font-black text-[#191818]">
              {equipo.precio_tabulador_usd != null
                ? formatearUsd(equipo.precio_tabulador_usd)
                : "Sin specs"}
            </p>
          </div>
          <div>
            <p className="text-[10px] font-bold uppercase text-neutral-500">
              Costo Total
            </p>
            <p className="text-sm font-black text-slate-700">
              {formatearUsd(costoTotal)}
            </p>
          </div>
          <div>
            <p className="text-[10px] font-bold uppercase text-neutral-500">
              Margen Est.
            </p>
            <p
              className={`text-sm font-black ${
                margenEst === null
                  ? "text-neutral-500"
                  : margenEst <= 0
                  ? "text-red-600"
                  : margenEst < 15
                  ? "text-amber-600"
                  : "text-emerald-700"
              }`}
            >
              {margenEst !== null ? `${margenEst.toFixed(1)}%` : "—"}
            </p>
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs font-semibold text-red-700 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={manejarGuardar} className="space-y-3">
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Nuevo Precio de Venta (USD)
            </label>
            <input
              type="number"
              step="0.01"
              min="1"
              required
              value={precioVenta}
              onChange={(e) => setPrecioVenta(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-bold text-[#191818]"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Motivo del Precio Manual (obligatorio · auditado)
            </label>
            <textarea
              required
              minLength={3}
              rows={2}
              value={motivo}
              onChange={(e) => setMotivo(e.target.value)}
              placeholder="Ej: Lote grado A+, descuento por detalle estético, ajuste comercial..."
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1.5">
              Alcance de la Excepción
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <label
                className={`flex items-start gap-2 p-2.5 rounded-xl border text-xs cursor-pointer ${
                  alcance === "SOLO_SERIAL"
                    ? "border-[#E85A28] bg-[#FDF0EB]"
                    : "border-slate-200 bg-white"
                }`}
              >
                <input
                  type="radio"
                  name="alcance"
                  checked={alcance === "SOLO_SERIAL"}
                  onChange={() => setAlcance("SOLO_SERIAL")}
                  className="mt-0.5 accent-[#E85A28]"
                />
                <span>
                  <strong className="block text-[#191818]">Solo este serial</strong>
                  <span className="text-[11px] text-neutral-500">
                    Únicamente {equipo.serial}
                  </span>
                </span>
              </label>

              <label
                className={`flex items-start gap-2 p-2.5 rounded-xl border text-xs ${
                  !equipo.compra_id
                    ? "opacity-50 cursor-not-allowed border-slate-200 bg-slate-50"
                    : alcance === "LOTE_MISMO_MODELO"
                    ? "border-[#E85A28] bg-[#FDF0EB] cursor-pointer"
                    : "border-slate-200 bg-white cursor-pointer"
                }`}
              >
                <input
                  type="radio"
                  name="alcance"
                  disabled={!equipo.compra_id}
                  checked={alcance === "LOTE_MISMO_MODELO"}
                  onChange={() => setAlcance("LOTE_MISMO_MODELO")}
                  className="mt-0.5 accent-[#E85A28]"
                />
                <span>
                  <strong className="block text-[#191818]">
                    Todos los de este modelo en esta compra
                  </strong>
                  <span className="text-[11px] text-neutral-500">
                    {equipo.numero_compra
                      ? `Solo disponibles en ${equipo.numero_compra}`
                      : "Sin lote asociado"}
                  </span>
                </span>
              </label>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-neutral-200">
            {equipo.precio_personalizado ? (
              <button
                type="button"
                disabled={restaurando || guardando}
                onClick={() => void manejarRestaurar()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                {restaurando ? "Restaurando..." : "Restaurar al Tabulador"}
              </button>
            ) : (
              <span className="text-[11px] text-neutral-500">
                Quedará protegido con candado ante recálculos globales.
              </span>
            )}

            <div className="flex items-center gap-2 ml-auto">
              <button
                type="button"
                onClick={onCerrar}
                className="px-3.5 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando || restaurando}
                className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                {guardando ? "Guardando..." : "Aplicar Precio Manual"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
