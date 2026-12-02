"use client";

import React from "react";
import { Smartphone } from "lucide-react";
import PanelVueltosBs from "@/components/PanelVueltosBs";
import { usarSesion } from "@/contexto/SesionContexto";
import { esRolAdministrativo } from "@/servicios/api";

export default function PaginaVueltosPagoMovil() {
  const { usuario } = usarSesion();
  const esAdmin = Boolean(usuario && esRolAdministrativo(usuario.rol));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 bg-white rounded-2xl border border-neutral-200 p-5">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-xl bg-[#FDF0EB] border border-[#E85A28]/30 flex items-center justify-center text-[#E85A28]">
            <Smartphone className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-2xl font-black text-[#191818]">
              Vueltos en Bs por Pago Móvil (Tasa USDT)
            </h2>
            <p className="text-xs text-neutral-500">
              Control de vueltos generados en POS · Conciliación directa con tesorería y contabilidad
            </p>
          </div>
        </div>
      </div>

      <PanelVueltosBs esAdmin={esAdmin} />
    </div>
  );
}
