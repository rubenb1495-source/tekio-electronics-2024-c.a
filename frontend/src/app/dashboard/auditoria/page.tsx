"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  ExternalLink,
  Search,
  Shield,
  ShieldCheck,
} from "lucide-react";
import ModulePanelLayout, { EstadoBadge } from "@/components/ModulePanelLayout";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface AuditoriaItem {
  id: number;
  fecha: string;
  usuario_nombre: string;
  usuario_rol: string;
  modulo: string;
  accion: string;
  entidad_id: string;
}

interface IntegridadMensualRespuesta {
  fecha_inicio: string;
  fecha_fin: string;
  verificado_en: string;
  estado_general: "INTEGRO" | "CON_OBSERVACIONES";
  checks: { nombre: string; estado: "OK" | "ALERTA"; detalle: string }[];
  resumen: {
    ventas_activas: number;
    ventas_anuladas: number;
    ventas_total_promo_usd: number;
    primera_nota: string;
    ultima_nota: string;
    pagos_total: number;
    pagos_ingresos: number;
    pagos_egresos: number;
    instrumentos_activos: number;
    compras_mes: number;
    compras_total_usd: number;
    compras_por_estado: Record<string, number>;
    equipos_total_bd: number;
    equipos_por_estado: Record<string, number>;
    equipos_recibidos_mes: number;
    preparaciones_mes: number;
    catalogo_skus_activos: number;
    traslados_mes: number;
    traslados_por_estado: Record<string, number>;
    gastos_mes: number;
    gastos_total_usd: number;
    activos_fijos_total: number;
    cxc_pendientes: number;
    cxc_pagadas: number;
    cxc_saldo_pendiente_usd: number;
    ordenes_st_mes: number;
    casos_postventa_total: number;
    auditoria_eventos_mes: number;
  };
  eventos_criticos: {
    id: number;
    fecha: string;
    usuario: string;
    rol: string;
    modulo: string;
    accion: string;
    entidad_id: string;
  }[];
}

export default function PaginaAuditoriaControl() {
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("integridad");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [sucursalSel, setSucursalSel] = useState("");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [registros, setRegistros] = useState<AuditoriaItem[]>([]);
  const [integridad, setIntegridad] = useState<IntegridadMensualRespuesta | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (desde) qs.set("fecha_inicio", desde);
      if (hasta) qs.set("fecha_fin", hasta);
      const [sucs, auds, integ] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<AuditoriaItem[]>(`/api/finanzas/auditoria?${qs.toString()}`).catch(() => []),
        solicitarApi<IntegridadMensualRespuesta>(
          `/api/finanzas/auditoria/integridad-mensual?${qs.toString()}`
        ).catch(() => null),
      ]);
      setSucursales(sucs);
      setRegistros(auds);
      setIntegridad(integ);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Auditoría.");
    } finally {
      setCargando(false);
    }
  }, [desde, hasta]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const eventosSeguridad = registros.filter((r) =>
    ["AUTH", "USUARIOS", "SEGURIDAD"].includes((r.modulo || "").toUpperCase()) ||
    (r.accion || "").toUpperCase().includes("LOGIN") ||
    (r.accion || "").toUpperCase().includes("BLOQ") ||
    (r.accion || "").toUpperCase().includes("CLAVE")
  );

  const eventosOperativos = registros.filter((r) =>
    ["VENTAS", "CASHEA", "LOGISTICA", "ACTIVOS_FIJOS", "NOMINA", "CATALOGO"].includes((r.modulo || "").toUpperCase()) ||
    (r.accion || "").toUpperCase().includes("ANUL") ||
    (r.accion || "").toUpperCase().includes("TRASLAD")
  );

  const listaActiva = (tab === "operativa" ? eventosOperativos : registros).filter((r) => {
    if (!busqueda.trim()) return true;
    const q = busqueda.toLowerCase();
    return (
      (r.usuario_nombre || "").toLowerCase().includes(q) ||
      (r.modulo || "").toLowerCase().includes(q) ||
      (r.accion || "").toLowerCase().includes(q) ||
      (r.entidad_id || "").toLowerCase().includes(q)
    );
  });

  const exportarAuditoria = async (formato: "pdf" | "excel") => {
    const ext = formato === "pdf" ? "pdf" : "xlsx";
    const endpoint =
      formato === "pdf"
        ? `/api/finanzas/auditoria/pdf?fecha_inicio=${desde}&fecha_fin=${hasta}`
        : `/api/finanzas/auditoria/excel?fecha_inicio=${desde}&fecha_fin=${hasta}`;
    try {
      await descargarPdfApi(endpoint, `Auditoria_Tekio_${hoy}.${ext}`);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo exportar la auditoría.");
    }
  };

  const descargarRespaldo = async () => {
    setError(null);
    setExito(null);
    try {
      await descargarPdfApi("/api/respaldo/exportar-json", `Respaldo_Tekio_${hoy}.json`);
      setExito("Respaldo de base de datos descargado correctamente.");
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo descargar el respaldo.");
    }
  };

  return (
    <ModulePanelLayout
      titulo="Auditoría y Control"
      subtitulo="Bitácora inmutable de accesos (clave, Passkey, Google, Magic Link), auditoría operativa y respaldos de base de datos."
      iconoTitulo={<Shield className="w-6 h-6" />}
      sucursales={sucursales}
      sucursalSeleccionada={sucursalSel}
      onSucursalChange={setSucursalSel}
      fechaDesde={desde}
      fechaHasta={hasta}
      onFechaDesdeChange={setDesde}
      onFechaHastaChange={setHasta}
      accionPrincipal={{
        etiqueta: "Descargar Respaldo BD",
        icono: <Download className="w-4 h-4" />,
        onClick: () => void descargarRespaldo(),
      }}
      onExportarPdf={() => void exportarAuditoria("pdf")}
      onExportarExcel={() => void exportarAuditoria("excel")}
      onActualizar={() => void cargar()}
      cargando={cargando}
      error={error}
      exito={exito}
      kpis={[
        {
          etiqueta: "Eventos en Bitácora",
          valor: String(registros.length),
          subtitulo: "Registro inmutable (solo inserción)",
          icono: <Activity className="w-4 h-4" />,
        },
        {
          etiqueta: "Accesos y Seguridad",
          valor: String(eventosSeguridad.length),
          subtitulo: "Logins, Passkeys, Google, bloqueos",
          tono: "acento",
          icono: <Shield className="w-4 h-4" />,
        },
        {
          etiqueta: "Eventos Operativos",
          valor: String(eventosOperativos.length),
          subtitulo: "Anulaciones, Cashea, traslados, precios",
          tono: "ambar",
          icono: <AlertTriangle className="w-4 h-4" />,
        },
        {
          etiqueta: "Respaldo BD",
          valor: "ACTIVO",
          subtitulo: "Exportación JSON verificable",
          tono: "verde",
          icono: <Database className="w-4 h-4" />,
        },
      ]}
      tabs={[
        { id: "integridad", etiqueta: "Integridad del Mes", icono: <ShieldCheck className="w-3.5 h-3.5" /> },
        { id: "sistema", etiqueta: "Actividad del Sistema", icono: <Shield className="w-3.5 h-3.5" />, contador: registros.length },
        { id: "operativa", etiqueta: "Auditoría Operativa", icono: <AlertTriangle className="w-3.5 h-3.5" />, contador: eventosOperativos.length },
        { id: "respaldos", etiqueta: "Respaldos de Base de Datos", icono: <Database className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onTabChange={setTab}
    >
      {tab === "integridad" ? (
        <div className="space-y-4">
          {!integridad ? (
            <div className="bg-white rounded-2xl border border-neutral-200 p-8 text-center text-xs text-neutral-500">
              {cargando ? "Verificando integridad de toda la base de datos..." : "No se pudo cargar el diagnóstico de integridad."}
            </div>
          ) : (
            <>
              <div
                className={`rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 ${
                  integridad.estado_general === "INTEGRO"
                    ? "bg-emerald-50 border-emerald-200"
                    : "bg-amber-50 border-amber-200"
                }`}
              >
                <div className="flex items-center gap-3">
                  <CheckCircle2
                    className={`w-6 h-6 shrink-0 ${
                      integridad.estado_general === "INTEGRO"
                        ? "text-emerald-700"
                        : "text-amber-700"
                    }`}
                  />
                  <div>
                    <h3 className="text-sm font-black text-[#191818]">
                      {integridad.estado_general === "INTEGRO"
                        ? "Base de datos íntegra · 0 registros corruptos ni pérdidas detectadas"
                        : "Se detectaron observaciones de integridad"}
                    </h3>
                    <p className="text-xs text-neutral-600">
                      Período auditado: <strong>{integridad.fecha_inicio}</strong> al{" "}
                      <strong>{integridad.fecha_fin}</strong> · Verificado en vivo el{" "}
                      {integridad.verificado_en}
                    </p>
                  </div>
                </div>
              </div>

              {/* Controles automáticos */}
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                {integridad.checks.map((ck) => (
                  <div
                    key={ck.nombre}
                    className="bg-white rounded-2xl border border-neutral-200 p-4 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-black text-[#191818]">{ck.nombre}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          ck.estado === "OK"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-red-100 text-red-700"
                        }`}
                      >
                        {ck.estado}
                      </span>
                    </div>
                    <p className="text-[11px] text-neutral-500">{ck.detalle}</p>
                  </div>
                ))}
              </div>

              {/* Conteos por módulo */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="bg-white rounded-2xl border border-neutral-200 p-4 space-y-1.5 text-xs">
                  <p className="font-black uppercase text-[11px] text-[#E85A28]">Ventas y Tesorería</p>
                  <p>Notas activas: <strong>{integridad.resumen.ventas_activas}</strong> (Anuladas: {integridad.resumen.ventas_anuladas})</p>
                  <p>Rango notas: <strong className="font-mono">{integridad.resumen.primera_nota} → {integridad.resumen.ultima_nota}</strong></p>
                  <p>Total ventas promo: <strong className="text-emerald-700">{formatearUsd(integridad.resumen.ventas_total_promo_usd)}</strong></p>
                  <p>Movimientos caja/bancos: <strong>{integridad.resumen.pagos_total}</strong> ({integridad.resumen.pagos_ingresos} ing. / {integridad.resumen.pagos_egresos} egr.)</p>
                  <p>Cajas y bancos activos: <strong>{integridad.resumen.instrumentos_activos}</strong></p>
                </div>

                <div className="bg-white rounded-2xl border border-neutral-200 p-4 space-y-1.5 text-xs">
                  <p className="font-black uppercase text-[11px] text-[#E85A28]">Inventario, Compras y Traslados</p>
                  <p>Total equipos en BD: <strong>{integridad.resumen.equipos_total_bd}</strong> (SKUs catálogo: {integridad.resumen.catalogo_skus_activos})</p>
                  <p>Recibidos en período: <strong>{integridad.resumen.equipos_recibidos_mes}</strong> · Preparaciones: <strong>{integridad.resumen.preparaciones_mes}</strong></p>
                  <p>Compras del período: <strong>{integridad.resumen.compras_mes}</strong> ({formatearUsd(integridad.resumen.compras_total_usd)})</p>
                  <p>Traslados del período: <strong>{integridad.resumen.traslados_mes}</strong></p>
                  <div className="flex flex-wrap gap-1 pt-1">
                    {Object.entries(integridad.resumen.equipos_por_estado).map(([k, v]) => (
                      <span key={k} className="px-1.5 py-0.5 rounded bg-neutral-100 text-[10px] font-bold text-neutral-700">
                        {k}: {v}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="bg-white rounded-2xl border border-neutral-200 p-4 space-y-1.5 text-xs">
                  <p className="font-black uppercase text-[11px] text-[#E85A28]">Finanzas, Activos y Taller</p>
                  <p>Gastos operativos del período: <strong>{integridad.resumen.gastos_mes}</strong> ({formatearUsd(integridad.resumen.gastos_total_usd)})</p>
                  <p>Activos fijos registrados: <strong>{integridad.resumen.activos_fijos_total}</strong></p>
                  <p>CxC pendientes: <strong>{integridad.resumen.cxc_pendientes}</strong> ({formatearUsd(integridad.resumen.cxc_saldo_pendiente_usd)}) · Pagadas: {integridad.resumen.cxc_pagadas}</p>
                  <p>Órdenes Servicio Técnico: <strong>{integridad.resumen.ordenes_st_mes}</strong> · Casos postventa: {integridad.resumen.casos_postventa_total}</p>
                  <p>Eventos en bitácora del mes: <strong>{integridad.resumen.auditoria_eventos_mes}</strong></p>
                </div>
              </div>

              {/* Acciones críticas (eliminaciones / anulaciones / correcciones) */}
              <div className="bg-white rounded-2xl border border-neutral-200 overflow-hidden">
                <div className="px-4 py-3 border-b border-neutral-100 bg-neutral-50">
                  <h4 className="text-xs font-black uppercase text-[#191818]">
                    Anulaciones, Eliminaciones y Correcciones Registradas en el Período ({integridad.eventos_criticos.length})
                  </h4>
                </div>
                {integridad.eventos_criticos.length === 0 ? (
                  <p className="p-5 text-center text-xs text-neutral-500">
                    No se registró ninguna anulación ni eliminación en este período.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs tabular-nums">
                      <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold border-b border-neutral-100">
                        <tr>
                          <th className="px-3 py-2 text-left">Fecha / Hora</th>
                          <th className="px-3 py-2 text-left">Usuario</th>
                          <th className="px-3 py-2 text-left">Módulo</th>
                          <th className="px-3 py-2 text-left">Acción</th>
                          <th className="px-3 py-2 text-left">Referencia</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-neutral-100">
                        {integridad.eventos_criticos.map((ev) => (
                          <tr key={ev.id} className="hover:bg-neutral-50">
                            <td className="px-3 py-2 text-neutral-600">{ev.fecha}</td>
                            <td className="px-3 py-2 font-bold text-[#191818]">{ev.usuario}</td>
                            <td className="px-3 py-2"><EstadoBadge estado={ev.modulo} variante="neutro" /></td>
                            <td className="px-3 py-2 font-semibold text-[#E85A28]">{ev.accion}</td>
                            <td className="px-3 py-2 font-mono text-neutral-600">{ev.entidad_id}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      ) : tab !== "respaldos" ? (
        <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
          <div className="p-3.5 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-2">
            <div className="relative flex-1 min-w-[220px] max-w-sm">
              <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Filtrar por usuario, módulo, acción o documento..."
                className="w-full pl-9 pr-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
              />
            </div>
            <Link
              href="/dashboard/finanzas/auditoria"
              className="text-xs font-bold text-[#E85A28] hover:underline inline-flex items-center gap-1"
            >
              Ver Detalle JSON Completo <ExternalLink className="w-3.5 h-3.5" />
            </Link>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs tabular-nums">
              <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold">
                <tr>
                  <th className="px-3 py-2.5 text-left">Fecha / Hora</th>
                  <th className="px-3 py-2.5 text-left">Usuario</th>
                  <th className="px-3 py-2.5 text-left">Módulo</th>
                  <th className="px-3 py-2.5 text-left">Acción</th>
                  <th className="px-3 py-2.5 text-left">Entidad / Ref.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {listaActiva.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-neutral-400">
                      No hay registros de auditoría para este filtro.
                    </td>
                  </tr>
                ) : (
                  listaActiva.slice(0, 100).map((r) => (
                    <tr key={r.id} className="hover:bg-neutral-50/70">
                      <td className="px-3 py-2 text-neutral-600">
                        {(r.fecha || "").slice(0, 16).replace("T", " ")}
                      </td>
                      <td className="px-3 py-2">
                        <span className="font-bold text-[#191818]">{r.usuario_nombre || "Sistema"}</span>
                        <span className="block text-[10px] text-neutral-500">{r.usuario_rol}</span>
                      </td>
                      <td className="px-3 py-2"><EstadoBadge estado={r.modulo} variante="neutro" /></td>
                      <td className="px-3 py-2 font-semibold text-[#191818]">{r.accion}</td>
                      <td className="px-3 py-2 font-mono text-neutral-600">{r.entidad_id || "—"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="bg-white rounded-2xl border border-neutral-200 p-6 shadow-sm flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1 max-w-xl">
            <h3 className="text-base font-black text-[#191818]">Respaldos de Base de Datos (Neon PostgreSQL)</h3>
            <p className="text-xs text-neutral-600">
              Descarga un respaldo completo y verificable en formato JSON de las tablas operativas y financieras para archivo seguro de Dirección.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void descargarRespaldo()}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm cursor-pointer"
          >
            <Download className="w-4 h-4" />
            Descargar Respaldo Ahora
          </button>
        </div>
      )}
    </ModulePanelLayout>
  );
}
