"use client";

import { useEffect, useRef } from "react";

export const EVENTO_SYNC_GLOBAL = "tekio:datos-actualizados";
const CANAL_BROADCAST = "tekio_sync_canal_v1";
const CLAVE_STORAGE_PING = "tekio_sync_ping_v1";

export interface DetalleSyncGlobal {
  origen: "local" | "pestana" | "servidor";
  modulo: string;
  metodo?: string;
  version?: number;
  timestamp: number;
}

const ID_PESTANA =
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `tab-${Math.random().toString(36).slice(2)}-${Date.now()}`;

let canalCompartido: BroadcastChannel | null = null;
let puenteInicializado = false;
let ultimaVersionServidor = 0;
let ultimaHuellaServidor = "";

function obtenerCanal(): BroadcastChannel | null {
  if (typeof window === "undefined") return null;
  if (typeof BroadcastChannel === "undefined") return null;
  if (!canalCompartido) {
    try {
      canalCompartido = new BroadcastChannel(CANAL_BROADCAST);
    } catch {
      return null;
    }
  }
  return canalCompartido;
}

function extraerModuloDeRuta(ruta: string): string {
  const sinQuery = ruta.split("?")[0] || "";
  const partes = sinQuery
    .split("/")
    .filter((p) => Boolean(p) && p !== "api");
  if (partes.length === 0) return "sistema";
  if (partes.length >= 2 && !/^\d+$/.test(partes[1])) {
    return `${partes[0]}/${partes[1]}`;
  }
  return partes[0];
}

function despacharEventoLocal(detalle: DetalleSyncGlobal): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<DetalleSyncGlobal>(EVENTO_SYNC_GLOBAL, { detail: detalle })
  );
}

/**
 * Inicializa los receptores entre pestañas del mismo navegador (BroadcastChannel + storage).
 * Es idempotente y segura llamarla desde el layout principal.
 */
export function inicializarPuenteSync(): () => void {
  if (typeof window === "undefined" || puenteInicializado) {
    return () => {};
  }
  puenteInicializado = true;

  const canal = obtenerCanal();
  const manejarMensajeCanal = (ev: MessageEvent) => {
    const data = ev.data as (DetalleSyncGlobal & { emisor?: string }) | null;
    if (!data || data.emisor === ID_PESTANA) return;
    despacharEventoLocal({
      origen: "pestana",
      modulo: data.modulo || "sistema",
      metodo: data.metodo,
      version: data.version,
      timestamp: data.timestamp || Date.now(),
    });
  };
  if (canal) {
    canal.addEventListener("message", manejarMensajeCanal);
  }

  const manejarStorage = (ev: StorageEvent) => {
    if (ev.key !== CLAVE_STORAGE_PING || !ev.newValue) return;
    try {
      const data = JSON.parse(ev.newValue) as DetalleSyncGlobal & { emisor?: string };
      if (!data || data.emisor === ID_PESTANA) return;
      despacharEventoLocal({
        origen: "pestana",
        modulo: data.modulo || "sistema",
        metodo: data.metodo,
        version: data.version,
        timestamp: data.timestamp || Date.now(),
      });
    } catch {
      // Ignorar payload inválido
    }
  };
  window.addEventListener("storage", manejarStorage);

  return () => {
    puenteInicializado = false;
    if (canal) {
      canal.removeEventListener("message", manejarMensajeCanal);
    }
    window.removeEventListener("storage", manejarStorage);
  };
}

/**
 * Emite una notificación automática cuando cualquier módulo realiza una escritura
 * (POST / PUT / PATCH / DELETE) exitosa. Sincroniza la pestaña actual y todas las
 * demás pestañas abiertas sin recargar la página.
 */
export function notificarCambioLocal(ruta: string, metodo: string): void {
  if (typeof window === "undefined") return;
  const modulo = extraerModuloDeRuta(ruta);
  const detalle: DetalleSyncGlobal = {
    origen: "local",
    modulo,
    metodo: metodo.toUpperCase(),
    timestamp: Date.now(),
  };

  despacharEventoLocal(detalle);

  const payloadExterno = { ...detalle, emisor: ID_PESTANA };
  const canal = obtenerCanal();
  if (canal) {
    try {
      canal.postMessage(payloadExterno);
    } catch {
      // Ignorar errores de canal cerrado
    }
  }
  try {
    window.localStorage.setItem(CLAVE_STORAGE_PING, JSON.stringify(payloadExterno));
  } catch {
    // Ignorar errores en modo privado
  }
}

/**
 * Registra una nueva versión y/o huella reportada por el servidor (/api/sistema/sync-version).
 * Si la versión aumentó o cambió la huella de BD respecto a la última conocida, dispara el
 * auto-refresco en el módulo activo (útil para cambios hechos desde otra PC, teléfono, sucursal o BD).
 */
export function procesarVersionServidor(
  version: number,
  ultimoModulo: string,
  huella = ""
): boolean {
  const versionValida = Number.isFinite(version) && version > 0;
  const huellaValida = typeof huella === "string" && huella.length > 0;
  if (!versionValida && !huellaValida) return false;

  if (ultimaVersionServidor === 0 && !ultimaHuellaServidor) {
    if (versionValida) ultimaVersionServidor = version;
    if (huellaValida) ultimaHuellaServidor = huella;
    return false;
  }

  let cambio = false;
  if (versionValida && version > ultimaVersionServidor) {
    ultimaVersionServidor = version;
    cambio = true;
  }
  if (huellaValida && huella !== ultimaHuellaServidor) {
    ultimaHuellaServidor = huella;
    cambio = true;
  }

  if (cambio) {
    despacharEventoLocal({
      origen: "servidor",
      modulo: ultimoModulo || "sistema",
      version: versionValida ? version : ultimaVersionServidor,
      timestamp: Date.now(),
    });
    return true;
  }
  return false;
}

export interface OpcionesAutoRefresco {
  /** Si es true, pausa el auto-refresco (ej. mientras un modal crítico está abierto). */
  deshabilitado?: boolean;
  /** Milisegundos de debounce para agrupar múltiples escrituras seguidas. */
  debounceMs?: number;
  /** Si se indica, solo refresca cuando el cambio pertenezca a alguno de estos prefijos de módulo. */
  modulos?: string[];
  /** Si es true, también refresca cuando la pestaña/app vuelve a estar visible o activa. */
  refrescarAlVolver?: boolean;
}

/**
 * Hook universal de sincronización automática sin reinicio de página.
 * Cada módulo pasa su función `cargarDatos` y se actualiza silenciosamente en segundo plano
 * ante cualquier traslado, venta, ajuste o movimiento en cualquier módulo o dispositivo.
 */
export function usarAutoRefresco(
  refrescar: (() => void | Promise<unknown>) | undefined,
  opciones: OpcionesAutoRefresco = {}
): void {
  const {
    deshabilitado = false,
    debounceMs = 350,
    modulos,
    refrescarAlVolver = true,
  } = opciones;

  const callbackRef = useRef(refrescar);
  callbackRef.current = refrescar;

  const enVueloRef = useRef(false);
  const reintentarAlTerminarRef = useRef(false);
  const pendienteAlVolverRef = useRef(false);
  const ultimoRefrescoFocoRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const modulosKey = modulos ? modulos.join("|") : "";

  useEffect(() => {
    if (deshabilitado || typeof window === "undefined") return;

    const listaModulos = modulosKey ? modulosKey.split("|") : null;

    const ejecutar = () => {
      const fn = callbackRef.current;
      if (!fn) return;
      if (enVueloRef.current) {
        reintentarAlTerminarRef.current = true;
        return;
      }
      enVueloRef.current = true;
      reintentarAlTerminarRef.current = false;
      Promise.resolve(fn())
        .catch(() => {
          // El propio módulo maneja sus errores si corresponde
        })
        .finally(() => {
          enVueloRef.current = false;
          if (reintentarAlTerminarRef.current && document.visibilityState !== "hidden") {
            reintentarAlTerminarRef.current = false;
            programar();
          }
        });
    };

    const programar = () => {
      if (document.visibilityState === "hidden") {
        pendienteAlVolverRef.current = true;
        return;
      }
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        ejecutar();
      }, debounceMs);
    };

    const manejarEvento = (ev: Event) => {
      const custom = ev as CustomEvent<DetalleSyncGlobal>;
      const mod = custom.detail?.modulo || "";
      if (
        listaModulos &&
        mod &&
        mod !== "sistema" &&
        !listaModulos.some((pref) => mod.startsWith(pref))
      ) {
        return;
      }
      programar();
    };

    const dispararAlVolver = (forzar = false) => {
      if (document.visibilityState === "hidden") return;
      const ahora = Date.now();
      if (pendienteAlVolverRef.current) {
        pendienteAlVolverRef.current = false;
        ultimoRefrescoFocoRef.current = ahora;
        programar();
        return;
      }
      if ((refrescarAlVolver || forzar) && ahora - ultimoRefrescoFocoRef.current >= 2000) {
        ultimoRefrescoFocoRef.current = ahora;
        programar();
      }
    };

    const manejarVisibilidad = () => {
      if (document.visibilityState === "visible") {
        dispararAlVolver();
      }
    };

    const manejarFoco = () => {
      dispararAlVolver();
    };

    const manejarPageShow = (ev: PageTransitionEvent) => {
      if (ev.persisted) {
        dispararAlVolver(true);
      }
    };

    const manejarOnline = () => {
      dispararAlVolver(true);
    };

    window.addEventListener(EVENTO_SYNC_GLOBAL, manejarEvento);
    window.addEventListener("focus", manejarFoco);
    window.addEventListener("pageshow", manejarPageShow);
    window.addEventListener("online", manejarOnline);
    document.addEventListener("visibilitychange", manejarVisibilidad);

    return () => {
      window.removeEventListener(EVENTO_SYNC_GLOBAL, manejarEvento);
      window.removeEventListener("focus", manejarFoco);
      window.removeEventListener("pageshow", manejarPageShow);
      window.removeEventListener("online", manejarOnline);
      document.removeEventListener("visibilitychange", manejarVisibilidad);
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [deshabilitado, debounceMs, modulosKey, refrescarAlVolver]);
}
