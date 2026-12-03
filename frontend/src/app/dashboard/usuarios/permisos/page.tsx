"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Check,
  CheckSquare,
  Lock,
  RefreshCw,
  RotateCcw,
  Save,
  Shield,
  Square,
  Users,
} from "lucide-react";
import { EstadoBadge } from "@/components/ModulePanelLayout";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface PermisoCatalogoItem {
  clave: string;
  nombre: string;
  descripcion: string;
}

interface GrupoPermisos {
  grupo: string;
  titulo: string;
  permisos: PermisoCatalogoItem[];
}

interface UsuarioPermisosItem {
  id: number;
  nombre: string;
  username: string | null;
  correo: string | null;
  rol: string;
  sucursal: string;
  tiene_acceso_sistema: boolean;
  es_personalizado: boolean;
  es_cuenta_protegida: boolean;
  permisos_rol_defecto: string[];
  permisos_efectivos: string[];
}

export default function PaginaControlAccesos() {
  const [grupos, setGrupos] = useState<GrupoPermisos[]>([]);
  const [usuarios, setUsuarios] = useState<UsuarioPermisosItem[]>([]);
  const [seleccionadoId, setSeleccionadoId] = useState<number | null>(null);
  const [seleccionados, setSeleccionados] = useState<Set<string>>(new Set());
  const [cargando, setCargando] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [cat, usrs] = await Promise.all([
        solicitarApi<{ grupos: GrupoPermisos[] }>("/api/usuarios/permisos/catalogo"),
        solicitarApi<UsuarioPermisosItem[]>("/api/usuarios/permisos"),
      ]);
      setGrupos(cat.grupos ?? []);
      setUsuarios(usrs);
      if (usrs.length > 0) {
        setSeleccionadoId((prev) => {
          const existe = usrs.find((u) => u.id === prev);
          const activo = existe ?? usrs[0];
          setSeleccionados(new Set(activo.permisos_efectivos));
          return activo.id;
        });
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el control de accesos."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const usuarioActivo = usuarios.find((u) => u.id === seleccionadoId) ?? null;

  const seleccionarUsuario = (u: UsuarioPermisosItem) => {
    setSeleccionadoId(u.id);
    setSeleccionados(new Set(u.permisos_efectivos));
    setExito(null);
    setError(null);
  };

  const togglePermiso = (clave: string) => {
    if (usuarioActivo?.es_cuenta_protegida && clave === "usuarios_permisos") return;
    setSeleccionados((prev) => {
      const next = new Set(prev);
      if (next.has(clave)) {
        next.delete(clave);
      } else {
        next.add(clave);
      }
      return next;
    });
  };

  const marcarGrupo = (grupo: GrupoPermisos, marcar: boolean) => {
    setSeleccionados((prev) => {
      const next = new Set(prev);
      for (const p of grupo.permisos) {
        if (!marcar && usuarioActivo?.es_cuenta_protegida && p.clave === "usuarios_permisos") {
          continue;
        }
        if (marcar) next.add(p.clave);
        else next.delete(p.clave);
      }
      return next;
    });
  };

  const guardarPermisos = async () => {
    if (!usuarioActivo) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje: string; permisos_efectivos: string[] }>(
        `/api/usuarios/${usuarioActivo.id}/permisos`,
        {
          method: "PUT",
          body: JSON.stringify({
            permisos: Array.from(seleccionados),
            restaurar_defecto: false,
          }),
        }
      );
      setExito(res.mensaje);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron guardar los permisos.");
    } finally {
      setGuardando(false);
    }
  };

  const restaurarDefecto = async () => {
    if (!usuarioActivo) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje: string; permisos_efectivos: string[] }>(
        `/api/usuarios/${usuarioActivo.id}/permisos`,
        {
          method: "PUT",
          body: JSON.stringify({
            permisos: null,
            restaurar_defecto: true,
          }),
        }
      );
      setExito(res.mensaje);
      setSeleccionados(new Set(res.permisos_efectivos));
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron restaurar los permisos.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* Encabezado */}
      <div className="bg-white rounded-2xl border border-neutral-200 p-4 sm:p-5 shadow-sm flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-black text-[#191818] tracking-tight flex items-center gap-2">
            <Shield className="w-6 h-6 text-[#E85A28]" />
            Control de Accesos y Permisos por Usuario
          </h1>
          <p className="text-xs sm:text-sm text-neutral-500 mt-0.5">
            Marca o desmarca exactamente a qué módulos y acciones sensibles tiene acceso cada usuario activo (exclusivo Dirección).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            href="/dashboard/usuarios"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 hover:bg-neutral-50"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Volver a Usuarios
          </Link>
          <button
            type="button"
            onClick={() => void cargar()}
            className="p-2 rounded-xl border border-neutral-300 text-neutral-700 hover:bg-neutral-50 cursor-pointer"
          >
            <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm font-medium">
          {error}
        </div>
      )}
      {exito && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm font-bold flex items-center gap-2">
          <Check className="w-4 h-4" />
          {exito}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Lista lateral de usuarios con acceso al sistema */}
        <div className="lg:col-span-4 bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-neutral-100 flex items-center justify-between">
            <h2 className="text-xs font-black uppercase tracking-wider text-neutral-600 flex items-center gap-1.5">
              <Users className="w-4 h-4 text-[#E85A28]" />
              Usuarios con Acceso ({usuarios.length})
            </h2>
          </div>
          <div className="divide-y divide-neutral-100 max-h-[680px] overflow-y-auto">
            {usuarios.map((u) => {
              const activo = u.id === seleccionadoId;
              return (
                <button
                  key={u.id}
                  type="button"
                  onClick={() => seleccionarUsuario(u)}
                  className={`w-full text-left px-4 py-3 transition flex items-start justify-between gap-2 cursor-pointer ${
                    activo ? "bg-[#FDF0EB] border-l-4 border-[#E85A28]" : "hover:bg-neutral-50"
                  }`}
                >
                  <div className="min-w-0">
                    <p className="text-xs font-black text-[#191818] truncate">{u.nombre}</p>
                    <p className="text-[11px] text-neutral-500 truncate">
                      {u.rol} · {u.sucursal}
                    </p>
                  </div>
                  <EstadoBadge
                    estado={u.es_personalizado ? "Personalizado" : "Permisos del Rol"}
                    variante={u.es_personalizado ? "pendiente" : "neutro"}
                  />
                </button>
              );
            })}
          </div>
        </div>

        {/* Panel de Checkboxes por Grupo */}
        <div className="lg:col-span-8 space-y-4">
          {usuarioActivo ? (
            <>
              <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-sm flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-black text-[#191818]">{usuarioActivo.nombre}</h3>
                    <EstadoBadge estado={usuarioActivo.rol} variante="neutro" />
                    <EstadoBadge
                      estado={usuarioActivo.es_personalizado ? "Personalizado" : "Permisos del Rol"}
                      variante={usuarioActivo.es_personalizado ? "pendiente" : "ok"}
                    />
                  </div>
                  <p className="text-xs text-neutral-500 mt-0.5">
                    {seleccionados.size} permisos seleccionados · Sede: {usuarioActivo.sucursal}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void restaurarDefecto()}
                    disabled={guardando}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold text-neutral-700 cursor-pointer disabled:opacity-50"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Restaurar por defecto del rol
                  </button>
                  <button
                    type="button"
                    onClick={() => void guardarPermisos()}
                    disabled={guardando}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#d14e20] text-white text-xs font-bold shadow-sm cursor-pointer disabled:opacity-50"
                  >
                    <Save className="w-3.5 h-3.5" />
                    {guardando ? "Guardando..." : "Guardar Permisos"}
                  </button>
                </div>
              </div>

              {grupos.map((g) => (
                <div
                  key={g.grupo}
                  className="bg-white rounded-2xl border border-neutral-200 shadow-sm overflow-hidden"
                >
                  <div className="px-4 py-2.5 bg-neutral-50 border-b border-neutral-100 flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-xs font-black uppercase tracking-wider text-[#191818]">
                      {g.titulo}
                    </h4>
                    <div className="flex items-center gap-2 text-[11px]">
                      <button
                        type="button"
                        onClick={() => marcarGrupo(g, true)}
                        className="font-bold text-[#E85A28] hover:underline cursor-pointer"
                      >
                        Marcar todo
                      </button>
                      <span className="text-neutral-300">|</span>
                      <button
                        type="button"
                        onClick={() => marcarGrupo(g, false)}
                        className="font-semibold text-neutral-500 hover:underline cursor-pointer"
                      >
                        Desmarcar todo
                      </button>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 divide-y sm:divide-y-0 gap-2 p-3">
                    {g.permisos.map((p) => {
                      const marcado = seleccionados.has(p.clave);
                      const protegido =
                        usuarioActivo.es_cuenta_protegida && p.clave === "usuarios_permisos";
                      return (
                        <button
                          key={p.clave}
                          type="button"
                          onClick={() => togglePermiso(p.clave)}
                          disabled={protegido}
                          className={`text-left p-3 rounded-xl border transition flex items-start gap-2.5 cursor-pointer ${
                            marcado
                              ? "bg-[#FDF0EB]/70 border-[#E85A28]/40"
                              : "bg-white border-neutral-200 hover:bg-neutral-50"
                          } ${protegido ? "opacity-80 cursor-not-allowed" : ""}`}
                        >
                          {marcado ? (
                            <CheckSquare className="w-4 h-4 text-[#E85A28] shrink-0 mt-0.5" />
                          ) : (
                            <Square className="w-4 h-4 text-neutral-400 shrink-0 mt-0.5" />
                          )}
                          <div className="min-w-0">
                            <p className="text-xs font-bold text-[#191818] flex items-center gap-1.5">
                              {p.nombre}
                              {protegido && (
                                <Lock className="w-3 h-3 text-amber-600" aria-label="Protegido anti-bloqueo" />
                              )}
                            </p>
                            <p className="text-[11px] text-neutral-500 mt-0.5 leading-snug">
                              {p.descripcion}
                            </p>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </>
          ) : (
            <div className="p-10 text-center text-sm text-neutral-400 bg-white rounded-2xl border border-neutral-200">
              {cargando ? "Cargando usuarios..." : "Selecciona un usuario para gestionar sus permisos."}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
