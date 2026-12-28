"use client";

import React, { useRef, useState } from "react";
import { Camera, Download, Eye, Loader2, Trash2, Upload, X } from "lucide-react";
import { URL_BASE_API, obtenerToken } from "@/servicios/api";

export type TipoComprobanteEgreso = "GASTO" | "ADELANTO" | "COMPRA_CXP" | "PAGO";

interface Props {
  tipo: TipoComprobanteEgreso;
  id: number;
  tieneComprobante: boolean;
  comprobanteMime?: string | null;
  puedeEditar?: boolean;
  alCambiar?: () => void;
  onError?: (msg: string) => void;
}

export async function subirArchivoComprobanteEgreso(
  tipo: TipoComprobanteEgreso,
  id: number,
  archivo: File
): Promise<void> {
  const token = obtenerToken();
  const fd = new FormData();
  fd.append("archivo", archivo);
  const resp = await fetch(
    `${URL_BASE_API}/api/egresos/comprobante?tipo=${encodeURIComponent(tipo)}&id=${id}`,
    {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: fd,
    }
  );
  if (!resp.ok) {
    let detalle = "No se pudo subir el comprobante.";
    try {
      const err = await resp.json();
      if (err?.detail) detalle = String(err.detail);
    } catch {
      // ignore
    }
    throw new Error(detalle);
  }
}

export default function VisorComprobanteEgreso({
  tipo,
  id,
  tieneComprobante,
  comprobanteMime,
  puedeEditar = true,
  alCambiar,
  onError,
}: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [subiendo, setSubiendo] = useState(false);
  const [abierto, setAbierto] = useState(false);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [mimeReal, setMimeReal] = useState<string>(comprobanteMime || "image/jpeg");
  const [cargandoVista, setCargandoVista] = useState(false);

  const abrirVisor = async () => {
    setAbierto(true);
    setCargandoVista(true);
    try {
      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/egresos/comprobante?tipo=${encodeURIComponent(tipo)}&id=${id}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        }
      );
      if (!resp.ok) throw new Error("No se pudo cargar el comprobante.");
      const ct = resp.headers.get("Content-Type") || comprobanteMime || "image/jpeg";
      setMimeReal(ct);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return url;
      });
    } catch (err) {
      setAbierto(false);
      if (onError) {
        onError(err instanceof Error ? err.message : "No se pudo abrir el comprobante.");
      }
    } finally {
      setCargandoVista(false);
    }
  };

  const cerrarVisor = () => {
    setAbierto(false);
    if (blobUrl) {
      URL.revokeObjectURL(blobUrl);
      setBlobUrl(null);
    }
  };

  const manejarSubida = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setSubiendo(true);
    try {
      await subirArchivoComprobanteEgreso(tipo, id, file);
      if (alCambiar) alCambiar();
    } catch (err) {
      if (onError) {
        onError(err instanceof Error ? err.message : "No se pudo subir el comprobante.");
      }
    } finally {
      setSubiendo(false);
    }
  };

  const eliminar = async () => {
    if (!window.confirm("¿Eliminar el comprobante adjunto?")) return;
    setSubiendo(true);
    try {
      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/egresos/comprobante?tipo=${encodeURIComponent(tipo)}&id=${id}`,
        {
          method: "DELETE",
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        }
      );
      if (!resp.ok) throw new Error("No se pudo eliminar el comprobante.");
      cerrarVisor();
      if (alCambiar) alCambiar();
    } catch (err) {
      if (onError) {
        onError(err instanceof Error ? err.message : "Error al eliminar el comprobante.");
      }
    } finally {
      setSubiendo(false);
    }
  };

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp,application/pdf"
        className="hidden"
        onChange={(e) => void manejarSubida(e)}
      />

      {tieneComprobante ? (
        <button
          type="button"
          onClick={() => void abrirVisor()}
          title="Ver comprobante de pago adjunto"
          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-600 text-emerald-800 hover:text-white text-xs font-bold cursor-pointer transition"
        >
          <Eye className="w-3.5 h-3.5" />
          <span>Comprobante</span>
        </button>
      ) : puedeEditar ? (
        <button
          type="button"
          disabled={subiendo}
          onClick={() => inputRef.current?.click()}
          title="Subir foto o PDF del comprobante de pago"
          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-600 text-xs font-bold cursor-pointer transition disabled:opacity-50"
        >
          {subiendo ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Camera className="w-3.5 h-3.5 text-[#E85A28]" />}
          <span>{subiendo ? "Subiendo..." : "Foto"}</span>
        </button>
      ) : null}

      {abierto && (
        <div className="fixed inset-0 z-50 bg-black/65 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full max-h-[90vh] flex flex-col overflow-hidden shadow-2xl">
            <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between gap-2">
              <h3 className="text-sm font-black text-slate-900">
                Comprobante de Pago · {tipo} #{id}
              </h3>
              <div className="flex items-center gap-2">
                {blobUrl && (
                  <a
                    href={blobUrl}
                    download={`Comprobante_${tipo}_${id}.${mimeReal.includes("pdf") ? "pdf" : "jpg"}`}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#E85A28] hover:bg-[#C9461A] text-white text-xs font-bold"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Descargar
                  </a>
                )}
                {puedeEditar && (
                  <>
                    <button
                      type="button"
                      onClick={() => inputRef.current?.click()}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer"
                    >
                      <Upload className="w-3.5 h-3.5" />
                      Reemplazar
                    </button>
                    <button
                      type="button"
                      onClick={() => void eliminar()}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={cerrarVisor}
                  className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="p-4 flex-1 overflow-auto bg-slate-100 flex items-center justify-center min-h-[320px]">
              {cargandoVista || !blobUrl ? (
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Cargando comprobante...
                </div>
              ) : mimeReal.includes("pdf") ? (
                <iframe src={blobUrl} className="w-full h-[65vh] rounded-lg bg-white" />
              ) : (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={blobUrl}
                  alt={`Comprobante ${tipo} #${id}`}
                  className="max-h-[70vh] max-w-full rounded-lg shadow-sm object-contain"
                />
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
