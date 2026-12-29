"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Plus, Save, Sliders } from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface TabCompItem {
  id: number;
  sku: string;
  categoria: string;
  nombre: string;
  origen_tipico: string;
  costo_usd: number;
  activo: boolean;
}

export default function PaginaTabuladorComponentes() {
  const [items, setItems] = useState<TabCompItem[]>([]);
  const [topePct, setTopePct] = useState("70");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Nuevo SKU
  const [sku, setSku] = useState("");
  const [categoria, setCategoria] = useState("RAM");
  const [nombre, setNombre] = useState("");
  const [costoUsd, setCostoUsd] = useState("");
  const [editCostos, setEditCostos] = useState<Record<number, string>>({});

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const res = await solicitarApi<{ tope_max_despiece_pct: number; items: TabCompItem[] }>(
        "/api/subalmacenes/tabulador-componentes"
      );
      setItems(res.items);
      setTopePct(String(Math.round((res.tope_max_despiece_pct || 0.7) * 100)));
      const map: Record<number, string> = {};
      for (const it of res.items) map[it.id] = String(it.costo_usd);
      setEditCostos(map);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el Tabulador de Componentes.");
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const guardarTope = async () => {
    setError(null);
    setExito(null);
    try {
      const dec = Number(topePct) / 100;
      await solicitarApi("/api/subalmacenes/config/tope-despiece", {
        method: "PUT",
        body: JSON.stringify({ tope_max_despiece_pct: dec }),
      });
      setExito(`Tope máximo de despiece actualizado a ${topePct}%.`);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar el tope.");
    }
  };

  const crearSku = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/subalmacenes/tabulador-componentes", {
        method: "POST",
        body: JSON.stringify({
          sku: sku.trim().toUpperCase(),
          categoria,
          nombre: nombre.trim(),
          costo_usd: Number(costoUsd),
        }),
      });
      setSku("");
      setNombre("");
      setCostoUsd("");
      setExito("Componente agregado al Tabulador de Costos.");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo crear el SKU.");
    }
  };

  const guardarFila = async (it: TabCompItem) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/subalmacenes/tabulador-componentes/${it.id}`, {
        method: "PUT",
        body: JSON.stringify({ costo_usd: Number(editCostos[it.id] || it.costo_usd) }),
      });
      setExito(`Costo de ${it.sku} actualizado.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar el costo.");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
          <Sliders className="w-6 h-6 text-[#E85A28]" />
          Tabulador de Costos de Componentes (Despiece)
        </h2>
        <p className="text-xs text-neutral-500">
          Exclusivo Dirección y Administración. Define el costo interno de valoración cuando se extraen o despachan componentes en Taller.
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

      {/* Tope máximo de despiece */}
      <div className="bg-white border border-neutral-200 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div>
          <p className="font-black text-[#191818]">Tope máximo de despiece por equipo</p>
          <p className="text-neutral-500">Evita que la extracción de piezas deje el costo remanente del equipo en negativo.</p>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="number"
            min="10"
            max="95"
            value={topePct}
            onChange={(e) => setTopePct(e.target.value)}
            className="w-20 px-2.5 py-1.5 rounded-xl border border-neutral-300 font-bold text-center tabular-nums"
          />
          <span className="font-bold">%</span>
          <button
            type="button"
            onClick={() => void guardarTope()}
            className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white font-bold cursor-pointer"
          >
            <Save className="w-3.5 h-3.5" />
            Guardar Tope
          </button>
        </div>
      </div>

      {/* Nuevo SKU */}
      <form onSubmit={crearSku} className="bg-white border border-neutral-200 rounded-2xl p-4 grid grid-cols-1 md:grid-cols-5 gap-2.5 text-xs">
        <input
          type="text"
          required
          value={sku}
          onChange={(e) => setSku(e.target.value)}
          placeholder="SKU (ej. BAT-DELL-5420)"
          className="px-3 py-2 rounded-xl border border-neutral-300 font-mono uppercase"
        />
        <select value={categoria} onChange={(e) => setCategoria(e.target.value)} className="px-3 py-2 rounded-xl border border-neutral-300 bg-white">
          <option value="RAM">RAM</option>
          <option value="DISCO">DISCO</option>
          <option value="CARGADOR">CARGADOR</option>
          <option value="BATERIA">BATERIA</option>
          <option value="PANTALLA">PANTALLA</option>
          <option value="TECLADO">TECLADO</option>
          <option value="OTRO">OTRO</option>
        </select>
        <input
          type="text"
          required
          value={nombre}
          onChange={(e) => setNombre(e.target.value)}
          placeholder="Nombre descriptivo"
          className="px-3 py-2 rounded-xl border border-neutral-300"
        />
        <input
          type="number"
          step="0.01"
          min="0.01"
          required
          value={costoUsd}
          onChange={(e) => setCostoUsd(e.target.value)}
          placeholder="Costo USD"
          className="px-3 py-2 rounded-xl border border-neutral-300 tabular-nums"
        />
        <button
          type="submit"
          className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white font-black cursor-pointer"
        >
          <Plus className="w-4 h-4" />
          Agregar SKU
        </button>
      </form>

      {/* Tabla */}
      <div className="bg-white border border-neutral-200 rounded-2xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-neutral-50 text-neutral-500 uppercase">
              <tr>
                <th className="px-4 py-2.5">SKU</th>
                <th className="px-4 py-2.5">Categoría</th>
                <th className="px-4 py-2.5">Nombre</th>
                <th className="px-4 py-2.5 text-right">Costo USD</th>
                <th className="px-4 py-2.5 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100 tabular-nums">
              {cargando ? (
                <tr><td colSpan={5} className="px-4 py-6 text-center text-neutral-400">Cargando...</td></tr>
              ) : (
                items.map((it) => (
                  <tr key={it.id} className="hover:bg-neutral-50">
                    <td className="px-4 py-2 font-mono font-bold text-[#191818]">{it.sku}</td>
                    <td className="px-4 py-2">{it.categoria}</td>
                    <td className="px-4 py-2">{it.nombre}</td>
                    <td className="px-4 py-2 text-right">
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        value={editCostos[it.id] ?? String(it.costo_usd)}
                        onChange={(e) => setEditCostos((prev) => ({ ...prev, [it.id]: e.target.value }))}
                        className="w-24 px-2 py-1 rounded-lg border border-neutral-300 text-right font-mono font-bold"
                      />
                    </td>
                    <td className="px-4 py-2 text-right">
                      <button
                        type="button"
                        onClick={() => void guardarFila(it)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#191818] hover:bg-neutral-800 text-white text-[11px] font-bold cursor-pointer"
                      >
                        <Save className="w-3 h-3 text-[#E85A28]" />
                        Guardar ({formatearUsd(Number(editCostos[it.id] || it.costo_usd))})
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
