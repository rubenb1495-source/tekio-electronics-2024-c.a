"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  FileSpreadsheet,
  FileText,
  MessageCircle,
  PlusCircle,
  RefreshCw,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, descargarPdfApi, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

import { usarAutoRefresco } from "@/lib/autoSync";
const CATEGORIAS = [
  { valor: "LAPTOP", etiqueta: "Laptop" },
  { valor: "IPAD_TABLET", etiqueta: "iPad / Tablet" },
  { valor: "COMPONENTE", etiqueta: "Componente (RAM/SSD)" },
  { valor: "ACCESORIO", etiqueta: "Accesorio" },
  { valor: "OTRO", etiqueta: "Otro" },
];

const MEDIOS = [
  { valor: "WHATSAPP", etiqueta: "WhatsApp" },
  { valor: "PASILLO_TIENDA", etiqueta: "Pasillo / Tienda" },
  { valor: "INSTAGRAM", etiqueta: "Instagram" },
  { valor: "TIKTOK", etiqueta: "TikTok" },
  { valor: "FACEBOOK", etiqueta: "Facebook" },
  { valor: "LLAMADA", etiqueta: "Llamada" },
  { valor: "REFERIDO", etiqueta: "Referido" },
  { valor: "OTRO", etiqueta: "Otro" },
];

interface ReporteDemandaResp {
  total_solicitudes: number;
  total_unidades: number;
  productos_unicos: number;
  resumen_medios: Record<string, number>;
  items: Array<{
    producto_solicitado: string;
    categoria: string;
    veces_pedido: number;
    unidades_totales: number;
    desglose_medios: Record<string, number>;
    ultima_fecha: string | null;
    notas: string[];
    telefonos_clientes: string[];
  }>;
  detalle: Array<{
    id: number;
    fecha: string | null;
    sucursal: string;
    usuario_nombre: string;
    categoria: string;
    producto_solicitado: string;
    especificaciones_o_nota: string;
    cantidad_solicitada: number;
    medio_contacto: string;
    medio_etiqueta: string;
    telefono_cliente: string;
  }>;
  texto_whatsapp: string;
}

export default function VistaDemandaSinStock() {
  const { usuario } = usarSesion();
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [sugerencias, setSugerencias] = useState<string[]>([]);
  const [reporte, setReporte] = useState<ReporteDemandaResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);

  // Formulario ágil 10 segundos
  const [sucursalId, setSucursalId] = useState("");
  const [categoria, setCategoria] = useState("LAPTOP");
  const [producto, setProducto] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [medio, setMedio] = useState("WHATSAPP");
  const [telefono, setTelefono] = useState("");
  const [notas, setNotas] = useState("");

  // Filtros reporte
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroCategoria, setFiltroCategoria] = useState("TODAS");
  const [filtroMedio, setFiltroMedio] = useState("TODOS");

  const puedeExportar = Boolean(
    usuario &&
      ["DIRECCION", "ADMINISTRACION", "LIDER_VENTAS", "LOGISTICA"].includes(usuario.rol)
  );

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (filtroSucursal) params.set("sucursal", filtroSucursal);
      if (filtroCategoria && filtroCategoria !== "TODAS") params.set("categoria", filtroCategoria);
      if (filtroMedio && filtroMedio !== "TODOS") params.set("medio_contacto", filtroMedio);
      const qs = params.toString() ? `?${params.toString()}` : "";

      const [rep, sucs, sugs] = await Promise.all([
        solicitarApi<ReporteDemandaResp>(`/api/ventas/demanda-sin-stock/reporte${qs}`),
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<string[]>("/api/ventas/demanda-sin-stock/sugerencias"),
      ]);
      setReporte(rep);
      setSucursales(sucs);
      setSugerencias(sugs);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el reporte de demanda sin stock."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroSucursal, filtroCategoria, filtroMedio]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  useEffect(() => {
    if (!sucursalId && usuario?.sucursal?.id) {
      setSucursalId(String(usuario.sucursal.id));
    }
  }, [usuario?.sucursal?.id, sucursalId]);

  const registrar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!producto.trim()) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/ventas/demanda-sin-stock", {
        method: "POST",
        body: JSON.stringify({
          sucursal_id: sucursalId ? Number(sucursalId) : null,
          categoria,
          producto_solicitado: producto.trim(),
          cantidad_solicitada: Math.max(1, Number(cantidad) || 1),
          medio_contacto: medio,
          telefono_cliente: telefono.trim(),
          especificaciones_o_nota: notas.trim(),
        }),
      });
      setProducto("");
      setCantidad("1");
      setTelefono("");
      setNotas("");
      setExito("Solicitud sin stock registrada para Compras Futuras.");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo registrar la solicitud."
      );
    } finally {
      setGuardando(false);
    }
  };

  const copiarWhatsapp = async () => {
    if (!reporte?.texto_whatsapp) return;
    await navigator.clipboard.writeText(reporte.texto_whatsapp);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 3000);
  };

  const abrirWhatsapp = () => {
    if (!reporte?.texto_whatsapp) return;
    window.open(
      `https://wa.me/?text=${encodeURIComponent(reporte.texto_whatsapp)}`,
      "_blank",
      "noopener,noreferrer"
    );
  };

  const exportar = async (tipo: "excel" | "pdf") => {
    try {
      const params = new URLSearchParams();
      if (filtroSucursal) params.set("sucursal", filtroSucursal);
      if (filtroCategoria !== "TODAS") params.set("categoria", filtroCategoria);
      if (filtroMedio !== "TODOS") params.set("medio_contacto", filtroMedio);
      const qs = params.toString() ? `?${params.toString()}` : "";
      const ext = tipo === "pdf" ? "pdf" : "xlsx";
      await descargarPdfApi(
        `/api/ventas/demanda-sin-stock/reporte/${tipo}${qs}`,
        `Demanda_Sin_Stock_Tekio.${ext}`
      );
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error al exportar.");
    }
  };

  const maxVeces = Math.max(1, ...(reporte?.items.map((i) => i.veces_pedido) ?? [1]));

  return (
    <div className="space-y-5">
      {/* Formulario rápido 10 segundos */}
      <form
        onSubmit={registrar}
        className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm space-y-3"
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-[#E85A28]" />
            <h3 className="text-sm font-black text-[#191818]">
              Registro Rápido · Producto Pedido sin Stock
            </h3>
          </div>
          <span className="text-[11px] font-semibold text-neutral-500">
            Alimenta el reporte de Compras Futuras
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
          <div className="md:col-span-4">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Producto / Modelo solicitado *
            </label>
            <input
              type="text"
              required
              list="sugerencias-demanda"
              value={producto}
              onChange={(e) => setProducto(e.target.value)}
              placeholder="Ej. Lenovo ThinkPad T14 i5 16GB"
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            />
            <datalist id="sugerencias-demanda">
              {sugerencias.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </div>

          <div className="md:col-span-2">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Categoría
            </label>
            <select
              value={categoria}
              onChange={(e) => setCategoria(e.target.value)}
              className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            >
              {CATEGORIAS.map((c) => (
                <option key={c.valor} value={c.valor}>
                  {c.etiqueta}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Medio de contacto
            </label>
            <select
              value={medio}
              onChange={(e) => setMedio(e.target.value)}
              className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            >
              {MEDIOS.map((m) => (
                <option key={m.valor} value={m.valor}>
                  {m.etiqueta}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Sede
            </label>
            <select
              value={sucursalId}
              onChange={(e) => setSucursalId(e.target.value)}
              className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            >
              <option value="">Sede actual</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Cantidad
            </label>
            <input
              type="number"
              min={1}
              max={500}
              value={cantidad}
              onChange={(e) => setCantidad(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            />
          </div>

          <div className="md:col-span-3">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Teléfono cliente (opcional)
            </label>
            <input
              type="text"
              value={telefono}
              onChange={(e) => setTelefono(e.target.value)}
              placeholder="Para avisar cuando llegue"
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            />
          </div>

          <div className="md:col-span-6">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Especificaciones / Presupuesto (opcional)
            </label>
            <input
              type="text"
              value={notas}
              onChange={(e) => setNotas(e.target.value)}
              placeholder="Ej. Busca 16GB RAM / 512GB SSD, presupuesto ~$380"
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 text-sm bg-white"
            />
          </div>

          <div className="md:col-span-3 flex items-end">
            <button
              type="submit"
              disabled={guardando}
              className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-sm font-bold shadow-sm disabled:opacity-50"
            >
              <PlusCircle className="w-4 h-4" />
              {guardando ? "Guardando..." : "Registrar Demanda"}
            </button>
          </div>
        </div>
      </form>

      {error && (
        <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">
          {error}
        </div>
      )}
      {exito && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm font-medium">
          {exito}
        </div>
      )}

      {/* Barra de filtros y exportación del Reporte */}
      <div className="bg-white rounded-2xl border border-neutral-200 p-4 flex flex-wrap items-end justify-between gap-3 shadow-sm">
        <div className="flex flex-wrap items-end gap-2.5">
          <div>
            <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
              Sede
            </label>
            <select
              value={filtroSucursal}
              onChange={(e) => setFiltroSucursal(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
            >
              <option value="">Todas las sedes</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
              Categoría
            </label>
            <select
              value={filtroCategoria}
              onChange={(e) => setFiltroCategoria(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
            >
              <option value="TODAS">Todas</option>
              {CATEGORIAS.map((c) => (
                <option key={c.valor} value={c.valor}>
                  {c.etiqueta}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-bold uppercase text-neutral-500 mb-1">
              Medio
            </label>
            <select
              value={filtroMedio}
              onChange={(e) => setFiltroMedio(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-neutral-300 text-xs bg-white"
            >
              <option value="TODOS">Todos</option>
              {MEDIOS.map((m) => (
                <option key={m.valor} value={m.valor}>
                  {m.etiqueta}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-neutral-300 text-xs font-semibold text-neutral-700 hover:bg-neutral-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void copiarWhatsapp()}
            disabled={!reporte}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold"
          >
            {copiado ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            {copiado ? "Copiado" : "WhatsApp"}
          </button>
          <button
            type="button"
            onClick={abrirWhatsapp}
            disabled={!reporte}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-600 text-emerald-700 text-xs font-bold hover:bg-emerald-50"
          >
            <MessageCircle className="w-3.5 h-3.5" />
            wa.me
          </button>
          {puedeExportar && (
            <>
              <button
                type="button"
                onClick={() => void exportar("pdf")}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#191818] text-white text-xs font-bold hover:bg-neutral-800"
              >
                <FileText className="w-3.5 h-3.5" />
                PDF
              </button>
              <button
                type="button"
                onClick={() => void exportar("excel")}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#E85A28] text-white text-xs font-bold hover:bg-[#d14e20]"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" />
                Excel
              </button>
            </>
          )}
        </div>
      </div>

      {/* Distribución por medio de contacto */}
      {reporte && Object.keys(reporte.resumen_medios).length > 0 && (
        <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm">
          <p className="text-xs font-black uppercase text-neutral-500 mb-2.5">
            Distribución por Medio de Contacto ({reporte.total_solicitudes} solicitudes ·{" "}
            {reporte.total_unidades} unidades)
          </p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(reporte.resumen_medios).map(([k, v]) => {
              const etiq = MEDIOS.find((m) => m.valor === k)?.etiqueta ?? k;
              return (
                <div
                  key={k}
                  className="px-3 py-1.5 rounded-xl bg-neutral-100 border border-neutral-200 text-xs font-bold text-[#191818]"
                >
                  {etiq}: <span className="text-[#E85A28]">{v}</span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Reporte Agrupado para Compras Futuras */}
      <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-neutral-100">
          <h3 className="text-sm font-black text-[#191818]">
            Reporte de Compras Futuras (Más Pedidos sin Stock)
          </h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-500 font-bold">
              <tr>
                <th className="px-4 py-2.5 text-left">#</th>
                <th className="px-3 py-2.5 text-left">Producto Solicitado</th>
                <th className="px-3 py-2.5 text-right">Veces</th>
                <th className="px-3 py-2.5 text-right">Unidades</th>
                <th className="px-3 py-2.5 text-left">Desglose por Medio</th>
                <th className="px-4 py-2.5 text-left">Última vez</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {!reporte || reporte.items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-neutral-400">
                    Aún no hay solicitudes sin stock registradas con estos filtros.
                  </td>
                </tr>
              ) : (
                reporte.items.map((it, idx) => (
                  <tr key={it.producto_solicitado} className="hover:bg-neutral-50/70">
                    <td className="px-4 py-2.5 font-black text-neutral-400">#{idx + 1}</td>
                    <td className="px-3 py-2.5">
                      <p className="font-bold text-[#191818]">{it.producto_solicitado}</p>
                      <div className="w-48 h-1.5 bg-neutral-100 rounded-full overflow-hidden mt-1">
                        <div
                          className="h-full bg-[#E85A28] rounded-full"
                          style={{ width: `${Math.round((it.veces_pedido / maxVeces) * 100)}%` }}
                        />
                      </div>
                      {it.notas.length > 0 && (
                        <p className="text-[11px] text-neutral-500 mt-0.5">
                          {it.notas.join(" · ")}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right font-black text-[#E85A28]">
                      {it.veces_pedido}
                    </td>
                    <td className="px-3 py-2.5 text-right font-bold text-[#191818]">
                      {it.unidades_totales}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {Object.entries(it.desglose_medios).map(([mk, mv]) => (
                          <span
                            key={mk}
                            className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-neutral-100 text-neutral-700"
                          >
                            {(MEDIOS.find((m) => m.valor === mk)?.etiqueta ?? mk)}: {mv}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-xs text-neutral-500">
                      {it.ultima_fecha ? it.ultima_fecha.slice(0, 10) : "—"}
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
