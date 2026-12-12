"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  PackagePlus,
  Plus,
  Printer,
  ScanBarcode,
  ShieldCheck,
  Trash2,
  Truck,
  Upload,
  X,
} from "lucide-react";
import {
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  generarSkuDesdeDescripcionCliente,
  solicitarApi,
  subirArchivoApi,
} from "@/servicios/api";
import type { ArticuloCatalogo, CatalogoPaginado, Sucursal } from "@/tipos/dominio";
import type {
  EquipoInventario,
  GuiaResumen,
  ResultadoRecepcionGuia,
  Verificador,
} from "@/tipos/logistica";

import { usarAutoRefresco } from "@/lib/autoSync";
import { suscribirEscaneoMovil } from "@/lib/escanerBus";
type OrigenRecepcion = "COMPRA" | "TRASLADO_GUIA";
type ModoCarga = "UNO_A_UNO" | "MASIVA";
type CondicionLlegada = "EXCELENTE" | "BUENO" | "CON_DETALLES" | "CON_FALLA";
type EstadoInicialEquipo = "EN_REVISION" | "POR_PREPARAR" | "HOSPITAL" | "CEMENTERIO";

interface CompraPendienteRecepcion {
  id: number;
  numero_compra: string;
  origen: string;
  tipo_compra: string;
  proveedor: string;
  fecha: string;
  factura_orden: string;
  numero_guia: string;
  estado: string;
  equipos_recibidos: number;
  cantidad_esperada: number;
  descripcion_lote?: string;
  monto_mercancia_usd?: number;
  taxes_usd?: number;
  envio_miami_usd?: number;
  subtotal_miami_usd?: number;
  gastos_envio_venezuela_usd?: number;
  trackings: {
    id: number;
    numero_tracking: string;
    courier: string;
    estado: string;
  }[];
}

interface FilaEquipoEscaneado {
  uid: string;
  serial: string;
  generar_serial_provisional?: boolean;
  marca: string;
  modelo: string;
  procesador: string;
  articulo_id: string;
  ram: string;
  almacenamiento: string;
  condicion_llegada: CondicionLlegada;
  incluye_cargador: boolean;
  observaciones_llegada: string;
  estado_inicial: EstadoInicialEquipo;
  primer_costo_usd: string;
}

interface EquipoRecibidoEtiqueta {
  id: number;
  serial: string;
  marca?: string | null;
  modelo: string;
  serial_provisional?: boolean;
  especificaciones_verificadas?: boolean;
  version_etiqueta?: number;
}

interface UltimaRecepcionEtiquetas {
  compra_id: number;
  numero_compra: string;
  equipos: EquipoRecibidoEtiqueta[];
}

interface FilaComponenteRecepcion {
  uid: string;
  articulo_id: string;
  descripcion: string;
  categoria: string;
  sku: string;
  sku_manual: boolean;
  cantidad: string;
  costo_unitario_usd: string;
}

interface FilaPreviewMasiva {
  fila: number;
  tipo: "EQUIPO" | "COMPONENTE";
  valida: boolean;
  errores: string[];
  serial: string;
  sku?: string;
  sku_generado_auto?: boolean;
  sku_o_modelo: string;
  descripcion?: string;
  categoria?: string;
  articulo_id: number | null;
  ram: string;
  almacenamiento: string;
  condicion_llegada: CondicionLlegada;
  incluye_cargador: boolean;
  observaciones_llegada: string;
  estado_inicial: EstadoInicialEquipo;
  cantidad: number;
}

interface RespuestaPreviewMasiva {
  compra_id: number;
  numero_compra: string;
  total_filas: number;
  validas: number;
  con_errores: number;
  filas: FilaPreviewMasiva[];
}

function ContenidoRecepcionUnificada() {
  const searchParams = useSearchParams();
  const compraIdQuery = searchParams.get("compra_id") || "";

  // Selectores principales
  const [origen, setOrigen] = useState<OrigenRecepcion>("COMPRA");
  const [modoCarga, setModoCarga] = useState<ModoCarga>("UNO_A_UNO");

  // Catálogos y datos compartidos
  const [comprasPendientes, setComprasPendientes] = useState<CompraPendienteRecepcion[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [articulos, setArticulos] = useState<ArticuloCatalogo[]>([]);
  const [guias, setGuias] = useState<GuiaResumen[]>([]);
  const [verificadores, setVerificadores] = useState<Verificador[]>([]);
  const [instrumentosEnvio, setInstrumentosEnvio] = useState<
    { id: number; nombre: string; moneda: string; activo?: boolean }[]
  >([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Estado para Origen: COMPRA
  const [compraId, setCompraId] = useState<string>(compraIdQuery);
  const [sucursalDestinoId, setSucursalDestinoId] = useState<string>("");
  const [trackingId, setTrackingId] = useState<string>("");
  const [gastosEnvioVzla, setGastosEnvioVzla] = useState<string>("");
  const [instrumentoEnvioId, setInstrumentoEnvioId] = useState<string>("");
  const [referenciaEnvio, setReferenciaEnvio] = useState<string>("");
  const [notaEnvio, setNotaEnvio] = useState<string>("");
  const [registrandoEnvio, setRegistrandoEnvio] = useState(false);
  const [cerrarCompra, setCerrarCompra] = useState(false);

  // Modo 1: Uno a Uno (Escáner / Manual)
  const [inputEscaner, setInputEscaner] = useState("");
  const [modeloDefault, setModeloDefault] = useState("");
  const [procesadorDefault, setProcesadorDefault] = useState("");
  const [completarEnPreparacion, setCompletarEnPreparacion] = useState(true);
  const [ultimaRecepcion, setUltimaRecepcion] = useState<UltimaRecepcionEtiquetas | null>(null);
  const [equiposLista, setEquiposLista] = useState<FilaEquipoEscaneado[]>([]);
  const [componentesLista, setComponentesLista] = useState<FilaComponenteRecepcion[]>([]);
  const [procesandoCompra, setProcesandoCompra] = useState(false);
  const refEscanerCompra = useRef<HTMLInputElement>(null);

  // Lista práctica de equipos precargados de la compra seleccionada
  const [equiposCompraDb, setEquiposCompraDb] = useState<EquipoInventario[]>([]);
  const [cargandoEqCompra, setCargandoEqCompra] = useState(false);
  const [busquedaPrecargados, setBusquedaPrecargados] = useState("");
  const [filtroPrecargados, setFiltroPrecargados] = useState<"EN_TRANSITO" | "RECIBIDOS" | "TODOS">("EN_TRANSITO");

  // Modo 2: Carga Masiva (.xlsx / .csv)
  const [archivoMasivo, setArchivoMasivo] = useState<File | null>(null);
  const [previewMasiva, setPreviewMasiva] = useState<RespuestaPreviewMasiva | null>(null);
  const [analizandoMasiva, setAnalizandoMasiva] = useState(false);

  // Estado para Origen: TRASLADO_GUIA (flujo existente de Guías con Doble Verificación)
  const [guiaId, setGuiaId] = useState("");
  const [verificadorId, setVerificadorId] = useState("");
  const [fechaReal, setFechaReal] = useState(fechaHoyCaracas());
  const [inputSerialGuia, setInputSerialGuia] = useState("");
  const [serialesGuia, setSerialesGuia] = useState<string[]>([]);
  const [procesandoGuia, setProcesandoGuia] = useState(false);
  const [resultadoGuia, setResultadoGuia] = useState<ResultadoRecepcionGuia | null>(null);
  const refInputGuia = useRef<HTMLInputElement>(null);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respComp, respSuc, respArt, respGuias, respVerif, respInst] = await Promise.all([
        solicitarApi<CompraPendienteRecepcion[]>("/api/logistica/compras/pendientes-recepcion"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<CatalogoPaginado>("/api/catalogo?por_pagina=100"),
        solicitarApi<GuiaResumen[]>("/api/logistica/guias?estado=EN_TRANSITO"),
        solicitarApi<Verificador[]>("/api/logistica/verificadores"),
        solicitarApi<{ id: number; nombre: string; moneda: string; activo?: boolean }[]>(
          "/api/finanzas/instrumentos?solo_liquidos=true"
        ).catch(() => []),
      ]);
      setInstrumentosEnvio(
        Array.isArray(respInst) ? respInst.filter((i) => i.activo !== false) : []
      );
      const listaCompras = Array.isArray(respComp) ? respComp : [];
      const listaSuc = Array.isArray(respSuc) ? respSuc : [];
      const listaArt = Array.isArray(respArt?.elementos)
        ? respArt.elementos
        : Array.isArray(respArt)
          ? (respArt as unknown as ArticuloCatalogo[])
          : [];
      const listaGuias = Array.isArray(respGuias) ? respGuias : [];
      const listaVerif = Array.isArray(respVerif) ? respVerif : [];

      setComprasPendientes(listaCompras);
      const activas = listaSuc.filter((s) => s.estado === "ACTIVA");
      setSucursales(activas);
      setArticulos(listaArt);
      setGuias(listaGuias);
      setVerificadores(listaVerif);

      // Preseleccionar Depósito / Tekio Support (Taller)
      const deposito =
        activas.find((s) => s.tipo === "DEPOSITO_TALLER" || s.nombre.toLowerCase().includes("support")) ||
        activas[0];
      if (deposito) {
        setSucursalDestinoId((prev) => prev || String(deposito.id));
      }
      if (compraIdQuery) {
        setCompraId(compraIdQuery);
        setOrigen("COMPRA");
      } else if (listaCompras[0]) {
        setCompraId((prev) => prev || String(listaCompras[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la información de recepción."
      );
    } finally {
      setCargando(false);
    }
  }, [compraIdQuery]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const agregarEscaneoRef = useRef<(sn: string) => void>(() => {});
  useEffect(() => {
    return suscribirEscaneoMovil((sn) => {
      agregarEscaneoRef.current(sn);
    });
  }, []);

  const compraActual = useMemo(
    () => comprasPendientes.find((c) => String(c.id) === compraId) || null,
    [comprasPendientes, compraId]
  );

  const cargarEquiposCompra = useCallback(async (cId: string) => {
    if (!cId) {
      setEquiposCompraDb([]);
      return;
    }
    setCargandoEqCompra(true);
    try {
      const resp = await solicitarApi<{ equipos: EquipoInventario[] }>(
        `/api/compras/${cId}/equipos`
      );
      setEquiposCompraDb(resp.equipos || []);
    } catch {
      setEquiposCompraDb([]);
    } finally {
      setCargandoEqCompra(false);
    }
  }, []);

  useEffect(() => {
    void cargarEquiposCompra(compraId);
  }, [compraId, cargarEquiposCompra]);

  const serialesEnBandeja = useMemo(
    () => new Set(equiposLista.map((e) => e.serial.trim().toUpperCase())),
    [equiposLista]
  );

  const equiposPrecargadosFiltrados = useMemo(() => {
    const q = busquedaPrecargados.trim().toLowerCase();
    return equiposCompraDb.filter((e) => {
      if (filtroPrecargados === "EN_TRANSITO" && e.estado !== "EN_TRANSITO") return false;
      if (filtroPrecargados === "RECIBIDOS" && e.estado === "EN_TRANSITO") return false;
      if (!q) return true;
      return [
        e.serial,
        e.marca || "",
        e.modelo || "",
        e.procesador || "",
        e.ram_detectada || "",
        e.disco_detectado || "",
        e.configuracion || "",
        e.estado || "",
      ]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [equiposCompraDb, busquedaPrecargados, filtroPrecargados]);

  const totalEnTransitoCompra = useMemo(
    () => equiposCompraDb.filter((e) => e.estado === "EN_TRANSITO").length,
    [equiposCompraDb]
  );
  const totalYaRecibidosCompra = equiposCompraDb.length - totalEnTransitoCompra;

  const convertirPrecargadoAFila = (eq: EquipoInventario): FilaEquipoEscaneado => ({
    uid: `${Date.now()}-${eq.id}-${Math.random()}`,
    serial: (eq.serial || "").trim().toUpperCase(),
    generar_serial_provisional: false,
    marca: (eq.marca || "").trim(),
    modelo: (eq.modelo || modeloDefault || "").trim(),
    procesador: (eq.procesador || procesadorDefault || "").trim(),
    articulo_id: eq.articulo_id ? String(eq.articulo_id) : "",
    ram: (eq.ram_detectada || "").trim(),
    almacenamiento: (eq.disco_detectado || "").trim(),
    condicion_llegada: "BUENO",
    incluye_cargador: eq.incluye_cargador ?? true,
    observaciones_llegada: (eq.nota || "").trim(),
    estado_inicial: "POR_PREPARAR",
    primer_costo_usd:
      eq.costo_compra_usd !== undefined && Number(eq.costo_compra_usd) > 0
        ? String(eq.costo_compra_usd)
        : "",
  });

  const alternarPrecargadoEnBandeja = (eq: EquipoInventario) => {
    const sn = (eq.serial || "").trim().toUpperCase();
    if (!sn) return;
    setError(null);
    setEquiposLista((prev) => {
      if (prev.some((x) => x.serial.trim().toUpperCase() === sn)) {
        return prev.filter((x) => x.serial.trim().toUpperCase() !== sn);
      }
      return [...prev, convertirPrecargadoAFila(eq)];
    });
  };

  const cargarTodosFiltradosEnBandeja = () => {
    const candidatos = equiposPrecargadosFiltrados.filter(
      (e) =>
        e.estado === "EN_TRANSITO" &&
        !serialesEnBandeja.has((e.serial || "").trim().toUpperCase())
    );
    if (candidatos.length === 0) return;
    setError(null);
    setEquiposLista((prev) => [
      ...prev,
      ...candidatos.map((e) => convertirPrecargadoAFila(e)),
    ]);
  };

  const articulosComponentes = useMemo(
    () => articulos.filter((a) => a.tipo === "COMPONENTE" || a.tipo === "ACCESORIO"),
    [articulos]
  );

  const agregarEquipoEscaneado = (serialRaw: string) => {
    const sn = serialRaw.trim().replace(/\s+/g, "").toUpperCase();
    if (!sn) return;
    if (equiposLista.some((e) => e.serial === sn)) {
      setError(`El serial '${sn}' ya fue escaneado en esta sesión.`);
      setInputEscaner("");
      refEscanerCompra.current?.focus();
      return;
    }
    setError(null);
    const matchPre = equiposCompraDb.find(
      (e) => (e.serial || "").trim().toUpperCase() === sn
    );
    setEquiposLista((prev) => [
      ...prev,
      matchPre
        ? convertirPrecargadoAFila(matchPre)
        : {
            uid: `${Date.now()}-${Math.random()}`,
            serial: sn,
            generar_serial_provisional: false,
            marca: "",
            modelo: modeloDefault.trim(),
            procesador: procesadorDefault.trim(),
            articulo_id: "",
            ram: "",
            almacenamiento: "",
            condicion_llegada: "BUENO",
            incluye_cargador: true,
            observaciones_llegada: "",
            estado_inicial: "POR_PREPARAR",
            primer_costo_usd: "",
          },
    ]);
    setInputEscaner("");
    refEscanerCompra.current?.focus();
  };
  agregarEscaneoRef.current = agregarEquipoEscaneado;

  const agregarEquipoManual = () => {
    setEquiposLista((prev) => [
      ...prev,
      {
        uid: `${Date.now()}-${Math.random()}`,
        serial: "",
        generar_serial_provisional: false,
        marca: "",
        modelo: modeloDefault.trim(),
        procesador: procesadorDefault.trim(),
        articulo_id: "",
        ram: "",
        almacenamiento: "",
        condicion_llegada: "BUENO",
        incluye_cargador: true,
        observaciones_llegada: "",
        estado_inicial: "POR_PREPARAR",
        primer_costo_usd: "",
      },
    ]);
  };

  const agregarEquipoProvisional = () => {
    setEquiposLista((prev) => [
      ...prev,
      {
        uid: `${Date.now()}-${Math.random()}`,
        serial: "",
        generar_serial_provisional: true,
        marca: "",
        modelo: modeloDefault.trim(),
        procesador: procesadorDefault.trim(),
        articulo_id: "",
        ram: "",
        almacenamiento: "",
        condicion_llegada: "BUENO",
        incluye_cargador: true,
        observaciones_llegada: "Etiqueta física borrada / ilegible en recepción",
        estado_inicial: "POR_PREPARAR",
        primer_costo_usd: "",
      },
    ]);
  };

  const [tipoEtiquetaRec, setTipoEtiquetaRec] = useState<"recepcion" | "final">("recepcion");

  const imprimirEtiquetaEquipo = async (
    serial: string,
    formato: "termica" | "carta",
    tipo: "recepcion" | "final" = tipoEtiquetaRec
  ) => {
    try {
      await abrirPdfEnPestanaApi(
        `/api/inventario/equipos/${encodeURIComponent(serial)}/etiqueta-pdf?formato=${formato}&tipo=${tipo}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo abrir la etiqueta PDF."
      );
    }
  };

  const imprimirEtiquetasLote = async (
    cId: number,
    formato: "termica" | "carta",
    tipo: "recepcion" | "final" = tipoEtiquetaRec
  ) => {
    try {
      await abrirPdfEnPestanaApi(
        `/api/compras/${cId}/etiquetas-pdf?formato=${formato}&tipo=${tipo}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo abrir el lote de etiquetas PDF."
      );
    }
  };

  const registrarPagoEnvioParcial = async () => {
    setError(null);
    setExito(null);
    if (!compraId) {
      setError("Selecciona primero la compra.");
      return;
    }
    const montoNum = Number(gastosEnvioVzla || 0);
    if (!montoNum || montoNum <= 0) {
      setError("Ingresa un monto de envío parcial mayor a $0.00.");
      return;
    }
    if (!instrumentoEnvioId) {
      setError("Selecciona de qué Caja o Banco salió el pago del envío parcial.");
      return;
    }
    setRegistrandoEnvio(true);
    try {
      const resp = await solicitarApi<{
        numero_compra: string;
        monto_envio_registrado_usd: number;
        gastos_envio_venezuela_acumulado_usd: number;
        flete_unitario_prorrateado_usd: number;
        equipos_actualizados: number;
        instrumento: string | null;
      }>(`/api/logistica/compras/${compraId}/pago-envio-parcial`, {
        method: "POST",
        body: JSON.stringify({
          monto_usd: montoNum,
          instrumento_id: Number(instrumentoEnvioId),
          referencia: referenciaEnvio.trim(),
          nota: notaEnvio.trim(),
        }),
      });
      setExito(
        `Pago parcial de envío ${formatearUsd(resp.monto_envio_registrado_usd)} registrado (${resp.instrumento || "Caja/Banco"}). Envío acumulado en ${resp.numero_compra}: ${formatearUsd(resp.gastos_envio_venezuela_acumulado_usd)} · Flete prorrateado por equipo: ${formatearUsd(resp.flete_unitario_prorrateado_usd)} (${resp.equipos_actualizados} equipo(s) actualizados).`
      );
      setGastosEnvioVzla("");
      setReferenciaEnvio("");
      setNotaEnvio("");
      await cargarTodo();
      await cargarEquiposCompra(compraId);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago parcial del envío."
      );
    } finally {
      setRegistrandoEnvio(false);
    }
  };

  const confirmarRecepcionUnoAUno = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    if (!compraId) {
      setError("Selecciona una compra antes de confirmar la recepción.");
      return;
    }
    if (!sucursalDestinoId) {
      setError("Selecciona la sede destino.");
      return;
    }
    const eqValidos = equiposLista.filter(
      (eq) => Boolean(eq.generar_serial_provisional) || eq.serial.trim().length >= 2
    );
    const compValidos = componentesLista.filter(
      (c) =>
        (Boolean(c.articulo_id) || c.descripcion.trim().length >= 2) &&
        Number(c.cantidad) > 0
    );
    if (eqValidos.length === 0 && compValidos.length === 0) {
      setError("Escanea o agrega al menos un equipo serializado (o provisional) o un componente.");
      return;
    }

    setProcesandoCompra(true);
    try {
      const resp = await solicitarApi<{
        compra_id: number;
        numero_compra: string;
        estado_compra: string;
        equipos_recibidos: number;
        componentes_recibidos: number;
        sucursal_destino: string;
        equipos: EquipoRecibidoEtiqueta[];
      }>(`/api/compras/${compraId}/recepcion-confirmar`, {
        method: "POST",
        body: JSON.stringify({
          sucursal_destino_id: Number(sucursalDestinoId),
          tracking_id: trackingId ? Number(trackingId) : null,
          gastos_envio_venezuela_usd: gastosEnvioVzla.trim()
            ? Number(gastosEnvioVzla)
            : null,
          instrumento_envio_id:
            gastosEnvioVzla.trim() && Number(gastosEnvioVzla) > 0 && instrumentoEnvioId
              ? Number(instrumentoEnvioId)
              : null,
          referencia_envio: referenciaEnvio.trim(),
          nota_envio: notaEnvio.trim(),
          cerrar_compra: cerrarCompra,
          equipos: eqValidos.map((eq) => ({
            serial: eq.generar_serial_provisional ? "" : eq.serial.trim().replace(/\s+/g, "").toUpperCase(),
            generar_serial_provisional: Boolean(eq.generar_serial_provisional),
            marca: eq.marca.trim(),
            modelo: eq.modelo.trim(),
            procesador: eq.procesador.trim(),
            articulo_id: eq.articulo_id ? Number(eq.articulo_id) : null,
            ram: eq.ram.trim(),
            almacenamiento: eq.almacenamiento.trim(),
            especificaciones_verificadas: !completarEnPreparacion,
            condicion_llegada: eq.condicion_llegada,
            incluye_cargador: eq.incluye_cargador,
            observaciones_llegada: eq.observaciones_llegada.trim(),
            estado_inicial: eq.estado_inicial,
            primer_costo_usd: eq.primer_costo_usd.trim()
              ? Number(eq.primer_costo_usd)
              : null,
          })),
          componentes: compValidos.map((c) =>
            c.articulo_id
              ? {
                  articulo_id: Number(c.articulo_id),
                  cantidad: Number(c.cantidad),
                  costo_unitario_usd: Number(c.costo_unitario_usd || 0),
                }
              : {
                  articulo_id: null,
                  sku: c.sku_manual && c.sku.trim() ? c.sku.trim() : null,
                  descripcion: c.descripcion.trim(),
                  categoria: c.categoria || "REPUESTO",
                  cantidad: Number(c.cantidad),
                  costo_unitario_usd: Number(c.costo_unitario_usd || 0),
                }
          ),
        }),
      });
      setExito(
        `Compra ${resp.numero_compra} recibida (${resp.estado_compra}): ${resp.equipos_recibidos} equipo(s) y ${resp.componentes_recibidos} componente(s) ingresados en ${resp.sucursal_destino}.`
      );
      if (Array.isArray(resp.equipos) && resp.equipos.length > 0) {
        setUltimaRecepcion({
          compra_id: resp.compra_id,
          numero_compra: resp.numero_compra,
          equipos: resp.equipos,
        });
      }
      setEquiposLista([]);
      setComponentesLista([]);
      setGastosEnvioVzla("");
      setInstrumentoEnvioId("");
      setReferenciaEnvio("");
      setNotaEnvio("");
      setCerrarCompra(false);
      await cargarTodo();
      await cargarEquiposCompra(compraId);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la recepción de la compra."
      );
    } finally {
      setProcesandoCompra(false);
    }
  };

  const analizarArchivoMasivo = async (archivo: File) => {
    if (!compraId) {
      setError("Selecciona primero la compra que vas a recibir.");
      return;
    }
    setAnalizandoMasiva(true);
    setError(null);
    setExito(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      const resp = await subirArchivoApi<RespuestaPreviewMasiva>(
        `/api/logistica/compras/${compraId}/recibir/preview`,
        fd
      );
      setPreviewMasiva(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo validar el archivo masivo."
      );
    } finally {
      setAnalizandoMasiva(false);
    }
  };

  const confirmarRecepcionMasiva = async () => {
    if (!previewMasiva || !compraId || !sucursalDestinoId) return;
    const filasValidas = previewMasiva.filas.filter((f) => f.valida);
    if (filasValidas.length === 0) {
      setError("No hay filas válidas para confirmar.");
      return;
    }
    setProcesandoCompra(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{
        numero_compra: string;
        estado_compra: string;
        equipos_recibidos: number;
        componentes_recibidos: number;
        sucursal_destino: string;
      }>(`/api/logistica/compras/${compraId}/recibir/confirmar`, {
        method: "POST",
        body: JSON.stringify({
          sucursal_destino_id: Number(sucursalDestinoId),
          tracking_id: trackingId ? Number(trackingId) : null,
          cerrar_compra: cerrarCompra,
          equipos: filasValidas
            .filter((f) => f.tipo === "EQUIPO")
            .map((f) => ({
              serial: f.serial,
              modelo: f.sku_o_modelo,
              articulo_id: f.articulo_id,
              ram: f.ram,
              almacenamiento: f.almacenamiento,
              condicion_llegada: f.condicion_llegada,
              incluye_cargador: f.incluye_cargador,
              observaciones_llegada: f.observaciones_llegada,
              estado_inicial: f.estado_inicial,
            })),
          componentes: filasValidas
            .filter(
              (f) =>
                f.tipo === "COMPONENTE" &&
                (f.articulo_id !== null || Boolean((f.descripcion || f.sku_o_modelo || "").trim()))
            )
            .map((f) => ({
              articulo_id: f.articulo_id,
              sku: f.articulo_id === null ? (f.sku || null) : null,
              descripcion: f.articulo_id === null ? (f.descripcion || f.sku_o_modelo) : null,
              categoria: f.categoria || "REPUESTO",
              cantidad: f.cantidad,
              costo_unitario_usd: 0,
            })),
        }),
      });
      setExito(
        `Carga masiva confirmada en ${resp.numero_compra} (${resp.estado_compra}): ${resp.equipos_recibidos} equipo(s) y ${resp.componentes_recibidos} componente(s) en ${resp.sucursal_destino}.`
      );
      setPreviewMasiva(null);
      setArchivoMasivo(null);
      setCerrarCompra(false);
      await cargarTodo();
      await cargarEquiposCompra(compraId);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la carga masiva."
      );
    } finally {
      setProcesandoCompra(false);
    }
  };

  // Flujo existente de Guías (Doble Verificación)
  const agregarSerialGuia = (valor: string) => {
    const limpio = valor.trim().replace(/\s+/g, "").toUpperCase();
    if (!limpio) return;
    if (!serialesGuia.includes(limpio)) {
      setSerialesGuia((prev) => [...prev, limpio]);
    }
    setInputSerialGuia("");
    refInputGuia.current?.focus();
  };

  const manejarConfirmarGuia = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setResultadoGuia(null);
    if (!guiaId || !verificadorId) {
      setError("Selecciona la guía y un segundo usuario verificador.");
      return;
    }
    setProcesandoGuia(true);
    try {
      const resp = await solicitarApi<ResultadoRecepcionGuia>(
        `/api/logistica/guias/${guiaId}/recibir`,
        {
          method: "POST",
          body: JSON.stringify({
            fecha_llegada_real: fechaReal,
            verificado_por_id: Number(verificadorId),
            seriales_recibidos: serialesGuia,
          }),
        }
      );
      setResultadoGuia(resp);
      setSerialesGuia([]);
      setGuiaId("");
      await cargarTodo();
      await cargarEquiposCompra(compraId);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la recepción de la guía."
      );
    } finally {
      setProcesandoGuia(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Cabecera Light-First */}
      <div>
        <h2 className="text-2xl font-black text-[#191818] flex items-center gap-2">
          <ScanBarcode className="w-6 h-6 text-[#E85A28]" />
          Recepción con Escáner y Carga Masiva
        </h2>
        <p className="text-sm text-neutral-500">
          Recibe compras nacionales/internacionales o guías de casillero en modo Uno a Uno o Masivo (.xlsx/.csv) con prorrateo automático de costos.
        </p>
      </div>

      {/* Selector 1: Origen de la recepción */}
      <div className="bg-white/85 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex items-center gap-1.5 bg-[#F6F6F6] p-1 rounded-xl border border-neutral-200">
          <button
            type="button"
            onClick={() => setOrigen("COMPRA")}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
              origen === "COMPRA"
                ? "bg-[#E85A28] text-white shadow-xs"
                : "text-neutral-600 hover:text-[#191818]"
            }`}
          >
            <PackagePlus className="w-4 h-4" />
            Compra (Nacional / Internacional)
          </button>
          <button
            type="button"
            onClick={() => setOrigen("TRASLADO_GUIA")}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
              origen === "TRASLADO_GUIA"
                ? "bg-[#E85A28] text-white shadow-xs"
                : "text-neutral-600 hover:text-[#191818]"
            }`}
          >
            <Truck className="w-4 h-4" />
            Guía de Casillero / Ingreso Directo
          </button>
        </div>

        {origen === "COMPRA" && (
          <div className="inline-flex items-center gap-1.5 bg-[#F6F6F6] p-1 rounded-xl border border-neutral-200">
            <button
              type="button"
              onClick={() => setModoCarga("UNO_A_UNO")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                modoCarga === "UNO_A_UNO"
                  ? "bg-[#E85A28] text-white shadow-xs"
                  : "text-neutral-600 hover:text-[#191818]"
              }`}
            >
              <ScanBarcode className="w-3.5 h-3.5" />
              Modo 1 · Uno a Uno (Escáner)
            </button>
            <button
              type="button"
              onClick={() => setModoCarga("MASIVA")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                modoCarga === "MASIVA"
                  ? "bg-[#E85A28] text-white shadow-xs"
                  : "text-neutral-600 hover:text-[#191818]"
              }`}
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              Modo 2 · Carga Masiva (.xlsx / .csv)
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {ultimaRecepcion && ultimaRecepcion.equipos.length > 0 && (
        <div className="bg-white border-2 border-[#E85A28]/35 rounded-2xl p-5 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-black text-[#191818] flex items-center gap-2">
                <Printer className="w-4 h-4 text-[#E85A28]" />
                Etiquetas por Serial listas · {ultimaRecepcion.numero_compra} ({ultimaRecepcion.equipos.length} equipo(s))
              </h3>
              <p className="text-xs text-neutral-500">
                Imprime las etiquetas adhesivas (Code128 + QR) para identificar cada unidad antes de pasar a Preparación.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-xl border border-neutral-200 bg-[#F6F6F6] p-0.5 text-[11px] font-bold">
                <button
                  type="button"
                  onClick={() => setTipoEtiquetaRec("recepcion")}
                  className={`px-2.5 py-1 rounded-lg cursor-pointer ${
                    tipoEtiquetaRec === "recepcion"
                      ? "bg-[#191818] text-white"
                      : "text-neutral-600 hover:text-[#191818]"
                  }`}
                >
                  Etiqueta Recepción
                </button>
                <button
                  type="button"
                  onClick={() => setTipoEtiquetaRec("final")}
                  className={`px-2.5 py-1 rounded-lg cursor-pointer ${
                    tipoEtiquetaRec === "final"
                      ? "bg-[#E85A28] text-white"
                      : "text-neutral-600 hover:text-[#191818]"
                  }`}
                >
                  Etiqueta Final (RAM/Disco)
                </button>
              </div>
              <button
                type="button"
                onClick={() => void imprimirEtiquetasLote(ultimaRecepcion.compra_id, "termica", tipoEtiquetaRec)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold cursor-pointer"
              >
                <Printer className="w-3.5 h-3.5" />
                Imprimir Todas (Térmica 50×30)
              </button>
              <button
                type="button"
                onClick={() => void imprimirEtiquetasLote(ultimaRecepcion.compra_id, "carta", tipoEtiquetaRec)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#191818]/20 bg-[#F6F6F6] hover:bg-neutral-200 text-[#191818] text-xs font-bold cursor-pointer"
              >
                <Printer className="w-3.5 h-3.5" />
                Imprimir Todas (Carta)
              </button>
              <button
                type="button"
                onClick={() => setUltimaRecepcion(null)}
                className="p-1.5 rounded-lg text-neutral-400 hover:bg-neutral-100 cursor-pointer"
                title="Ocultar panel de etiquetas"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          <div className="overflow-x-auto border border-neutral-200 rounded-xl">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                <tr>
                  <th className="px-3 py-2">Serial (Cédula)</th>
                  <th className="px-3 py-2">Modelo</th>
                  <th className="px-3 py-2">Estado Ficha</th>
                  <th className="px-3 py-2 text-right">Etiqueta Individual</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {ultimaRecepcion.equipos.map((eq) => (
                  <tr key={eq.id} className="bg-white">
                    <td className="px-3 py-2 font-mono font-bold text-[#191818]">
                      {eq.serial}
                    </td>
                    <td className="px-3 py-2 text-neutral-700">
                      {[eq.marca, eq.modelo].filter(Boolean).join(" ") || "—"}
                    </td>
                    <td className="px-3 py-2">
                      {eq.serial_provisional ? (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-red-100 text-red-700">
                          Serial provisional
                        </span>
                      ) : eq.especificaciones_verificadas ? (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700">
                          Verificado
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800">
                          Pendiente verificar
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => void imprimirEtiquetaEquipo(eq.serial, "termica")}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#FDF0EB] border border-[#E85A28]/30 text-[#E85A28] hover:bg-[#E85A28] hover:text-white font-bold cursor-pointer"
                        >
                          <Printer className="w-3 h-3" />
                          Térmica
                        </button>
                        <button
                          type="button"
                          onClick={() => void imprimirEtiquetaEquipo(eq.serial, "carta")}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-neutral-300 bg-white hover:bg-neutral-100 text-[#191818] font-bold cursor-pointer"
                        >
                          Carta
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

      {cargando ? (
        <div className="h-40 rounded-2xl bg-white/70 animate-pulse border border-neutral-200" />
      ) : origen === "COMPRA" ? (
        <div className="space-y-5">
          {/* Selección de Compra, Sede Destino y Tracking */}
          <div className="bg-white/85 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5 grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
            <div className="md:col-span-2">
              <label className="block text-xs font-bold text-[#191818] mb-1">
                Compra pendiente de recepción *
              </label>
              <select
                value={compraId}
                onChange={(e) => {
                  setCompraId(e.target.value);
                  setTrackingId("");
                  setPreviewMasiva(null);
                }}
                className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 bg-white text-xs font-semibold text-[#191818]"
              >
                <option value="">Selecciona una compra...</option>
                {comprasPendientes.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.numero_compra} · {c.proveedor} ({c.tipo_compra}) · Recibidos {c.equipos_recibidos} de {c.cantidad_esperada}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-bold text-[#191818] mb-1">
                Sede destino *
              </label>
              <select
                value={sucursalDestinoId}
                onChange={(e) => setSucursalDestinoId(e.target.value)}
                className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 bg-white text-xs font-semibold text-[#191818]"
              >
                {sucursales.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-bold text-[#191818] mb-1">
                Tracking asociado (opcional)
              </label>
              <select
                value={trackingId}
                onChange={(e) => setTrackingId(e.target.value)}
                className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 bg-white text-xs text-[#191818]"
              >
                <option value="">Sin tracking específico</option>
                {(compraActual?.trackings || []).map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.numero_tracking} ({t.courier || "Courier"}) · {t.estado}
                  </option>
                ))}
              </select>
            </div>

            {compraActual && (
              <div className="md:col-span-4 flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-neutral-100 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-2.5 py-1 rounded-full bg-[#FDF0EB] text-[#E85A28] font-bold">
                    {compraActual.numero_compra} · {compraActual.estado}
                  </span>
                  <span className="text-neutral-600">
                    Progreso: <strong className="text-[#191818]">{compraActual.equipos_recibidos} de {compraActual.cantidad_esperada}</strong> recibidos
                  </span>
                  {compraActual.subtotal_miami_usd !== undefined && (
                    <span className="text-neutral-600 tabular-nums">
                      Subtotal Miami: <strong className="text-[#191818]">{formatearUsd(compraActual.subtotal_miami_usd)}</strong>
                    </span>
                  )}
                  <span className="text-neutral-600 tabular-nums">
                    Envío acumulado: <strong className="text-[#E85A28]">{formatearUsd(compraActual.gastos_envio_venezuela_usd || 0)}</strong>
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <div className="inline-flex items-center gap-1.5">
                    <label className="text-[11px] font-bold text-neutral-600">
                      Envío parcial (USD):
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={gastosEnvioVzla}
                      onChange={(e) => setGastosEnvioVzla(e.target.value)}
                      placeholder="0.00"
                      title="Se suma al envío acumulado de la compra y al completar el total se divide entre todos los equipos"
                      className="w-24 px-2 py-1 rounded-lg border border-neutral-300 bg-white text-xs font-mono tabular-nums"
                    />
                  </div>
                  <div className="inline-flex items-center gap-1.5">
                    <label className="text-[11px] font-bold text-amber-900">
                      Caja / Banco de pago:
                    </label>
                    <select
                      value={instrumentoEnvioId}
                      onChange={(e) => setInstrumentoEnvioId(e.target.value)}
                      title="Escoge de qué caja o banco salió el pago de este envío parcial"
                      className="px-2.5 py-1 rounded-lg border border-amber-300 bg-amber-50 text-xs font-semibold text-amber-950"
                    >
                      <option value="">Solo acumular costo (sin egreso)</option>
                      {instrumentosEnvio.map((inst) => (
                        <option key={inst.id} value={inst.id}>
                          {inst.nombre} ({inst.moneda})
                        </option>
                      ))}
                    </select>
                  </div>
                  <input
                    type="text"
                    value={referenciaEnvio}
                    onChange={(e) => setReferenciaEnvio(e.target.value)}
                    placeholder="Ref. pago envío"
                    className="w-28 px-2 py-1 rounded-lg border border-neutral-300 bg-white text-xs font-mono"
                  />
                  <input
                    type="text"
                    value={notaEnvio}
                    onChange={(e) => setNotaEnvio(e.target.value)}
                    placeholder="Nota (ej. Caja 1/3)"
                    className="w-36 px-2 py-1 rounded-lg border border-neutral-300 bg-white text-xs"
                  />
                  <button
                    type="button"
                    disabled={registrandoEnvio}
                    onClick={() => void registrarPagoEnvioParcial()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold shadow-xs disabled:opacity-50 cursor-pointer"
                  >
                    {registrandoEnvio ? "Registrando..." : "Registrar pago de envío"}
                  </button>
                  <label className="inline-flex items-center gap-2 font-semibold text-neutral-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={cerrarCompra}
                      onChange={(e) => setCerrarCompra(e.target.checked)}
                      className="accent-[#E85A28]"
                    />
                    Marcar RECIBIDA
                  </label>
                </div>
              </div>
            )}
          </div>

          {modoCarga === "UNO_A_UNO" ? (
            <form onSubmit={confirmarRecepcionUnoAUno} className="space-y-5">
              {/* Lista práctica de Equipos Precargados / En Tránsito de la Compra */}
              {compraId && (
                <div className="bg-white/90 backdrop-blur-md border border-[#E85A28]/30 rounded-2xl p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-xs font-black uppercase tracking-wide text-[#191818]">
                        Lista de Equipos de la Compra ({equiposCompraDb.length} registrados)
                      </h3>
                      <p className="text-[11px] text-neutral-500">
                        {equiposCompraDb.length > 0
                          ? "Haz clic en '+ Recibir' para pasar cada serial precargado (con su modelo, CPU, RAM y disco) a esta recepción, o escanéalo arriba."
                          : "Esta compra no tiene seriales precargados. Escanea o agrega las filas directamente abajo."}
                      </p>
                    </div>
                    {equiposCompraDb.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {(
                          [
                            { id: "EN_TRANSITO", label: `En Tránsito (${totalEnTransitoCompra})` },
                            { id: "RECIBIDOS", label: `Recibidos (${totalYaRecibidosCompra})` },
                            { id: "TODOS", label: `Todos (${equiposCompraDb.length})` },
                          ] as const
                        ).map((f) => (
                          <button
                            key={f.id}
                            type="button"
                            onClick={() => setFiltroPrecargados(f.id)}
                            className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                              filtroPrecargados === f.id
                                ? "bg-[#E85A28] text-white"
                                : "bg-[#F6F6F6] text-neutral-600 hover:bg-neutral-200"
                            }`}
                          >
                            {f.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {cargandoEqCompra ? (
                    <div className="h-20 rounded-xl bg-neutral-100 animate-pulse" />
                  ) : equiposCompraDb.length > 0 ? (
                    <>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          type="text"
                          value={busquedaPrecargados}
                          onChange={(e) => setBusquedaPrecargados(e.target.value)}
                          placeholder="Filtrar lista por serial, modelo, procesador, RAM o disco..."
                          className="flex-1 min-w-[220px] px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs text-[#191818]"
                        />
                        {filtroPrecargados !== "RECIBIDOS" &&
                          equiposPrecargadosFiltrados.some(
                            (e) =>
                              e.estado === "EN_TRANSITO" &&
                              !serialesEnBandeja.has((e.serial || "").trim().toUpperCase())
                          ) && (
                            <button
                              type="button"
                              onClick={cargarTodosFiltradosEnBandeja}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
                            >
                              <Plus className="w-3.5 h-3.5" />
                              Cargar En Tránsito filtrados (
                              {
                                equiposPrecargadosFiltrados.filter(
                                  (e) =>
                                    e.estado === "EN_TRANSITO" &&
                                    !serialesEnBandeja.has(
                                      (e.serial || "").trim().toUpperCase()
                                    )
                                ).length
                              }
                              )
                            </button>
                          )}
                      </div>

                      <div className="max-h-72 overflow-y-auto border border-neutral-200 rounded-xl">
                        <table className="w-full text-xs text-left">
                          <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600 sticky top-0">
                            <tr>
                              <th className="px-3 py-2">Serial</th>
                              <th className="px-3 py-2">Modelo</th>
                              <th className="px-3 py-2">Procesador / Specs</th>
                              <th className="px-3 py-2">Estado</th>
                              <th className="px-3 py-2 text-right">Acción</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-neutral-100 bg-white">
                            {equiposPrecargadosFiltrados.length === 0 ? (
                              <tr>
                                <td
                                  colSpan={5}
                                  className="px-3 py-5 text-center text-neutral-400"
                                >
                                  No hay equipos en esta vista con el filtro actual.
                                </td>
                              </tr>
                            ) : (
                              equiposPrecargadosFiltrados.map((eq) => {
                                const snNorm = (eq.serial || "").trim().toUpperCase();
                                const enBandeja = serialesEnBandeja.has(snNorm);
                                const esTransito = eq.estado === "EN_TRANSITO";
                                const specs = [
                                  eq.procesador,
                                  eq.ram_detectada,
                                  eq.disco_detectado,
                                ]
                                  .filter(Boolean)
                                  .join(" · ");
                                return (
                                  <tr
                                    key={eq.id}
                                    className={
                                      enBandeja
                                        ? "bg-[#FDF0EB]/60"
                                        : "hover:bg-neutral-50"
                                    }
                                  >
                                    <td className="px-3 py-2 font-mono font-bold text-[#191818]">
                                      {eq.serial}
                                    </td>
                                    <td className="px-3 py-2 font-semibold text-[#191818]">
                                      {[eq.marca, eq.modelo].filter(Boolean).join(" ") || "—"}
                                    </td>
                                    <td className="px-3 py-2 text-neutral-600">
                                      {specs || eq.configuracion || "Por verificar"}
                                    </td>
                                    <td className="px-3 py-2">
                                      <span
                                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                          esTransito
                                            ? "bg-amber-100 text-amber-800"
                                            : "bg-emerald-100 text-emerald-700"
                                        }`}
                                      >
                                        {eq.estado}
                                      </span>
                                    </td>
                                    <td className="px-3 py-2 text-right">
                                      {esTransito ? (
                                        <button
                                          type="button"
                                          onClick={() => alternarPrecargadoEnBandeja(eq)}
                                          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                                            enBandeja
                                              ? "bg-emerald-600 text-white hover:bg-red-600"
                                              : "bg-[#FDF0EB] border border-[#E85A28]/40 text-[#E85A28] hover:bg-[#E85A28] hover:text-white"
                                          }`}
                                        >
                                          {enBandeja ? "✓ En recepción" : "+ Recibir"}
                                        </button>
                                      ) : (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            void imprimirEtiquetaEquipo(eq.serial, "termica")
                                          }
                                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-neutral-300 bg-white hover:bg-[#191818] hover:text-white text-[11px] font-bold cursor-pointer"
                                        >
                                          <Printer className="w-3 h-3 text-[#E85A28]" />
                                          Etiqueta 50×30
                                        </button>
                                      )}
                                    </td>
                                  </tr>
                                );
                              })
                            )}
                          </tbody>
                        </table>
                      </div>
                    </>
                  ) : null}
                </div>
              )}

              {/* Barra de escáner */}
              <div className="bg-white/85 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5 space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
                  <div className="md:col-span-2">
                    <label className="block text-xs font-bold text-[#191818] mb-1">
                      Escáner de Seriales (pistola láser + Enter)
                    </label>
                    <input
                      ref={refEscanerCompra}
                      type="text"
                      value={inputEscaner}
                      onChange={(e) => setInputEscaner(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          agregarEquipoEscaneado(inputEscaner);
                        }
                      }}
                      placeholder="Escanea el código de barras del serial y presiona Enter..."
                      className="w-full px-3.5 py-2.5 rounded-xl border-2 border-[#E85A28]/50 bg-white font-mono text-sm font-bold text-[#191818]"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-neutral-600 mb-1">
                      Modelo por defecto (opcional)
                    </label>
                    <input
                      type="text"
                      value={modeloDefault}
                      onChange={(e) => setModeloDefault(e.target.value)}
                      placeholder="Ej. Lenovo ThinkPad T14"
                      className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 bg-white text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-neutral-600 mb-1">
                      Procesador por defecto (opcional)
                    </label>
                    <input
                      type="text"
                      value={procesadorDefault}
                      onChange={(e) => setProcesadorDefault(e.target.value)}
                      placeholder="Ej. Core i5 11va"
                      className="w-full px-3 py-2.5 rounded-xl border border-neutral-300 bg-white text-xs"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="text-xs font-bold text-neutral-600">
                      Equipos en esta recepción: <strong className="text-[#E85A28]">{equiposLista.length}</strong>
                    </span>
                    <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#191818] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={completarEnPreparacion}
                        onChange={(e) => setCompletarEnPreparacion(e.target.checked)}
                        className="accent-[#E85A28]"
                      />
                      Completar specs en preparación
                    </label>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={agregarEquipoProvisional}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-red-200 bg-red-50 text-red-700 text-xs font-bold cursor-pointer hover:bg-red-100"
                      title="Usar solo si la etiqueta física del equipo vino borrada o ilegible"
                    >
                      <AlertCircle className="w-3.5 h-3.5" />
                      Sin serial legible (Provisional)
                    </button>
                    <button
                      type="button"
                      onClick={agregarEquipoManual}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[#E85A28]/40 bg-[#FDF0EB] text-[#E85A28] text-xs font-bold cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      Agregar equipo manualmente
                    </button>
                  </div>
                </div>

                {equiposLista.length > 0 && (
                  <div className="overflow-x-auto border border-neutral-200 rounded-xl">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                        <tr>
                          <th className="px-2.5 py-2">Serial *</th>
                          <th className="px-2.5 py-2">Modelo / SKU</th>
                          <th className="px-2.5 py-2">Procesador</th>
                          <th className="px-2.5 py-2">RAM / SSD</th>
                          <th className="px-2.5 py-2">Condición</th>
                          <th className="px-2.5 py-2 text-center">Cargador</th>
                          <th className="px-2.5 py-2">Observaciones de llegada</th>
                          <th className="px-2.5 py-2">Estado inicial</th>
                          <th className="px-2.5 py-2 w-8" />
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-neutral-100">
                        {equiposLista.map((eq, idx) => (
                          <tr key={eq.uid} className="bg-white">
                            <td className="px-2 py-2">
                              {eq.generar_serial_provisional ? (
                                <div className="flex flex-col gap-1">
                                  <span className="inline-flex items-center px-2 py-1 rounded-lg bg-red-50 border border-red-200 font-mono font-bold text-[11px] text-red-700">
                                    PROV-AUTO
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const copia = [...equiposLista];
                                      copia[idx] = { ...eq, generar_serial_provisional: false };
                                      setEquiposLista(copia);
                                    }}
                                    className="text-[10px] text-neutral-500 underline text-left cursor-pointer"
                                  >
                                    Ingresar serial real
                                  </button>
                                </div>
                              ) : (
                                <div className="flex flex-col gap-1">
                                  <input
                                    type="text"
                                    required
                                    value={eq.serial}
                                    placeholder="Serial / Cédula"
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter") {
                                        e.preventDefault();
                                        refEscanerCompra.current?.focus();
                                      }
                                    }}
                                    onChange={(e) => {
                                      const copia = [...equiposLista];
                                      copia[idx] = { ...eq, serial: e.target.value.replace(/\s+/g, "").toUpperCase() };
                                      setEquiposLista(copia);
                                    }}
                                    className="w-32 px-2 py-1 rounded-lg border border-neutral-300 font-mono font-bold text-xs"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const copia = [...equiposLista];
                                      copia[idx] = { ...eq, serial: "", generar_serial_provisional: true };
                                      setEquiposLista(copia);
                                    }}
                                    className="text-[10px] text-red-600 hover:underline text-left cursor-pointer"
                                  >
                                    Sin serial legible
                                  </button>
                                </div>
                              )}
                            </td>
                            <td className="px-2 py-2">
                              <input
                                type="text"
                                value={eq.modelo}
                                placeholder="Modelo"
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, modelo: e.target.value };
                                  setEquiposLista(copia);
                                }}
                                className="w-36 px-2 py-1 rounded-lg border border-neutral-300 text-xs"
                              />
                            </td>
                            <td className="px-2 py-2">
                              <input
                                type="text"
                                value={eq.procesador}
                                placeholder="Ej. i5 11va"
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, procesador: e.target.value };
                                  setEquiposLista(copia);
                                }}
                                className="w-28 px-2 py-1 rounded-lg border border-neutral-300 text-xs"
                              />
                            </td>
                            <td className="px-2 py-2 flex gap-1">
                              <input
                                type="text"
                                value={eq.ram}
                                placeholder="RAM"
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, ram: e.target.value };
                                  setEquiposLista(copia);
                                }}
                                className="w-16 px-2 py-1 rounded-lg border border-neutral-300 text-xs"
                              />
                              <input
                                type="text"
                                value={eq.almacenamiento}
                                placeholder="SSD"
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, almacenamiento: e.target.value };
                                  setEquiposLista(copia);
                                }}
                                className="w-20 px-2 py-1 rounded-lg border border-neutral-300 text-xs"
                              />
                            </td>
                            <td className="px-2 py-2">
                              <select
                                value={eq.condicion_llegada}
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, condicion_llegada: e.target.value as CondicionLlegada };
                                  setEquiposLista(copia);
                                }}
                                className="px-2 py-1 rounded-lg border border-neutral-300 bg-white text-xs"
                              >
                                <option value="EXCELENTE">Excelente</option>
                                <option value="BUENO">Bueno</option>
                                <option value="CON_DETALLES">Con detalles</option>
                                <option value="CON_FALLA">Con falla</option>
                              </select>
                            </td>
                            <td className="px-2 py-2 text-center">
                              <input
                                type="checkbox"
                                checked={eq.incluye_cargador}
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, incluye_cargador: e.target.checked };
                                  setEquiposLista(copia);
                                }}
                                className="accent-[#E85A28]"
                                title="¿Trae cargador?"
                              />
                            </td>
                            <td className="px-2 py-2">
                              <input
                                type="text"
                                value={eq.observaciones_llegada}
                                placeholder="Ej. rayón en tapa, sin cargador..."
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, observaciones_llegada: e.target.value };
                                  setEquiposLista(copia);
                                }}
                                className="w-44 px-2 py-1 rounded-lg border border-neutral-300 text-xs"
                              />
                            </td>
                            <td className="px-2 py-2">
                              <select
                                value={eq.estado_inicial}
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, estado_inicial: e.target.value as EstadoInicialEquipo };
                                  setEquiposLista(copia);
                                }}
                                className="px-2 py-1 rounded-lg border border-neutral-300 bg-white text-xs font-semibold"
                              >
                                <option value="EN_REVISION">Revisión</option>
                                <option value="POR_PREPARAR">Preparación</option>
                                <option value="HOSPITAL">Hospital</option>
                                <option value="CEMENTERIO">Cementerio</option>
                              </select>
                              <input
                                type="number"
                                step="0.01"
                                min="0"
                                value={eq.primer_costo_usd}
                                placeholder="Primer costo (auto)"
                                title="Ajuste manual opcional del Primer Costo USD"
                                onChange={(e) => {
                                  const copia = [...equiposLista];
                                  copia[idx] = { ...eq, primer_costo_usd: e.target.value };
                                  setEquiposLista(copia);
                                }}
                                className="mt-1 w-28 px-2 py-0.5 rounded-lg border border-neutral-200 bg-[#F6F6F6] text-[11px] font-mono tabular-nums"
                              />
                            </td>
                            <td className="px-2 py-2 text-right">
                              <button
                                type="button"
                                onClick={() => setEquiposLista((prev) => prev.filter((x) => x.uid !== eq.uid))}
                                className="p-1 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* Bloque de componentes / repuestos por cantidad */}
                <div className="pt-3 border-t border-neutral-100 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-bold text-[#191818]">
                      Componentes, Repuestos o Accesorios por cantidad (opcional)
                    </p>
                    <button
                      type="button"
                      onClick={() =>
                        setComponentesLista((prev) => [
                          ...prev,
                          {
                            uid: `${Date.now()}-${Math.random()}`,
                            articulo_id: "",
                            descripcion: "",
                            categoria: "REPUESTO",
                            sku: "",
                            sku_manual: false,
                            cantidad: "1",
                            costo_unitario_usd: "0",
                          },
                        ])
                      }
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-neutral-300 bg-white text-xs font-bold text-[#191818] cursor-pointer"
                    >
                      <Plus className="w-3 h-3 text-[#E85A28]" />
                      Agregar componente
                    </button>
                  </div>
                  {componentesLista.map((comp, idx) => (
                    <div key={comp.uid} className="p-2.5 rounded-xl border border-neutral-200 bg-[#F6F6F6]/60 space-y-2">
                      <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 items-center">
                        <select
                          value={comp.articulo_id}
                          onChange={(e) => {
                            const copia = [...componentesLista];
                            copia[idx] = { ...comp, articulo_id: e.target.value };
                            setComponentesLista(copia);
                          }}
                          className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs"
                        >
                          <option value="">+ Nuevo componente (SKU automático)...</option>
                          {articulosComponentes.map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.sku} — {a.descripcion}
                            </option>
                          ))}
                        </select>
                        <input
                          type="number"
                          min={1}
                          value={comp.cantidad}
                          onChange={(e) => {
                            const copia = [...componentesLista];
                            copia[idx] = { ...comp, cantidad: e.target.value };
                            setComponentesLista(copia);
                          }}
                          placeholder="Cantidad"
                          className="px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs tabular-nums"
                        />
                        <div className="flex items-center gap-1.5">
                          <input
                            type="number"
                            step="0.01"
                            min={0}
                            value={comp.costo_unitario_usd}
                            onChange={(e) => {
                              const copia = [...componentesLista];
                              copia[idx] = { ...comp, costo_unitario_usd: e.target.value };
                              setComponentesLista(copia);
                            }}
                            placeholder="Costo USD"
                            className="w-full px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs tabular-nums"
                          />
                          <button
                            type="button"
                            onClick={() => setComponentesLista((prev) => prev.filter((x) => x.uid !== comp.uid))}
                            className="p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>

                      {!comp.articulo_id && (
                        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 items-center">
                          <input
                            type="text"
                            value={comp.descripcion}
                            onChange={(e) => {
                              const nuevaDesc = e.target.value;
                              const copia = [...componentesLista];
                              copia[idx] = {
                                ...comp,
                                descripcion: nuevaDesc,
                                sku: comp.sku_manual
                                  ? comp.sku
                                  : generarSkuDesdeDescripcionCliente(nuevaDesc, comp.categoria),
                              };
                              setComponentesLista(copia);
                            }}
                            placeholder="Descripción (ej. Cargador Lenovo 65W Tipo C)"
                            className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs"
                          />
                          <select
                            value={comp.categoria}
                            onChange={(e) => {
                              const nuevaCat = e.target.value;
                              const copia = [...componentesLista];
                              copia[idx] = {
                                ...comp,
                                categoria: nuevaCat,
                                sku: comp.sku_manual
                                  ? comp.sku
                                  : generarSkuDesdeDescripcionCliente(comp.descripcion, nuevaCat),
                              };
                              setComponentesLista(copia);
                            }}
                            className="px-2.5 py-1.5 rounded-lg border border-neutral-300 bg-white text-xs"
                          >
                            <option value="RAM">RAM</option>
                            <option value="SSD">SSD</option>
                            <option value="CARGADOR">CARGADOR</option>
                            <option value="BATERIA">BATERIA</option>
                            <option value="ACCESORIO">ACCESORIO</option>
                            <option value="REPUESTO">REPUESTO</option>
                          </select>
                          <div className="relative">
                            <input
                              type="text"
                              value={comp.sku}
                              onChange={(e) => {
                                const val = e.target.value;
                                const copia = [...componentesLista];
                                copia[idx] = {
                                  ...comp,
                                  sku: val,
                                  sku_manual: val.trim().length > 0,
                                };
                                setComponentesLista(copia);
                              }}
                              placeholder="SKU (Automático)"
                              className="w-full px-2.5 py-1.5 pr-16 rounded-lg border border-neutral-300 bg-white text-xs font-mono"
                            />
                            {!comp.sku_manual && comp.sku.trim() && (
                              <span className="absolute right-1.5 top-1/2 -translate-y-1/2 text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-[#FDF0EB] text-[#E85A28]">
                                Auto
                              </span>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                <div className="flex justify-end pt-2">
                  <button
                    type="submit"
                    disabled={procesandoCompra || !compraId}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D20] disabled:opacity-50 text-white text-xs font-black shadow-sm cursor-pointer"
                  >
                    <CheckCircle2 className="w-4 h-4" />
                    {procesandoCompra ? "Registrando recepción..." : "Confirmar Recepción Uno a Uno"}
                  </button>
                </div>
              </div>
            </form>
          ) : (
            /* Modo 2: Carga Masiva (.xlsx / .csv) */
            <div className="bg-white/85 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-black text-[#191818]">
                    Carga Masiva desde Excel (.xlsx) o CSV
                  </h3>
                  <p className="text-xs text-neutral-500">
                    Paso 1: descarga la plantilla y sube tu archivo para validar seriales duplicados y SKUs. Paso 2: confirma atómicamente.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    void descargarPdfApi(
                      "/api/logistica/compras/plantilla-recepcion.xlsx",
                      "tekio_plantilla_recepcion_compras.xlsx"
                    )
                  }
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-xs font-bold text-[#191818] cursor-pointer"
                >
                  <Download className="w-4 h-4 text-[#E85A28]" />
                  Descargar Plantilla .xlsx
                </button>
              </div>

              <div className="rounded-2xl border-2 border-dashed border-neutral-300 bg-[#F6F6F6]/70 p-6 flex flex-wrap items-center justify-between gap-4">
                <div className="text-xs text-neutral-600">
                  {archivoMasivo
                    ? `Archivo seleccionado: ${archivoMasivo.name}`
                    : "Columnas: serial, sku_o_modelo, ram, almacenamiento, condicion_llegada, incluye_cargador, observaciones_llegada, estado_inicial, cantidad"}
                </div>
                <label className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D20] text-white text-xs font-bold cursor-pointer">
                  <Upload className="w-4 h-4" />
                  <span>{analizandoMasiva ? "Validando..." : "Subir .xlsx / .csv"}</span>
                  <input
                    type="file"
                    accept=".xlsx,.csv"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) {
                        setArchivoMasivo(f);
                        void analizarArchivoMasivo(f);
                      }
                    }}
                  />
                </label>
              </div>

              {previewMasiva && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2">
                      <span className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-bold">
                        Válidas: {previewMasiva.validas}
                      </span>
                      <span className="px-2.5 py-1 rounded-full bg-red-50 text-red-700 border border-red-200 font-bold">
                        Con errores: {previewMasiva.con_errores}
                      </span>
                    </div>
                    <button
                      type="button"
                      disabled={procesandoCompra || previewMasiva.validas === 0 || previewMasiva.con_errores > 0}
                      onClick={() => void confirmarRecepcionMasiva()}
                      className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D20] disabled:opacity-40 text-white text-xs font-black cursor-pointer"
                    >
                      <CheckCircle2 className="w-4 h-4" />
                      {procesandoCompra
                        ? "Guardando lote..."
                        : `Confirmar Carga Masiva (${previewMasiva.validas} filas)`}
                    </button>
                  </div>

                  <div className="overflow-x-auto border border-neutral-200 rounded-xl max-h-72">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600 sticky top-0">
                        <tr>
                          <th className="px-3 py-2">Fila</th>
                          <th className="px-3 py-2">Tipo</th>
                          <th className="px-3 py-2">Serial / SKU</th>
                          <th className="px-3 py-2">Specs / Condición</th>
                          <th className="px-3 py-2">Estado</th>
                          <th className="px-3 py-2">Validación</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-neutral-100">
                        {previewMasiva.filas.map((f) => (
                          <tr key={f.fila} className={f.valida ? "bg-white" : "bg-red-50/70"}>
                            <td className="px-3 py-2 font-mono">{f.fila}</td>
                            <td className="px-3 py-2 font-bold">{f.tipo}</td>
                            <td className="px-3 py-2">
                              <p className="font-mono font-bold text-[#191818]">{f.serial || "Por cantidad"}</p>
                              <p className="text-[10px] text-neutral-500">{f.sku_o_modelo}</p>
                            </td>
                            <td className="px-3 py-2 text-[11px]">
                              {[f.ram, f.almacenamiento, f.condicion_llegada].filter(Boolean).join(" · ")}
                            </td>
                            <td className="px-3 py-2 font-semibold">{f.estado_inicial}</td>
                            <td className="px-3 py-2">
                              {f.valida ? (
                                <span className="text-emerald-700 font-bold">OK</span>
                              ) : (
                                <span className="text-red-700 font-bold">{f.errores.join(" · ")}</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        /* Flujo existente: Guía de Casillero / Doble Verificación */
        <div className="space-y-4">
          {resultadoGuia && (
            <div className="bg-emerald-50 border border-emerald-200 rounded-2xl p-5 space-y-2 text-xs text-emerald-800">
              <div className="flex items-center gap-2 font-bold text-sm">
                <CheckCircle2 className="w-5 h-5" />
                <span>
                  Guía {resultadoGuia.numero_guia} recibida · {resultadoGuia.equipos_recibidos} equipo(s) · Verificado por {resultadoGuia.verificado_por}
                </span>
              </div>
            </div>
          )}

          <form onSubmit={manejarConfirmarGuia} className="bg-white/85 backdrop-blur-md border border-neutral-200/80 rounded-2xl p-5 space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-bold text-[#191818] mb-1">Guía en tránsito *</label>
                <select
                  value={guiaId}
                  onChange={(e) => setGuiaId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                >
                  <option value="">Selecciona una guía...</option>
                  {guias.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.numero_guia} · {g.casillero || "Casillero"} ({g.modalidad})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-[#191818] mb-1">Verificador (doble control) *</label>
                <select
                  value={verificadorId}
                  onChange={(e) => setVerificadorId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                >
                  <option value="">Selecciona verificador...</option>
                  {verificadores.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.nombre} ({v.rol})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-[#191818] mb-1">Fecha real llegada</label>
                <input
                  type="date"
                  value={fechaReal}
                  onChange={(e) => setFechaReal(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-bold text-[#191818] mb-1">Escanear seriales de la guía</label>
              <input
                ref={refInputGuia}
                type="text"
                value={inputSerialGuia}
                onChange={(e) => setInputSerialGuia(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    agregarSerialGuia(inputSerialGuia);
                  }
                }}
                placeholder="Escanea serial + Enter..."
                className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-mono text-xs"
              />
            </div>

            {serialesGuia.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {serialesGuia.map((sn) => (
                  <span
                    key={sn}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#FDF0EB] text-[#E85A28] font-mono text-xs font-bold"
                  >
                    {sn}
                    <button
                      type="button"
                      onClick={() => setSerialesGuia((prev) => prev.filter((x) => x !== sn))}
                      className="cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={procesandoGuia || !guiaId || !verificadorId}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D20] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
              >
                <ShieldCheck className="w-4 h-4" />
                {procesandoGuia ? "Confirmando guía..." : "Confirmar Recepción de Guía"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default function PaginaRecepcion() {
  return (
    <Suspense fallback={<div className="h-40 rounded-2xl bg-white/70 animate-pulse" />}>
      <ContenidoRecepcionUnificada />
    </Suspense>
  );
}
