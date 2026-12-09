"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Boxes,
  QrCode,
  RefreshCw,
  ScanBarcode,
  ShoppingCart,
  Smartphone,
  X,
} from "lucide-react";
import {
  EVENTO_ABRIR_MODAL_ESCANER,
  emitirEscaneoMovil,
} from "@/lib/escanerBus";
import { solicitarApi } from "@/servicios/api";

const CLAVE_ESCANER_ACTIVO = "tekio_escaner_pc_activo";

interface SesionEscanerPermanente {
  codigo: string;
  url_vincular: string;
  qr_svg: string;
  ultimo_evento_id: number;
  ultimo_serial: string;
}

export default function EscanerGlobalTopbar() {
  const router = useRouter();
  const [sesion, setSesion] = useState<SesionEscanerPermanente | null>(null);
  const [activo, setActivo] = useState<boolean>(false);
  const [modalAbierto, setModalAbierto] = useState(false);
  const [cargando, setCargando] = useState(false);
  const [serialPendienteToast, setSerialPendienteToast] = useState<string | null>(
    null
  );
  const ultimoEventoRef = useRef<number>(0);

  const cargarSesion = useCallback(async (regenerar = false) => {
    setCargando(true);
    try {
      const ruta = regenerar
        ? "/api/ventas/escaner-sesion?regenerar=true"
        : "/api/ventas/escaner-sesion/mi-sesion";
      const resp = await solicitarApi<SesionEscanerPermanente>(ruta, {
        method: regenerar ? "POST" : "GET",
      });
      ultimoEventoRef.current = resp.ultimo_evento_id || 0;
      setSesion(resp);
      setActivo(true);
      if (typeof window !== "undefined") {
        window.localStorage.setItem(CLAVE_ESCANER_ACTIVO, "1");
      }
    } catch {
      // Silencioso si el rol no tiene acceso
    } finally {
      setCargando(false);
    }
  }, []);

  // Reconexión automática al abrir el sistema si el usuario ya había vinculado su móvil
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.localStorage.getItem(CLAVE_ESCANER_ACTIVO) === "1") {
      void cargarSesion(false);
    }
    const abrir = () => {
      setModalAbierto(true);
      if (!sesion) void cargarSesion(false);
    };
    window.addEventListener(EVENTO_ABRIR_MODAL_ESCANER, abrir);
    return () => window.removeEventListener(EVENTO_ABRIR_MODAL_ESCANER, abrir);
  }, [cargarSesion, sesion]);

  // Escucha global en tiempo real mientras esté activo en esta PC
  useEffect(() => {
    if (!activo || !sesion?.codigo) return;
    const intervalo = setInterval(async () => {
      if (typeof document !== "undefined" && document.hidden) return;
      try {
        const est = await solicitarApi<{
          codigo: string;
          ultimo_evento_id: number;
          ultimo_serial: string;
        }>(`/api/ventas/escaner-sesion/${sesion.codigo}/estado`);
        if (
          est.ultimo_evento_id > ultimoEventoRef.current &&
          est.ultimo_serial
        ) {
          ultimoEventoRef.current = est.ultimo_evento_id;
          setModalAbierto(false);
          const consumido = emitirEscaneoMovil(est.ultimo_serial);
          if (!consumido) {
            setSerialPendienteToast(est.ultimo_serial);
          }
        }
      } catch {
        // Ignorar micro-cortes
      }
    }, 1800);
    return () => clearInterval(intervalo);
  }, [activo, sesion?.codigo]);

  const toggleActivo = () => {
    const nuevo = !activo;
    setActivo(nuevo);
    if (typeof window !== "undefined") {
      if (nuevo) window.localStorage.setItem(CLAVE_ESCANER_ACTIVO, "1");
      else window.localStorage.removeItem(CLAVE_ESCANER_ACTIVO);
    }
    if (nuevo && !sesion) {
      void cargarSesion(false);
    }
  };

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setModalAbierto(true);
          if (!sesion) void cargarSesion(false);
        }}
        title={
          activo && sesion
            ? `Escáner móvil permanente activo (${sesion.codigo}) · Funciona en todos los módulos`
            : "Vincular tu móvil como escáner QR permanente"
        }
        className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-bold transition-colors cursor-pointer ${
          activo && sesion
            ? "bg-emerald-50 border-emerald-300 text-emerald-800 hover:bg-emerald-100"
            : "bg-white/80 border-gray-200/80 text-gray-700 hover:border-[#E85A28]/50 hover:text-[#E85A28]"
        }`}
      >
        {activo && sesion ? (
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
        ) : (
          <QrCode className="w-3.5 h-3.5 text-[#E85A28]" />
        )}
        <span className="hidden md:inline">
          {activo && sesion ? `Escáner (${sesion.codigo})` : "Escáner QR"}
        </span>
      </button>

      {/* Toast flotante cuando se escanea desde una pantalla sin receptor directo */}
      {serialPendienteToast && (
        <div className="fixed bottom-5 right-5 z-[75] max-w-sm w-full bg-white rounded-2xl border-2 border-[#E85A28] shadow-2xl p-4 space-y-3">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2">
              <ScanBarcode className="w-5 h-5 text-[#E85A28] shrink-0" />
              <div>
                <p className="text-[11px] font-bold uppercase text-neutral-500">
                  Serial recibido desde móvil
                </p>
                <p className="font-mono text-sm font-black text-[#191818]">
                  {serialPendienteToast}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setSerialPendienteToast(null)}
              className="p-1 rounded-lg text-neutral-400 hover:bg-neutral-100 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => {
                const sn = serialPendienteToast;
                setSerialPendienteToast(null);
                router.push(`/dashboard/ventas/nueva?serial=${encodeURIComponent(sn)}`);
              }}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#E85A28] text-white text-xs font-bold cursor-pointer"
            >
              <ShoppingCart className="w-3.5 h-3.5" />
              Cargar en Ventas
            </button>
            <button
              type="button"
              onClick={() => {
                const sn = serialPendienteToast;
                setSerialPendienteToast(null);
                router.push(`/dashboard/logistica/inventario?serial=${encodeURIComponent(sn)}`);
              }}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-neutral-300 bg-[#F6F6F6] text-[#191818] text-xs font-bold cursor-pointer"
            >
              <Boxes className="w-3.5 h-3.5" />
              Inventario
            </button>
            <button
              type="button"
              onClick={() => {
                const sn = serialPendienteToast;
                setSerialPendienteToast(null);
                router.push(`/dashboard/logistica/trazabilidad?serial=${encodeURIComponent(sn)}`);
              }}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-[#191818] text-xs font-bold cursor-pointer"
            >
              Trazabilidad
            </button>
          </div>
        </div>
      )}

      {/* Modal global del Escáner QR permanente */}
      {modalAbierto && (
        <div className="fixed inset-0 z-[70] bg-black/55 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-neutral-200 space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-black text-[#191818] flex items-center gap-2">
                  <Smartphone className="w-5 h-5 text-[#E85A28]" />
                  Escáner QR Permanente (Móvil → Windows)
                </h3>
                <p className="text-xs text-neutral-500 mt-0.5">
                  Vincula tu teléfono <strong>una sola vez</strong> y úsalo en Ventas, Recepción, Inventario, Preparaciones y Trazabilidad.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalAbierto(false)}
                className="p-1.5 rounded-lg text-neutral-400 hover:bg-neutral-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {cargando || !sesion ? (
              <div className="h-52 rounded-2xl bg-neutral-100 animate-pulse" />
            ) : (
              <div className="flex flex-col items-center justify-center p-4 rounded-2xl bg-[#F6F6F6] border border-neutral-200 space-y-2">
                <div
                  className="bg-white p-3 rounded-xl border border-neutral-200 shadow-xs"
                  dangerouslySetInnerHTML={{ __html: sesion.qr_svg }}
                />
                <span className="font-mono text-xs font-black text-[#191818] tracking-wider">
                  TU CÓDIGO PERMANENTE: {sesion.codigo}
                </span>
              </div>
            )}

            <div className="rounded-xl bg-emerald-50/70 border border-emerald-200 p-3 text-xs text-emerald-950 space-y-1">
              <p className="font-bold">Cómo dejarlo instalado en tu móvil:</p>
              <ol className="list-decimal list-inside space-y-0.5 text-[11px]">
                <li>Escanea este QR con la cámara de tu teléfono.</li>
                <li>
                  En el navegador del teléfono toca <strong>&quot;Agregar a pantalla de inicio&quot;</strong> para tener el ícono siempre a mano.
                </li>
                <li>
                  Tu PC recordará esta vinculación automáticamente cada vez que abras Tekio.
                </li>
              </ol>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={toggleActivo}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer border ${
                    activo
                      ? "bg-emerald-100 border-emerald-300 text-emerald-800"
                      : "bg-neutral-100 border-neutral-300 text-neutral-600"
                  }`}
                >
                  {activo ? "Escucha activa en esta PC" : "Escucha pausada"}
                </button>
                <button
                  type="button"
                  onClick={() => void cargarSesion(true)}
                  disabled={cargando}
                  title="Generar un código nuevo para desvincular teléfonos anteriores"
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border border-neutral-200 text-xs font-semibold text-neutral-600 hover:bg-neutral-100 cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  Regenerar
                </button>
              </div>
              <button
                type="button"
                onClick={() => setModalAbierto(false)}
                className="px-4 py-2 rounded-xl bg-[#191818] text-white text-xs font-bold cursor-pointer"
              >
                Listo
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
