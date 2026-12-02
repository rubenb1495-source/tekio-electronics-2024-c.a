"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  Database,
  Download,
  ExternalLink,
  Search,
  Shield,
} from "lucide-react";
import ModulePanelLayout, { EstadoBadge } from "@/components/ModulePanelLayout";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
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

export default function PaginaAuditoriaControl() {
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("sistema");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [sucursalSel, setSucursalSel] = useState("");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [registros, setRegistros] = useState<AuditoriaItem[]>([]);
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
      const [sucs, auds] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<AuditoriaItem[]>(`/api/finanzas/auditoria?${qs.toString()}`).catch(() => []),
      ]);
      setSucursales(sucs);
      setRegistros(auds);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Auditoría.");
    } finally {
      setCargando(false);
    }
  }, [desde, hasta]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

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
        { id: "sistema", etiqueta: "Actividad del Sistema", icono: <Shield className="w-3.5 h-3.5" />, contador: registros.length },
        { id: "operativa", etiqueta: "Auditoría Operativa", icono: <AlertTriangle className="w-3.5 h-3.5" />, contador: eventosOperativos.length },
        { id: "respaldos", etiqueta: "Respaldos de Base de Datos", icono: <Database className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onTabChange={setTab}
    >
      {tab !== "respaldos" ? (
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
