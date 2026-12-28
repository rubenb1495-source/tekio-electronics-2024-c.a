"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowLeftRight,
  CheckCircle2,
  CheckSquare,
  Copy,
  FileSpreadsheet,
  PackageCheck,
  Pencil,
  Plus,
  X,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import ModalEditarDescripcion, {
  type ObjetivoEdicionDescripcion,
} from "@/componentes/ModalEditarDescripcion";
import {
  ModalAbonarCxpMercancia,
  ModalCobrarCxcMercancia,
  ModalCruzarCxcCxp,
  type CxpObjetivo,
} from "@/components/ModalesCompensacionCxcCxp";
import PanelEstadoCuentaTerceros from "@/components/PanelEstadoCuentaTerceros";
import BotonReciboEgresoPdf from "@/components/BotonReciboEgresoPdf";
import VisorComprobanteEgreso from "@/components/VisorComprobanteEgreso";
import { usarSesion } from "@/contexto/SesionContexto";
import { usePermisos } from "@/lib/permisos";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppPago,
} from "@/lib/whatsapp";
import {
  ErrorApi,
  descargarPdfApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal, TasaHoy } from "@/tipos/dominio";
import type {
  CuentaPorCobrarResumen,
  InstrumentoFinanciero,
  PagoBandeja,
} from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
interface CxpPendienteResumen {
  id: number;
  numero_compra: string;
  fecha: string;
  proveedor: string;
  factura_orden: string;
  saldo_pendiente_usd: number;
}

type TabPagosCxc =
  | "cxc_clientes"
  | "cxp_proveedores"
  | "estado_cuenta"
  | "pagos_digitales"
  | "cashea";

export default function PaginaFinanzasPagos() {
  const { usuario } = usarSesion();
  const { esAdmin, esDireccion } = usePermisos();
  const [tabActiva, setTabActiva] = useState<TabPagosCxc>("cxc_clientes");
  const [pagos, setPagos] = useState<PagoBandeja[]>([]);
  const [editDescObj, setEditDescObj] = useState<ObjetivoEdicionDescripcion | null>(null);
  const [cuentas, setCuentas] = useState<CuentaPorCobrarResumen[]>([]);
  const [cuentasCashea, setCuentasCashea] = useState<CuentaPorCobrarResumen[]>([]);
  const [cxpPendientes, setCxpPendientes] = useState<CxpPendienteResumen[]>([]);
  const [cxpMercancia, setCxpMercancia] = useState<CxpObjetivo | null>(null);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [tasaHoy, setTasaHoy] = useState<TasaHoy | null>(null);
  const [filtroInst, setFiltroInst] = useState("");
  const [busqueda, setBusqueda] = useState("");
  const [copiadoPagoId, setCopiadoPagoId] = useState<number | null>(null);
  const [ultimoAbonoWa, setUltimoAbonoWa] = useState<string | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [guardandoModal, setGuardandoModal] = useState(false);

  const [cxcAbono, setCxcAbono] = useState<CuentaPorCobrarResumen | null>(null);
  const [cxcMercancia, setCxcMercancia] = useState<CuentaPorCobrarResumen | null>(null);
  const [cxcCruzar, setCxcCruzar] = useState<CuentaPorCobrarResumen | null>(null);
  const [instAbono, setInstAbono] = useState("");
  const [montoAbono, setMontoAbono] = useState("");
  const [refAbono, setRefAbono] = useState("");

  // Modal + Nueva CxC
  const [modalNuevaCxc, setModalNuevaCxc] = useState(false);
  const [cxcClienteNombre, setCxcClienteNombre] = useState("");
  const [cxcSucursalId, setCxcSucursalId] = useState("");
  const [cxcMontoOriginal, setCxcMontoOriginal] = useState("");
  const [cxcNroNota, setCxcNroNota] = useState("");
  const [cxcFechaOriginal, setCxcFechaOriginal] = useState(fechaHoyCaracas());
  const [cxcFechaVenc, setCxcFechaVenc] = useState("");
  const [cxcObs, setCxcObs] = useState("");

  // Modal Editar CxC (DIRECCION)
  const [cxcEditar, setCxcEditar] = useState<CuentaPorCobrarResumen | null>(null);
  const [editMontoOriginal, setEditMontoOriginal] = useState("");
  const [editSaldoPendiente, setEditSaldoPendiente] = useState("");
  const [editNroNota, setEditNroNota] = useState("");
  const [editObs, setEditObs] = useState("");
  const [editEstado, setEditEstado] = useState<"PENDIENTE" | "PAGADA" | "ANULADA">("PENDIENTE");

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = filtroInst ? `?instrumento_id=${filtroInst}` : "";
      const [respPagos, respCxc, respCashea, respCxp, respInst, respTasa, respSuc] = await Promise.all([
        solicitarApi<PagoBandeja[]>(`/api/finanzas/pagos${qs}`),
        solicitarApi<CuentaPorCobrarResumen[]>(
          "/api/finanzas/cuentas-por-cobrar?tipo=CLIENTE&estado=PENDIENTE"
        ),
        solicitarApi<CuentaPorCobrarResumen[]>(
          "/api/finanzas/cuentas-por-cobrar?tipo=CASHEA&estado=PENDIENTE"
        ).catch(() => []),
        solicitarApi<CxpPendienteResumen[]>("/api/finanzas/cxp-pendientes").catch(() => []),
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos"),
        solicitarApi<TasaHoy>("/api/tasas/hoy").catch(() => null),
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
      ]);
      setPagos(respPagos);
      setCuentas(respCxc);
      setCuentasCashea(respCashea);
      setCxpPendientes(respCxp);
      setInstrumentos(respInst);
      setTasaHoy(respTasa);
      setSucursales(respSuc);
      if (respInst[0] && !instAbono) setInstAbono(String(respInst[0].id));
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudieron cargar los pagos."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroInst, instAbono]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos);

  const confirmarPago = async (id: number) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/finanzas/pagos/${id}/confirmar`, {
        method: "PATCH",
        body: JSON.stringify({ aprobado: true }),
      });
      setExito("Pago digital verificado y marcado como CONFIRMADO.");
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al confirmar el pago."
      );
    }
  };

  const registrarAbono = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!cxcAbono) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/finanzas/cuentas-por-cobrar/${cxcAbono.id}/abono`, {
        method: "POST",
        body: JSON.stringify({
          instrumento_id: Number(instAbono),
          monto_moneda_origen: Number(montoAbono),
          referencia: refAbono.trim(),
        }),
      });
      const instObj = instrumentos.find((i) => String(i.id) === instAbono);
      const montoNum = Number(montoAbono);
      const usdNom =
        instObj?.moneda === "BS" && tasaHoy?.tasa_bcv
          ? montoNum / tasaHoy.tasa_bcv
          : montoNum;
      const textoWa = formatearWhatsAppPago({
        tipo_movimiento: "INGRESO",
        tipo_documento: "ABONO",
        fecha: fechaHoyCaracas(),
        instrumento: instObj?.nombre || "Instrumento",
        monto_moneda_origen: montoNum,
        moneda: instObj?.moneda || "USD",
        usd_nominal: usdNom,
        tasa_bcv: tasaHoy?.tasa_bcv ?? null,
        tasa_usdt: tasaHoy?.tasa_usdt ?? null,
        referencia: refAbono.trim(),
        cliente_o_venta: `${cxcAbono.numero_venta} · ${cxcAbono.cliente}`,
        estado_verificacion: instObj?.requiere_verificacion
          ? "PENDIENTE"
          : "CONFIRMADO",
        usuario: usuario?.nombre || "Administración",
      });
      setUltimoAbonoWa(textoWa);
      setCxcAbono(null);
      setMontoAbono("");
      setRefAbono("");
      setExito("Abono registrado correctamente.");
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo registrar el abono."
      );
    }
  };

  const crearCxcManual = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    setGuardandoModal(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        "/api/finanzas/cuentas-por-cobrar",
        {
          method: "POST",
          body: JSON.stringify({
            cliente_nombre: cxcClienteNombre.trim(),
            sucursal_id: cxcSucursalId ? Number(cxcSucursalId) : null,
            monto_original_usd: Number(cxcMontoOriginal),
            nro_nota_anterior: cxcNroNota.trim(),
            fecha_venta_original: cxcFechaOriginal || null,
            fecha_vencimiento: cxcFechaVenc || null,
            observaciones: cxcObs.trim(),
          }),
        }
      );
      setModalNuevaCxc(false);
      setCxcClienteNombre("");
      setCxcSucursalId("");
      setCxcMontoOriginal("");
      setCxcNroNota("");
      setCxcFechaOriginal(fechaHoyCaracas());
      setCxcFechaVenc("");
      setCxcObs("");
      setExito(res.mensaje || "Cuenta por cobrar registrada correctamente.");
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo crear la cuenta por cobrar."
      );
    } finally {
      setGuardandoModal(false);
    }
  };

  const abrirEditarCxc = (c: CuentaPorCobrarResumen) => {
    setError(null);
    setExito(null);
    setCxcEditar(c);
    setEditMontoOriginal(String(c.monto_original_usd));
    setEditSaldoPendiente(String(c.saldo_pendiente_usd));
    setEditNroNota(c.numero_venta || "");
    setEditObs("");
    setEditEstado(c.estado);
  };

  const guardarEdicionCxc = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!cxcEditar) return;
    setError(null);
    setExito(null);
    setGuardandoModal(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/finanzas/cuentas-por-cobrar/${cxcEditar.id}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            monto_original_usd: Number(editMontoOriginal),
            saldo_pendiente_usd: Number(editSaldoPendiente),
            nro_nota_anterior: editNroNota.trim(),
            observaciones: editObs.trim(),
            estado: editEstado,
          }),
        }
      );
      setCxcEditar(null);
      setExito(res.mensaje || `Cuenta por cobrar #${cxcEditar.id} actualizada.`);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar la cuenta por cobrar."
      );
    } finally {
      setGuardandoModal(false);
    }
  };

  const exportarCxcExcel = async () => {
    setError(null);
    try {
      await descargarPdfApi(
        "/api/finanzas/cuentas-por-cobrar/excel",
        "Cuentas_por_Cobrar_Tekio.xlsx"
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo exportar las cuentas por cobrar a Excel."
      );
    }
  };

  const pagosFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return pagos;
    return pagos.filter((p) =>
      [
        p.fecha,
        p.numero_venta || "",
        p.tipo_documento,
        p.instrumento || "",
        p.referencia || "",
        p.estado_verificacion,
        String(p.monto_moneda_origen),
      ]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [pagos, busqueda]);

  const cuentasFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return cuentas;
    return cuentas.filter((c) =>
      [
        c.numero_venta || "",
        c.sucursal || "",
        c.cliente || "",
        String(c.saldo_pendiente_usd),
      ]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [cuentas, busqueda]);

  const cxpFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return cxpPendientes;
    return cxpPendientes.filter((c) =>
      [
        c.numero_compra || "",
        c.proveedor || "",
        c.factura_orden || "",
        c.fecha || "",
        String(c.saldo_pendiente_usd),
      ]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [cxpPendientes, busqueda]);

  const casheaFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return cuentasCashea;
    return cuentasCashea.filter((c) =>
      [
        c.numero_venta || "",
        c.sucursal || "",
        c.cliente || "",
        String(c.saldo_pendiente_usd),
      ]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [cuentasCashea, busqueda]);

  const totalCxcClientesUsd = useMemo(
    () => cuentas.reduce((acc, c) => acc + Number(c.saldo_pendiente_usd || 0), 0),
    [cuentas]
  );
  const totalCxpUsd = useMemo(
    () => cxpPendientes.reduce((acc, c) => acc + Number(c.saldo_pendiente_usd || 0), 0),
    [cxpPendientes]
  );
  const totalCasheaUsd = useMemo(
    () => cuentasCashea.reduce((acc, c) => acc + Number(c.saldo_pendiente_usd || 0), 0),
    [cuentasCashea]
  );
  const pagosPendientesVerif = useMemo(
    () => pagos.filter((p) => p.estado_verificacion === "PENDIENTE").length,
    [pagos]
  );

  const copiarPagoWa = async (p: PagoBandeja) => {
    const txt = formatearWhatsAppPago(p, {
      tasa_bcv: tasaHoy?.tasa_bcv ?? null,
      tasa_usdt: tasaHoy?.tasa_usdt ?? null,
      usuario: p.verificado_por || usuario?.nombre || "Administración",
    });
    await copiarTextoPortapapeles(txt);
    setCopiadoPagoId(p.id);
    setExito(`Movimiento #${p.id} copiado para WhatsApp.`);
    setTimeout(
      () => setCopiadoPagoId((prev) => (prev === p.id ? null : prev)),
      2500
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Cuentas por Cobrar, Cuentas por Pagar y Pagos
          </h2>
          <p className="text-sm text-slate-500">
            Gestiona cobros pendientes de clientes/aliados, deudas con proveedores,
            cruces CxC ↔ CxP, Cashea y verificación de pagos digitales.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={filtroInst}
            onChange={(e) => setFiltroInst(e.target.value)}
            className="px-3 py-2.5 rounded-xl border border-slate-200 text-sm bg-white text-slate-700 font-medium"
          >
            <option value="">Todos los instrumentos</option>
            {instrumentos.map((i) => (
              <option key={i.id} value={i.id}>
                {i.nombre}
              </option>
            ))}
          </select>
          {(esDireccion || esAdmin) && cuentas.length > 0 && (
            <>
              <button
                type="button"
                onClick={() => setCxcCruzar(cuentas[0])}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-bold cursor-pointer shadow-xs"
              >
                <ArrowLeftRight className="w-4 h-4" />
                Cruzar CxC ↔ CxP
              </button>
              <button
                type="button"
                onClick={() => setCxcMercancia(cuentas[0])}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-white text-sm font-bold cursor-pointer shadow-xs"
              >
                <PackageCheck className="w-4 h-4" />
                Cobrar CxC con Mercancía
              </button>
            </>
          )}
          {esAdmin && (
            <>
              <button
                type="button"
                onClick={() => void exportarCxcExcel()}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer"
              >
                <FileSpreadsheet className="w-4 h-4" />
                Exportar Excel
              </button>
              <button
                type="button"
                onClick={() => setModalNuevaCxc(true)}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                Nueva CxC
              </button>
            </>
          )}
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex flex-wrap items-center justify-between gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{exito}</span>
          </div>
          {ultimoAbonoWa && (
            <button
              type="button"
              onClick={() => {
                void copiarTextoPortapapeles(ultimoAbonoWa);
                setExito("Comprobante del abono copiado para WhatsApp.");
              }}
              className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
            >
              <Copy className="w-3.5 h-3.5" />
              Copiar abono para WhatsApp
            </button>
          )}
        </div>
      )}

      {/* Tarjetas KPI clickeables para acceso inmediato a cada pestaña */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <button
          type="button"
          onClick={() => setTabActiva("cxc_clientes")}
          className={`text-left p-4 rounded-2xl border transition cursor-pointer ${
            tabActiva === "cxc_clientes"
              ? "bg-orange-50/70 border-[#E85A28] ring-2 ring-[#E85A28]/20"
              : "bg-white border-slate-200 hover:border-orange-300"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500">
              CxC Clientes / Aliados
            </span>
            <span className="px-2 py-0.5 rounded-full text-xs font-black bg-orange-100 text-[#C9461A]">
              {cuentas.length}
            </span>
          </div>
          <p className="mt-1.5 text-2xl font-black text-[#C9461A] tabular-nums">
            {formatearUsd(totalCxcClientesUsd)}
          </p>
          <p className="text-[11px] text-slate-500 mt-0.5">
            Clic para cobrar, cruzar o recibir mercancía
          </p>
        </button>

        <button
          type="button"
          onClick={() => setTabActiva("cxp_proveedores")}
          className={`text-left p-4 rounded-2xl border transition cursor-pointer ${
            tabActiva === "cxp_proveedores"
              ? "bg-indigo-50/70 border-indigo-600 ring-2 ring-indigo-600/20"
              : "bg-white border-slate-200 hover:border-indigo-300"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500">
              CxP Proveedores
            </span>
            <span className="px-2 py-0.5 rounded-full text-xs font-black bg-indigo-100 text-indigo-800">
              {cxpPendientes.length}
            </span>
          </div>
          <p className="mt-1.5 text-2xl font-black text-indigo-800 tabular-nums">
            {formatearUsd(totalCxpUsd)}
          </p>
          <p className="text-[11px] text-slate-500 mt-0.5">
            Clic para ver deudas y abonar con mercancía
          </p>
        </button>

        <button
          type="button"
          onClick={() => setTabActiva("pagos_digitales")}
          className={`text-left p-4 rounded-2xl border transition cursor-pointer ${
            tabActiva === "pagos_digitales"
              ? "bg-slate-900 text-white border-slate-900 ring-2 ring-slate-900/20"
              : "bg-white border-slate-200 hover:border-slate-400"
          }`}
        >
          <div className="flex items-center justify-between">
            <span
              className={`text-xs font-bold uppercase tracking-wide ${
                tabActiva === "pagos_digitales" ? "text-slate-300" : "text-slate-500"
              }`}
            >
              Pagos Digitales
            </span>
            <span
              className={`px-2 py-0.5 rounded-full text-xs font-black ${
                pagosPendientesVerif > 0
                  ? "bg-amber-100 text-amber-800"
                  : "bg-emerald-100 text-emerald-800"
              }`}
            >
              {pagosPendientesVerif > 0 ? `${pagosPendientesVerif} por verif.` : `${pagos.length} reg.`}
            </span>
          </div>
          <p
            className={`mt-1.5 text-2xl font-black tabular-nums ${
              tabActiva === "pagos_digitales" ? "text-white" : "text-slate-900"
            }`}
          >
            {pagos.length}
          </p>
          <p
            className={`text-[11px] mt-0.5 ${
              tabActiva === "pagos_digitales" ? "text-slate-300" : "text-slate-500"
            }`}
          >
            Transferencias, Pago Móvil, Binance y efectivo
          </p>
        </button>

        <button
          type="button"
          onClick={() => setTabActiva("cashea")}
          className={`text-left p-4 rounded-2xl border transition cursor-pointer ${
            tabActiva === "cashea"
              ? "bg-purple-50/70 border-purple-600 ring-2 ring-purple-600/20"
              : "bg-white border-slate-200 hover:border-purple-300"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wide text-slate-500">
              Cashea por Cobrar
            </span>
            <span className="px-2 py-0.5 rounded-full text-xs font-black bg-purple-100 text-purple-800">
              {cuentasCashea.length}
            </span>
          </div>
          <p className="mt-1.5 text-2xl font-black text-purple-800 tabular-nums">
            {formatearUsd(totalCasheaUsd)}
          </p>
          <p className="text-[11px] text-slate-500 mt-0.5">
            Órdenes financiadas pendientes de liquidar
          </p>
        </button>
      </div>

      {/* Barra de Pestañas */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2.5">
        {(
          [
            { id: "cxc_clientes", label: "CxC Clientes / Aliados", count: cuentas.length },
            { id: "cxp_proveedores", label: "CxP Proveedores", count: cxpPendientes.length },
            { id: "estado_cuenta", label: "Estado de Cuenta (Historial)", count: null },
            { id: "pagos_digitales", label: "Pagos Digitales", count: pagos.length },
            { id: "cashea", label: "Cashea por Cobrar", count: cuentasCashea.length },
          ] as { id: TabPagosCxc; label: string; count: number | null }[]
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTabActiva(t.id)}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold transition cursor-pointer ${
              tabActiva === t.id
                ? "bg-[#E85A28] text-white shadow-xs"
                : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
            }`}
          >
            <span>{t.label}</span>
            {t.count !== null && (
              <span
                className={`px-2 py-0.5 rounded-full text-xs font-black ${
                  tabActiva === t.id
                    ? "bg-white text-[#E85A28]"
                    : "bg-slate-100 text-slate-700"
                }`}
              >
                {t.count}
              </span>
            )}
          </button>
        ))}
      </div>

      {tabActiva === "estado_cuenta" && <PanelEstadoCuentaTerceros />}

      {tabActiva !== "estado_cuenta" && (
      <div className="bg-white rounded-2xl border border-slate-200 p-4">
        <BuscadorTabla
          valor={busqueda}
          alCambiar={setBusqueda}
          placeholder={
            tabActiva === "cxc_clientes"
              ? "Buscar cliente, aliado (ej. MegaLaptop), nro. de nota, observación o monto..."
              : tabActiva === "cxp_proveedores"
                ? "Buscar proveedor, nro. de compra, factura o saldo..."
                : tabActiva === "cashea"
                  ? "Buscar cliente Cashea, nro. de nota o monto..."
                  : "Buscar por referencia, instrumento/banco, cliente, nro. de venta o monto..."
          }
          totalRegistros={
            tabActiva === "cxc_clientes"
              ? cuentas.length
              : tabActiva === "cxp_proveedores"
                ? cxpPendientes.length
                : tabActiva === "cashea"
                  ? cuentasCashea.length
                  : pagos.length
          }
          totalFiltrados={
            tabActiva === "cxc_clientes"
              ? cuentasFiltradas.length
              : tabActiva === "cxp_proveedores"
                ? cxpFiltradas.length
                : tabActiva === "cashea"
                  ? casheaFiltradas.length
                  : pagosFiltrados.length
          }
        />
      </div>
      )}

      {/* Pestaña 3: Bandeja de pagos */}
      {tabActiva === "pagos_digitales" && (
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-3 border-b border-slate-200 font-bold text-sm">
          Pagos registrados ({pagosFiltrados.length})
        </div>
        {cargando ? (
          <div className="p-6 h-24 bg-slate-100 animate-pulse" />
        ) : pagosFiltrados.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-500">
            No hay pagos que coincidan.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Fecha / Nota</th>
                  <th className="px-4 py-3">Instrumento</th>
                  <th className="px-4 py-3">Referencia</th>
                  <th className="px-4 py-3 text-right">Monto</th>
                  <th className="px-4 py-3">Verificación</th>
                  <th className="px-4 py-3 text-right">Acción</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {pagosFiltrados.map((p) => (
                  <tr key={p.id}>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-bold">{p.fecha}</p>
                      <p className="font-mono text-slate-500">
                        {p.numero_venta || p.tipo_documento}
                      </p>
                    </td>
                    <td className="px-4 py-3 font-semibold">{p.instrumento}</td>
                    <td className="px-4 py-3 font-mono text-xs">
                      {p.referencia || "—"}
                    </td>
                    <td className="px-4 py-3 text-right font-bold">
                      {p.monto_moneda_origen.toLocaleString("es-VE", {
                        minimumFractionDigits: 2,
                      })}{" "}
                      {p.moneda}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                          p.estado_verificacion === "CONFIRMADO"
                            ? "bg-emerald-50 text-emerald-700"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {p.estado_verificacion}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            setEditDescObj({
                              tipo_entidad: "PAGO",
                              entidad_id: p.id,
                              titulo: `Pago #${p.id} · ${p.numero_venta || p.tipo_documento} (${p.fecha})`,
                              descripcionActual: p.nota || "",
                              referenciaActual: p.referencia || "",
                            })
                          }
                          title="Editar descripción o referencia"
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-bold cursor-pointer"
                        >
                          <Pencil className="w-3.5 h-3.5" />
                          Editar
                        </button>
                        <button
                          type="button"
                          onClick={() => void copiarPagoWa(p)}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold cursor-pointer"
                        >
                          <Copy className="w-3.5 h-3.5" />
                          {copiadoPagoId === p.id ? "¡Copiado!" : "WhatsApp"}
                        </button>
                        {p.estado_verificacion === "PENDIENTE" && (
                          <button
                            type="button"
                            onClick={() => void confirmarPago(p.id)}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                          >
                            <CheckSquare className="w-3.5 h-3.5" />
                            Confirmar
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      )}

      {/* Pestaña 1: Cuentas por cobrar clientes */}
      {tabActiva === "cxc_clientes" && (
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-3 border-b border-slate-200 font-bold text-sm">
          Saldos pendientes de clientes ({cuentasFiltradas.length})
        </div>
        {cuentasFiltradas.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-500">
            No hay cuentas por cobrar de clientes pendientes.
          </p>
        ) : (
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Nota</th>
                <th className="px-4 py-3">Sucursal</th>
                <th className="px-4 py-3">Cliente</th>
                <th className="px-4 py-3 text-right">Saldo Pendiente</th>
                <th className="px-4 py-3 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {cuentasFiltradas.map((c) => (
                <tr key={c.id}>
                  <td className="px-4 py-3 font-mono font-bold">
                    {c.numero_venta}
                  </td>
                  <td className="px-4 py-3">{c.sucursal}</td>
                  <td className="px-4 py-3">{c.cliente}</td>
                  <td className="px-4 py-3 text-right font-black text-[#C9461A]">
                    {formatearUsd(c.saldo_pendiente_usd)}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      {esDireccion && (
                        <button
                          type="button"
                          onClick={() => abrirEditarCxc(c)}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer"
                        >
                          <Pencil className="w-3.5 h-3.5 text-[#E85A28]" />
                          Editar
                        </button>
                      )}
                      {(esDireccion || esAdmin) && (
                        <>
                          <button
                            type="button"
                            onClick={() => setCxcMercancia(c)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-orange-200 bg-orange-50 hover:bg-orange-100 text-[#C9461A] text-xs font-bold cursor-pointer"
                          >
                            <PackageCheck className="w-3.5 h-3.5" />
                            Cobrar con Mercancía
                          </button>
                          <button
                            type="button"
                            onClick={() => setCxcCruzar(c)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-800 text-xs font-bold cursor-pointer"
                          >
                            <ArrowLeftRight className="w-3.5 h-3.5" />
                            Cruzar con CxP
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setCxcAbono(c);
                          setMontoAbono(String(c.saldo_pendiente_usd));
                        }}
                        className="px-3 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
                      >
                        Registrar abono
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      )}

      {/* Pestaña 2: Cuentas por Pagar Proveedores */}
      {tabActiva === "cxp_proveedores" && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          <div className="px-5 py-3 border-b border-slate-200 font-bold text-sm flex items-center justify-between">
            <span>Cuentas por pagar a proveedores ({cxpFiltradas.length})</span>
            <span className="text-indigo-800 font-black tabular-nums">
              Total: {formatearUsd(totalCxpUsd)}
            </span>
          </div>
          {cxpFiltradas.length === 0 ? (
            <p className="p-8 text-center text-sm text-slate-500">
              No hay cuentas por pagar pendientes con proveedores.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Compra / Ref</th>
                    <th className="px-4 py-3">Fecha</th>
                    <th className="px-4 py-3">Proveedor</th>
                    <th className="px-4 py-3 text-right">Saldo Pendiente</th>
                    <th className="px-4 py-3 text-right">Acción</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {cxpFiltradas.map((cxp) => (
                    <tr key={cxp.id}>
                      <td className="px-4 py-3 font-mono font-bold text-slate-800">
                        {cxp.numero_compra}
                        {cxp.factura_orden ? (
                          <span className="block text-[11px] font-normal text-slate-500">
                            Ref: {cxp.factura_orden}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 text-slate-600">{cxp.fecha}</td>
                      <td className="px-4 py-3 font-semibold text-slate-800">
                        {cxp.proveedor}
                      </td>
                      <td className="px-4 py-3 text-right font-black text-indigo-800 tabular-nums">
                        {formatearUsd(cxp.saldo_pendiente_usd)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          <VisorComprobanteEgreso
                            tipo="COMPRA_CXP"
                            id={cxp.id}
                            tieneComprobante={false}
                            alCambiar={() => void cargarDatos()}
                            onError={setError}
                          />
                          <BotonReciboEgresoPdf
                            tipo="COMPRA_CXP"
                            id={cxp.id}
                            nombreArchivo={`Recibo_Egreso_CxP_${cxp.numero_compra}.pdf`}
                            onError={setError}
                          />
                          {(esDireccion || esAdmin) && (
                            <button
                              type="button"
                              onClick={() =>
                                setCxpMercancia({
                                  id: cxp.id,
                                  numero_compra: cxp.numero_compra,
                                  proveedor: cxp.proveedor,
                                  saldo_pendiente_usd: Number(cxp.saldo_pendiente_usd),
                                })
                              }
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-800 text-xs font-bold cursor-pointer"
                            >
                              <PackageCheck className="w-3.5 h-3.5" />
                              Abonar con Mercancía
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 4: Cashea por Cobrar */}
      {tabActiva === "cashea" && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          <div className="px-5 py-3 border-b border-slate-200 font-bold text-sm flex items-center justify-between">
            <span>Órdenes Cashea pendientes ({casheaFiltradas.length})</span>
            <span className="text-purple-800 font-black tabular-nums">
              Total: {formatearUsd(totalCasheaUsd)}
            </span>
          </div>
          {casheaFiltradas.length === 0 ? (
            <p className="p-8 text-center text-sm text-slate-500">
              No hay órdenes Cashea pendientes por cobrar.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Nota</th>
                    <th className="px-4 py-3">Sucursal</th>
                    <th className="px-4 py-3">Cliente</th>
                    <th className="px-4 py-3 text-right">Saldo Financiado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {casheaFiltradas.map((c) => (
                    <tr key={c.id}>
                      <td className="px-4 py-3 font-mono font-bold">
                        {c.numero_venta || `CXC-${c.id}`}
                      </td>
                      <td className="px-4 py-3">{c.sucursal}</td>
                      <td className="px-4 py-3">{c.cliente}</td>
                      <td className="px-4 py-3 text-right font-black text-purple-800 tabular-nums">
                        {formatearUsd(c.saldo_pendiente_usd)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {modalNuevaCxc && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full max-h-[90vh] overflow-y-auto p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-black text-[#191818]">
                Nueva Cuenta por Cobrar (Manual)
              </h3>
              <button
                type="button"
                onClick={() => setModalNuevaCxc(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={crearCxcManual} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nombre del cliente *
                </label>
                <input
                  type="text"
                  required
                  maxLength={160}
                  value={cxcClienteNombre}
                  onChange={(e) => setCxcClienteNombre(e.target.value)}
                  placeholder="Ej. María Pérez o Empresa C.A."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Sucursal
                  </label>
                  <select
                    value={cxcSucursalId}
                    onChange={(e) => setCxcSucursalId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Sucursal por defecto</option>
                    {sucursales.map((s) => (
                      <option key={s.id} value={String(s.id)}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Monto Original USD *
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={cxcMontoOriginal}
                    onChange={(e) => setCxcMontoOriginal(e.target.value)}
                    placeholder="0.00"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Nro. Nota / Ref.
                  </label>
                  <input
                    type="text"
                    maxLength={60}
                    value={cxcNroNota}
                    onChange={(e) => setCxcNroNota(e.target.value)}
                    placeholder="Ej. NE-0012"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Fecha Original
                  </label>
                  <input
                    type="date"
                    value={cxcFechaOriginal}
                    onChange={(e) => setCxcFechaOriginal(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Vencimiento
                  </label>
                  <input
                    type="date"
                    value={cxcFechaVenc}
                    onChange={(e) => setCxcFechaVenc(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Observaciones
                </label>
                <textarea
                  rows={2}
                  maxLength={500}
                  value={cxcObs}
                  onChange={(e) => setCxcObs(e.target.value)}
                  placeholder="Detalle del acuerdo de pago o saldo migrado..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalNuevaCxc(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoModal}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoModal ? "Guardando..." : "Crear CxC"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {cxcEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-lg font-black text-[#191818]">
                  Editar CxC #{cxcEditar.id}
                </h3>
                <p className="text-xs text-slate-500">{cxcEditar.cliente}</p>
              </div>
              <button
                type="button"
                onClick={() => setCxcEditar(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarEdicionCxc} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Monto Original USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={editMontoOriginal}
                    onChange={(e) => setEditMontoOriginal(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Saldo Pendiente USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    required
                    value={editSaldoPendiente}
                    onChange={(e) => setEditSaldoPendiente(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Nro. Nota Anterior
                  </label>
                  <input
                    type="text"
                    maxLength={60}
                    value={editNroNota}
                    onChange={(e) => setEditNroNota(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Estado
                  </label>
                  <select
                    value={editEstado}
                    onChange={(e) =>
                      setEditEstado(
                        e.target.value as "PENDIENTE" | "PAGADA" | "ANULADA"
                      )
                    }
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white font-bold"
                  >
                    <option value="PENDIENTE">PENDIENTE</option>
                    <option value="PAGADA">PAGADA</option>
                    <option value="ANULADA">ANULADA</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Observaciones
                </label>
                <textarea
                  rows={2}
                  maxLength={500}
                  value={editObs}
                  onChange={(e) => setEditObs(e.target.value)}
                  placeholder="Motivo del ajuste..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setCxcEditar(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoModal}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoModal ? "Guardando..." : "Guardar cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {cxcAbono && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Abono a Nota {cxcAbono.numero_venta}
            </h3>
            <form onSubmit={registrarAbono} className="space-y-3">
              <select
                value={instAbono}
                onChange={(e) => setInstAbono(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                {instrumentos.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.nombre} ({i.moneda})
                  </option>
                ))}
              </select>
              <input
                type="number"
                step="0.01"
                min="0.01"
                required
                value={montoAbono}
                onChange={(e) => setMontoAbono(e.target.value)}
                placeholder="Monto en moneda del instrumento"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <input
                type="text"
                value={refAbono}
                onChange={(e) => setRefAbono(e.target.value)}
                placeholder="Referencia"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setCxcAbono(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-xl bg-[#E85A28] text-white text-sm font-bold cursor-pointer"
                >
                  Guardar abono
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      <ModalEditarDescripcion
        objetivo={editDescObj}
        alCerrar={() => setEditDescObj(null)}
        alGuardar={async (msg) => {
          setExito(msg);
          await cargarDatos();
        }}
      />
      {cxcMercancia && (
        <ModalCobrarCxcMercancia
          cxc={{
            id: cxcMercancia.id,
            numero_venta: cxcMercancia.numero_venta || `CXC-${cxcMercancia.id}`,
            cliente: cxcMercancia.cliente || "Cliente",
            saldo_pendiente_usd: Number(cxcMercancia.saldo_pendiente_usd),
          }}
          todasCxc={cuentas.map((x) => ({
            id: x.id,
            numero_venta: x.numero_venta || `CXC-${x.id}`,
            cliente: x.cliente || "Cliente",
            saldo_pendiente_usd: Number(x.saldo_pendiente_usd),
          }))}
          sucursales={sucursales}
          alCerrar={() => setCxcMercancia(null)}
          alCompletar={() => {
            setExito("Cobro de CxC con mercancía aplicado correctamente.");
            void cargarDatos();
          }}
        />
      )}
      {cxcCruzar && (
        <ModalCruzarCxcCxp
          cxc={{
            id: cxcCruzar.id,
            numero_venta: cxcCruzar.numero_venta || `CXC-${cxcCruzar.id}`,
            cliente: cxcCruzar.cliente || "Cliente",
            saldo_pendiente_usd: Number(cxcCruzar.saldo_pendiente_usd),
          }}
          todasCxc={cuentas.map((x) => ({
            id: x.id,
            numero_venta: x.numero_venta || `CXC-${x.id}`,
            cliente: x.cliente || "Cliente",
            saldo_pendiente_usd: Number(x.saldo_pendiente_usd),
          }))}
          alCerrar={() => setCxcCruzar(null)}
          alCompletar={() => {
            setExito("Cruce CxC vs. CxP registrado correctamente.");
            void cargarDatos();
          }}
        />
      )}
      {cxpMercancia && (
        <ModalAbonarCxpMercancia
          cxp={cxpMercancia}
          todasCxp={cxpPendientes.map((x) => ({
            id: x.id,
            numero_compra: x.numero_compra,
            proveedor: x.proveedor,
            saldo_pendiente_usd: Number(x.saldo_pendiente_usd),
          }))}
          alCerrar={() => setCxpMercancia(null)}
          alCompletar={() => {
            setExito("Abono a CxP con mercancía aplicado correctamente.");
            void cargarDatos();
          }}
        />
      )}
    </div>
  );
}
