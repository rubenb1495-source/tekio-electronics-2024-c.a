"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, X } from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { CasoPostventa } from "@/tipos/taller";

interface EquipoDisp {
  id: number;
  serial: string;
  modelo: string;
  estado: string;
}

interface ArticuloCat {
  id: number;
  sku: string;
  descripcion: string;
  tipo: string;
}

interface Props {
  caso: CasoPostventa | null;
  alCerrar: () => void;
  alResolver: (mensaje: string) => Promise<void> | void;
}

export default function ModalResolverGarantia({ caso, alCerrar, alResolver }: Props) {
  const [resolucionTipo, setResolucionTipo] = useState<
    "REPARADO" | "MANTENIMIENTO" | "CAMBIO_EQUIPO" | "CAMBIO_COMPONENTE"
  >("REPARADO");
  const [diagnostico, setDiagnostico] = useState("");
  const [trabajoRealizado, setTrabajoRealizado] = useState("");
  const [serialSustituto, setSerialSustituto] = useState("");
  const [articuloId, setArticuloId] = useState("");
  const [cantidad, setCantidad] = useState("1");

  const [equiposListos, setEquiposListos] = useState<EquipoDisp[]>([]);
  const [componentes, setComponentes] = useState<ArticuloCat[]>([]);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!caso) return;
    setDiagnostico(caso.diagnostico || "");
    setTrabajoRealizado(caso.trabajo_realizado || "");
    setResolucionTipo(caso.tipo_item === "COMPONENTE" ? "CAMBIO_COMPONENTE" : "REPARADO");
    setError(null);

    void solicitarApi<EquipoDisp[]>("/api/logistica/inventario/equipos?estado=LISTO")
      .then((res) => setEquiposListos(Array.isArray(res) ? res : []))
      .catch(() => setEquiposListos([]));

    void solicitarApi<ArticuloCat[]>("/api/catalogo")
      .then((res) =>
        setComponentes(
          Array.isArray(res)
            ? res.filter((a) => a.tipo === "COMPONENTE" || a.tipo === "ACCESORIO")
            : []
        )
      )
      .catch(() => setComponentes([]));
  }, [caso]);

  if (!caso) return null;

  const manejarResolver = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setGuardando(true);
    try {
      const payload: Record<string, unknown> = {
        resolucion_tipo: resolucionTipo,
        diagnostico: diagnostico.trim(),
        trabajo_realizado: trabajoRealizado.trim(),
      };
      if (resolucionTipo === "CAMBIO_EQUIPO") {
        payload.serial_sustituto = serialSustituto.trim().toUpperCase();
      } else if (resolucionTipo === "CAMBIO_COMPONENTE") {
        payload.articulo_sustituto_id = articuloId ? Number(articuloId) : null;
        payload.cantidad_sustituto = Number(cantidad || 1);
      } else if (articuloId) {
        payload.repuesto_articulo_id = Number(articuloId);
        payload.repuesto_cantidad = Number(cantidad || 1);
      }

      await solicitarApi(`/api/garantias/${caso.id}/resolver`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await alResolver(
        `Garantía ${caso.numero_caso} resuelta (${resolucionTipo}) y contabilizada correctamente.`
      );
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo resolver la garantía."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-lg font-black text-slate-900">
              Resolver Garantía {caso.numero_caso}
            </h3>
            <p className="text-xs text-slate-500">
              {caso.descripcion_equipo} {caso.serial_o_codigo ? `· ${caso.serial_o_codigo}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            {error}
          </div>
        )}

        <form onSubmit={manejarResolver} className="space-y-3">
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Tipo de resolución
            </label>
            <select
              value={resolucionTipo}
              onChange={(e) =>
                setResolucionTipo(
                  e.target.value as
                    | "REPARADO"
                    | "MANTENIMIENTO"
                    | "CAMBIO_EQUIPO"
                    | "CAMBIO_COMPONENTE"
                )
              }
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="REPARADO">REPARADO (entrega mismo ítem)</option>
              <option value="MANTENIMIENTO">MANTENIMIENTO (entrega mismo ítem)</option>
              <option value="CAMBIO_EQUIPO">
                CAMBIO_EQUIPO (dañado → HOSPITAL, entrega sustituto)
              </option>
              <option value="CAMBIO_COMPONENTE">
                CAMBIO_COMPONENTE (descuenta sustituto + Gasto Garantías)
              </option>
            </select>
          </div>

          {resolucionTipo === "CAMBIO_EQUIPO" && (
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Equipo sustituto a entregar (Serial LISTO en stock) *
              </label>
              <select
                required
                value={serialSustituto}
                onChange={(e) => setSerialSustituto(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white font-mono"
              >
                <option value="">Seleccionar equipo sustituto...</option>
                {equiposListos.map((eq) => (
                  <option key={eq.id} value={eq.serial}>
                    {eq.serial} — {eq.modelo}
                  </option>
                ))}
              </select>
            </div>
          )}

          {(resolucionTipo === "CAMBIO_COMPONENTE" ||
            resolucionTipo === "REPARADO" ||
            resolucionTipo === "MANTENIMIENTO") && (
            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  {resolucionTipo === "CAMBIO_COMPONENTE"
                    ? "Componente sustituto *"
                    : "Repuesto consumido de stock (opcional)"}
                </label>
                <select
                  required={resolucionTipo === "CAMBIO_COMPONENTE"}
                  value={articuloId}
                  onChange={(e) => setArticuloId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Ninguno / Seleccionar...</option>
                  {componentes.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.sku} — {a.descripcion}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Cant.
                </label>
                <input
                  type="number"
                  min={1}
                  value={cantidad}
                  onChange={(e) => setCantidad(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
            </div>
          )}

          <textarea
            rows={2}
            placeholder="Diagnóstico técnico"
            value={diagnostico}
            onChange={(e) => setDiagnostico(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
          <textarea
            rows={2}
            placeholder="Trabajo realizado / Observaciones de entrega"
            value={trabajoRealizado}
            onChange={(e) => setTrabajoRealizado(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
          />

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={alCerrar}
              className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
            >
              <CheckCircle2 className="w-4 h-4" />
              {guardando ? "Resolviendo..." : "Confirmar Resolución"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
