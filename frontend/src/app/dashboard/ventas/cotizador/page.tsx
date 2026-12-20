"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Calculator,
  Check,
  CheckCircle2,
  ClipboardCopy,
  Cpu,
  FileText,
  HardDrive,
  Info,
  Laptop,
  MemoryStick,
  RefreshCw,
  Search,
  Sparkles,
  Store,
} from "lucide-react";
import { usarAutoRefresco } from "@/lib/autoSync";
import { copiarTextoPortapapeles } from "@/lib/whatsapp";
import {
  ErrorApi,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface StockPorSede {
  sucursal_id: number;
  sucursal_nombre: string;
  cantidad: number;
}

interface ModeloCotizador {
  clave_grupo: string;
  marca: string;
  modelo: string;
  cpu: string;
  ram: string;
  disco: string;
  pantalla: string;
  precio_contado_usd: number;
  precio_regular_usd: number;
  precio_bs_ref: number;
  stock_total: number;
  por_sede: StockPorSede[];
}

interface RespuestaModelos {
  total_modelos: number;
  total_unidades: number;
  tasa_bcv: number;
  porcentaje_recargo: number;
  fecha_tasa: string | null;
  sucursales: Array<{ id: number; nombre: string }>;
  modelos: ModeloCotizador[];
}

interface ExpansionItem {
  id: number;
  codigo: string;
  tipo: "RAM" | "DISCO";
  modalidad: "ADICIONAL" | "CAMBIO";
  etiqueta: string;
  descripcion: string;
  sku_componente_referencia: string | null;
  precio_venta_usd: number;
  activo: boolean;
  orden_visual: number;
}

interface RespuestaExpansiones {
  ram: ExpansionItem[];
  disco: ExpansionItem[];
  nota_traslado: string;
}

interface RespuestaCalculo {
  precio_base_usd: number;
  precio_expansion_ram_usd: number;
  precio_expansion_ssd_usd: number;
  precio_total_contado_usd: number;
  precio_total_regular_usd: number;
  tasa_bcv: number;
  porcentaje_recargo: number;
  fecha_tasa: string | null;
  precio_total_bs_ref: number;
  expansion_ram: ExpansionItem | null;
  expansion_ssd: ExpansionItem | null;
  cashea: {
    total_cashea_usd: number;
    total_cashea_bs: number;
    inicial_40_usd: number;
    cuota_40_x3_usd: number;
    inicial_50_usd: number;
    cuota_50_x3_usd: number;
    inicial_60_usd: number;
    cuota_60_x3_usd: number;
  } | null;
  nota_traslado: string;
}

export default function PaginaCotizadorStock() {
  const [busqueda, setBusqueda] = useState("");
  const [sucursalFiltro, setSucursalFiltro] = useState("");
  const [ramFiltro, setRamFiltro] = useState("");
  const [discoFiltro, setDiscoFiltro] = useState("");
  const [precioMin, setPrecioMin] = useState("");
  const [precioMax, setPrecioMax] = useState("");

  const [datosModelos, setDatosModelos] = useState<RespuestaModelos | null>(null);
  const [expansiones, setExpansiones] = useState<RespuestaExpansiones>({
    ram: [],
    disco: [],
    nota_traslado:
      "Si el cliente aprueba la expansión, el componente se traslada desde Depósito / Tekio Support a la tienda solicitante.",
  });

  const [modeloSel, setModeloSel] = useState<ModeloCotizador | null>(null);
  const [expansionRamId, setExpansionRamId] = useState<string>("");
  const [expansionSsdId, setExpansionSsdId] = useState<string>("");
  const [incluirCashea, setIncluirCashea] = useState<boolean>(true);
  const [calculo, setCalculo] = useState<RespuestaCalculo | null>(null);

  const [cargando, setCargando] = useState(true);
  const [calculando, setCalculando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (busqueda.trim()) qs.set("q", busqueda.trim());
      if (sucursalFiltro) qs.set("sucursal_id", sucursalFiltro);
      if (ramFiltro.trim()) qs.set("ram", ramFiltro.trim());
      if (discoFiltro.trim()) qs.set("disco", discoFiltro.trim());
      if (precioMin.trim()) qs.set("precio_min", precioMin.trim());
      if (precioMax.trim()) qs.set("precio_max", precioMax.trim());

      const [resMod, resExp] = await Promise.all([
        solicitarApi<RespuestaModelos>(
          `/api/ventas/cotizador/modelos-disponibles?${qs.toString()}`
        ),
        solicitarApi<RespuestaExpansiones>("/api/ventas/cotizador/expansiones"),
      ]);
      setDatosModelos(resMod);
      setExpansiones(resExp);
      setModeloSel((prev) => {
        if (!prev) return resMod.modelos[0] ?? null;
        const actualizado = resMod.modelos.find(
          (m) => m.clave_grupo === prev.clave_grupo
        );
        return actualizado ?? resMod.modelos[0] ?? null;
      });
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el cotizador de stock y expansiones."
      );
    } finally {
      setCargando(false);
    }
  }, [busqueda, sucursalFiltro, ramFiltro, discoFiltro, precioMin, precioMax]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarTodo();
    }, 200);
    return () => clearTimeout(t);
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  // Recalcular en vivo con el backend cuando cambia modelo o expansiones
  useEffect(() => {
    if (!modeloSel) {
      setCalculo(null);
      return;
    }
    let cancelado = false;
    setCalculando(true);
    solicitarApi<RespuestaCalculo>("/api/ventas/cotizador/calcular", {
      method: "POST",
      body: JSON.stringify({
        precio_base_usd: modeloSel.precio_contado_usd,
        expansion_ram_id: expansionRamId ? Number(expansionRamId) : null,
        expansion_ssd_id: expansionSsdId ? Number(expansionSsdId) : null,
        incluir_cashea: incluirCashea,
      }),
    })
      .then((res) => {
        if (!cancelado) setCalculo(res);
      })
      .catch((err) => {
        if (!cancelado) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudo calcular la cotización."
          );
        }
      })
      .finally(() => {
        if (!cancelado) setCalculando(false);
      });
    return () => {
      cancelado = true;
    };
  }, [modeloSel, expansionRamId, expansionSsdId, incluirCashea]);

  const textoWhatsapp = useMemo(() => {
    if (!modeloSel || !calculo) return "";
    const lineas: string[] = [
      "🟠 *TEKIO ELECTRONICS — COTIZACIÓN*",
      "",
      `💻 *Equipo:* ${modeloSel.marca} ${modeloSel.modelo}`,
      `⚙️ *Procesador:* ${modeloSel.cpu}`,
      `🧩 *RAM Base:* ${modeloSel.ram}${
        calculo.expansion_ram ? ` → *Expansión:* ${calculo.expansion_ram.etiqueta}` : ""
      }`,
      `💾 *Almacenamiento Base:* ${modeloSel.disco}${
        calculo.expansion_ssd ? ` → *Expansión:* ${calculo.expansion_ssd.etiqueta}` : ""
      }`,
      `🖥️ *Pantalla:* ${modeloSel.pantalla}`,
      "",
      "💵 *RESUMEN DE PRECIOS:*",
      `• Equipo Base: ${formatearUsd(calculo.precio_base_usd)}`,
    ];
    if (calculo.expansion_ram) {
      lineas.push(
        `• Expansión RAM (${calculo.expansion_ram.etiqueta}): +${formatearUsd(
          calculo.precio_expansion_ram_usd
        )}`
      );
    }
    if (calculo.expansion_ssd) {
      lineas.push(
        `• Expansión Disco (${calculo.expansion_ssd.etiqueta}): +${formatearUsd(
          calculo.precio_expansion_ssd_usd
        )}`
      );
    }
    lineas.push(
      `✅ *Total Contado (Divisas / USDT / Zelle):* *${formatearUsd(
        calculo.precio_total_contado_usd
      )}*`
    );
    if (calculo.precio_total_bs_ref > 0) {
      lineas.push(
        `🇻🇪 *Total en Bolívares (BCV ref.):* *${formatearBs(
          calculo.precio_total_bs_ref
        )}* (${formatearUsd(calculo.precio_total_regular_usd)} precio regular)`
      );
    }
    if (calculo.cashea) {
      lineas.push(
        `💳 *Referencia Cashea:* Inicial desde ${formatearUsd(
          calculo.cashea.inicial_40_usd
        )} (40%) + 3 cuotas de ${formatearUsd(calculo.cashea.cuota_40_x3_usd)}`
      );
    }
    lineas.push(
      "",
      "📋 *Condiciones comerciales:*",
      "• Equipos refurbished certificados.",
      "• *6 meses de garantía* por escrito.",
      "• Batería garantizada con aval mínimo de *2 horas*.",
      "• Incluye cargador.",
      "",
      "¿Te gustaría apartarlo o coordinar entrega? 😊"
    );
    return lineas.join("\n");
  }, [modeloSel, calculo]);

  const copiarWhatsapp = async () => {
    if (!textoWhatsapp) return;
    await copiarTextoPortapapeles(textoWhatsapp);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2500);
  };

  const urlPreNota = useMemo(() => {
    if (!modeloSel || !calculo) return "/dashboard/cotizaciones";
    const partesExp: string[] = [];
    if (calculo.expansion_ram) {
      partesExp.push(
        `RAM: ${calculo.expansion_ram.etiqueta} (+$${calculo.precio_expansion_ram_usd.toFixed(2)})`
      );
    }
    if (calculo.expansion_ssd) {
      partesExp.push(
        `Disco: ${calculo.expansion_ssd.etiqueta} (+$${calculo.precio_expansion_ssd_usd.toFixed(2)})`
      );
    }
    const qs = new URLSearchParams({
      modelo: `${modeloSel.marca} ${modeloSel.modelo}`,
      precio_usd: calculo.precio_total_contado_usd.toFixed(2),
      observaciones: partesExp.length
        ? `Expansión solicitada: ${partesExp.join(" | ")}. Traslado desde Depósito / Tekio Support.`
        : `Configuración base: ${modeloSel.cpu} / ${modeloSel.ram} / ${modeloSel.disco}.`,
    });
    return `/dashboard/cotizaciones?${qs.toString()}`;
  }, [modeloSel, calculo]);

  return (
    <div className="space-y-5">
      {/* Cabecera */}
      <div className="bg-white rounded-2xl border border-neutral-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <div className="w-9 h-9 rounded-xl bg-[#FDF0EB] text-[#E85A28] flex items-center justify-center">
              <Calculator className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-xl font-black text-[#191818]">
                Cotizador y Buscador de Stock
              </h1>
              <p className="text-xs text-neutral-500">
                Consulta disponibilidad por sede y calcula expansiones de RAM y Disco al instante.
              </p>
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {datosModelos && (
            <>
              <span className="px-3 py-1.5 rounded-xl bg-neutral-100 text-[#191818] font-bold">
                {datosModelos.total_modelos} modelos · {datosModelos.total_unidades} uds.
              </span>
              {datosModelos.tasa_bcv > 0 && (
                <span className="px-3 py-1.5 rounded-xl bg-[#FDF0EB] text-[#E85A28] font-bold border border-[#E85A28]/20">
                  BCV: {formatearBs(datosModelos.tasa_bcv)} · Recargo:{" "}
                  {datosModelos.porcentaje_recargo.toFixed(1)}%
                </span>
              )}
            </>
          )}
          <button
            type="button"
            onClick={() => void cargarTodo()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-neutral-200 bg-white hover:bg-neutral-50 text-neutral-700 font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Grid principal: Izquierda Buscador | Derecha Calculadora */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
        {/* PANEL IZQUIERDO: Buscador y Stock Agrupado */}
        <div className="xl:col-span-7 space-y-4">
          {/* Filtros */}
          <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-xs space-y-3">
            <div className="relative">
              <Search className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar por marca, modelo o procesador (ej. ThinkPad, Latitude, i5 8va, Ryzen 5)..."
                className="w-full pl-10 pr-4 py-2.5 rounded-xl border border-neutral-200 text-sm focus:outline-none focus:ring-2 focus:ring-[#E85A28]/30 focus:border-[#E85A28]"
              />
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              <select
                value={sucursalFiltro}
                onChange={(e) => setSucursalFiltro(e.target.value)}
                className="px-2.5 py-2 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:border-[#E85A28]"
              >
                <option value="">Todas las sedes</option>
                {(datosModelos?.sucursales ?? []).map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.nombre}
                  </option>
                ))}
              </select>

              <select
                value={ramFiltro}
                onChange={(e) => setRamFiltro(e.target.value)}
                className="px-2.5 py-2 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:border-[#E85A28]"
              >
                <option value="">RAM: Todas</option>
                <option value="4gb">4GB</option>
                <option value="8gb">8GB</option>
                <option value="12gb">12GB</option>
                <option value="16gb">16GB</option>
                <option value="32gb">32GB</option>
              </select>

              <select
                value={discoFiltro}
                onChange={(e) => setDiscoFiltro(e.target.value)}
                className="px-2.5 py-2 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:border-[#E85A28]"
              >
                <option value="">Disco: Todos</option>
                <option value="128">128GB</option>
                <option value="256">256GB</option>
                <option value="512">512GB</option>
                <option value="1tb">1TB</option>
              </select>

              <input
                type="number"
                min="0"
                step="10"
                value={precioMin}
                onChange={(e) => setPrecioMin(e.target.value)}
                placeholder="Min USD"
                className="px-2.5 py-2 rounded-xl border border-neutral-200 text-xs focus:outline-none focus:border-[#E85A28]"
              />
              <input
                type="number"
                min="0"
                step="10"
                value={precioMax}
                onChange={(e) => setPrecioMax(e.target.value)}
                placeholder="Max USD"
                className="px-2.5 py-2 rounded-xl border border-neutral-200 text-xs focus:outline-none focus:border-[#E85A28]"
              />
            </div>
          </div>

          {/* Listado de modelos agrupados */}
          <div className="space-y-2.5 max-h-[680px] overflow-y-auto pr-1">
            {cargando && !datosModelos ? (
              <div className="bg-white rounded-2xl border border-neutral-200 p-10 text-center text-sm text-neutral-500">
                Buscando equipos disponibles en inventario...
              </div>
            ) : (datosModelos?.modelos ?? []).length === 0 ? (
              <div className="bg-white rounded-2xl border border-neutral-200 p-10 text-center space-y-2">
                <Laptop className="w-8 h-8 text-neutral-300 mx-auto" />
                <p className="text-sm font-bold text-[#191818]">
                  No hay equipos disponibles con estos filtros
                </p>
                <p className="text-xs text-neutral-500">
                  Prueba limpiando el texto de búsqueda o cambiando la sede / capacidad.
                </p>
              </div>
            ) : (
              (datosModelos?.modelos ?? []).map((m) => {
                const seleccionado = modeloSel?.clave_grupo === m.clave_grupo;
                return (
                  <button
                    key={m.clave_grupo}
                    type="button"
                    onClick={() => {
                      setModeloSel(m);
                      setExpansionRamId("");
                      setExpansionSsdId("");
                    }}
                    className={`w-full text-left p-4 rounded-2xl border transition-all cursor-pointer ${
                      seleccionado
                        ? "bg-[#FDF0EB]/60 border-[#E85A28] ring-2 ring-[#E85A28]/20 shadow-sm"
                        : "bg-white border-neutral-200 hover:border-[#E85A28]/50 hover:shadow-xs"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 space-y-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="px-2 py-0.5 rounded-md bg-neutral-100 text-[10px] font-black uppercase tracking-wide text-neutral-700">
                            {m.marca}
                          </span>
                          <h3 className="text-sm font-black text-[#191818] truncate">
                            {m.modelo}
                          </h3>
                        </div>
                        <p className="text-xs text-neutral-600 flex items-center gap-1.5">
                          <Cpu className="w-3.5 h-3.5 text-neutral-400 shrink-0" />
                          <span className="truncate">{m.cpu}</span>
                        </p>
                        <div className="flex flex-wrap items-center gap-2 pt-0.5 text-[11px] font-semibold text-neutral-700">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-neutral-100">
                            <MemoryStick className="w-3 h-3 text-[#E85A28]" />
                            {m.ram}
                          </span>
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-neutral-100">
                            <HardDrive className="w-3 h-3 text-[#E85A28]" />
                            {m.disco}
                          </span>
                          <span className="px-2 py-0.5 rounded-lg bg-neutral-100">
                            {m.pantalla}
                          </span>
                        </div>
                      </div>

                      <div className="text-right shrink-0">
                        <p className="text-[10px] font-bold uppercase text-neutral-400">
                          Contado USD
                        </p>
                        <p className="text-lg font-black text-[#E85A28] leading-tight">
                          {formatearUsd(m.precio_contado_usd)}
                        </p>
                        {m.precio_bs_ref > 0 && (
                          <p className="text-[11px] text-neutral-500">
                            {formatearBs(m.precio_bs_ref)}
                          </p>
                        )}
                      </div>
                    </div>

                    {/* Badges de stock por sede */}
                    <div className="mt-3 pt-2.5 border-t border-neutral-100 flex flex-wrap items-center gap-1.5">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 text-[11px] font-bold">
                        Stock total: {m.stock_total}
                      </span>
                      {m.por_sede.map((s) => (
                        <span
                          key={s.sucursal_id}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-neutral-100 text-neutral-700 text-[11px] font-medium"
                        >
                          <Store className="w-3 h-3 text-neutral-400" />
                          {s.sucursal_nombre}: <strong>{s.cantidad}</strong>
                        </span>
                      ))}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* PANEL DERECHO: Calculadora de Expansiones */}
        <div className="xl:col-span-5 bg-white rounded-2xl border border-neutral-200 p-5 shadow-xs space-y-4 sticky top-4">
          <div className="flex items-center justify-between border-b border-neutral-100 pb-3">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-[#E85A28]" />
              <h2 className="text-base font-black text-[#191818]">
                Calculadora de Expansiones
              </h2>
            </div>
            {calculando && (
              <span className="text-[11px] text-[#E85A28] font-semibold">
                Calculando...
              </span>
            )}
          </div>

          {!modeloSel ? (
            <div className="py-12 text-center text-xs text-neutral-500">
              Selecciona un modelo del listado izquierdo para cotizar y agregar expansiones.
            </div>
          ) : (
            <>
              {/* Equipo seleccionado */}
              <div className="p-3.5 rounded-xl bg-neutral-50 border border-neutral-200 space-y-1">
                <p className="text-[11px] font-bold uppercase tracking-wide text-neutral-400">
                  Equipo seleccionado
                </p>
                <p className="text-sm font-black text-[#191818]">
                  {modeloSel.marca} {modeloSel.modelo}
                </p>
                <p className="text-xs text-neutral-600">
                  {modeloSel.cpu} · {modeloSel.ram} · {modeloSel.disco} · {modeloSel.pantalla}
                </p>
                <p className="text-xs font-bold text-[#E85A28] pt-0.5">
                  Precio Base Contado: {formatearUsd(modeloSel.precio_contado_usd)}
                </p>
              </div>

              {/* Selectores de Expansión (siempre habilitados, sin bloqueo de stock) */}
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-bold text-[#191818] mb-1">
                    Expansión de RAM
                  </label>
                  <select
                    value={expansionRamId}
                    onChange={(e) => setExpansionRamId(e.target.value)}
                    className="w-full px-3 py-2.5 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-[#E85A28]/30 focus:border-[#E85A28]"
                  >
                    <option value="">Sin expansión de RAM (mantener {modeloSel.ram})</option>
                    {expansiones.ram.map((exp) => (
                      <option key={exp.id} value={String(exp.id)}>
                        {exp.etiqueta} — +{formatearUsd(exp.precio_venta_usd)} ({exp.modalidad})
                      </option>
                    ))}
                  </select>
                  {expansiones.ram.length === 0 && (
                    <p className="text-[11px] text-amber-600 mt-1">
                      Aún no hay precios activos de expansión de RAM cargados por Administración.
                    </p>
                  )}
                </div>

                <div>
                  <label className="block text-xs font-bold text-[#191818] mb-1">
                    Expansión de Disco (SSD)
                  </label>
                  <select
                    value={expansionSsdId}
                    onChange={(e) => setExpansionSsdId(e.target.value)}
                    className="w-full px-3 py-2.5 rounded-xl border border-neutral-200 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-[#E85A28]/30 focus:border-[#E85A28]"
                  >
                    <option value="">Sin expansión de Disco (mantener {modeloSel.disco})</option>
                    {expansiones.disco.map((exp) => (
                      <option key={exp.id} value={String(exp.id)}>
                        {exp.etiqueta} — +{formatearUsd(exp.precio_venta_usd)} ({exp.modalidad})
                      </option>
                    ))}
                  </select>
                  {expansiones.disco.length === 0 && (
                    <p className="text-[11px] text-amber-600 mt-1">
                      Aún no hay precios activos de expansión de Disco cargados por Administración.
                    </p>
                  )}
                </div>

                <label className="inline-flex items-center gap-2 text-xs text-neutral-700 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={incluirCashea}
                    onChange={(e) => setIncluirCashea(e.target.checked)}
                    className="rounded border-neutral-300 text-[#E85A28] focus:ring-[#E85A28]"
                  />
                  Incluir referencia de cuotas Cashea
                </label>
              </div>

              {/* Nota visible de traslado */}
              <div className="p-3 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/25 text-xs text-[#9A3412] flex items-start gap-2">
                <Info className="w-4 h-4 shrink-0 mt-0.5 text-[#E85A28]" />
                <span>{expansiones.nota_traslado}</span>
              </div>

              {/* Resumen de Totales */}
              {calculo && (
                <div className="rounded-2xl border border-neutral-200 bg-neutral-50/70 p-4 space-y-2.5">
                  <div className="flex justify-between text-xs text-neutral-600">
                    <span>Precio Base</span>
                    <span className="font-bold text-[#191818]">
                      {formatearUsd(calculo.precio_base_usd)}
                    </span>
                  </div>
                  {calculo.precio_expansion_ram_usd > 0 && (
                    <div className="flex justify-between text-xs text-neutral-600">
                      <span>+ RAM ({calculo.expansion_ram?.etiqueta})</span>
                      <span className="font-bold text-[#191818]">
                        +{formatearUsd(calculo.precio_expansion_ram_usd)}
                      </span>
                    </div>
                  )}
                  {calculo.precio_expansion_ssd_usd > 0 && (
                    <div className="flex justify-between text-xs text-neutral-600">
                      <span>+ Disco ({calculo.expansion_ssd?.etiqueta})</span>
                      <span className="font-bold text-[#191818]">
                        +{formatearUsd(calculo.precio_expansion_ssd_usd)}
                      </span>
                    </div>
                  )}

                  <div className="border-t border-neutral-200 pt-2.5 flex items-baseline justify-between">
                    <span className="text-xs font-black uppercase text-[#191818]">
                      Total Contado USD
                    </span>
                    <span className="text-2xl font-black text-[#E85A28]">
                      {formatearUsd(calculo.precio_total_contado_usd)}
                    </span>
                  </div>

                  {calculo.precio_total_bs_ref > 0 && (
                    <div className="pt-1 flex items-baseline justify-between text-xs">
                      <span className="text-neutral-600">
                        Total en Bs. (BCV + {calculo.porcentaje_recargo.toFixed(1)}%)
                      </span>
                      <div className="text-right">
                        <p className="text-sm font-black text-[#191818]">
                          {formatearBs(calculo.precio_total_bs_ref)}
                        </p>
                        <p className="text-[11px] text-neutral-500">
                          Regular: {formatearUsd(calculo.precio_total_regular_usd)}
                        </p>
                      </div>
                    </div>
                  )}

                  {calculo.cashea && (
                    <div className="mt-2 pt-2.5 border-t border-neutral-200 space-y-1 text-[11px] text-neutral-600">
                      <p className="font-bold text-[#191818]">Referencia Cashea:</p>
                      <div className="grid grid-cols-3 gap-1.5 text-center">
                        <div className="p-1.5 rounded-lg bg-white border border-neutral-200">
                          <p className="text-[10px] text-neutral-400">Inicial 40%</p>
                          <p className="font-bold text-[#191818]">
                            {formatearUsd(calculo.cashea.inicial_40_usd)}
                          </p>
                          <p className="text-[10px] text-neutral-500">
                            3× {formatearUsd(calculo.cashea.cuota_40_x3_usd)}
                          </p>
                        </div>
                        <div className="p-1.5 rounded-lg bg-white border border-neutral-200">
                          <p className="text-[10px] text-neutral-400">Inicial 50%</p>
                          <p className="font-bold text-[#191818]">
                            {formatearUsd(calculo.cashea.inicial_50_usd)}
                          </p>
                          <p className="text-[10px] text-neutral-500">
                            3× {formatearUsd(calculo.cashea.cuota_50_x3_usd)}
                          </p>
                        </div>
                        <div className="p-1.5 rounded-lg bg-white border border-neutral-200">
                          <p className="text-[10px] text-neutral-400">Inicial 60%</p>
                          <p className="font-bold text-[#191818]">
                            {formatearUsd(calculo.cashea.inicial_60_usd)}
                          </p>
                          <p className="text-[10px] text-neutral-500">
                            3× {formatearUsd(calculo.cashea.cuota_60_x3_usd)}
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Botones de cierre */}
              <div className="space-y-2 pt-1">
                <button
                  type="button"
                  onClick={() => void copiarWhatsapp()}
                  disabled={!calculo}
                  className="w-full py-3 px-4 rounded-xl bg-[#E85A28] hover:bg-[#d14d20] disabled:opacity-50 text-white font-bold text-sm inline-flex items-center justify-center gap-2 shadow-xs transition-colors cursor-pointer"
                >
                  {copiado ? (
                    <>
                      <CheckCircle2 className="w-4 h-4" />
                      ¡Cotización copiada para WhatsApp!
                    </>
                  ) : (
                    <>
                      <ClipboardCopy className="w-4 h-4" />
                      Copiar Cotización para WhatsApp
                    </>
                  )}
                </button>

                <Link
                  href={urlPreNota}
                  className="w-full py-2.5 px-4 rounded-xl border border-neutral-300 bg-white hover:bg-neutral-50 text-[#191818] font-bold text-xs inline-flex items-center justify-center gap-2 transition-colors"
                >
                  <FileText className="w-4 h-4 text-[#E85A28]" />
                  Crear Pre-Nota / Cotización con esta Configuración
                </Link>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
