"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Award,
  Banknote,
  Building2,
  Calendar,
  CreditCard,
  Edit3,
  FileDown,
  Loader2,
  Phone,
  UserCheck,
  X,
} from "lucide-react";
import {
  ErrorApi,
  descargarPdfApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { DatosInicialesIngreso } from "@/components/ModalNuevoIngresoPersonal";

interface ExpedienteEmpleado {
  usuario_id: number;
  empleado_id: number | null;
  tiene_ficha_laboral: boolean;
  datos_personales: {
    nombre: string;
    username: string;
    correo: string;
    telefono: string;
    cedula: string;
    rol: string;
    modalidad: "PRESENCIAL" | "ONLINE";
    sucursal_id: number | null;
    sucursal: string;
    tiene_acceso: boolean;
    activo: boolean;
    fecha_ingreso: string | null;
    ultimo_acceso_en: string | null;
  };
  compensacion: {
    cargo: string;
    categoria_laboral: string;
    salario_base_mensual_usd: number;
    salario_quincenal_usd: number;
    bono_mensual_usd: number;
    bono_quincenal_usd: number;
    total_mensual_usd: number;
    total_quincenal_usd: number;
    esquema_comision: string;
    porcentaje_comision: number;
    datos_bancarios: string;
    notas_laborales: string;
  };
  estado_quincena_actual: {
    quincena: string;
    etiqueta_quincena: string;
    sueldo_quincenal_asignado: number;
    total_pagado_quincena: number;
    faltante_sueldo: number;
    quincena_pagada_completa: boolean;
  } | null;
  deudas_y_adelantos: {
    total_otorgado_usd: number;
    total_descontado_usd: number;
    saldo_pendiente_usd: number;
    historial: {
      cxc_id: number;
      fecha: string | null;
      tipo: string;
      referencia: string;
      monto_original_usd: number;
      saldo_pendiente_usd: number;
      estado: string;
      pago_egreso_id: number | null;
    }[];
  };
  comisiones: {
    total_liquidadas_recientes_usd: number;
    liquidaciones: {
      id: number;
      codigo: string;
      fecha_pago: string | null;
      rango: string;
      monto_usd: number;
      referencia: string;
    }[];
  };
  ultimos_pagos_nomina: {
    recibo_id: number;
    codigo: string;
    fecha_pago: string | null;
    periodo: string;
    bruto_usd: number;
    descuento_usd: number;
    neto_usd: number;
    referencia: string;
  }[];
}

export default function ModalFichaEmpleado({
  usuarioId,
  alCerrar,
  alEditar,
}: {
  usuarioId: number | null;
  alCerrar: () => void;
  alEditar?: (datos: DatosInicialesIngreso) => void;
}) {
  const [ficha, setFicha] = useState<ExpedienteEmpleado | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!usuarioId) {
      setFicha(null);
      return;
    }
    let cancelado = false;
    setCargando(true);
    setError(null);
    solicitarApi<ExpedienteEmpleado>(`/api/finanzas/nomina/ficha-empleado/${usuarioId}`)
      .then((res) => {
        if (!cancelado) setFicha(res);
      })
      .catch((err) => {
        if (!cancelado) {
          setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la ficha del empleado.");
        }
      })
      .finally(() => {
        if (!cancelado) setCargando(false);
      });
    return () => {
      cancelado = true;
    };
  }, [usuarioId]);

  if (!usuarioId) return null;

  const abrirEdicion = () => {
    if (!ficha || !alEditar) return;
    alEditar({
      usuario_id: ficha.usuario_id,
      nombre: ficha.datos_personales.nombre,
      cedula: ficha.datos_personales.cedula,
      telefono: ficha.datos_personales.telefono,
      rol: ficha.datos_personales.rol,
      modalidad: ficha.datos_personales.modalidad,
      sucursal_id: ficha.datos_personales.sucursal_id,
      tiene_acceso: ficha.datos_personales.tiene_acceso,
      username: ficha.datos_personales.username,
      correo: ficha.datos_personales.correo,
      cargo: ficha.compensacion.cargo,
      categoria_laboral: ficha.compensacion.categoria_laboral,
      fecha_ingreso: ficha.datos_personales.fecha_ingreso,
      salario_base_usd: ficha.compensacion.salario_base_mensual_usd,
      bono_cestaticket_usd: ficha.compensacion.bono_mensual_usd,
      esquema_comision: ficha.compensacion.esquema_comision,
      porcentaje_comision: ficha.compensacion.porcentaje_comision,
      datos_bancarios: ficha.compensacion.datos_bancarios,
      notas_laborales: ficha.compensacion.notas_laborales,
    });
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-4xl max-h-[92vh] overflow-y-auto rounded-2xl bg-white border border-neutral-200 shadow-2xl">
        <div className="px-6 py-4 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-2 sticky top-0 bg-white z-10">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-[#FDF0EB] text-[#E85A28] flex items-center justify-center">
              <UserCheck className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-black text-[#191818]">
                {ficha ? ficha.datos_personales.nombre : "Ficha Integral del Empleado"}
              </h3>
              {ficha && (
                <p className="text-[11px] text-neutral-500">
                  {ficha.compensacion.cargo} · Rol: <strong>{ficha.datos_personales.rol}</strong> ·{" "}
                  {ficha.datos_personales.sucursal}
                </p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {ficha && alEditar && (
              <button
                type="button"
                onClick={abrirEdicion}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-bold cursor-pointer"
              >
                <Edit3 className="w-3.5 h-3.5" />
                Editar Ficha
              </button>
            )}
            <button
              type="button"
              onClick={alCerrar}
              className="p-1.5 rounded-lg hover:bg-neutral-100 text-neutral-500 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-6 space-y-5 text-xs">
          {cargando ? (
            <div className="py-12 flex items-center justify-center gap-2 text-neutral-500">
              <Loader2 className="w-5 h-5 animate-spin text-[#E85A28]" />
              <span>Cargando expediente completo...</span>
            </div>
          ) : error ? (
            <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 font-semibold">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : ficha ? (
            <>
              {/* Datos Personales */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 p-4 rounded-2xl bg-[#F6F6F6] border border-neutral-200">
                <div>
                  <p className="text-[10px] font-bold uppercase text-neutral-500">Cédula</p>
                  <p className="font-mono font-bold text-[#191818] mt-0.5">
                    {ficha.datos_personales.cedula || "No registrada"}
                  </p>
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-neutral-500 flex items-center gap-1">
                    <Phone className="w-3 h-3" /> Teléfono
                  </p>
                  <p className="font-semibold text-[#191818] mt-0.5">
                    {ficha.datos_personales.telefono || "—"}
                  </p>
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-neutral-500 flex items-center gap-1">
                    <Calendar className="w-3 h-3" /> Fecha Ingreso
                  </p>
                  <p className="font-semibold text-[#191818] mt-0.5">
                    {ficha.datos_personales.fecha_ingreso || "Sin fecha"}
                  </p>
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-neutral-500 flex items-center gap-1">
                    <Building2 className="w-3 h-3" /> Acceso / Modalidad
                  </p>
                  <p className="font-semibold text-[#191818] mt-0.5">
                    {ficha.datos_personales.tiene_acceso ? "Con acceso" : "Solo nómina"} · {ficha.datos_personales.modalidad}
                  </p>
                </div>
                <div className="col-span-2">
                  <p className="text-[10px] font-bold uppercase text-neutral-500">Correo / Usuario</p>
                  <p className="font-semibold text-[#191818] mt-0.5">
                    {ficha.datos_personales.correo || "—"} {ficha.datos_personales.username ? `(@${ficha.datos_personales.username})` : ""}
                  </p>
                </div>
                <div className="col-span-2">
                  <p className="text-[10px] font-bold uppercase text-neutral-500 flex items-center gap-1">
                    <CreditCard className="w-3 h-3" /> Datos Bancarios / Pago Móvil
                  </p>
                  <p className="font-semibold text-[#191818] mt-0.5">
                    {ficha.compensacion.datos_bancarios || "No registrados"}
                  </p>
                </div>
              </div>

              {/* Tarjetas de Compensación y Finanzas */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 tabular-nums">
                <div className="p-3.5 rounded-2xl border border-neutral-200 bg-white">
                  <p className="text-[10px] font-bold uppercase text-neutral-500 flex items-center gap-1">
                    <Banknote className="w-3.5 h-3.5 text-[#E85A28]" /> Sueldo Base
                  </p>
                  <p className="text-xl font-black text-[#191818] mt-1">
                    {formatearUsd(ficha.compensacion.salario_base_mensual_usd)}
                    <span className="text-[11px] font-normal text-neutral-500"> /mes</span>
                  </p>
                  <p className="text-[11px] text-[#E85A28] font-bold">
                    Quincenal: {formatearUsd(ficha.compensacion.salario_quincenal_usd)}
                  </p>
                </div>

                <div className="p-3.5 rounded-2xl border border-neutral-200 bg-white">
                  <p className="text-[10px] font-bold uppercase text-neutral-500">Bonos / Cestaticket</p>
                  <p className="text-xl font-black text-[#191818] mt-1">
                    {formatearUsd(ficha.compensacion.bono_mensual_usd)}
                    <span className="text-[11px] font-normal text-neutral-500"> /mes</span>
                  </p>
                  <p className="text-[11px] text-neutral-600 font-semibold">
                    Total quincena: {formatearUsd(ficha.compensacion.total_quincenal_usd)}
                  </p>
                </div>

                <div className="p-3.5 rounded-2xl border border-[#E85A28]/35 bg-[#FDF0EB]/60">
                  <p className="text-[10px] font-bold uppercase text-[#E85A28] flex items-center gap-1">
                    <Award className="w-3.5 h-3.5" /> Comisiones
                  </p>
                  <p className="text-xl font-black text-[#191818] mt-1">
                    {ficha.compensacion.porcentaje_comision}%
                  </p>
                  <p className="text-[11px] text-neutral-700 leading-tight">
                    {ficha.compensacion.esquema_comision}
                  </p>
                </div>

                <div className="p-3.5 rounded-2xl border border-amber-300 bg-amber-50/70">
                  <p className="text-[10px] font-bold uppercase text-amber-900">Deuda / Adelantos</p>
                  <p className="text-xl font-black text-amber-950 mt-1">
                    {formatearUsd(ficha.deudas_y_adelantos.saldo_pendiente_usd)}
                  </p>
                  <p className="text-[11px] text-amber-800">
                    Otorgado: {formatearUsd(ficha.deudas_y_adelantos.total_otorgado_usd)} · Desc.:{" "}
                    {formatearUsd(ficha.deudas_y_adelantos.total_descontado_usd)}
                  </p>
                </div>
              </div>

              {/* Quincena actual */}
              {ficha.estado_quincena_actual && (
                <div className="p-3.5 rounded-xl border border-neutral-200 bg-white flex flex-wrap items-center justify-between gap-2 tabular-nums">
                  <div>
                    <p className="font-black text-[#191818]">
                      Quincena Actual: {ficha.estado_quincena_actual.etiqueta_quincena}
                    </p>
                    <p className="text-[11px] text-neutral-500">
                      Asignado: {formatearUsd(ficha.estado_quincena_actual.sueldo_quincenal_asignado)} · Pagado:{" "}
                      {formatearUsd(ficha.estado_quincena_actual.total_pagado_quincena)}
                    </p>
                  </div>
                  {ficha.estado_quincena_actual.quincena_pagada_completa ? (
                    <span className="px-3 py-1 rounded-full bg-emerald-100 text-emerald-800 font-black">
                      Quincena Pagada al 100%
                    </span>
                  ) : (
                    <span className="px-3 py-1 rounded-full bg-[#FDF0EB] border border-[#E85A28]/40 text-[#E85A28] font-black">
                      Faltante: {formatearUsd(ficha.estado_quincena_actual.faltante_sueldo)}
                    </span>
                  )}
                </div>
              )}

              {ficha.compensacion.notas_laborales && (
                <div className="p-3 rounded-xl bg-neutral-50 border border-neutral-200 text-neutral-700">
                  <strong>Notas laborales:</strong> {ficha.compensacion.notas_laborales}
                </div>
              )}

              {/* Historiales: Nómina + Comisiones */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="rounded-2xl border border-neutral-200 overflow-hidden">
                  <div className="px-4 py-2.5 bg-neutral-50 border-b border-neutral-200 font-black text-[#191818]">
                    Últimos Pagos de Nómina ({ficha.ultimos_pagos_nomina.length})
                  </div>
                  {ficha.ultimos_pagos_nomina.length === 0 ? (
                    <p className="p-4 text-neutral-500">Sin pagos de nómina registrados aún.</p>
                  ) : (
                    <div className="divide-y divide-neutral-100 max-h-56 overflow-y-auto tabular-nums">
                      {ficha.ultimos_pagos_nomina.map((p) => (
                        <div key={p.recibo_id} className="px-4 py-2.5 flex items-center justify-between gap-2">
                          <div>
                            <p className="font-bold text-[#191818]">
                              {p.codigo} <span className="text-[10px] text-neutral-500">({p.periodo})</span>
                            </p>
                            <p className="text-[10px] text-neutral-500">
                              Ref: {p.referencia || "—"} · Desc: {formatearUsd(p.descuento_usd)}
                            </p>
                          </div>
                          <div className="flex items-center gap-2">
                            <span className="font-black text-emerald-700">{formatearUsd(p.neto_usd)}</span>
                            <button
                              type="button"
                              onClick={() =>
                                void descargarPdfApi(
                                  `/api/finanzas/nomina/pagos/${p.recibo_id}/comprobante-pdf`,
                                  `Comprobante_${p.codigo}.pdf`
                                )
                              }
                              className="p-1 rounded-lg border border-neutral-200 hover:bg-[#FDF0EB] text-[#E85A28] cursor-pointer"
                              title="Imprimir Comprobante PDF"
                            >
                              <FileDown className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-2xl border border-neutral-200 overflow-hidden">
                  <div className="px-4 py-2.5 bg-neutral-50 border-b border-neutral-200 font-black text-[#191818] flex justify-between">
                    <span>Comisiones Liquidadas ({ficha.comisiones.liquidaciones.length})</span>
                    <span className="text-[#E85A28]">
                      {formatearUsd(ficha.comisiones.total_liquidadas_recientes_usd)}
                    </span>
                  </div>
                  {ficha.comisiones.liquidaciones.length === 0 ? (
                    <p className="p-4 text-neutral-500">Sin liquidaciones de comisiones registradas.</p>
                  ) : (
                    <div className="divide-y divide-neutral-100 max-h-56 overflow-y-auto tabular-nums">
                      {ficha.comisiones.liquidaciones.map((c) => (
                        <div key={c.id} className="px-4 py-2.5 flex items-center justify-between gap-2">
                          <div>
                            <p className="font-bold text-[#191818]">{c.codigo}</p>
                            <p className="text-[10px] text-neutral-500">
                              {c.rango} · Ref: {c.referencia || "—"}
                            </p>
                          </div>
                          <span className="font-black text-[#191818]">{formatearUsd(c.monto_usd)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
