"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Boxes,
  CheckCircle2,
  Cpu,
  History,
  RefreshCw,
  Search,
  Wrench,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface EquipoSubAlmacen {
  id: number;
  serial: string;
  marca: string;
  modelo: string;
  configuracion: string;
  ram_detectada: string;
  disco_detectado: string;
  incluye_cargador: boolean;
  estado: string;
  sub_almacen: string;
  ubicacion_nombre: string;
  precio_promo_usd: number;
  costo_final_usd: number | null;
  puede_extraer: boolean;
}

interface ComponenteStock {
  articulo_id: number;
  sku: string;
  descripcion: string;
  categoria: string;
  stock_deposito: number;
  costo_tabulador_usd: number | null;
  valor_total_usd: number | null;
}

interface ResumenSubAlmacenes {
  deposito: { id: number; nombre: string };
  tope_despiece_pct: number;
  conteos: Record<string, number>;
  valores_usd: Record<string, number> | null;
  equipos: EquipoSubAlmacen[];
  componentes: ComponenteStock[];
}

interface TabuladorCompItem {
  id: number;
  sku: string;
  categoria: string;
  nombre: string;
  costo_usd: number | null;
  activo: boolean;
}

interface PreviewDespiece {
  costo_equipo_actual_usd: number | null;
  tope_despiece_pct: number;
  aplico_tope: boolean;
  total_extraido_usd: number | null;
  costo_equipo_resultante_usd: number | null;
}

interface HojaVidaResp {
  equipo: EquipoSubAlmacen;
  historial: {
    id: number;
    fecha: string | null;
    evento: string;
    descripcion: string;
    sku_componente: string | null;
    cantidad: number;
    monto_delta_usd: number | null;
    costo_resultante_usd: number | null;
    sub_almacen_destino: string | null;
    referencia: string;
    usuario: string;
  }[];
}

const SUBS = [
  { id: "PRODUCTO_TERMINADO", label: "Producto Terminado (LISTO)", color: "border-emerald-300 bg-emerald-50/70 text-emerald-900" },
  { id: "PREPARACION", label: "Preparación / Taller", color: "border-amber-300 bg-amber-50/70 text-amber-900" },
  { id: "INCIDENCIAS", label: "Incidencias / Hospital", color: "border-orange-300 bg-orange-50/70 text-orange-900" },
  { id: "CEMENTERIO", label: "Cementerio (Donantes)", color: "border-red-300 bg-red-50/70 text-red-900" },
  { id: "COMPONENTES", label: "Stock Componentes", color: "border-sky-300 bg-sky-50/70 text-sky-900" },
] as const;

export default function PaginaSubAlmacenes() {
  const { usuario } = usarSesion();
  const esAdmin = usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";

  const [resumen, setResumen] = useState<ResumenSubAlmacenes | null>(null);
  const [tabulador, setTabulador] = useState<TabuladorCompItem[]>([]);
  const [subActivo, setSubActivo] = useState<string>("TODOS");
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal extracción / despiece
  const [eqExtraer, setEqExtraer] = useState<EquipoSubAlmacen | null>(null);
  const [skuSel, setSkuSel] = useState("");
  const [cantidadExt, setCantidadExt] = useState("1");
  const [costoCustom, setCostoCustom] = useState("");
  const [nuevoEstado, setNuevoEstado] = useState("POR_PREPARAR");
  const [motivoExt, setMotivoExt] = useState("");
  const [preview, setPreview] = useState<PreviewDespiece | null>(null);
  const [procesandoExt, setProcesandoExt] = useState(false);

  // Modal Hoja de Vida
  const [hojaVida, setHojaVida] = useState<HojaVidaResp | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (subActivo !== "TODOS" && subActivo !== "COMPONENTES") qs.set("sub_almacen", subActivo);
      if (busqueda.trim()) qs.set("q", busqueda.trim());
      const [respRes, respTab] = await Promise.all([
        solicitarApi<ResumenSubAlmacenes>(`/api/subalmacenes/resumen?${qs.toString()}`),
        solicitarApi<{ items: TabuladorCompItem[] }>("/api/subalmacenes/tabulador-componentes?solo_activos=true"),
      ]);
      setResumen(respRes);
      setTabulador(respTab.items);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar Sub-almacenes.");
    } finally {
      setCargando(false);
    }
  }, [subActivo, busqueda]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, { deshabilitado: Boolean(eqExtraer) });

  useEffect(() => {
    if (!eqExtraer || !skuSel) {
      setPreview(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await solicitarApi<PreviewDespiece>("/api/subalmacenes/despiece-preview", {
          method: "POST",
          body: JSON.stringify({
            equipo_id: eqExtraer.id,
            piezas: [
              {
                sku: skuSel,
                cantidad: Math.max(1, Number(cantidadExt) || 1),
                costo_unitario_usd: esAdmin && Number(costoCustom) > 0 ? Number(costoCustom) : null,
              },
            ],
          }),
        });
        setPreview(res);
      } catch {
        setPreview(null);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [eqExtraer, skuSel, cantidadExt, costoCustom, esAdmin]);

  const abrirModalExtraer = (eq: EquipoSubAlmacen) => {
    setEqExtraer(eq);
    setSkuSel(tabulador[0]?.sku || "");
    setCantidadExt("1");
    setCostoCustom("");
    setNuevoEstado(eq.estado === "LISTO" ? "POR_PREPARAR" : eq.estado);
    setMotivoExt("");
    setPreview(null);
    setError(null);
  };

  const confirmarExtraccion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!eqExtraer || !skuSel) return;
    setProcesandoExt(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        serial: string;
        sku: string;
        estado_nuevo: string;
        stock_componente_deposito: number;
      }>(`/api/taller/equipos/${eqExtraer.id}/extraer-componente`, {
        method: "POST",
        body: JSON.stringify({
          sku: skuSel,
          cantidad: Math.max(1, Number(cantidadExt) || 1),
          costo_personalizado_usd: esAdmin && Number(costoCustom) > 0 ? Number(costoCustom) : null,
          nuevo_estado_equipo: nuevoEstado,
          motivo: motivoExt.trim(),
        }),
      });
      setExito(
        `Extraído ${res.sku} de ${res.serial}. Equipo ahora en ${res.estado_nuevo} y stock en Depósito: ${res.stock_componente_deposito}.`
      );
      setEqExtraer(null);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo extraer el componente.");
    } finally {
      setProcesandoExt(false);
    }
  };

  const abrirHojaVida = async (id: number) => {
    try {
      const res = await solicitarApi<HojaVidaResp>(`/api/subalmacenes/equipos/${id}/hoja-vida`);
      setHojaVida(res);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la hoja de vida.");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
            <Boxes className="w-6 h-6 text-[#E85A28]" />
            Sub-Almacenes de Taller y Despiece
          </h2>
          <p className="text-xs text-neutral-500">
            Control por sub-almacén y extracción de componentes (incluye equipos LISTO, taller, incidencias y cementerio) con partida doble 1.1.05 ↔ 1.1.04.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void cargar()}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
          Actualizar
        </button>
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

      {/* 5 Tarjetas de Sub-Almacenes */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        {SUBS.map((s) => {
          const activo = subActivo === s.id;
          const cnt = resumen?.conteos?.[s.id] ?? 0;
          const val = resumen?.valores_usd?.[s.id];
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => setSubActivo(activo ? "TODOS" : s.id)}
              className={`p-4 rounded-2xl border-2 text-left transition cursor-pointer ${s.color} ${
                activo ? "ring-2 ring-[#E85A28] shadow-sm" : "opacity-90 hover:opacity-100"
              }`}
            >
              <p className="text-[11px] font-black uppercase tracking-wide">{s.label}</p>
              <p className="text-2xl font-black mt-1 tabular-nums">{cnt}</p>
              {esAdmin && val !== undefined && (
                <p className="text-[11px] font-bold mt-0.5 opacity-80 tabular-nums">
                  Valor: {formatearUsd(val)}
                </p>
              )}
            </button>
          );
        })}
      </div>

      {/* Buscador */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative flex-1 min-w-[240px] max-w-md">
          <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-2.5" />
          <input
            type="text"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            placeholder="Buscar por serial, marca o modelo..."
            className="w-full pl-9 pr-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
          />
        </div>
        {subActivo !== "TODOS" && (
          <button
            type="button"
            onClick={() => setSubActivo("TODOS")}
            className="text-xs font-bold text-[#E85A28] hover:underline cursor-pointer"
          >
            Ver todos los sub-almacenes
          </button>
        )}
      </div>

      {subActivo === "COMPONENTES" ? (
        <div className="bg-white border border-neutral-200 rounded-2xl overflow-hidden">
          <div className="px-4 py-3 border-b border-neutral-200 flex items-center justify-between">
            <h3 className="text-sm font-black text-[#191818] flex items-center gap-2">
              <Cpu className="w-4 h-4 text-[#E85A28]" />
              Stock de Componentes en {resumen?.deposito.nombre || "Depósito"}
            </h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-neutral-50 text-neutral-500 uppercase">
                <tr>
                  <th className="px-4 py-2.5">SKU</th>
                  <th className="px-4 py-2.5">Descripción</th>
                  <th className="px-4 py-2.5">Categoría</th>
                  <th className="px-4 py-2.5 text-right">Stock</th>
                  {esAdmin && <th className="px-4 py-2.5 text-right">Costo Tab.</th>}
                  {esAdmin && <th className="px-4 py-2.5 text-right">Valor Total</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100 tabular-nums">
                {(resumen?.componentes || []).map((c) => (
                  <tr key={c.articulo_id} className="hover:bg-neutral-50">
                    <td className="px-4 py-2.5 font-mono font-bold text-[#191818]">{c.sku}</td>
                    <td className="px-4 py-2.5">{c.descripcion}</td>
                    <td className="px-4 py-2.5">{c.categoria}</td>
                    <td className="px-4 py-2.5 text-right font-black text-sky-700">{c.stock_deposito}</td>
                    {esAdmin && (
                      <td className="px-4 py-2.5 text-right">
                        {c.costo_tabulador_usd !== null ? formatearUsd(c.costo_tabulador_usd) : "—"}
                      </td>
                    )}
                    {esAdmin && (
                      <td className="px-4 py-2.5 text-right font-bold">
                        {c.valor_total_usd !== null ? formatearUsd(c.valor_total_usd) : "—"}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="bg-white border border-neutral-200 rounded-2xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-neutral-50 text-neutral-500 uppercase">
                <tr>
                  <th className="px-4 py-2.5">Serial</th>
                  <th className="px-4 py-2.5">Equipo</th>
                  <th className="px-4 py-2.5">Sub-Almacén / Estado</th>
                  <th className="px-4 py-2.5">Ubicación</th>
                  {esAdmin && <th className="px-4 py-2.5 text-right">Costo Final</th>}
                  <th className="px-4 py-2.5 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100 tabular-nums">
                {(resumen?.equipos || []).map((eq) => (
                  <tr key={eq.id} className="hover:bg-neutral-50">
                    <td className="px-4 py-2.5 font-mono font-bold text-[#191818]">{eq.serial}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-bold text-[#191818]">
                        {eq.marca} {eq.modelo}
                      </div>
                      <div className="text-[11px] text-neutral-500">
                        {eq.ram_detectada || eq.configuracion || "Sin ficha"} {eq.disco_detectado ? `· ${eq.disco_detectado}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-2.5">
                      <span className="px-2 py-0.5 rounded-full bg-neutral-100 text-neutral-800 text-[10px] font-black">
                        {eq.sub_almacen}
                      </span>
                      <span className="ml-1.5 text-[10px] font-bold text-neutral-500">({eq.estado})</span>
                    </td>
                    <td className="px-4 py-2.5 text-neutral-600">{eq.ubicacion_nombre}</td>
                    {esAdmin && (
                      <td className="px-4 py-2.5 text-right font-bold">
                        {eq.costo_final_usd !== null ? formatearUsd(eq.costo_final_usd) : "—"}
                      </td>
                    )}
                    <td className="px-4 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {eq.puede_extraer && (
                          <button
                            type="button"
                            onClick={() => abrirModalExtraer(eq)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-[11px] font-bold cursor-pointer"
                          >
                            <Wrench className="w-3 h-3" />
                            Extraer Pieza
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void abrirHojaVida(eq.id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-neutral-300 bg-white hover:bg-neutral-100 text-[11px] font-bold text-neutral-700 cursor-pointer"
                        >
                          <History className="w-3 h-3" />
                          Hoja de Vida
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Modal Extraer Componente */}
      {eqExtraer && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <form
            onSubmit={confirmarExtraccion}
            className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4 text-xs"
          >
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-black text-[#191818]">
                  Extraer Componente / Despiece
                </h3>
                <p className="text-neutral-500">
                  {eqExtraer.serial} · {eqExtraer.marca} {eqExtraer.modelo} (Estado actual: <strong>{eqExtraer.estado}</strong>)
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEqExtraer(null)}
                className="p-1 rounded-lg hover:bg-neutral-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="sm:col-span-2">
                <label className="block font-bold text-neutral-700 mb-1">Componente a extraer (SKU) *</label>
                <select
                  required
                  value={skuSel}
                  onChange={(e) => setSkuSel(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                >
                  {tabulador.map((t) => (
                    <option key={t.sku} value={t.sku}>
                      {t.sku} · {t.nombre} {esAdmin && t.costo_usd !== null ? `($${t.costo_usd.toFixed(2)})` : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold text-neutral-700 mb-1">Cantidad *</label>
                <input
                  type="number"
                  min="1"
                  max="10"
                  required
                  value={cantidadExt}
                  onChange={(e) => setCantidadExt(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white tabular-nums"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-bold text-neutral-700 mb-1">Nuevo estado del equipo origen *</label>
                <select
                  value={nuevoEstado}
                  onChange={(e) => setNuevoEstado(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-semibold"
                >
                  <option value="POR_PREPARAR">POR_PREPARAR (Taller)</option>
                  <option value="POR_INCIDENCIA">POR_INCIDENCIA (Incidencias)</option>
                  <option value="CEMENTERIO">CEMENTERIO (Donante)</option>
                </select>
                {eqExtraer.estado === "LISTO" && (
                  <p className="text-[10px] text-[#E85A28] font-bold mt-1">
                    Al retirar piezas de un equipo LISTO, sale de venta automáticamente.
                  </p>
                )}
              </div>
              {esAdmin && (
                <div>
                  <label className="block font-bold text-neutral-700 mb-1">Costo personalizado USD (opcional)</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={costoCustom}
                    onChange={(e) => setCostoCustom(e.target.value)}
                    placeholder="Usa tabulador"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white tabular-nums"
                  />
                </div>
              )}
            </div>

            {esAdmin && preview && preview.costo_equipo_actual_usd !== null && (
              <div className="p-3 rounded-xl bg-orange-50 border border-orange-200 space-y-1 tabular-nums">
                <p className="font-black text-[#191818]">Vista Previa Contable (1.1.05 ↔ 1.1.04)</p>
                <div className="flex flex-wrap gap-4">
                  <span>Costo actual: <strong>{formatearUsd(preview.costo_equipo_actual_usd)}</strong></span>
                  <span>Extraído a stock: <strong className="text-emerald-700">+{formatearUsd(preview.total_extraido_usd || 0)}</strong></span>
                  <span>Nuevo costo equipo: <strong className="text-[#E85A28]">{formatearUsd(preview.costo_equipo_resultante_usd || 0)}</strong></span>
                </div>
                {preview.aplico_tope && (
                  <p className="text-[11px] text-amber-800 font-bold">
                    Se aplicó el tope máximo de despiece ({Math.round(preview.tope_despiece_pct * 100)}%) para proteger el remanente.
                  </p>
                )}
              </div>
            )}

            <div>
              <label className="block font-bold text-neutral-700 mb-1">Motivo / Observación</label>
              <input
                type="text"
                value={motivoExt}
                onChange={(e) => setMotivoExt(e.target.value)}
                placeholder="Ej: Se retiró SSD 256GB para urgencia en tienda..."
                className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEqExtraer(null)}
                className="px-4 py-2 rounded-xl border border-neutral-300 font-bold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={procesandoExt}
                className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white font-black cursor-pointer disabled:opacity-50"
              >
                {procesandoExt ? "Extrayendo..." : "Confirmar Extracción"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal Hoja de Vida */}
      {hojaVida && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 text-xs max-h-[85vh] overflow-y-auto">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-black text-[#191818]">
                  Hoja de Vida · {hojaVida.equipo.serial}
                </h3>
                <p className="text-neutral-500">
                  {hojaVida.equipo.marca} {hojaVida.equipo.modelo} · {hojaVida.equipo.sub_almacen} ({hojaVida.equipo.estado})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setHojaVida(null)}
                className="p-1 rounded-lg hover:bg-neutral-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {hojaVida.historial.length === 0 ? (
              <p className="text-neutral-500 py-6 text-center">Sin eventos de costo/despiece registrados aún para este serial.</p>
            ) : (
              <div className="divide-y divide-neutral-100">
                {hojaVida.historial.map((h) => (
                  <div key={h.id} className="py-2.5 flex items-start justify-between gap-3">
                    <div>
                      <span className="px-2 py-0.5 rounded bg-neutral-100 font-black text-[10px]">{h.evento}</span>
                      <span className="ml-2 text-neutral-500">{h.fecha?.slice(0, 16).replace("T", " ")} · {h.usuario}</span>
                      <p className="mt-1 font-semibold text-[#191818]">{h.descripcion}</p>
                    </div>
                    {esAdmin && h.monto_delta_usd !== null && (
                      <div className="text-right tabular-nums shrink-0">
                        <div className={`font-black ${h.monto_delta_usd < 0 ? "text-red-600" : "text-emerald-700"}`}>
                          {h.monto_delta_usd >= 0 ? "+" : ""}{formatearUsd(h.monto_delta_usd)}
                        </div>
                        <div className="text-[10px] text-neutral-500">
                          Saldo: {formatearUsd(h.costo_resultante_usd || 0)}
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
