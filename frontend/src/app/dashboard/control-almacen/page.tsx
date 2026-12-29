"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  Plus,
  RotateCcw,
  XCircle,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface ReqItem {
  id: number;
  equipo_id: number;
  serial: string;
  modelo: string;
  sku_componente: string;
  cantidad: number;
  costo_unitario_usd: number | null;
  subtotal_usd: number | null;
  estado_item: string;
  motivo_resolucion: string;
}

interface Requisicion {
  id: number;
  codigo: string;
  estado: string;
  tecnico_nombre: string;
  responsable_almacen_nombre: string | null;
  observaciones: string;
  motivo_rechazo: string;
  created_at: string | null;
  total_usd: number | null;
  items: ReqItem[];
}

interface TabSku {
  sku: string;
  nombre: string;
}

export default function PaginaControlAlmacen() {
  const { usuario } = usarSesion();
  const puedeAprobar =
    usuario?.rol === "DIRECCION" ||
    usuario?.rol === "ADMINISTRACION" ||
    usuario?.rol === "LOGISTICA";
  const esAdmin = usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";

  const [reqs, setReqs] = useState<Requisicion[]>([]);
  const [skus, setSkus] = useState<TabSku[]>([]);
  const [filtroEstado, setFiltroEstado] = useState("TODOS");
  const [filtroSerial, setFiltroSerial] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Nueva requisición
  const [serialNuevo, setSerialNuevo] = useState("");
  const [skuNuevo, setSkuNuevo] = useState("");
  const [cantNueva, setCantNueva] = useState("1");
  const [obsNueva, setObsNueva] = useState("");
  const [creando, setCreando] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (filtroEstado !== "TODOS") qs.set("estado", filtroEstado);
      if (filtroSerial.trim()) qs.set("serial", filtroSerial.trim());
      const [respReqs, respTab] = await Promise.all([
        solicitarApi<Requisicion[]>(`/api/almacen-control/requisiciones?${qs.toString()}`),
        solicitarApi<{ items: TabSku[] }>("/api/subalmacenes/tabulador-componentes?solo_activos=true"),
      ]);
      setReqs(respReqs);
      setSkus(respTab.items);
      if (!skuNuevo && respTab.items.length > 0) setSkuNuevo(respTab.items[0].sku);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron cargar las requisiciones.");
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, filtroSerial, skuNuevo]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const crearRequisicion = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<Requisicion>("/api/almacen-control/requisiciones", {
        method: "POST",
        body: JSON.stringify({
          observaciones: obsNueva.trim(),
          items: [
            {
              serial: serialNuevo.trim(),
              sku_componente: skuNuevo,
              cantidad: Math.max(1, Number(cantNueva) || 1),
            },
          ],
        }),
      });
      setSerialNuevo("");
      setObsNueva("");
      setExito(`Requisición ${res.codigo} creada y enviada a aprobación.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo crear la requisición.");
    } finally {
      setCreando(false);
    }
  };

  const aprobar = async (id: number, codigo: string) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen-control/requisiciones/${id}/aprobar`, { method: "POST" });
      setExito(`Requisición ${codigo} aprobada y despachada desde stock (1.1.04 / 1.1.05).`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo aprobar la requisición.");
    }
  };

  const rechazar = async (id: number, codigo: string) => {
    const motivo = window.prompt(`Motivo del rechazo para ${codigo}:`);
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen-control/requisiciones/${id}/rechazar`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setExito(`Requisición ${codigo} rechazada.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo rechazar la requisición.");
    }
  };

  const devolverItem = async (reqId: number, itemId: number, sku: string, serial: string) => {
    const motivo = window.prompt(`Motivo de devolución sana de ${sku} (${serial}):`, "Pieza sobrante sana devuelta al stock");
    if (!motivo) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/almacen-control/requisiciones/${reqId}/devolver-items`, {
        method: "POST",
        body: JSON.stringify({ items: [{ item_id: itemId, motivo: motivo.trim() }] }),
      });
      setExito(`Devuelto ${sku} de ${serial} al stock con reversión contable 1.1.05 / 1.1.04.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo devolver la pieza.");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
          <ClipboardCheck className="w-6 h-6 text-[#E85A28]" />
          Control de Almacén · Requisiciones y Devoluciones por Serial
        </h2>
        <p className="text-xs text-neutral-500">
          Solicitudes de componentes atadas a serial, despacho desde stock y devolución de piezas sobrantes sanas con trazabilidad contable (1.1.04 ↔ 1.1.05).
        </p>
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

      {/* Formulario nueva requisición */}
      <form onSubmit={crearRequisicion} className="bg-white border border-neutral-200 rounded-2xl p-4 space-y-3 text-xs">
        <h3 className="font-black text-[#191818] flex items-center gap-1.5">
          <Plus className="w-4 h-4 text-[#E85A28]" />
          Solicitar Componente para Serial
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-5 gap-2.5">
          <input
            type="text"
            required
            value={serialNuevo}
            onChange={(e) => setSerialNuevo(e.target.value)}
            placeholder="Serial del equipo *"
            className="px-3 py-2 rounded-xl border border-neutral-300 font-mono"
          />
          <select
            required
            value={skuNuevo}
            onChange={(e) => setSkuNuevo(e.target.value)}
            className="px-3 py-2 rounded-xl border border-neutral-300 bg-white md:col-span-2"
          >
            {skus.map((s) => (
              <option key={s.sku} value={s.sku}>
                {s.sku} · {s.nombre}
              </option>
            ))}
          </select>
          <input
            type="number"
            min="1"
            max="10"
            required
            value={cantNueva}
            onChange={(e) => setCantNueva(e.target.value)}
            className="px-3 py-2 rounded-xl border border-neutral-300 tabular-nums"
          />
          <button
            type="submit"
            disabled={creando}
            className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white font-black cursor-pointer disabled:opacity-50"
          >
            {creando ? "Creando..." : "Crear Requisición"}
          </button>
        </div>
        <input
          type="text"
          value={obsNueva}
          onChange={(e) => setObsNueva(e.target.value)}
          placeholder="Observaciones (opcional)..."
          className="w-full px-3 py-2 rounded-xl border border-neutral-200"
        />
      </form>

      {/* Filtros */}
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap gap-1.5">
          {["TODOS", "PENDIENTE_APROBACION", "APROBADA_DESPACHADA", "RECHAZADA"].map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setFiltroEstado(st)}
              className={`px-3 py-1.5 rounded-xl font-bold cursor-pointer ${
                filtroEstado === st
                  ? "bg-[#E85A28] text-white"
                  : "bg-white border border-neutral-200 text-neutral-700 hover:bg-neutral-50"
              }`}
            >
              {st.replace("_", " ")}
            </button>
          ))}
        </div>
        <input
          type="text"
          value={filtroSerial}
          onChange={(e) => setFiltroSerial(e.target.value)}
          placeholder="Filtrar por serial..."
          className="px-3 py-1.5 rounded-xl border border-neutral-300 bg-white w-56"
        />
      </div>

      {/* Listado */}
      {cargando ? (
        <div className="p-8 text-center text-xs text-neutral-400">Cargando requisiciones...</div>
      ) : reqs.length === 0 ? (
        <div className="bg-white border border-neutral-200 rounded-2xl p-8 text-center text-xs text-neutral-500">
          No hay requisiciones con el filtro seleccionado.
        </div>
      ) : (
        <div className="space-y-3">
          {reqs.map((r) => (
            <div key={r.id} className="bg-white border border-neutral-200 rounded-2xl p-4 space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono font-black text-sm text-[#191818]">{r.codigo}</span>
                  <span className="ml-2 px-2 py-0.5 rounded-full bg-neutral-100 text-[10px] font-black">
                    {r.estado}
                  </span>
                  <p className="text-neutral-500 mt-0.5">
                    Solicita: <strong>{r.tecnico_nombre}</strong>
                    {r.responsable_almacen_nombre ? ` · Atiende: ${r.responsable_almacen_nombre}` : ""}
                    {esAdmin && r.total_usd !== null ? ` · Total: ${formatearUsd(r.total_usd)}` : ""}
                  </p>
                </div>
                {puedeAprobar && r.estado === "PENDIENTE_APROBACION" && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void aprobar(r.id, r.codigo)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Aprobar y Despachar
                    </button>
                    <button
                      type="button"
                      onClick={() => void rechazar(r.id, r.codigo)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold cursor-pointer"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      Rechazar
                    </button>
                  </div>
                )}
              </div>

              <div className="divide-y divide-neutral-100 border-t border-neutral-100">
                {r.items.map((it) => (
                  <div key={it.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-mono font-bold text-[#191818]">{it.serial}</span>
                      <span className="mx-2 text-neutral-400">→</span>
                      <span className="font-mono font-bold text-[#E85A28]">{it.cantidad}x {it.sku_componente}</span>
                      <span className="ml-2 px-2 py-0.5 rounded bg-neutral-100 text-[10px] font-bold">{it.estado_item}</span>
                    </div>
                    {puedeAprobar && it.estado_item === "INSTALADO" && (
                      <button
                        type="button"
                        onClick={() => void devolverItem(r.id, it.id, it.sku_componente, it.serial)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-sky-300 bg-sky-50 hover:bg-sky-100 text-sky-900 font-bold cursor-pointer"
                      >
                        <RotateCcw className="w-3 h-3" />
                        Devolver Sobrante
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
