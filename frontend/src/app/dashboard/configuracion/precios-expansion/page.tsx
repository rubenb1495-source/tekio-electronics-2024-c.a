"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  HardDrive,
  MemoryStick,
  Plus,
  RefreshCw,
  Save,
  ShieldAlert,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import { usarAutoRefresco } from "@/lib/autoSync";
import { usePermisos } from "@/lib/permisos";
import {
  ErrorApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface PrecioExpansionAdmin {
  id: number;
  codigo: string;
  tipo: "RAM" | "DISCO";
  modalidad: "ADICIONAL" | "CAMBIO";
  etiqueta: string;
  descripcion: string;
  sku_componente_referencia: string | null;
  precio_venta_usd: number;
  activo: boolean;
  orden_visual: number;
  updated_by_nombre?: string;
  updated_at?: string | null;
  costo_referencial_almacen_usd?: number | null;
}

interface RespuestaListaAdmin {
  puede_ver_costo_referencial: boolean;
  elementos: PrecioExpansionAdmin[];
}

export default function PaginaPreciosExpansion() {
  const permisos = usePermisos();
  const autorizado = permisos.puedeGestionarPreciosExpansion;

  const [elementos, setElementos] = useState<PrecioExpansionAdmin[]>([]);
  const [puedeVerCosto, setPuedeVerCosto] = useState(false);
  const [filtroTipo, setFiltroTipo] = useState<"TODOS" | "RAM" | "DISCO">("TODOS");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Edición inline por ID
  const [editMap, setEditMap] = useState<
    Record<
      number,
      {
        etiqueta: string;
        sku: string;
        precio: string;
        orden: string;
        activo: boolean;
      }
    >
  >({});
  const [guardandoId, setGuardandoId] = useState<number | null>(null);

  // Formulario de creación rápida
  const [codigoNuevo, setCodigoNuevo] = useState("");
  const [tipoNuevo, setTipoNuevo] = useState<"RAM" | "DISCO">("RAM");
  const [modalidadNueva, setModalidadNueva] = useState<"ADICIONAL" | "CAMBIO">("ADICIONAL");
  const [etiquetaNueva, setEtiquetaNueva] = useState("");
  const [descripcionNueva, setDescripcionNueva] = useState("");
  const [skuNuevo, setSkuNuevo] = useState("");
  const [precioNuevo, setPrecioNuevo] = useState("0");
  const [ordenNuevo, setOrdenNuevo] = useState("10");
  const [activoNuevo, setActivoNuevo] = useState(true);
  const [creando, setCreando] = useState(false);

  const cargar = useCallback(async () => {
    if (!autorizado) {
      setCargando(false);
      return;
    }
    setCargando(true);
    setError(null);
    try {
      const res = await solicitarApi<RespuestaListaAdmin>("/api/admin/precios-expansion");
      setElementos(res.elementos ?? []);
      setPuedeVerCosto(Boolean(res.puede_ver_costo_referencial));
      const mapa: typeof editMap = {};
      for (const item of res.elementos ?? []) {
        mapa[item.id] = {
          etiqueta: item.etiqueta,
          sku: item.sku_componente_referencia ?? "",
          precio: String(item.precio_venta_usd),
          orden: String(item.orden_visual),
          activo: item.activo,
        };
      }
      setEditMap(mapa);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la tabla de precios de expansión."
      );
    } finally {
      setCargando(false);
    }
  }, [autorizado]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, {
    deshabilitado: !autorizado || guardandoId !== null || creando,
  });

  if (!autorizado) {
    return (
      <div className="p-8 max-w-xl mx-auto mt-10 bg-white rounded-2xl border border-red-200 text-center space-y-3">
        <ShieldAlert className="w-10 h-10 text-red-600 mx-auto" />
        <h2 className="text-lg font-black text-[#191818]">Acceso Restringido</h2>
        <p className="text-sm text-neutral-600">
          La <strong>Tabla de Precios de Expansión</strong> es exclusiva para{" "}
          <strong>Dirección</strong>, <strong>Administración</strong> o usuarios con el
          permiso delegado <code>gestionar_precios_expansion</code>.
        </p>
      </div>
    );
  }

  const crearExpansion = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    if (!codigoNuevo.trim() || !etiquetaNueva.trim()) {
      setError("Indica un código único y una etiqueta visible para la expansión.");
      return;
    }
    setCreando(true);
    try {
      await solicitarApi("/api/admin/precios-expansion", {
        method: "POST",
        body: JSON.stringify({
          codigo: codigoNuevo.trim().toUpperCase(),
          tipo: tipoNuevo,
          modalidad: modalidadNueva,
          etiqueta: etiquetaNueva.trim(),
          descripcion: descripcionNueva.trim(),
          sku_componente_referencia: skuNuevo.trim() || null,
          precio_venta_usd: Number(precioNuevo) || 0,
          activo: activoNuevo,
          orden_visual: Number(ordenNuevo) || 0,
        }),
      });
      setExito(`Expansión '${etiquetaNueva.trim()}' creada correctamente.`);
      setCodigoNuevo("");
      setEtiquetaNueva("");
      setDescripcionNueva("");
      setSkuNuevo("");
      setPrecioNuevo("0");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo crear el precio de expansión."
      );
    } finally {
      setCreando(false);
    }
  };

  const guardarFila = async (id: number) => {
    const ed = editMap[id];
    if (!ed) return;
    setError(null);
    setExito(null);
    setGuardandoId(id);
    try {
      await solicitarApi(`/api/admin/precios-expansion/${id}`, {
        method: "PATCH",
        body: JSON.stringify({
          etiqueta: ed.etiqueta.trim(),
          sku_componente_referencia: ed.sku.trim() || null,
          precio_venta_usd: Number(ed.precio) || 0,
          orden_visual: Number(ed.orden) || 0,
          activo: ed.activo,
        }),
      });
      setExito("Precio de expansión actualizado.");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo guardar el cambio."
      );
    } finally {
      setGuardandoId(null);
    }
  };

  const eliminarFila = async (item: PrecioExpansionAdmin) => {
    if (!window.confirm(`¿Eliminar definitivamente '${item.etiqueta}' (${item.codigo})?`)) {
      return;
    }
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/admin/precios-expansion/${item.id}`, {
        method: "DELETE",
      });
      setExito(`Eliminado '${item.etiqueta}'.`);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo eliminar el registro."
      );
    }
  };

  const visibles = elementos.filter((el) =>
    filtroTipo === "TODOS" ? true : el.tipo === filtroTipo
  );

  return (
    <div className="space-y-5">
      {/* Cabecera */}
      <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-[#FDF0EB] text-[#E85A28] flex items-center justify-center">
            <SlidersHorizontal className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-xl font-black text-[#191818]">
              Tabla de Precios de Expansión (RAM y Disco)
            </h1>
            <p className="text-xs text-neutral-500">
              Administra los precios de venta que alimentan al Cotizador de Asesores (sin bloqueo de stock).
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void cargar()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-200 bg-white hover:bg-neutral-50 text-xs font-bold text-neutral-700 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
          Recargar
        </button>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-medium flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Formulario de nueva expansión */}
      <form
        onSubmit={crearExpansion}
        className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-xs space-y-3"
      >
        <h2 className="text-sm font-black text-[#191818] flex items-center gap-1.5">
          <Plus className="w-4 h-4 text-[#E85A28]" />
          Agregar opción de expansión
        </h2>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Código único *
            </label>
            <input
              type="text"
              value={codigoNuevo}
              onChange={(e) => setCodigoNuevo(e.target.value)}
              placeholder="Ej. RAM_8GB_DDR4_ADIC"
              required
              className="w-full px-3 py-2 rounded-xl border border-neutral-200 text-xs uppercase focus:outline-none focus:border-[#E85A28]"
            />
          </div>

          <div>
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Tipo *
            </label>
            <select
              value={tipoNuevo}
              onChange={(e) => setTipoNuevo(e.target.value as "RAM" | "DISCO")}
              className="w-full px-3 py-2 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:border-[#E85A28]"
            >
              <option value="RAM">RAM</option>
              <option value="DISCO">DISCO (SSD)</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Modalidad *
            </label>
            <select
              value={modalidadNueva}
              onChange={(e) => setModalidadNueva(e.target.value as "ADICIONAL" | "CAMBIO")}
              className="w-full px-3 py-2 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:border-[#E85A28]"
            >
              <option value="ADICIONAL">ADICIONAL</option>
              <option value="CAMBIO">CAMBIO</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Precio Venta USD *
            </label>
            <input
              type="number"
              min="0"
              step="0.01"
              value={precioNuevo}
              onChange={(e) => setPrecioNuevo(e.target.value)}
              required
              className="w-full px-3 py-2 rounded-xl border border-neutral-200 text-xs font-bold focus:outline-none focus:border-[#E85A28]"
            />
          </div>

          <div className="sm:col-span-2">
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              Etiqueta visible para asesores *
            </label>
            <input
              type="text"
              value={etiquetaNueva}
              onChange={(e) => setEtiquetaNueva(e.target.value)}
              placeholder="Ej. +8GB RAM DDR4 Adicional / Cambio SSD 256GB → 512GB"
              required
              className="w-full px-3 py-2 rounded-xl border border-neutral-200 text-xs focus:outline-none focus:border-[#E85A28]"
            />
          </div>

          <div>
            <label className="block text-[11px] font-bold text-neutral-600 mb-1">
              SKU Ref. Depósito (opcional)
            </label>
            <input
              type="text"
              value={skuNuevo}
              onChange={(e) => setSkuNuevo(e.target.value)}
              placeholder="Ej. RAM-DDR4-8GB"
              className="w-full px-3 py-2 rounded-xl border border-neutral-200 text-xs uppercase focus:outline-none focus:border-[#E85A28]"
            />
          </div>

          <div className="flex items-end gap-2">
            <div className="w-20">
              <label className="block text-[11px] font-bold text-neutral-600 mb-1">
                Orden
              </label>
              <input
                type="number"
                min="0"
                value={ordenNuevo}
                onChange={(e) => setOrdenNuevo(e.target.value)}
                className="w-full px-2.5 py-2 rounded-xl border border-neutral-200 text-xs focus:outline-none focus:border-[#E85A28]"
              />
            </div>
            <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-neutral-700 pb-2 cursor-pointer">
              <input
                type="checkbox"
                checked={activoNuevo}
                onChange={(e) => setActivoNuevo(e.target.checked)}
                className="rounded border-neutral-300 text-[#E85A28]"
              />
              Activo
            </label>
            <button
              type="submit"
              disabled={creando}
              className="flex-1 py-2 px-3 rounded-xl bg-[#E85A28] hover:bg-[#d14d20] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
            >
              {creando ? "Guardando..." : "Agregar"}
            </button>
          </div>
        </div>
      </form>

      {/* Tabla editable inline */}
      <div className="bg-white rounded-2xl border border-neutral-200 shadow-xs overflow-hidden">
        <div className="p-4 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            {(["TODOS", "RAM", "DISCO"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setFiltroTipo(t)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition-colors ${
                  filtroTipo === t
                    ? "bg-[#E85A28] text-white"
                    : "bg-neutral-100 text-neutral-600 hover:bg-neutral-200"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
          <span className="text-xs text-neutral-500">
            {visibles.length} registro(s) · Solo filas activas con precio &gt; $0 aparecen en el cotizador.
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-neutral-50 border-b border-neutral-200 text-left text-[11px] font-bold text-neutral-500 uppercase">
                <th className="py-2.5 px-3">Tipo / Código</th>
                <th className="py-2.5 px-3">Etiqueta visible</th>
                <th className="py-2.5 px-3">SKU Ref. Depósito</th>
                {puedeVerCosto && (
                  <th className="py-2.5 px-3 text-right">Costo Ref. Almacén</th>
                )}
                <th className="py-2.5 px-3 text-right">Precio Venta USD</th>
                <th className="py-2.5 px-3 text-center">Orden</th>
                <th className="py-2.5 px-3 text-center">Activo</th>
                <th className="py-2.5 px-3 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {visibles.length === 0 ? (
                <tr>
                  <td
                    colSpan={puedeVerCosto ? 8 : 7}
                    className="py-10 text-center text-neutral-500"
                  >
                    No hay precios de expansión cargados todavía. Usa el formulario superior para crear los primeros.
                  </td>
                </tr>
              ) : (
                visibles.map((item) => {
                  const ed = editMap[item.id] ?? {
                    etiqueta: item.etiqueta,
                    sku: item.sku_componente_referencia ?? "",
                    precio: String(item.precio_venta_usd),
                    orden: String(item.orden_visual),
                    activo: item.activo,
                  };
                  return (
                    <tr key={item.id} className="hover:bg-neutral-50/70">
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <div className="flex items-center gap-1.5">
                          {item.tipo === "RAM" ? (
                            <MemoryStick className="w-3.5 h-3.5 text-[#E85A28]" />
                          ) : (
                            <HardDrive className="w-3.5 h-3.5 text-[#E85A28]" />
                          )}
                          <span className="font-black text-[#191818]">{item.codigo}</span>
                        </div>
                        <span className="text-[10px] text-neutral-500">
                          {item.tipo} · {item.modalidad}
                        </span>
                      </td>

                      <td className="py-2.5 px-3 min-w-[220px]">
                        <input
                          type="text"
                          value={ed.etiqueta}
                          onChange={(e) =>
                            setEditMap((prev) => ({
                              ...prev,
                              [item.id]: { ...ed, etiqueta: e.target.value },
                            }))
                          }
                          className="w-full px-2.5 py-1.5 rounded-lg border border-neutral-200 text-xs focus:outline-none focus:border-[#E85A28]"
                        />
                      </td>

                      <td className="py-2.5 px-3 min-w-[140px]">
                        <input
                          type="text"
                          value={ed.sku}
                          onChange={(e) =>
                            setEditMap((prev) => ({
                              ...prev,
                              [item.id]: { ...ed, sku: e.target.value },
                            }))
                          }
                          placeholder="—"
                          className="w-full px-2.5 py-1.5 rounded-lg border border-neutral-200 text-xs uppercase focus:outline-none focus:border-[#E85A28]"
                        />
                      </td>

                      {puedeVerCosto && (
                        <td className="py-2.5 px-3 text-right whitespace-nowrap text-neutral-500 font-semibold">
                          {item.costo_referencial_almacen_usd !== undefined &&
                          item.costo_referencial_almacen_usd !== null
                            ? formatearUsd(item.costo_referencial_almacen_usd)
                            : "—"}
                        </td>
                      )}

                      <td className="py-2.5 px-3 text-right">
                        <input
                          type="number"
                          min="0"
                          step="0.01"
                          value={ed.precio}
                          onChange={(e) =>
                            setEditMap((prev) => ({
                              ...prev,
                              [item.id]: { ...ed, precio: e.target.value },
                            }))
                          }
                          className="w-24 text-right px-2 py-1.5 rounded-lg border border-neutral-200 text-xs font-black text-[#E85A28] focus:outline-none focus:border-[#E85A28]"
                        />
                      </td>

                      <td className="py-2.5 px-3 text-center">
                        <input
                          type="number"
                          min="0"
                          value={ed.orden}
                          onChange={(e) =>
                            setEditMap((prev) => ({
                              ...prev,
                              [item.id]: { ...ed, orden: e.target.value },
                            }))
                          }
                          className="w-16 text-center px-2 py-1.5 rounded-lg border border-neutral-200 text-xs focus:outline-none focus:border-[#E85A28]"
                        />
                      </td>

                      <td className="py-2.5 px-3 text-center">
                        <input
                          type="checkbox"
                          checked={ed.activo}
                          onChange={(e) =>
                            setEditMap((prev) => ({
                              ...prev,
                              [item.id]: { ...ed, activo: e.target.checked },
                            }))
                          }
                          className="w-4 h-4 rounded border-neutral-300 text-[#E85A28] cursor-pointer"
                        />
                      </td>

                      <td className="py-2.5 px-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => void guardarFila(item.id)}
                            disabled={guardandoId === item.id}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#191818] hover:bg-neutral-800 disabled:opacity-50 text-white text-[11px] font-bold cursor-pointer"
                          >
                            <Save className="w-3 h-3" />
                            Guardar
                          </button>
                          <button
                            type="button"
                            onClick={() => void eliminarFila(item)}
                            className="p-1.5 rounded-lg text-red-500 hover:bg-red-50 cursor-pointer"
                            title="Eliminar"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
