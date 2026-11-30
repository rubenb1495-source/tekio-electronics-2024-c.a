"use client";

import React, { useEffect, useState } from "react";

const APP_ENV = (process.env.NEXT_PUBLIC_APP_ENV || "").trim().toLowerCase();

export default function BannerEntornoStaging() {
  const [mostrar, setMostrar] = useState(APP_ENV === "staging");

  useEffect(() => {
    if (APP_ENV === "production") {
      setMostrar(false);
      return;
    }
    if (APP_ENV === "staging") {
      setMostrar(true);
      return;
    }
    if (typeof window !== "undefined") {
      const host = (window.location.hostname || "").toLowerCase();
      if (host.includes("staging") || host.includes("localhost") || host === "127.0.0.1") {
        setMostrar(true);
      }
    }
  }, []);

  if (!mostrar) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="sticky top-0 z-[100] w-full bg-[#FEF3C7] border-b border-[#F59E0B]/50 text-[#92400E] px-4 py-1.5 text-center text-xs font-bold tracking-wide shadow-xs"
    >
      🧪 AMBIENTE DE PRUEBAS (STAGING) — Los datos registrados aquí NO afectan producción
    </div>
  );
}
