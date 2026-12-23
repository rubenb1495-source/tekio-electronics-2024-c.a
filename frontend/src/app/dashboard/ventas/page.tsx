"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Ban,
  BarChart3,
  CheckCircle2,
  Copy,
  FileDown,
  FileSpreadsheet,
  Pencil,
  Plus,
  Printer,
  Receipt,
  RotateCcw,
  X,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import PanelApartadosCobros from "@/componentes/PanelApartadosCobros";
import { usarSesion } from "@/contexto/SesionContexto";
import { usePermisos } from "@/lib/permisos";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppVenta,
} from "@/lib/whatsapp";
import {
  ErrorApi,
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type {
  InstrumentoFinanciero,
  UsuarioOperativo,
  VentaResumen,
} from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
export default function PaginaHistorialVentas() {
  const { usuario } = usarSesion();
  const { puedeAnular, esAdmin } = usePermisos();
  const esDireccion = usuario?.rol === "DIRECCION";
  const [tabActiva, setTabActiva] = useState<"historial" | "apartados">("historial");
  const [conteoApartados, setConteoApartados] = useState<number>(0);
  const [ventas, setVentas] = useState<VentaResumen[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [copiadoId, setCopiadoId] = useState<number | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [ventaAnular, setVentaAnular] = useState<VentaResumen | null>(null);
  const [motivo, setMotivo] = useState("");
  const [procesando, setProcesando] = useState(false);

  // Corrección de venta (solo DIRECCION)
  const [asesores, setAsesores] = useState<UsuarioOperativo[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [ventaCorregir, setVentaCorregir] = useState<VentaResumen | null>(null);
  const [asesorEdit, setAsesorEdit] = useState<string>("");
  const [notaEdit, setNotaEdit] = useState<string>("");
  const [pagosEdit, setPagosEdit] = useState<
    {
      pago_id: number;
      moneda: string;
      monto: number;
      instrumento_id: string;
      referencia: string;
    }[]
  >([]);
  const [exportandoExcel, setExportandoExcel] = useState(false);

  // Reporte de Ventas por Canal (PDF con rango de fechas)
  const hoyCaracas = useMemo(() => {
    const fmt = new Intl.DateTimeFormat("en-CA", {
      timeZone: "America/Caracas",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    });
    return fmt.format(new Date());
  }, []);
  const [modalCanales, setModalCanales] = useState(false);
  const [canalesDesde, setCanalesDesde] = useState(() => `${hoyCaracas.slice(0, 8)}01`);
  const [canalesHasta, setCanalesHasta] = useState(() => hoyCaracas);
  const [generandoCanalesPdf, setGenerandoCanalesPdf] = useState(false);
  const puedeVerReporteCanales =
    esAdmin ||
    usuario?.rol === "LIDER_VENTAS" ||
    usuario?.rol === "LIDER" ||
    usuario?.rol === "ENCARGADO";

  const cargarVentas = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [lista, cxcPend] = await Promise.all([
        solicitarApi<VentaResumen[]>("/api/ventas"),
        solicitarApi<unknown[]>(
          "/api/finanzas/cuentas-por-cobrar?tipo=CLIENTE&estado=PENDIENTE"
        ).catch(() => []),
      ]);
      setVentas(lista);
      setConteoApartados(Array.isArray(cxcPend) ? cxcPend.length : 0);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el historial de ventas."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarVentas();
  }, [cargarVentas]);

  useEffect(() => {
    if (!esDireccion) return;
    Promise.all([
      solicitarApi<UsuarioOperativo[]>("/api/usuarios/operativos").catch(() => []),
      solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos").catch(() => []),
    ]).then(([ops, insts]) => {
      setAsesores(ops);
      setInstrumentos(insts);
    });
  }, [esDireccion]);

  usarAutoRefresco(cargarVentas);

  const abrirModalCorregir = (v: VentaResumen) => {
    setError(null);
    setExito(null);
    setVentaCorregir(v);
    setAsesorEdit(v.asesor_id ? String(v.asesor_id) : "");
    setNotaEdit(v.nota || "");
    const pagosActivos = (v.pagos || [])
      .filter((p) => !p.anulado)
      .map((p) => {
        const instMatch = instrumentos.find(
          (i) => i.nombre === p.instrumento && i.moneda === p.moneda
        );
        return {
          pago_id: p.id,
          moneda: p.moneda,
          monto: p.monto_moneda_origen,
          instrumento_id: instMatch ? String(instMatch.id) : "",
          referencia: p.referencia || "",
        };
      });
    setPagosEdit(pagosActivos);
  };

  const manejarCorregir = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!ventaCorregir) return;
    setError(null);
    setExito(null);
    setProcesando(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/ventas/${ventaCorregir.id}/corregir`,
        {
          method: "PATCH",
          body: JSON.stringify({
            asesor_id: asesorEdit ? Number(asesorEdit) : null,
            limpiar_asesor: !asesorEdit,
            nota: notaEdit,
            pagos: pagosEdit.map((p) => ({
              pago_id: p.pago_id,
              instrumento_id: p.instrumento_id ? Number(p.instrumento_id) : null,
              referencia: p.referencia,
            })),
          }),
        }
      );
      setVentaCorregir(null);
      setExito(
        res.mensaje || `Nota ${ventaCorregir.numero_venta} corregida correctamente.`
      );
      await cargarVentas();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo guardar la corrección de la venta."
      );
    } finally {
      setProcesando(false);
    }
  };

  const manejarExportarExcel = async () => {
    setError(null);
    setExportandoExcel(true);
    try {
      await descargarPdfApi(
        "/api/ventas/reporte-excel",
        "Reporte_Ventas_Tekio.xlsx"
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo exportar el reporte de ventas a Excel."
      );
    } finally {
      setExportandoExcel(false);
    }
  };

  const manejarReporteCanalesPdf = async (modo: "ver" | "descargar") => {
    setError(null);
    if (!canalesDesde || !canalesHasta) {
      setError("Selecciona ambas fechas para generar el reporte de canales.");
      return;
    }
    if (canalesDesde > canalesHasta) {
      setError("La fecha 'Desde' no puede ser mayor que la fecha 'Hasta'.");
      return;
    }
    setGenerandoCanalesPdf(true);
    try {
      const qs = new URLSearchParams({
        fecha_desde: canalesDesde,
        fecha_hasta: canalesHasta,
      }).toString();
      const ruta = `/api/ventas/reporte-canales-pdf?${qs}`;
      const nombre = `Tekio_Reporte_Ventas_Canales_${canalesDesde}_al_${canalesHasta}.pdf`;
      if (modo === "ver") {
        await abrirPdfEnPestanaApi(ruta);
      } else {
        await descargarPdfApi(ruta, nombre);
      }
      setModalCanales(false);
      setExito(`Reporte de Ventas por Canal (${canalesDesde} al ${canalesHasta}) generado.`);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar el reporte de ventas por canal."
      );
    } finally {
      setGenerandoCanalesPdf(false);
    }
  };

  const manejarAnular = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!ventaAnular) return;
    setError(null);
    setExito(null);
    setProcesando(true);
    try {
      await solicitarApi(`/api/ventas/${ventaAnular.id}/anular`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setVentaAnular(null);
      setMotivo("");
      setExito("Venta anulada correctamente. Seriales y stock revertidos.");
      await cargarVentas();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo anular la venta."
      );
    } finally {
      setProcesando(false);
    }
  };

  const ventasFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return ventas;
    return ventas.filter((v) => {
      const seriales = (v.detalles || [])
        .map((d) => `${d.serial || ""} ${d.descripcion} ${d.descripcion_servicio || ""}`)
        .join(" ");
      const refs = (v.pagos || [])
        .map((p) => `${p.referencia || ""} ${p.instrumento || ""}`)
        .join(" ");
      const texto = [
        v.numero_venta,
        v.cliente,
        v.asesor,
        v.tecnico || "",
        v.sucursal || "",
        v.estado,
        v.fecha,
        seriales,
        refs,
      ]
        .join(" ")
        .toLowerCase();
      return texto.includes(q);
    });
  }, [ventas, busqueda]);

  const copiarWhatsApp = async (v: VentaResumen) => {
    const txt = formatearWhatsAppVenta(v);
    await copiarTextoPortapapeles(txt);
    setCopiadoId(v.id);
    setExito(`Reporte completo de ${v.numero_venta} copiado para WhatsApp.`);
    setTimeout(() => setCopiadoId((prev) => (prev === v.id ? null : prev)), 2500);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Historial de Ventas
          </h2>
          <p className="text-sm text-slate-500">
            Descarga Notas de Entrega en PDF, copia reportes WhatsApp o anula
            con motivo obligatorio.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {puedeVerReporteCanales && (
            <button
              type="button"
              onClick={() => {
                setError(null);
                setModalCanales(true);
              }}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white hover:bg-orange-50 text-[#191818] border border-[#E85A28]/40 text-sm font-bold cursor-pointer transition"
            >
              <BarChart3 className="w-4 h-4 text-[#E85A28]" />
              Reporte Canales (PDF)
            </button>
          )}
          {(esAdmin || usuario?.rol === "LIDER_VENTAS") && (
            <button
              type="button"
              onClick={() => void manejarExportarExcel()}
              disabled={exportandoExcel}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer disabled:opacity-50"
            >
              <FileSpreadsheet className="w-4 h-4" />
              {exportandoExcel ? "Exportando..." : "Exportar Excel"}
            </button>
          )}
          <Link
            href="/dashboard/ventas/nueva"
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold"
          >
            <Plus className="w-4 h-4" />
            Nueva venta POS
          </Link>
        </div>
      </div>

      {/* Pestañas: Historial vs Apartados y Cobros Pendientes */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => setTabActiva("historial")}
          className={`px-4 py-2 rounded-xl text-sm font-bold transition ${
            tabActiva === "historial"
              ? "bg-[#E85A28] text-white shadow-xs"
              : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
          }`}
        >
          Historial de Ventas
        </button>
        <button
          type="button"
          onClick={() => setTabActiva("apartados")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold transition ${
            tabActiva === "apartados"
              ? "bg-[#E85A28] text-white shadow-xs"
              : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
          }`}
        >
          <span>Apartados y Cobros Pendientes</span>
          {conteoApartados > 0 && (
            <span
              className={`px-2 py-0.5 rounded-full text-xs font-black ${
                tabActiva === "apartados"
                  ? "bg-white text-[#E85A28]"
                  : "bg-orange-100 text-[#E85A28]"
              }`}
            >
              {conteoApartados}
            </span>
          )}
        </button>
        <Link
          href="/dashboard/lider/demanda"
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-sm font-bold bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 transition ml-auto"
        >
          <AlertCircle className="w-4 h-4 text-[#E85A28]" />
          Registrar pedido sin stock
        </Link>
      </div>

      {tabActiva === "apartados" ? (
        <PanelApartadosCobros
          alActualizarConteo={setConteoApartados}
          alRegistrarCobro={cargarVentas}
        />
      ) : (
        <>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-4">
        <BuscadorTabla
          valor={busqueda}
          alCambiar={setBusqueda}
          placeholder="Buscar por nro. de venta, cliente, serial, asesor, sucursal, estado o referencia..."
          totalRegistros={ventas.length}
          totalFiltrados={ventasFiltradas.length}
        />
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : ventasFiltradas.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Receipt className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              {busqueda
                ? "No hay ventas que coincidan con la búsqueda."
                : "No hay ventas registradas todavía."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Nota</th>
                  <th className="px-4 py-3">Fecha / Sucursal</th>
                  <th className="px-4 py-3">Cliente / Asesor</th>
                  <th className="px-4 py-3 text-right">Promo USD</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ventasFiltradas.map((v) => (
                  <tr key={v.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono font-bold text-slate-900">
                      <p>{v.numero_venta}</p>
                      {v.cashea_numero_orden && (
                        <p className="text-[10px] font-semibold text-[#E85A28]">
                          Cashea #{v.cashea_numero_orden}
                        </p>
                      )}
                      {v.sin_cargador && (
                        <p
                          className="text-[10px] font-bold text-amber-700"
                          title={v.motivo_sin_cargador || "Equipo entregado sin cargador"}
                        >
                          Sin cargador
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-semibold">{v.fecha}</p>
                      <p className="text-slate-500">{v.sucursal}</p>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-semibold text-slate-800">{v.cliente}</p>
                      <p className="text-slate-500">
                        {v.asesor}
                        {v.tecnico ? ` · Téc: ${v.tecnico}` : ""}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-right font-bold text-emerald-700">
                      {formatearUsd(v.total_promo_usd)}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                          v.estado === "CUADRADA"
                            ? "bg-emerald-50 text-emerald-700"
                            : v.estado === "ANULADA"
                            ? "bg-red-50 text-red-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {v.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() =>
                          void descargarPdfApi(
                            `/api/ventas/${v.id}/nota-pdf`,
                            `Nota_${v.numero_venta}.pdf`
                          )
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#E85A28] text-white text-xs font-bold cursor-pointer"
                      >
                        <FileDown className="w-3.5 h-3.5" />
                        PDF
                      </button>
                      {["DELIVERY", "ENVIO_NACIONAL", "ENVIO"].includes(
                        (v.tipo_entrega || "").toUpperCase()
                      ) && (
                        <button
                          type="button"
                          onClick={() =>
                            void abrirPdfEnPestanaApi(
                              `/api/ventas/${v.id}/etiqueta-envio-pdf`
                            )
                          }
                          title="Imprimir Etiqueta de Envío en hoja Carta (FRÁGIL)"
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[#E85A28]/50 bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white text-xs font-bold transition-colors cursor-pointer"
                        >
                          <Printer className="w-3.5 h-3.5" />
                          Etiqueta Envío (Carta)
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => void copiarWhatsApp(v)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 text-xs font-bold cursor-pointer"
                      >
                        <Copy className="w-3.5 h-3.5" />
                        {copiadoId === v.id ? "¡Copiado!" : "WhatsApp"}
                      </button>
                      {esDireccion && v.estado !== "ANULADA" && (
                        <button
                          type="button"
                          onClick={() => abrirModalCorregir(v)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-[#191818] text-xs font-bold cursor-pointer"
                        >
                          <Pencil className="w-3.5 h-3.5 text-[#E85A28]" />
                          Corregir
                        </button>
                      )}
                      {v.estado !== "ANULADA" && v.estado !== "DEVUELTA" && (
                        <>
                          <Link
                            href={`/dashboard/ventas/devoluciones?venta_id=${v.id}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 text-xs font-bold"
                          >
                            <RotateCcw className="w-3.5 h-3.5" />
                            Garantía / Cambio
                          </Link>
                          {puedeAnular && (
                            <button
                              type="button"
                              onClick={() => {
                                setMotivo("");
                                setVentaAnular(v);
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-red-300 text-red-700 text-xs font-bold cursor-pointer"
                            >
                              <Ban className="w-3.5 h-3.5" />
                              Anular
                            </button>
                          )}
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

      {ventaCorregir && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full max-h-[90vh] overflow-y-auto p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h3 className="text-lg font-black text-[#191818]">
                  Corregir nota {ventaCorregir.numero_venta}
                </h3>
                <p className="text-xs text-slate-500">
                  {ventaCorregir.cliente} · {ventaCorregir.fecha} ·{" "}
                  {formatearUsd(ventaCorregir.total_promo_usd)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setVentaCorregir(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={manejarCorregir} className="space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Asesor asignado
                </label>
                <select
                  value={asesorEdit}
                  onChange={(e) => setAsesorEdit(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Sin asesor</option>
                  {asesores.map((a) => (
                    <option key={a.id} value={String(a.id)}>
                      {a.nombre} ({a.rol})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nota / Observación
                </label>
                <textarea
                  rows={2}
                  maxLength={1000}
                  value={notaEdit}
                  onChange={(e) => setNotaEdit(e.target.value)}
                  placeholder="Observaciones de la nota de entrega..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>

              {pagosEdit.length > 0 && (
                <div className="space-y-2.5">
                  <p className="text-xs font-bold uppercase text-slate-500">
                    Pagos registrados ({pagosEdit.length})
                  </p>
                  {pagosEdit.map((pe, idx) => {
                    const instCompatibles = instrumentos.filter(
                      (i) => i.moneda === pe.moneda
                    );
                    return (
                      <div
                        key={pe.pago_id}
                        className="p-3 rounded-xl bg-[#F6F6F6] border border-slate-200 space-y-2"
                      >
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-bold text-[#191818]">
                            Pago #{pe.pago_id}
                          </span>
                          <span className="font-mono font-bold text-emerald-700">
                            {pe.monto.toLocaleString("es-VE", {
                              minimumFractionDigits: 2,
                            })}{" "}
                            {pe.moneda}
                          </span>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <div>
                            <label className="block text-[11px] font-bold text-slate-600 mb-1">
                              Instrumento ({pe.moneda})
                            </label>
                            <select
                              value={pe.instrumento_id}
                              onChange={(e) => {
                                const val = e.target.value;
                                setPagosEdit((prev) =>
                                  prev.map((item, i) =>
                                    i === idx
                                      ? { ...item, instrumento_id: val }
                                      : item
                                  )
                                );
                              }}
                              className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                            >
                              <option value="">Mantener actual</option>
                              {instCompatibles.map((inst) => (
                                <option key={inst.id} value={String(inst.id)}>
                                  {inst.nombre} ({inst.moneda})
                                </option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="block text-[11px] font-bold text-slate-600 mb-1">
                              Referencia
                            </label>
                            <input
                              type="text"
                              maxLength={120}
                              value={pe.referencia}
                              onChange={(e) => {
                                const val = e.target.value;
                                setPagosEdit((prev) =>
                                  prev.map((item, i) =>
                                    i === idx
                                      ? { ...item, referencia: val }
                                      : item
                                  )
                                );
                              }}
                              placeholder="Nro. referencia"
                              className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                            />
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setVentaCorregir(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {procesando ? "Guardando..." : "Guardar corrección"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {ventaAnular && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Anular venta {ventaAnular.numero_venta}
            </h3>
            <form onSubmit={manejarAnular} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivo}
                  onChange={(e) => setMotivo(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setVentaAnular(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-red-600 text-white text-sm font-bold cursor-pointer"
                >
                  Confirmar anulación
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
        </>
      )}

      {modalCanales && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-lg font-black text-slate-900 flex items-center gap-2">
                  <BarChart3 className="w-5 h-5 text-[#E85A28]" />
                  Reporte de Ventas por Canal
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Formato corporativo Tekio Electronics (PDF) con desglose por canal, detal vs. aliados, sede y asesor.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalCanales(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Fecha desde
                </label>
                <input
                  type="date"
                  value={canalesDesde}
                  onChange={(e) => setCanalesDesde(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Fecha hasta
                </label>
                <input
                  type="date"
                  value={canalesHasta}
                  onChange={(e) => setCanalesHasta(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setCanalesDesde(`${hoyCaracas.slice(0, 8)}01`);
                  setCanalesHasta(hoyCaracas);
                }}
                className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 cursor-pointer"
              >
                Mes actual
              </button>
              <button
                type="button"
                onClick={() => {
                  setCanalesDesde(hoyCaracas);
                  setCanalesHasta(hoyCaracas);
                }}
                className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 cursor-pointer"
              >
                Hoy
              </button>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setModalCanales(false)}
                className="px-3.5 py-2 rounded-xl border border-slate-300 text-sm font-semibold text-slate-700 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={generandoCanalesPdf}
                onClick={() => void manejarReporteCanalesPdf("ver")}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer disabled:opacity-50"
              >
                <Printer className="w-4 h-4" />
                Ver PDF
              </button>
              <button
                type="button"
                disabled={generandoCanalesPdf}
                onClick={() => void manejarReporteCanalesPdf("descargar")}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
              >
                <FileDown className="w-4 h-4" />
                {generandoCanalesPdf ? "Generando..." : "Descargar PDF"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
