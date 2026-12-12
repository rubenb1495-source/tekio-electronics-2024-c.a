"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Award,
  BarChart3,
  ClipboardList,
  DollarSign,
  FileSpreadsheet,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
  Wrench,
} from "lucide-react";
import VistaCierreDiarioComercial from "@/components/lider/VistaCierreDiarioComercial";
import VistaDemandaSinStock from "@/components/lider/VistaDemandaSinStock";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
type TabLider =
  | "seguimiento"
  | "comisiones"
  | "cierre-diario"
  | "mas-vendidos"
  | "demanda";

interface ResumenSeguimientoResp {
  fecha_hoy: string;
  ventas_hoy_cantidad: number;
  ventas_hoy_usd: number;
  ventas_mes_cantidad: number;
  ventas_mes_usd: number;
  garantias_pendientes: number;
  garantias_entregadas: number;
  servicios_pendientes: number;
  servicios_entregados: number;
  demandas_sin_stock_mes: number;
  sucursales: Array<{ id: number; nombre: string; tipo: string }>;
  asesores: Array<{ id: number; nombre: string; rol: string; sucursal_id: number | null; equipo_venta_id: number | null }>;
  equipos_venta: Array<{ id: number; nombre: string; sucursal_id: number | null; meta_mensual_usd: number }>;
}

interface VentaItem {
  id: number;
  numero_venta: string;
  fecha: string;
  sucursal: string;
  asesor: string;
  cliente: string;
  origen_venta: string;
  tipo_entrega: string;
  estado: string;
  total_promo_usd: number;
  detalles: Array<{ descripcion: string; serial?: string | null; cantidad: number }>;
  pagos: Array<{ instrumento: string; usd_real: number }>;
}

interface CasoItem {
  id: number;
  numero_caso: string;
  tipo: string;
  sucursal: string;
  cliente: string;
  descripcion_equipo: string;
  serial_o_codigo: string;
  falla_reportada: string;
  tecnico: string | null;
  estado: string;
  es_venta_historica?: boolean;
  fecha_ingreso: string;
}

interface ComisionesLiderResp {
  desde: string;
  hasta: string;
  origen_filtro: string;
  origenes_disponibles: string[];
  totales: {
    cantidad_ventas: number;
    monto_total_usd: number;
    comision_acumulada_usd: number;
    comision_liquidada_usd: number;
    comision_pendiente_usd: number;
    ventas_lead: number;
    ventas_pasillo: number;
    ventas_otros: number;
  };
  resumen_asesores: Array<{
    asesor_id: number;
    asesor_nombre: string;
    sucursal: string;
    equipo_venta: string;
    porcentaje_aplicado: number;
    cantidad_ventas: number;
    monto_total_usd: number;
    ventas_lead: number;
    ventas_pasillo: number;
    ventas_otros: number;
    comision_acumulada_usd: number;
    comision_liquidada_usd: number;
    comision_pendiente_usd: number;
  }>;
  detalle: Array<{
    venta_id: number;
    numero_venta: string;
    fecha: string;
    sucursal: string;
    asesor_nombre: string;
    cliente: string;
    equipo: string;
    origen_venta: string;
    base_promo_usd: number;
    porcentaje_comision: number;
    comision_usd: number;
    estado_liquidacion: string;
  }>;
}

interface MasVendidosResp {
  desde: string;
  hasta: string;
  sucursal_filtro: string;
  total_unidades: number;
  total_facturado_usd: number;
  productos_sin_stock_en_ranking: number;
  productos_stock_bajo_en_ranking: number;
  items: Array<{
    ranking: number;
    tipo: string;
    producto_modelo: string;
    configuracion_o_sku: string;
    unidades_vendidas: number;
    participacion_pct: number;
    total_facturado_usd: number;
    stock_actual: number | null;
    alerta_stock: "SIN_STOCK" | "STOCK_BAJO" | "OK" | "NA";
  }>;
}

function primerDiaMesCaracas(): string {
  const hoy = fechaHoyCaracas();
  return `${hoy.slice(0, 7)}-01`;
}

export default function PaginaPanelLider() {
  const [tab, setTab] = useState<TabLider>("seguimiento");
  const [resumen, setResumen] = useState<ResumenSeguimientoResp | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Seguimiento Global
  const [subSeg, setSubSeg] = useState<"ventas" | "garantias" | "servicios">("ventas");
  const [segSucursalId, setSegSucursalId] = useState("");
  const [grupoCaso, setGrupoCaso] = useState<"PENDIENTES" | "ENTREGADOS" | "">("PENDIENTES");
  const [ventasList, setVentasList] = useState<VentaItem[]>([]);
  const [casosList, setCasosList] = useState<CasoItem[]>([]);
  const [cargandoSeg, setCargandoSeg] = useState(false);

  // Comisiones
  const [comDesde, setComDesde] = useState(primerDiaMesCaracas());
  const [comHasta, setComHasta] = useState(fechaHoyCaracas());
  const [comAsesorId, setComAsesorId] = useState("");
  const [comSucursalId, setComSucursalId] = useState("");
  const [comEquipoId, setComEquipoId] = useState("");
  const [comOrigen, setComOrigen] = useState("TODOS");
  const [comDatos, setComDatos] = useState<ComisionesLiderResp | null>(null);
  const [cargandoCom, setCargandoCom] = useState(false);

  // Más vendidos
  const [mvDesde, setMvDesde] = useState(primerDiaMesCaracas());
  const [mvHasta, setMvHasta] = useState(fechaHoyCaracas());
  const [mvSucursal, setMvSucursal] = useState("");
  const [mvDatos, setMvDatos] = useState<MasVendidosResp | null>(null);
  const [cargandoMv, setCargandoMv] = useState(false);

  const cargarResumen = useCallback(async () => {
    try {
      const resp = await solicitarApi<ResumenSeguimientoResp>(
        "/api/ventas/lider/resumen-seguimiento"
      );
      setResumen(resp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el resumen.");
    }
  }, []);

  const cargarSeguimiento = useCallback(async () => {
    setCargandoSeg(true);
    setError(null);
    try {
      if (subSeg === "ventas") {
        const p = new URLSearchParams();
        if (segSucursalId) p.set("sucursal_id", segSucursalId);
        p.set("limite", "150");
        const resp = await solicitarApi<VentaItem[]>(`/api/ventas?${p.toString()}`);
        setVentasList(resp);
      } else {
        const p = new URLSearchParams();
        p.set("tipo", subSeg === "garantias" ? "GARANTIA" : "SERVICIO");
        if (segSucursalId) p.set("sucursal_id", segSucursalId);
        if (grupoCaso) p.set("grupo_estado", grupoCaso);
        const resp = await solicitarApi<CasoItem[]>(`/api/taller/casos?${p.toString()}`);
        setCasosList(resp);
      }
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el seguimiento.");
    } finally {
      setCargandoSeg(false);
    }
  }, [subSeg, segSucursalId, grupoCaso]);

  const cargarComisiones = useCallback(async () => {
    setCargandoCom(true);
    setError(null);
    try {
      const p = new URLSearchParams();
      if (comDesde) p.set("desde", comDesde);
      if (comHasta) p.set("hasta", comHasta);
      if (comAsesorId) p.set("asesor_id", comAsesorId);
      if (comSucursalId) p.set("sucursal_id", comSucursalId);
      if (comEquipoId) p.set("equipo_venta_id", comEquipoId);
      if (comOrigen && comOrigen !== "TODOS") p.set("origen_venta", comOrigen);
      const resp = await solicitarApi<ComisionesLiderResp>(
        `/api/ventas/lider/comisiones?${p.toString()}`
      );
      setComDatos(resp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron cargar las comisiones.");
    } finally {
      setCargandoCom(false);
    }
  }, [comDesde, comHasta, comAsesorId, comSucursalId, comEquipoId, comOrigen]);

  const cargarMasVendidos = useCallback(async () => {
    setCargandoMv(true);
    setError(null);
    try {
      const p = new URLSearchParams();
      if (mvDesde) p.set("desde", mvDesde);
      if (mvHasta) p.set("hasta", mvHasta);
      if (mvSucursal) p.set("sucursal", mvSucursal);
      const resp = await solicitarApi<MasVendidosResp>(
        `/api/ventas/lider/mas-vendidos?${p.toString()}`
      );
      setMvDatos(resp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el ranking.");
    } finally {
      setCargandoMv(false);
    }
  }, [mvDesde, mvHasta, mvSucursal]);

  useEffect(() => {
    void cargarResumen();
  }, [cargarResumen]);

  usarAutoRefresco(cargarResumen);

  useEffect(() => {
    if (tab === "seguimiento") void cargarSeguimiento();
    if (tab === "comisiones") void cargarComisiones();
    if (tab === "mas-vendidos") void cargarMasVendidos();
  }, [tab, cargarSeguimiento, cargarComisiones, cargarMasVendidos]);

  const exportarMasVendidosExcel = async () => {
    const p = new URLSearchParams();
    if (mvDesde) p.set("desde", mvDesde);
    if (mvHasta) p.set("hasta", mvHasta);
    if (mvSucursal) p.set("sucursal", mvSucursal);
    await descargarPdfApi(
      `/api/ventas/lider/mas-vendidos/excel?${p.toString()}`,
      `Mas_Vendidos_${mvDesde}_a_${mvHasta}.xlsx`
    );
  };

  const TABS: Array<{ id: TabLider; label: string; icono: React.ReactNode }> = [
    { id: "seguimiento", label: "Seguimiento Global", icono: <ClipboardList className="w-4 h-4" /> },
    { id: "comisiones", label: "Comisiones por Asesor", icono: <DollarSign className="w-4 h-4" /> },
    { id: "cierre-diario", label: "Cierre Diario Comercial", icono: <FileSpreadsheet className="w-4 h-4" /> },
    { id: "mas-vendidos", label: "Ranking Más Vendidos", icono: <TrendingUp className="w-4 h-4" /> },
    { id: "demanda", label: "Demanda sin Stock", icono: <AlertTriangle className="w-4 h-4" /> },
  ];

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#191818] tracking-tight flex items-center gap-2">
            <Award className="w-6 h-6 text-[#E85A28]" />
            Panel Integral del Líder Comercial
          </h1>
          <p className="text-sm text-neutral-500">
            Seguimiento multi-sede de ventas, garantías, taller, comisiones por origen, cierre diario y demanda sin stock.
          </p>
        </div>
      </div>

      {/* KPIs superiores */}
      {resumen && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Ventas Hoy</p>
            <p className="text-xl font-black text-[#191818] mt-1">
              {formatearUsd(resumen.ventas_hoy_usd)}
            </p>
            <p className="text-xs text-neutral-500">{resumen.ventas_hoy_cantidad} notas hoy</p>
          </div>
          <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Ventas Mes</p>
            <p className="text-xl font-black text-[#E85A28] mt-1">
              {formatearUsd(resumen.ventas_mes_usd)}
            </p>
            <p className="text-xs text-neutral-500">{resumen.ventas_mes_cantidad} notas en el mes</p>
          </div>
          <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
            <p className="text-[11px] font-bold uppercase text-neutral-500 flex items-center gap-1">
              <ShieldCheck className="w-3.5 h-3.5 text-amber-600" /> Garantías
            </p>
            <p className="text-xl font-black text-[#191818] mt-1">
              {resumen.garantias_pendientes}{" "}
              <span className="text-xs font-semibold text-amber-600">pend.</span>
            </p>
            <p className="text-xs text-neutral-500">{resumen.garantias_entregadas} entregadas</p>
          </div>
          <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
            <p className="text-[11px] font-bold uppercase text-neutral-500 flex items-center gap-1">
              <Wrench className="w-3.5 h-3.5 text-sky-600" /> Servicios Técnicos
            </p>
            <p className="text-xl font-black text-[#191818] mt-1">
              {resumen.servicios_pendientes}{" "}
              <span className="text-xs font-semibold text-sky-600">en taller</span>
            </p>
            <p className="text-xs text-neutral-500">{resumen.servicios_entregados} entregados</p>
          </div>
          <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm col-span-2 lg:col-span-1">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Demanda sin Stock</p>
            <p className="text-xl font-black text-[#191818] mt-1">
              {resumen.demandas_sin_stock_mes}
            </p>
            <p className="text-xs text-neutral-500">solicitudes este mes</p>
          </div>
        </div>
      )}

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2 border-b border-neutral-200 pb-2">
        {TABS.map((t) => {
          const activa = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold transition ${
                activa
                  ? "bg-[#191818] text-white shadow-sm"
                  : "bg-white border border-neutral-200 text-neutral-700 hover:bg-neutral-50"
              }`}
            >
              {t.icono}
              {t.label}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">
          {error}
        </div>
      )}

      {/* TAB 1: SEGUIMIENTO GLOBAL */}
      {tab === "seguimiento" && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 flex flex-wrap items-center justify-between gap-3 shadow-sm">
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setSubSeg("ventas")}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold ${
                  subSeg === "ventas"
                    ? "bg-[#E85A28] text-white"
                    : "bg-neutral-100 text-neutral-700 hover:bg-neutral-200"
                }`}
              >
                Ventas Globales
              </button>
              <button
                type="button"
                onClick={() => setSubSeg("garantias")}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold ${
                  subSeg === "garantias"
                    ? "bg-[#E85A28] text-white"
                    : "bg-neutral-100 text-neutral-700 hover:bg-neutral-200"
                }`}
              >
                Garantías (GT)
              </button>
              <button
                type="button"
                onClick={() => setSubSeg("servicios")}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold ${
                  subSeg === "servicios"
                    ? "bg-[#E85A28] text-white"
                    : "bg-neutral-100 text-neutral-700 hover:bg-neutral-200"
                }`}
              >
                Servicios Técnicos (ST)
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {subSeg !== "ventas" && (
                <div className="inline-flex rounded-xl border border-neutral-200 overflow-hidden text-xs font-bold">
                  <button
                    type="button"
                    onClick={() => setGrupoCaso("PENDIENTES")}
                    className={`px-3 py-1.5 ${
                      grupoCaso === "PENDIENTES"
                        ? "bg-[#191818] text-white"
                        : "bg-white text-neutral-600"
                    }`}
                  >
                    Pendientes / En Proceso
                  </button>
                  <button
                    type="button"
                    onClick={() => setGrupoCaso("ENTREGADOS")}
                    className={`px-3 py-1.5 ${
                      grupoCaso === "ENTREGADOS"
                        ? "bg-[#191818] text-white"
                        : "bg-white text-neutral-600"
                    }`}
                  >
                    Entregadas / Resueltas
                  </button>
                  <button
                    type="button"
                    onClick={() => setGrupoCaso("")}
                    className={`px-3 py-1.5 ${
                      grupoCaso === ""
                        ? "bg-[#191818] text-white"
                        : "bg-white text-neutral-600"
                    }`}
                  >
                    Todas
                  </button>
                </div>
              )}

              <select
                value={segSucursalId}
                onChange={(e) => setSegSucursalId(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
              >
                <option value="">Todas las sedes</option>
                {resumen?.sucursales.map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.nombre}
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={() => void cargarSeguimiento()}
                className="p-1.5 rounded-xl border border-neutral-300 text-neutral-700 hover:bg-neutral-50"
              >
                <RefreshCw className={`w-4 h-4 ${cargandoSeg ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>

          {subSeg === "ventas" ? (
            <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                  <tr>
                    <th className="px-3 py-2.5 text-left">Nota</th>
                    <th className="px-3 py-2.5 text-left">Fecha</th>
                    <th className="px-3 py-2.5 text-left">Sede</th>
                    <th className="px-3 py-2.5 text-left">Asesor</th>
                    <th className="px-3 py-2.5 text-left">Cliente</th>
                    <th className="px-3 py-2.5 text-left">Equipos / Productos</th>
                    <th className="px-3 py-2.5 text-left">Origen</th>
                    <th className="px-3 py-2.5 text-left">Entrega</th>
                    <th className="px-3 py-2.5 text-right">Total USD</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {ventasList.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-4 py-8 text-center text-neutral-400">
                        Sin ventas registradas.
                      </td>
                    </tr>
                  ) : (
                    ventasList.map((v) => (
                      <tr key={v.id} className="hover:bg-neutral-50/70">
                        <td className="px-3 py-2 font-bold text-[#191818]">{v.numero_venta}</td>
                        <td className="px-3 py-2 text-neutral-600">{v.fecha}</td>
                        <td className="px-3 py-2 text-neutral-600">{v.sucursal}</td>
                        <td className="px-3 py-2 font-semibold text-[#191818]">{v.asesor}</td>
                        <td className="px-3 py-2 text-neutral-700">{v.cliente}</td>
                        <td className="px-3 py-2 text-neutral-700">
                          {(v.detalles || []).map((d) => d.descripcion).join(", ") || "—"}
                        </td>
                        <td className="px-3 py-2">
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-neutral-100 text-neutral-700">
                            {v.origen_venta}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-neutral-600">{v.tipo_entrega}</td>
                        <td className="px-3 py-2 text-right font-black text-[#191818]">
                          {formatearUsd(v.total_promo_usd)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                  <tr>
                    <th className="px-3 py-2.5 text-left">Caso</th>
                    <th className="px-3 py-2.5 text-left">Sede</th>
                    <th className="px-3 py-2.5 text-left">Cliente</th>
                    <th className="px-3 py-2.5 text-left">Equipo / Serial</th>
                    <th className="px-3 py-2.5 text-left">Falla Reportada</th>
                    <th className="px-3 py-2.5 text-left">Técnico</th>
                    <th className="px-3 py-2.5 text-left">Estado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {casosList.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-8 text-center text-neutral-400">
                        Sin casos en esta categoría.
                      </td>
                    </tr>
                  ) : (
                    casosList.map((c) => (
                      <tr key={c.id} className="hover:bg-neutral-50/70">
                        <td className="px-3 py-2 font-bold text-[#191818]">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span>{c.numero_caso}</span>
                            {c.es_venta_historica && (
                              <span className="px-1.5 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-200">
                                Histórica
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-3 py-2 text-neutral-600">{c.sucursal}</td>
                        <td className="px-3 py-2 text-neutral-700">{c.cliente || "—"}</td>
                        <td className="px-3 py-2">
                          <span className="font-semibold text-[#191818]">{c.descripcion_equipo}</span>
                          {c.serial_o_codigo && (
                            <span className="block font-mono text-[10px] text-neutral-500">
                              {c.serial_o_codigo}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-neutral-600 max-w-xs truncate">
                          {c.falla_reportada}
                        </td>
                        <td className="px-3 py-2 text-neutral-600">{c.tecnico || "Sin asignar"}</td>
                        <td className="px-3 py-2">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              c.estado === "ENTREGADO"
                                ? "bg-emerald-100 text-emerald-700"
                                : c.estado === "LISTO_PARA_ENTREGAR"
                                ? "bg-sky-100 text-sky-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {c.estado}
                          </span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: COMISIONES POR ASESOR */}
      {tab === "comisiones" && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-neutral-200 p-4 flex flex-wrap items-end gap-2.5 shadow-sm">
            <div>
              <label className="block text-[11px] font-bold text-neutral-500 uppercase mb-1">
                Desde
              </label>
              <input
                type="date"
                value={comDesde}
                onChange={(e) => setComDesde(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-neutral-500 uppercase mb-1">
                Hasta
              </label>
              <input
                type="date"
                value={comHasta}
                onChange={(e) => setComHasta(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-neutral-500 uppercase mb-1">
                Asesor
              </label>
              <select
                value={comAsesorId}
                onChange={(e) => setComAsesorId(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
              >
                <option value="">Todos los asesores</option>
                {resumen?.asesores.map((a) => (
                  <option key={a.id} value={String(a.id)}>
                    {a.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold text-neutral-500 uppercase mb-1">
                Sede
              </label>
              <select
                value={comSucursalId}
                onChange={(e) => setComSucursalId(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
              >
                <option value="">Todas las sedes</option>
                {resumen?.sucursales.map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold text-neutral-500 uppercase mb-1">
                Equipo
              </label>
              <select
                value={comEquipoId}
                onChange={(e) => setComEquipoId(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
              >
                <option value="">Todos los equipos</option>
                {resumen?.equipos_venta.map((eq) => (
                  <option key={eq.id} value={String(eq.id)}>
                    {eq.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold text-neutral-500 uppercase mb-1">
                Origen de Venta
              </label>
              <select
                value={comOrigen}
                onChange={(e) => setComOrigen(e.target.value)}
                className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white font-semibold"
              >
                <option value="TODOS">Todos los orígenes</option>
                {(comDatos?.origenes_disponibles ?? [
                  "LEAD",
                  "PASILLO",
                  "REFERIDO",
                  "INSTAGRAM",
                  "WHATSAPP",
                  "RECOMPRA",
                  "OTRO",
                ]).map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              onClick={() => void cargarComisiones()}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#191818] text-white text-xs font-bold"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${cargandoCom ? "animate-spin" : ""}`} />
              Filtrar
            </button>
          </div>

          {comDatos && (
            <>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
                  <p className="text-[11px] font-bold uppercase text-neutral-500">Monto Vendido</p>
                  <p className="text-xl font-black text-[#191818] mt-1">
                    {formatearUsd(comDatos.totales.monto_total_usd)}
                  </p>
                  <p className="text-xs text-neutral-500">
                    {comDatos.totales.cantidad_ventas} ventas (Leads: {comDatos.totales.ventas_lead} · Pasillo:{" "}
                    {comDatos.totales.ventas_pasillo})
                  </p>
                </div>
                <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
                  <p className="text-[11px] font-bold uppercase text-neutral-500">Comisión Acumulada</p>
                  <p className="text-xl font-black text-[#E85A28] mt-1">
                    {formatearUsd(comDatos.totales.comision_acumulada_usd)}
                  </p>
                </div>
                <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
                  <p className="text-[11px] font-bold uppercase text-neutral-500">Liquidada</p>
                  <p className="text-xl font-black text-emerald-700 mt-1">
                    {formatearUsd(comDatos.totales.comision_liquidada_usd)}
                  </p>
                </div>
                <div className="bg-white rounded-2xl border border-neutral-200 p-3.5 shadow-sm">
                  <p className="text-[11px] font-bold uppercase text-neutral-500">Pendiente</p>
                  <p className="text-xl font-black text-amber-700 mt-1">
                    {formatearUsd(comDatos.totales.comision_pendiente_usd)}
                  </p>
                </div>
              </div>

              {/* Resumen por Asesor */}
              <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-x-auto">
                <div className="px-4 py-3 border-b border-neutral-100">
                  <h3 className="text-sm font-black text-[#191818]">Resumen por Asesor</h3>
                </div>
                <table className="w-full text-xs">
                  <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                    <tr>
                      <th className="px-3 py-2.5 text-left">Asesor</th>
                      <th className="px-3 py-2.5 text-left">Sede / Equipo</th>
                      <th className="px-3 py-2.5 text-right">Ventas</th>
                      <th className="px-3 py-2.5 text-right">Leads / Pasillo / Otros</th>
                      <th className="px-3 py-2.5 text-right">Monto USD</th>
                      <th className="px-3 py-2.5 text-right">%</th>
                      <th className="px-3 py-2.5 text-right">Acumulada</th>
                      <th className="px-3 py-2.5 text-right">Liquidada</th>
                      <th className="px-3 py-2.5 text-right">Pendiente</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {comDatos.resumen_asesores.length === 0 ? (
                      <tr>
                        <td colSpan={9} className="px-4 py-8 text-center text-neutral-400">
                          No hay comisiones para los filtros seleccionados.
                        </td>
                      </tr>
                    ) : (
                      comDatos.resumen_asesores.map((r) => (
                        <tr key={r.asesor_id} className="hover:bg-neutral-50/70">
                          <td className="px-3 py-2 font-bold text-[#191818]">{r.asesor_nombre}</td>
                          <td className="px-3 py-2 text-neutral-600">
                            {r.sucursal} · {r.equipo_venta}
                          </td>
                          <td className="px-3 py-2 text-right font-semibold">{r.cantidad_ventas}</td>
                          <td className="px-3 py-2 text-right">
                            <span className="text-sky-700 font-bold">{r.ventas_lead}</span> /{" "}
                            <span className="text-amber-700 font-bold">{r.ventas_pasillo}</span> /{" "}
                            <span className="text-neutral-600">{r.ventas_otros}</span>
                          </td>
                          <td className="px-3 py-2 text-right font-bold">
                            {formatearUsd(r.monto_total_usd)}
                          </td>
                          <td className="px-3 py-2 text-right text-neutral-600">
                            {r.porcentaje_aplicado}%
                          </td>
                          <td className="px-3 py-2 text-right font-black text-[#191818]">
                            {formatearUsd(r.comision_acumulada_usd)}
                          </td>
                          <td className="px-3 py-2 text-right font-bold text-emerald-700">
                            {formatearUsd(r.comision_liquidada_usd)}
                          </td>
                          <td className="px-3 py-2 text-right font-bold text-amber-700">
                            {formatearUsd(r.comision_pendiente_usd)}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Detalle por venta */}
              <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-x-auto">
                <div className="px-4 py-3 border-b border-neutral-100">
                  <h3 className="text-sm font-black text-[#191818]">
                    Detalle de Ventas y Comisiones ({comDatos.detalle.length})
                  </h3>
                </div>
                <table className="w-full text-xs">
                  <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                    <tr>
                      <th className="px-3 py-2.5 text-left">Nota</th>
                      <th className="px-3 py-2.5 text-left">Fecha</th>
                      <th className="px-3 py-2.5 text-left">Asesor</th>
                      <th className="px-3 py-2.5 text-left">Equipo</th>
                      <th className="px-3 py-2.5 text-left">Origen</th>
                      <th className="px-3 py-2.5 text-right">Base USD</th>
                      <th className="px-3 py-2.5 text-right">%</th>
                      <th className="px-3 py-2.5 text-right">Comisión</th>
                      <th className="px-3 py-2.5 text-left">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {comDatos.detalle.map((d) => (
                      <tr key={d.venta_id} className="hover:bg-neutral-50/70">
                        <td className="px-3 py-2 font-bold text-[#191818]">{d.numero_venta}</td>
                        <td className="px-3 py-2 text-neutral-600">{d.fecha}</td>
                        <td className="px-3 py-2 font-semibold">{d.asesor_nombre}</td>
                        <td className="px-3 py-2 text-neutral-700 max-w-xs truncate">{d.equipo}</td>
                        <td className="px-3 py-2">
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-neutral-100 text-neutral-700">
                            {d.origen_venta}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right">{formatearUsd(d.base_promo_usd)}</td>
                        <td className="px-3 py-2 text-right text-neutral-600">
                          {d.porcentaje_comision}%
                        </td>
                        <td className="px-3 py-2 text-right font-black text-[#E85A28]">
                          {formatearUsd(d.comision_usd)}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              d.estado_liquidacion === "LIQUIDADA"
                                ? "bg-emerald-100 text-emerald-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {d.estado_liquidacion}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 3: CIERRE DIARIO COMERCIAL */}
      {tab === "cierre-diario" && <VistaCierreDiarioComercial />}

      {/* TAB 4: RANKING MÁS VENDIDOS */}
      {tab === "mas-vendidos" && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-neutral-200 p-4 flex flex-wrap items-end justify-between gap-3 shadow-sm">
            <div className="flex flex-wrap items-end gap-2.5">
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Desde
                </label>
                <input
                  type="date"
                  value={mvDesde}
                  onChange={(e) => setMvDesde(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Hasta
                </label>
                <input
                  type="date"
                  value={mvHasta}
                  onChange={(e) => setMvHasta(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
                  Sede
                </label>
                <select
                  value={mvSucursal}
                  onChange={(e) => setMvSucursal(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
                >
                  <option value="">Todas las sedes</option>
                  {resumen?.sucursales.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <button
                type="button"
                onClick={() => void cargarMasVendidos()}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-semibold text-neutral-700"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${cargandoMv ? "animate-spin" : ""}`} />
                Actualizar
              </button>
            </div>

            <button
              type="button"
              onClick={() => void exportarMasVendidosExcel()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm"
            >
              <FileSpreadsheet className="w-4 h-4" />
              Exportar Excel (.xlsx)
            </button>
          </div>

          <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-x-auto">
            <div className="px-4 py-3 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818] flex items-center gap-2">
                <BarChart3 className="w-4 h-4 text-[#E85A28]" />
                Ranking de Equipos y Productos Más Vendidos
              </h3>
              {mvDatos && (
                <span className="text-xs font-semibold text-neutral-500">
                  {mvDatos.total_unidades} uds · {formatearUsd(mvDatos.total_facturado_usd)}
                </span>
              )}
            </div>
            <table className="w-full text-sm">
              <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
                <tr>
                  <th className="px-4 py-2.5 text-left">#</th>
                  <th className="px-3 py-2.5 text-left">Producto / Modelo</th>
                  <th className="px-3 py-2.5 text-right">Unidades</th>
                  <th className="px-3 py-2.5 text-right">% Participación</th>
                  <th className="px-3 py-2.5 text-right">Facturado USD</th>
                  <th className="px-4 py-2.5 text-right">Stock Actual</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {!mvDatos || mvDatos.items.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-neutral-400">
                      Sin ventas en el período seleccionado.
                    </td>
                  </tr>
                ) : (
                  mvDatos.items.map((item) => (
                    <tr key={`${item.ranking}-${item.producto_modelo}`} className="hover:bg-neutral-50/70">
                      <td className="px-4 py-2.5 font-black text-[#E85A28]">#{item.ranking}</td>
                      <td className="px-3 py-2.5">
                        <p className="font-bold text-[#191818]">{item.producto_modelo}</p>
                        <p className="text-[11px] text-neutral-500">{item.tipo}</p>
                      </td>
                      <td className="px-3 py-2.5 text-right font-black text-[#191818]">
                        {item.unidades_vendidas}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        <div className="inline-flex items-center gap-2">
                          <div className="w-20 h-1.5 bg-neutral-100 rounded-full overflow-hidden">
                            <div
                              className="h-full bg-[#E85A28] rounded-full"
                              style={{ width: `${Math.min(100, item.participacion_pct)}%` }}
                            />
                          </div>
                          <span className="text-xs font-bold text-neutral-700">
                            {item.participacion_pct}%
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right font-bold text-[#191818]">
                        {formatearUsd(item.total_facturado_usd)}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {item.alerta_stock === "SIN_STOCK" ? (
                          <span className="px-2.5 py-1 rounded-full text-[11px] font-black bg-red-100 text-red-700">
                            0 · SIN STOCK
                          </span>
                        ) : item.alerta_stock === "STOCK_BAJO" ? (
                          <span className="px-2.5 py-1 rounded-full text-[11px] font-black bg-amber-100 text-amber-800">
                            {item.stock_actual} · STOCK BAJO
                          </span>
                        ) : item.stock_actual !== null ? (
                          <span className="px-2.5 py-1 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-700">
                            {item.stock_actual} disp.
                          </span>
                        ) : (
                          <span className="text-xs text-neutral-400">—</span>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 5: DEMANDA SIN STOCK */}
      {tab === "demanda" && <VistaDemandaSinStock />}
    </div>
  );
}
