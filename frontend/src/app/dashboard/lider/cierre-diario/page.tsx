"use client";

import React from "react";
import Link from "next/link";
import { ArrowLeft, FileSpreadsheet } from "lucide-react";
import VistaCierreDiarioComercial from "@/components/lider/VistaCierreDiarioComercial";

export default function PaginaCierreDiarioComercial() {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#191818] tracking-tight flex items-center gap-2">
            <FileSpreadsheet className="w-6 h-6 text-[#E85A28]" />
            Cierre Diario Comercial
          </h1>
          <p className="text-sm text-neutral-500">
            Reporte diario consolidado de todos los asesores listo para Gerencia (WhatsApp, PDF y Excel).
          </p>
        </div>
        <Link
          href="/dashboard/lider"
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 hover:bg-neutral-50"
        >
          <ArrowLeft className="w-4 h-4" />
          Volver al Panel del Líder
        </Link>
      </div>

      <VistaCierreDiarioComercial />
    </div>
  );
}
