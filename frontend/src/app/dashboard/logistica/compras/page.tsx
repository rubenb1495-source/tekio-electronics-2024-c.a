"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  FileSpreadsheet,
  Laptop,
  PackageCheck,
  Plus,
  ScanBarcode,
  ShoppingBag,
  Trash2,
  Upload,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import ModalEquiposCompra from "@/components/ModalEquiposCompra";
import { ModalAbonarCxpMercancia } from "@/components/ModalesCompensacionCxcCxp";
import PanelImportacionMasiva from "@/components/PanelImportacionMasiva";
import PanelRequisicionesRepuestos from "@/components/PanelRequisicionesRepuestos";
import PanelTrackingsInternacionales from "@/components/PanelTrackingsInternacionales";
import { usePermisos } from "@/lib/permisos";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
  subirArchivoApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type {
  CompraResumen,
  ComprasPaginadas,
  EstadoEquipo,
  OrigenCompra,
  Tercero,
  ValidacionArchivo,
} from "@/tipos/logistica";

import { usarAutoRefresco } from "@/lib/autoSync";
const ORIGENES: OrigenCompra[] = [
  "NACIONAL",
  "INTERNACIONAL",
  "CONSIGNACION",
  "IMPORTACION",
  "INVENTARIO_EXISTENTE",
  "PARTE_DE_PAGO",
];

interface EquipoFormulario {
  serial: string;
  modelo: string;
  configuracion: string;
  costo_compra_usd: string;
  precio_promo_usd: string;
  ubicacion_id: string;
  estado: EstadoEquipo;
}

interface ComponenteFormulario {
  articulo_id: string;
  descripcion: string;
  sku: string;
  tipo: "COMPONENTE" | "ACCESORIO";
  cantidad: string;
  costo_unitario_usd: string;
  precio_promo_usd: string;
  ubicacion_id: string;
}

interface ArticuloCatalogoBasico {
  id: number;
  sku: string;
  descripcion: string;
  tipo: string;
  categoria?: string;
}

type TipoPagoCompra = "CONTADO" | "CREDITO" | "PRESTAMO";

interface PagoCompraFormulario {
  tipo: TipoPagoCompra;
  monto_usd: string;
  instrumento_id: string;
  prestamo_id: string;
  referencia: string;
  descripcion: string;
}

interface InstrumentoBasico {
  id: number;
  nombre: string;
  moneda: string;
  activo: boolean;
}

interface PrestamoBasico {
  id: number;
  acreedor: string;
  monto_principal_usd: number;
  estado: string;
  fecha_inicio: string;
}

export default function PaginaCompras() {
  const { esDireccion, esAdmin } = usePermisos();
  const [pestana, setPestana] = useState<"COMPRAS" | "REQUISICIONES">("COMPRAS");
  const [compras, setCompras] = useState<CompraResumen[]>([]);
  const [cxpMercancia, setCxpMercancia] = useState<CompraResumen | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [proveedores, setProveedores] = useState<Tercero[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoBasico[]>([]);
  const [prestamos, setPrestamos] = useState<PrestamoBasico[]>([]);
  const [articulosComponentes, setArticulosComponentes] = useState<ArticuloCatalogoBasico[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [compraEquiposModal, setCompraEquiposModal] = useState<CompraResumen | null>(null);

  // Validación Excel/CSV
  const [validacion, setValidacion] = useState<ValidacionArchivo | null>(null);
  const [validandoArchivo, setValidandoArchivo] = useState(false);
  const [fechaArchivo, setFechaArchivo] = useState(fechaHoyCaracas());
  const [recibidaArchivo, setRecibidaArchivo] = useState(false);
  const [aduanaArchivo, setAduanaArchivo] = useState("0");
  const [envioVzlaArchivo, setEnvioVzlaArchivo] = useState("0");
  const [pagosArchivo, setPagosArchivo] = useState<PagoCompraFormulario[]>([]);

  // Modal nueva compra
  const [modalNueva, setModalNueva] = useState(false);
  const [origen, setOrigen] = useState<OrigenCompra>("IMPORTACION");
  const [proveedorId, setProveedorId] = useState("");
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [facturaOrden, setFacturaOrden] = useState("");
  const [llegaPreparada, setLlegaPreparada] = useState(false);
  const [compraRecibida, setCompraRecibida] = useState(false);
  const [aduanaUsd, setAduanaUsd] = useState("0");
  const [envioVzlaUsd, setEnvioVzlaUsd] = useState("0");
  const [pagosCompra, setPagosCompra] = useState<PagoCompraFormulario[]>([]);
  const [nota, setNota] = useState("");
  const [equipos, setEquipos] = useState<EquipoFormulario[]>([
    {
      serial: "",
      modelo: "",
      configuracion: "",
      costo_compra_usd: "",
      precio_promo_usd: "",
      ubicacion_id: "",
      estado: "POR_PREPARAR",
    },
  ]);
  const [componentesCompra, setComponentesCompra] = useState<ComponenteFormulario[]>([]);
  const [guardando, setGuardando] = useState(false);
  const [recibiendoId, setRecibiendoId] = useState<number | null>(null);

  // Proveedor rápido
  const [nuevoProveedor, setNuevoProveedor] = useState("");

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respCompras, respProv, respSuc, respInst, respPrest, respComp, respAcc] = await Promise.all([
        solicitarApi<ComprasPaginadas>("/api/logistica/compras"),
        solicitarApi<Tercero[]>("/api/logistica/terceros"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<InstrumentoBasico[]>("/api/finanzas/instrumentos?solo_liquidos=true").catch(() => []),
        solicitarApi<PrestamoBasico[]>("/api/finanzas/prestamos").catch(() => []),
        solicitarApi<ArticuloCatalogoBasico[]>("/api/catalogo/articulos?tipo=COMPONENTE").catch(() => []),
        solicitarApi<ArticuloCatalogoBasico[]>("/api/catalogo/articulos?tipo=ACCESORIO").catch(() => []),
      ]);
      setCompras(respCompras.elementos);
      setProveedores(respProv);
      setSucursales(respSuc);
      setInstrumentos(respInst.filter((i) => i.activo !== false));
      setPrestamos(respPrest.filter((p) => p.estado === "ACTIVO"));
      const mapaArt = new Map<number, ArticuloCatalogoBasico>();
      [...respComp, ...respAcc].forEach((a) => mapaArt.set(a.id, a));
      setArticulosComponentes(
        Array.from(mapaArt.values()).sort((a, b) =>
          a.descripcion.localeCompare(b.descripcion, "es")
        )
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las compras."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos);

  const manejarSubirArchivo = async (
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const archivo = e.target.files?.[0];
    if (!archivo) return;
    setError(null);
    setExito(null);
    setValidandoArchivo(true);
    try {
      const form = new FormData();
      form.append("archivo", archivo);
      const resultado = await subirArchivoApi<ValidacionArchivo>(
        "/api/logistica/compras/validar-archivo",
        form
      );
      setValidacion(resultado);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo validar el archivo."
      );
    } finally {
      setValidandoArchivo(false);
      e.target.value = "";
    }
  };

  const confirmarCargaDesdeArchivo = async () => {
    if (!validacion || !validacion.puede_confirmar) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const bodega = sucursales.find((s) => s.nombre === "Bodega");
      const equiposValidos = validacion.filas
        .filter((f) => f.serial)
        .map((f) => ({
          serial: f.serial,
          modelo: f.modelo,
          configuracion: f.configuracion,
          categoria: f.categoria,
          costo_compra_usd: f.costo_compra_usd ?? 0,
          precio_promo_usd: f.precio_promo_usd,
          ubicacion_id: bodega?.id ?? null,
        }));

      const montoTotal = equiposValidos.reduce(
        (acc, it) => acc + Number(it.costo_compra_usd || 0),
        0
      );

      const pagosLimpios = pagosArchivo
        .filter((p) => Number(p.monto_usd) > 0)
        .map((p) => ({
          tipo: p.tipo,
          monto_usd: Number(p.monto_usd),
          instrumento_id:
            p.tipo === "CONTADO" && p.instrumento_id
              ? Number(p.instrumento_id)
              : null,
          prestamo_id:
            p.tipo === "PRESTAMO" && p.prestamo_id
              ? Number(p.prestamo_id)
              : null,
          referencia: p.referencia.trim(),
          descripcion: p.descripcion.trim(),
        }));

      await solicitarApi("/api/logistica/compras", {
        method: "POST",
        body: JSON.stringify({
          origen: "IMPORTACION",
          fecha: fechaArchivo || fechaHoyCaracas(),
          factura_orden: validacion.nombre_archivo,
          monto_mercancia_usd: montoTotal,
          aduana_usd: Number(aduanaArchivo || 0),
          gastos_envio_venezuela_usd: Number(envioVzlaArchivo || 0),
          recibida: recibidaArchivo,
          equipos: equiposValidos,
          pagos_compra: pagosLimpios,
        }),
      });
      setValidacion(null);
      setPagosArchivo([]);
      setAduanaArchivo("0");
      setEnvioVzlaArchivo("0");
      setRecibidaArchivo(false);
      setExito(
        recibidaArchivo
          ? "Carga masiva confirmada y registrada en inventario disponible."
          : "Carga masiva confirmada y registrada en Inventario en Tránsito (1.1.06)."
      );
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "Error al confirmar carga masiva."
      );
    } finally {
      setGuardando(false);
    }
  };

  const crearProveedorRapido = async () => {
    if (nuevoProveedor.trim().length < 2) return;
    try {
      const creado = await solicitarApi<Tercero>("/api/logistica/terceros", {
        method: "POST",
        body: JSON.stringify({
          nombre: nuevoProveedor.trim(),
          tipo: "PROVEEDOR",
        }),
      });
      setProveedores((prev) => [...prev, creado]);
      setProveedorId(String(creado.id));
      setNuevoProveedor("");
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al crear proveedor."
      );
    }
  };

  const manejarCrearCompra = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);

    const equiposLimpios = equipos
      .filter((eq) => eq.serial.trim() !== "")
      .map((eq) => ({
        serial: eq.serial.trim(),
        modelo: eq.modelo.trim(),
        configuracion: eq.configuracion.trim(),
        costo_compra_usd:
          eq.costo_compra_usd === "" ? null : Number(eq.costo_compra_usd),
        precio_promo_usd: Number(eq.precio_promo_usd || 0),
        ubicacion_id: eq.ubicacion_id ? Number(eq.ubicacion_id) : null,
        estado:
          origen === "INVENTARIO_EXISTENTE" ? eq.estado : undefined,
      }));

    const componentesLimpios = componentesCompra
      .filter((c) => c.articulo_id !== "" || c.descripcion.trim() !== "")
      .map((c) => ({
        articulo_id: c.articulo_id ? Number(c.articulo_id) : null,
        descripcion: c.descripcion.trim(),
        sku: c.sku.trim().toUpperCase(),
        tipo: c.tipo,
        cantidad: Math.max(1, Number(c.cantidad || 1)),
        costo_unitario_usd:
          c.costo_unitario_usd === "" ? null : Number(c.costo_unitario_usd),
        precio_promo_usd:
          c.precio_promo_usd === "" ? null : Number(c.precio_promo_usd),
        ubicacion_id: c.ubicacion_id ? Number(c.ubicacion_id) : null,
      }));

    if (equiposLimpios.length === 0 && componentesLimpios.length === 0) {
      setError("Agrega al menos un equipo con serial o un componente detallado.");
      return;
    }

    const montoEquipos = equiposLimpios.reduce(
      (acc, eq) => acc + Number(eq.costo_compra_usd || 0),
      0
    );
    const montoComponentes = componentesLimpios.reduce(
      (acc, c) => acc + Number(c.costo_unitario_usd || 0) * Number(c.cantidad || 1),
      0
    );
    const monto = Number((montoEquipos + montoComponentes).toFixed(2));

    const pagosLimpios = pagosCompra
      .filter((p) => Number(p.monto_usd) > 0)
      .map((p) => ({
        tipo: p.tipo,
        monto_usd: Number(p.monto_usd),
        instrumento_id:
          p.tipo === "CONTADO" && p.instrumento_id
            ? Number(p.instrumento_id)
            : null,
        prestamo_id:
          p.tipo === "PRESTAMO" && p.prestamo_id
            ? Number(p.prestamo_id)
            : null,
        referencia: p.referencia.trim(),
        descripcion: p.descripcion.trim(),
      }));

    setGuardando(true);
    try {
      await solicitarApi("/api/logistica/compras", {
        method: "POST",
        body: JSON.stringify({
          origen,
          proveedor_id: proveedorId ? Number(proveedorId) : null,
          fecha,
          factura_orden: facturaOrden.trim(),
          monto_mercancia_usd: monto,
          aduana_usd: Number(aduanaUsd || 0),
          gastos_envio_venezuela_usd: Number(envioVzlaUsd || 0),
          llega_preparada: llegaPreparada,
          recibida: compraRecibida,
          nota: nota.trim(),
          equipos: equiposLimpios,
          componentes: componentesLimpios,
          pagos_compra: pagosLimpios,
        }),
      });
      setModalNueva(false);
      setFacturaOrden("");
      setNota("");
      setAduanaUsd("0");
      setEnvioVzlaUsd("0");
      setCompraRecibida(false);
      setPagosCompra([]);
      setComponentesCompra([]);
      setEquipos([
        {
          serial: "",
          modelo: "",
          configuracion: "",
          costo_compra_usd: "",
          precio_promo_usd: "",
          ubicacion_id: "",
          estado: "POR_PREPARAR",
        },
      ]);
      setExito(
        compraRecibida
          ? "Compra registrada y recibida en inventario."
          : "Compra registrada en Inventario en Tránsito (1.1.06)."
      );
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo crear la compra."
      );
    } finally {
      setGuardando(false);
    }
  };

  const confirmarRecepcionCompra = async (compra: CompraResumen) => {
    setRecibiendoId(compra.id);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{
        numero_compra: string;
        equipos_recibidos: number;
        reclasificado_usd: number;
      }>(`/api/logistica/compras/${compra.id}/recibir`, {
        method: "POST",
      });
      setExito(
        `Compra ${resp.numero_compra} recibida físicamente (${resp.equipos_recibidos} equipos · ${formatearUsd(resp.reclasificado_usd)} reclasificados de Inventario en Tránsito a Disponible).`
      );
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la recepción de la compra."
      );
    } finally {
      setRecibiendoId(null);
    }
  };

  const renderBloqueFinanciamiento = (
    lista: PagoCompraFormulario[],
    setLista: React.Dispatch<React.SetStateAction<PagoCompraFormulario[]>>,
    totalObjetivo: number
  ) => {
    const sumaPagos = lista.reduce((acc, p) => acc + Number(p.monto_usd || 0), 0);
    const pendiente = Math.max(0, totalObjetivo - sumaPagos);
    return (
      <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-xs font-black uppercase text-slate-800">
              Forma de Pago / Financiamiento (Contado · Crédito · Préstamo)
            </p>
            <p className="text-[11px] text-slate-500">
              Puedes combinar varios métodos (ej. Préstamo + Banco/Caja Tekio + Crédito Aduana). Lo no cubierto queda como saldo pendiente (CxP).
            </p>
          </div>
          <button
            type="button"
            onClick={() =>
              setLista((prev) => [
                ...prev,
                {
                  tipo: "CONTADO",
                  monto_usd: pendiente > 0 ? pendiente.toFixed(2) : "",
                  instrumento_id: "",
                  prestamo_id: "",
                  referencia: "",
                  descripcion: "",
                },
              ])
            }
            className="px-3 py-1.5 rounded-lg bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white border border-[#E85A28]/30 text-xs font-bold cursor-pointer transition-colors"
          >
            + Agregar método de pago
          </button>
        </div>

        {lista.length > 0 && (
          <div className="space-y-2">
            {lista.map((pago, idx) => (
              <div
                key={idx}
                className="grid grid-cols-1 sm:grid-cols-12 gap-2 p-2.5 rounded-lg bg-white border border-slate-200 items-center"
              >
                <select
                  value={pago.tipo}
                  onChange={(e) => {
                    const copia = [...lista];
                    copia[idx] = {
                      ...copia[idx],
                      tipo: e.target.value as TipoPagoCompra,
                      instrumento_id: "",
                      prestamo_id: "",
                    };
                    setLista(copia);
                  }}
                  className="sm:col-span-3 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold bg-white"
                >
                  <option value="CONTADO">Contado (Banco / Caja)</option>
                  <option value="PRESTAMO">Pagado con Préstamo</option>
                  <option value="CREDITO">A Crédito (CxP)</option>
                </select>

                {pago.tipo === "CONTADO" ? (
                  <select
                    value={pago.instrumento_id}
                    onChange={(e) => {
                      const copia = [...lista];
                      copia[idx] = { ...copia[idx], instrumento_id: e.target.value };
                      setLista(copia);
                    }}
                    className="sm:col-span-4 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                  >
                    <option value="">Cuenta / Caja Tekio (general)</option>
                    {instrumentos.map((inst) => (
                      <option key={inst.id} value={inst.id}>
                        {inst.nombre} ({inst.moneda})
                      </option>
                    ))}
                  </select>
                ) : pago.tipo === "PRESTAMO" ? (
                  <select
                    value={pago.prestamo_id}
                    onChange={(e) => {
                      const copia = [...lista];
                      copia[idx] = { ...copia[idx], prestamo_id: e.target.value };
                      setLista(copia);
                    }}
                    className="sm:col-span-4 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                  >
                    <option value="">Seleccionar préstamo activo...</option>
                    {prestamos.map((pr) => (
                      <option key={pr.id} value={pr.id}>
                        #{pr.id} · {pr.acreedor} ({formatearUsd(pr.monto_principal_usd)})
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    placeholder="Concepto crédito (ej. Aduana / Proveedor)"
                    value={pago.descripcion}
                    onChange={(e) => {
                      const copia = [...lista];
                      copia[idx] = { ...copia[idx], descripcion: e.target.value };
                      setLista(copia);
                    }}
                    className="sm:col-span-4 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                  />
                )}

                <input
                  type="number"
                  step="0.01"
                  min="0"
                  placeholder="Monto USD *"
                  value={pago.monto_usd}
                  onChange={(e) => {
                    const copia = [...lista];
                    copia[idx] = { ...copia[idx], monto_usd: e.target.value };
                    setLista(copia);
                  }}
                  className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-bold bg-white"
                />

                <input
                  type="text"
                  placeholder={pago.tipo === "CREDITO" ? "Nota" : "Ref / Nota"}
                  value={pago.tipo === "CREDITO" ? pago.referencia : pago.referencia}
                  onChange={(e) => {
                    const copia = [...lista];
                    copia[idx] = { ...copia[idx], referencia: e.target.value };
                    setLista(copia);
                  }}
                  className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                />

                <button
                  type="button"
                  onClick={() => setLista((prev) => prev.filter((_, i) => i !== idx))}
                  className="sm:col-span-1 inline-flex items-center justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs pt-1 border-t border-slate-200">
          <span>
            Total compra (mercancía + aduana + envío):{" "}
            <strong className="text-slate-900">{formatearUsd(totalObjetivo)}</strong>
          </span>
          <span>
            Distribuido: <strong className="text-emerald-700">{formatearUsd(sumaPagos)}</strong>
            {pendiente > 0.009 && (
              <>
                {" · "}Restante a CxP:{" "}
                <strong className="text-amber-700">{formatearUsd(pendiente)}</strong>
              </>
            )}
          </span>
        </div>
      </div>
    );
  };

  const comprasFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return compras;
    return compras.filter((c) =>
      [
        c.numero_compra,
        c.origen,
        c.proveedor || "",
        c.factura_orden || "",
        c.estado,
        c.fecha,
      ]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [compras, busqueda]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Compras e Importación Masiva
          </h2>
          <p className="text-sm text-slate-500">
            Registra compras manuales o importa archivos Excel/CSV con
            validación previa de seriales y costos.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-xl border border-neutral-200 bg-[#F6F6F6] p-1">
            <button
              type="button"
              onClick={() => setPestana("COMPRAS")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                pestana === "COMPRAS"
                  ? "bg-white text-[#191818] shadow-xs"
                  : "text-neutral-600 hover:text-[#191818]"
              }`}
            >
              Compras e Importaciones
            </button>
            <button
              type="button"
              onClick={() => setPestana("REQUISICIONES")}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                pestana === "REQUISICIONES"
                  ? "bg-[#E85A28] text-white shadow-xs"
                  : "text-neutral-600 hover:text-[#191818]"
              }`}
            >
              Requisiciones de Repuestos
            </button>
          </div>
          {pestana === "COMPRAS" && (
            <>
              <label className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white border border-slate-300 hover:bg-slate-50 text-sm font-bold text-slate-800 cursor-pointer">
                <Upload className="w-4 h-4 text-[#E85A28]" />
                <span>
                  {validandoArchivo ? "Validando..." : "Importar Excel/CSV"}
                </span>
                <input
                  type="file"
                  accept=".xlsx,.csv"
                  onChange={manejarSubirArchivo}
                  className="hidden"
                />
              </label>

              {(esDireccion || esAdmin) &&
                compras.some((c) => (c.saldo_pendiente_usd ?? 0) > 0) && (
                  <button
                    type="button"
                    onClick={() => {
                      const primera = compras.find(
                        (c) => (c.saldo_pendiente_usd ?? 0) > 0
                      );
                      if (primera) setCxpMercancia(primera);
                    }}
                    className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-white text-sm font-bold cursor-pointer shadow-xs"
                  >
                    <PackageCheck className="w-4 h-4" />
                    Abonar CxP con Mercancía
                  </button>
                )}

              <button
                type="button"
                onClick={() => setModalNueva(true)}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                Nueva compra
              </button>
            </>
          )}
        </div>
      </div>

      {pestana === "REQUISICIONES" ? (
        <PanelRequisicionesRepuestos />
      ) : (
        <>

      <PanelImportacionMasiva
        flujoInicial="compras_internacionales"
        alCompletar={() => void cargarDatos()}
      />

      <PanelTrackingsInternacionales compras={compras} />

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

      {/* Previsualización de archivo Excel/CSV */}
      {validacion && (
        <div className="bg-white rounded-2xl border-2 border-slate-300 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <FileSpreadsheet className="w-5 h-5 text-[#E85A28]" />
              <div>
                <h3 className="font-bold text-slate-900">
                  Previsualización: {validacion.nombre_archivo}
                </h3>
                <p className="text-xs text-slate-500">
                  Válidas: <strong>{validacion.filas_validas}</strong> · Con
                  errores:{" "}
                  <strong className="text-red-600">
                    {validacion.filas_con_error}
                  </strong>
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setValidacion(null)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Descartar
              </button>
              <button
                type="button"
                disabled={!validacion.puede_confirmar || guardando}
                onClick={() => void confirmarCargaDesdeArchivo()}
                className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] disabled:opacity-40 text-white text-xs font-bold cursor-pointer"
              >
                {guardando ? "Procesando..." : "Confirmar carga"}
              </button>
            </div>
          </div>

          {/* Datos financieros y estado de recepción para la importación */}
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Fecha de compra
              </label>
              <input
                type="date"
                value={fechaArchivo}
                onChange={(e) => setFechaArchivo(e.target.value)}
                className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Aduana USD
              </label>
              <input
                type="number"
                step="0.01"
                min="0"
                value={aduanaArchivo}
                onChange={(e) => setAduanaArchivo(e.target.value)}
                className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Envío a Venezuela USD
              </label>
              <input
                type="number"
                step="0.01"
                min="0"
                value={envioVzlaArchivo}
                onChange={(e) => setEnvioVzlaArchivo(e.target.value)}
                className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div className="flex items-end pb-1">
              <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={recibidaArchivo}
                  onChange={(e) => setRecibidaArchivo(e.target.checked)}
                />
                <span>
                  {recibidaArchivo
                    ? "Ya recibida (Inventario Disponible)"
                    : "En tránsito (1.1.06 Inventario en Tránsito)"}
                </span>
              </label>
            </div>
          </div>

          {renderBloqueFinanciamiento(
            pagosArchivo,
            setPagosArchivo,
            validacion.filas
              .filter((f) => f.serial)
              .reduce((acc, f) => acc + Number(f.costo_compra_usd || 0), 0) +
              Number(aduanaArchivo || 0) +
              Number(envioVzlaArchivo || 0)
          )}

          <div className="overflow-x-auto border border-slate-200 rounded-xl">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-2">Fila</th>
                  <th className="px-3 py-2">Serial</th>
                  <th className="px-3 py-2">Modelo</th>
                  <th className="px-3 py-2 text-right">Costo USD</th>
                  <th className="px-3 py-2">Validación</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {validacion.filas.map((f) => (
                  <tr
                    key={f.fila}
                    className={f.valida ? "bg-white" : "bg-red-50 text-red-800"}
                  >
                    <td className="px-3 py-2 font-bold">{f.fila}</td>
                    <td className="px-3 py-2 font-mono font-bold">
                      {f.serial || "—"}
                    </td>
                    <td className="px-3 py-2">{f.modelo || "—"}</td>
                    <td className="px-3 py-2 text-right">
                      {formatearUsd(f.costo_compra_usd)}
                    </td>
                    <td className="px-3 py-2">
                      {f.valida ? (
                        <span className="text-emerald-700 font-bold">OK</span>
                      ) : (
                        <span className="font-bold">
                          {f.errores.join(" · ")}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Buscador de compras */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4">
        <BuscadorTabla
          valor={busqueda}
          alCambiar={setBusqueda}
          placeholder="Buscar por nro. de compra, proveedor, factura/orden, origen, fecha o estado..."
          totalRegistros={compras.length}
          totalFiltrados={comprasFiltradas.length}
        />
      </div>

      {/* Tabla de compras */}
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
        ) : comprasFiltradas.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <ShoppingBag className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              No hay compras que coincidan.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Nro. Compra</th>
                  <th className="px-4 py-3">Fecha</th>
                  <th className="px-4 py-3">Origen</th>
                  <th className="px-4 py-3">Proveedor / Factura</th>
                  <th className="px-4 py-3 text-right">Equipos</th>
                  <th className="px-4 py-3 text-right">Monto USD</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {comprasFiltradas.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono font-bold text-slate-900">
                      {c.numero_compra}
                    </td>
                    <td className="px-4 py-3">{c.fecha}</td>
                    <td className="px-4 py-3 text-xs font-bold">{c.origen}</td>
                    <td className="px-4 py-3">
                      <p className="font-semibold">{c.proveedor}</p>
                      <p className="text-xs text-slate-500">
                        {c.factura_orden || "Sin factura"}
                      </p>
                      {c.nota && (
                        <p className="text-[11px] text-slate-600 mt-0.5 max-w-md leading-snug">
                          {c.nota}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right font-bold">
                      {c.total_equipos}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <p className="font-bold text-emerald-700">
                        {formatearUsd(c.monto_mercancia_usd)}
                      </p>
                      {(c.aduana_usd ?? 0) > 0 && (
                        <p className="text-[11px] text-slate-500">
                          Aduana: {formatearUsd(c.aduana_usd)}
                        </p>
                      )}
                      {(c.saldo_pendiente_usd ?? 0) > 0 && (
                        <p className="text-[11px] font-bold text-amber-700">
                          Por pagar: {formatearUsd(c.saldo_pendiente_usd)}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                          c.estado === "EN_TRANSITO"
                            ? "bg-amber-50 text-amber-800 border border-amber-200"
                            : c.estado === "RECIBIDA"
                              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                              : "bg-orange-50 text-[#C9461A]"
                        }`}
                      >
                        {c.estado === "EN_TRANSITO" ? "EN TRÁNSITO" : c.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                      <button
                        type="button"
                        onClick={() => setCompraEquiposModal(c)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-50 hover:bg-blue-600 text-blue-700 hover:text-white border border-blue-200 text-xs font-bold cursor-pointer transition-colors"
                      >
                        <Laptop className="w-3.5 h-3.5" />
                        Equipos / Editar
                      </button>
                      {(esDireccion || esAdmin) && (c.saldo_pendiente_usd ?? 0) > 0 && (
                        <button
                          type="button"
                          onClick={() => setCxpMercancia(c)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-orange-50 hover:bg-[#E85A28] text-[#C9461A] hover:text-white border border-orange-200 text-xs font-bold cursor-pointer transition-colors"
                        >
                          <PackageCheck className="w-3.5 h-3.5" />
                          Abonar con Mercancía
                        </button>
                      )}
                      {c.estado === "EN_TRANSITO" && (
                        <button
                          type="button"
                          disabled={recibiendoId === c.id}
                          onClick={() => void confirmarRecepcionCompra(c)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-bold cursor-pointer transition-colors"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          {recibiendoId === c.id ? "Recibiendo..." : "Marcar Recibida"}
                        </button>
                      )}
                      <Link
                        href={`/dashboard/logistica/recepcion?compra_id=${c.id}`}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white border border-[#E85A28]/30 text-xs font-bold transition-colors"
                      >
                        <ScanBarcode className="w-3.5 h-3.5" />
                        Recibir / Cargar Seriales
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal nueva compra */}
      {modalNueva && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full p-6 shadow-xl space-y-4 max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-black text-slate-900">
              Registrar compra / ingreso de equipos
            </h3>
            <form onSubmit={manejarCrearCompra} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Origen
                  </label>
                  <select
                    value={origen}
                    onChange={(e) => setOrigen(e.target.value as OrigenCompra)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    {ORIGENES.map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Fecha
                  </label>
                  <input
                    type="date"
                    required
                    value={fecha}
                    onChange={(e) => setFecha(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Factura / Orden
                  </label>
                  <input
                    type="text"
                    value={facturaOrden}
                    onChange={(e) => setFacturaOrden(e.target.value)}
                    placeholder="Ej: EBAY-2026-01"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Proveedor
                  </label>
                  <select
                    value={proveedorId}
                    onChange={(e) => setProveedorId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Sin proveedor</option>
                    {proveedores.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={nuevoProveedor}
                    onChange={(e) => setNuevoProveedor(e.target.value)}
                    placeholder="Crear proveedor rápido..."
                    className="flex-1 px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                  <button
                    type="button"
                    onClick={() => void crearProveedorRapido()}
                    className="px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold hover:bg-slate-100 cursor-pointer"
                  >
                    + Agregar
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Aduana USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={aduanaUsd}
                    onChange={(e) => setAduanaUsd(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Envío a Venezuela USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={envioVzlaUsd}
                    onChange={(e) => setEnvioVzlaUsd(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Nota / Detalle
                  </label>
                  <input
                    type="text"
                    value={nota}
                    onChange={(e) => setNota(e.target.value)}
                    placeholder="Observaciones de la compra..."
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              </div>

              <div className="flex flex-wrap gap-4">
                <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={compraRecibida}
                    onChange={(e) => setCompraRecibida(e.target.checked)}
                  />
                  <span>
                    {compraRecibida
                      ? "Compra ya recibida físicamente (entra a Inventario Disponible)"
                      : "Aún no recibida (entra a 1.1.06 Inventario en Tránsito)"}
                  </span>
                </label>

                <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={llegaPreparada}
                    onChange={(e) => setLlegaPreparada(e.target.checked)}
                  />
                  Llega preparada (entra directo como LISTO en lugar de POR_PREPARAR)
                </label>
              </div>

              {renderBloqueFinanciamiento(
                pagosCompra,
                setPagosCompra,
                equipos.reduce((acc, eq) => acc + Number(eq.costo_compra_usd || 0), 0) +
                  componentesCompra.reduce(
                    (acc, c) =>
                      acc + Number(c.costo_unitario_usd || 0) * Math.max(1, Number(c.cantidad || 1)),
                    0
                  ) +
                  Number(aduanaUsd || 0) +
                  Number(envioVzlaUsd || 0)
              )}

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-bold uppercase text-slate-600">
                    Equipos por serial (opcional si solo compras componentes)
                  </p>
                  <button
                    type="button"
                    onClick={() =>
                      setEquipos((prev) => [
                        ...prev,
                        {
                          serial: "",
                          modelo: "",
                          configuracion: "",
                          costo_compra_usd: "",
                          precio_promo_usd: "",
                          ubicacion_id: "",
                          estado: "POR_PREPARAR",
                        },
                      ])
                    }
                    className="text-xs font-bold text-[#E85A28] cursor-pointer"
                  >
                    + Añadir fila
                  </button>
                </div>

                {equipos.map((eq, idx) => (
                  <div
                    key={idx}
                    className="grid grid-cols-1 sm:grid-cols-6 gap-2 p-3 rounded-xl bg-slate-50 border border-slate-200"
                  >
                    <input
                      type="text"
                      required={componentesCompra.length === 0}
                      placeholder={
                        componentesCompra.length === 0 ? "Serial *" : "Serial (opcional)"
                      }
                      value={eq.serial}
                      onChange={(e) => {
                        const copia = [...equipos];
                        copia[idx] = { ...copia[idx], serial: e.target.value };
                        setEquipos(copia);
                      }}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-mono bg-white"
                    />
                    <input
                      type="text"
                      placeholder="Modelo"
                      value={eq.modelo}
                      onChange={(e) => {
                        const copia = [...equipos];
                        copia[idx] = { ...copia[idx], modelo: e.target.value };
                        setEquipos(copia);
                      }}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                    />
                    <input
                      type="number"
                      step="0.01"
                      placeholder="Costo USD *"
                      required={origen === "INVENTARIO_EXISTENTE"}
                      value={eq.costo_compra_usd}
                      onChange={(e) => {
                        const copia = [...equipos];
                        copia[idx] = {
                          ...copia[idx],
                          costo_compra_usd: e.target.value,
                        };
                        setEquipos(copia);
                      }}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                    />
                    <input
                      type="number"
                      step="0.01"
                      placeholder="Promo USD"
                      value={eq.precio_promo_usd}
                      onChange={(e) => {
                        const copia = [...equipos];
                        copia[idx] = {
                          ...copia[idx],
                          precio_promo_usd: e.target.value,
                        };
                        setEquipos(copia);
                      }}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                    />
                    <select
                      value={eq.ubicacion_id}
                      required={origen === "INVENTARIO_EXISTENTE"}
                      onChange={(e) => {
                        const copia = [...equipos];
                        copia[idx] = {
                          ...copia[idx],
                          ubicacion_id: e.target.value,
                        };
                        setEquipos(copia);
                      }}
                      className="px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                    >
                      <option value="">Ubicación (Bodega)</option>
                      {sucursales
                        .filter((s) => s.estado === "ACTIVA")
                        .map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.nombre}
                          </option>
                        ))}
                    </select>
                    <button
                      type="button"
                      onClick={() =>
                        setEquipos((prev) =>
                          prev.length > 1
                            ? prev.filter((_, i) => i !== idx)
                            : prev
                        )
                      }
                      className="inline-flex items-center justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))}
              </div>

              {/* Componentes y Accesorios detallados */}
              <div className="space-y-2 pt-2 border-t border-slate-200">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-bold uppercase text-slate-700">
                      Componentes y Accesorios detallados
                    </p>
                    <p className="text-[11px] text-slate-500">
                      Elige del catálogo o deja en &quot;Nuevo artículo&quot; y escribe la descripción para crearlo automáticamente.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setComponentesCompra((prev) => [
                        ...prev,
                        {
                          articulo_id: "",
                          descripcion: "",
                          sku: "",
                          tipo: "COMPONENTE",
                          cantidad: "1",
                          costo_unitario_usd: "",
                          precio_promo_usd: "",
                          ubicacion_id: "",
                        },
                      ])
                    }
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#FDF0EB] hover:bg-[#E85A28] text-[#E85A28] hover:text-white text-xs font-bold transition cursor-pointer"
                  >
                    + Añadir componente / accesorio
                  </button>
                </div>

                {componentesCompra.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/70 px-3 py-2.5 text-xs text-slate-500">
                    Sin componentes detallados en esta compra. Haz clic en <strong>+ Añadir componente / accesorio</strong> para cargar RAM, discos, cargadores, baterías, etc.
                  </div>
                ) : (
                  componentesCompra.map((comp, idx) => {
                    const subtotalComp =
                      Number(comp.costo_unitario_usd || 0) *
                      Math.max(1, Number(comp.cantidad || 1));
                    return (
                      <div
                        key={idx}
                        className="space-y-2 p-3 rounded-xl bg-[#FDF8F6] border border-[#E85A28]/25"
                      >
                        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                          <select
                            value={comp.articulo_id}
                            onChange={(e) => {
                              const copia = [...componentesCompra];
                              const selId = e.target.value;
                              const art = articulosComponentes.find(
                                (a) => String(a.id) === selId
                              );
                              copia[idx] = {
                                ...copia[idx],
                                articulo_id: selId,
                                descripcion: art ? art.descripcion : copia[idx].descripcion,
                                sku: art ? art.sku : copia[idx].sku,
                                tipo:
                                  art && art.tipo === "ACCESORIO"
                                    ? "ACCESORIO"
                                    : copia[idx].tipo,
                              };
                              setComponentesCompra(copia);
                            }}
                            className="sm:col-span-5 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                          >
                            <option value="">+ Nuevo componente / accesorio (escribir abajo)</option>
                            {articulosComponentes.map((a) => (
                              <option key={a.id} value={a.id}>
                                [{a.sku}] {a.descripcion} ({a.tipo})
                              </option>
                            ))}
                          </select>

                          <input
                            type="number"
                            min={1}
                            placeholder="Cant. *"
                            value={comp.cantidad}
                            onChange={(e) => {
                              const copia = [...componentesCompra];
                              copia[idx] = { ...copia[idx], cantidad: e.target.value };
                              setComponentesCompra(copia);
                            }}
                            className="sm:col-span-1 px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white text-center font-bold"
                          />

                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            placeholder="Costo c/u USD *"
                            value={comp.costo_unitario_usd}
                            onChange={(e) => {
                              const copia = [...componentesCompra];
                              copia[idx] = {
                                ...copia[idx],
                                costo_unitario_usd: e.target.value,
                              };
                              setComponentesCompra(copia);
                            }}
                            className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                          />

                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            placeholder="P. Venta unit. (dejar vacío)"
                            title="Precio de venta UNITARIO al público (opcional — dejar vacío para mantener el precio actual del catálogo)"
                            value={comp.precio_promo_usd}
                            onChange={(e) => {
                              const copia = [...componentesCompra];
                              copia[idx] = {
                                ...copia[idx],
                                precio_promo_usd: e.target.value,
                              };
                              setComponentesCompra(copia);
                            }}
                            className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                          />

                          <select
                            value={comp.ubicacion_id}
                            onChange={(e) => {
                              const copia = [...componentesCompra];
                              copia[idx] = {
                                ...copia[idx],
                                ubicacion_id: e.target.value,
                              };
                              setComponentesCompra(copia);
                            }}
                            className="sm:col-span-2 px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                          >
                            <option value="">Depósito (Bodega)</option>
                            {sucursales
                              .filter((s) => s.estado === "ACTIVA")
                              .map((s) => (
                                <option key={s.id} value={s.id}>
                                  {s.nombre}
                                </option>
                              ))}
                          </select>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center">
                          {!comp.articulo_id ? (
                            <>
                              <input
                                type="text"
                                placeholder="Descripción del componente nuevo *"
                                value={comp.descripcion}
                                onChange={(e) => {
                                  const copia = [...componentesCompra];
                                  copia[idx] = {
                                    ...copia[idx],
                                    descripcion: e.target.value,
                                  };
                                  setComponentesCompra(copia);
                                }}
                                className="sm:col-span-5 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                              />
                              <input
                                type="text"
                                placeholder="SKU (opcional)"
                                value={comp.sku}
                                onChange={(e) => {
                                  const copia = [...componentesCompra];
                                  copia[idx] = {
                                    ...copia[idx],
                                    sku: e.target.value.toUpperCase(),
                                  };
                                  setComponentesCompra(copia);
                                }}
                                className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs font-mono bg-white"
                              />
                              <select
                                value={comp.tipo}
                                onChange={(e) => {
                                  const copia = [...componentesCompra];
                                  copia[idx] = {
                                    ...copia[idx],
                                    tipo: e.target.value as "COMPONENTE" | "ACCESORIO",
                                  };
                                  setComponentesCompra(copia);
                                }}
                                className="sm:col-span-2 px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                              >
                                <option value="COMPONENTE">COMPONENTE</option>
                                <option value="ACCESORIO">ACCESORIO</option>
                              </select>
                            </>
                          ) : (
                            <div className="sm:col-span-9 text-[11px] text-slate-600 px-1">
                              Artículo del catálogo seleccionado:{" "}
                              <strong>{comp.descripcion}</strong>{" "}
                              {comp.sku ? `(${comp.sku})` : ""}
                            </div>
                          )}

                          <div className="sm:col-span-2 text-right text-xs font-bold text-[#191818]">
                            Sub: {formatearUsd(subtotalComp)}
                          </div>
                          <div className="sm:col-span-1 flex justify-end">
                            <button
                              type="button"
                              onClick={() =>
                                setComponentesCompra((prev) =>
                                  prev.filter((_, i) => i !== idx)
                                )
                              }
                              className="inline-flex items-center justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                              title="Quitar componente"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalNueva(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardando}
                  className="px-4 py-2 rounded-xl bg-[#E85A28] hover:bg-[#C9461A] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
                >
                  {guardando ? "Guardando..." : "Registrar compra"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {compraEquiposModal && (
        <ModalEquiposCompra
          compra={compraEquiposModal}
          sucursales={sucursales}
          alCerrar={() => setCompraEquiposModal(null)}
          alActualizarCompra={() => void cargarDatos()}
        />
      )}
      {cxpMercancia && (
        <ModalAbonarCxpMercancia
          cxp={{
            id: cxpMercancia.id,
            numero_compra: cxpMercancia.numero_compra,
            proveedor: cxpMercancia.proveedor,
            saldo_pendiente_usd: Number(cxpMercancia.saldo_pendiente_usd ?? 0),
          }}
          todasCxp={compras
            .filter((x) => (x.saldo_pendiente_usd ?? 0) > 0)
            .map((x) => ({
              id: x.id,
              numero_compra: x.numero_compra,
              proveedor: x.proveedor,
              saldo_pendiente_usd: Number(x.saldo_pendiente_usd ?? 0),
            }))}
          alCerrar={() => setCxpMercancia(null)}
          alCompletar={() => {
            setExito("Abono de CxP con mercancía registrado correctamente.");
            void cargarDatos();
          }}
        />
      )}
        </>
      )}
    </div>
  );
}
