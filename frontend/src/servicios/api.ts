import { extraerMensajeError, limpiarPayloadFormulario } from "@/lib/api";
import { notificarCambioLocal } from "@/lib/autoSync";
import type { RolUsuario } from "@/tipos/dominio";

export { extraerMensajeError, limpiarPayloadFormulario };

const CLAVE_TOKEN = "tekio_admin_token";
export const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export function fechaHoyCaracas(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Caracas",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export class ErrorApi extends Error {
  readonly estado: number;

  constructor(mensaje: string, estado: number) {
    super(mensaje);
    this.name = "ErrorApi";
    this.estado = estado;
  }
}

export function obtenerToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(CLAVE_TOKEN);
  } catch {
    return null;
  }
}

export function guardarToken(token: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (token) {
      window.localStorage.setItem(CLAVE_TOKEN, token);
    } else {
      window.localStorage.removeItem(CLAVE_TOKEN);
    }
  } catch {
    // Ignorar errores de almacenamiento privado
  }
}

export function esRolAdministrativo(rol: RolUsuario): boolean {
  return rol === "DIRECCION" || rol === "ADMINISTRACION";
}

export function puedeGestionarCatalogo(rol: RolUsuario): boolean {
  return (
    rol === "DIRECCION" ||
    rol === "ADMINISTRACION" ||
    rol === "LOGISTICA" ||
    rol === "LIDER"
  );
}

export function puedeVerCostos(rol: RolUsuario): boolean {
  return rol !== "ENCARGADO" && rol !== "ASESORA" && rol !== "TECNICO";
}

export function normalizarSkuCliente(valor: string): string {
  return valor.trim().replace(/\s+/g, "-").toUpperCase();
}

export async function solicitarApi<T>(
  ruta: string,
  opciones: RequestInit = {}
): Promise<T> {
  const token = obtenerToken();
  const cabeceras = new Headers(opciones.headers);
  cabeceras.set("Accept", "application/json");
  if (opciones.body && !cabeceras.has("Content-Type")) {
    cabeceras.set("Content-Type", "application/json");
  }
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }

  const metodo = (opciones.method || "GET").toUpperCase();
  if (metodo === "GET") {
    if (!cabeceras.has("Cache-Control")) {
      cabeceras.set("Cache-Control", "no-cache");
    }
    if (!cabeceras.has("Pragma")) {
      cabeceras.set("Pragma", "no-cache");
    }
  }

  let respuesta: Response;
  try {
    respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
      ...opciones,
      cache: opciones.cache ?? (metodo === "GET" ? "no-store" : undefined),
      headers: cabeceras,
    });
  } catch {
    throw new ErrorApi(
      "No se pudo conectar con el servidor. Verifica que la API de FastAPI esté activa.",
      0
    );
  }

  const cuerpo = await respuesta.json().catch(() => null);

  if (!respuesta.ok) {
    if (respuesta.status === 401) {
      guardarToken(null);
    }
    const detalle = extraerMensajeError(
      cuerpo,
      `Error del servidor (HTTP ${respuesta.status}).`
    );
    throw new ErrorApi(detalle, respuesta.status);
  }

  const esPostSoloLectura =
    ruta.includes("/simular") ||
    ruta.includes("/preview") ||
    ruta.includes("/calcular") ||
    ruta.includes("/validar") ||
    ruta.includes("/exportar") ||
    ruta.includes("/escaner-sesion");

  if (
    (metodo === "POST" ||
      metodo === "PUT" ||
      metodo === "PATCH" ||
      metodo === "DELETE") &&
    !ruta.startsWith("/api/auth") &&
    !esPostSoloLectura
  ) {
    notificarCambioLocal(ruta, metodo);
  }

  return cuerpo as T;
}

export async function subirArchivoApi<T>(
  ruta: string,
  formulario: FormData
): Promise<T> {
  const token = obtenerToken();
  const cabeceras = new Headers();
  cabeceras.set("Accept", "application/json");
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }

  let respuesta: Response;
  try {
    respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
      method: "POST",
      headers: cabeceras,
      body: formulario,
    });
  } catch {
    throw new ErrorApi(
      "No se pudo conectar con el servidor para validar el archivo.",
      0
    );
  }

  const cuerpo = await respuesta.json().catch(() => null);
  if (!respuesta.ok) {
    const detalle = extraerMensajeError(
      cuerpo,
      `Error del servidor (HTTP ${respuesta.status}).`
    );
    throw new ErrorApi(detalle, respuesta.status);
  }
  notificarCambioLocal(ruta, "POST");
  return cuerpo as T;
}

export async function descargarPdfApi(
  ruta: string,
  nombreArchivo: string
): Promise<void> {
  const token = obtenerToken();
  const cabeceras = new Headers();
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }
  const respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: cabeceras,
  });
  if (!respuesta.ok) {
    throw new ErrorApi("No se pudo descargar el PDF de la Nota de Entrega.", respuesta.status);
  }
  const blob = await respuesta.blob();
  const url = window.URL.createObjectURL(blob);
  const enlace = document.createElement("a");
  enlace.href = url;
  enlace.download = nombreArchivo;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  window.URL.revokeObjectURL(url);
}

export async function abrirPdfEnPestanaApi(ruta: string): Promise<void> {
  const token = obtenerToken();
  const cabeceras = new Headers();
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }
  const respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: cabeceras,
  });
  if (!respuesta.ok) {
    throw new ErrorApi(
      "No se pudo abrir el PDF de la Nota de Entrega.",
      respuesta.status
    );
  }
  const blob = await respuesta.blob();
  const url = window.URL.createObjectURL(blob);
  const ventana = window.open(url, "_blank", "noopener,noreferrer");
  if (!ventana) {
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.target = "_blank";
    enlace.rel = "noopener noreferrer";
    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();
  }
  setTimeout(() => window.URL.revokeObjectURL(url), 60000);
}

export function formatearUsd(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return `$${valor.toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatearBs(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return `Bs ${valor.toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatearPorcentaje(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return `${valor.toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}%`;
}

const CONECTORES_SKU = new Set([
  "DE",
  "DEL",
  "LA",
  "LAS",
  "EL",
  "LOS",
  "PARA",
  "CON",
  "EN",
  "Y",
]);

const PREFIJOS_CAT_SKU: Record<string, string> = {
  RAM: "RAM",
  MEMORIA: "RAM",
  "MEMORIA RAM": "RAM",
  SSD: "SSD",
  DISCO: "SSD",
  ALMACENAMIENTO: "SSD",
  CARG: "CARG",
  CARGADOR: "CARG",
  CARGADORES: "CARG",
  ADAPTADOR: "CARG",
  BAT: "BAT",
  BATERIA: "BAT",
  BATERIAS: "BAT",
  ACC: "ACC",
  ACCESORIO: "ACC",
  ACCESORIOS: "ACC",
  REP: "REP",
  REPUESTO: "REP",
  REPUESTOS: "REP",
  TEC: "TEC",
  TECLADO: "TEC",
  PANT: "PANT",
  PANTALLA: "PANT",
};

const CATS_GENERICAS_SKU = new Set([
  "",
  "GENERAL",
  "COMPONENTE",
  "COMPONENTES",
  "OTRO",
  "OTROS",
]);

export function generarSkuDesdeDescripcionCliente(
  descripcion: string,
  categoria?: string | null,
  maxLen = 32
): string {
  const limpiar = (s: string) =>
    s
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toUpperCase();

  let tokens = limpiar(descripcion || "")
    .replace(/[^A-Z0-9]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter((t) => t && !CONECTORES_SKU.has(t));

  let prefijo: string | null = null;
  if (categoria) {
    const normCat = limpiar(categoria)
      .replace(/[^A-Z0-9 ]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (!CATS_GENERICAS_SKU.has(normCat)) {
      prefijo =
        PREFIJOS_CAT_SKU[normCat] ||
        PREFIJOS_CAT_SKU[normCat.split(" ")[0]] ||
        normCat.split(" ")[0].slice(0, 6);
    }
  }

  if (tokens.length >= 2 && tokens[0] === "MEMORIA" && tokens[1] === "RAM") {
    tokens = tokens.slice(1);
    if (!prefijo) prefijo = "RAM";
  } else if (tokens.length > 0) {
    if (tokens[0] === "BATERIA" || tokens[0] === "BATERIAS") {
      tokens = ["BAT", ...tokens.slice(1)];
      if (!prefijo) prefijo = "BAT";
    } else if (tokens[0] === "CARGADOR" || tokens[0] === "CARGADORES") {
      tokens = ["CARG", ...tokens.slice(1)];
      if (!prefijo) prefijo = "CARG";
    }
  }

  if (prefijo) {
    if (tokens.length === 0) {
      tokens = [prefijo];
    } else if (tokens[0] === prefijo) {
      // ok
    } else if (PREFIJOS_CAT_SKU[tokens[0]] === prefijo) {
      tokens[0] = prefijo;
    } else {
      tokens = [prefijo, ...tokens];
    }
  }

  if (tokens.length === 0) return "";
  let base = tokens.join("-").replace(/-{2,}/g, "-").replace(/^-+|-+$/g, "");
  if (base.length > maxLen) {
    base = base.slice(0, maxLen).replace(/-+$/g, "");
  }
  return base;
}

