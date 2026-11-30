"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Layers,
  List,
  Loader2,
  RefreshCw,
  Search,
  ShoppingBag,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface RequisicionItem {
  id: number;
  codigo: string;
  equipo_id: number | null;
  serial_equipo: string;
  marca_modelo: string;
  repuesto_solicitado: string;
  prioridad: "ALTA" | "MEDIA" | "BAJA";
  observaciones_tecnico: string;
  tecnico_nombre: string;
  sucursal: string | null;
  estado: "PENDIENTE" | "EN_COMPRA" | "RECIBIDO" | "INSTALADO" | "CANCELADO";
  fecha_solicitud: string | null;
}

interface ResumenAgrupado {
  repuesto: string;
  cantidad: number;
  prioridad_max: "ALTA" | "MEDIA" | "BAJA";
  seriales: string[];
  codigos: string[];
  estados: string[];
}

interface RespRequisiciones {
  total: number;
  kpis: {
    pendientes: number;
    en_compra: number;
    recibidos: number;
    instalados: number;
    alta_prioridad_pendiente: number;
  };
  items: RequisicionItem[];
  resumen_agrupado: ResumenAgrupado[];
}

function badgePrioridad(prio: string) {
  if (prio === "ALTA") return "bg-red-100 text-red-800 border-red-200";
  if (prio === "MEDIA") return "bg-amber-100 text-amber-900 border-amber-200";
  return "bg-neutral-100 text-neutral-700 border-neutral-200";
}

function badgeEstado(est: string) {
  if (est === "PENDIENTE") return "bg-amber-100 text-amber-900";
  if (est === "EN_COMPRA") return "bg-blue-100 text-blue-800";
  if (est === "RECIBIDO") return "bg-emerald-100 text-emerald-800";
  if (est === "INSTALADO") return "bg-neutral-200 text-neutral-800";
  return "bg-red-100 text-red-700";
}

export default function PanelRequisicionesRepuestos() {
  const { usuario } = usarSesion();
  const puedeGestionar = Boolean(
    usuario && ["DIRECCION", "ADMINISTRACION", "LOGISTICA"].includes(usuario.rol)
  );

  const [data, setData] = useState<RespRequisiciones | null>(null);
  const [cargando, setCargando] = useState(true);
  const [vista, setVista] = useState<"SERIAL" | "AGRUPADA">("SERIAL");
  const [filtroEstado, setFiltroEstado] = useState("TODOS");
  const [filtroPrioridad, setFiltroPrioridad] = useState("TODAS");
  const [busqueda, setBusqueda] = useState("");
  const [actualizandoId, setActualizandoId] = useState<number | null>(null);
  const [copiadoWa, setCopiadoWa] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const sp = new URLSearchParams();
      if (filtroEstado !== "TODOS") sp.set("estado", filtroEstado);
      if (filtroPrioridad !== "TODAS") sp.set("prioridad", filtroPrioridad);
      if (busqueda.trim()) sp.set("busqueda", busqueda.trim());
      const qs = sp.toString() ? `?${sp.toString()}` : "";
      const res = await solicitarApi<RespRequisiciones>(
        `/api/compras/requisiciones-repuestos${qs}`
      );
      setData(res);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las requisiciones de repuestos."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, filtroPrioridad, busqueda]);

  useEffect(() => {
    const t = setTimeout(() => void cargar(), 200);
    return () => clearTimeout(t);
  }, [cargar]);

  const cambiarEstado = async (
    req: RequisicionItem,
    nuevoEstado: "EN_COMPRA" | "RECIBIDO" | "INSTALADO"
  ) => {
    setActualizandoId(req.id);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{
        alerta_generada: { mensaje: string } | null;
      }>(`/api/compras/requisiciones-repuestos/${req.id}/estado`, {
        method: "PATCH",
        body: JSON.stringify({ estado: nuevoEstado }),
      });
      setExito(
        resp.alerta_generada?.mensaje ||
          `Requisición ${req.codigo} (${req.serial_equipo}) actualizada a ${nuevoEstado}.`
      );
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el estado de la requisición."
      );
    } finally {
      setActualizandoId(null);
    }
  };

  const copiarListaWhatsApp = () => {
    if (!data || data.resumen_agrupado.length === 0) return;
    const lineas = [
      "*TEKIO ELECTRONICS — LISTA DE COMPRA DE REPUESTOS*",
      "",
      ...data.resumen_agrupado.map(
        (g) =>
          `• *${g.cantidad}x ${g.repuesto}* [${g.prioridad_max}] — Seriales: ${g.seriales.join(", ")}`
      ),
    ];
    void navigator.clipboard.writeText(lineas.join("\n"));
    setCopiadoWa(true);
    setTimeout(() => setCopiadoWa(false), 2500);
  };

  const exportarCsv = () => {
    if (!data) return;
    const rows =
      vista === "AGRUPADA"
        ? [
            ["Cantidad", "Repuesto", "Prioridad_Max", "Seriales", "Codigos"],
            ...data.resumen_agrupado.map((g) => [
              String(g.cantidad),
              g.repuesto,
              g.prioridad_max,
              g.seriales.join(" | "),
              g.codigos.join(" | "),
            ]),
          ]
        : [
            ["Codigo", "Serial", "Marca_Modelo", "Repuesto", "Prioridad", "Estado", "Tecnico", "Observaciones"],
            ...data.items.map((r) => [
              r.codigo,
              r.serial_equipo,
              r.marca_modelo,
              r.repuesto_solicitado,
              r.prioridad,
              r.estado,
              r.tecnico_nombre,
              r.observaciones_tecnico,
            ]),
          ];
    const csvTxt =
      "\ufeff" +
      rows
        .map((r) => r.map((c) => `"${String(c || "").replace(/"/g, '""')}"`).join(";"))
        .join("\n");
    const blob = new Blob([csvTxt], { type: "text/csv;charset=utf-8;" });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `tekio_requisiciones_repuestos_${vista.toLowerCase()}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      {/* KPIs */}
      {data && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <div className="p-4 rounded-2xl border border-amber-200 bg-amber-50/70">
            <p className="text-[11px] font-bold uppercase text-amber-800">Pendientes</p>
            <p className="text-2xl font-black text-amber-950 tabular-nums mt-1">
              {data.kpis.pendientes}
            </p>
          </div>
          <div className="p-4 rounded-2xl border border-blue-200 bg-blue-50/70">
            <p className="text-[11px] font-bold uppercase text-blue-800">En Compra</p>
            <p className="text-2xl font-black text-blue-950 tabular-nums mt-1">
              {data.kpis.en_compra}
            </p>
          </div>
          <div className="p-4 rounded-2xl border border-emerald-200 bg-emerald-50/70">
            <p className="text-[11px] font-bold uppercase text-emerald-800">Recibidos (Almacén)</p>
            <p className="text-2xl font-black text-emerald-950 tabular-nums mt-1">
              {data.kpis.recibidos}
            </p>
          </div>
          <div className="p-4 rounded-2xl border border-neutral-200 bg-white">
            <p className="text-[11px] font-bold uppercase text-neutral-500">Instalados</p>
            <p className="text-2xl font-black text-[#191818] tabular-nums mt-1">
              {data.kpis.instalados}
            </p>
          </div>
          <div className="p-4 rounded-2xl border border-red-200 bg-red-50/70">
            <p className="text-[11px] font-bold uppercase text-red-700">Prioridad ALTA</p>
            <p className="text-2xl font-black text-red-900 tabular-nums mt-1">
              {data.kpis.alta_prioridad_pendiente}
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Barra de Controles */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-4 rounded-2xl border border-neutral-200">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setVista("SERIAL")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
              vista === "SERIAL"
                ? "bg-[#E85A28] text-white"
                : "bg-[#F6F6F6] text-neutral-700 hover:bg-neutral-200"
            }`}
          >
            <List className="w-3.5 h-3.5" />
            Vista por Serial
          </button>
          <button
            type="button"
            onClick={() => setVista("AGRUPADA")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
              vista === "AGRUPADA"
                ? "bg-[#E85A28] text-white"
                : "bg-[#F6F6F6] text-neutral-700 hover:bg-neutral-200"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            Vista Agrupada para Comprar
          </button>

          <select
            value={filtroEstado}
            onChange={(e) => setFiltroEstado(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs font-semibold"
          >
            <option value="TODOS">Todos los estados</option>
            <option value="PENDIENTE">PENDIENTE</option>
            <option value="EN_COMPRA">EN_COMPRA</option>
            <option value="RECIBIDO">RECIBIDO</option>
            <option value="INSTALADO">INSTALADO</option>
          </select>

          <select
            value={filtroPrioridad}
            onChange={(e) => setFiltroPrioridad(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs font-semibold"
          >
            <option value="TODAS">Todas las prioridades</option>
            <option value="ALTA">ALTA</option>
            <option value="MEDIA">MEDIA</option>
            <option value="BAJA">BAJA</option>
          </select>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar serial o repuesto..."
              className="pl-8 pr-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs w-52"
            />
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={copiarListaWhatsApp}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-300 bg-emerald-50 text-emerald-800 text-xs font-bold cursor-pointer"
          >
            {copiadoWa ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            {copiadoWa ? "Copiado" : "Copiar WhatsApp"}
          </button>
          <button
            type="button"
            onClick={exportarCsv}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs font-bold text-[#191818] cursor-pointer"
          >
            <Download className="w-3.5 h-3.5 text-[#E85A28]" />
            Exportar Excel/CSV
          </button>
          <button
            type="button"
            onClick={() => void cargar()}
            className="p-2 rounded-xl border border-neutral-300 bg-white text-neutral-700 cursor-pointer"
            title="Actualizar"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {/* Tabla */}
      <div className="bg-white rounded-2xl border border-neutral-200 overflow-hidden">
        {cargando ? (
          <div className="p-8 text-center text-xs text-neutral-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[#E85A28]" />
            Cargando requisiciones...
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="p-10 text-center text-sm text-neutral-500 flex flex-col items-center gap-2">
            <ShoppingBag className="w-7 h-7 text-neutral-300" />
            <span>No hay requisiciones de repuestos para los filtros seleccionados.</span>
          </div>
        ) : vista === "AGRUPADA" ? (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                <tr>
                  <th className="px-4 py-3">Cantidad</th>
                  <th className="px-4 py-3">Repuesto Solicitado</th>
                  <th className="px-4 py-3">Prioridad Máx.</th>
                  <th className="px-4 py-3">Seriales Asociados</th>
                  <th className="px-4 py-3">Requisiciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.resumen_agrupado.map((g, i) => (
                  <tr key={i} className="hover:bg-[#F6F6F6]/60">
                    <td className="px-4 py-3 font-black text-base text-[#E85A28] tabular-nums">
                      {g.cantidad}x
                    </td>
                    <td className="px-4 py-3 font-bold text-[#191818]">{g.repuesto}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full border text-[10px] font-bold ${badgePrioridad(
                          g.prioridad_max
                        )}`}
                      >
                        {g.prioridad_max}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-neutral-700">
                      {g.seriales.join(", ")}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-neutral-500">
                      {g.codigos.join(", ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                <tr>
                  <th className="px-4 py-3">Código / Serial</th>
                  <th className="px-4 py-3">Marca / Modelo</th>
                  <th className="px-4 py-3">Repuesto Faltante</th>
                  <th className="px-4 py-3">Prioridad</th>
                  <th className="px-4 py-3">Observaciones Técnico</th>
                  <th className="px-4 py-3">Estado</th>
                  {puedeGestionar && <th className="px-4 py-3 text-right">Acción Rápida</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.items.map((r) => (
                  <tr key={r.id} className="hover:bg-[#F6F6F6]/60">
                    <td className="px-4 py-3">
                      <p className="font-mono font-black text-[#E85A28]">{r.codigo}</p>
                      <p className="font-mono text-[11px] font-bold text-[#191818]">
                        {r.serial_equipo}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-neutral-700 font-medium">
                      {r.marca_modelo || "—"}
                    </td>
                    <td className="px-4 py-3 font-bold text-[#191818]">
                      {r.repuesto_solicitado}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full border text-[10px] font-bold ${badgePrioridad(
                          r.prioridad
                        )}`}
                      >
                        {r.prioridad}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-[11px] text-neutral-600 max-w-xs">
                      {r.observaciones_tecnico || "—"}
                      {r.tecnico_nombre && (
                        <p className="text-[10px] text-neutral-400 mt-0.5">
                          Téc: {r.tecnico_nombre}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${badgeEstado(
                          r.estado
                        )}`}
                      >
                        {r.estado}
                      </span>
                    </td>
                    {puedeGestionar && (
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1">
                          {r.estado === "PENDIENTE" && (
                            <button
                              type="button"
                              disabled={actualizandoId === r.id}
                              onClick={() => void cambiarEstado(r, "EN_COMPRA")}
                              className="px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-[11px] font-bold cursor-pointer"
                            >
                              En Compra
                            </button>
                          )}
                          {(r.estado === "PENDIENTE" || r.estado === "EN_COMPRA") && (
                            <button
                              type="button"
                              disabled={actualizandoId === r.id}
                              onClick={() => void cambiarEstado(r, "RECIBIDO")}
                              className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-bold cursor-pointer"
                            >
                              Recibido
                            </button>
                          )}
                          {r.estado === "RECIBIDO" && (
                            <button
                              type="button"
                              disabled={actualizandoId === r.id}
                              onClick={() => void cambiarEstado(r, "INSTALADO")}
                              className="px-2.5 py-1 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-[11px] font-bold cursor-pointer"
                            >
                              Instalado
                            </button>
                          )}
                        </div>
                      </td>
                    )}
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
