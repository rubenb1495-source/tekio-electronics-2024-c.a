"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  Upload,
  Wrench,
  X,
} from "lucide-react";
import {
  descargarPdfApi,
  ErrorApi,
  subirArchivoApi,
} from "@/servicios/api";

interface ComponenteDescPreview {
  tipo_slot: string;
  sku: string;
  descripcion: string;
  almacen: string;
  cantidad: number;
}

interface RequisicionPreview {
  repuesto_solicitado: string;
  prioridad: "ALTA" | "MEDIA" | "BAJA";
  observaciones_tecnico: string;
}

interface FilaPreview28 {
  fila: number;
  valida: boolean;
  errores: string[];
  advertencias: string[];
  serial: string;
  marca_modelo: string;
  estado_resultante: "LISTO" | "POR_INCIDENCIA";
  disco_detectado: string;
  ram_detectada: string;
  bateria_salud_real: string;
  observaciones_tecnico: string;
  reparacion_especial?: string;
  pago_reparacion_especial_usd?: number;
  componentes_descontar: ComponenteDescPreview[];
  requisiciones_crear: RequisicionPreview[];
}

interface PreviewResp {
  total_filas: number;
  validas: number;
  con_errores: number;
  resumen: {
    pasaran_a_listo: number;
    pasaran_a_por_incidencia: number;
    requisiciones_a_crear: number;
    componentes_a_descontar: number;
  };
  filas: FilaPreview28[];
}

export default function ModalCargaMasivaPreparacion({
  abierto,
  onCerrar,
  onExito,
}: {
  abierto: boolean;
  onCerrar: () => void;
  onExito: (mensaje: string) => void;
}) {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewResp | null>(null);
  const [analizando, setAnalizando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [repEspeciales, setRepEspeciales] = useState<
    Record<string, { reparacion_especial: string; pago_reparacion_especial_usd: string }>
  >({});

  if (!abierto) return null;

  const analizarArchivo = async (file: File) => {
    setArchivo(file);
    setPreview(null);
    setRepEspeciales({});
    setError(null);
    setAnalizando(true);
    try {
      const fd = new FormData();
      fd.append("archivo", file);
      const res = await subirArchivoApi<PreviewResp>(
        "/api/preparacion/carga-masiva/preview",
        fd
      );
      setPreview(res);
      const initMap: Record<string, { reparacion_especial: string; pago_reparacion_especial_usd: string }> = {};
      for (const f of res.filas) {
        if (f.serial && (f.reparacion_especial || (f.pago_reparacion_especial_usd ?? 0) > 0)) {
          initMap[f.serial] = {
            reparacion_especial: f.reparacion_especial || "",
            pago_reparacion_especial_usd:
              (f.pago_reparacion_especial_usd ?? 0) > 0
                ? String(f.pago_reparacion_especial_usd)
                : "",
          };
        }
      }
      setRepEspeciales(initMap);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo analizar el archivo de preparación."
      );
    } finally {
      setAnalizando(false);
    }
  };

  const confirmarCarga = async () => {
    if (!archivo || !preview || preview.con_errores > 0) return;
    setConfirmando(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      const payloadEsp: Record<string, { reparacion_especial: string; pago_reparacion_especial_usd: number }> = {};
      for (const [sn, val] of Object.entries(repEspeciales)) {
        const desc = (val.reparacion_especial || "").trim();
        const monto = Number(val.pago_reparacion_especial_usd || 0);
        if (desc || monto > 0) {
          payloadEsp[sn] = {
            reparacion_especial: desc,
            pago_reparacion_especial_usd: Number.isFinite(monto) && monto > 0 ? monto : 0,
          };
        }
      }
      if (Object.keys(payloadEsp).length > 0) {
        fd.append("reparaciones_especiales_json", JSON.stringify(payloadEsp));
      }
      const res = await subirArchivoApi<{ mensaje: string }>(
        "/api/preparacion/carga-masiva/confirmar",
        fd
      );
      setArchivo(null);
      setPreview(null);
      setRepEspeciales({});
      onExito(res.mensaje);
      onCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la carga masiva."
      );
    } finally {
      setConfirmando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl border border-neutral-200 shadow-2xl max-w-6xl w-full max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-4 border-b border-neutral-200 bg-[#F6F6F6]">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30 flex items-center justify-center text-[#E85A28]">
              <FileSpreadsheet className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-black text-[#191818]">
                Carga Masiva de Revisión y Preparación (28 Columnas · CSV / Excel)
              </h3>
              <p className="text-xs text-neutral-500">
                Limpia automáticamente acentos/USB, descuenta repuestos de almacén y crea Requisiciones casadas por Serial.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-neutral-500 hover:bg-neutral-200 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto space-y-4 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl border border-dashed border-[#E85A28]/50 bg-[#FDF0EB]/50">
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer">
                <Upload className="w-4 h-4" />
                {archivo ? archivo.name : "Seleccionar archivo .CSV o .XLSX"}
                <input
                  type="file"
                  accept=".csv,.xlsx,.xlsm"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void analizarArchivo(f);
                    e.target.value = "";
                  }}
                />
              </label>
              {analizando && (
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#E85A28]">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Validando archivo...
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    "/api/preparacion/carga-masiva/plantilla?formato=xlsx",
                    "tekio_plantilla_preparacion_28cols.xlsx"
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold text-[#191818] cursor-pointer"
              >
                <Download className="w-3.5 h-3.5 text-[#E85A28]" />
                Plantilla Excel (.xlsx)
              </button>
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    "/api/preparacion/carga-masiva/plantilla?formato=csv",
                    "tekio_plantilla_preparacion_28cols.csv"
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold text-[#191818] cursor-pointer"
              >
                <Download className="w-3.5 h-3.5 text-[#E85A28]" />
                Plantilla CSV (;)
              </button>
            </div>
          </div>

          {error && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {preview && (
            <>
              {/* KPIs de Vista Previa */}
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
                <div className="p-3 rounded-xl border border-neutral-200 bg-white">
                  <p className="text-[10px] font-bold uppercase text-neutral-500">Filas</p>
                  <p className="text-lg font-black text-[#191818] tabular-nums">{preview.total_filas}</p>
                </div>
                <div className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/70">
                  <p className="text-[10px] font-bold uppercase text-emerald-700">Pasarán a LISTO</p>
                  <p className="text-lg font-black text-emerald-900 tabular-nums">
                    {preview.resumen.pasaran_a_listo}
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-amber-200 bg-amber-50/70">
                  <p className="text-[10px] font-bold uppercase text-amber-800">POR_INCIDENCIA</p>
                  <p className="text-lg font-black text-amber-950 tabular-nums">
                    {preview.resumen.pasaran_a_por_incidencia}
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-[#E85A28]/30 bg-[#FDF0EB]">
                  <p className="text-[10px] font-bold uppercase text-[#C9461A]">Requisiciones</p>
                  <p className="text-lg font-black text-[#E85A28] tabular-nums">
                    {preview.resumen.requisiciones_a_crear}
                  </p>
                </div>
                <div className="p-3 rounded-xl border border-neutral-200 bg-white">
                  <p className="text-[10px] font-bold uppercase text-neutral-500">Comp. a descontar</p>
                  <p className="text-lg font-black text-[#191818] tabular-nums">
                    {preview.resumen.componentes_a_descontar}
                  </p>
                </div>
                <div
                  className={`p-3 rounded-xl border ${
                    preview.con_errores > 0
                      ? "border-red-300 bg-red-50"
                      : "border-emerald-200 bg-emerald-50/50"
                  }`}
                >
                  <p className="text-[10px] font-bold uppercase text-neutral-600">Con Errores</p>
                  <p
                    className={`text-lg font-black tabular-nums ${
                      preview.con_errores > 0 ? "text-red-700" : "text-emerald-700"
                    }`}
                  >
                    {preview.con_errores}
                  </p>
                </div>
              </div>

              {/* Tabla de Vista Previa */}
              <div className="overflow-x-auto border border-neutral-200 rounded-xl">
                <table className="w-full text-xs text-left">
                  <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                    <tr>
                      <th className="px-3 py-2">#</th>
                      <th className="px-3 py-2">Serial / Equipo</th>
                      <th className="px-3 py-2">Ficha Limpia</th>
                      <th className="px-3 py-2">Estado Resultante</th>
                      <th className="px-3 py-2">Componentes a Descontar</th>
                      <th className="px-3 py-2">Reparación Especial (Opcional)</th>
                      <th className="px-3 py-2">Requisiciones / Validación</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {preview.filas.map((f) => (
                      <tr key={f.fila} className={f.valida ? "bg-white" : "bg-red-50/60"}>
                        <td className="px-3 py-2 font-mono text-neutral-500">{f.fila}</td>
                        <td className="px-3 py-2">
                          <p className="font-mono font-bold text-[#191818]">{f.serial || "—"}</p>
                          <p className="text-[11px] text-neutral-600">{f.marca_modelo || "—"}</p>
                        </td>
                        <td className="px-3 py-2 text-[11px] text-neutral-700 max-w-xs">
                          <p className="truncate">RAM: {f.ram_detectada || "—"}</p>
                          <p className="truncate">Disco: {f.disco_detectado || "—"}</p>
                          <p className="truncate">Bat: {f.bateria_salud_real || "—"}</p>
                        </td>
                        <td className="px-3 py-2">
                          {f.estado_resultante === "LISTO" ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800">
                              <CheckCircle2 className="w-3 h-3" />
                              LISTO
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-900">
                              <Wrench className="w-3 h-3" />
                              POR_INCIDENCIA
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-[11px]">
                          {f.componentes_descontar.length === 0 ? (
                            <span className="text-neutral-400">Ninguno</span>
                          ) : (
                            <ul className="space-y-0.5">
                              {f.componentes_descontar.map((c, idx) => (
                                <li key={idx} className="font-mono text-[#191818]">
                                  -{c.cantidad} {c.sku} <span className="text-neutral-500">({c.almacen})</span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex flex-col gap-1 min-w-[175px]">
                            <input
                              type="text"
                              placeholder="Ej: Bisagras / Teclado..."
                              value={repEspeciales[f.serial]?.reparacion_especial || ""}
                              onChange={(e) =>
                                setRepEspeciales((prev) => ({
                                  ...prev,
                                  [f.serial]: {
                                    reparacion_especial: e.target.value,
                                    pago_reparacion_especial_usd:
                                      prev[f.serial]?.pago_reparacion_especial_usd || "",
                                  },
                                }))
                              }
                              className="px-2 py-1 rounded-lg border border-amber-200 bg-amber-50/40 text-[11px]"
                            />
                            <input
                              type="number"
                              step="0.01"
                              min="0"
                              placeholder="Pago USD (def. $1)"
                              value={repEspeciales[f.serial]?.pago_reparacion_especial_usd || ""}
                              onChange={(e) =>
                                setRepEspeciales((prev) => ({
                                  ...prev,
                                  [f.serial]: {
                                    reparacion_especial:
                                      prev[f.serial]?.reparacion_especial || "",
                                    pago_reparacion_especial_usd: e.target.value,
                                  },
                                }))
                              }
                              className="px-2 py-1 rounded-lg border border-amber-200 bg-white text-[11px] font-bold"
                            />
                          </div>
                        </td>
                        <td className="px-3 py-2 text-[11px] space-y-1">
                          {f.requisiciones_crear.map((r, idx) => (
                            <div
                              key={idx}
                              className="inline-flex items-center gap-1 mr-1 px-2 py-0.5 rounded-md bg-[#FDF0EB] border border-[#E85A28]/30 text-[#7A2E14]"
                            >
                              <span className="font-bold">[{r.prioridad}]</span>
                              <span>{r.repuesto_solicitado}</span>
                            </div>
                          ))}
                          {f.errores.map((er, idx) => (
                            <p key={idx} className="text-red-700 font-semibold">
                              • {er}
                            </p>
                          ))}
                          {f.advertencias.map((ad, idx) => (
                            <p key={idx} className="text-amber-700">
                              ⚠ {ad}
                            </p>
                          ))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-4 border-t border-neutral-200 bg-[#F6F6F6] flex items-center justify-between gap-3">
          <p className="text-xs text-neutral-500">
            Transacción atómica: si alguna fila tiene error, nada se guarda hasta corregirlo.
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onCerrar}
              className="px-4 py-2 rounded-xl border border-neutral-300 bg-white text-xs font-bold text-neutral-700 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={!preview || preview.con_errores > 0 || preview.validas === 0 || confirmando}
              onClick={() => void confirmarCarga()}
              className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
            >
              {confirmando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              {confirmando ? "Procesando..." : "Confirmar Carga Masiva"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
