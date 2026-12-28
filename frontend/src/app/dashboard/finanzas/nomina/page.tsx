"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Banknote,
  CheckCircle2,
  ExternalLink,
  Eye,
  FileDown,
  FileSpreadsheet,
  Pencil,
  Plus,
  Search,
  UserPlus,
  Users,
  X,
  Zap,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import PanelAdelantosMultimoneda from "@/components/PanelAdelantosMultimoneda";
import { subirArchivoComprobanteEgreso } from "@/components/VisorComprobanteEgreso";
import BotonReciboEgresoPdf from "@/components/BotonReciboEgresoPdf";
import ModalEditarDescripcion, {
  type ObjetivoEdicionDescripcion,
} from "@/componentes/ModalEditarDescripcion";
import ModalFichaEmpleado from "@/components/ModalFichaEmpleado";
import ModalNuevoIngresoPersonal, {
  type DatosInicialesIngreso,
} from "@/components/ModalNuevoIngresoPersonal";
import PanelImportacionAdmin from "@/components/PanelImportacionAdmin";
import { construirUrlWhatsApp } from "@/lib/whatsapp";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { InstrumentoFinanciero, UsuarioOperativo } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
interface EmpleadoNomina {
  id: number;
  usuario_id: number;
  usuario_nombre: string;
  usuario_rol: string;
  cedula: string;
  cargo: string;
  categoria_laboral?: string;
  sucursal: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  horas_jornada_diaria?: number;
  salario_base_usd: number;
  bono_cestaticket_usd: number;
  datos_bancarios: string;
  saldo_prestamos_adelantos_usd?: number;
  deudas_pendientes?: {
    cxc_id: number;
    monto_original_usd: number;
    saldo_pendiente_usd: number;
    fecha: string | null;
    observaciones: string;
  }[];
}

interface ReciboNomina {
  id: number;
  usuario_nombre: string;
  usuario_telefono?: string;
  cargo: string;
  salario_base_usd: number;
  bonos_usd: number;
  adelantos_usd: number;
  deduccion_ivss_usd: number;
  deduccion_faov_usd: number;
  deduccion_rpe_usd: number;
  neto_pagar_usd: number;
  comisiones_informativas_usd: number;
  notas?: string;
}

interface PeriodoNomina {
  id: number;
  codigo: string;
  tipo_periodo: string;
  fecha_inicio: string;
  fecha_fin: string;
  estado: "BORRADOR" | "PAGADA";
  total_neto_usd: number;
  instrumento: string;
  referencia_pago: string;
  fecha_pago: string | null;
  recibos: ReciboNomina[];
}

interface EstadoQuincenaEmpleado {
  empleado_id: number;
  empleado_nombre: string;
  quincena: string;
  etiqueta_quincena: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  horas_jornada_diaria?: number;
  sueldo_base_mensual: number;
  bono_mensual: number;
  salario_diario_usd?: number;
  salario_hora_usd?: number;
  dias_base_quincena?: number;
  dias_laborados_prorrateo?: number;
  es_prorrateado?: boolean;
  motivo_prorrateo?: string;
  monto_prorrateado_usd?: number;
  monto_dias_extras_usd?: number;
  monto_horas_extras_usd?: number;
  monto_descuento_faltas_usd?: number;
  sueldo_quincenal_asignado: number;
  sueldo_neto_quincena_usd?: number;
  total_pagado_quincena: number;
  faltante_sueldo: number;
  adelantos_pendientes: number;
  quincena_pagada_completa: boolean;
}

interface DeudaEmpleadoResumen {
  empleado_id: number;
  empleado_nombre: string;
  cedula: string;
  cargo: string;
  sucursal: string;
  total_adelantos_otorgados_usd: number;
  total_descontado_usd: number;
  saldo_pendiente_usd: number;
  historial: {
    cxc_id: number;
    fecha: string | null;
    tipo: string;
    referencia: string;
    monto_original_usd: number;
    descontado_usd: number;
    saldo_pendiente_usd: number;
    estado: string;
    observaciones: string;
    pago_egreso_id: number | null;
  }[];
}

const MESES_NOMBRE = [
  "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
  "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
];

function generarOpcionesQuincena(fechaIso: string): { codigo: string; etiqueta: string }[] {
  const [anioStr, mesStr] = fechaIso.split("-");
  const anioBase = Number(anioStr) || 2026;
  const mesBase = Number(mesStr) || 12;
  const res: { codigo: string; etiqueta: string }[] = [];
  for (let delta = -2; delta <= 1; delta++) {
    const d = new Date(anioBase, mesBase - 1 + delta, 1);
    const a = d.getFullYear();
    const m = d.getMonth() + 1;
    const mPad = String(m).padStart(2, "0");
    const nom = MESES_NOMBRE[m - 1] || mPad;
    res.push({ codigo: `${a}-${mPad}-Q1`, etiqueta: `1ra Quincena de ${nom} ${a} (${a}-${mPad}-Q1)` });
    res.push({ codigo: `${a}-${mPad}-Q2`, etiqueta: `2da Quincena de ${nom} ${a} (${a}-${mPad}-Q2)` });
  }
  return res;
}

function quincenaDesdeFecha(fechaIso: string): string {
  const [a, m, d] = fechaIso.split("-");
  return `${a}-${m}-${Number(d) <= 15 ? "Q1" : "Q2"}`;
}

export default function PaginaNominaLaboral() {
  const { usuario, tasaHoy } = usarSesion();
  const esDireccionOAdmin =
    usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";
  const hoy = fechaHoyCaracas();
  const [empleados, setEmpleados] = useState<EmpleadoNomina[]>([]);

  // Modal Exportar Reporte Integral de Personal (.xlsx)
  const [modalExcelAbierto, setModalExcelAbierto] = useState(false);
  const [excelDesde, setExcelDesde] = useState(() => {
    const [a, m, d] = hoy.split("-");
    return `${a}-${m}-${Number(d) <= 15 ? "01" : "16"}`;
  });
  const [excelHasta, setExcelHasta] = useState(hoy);
  const [excelEmpleadoId, setExcelEmpleadoId] = useState("");
  const [excelSoloPendientes, setExcelSoloPendientes] = useState(true);
  const [descargandoExcel, setDescargandoExcel] = useState(false);
  const [periodos, setPeriodos] = useState<PeriodoNomina[]>([]);
  const [usuarios, setUsuarios] = useState<UsuarioOperativo[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [editDescObj, setEditDescObj] = useState<ObjetivoEdicionDescripcion | null>(null);

  // Ficha laboral
  const [usuarioId, setUsuarioId] = useState("");
  const [cedula, setCedula] = useState("");
  const [cargo, setCargo] = useState("");
  const [categoriaLaboral, setCategoriaLaboral] = useState("ASESOR");
  const [salarioBase, setSalarioBase] = useState("");
  const [bono, setBono] = useState("40");
  const [datosBanco, setDatosBanco] = useState("");

  // Generar período
  const [tipoPeriodo, setTipoPeriodo] = useState<"QUINCENAL" | "MENSUAL">("QUINCENAL");
  const [fechaInicio, setFechaInicio] = useState(`${hoy.slice(0, 8)}01`);
  const [fechaFin, setFechaFin] = useState(hoy);
  const [instPagoId, setInstPagoId] = useState("");
  const [refPago, setRefPago] = useState("");

  // Pago rápido de Quincena / Adelanto de Sueldo / Préstamo al Personal
  const [tabActiva, setTabActiva] = useState<"NOMINA" | "DEUDAS">("NOMINA");
  const [deudasEmpleados, setDeudasEmpleados] = useState<DeudaEmpleadoResumen[]>([]);
  const [quincenaSel, setQuincenaSel] = useState<string>(() => quincenaDesdeFecha(hoy));
  const opcionesQuincena = generarOpcionesQuincena(hoy);
  const [estadoQuincena, setEstadoQuincena] = useState<EstadoQuincenaEmpleado | null>(null);
  const [cargandoEstadoQ, setCargandoEstadoQ] = useState(false);

  const [modoRapido, setModoRapido] = useState<"QUINCENA" | "ADELANTO" | "PRESTAMO">("QUINCENA");
  const [busquedaEmp, setBusquedaEmp] = useState("");
  const [empRapidoSel, setEmpRapidoSel] = useState<EmpleadoNomina | null>(null);
  const [montoRapido, setMontoRapido] = useState("");
  const [montoBsRapido, setMontoBsRapido] = useState("");
  const [tipoTasaRapido, setTipoTasaRapido] = useState<"USDT" | "BCV_USD" | "BCV_EUR" | "MANUAL">("USDT");
  const [tasaManualRapido, setTasaManualRapido] = useState("");
  const [fotoComprobanteRapido, setFotoComprobanteRapido] = useState<File | null>(null);
  const [ultimoEgresoRecibo, setUltimoEgresoRecibo] = useState<{ tipo: "ADELANTO" | "NOMINA_PERSONAL"; id: number } | null>(null);
  const [descuentoDeuda, setDescuentoDeuda] = useState("0");
  const [diasLabProrrateo, setDiasLabProrrateo] = useState("15");
  const [diasExtras, setDiasExtras] = useState("0");
  const [factorDiaExtra, setFactorDiaExtra] = useState("1.0");
  const [horasExtras, setHorasExtras] = useState("0");
  const [factorHoraExtra, setFactorHoraExtra] = useState("1.5");
  const [diasNoTrabajados, setDiasNoTrabajados] = useState("0");
  const [detalleNovedades, setDetalleNovedades] = useState("");
  const [instRapidoId, setInstRapidoId] = useState("");
  const [refRapida, setRefRapida] = useState("");
  const [notaRapida, setNotaRapida] = useState("");
  const [enviandoRapido, setEnviandoRapido] = useState(false);
  const [ultimoComprobantePdfId, setUltimoComprobantePdfId] = useState<number | null>(null);
  const [fichaUsuarioId, setFichaUsuarioId] = useState<number | null>(null);
  const [modalIngresoAbierto, setModalIngresoAbierto] = useState(false);
  const [datosEdicionIngreso, setDatosEdicionIngreso] = useState<DatosInicialesIngreso | null>(null);

  const cargar = useCallback(async () => {
    setError(null);
    try {
      const [emps, pers, ops, insts, deudas] = await Promise.all([
        solicitarApi<EmpleadoNomina[]>("/api/finanzas/nomina/empleados"),
        solicitarApi<PeriodoNomina[]>("/api/finanzas/nomina/periodos"),
        solicitarApi<UsuarioOperativo[]>("/api/usuarios/operativos"),
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true"),
        solicitarApi<DeudaEmpleadoResumen[]>("/api/finanzas/nomina/deudas-empleados").catch(() => []),
      ]);
      setEmpleados(emps);
      setPeriodos(pers);
      setUsuarios(ops);
      setInstrumentos(insts);
      setDeudasEmpleados(deudas);
      if (insts.length > 0 && !instRapidoId) {
        setInstRapidoId(String(insts[0].id));
      }
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando nómina.");
    }
  }, [instRapidoId]);

  useEffect(() => {
    if (!empRapidoSel) {
      setEstadoQuincena(null);
      return;
    }
    let cancelado = false;
    setCargandoEstadoQ(true);
    solicitarApi<EstadoQuincenaEmpleado>(
      `/api/finanzas/nomina/estado-quincena?empleado_id=${empRapidoSel.id}&quincena=${encodeURIComponent(quincenaSel)}`
    )
      .then((res) => {
        if (cancelado) return;
        setEstadoQuincena(res);
        setDiasLabProrrateo(String(res.dias_laborados_prorrateo ?? 15));
        setDiasExtras("0");
        setFactorDiaExtra("1.0");
        setHorasExtras("0");
        setFactorHoraExtra("1.5");
        setDiasNoTrabajados("0");
        setDetalleNovedades("");
        if (modoRapido === "QUINCENA") {
          setMontoRapido(res.faltante_sueldo > 0 ? res.faltante_sueldo.toFixed(2) : "0.00");
        }
      })
      .catch(() => {
        if (!cancelado) setEstadoQuincena(null);
      })
      .finally(() => {
        if (!cancelado) setCargandoEstadoQ(false);
      });
    return () => {
      cancelado = true;
    };
  }, [empRapidoSel, quincenaSel, modoRapido]);

  // Recálculo en vivo de la quincena al cambiar prorrateo, días/horas extras o faltas
  useEffect(() => {
    if (modoRapido !== "QUINCENA" || !estadoQuincena) return;
    const baseMensual = (estadoQuincena.sueldo_base_mensual || 0) + (estadoQuincena.bono_mensual || 0);
    const horasJ = estadoQuincena.horas_jornada_diaria || 8;
    const salDiario = baseMensual / 30;
    const salHora = salDiario / horasJ;
    const dLab = Math.max(0, Number(diasLabProrrateo) || 0);
    const dExt = Math.max(0, Number(diasExtras) || 0);
    const fDExt = Math.max(0.5, Number(factorDiaExtra) || 1);
    const hExt = Math.max(0, Number(horasExtras) || 0);
    const fHExt = Math.max(0.5, Number(factorHoraExtra) || 1.5);
    const dFal = Math.max(0, Number(diasNoTrabajados) || 0);

    const mProrr = Math.round(salDiario * dLab * 100) / 100;
    const mDExt = Math.round(dExt * salDiario * fDExt * 100) / 100;
    const mHExt = Math.round(hExt * salHora * fHExt * 100) / 100;
    const mFal = Math.round(dFal * salDiario * 100) / 100;
    const brutoAj = Math.max(0, Math.round((mProrr + mDExt + mHExt - mFal) * 100) / 100);
    const faltanteVivo = Math.max(0, Math.round((brutoAj - (estadoQuincena.total_pagado_quincena || 0)) * 100) / 100);
    setMontoRapido(faltanteVivo.toFixed(2));
  }, [
    modoRapido,
    estadoQuincena,
    diasLabProrrateo,
    diasExtras,
    factorDiaExtra,
    horasExtras,
    factorHoraExtra,
    diasNoTrabajados,
  ]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const guardarFicha = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/finanzas/nomina/empleados", {
        method: "POST",
        body: JSON.stringify({
          usuario_id: Number(usuarioId),
          cedula: cedula.trim(),
          cargo: cargo.trim(),
          categoria_laboral: categoriaLaboral,
          salario_base_usd: Number(salarioBase || 0),
          bono_cestaticket_usd: Number(bono || 0),
          datos_bancarios: datosBanco.trim(),
        }),
      });
      setExito("Ficha laboral guardada correctamente.");
      setUsuarioId("");
      setSalarioBase("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar la ficha laboral.");
    }
  };

  const generarPeriodo = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ codigo: string; total_neto_usd: number }>(
        "/api/finanzas/nomina/periodos",
        {
          method: "POST",
          body: JSON.stringify({
            tipo_periodo: tipoPeriodo,
            fecha_inicio: fechaInicio,
            fecha_fin: fechaFin,
          }),
        }
      );
      setExito(`Nómina ${res.codigo} generada en BORRADOR por ${formatearUsd(res.total_neto_usd)}.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo generar el período.");
    }
  };

  const calcularQuincenaEmpleado = (emp: EmpleadoNomina): number =>
    Math.round(((emp.salario_base_usd + emp.bono_cestaticket_usd) / 2) * 100) / 100;

  const seleccionarEmpleadoRapido = (
    emp: EmpleadoNomina,
    modo: "QUINCENA" | "ADELANTO" | "PRESTAMO" = modoRapido
  ) => {
    setEmpRapidoSel(emp);
    setDescuentoDeuda("0");
    if (modo === "QUINCENA") {
      setMontoRapido(calcularQuincenaEmpleado(emp).toFixed(2));
    } else {
      setMontoRapido("");
    }
    setError(null);
  };

  const cambiarModoRapido = (nuevoModo: "QUINCENA" | "ADELANTO" | "PRESTAMO") => {
    setModoRapido(nuevoModo);
    setDescuentoDeuda("0");
    if (empRapidoSel) {
      if (nuevoModo === "QUINCENA") {
        setMontoRapido(calcularQuincenaEmpleado(empRapidoSel).toFixed(2));
      } else {
        setMontoRapido("");
      }
    }
  };

  const registrarPagoRapido = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!empRapidoSel) {
      setError("Busca y selecciona un empleado de la ficha laboral.");
      return;
    }
    if (!instRapidoId) {
      setError("Selecciona el banco o caja de salida.");
      return;
    }
    const instSelRapido = instrumentos.find((i) => String(i.id) === instRapidoId);
    const esBsRapido = instSelRapido?.moneda === "BS";
    const tasaUsdtDia = Number(tasaHoy?.tasa_usdt || 0);
    const tasaBcvUsdDia = Number(tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? 0);
    const tasaBcvEurDia = Number(tasaHoy?.tasa_bcv_eur ?? tasaBcvUsdDia);
    const tasaEfectivaRapido =
      Number(tasaManualRapido) > 0
        ? Number(tasaManualRapido)
        : tipoTasaRapido === "USDT"
        ? tasaUsdtDia
        : tipoTasaRapido === "BCV_EUR"
        ? tasaBcvEurDia
        : tasaBcvUsdDia;

    const montoBsNum = Number(montoBsRapido);
    let montoNum = Number(montoRapido);
    if (esBsRapido && (!Number.isFinite(montoNum) || montoNum <= 0) && Number.isFinite(montoBsNum) && montoBsNum > 0 && tasaEfectivaRapido > 0) {
      montoNum = Math.round((montoBsNum / tasaEfectivaRapido) * 100) / 100;
    }
    if (!Number.isFinite(montoNum) || montoNum <= 0) {
      setError("Indica un monto válido mayor a $0.00.");
      return;
    }
    const descNum = modoRapido === "QUINCENA" ? Math.max(0, Number(descuentoDeuda) || 0) : 0;
    const deudaDisp = empRapidoSel.saldo_prestamos_adelantos_usd ?? 0;
    if (descNum > montoNum + 0.001) {
      setError("El descuento no puede superar el monto de la quincena.");
      return;
    }
    if (descNum > deudaDisp + 0.001) {
      setError(`El descuento excede la deuda pendiente del colaborador (${formatearUsd(deudaDisp)}).`);
      return;
    }

    setEnviandoRapido(true);
    setError(null);
    setExito(null);
    setUltimoComprobantePdfId(null);
    setUltimoEgresoRecibo(null);
    try {
      const res = await solicitarApi<{
        mensaje: string;
        recibo_id: number | null;
        pago_egreso_id?: number | null;
        comprobante_id?: number | null;
        cxc_id: number | null;
        descuento_deuda_usd?: number;
        nuevo_saldo_deuda_usd?: number | null;
        equivalente_usdt?: number | null;
      }>("/api/finanzas/nomina/pago-rapido", {
        method: "POST",
        body: JSON.stringify({
          empleado_id: empRapidoSel.id,
          tipo_pago: modoRapido === "ADELANTO" ? "ADELANTO_SUELDO" : modoRapido,
          quincena: quincenaSel,
          monto_usd: montoNum,
          ...(esBsRapido
            ? {
                monto_bs: Number.isFinite(montoBsNum) && montoBsNum > 0 ? montoBsNum : undefined,
                tipo_tasa: tipoTasaRapido,
                tasa_aplicada: tasaEfectivaRapido > 0 ? tasaEfectivaRapido : undefined,
              }
            : {}),
          descuento_deuda_usd: descNum,
          ...(modoRapido === "QUINCENA"
            ? {
                dias_laborados_prorrateo: Math.max(0, Number(diasLabProrrateo) || 0),
                dias_extras: Math.max(0, Number(diasExtras) || 0),
                factor_dia_extra: Math.max(0.5, Number(factorDiaExtra) || 1.0),
                horas_extras: Math.max(0, Number(horasExtras) || 0),
                factor_hora_extra: Math.max(0.5, Number(factorHoraExtra) || 1.5),
                dias_no_trabajados: Math.max(0, Number(diasNoTrabajados) || 0),
                detalle_novedades: detalleNovedades.trim(),
              }
            : {}),
          instrumento_id: Number(instRapidoId),
          referencia_pago: refRapida.trim(),
          fecha_pago: hoy,
          notas: notaRapida.trim(),
        }),
      });
      let msgFoto = "";
      if (fotoComprobanteRapido) {
        const tipoComp = res.cxc_id ? "ADELANTO" : "PAGO";
        const idComp = res.cxc_id ?? res.pago_egreso_id;
        if (idComp) {
          try {
            await subirArchivoComprobanteEgreso(tipoComp, idComp, fotoComprobanteRapido);
            msgFoto = " Con comprobante adjunto.";
          } catch {
            msgFoto = " (Movimiento guardado; puedes subir el comprobante desde el historial).";
          }
        }
      }
      const extraDesc =
        res.descuento_deuda_usd && res.descuento_deuda_usd > 0
          ? ` Descontado: ${formatearUsd(res.descuento_deuda_usd)} (Deuda restante: ${formatearUsd(
              res.nuevo_saldo_deuda_usd ?? 0
            )}).`
          : "";
      setExito(
        res.cxc_id
          ? `${res.mensaje} Registrado en Deudas y Adelantos y contabilizado.${msgFoto}`
          : `${res.mensaje}${extraDesc} Descontado del banco/caja y contabilizado.${msgFoto}`
      );
      const compId = res.comprobante_id ?? res.pago_egreso_id ?? res.recibo_id;
      if (compId) {
        setUltimoComprobantePdfId(compId);
      }
      if (res.cxc_id) {
        setUltimoEgresoRecibo({ tipo: "ADELANTO", id: res.cxc_id });
      } else if (res.pago_egreso_id) {
        setUltimoEgresoRecibo({ tipo: "NOMINA_PERSONAL", id: res.pago_egreso_id });
      }
      setRefRapida("");
      setNotaRapida("");
      setMontoBsRapido("");
      setTasaManualRapido("");
      setFotoComprobanteRapido(null);
      setDescuentoDeuda("0");
      if (modoRapido !== "QUINCENA") {
        setMontoRapido("");
      }
      setEmpRapidoSel(null);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago rápido."
      );
    } finally {
      setEnviandoRapido(false);
    }
  };

  const empleadosFiltradosRapido = empleados.filter((emp) => {
    const q = busquedaEmp.trim().toLowerCase();
    if (!q) return true;
    return (
      emp.usuario_nombre.toLowerCase().includes(q) ||
      (emp.cedula || "").toLowerCase().includes(q) ||
      (emp.cargo || "").toLowerCase().includes(q)
    );
  });

  const pagarPeriodo = async (periodoId: number) => {
    if (!instPagoId) {
      setError("Selecciona primero la cuenta/banco de pago en la barra de nómina.");
      return;
    }
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ codigo: string }>(
        `/api/finanzas/nomina/periodos/${periodoId}/pagar`,
        {
          method: "POST",
          body: JSON.stringify({
            instrumento_id: Number(instPagoId),
            referencia_pago: refPago.trim(),
          }),
        }
      );
      setExito(`Nómina ${res.codigo} aprobada y pagada con egreso automático en caja/banco.`);
      setRefPago("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo pagar la nómina.");
    }
  };

  const descargarExcelIntegral = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setDescargandoExcel(true);
    try {
      const qs = new URLSearchParams();
      if (excelDesde) qs.set("fecha_desde", excelDesde);
      if (excelHasta) qs.set("fecha_hasta", excelHasta);
      if (excelEmpleadoId) qs.set("empleado_id", excelEmpleadoId);
      qs.set("solo_pendientes", String(excelSoloPendientes));
      await descargarPdfApi(
        `/api/nomina/exportar-detalle-integral-excel?${qs.toString()}`,
        `Reporte_Integral_Personal_${excelDesde}_al_${excelHasta}.xlsx`
      );
      setModalExcelAbierto(false);
      setExito("Reporte Integral de Personal (.xlsx) descargado correctamente.");
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar el Reporte Integral de Personal en Excel."
      );
    } finally {
      setDescargandoExcel(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
            <Users className="w-6 h-6 text-[#E85A28]" />
            Gestión Laboral y Nómina
          </h2>
          <p className="text-sm text-neutral-500">
            Control por quincena con cálculo de faltante, relación de deudas/adelantos y comprobantes imprimibles con firma.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {esDireccionOAdmin && (
            <button
              type="button"
              onClick={() => setModalExcelAbierto(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-black cursor-pointer shadow-xs"
              title="Exportar Excel Integral de Personal (5 pestañas: Resumen, Nómina, Comisiones, ST/Prep y Adelantos)"
            >
              <FileSpreadsheet className="w-4 h-4 text-[#E85A28]" />
              Excel Integral Personal
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              setDatosEdicionIngreso(null);
              setModalIngresoAbierto(true);
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-black cursor-pointer shadow-xs"
          >
            <UserPlus className="w-4 h-4" />
            Nuevo Ingreso (Ficha Completa)
          </button>
          <div className="inline-flex rounded-xl border border-neutral-200 bg-[#F6F6F6] p-1 gap-1">
            <button
              type="button"
              onClick={() => setTabActiva("NOMINA")}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold cursor-pointer transition ${
                tabActiva === "NOMINA" ? "bg-[#E85A28] text-white" : "text-[#191818] hover:bg-white"
              }`}
            >
              Nómina y Pagos
            </button>
            <button
              type="button"
              onClick={() => setTabActiva("DEUDAS")}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold cursor-pointer transition ${
                tabActiva === "DEUDAS" ? "bg-[#E85A28] text-white" : "text-[#191818] hover:bg-white"
              }`}
            >
              Deudas y Adelantos ({deudasEmpleados.filter((d) => d.saldo_pendiente_usd > 0).length})
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" /> <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex flex-wrap items-center justify-between gap-2 p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" /> <span>{exito}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {ultimoComprobantePdfId && (
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    `/api/finanzas/nomina/pagos/${ultimoComprobantePdfId}/comprobante-pdf`,
                    `Comprobante_Nomina_${ultimoComprobantePdfId}.pdf`
                  )
                }
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#D14D1F] text-white font-bold cursor-pointer"
              >
                <FileDown className="w-3.5 h-3.5" />
                Imprimir Comprobante (PDF)
              </button>
            )}
            {ultimoEgresoRecibo && (
              <BotonReciboEgresoPdf
                tipo={ultimoEgresoRecibo.tipo}
                id={ultimoEgresoRecibo.id}
                etiqueta="Recibo de Egreso (PDF)"
              />
            )}
          </div>
        </div>
      )}

      {tabActiva === "DEUDAS" ? (
        <div className="space-y-5">
          {esDireccionOAdmin && (
            <PanelAdelantosMultimoneda
              empleados={empleados.map((e) => ({
                usuario_id: e.usuario_id,
                nombre: e.usuario_nombre,
              }))}
            />
          )}
          <div className="bg-white/90 backdrop-blur-md border border-neutral-200 rounded-2xl p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-black text-[#191818]">
                Relación de Deudas y Adelantos de Empleados
              </h3>
              <p className="text-xs text-neutral-500">
                Saldo consolidado por colaborador e historial detallado para descontar en próximas quincenas.
              </p>
            </div>
            <div className="px-3 py-1.5 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30 text-xs font-black text-[#E85A28] tabular-nums">
              Deuda Total Activa:{" "}
              {formatearUsd(
                deudasEmpleados.reduce((acc, item) => acc + item.saldo_pendiente_usd, 0)
              )}
            </div>
          </div>

          <div className="space-y-3">
            {deudasEmpleados.map((empD) => (
              <div
                key={empD.empleado_id}
                className="rounded-xl border border-neutral-200 bg-[#F6F6F6]/60 p-4 space-y-2.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-black text-[#191818]">
                      {empD.empleado_nombre}{" "}
                      <span className="text-xs font-mono font-normal text-neutral-500">
                        ({empD.cedula || "S/C"} · {empD.cargo || "Personal"} · {empD.sucursal})
                      </span>
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
                    <span className="px-2.5 py-1 rounded-lg bg-white border border-neutral-200 font-semibold text-neutral-700">
                      Otorgado: <strong>{formatearUsd(empD.total_adelantos_otorgados_usd)}</strong>
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 font-semibold text-emerald-800">
                      Descontado: <strong>{formatearUsd(empD.total_descontado_usd)}</strong>
                    </span>
                    <span
                      className={`px-2.5 py-1 rounded-lg font-black ${
                        empD.saldo_pendiente_usd > 0
                          ? "bg-amber-100 text-amber-900 border border-amber-300"
                          : "bg-emerald-100 text-emerald-800"
                      }`}
                    >
                      Saldo Pendiente: {formatearUsd(empD.saldo_pendiente_usd)}
                    </span>
                  </div>
                </div>

                {empD.historial.length === 0 ? (
                  <p className="text-[11px] text-neutral-500">
                    Sin adelantos ni préstamos registrados.
                  </p>
                ) : (
                  <div className="overflow-x-auto bg-white rounded-xl border border-neutral-200/80">
                    <table className="w-full text-xs text-left tabular-nums">
                      <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                        <tr>
                          <th className="px-3 py-1.5">Fecha</th>
                          <th className="px-3 py-1.5">Tipo / Ref.</th>
                          <th className="px-3 py-1.5 text-right">Otorgado</th>
                          <th className="px-3 py-1.5 text-right">Descontado</th>
                          <th className="px-3 py-1.5 text-right">Pendiente</th>
                          <th className="px-3 py-1.5 text-right">Comprobante</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-neutral-100">
                        {empD.historial.map((h) => (
                          <tr key={h.cxc_id}>
                            <td className="px-3 py-1.5 text-neutral-600">{h.fecha || "—"}</td>
                            <td className="px-3 py-1.5">
                              <span className="font-bold text-[#191818]">{h.tipo}</span>
                              <span className="ml-1.5 font-mono text-[11px] text-neutral-500">
                                {h.referencia}
                              </span>
                            </td>
                            <td className="px-3 py-1.5 text-right font-semibold">
                              {formatearUsd(h.monto_original_usd)}
                            </td>
                            <td className="px-3 py-1.5 text-right text-emerald-700 font-semibold">
                              {formatearUsd(h.descontado_usd)}
                            </td>
                            <td className="px-3 py-1.5 text-right font-black text-amber-800">
                              {formatearUsd(h.saldo_pendiente_usd)}
                            </td>
                            <td className="px-3 py-1.5 text-right">
                              {h.pago_egreso_id ? (
                                <button
                                  type="button"
                                  onClick={() =>
                                    void descargarPdfApi(
                                      `/api/finanzas/nomina/pagos/${h.pago_egreso_id}/comprobante-pdf`,
                                      `Comprobante_Adelanto_${h.pago_egreso_id}.pdf`
                                    )
                                  }
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border border-neutral-200 bg-white hover:bg-[#FDF0EB] font-bold text-[#191818] cursor-pointer"
                                >
                                  <FileDown className="w-3 h-3 text-[#E85A28]" /> PDF
                                </button>
                              ) : (
                                <span className="text-[10px] text-neutral-400">—</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
        </div>
      ) : (
        <>

      {/* Pago Rápido Automático: Quincena y Adelanto de Sueldo */}
      <form
        onSubmit={registrarPagoRapido}
        className="bg-white/90 backdrop-blur-md border border-[#E85A28]/35 rounded-2xl p-5 shadow-xs space-y-4 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-black text-[#191818] flex items-center gap-1.5">
              <Zap className="w-4 h-4 text-[#E85A28]" />
              Pago Rápido: Quincena, Adelanto y Préstamo al Personal
            </h3>
            <p className="text-[11px] text-neutral-500">
              Busca por nombre o cédula, otorga préstamos/adelantos y descuéntalos total o parcialmente al pagar la quincena.
            </p>
          </div>
          <div className="inline-flex flex-wrap rounded-xl border border-neutral-200 bg-[#F6F6F6] p-1 gap-1">
            <button
              type="button"
              onClick={() => cambiarModoRapido("QUINCENA")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition ${
                modoRapido === "QUINCENA"
                  ? "bg-[#E85A28] text-white"
                  : "text-[#191818] hover:bg-white"
              }`}
            >
              Pago Quincenal
            </button>
            <button
              type="button"
              onClick={() => cambiarModoRapido("ADELANTO")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition ${
                modoRapido === "ADELANTO"
                  ? "bg-[#E85A28] text-white"
                  : "text-[#191818] hover:bg-white"
              }`}
            >
              Adelanto de Sueldo
            </button>
            <button
              type="button"
              onClick={() => cambiarModoRapido("PRESTAMO")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition ${
                modoRapido === "PRESTAMO"
                  ? "bg-[#E85A28] text-white"
                  : "text-[#191818] hover:bg-white"
              }`}
            >
              Préstamo al Personal
            </button>
          </div>
        </div>

        {/* Buscador por nombre o cédula */}
        <div className="space-y-2">
          <div className="relative">
            <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busquedaEmp}
              onChange={(e) => setBusquedaEmp(e.target.value)}
              placeholder="Buscar empleado por nombre, cédula o cargo..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs text-[#191818]"
            />
          </div>

          {empleados.length === 0 ? (
            <p className="text-[11px] text-neutral-500">
              Aún no hay fichas laborales cargadas. Registra un empleado abajo primero.
            </p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 max-h-44 overflow-y-auto pr-1">
              {empleadosFiltradosRapido.map((emp) => {
                const seleccionado = empRapidoSel?.id === emp.id;
                const qnc = calcularQuincenaEmpleado(emp);
                return (
                  <button
                    key={emp.id}
                    type="button"
                    onClick={() => seleccionarEmpleadoRapido(emp)}
                    className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                      seleccionado
                        ? "bg-[#FDF0EB] border-[#E85A28] ring-1 ring-[#E85A28]"
                        : "bg-white border-neutral-200 hover:border-[#E85A28]/60"
                    }`}
                  >
                    <p className="font-black text-[#191818] truncate">
                      {emp.usuario_nombre}
                    </p>
                    <p className="text-[10px] text-neutral-500 font-mono">
                      {emp.cedula || "Sin cédula"} · {emp.cargo || emp.usuario_rol}
                    </p>
                    <p className="text-[11px] font-bold text-[#E85A28] mt-1 tabular-nums flex items-center justify-between gap-1">
                      <span>Quincena: {formatearUsd(qnc)}</span>
                      {(emp.saldo_prestamos_adelantos_usd ?? 0) > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px]">
                          Debe {formatearUsd(emp.saldo_prestamos_adelantos_usd ?? 0)}
                        </span>
                      )}
                    </p>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Datos del pago del empleado seleccionado */}
        {empRapidoSel && (
          <div className="p-3.5 rounded-xl bg-[#FDF0EB]/70 border border-[#E85A28]/30 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-xs font-black text-[#191818]">
                  {empRapidoSel.usuario_nombre}{" "}
                  <span className="font-mono font-semibold text-neutral-600">
                    ({empRapidoSel.cedula || "Sin cédula"})
                  </span>
                </p>
                <p className="text-[11px] text-neutral-600 tabular-nums">
                  Sueldo mensual: {formatearUsd(empRapidoSel.salario_base_usd)} + Bono:{" "}
                  {formatearUsd(empRapidoSel.bono_cestaticket_usd)}
                  {empRapidoSel.datos_bancarios
                    ? ` · Cuenta: ${empRapidoSel.datos_bancarios}`
                    : ""}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setFichaUsuarioId(empRapidoSel.usuario_id)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-[#E85A28]/40 text-[#E85A28] hover:bg-[#E85A28] hover:text-white text-[11px] font-black cursor-pointer transition-colors"
                >
                  <Eye className="w-3.5 h-3.5" />
                  Ver Ficha Completa
                </button>
                <span className="px-2.5 py-1 rounded-full text-[10px] font-black bg-white border border-[#E85A28]/40 text-[#E85A28]">
                  {modoRapido === "QUINCENA"
                    ? "Gasto Nómina (6.2.02)"
                    : modoRapido === "PRESTAMO"
                    ? "CxC Préstamo Personal (1.1.02)"
                    : "CxC Adelanto Empleado (1.1.02)"}
                </span>
              </div>
            </div>

            {/* Selector de Quincena + Estado Automático de Faltante / Bloqueo */}
            <div className="p-3 rounded-xl bg-white border border-neutral-200 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <label className="text-[11px] font-bold text-[#191818]">Quincena:</label>
                <select
                  value={quincenaSel}
                  onChange={(e) => setQuincenaSel(e.target.value)}
                  className="px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs font-bold text-[#191818]"
                >
                  {opcionesQuincena.map((op) => (
                    <option key={op.codigo} value={op.codigo}>
                      {op.etiqueta}
                    </option>
                  ))}
                </select>
              </div>
              {cargandoEstadoQ ? (
                <span className="text-[11px] text-neutral-500">Calculando quincena...</span>
              ) : estadoQuincena ? (
                <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
                  <span className="text-neutral-600">
                    Asignado: <strong>{formatearUsd(estadoQuincena.sueldo_quincenal_asignado)}</strong> · Pagado:{" "}
                    <strong>{formatearUsd(estadoQuincena.total_pagado_quincena)}</strong>
                  </span>
                  {estadoQuincena.quincena_pagada_completa ? (
                    <span className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800 font-black text-[11px]">
                      Quincena Pagada al 100%
                    </span>
                  ) : (
                    <span className="px-2.5 py-1 rounded-full bg-[#FDF0EB] border border-[#E85A28]/40 text-[#E85A28] font-black text-[11px]">
                      Faltante en sueldo de esta quincena: {formatearUsd(estadoQuincena.faltante_sueldo)}
                    </span>
                  )}
                </div>
              ) : null}
            </div>

            {modoRapido === "QUINCENA" && estadoQuincena?.quincena_pagada_completa && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-300 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900">
                <span className="font-semibold">
                  Esta quincena ya está pagada al 100%. No se pueden registrar más pagos de sueldo aquí; selecciona la siguiente quincena o registra un Adelanto de Sueldo.
                </span>
                <button
                  type="button"
                  onClick={() => cambiarModoRapido("ADELANTO")}
                  className="px-3 py-1 rounded-lg bg-[#E85A28] text-white font-bold cursor-pointer"
                >
                  Cambiar a Adelanto de Sueldo
                </button>
              </div>
            )}

            {/* Calculadora en Vivo de Quincena: Prorrateo, Días/Horas Extras y Faltas */}
            {modoRapido === "QUINCENA" && estadoQuincena && !estadoQuincena.quincena_pagada_completa && (() => {
              const baseMensual = (estadoQuincena.sueldo_base_mensual || 0) + (estadoQuincena.bono_mensual || 0);
              const horasJ = estadoQuincena.horas_jornada_diaria || 8;
              const salDiario = baseMensual / 30;
              const salHora = salDiario / horasJ;
              const dLab = Math.max(0, Number(diasLabProrrateo) || 0);
              const dExt = Math.max(0, Number(diasExtras) || 0);
              const fDExt = Math.max(0.5, Number(factorDiaExtra) || 1);
              const hExt = Math.max(0, Number(horasExtras) || 0);
              const fHExt = Math.max(0.5, Number(factorHoraExtra) || 1.5);
              const dFal = Math.max(0, Number(diasNoTrabajados) || 0);
              const descAdel = Math.max(0, Number(descuentoDeuda) || 0);

              const mProrr = Math.round(salDiario * dLab * 100) / 100;
              const mDExt = Math.round(dExt * salDiario * fDExt * 100) / 100;
              const mHExt = Math.round(hExt * salHora * fHExt * 100) / 100;
              const mFal = Math.round(dFal * salDiario * 100) / 100;
              const brutoAj = Math.max(0, Math.round((mProrr + mDExt + mHExt - mFal) * 100) / 100);
              const netoQ = Math.max(0, Math.round((brutoAj - descAdel) * 100) / 100);
              const faltanteVivo = Math.max(0, Math.round((brutoAj - (estadoQuincena.total_pagado_quincena || 0)) * 100) / 100);

              return (
                <div className="p-3.5 rounded-xl bg-neutral-50 border border-neutral-200 space-y-3 tabular-nums">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 pb-2">
                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      <span className="font-black text-[#191818] uppercase">
                        Calculadora de Quincena en Vivo
                      </span>
                      {estadoQuincena.es_prorrateado && (
                        <span className="px-2 py-0.5 rounded-full bg-orange-100 text-[#E85A28] font-bold text-[10px]">
                          Prorrateado por ingreso/salida{estadoQuincena.motivo_prorrateo ? ` (${estadoQuincena.motivo_prorrateo})` : ""}
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-neutral-600 flex flex-wrap gap-3">
                      <span>Mensual: <strong className="text-[#191818]">{formatearUsd(baseMensual)}</strong></span>
                      <span>Diario: <strong className="text-[#191818]">{formatearUsd(salDiario)}</strong></span>
                      <span>Hora ({horasJ}h): <strong className="text-[#191818]">{formatearUsd(salHora)}</strong></span>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
                    <div>
                      <label className="block text-[10px] font-bold text-neutral-600 mb-0.5">
                        Días Laborados (base 15)
                      </label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="30"
                        value={diasLabProrrateo}
                        onChange={(e) => setDiasLabProrrateo(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white font-bold"
                      />
                      <span className="text-[10px] text-neutral-500">Base: {formatearUsd(mProrr)}</span>
                    </div>

                    <div>
                      <label className="block text-[10px] font-bold text-neutral-600 mb-0.5">
                        (+) Días Extras / Multiplicador
                      </label>
                      <div className="flex gap-1.5">
                        <input
                          type="number"
                          step="0.5"
                          min="0"
                          max="30"
                          value={diasExtras}
                          onChange={(e) => setDiasExtras(e.target.value)}
                          className="w-1/2 px-2 py-1.5 rounded-lg border border-neutral-300 bg-white font-bold"
                        />
                        <select
                          value={factorDiaExtra}
                          onChange={(e) => setFactorDiaExtra(e.target.value)}
                          className="w-1/2 px-1.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-[11px] font-bold"
                        >
                          <option value="1.0">1.0x</option>
                          <option value="1.5">1.5x</option>
                          <option value="2.0">2.0x</option>
                        </select>
                      </div>
                      <span className="text-[10px] text-emerald-700 font-semibold">+{formatearUsd(mDExt)}</span>
                    </div>

                    <div>
                      <label className="block text-[10px] font-bold text-neutral-600 mb-0.5">
                        (+) Horas Extras / Multiplicador
                      </label>
                      <div className="flex gap-1.5">
                        <input
                          type="number"
                          step="0.5"
                          min="0"
                          max="200"
                          value={horasExtras}
                          onChange={(e) => setHorasExtras(e.target.value)}
                          className="w-1/2 px-2 py-1.5 rounded-lg border border-neutral-300 bg-white font-bold"
                        />
                        <select
                          value={factorHoraExtra}
                          onChange={(e) => setFactorHoraExtra(e.target.value)}
                          className="w-1/2 px-1.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-[11px] font-bold"
                        >
                          <option value="1.5">1.5x</option>
                          <option value="2.0">2.0x</option>
                        </select>
                      </div>
                      <span className="text-[10px] text-emerald-700 font-semibold">+{formatearUsd(mHExt)}</span>
                    </div>

                    <div>
                      <label className="block text-[10px] font-bold text-red-700 mb-0.5">
                        (-) Días No Trabajados (Faltas)
                      </label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="30"
                        value={diasNoTrabajados}
                        onChange={(e) => setDiasNoTrabajados(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-red-300 bg-white font-bold text-red-700"
                      />
                      <span className="text-[10px] text-red-700 font-bold">-{formatearUsd(mFal)}</span>
                    </div>
                  </div>

                  <div>
                    <label className="block text-[10px] font-bold text-neutral-600 mb-0.5">
                      Detalle de Novedades (opcional · se imprime en el PDF)
                    </label>
                    <input
                      type="text"
                      value={detalleNovedades}
                      onChange={(e) => setDetalleNovedades(e.target.value)}
                      placeholder="Ej. Faltó 04/12, hizo 4 horas extras el 06/12"
                      className="w-full px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs"
                    />
                  </div>

                  <div className="p-2.5 rounded-xl bg-white border border-neutral-200 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex flex-wrap items-center gap-1.5 text-neutral-700">
                      <span>Base <strong>{formatearUsd(mProrr)}</strong></span>
                      <span>+ Días Ext <strong>{formatearUsd(mDExt)}</strong></span>
                      <span>+ Hrs Ext <strong>{formatearUsd(mHExt)}</strong></span>
                      <span className="text-red-700">- Faltas <strong>{formatearUsd(mFal)}</strong></span>
                      {descAdel > 0 && <span className="text-amber-700">- Adelantos <strong>{formatearUsd(descAdel)}</strong></span>}
                    </div>
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="text-neutral-600">
                        Neto Quincena: <strong className="text-[#191818]">{formatearUsd(netoQ)}</strong>
                      </span>
                      <span className="px-2.5 py-1 rounded-lg bg-[#FDF0EB] text-[#E85A28] font-black">
                        Faltante a Pagar: {formatearUsd(faltanteVivo)}
                      </span>
                    </div>
                  </div>
                </div>
              );
            })()}

            {/* Bloque de descuento de préstamo/adelanto al pagar quincena */}
            {modoRapido === "QUINCENA" && (empRapidoSel.saldo_prestamos_adelantos_usd ?? 0) > 0 && (() => {
              const deudaActual = empRapidoSel.saldo_prestamos_adelantos_usd ?? 0;
              const brutoNum = Math.max(0, Number(montoRapido) || 0);
              const descNum = Math.max(0, Number(descuentoDeuda) || 0);
              const maxDesc = Math.min(deudaActual, brutoNum);
              const netoCalc = Math.max(0, Math.round((brutoNum - descNum) * 100) / 100);
              const deudaRest = Math.max(0, Math.round((deudaActual - descNum) * 100) / 100);
              return (
                <div className="p-3 rounded-xl bg-amber-50/90 border border-amber-300 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-[11px] font-black text-amber-900 tabular-nums">
                      Deuda pendiente (Préstamos / Adelantos): {formatearUsd(deudaActual)}
                    </p>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setDescuentoDeuda(maxDesc.toFixed(2))}
                        className="px-2 py-0.5 rounded-lg bg-amber-700 hover:bg-amber-800 text-white text-[10px] font-bold cursor-pointer tabular-nums"
                      >
                        Descontar todo ({formatearUsd(maxDesc)})
                      </button>
                      <button
                        type="button"
                        onClick={() => setDescuentoDeuda("0")}
                        className="px-2 py-0.5 rounded-lg border border-amber-400 bg-white text-amber-900 text-[10px] font-bold cursor-pointer"
                      >
                        Sin descuento ($0)
                      </button>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="w-44">
                      <label className="block text-[10px] font-bold text-amber-900 mb-0.5">
                        Descontar en esta quincena (USD)
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        max={maxDesc}
                        value={descuentoDeuda}
                        onChange={(e) => setDescuentoDeuda(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-amber-400 bg-white text-xs font-mono font-bold tabular-nums"
                      />
                    </div>
                    <div className="text-[11px] text-amber-950 tabular-nums space-y-0.5">
                      <p>
                        Neto a transferir:{" "}
                        <strong className="text-[#E85A28] text-xs">
                          {formatearUsd(netoCalc)}
                        </strong>
                      </p>
                      <p>
                        Deuda restante tras quincena:{" "}
                        <strong>{formatearUsd(deudaRest)}</strong>
                      </p>
                    </div>
                  </div>
                </div>
              );
            })()}

            {(() => {
              const instSelRap = instrumentos.find((i) => String(i.id) === instRapidoId);
              const esBsRap = instSelRap?.moneda === "BS";
              const tUsdt = Number(tasaHoy?.tasa_usdt || 0);
              const tBcvUsd = Number(tasaHoy?.tasa_bcv_usd ?? tasaHoy?.tasa_bcv ?? 0);
              const tBcvEur = Number(tasaHoy?.tasa_bcv_eur ?? tBcvUsd);
              const tEf =
                Number(tasaManualRapido) > 0
                  ? Number(tasaManualRapido)
                  : tipoTasaRapido === "USDT"
                  ? tUsdt
                  : tipoTasaRapido === "BCV_EUR"
                  ? tBcvEur
                  : tBcvUsd;
              const descN = modoRapido === "QUINCENA" ? Math.max(0, Number(descuentoDeuda) || 0) : 0;
              const netoUsdPreview = Math.max(0, (Number(montoRapido) || 0) - descN);
              const bsCalc =
                Number(montoBsRapido) > 0
                  ? Number(montoBsRapido)
                  : tEf > 0
                  ? Math.round(netoUsdPreview * tEf * 100) / 100
                  : 0;
              const realUsdtCalc = tUsdt > 0 && bsCalc > 0 ? bsCalc / tUsdt : netoUsdPreview;

              return (
                <div className="space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
                    <div>
                      <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                        Banco / Caja de salida *
                      </label>
                      <select
                        required
                        value={instRapidoId}
                        onChange={(e) => {
                          setInstRapidoId(e.target.value);
                          const f = instrumentos.find((i) => String(i.id) === e.target.value);
                          if (f?.moneda === "BS") {
                            setTipoTasaRapido(modoRapido === "QUINCENA" ? "BCV_USD" : "USDT");
                            setTasaManualRapido("");
                          } else {
                            setMontoBsRapido("");
                          }
                        }}
                        className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white text-xs font-semibold"
                      >
                        <option value="">Seleccionar...</option>
                        {instrumentos.map((i) => (
                          <option key={i.id} value={String(i.id)}>
                            {i.nombre} ({i.moneda})
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                        Monto a pagar (USD) *
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        required={!esBsRap || !montoBsRapido}
                        value={montoRapido}
                        onChange={(e) => {
                          setMontoRapido(e.target.value);
                          if (esBsRap && tEf > 0 && Number(e.target.value) > 0) {
                            const neto = Math.max(0, Number(e.target.value) - descN);
                            setMontoBsRapido((neto * tEf).toFixed(2));
                          }
                        }}
                        placeholder={
                          modoRapido === "QUINCENA"
                            ? calcularQuincenaEmpleado(empRapidoSel).toFixed(2)
                            : "Ej. 50.00"
                        }
                        className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white text-xs font-mono font-bold tabular-nums"
                      />
                    </div>

                    <div>
                      <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                        Referencia / Comprobante
                      </label>
                      <input
                        type="text"
                        value={refRapida}
                        onChange={(e) => setRefRapida(e.target.value)}
                        placeholder="Ej. 00459182 / Efectivo"
                        className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white text-xs font-mono"
                      />
                    </div>

                    <div>
                      <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                        Observación (opcional)
                      </label>
                      <input
                        type="text"
                        value={notaRapida}
                        onChange={(e) => setNotaRapida(e.target.value)}
                        placeholder="Ej. 1ra quincena dic..."
                        className="w-full px-2.5 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                      />
                    </div>

                    <div className="flex items-end">
                      <button
                        type="submit"
                        disabled={
                          enviandoRapido ||
                          (modoRapido === "QUINCENA" && Boolean(estadoQuincena?.quincena_pagada_completa))
                        }
                        className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
                      >
                        <Banknote className="w-4 h-4" />
                        {enviandoRapido
                          ? "Registrando..."
                          : modoRapido === "QUINCENA"
                          ? "Pagar Quincena"
                          : modoRapido === "PRESTAMO"
                          ? "Otorgar Préstamo"
                          : "Registrar Adelanto"}
                      </button>
                    </div>
                  </div>

                  {esBsRap && (
                    <div className="p-3 rounded-xl bg-orange-50/80 border border-orange-200 space-y-2.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] font-black text-slate-700 mr-1">
                          Tasa del Día ({modoRapido === "QUINCENA" ? "Nómina Bs" : "Adelanto Bs — USDT por defecto"}):
                        </span>
                        {(
                          [
                            { id: "USDT", label: `USDT (${tUsdt || "—"})` },
                            { id: "BCV_USD", label: `Dólar BCV (${tBcvUsd || "—"})` },
                            { id: "BCV_EUR", label: `Euro BCV (${tBcvEur || "—"})` },
                          ] as const
                        ).map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            onClick={() => {
                              setTipoTasaRapido(opt.id);
                              setTasaManualRapido("");
                              const nuevaTasa =
                                opt.id === "USDT" ? tUsdt : opt.id === "BCV_EUR" ? tBcvEur : tBcvUsd;
                              if (nuevaTasa > 0 && Number(montoBsRapido) > 0) {
                                setMontoRapido((Number(montoBsRapido) / nuevaTasa).toFixed(2));
                              } else if (nuevaTasa > 0 && netoUsdPreview > 0) {
                                setMontoBsRapido((netoUsdPreview * nuevaTasa).toFixed(2));
                              }
                            }}
                            className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer transition ${
                              tipoTasaRapido === opt.id && !tasaManualRapido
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
                          value={tasaManualRapido}
                          onChange={(e) => {
                            setTasaManualRapido(e.target.value);
                            if (e.target.value) setTipoTasaRapido("MANUAL");
                          }}
                          placeholder="Tasa manual..."
                          className="w-28 px-2 py-1 rounded-lg border border-orange-300 bg-white text-[11px] tabular-nums"
                        />
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2">
                          <label className="text-[11px] font-bold text-slate-700">Monto en Bs:</label>
                          <input
                            type="number"
                            step="0.01"
                            min="0.01"
                            value={montoBsRapido}
                            onChange={(e) => {
                              setMontoBsRapido(e.target.value);
                              if (tEf > 0 && Number(e.target.value) > 0) {
                                setMontoRapido((Number(e.target.value) / tEf).toFixed(2));
                              }
                            }}
                            placeholder="Ej. 22000.00"
                            className="w-40 px-2.5 py-1.5 rounded-lg border border-orange-300 bg-white text-xs font-mono font-bold tabular-nums"
                          />
                        </div>
                        <div className="flex flex-wrap items-center gap-3 text-xs tabular-nums">
                          <span className="font-bold text-slate-700">
                            {modoRapido === "QUINCENA" ? "Neto a transferir:" : "Congelado a descontar:"}{" "}
                            <strong className="text-[#191818]">
                              {formatearUsd(netoUsdPreview)} ({bsCalc.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Bs)
                            </strong>
                          </span>
                          <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-900 font-black">
                            Costo Real USDT: {formatearUsd(realUsdtCalc)} USDT
                          </span>
                        </div>
                      </div>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 font-bold text-slate-700 cursor-pointer">
                      <span>
                        📎{" "}
                        {fotoComprobanteRapido
                          ? `Comprobante: ${fotoComprobanteRapido.name}`
                          : "Adjuntar foto/PDF del comprobante de pago (opcional)"}
                      </span>
                      <input
                        type="file"
                        accept="image/jpeg,image/png,image/webp,application/pdf"
                        className="hidden"
                        onChange={(e) => setFotoComprobanteRapido(e.target.files?.[0] || null)}
                      />
                    </label>
                    {fotoComprobanteRapido && (
                      <button
                        type="button"
                        onClick={() => setFotoComprobanteRapido(null)}
                        className="text-red-600 font-bold hover:underline cursor-pointer"
                      >
                        Quitar
                      </button>
                    )}
                  </div>
                </div>
              );
            })()}
          </div>
        )}
      </form>

      {/* Ficha Laboral */}
      <form onSubmit={guardarFicha} className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3 text-xs">
        <h3 className="text-sm font-black text-[#191818] flex items-center gap-1.5">
          <Plus className="w-4 h-4 text-[#E85A28]" /> Registrar / Actualizar Ficha Laboral
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-7 gap-2.5">
          <select required value={usuarioId} onChange={(e) => setUsuarioId(e.target.value)} className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white font-semibold">
            <option value="">Colaborador...</option>
            {usuarios.map((u) => <option key={u.id} value={String(u.id)}>{u.nombre} ({u.rol})</option>)}
          </select>
          <select value={categoriaLaboral} onChange={(e) => setCategoriaLaboral(e.target.value)} className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white font-bold">
            <option value="ASESOR">ASESOR</option>
            <option value="LIDER_ENCARGADO">LÍDER / ENCARGADO</option>
            <option value="ADMINISTRADORA">ADMINISTRADORA</option>
            <option value="ACCIONISTA">ACCIONISTA</option>
            <option value="CHOFER_MENSAJERO">CHOFER / MENSAJERO</option>
          </select>
          <input type="text" value={cedula} onChange={(e) => setCedula(e.target.value)} placeholder="Cédula (V-...)" className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white" />
          <input type="text" value={cargo} onChange={(e) => setCargo(e.target.value)} placeholder="Cargo" className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white" />
          <input type="number" step="0.01" required value={salarioBase} onChange={(e) => setSalarioBase(e.target.value)} placeholder="Salario Mensual USD" className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white tabular-nums" />
          <input type="number" step="0.01" value={bono} onChange={(e) => setBono(e.target.value)} placeholder="Bono/Cestaticket USD" className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white tabular-nums" />
          <div className="flex gap-1.5">
            <input type="text" value={datosBanco} onChange={(e) => setDatosBanco(e.target.value)} placeholder="Datos pago" className="flex-1 px-2.5 py-2 rounded-xl border border-neutral-200 bg-white" />
            <button type="submit" className="px-3 py-2 rounded-xl bg-[#191818] text-white font-bold cursor-pointer">Guardar</button>
          </div>
        </div>
        {empleados.length > 0 && (
          <div className="flex flex-wrap gap-2 pt-1">
            {empleados.map((e) => (
              <span key={e.id} className="px-2.5 py-1 rounded-xl bg-neutral-100 text-[11px] font-semibold tabular-nums">
                <strong>{e.usuario_nombre}</strong> · <span className="text-[#E85A28] font-bold">{e.categoria_laboral || "ASESOR"}</span> · {e.cargo} · Base {formatearUsd(e.salario_base_usd)} + Bono {formatearUsd(e.bono_cestaticket_usd)}
              </span>
            ))}
          </div>
        )}
      </form>

      <PanelImportacionAdmin flujoInicial="nomina_adelantos" alCompletar={() => void cargar()} />

      {/* Generar y Pagar Nómina */}
      <form onSubmit={generarPeriodo} className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3 text-xs">
        <h3 className="text-sm font-black text-[#191818]">Generar Lote de Nómina y Cuenta de Pago</h3>
        <div className="grid grid-cols-1 md:grid-cols-6 gap-2.5">
          <select value={tipoPeriodo} onChange={(e) => setTipoPeriodo(e.target.value as "QUINCENAL" | "MENSUAL")} className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white font-bold">
            <option value="QUINCENAL">Quincenal</option>
            <option value="MENSUAL">Mensual</option>
          </select>
          <input type="date" required value={fechaInicio} onChange={(e) => setFechaInicio(e.target.value)} className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white" />
          <input type="date" required value={fechaFin} onChange={(e) => setFechaFin(e.target.value)} className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white" />
          <select value={instPagoId} onChange={(e) => setInstPagoId(e.target.value)} className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white">
            <option value="">Banco para aprobar pago...</option>
            {instrumentos.map((i) => <option key={i.id} value={String(i.id)}>{i.nombre} ({i.moneda})</option>)}
          </select>
          <input type="text" value={refPago} onChange={(e) => setRefPago(e.target.value)} placeholder="Referencia pago" className="px-2.5 py-2 rounded-xl border border-neutral-200 bg-white" />
          <button type="submit" className="px-4 py-2 rounded-xl bg-[#E85A28] text-white font-bold cursor-pointer">
            Generar Lote
          </button>
        </div>
      </form>

      {/* Períodos de Nómina */}
      <div className="space-y-4">
        {periodos.map((p) => (
          <div key={p.id} className="bg-white/80 backdrop-blur-md border border-white/70 rounded-2xl p-5 shadow-xs space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono font-black text-[#191818]">{p.codigo}</span>
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${p.estado === "PAGADA" ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>
                    {p.estado}
                  </span>
                </div>
                <p className="text-xs text-neutral-500">
                  {p.tipo_periodo}: {p.fecha_inicio} al {p.fecha_fin} · Total Neto:{" "}
                  <strong className="text-[#191818] tabular-nums">{formatearUsd(p.total_neto_usd)}</strong>
                  {p.instrumento ? ` · Pagado vía ${p.instrumento}` : ""}
                </p>
              </div>
              {p.estado === "BORRADOR" && (
                <button
                  type="button"
                  onClick={() => void pagarPeriodo(p.id)}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                >
                  <Banknote className="w-3.5 h-3.5" />
                  Aprobar y Pagar Nómina
                </button>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-neutral-50 border-b border-neutral-200 uppercase text-[10px] text-neutral-500">
                  <tr>
                    <th className="px-3 py-2">Colaborador</th>
                    <th className="px-3 py-2 text-right">Base + Bonos</th>
                    <th className="px-3 py-2 text-right">Deducciones</th>
                    <th className="px-3 py-2 text-right">Comis. (Info)</th>
                    <th className="px-3 py-2 text-right">Neto Pagar</th>
                    <th className="px-3 py-2 text-right">Recibo</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {p.recibos.map((r) => (
                    <tr key={r.id}>
                      <td className="px-3 py-2 font-semibold">{r.usuario_nombre} <span className="text-neutral-400">({r.cargo})</span></td>
                      <td className="px-3 py-2 text-right">{formatearUsd(r.salario_base_usd + r.bonos_usd)}</td>
                      <td className="px-3 py-2 text-right text-red-700">
                        -{formatearUsd(r.adelantos_usd + r.deduccion_ivss_usd + r.deduccion_faov_usd + r.deduccion_rpe_usd)}
                      </td>
                      <td className="px-3 py-2 text-right text-neutral-500">{formatearUsd(r.comisiones_informativas_usd)}</td>
                      <td className="px-3 py-2 text-right font-black text-emerald-700">{formatearUsd(r.neto_pagar_usd)}</td>
                      <td className="px-3 py-2 text-right space-x-1.5 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() =>
                            setEditDescObj({
                              tipo_entidad: "NOMINA",
                              entidad_id: r.id,
                              titulo: `Recibo Nómina ${p.codigo} · ${r.usuario_nombre}`,
                              descripcionActual: r.notas || "",
                              mostrarReferencia: false,
                            })
                          }
                          title="Editar descripción / nota del recibo"
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-900 font-bold cursor-pointer"
                        >
                          <Pencil className="w-3 h-3" /> Editar desc.
                        </button>
                        <button
                          type="button"
                          onClick={() => void descargarPdfApi(`/api/finanzas/nomina/pagos/${r.id}/comprobante-pdf`, `Comprobante_${p.codigo}_${r.id}.pdf`)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-neutral-200 bg-white hover:bg-[#FDF0EB] font-bold cursor-pointer"
                        >
                          <FileDown className="w-3 h-3 text-[#E85A28]" /> Imprimir Comprobante (PDF)
                        </button>
                        <a
                          href={construirUrlWhatsApp(
                            `🧾 *RECIBO DE NÓMINA · TEKIO ELECTRONICS (${p.codigo})*\n👤 Colaborador: *${r.usuario_nombre}*\n📅 Período: ${p.fecha_inicio} al ${p.fecha_fin}\n💵 Neto pagado: *${formatearUsd(r.neto_pagar_usd)} USD*`,
                            r.usuario_telefono
                          )}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-bold"
                        >
                          <ExternalLink className="w-3 h-3" /> WA
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
        </>
      )}

      {/* Modal Ficha Integral del Empleado */}
      <ModalFichaEmpleado
        usuarioId={fichaUsuarioId}
        alCerrar={() => setFichaUsuarioId(null)}
        alEditar={(datos) => {
          setFichaUsuarioId(null);
          setDatosEdicionIngreso(datos);
          setModalIngresoAbierto(true);
        }}
      />

      {/* Modal Unificado de Nuevo Ingreso / Edición Completa */}
      <ModalNuevoIngresoPersonal
        abierto={modalIngresoAbierto}
        inicial={datosEdicionIngreso}
        alCerrar={() => {
          setModalIngresoAbierto(false);
          setDatosEdicionIngreso(null);
        }}
        alGuardar={(uid) => {
          setExito("Ficha integral de personal guardada correctamente.");
          void cargar();
          setFichaUsuarioId(uid);
        }}
      />
      <ModalEditarDescripcion
        objetivo={editDescObj}
        alCerrar={() => setEditDescObj(null)}
        alGuardar={async (msg) => {
          setExito(msg);
          await cargar();
        }}
      />

      {/* Modal Exportar Reporte Integral de Personal (.xlsx) */}
      {modalExcelAbierto && esDireccionOAdmin && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-black text-[#191818] flex items-center gap-2">
                  <FileSpreadsheet className="w-5 h-5 text-[#E85A28]" />
                  Exportar Reporte Integral de Personal (.xlsx)
                </h3>
                <p className="text-xs text-neutral-500 mt-0.5">
                  Incluye 5 pestañas: Resumen a Pagar, Detalle Nómina, Comisiones Ventas, Servicio Técnico/Prep y Adelantos/Por Cobrar.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalExcelAbierto(false)}
                className="p-1.5 rounded-lg text-neutral-500 hover:bg-neutral-100 cursor-pointer"
                aria-label="Cerrar modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={descargarExcelIntegral} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Fecha desde
                  </label>
                  <input
                    type="date"
                    required
                    value={excelDesde}
                    onChange={(e) => setExcelDesde(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-neutral-700 mb-1">
                    Fecha hasta
                  </label>
                  <input
                    type="date"
                    required
                    value={excelHasta}
                    onChange={(e) => setExcelHasta(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-neutral-700 mb-1">
                  Personal (opcional)
                </label>
                <select
                  value={excelEmpleadoId}
                  onChange={(e) => setExcelEmpleadoId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                >
                  <option value="">Todo el personal</option>
                  {empleados.map((emp) => (
                    <option key={emp.id} value={emp.id}>
                      {emp.usuario_nombre} · {emp.cargo || emp.usuario_rol}
                    </option>
                  ))}
                </select>
              </div>

              <label className="flex items-center gap-2 text-xs font-semibold text-neutral-700 bg-neutral-50 border border-neutral-200 rounded-xl px-3 py-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={excelSoloPendientes}
                  onChange={(e) => setExcelSoloPendientes(e.target.checked)}
                  className="rounded border-neutral-300"
                />
                <span>
                  Solo montos pendientes por pagar (desmarca para incluir también lo ya pagado en el período)
                </span>
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalExcelAbierto(false)}
                  className="px-4 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={descargandoExcel}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-black disabled:opacity-50 cursor-pointer"
                >
                  <FileDown className="w-4 h-4" />
                  {descargandoExcel ? "Generando Excel..." : "Descargar Excel (.xlsx)"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
