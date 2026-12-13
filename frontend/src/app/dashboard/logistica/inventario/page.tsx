"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Clock,
  DollarSign,
  FileSpreadsheet,
  Lock,
  Pencil,
  Plus,
  Printer,
  Search,
  ShieldCheck,
  Truck,
  Unlock,
  X,
  XCircle,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { puedeEditarModulo, usePermisos } from "@/lib/permisos";
import BarraListaPrecios from "@/components/BarraListaPrecios";
import PanelImportacionMasiva from "@/components/PanelImportacionMasiva";
import PanelPreciosPorModelo from "@/components/PanelPreciosPorModelo";
import PanelComponentesDanados from "@/components/PanelComponentesDanados";
import PanelReporteDiarioEquipos from "@/components/PanelReporteDiarioEquipos";
import ModalEditarPrecioEquipo from "@/components/ModalEditarPrecioEquipo";
import {
  ErrorApi,
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  extraerMensajeError,
  formatearUsd,
  puedeVerCostos,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type {
  AjusteResumen,
  EquipoInventario,
  EstadoEquipo,
  KardexRespuesta,
  SaldoComponente,
  TipoAjuste,
  TrasladoResumen,
  TrazabilidadEquipo,
} from "@/tipos/logistica";

import { usarAutoRefresco } from "@/lib/autoSync";
import { suscribirEscaneoMovil } from "@/lib/escanerBus";
const ESTADOS_EQUIPO: EstadoEquipo[] = [
  "EN_TRANSITO",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "LISTO",
  "HOSPITAL",
  "RESERVADO",
  "CEMENTERIO",
  "VENDIDO",
];

const ESTADOS_EDITABLES: EstadoEquipo[] = [
  "EN_TRANSITO",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "LISTO",
  "HOSPITAL",
  "RESERVADO",
  "CEMENTERIO",
];

export default function PaginaInventario() {
  const { usuario } = usarSesion();
  const permisos = usePermisos();
  const verCostos = permisos.puedeVerCostos;
  const esDireccion = usuario?.rol === "DIRECCION";
  const puedeEditarInventario = puedeEditarModulo(
    usuario?.permisos_efectivos,
    "inventario_equipos",
    usuario ? usuario.rol !== "ASESORA" : false
  );
  const puedeSolicitarAjuste = puedeEditarInventario;

  const [pestana, setPestana] = useState<
    | "equipos"
    | "precios_modelo"
    | "reporte_diario"
    | "kardex"
    | "danados"
    | "trazabilidad"
    | "ajustes"
  >("equipos");

  const [equipos, setEquipos] = useState<EquipoInventario[]>([]);
  const [kardex, setKardex] = useState<KardexRespuesta | null>(null);
  const [ajustes, setAjustes] = useState<AjusteResumen[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [trasladosLista, setTrasladosLista] = useState<TrasladoResumen[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Filtros equipos
  const [busqueda, setBusqueda] = useState("");
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [modoImpresionSerie, setModoImpresionSerie] = useState<
    "MODELO" | "LOTE" | "TRASLADO" | "SELECCION"
  >("MODELO");
  const [modeloSerieSel, setModeloSerieSel] = useState("");
  const [loteSerieSel, setLoteSerieSel] = useState("");
  const [trasladoSerieSel, setTrasladoSerieSel] = useState("");
  const [imprimiendoSerie, setImprimiendoSerie] = useState(false);

  // Trazabilidad
  const [serialBuscar, setSerialBuscar] = useState("");
  const [trazabilidad, setTrazabilidad] = useState<TrazabilidadEquipo | null>(
    null
  );
  const [buscandoTraz, setBuscandoTraz] = useState(false);

  // Selección múltiple y cambio de estado individual/masivo
  const [seleccionadosIds, setSeleccionadosIds] = useState<number[]>([]);
  const [estadoMasivo, setEstadoMasivo] = useState<EstadoEquipo>("LISTO");
  const [motivoMasivo, setMotivoMasivo] = useState("");
  const [aplicandoMasivo, setAplicandoMasivo] = useState(false);
  const [actualizandoEquipoId, setActualizandoEquipoId] = useState<number | null>(
    null
  );

  const alternarSeleccion = (id: number) => {
    setSeleccionadosIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const cambiarEstadoIndividual = async (
    eq: EquipoInventario,
    nuevoEstado: EstadoEquipo
  ) => {
    if (eq.estado === nuevoEstado) return;
    setActualizandoEquipoId(eq.id);
    setError(null);
    setExito(null);
    try {
      await solicitarApi<{ actualizados: number; nuevo_estado: string }>(
        `/api/inventario/equipos/${eq.id}/estado`,
        {
          method: "PATCH",
          body: JSON.stringify({
            nuevo_estado: nuevoEstado,
            motivo: "Cambio individual desde Inventario",
          }),
        }
      );
      setEquipos((prev) =>
        prev
          .map((item) =>
            item.id === eq.id ? { ...item, estado: nuevoEstado } : item
          )
          .filter((item) => !filtroEstado || item.estado === filtroEstado)
      );
      setExito(`Equipo ${eq.serial} actualizado a ${nuevoEstado}.`);
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo actualizar el estado del equipo.")
      );
    } finally {
      setActualizandoEquipoId(null);
    }
  };

  const aplicarEstadoMasivo = async () => {
    if (seleccionadosIds.length === 0) return;
    setAplicandoMasivo(true);
    setError(null);
    setExito(null);
    try {
      const ids = [...seleccionadosIds];
      const res = await solicitarApi<{ actualizados: number; nuevo_estado: string }>(
        "/api/inventario/equipos/estado-masivo",
        {
          method: "PATCH",
          body: JSON.stringify({
            equipo_ids: ids,
            nuevo_estado: estadoMasivo,
            motivo: motivoMasivo.trim() || "Cambio masivo desde Inventario",
          }),
        }
      );
      const conjunto = new Set(ids);
      setEquipos((prev) =>
        prev
          .map((item) =>
            conjunto.has(item.id) ? { ...item, estado: estadoMasivo } : item
          )
          .filter((item) => !filtroEstado || item.estado === filtroEstado)
      );
      setExito(
        `Se actualizaron ${res.actualizados} equipos a estado ${res.nuevo_estado}.`
      );
      setSeleccionadosIds([]);
      setMotivoMasivo("");
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo actualizar el estado masivo.")
      );
    } finally {
      setAplicandoMasivo(false);
    }
  };

  // Modal edición rápida de equipo / ficha técnica
  const [equipoEditar, setEquipoEditar] = useState<EquipoInventario | null>(null);
  const [editSerial, setEditSerial] = useState("");
  const [editMarca, setEditMarca] = useState("");
  const [editModelo, setEditModelo] = useState("");
  const [modeloDesbloqueado, setModeloDesbloqueado] = useState(false);
  const [editProcesador, setEditProcesador] = useState("");
  const [editRam, setEditRam] = useState("");
  const [editAlmacenamiento, setEditAlmacenamiento] = useState("");
  const [editTraeCargador, setEditTraeCargador] = useState(true);
  const [editVerificado, setEditVerificado] = useState(false);
  const [editConfiguracion, setEditConfiguracion] = useState("");
  const [editCategoria, setEditCategoria] = useState("");
  const [editUbicacionId, setEditUbicacionId] = useState("");
  const [editEstadoEq, setEditEstadoEq] = useState<EstadoEquipo>("LISTO");
  const [editPrecioPromo, setEditPrecioPromo] = useState("");
  const [editCostoCompra, setEditCostoCompra] = useState("");
  const [editCostoFlete, setEditCostoFlete] = useState("");
  const [editCostoTaller, setEditCostoTaller] = useState("");
  const [editNotaEq, setEditNotaEq] = useState("");
  const [guardandoEquipo, setGuardandoEquipo] = useState(false);
  const [cargadorSelId, setCargadorSelId] = useState("");
  const [asignandoCargador, setAsignandoCargador] = useState(false);

  // Specs estructuradas + Motor Tabulador 2026 en Ficha Técnica
  const [editMarcaCpu, setEditMarcaCpu] = useState("");
  const [editFamiliaCpu, setEditFamiliaCpu] = useState("");
  const [editGeneracionCpu, setEditGeneracionCpu] = useState("");
  const [editEsSerieH, setEditEsSerieH] = useState(false);
  const [editRamGb, setEditRamGb] = useState("8");
  const [editTipoRam, setEditTipoRam] = useState("DDR4");
  const [editSsdGb, setEditSsdGb] = useState("128");
  const [editPantallaPulgadas, setEditPantallaPulgadas] = useState('14"');
  const [editEsTactil, setEditEsTactil] = useState(false);
  const [editGraficaDedicada, setEditGraficaDedicada] = useState(false);
  const [previewTabulador, setPreviewTabulador] = useState<{
    encontrado: boolean;
    precio_tabulador_usd?: number | null;
    desglose?: Record<string, number>;
    alerta_margen_bajo?: boolean;
    tipo_alerta_margen?: string | null;
    margen_bruto_pct?: number | null;
  } | null>(null);
  const [equipoPrecioManual, setEquipoPrecioManual] = useState<EquipoInventario | null>(null);

  useEffect(() => {
    if (!equipoEditar || !editMarcaCpu || !editFamiliaCpu) {
      setPreviewTabulador(null);
      return;
    }
    const esPantBase =
      editFamiliaCpu === "CELERON_PENTIUM" || editFamiliaCpu === "ATHLON_A_SERIES";
    if (!esPantBase && !editGeneracionCpu) {
      setPreviewTabulador(null);
      return;
    }
    let cancelado = false;
    const timer = setTimeout(async () => {
      try {
        const res = await solicitarApi<{
          encontrado: boolean;
          precio_tabulador_usd?: number | null;
          desglose?: Record<string, number>;
          alerta_margen_bajo?: boolean;
          tipo_alerta_margen?: string | null;
          margen_bruto_pct?: number | null;
        }>("/api/tabulador-precios/calcular", {
          method: "POST",
          body: JSON.stringify({
            marca_cpu: editMarcaCpu,
            familia_cpu: editFamiliaCpu,
            generacion_cpu: esPantBase ? editPantallaPulgadas : editGeneracionCpu,
            ram_gb: Number(editRamGb || 8),
            tipo_ram: editTipoRam || "DDR4",
            ssd_gb: Number(editSsdGb || 128),
            pantalla_pulgadas: editPantallaPulgadas || '14"',
            es_serie_h: editEsSerieH,
            es_tactil: editEsTactil,
            tiene_grafica_dedicada: editGraficaDedicada,
            procesador_texto: editProcesador || null,
            costo_total_usd: verCostos ? Number(equipoEditar.costo_total_usd ?? 0) : null,
          }),
        });
        if (!cancelado) {
          setPreviewTabulador(res);
        }
      } catch {
        if (!cancelado) setPreviewTabulador(null);
      }
    }, 180);
    return () => {
      cancelado = true;
      clearTimeout(timer);
    };
  }, [
    equipoEditar,
    editMarcaCpu,
    editFamiliaCpu,
    editGeneracionCpu,
    editRamGb,
    editTipoRam,
    editSsdGb,
    editPantallaPulgadas,
    editEsSerieH,
    editEsTactil,
    editGraficaDedicada,
    editProcesador,
    verCostos,
  ]);

  // Modal ajuste
  const [modalAjuste, setModalAjuste] = useState(false);
  const [tipoAjuste, setTipoAjuste] = useState<TipoAjuste>("BAJA_EQUIPO");
  const [sucursalAjuste, setSucursalAjuste] = useState("");
  const [equipoAjuste, setEquipoAjuste] = useState("");
  const [motivoAjuste, setMotivoAjuste] = useState("");

  // Filtros y modal edición de stock de Componentes / Accesorios
  const [busquedaComp, setBusquedaComp] = useState("");
  const [filtroSucursalComp, setFiltroSucursalComp] = useState("");
  const [filtroTipoComp, setFiltroTipoComp] = useState("");
  const [soloConStockComp, setSoloConStockComp] = useState(true);
  const [compEditar, setCompEditar] = useState<SaldoComponente | null>(null);
  const [nuevoStockComp, setNuevoStockComp] = useState("");
  const [motivoStockComp, setMotivoStockComp] = useState("");
  const [guardandoStockComp, setGuardandoStockComp] = useState(false);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (busqueda.trim()) params.set("busqueda", busqueda.trim());
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
      const qs = params.toString() ? `?${params.toString()}` : "";

      const [respEq, respKar, respAju, respSuc, respTras] = await Promise.all([
        solicitarApi<EquipoInventario[]>(
          `/api/logistica/inventario/equipos${qs}`
        ),
        solicitarApi<KardexRespuesta>("/api/logistica/inventario/kardex"),
        solicitarApi<AjusteResumen[]>("/api/logistica/ajustes"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<TrasladoResumen[]>("/api/logistica/traslados").catch(
          () => [] as TrasladoResumen[]
        ),
      ]);
      setEquipos(respEq);
      setKardex(respKar);
      setAjustes(respAju);
      setSucursales(respSuc);
      setTrasladosLista(respTras);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el inventario."
      );
    } finally {
      setCargando(false);
    }
  }, [busqueda, filtroSucursal, filtroEstado]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarTodo();
    }, 200);
    return () => clearTimeout(t);
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const saldosCompRef = React.useRef(kardex?.saldos || []);
  useEffect(() => {
    saldosCompRef.current = kardex?.saldos || [];
  }, [kardex?.saldos]);

  // Leer ?serial=... o ?sku=... al abrir Inventario + escuchar escaneos en vivo (Equipos o Componentes/Accesorios)
  useEffect(() => {
    if (typeof window !== "undefined") {
      const qs = new URLSearchParams(window.location.search);
      const skuParam = qs.get("sku");
      const sn = qs.get("serial");
      if (skuParam && skuParam.trim()) {
        setPestana("kardex");
        setBusquedaComp(skuParam.trim().toUpperCase());
      } else if (sn && sn.trim()) {
        setPestana("equipos");
        setBusqueda(sn.trim().toUpperCase());
      }
    }
    return suscribirEscaneoMovil((codigo) => {
      const norm = codigo.trim().toUpperCase();
      const esSkuComp = saldosCompRef.current.some(
        (s) => (s.sku || "").trim().toUpperCase() === norm
      );
      if (esSkuComp) {
        setPestana("kardex");
        setBusquedaComp(norm);
      } else {
        setPestana("equipos");
        setBusqueda(norm);
      }
    });
  }, []);

  const imprimirEtiquetaArticulo = async (
    articuloId: number,
    sku: string,
    formato: "termica" | "carta",
    stockSugerido?: number
  ) => {
    const respCopias = window.prompt(
      `¿Cuántas etiquetas QR deseas imprimir para ${sku}? (1 a 100)`,
      String(Math.min(100, Math.max(1, stockSugerido && stockSugerido > 1 ? 1 : 1)))
    );
    if (respCopias === null) return;
    const copias = Math.min(100, Math.max(1, parseInt(respCopias, 10) || 1));
    setError(null);
    try {
      await abrirPdfEnPestanaApi(
        `/api/inventario/articulos/${articuloId}/etiqueta-pdf?formato=${formato}&copias=${copias}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar la etiqueta QR del componente."
      );
    }
  };

  const exportarEquiposExcel = async () => {
    setError(null);
    try {
      const params = new URLSearchParams();
      if (busqueda.trim()) params.set("busqueda", busqueda.trim());
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
      const qs = params.toString() ? `?${params.toString()}` : "";
      await descargarPdfApi(
        `/api/inventario/equipos/excel${qs}`,
        "Inventario_Equipos_Tekio.xlsx"
      );
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo exportar el inventario a Excel.")
      );
    }
  };

  const modelosDisponiblesSerie = useMemo(() => {
    const conteo = new Map<string, number>();
    for (const eq of equipos) {
      if (eq.estado === "VENDIDO" || eq.estado === "CEMENTERIO") continue;
      const m = (eq.modelo || "").trim();
      if (!m) continue;
      conteo.set(m, (conteo.get(m) || 0) + 1);
    }
    return Array.from(conteo.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [equipos]);

  const lotesDisponiblesSerie = useMemo(() => {
    const mapa = new Map<number, { numero: string; cantidad: number }>();
    for (const eq of equipos) {
      if (eq.estado === "VENDIDO" || eq.estado === "CEMENTERIO") continue;
      if (!eq.compra_id || !eq.numero_compra) continue;
      const prev = mapa.get(eq.compra_id);
      if (prev) prev.cantidad += 1;
      else mapa.set(eq.compra_id, { numero: eq.numero_compra, cantidad: 1 });
    }
    return Array.from(mapa.entries()).sort((a, b) => b[0] - a[0]);
  }, [equipos]);

  const trasladosConEquiposSerie = useMemo(() => {
    return trasladosLista
      .map((t) => {
        const cantEquipos = (t.detalles || []).filter(
          (d) => d.equipo_id !== null
        ).length;
        return { traslado: t, cantEquipos };
      })
      .filter((x) => x.cantEquipos > 0);
  }, [trasladosLista]);

  const imprimirEtiquetasEnSerie = async (formato: "termica" | "carta") => {
    setError(null);
    if (modoImpresionSerie === "TRASLADO") {
      if (!trasladoSerieSel) {
        setError("Selecciona una nota de traslado para imprimir sus etiquetas en serie.");
        return;
      }
      setImprimiendoSerie(true);
      try {
        await abrirPdfEnPestanaApi(
          `/api/logistica/traslados/${trasladoSerieSel}/etiquetas-pdf?formato=${formato}`
        );
        await cargarTodo();
      } catch (err) {
        setError(
          extraerMensajeError(
            err,
            "No se pudo generar el PDF de etiquetas de la nota de traslado."
          )
        );
      } finally {
        setImprimiendoSerie(false);
      }
      return;
    }

    const params = new URLSearchParams({ formato });
    if (modoImpresionSerie === "SELECCION") {
      if (seleccionadosIds.length === 0) {
        setError("Marca al menos un equipo en la tabla para imprimir los seleccionados.");
        return;
      }
      params.set("ids", seleccionadosIds.join(","));
    } else if (modoImpresionSerie === "MODELO") {
      if (!modeloSerieSel) {
        setError("Selecciona un modelo para imprimir sus etiquetas en serie.");
        return;
      }
      params.set("modelo", modeloSerieSel);
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
    } else {
      if (!loteSerieSel) {
        setError("Selecciona un lote / compra para imprimir sus etiquetas en serie.");
        return;
      }
      params.set("compra_id", loteSerieSel);
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
    }

    setImprimiendoSerie(true);
    try {
      await abrirPdfEnPestanaApi(
        `/api/inventario/equipos/etiquetas-lote-pdf?${params.toString()}`
      );
      await cargarTodo();
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo generar el PDF de etiquetas en serie.")
      );
    } finally {
      setImprimiendoSerie(false);
    }
  };

  const reimprimirEtiqueta = async (
    serial: string,
    formato: "termica" | "carta",
    tipo: "recepcion" | "final" = "final",
    eqRef?: EquipoInventario
  ) => {
    if (tipo === "final" && eqRef) {
      const faltaRam = !(eqRef.ram_detectada || "").trim() && !/\b\d+\s*GB\b/i.test(eqRef.configuracion || "");
      const faltaDisco = !(eqRef.disco_detectado || "").trim() && !/(SSD|NVMe|HDD|\d+\s*TB|\b(?:128|256|512)\s*GB)/i.test(eqRef.configuracion || "");
      if (faltaRam || faltaDisco) {
        const faltantes = [faltaRam ? "RAM" : "", faltaDisco ? "Disco" : ""].filter(Boolean).join(" y ");
        const ok = window.confirm(
          `El equipo ${serial} aún no tiene ${faltantes} cargados en su ficha.\n\n¿Deseas imprimir la Etiqueta Final de todos modos (mostrará "Sin ${faltantes}")? Pulsa Cancelar para completar primero la ficha técnica.`
        );
        if (!ok) return;
      }
    }
    setError(null);
    try {
      await abrirPdfEnPestanaApi(
        `/api/inventario/equipos/${encodeURIComponent(serial)}/etiqueta-pdf?formato=${formato}&tipo=${tipo}`
      );
      await cargarTodo();
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo generar la etiqueta PDF del equipo.")
      );
    }
  };

  const abrirModalEditarEquipo = (eq: EquipoInventario) => {
    setEquipoEditar(eq);
    setModeloDesbloqueado(false);
    setEditSerial(eq.serial);
    setEditMarca(eq.marca || "");
    setEditModelo(eq.modelo || "");
    setEditProcesador(eq.procesador || "");
    setEditRam(eq.ram_detectada || "");
    setEditAlmacenamiento(eq.disco_detectado || "");
    setEditTraeCargador(eq.incluye_cargador ?? true);
    setEditVerificado(Boolean(eq.especificaciones_verificadas));
    setEditConfiguracion(eq.configuracion || "");
    setEditCategoria(eq.categoria || "");
    setEditUbicacionId(String(eq.ubicacion_id));
    setEditEstadoEq(eq.estado);
    setEditPrecioPromo(String(eq.precio_promo_usd ?? 0));
    setEditCostoCompra(
      eq.costo_compra_usd !== undefined ? String(eq.costo_compra_usd) : ""
    );
    setEditCostoFlete(
      eq.costo_flete_usd !== undefined ? String(eq.costo_flete_usd) : ""
    );
    setEditCostoTaller(
      eq.costo_taller_usd !== undefined ? String(eq.costo_taller_usd) : ""
    );
    setEditNotaEq(eq.nota || "");
    setEditMarcaCpu(eq.marca_cpu || "");
    setEditFamiliaCpu(eq.familia_cpu || "");
    setEditGeneracionCpu(eq.generacion_cpu || "");
    setEditEsSerieH(Boolean(eq.es_serie_h));
    setEditRamGb(String(eq.ram_gb ?? 8));
    setEditTipoRam(eq.tipo_ram || "DDR4");
    setEditSsdGb(String(eq.ssd_gb ?? 128));
    setEditPantallaPulgadas(eq.pantalla_pulgadas || '14"');
    setEditEsTactil(Boolean(eq.es_tactil));
    setEditGraficaDedicada(Boolean(eq.tiene_grafica_dedicada));
    setPreviewTabulador(null);
    setCargadorSelId("");
    setError(null);
    setExito(null);
  };

  const componentesConStockParaEquipo = useMemo(() => {
    const mapa = new Map<
      number,
      { articulo_id: number; sku: string; descripcion: string; stock: number; costo?: number }
    >();
    for (const s of kardex?.saldos || []) {
      if (s.stock_actual <= 0) continue;
      const prev = mapa.get(s.articulo_id);
      if (prev) {
        prev.stock += s.stock_actual;
      } else {
        mapa.set(s.articulo_id, {
          articulo_id: s.articulo_id,
          sku: s.sku,
          descripcion: s.descripcion,
          stock: s.stock_actual,
          costo: s.costo_referencia_usd,
        });
      }
    }
    return Array.from(mapa.values()).sort((a, b) => {
      const aCarg = a.descripcion.toLowerCase().includes("cargador") ? 0 : 1;
      const bCarg = b.descripcion.toLowerCase().includes("cargador") ? 0 : 1;
      if (aCarg !== bCarg) return aCarg - bCarg;
      return a.descripcion.localeCompare(b.descripcion);
    });
  }, [kardex]);

  const asignarCargadorACostoEquipo = async () => {
    if (!equipoEditar || !cargadorSelId) return;
    setAsignandoCargador(true);
    setError(null);
    setExito(null);
    try {
      const compSel = componentesConStockParaEquipo.find(
        (c) => String(c.articulo_id) === cargadorSelId
      );
      const res = await solicitarApi<{
        equipo?: { costo_taller_usd?: number };
        costo_taller_usd?: number;
      }>(`/api/taller/preparaciones/${equipoEditar.id}/componentes`, {
        method: "POST",
        body: JSON.stringify({
          articulo_id: Number(cargadorSelId),
          cantidad: 1,
          nota: compSel
            ? `Asignado desde Inventario: ${compSel.descripcion}`
            : "Cargador / componente asignado desde Inventario",
        }),
      });
      setEditTraeCargador(true);
      const nuevoTaller = res?.equipo?.costo_taller_usd ?? res?.costo_taller_usd;
      if (nuevoTaller !== undefined) {
        setEditCostoTaller(String(nuevoTaller));
      } else if (compSel?.costo) {
        setEditCostoTaller(String(Number(editCostoTaller || 0) + compSel.costo));
      }
      setCargadorSelId("");
      setExito(
        `Componente "${compSel?.descripcion || "Cargador"}" descontado del stock y sumado al costo del equipo ${equipoEditar.serial}.`
      );
      await cargarTodo();
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          "No se pudo asignar el cargador / componente al equipo."
        )
      );
    } finally {
      setAsignandoCargador(false);
    }
  };

  const manejarGuardarEdicionEquipo = async (
    e: React.FormEvent<HTMLFormElement>
  ) => {
    e.preventDefault();
    if (!equipoEditar) return;
    setGuardandoEquipo(true);
    setError(null);
    setExito(null);
    try {
      const serialLimpio = editSerial.trim().replace(/\s+/g, "").toUpperCase();
      const modeloOriginalNorm = (equipoEditar.modelo || "").trim().toLowerCase();
      const teniaModeloReal =
        modeloOriginalNorm !== "" &&
        !["equipo", "laptop", "pc", "sin modelo", "generico", "genérico", "n/a", "por verificar"].includes(
          modeloOriginalNorm
        );
      const tieneSpecsTabulador = Boolean(editMarcaCpu && editFamiliaCpu);
      const esPantBase =
        editFamiliaCpu === "CELERON_PENTIUM" || editFamiliaCpu === "ATHLON_A_SERIES";
      // 1. Actualizar ficha técnica (serial, marca, CPU, RAM, SSD, cargador, verificación, auditoría + Tabulador 2026)
      const fichaPayload: Record<string, unknown> = {
        serial: serialLimpio,
        marca: editMarca.trim(),
        modelo: editModelo.trim(),
        confirmar_cambio_modelo: modeloDesbloqueado,
        procesador: editProcesador.trim(),
        ram: editRam.trim(),
        almacenamiento: editAlmacenamiento.trim(),
        descripcion: editConfiguracion.trim() || undefined,
        trae_cargador: editTraeCargador,
        observaciones: editNotaEq.trim(),
        especificaciones_verificadas: editVerificado,
      };
      if (tieneSpecsTabulador) {
        fichaPayload.marca_cpu = editMarcaCpu;
        fichaPayload.familia_cpu = editFamiliaCpu;
        fichaPayload.generacion_cpu = esPantBase
          ? editPantallaPulgadas
          : editGeneracionCpu;
        fichaPayload.es_serie_h = editEsSerieH;
        fichaPayload.ram_gb = Number(editRamGb || 8);
        fichaPayload.tipo_ram = editTipoRam || "DDR4";
        fichaPayload.ssd_gb = Number(editSsdGb || 128);
        fichaPayload.pantalla_pulgadas = editPantallaPulgadas || '14"';
        fichaPayload.es_tactil = editEsTactil;
        fichaPayload.tiene_grafica_dedicada = editGraficaDedicada;
      }
      if (
        ["POR_PREPARAR", "EN_PREPARACION", "LISTO", "HOSPITAL", "CEMENTERIO"].includes(
          editEstadoEq
        )
      ) {
        fichaPayload.estado_actual = editEstadoEq;
      }
      const resFicha = await solicitarApi<EquipoInventario>(
        `/api/inventario/equipos/${equipoEditar.id}/ficha-tecnica`,
        {
          method: "PATCH",
          body: JSON.stringify(fichaPayload),
        }
      );

      // 2. Actualizar ubicación, categoría, precio promo (solo si NO fue recalculado por tabulador) y costos
      const precioFinalEnviar =
        tieneSpecsTabulador && resFicha?.precio_promo_usd !== undefined
          ? resFicha.precio_promo_usd
          : Number(editPrecioPromo || 0);
      const payload: Record<string, unknown> = {
        serial: serialLimpio,
        ...(modeloDesbloqueado || !teniaModeloReal ? { modelo: editModelo.trim() } : {}),
        configuracion: resFicha?.configuracion || editConfiguracion.trim(),
        categoria: editCategoria.trim(),
        ubicacion_id: editUbicacionId ? Number(editUbicacionId) : undefined,
        estado: editEstadoEq,
        precio_promo_usd: precioFinalEnviar,
        nota: editNotaEq.trim(),
      };
      if (verCostos) {
        if (editCostoCompra.trim() !== "") {
          payload.costo_compra_usd = Number(editCostoCompra);
        }
        if (editCostoFlete.trim() !== "") {
          payload.costo_flete_usd = Number(editCostoFlete);
        }
        if (editCostoTaller.trim() !== "") {
          payload.costo_taller_usd = Number(editCostoTaller);
        }
      }
      await solicitarApi(`/api/inventario/equipos/${equipoEditar.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      setExito(`Ficha técnica y datos de ${serialLimpio} actualizados correctamente.`);
      setEquipoEditar(null);
      await cargarTodo();
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo actualizar el equipo.")
      );
    } finally {
      setGuardandoEquipo(false);
    }
  };

  const buscarTrazabilidad = async (serialParam?: string) => {
    const objetivo = (serialParam ?? serialBuscar).trim();
    if (!objetivo) return;
    setError(null);
    setBuscandoTraz(true);
    setPestana("trazabilidad");
    setSerialBuscar(objetivo.toUpperCase());
    try {
      const resp = await solicitarApi<TrazabilidadEquipo>(
        `/api/logistica/trazabilidad/${encodeURIComponent(objetivo)}`
      );
      setTrazabilidad(resp);
    } catch (err) {
      setTrazabilidad(null);
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se encontró el serial indicado."
      );
    } finally {
      setBuscandoTraz(false);
    }
  };

  const manejarCrearAjuste = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/logistica/ajustes", {
        method: "POST",
        body: JSON.stringify({
          sucursal_id: Number(sucursalAjuste),
          tipo: tipoAjuste,
          equipo_id: equipoAjuste ? Number(equipoAjuste) : null,
          cantidad: 1,
          motivo: motivoAjuste.trim(),
        }),
      });
      setModalAjuste(false);
      setMotivoAjuste("");
      setExito("Solicitud de ajuste creada (PENDIENTE de aprobación por Dirección).");
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo solicitar el ajuste."
      );
    }
  };

  const revisarAjuste = async (
    id: number,
    decision: "APROBADO" | "RECHAZADO"
  ) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/logistica/ajustes/${id}/revisar`, {
        method: "PATCH",
        body: JSON.stringify({ decision }),
      });
      setExito(`Ajuste marcado como ${decision}.`);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo revisar el ajuste."
      );
    }
  };

  const saldosComponentesFiltrados = useMemo(() => {
    const lista = kardex?.saldos ?? [];
    const q = busquedaComp.trim().toLowerCase();
    return lista.filter((s) => {
      if (soloConStockComp && s.stock_actual <= 0) return false;
      if (filtroSucursalComp && String(s.sucursal_id) !== filtroSucursalComp) return false;
      if (filtroTipoComp && (s.tipo || "").toUpperCase() !== filtroTipoComp) return false;
      if (q) {
        const txt = `${s.sku} ${s.descripcion} ${s.categoria || ""} ${s.tipo || ""} ${s.sucursal}`.toLowerCase();
        if (!txt.includes(q)) return false;
      }
      return true;
    });
  }, [kardex?.saldos, busquedaComp, filtroSucursalComp, filtroTipoComp, soloConStockComp]);

  const totalUnidadesComponentes = useMemo(
    () =>
      (kardex?.saldos ?? []).reduce(
        (acc, s) => acc + Math.max(0, s.stock_actual),
        0
      ),
    [kardex?.saldos]
  );

  const manejarGuardarStockComponente = async (
    e: React.FormEvent<HTMLFormElement>
  ) => {
    e.preventDefault();
    if (!compEditar) return;
    setError(null);
    setExito(null);
    setGuardandoStockComp(true);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        "/api/logistica/inventario/componentes/stock",
        {
          method: "PATCH",
          body: JSON.stringify({
            articulo_id: compEditar.articulo_id,
            sucursal_id: compEditar.sucursal_id,
            nuevo_stock: Math.max(0, Math.floor(Number(nuevoStockComp) || 0)),
            motivo: motivoStockComp.trim() || "Ajuste manual de stock desde Inventario",
          }),
        }
      );
      setCompEditar(null);
      setMotivoStockComp("");
      setExito(resp.mensaje);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el stock del componente/accesorio."
      );
    } finally {
      setGuardandoStockComp(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Inventario, Kardex, Trazabilidad y Ajustes
          </h2>
          <p className="text-sm text-slate-500">
            Stock por serial, Kardex de componentes y aprobaciones de Dirección.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void exportarEquiposExcel()}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#191818] hover:bg-neutral-800 text-white text-sm font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Exportar Excel
          </button>
          {puedeSolicitarAjuste && (
            <button
              type="button"
              onClick={() => setModalAjuste(true)}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Solicitar ajuste
            </button>
          )}
        </div>
      </div>

      {/* Lista de precios exportable (solo LISTO, sin costos) */}
      <BarraListaPrecios sucursalInicialId={filtroSucursal} />

      <PanelImportacionMasiva
        flujoInicial="cambio_estado"
        alCompletar={() => void cargarTodo()}
      />

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {[
          { id: "equipos", label: `Equipos por Serial (${equipos.length})` },
          ...(puedeEditarInventario
            ? [{ id: "precios_modelo", label: "Precios por Modelo" }]
            : []),
          { id: "reporte_diario", label: "Reporte Diario" },
          {
            id: "kardex",
            label: `Componentes y Accesorios (${totalUnidadesComponentes} uds.)`,
          },
          { id: "danados", label: "Componentes Dañados" },
          { id: "trazabilidad", label: "Trazabilidad" },
          {
            id: "ajustes",
            label: `Ajustes (${ajustes.filter((a) => a.estado === "PENDIENTE").length} pendientes)`,
          },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() =>
              setPestana(
                tab.id as
                  | "equipos"
                  | "precios_modelo"
                  | "reporte_diario"
                  | "kardex"
                  | "danados"
                  | "trazabilidad"
                  | "ajustes"
              )
            }
            className={`px-4 py-2 rounded-xl text-sm font-bold transition cursor-pointer ${
              pestana === tab.id
                ? "bg-[#E85A28] text-white shadow-xs"
                : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
            }`}
          >
            {tab.label}
          </button>
        ))}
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

      {/* Pestaña: Precios Masivos por Modelo y Especificaciones */}
      {pestana === "precios_modelo" && puedeEditarInventario && (
        <PanelPreciosPorModelo
          sucursales={sucursales}
          verCostos={verCostos}
          alActualizar={() => void cargarTodo()}
        />
      )}

      {/* Pestaña: Reporte Diario de Recibidos y Preparados */}
      {pestana === "reporte_diario" && (
        <PanelReporteDiarioEquipos sucursales={sucursales} />
      )}

      {/* Pestaña: Componentes Dañados / Cementerio de Piezas */}
      {pestana === "danados" && (
        <PanelComponentesDanados
          sucursales={sucursales}
          verCostos={verCostos}
          puedeGestionarEstado={
            usuario?.rol === "DIRECCION" ||
            usuario?.rol === "ADMINISTRACION" ||
            usuario?.rol === "LOGISTICA"
          }
          puedeEliminar={
            usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION"
          }
          sucursalPorDefectoId={usuario?.sucursal?.id ?? null}
          onCambioStock={() => void cargarTodo()}
        />
      )}

      {/* Pestaña 1: Equipos por serial */}
      {pestana === "equipos" && (
        <div className="space-y-4">
          {/* Panel de Impresión de Etiquetas en Serie (Por Modelo, Lote/Compra o Selección) */}
          <div className="bg-white p-4 rounded-2xl border border-[#E85A28]/30 shadow-xs space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Printer className="w-4 h-4 text-[#E85A28]" />
                <span className="text-xs font-black uppercase tracking-wide text-[#191818]">
                  Imprimir Etiquetas en Serie (cada unidad con su serial y QR único)
                </span>
              </div>
              <div className="inline-flex rounded-xl border border-neutral-200 bg-[#F6F6F6] p-0.5 text-xs">
                {(
                  [
                    { id: "MODELO", label: "Por Modelo" },
                    { id: "LOTE", label: "Por Lote / Compra" },
                    { id: "TRASLADO", label: "Por Traslado" },
                    {
                      id: "SELECCION",
                      label: `Seleccionados (${seleccionadosIds.length})`,
                    },
                  ] as const
                ).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setModoImpresionSerie(m.id)}
                    className={`px-2.5 py-1 rounded-lg font-bold cursor-pointer transition-colors ${
                      modoImpresionSerie === m.id
                        ? "bg-white text-[#E85A28] shadow-xs"
                        : "text-neutral-600 hover:text-[#191818]"
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {modoImpresionSerie === "MODELO" && (
                <select
                  value={modeloSerieSel}
                  onChange={(e) => setModeloSerieSel(e.target.value)}
                  className="flex-1 min-w-[240px] px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-[#191818]"
                >
                  <option value="">Selecciona un modelo del inventario...</option>
                  {modelosDisponiblesSerie.map(([mod, cant]) => (
                    <option key={mod} value={mod}>
                      {mod} ({cant} equipo{cant === 1 ? "" : "s"})
                    </option>
                  ))}
                </select>
              )}

              {modoImpresionSerie === "LOTE" && (
                <select
                  value={loteSerieSel}
                  onChange={(e) => setLoteSerieSel(e.target.value)}
                  className="flex-1 min-w-[240px] px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-[#191818]"
                >
                  <option value="">Selecciona una compra / lote...</option>
                  {lotesDisponiblesSerie.map(([cid, info]) => (
                    <option key={cid} value={String(cid)}>
                      {info.numero} ({info.cantidad} equipo{info.cantidad === 1 ? "" : "s"})
                    </option>
                  ))}
                </select>
              )}

              {modoImpresionSerie === "TRASLADO" && (
                <select
                  value={trasladoSerieSel}
                  onChange={(e) => setTrasladoSerieSel(e.target.value)}
                  className="flex-1 min-w-[240px] px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-[#191818]"
                >
                  <option value="">Selecciona una nota de traslado...</option>
                  {trasladosConEquiposSerie.map(({ traslado: t, cantEquipos }) => (
                    <option key={t.id} value={String(t.id)}>
                      {t.numero_traslado} · {t.origen || "—"} → {t.destino || "—"} ({cantEquipos} equipo{cantEquipos === 1 ? "" : "s"}) [{t.estado}]
                    </option>
                  ))}
                </select>
              )}

              {modoImpresionSerie === "SELECCION" && (
                <p className="flex-1 min-w-[240px] text-xs text-neutral-600">
                  {seleccionadosIds.length > 0 ? (
                    <>
                      Listos para imprimir en serie:{" "}
                      <strong className="text-[#E85A28]">
                        {seleccionadosIds.length} equipo(s) seleccionado(s)
                      </strong>{" "}
                      en la tabla.
                    </>
                  ) : (
                    "Marca los checkboxes de la columna Sel. en la tabla para elegir los equipos a imprimir."
                  )}
                </p>
              )}

              <button
                type="button"
                disabled={imprimiendoSerie}
                onClick={() => void imprimirEtiquetasEnSerie("termica")}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
              >
                <Printer className="w-3.5 h-3.5" />
                {imprimiendoSerie ? "Generando..." : "Imprimir en Serie · Térmica 50×30"}
              </button>
              <button
                type="button"
                disabled={imprimiendoSerie}
                onClick={() => void imprimirEtiquetasEnSerie("carta")}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 bg-[#F6F6F6] hover:bg-neutral-200 disabled:opacity-50 text-[#191818] text-xs font-bold cursor-pointer"
              >
                <Printer className="w-3.5 h-3.5" />
                Hoja Carta (2×4)
              </button>
            </div>
          </div>

          <div className="bg-white p-4 rounded-2xl border border-slate-200 grid grid-cols-1 md:grid-cols-4 gap-3">
            <div className="md:col-span-2 relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar por serial, modelo o configuración..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <select
              value={filtroSucursal}
              onChange={(e) => setFiltroSucursal(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.nombre}
                </option>
              ))}
            </select>
            <select
              value={filtroEstado}
              onChange={(e) => setFiltroEstado(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todos los estados</option>
              {ESTADOS_EQUIPO.map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
          </div>

          {seleccionadosIds.length > 0 && (
            <div className="bg-[#FDF0EB] border border-[#E85A28]/30 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs font-black text-[#191818]">
                {seleccionadosIds.length} equipo(s) seleccionado(s) para cambio de estado masivo
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={estadoMasivo}
                  onChange={(e) => setEstadoMasivo(e.target.value as EstadoEquipo)}
                  className="px-3 py-1.5 rounded-xl border border-neutral-200 bg-white text-xs font-bold"
                >
                  {ESTADOS_EDITABLES.map((est) => (
                    <option key={est} value={est}>
                      {est}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  value={motivoMasivo}
                  onChange={(e) => setMotivoMasivo(e.target.value)}
                  placeholder="Motivo (opcional)..."
                  className="px-3 py-1.5 rounded-xl border border-neutral-200 bg-white text-xs"
                />
                <button
                  type="button"
                  disabled={aplicandoMasivo}
                  onClick={() => void aplicarEstadoMasivo()}
                  className="px-3.5 py-1.5 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                >
                  {aplicandoMasivo ? "Aplicando..." : "Aplicar Estado"}
                </button>
              </div>
            </div>
          )}

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            {cargando ? (
              <div className="p-6 space-y-3">
                {[1, 2, 3].map((i) => (
                  <div
                    key={i}
                    className="h-12 rounded-xl bg-slate-100 animate-pulse"
                  />
                ))}
              </div>
            ) : equipos.length === 0 ? (
              <div className="p-10 text-center space-y-2">
                <Boxes className="w-10 h-10 text-slate-300 mx-auto" />
                <p className="text-sm font-semibold text-slate-600">
                  No hay equipos registrados con los filtros seleccionados.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-3 w-8">Sel.</th>
                      <th className="px-4 py-3">Serial</th>
                      <th className="px-4 py-3">Modelo</th>
                      <th className="px-4 py-3">Ubicación</th>
                      <th className="px-4 py-3">Estado</th>
                      <th className="px-4 py-3 text-right">Promo USD</th>
                      {verCostos && (
                        <>
                          <th className="px-4 py-3 text-right">Compra</th>
                          <th className="px-4 py-3 text-right">Flete</th>
                          <th className="px-4 py-3 text-right">Costo Total</th>
                        </>
                      )}
                      <th className="px-4 py-3 text-right">Vida</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {equipos.map((eq) => (
                      <tr key={eq.id} className="hover:bg-slate-50">
                        <td className="px-3 py-3">
                          {eq.estado !== "VENDIDO" && (
                            <input
                              type="checkbox"
                              checked={seleccionadosIds.includes(eq.id)}
                              onChange={() => alternarSeleccion(eq.id)}
                              aria-label={`Seleccionar ${eq.serial}`}
                              className="rounded border-neutral-300"
                            />
                          )}
                        </td>
                        <td className="px-4 py-3 font-mono font-bold text-slate-900">
                          <div className="flex items-center gap-1.5">
                            <span>{eq.serial}</span>
                            {eq.version_etiqueta ? (
                              <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px] font-sans font-semibold">
                                v{eq.version_etiqueta}
                              </span>
                            ) : null}
                          </div>
                          <div className="flex flex-wrap gap-1 mt-1">
                            {eq.serial_provisional ? (
                              <span className="inline-block px-1.5 py-0.5 rounded bg-red-100 text-red-700 text-[10px] font-sans font-bold">
                                Serial provisional
                              </span>
                            ) : eq.especificaciones_verificadas ? (
                              <span className="inline-block px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 text-[10px] font-sans font-bold">
                                Verificado
                              </span>
                            ) : (
                              <span className="inline-block px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-sans font-bold">
                                Pendiente verificar
                              </span>
                            )}
                            {eq.es_consignacion && (
                              <span className="inline-block px-1.5 py-0.5 rounded bg-violet-100 text-violet-800 text-[10px] font-sans font-bold">
                                CONSIGNACIÓN
                                {verCostos && eq.proveedor_consignacion
                                  ? ` · ${eq.proveedor_consignacion}`
                                  : ""}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold">{eq.modelo || "—"}</p>
                          <p className="text-xs text-slate-500">
                            {eq.configuracion}
                          </p>
                        </td>
                        <td className="px-4 py-3">{eq.ubicacion}</td>
                        <td className="px-4 py-3">
                          {eq.estado === "VENDIDO" || !puedeEditarInventario ? (
                            <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-800">
                              {eq.estado}
                            </span>
                          ) : (
                            <select
                              aria-label={`Cambiar estado de ${eq.serial}`}
                              value={eq.estado}
                              disabled={actualizandoEquipoId === eq.id}
                              onChange={(e) =>
                                void cambiarEstadoIndividual(
                                  eq,
                                  e.target.value as EstadoEquipo
                                )
                              }
                              className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-xs font-bold text-slate-800 cursor-pointer disabled:opacity-50"
                            >
                              {ESTADOS_EDITABLES.map((est) => (
                                <option key={est} value={est}>
                                  {est}
                                </option>
                              ))}
                            </select>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="font-bold text-emerald-700">
                            {formatearUsd(eq.precio_promo_usd)}
                          </div>
                          <div className="flex flex-wrap items-center justify-end gap-1 mt-0.5">
                            {eq.precio_personalizado && (
                              <span
                                title={
                                  eq.motivo_precio_personalizado
                                    ? `Precio manual: ${eq.motivo_precio_personalizado}`
                                    : "Precio manual protegido"
                                }
                                className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 text-slate-700 border border-slate-300"
                              >
                                <Lock className="w-2.5 h-2.5" />
                                Precio manual
                              </span>
                            )}
                            {verCostos && eq.tipo_alerta_margen === "BAJO_COSTO" && (
                              <span
                                title={`Margen: ${eq.margen_bruto_pct ?? 0}% · Costo: ${formatearUsd(eq.costo_total_usd)}`}
                                className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[10px] font-bold bg-red-100 text-red-700"
                              >
                                <AlertTriangle className="w-2.5 h-2.5" />
                                Bajo costo
                              </span>
                            )}
                            {verCostos &&
                              eq.tipo_alerta_margen !== "BAJO_COSTO" &&
                              (eq.tipo_alerta_margen === "MARGEN_BAJO" ||
                                eq.alerta_margen_bajo) && (
                                <span
                                  title={`Margen: ${eq.margen_bruto_pct ?? 0}% · Costo: ${formatearUsd(eq.costo_total_usd)}`}
                                  className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800"
                                >
                                  <AlertTriangle className="w-2.5 h-2.5" />
                                  Margen bajo
                                </span>
                              )}
                          </div>
                        </td>
                        {verCostos && (
                          <>
                            <td className="px-4 py-3 text-right text-slate-600">
                              {formatearUsd(eq.costo_compra_usd)}
                            </td>
                            <td className="px-4 py-3 text-right text-slate-600">
                              {formatearUsd(eq.costo_flete_usd)}
                            </td>
                            <td className="px-4 py-3 text-right font-bold text-slate-900">
                              {formatearUsd(eq.costo_total_usd)}
                            </td>
                          </>
                        )}
                        <td className="px-4 py-3 text-right">
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => void reimprimirEtiqueta(eq.serial, "termica", "recepcion", eq)}
                              title="Imprimir Etiqueta de Recepción (50×30mm) sin exigir RAM/Disco"
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-neutral-300 bg-white hover:bg-[#191818] hover:text-white text-xs font-bold text-[#191818] transition-colors cursor-pointer"
                            >
                              <Printer className="w-3.5 h-3.5 text-amber-600" />
                              Recepción
                            </button>
                            <button
                              type="button"
                              onClick={() => void reimprimirEtiqueta(eq.serial, "termica", "final", eq)}
                              title="Imprimir Etiqueta Final (50×30mm) con CPU, RAM y Disco"
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold transition-colors cursor-pointer"
                            >
                              <Printer className="w-3.5 h-3.5" />
                              Final (RAM/Disco)
                            </button>
                            <button
                              type="button"
                              onClick={() => void reimprimirEtiqueta(eq.serial, "carta", "final", eq)}
                              title="Imprimir Etiqueta Final en hoja Carta (2×4)"
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-neutral-200 bg-[#F6F6F6] hover:bg-neutral-200 text-xs font-bold text-slate-700 transition-colors cursor-pointer"
                            >
                              Carta
                            </button>
                            {esDireccion && eq.estado !== "VENDIDO" && (
                              <button
                                type="button"
                                onClick={() => setEquipoPrecioManual(eq)}
                                title="Editar precio manual (por serial o por lote) o restaurar al Tabulador"
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-600 hover:text-white text-xs font-bold text-emerald-800 transition-colors cursor-pointer"
                              >
                                <DollarSign className="w-3.5 h-3.5" />
                                Editar Precio
                              </button>
                            )}
                            {puedeEditarInventario && (
                              <button
                                type="button"
                                onClick={() => abrirModalEditarEquipo(eq)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
                              >
                                <Pencil className="w-3.5 h-3.5 text-[#E85A28]" />
                                Completar Ficha
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => void buscarTrazabilidad(eq.serial)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[#E85A28]/30 bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white text-xs font-bold transition-colors cursor-pointer"
                            >
                              Vida
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Pestaña 2: Componentes y Accesorios (Stock por SKU y Sucursal) */}
      {pestana === "kardex" && (
        <div className="space-y-4">
          <div className="bg-white p-4 rounded-2xl border border-slate-200 grid grid-cols-1 md:grid-cols-5 gap-3 items-center">
            <div className="md:col-span-2 relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busquedaComp}
                onChange={(e) => setBusquedaComp(e.target.value)}
                placeholder="Buscar SKU, componente, cargador, RAM, SSD..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <select
              value={filtroSucursalComp}
              onChange={(e) => setFiltroSucursalComp(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.nombre}
                </option>
              ))}
            </select>
            <select
              value={filtroTipoComp}
              onChange={(e) => setFiltroTipoComp(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todos los tipos</option>
              <option value="COMPONENTE">Componentes</option>
              <option value="ACCESORIO">Accesorios</option>
              <option value="SERVICIO">Servicios</option>
            </select>
            <label className="flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={soloConStockComp}
                onChange={(e) => setSoloConStockComp(e.target.checked)}
              />
              Solo con stock &gt; 0
            </label>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            {saldosComponentesFiltrados.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">
                No hay componentes ni accesorios que coincidan con los filtros actuales.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">SKU</th>
                      <th className="px-4 py-3">Descripción</th>
                      <th className="px-4 py-3">Tipo</th>
                      <th className="px-4 py-3">Sucursal</th>
                      <th className="px-4 py-3 text-right">Precio Promo</th>
                      {verCostos && (
                        <th className="px-4 py-3 text-right">Costo Ref.</th>
                      )}
                      <th className="px-4 py-3 text-right">Stock</th>
                      <th className="px-4 py-3 text-right">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {saldosComponentesFiltrados.map((s) => (
                      <tr
                        key={`${s.articulo_id}-${s.sucursal_id}`}
                        className="hover:bg-slate-50"
                      >
                        <td className="px-4 py-3 font-mono font-bold text-slate-900">
                          {s.sku}
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-slate-900">
                            {s.descripcion}
                          </p>
                          {s.categoria && (
                            <p className="text-[11px] text-slate-500">
                              {s.categoria}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700">
                            {s.tipo || "COMPONENTE"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-slate-700">
                          {s.sucursal}
                        </td>
                        <td className="px-4 py-3 text-right font-bold tabular-nums text-emerald-700">
                          {formatearUsd(s.precio_promo_usd ?? 0)}
                        </td>
                        {verCostos && (
                          <td className="px-4 py-3 text-right font-semibold tabular-nums text-slate-600">
                            {formatearUsd(s.costo_referencia_usd ?? 0)}
                          </td>
                        )}
                        <td className="px-4 py-3 text-right font-black tabular-nums text-slate-900">
                          {s.stock_actual}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                void imprimirEtiquetaArticulo(
                                  s.articulo_id,
                                  s.sku,
                                  "termica",
                                  s.stock_actual
                                )
                              }
                              title="Imprimir etiqueta térmica 50×30mm con QR y código de barras del SKU"
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-neutral-300 bg-white hover:bg-[#191818] hover:text-white text-xs font-bold text-[#191818] transition-colors cursor-pointer"
                            >
                              <Printer className="w-3.5 h-3.5 text-[#E85A28]" />
                              QR 50×30
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void imprimirEtiquetaArticulo(
                                  s.articulo_id,
                                  s.sku,
                                  "carta",
                                  s.stock_actual
                                )
                              }
                              title="Imprimir etiqueta en hoja Carta (2×4) con QR del SKU"
                              className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-neutral-200 bg-neutral-50 hover:bg-neutral-200 text-xs font-semibold text-neutral-700 cursor-pointer"
                            >
                              Carta
                            </button>
                            {puedeEditarInventario && (
                              <button
                                type="button"
                                onClick={() => {
                                  setCompEditar(s);
                                  setNuevoStockComp(String(s.stock_actual));
                                  setMotivoStockComp("");
                                }}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
                              >
                                <Pencil className="w-3.5 h-3.5 text-[#E85A28]" />
                                Editar Stock
                              </button>
                            )}
                            {permisos.puedeRegistrarTraslados && s.stock_actual > 0 && (
                              <Link
                                href="/dashboard/logistica/traslados"
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[#E85A28]/30 bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white text-xs font-bold transition-colors"
                              >
                                <Truck className="w-3.5 h-3.5" />
                                Trasladar
                              </Link>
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

          {compEditar && (
            <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
              <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
                <div>
                  <h3 className="text-lg font-black text-slate-900">
                    Editar Stock de Componente / Accesorio
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    <strong>{compEditar.sku}</strong> · {compEditar.descripcion} ({compEditar.sucursal})
                  </p>
                </div>
                <form
                  onSubmit={manejarGuardarStockComponente}
                  className="space-y-3"
                >
                  <div className="grid grid-cols-2 gap-3">
                    <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                      <p className="text-[11px] font-bold text-slate-500">
                        Stock actual
                      </p>
                      <p className="text-xl font-black text-slate-900 tabular-nums">
                        {compEditar.stock_actual}
                      </p>
                    </div>
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Nuevo stock exacto
                      </label>
                      <input
                        type="number"
                        min={0}
                        required
                        value={nuevoStockComp}
                        onChange={(e) => setNuevoStockComp(e.target.value)}
                        className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-base font-black tabular-nums"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Motivo del ajuste (auditable)
                    </label>
                    <input
                      type="text"
                      required
                      minLength={3}
                      value={motivoStockComp}
                      onChange={(e) => setMotivoStockComp(e.target.value)}
                      placeholder="Ej. Conteo físico semanal, ingreso de cargadores..."
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                    />
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => setCompEditar(null)}
                      className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      disabled={guardandoStockComp}
                      className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
                    >
                      {guardandoStockComp ? "Guardando..." : "Guardar Stock"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 3: Trazabilidad por Serial */}
      {pestana === "trazabilidad" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void buscarTrazabilidad();
            }}
            className="bg-white p-4 rounded-2xl border border-slate-200 flex gap-2"
          >
            <input
              type="text"
              value={serialBuscar}
              onChange={(e) => setSerialBuscar(e.target.value)}
              placeholder="Ingresa el número de serial exacto..."
              className="flex-1 px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
            <button
              type="submit"
              disabled={buscandoTraz}
              className="px-5 py-2 rounded-xl bg-[#E85A28] text-white text-sm font-bold cursor-pointer"
            >
              {buscandoTraz ? "Buscando..." : "Rastrear"}
            </button>
          </form>

          {trazabilidad && (
            <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
                <div>
                  <p className="text-xs font-mono font-bold text-[#E85A28]">
                    {trazabilidad.equipo.serial}
                  </p>
                  <h3 className="text-lg font-black text-slate-900">
                    {trazabilidad.equipo.modelo || "Equipo"} ·{" "}
                    {trazabilidad.equipo.ubicacion}
                  </h3>
                </div>
                <span className="px-3 py-1 rounded-full bg-orange-100 text-[#C9461A] text-xs font-black">
                  {trazabilidad.equipo.estado}
                </span>
              </div>

              <div className="space-y-3">
                {trazabilidad.linea_tiempo.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    Sin movimientos registrados aún.
                  </p>
                ) : (
                  trazabilidad.linea_tiempo.map((ev, i) => (
                    <div
                      key={i}
                      className="flex items-start gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200"
                    >
                      <Clock className="w-4 h-4 text-[#E85A28] mt-0.5 shrink-0" />
                      <div className="text-xs space-y-0.5">
                        <p className="font-bold text-slate-900">
                          {ev.tipo} · {ev.sucursal}{" "}
                          {ev.documento_ref ? `(${ev.documento_ref})` : ""}
                        </p>
                        <p className="text-slate-600">{ev.motivo}</p>
                        <p className="text-[11px] text-slate-400">
                          {ev.fecha.slice(0, 19).replace("T", " ")} ·{" "}
                          {ev.usuario || "Sistema"}
                        </p>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 4: Ajustes */}
      {pestana === "ajustes" && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          {ajustes.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              No hay solicitudes de ajuste registradas.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Ajuste</th>
                    <th className="px-4 py-3">Tipo / Ítem</th>
                    <th className="px-4 py-3">Motivo</th>
                    <th className="px-4 py-3">Estado</th>
                    <th className="px-4 py-3 text-right">Revisión Dirección</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ajustes.map((a) => (
                    <tr key={a.id}>
                      <td className="px-4 py-3">
                        <p className="font-mono font-bold">{a.numero_ajuste}</p>
                        <p className="text-xs text-slate-500">
                          Por: {a.solicitado_por}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-xs">
                        <span className="font-bold">{a.tipo}</span> ·{" "}
                        {a.serial || a.sku}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {a.motivo}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                            a.estado === "APROBADO"
                              ? "bg-emerald-50 text-emerald-700"
                              : a.estado === "RECHAZADO"
                              ? "bg-red-50 text-red-700"
                              : "bg-amber-50 text-amber-800"
                          }`}
                        >
                          {a.estado}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          {esDireccion && a.estado === "PENDIENTE" ? (
                            <>
                              <button
                                type="button"
                                onClick={() =>
                                  void revisarAjuste(a.id, "APROBADO")
                                }
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                              >
                                <ShieldCheck className="w-3.5 h-3.5" />
                                Aprobar
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  void revisarAjuste(a.id, "RECHAZADO")
                                }
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                              >
                                <XCircle className="w-3.5 h-3.5" />
                                Rechazar
                              </button>
                            </>
                          ) : (
                            <span className="text-xs text-slate-500">
                              {a.revisado_por || "Esperando Dirección"}
                            </span>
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

      {/* Modal edición rápida de equipo */}
      {equipoEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-lg font-black text-[#191818]">
                  Editar Equipo · {equipoEditar.serial}
                </h3>
                <p className="text-xs text-neutral-500">
                  Edición rápida auditable de ficha técnica, ubicación, estado y precios.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEquipoEditar(null)}
                className="p-1.5 rounded-lg text-neutral-500 hover:bg-neutral-100 cursor-pointer"
                aria-label="Cerrar modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={manejarGuardarEdicionEquipo} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Serial (Cédula del equipo)
                  </label>
                  <input
                    type="text"
                    required
                    minLength={2}
                    value={editSerial}
                    onChange={(e) => setEditSerial(e.target.value.replace(/\s+/g, "").toUpperCase())}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono uppercase"
                  />
                </div>
                {(() => {
                  const modOrig = (equipoEditar.modelo || "").trim().toLowerCase();
                  const bloqueadoPorDefecto =
                    modOrig !== "" &&
                    !["equipo", "laptop", "pc", "sin modelo", "generico", "genérico", "n/a", "por verificar"].includes(
                      modOrig
                    ) &&
                    !modeloDesbloqueado;
                  return (
                    <>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">
                          Marca {bloqueadoPorDefecto && <span className="text-[10px] font-normal text-neutral-400">(Protegida)</span>}
                        </label>
                        <input
                          type="text"
                          value={editMarca}
                          readOnly={bloqueadoPorDefecto}
                          onChange={(e) => setEditMarca(e.target.value)}
                          placeholder="Ej: HP, Lenovo, Dell"
                          className={`w-full px-3 py-2 rounded-xl border text-sm ${
                            bloqueadoPorDefecto
                              ? "border-neutral-200 bg-neutral-100 text-neutral-700 cursor-not-allowed"
                              : "border-slate-300 bg-white"
                          }`}
                        />
                      </div>
                      <div>
                        <div className="flex items-center justify-between gap-1 mb-1">
                          <label className="block text-xs font-bold text-slate-700">
                            Modelo
                          </label>
                          {bloqueadoPorDefecto ? (
                            <button
                              type="button"
                              onClick={() => setModeloDesbloqueado(true)}
                              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border border-amber-300 bg-amber-50 hover:bg-amber-100 text-[10px] font-bold text-amber-800 cursor-pointer"
                              title="Desbloquear marca y modelo para corregir un error de carga (se registrará en auditoría)"
                            >
                              <Lock className="w-2.5 h-2.5" />
                              Corregir modelo
                            </button>
                          ) : modeloDesbloqueado ? (
                            <span className="inline-flex items-center gap-1 text-[10px] font-bold text-[#E85A28]">
                              <Unlock className="w-2.5 h-2.5" />
                              Cambio auditado
                            </span>
                          ) : null}
                        </div>
                        <input
                          type="text"
                          value={editModelo}
                          readOnly={bloqueadoPorDefecto}
                          onChange={(e) => setEditModelo(e.target.value)}
                          className={`w-full px-3 py-2 rounded-xl border text-sm ${
                            bloqueadoPorDefecto
                              ? "border-neutral-200 bg-neutral-100 text-neutral-700 font-semibold cursor-not-allowed"
                              : "border-[#E85A28] bg-white"
                          }`}
                        />
                      </div>
                    </>
                  );
                })()}
              </div>

              {/* Selector Estructurado · Motor de Precios Tabulador 2026 */}
              <div className="p-3.5 rounded-xl bg-[#FDF0EB]/50 border border-[#E85A28]/30 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-[11px] font-black uppercase tracking-wide text-[#E85A28]">
                    Motor Automático · Tabulador de Precios 2026
                  </p>
                  {previewTabulador?.encontrado &&
                    previewTabulador.precio_tabulador_usd != null && (
                      <span className="px-2.5 py-0.5 rounded-full bg-[#191818] text-white text-xs font-black">
                        Precio Tabulador:{" "}
                        {formatearUsd(previewTabulador.precio_tabulador_usd)}
                      </span>
                    )}
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      Marca CPU
                    </label>
                    <select
                      value={editMarcaCpu}
                      onChange={(e) => {
                        const m = e.target.value;
                        setEditMarcaCpu(m);
                        setEditFamiliaCpu("");
                        setEditGeneracionCpu("");
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold"
                    >
                      <option value="">Sin asignar (manual)</option>
                      <option value="INTEL">Intel</option>
                      <option value="AMD">AMD Ryzen / Athlon</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      Familia CPU
                    </label>
                    <select
                      value={editFamiliaCpu}
                      disabled={!editMarcaCpu}
                      onChange={(e) => {
                        setEditFamiliaCpu(e.target.value);
                        setEditGeneracionCpu("");
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold disabled:opacity-50"
                    >
                      <option value="">Selecciona familia...</option>
                      {editMarcaCpu === "INTEL" && (
                        <>
                          <option value="CELERON_PENTIUM">Celeron / Pentium</option>
                          <option value="CORE_I3">Core i3</option>
                          <option value="CORE_I5">Core i5</option>
                          <option value="CORE_I7">Core i7</option>
                        </>
                      )}
                      {editMarcaCpu === "AMD" && (
                        <>
                          <option value="ATHLON_A_SERIES">Athlon / A-Series</option>
                          <option value="RYZEN_3">Ryzen 3</option>
                          <option value="RYZEN_5">Ryzen 5</option>
                          <option value="RYZEN_7">Ryzen 7</option>
                        </>
                      )}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      Generación / Serie
                    </label>
                    <select
                      value={editGeneracionCpu}
                      disabled={
                        !editFamiliaCpu ||
                        editFamiliaCpu === "CELERON_PENTIUM" ||
                        editFamiliaCpu === "ATHLON_A_SERIES"
                      }
                      onChange={(e) => {
                        const g = e.target.value;
                        setEditGeneracionCpu(g);
                        if (
                          editMarcaCpu === "INTEL" &&
                          ["3ra", "4ta", "5ta"].includes(g)
                        ) {
                          setEditTipoRam("DDR3");
                        } else {
                          setEditTipoRam("DDR4");
                        }
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold disabled:opacity-50"
                    >
                      <option value="">
                        {editFamiliaCpu === "CELERON_PENTIUM" ||
                        editFamiliaCpu === "ATHLON_A_SERIES"
                          ? "Usa pantalla base"
                          : "Selecciona generación..."}
                      </option>
                      {editMarcaCpu === "INTEL" &&
                        ["3ra", "4ta", "5ta", "6ta", "7ma", "8va", "9na", "10ma", "11va", "12va", "13va"].map(
                          (g) => (
                            <option key={g} value={g}>
                              {g} Gen
                            </option>
                          )
                        )}
                      {editMarcaCpu === "AMD" &&
                        ["2000", "3000", "4000", "5000", "6000", "6000/7020", "7000"].map(
                          (s) => (
                            <option key={s} value={s}>
                              Serie {s}
                            </option>
                          )
                        )}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      RAM (GB)
                    </label>
                    <select
                      value={editRamGb}
                      onChange={(e) => setEditRamGb(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold"
                    >
                      <option value="8">8 GB (Base)</option>
                      <option value="16">16 GB (+1 bloque)</option>
                      <option value="24">24 GB (+2 bloques)</option>
                      <option value="32">32 GB (+3 bloques)</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      Tipo RAM
                    </label>
                    <select
                      value={editTipoRam}
                      onChange={(e) => setEditTipoRam(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold"
                    >
                      <option value="DDR4">DDR4 (+$35 / 8GB)</option>
                      <option value="DDR3">DDR3 (+$25 / 8GB)</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      Almacenamiento SSD
                    </label>
                    <select
                      value={editSsdGb}
                      onChange={(e) => setEditSsdGb(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold"
                    >
                      <option value="128">128 GB (Base $0)</option>
                      <option value="256">256 GB (+$30)</option>
                      <option value="480">480 GB (+$55)</option>
                      <option value="512">512 GB (+$55)</option>
                      <option value="1000">1 TB (+$120)</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold text-slate-700 mb-1">
                      Pantalla
                    </label>
                    <select
                      value={editPantallaPulgadas}
                      onChange={(e) => setEditPantallaPulgadas(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold"
                    >
                      <option value='12.5"'>12.5&quot; ($0)</option>
                      <option value='13"'>13&quot; ($0)</option>
                      <option value='14"'>14&quot; (Base $0)</option>
                      <option value='15.6"'>15.6&quot; (+$15)</option>
                      <option value='17.3"'>17.3&quot; (+$25)</option>
                    </select>
                  </div>

                  <div className="col-span-2 flex flex-wrap items-center gap-4 pt-3">
                    <label className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-800 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editEsSerieH}
                        onChange={(e) => setEditEsSerieH(e.target.checked)}
                        className="accent-[#E85A28]"
                      />
                      Serie H / HQ / HK (+$10)
                    </label>
                    <label className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-800 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editEsTactil}
                        onChange={(e) => setEditEsTactil(e.target.checked)}
                        className="accent-[#E85A28]"
                      />
                      Táctil (+$10)
                    </label>
                    <label className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-800 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editGraficaDedicada}
                        onChange={(e) => setEditGraficaDedicada(e.target.checked)}
                        className="accent-[#E85A28]"
                      />
                      Gráfica Dedicada (+$20)
                    </label>
                  </div>
                </div>

                {previewTabulador?.encontrado && previewTabulador.desglose && (
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#E85A28]/20 text-[11px] text-slate-700">
                    <span>
                      Base: <strong>{formatearUsd(previewTabulador.desglose.precio_base_cpu)}</strong>
                      {previewTabulador.desglose.adicional_ram > 0 &&
                        ` + RAM ${formatearUsd(previewTabulador.desglose.adicional_ram)}`}
                      {previewTabulador.desglose.adicional_ssd > 0 &&
                        ` + SSD ${formatearUsd(previewTabulador.desglose.adicional_ssd)}`}
                      {previewTabulador.desglose.adicional_pantalla > 0 &&
                        ` + Pant. ${formatearUsd(previewTabulador.desglose.adicional_pantalla)}`}
                      {previewTabulador.desglose.adicional_serie_h > 0 &&
                        ` + Serie H ${formatearUsd(previewTabulador.desglose.adicional_serie_h)}`}
                      {previewTabulador.desglose.adicional_tactil > 0 &&
                        ` + Táctil ${formatearUsd(previewTabulador.desglose.adicional_tactil)}`}
                      {previewTabulador.desglose.adicional_grafica > 0 &&
                        ` + GPU ${formatearUsd(previewTabulador.desglose.adicional_grafica)}`}
                    </span>
                    {verCostos && previewTabulador.alerta_margen_bajo && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 font-bold">
                        <AlertTriangle className="w-3 h-3" />
                        {previewTabulador.tipo_alerta_margen === "BAJO_COSTO"
                          ? "Aviso pasivo: Bajo costo"
                          : `Aviso pasivo: Margen ${previewTabulador.margen_bruto_pct}%`}
                      </span>
                    )}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Procesador (CPU)
                  </label>
                  <input
                    type="text"
                    value={editProcesador}
                    onChange={(e) => setEditProcesador(e.target.value)}
                    placeholder="Ej: Core i5-1145G7"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    RAM
                  </label>
                  <input
                    type="text"
                    value={editRam}
                    onChange={(e) => setEditRam(e.target.value)}
                    placeholder="Ej: 16GB DDR4"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Almacenamiento
                  </label>
                  <input
                    type="text"
                    value={editAlmacenamiento}
                    onChange={(e) => setEditAlmacenamiento(e.target.value)}
                    placeholder="Ej: 512GB NVMe"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-5 px-3 py-2.5 rounded-xl bg-[#F6F6F6] border border-neutral-200">
                <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={editTraeCargador}
                    onChange={(e) => setEditTraeCargador(e.target.checked)}
                    className="accent-[#E85A28]"
                  />
                  Trae cargador
                </label>
                <label className="inline-flex items-center gap-2 text-xs font-bold text-emerald-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={editVerificado}
                    onChange={(e) => setEditVerificado(e.target.checked)}
                    className="accent-emerald-600"
                  />
                  Especificaciones verificadas (etiqueta final)
                </label>
              </div>

              {/* Asignar Cargador / Componente del inventario y sumarlo al costo real del equipo */}
              {equipoEditar.estado !== "VENDIDO" &&
                componentesConStockParaEquipo.length > 0 && (
                  <div className="p-3 rounded-xl bg-[#FDF0EB]/70 border border-[#E85A28]/30 space-y-2">
                    <p className="text-[11px] font-black uppercase text-[#E85A28]">
                      Asignar Cargador o Componente del Inventario (descuenta stock y suma al costo)
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        value={cargadorSelId}
                        onChange={(e) => setCargadorSelId(e.target.value)}
                        className="flex-1 min-w-[200px] px-2.5 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-[#191818]"
                      >
                        <option value="">Selecciona cargador / componente con stock...</option>
                        {componentesConStockParaEquipo.map((c) => (
                          <option key={c.articulo_id} value={c.articulo_id}>
                            {c.descripcion} [{c.sku}] · Stock: {c.stock}
                            {verCostos && c.costo ? ` · Costo: ${formatearUsd(c.costo)}` : ""}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={!cargadorSelId || asignandoCargador}
                        onClick={() => void asignarCargadorACostoEquipo()}
                        className="px-3 py-1.5 rounded-xl bg-[#191818] hover:bg-neutral-800 disabled:opacity-40 text-white text-xs font-bold whitespace-nowrap cursor-pointer"
                      >
                        {asignandoCargador ? "Asignando..." : "+ Asignar y Sumar Costo"}
                      </button>
                    </div>
                  </div>
                )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Configuración
                  </label>
                  <input
                    type="text"
                    value={editConfiguracion}
                    onChange={(e) => setEditConfiguracion(e.target.value)}
                    placeholder="Ej: i5 11va · 16GB · 512GB SSD"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Categoría
                  </label>
                  <input
                    type="text"
                    value={editCategoria}
                    onChange={(e) => setEditCategoria(e.target.value)}
                    placeholder="Ej: Laptop"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Sucursal / Ubicación
                  </label>
                  <select
                    required
                    value={editUbicacionId}
                    onChange={(e) => setEditUbicacionId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    {sucursales.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Estado
                  </label>
                  <select
                    value={editEstadoEq}
                    onChange={(e) => setEditEstadoEq(e.target.value as EstadoEquipo)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    {ESTADOS_EQUIPO.map((est) => (
                      <option key={est} value={est}>
                        {est}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Precio Promo (USD)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={editPrecioPromo}
                    onChange={(e) => setEditPrecioPromo(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                  />
                </div>
              </div>

              {verCostos && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Costo Compra (USD)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={editCostoCompra}
                      onChange={(e) => setEditCostoCompra(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Costo Flete (USD)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={editCostoFlete}
                      onChange={(e) => setEditCostoFlete(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Costo Taller (USD)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={editCostoTaller}
                      onChange={(e) => setEditCostoTaller(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm tabular-nums"
                    />
                  </div>
                </div>
              )}

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nota / Observaciones
                </label>
                <textarea
                  rows={2}
                  value={editNotaEq}
                  onChange={(e) => setEditNotaEq(e.target.value)}
                  placeholder="Detalles adicionales del equipo..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEquipoEditar(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEquipo}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
                >
                  {guardandoEquipo ? "Guardando..." : "Guardar Cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal solicitar ajuste */}
      {modalAjuste && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Solicitar ajuste de inventario
            </h3>
            <form onSubmit={manejarCrearAjuste} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Sucursal
                </label>
                <select
                  required
                  value={sucursalAjuste}
                  onChange={(e) => setSucursalAjuste(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Seleccionar...</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Tipo de ajuste
                </label>
                <select
                  value={tipoAjuste}
                  onChange={(e) => setTipoAjuste(e.target.value as TipoAjuste)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="BAJA_EQUIPO">BAJA_EQUIPO (Cementerio)</option>
                  <option value="CORRECCION_MAS">CORRECCION_MAS</option>
                  <option value="CORRECCION_MENOS">CORRECCION_MENOS</option>
                </select>
              </div>
              {tipoAjuste === "BAJA_EQUIPO" && (
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Equipo
                  </label>
                  <select
                    required
                    value={equipoAjuste}
                    onChange={(e) => setEquipoAjuste(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar serial...</option>
                    {equipos
                      .filter((e) => e.estado !== "CEMENTERIO")
                      .map((e) => (
                        <option key={e.id} value={e.id}>
                          {e.serial} — {e.modelo}
                        </option>
                      ))}
                  </select>
                </div>
              )}
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivoAjuste}
                  onChange={(e) => setMotivoAjuste(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalAjuste(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-xl bg-[#E85A28] text-white text-sm font-bold cursor-pointer"
                >
                  Enviar a Dirección
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {equipoPrecioManual && (
        <ModalEditarPrecioEquipo
          equipo={equipoPrecioManual}
          onCerrar={() => setEquipoPrecioManual(null)}
          onActualizado={(msg) => {
            setEquipoPrecioManual(null);
            setExito(msg);
            void cargarTodo();
          }}
        />
      )}
    </div>
  );
}
