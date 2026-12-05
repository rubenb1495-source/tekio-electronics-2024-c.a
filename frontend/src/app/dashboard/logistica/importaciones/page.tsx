"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Globe, Package, Search } from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface LoteImportacion {
  id: number;
  numero_compra: string;
  fecha: string;
  estado: string;
  descripcion_lote: string;
  cantidad_esperada: number;
  cantidad_recibida: number;
  proveedor?: string;
  subtotal_miami_usd?: number;
  gastos_envio_venezuela_usd?: number;
  primer_costo_unitario_est_usd?: number;
  equipos: Array<{
    id: number;
    serial: string;
    modelo: string;
    estado: string;
    primer_costo_usd?: number;
    costo_final_usd?: number;
  }>;
}

export default function PaginaImportacionesLotes() {
  const [lotes, setLotes] = useState<LoteImportacion[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<{ total: number; items: LoteImportacion[] }>(
        "/api/importaciones/lotes"
      );
      setLotes(resp.items || []);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudieron cargar los lotes de importación."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
            <Globe className="w-6 h-6 text-[#E85A28]" />
            Importaciones · Primer Costo → Costo Final → Trazabilidad
          </h2>
          <p className="text-sm text-neutral-500">
            Ciclo completo de lotes internacionales, recepción con desglose por serial y trazabilidad total.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Link
            href="/dashboard/logistica/compras"
            className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold"
          >
            <Package className="w-4 h-4" />
            Registrar / Recibir Lote
          </Link>
          <Link
            href="/dashboard/logistica/trazabilidad"
            className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl border border-neutral-200 bg-white hover:bg-neutral-50 text-[#191818] text-xs font-bold"
          >
            <Search className="w-4 h-4" />
            Trazabilidad por Serial
          </Link>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="bg-white rounded-2xl border border-neutral-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-neutral-100 animate-pulse" />
            ))}
          </div>
        ) : lotes.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Globe className="w-10 h-10 text-neutral-300 mx-auto" />
            <p className="text-sm font-semibold text-neutral-600">
              No hay lotes internacionales registrados todavía.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-xs uppercase text-neutral-500">
                <tr>
                  <th className="px-4 py-3">Lote / Fecha</th>
                  <th className="px-4 py-3">Descripción</th>
                  <th className="px-4 py-3 text-center">Equipos</th>
                  <th className="px-4 py-3 text-right">Subtotal Miami / Flete Vzla</th>
                  <th className="px-4 py-3 text-right">1er Costo Est.</th>
                  <th className="px-4 py-3 text-right">Acción</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {lotes.map((l) => (
                  <tr key={l.id} className="hover:bg-neutral-50">
                    <td className="px-4 py-3">
                      <p className="font-mono font-bold text-[#191818]">{l.numero_compra}</p>
                      <p className="text-xs text-neutral-500">{l.fecha} · {l.estado}</p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-[#191818]">{l.descripcion_lote}</p>
                      {l.proveedor && <p className="text-xs text-neutral-500">{l.proveedor}</p>}
                    </td>
                    <td className="px-4 py-3 text-center font-mono font-bold">
                      {l.cantidad_recibida} / {l.cantidad_esperada}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-xs tabular-nums">
                      {l.subtotal_miami_usd !== undefined ? (
                        <>
                          <p>{formatearUsd(l.subtotal_miami_usd)} Miami</p>
                          <p className="text-neutral-500">+{formatearUsd(l.gastos_envio_venezuela_usd || 0)} Vzla</p>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-black text-[#E85A28] tabular-nums">
                      {l.primer_costo_unitario_est_usd !== undefined
                        ? formatearUsd(l.primer_costo_unitario_est_usd)
                        : "—"}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        href="/dashboard/logistica/trazabilidad"
                        className="inline-flex items-center gap-1 text-xs font-bold text-[#E85A28] hover:underline"
                      >
                        Ver seriales
                        <ArrowRight className="w-3.5 h-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
