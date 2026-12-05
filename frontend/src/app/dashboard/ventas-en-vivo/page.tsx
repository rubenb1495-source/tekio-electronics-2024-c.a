"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Award,
  Download,
  Maximize2,
  Minimize2,
  RefreshCw,
  Settings2,
  Target,
  TrendingUp,
  Tv,
  Users,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, formatearUsd, obtenerToken, solicitarApi } from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface EquipoMeta {
  id: number;
  numero: number;
  nombre: string;
  sucursal: string;
  lider: string;
  meta_mensual_usd: number;
  vendido_mes_usd: number;
  cantidad_ventas_mes: number;
  avance_porcentaje: number;
  faltante_usd: number;
}

interface DashboardVivoResp {
  periodo: string;
  fecha_hoy: string;
  meta_global_usd: number;
  vendido_mes_usd: number;
  avance_global_porcentaje: number;
  faltante_global_usd: number;
  ventas_hoy_cantidad: number;
  ventas_hoy_usd: number;
  ventas_mes_cantidad: number;
  equipos: EquipoMeta[];
  ranking_asesores: Array<{
    asesor: string;
    cantidad_ventas: number;
    total_usd: number;
  }>;
  ultimas_ventas: Array<{
    id: number;
    numero_venta: string;
    fecha: string;
    sucursal: string;
    asesor: string;
    cliente: string;
    total_promo_usd: number;
    estado: string;
  }>;
}

export default function PaginaVentasEnVivo() {
  const { usuario } = usarSesion();
  const [datos, setDatos] = useState<DashboardVivoResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ultimaAct, setUltimaAct] = useState<string>("");
  const [modoTv, setModoTv] = useState(false);
  const [modalMetas, setModalMetas] = useState(false);
  const [metasEdit, setMetasEdit] = useState<Array<{ id: number; nombre: string; meta_mensual_usd: string }>>([]);
  const [guardandoMetas, setGuardandoMetas] = useState(false);

  const puedeExportar = Boolean(
    usuario &&
      ["DIRECCION", "ADMINISTRACION", "LIDER_VENTAS"].includes(usuario.rol)
  );
  const puedeEditarMetas = Boolean(
    usuario && ["DIRECCION", "ADMINISTRACION", "LIDER_VENTAS"].includes(usuario.rol)
  );

  const abrirModalMetas = () => {
    if (!datos) return;
    setMetasEdit(
      datos.equipos.map((eq) => ({
        id: eq.id,
        nombre: eq.nombre,
        meta_mensual_usd: String(eq.meta_mensual_usd),
      }))
    );
    setModalMetas(true);
  };

  const guardarMetas = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardandoMetas(true);
    setError(null);
    try {
      await solicitarApi("/api/ventas/equipos-metas", {
        method: "PUT",
        body: JSON.stringify({
          equipos: metasEdit.map((m) => ({
            id: m.id,
            nombre: m.nombre.trim(),
            meta_mensual_usd: Number(m.meta_mensual_usd) || 0,
          })),
        }),
      });
      setModalMetas(false);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudieron actualizar las metas."
      );
    } finally {
      setGuardandoMetas(false);
    }
  };

  const cargar = useCallback(async () => {
    setError(null);
    try {
      const resp = await solicitarApi<DashboardVivoResp>("/api/ventas/dashboard-vivo");
      setDatos(resp);
      setUltimaAct(new Date().toLocaleTimeString("es-VE"));
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo cargar el tablero en vivo."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
    const timer = setInterval(() => void cargar(), 30000);
    return () => clearInterval(timer);
  }, [cargar]);

  usarAutoRefresco(cargar);

  const descargarExcel = async () => {
    const token = obtenerToken();
    const apiBase = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
    const resp = await fetch(`${apiBase}/api/ventas/reporte-excel`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) return;
    const blob = await resp.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `reporte_ventas_tekio_${datos?.periodo || "mes"}.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  return (
    <div
      className={
        modoTv
          ? "fixed inset-0 z-50 overflow-y-auto bg-[#F6F6F6] p-6 space-y-6"
          : "space-y-6"
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-4 bg-white rounded-2xl border border-neutral-200 p-5">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30 flex items-center justify-center text-[#E85A28]">
            <Tv className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-2xl font-black text-[#191818]">
              Ventas en Vivo · Metas y Equipos
            </h2>
            <p className="text-xs text-neutral-500">
              Periodo {datos?.periodo || "—"} · Actualización automática cada 30s
              {ultimaAct ? ` · Última lectura: ${ultimaAct}` : ""}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setModoTv((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#E85A28]/40 bg-[#FDF0EB] hover:bg-[#FCE3D9] text-xs font-bold text-[#E85A28] cursor-pointer"
          >
            {modoTv ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
            {modoTv ? "Salir Modo TV" : "Modo TV"}
          </button>
          {puedeEditarMetas && datos && (
            <button
              type="button"
              onClick={abrirModalMetas}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-200 bg-white hover:bg-neutral-50 text-xs font-bold text-[#191818] cursor-pointer"
            >
              <Settings2 className="w-3.5 h-3.5 text-[#E85A28]" />
              Configurar Metas
            </button>
          )}
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-200 bg-white hover:bg-neutral-50 text-xs font-bold text-[#191818] cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Actualizar
          </button>
          {puedeExportar && (
            <button
              type="button"
              onClick={() => void descargarExcel()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              Exportar Excel (.xlsx)
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          {error}
        </div>
      )}

      {cargando && !datos ? (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-28 rounded-2xl bg-white border border-neutral-200 animate-pulse" />
          ))}
        </div>
      ) : datos ? (
        <>
          {/* KPIs globales */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-white rounded-2xl border border-neutral-200 p-5">
              <p className="text-xs font-bold uppercase text-neutral-500 flex items-center gap-1.5">
                <Target className="w-3.5 h-3.5 text-[#E85A28]" />
                Meta Global Mensual
              </p>
              <p className="text-3xl font-black text-[#191818] mt-1 tabular-nums">
                {formatearUsd(datos.meta_global_usd)}
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-neutral-200 p-5">
              <p className="text-xs font-bold uppercase text-neutral-500 flex items-center gap-1.5">
                <TrendingUp className="w-3.5 h-3.5 text-emerald-600" />
                Vendido del Mes
              </p>
              <p className="text-3xl font-black text-[#E85A28] mt-1 tabular-nums">
                {formatearUsd(datos.vendido_mes_usd)}
              </p>
              <p className="text-xs font-semibold text-neutral-500 mt-1">
                {datos.avance_global_porcentaje.toFixed(1)}% de la meta ({datos.ventas_mes_cantidad} notas)
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-neutral-200 p-5">
              <p className="text-xs font-bold uppercase text-neutral-500">
                Ventas de Hoy ({datos.fecha_hoy})
              </p>
              <p className="text-3xl font-black text-emerald-700 mt-1 tabular-nums">
                {formatearUsd(datos.ventas_hoy_usd)}
              </p>
              <p className="text-xs font-semibold text-neutral-500 mt-1">
                {datos.ventas_hoy_cantidad} notas emitidas hoy
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-neutral-200 p-5">
              <p className="text-xs font-bold uppercase text-neutral-500">
                Faltante para Meta
              </p>
              <p className="text-3xl font-black text-[#191818] mt-1 tabular-nums">
                {formatearUsd(datos.faltante_global_usd)}
              </p>
            </div>
          </div>

          {/* 2 Equipos de Ventas */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {datos.equipos.map((eq) => (
              <div
                key={eq.id}
                className="bg-white rounded-2xl border border-neutral-200 p-5 space-y-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h3 className="text-lg font-black text-[#191818] flex items-center gap-2">
                      <Users className="w-4 h-4 text-[#E85A28]" />
                      {eq.nombre}
                    </h3>
                    <p className="text-xs text-neutral-500">
                      Sede: {eq.sucursal} · Líder: {eq.lider}
                    </p>
                  </div>
                  <span className="px-3 py-1 rounded-full bg-[#FDF0EB] text-[#E85A28] text-xs font-black tabular-nums">
                    {eq.avance_porcentaje.toFixed(1)}%
                  </span>
                </div>

                <div className="w-full h-3 rounded-full bg-[#F6F6F6] overflow-hidden border border-neutral-200">
                  <div
                    className="h-full bg-[#E85A28] rounded-full transition-all"
                    style={{ width: `${Math.min(100, Math.max(0, eq.avance_porcentaje))}%` }}
                  />
                </div>

                <div className="flex items-center justify-between text-xs font-semibold text-neutral-600 tabular-nums">
                  <span>Vendido: <strong className="text-[#191818]">{formatearUsd(eq.vendido_mes_usd)}</strong></span>
                  <span>Meta: <strong className="text-[#191818]">{formatearUsd(eq.meta_mensual_usd)}</strong></span>
                  <span>Notas: <strong className="text-[#191818]">{eq.cantidad_ventas_mes}</strong></span>
                </div>
              </div>
            ))}
          </div>

          {/* Ranking y últimas ventas */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <div className="lg:col-span-5 bg-white rounded-2xl border border-neutral-200 p-5 space-y-3">
              <h3 className="text-sm font-black uppercase tracking-wide text-[#191818] flex items-center gap-2">
                <Award className="w-4 h-4 text-[#E85A28]" />
                Ranking de Asesores
              </h3>
              {datos.ranking_asesores.length === 0 ? (
                <p className="text-xs text-neutral-500 py-4">Sin ventas registradas en este periodo.</p>
              ) : (
                <div className="divide-y divide-neutral-100">
                  {datos.ranking_asesores.map((r, i) => (
                    <div key={r.asesor} className="py-2.5 flex items-center justify-between text-sm">
                      <div className="flex items-center gap-2.5">
                        <span className="w-6 h-6 rounded-full bg-[#F6F6F6] text-xs font-black text-[#191818] flex items-center justify-center">
                          {i + 1}
                        </span>
                        <span className="font-bold text-[#191818]">{r.asesor}</span>
                      </div>
                      <div className="text-right tabular-nums">
                        <p className="font-black text-[#E85A28]">{formatearUsd(r.total_usd)}</p>
                        <p className="text-[11px] text-neutral-500">{r.cantidad_ventas} ventas</p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="lg:col-span-7 bg-white rounded-2xl border border-neutral-200 p-5 space-y-3">
              <h3 className="text-sm font-black uppercase tracking-wide text-[#191818]">
                Últimas Ventas en Tiempo Real
              </h3>
              {datos.ultimas_ventas.length === 0 ? (
                <p className="text-xs text-neutral-500 py-4">Aún no hay ventas emitidas en este periodo.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-[#F6F6F6] text-neutral-500 uppercase">
                      <tr>
                        <th className="px-3 py-2">Nota</th>
                        <th className="px-3 py-2">Sucursal</th>
                        <th className="px-3 py-2">Asesor</th>
                        <th className="px-3 py-2 text-right">Monto USD</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-neutral-100">
                      {datos.ultimas_ventas.map((v) => (
                        <tr key={v.id}>
                          <td className="px-3 py-2 font-mono font-bold text-[#191818]">{v.numero_venta}</td>
                          <td className="px-3 py-2 text-neutral-600">{v.sucursal}</td>
                          <td className="px-3 py-2 text-neutral-700 font-medium">{v.asesor}</td>
                          <td className="px-3 py-2 text-right font-mono font-black text-[#E85A28]">
                            {formatearUsd(v.total_promo_usd)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      ) : null}

      {/* Modal Configurar Equipos y Metas */}
      {modalMetas && (
        <div className="fixed inset-0 z-[60] bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-neutral-200 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-black text-[#191818]">
                Configurar Equipos y Metas Mensuales
              </h3>
              <button
                type="button"
                onClick={() => setModalMetas(false)}
                className="p-1 rounded-lg text-neutral-500 hover:bg-neutral-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarMetas} className="space-y-3">
              {metasEdit.map((m, idx) => (
                <div key={m.id} className="p-3 rounded-xl bg-[#F6F6F6] border border-neutral-200 space-y-2">
                  <div>
                    <label className="block text-[11px] font-bold text-neutral-600 mb-1">
                      Nombre del Equipo #{idx + 1}
                    </label>
                    <input
                      type="text"
                      required
                      value={m.nombre}
                      onChange={(e) => {
                        const copia = [...metasEdit];
                        copia[idx] = { ...m, nombre: e.target.value };
                        setMetasEdit(copia);
                      }}
                      className="w-full px-3 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs font-semibold"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold text-neutral-600 mb-1">
                      Meta mensual (USD)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      required
                      value={m.meta_mensual_usd}
                      onChange={(e) => {
                        const copia = [...metasEdit];
                        copia[idx] = { ...m, meta_mensual_usd: e.target.value };
                        setMetasEdit(copia);
                      }}
                      className="w-full px-3 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs font-mono tabular-nums"
                    />
                  </div>
                </div>
              ))}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalMetas(false)}
                  className="px-4 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoMetas}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
                >
                  {guardandoMetas ? "Guardando..." : "Guardar Metas"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
