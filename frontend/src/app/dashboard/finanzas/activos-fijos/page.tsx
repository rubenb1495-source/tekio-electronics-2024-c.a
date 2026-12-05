"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRightLeft,
  Ban,
  Building2,
  CheckCircle2,
  Edit3,
  FileDown,
  FileSpreadsheet,
  Plus,
  Search,
  Upload,
  X,
} from "lucide-react";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
  subirArchivoApi,
} from "@/servicios/api";
import type { InstrumentoFinanciero } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
interface SucursalResumen {
  sucursal_id: number | null;
  sucursal: string;
  tipo: string;
  cantidad_items: number;
  cantidad_unidades: number;
  valor_total_usd: number;
}

interface ActivoFijoItem {
  id: number;
  codigo_activo: string;
  sucursal_id: number | null;
  sucursal: string;
  ubicacion_interna: string;
  categoria: string;
  descripcion: string;
  marca: string;
  modelo: string;
  serial: string;
  cantidad: number;
  costo_unitario_usd: number;
  valor_total_usd: number;
  estado: string;
  fecha_adquisicion: string | null;
  responsable: string;
  es_apertura_inicial: boolean;
  observaciones: string;
}

interface RespuestaActivosFijos {
  items: ActivoFijoItem[];
  resumen_global: {
    total_registros: number;
    total_unidades: number;
    valor_total_usd: number;
  };
  resumen_por_sucursal: SucursalResumen[];
  sucursales: { id: number; nombre: string; tipo: string }[];
  categorias: string[];
  estados: string[];
}

interface FilaPreviewImport {
  fila: number;
  valida: boolean;
  errores: string[];
  sucursal_o_almacen: string;
  ubicacion_interna: string;
  codigo_activo: string;
  categoria: string;
  descripcion: string;
  marca: string;
  modelo: string;
  serial: string;
  cantidad: number;
  costo_unitario_usd: number;
  valor_total_usd: number;
  estado: string;
  fecha_adquisicion: string | null;
  responsable: string;
  observaciones: string;
}

interface PreviewImportResp {
  total_filas: number;
  validas: number;
  con_error: number;
  valor_total_usd: number;
  filas: FilaPreviewImport[];
}

const ETIQUETAS_CAT: Record<string, string> = {
  MOBILIARIO_EQUIPO: "Mobiliario y Equipo",
  COMPUTACION_OFICINA: "Computación / Oficina",
  HERRAMIENTAS_TALLER: "Herramientas de Taller",
  AIRE_REFRIGERACION: "Aire / Refrigeración",
  SEGURIDAD_CAMARAS: "Seguridad / Cámaras",
  TV_SENALIZACION: "TV / Señalización",
  VEHICULOS: "Vehículos",
  OTROS: "Otros",
};

export default function PaginaActivosFijos() {
  const hoy = fechaHoyCaracas();
  const [datos, setDatos] = useState<RespuestaActivosFijos | null>(null);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [ultimoTrasladoMovId, setUltimoTrasladoMovId] = useState<number | null>(null);

  // Filtros
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroCategoria, setFiltroCategoria] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [buscar, setBuscar] = useState("");

  // Modal Alta / Edición
  const [modalForm, setModalForm] = useState(false);
  const [editando, setEditando] = useState<ActivoFijoItem | null>(null);
  const [codigoActivo, setCodigoActivo] = useState("");
  const [sucursalId, setSucursalId] = useState("");
  const [ubicacionInterna, setUbicacionInterna] = useState("");
  const [categoria, setCategoria] = useState("MOBILIARIO_EQUIPO");
  const [descripcion, setDescripcion] = useState("");
  const [marca, setMarca] = useState("");
  const [modelo, setModelo] = useState("");
  const [serial, setSerial] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [costoUnit, setCostoUnit] = useState("");
  const [estado, setEstado] = useState("OPERATIVO");
  const [fechaAdq, setFechaAdq] = useState(hoy);
  const [responsable, setResponsable] = useState("");
  const [esApertura, setEsApertura] = useState(true);
  const [formaPago, setFormaPago] = useState<"CONTADO" | "CREDITO">("CONTADO");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [refPago, setRefPago] = useState("");
  const [observaciones, setObservaciones] = useState("");
  const [guardando, setGuardando] = useState(false);

  // Modal Traslado
  const [activoTraslado, setActivoTraslado] = useState<ActivoFijoItem | null>(null);
  const [trasladoDestinoId, setTrasladoDestinoId] = useState("");
  const [trasladoUbic, setTrasladoUbic] = useState("");
  const [trasladoResp, setTrasladoResp] = useState("");
  const [trasladoMotivo, setTrasladoMotivo] = useState("");

  // Modal Baja
  const [activoBaja, setActivoBaja] = useState<ActivoFijoItem | null>(null);
  const [motivoBaja, setMotivoBaja] = useState("");

  // Modal Carga Masiva Excel
  const [modalImport, setModalImport] = useState(false);
  const [previewImport, setPreviewImport] = useState<PreviewImportResp | null>(null);
  const [importando, setImportando] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (filtroSucursal) qs.set("sucursal", filtroSucursal);
      if (filtroCategoria) qs.set("categoria", filtroCategoria);
      if (filtroEstado) qs.set("estado", filtroEstado);
      if (buscar.trim()) qs.set("buscar", buscar.trim());
      const [resp, insts] = await Promise.all([
        solicitarApi<RespuestaActivosFijos>(`/api/activos-fijos?${qs.toString()}`),
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true").catch(() => []),
      ]);
      setDatos(resp);
      setInstrumentos(insts);
      if (resp.sucursales.length > 0 && !sucursalId) {
        setSucursalId(String(resp.sucursales[0].id));
      }
      if (insts.length > 0 && !instrumentoId) {
        setInstrumentoId(String(insts[0].id));
      }
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar Activos Fijos.");
    } finally {
      setCargando(false);
    }
  }, [filtroSucursal, filtroCategoria, filtroEstado, buscar, sucursalId, instrumentoId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const abrirModalNuevo = () => {
    setEditando(null);
    setCodigoActivo("");
    setUbicacionInterna("");
    setCategoria("MOBILIARIO_EQUIPO");
    setDescripcion("");
    setMarca("");
    setModelo("");
    setSerial("");
    setCantidad("1");
    setCostoUnit("");
    setEstado("OPERATIVO");
    setFechaAdq(hoy);
    setResponsable("");
    setEsApertura(true);
    setFormaPago("CONTADO");
    setRefPago("");
    setObservaciones("");
    setModalForm(true);
  };

  const abrirModalEditar = (af: ActivoFijoItem) => {
    setEditando(af);
    setCodigoActivo(af.codigo_activo);
    setSucursalId(af.sucursal_id ? String(af.sucursal_id) : "");
    setUbicacionInterna(af.ubicacion_interna);
    setCategoria(af.categoria);
    setDescripcion(af.descripcion);
    setMarca(af.marca);
    setModelo(af.modelo);
    setSerial(af.serial);
    setCantidad(String(af.cantidad));
    setCostoUnit(String(af.costo_unitario_usd));
    setEstado(af.estado);
    setFechaAdq(af.fecha_adquisicion || hoy);
    setResponsable(af.responsable);
    setEsApertura(af.es_apertura_inicial);
    setObservaciones(af.observaciones);
    setModalForm(true);
  };

  const guardarActivo = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      if (editando) {
        await solicitarApi(`/api/activos-fijos/${editando.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            ubicacion_interna: ubicacionInterna.trim(),
            categoria,
            descripcion: descripcion.trim(),
            marca: marca.trim(),
            modelo: modelo.trim(),
            serial: serial.trim(),
            cantidad: Number(cantidad) || 1,
            costo_unitario_usd: Number(costoUnit || 0),
            estado,
            fecha_adquisicion: fechaAdq || null,
            responsable: responsable.trim(),
            observaciones: observaciones.trim(),
          }),
        });
        setExito(`Activo ${editando.codigo_activo} actualizado correctamente.`);
      } else {
        const res = await solicitarApi<ActivoFijoItem>("/api/activos-fijos", {
          method: "POST",
          body: JSON.stringify({
            codigo_activo: codigoActivo.trim(),
            sucursal_id: sucursalId ? Number(sucursalId) : null,
            ubicacion_interna: ubicacionInterna.trim(),
            categoria,
            descripcion: descripcion.trim(),
            marca: marca.trim(),
            modelo: modelo.trim(),
            serial: serial.trim(),
            cantidad: Number(cantidad) || 1,
            costo_unitario_usd: Number(costoUnit || 0),
            estado,
            fecha_adquisicion: fechaAdq || null,
            responsable: responsable.trim(),
            es_apertura_inicial: esApertura,
            forma_pago: formaPago,
            instrumento_id: !esApertura && formaPago === "CONTADO" ? Number(instrumentoId) : null,
            referencia_pago: refPago.trim(),
            observaciones: observaciones.trim(),
          }),
        });
        setExito(`Activo ${res.codigo_activo} registrado y contabilizado en Balance General.`);
      }
      setModalForm(false);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar el activo fijo.");
    } finally {
      setGuardando(false);
    }
  };

  const confirmarTraslado = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!activoTraslado) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    setUltimoTrasladoMovId(null);
    try {
      const res = await solicitarApi<{ mensaje: string; movimiento_id: number }>(
        `/api/activos-fijos/${activoTraslado.id}/trasladar`,
        {
          method: "POST",
          body: JSON.stringify({
            sucursal_destino_id: Number(trasladoDestinoId),
            ubicacion_interna: trasladoUbic.trim(),
            responsable: trasladoResp.trim(),
            motivo: trasladoMotivo.trim(),
          }),
        }
      );
      setExito(res.mensaje);
      setUltimoTrasladoMovId(res.movimiento_id);
      setActivoTraslado(null);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo trasladar el activo.");
    } finally {
      setGuardando(false);
    }
  };

  const confirmarBaja = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!activoBaja) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/activos-fijos/${activoBaja.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          estado: "DESINCORPORADO",
          motivo: motivoBaja.trim(),
        }),
      });
      setExito(`Activo ${activoBaja.codigo_activo} desincorporado y contabilizado.`);
      setActivoBaja(null);
      setMotivoBaja("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo desincorporar el activo.");
    } finally {
      setGuardando(false);
    }
  };

  const manejarArchivoPreview = async (file: File) => {
    setImportando(true);
    setError(null);
    setPreviewImport(null);
    try {
      const fd = new FormData();
      fd.append("archivo", file);
      const res = await subirArchivoApi<PreviewImportResp>("/api/activos-fijos/importar/preview", fd);
      setPreviewImport(res);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo leer el archivo Excel/CSV.");
    } finally {
      setImportando(false);
    }
  };

  const confirmarCargaMasiva = async () => {
    if (!previewImport) return;
    const validas = previewImport.filas.filter((f) => f.valida);
    if (validas.length === 0) {
      setError("No hay filas válidas para importar.");
      return;
    }
    setImportando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje: string; valor_total_usd: number }>(
        "/api/activos-fijos/importar/confirmar",
        {
          method: "POST",
          body: JSON.stringify({ filas: validas }),
        }
      );
      setExito(`${res.mensaje} Valor total incorporado: ${formatearUsd(res.valor_total_usd)}.`);
      setModalImport(false);
      setPreviewImport(null);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error al confirmar carga masiva.");
    } finally {
      setImportando(false);
    }
  };

  const qsActa = filtroSucursal ? `?sucursal=${encodeURIComponent(filtroSucursal)}` : "";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
            <Building2 className="w-6 h-6 text-[#E85A28]" />
            Inventario de Activos Fijos por Tienda y Almacén
          </h2>
          <p className="text-sm text-neutral-500">
            Control patrimonial de mobiliario, equipos, herramientas y aires por sede, integrado a Propiedad, Planta y Equipo (1.2.01).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={abrirModalNuevo}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-black cursor-pointer shadow-xs"
          >
            <Plus className="w-4 h-4" />
            Registrar Activo
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarPdfApi("/api/activos-fijos/plantilla-excel", "Plantilla_Activos_Fijos.xlsx")
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-[#191818] text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600" />
            Descargar Plantilla Excel (.xlsx)
          </button>
          <button
            type="button"
            onClick={() => {
              setPreviewImport(null);
              setModalImport(true);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
          >
            <Upload className="w-3.5 h-3.5" />
            Carga Masiva Excel
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarPdfApi(
                `/api/activos-fijos/acta-pdf${qsActa}`,
                `Acta_Activos_Fijos_${filtroSucursal || "General"}.pdf`
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[#E85A28]/40 bg-[#FDF0EB] text-[#E85A28] text-xs font-bold cursor-pointer"
          >
            <FileDown className="w-3.5 h-3.5" />
            Imprimir Acta por Sede (PDF)
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarPdfApi(
                `/api/activos-fijos/reporte-excel${qsActa}`,
                "Reporte_Activos_Fijos_Tekio.xlsx"
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-200 bg-white text-xs font-bold text-[#191818] cursor-pointer"
          >
            <FileSpreadsheet className="w-3.5 h-3.5 text-[#E85A28]" />
            Exportar Excel
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex flex-wrap items-center justify-between gap-2 p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{exito}</span>
          </div>
          {ultimoTrasladoMovId && (
            <button
              type="button"
              onClick={() =>
                void descargarPdfApi(
                  `/api/activos-fijos/movimientos/${ultimoTrasladoMovId}/comprobante-pdf`,
                  `Traslado_Activo_${ultimoTrasladoMovId}.pdf`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-[#E85A28] text-white font-bold cursor-pointer"
            >
              <FileDown className="w-3.5 h-3.5" />
              Imprimir Comprobante de Traslado (PDF)
            </button>
          )}
        </div>
      )}

      {/* KPIs Globales + Por Tienda / Almacén */}
      {datos && (
        <div className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 tabular-nums">
            <div className="bg-white/90 border border-neutral-200 rounded-2xl p-4 shadow-xs">
              <p className="text-[11px] font-bold uppercase text-neutral-500">Total Activos Vigentes</p>
              <p className="text-2xl font-black text-[#191818] mt-1">
                {datos.resumen_global.total_unidades} <span className="text-xs font-semibold text-neutral-500">unid.</span>
              </p>
              <p className="text-[11px] text-neutral-500">{datos.resumen_global.total_registros} registros</p>
            </div>
            <div className="bg-[#FDF0EB]/80 border-2 border-[#E85A28]/35 rounded-2xl p-4 shadow-xs">
              <p className="text-[11px] font-bold uppercase text-[#E85A28]">Valor Total Activos Fijos</p>
              <p className="text-2xl font-black text-[#191818] mt-1">
                {formatearUsd(datos.resumen_global.valor_total_usd)}
              </p>
              <p className="text-[11px] text-neutral-600">Cuenta 1.2.01 · Balance General</p>
            </div>
            {datos.resumen_por_sucursal.map((s) => (
              <button
                key={s.sucursal}
                type="button"
                onClick={() => setFiltroSucursal(filtroSucursal === s.sucursal ? "" : s.sucursal)}
                className={`text-left rounded-2xl p-4 border transition cursor-pointer ${
                  filtroSucursal === s.sucursal
                    ? "bg-[#FDF0EB] border-[#E85A28] ring-1 ring-[#E85A28]"
                    : "bg-white/90 border-neutral-200 hover:border-[#E85A28]/50"
                }`}
              >
                <p className="text-[11px] font-bold uppercase text-neutral-500 truncate">
                  {s.sucursal} <span className="text-[10px] text-[#E85A28]">({s.tipo})</span>
                </p>
                <p className="text-xl font-black text-[#191818] mt-1">{formatearUsd(s.valor_total_usd)}</p>
                <p className="text-[11px] text-neutral-500">
                  {s.cantidad_unidades} unid. · {s.cantidad_items} ítems
                </p>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Filtros y Tabla */}
      <div className="bg-white/90 border border-neutral-200 rounded-2xl p-5 shadow-xs space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
          <div className="relative">
            <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={buscar}
              onChange={(e) => setBuscar(e.target.value)}
              placeholder="Buscar por código, descripción, serial..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-neutral-200 bg-white"
            />
          </div>
          <select
            value={filtroSucursal}
            onChange={(e) => setFiltroSucursal(e.target.value)}
            className="px-3 py-2 rounded-xl border border-neutral-200 bg-white"
          >
            <option value="">Todas las sedes / almacenes</option>
            {(datos?.sucursales || []).map((s) => (
              <option key={s.id} value={s.nombre}>
                {s.nombre} ({s.tipo})
              </option>
            ))}
          </select>
          <select
            value={filtroCategoria}
            onChange={(e) => setFiltroCategoria(e.target.value)}
            className="px-3 py-2 rounded-xl border border-neutral-200 bg-white"
          >
            <option value="">Todas las categorías</option>
            {(datos?.categorias || []).map((c) => (
              <option key={c} value={c}>
                {ETIQUETAS_CAT[c] || c}
              </option>
            ))}
          </select>
          <select
            value={filtroEstado}
            onChange={(e) => setFiltroEstado(e.target.value)}
            className="px-3 py-2 rounded-xl border border-neutral-200 bg-white"
          >
            <option value="">Todos los estados</option>
            {(datos?.estados || []).map((e) => (
              <option key={e} value={e}>
                {e}
              </option>
            ))}
          </select>
        </div>

        {cargando ? (
          <div className="h-28 rounded-xl bg-neutral-100 animate-pulse" />
        ) : !datos || datos.items.length === 0 ? (
          <p className="text-xs text-neutral-500 py-6 text-center">
            No hay activos fijos registrados con los filtros seleccionados. Usa <strong>+ Registrar Activo</strong> o <strong>Carga Masiva Excel</strong>.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                <tr>
                  <th className="px-3 py-2">Código / Fecha</th>
                  <th className="px-3 py-2">Sede / Ubicación</th>
                  <th className="px-3 py-2">Activo / Categoría</th>
                  <th className="px-3 py-2 text-center">Cant.</th>
                  <th className="px-3 py-2 text-right">Valor Total</th>
                  <th className="px-3 py-2 text-center">Estado</th>
                  <th className="px-3 py-2 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {datos.items.map((af) => (
                  <tr key={af.id} className="hover:bg-neutral-50/70">
                    <td className="px-3 py-2.5">
                      <p className="font-mono font-black text-[#191818]">{af.codigo_activo}</p>
                      <p className="text-[10px] text-neutral-500">{af.fecha_adquisicion || "—"}</p>
                    </td>
                    <td className="px-3 py-2.5">
                      <p className="font-bold text-[#191818]">{af.sucursal}</p>
                      <p className="text-[11px] text-neutral-500">
                        {af.ubicacion_interna || "General"}
                        {af.responsable ? ` · ${af.responsable}` : ""}
                      </p>
                    </td>
                    <td className="px-3 py-2.5">
                      <p className="font-semibold text-[#191818]">{af.descripcion}</p>
                      <p className="text-[10px] text-neutral-500">
                        <span className="px-1.5 py-0.5 rounded bg-[#FDF0EB] text-[#E85A28] font-bold">
                          {ETIQUETAS_CAT[af.categoria] || af.categoria}
                        </span>
                        {af.marca ? ` · ${af.marca}` : ""}
                        {af.modelo ? ` ${af.modelo}` : ""}
                        {af.serial ? ` · S/N: ${af.serial}` : ""}
                      </p>
                    </td>
                    <td className="px-3 py-2.5 text-center font-bold">{af.cantidad}</td>
                    <td className="px-3 py-2.5 text-right">
                      <p className="font-black text-[#191818]">{formatearUsd(af.valor_total_usd)}</p>
                      <p className="text-[10px] text-neutral-500">{formatearUsd(af.costo_unitario_usd)} c/u</p>
                    </td>
                    <td className="px-3 py-2.5 text-center">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-black ${
                          af.estado === "OPERATIVO"
                            ? "bg-emerald-100 text-emerald-800"
                            : af.estado === "EN_MANTENIMIENTO"
                            ? "bg-amber-100 text-amber-900"
                            : af.estado === "DANADO"
                            ? "bg-red-100 text-red-800"
                            : "bg-neutral-200 text-neutral-600"
                        }`}
                      >
                        {af.estado}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-right whitespace-nowrap space-x-1">
                      <button
                        type="button"
                        onClick={() => abrirModalEditar(af)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-neutral-200 bg-white hover:bg-neutral-100 font-bold cursor-pointer"
                      >
                        <Edit3 className="w-3 h-3" /> Editar
                      </button>
                      {af.estado !== "DESINCORPORADO" && (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              setActivoTraslado(af);
                              const otra = (datos.sucursales || []).find((s) => s.id !== af.sucursal_id);
                              setTrasladoDestinoId(otra ? String(otra.id) : "");
                              setTrasladoUbic(af.ubicacion_interna);
                              setTrasladoResp(af.responsable);
                              setTrasladoMotivo("");
                            }}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[#E85A28]/40 bg-[#FDF0EB] text-[#E85A28] font-bold cursor-pointer"
                          >
                            <ArrowRightLeft className="w-3 h-3" /> Trasladar
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setActivoBaja(af);
                              setMotivoBaja("");
                            }}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-red-200 bg-red-50 text-red-700 font-bold cursor-pointer"
                          >
                            <Ban className="w-3 h-3" /> Baja
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal Alta / Edición */}
      {modalForm && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl bg-white border border-neutral-200 shadow-2xl">
            <div className="px-5 py-4 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818]">
                {editando ? `Editar Activo ${editando.codigo_activo}` : "Registrar Activo Fijo"}
              </h3>
              <button type="button" onClick={() => setModalForm(false)} className="p-1 text-neutral-500 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarActivo} className="p-5 space-y-3 text-xs">
              {!editando && (
                <div className="p-3 rounded-xl bg-[#F6F6F6] border border-neutral-200 flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-[#191818]">Origen contable del activo:</span>
                  <div className="inline-flex rounded-lg bg-white border border-neutral-200 p-0.5 gap-1">
                    <button
                      type="button"
                      onClick={() => setEsApertura(true)}
                      className={`px-3 py-1 rounded-md font-bold cursor-pointer ${
                        esApertura ? "bg-[#E85A28] text-white" : "text-neutral-700"
                      }`}
                    >
                      Existente / Apertura (Capital Inicial)
                    </button>
                    <button
                      type="button"
                      onClick={() => setEsApertura(false)}
                      className={`px-3 py-1 rounded-md font-bold cursor-pointer ${
                        !esApertura ? "bg-[#E85A28] text-white" : "text-neutral-700"
                      }`}
                    >
                      Compra Nueva
                    </button>
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {!editando && (
                  <div>
                    <label className="block font-bold mb-1">Sede / Almacén *</label>
                    <select
                      required
                      value={sucursalId}
                      onChange={(e) => setSucursalId(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                    >
                      {(datos?.sucursales || []).map((s) => (
                        <option key={s.id} value={String(s.id)}>
                          {s.nombre} ({s.tipo})
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                <div>
                  <label className="block font-bold mb-1">Ubicación interna</label>
                  <input
                    type="text"
                    value={ubicacionInterna}
                    onChange={(e) => setUbicacionInterna(e.target.value)}
                    placeholder="Caja, Vitrina, Mesón ST, Oficina..."
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block font-bold mb-1">Categoría *</label>
                  <select
                    value={categoria}
                    onChange={(e) => setCategoria(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                  >
                    {(datos?.categorias || []).map((c) => (
                      <option key={c} value={c}>
                        {ETIQUETAS_CAT[c] || c}
                      </option>
                    ))}
                  </select>
                </div>
                {!editando && (
                  <div>
                    <label className="block font-bold mb-1">Código Activo (opcional · auto AF-XXXX)</label>
                    <input
                      type="text"
                      value={codigoActivo}
                      onChange={(e) => setCodigoActivo(e.target.value)}
                      placeholder="Dejar vacío para autogenerar"
                      className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-mono"
                    />
                  </div>
                )}
                <div className="sm:col-span-2">
                  <label className="block font-bold mb-1">Descripción *</label>
                  <input
                    type="text"
                    required
                    value={descripcion}
                    onChange={(e) => setDescripcion(e.target.value)}
                    placeholder="Ej. Aire Acondicionado Split 24.000 BTU"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block font-bold mb-1">Marca</label>
                  <input type="text" value={marca} onChange={(e) => setMarca(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
                </div>
                <div>
                  <label className="block font-bold mb-1">Modelo / Serial</label>
                  <div className="flex gap-2">
                    <input type="text" value={modelo} onChange={(e) => setModelo(e.target.value)} placeholder="Modelo" className="w-1/2 px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
                    <input type="text" value={serial} onChange={(e) => setSerial(e.target.value)} placeholder="Serial" className="w-1/2 px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
                  </div>
                </div>
                <div>
                  <label className="block font-bold mb-1">Cantidad *</label>
                  <input type="number" min="1" required value={cantidad} onChange={(e) => setCantidad(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white tabular-nums" />
                </div>
                <div>
                  <label className="block font-bold mb-1">Costo Unitario (USD) *</label>
                  <input type="number" step="0.01" min="0" required value={costoUnit} onChange={(e) => setCostoUnit(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white tabular-nums" />
                </div>
                <div>
                  <label className="block font-bold mb-1">Estado</label>
                  <select value={estado} onChange={(e) => setEstado(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white">
                    {(datos?.estados || []).filter((e) => e !== "DESINCORPORADO").map((e) => (
                      <option key={e} value={e}>{e}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold mb-1">Fecha Adquisición</label>
                  <input type="date" value={fechaAdq} onChange={(e) => setFechaAdq(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
                </div>
                <div className="sm:col-span-2">
                  <label className="block font-bold mb-1">Responsable / Área</label>
                  <input type="text" value={responsable} onChange={(e) => setResponsable(e.target.value)} placeholder="Encargado de sede, Taller, Administración..." className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
                </div>

                {!editando && !esApertura && (
                  <div className="sm:col-span-2 p-3 rounded-xl bg-[#FDF0EB]/60 border border-[#E85A28]/30 grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <div>
                      <label className="block font-bold mb-1">Forma de Pago</label>
                      <select
                        value={formaPago}
                        onChange={(e) => setFormaPago(e.target.value as "CONTADO" | "CREDITO")}
                        className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white"
                      >
                        <option value="CONTADO">Contado (Caja/Banco)</option>
                        <option value="CREDITO">Crédito (CxP Proveedores)</option>
                      </select>
                    </div>
                    {formaPago === "CONTADO" && (
                      <div>
                        <label className="block font-bold mb-1">Cuenta de Salida *</label>
                        <select
                          required
                          value={instrumentoId}
                          onChange={(e) => setInstrumentoId(e.target.value)}
                          className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white"
                        >
                          {instrumentos.map((i) => (
                            <option key={i.id} value={String(i.id)}>
                              {i.nombre} ({i.moneda})
                            </option>
                          ))}
                        </select>
                      </div>
                    )}
                    <div>
                      <label className="block font-bold mb-1">Ref. de Pago</label>
                      <input type="text" value={refPago} onChange={(e) => setRefPago(e.target.value)} placeholder="Opcional" className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white" />
                    </div>
                  </div>
                )}

                <div className="sm:col-span-2">
                  <label className="block font-bold mb-1">Observaciones</label>
                  <input type="text" value={observaciones} onChange={(e) => setObservaciones(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setModalForm(false)} className="px-4 py-2 rounded-xl border border-neutral-200 font-bold cursor-pointer">
                  Cancelar
                </button>
                <button type="submit" disabled={guardando} className="px-4 py-2 rounded-xl bg-[#E85A28] text-white font-bold cursor-pointer disabled:opacity-50">
                  {guardando ? "Guardando..." : "Guardar Activo"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Traslado */}
      {activoTraslado && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-neutral-200 shadow-2xl">
            <div className="px-5 py-4 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818]">
                Trasladar {activoTraslado.codigo_activo}
              </h3>
              <button type="button" onClick={() => setActivoTraslado(null)} className="p-1 text-neutral-500 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={confirmarTraslado} className="p-5 space-y-3 text-xs">
              <p className="text-neutral-600">
                Origen actual: <strong>{activoTraslado.sucursal}</strong>
              </p>
              <div>
                <label className="block font-bold mb-1">Sede / Almacén Destino *</label>
                <select
                  required
                  value={trasladoDestinoId}
                  onChange={(e) => setTrasladoDestinoId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                >
                  <option value="">Seleccionar...</option>
                  {(datos?.sucursales || [])
                    .filter((s) => s.id !== activoTraslado.sucursal_id)
                    .map((s) => (
                      <option key={s.id} value={String(s.id)}>
                        {s.nombre} ({s.tipo})
                      </option>
                    ))}
                </select>
              </div>
              <div>
                <label className="block font-bold mb-1">Nueva ubicación interna</label>
                <input type="text" value={trasladoUbic} onChange={(e) => setTrasladoUbic(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
              </div>
              <div>
                <label className="block font-bold mb-1">Nuevo responsable</label>
                <input type="text" value={trasladoResp} onChange={(e) => setTrasladoResp(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
              </div>
              <div>
                <label className="block font-bold mb-1">Motivo del traslado *</label>
                <input type="text" required minLength={3} value={trasladoMotivo} onChange={(e) => setTrasladoMotivo(e.target.value)} placeholder="Ej. Reubicación de mobiliario a nueva tienda" className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white" />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setActivoTraslado(null)} className="px-4 py-2 rounded-xl border border-neutral-200 font-bold cursor-pointer">
                  Cancelar
                </button>
                <button type="submit" disabled={guardando} className="px-4 py-2 rounded-xl bg-[#E85A28] text-white font-bold cursor-pointer">
                  Confirmar Traslado
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Baja / Desincorporación */}
      {activoBaja && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-neutral-200 shadow-2xl">
            <div className="px-5 py-4 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-red-700">
                Dar de Baja {activoBaja.codigo_activo}
              </h3>
              <button type="button" onClick={() => setActivoBaja(null)} className="p-1 text-neutral-500 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={confirmarBaja} className="p-5 space-y-3 text-xs">
              <p className="text-neutral-600">
                Se desincorporará <strong>{activoBaja.descripcion}</strong> ({formatearUsd(activoBaja.valor_total_usd)}) y se generará el asiento contable de baja.
              </p>
              <div>
                <label className="block font-bold mb-1">Motivo obligatorio de desincorporación *</label>
                <textarea
                  required
                  minLength={4}
                  rows={3}
                  value={motivoBaja}
                  onChange={(e) => setMotivoBaja(e.target.value)}
                  placeholder="Ej. Equipo dañado sin reparación, obsolescencia..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setActivoBaja(null)} className="px-4 py-2 rounded-xl border border-neutral-200 font-bold cursor-pointer">
                  Cancelar
                </button>
                <button type="submit" disabled={guardando} className="px-4 py-2 rounded-xl bg-red-600 text-white font-bold cursor-pointer">
                  Confirmar Baja
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Carga Masiva Excel en 2 Pasos */}
      {modalImport && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-4xl max-h-[90vh] overflow-y-auto rounded-2xl bg-white border border-neutral-200 shadow-2xl">
            <div className="px-5 py-4 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818]">
                Carga Masiva de Activos Fijos (Excel / CSV · 2 Pasos)
              </h3>
              <button type="button" onClick={() => setModalImport(false)} className="p-1 text-neutral-500 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-4 text-xs">
              <div className="p-4 rounded-xl bg-[#F6F6F6] border border-dashed border-neutral-300 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-bold text-[#191818]">Paso 1: Sube la Plantilla_Activos_Fijos.xlsx completada</p>
                  <p className="text-[11px] text-neutral-500">Validaremos sedes, categorías y montos antes de guardar nada.</p>
                </div>
                <input
                  type="file"
                  accept=".xlsx,.csv"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void manejarArchivoPreview(f);
                  }}
                  className="text-xs"
                />
              </div>

              {previewImport && (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30 font-bold">
                    <span>
                      Filas: {previewImport.total_filas} · Válidas:{" "}
                      <strong className="text-emerald-700">{previewImport.validas}</strong> · Con error:{" "}
                      <strong className="text-red-700">{previewImport.con_error}</strong>
                    </span>
                    <span className="text-[#E85A28]">
                      Valor a incorporar: {formatearUsd(previewImport.valor_total_usd)}
                    </span>
                  </div>

                  <div className="overflow-x-auto max-h-72 border border-neutral-200 rounded-xl">
                    <table className="w-full text-[11px] text-left">
                      <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px]">
                        <tr>
                          <th className="px-2.5 py-1.5">Fila</th>
                          <th className="px-2.5 py-1.5">Sede / Almacén</th>
                          <th className="px-2.5 py-1.5">Descripción</th>
                          <th className="px-2.5 py-1.5">Cant. × Costo</th>
                          <th className="px-2.5 py-1.5">Estado Validación</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-neutral-100">
                        {previewImport.filas.map((f) => (
                          <tr key={f.fila} className={f.valida ? "" : "bg-red-50/70"}>
                            <td className="px-2.5 py-1.5 font-mono">{f.fila}</td>
                            <td className="px-2.5 py-1.5 font-semibold">{f.sucursal_o_almacen}</td>
                            <td className="px-2.5 py-1.5">{f.descripcion}</td>
                            <td className="px-2.5 py-1.5 tabular-nums">
                              {f.cantidad} × {formatearUsd(f.costo_unitario_usd)} ={" "}
                              <strong>{formatearUsd(f.valor_total_usd)}</strong>
                            </td>
                            <td className="px-2.5 py-1.5">
                              {f.valida ? (
                                <span className="text-emerald-700 font-bold">OK</span>
                              ) : (
                                <span className="text-red-700 font-bold">{f.errores.join(" · ")}</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="flex justify-end gap-2">
                    <button type="button" onClick={() => setModalImport(false)} className="px-4 py-2 rounded-xl border border-neutral-200 font-bold cursor-pointer">
                      Cancelar
                    </button>
                    <button
                      type="button"
                      disabled={importando || previewImport.validas === 0}
                      onClick={() => void confirmarCargaMasiva()}
                      className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] disabled:opacity-50 text-white font-black cursor-pointer"
                    >
                      {importando ? "Importando..." : `Paso 2: Confirmar ${previewImport.validas} Activos`}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
