"use client";

import React from "react";
import Link from "next/link";
import { AlertTriangle, ArrowLeft } from "lucide-react";
import VistaDemandaSinStock from "@/components/lider/VistaDemandaSinStock";

export default function PaginaDemandaSinStock() {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#191818] tracking-tight flex items-center gap-2">
            <AlertTriangle className="w-6 h-6 text-[#E85A28]" />
            Demanda Insatisfecha (Productos sin Stock)
          </h1>
          <p className="text-sm text-neutral-500">
            Registra en segundos lo que piden los clientes y no tenemos en inventario para planificar compras futuras.
          </p>
        </div>
        <Link
          href="/dashboard/ventas"
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-neutral-300 text-xs font-bold text-neutral-700 hover:bg-neutral-50"
        >
          <ArrowLeft className="w-4 h-4" />
          Ir a Ventas
        </Link>
      </div>

      <VistaDemandaSinStock />
    </div>
  );
}
