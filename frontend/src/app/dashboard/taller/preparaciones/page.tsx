"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  BellRing,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Plus,
  Printer,
  Trash2,
  Wrench,
} from "lucide-react";
import ModalCargaMasivaPreparacion from "@/components/ModalCargaMasivaPreparacion";
import PanelReporteDiarioEquipos from "@/components/PanelReporteDiarioEquipos";
import PanelComponentesDanados from "@/components/PanelComponentesDanados";
import {
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  ErrorApi,
  extraerMensajeError,
  solicitarApi,
} from "@/servicios/api";
import type { ArticuloCatalogo, CatalogoPaginado } from "@/tipos/dominio";
import type { EstadoEquipo } from "@/tipos/logistica";
import type {
  EquipoColaTaller,
  ResultadoPreparacion,
  TipoPreparacion,
} from "@/tipos/taller";

import { usarAutoRefresco } from "@/lib/autoSync";
import { suscribirEscaneoMovil } from "@/lib/escanerBus";
const ESTADOS_TALLER: EstadoEquipo[] = [
  "EN_REVISION",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "POR_INCIDENCIA",
  "LISTO",
  "HOSPITAL",
  "RESERVADO",
  "CEMENTERIO",
];

const ESTADOS_EN_COLA = new Set<string>([
  "EN_REVISION",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "POR_INCIDENCIA",
  "HOSPITAL",
]);

interface ComponenteFila {
  articulo_id: string;
  cantidad: string;
}

interface RepuestoFaltanteFila {
  descripcion: string;
  cantidad: string;
}

export default function PaginaPreparaciones() {
  const [cola, setCola] = useState<EquipoColaTaller[]>([]);
  const [componentesCatalogo, setComponentesCatalogo] = useState<
    ArticuloCatalogo[]
  >([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Formulario de preparación
  const [equipoId, setEquipoId] = useState("");
  const [busquedaSerial, setBusquedaSerial] = useState("");
  const [tipo, setTipo] = useState<TipoPreparacion>("ESTANDAR");
  const [pagoEspecial, setPagoEspecial] = useState("");
  const [reparacionEspecialDetalle, setReparacionEspecialDetalle] = useState("");
  const [resultado, setResultado] = useState<ResultadoPreparacion>("LISTO");
  const [nota, setNota] = useState("");
  // Escucha escaneos QR del móvil para filtrar/seleccionar el equipo en cola del técnico
  useEffect(() => {
    return suscribirEscaneoMovil((sn) => {
      setBusquedaSerial(sn);
      const match = cola.find(
        (eq) => (eq.serial || "").trim().toUpperCase() === sn.toUpperCase()
      );
      if (match) {
        setEquipoId(String(match.id));
      }
    });
  }, [cola]);

  const [componentesUsados, setComponentesUsados] = useState<ComponenteFila[]>(
    []
  );
  const [cargadorPrepId, setCargadorPrepId] = useState("");
  const [repuestosFaltantes, setRepuestosFaltantes] = useState<
    RepuestoFaltanteFila[]
  >([{ descripcion: "", cantidad: "1" }]);
  const [guardando, setGuardando] = useState(false);
  const [modalCargaMasiva, setModalCargaMasiva] = useState(false);
  const [mostrarReporteDiario, setMostrarReporteDiario] = useState(false);
  const [mostrarDanados, setMostrarDanados] = useState(false);
  const [regularizandoCostos, setRegularizandoCostos] = useState(false);

  const regularizarCostosMasivos = async () => {
    setRegularizandoCostos(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        equipos_actualizados: number;
        preparaciones_creadas: number;
        total_comision_agregada_usd: number;
      }>("/api/inventario/equipos/regularizar-costos-preparacion", {
        method: "POST",
      });
      if (res.equipos_actualizados === 0) {
        setExito(
          "Todos los equipos de Carga Masiva ya tenían su costo de preparación ($1.00) cargado."
        );
      } else {
        setExito(
          `Regularizados ${res.equipos_actualizados} equipo(s) (+$${res.total_comision_agregada_usd.toFixed(2)} en costos de preparación) y ${res.preparaciones_creadas} preparación(es) registradas.`
        );
      }
      await cargarDatos();
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          "No se pudieron regularizar los costos de preparación."
        )
      );
    } finally {
      setRegularizandoCostos(false);
    }
  };

  // Cambio de estado individual y masivo en cola
  const [seleccionadosIds, setSeleccionadosIds] = useState<number[]>([]);
  const [estadoMasivo, setEstadoMasivo] = useState<EstadoEquipo>("LISTO");
  const [motivoMasivo, setMotivoMasivo] = useState("");
  const [aplicandoMasivo, setAplicandoMasivo] = useState(false);
  const [actualizandoEquipoId, setActualizandoEquipoId] = useState<number | null>(
    null
  );

  // Instalación directa de componente en equipo (sin mostrar costos al técnico)
  const [compEquipoId, setCompEquipoId] = useState("");
  const [compArticuloId, setCompArticuloId] = useState("");
  const [compCantidad, setCompCantidad] = useState("1");
  const [compNota, setCompNota] = useState("");
  const [instalandoComp, setInstalandoComp] = useState(false);

  const instalarComponenteEnEquipo = async (
    e: React.FormEvent<HTMLFormElement>
  ) => {
    e.preventDefault();
    if (!compEquipoId || !compArticuloId) return;
    setInstalandoComp(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        serial: string;
        descripcion: string;
        cantidad: number;
        configuracion_actualizada: string;
      }>(`/api/taller/preparaciones/${compEquipoId}/componentes`, {
        method: "POST",
        body: JSON.stringify({
          articulo_id: Number(compArticuloId),
          cantidad: Number(compCantidad || 1),
          nota: compNota.trim(),
        }),
      });
      setCola((prev) =>
        prev.map((item) =>
          item.id === Number(compEquipoId)
            ? { ...item, configuracion: res.configuracion_actualizada }
            : item
        )
      );
      setExito(
        `Componente ${res.cantidad}x ${res.descripcion} instalado en ${res.serial} y descontado del inventario.`
      );
      setCompArticuloId("");
      setCompCantidad("1");
      setCompNota("");
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          "No se pudo instalar el componente en el equipo."
        )
      );
    } finally {
      setInstalandoComp(false);
    }
  };

  const alternarSeleccion = (id: number) => {
    setSeleccionadosIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const cambiarEstadoIndividual = async (
    eq: EquipoColaTaller,
    nuevoEstado: EstadoEquipo
  ) => {
    if (eq.estado === nuevoEstado) return;
    setActualizandoEquipoId(eq.id);
    setError(null);
    setExito(null);
    try {
      await solicitarApi<{ actualizados: number; nuevo_estado: string }>(
        `/api/inventario/equipos/${eq.id}/estado`,
        {
          method: "PATCH",
          body: JSON.stringify({
            nuevo_estado: nuevoEstado,
            motivo: "Cambio individual desde Preparaciones",
          }),
        }
      );
      setCola((prev) =>
        ESTADOS_EN_COLA.has(nuevoEstado)
          ? prev.map((item) =>
              item.id === eq.id ? { ...item, estado: nuevoEstado } : item
            )
          : prev.filter((item) => item.id !== eq.id)
      );
      setSeleccionadosIds((prev) => prev.filter((id) => id !== eq.id));
      setExito(`Equipo ${eq.serial} actualizado a ${nuevoEstado}.`);
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo cambiar el estado del equipo.")
      );
    } finally {
      setActualizandoEquipoId(null);
    }
  };

  const aplicarEstadoMasivo = async () => {
    if (seleccionadosIds.length === 0) return;
    setAplicandoMasivo(true);
    setError(null);
    setExito(null);
    try {
      const ids = [...seleccionadosIds];
      const res = await solicitarApi<{ actualizados: number; nuevo_estado: string }>(
        "/api/inventario/equipos/estado-masivo",
        {
          method: "PATCH",
          body: JSON.stringify({
            equipo_ids: ids,
            nuevo_estado: estadoMasivo,
            motivo: motivoMasivo.trim() || "Cambio de estado masivo en Preparaciones",
          }),
        }
      );
      const conjunto = new Set(ids);
      setCola((prev) =>
        ESTADOS_EN_COLA.has(estadoMasivo)
          ? prev.map((item) =>
              conjunto.has(item.id) ? { ...item, estado: estadoMasivo } : item
            )
          : prev.filter((item) => !conjunto.has(item.id))
      );
      setExito(
        `Se actualizaron ${res.actualizados} equipo(s) a estado ${res.nuevo_estado}.`
      );
      setSeleccionadosIds([]);
      setMotivoMasivo("");
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          "No se pudo aplicar el cambio de estado masivo."
        )
      );
    } finally {
      setAplicandoMasivo(false);
    }
  };

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respCola, respComp, respAcc] = await Promise.all([
        solicitarApi<EquipoColaTaller[]>("/api/taller/cola"),
        solicitarApi<CatalogoPaginado>("/api/catalogo?tipo=COMPONENTE&por_pagina=200"),
        solicitarApi<CatalogoPaginado>("/api/catalogo?tipo=ACCESORIO&por_pagina=200").catch(
          () => ({ elementos: [] } as unknown as CatalogoPaginado)
        ),
      ]);
      setCola(respCola);
      const mapaArt = new Map<number, ArticuloCatalogo>();
      for (const a of [...(respComp.elementos || []), ...(respAcc.elementos || [])]) {
        mapaArt.set(a.id, a);
      }
      setComponentesCatalogo(Array.from(mapaArt.values()));
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la cola de taller."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos);

  const porPreparar = cola.filter((e) => e.estado === "POR_PREPARAR");
  const enHospital = cola.filter((e) => e.estado === "HOSPITAL");
  const repuestosLlegaron = cola.filter((e) => e.repuesto_disponible);

  const colaFiltrada = busquedaSerial.trim()
    ? cola.filter(
        (e) =>
          e.serial.includes(busquedaSerial.trim().toUpperCase()) ||
          e.modelo.toLowerCase().includes(busquedaSerial.trim().toLowerCase())
      )
    : cola;

  const manejarRegistrar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);

    if (!equipoId) {
      setError("Selecciona un equipo de la cola.");
      return;
    }

    const compsValidos = componentesUsados
      .filter((c) => c.articulo_id !== "")
      .map((c) => ({
        articulo_id: Number(c.articulo_id),
        cantidad: Number(c.cantidad || 1),
      }));
    if (cargadorPrepId) {
      const idCarg = Number(cargadorPrepId);
      const yaExiste = compsValidos.find((c) => c.articulo_id === idCarg);
      if (yaExiste) {
        yaExiste.cantidad += 1;
      } else {
        compsValidos.push({ articulo_id: idCarg, cantidad: 1 });
      }
    }

    const faltantesValidos =
      resultado === "HOSPITAL"
        ? repuestosFaltantes
            .filter((r) => r.descripcion.trim() !== "")
            .map((r) => ({
              descripcion: r.descripcion.trim(),
              cantidad: Number(r.cantidad || 1),
            }))
        : [];

    const notaFinal =
      tipo === "ESPECIAL" && reparacionEspecialDetalle.trim()
        ? `[REPARACIÓN ESPECIAL: ${reparacionEspecialDetalle.trim()}]${nota.trim() ? ` ${nota.trim()}` : ""}`
        : nota.trim();

    setGuardando(true);
    try {
      await solicitarApi("/api/taller/preparaciones", {
        method: "POST",
        body: JSON.stringify({
          equipo_id: Number(equipoId),
          tipo,
          pago_tecnico_usd:
            tipo === "ESPECIAL" && pagoEspecial !== ""
              ? Number(pagoEspecial)
              : null,
          componentes_usados: compsValidos,
          resultado,
          repuestos_faltantes: faltantesValidos,
          nota: notaFinal,
        }),
      });
      setExito("Preparación registrada correctamente (comisión y cargador/componentes sumados automáticamente al costo del equipo).");
      setEquipoId("");
      setNota("");
      setReparacionEspecialDetalle("");
      setPagoEspecial("");
      setCargadorPrepId("");
      setComponentesUsados([]);
      setRepuestosFaltantes([{ descripcion: "", cantidad: "1" }]);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "Error al registrar la preparación."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Taller · Preparaciones por Serial
          </h2>
          <p className="text-sm text-slate-500">
            Atiende equipos por preparar, descuenta componentes de Bodega y
            reporta repuestos faltantes a Logística.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={regularizandoCostos}
            onClick={() => void regularizarCostosMasivos()}
            title="Aplica retroactivamente $1.00 de costo de preparación a equipos ya cargados por Excel 28 cols que quedaron sin comisión"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-600 text-emerald-800 hover:text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            <CheckCircle2 className="w-4 h-4" />
            {regularizandoCostos ? "Regularizando..." : "Regularizar $1 Prep. Masiva"}
          </button>
          <button
            type="button"
            onClick={() => setMostrarDanados((v) => !v)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
              mostrarDanados
                ? "bg-[#191818] text-white border-[#191818]"
                : "border-red-300 bg-red-50 hover:bg-red-600 text-red-700 hover:text-white"
            }`}
          >
            {mostrarDanados ? "Ocultar Piezas Dañadas" : "Reportar Pieza Dañada"}
          </button>
          <button
            type="button"
            onClick={() => setMostrarReporteDiario((v) => !v)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
              mostrarReporteDiario
                ? "bg-[#191818] text-white border-[#191818]"
                : "border-[#E85A28]/40 bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white"
            }`}
          >
            <Printer className="w-4 h-4" />
            {mostrarReporteDiario ? "Ocultar Reporte Diario" : "Reporte Diario (Recibidos y Preparados)"}
          </button>
          <a
            href="/descargas/MESH_TEKIO_USB.zip"
            download="MESH_TEKIO_USB.zip"
            title="Descarga el paquete portable Tekio Mesh v2 (.bat + .ps1) para ejecutar desde pendrive USB en cada laptop"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-xs font-bold text-emerald-900 cursor-pointer transition"
          >
            <Download className="w-4 h-4 text-emerald-700" />
            Descargar MESH USB (.zip)
          </a>
          <button
            type="button"
            onClick={() =>
              void descargarPdfApi(
                "/api/preparacion/carga-masiva/plantilla?formato=xlsx",
                "tekio_plantilla_preparacion_28cols.xlsx"
              )
            }
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold text-[#191818] cursor-pointer"
          >
            <Download className="w-4 h-4 text-[#E85A28]" />
            Descargar Plantilla (28 columnas)
          </button>
          <button
            type="button"
            onClick={() => setModalCargaMasiva(true)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-black cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Carga Masiva (CSV / Excel)
          </button>
        </div>
      </div>

      {mostrarReporteDiario && <PanelReporteDiarioEquipos />}
      {mostrarDanados && (
        <PanelComponentesDanados
          verCostos={false}
          puedeGestionarEstado={false}
          puedeEliminar={false}
          origenPorDefecto="TALLER_PREPARACION"
        />
      )}

      <ModalCargaMasivaPreparacion
        abierto={modalCargaMasiva}
        onCerrar={() => setModalCargaMasiva(false)}
        onExito={(msg) => {
          setExito(msg);
          void cargarDatos();
        }}
      />

      {/* Tarjetas superiores */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white p-5 rounded-2xl border border-slate-200">
          <p className="text-xs font-bold uppercase text-slate-500">
            Por preparar
          </p>
          <p className="text-3xl font-black text-slate-900 mt-1">
            {porPreparar.length}
          </p>
        </div>
        <div className="bg-white p-5 rounded-2xl border border-amber-200">
          <p className="text-xs font-bold uppercase text-amber-700">
            En Hospital
          </p>
          <p className="text-3xl font-black text-amber-700 mt-1">
            {enHospital.length}
          </p>
        </div>
        <div className="bg-emerald-50 p-5 rounded-2xl border-2 border-emerald-300">
          <p className="text-xs font-bold uppercase text-emerald-800 flex items-center gap-1.5">
            <BellRing className="w-4 h-4" />
            Repuestos que llegaron
          </p>
          <p className="text-3xl font-black text-emerald-800 mt-1">
            {repuestosLlegaron.length}
          </p>
        </div>
      </div>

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

      {/* Formulario de preparación */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
        <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
          <Wrench className="w-4 h-4 text-[#E85A28]" />
          Registrar preparación de equipo
        </h3>

        <form onSubmit={manejarRegistrar} className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Filtrar serial en cola
              </label>
              <input
                type="text"
                value={busquedaSerial}
                onChange={(e) => setBusquedaSerial(e.target.value)}
                placeholder="Buscar serial..."
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Equipo en cola ({colaFiltrada.length})
              </label>
              <select
                required
                value={equipoId}
                onChange={(e) => setEquipoId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Seleccionar equipo...</option>
                {colaFiltrada.map((eq) => (
                  <option key={eq.id} value={eq.id}>
                    {eq.repuesto_disponible ? "🟢 [REPUESTO LLEGÓ] " : ""}
                    {eq.serial} — {eq.modelo || "Equipo"} ({eq.estado} ·{" "}
                    {eq.dias_en_taller}d)
                  </option>
                ))}
              </select>
              {equipoId && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      void abrirPdfEnPestanaApi(
                        `/api/inventario/equipos/${equipoId}/etiqueta-pdf?formato=termica&tipo=recepcion`
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-neutral-300 bg-white hover:bg-neutral-100 text-[#191818] text-xs font-bold cursor-pointer"
                  >
                    <Printer className="w-3.5 h-3.5 text-amber-600" />
                    Etiqueta Recepción
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void abrirPdfEnPestanaApi(
                        `/api/inventario/equipos/${equipoId}/etiqueta-pdf?formato=termica&tipo=final`
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
                  >
                    <Printer className="w-3.5 h-3.5" />
                    Etiqueta Final (con RAM/Disco)
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void abrirPdfEnPestanaApi(
                        `/api/inventario/equipos/${equipoId}/etiqueta-pdf?formato=carta&tipo=final`
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-neutral-200 bg-[#F6F6F6] hover:bg-neutral-200 text-neutral-700 text-xs font-bold cursor-pointer"
                  >
                    <Printer className="w-3.5 h-3.5" />
                    Final (Carta)
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Tipo de preparación
              </label>
              <select
                value={tipo}
                onChange={(e) => setTipo(e.target.value as TipoPreparacion)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="ESTANDAR">ESTANDAR ($1.00)</option>
                <option value="ESPECIAL">ESPECIAL — Reparación especial (monto personalizado)</option>
              </select>
            </div>

            {tipo === "ESPECIAL" && (
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Pago reparación especial (USD)
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  placeholder="Ej: 5.00"
                  value={pagoEspecial}
                  onChange={(e) => setPagoEspecial(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
            )}

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Resultado
              </label>
              <select
                value={resultado}
                onChange={(e) =>
                  setResultado(e.target.value as ResultadoPreparacion)
                }
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="LISTO">LISTO (vendible)</option>
                <option value="HOSPITAL">HOSPITAL (esperando repuesto)</option>
                <option value="CEMENTERIO">CEMENTERIO (baja)</option>
              </select>
            </div>
          </div>

          {tipo === "ESPECIAL" && (
            <div className="p-3.5 rounded-xl bg-amber-50/70 border border-amber-200 space-y-2">
              <label className="block text-xs font-black uppercase text-amber-900">
                Detalle de Reparación Especial (se guarda en historial y suma al costo del equipo)
              </label>
              <div className="flex flex-wrap gap-1.5">
                {[
                  "Cambio de pantalla",
                  "Cambio de teclado",
                  "Reparación de placa / Microsoldadura",
                  "Bisagras / Carcasa",
                  "Pin de carga / Flex",
                  "Mantenimiento térmico profundo",
                ].map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => setReparacionEspecialDetalle(chip)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold border cursor-pointer transition ${
                      reparacionEspecialDetalle === chip
                        ? "bg-amber-600 text-white border-amber-600"
                        : "bg-white text-amber-900 border-amber-200 hover:bg-amber-100"
                    }`}
                  >
                    {chip}
                  </button>
                ))}
              </div>
              <input
                type="text"
                value={reparacionEspecialDetalle}
                onChange={(e) => setReparacionEspecialDetalle(e.target.value)}
                placeholder="Describe la reparación especial realizada (ej. Reconstrucción de bisagra + cambio de flex)..."
                className="w-full px-3 py-2 rounded-xl border border-amber-300 text-sm bg-white"
              />
            </div>
          )}

          {/* Cargador asignado al equipo (descuenta stock y suma costo automáticamente) */}
          <div className="p-3.5 rounded-xl bg-[#FDF0EB]/70 border border-[#E85A28]/30 space-y-1.5">
            <label className="block text-xs font-black uppercase text-[#E85A28]">
              Cargador asignado al equipo (opcional — descuenta inventario y suma al costo)
            </label>
            <select
              value={cargadorPrepId}
              onChange={(e) => setCargadorPrepId(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white font-semibold text-[#191818]"
            >
              <option value="">
                No asignar cargador del inventario (el equipo ya traía cargador o no requiere)
              </option>
              {componentesCatalogo
                .filter((a) =>
                  `${a.descripcion} ${a.categoria} ${a.sku}`
                    .toLowerCase()
                    .match(/cargador|charger|adaptador|fuente/)
                )
                .map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.sku} — {c.descripcion}
                  </option>
                ))}
            </select>
          </div>

          {/* Componentes usados */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-xs font-bold uppercase text-slate-600">
                Componentes instalados (descuento automático en Bodega)
              </p>
              <button
                type="button"
                onClick={() =>
                  setComponentesUsados((prev) => [
                    ...prev,
                    { articulo_id: "", cantidad: "1" },
                  ])
                }
                className="inline-flex items-center gap-1 text-xs font-bold text-[#E85A28] cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                Agregar componente
              </button>
            </div>
            {componentesUsados.map((comp, idx) => (
              <div key={idx} className="flex gap-2 items-center">
                <select
                  value={comp.articulo_id}
                  onChange={(e) => {
                    const copia = [...componentesUsados];
                    copia[idx] = { ...copia[idx], articulo_id: e.target.value };
                    setComponentesUsados(copia);
                  }}
                  className="flex-1 px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                >
                  <option value="">Seleccionar componente...</option>
                  {componentesCatalogo.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.sku} — {c.descripcion}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min="1"
                  value={comp.cantidad}
                  onChange={(e) => {
                    const copia = [...componentesUsados];
                    copia[idx] = { ...copia[idx], cantidad: e.target.value };
                    setComponentesUsados(copia);
                  }}
                  className="w-20 px-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
                <button
                  type="button"
                  onClick={() =>
                    setComponentesUsados((prev) =>
                      prev.filter((_, i) => i !== idx)
                    )
                  }
                  className="p-2 text-red-600 hover:bg-red-50 rounded-lg cursor-pointer"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>

          {/* Repuestos faltantes si HOSPITAL */}
          {resultado === "HOSPITAL" && (
            <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 space-y-2">
              <div className="flex items-center justify-between">
                <p className="text-xs font-bold uppercase text-amber-800">
                  Repuestos que faltan (se enviará alerta automática a Logística)
                </p>
                <button
                  type="button"
                  onClick={() =>
                    setRepuestosFaltantes((prev) => [
                      ...prev,
                      { descripcion: "", cantidad: "1" },
                    ])
                  }
                  className="text-xs font-bold text-amber-900 cursor-pointer"
                >
                  + Otro repuesto
                </button>
              </div>
              {repuestosFaltantes.map((rep, idx) => (
                <div key={idx} className="flex gap-2">
                  <input
                    type="text"
                    placeholder="Ej: Pantalla 14 FHD 30 pines"
                    value={rep.descripcion}
                    onChange={(e) => {
                      const copia = [...repuestosFaltantes];
                      copia[idx] = { ...copia[idx], descripcion: e.target.value };
                      setRepuestosFaltantes(copia);
                    }}
                    className="flex-1 px-3 py-2 rounded-xl border border-amber-300 bg-white text-xs"
                  />
                  <input
                    type="number"
                    min="1"
                    value={rep.cantidad}
                    onChange={(e) => {
                      const copia = [...repuestosFaltantes];
                      copia[idx] = { ...copia[idx], cantidad: e.target.value };
                      setRepuestosFaltantes(copia);
                    }}
                    className="w-20 px-3 py-2 rounded-xl border border-amber-300 bg-white text-xs"
                  />
                </div>
              ))}
            </div>
          )}

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Nota técnica
            </label>
            <input
              type="text"
              value={nota}
              onChange={(e) => setNota(e.target.value)}
              placeholder="Ej: Cambio de pasta térmica, pruebas de batería OK"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={guardando}
              className="px-5 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
            >
              {guardando ? "Guardando..." : "Registrar preparación"}
            </button>
          </div>
        </form>
      </div>

      {/* Instalación directa de componente (RAM, SSD, cargador, batería) */}
      <form
        onSubmit={instalarComponenteEnEquipo}
        className="bg-white/80 backdrop-blur-md rounded-2xl border border-slate-200 p-5 space-y-3"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-black text-slate-900 flex items-center gap-2">
            <Plus className="w-4 h-4 text-[#E85A28]" />
            Agregar componente de inventario a equipo en preparación
          </h3>
          <span className="text-[11px] text-slate-500">
            Descuenta del stock y actualiza especificaciones del equipo
          </span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <select
            required
            value={compEquipoId}
            onChange={(e) => setCompEquipoId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold"
          >
            <option value="">Seleccionar equipo en cola...</option>
            {cola.map((eq) => (
              <option key={eq.id} value={eq.id}>
                {eq.serial} — {eq.modelo || "Equipo"} ({eq.estado})
              </option>
            ))}
          </select>
          <select
            required
            value={compArticuloId}
            onChange={(e) => setCompArticuloId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold"
          >
            <option value="">Componente (RAM, SSD, Batería...)...</option>
            {componentesCatalogo.map((c) => (
              <option key={c.id} value={c.id}>
                {c.sku} · {c.descripcion}
              </option>
            ))}
          </select>
          <div className="flex gap-2">
            <input
              type="number"
              min="1"
              required
              value={compCantidad}
              onChange={(e) => setCompCantidad(e.target.value)}
              className="w-20 px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs tabular-nums"
              placeholder="Cant."
            />
            <input
              type="text"
              value={compNota}
              onChange={(e) => setCompNota(e.target.value)}
              placeholder="Nota (opcional)..."
              className="flex-1 px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs"
            />
          </div>
          <button
            type="submit"
            disabled={instalandoComp}
            className="px-4 py-2 rounded-xl bg-[#191818] hover:bg-[#333] text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            {instalandoComp ? "Instalando..." : "Instalar Componente"}
          </button>
        </div>
      </form>

      {/* Cola actual */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : cola.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No hay equipos pendientes en la cola de taller.
          </div>
        ) : (
          <div className="space-y-3">
            {seleccionadosIds.length > 0 && (
              <div className="mx-4 mt-3 bg-[#FDF0EB] border border-[#E85A28]/30 rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-[#191818]">
                  {seleccionadosIds.length} equipo(s) seleccionado(s)
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={estadoMasivo}
                    onChange={(e) =>
                      setEstadoMasivo(e.target.value as EstadoEquipo)
                    }
                    className="px-2.5 py-1.5 rounded-lg border border-neutral-200 bg-white text-xs font-bold"
                  >
                    {ESTADOS_TALLER.map((est) => (
                      <option key={est} value={est}>
                        {est}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    value={motivoMasivo}
                    onChange={(e) => setMotivoMasivo(e.target.value)}
                    placeholder="Nota / motivo..."
                    className="px-2.5 py-1.5 rounded-lg border border-neutral-200 bg-white text-xs"
                  />
                  <button
                    type="button"
                    disabled={aplicandoMasivo}
                    onClick={() => void aplicarEstadoMasivo()}
                    className="px-3 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                  >
                    {aplicandoMasivo ? "Aplicando..." : "Cambiar Estado"}
                  </button>
                </div>
              </div>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-3 py-3 w-8">Sel.</th>
                    <th className="px-4 py-3">Serial</th>
                    <th className="px-4 py-3">Modelo</th>
                    <th className="px-4 py-3">Estado</th>
                    <th className="px-4 py-3">Días en taller</th>
                    <th className="px-4 py-3">Alertas</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {cola.map((eq) => (
                    <tr
                      key={eq.id}
                      className={
                        eq.repuesto_disponible ? "bg-emerald-50/70" : "hover:bg-slate-50"
                      }
                    >
                      <td className="px-3 py-3">
                        <input
                          type="checkbox"
                          checked={seleccionadosIds.includes(eq.id)}
                          onChange={() => alternarSeleccion(eq.id)}
                          aria-label={`Seleccionar ${eq.serial}`}
                          className="rounded border-neutral-300"
                        />
                      </td>
                      <td className="px-4 py-3 font-mono font-bold">
                        {eq.serial}
                      </td>
                    <td className="px-4 py-3">{eq.modelo || "—"}</td>
                    <td className="px-4 py-3">
                      <select
                        aria-label={`Cambiar estado de ${eq.serial}`}
                        value={eq.estado}
                        disabled={actualizandoEquipoId === eq.id}
                        onChange={(e) =>
                          void cambiarEstadoIndividual(
                            eq,
                            e.target.value as EstadoEquipo
                          )
                        }
                        className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-xs font-bold text-slate-800 cursor-pointer disabled:opacity-50"
                      >
                        {ESTADOS_TALLER.map((est) => (
                          <option key={est} value={est}>
                            {est}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="px-4 py-3 font-semibold">
                      {eq.dias_en_taller} días
                    </td>
                    <td className="px-4 py-3 text-xs">
                      {eq.repuesto_disponible ? (
                        <span className="px-2.5 py-1 rounded-full bg-emerald-600 text-white font-bold">
                          Repuesto llegó · Atención inmediata
                        </span>
                      ) : eq.repuestos_pendientes.length > 0 ? (
                        <span className="text-amber-700 font-semibold">
                          Esperando: {eq.repuestos_pendientes.join(", ")}
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </div>
        )}
      </div>
    </div>
  );
}
