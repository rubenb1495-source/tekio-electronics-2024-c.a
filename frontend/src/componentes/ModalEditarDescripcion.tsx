"use client";

import React, { useEffect, useState } from "react";
import { Pencil, Save, X } from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";

export interface ObjetivoEdicionDescripcion {
  tipo_entidad: "PAGO" | "GASTO" | "NOMINA" | "TESORERIA";
  entidad_id: number;
  titulo: string;
  descripcionActual: string;
  referenciaActual?: string;
  mostrarReferencia?: boolean;
}

interface Props {
  objetivo: ObjetivoEdicionDescripcion | null;
  alCerrar: () => void;
  alGuardar: (mensaje: string) => Promise<void> | void;
}

export default function ModalEditarDescripcion({
  objetivo,
  alCerrar,
  alGuardar,
}: Props) {
  const [descripcion, setDescripcion] = useState("");
  const [referencia, setReferencia] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!objetivo) return;
    setDescripcion(objetivo.descripcionActual || "");
    setReferencia(objetivo.referenciaActual || "");
    setError(null);
  }, [objetivo]);

  if (!objetivo) return null;

  const manejarGuardar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!descripcion.trim()) {
      setError("Escribe una descripción válida.");
      return;
    }
    setGuardando(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {
        tipo_entidad: objetivo.tipo_entidad,
        entidad_id: objetivo.entidad_id,
        descripcion: descripcion.trim(),
      };
      if (objetivo.mostrarReferencia !== false) {
        payload.referencia = referencia.trim();
      }
      await solicitarApi("/api/finanzas/tesoreria/editar-descripcion", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await alGuardar("Descripción actualizada correctamente (sin alterar montos ni saldos).");
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar la descripción."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-md w-full p-5 shadow-xl space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="p-2 rounded-xl bg-orange-50 text-[#E85A28]">
              <Pencil className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-base font-black text-slate-900">
                Editar Descripción
              </h3>
              <p className="text-xs text-slate-500">{objetivo.titulo}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1 rounded-lg text-slate-400 hover:text-slate-700 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {error && (
          <div className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            {error}
          </div>
        )}

        <form onSubmit={manejarGuardar} className="space-y-3">
          {objetivo.mostrarReferencia !== false && (
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Referencia / Comprobante
              </label>
              <input
                type="text"
                value={referencia}
                onChange={(e) => setReferencia(e.target.value)}
                placeholder="Ej. 016675"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Descripción / Nota *
            </label>
            <textarea
              required
              rows={3}
              value={descripcion}
              onChange={(e) => setDescripcion(e.target.value)}
              placeholder="Escribe la descripción corregida..."
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>

          <p className="text-[11px] text-slate-500">
            Solo se modifica el texto descriptivo y la referencia; los montos, saldos y asientos contables permanecen intactos y el cambio queda en auditoría.
          </p>

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={alCerrar}
              className="px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" />
              {guardando ? "Guardando..." : "Guardar cambios"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
