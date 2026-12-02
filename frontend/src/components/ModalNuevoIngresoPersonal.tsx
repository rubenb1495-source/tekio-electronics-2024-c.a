"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Banknote,
  KeyRound,
  Save,
  UserPlus,
  X,
} from "lucide-react";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { RolUsuario, Sucursal } from "@/tipos/dominio";

export interface DatosInicialesIngreso {
  usuario_id?: number;
  nombre?: string;
  cedula?: string;
  telefono?: string;
  rol?: string;
  modalidad?: "PRESENCIAL" | "ONLINE";
  sucursal_id?: number | null;
  tiene_acceso?: boolean;
  username?: string;
  correo?: string;
  cargo?: string;
  categoria_laboral?: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  horas_jornada_diaria?: number;
  salario_base_usd?: number;
  bono_cestaticket_usd?: number;
  esquema_comision?: string;
  porcentaje_comision?: number;
  comision_pasillo_pct?: number;
  comision_leads_pct?: number;
  datos_bancarios?: string;
  notas_laborales?: string;
}

const ROLES: RolUsuario[] = [
  "ASESORA",
  "TECNICO",
  "ENCARGADO",
  "LIDER",
  "LIDER_VENTAS",
  "LOGISTICA",
  "ADMINISTRACION",
  "DIRECCION",
];

const CATEGORIAS = [
  { val: "ASESOR", label: "Asesor / Ventas / Técnico" },
  { val: "LIDER_ENCARGADO", label: "Líder / Encargado de Tienda" },
  { val: "ADMINISTRADORA", label: "Administración" },
  { val: "CHOFER_MENSAJERO", label: "Chofer / Mensajero / Logística" },
  { val: "ACCIONISTA", label: "Dirección / Accionista" },
];

function sugerirComisionPorRol(rol: string): { esquema: string; pct: string; cat: string } {
  const r = rol.toUpperCase();
  if (r === "ASESORA") return { esquema: "Comisión Asesora por Ventas (2% sobre ventas)", pct: "2", cat: "ASESOR" };
  if (r === "TECNICO") return { esquema: "Comisión Servicio Técnico (50% mano de obra)", pct: "50", cat: "ASESOR" };
  if (r === "ENCARGADO" || r === "LIDER" || r === "LIDER_VENTAS") {
    return { esquema: "Comisión Supervisión / Tienda (1%)", pct: "1", cat: "LIDER_ENCARGADO" };
  }
  if (r === "ADMINISTRACION") return { esquema: "Sin esquema de comisiones (Sueldo fijo)", pct: "0", cat: "ADMINISTRADORA" };
  if (r === "DIRECCION") return { esquema: "Sin esquema de comisiones (Dirección)", pct: "0", cat: "ACCIONISTA" };
  if (r === "LOGISTICA") return { esquema: "Sin esquema de comisiones (Sueldo fijo)", pct: "0", cat: "CHOFER_MENSAJERO" };
  return { esquema: "Sin esquema de comisiones (Sueldo fijo)", pct: "0", cat: "ASESOR" };
}

export default function ModalNuevoIngresoPersonal({
  abierto,
  alCerrar,
  alGuardar,
  inicial,
}: {
  abierto: boolean;
  alCerrar: () => void;
  alGuardar: (usuarioId: number) => void;
  inicial?: DatosInicialesIngreso | null;
}) {
  const hoy = fechaHoyCaracas();
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [nombre, setNombre] = useState("");
  const [cedula, setCedula] = useState("");
  const [telefono, setTelefono] = useState("");
  const [rol, setRol] = useState<string>("ASESORA");
  const [modalidad, setModalidad] = useState<"PRESENCIAL" | "ONLINE">("PRESENCIAL");
  const [sucursalId, setSucursalId] = useState("");
  const [cargo, setCargo] = useState("Asesora Comercial");
  const [categoriaLaboral, setCategoriaLaboral] = useState("ASESOR");
  const [fechaIngreso, setFechaIngreso] = useState(hoy);
  const [fechaEgreso, setFechaEgreso] = useState("");
  const [horasJornada, setHorasJornada] = useState("8");
  const [salarioBase, setSalarioBase] = useState("200");
  const [bono, setBono] = useState("0");
  const [esquemaComision, setEsquemaComision] = useState("Pasillo 1% · Leads 8%");
  const [porcentajeComision, setPorcentajeComision] = useState("1");
  const [comisionPasilloPct, setComisionPasilloPct] = useState("1");
  const [comisionLeadsPct, setComisionLeadsPct] = useState("8");
  const [datosBancarios, setDatosBancarios] = useState("");
  const [notasLaborales, setNotasLaborales] = useState("");

  const [tieneAcceso, setTieneAcceso] = useState(false);
  const [correo, setCorreo] = useState("");
  const [username, setUsername] = useState("");
  const [clave, setClave] = useState("");

  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    solicitarApi<Sucursal[]>("/api/sucursales")
      .then(setSucursales)
      .catch(() => {});

    if (inicial) {
      setNombre(inicial.nombre || "");
      setCedula(inicial.cedula || "");
      setTelefono(inicial.telefono || "");
      setRol(inicial.rol || "ASESORA");
      setModalidad(inicial.modalidad || "PRESENCIAL");
      setSucursalId(inicial.sucursal_id ? String(inicial.sucursal_id) : "");
      setCargo(inicial.cargo || inicial.rol || "");
      setCategoriaLaboral(inicial.categoria_laboral || "ASESOR");
      setFechaIngreso(inicial.fecha_ingreso || hoy);
      setFechaEgreso(inicial.fecha_egreso || "");
      setHorasJornada(String(inicial.horas_jornada_diaria ?? 8));
      setSalarioBase(String(inicial.salario_base_usd ?? 0));
      setBono(String(inicial.bono_cestaticket_usd ?? 0));
      const sug = sugerirComisionPorRol(inicial.rol || "ASESORA");
      setEsquemaComision(inicial.esquema_comision || sug.esquema);
      setPorcentajeComision(
        inicial.porcentaje_comision !== undefined ? String(inicial.porcentaje_comision) : sug.pct
      );
      setComisionPasilloPct(String(inicial.comision_pasillo_pct ?? 0));
      setComisionLeadsPct(String(inicial.comision_leads_pct ?? 0));
      setDatosBancarios(inicial.datos_bancarios || "");
      setNotasLaborales(inicial.notas_laborales || "");
      setTieneAcceso(Boolean(inicial.tiene_acceso));
      setCorreo(inicial.correo || "");
      setUsername(inicial.username || "");
      setClave("");
    } else {
      setNombre("");
      setCedula("");
      setTelefono("");
      setRol("ASESORA");
      setModalidad("PRESENCIAL");
      setSucursalId("");
      setCargo("Asesora Comercial");
      setCategoriaLaboral("ASESOR");
      setFechaIngreso(hoy);
      setFechaEgreso("");
      setHorasJornada("8");
      setSalarioBase("200");
      setBono("0");
      setEsquemaComision("Pasillo 1% · Leads 8%");
      setPorcentajeComision("1");
      setComisionPasilloPct("1");
      setComisionLeadsPct("8");
      setDatosBancarios("");
      setNotasLaborales("");
      setTieneAcceso(false);
      setCorreo("");
      setUsername("");
      setClave("");
    }
    setError(null);
  }, [abierto, inicial, hoy]);

  if (!abierto) return null;

  const salNum = Math.max(0, Number(salarioBase) || 0);
  const bonoNum = Math.max(0, Number(bono) || 0);
  const totalQuincenal = (salNum + bonoNum) / 2;

  const cambiarRol = (nuevoRol: string) => {
    setRol(nuevoRol);
    const sug = sugerirComisionPorRol(nuevoRol);
    setEsquemaComision(sug.esquema);
    setPorcentajeComision(sug.pct);
    setCategoriaLaboral(sug.cat);
  };

  const manejarSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setGuardando(true);
    try {
      const resp = await solicitarApi<{ usuario_id: number }>("/api/finanzas/nomina/nuevo-ingreso", {
        method: "POST",
        body: JSON.stringify({
          usuario_id: inicial?.usuario_id ?? null,
          nombre: nombre.trim(),
          cedula: cedula.trim(),
          telefono: telefono.trim(),
          rol,
          modalidad,
          sucursal_id: sucursalId ? Number(sucursalId) : null,
          tiene_acceso: tieneAcceso,
          correo: correo.trim(),
          username: username.trim(),
          clave: clave.trim(),
          cargo: cargo.trim() || rol,
          categoria_laboral: categoriaLaboral,
          fecha_ingreso: fechaIngreso || hoy,
          fecha_egreso: fechaEgreso || null,
          horas_jornada_diaria: Math.max(1, Number(horasJornada) || 8),
          salario_base_usd: salNum,
          sueldo_base_usd: salNum,
          bono_cestaticket_usd: bonoNum,
          esquema_comision: esquemaComision.trim(),
          porcentaje_comision: Math.max(0, Number(porcentajeComision) || 0),
          comision_pasillo_pct: Math.max(0, Number(comisionPasilloPct) || 0),
          comision_leads_pct: Math.max(0, Number(comisionLeadsPct) || 0),
          datos_bancarios: datosBancarios.trim(),
          notas_laborales: notasLaborales.trim(),
        }),
      });
      alGuardar(resp.usuario_id);
      alCerrar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar el ingreso de personal.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-3xl max-h-[92vh] overflow-y-auto rounded-2xl bg-white border border-neutral-200 shadow-2xl">
        <div className="px-6 py-4 border-b border-neutral-100 flex items-center justify-between sticky top-0 bg-white z-10">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-xl bg-[#FDF0EB] text-[#E85A28] flex items-center justify-center">
              <UserPlus className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-black text-[#191818]">
                {inicial?.usuario_id
                  ? `Editar Ficha Integral · ${inicial.nombre}`
                  : "Nuevo Ingreso de Personal (Ficha Unificada)"}
              </h3>
              <p className="text-[11px] text-neutral-500">
                Registra en un solo paso datos personales, rol, sueldo, bonos, comisiones, banco y acceso.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg hover:bg-neutral-100 text-neutral-500 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={manejarSubmit} className="p-6 space-y-5 text-xs">
          {error && (
            <div className="flex items-start gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 font-semibold">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {/* 1. Datos Personales y Puesto */}
          <div className="space-y-3">
            <h4 className="text-[11px] font-black uppercase tracking-wider text-[#E85A28]">
              1. Datos Personales y Puesto
            </h4>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="sm:col-span-2">
                <label className="block font-bold mb-1">Nombre completo *</label>
                <input
                  type="text"
                  required
                  value={nombre}
                  onChange={(e) => setNombre(e.target.value)}
                  placeholder="Ej. María Pérez"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Cédula / RIF</label>
                <input
                  type="text"
                  value={cedula}
                  onChange={(e) => setCedula(e.target.value)}
                  placeholder="V-25123456"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-mono"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Teléfono / WhatsApp</label>
                <input
                  type="text"
                  value={telefono}
                  onChange={(e) => setTelefono(e.target.value)}
                  placeholder="0414-1234567"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Rol del Sistema *</label>
                <select
                  value={rol}
                  onChange={(e) => cambiarRol(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-bold"
                >
                  {ROLES.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold mb-1">Sucursal / Sede</label>
                <select
                  value={sucursalId}
                  onChange={(e) => setSucursalId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                >
                  <option value="">General / Todas</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold mb-1">Cargo / Título</label>
                <input
                  type="text"
                  value={cargo}
                  onChange={(e) => setCargo(e.target.value)}
                  placeholder="Ej. Asesora Comercial"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Categoría de Nómina</label>
                <select
                  value={categoriaLaboral}
                  onChange={(e) => setCategoriaLaboral(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                >
                  {CATEGORIAS.map((c) => (
                    <option key={c.val} value={c.val}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold mb-1">Fecha de Ingreso</label>
                <input
                  type="date"
                  value={fechaIngreso}
                  onChange={(e) => setFechaIngreso(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Fecha de Egreso (opcional)</label>
                <input
                  type="date"
                  value={fechaEgreso}
                  onChange={(e) => setFechaEgreso(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Horas Jornada Diaria</label>
                <input
                  type="number"
                  step="0.5"
                  min="1"
                  max="24"
                  value={horasJornada}
                  onChange={(e) => setHorasJornada(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white tabular-nums"
                />
              </div>
            </div>
          </div>

          {/* 2. Esquema de Remuneración: Sueldo + Doble Escala (Pasillo y Leads) */}
          <div className="p-4 rounded-2xl bg-[#F6F6F6] border border-neutral-200 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-[11px] font-black uppercase tracking-wider text-[#E85A28] flex items-center gap-1.5">
                <Banknote className="w-3.5 h-3.5" />
                2. Esquema de Remuneración (Sueldo, Pasillo, Leads y Banco)
              </h4>
              <span className="px-2.5 py-1 rounded-full bg-white border border-[#E85A28]/30 text-[11px] font-black text-[#191818] tabular-nums">
                Quincena: <strong className="text-[#E85A28]">{formatearUsd(totalQuincenal)}</strong> · Diario:{" "}
                <strong>{formatearUsd((salNum + bonoNum) / 30)}</strong>
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div>
                <label className="block font-bold mb-1">Sueldo Mensual (USD) *</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  value={salarioBase}
                  onChange={(e) => setSalarioBase(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-mono font-bold tabular-nums"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Bono / Cestaticket (USD)</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={bono}
                  onChange={(e) => setBono(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-mono font-bold tabular-nums"
                />
              </div>
              <div>
                <label className="block font-bold mb-1 text-amber-800">
                  % Comisión Pasillo {["ASESORA", "ENCARGADO", "LIDER_VENTAS", "LIDER"].includes(rol) ? "*" : "(opc.)"}
                </label>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  max="100"
                  required={["ASESORA", "ENCARGADO", "LIDER_VENTAS", "LIDER"].includes(rol)}
                  value={comisionPasilloPct}
                  onChange={(e) => setComisionPasilloPct(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-amber-300 bg-white font-mono font-bold tabular-nums"
                />
              </div>
              <div>
                <label className="block font-bold mb-1 text-sky-800">
                  % Comisión Leads {["ASESORA", "ENCARGADO", "LIDER_VENTAS", "LIDER"].includes(rol) ? "*" : "(opc.)"}
                </label>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  max="100"
                  required={["ASESORA", "ENCARGADO", "LIDER_VENTAS", "LIDER"].includes(rol)}
                  value={comisionLeadsPct}
                  onChange={(e) => setComisionLeadsPct(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-sky-300 bg-white font-mono font-bold tabular-nums"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block font-bold mb-1">Esquema de Comisiones</label>
                <input
                  type="text"
                  value={esquemaComision}
                  onChange={(e) => setEsquemaComision(e.target.value)}
                  placeholder="Ej. Comisión Asesora 2% sobre ventas"
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">Modalidad</label>
                <select
                  value={modalidad}
                  onChange={(e) => setModalidad(e.target.value as "PRESENCIAL" | "ONLINE")}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                >
                  <option value="PRESENCIAL">Presencial</option>
                  <option value="ONLINE">Online / Remoto</option>
                </select>
              </div>
              <div className="sm:col-span-3">
                <label className="block font-bold mb-1">Datos Bancarios / Pago Móvil / Zelle</label>
                <input
                  type="text"
                  value={datosBancarios}
                  onChange={(e) => setDatosBancarios(e.target.value)}
                  placeholder="Ej. Banesco PM 0414-1234567 · C.I. 25123456 · Cuenta 0134-..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
              <div className="sm:col-span-3">
                <label className="block font-bold mb-1">Notas / Condiciones del Ingreso</label>
                <input
                  type="text"
                  value={notasLaborales}
                  onChange={(e) => setNotasLaborales(e.target.value)}
                  placeholder="Horario, período de prueba, bonos especiales..."
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                />
              </div>
            </div>
          </div>

          {/* 3. Acceso al Sistema (Opcional) */}
          <div className="p-4 rounded-2xl border border-neutral-200 space-y-3">
            <label className="flex items-center justify-between gap-2 cursor-pointer">
              <span className="text-[11px] font-black uppercase tracking-wider text-[#191818] flex items-center gap-1.5">
                <KeyRound className="w-3.5 h-3.5 text-[#E85A28]" />
                3. Acceso al Sistema Tekio (Opcional)
              </span>
              <input
                type="checkbox"
                checked={tieneAcceso}
                onChange={(e) => setTieneAcceso(e.target.checked)}
                className="w-4 h-4 accent-[#E85A28]"
              />
            </label>
            {tieneAcceso && (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block font-bold mb-1">Correo electrónico</label>
                  <input
                    type="email"
                    value={correo}
                    onChange={(e) => setCorreo(e.target.value)}
                    placeholder="empleado@tekio.com"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block font-bold mb-1">Usuario (opcional)</label>
                  <input
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="Auto-generado si vacío"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block font-bold mb-1">
                    {inicial?.usuario_id ? "Nueva contraseña (opcional)" : "Contraseña *"}
                  </label>
                  <input
                    type="password"
                    required={!inicial?.usuario_id}
                    minLength={6}
                    value={clave}
                    onChange={(e) => setClave(e.target.value)}
                    placeholder="Mín. 6 caracteres"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white"
                  />
                </div>
              </div>
            )}
          </div>

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={alCerrar}
              className="px-4 py-2 rounded-xl border border-neutral-200 font-bold text-neutral-600 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] disabled:opacity-50 text-white font-black cursor-pointer"
            >
              <Save className="w-4 h-4" />
              {guardando ? "Guardando..." : "Guardar Ficha Completa"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
