"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Banknote,
  DollarSign,
  ExternalLink,
  Eye,
  Pencil,
  Search,
  UserPlus,
  Users,
} from "lucide-react";
import ModalFichaEmpleado from "@/components/ModalFichaEmpleado";
import ModalNuevoIngresoPersonal, {
  type DatosInicialesIngreso,
} from "@/components/ModalNuevoIngresoPersonal";
import ModulePanelLayout, { EstadoBadge } from "@/components/ModulePanelLayout";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface EmpleadoLaboral {
  id: number;
  usuario_id: number;
  usuario_nombre: string;
  usuario_rol: string;
  usuario_telefono?: string;
  cedula: string;
  cargo: string;
  categoria_laboral?: string;
  sucursal_id?: number | null;
  sucursal: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  horas_jornada_diaria?: number;
  salario_base_usd: number;
  bono_cestaticket_usd: number;
  esquema_comision?: string;
  porcentaje_comision?: number;
  comision_pasillo_pct?: number;
  comision_leads_pct?: number;
  datos_bancarios: string;
  saldo_prestamos_adelantos_usd?: number;
}

interface ComisionResumen {
  usuario_id: number;
  nombre: string;
  rol: string;
  cantidad_ventas: number;
  ventas_promo_usd: number;
  ventas_pasillo_usd?: number;
  ventas_leads_usd?: number;
  comision_pasillo_pct?: number;
  comision_leads_pct?: number;
  total_comision_usd: number;
  monto_pendiente_usd: number;
  monto_pagado_usd: number;
  estado_comision: string;
}

export default function PaginaGestionLaboral() {
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("fichas");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [sucursalSel, setSucursalSel] = useState("");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [empleados, setEmpleados] = useState<EmpleadoLaboral[]>([]);
  const [comisiones, setComisiones] = useState<ComisionResumen[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [modalIngreso, setModalIngreso] = useState(false);
  const [edicionIngreso, setEdicionIngreso] = useState<DatosInicialesIngreso | null>(null);
  const [fichaUsuarioId, setFichaUsuarioId] = useState<number | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qsCom = new URLSearchParams();
      if (desde) qsCom.set("fecha_inicio", desde);
      if (hasta) qsCom.set("fecha_fin", hasta);
      if (sucursalSel) qsCom.set("sucursal_id", sucursalSel);

      const [sucs, emps, comResp] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<EmpleadoLaboral[]>("/api/finanzas/nomina/empleados").catch(() => []),
        solicitarApi<{ comisiones: ComisionResumen[] }>(
          `/api/finanzas/comisiones?${qsCom.toString()}`
        ).catch(() => ({ comisiones: [] })),
      ]);
      setSucursales(sucs);
      setEmpleados(emps);
      setComisiones(comResp.comisiones ?? []);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Laboral.");
    } finally {
      setCargando(false);
    }
  }, [desde, hasta, sucursalSel]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, { deshabilitado: modalIngreso });

  const empsFiltrados = empleados.filter((e) => {
    if (sucursalSel && String(e.sucursal_id ?? "") !== sucursalSel) return false;
    if (busqueda.trim()) {
      const q = busqueda.toLowerCase();
      return (
        e.usuario_nombre.toLowerCase().includes(q) ||
        e.cargo.toLowerCase().includes(q) ||
        e.cedula.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const nominaMensualTotal = empsFiltrados.reduce(
    (acc, e) => acc + (e.salario_base_usd || 0) + (e.bono_cestaticket_usd || 0),
    0
  );
  const deudasTotal = empsFiltrados.reduce(
    (acc, e) => acc + (e.saldo_prestamos_adelantos_usd || 0),
    0
  );
  const comPendTotal = comisiones.reduce((acc, c) => acc + (c.monto_pendiente_usd || 0), 0);

  const abrirEdicion = (e: EmpleadoLaboral) => {
    setEdicionIngreso({
      usuario_id: e.usuario_id,
      nombre: e.usuario_nombre,
      cedula: e.cedula,
      telefono: e.usuario_telefono || "",
      rol: e.usuario_rol,
      sucursal_id: e.sucursal_id ?? null,
      cargo: e.cargo,
      categoria_laboral: e.categoria_laboral,
      fecha_ingreso: e.fecha_ingreso,
      fecha_egreso: e.fecha_egreso,
      horas_jornada_diaria: e.horas_jornada_diaria,
      salario_base_usd: e.salario_base_usd,
      bono_cestaticket_usd: e.bono_cestaticket_usd,
      esquema_comision: e.esquema_comision,
      porcentaje_comision: e.porcentaje_comision,
      comision_pasillo_pct: e.comision_pasillo_pct,
      comision_leads_pct: e.comision_leads_pct,
      datos_bancarios: e.datos_bancarios,
    });
    setModalIngreso(true);
  };

  return (
    <>
      <ModulePanelLayout
        titulo="Gestión Laboral"
        subtitulo="Fichas de empleados (sueldo + doble escala Pasillo/Leads), nómina quincenal, adelantos y comisiones."
        iconoTitulo={<Users className="w-6 h-6" />}
        sucursales={sucursales}
        sucursalSeleccionada={sucursalSel}
        onSucursalChange={setSucursalSel}
        fechaDesde={desde}
        fechaHasta={hasta}
        onFechaDesdeChange={setDesde}
        onFechaHastaChange={setHasta}
        accionPrincipal={{
          etiqueta: "Nuevo Ingreso (Ficha Completa)",
          icono: <UserPlus className="w-4 h-4" />,
          onClick: () => {
            setEdicionIngreso(null);
            setModalIngreso(true);
          },
        }}
        onActualizar={() => void cargar()}
        cargando={cargando}
        error={error}
        exito={exito}
        kpis={[
          {
            etiqueta: "Personal Activo",
            valor: String(empsFiltrados.length),
            subtitulo: "Fichas con esquema salarial",
            icono: <Users className="w-4 h-4" />,
          },
          {
            etiqueta: "Nómina Mensual Base",
            valor: formatearUsd(nominaMensualTotal),
            subtitulo: `Quincena est.: ${formatearUsd(nominaMensualTotal / 2)}`,
            tono: "acento",
            icono: <Banknote className="w-4 h-4" />,
          },
          {
            etiqueta: "Comisiones Pendientes",
            valor: formatearUsd(comPendTotal),
            subtitulo: "Escala Pasillo + Leads",
            tono: "ambar",
            icono: <DollarSign className="w-4 h-4" />,
          },
          {
            etiqueta: "Adelantos / Deudas",
            valor: formatearUsd(deudasTotal),
            subtitulo: "Saldo activo por descontar",
            tono: deudasTotal > 0 ? "rojo" : "verde",
            icono: <AlertTriangle className="w-4 h-4" />,
          },
        ]}
        tabs={[
          { id: "fichas", etiqueta: "Fichas de Empleados", icono: <Users className="w-3.5 h-3.5" />, contador: empsFiltrados.length },
          { id: "nomina", etiqueta: "Nómina Quincenal y Adelantos", icono: <Banknote className="w-3.5 h-3.5" /> },
          { id: "comisiones", etiqueta: "Comisiones (Pasillo vs. Leads)", icono: <DollarSign className="w-3.5 h-3.5" />, contador: comisiones.length },
        ]}
        tabActiva={tab}
        onTabChange={setTab}
      >
        {tab === "fichas" && (
          <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
            <div className="p-3.5 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-2">
              <div className="relative flex-1 min-w-[220px] max-w-sm">
                <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="Buscar empleado, cargo o cédula..."
                  className="w-full pl-9 pr-3 py-1.5 rounded-xl border border-neutral-300 text-xs"
                />
              </div>
              <Link
                href="/dashboard/usuarios"
                className="text-xs font-bold text-[#191818] hover:underline inline-flex items-center gap-1"
              >
                Administrar Accesos / Passkeys <ExternalLink className="w-3.5 h-3.5" />
              </Link>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold">
                  <tr>
                    <th className="px-3 py-2.5 text-left">Empleado</th>
                    <th className="px-3 py-2.5 text-left">Rol / Sede</th>
                    <th className="px-3 py-2.5 text-left">Ingreso / Egreso</th>
                    <th className="px-3 py-2.5 text-left">Esquema de Remuneración</th>
                    <th className="px-3 py-2.5 text-right">Deuda / Adelanto</th>
                    <th className="px-3 py-2.5 text-right">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {empsFiltrados.map((e) => (
                    <tr key={e.id} className="hover:bg-neutral-50/70">
                      <td className="px-3 py-2.5">
                        <p className="font-bold text-[#191818]">{e.usuario_nombre}</p>
                        <p className="text-[10px] text-neutral-500">{e.cedula || "S/C"} · {e.cargo}</p>
                      </td>
                      <td className="px-3 py-2.5">
                        <EstadoBadge estado={e.usuario_rol} variante="neutro" />
                        <span className="block text-[10px] text-neutral-500 mt-0.5">{e.sucursal}</span>
                      </td>
                      <td className="px-3 py-2.5 text-neutral-600">
                        <span>Ing: {e.fecha_ingreso || "—"}</span>
                        {e.fecha_egreso && (
                          <span className="block text-[10px] text-red-700 font-bold">Egr: {e.fecha_egreso}</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="font-black text-[#191818]">
                          {formatearUsd(e.salario_base_usd)}/mes
                        </span>
                        <span className="text-neutral-500"> · </span>
                        <span className="font-bold text-amber-800">
                          Pasillo {e.comision_pasillo_pct ?? 0}%
                        </span>
                        <span className="text-neutral-500"> · </span>
                        <span className="font-bold text-sky-800">
                          Leads {e.comision_leads_pct ?? 0}%
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right font-bold">
                        {(e.saldo_prestamos_adelantos_usd ?? 0) > 0 ? (
                          <span className="text-red-700">{formatearUsd(e.saldo_prestamos_adelantos_usd ?? 0)}</span>
                        ) : (
                          <span className="text-neutral-400">$0.00</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => setFichaUsuarioId(e.usuario_id)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#191818] text-white text-[11px] font-bold cursor-pointer"
                          >
                            <Eye className="w-3 h-3" /> Ver Ficha
                          </button>
                          <button
                            type="button"
                            onClick={() => abrirEdicion(e)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-neutral-300 text-neutral-700 hover:bg-neutral-50 text-[11px] font-bold cursor-pointer"
                          >
                            <Pencil className="w-3 h-3" /> Editar
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "nomina" && (
          <div className="bg-white rounded-2xl border border-neutral-200 p-6 shadow-sm flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1 max-w-xl">
              <h3 className="text-base font-black text-[#191818]">
                Nómina Quincenal, Calculadora de Prorrateos, Extras y Deudas
              </h3>
              <p className="text-xs text-neutral-600">
                Paga quincenas con cálculo automático de prorrateos por ingreso/salida, días extras, horas extras, faltas, descuento de adelantos, bloqueo de quincena pagada y descarga del Comprobante PDF con firma de recibido.
              </p>
            </div>
            <Link
              href="/dashboard/finanzas/nomina"
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm"
            >
              Abrir Panel Operativo de Nómina <ExternalLink className="w-4 h-4" />
            </Link>
          </div>
        )}

        {tab === "comisiones" && (
          <div className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
            <div className="p-3.5 border-b border-neutral-100 flex items-center justify-between">
              <h3 className="text-sm font-black text-[#191818]">
                Comisiones Calculadas Dinámicamente (Pasillo vs. Leads)
              </h3>
              <Link
                href="/dashboard/finanzas/comisiones"
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#E85A28] text-white text-xs font-bold"
              >
                Liquidar Comisiones <ExternalLink className="w-3.5 h-3.5" />
              </Link>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead className="bg-neutral-50 text-[10px] uppercase text-neutral-500 font-bold">
                  <tr>
                    <th className="px-3 py-2.5 text-left">Colaborador</th>
                    <th className="px-3 py-2.5 text-right">Ventas Pasillo</th>
                    <th className="px-3 py-2.5 text-right">Ventas Leads</th>
                    <th className="px-3 py-2.5 text-right">Escala Ficha</th>
                    <th className="px-3 py-2.5 text-right">Total Comisión</th>
                    <th className="px-3 py-2.5 text-right">Pendiente</th>
                    <th className="px-3 py-2.5 text-right">Estado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {comisiones.map((c) => (
                    <tr key={c.usuario_id} className="hover:bg-neutral-50/70">
                      <td className="px-3 py-2 font-bold text-[#191818]">
                        {c.nombre} <span className="text-[10px] text-neutral-500 font-normal">({c.rol})</span>
                      </td>
                      <td className="px-3 py-2 text-right">{formatearUsd(c.ventas_pasillo_usd ?? 0)}</td>
                      <td className="px-3 py-2 text-right">{formatearUsd(c.ventas_leads_usd ?? 0)}</td>
                      <td className="px-3 py-2 text-right text-[11px]">
                        <span className="text-amber-800 font-bold">P:{c.comision_pasillo_pct ?? 0}%</span> /{" "}
                        <span className="text-sky-800 font-bold">L:{c.comision_leads_pct ?? 0}%</span>
                      </td>
                      <td className="px-3 py-2 text-right font-black text-[#191818]">
                        {formatearUsd(c.total_comision_usd)}
                      </td>
                      <td className="px-3 py-2 text-right font-bold text-[#E85A28]">
                        {formatearUsd(c.monto_pendiente_usd)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <EstadoBadge estado={c.estado_comision} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </ModulePanelLayout>

      <ModalNuevoIngresoPersonal
        abierto={modalIngreso}
        inicial={edicionIngreso}
        alCerrar={() => setModalIngreso(false)}
        alGuardar={() => {
          setExito("Ficha de empleado guardada correctamente.");
          void cargar();
        }}
      />
      <ModalFichaEmpleado
        usuarioId={fichaUsuarioId}
        alCerrar={() => setFichaUsuarioId(null)}
        alEditar={(datos) => {
          setFichaUsuarioId(null);
          setEdicionIngreso(datos);
          setModalIngreso(true);
        }}
      />
    </>
  );
}
