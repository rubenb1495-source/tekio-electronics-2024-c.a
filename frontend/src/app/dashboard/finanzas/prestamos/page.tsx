"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CalendarClock,
  Camera,
  CheckCircle2,
  CreditCard,
  FileSpreadsheet,
  FileText,
  Pencil,
  Plus,
  Trash2,
  Wallet,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import VisorComprobanteEgreso, {
  subirArchivoComprobanteEgreso,
} from "@/components/VisorComprobanteEgreso";
import {
  descargarPdfApi,
  extraerMensajeError,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";
import type { InstrumentoFinanciero } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
interface CuotaPrestamo {
  id: number;
  nro_cuota: number;
  fecha_vencimiento: string;
  capital_usd: number;
  interes_usd: number;
  cuota_total_usd: number;
  estado: "PENDIENTE" | "PAGADA";
  fecha_pago: string | null;
  pago_egreso_id: number | null;
  referencia_pago: string;
  tiene_comprobante?: boolean;
  moneda_pago?: string | null;
  monto_bs?: number | null;
  tipo_tasa_referencia?: string | null;
  tasa_referencia_aplicada?: number | null;
  equivalente_usdt?: number | null;
}

interface PrestamoResumen {
  id: number;
  acreedor: string;
  monto_principal_usd: number;
  tasa_interes_mensual_pct?: number;
  tasa_interes_anual_pct: number;
  plazo_meses: number;
  fecha_inicio: string;
  estado: string;
  instrumento_desembolso_id: number | null;
  instrumento_desembolso: string | null;
  pago_desembolso_id?: number | null;
  desembolso_moneda?: string | null;
  desembolso_monto_bs?: number | null;
  desembolso_tipo_tasa?: string | null;
  desembolso_tasa_aplicada?: number | null;
  desembolso_equivalente_usdt?: number | null;
  desembolso_tiene_comprobante?: boolean;
  notas: string;
  capital_pagado_usd: number;
  intereses_pagados_usd: number;
  saldo_capital_usd: number;
  cuotas_pagadas: number;
  cuotas_totales: number;
  proxima_cuota: {
    id: number;
    nro_cuota: number;
    fecha_vencimiento: string;
    cuota_total_usd: number;
  } | null;
  cuotas: CuotaPrestamo[];
}

type ModalidadPagoCuota = "SOLO_INTERES" | "CUOTA_COMPLETA" | "ABONO_CAPITAL";

export default function PaginaPrestamos() {
  const { usuario, tasaHoy } = usarSesion();
  const esDireccion = usuario?.rol === "DIRECCION";

  const [prestamos, setPrestamos] = useState<PrestamoResumen[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal editar préstamo (DIRECCION)
  const [prestamoEditar, setPrestamoEditar] = useState<PrestamoResumen | null>(null);
  const [editAcreedor, setEditAcreedor] = useState("");
  const [editEstado, setEditEstado] = useState<"ACTIVO" | "PAGADO" | "ANULADO">("ACTIVO");
  const [editNotas, setEditNotas] = useState("");
  const [editMontoPrincipal, setEditMontoPrincipal] = useState("");
  const [editTasaMensual, setEditTasaMensual] = useState("");
  const [editPlazoMeses, setEditPlazoMeses] = useState("");
  const [editFechaInicio, setEditFechaInicio] = useState("");
  const [guardandoEdicion, setGuardandoEdicion] = useState(false);
  const [eliminandoId, setEliminandoId] = useState<number | null>(null);

  // Formulario nuevo préstamo
  const [acreedor, setAcreedor] = useState("");
  const [montoPrincipal, setMontoPrincipal] = useState("");
  const [tasaMensual, setTasaMensual] = useState("5");
  const [plazoMeses, setPlazoMeses] = useState("6");
  const [fechaInicio, setFechaInicio] = useState(fechaHoyCaracas());
  const [instrumentoDesembolsoId, setInstrumentoDesembolsoId] = useState("");
  const [tipoTasaDesembolso, setTipoTasaDesembolso] = useState<"BCV_USD" | "BCV_EUR" | "USDT" | "MANUAL">("BCV_USD");
  const [tasaManualDesembolso, setTasaManualDesembolso] = useState("");
  const [montoBsDesembolso, setMontoBsDesembolso] = useState("");
  const [fotoComprobanteDesembolso, setFotoComprobanteDesembolso] = useState<File | null>(null);
  const [notas, setNotas] = useState("");
  const [guardando, setGuardando] = useState(false);

  // Pago de cuota
  const [cuotaSeleccionada, setCuotaSeleccionada] = useState<{
    prestamoId: number;
    acreedor: string;
    saldoCapitalUsd: number;
    cuota: CuotaPrestamo;
  } | null>(null);
  const [modalidadPago, setModalidadPago] =
    useState<ModalidadPagoCuota>("CUOTA_COMPLETA");
  const [montoCapitalAbono, setMontoCapitalAbono] = useState("");
  const [instrumentoPagoId, setInstrumentoPagoId] = useState("");
  const [tipoTasaCuota, setTipoTasaCuota] = useState<"BCV_USD" | "BCV_EUR" | "USDT" | "MANUAL">("BCV_USD");
  const [tasaManualCuota, setTasaManualCuota] = useState("");
  const [montoBsCuota, setMontoBsCuota] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [fotoComprobantePago, setFotoComprobantePago] = useState<File | null>(null);
  const [subiendoFotoCuotaId, setSubiendoFotoCuotaId] = useState<number | null>(null);
  const [pagandoCuota, setPagandoCuota] = useState(false);
  const [descargandoReciboKey, setDescargandoReciboKey] = useState<string | null>(null);
  const [ultimoReciboPagado, setUltimoReciboPagado] = useState<{
    prestamoId: number;
    cuotaId: number;
    nroCuota: number;
  } | null>(null);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respPrest, respInst] = await Promise.all([
        solicitarApi<PrestamoResumen[]>("/api/finanzas/prestamos"),
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true"),
      ]);
      setPrestamos(respPrest);
      setInstrumentos(respInst);
      if (respInst.length > 0 && !instrumentoPagoId) {
        setInstrumentoPagoId(String(respInst[0].id));
      }
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudieron cargar los préstamos."));
    } finally {
      setCargando(false);
    }
  }, [instrumentoPagoId]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const crearPrestamo = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    setGuardando(true);
    try {
      const instDes = instrumentos.find((i) => String(i.id) === instrumentoDesembolsoId);
      const esBsDes = instDes?.moneda === "BS";
      const tUsdt = Number(tasaHoy?.tasa_usdt || 0);
      const tBcvUsd = Number(tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? 0);
      const tBcvEur = Number(tasaHoy?.tasa_bcv_eur ?? tBcvUsd);
      const tEfDes =
        Number(tasaManualDesembolso) > 0
          ? Number(tasaManualDesembolso)
          : tipoTasaDesembolso === "USDT"
          ? tUsdt
          : tipoTasaDesembolso === "BCV_EUR"
          ? tBcvEur
          : tBcvUsd;

      const creado = await solicitarApi<PrestamoResumen>("/api/finanzas/prestamos", {
        method: "POST",
        body: JSON.stringify({
          acreedor: acreedor.trim(),
          monto_principal_usd: Number(montoPrincipal),
          tasa_interes_mensual_pct: Number(tasaMensual || 0),
          plazo_meses: Number(plazoMeses),
          fecha_inicio: fechaInicio,
          instrumento_desembolso_id: instrumentoDesembolsoId
            ? Number(instrumentoDesembolsoId)
            : null,
          ...(esBsDes
            ? {
                tipo_tasa_referencia: tipoTasaDesembolso,
                tasa_referencia_aplicada: tEfDes > 0 ? tEfDes : undefined,
                monto_bs: Number(montoBsDesembolso) > 0 ? Number(montoBsDesembolso) : undefined,
              }
            : {}),
          notas: notas.trim(),
        }),
      });
      let msgFoto = "";
      if (fotoComprobanteDesembolso && creado.pago_desembolso_id) {
        try {
          await subirArchivoComprobanteEgreso("PAGO", creado.pago_desembolso_id, fotoComprobanteDesembolso);
          msgFoto = " Con comprobante de desembolso adjunto.";
        } catch {
          msgFoto = " (Préstamo creado; puedes subir la foto del desembolso desde la tarjeta).";
        }
      }
      setAcreedor("");
      setMontoPrincipal("");
      setMontoBsDesembolso("");
      setTasaManualDesembolso("");
      setFotoComprobanteDesembolso(null);
      setNotas("");
      setExito(`Préstamo registrado con tabla de amortización y asiento contable automático.${msgFoto}`);
      await cargarTodo();
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo registrar el préstamo."));
    } finally {
      setGuardando(false);
    }
  };

  const confirmarPagoCuota = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!cuotaSeleccionada || !instrumentoPagoId) return;

    let montoCapitalNumerico: number | undefined;
    if (modalidadPago === "ABONO_CAPITAL") {
      montoCapitalNumerico = Number(montoCapitalAbono);
      if (!Number.isFinite(montoCapitalNumerico) || montoCapitalNumerico <= 0) {
        setError("Indica un monto de abono a capital mayor a $0.00.");
        return;
      }
      if (montoCapitalNumerico > cuotaSeleccionada.saldoCapitalUsd + 0.001) {
        setError(
          `El abono a capital no puede exceder el saldo pendiente (${formatearUsd(
            cuotaSeleccionada.saldoCapitalUsd
          )}).`
        );
        return;
      }
    }

    setPagandoCuota(true);
    setError(null);
    setExito(null);
    try {
      const instPag = instrumentos.find((i) => String(i.id) === instrumentoPagoId);
      const esBsPag = instPag?.moneda === "BS";
      const tUsdt = Number(tasaHoy?.tasa_usdt || 0);
      const tBcvUsd = Number(tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? 0);
      const tBcvEur = Number(tasaHoy?.tasa_bcv_eur ?? tBcvUsd);
      const tEfPag =
        Number(tasaManualCuota) > 0
          ? Number(tasaManualCuota)
          : tipoTasaCuota === "USDT"
          ? tUsdt
          : tipoTasaCuota === "BCV_EUR"
          ? tBcvEur
          : tBcvUsd;

      const payload: Record<string, unknown> = {
        instrumento_id: Number(instrumentoPagoId),
        fecha_pago: fechaHoyCaracas(),
        referencia_pago: referenciaPago.trim(),
        modalidad_pago: modalidadPago,
        ...(esBsPag
          ? {
              tipo_tasa_referencia: tipoTasaCuota,
              tasa_referencia_aplicada: tEfPag > 0 ? tEfPag : undefined,
              monto_bs: Number(montoBsCuota) > 0 ? Number(montoBsCuota) : undefined,
            }
          : {}),
      };
      if (modalidadPago === "ABONO_CAPITAL" && montoCapitalNumerico !== undefined) {
        payload.monto_capital_usd = montoCapitalNumerico;
      }

      await solicitarApi(
        `/api/finanzas/prestamos/${cuotaSeleccionada.prestamoId}/cuotas/${cuotaSeleccionada.cuota.id}/pagar`,
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );

      let avisoFoto = "";
      if (fotoComprobantePago) {
        try {
          await subirFotoComprobanteInterno(
            cuotaSeleccionada.prestamoId,
            cuotaSeleccionada.cuota.id,
            fotoComprobantePago
          );
          avisoFoto = " Con foto/comprobante adjunto en el recibo.";
        } catch {
          avisoFoto = " (El pago se registró, pero no se pudo subir la foto; puedes adjuntarla desde la fila).";
        }
      }

      const etiqueta =
        modalidadPago === "SOLO_INTERES"
          ? "solo intereses"
          : modalidadPago === "ABONO_CAPITAL"
          ? "abono a capital + intereses"
          : "cuota programada";
      setExito(
        `Cuota #${cuotaSeleccionada.cuota.nro_cuota} de ${cuotaSeleccionada.acreedor} pagada (${etiqueta}) y contabilizada.${avisoFoto}`
      );
      setUltimoReciboPagado({
        prestamoId: cuotaSeleccionada.prestamoId,
        cuotaId: cuotaSeleccionada.cuota.id,
        nroCuota: cuotaSeleccionada.cuota.nro_cuota,
      });
      setCuotaSeleccionada(null);
      setModalidadPago("CUOTA_COMPLETA");
      setMontoCapitalAbono("");
      setMontoBsCuota("");
      setTasaManualCuota("");
      setReferenciaPago("");
      setFotoComprobantePago(null);
      await cargarTodo();
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo registrar el pago de la cuota."));
    } finally {
      setPagandoCuota(false);
    }
  };

  const subirFotoComprobanteInterno = async (
    prestamoId: number,
    cuotaId: number,
    archivo: File
  ) => {
    const formData = new FormData();
    formData.append("archivo", archivo);
    const token = obtenerToken();
    const res = await fetch(
      `${URL_BASE_API}/api/finanzas/prestamos/${prestamoId}/cuotas/${cuotaId}/comprobante`,
      {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: formData,
      }
    );
    if (!res.ok) {
      let msg = "No se pudo subir la foto del comprobante.";
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // Ignorar JSON inválido
      }
      throw new Error(msg);
    }
  };

  const adjuntarFotoDesdeFila = async (
    prestamoId: number,
    cuotaId: number,
    nroCuota: number,
    archivo: File | null
  ) => {
    if (!archivo) return;
    setError(null);
    setSubiendoFotoCuotaId(cuotaId);
    try {
      await subirFotoComprobanteInterno(prestamoId, cuotaId, archivo);
      setExito(
        `Foto/comprobante adjuntado a la cuota #${nroCuota}. Ya aparece integrada al descargar PDF o Word.`
      );
      setUltimoReciboPagado({ prestamoId, cuotaId, nroCuota });
      await cargarTodo();
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo adjuntar la foto al recibo.")
      );
    } finally {
      setSubiendoFotoCuotaId(null);
    }
  };

  const descargarReciboAbono = async (
    prestamoId: number,
    cuotaId: number,
    nroCuota: number,
    formato: "pdf" | "word" = "word"
  ) => {
    setError(null);
    const key = `${cuotaId}-${formato}`;
    setDescargandoReciboKey(key);
    try {
      const ruta =
        formato === "word"
          ? `/api/finanzas/prestamos/${prestamoId}/cuotas/${cuotaId}/recibo-word`
          : `/api/finanzas/prestamos/${prestamoId}/cuotas/${cuotaId}/recibo-pdf`;
      const ext = formato === "word" ? "docx" : "pdf";
      await descargarPdfApi(
        ruta,
        `Recibo_Prestamo_${prestamoId}_Cuota_${nroCuota}.${ext}`
      );
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          `No se pudo generar el recibo de pago en ${formato === "word" ? "Word" : "PDF"}.`
        )
      );
    } finally {
      setDescargandoReciboKey(null);
    }
  };

  const exportarPrestamosExcel = async () => {
    setError(null);
    try {
      await descargarPdfApi("/api/finanzas/prestamos/excel", "Prestamos_Tekio.xlsx");
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo exportar los préstamos a Excel."));
    }
  };

  const abrirModalEditarPrestamo = (p: PrestamoResumen) => {
    setPrestamoEditar(p);
    setEditAcreedor(p.acreedor);
    setEditEstado(
      p.estado === "PAGADO" || p.estado === "ANULADO" ? p.estado : "ACTIVO"
    );
    setEditNotas(p.notas || "");
    setEditMontoPrincipal(String(p.monto_principal_usd));
    const tasaMensualCalc =
      p.tasa_interes_mensual_pct ??
      Math.round((p.tasa_interes_anual_pct / 12) * 100) / 100;
    setEditTasaMensual(String(tasaMensualCalc));
    setEditPlazoMeses(String(p.plazo_meses));
    setEditFechaInicio(p.fecha_inicio);
    setError(null);
    setExito(null);
  };

  const guardarEdicionPrestamo = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!prestamoEditar) return;
    setGuardandoEdicion(true);
    setError(null);
    setExito(null);
    try {
      const payload: Record<string, unknown> = {
        acreedor: editAcreedor.trim(),
        estado: editEstado,
        notas: editNotas.trim(),
      };
      if (prestamoEditar.cuotas_pagadas === 0) {
        payload.monto_principal_usd = Number(editMontoPrincipal);
        payload.tasa_interes_mensual_pct = Number(editTasaMensual || 0);
        payload.plazo_meses = Number(editPlazoMeses);
        payload.fecha_inicio = editFechaInicio;
      }
      await solicitarApi(`/api/finanzas/prestamos/${prestamoEditar.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      setExito(`Préstamo #${prestamoEditar.id} (${editAcreedor.trim()}) actualizado correctamente.`);
      setPrestamoEditar(null);
      await cargarTodo();
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo actualizar el préstamo."));
    } finally {
      setGuardandoEdicion(false);
    }
  };

  const eliminarPrestamo = async (p: PrestamoResumen) => {
    const ok = window.confirm(
      `¿Seguro que deseas eliminar el préstamo #${p.id} de ${p.acreedor} (${formatearUsd(
        p.monto_principal_usd
      )})? Esta acción eliminará sus cuotas y revertirá el desembolso si existía.`
    );
    if (!ok) return;
    setEliminandoId(p.id);
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/finanzas/prestamos/${p.id}`, {
        method: "DELETE",
      });
      setExito(`Préstamo #${p.id} (${p.acreedor}) eliminado correctamente.`);
      await cargarTodo();
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo eliminar el préstamo."));
    } finally {
      setEliminandoId(null);
    }
  };

  const totalActivos = prestamos.filter((p) => p.estado === "ACTIVO").length;
  const totalCapitalPendiente = prestamos.reduce(
    (acc, p) => acc + p.saldo_capital_usd,
    0
  );
  const totalInteresesPagados = prestamos.reduce(
    (acc, p) => acc + p.intereses_pagados_usd,
    0
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Préstamos y Tabla de Amortización
          </h2>
          <p className="text-sm text-slate-500">
            Control de financiamientos, cuotas con vencimientos en alertas inteligentes y contabilización automática por partida doble.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void exportarPrestamosExcel()}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Exportar Excel
          </button>
        </div>
      </div>

      {/* KPIs */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white/80 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5">
          <p className="text-xs font-bold uppercase text-neutral-500 flex items-center gap-1.5">
            <CreditCard className="w-4 h-4 text-[#E85A28]" />
            Préstamos activos
          </p>
          <p className="text-3xl font-black text-[#191818] mt-1 tabular-nums">
            {totalActivos}
          </p>
        </div>
        <div className="bg-white/80 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5">
          <p className="text-xs font-bold uppercase text-neutral-500 flex items-center gap-1.5">
            <Wallet className="w-4 h-4 text-[#E85A28]" />
            Capital pendiente por pagar
          </p>
          <p className="text-3xl font-black text-[#191818] mt-1 tabular-nums">
            {formatearUsd(totalCapitalPendiente)}
          </p>
        </div>
        <div className="bg-white/80 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5">
          <p className="text-xs font-bold uppercase text-neutral-500 flex items-center gap-1.5">
            <CalendarClock className="w-4 h-4 text-emerald-600" />
            Intereses pagados acumulados
          </p>
          <p className="text-3xl font-black text-emerald-700 mt-1 tabular-nums">
            {formatearUsd(totalInteresesPagados)}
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
        <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <div className="flex items-center gap-2.5">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{exito}</span>
          </div>
          {ultimoReciboPagado && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={descargandoReciboKey === `${ultimoReciboPagado.cuotaId}-word`}
                onClick={() =>
                  void descargarReciboAbono(
                    ultimoReciboPagado.prestamoId,
                    ultimoReciboPagado.cuotaId,
                    ultimoReciboPagado.nroCuota,
                    "word"
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-700 hover:bg-blue-800 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                <FileText className="w-3.5 h-3.5" />
                {descargandoReciboKey === `${ultimoReciboPagado.cuotaId}-word`
                  ? "Generando Word..."
                  : "Recibo Word (Media Carta)"}
              </button>
              <button
                type="button"
                disabled={descargandoReciboKey === `${ultimoReciboPagado.cuotaId}-pdf`}
                onClick={() =>
                  void descargarReciboAbono(
                    ultimoReciboPagado.prestamoId,
                    ultimoReciboPagado.cuotaId,
                    ultimoReciboPagado.nroCuota,
                    "pdf"
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                <FileText className="w-3.5 h-3.5 text-[#E85A28]" />
                {descargandoReciboKey === `${ultimoReciboPagado.cuotaId}-pdf`
                  ? "Generando PDF..."
                  : "Recibo PDF"}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Registrar nuevo préstamo */}
      <form
        onSubmit={crearPrestamo}
        className="bg-white/80 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-6 space-y-4"
      >
        <h3 className="text-base font-bold text-[#191818] flex items-center gap-2">
          <Plus className="w-4 h-4 text-[#E85A28]" />
          Registrar nuevo préstamo
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-bold text-neutral-700 mb-1">
              Acreedor / Institución
            </label>
            <input
              type="text"
              required
              value={acreedor}
              onChange={(e) => setAcreedor(e.target.value)}
              placeholder="Ej: Banco Mercantil / Inversionista"
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-neutral-700 mb-1">
              Monto Principal (USD)
            </label>
            <input
              type="number"
              step="0.01"
              min="1"
              required
              value={montoPrincipal}
              onChange={(e) => setMontoPrincipal(e.target.value)}
              placeholder="5000.00"
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-neutral-700 mb-1">
              Tasa Interés Mensual (%)
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              max="100"
              value={tasaMensual}
              onChange={(e) => setTasaMensual(e.target.value)}
              placeholder="Ej: 5"
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-neutral-700 mb-1">
              Plazo (Meses)
            </label>
            <input
              type="number"
              min="1"
              max="120"
              required
              value={plazoMeses}
              onChange={(e) => setPlazoMeses(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-neutral-700 mb-1">
              Fecha de inicio
            </label>
            <input
              type="date"
              required
              value={fechaInicio}
              onChange={(e) => setFechaInicio(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-neutral-700 mb-1">
              Instrumento de desembolso (opcional)
            </label>
            <select
              value={instrumentoDesembolsoId}
              onChange={(e) => {
                setInstrumentoDesembolsoId(e.target.value);
                setMontoBsDesembolso("");
                setTasaManualDesembolso("");
              }}
              className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
            >
              <option value="">Solo registro contable</option>
              {instrumentos.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.nombre} ({i.moneda})
                </option>
              ))}
            </select>
          </div>
        </div>
        {(() => {
          const instDes = instrumentos.find((i) => String(i.id) === instrumentoDesembolsoId);
          const esBsDes = instDes?.moneda === "BS";
          if (!esBsDes) return null;
          const tUsdt = Number(tasaHoy?.tasa_usdt || 0);
          const tBcvUsd = Number(tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? 0);
          const tBcvEur = Number(tasaHoy?.tasa_bcv_eur ?? tBcvUsd);
          const tEf =
            Number(tasaManualDesembolso) > 0
              ? Number(tasaManualDesembolso)
              : tipoTasaDesembolso === "USDT"
              ? tUsdt
              : tipoTasaDesembolso === "BCV_EUR"
              ? tBcvEur
              : tBcvUsd;
          const bsCalc =
            Number(montoBsDesembolso) > 0
              ? Number(montoBsDesembolso)
              : tEf > 0
              ? Math.round(Number(montoPrincipal || 0) * tEf * 100) / 100
              : 0;
          const realUsdt = tUsdt > 0 && bsCalc > 0 ? bsCalc / tUsdt : Number(montoPrincipal || 0);
          return (
            <div className="p-3 rounded-xl bg-orange-50/80 border border-orange-200 space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-black text-slate-700 mr-1">Tasa Desembolso Bs:</span>
                {(
                  [
                    { id: "BCV_USD", label: `Dólar BCV (${tBcvUsd || "—"})` },
                    { id: "BCV_EUR", label: `Euro BCV (${tBcvEur || "—"})` },
                    { id: "USDT", label: `USDT (${tUsdt || "—"})` },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setTipoTasaDesembolso(opt.id);
                      setTasaManualDesembolso("");
                    }}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                      tipoTasaDesembolso === opt.id && !tasaManualDesembolso
                        ? "bg-[#E85A28] text-white"
                        : "bg-white border border-orange-200 text-slate-700 hover:bg-orange-100"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
                <input
                  type="number"
                  step="0.0001"
                  value={tasaManualDesembolso}
                  onChange={(e) => {
                    setTasaManualDesembolso(e.target.value);
                    if (e.target.value) setTipoTasaDesembolso("MANUAL");
                  }}
                  placeholder="Tasa manual..."
                  className="w-28 px-2 py-1 rounded-lg border border-orange-300 bg-white text-[11px] tabular-nums"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs tabular-nums">
                <div className="flex items-center gap-2">
                  <label className="font-bold text-slate-700">Monto en Bs (opcional):</label>
                  <input
                    type="number"
                    step="0.01"
                    value={montoBsDesembolso}
                    onChange={(e) => setMontoBsDesembolso(e.target.value)}
                    placeholder={bsCalc > 0 ? bsCalc.toFixed(2) : "Calculado auto"}
                    className="w-36 px-2 py-1 rounded-lg border border-orange-300 bg-white text-xs font-mono"
                  />
                </div>
                <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-900 font-black">
                  Equivalente Real USDT: {formatearUsd(realUsdt)} USDT ({bsCalc.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Bs)
                </span>
              </div>
            </div>
          );
        })()}
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="text"
            value={notas}
            onChange={(e) => setNotas(e.target.value)}
            placeholder="Notas u observaciones del contrato..."
            className="flex-1 min-w-[220px] px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
          />
          {instrumentoDesembolsoId && (
            <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold text-neutral-700 cursor-pointer">
              <Camera className="w-3.5 h-3.5 text-[#E85A28]" />
              {fotoComprobanteDesembolso ? fotoComprobanteDesembolso.name : "Foto/PDF desembolso"}
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,application/pdf"
                className="hidden"
                onChange={(e) => setFotoComprobanteDesembolso(e.target.files?.[0] || null)}
              />
            </label>
          )}
          <button
            type="submit"
            disabled={guardando}
            className="px-5 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
          >
            {guardando ? "Registrando..." : "Crear Préstamo y Amortización"}
          </button>
        </div>
      </form>

      {/* Modal rápido de pago de cuota */}
      {cuotaSeleccionada && (() => {
        const interesMes = cuotaSeleccionada.cuota.interes_usd;
        const saldoActual = cuotaSeleccionada.saldoCapitalUsd;
        const capitalAplicado =
          modalidadPago === "SOLO_INTERES"
            ? 0
            : modalidadPago === "ABONO_CAPITAL"
            ? Math.max(0, Number(montoCapitalAbono) || 0)
            : cuotaSeleccionada.cuota.capital_usd;
        const totalAPagar = capitalAplicado + interesMes;
        const nuevoSaldo = Math.max(0, Math.round((saldoActual - capitalAplicado) * 100) / 100);
        const excedeSaldo =
          modalidadPago === "ABONO_CAPITAL" && capitalAplicado > saldoActual + 0.001;

        return (
          <form
            onSubmit={confirmarPagoCuota}
            className="bg-[#FDF0EB] border border-[#E85A28]/40 rounded-2xl p-5 space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-black text-[#191818]">
                  Pagar Cuota #{cuotaSeleccionada.cuota.nro_cuota} ·{" "}
                  {cuotaSeleccionada.acreedor}
                </h4>
                <p className="text-xs text-neutral-600 tabular-nums">
                  Saldo capital actual: <strong>{formatearUsd(saldoActual)}</strong> ·
                  Cuota programada: {formatearUsd(cuotaSeleccionada.cuota.capital_usd)}{" "}
                  capital + {formatearUsd(interesMes)} interés
                </p>
              </div>
              <button
                type="button"
                onClick={() => setCuotaSeleccionada(null)}
                className="text-xs font-bold text-neutral-600 hover:underline cursor-pointer"
              >
                Cancelar
              </button>
            </div>

            {/* Selector de modalidad mensual */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <button
                type="button"
                disabled={interesMes <= 0}
                onClick={() => setModalidadPago("SOLO_INTERES")}
                className={`px-3 py-2.5 rounded-xl border text-left transition cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                  modalidadPago === "SOLO_INTERES"
                    ? "bg-[#E85A28] border-[#E85A28] text-white"
                    : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                }`}
              >
                <p className="text-xs font-black">Solo Intereses</p>
                <p
                  className={`text-[11px] tabular-nums ${
                    modalidadPago === "SOLO_INTERES"
                      ? "text-white/90"
                      : "text-neutral-500"
                  }`}
                >
                  Paga {formatearUsd(interesMes)} · Capital intacto
                </p>
              </button>

              <button
                type="button"
                onClick={() => setModalidadPago("CUOTA_COMPLETA")}
                className={`px-3 py-2.5 rounded-xl border text-left transition cursor-pointer ${
                  modalidadPago === "CUOTA_COMPLETA"
                    ? "bg-[#E85A28] border-[#E85A28] text-white"
                    : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                }`}
              >
                <p className="text-xs font-black">Cuota Programada</p>
                <p
                  className={`text-[11px] tabular-nums ${
                    modalidadPago === "CUOTA_COMPLETA"
                      ? "text-white/90"
                      : "text-neutral-500"
                  }`}
                >
                  Total {formatearUsd(cuotaSeleccionada.cuota.cuota_total_usd)}
                </p>
              </button>

              <button
                type="button"
                onClick={() => {
                  setModalidadPago("ABONO_CAPITAL");
                  if (!montoCapitalAbono) {
                    setMontoCapitalAbono(
                      String(cuotaSeleccionada.cuota.capital_usd || saldoActual)
                    );
                  }
                }}
                className={`px-3 py-2.5 rounded-xl border text-left transition cursor-pointer ${
                  modalidadPago === "ABONO_CAPITAL"
                    ? "bg-[#E85A28] border-[#E85A28] text-white"
                    : "bg-white border-neutral-200 text-[#191818] hover:border-[#E85A28]/60"
                }`}
              >
                <p className="text-xs font-black">Amortizar a Capital</p>
                <p
                  className={`text-[11px] ${
                    modalidadPago === "ABONO_CAPITAL"
                      ? "text-white/90"
                      : "text-neutral-500"
                  }`}
                >
                  Monto libre a capital + interés
                </p>
              </button>
            </div>

            {modalidadPago === "ABONO_CAPITAL" && (
              <div className="bg-white border border-neutral-200 rounded-xl p-3 flex flex-wrap items-end gap-3">
                <div className="flex-1 min-w-[200px]">
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Monto a amortizar a capital (USD · máx. {formatearUsd(saldoActual)})
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    max={saldoActual}
                    required
                    value={montoCapitalAbono}
                    onChange={(e) => setMontoCapitalAbono(e.target.value)}
                    placeholder="Ej: 500.00"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
                  />
                </div>
                <button
                  type="button"
                  onClick={() => setMontoCapitalAbono(saldoActual.toFixed(2))}
                  className="px-3 py-2 rounded-xl border border-[#E85A28] text-[#E85A28] hover:bg-[#FDF0EB] text-xs font-bold cursor-pointer"
                >
                  Liquidar saldo total ({formatearUsd(saldoActual)})
                </button>
              </div>
            )}

            {/* Resumen dinámico del pago */}
            <div className="bg-white/90 border border-[#E85A28]/20 rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs tabular-nums">
              <div className="flex flex-wrap items-center gap-4">
                <span>
                  Capital:{" "}
                  <strong className="text-[#191818]">
                    {formatearUsd(capitalAplicado)}
                  </strong>
                </span>
                <span>
                  Interés:{" "}
                  <strong className="text-amber-700">
                    {formatearUsd(interesMes)}
                  </strong>
                </span>
                <span>
                  Total a desembolsar:{" "}
                  <strong className="text-[#E85A28] text-sm">
                    {formatearUsd(totalAPagar)}
                  </strong>
                </span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-neutral-600">
                  Nuevo saldo capital:{" "}
                  <strong className="text-[#191818]">
                    {formatearUsd(nuevoSaldo)}
                  </strong>
                </span>
                {nuevoSaldo === 0 && !excedeSaldo && (
                  <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                    Préstamo quedará liquidado
                  </span>
                )}
              </div>
            </div>

            {modalidadPago === "SOLO_INTERES" && (
              <p className="text-[11px] text-neutral-600">
                El saldo de capital se mantiene intacto en{" "}
                <strong className="tabular-nums">{formatearUsd(saldoActual)}</strong> y las
                cuotas restantes se recalcularán automáticamente.
              </p>
            )}
            {excedeSaldo && (
              <p className="text-xs font-bold text-red-600">
                El monto ingresado excede el saldo de capital pendiente (
                {formatearUsd(saldoActual)}).
              </p>
            )}

            <div className="bg-white border border-dashed border-neutral-300 rounded-xl p-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs text-neutral-700">
                <Camera className="w-4 h-4 text-[#E85A28] shrink-0" />
                <span>
                  <strong>Foto del efectivo / comprobante (opcional):</strong>{" "}
                  {fotoComprobantePago ? (
                    <span className="text-emerald-700 font-semibold">
                      {fotoComprobantePago.name}
                    </span>
                  ) : (
                    "Si la adjuntas aquí, el sistema la coloca automáticamente dentro del recibo PDF y Word."
                  )}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-neutral-100 hover:bg-neutral-200 text-xs font-bold text-[#191818] cursor-pointer">
                  <Camera className="w-3.5 h-3.5 text-[#E85A28]" />
                  {fotoComprobantePago ? "Cambiar foto" : "Seleccionar foto"}
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null;
                      setFotoComprobantePago(f);
                    }}
                  />
                </label>
                {fotoComprobantePago && (
                  <button
                    type="button"
                    onClick={() => setFotoComprobantePago(null)}
                    className="text-xs font-bold text-red-600 hover:underline cursor-pointer"
                  >
                    Quitar
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <select
                required
                value={instrumentoPagoId}
                onChange={(e) => {
                  setInstrumentoPagoId(e.target.value);
                  setMontoBsCuota("");
                  setTasaManualCuota("");
                }}
                className="px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
              >
                {instrumentos.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.nombre} ({i.moneda})
                  </option>
                ))}
              </select>
              <input
                type="text"
                value={referenciaPago}
                onChange={(e) => setReferenciaPago(e.target.value)}
                placeholder="Nro. referencia / comprobante..."
                className="px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
              />
              <button
                type="submit"
                disabled={pagandoCuota || excedeSaldo}
                className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
              >
                {pagandoCuota
                  ? "Contabilizando..."
                  : modalidadPago === "SOLO_INTERES"
                  ? "Pagar Solo Intereses"
                  : modalidadPago === "ABONO_CAPITAL"
                  ? "Confirmar Abono a Capital"
                  : "Confirmar Pago de Cuota"}
              </button>
            </div>

            {(() => {
              const instPag = instrumentos.find((i) => String(i.id) === instrumentoPagoId);
              if (instPag?.moneda !== "BS") return null;
              const tUsdt = Number(tasaHoy?.tasa_usdt || 0);
              const tBcvUsd = Number(tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? 0);
              const tBcvEur = Number(tasaHoy?.tasa_bcv_eur ?? tBcvUsd);
              const tEf =
                Number(tasaManualCuota) > 0
                  ? Number(tasaManualCuota)
                  : tipoTasaCuota === "USDT"
                  ? tUsdt
                  : tipoTasaCuota === "BCV_EUR"
                  ? tBcvEur
                  : tBcvUsd;
              const bsCalc =
                Number(montoBsCuota) > 0
                  ? Number(montoBsCuota)
                  : tEf > 0
                  ? Math.round(totalAPagar * tEf * 100) / 100
                  : 0;
              const realUsdt = tUsdt > 0 && bsCalc > 0 ? bsCalc / tUsdt : totalAPagar;
              return (
                <div className="p-3 rounded-xl bg-white border border-orange-200 space-y-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-xs font-black text-slate-700 mr-1">Tasa Pago en Bs:</span>
                    {(
                      [
                        { id: "BCV_USD", label: `Dólar BCV (${tBcvUsd || "—"})` },
                        { id: "BCV_EUR", label: `Euro BCV (${tBcvEur || "—"})` },
                        { id: "USDT", label: `USDT (${tUsdt || "—"})` },
                      ] as const
                    ).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => {
                          setTipoTasaCuota(opt.id);
                          setTasaManualCuota("");
                        }}
                        className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                          tipoTasaCuota === opt.id && !tasaManualCuota
                            ? "bg-[#E85A28] text-white"
                            : "bg-orange-50 border border-orange-200 text-slate-700 hover:bg-orange-100"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                    <input
                      type="number"
                      step="0.0001"
                      value={tasaManualCuota}
                      onChange={(e) => {
                        setTasaManualCuota(e.target.value);
                        if (e.target.value) setTipoTasaCuota("MANUAL");
                      }}
                      placeholder="Tasa manual..."
                      className="w-28 px-2 py-1 rounded-lg border border-orange-300 bg-white text-[11px] tabular-nums"
                    />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs tabular-nums">
                    <div className="flex items-center gap-2">
                      <label className="font-bold text-slate-700">Monto en Bs:</label>
                      <input
                        type="number"
                        step="0.01"
                        value={montoBsCuota}
                        onChange={(e) => setMontoBsCuota(e.target.value)}
                        placeholder={bsCalc > 0 ? bsCalc.toFixed(2) : "Calculado auto"}
                        className="w-36 px-2 py-1 rounded-lg border border-orange-300 bg-white text-xs font-mono"
                      />
                    </div>
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-900 font-black">
                      Costo Real USDT: {formatearUsd(realUsdt)} USDT ({bsCalc.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Bs)
                    </span>
                  </div>
                </div>
              );
            })()}
          </form>
        );
      })()}

      {/* Listado de préstamos y tablas de amortización */}
      {cargando ? (
        <div className="bg-white/80 border border-neutral-200 rounded-2xl p-6 space-y-3">
          {[1, 2].map((i) => (
            <div key={i} className="h-14 rounded-xl bg-neutral-100 animate-pulse" />
          ))}
        </div>
      ) : prestamos.length === 0 ? (
        <div className="bg-white/80 border border-neutral-200 rounded-2xl p-10 text-center text-sm text-neutral-500">
          No hay préstamos registrados todavía.
        </div>
      ) : (
        <div className="space-y-4">
          {prestamos.map((p) => (
            <div
              key={p.id}
              className="bg-white/80 backdrop-blur-md border border-neutral-200/80 rounded-2xl overflow-hidden"
            >
              <div className="p-5 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-black text-[#191818]">
                      {p.acreedor}
                    </h3>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${
                        p.estado === "PAGADO"
                          ? "bg-emerald-100 text-emerald-800"
                          : p.estado === "ANULADO"
                          ? "bg-red-100 text-red-800"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {p.estado}
                    </span>
                  </div>
                  <p className="text-xs text-neutral-500 mt-0.5 tabular-nums">
                    Inicio: {p.fecha_inicio} · Plazo: {p.plazo_meses} meses · Tasa mensual:{" "}
                    {Number(
                      p.tasa_interes_mensual_pct ??
                        Math.round((p.tasa_interes_anual_pct / 12) * 100) / 100
                    )}
                    % · Cuotas: {p.cuotas_pagadas}/{p.cuotas_totales}
                  </p>
                  {p.pago_desembolso_id && (
                    <div className="flex flex-wrap items-center gap-2 mt-1.5">
                      {p.desembolso_moneda === "BS" && p.desembolso_equivalente_usdt != null && (
                        <span className="px-2 py-0.5 rounded-md bg-emerald-50 border border-emerald-200 text-[10px] font-bold text-emerald-800 tabular-nums">
                          Desembolso Real: {formatearUsd(p.desembolso_equivalente_usdt)} USDT
                          {p.desembolso_tipo_tasa ? ` · ${p.desembolso_tipo_tasa}` : ""}
                        </span>
                      )}
                      <VisorComprobanteEgreso
                        tipo="PAGO"
                        id={p.pago_desembolso_id}
                        tieneComprobante={Boolean(p.desembolso_tiene_comprobante)}
                        alCambiar={() => void cargarTodo()}
                      />
                    </div>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-5 text-right tabular-nums">
                  <div>
                    <p className="text-[11px] uppercase font-bold text-slate-500">
                      Principal
                    </p>
                    <p className="text-sm font-black text-slate-900">
                      {formatearUsd(p.monto_principal_usd)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] uppercase font-bold text-slate-500">
                      Saldo Capital
                    </p>
                    <p className="text-sm font-black text-[#E85A28]">
                      {formatearUsd(p.saldo_capital_usd)}
                    </p>
                  </div>
                  {esDireccion && (
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      <button
                        type="button"
                        onClick={() => abrirModalEditarPrestamo(p)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
                      >
                        <Pencil className="w-3.5 h-3.5 text-[#E85A28]" />
                        Editar
                      </button>
                      {p.cuotas_pagadas === 0 && (
                        <button
                          type="button"
                          disabled={eliminandoId === p.id}
                          onClick={() => void eliminarPrestamo(p)}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-xs font-bold text-red-700 cursor-pointer disabled:opacity-50"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                          {eliminandoId === p.id ? "Eliminando..." : "Eliminar"}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-neutral-50 text-neutral-500 uppercase">
                    <tr>
                      <th className="px-4 py-2.5">Cuota</th>
                      <th className="px-4 py-2.5">Vencimiento</th>
                      <th className="px-4 py-2.5 text-right">Capital</th>
                      <th className="px-4 py-2.5 text-right">Interés</th>
                      <th className="px-4 py-2.5 text-right">Total Cuota</th>
                      <th className="px-4 py-2.5">Estado</th>
                      <th className="px-4 py-2.5 text-right">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100 tabular-nums">
                    {p.cuotas.map((c) => (
                      <tr key={c.id} className="hover:bg-neutral-50/80">
                        <td className="px-4 py-2.5 font-bold">#{c.nro_cuota}</td>
                        <td className="px-4 py-2.5">{c.fecha_vencimiento}</td>
                        <td className="px-4 py-2.5 text-right">
                          {formatearUsd(c.capital_usd)}
                        </td>
                        <td className="px-4 py-2.5 text-right text-amber-700">
                          {formatearUsd(c.interes_usd)}
                        </td>
                        <td className="px-4 py-2.5 text-right font-bold text-[#191818]">
                          <div>{formatearUsd(c.cuota_total_usd)}</div>
                          {c.moneda_pago === "BS" && c.equivalente_usdt != null && (
                            <div className="text-[10px] font-semibold text-emerald-700">
                              Real: {formatearUsd(c.equivalente_usdt)} USDT
                              {c.tipo_tasa_referencia ? ` · ${c.tipo_tasa_referencia}` : ""}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              c.estado === "PAGADA"
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-neutral-100 text-neutral-700"
                            }`}
                          >
                            {c.estado}
                            {c.fecha_pago ? ` · ${c.fecha_pago}` : ""}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            {c.estado === "PENDIENTE" ? (
                              <button
                                type="button"
                                onClick={() => {
                                  setCuotaSeleccionada({
                                    prestamoId: p.id,
                                    acreedor: p.acreedor,
                                    saldoCapitalUsd: p.saldo_capital_usd,
                                    cuota: c,
                                  });
                                  setModalidadPago("CUOTA_COMPLETA");
                                  setMontoCapitalAbono(
                                    String(c.capital_usd > 0 ? c.capital_usd : p.saldo_capital_usd)
                                  );
                                  setError(null);
                                }}
                                className="px-2.5 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
                              >
                                Pagar Cuota
                              </button>
                            ) : (
                              <>
                                <span className="text-slate-500">
                                  {c.referencia_pago || "Pagada"}
                                </span>
                                <label
                                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                                    c.tiene_comprobante
                                      ? "bg-emerald-50 border border-emerald-300 text-emerald-800 hover:bg-emerald-100"
                                      : "bg-neutral-100 border border-neutral-300 text-neutral-700 hover:bg-neutral-200"
                                  }`}
                                  title={
                                    c.tiene_comprobante
                                      ? "Foto/comprobante ya adjunto en el recibo. Clic para reemplazar."
                                      : "Adjuntar foto del efectivo o comprobante para incluirla en el recibo PDF y Word"
                                  }
                                >
                                  <Camera className="w-3 h-3 text-[#E85A28]" />
                                  {subiendoFotoCuotaId === c.id
                                    ? "Subiendo..."
                                    : c.tiene_comprobante
                                    ? "Foto ✓"
                                    : "Adjuntar Foto"}
                                  <input
                                    type="file"
                                    accept="image/*"
                                    disabled={subiendoFotoCuotaId === c.id}
                                    className="hidden"
                                    onChange={(e) => {
                                      const f = e.target.files?.[0] || null;
                                      e.target.value = "";
                                      void adjuntarFotoDesdeFila(
                                        p.id,
                                        c.id,
                                        c.nro_cuota,
                                        f
                                      );
                                    }}
                                  />
                                </label>
                                <button
                                  type="button"
                                  disabled={descargandoReciboKey === `${c.id}-word`}
                                  onClick={() =>
                                    void descargarReciboAbono(p.id, c.id, c.nro_cuota, "word")
                                  }
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-blue-700 hover:bg-blue-800 text-white text-[11px] font-bold cursor-pointer disabled:opacity-50"
                                  title="Generar recibo editable en Word (Media Carta) para adjuntar foto o comprobante"
                                >
                                  <FileText className="w-3 h-3" />
                                  {descargandoReciboKey === `${c.id}-word`
                                    ? "Generando..."
                                    : "Word"}
                                </button>
                                <button
                                  type="button"
                                  disabled={descargandoReciboKey === `${c.id}-pdf`}
                                  onClick={() =>
                                    void descargarReciboAbono(p.id, c.id, c.nro_cuota, "pdf")
                                  }
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#191818] hover:bg-neutral-800 text-white text-[11px] font-bold cursor-pointer disabled:opacity-50"
                                  title="Generar recibo de pago en PDF (Media Carta)"
                                >
                                  <FileText className="w-3 h-3 text-[#E85A28]" />
                                  {descargandoReciboKey === `${c.id}-pdf`
                                    ? "Generando..."
                                    : "PDF"}
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Modal editar préstamo (DIRECCION) */}
      {prestamoEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-lg font-black text-[#191818]">
                  Editar Préstamo #{prestamoEditar.id}
                </h3>
                <p className="text-xs text-neutral-500">
                  {prestamoEditar.cuotas_pagadas === 0
                    ? "Sin cuotas pagadas: puedes ajustar también las condiciones financieras."
                    : `Cuotas pagadas: ${prestamoEditar.cuotas_pagadas}/${prestamoEditar.cuotas_totales}`}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setPrestamoEditar(null)}
                className="p-1.5 rounded-lg text-neutral-500 hover:bg-neutral-100 cursor-pointer"
                aria-label="Cerrar modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {prestamoEditar.cuotas_pagadas > 0 && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-800">
                Este préstamo ya tiene cuotas pagadas, por lo que solo se pueden editar{" "}
                <strong>acreedor</strong>, <strong>estado</strong> y <strong>notas</strong>.
              </div>
            )}

            <form onSubmit={guardarEdicionPrestamo} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Acreedor / Institución
                </label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={editAcreedor}
                  onChange={(e) => setEditAcreedor(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Estado
                </label>
                <select
                  value={editEstado}
                  onChange={(e) =>
                    setEditEstado(e.target.value as "ACTIVO" | "PAGADO" | "ANULADO")
                  }
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
                >
                  <option value="ACTIVO">ACTIVO</option>
                  <option value="PAGADO">PAGADO</option>
                  <option value="ANULADO">ANULADO</option>
                </select>
              </div>

              {prestamoEditar.cuotas_pagadas === 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <div>
                    <label className="block text-xs font-bold text-neutral-700 mb-1">
                      Monto Principal (USD)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="1"
                      required
                      value={editMontoPrincipal}
                      onChange={(e) => setEditMontoPrincipal(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-neutral-700 mb-1">
                      Tasa Interés Mensual (%)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      max="100"
                      value={editTasaMensual}
                      onChange={(e) => setEditTasaMensual(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-neutral-700 mb-1">
                      Plazo (Meses)
                    </label>
                    <input
                      type="number"
                      min="1"
                      max="120"
                      required
                      value={editPlazoMeses}
                      onChange={(e) => setEditPlazoMeses(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-neutral-700 mb-1">
                      Fecha de inicio
                    </label>
                    <input
                      type="date"
                      required
                      value={editFechaInicio}
                      onChange={(e) => setEditFechaInicio(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
                    />
                  </div>
                </div>
              )}

              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Notas
                </label>
                <textarea
                  rows={2}
                  value={editNotas}
                  onChange={(e) => setEditNotas(e.target.value)}
                  placeholder="Observaciones del préstamo..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setPrestamoEditar(null)}
                  className="px-4 py-2 rounded-xl border border-neutral-300 text-sm font-semibold text-neutral-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEdicion}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
                >
                  {guardandoEdicion ? "Guardando..." : "Guardar Cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
