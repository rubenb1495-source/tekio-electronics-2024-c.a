"use client";

import React, { useState } from "react";
import { FileDown, Loader2 } from "lucide-react";
import { abrirPdfEnPestanaApi, descargarPdfApi } from "@/servicios/api";

export type TipoReciboEgreso =
  | "GASTO"
  | "COMPRA_CXP"
  | "NOMINA_PERSONAL"
  | "ADELANTO"
  | "DEVOLUCION"
  | "CUENTA_CORRIENTE"
  | "PRESTAMO";

interface Props {
  tipo: TipoReciboEgreso;
  id: number;
  etiqueta?: string;
  modo?: "abrir" | "descargar";
  nombreArchivo?: string;
  compacto?: boolean;
  onError?: (mensaje: string) => void;
}

export default function BotonReciboEgresoPdf({
  tipo,
  id,
  etiqueta = "Recibo PDF",
  modo = "descargar",
  nombreArchivo,
  compacto = true,
  onError,
}: Props) {
  const [cargando, setCargando] = useState(false);

  const manejarClick = async () => {
    setCargando(true);
    try {
      const ruta = `/api/egresos/recibo-pdf?tipo=${encodeURIComponent(tipo)}&id=${id}`;
      const archivo = nombreArchivo || `Recibo_Egreso_${tipo}_${id}.pdf`;
      if (modo === "abrir") {
        await abrirPdfEnPestanaApi(ruta);
      } else {
        await descargarPdfApi(ruta, archivo);
      }
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "No se pudo generar el comprobante de egreso en PDF.";
      if (onError) onError(msg);
    } finally {
      setCargando(false);
    }
  };

  return (
    <button
      type="button"
      disabled={cargando}
      onClick={() => void manejarClick()}
      title="Descargar Comprobante de Egreso / Recibo de Pago en PDF (formato oficial Tekio)"
      className={
        compacto
          ? "inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-orange-200 bg-orange-50 hover:bg-[#E85A28] text-[#C9461A] hover:text-white text-xs font-bold cursor-pointer transition disabled:opacity-50"
          : "inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-orange-200 bg-orange-50 hover:bg-[#E85A28] text-[#C9461A] hover:text-white text-xs font-bold cursor-pointer transition disabled:opacity-50"
      }
    >
      {cargando ? (
        <Loader2 className="w-3.5 h-3.5 animate-spin" />
      ) : (
        <FileDown className="w-3.5 h-3.5" />
      )}
      <span>{cargando ? "Generando..." : etiqueta}</span>
    </button>
  );
}
