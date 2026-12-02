"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { startAuthentication } from "@simplewebauthn/browser";
import type { PublicKeyCredentialRequestOptionsJSON } from "@simplewebauthn/browser";
import { AlertCircle, ArrowRight, CheckCircle2, Fingerprint, Loader2, Lock, Mail, Sparkles } from "lucide-react";
import LogoTekio from "@/components/LogoTekio";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { RespuestaLogin } from "@/tipos/dominio";

const GOOGLE_CLIENT_ID = (process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID || "").trim();

interface GoogleCredentialResponse {
  credential?: string;
}

interface GoogleAccountsId {
  initialize: (config: {
    client_id: string;
    callback: (resp: GoogleCredentialResponse) => void;
    auto_select?: boolean;
    cancel_on_tap_outside?: boolean;
  }) => void;
  renderButton: (
    parent: HTMLElement,
    options: {
      theme?: "outline" | "filled_blue" | "filled_black";
      size?: "large" | "medium" | "small";
      text?: "signin_with" | "signup_with" | "continue_with" | "signin";
      shape?: "rectangular" | "pill" | "circle" | "square";
      logo_alignment?: "left" | "center";
      width?: string | number;
      locale?: string;
    }
  ) => void;
}

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: GoogleAccountsId;
      };
    };
  }
}

export default function PaginaLogin() {
  const {
    usuario,
    cargandoSesion,
    iniciarSesion,
    iniciarSesionGoogle,
    establecerSesionDirecta,
  } = usarSesion();
  const router = useRouter();
  const contenedorGoogleRef = useRef<HTMLDivElement | null>(null);
  const [enviandoGoogle, setEnviandoGoogle] = useState(false);

  // Passkey biométrico (FaceID / Huella / Windows Hello)
  const [enviandoPasskey, setEnviandoPasskey] = useState(false);

  // Magic Link de respaldo
  const [mostrarMagic, setMostrarMagic] = useState(false);
  const [correoMagic, setCorreoMagic] = useState("");
  const [enviandoMagic, setEnviandoMagic] = useState(false);
  const [mensajeMagic, setMensajeMagic] = useState<string | null>(null);

  const [correo, setCorreo] = useState("");
  const [clave, setClave] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Recuperación de contraseña olvidada
  const [modalRec, setModalRec] = useState(false);
  const [usuarioRec, setUsuarioRec] = useState("");
  const [codigoRec, setCodigoRec] = useState("");
  const [nuevaClaveRec, setNuevaClaveRec] = useState("");
  const [confClaveRec, setConfClaveRec] = useState("");
  const [enviandoRec, setEnviandoRec] = useState(false);
  const [recError, setRecError] = useState<string | null>(null);
  const [recEstado, setRecEstado] = useState<{ modo: string; mensaje: string } | null>(null);

  const solicitarRecuperacion = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setRecError(null);
    setRecEstado(null);
    setEnviandoRec(true);
    try {
      const resp = await solicitarApi<{ modo: string; mensaje: string }>(
        "/api/auth/solicitar-recuperacion",
        {
          method: "POST",
          body: JSON.stringify({ usuario: usuarioRec.trim() }),
        }
      );
      setRecEstado(resp);
    } catch (err) {
      setRecError(
        err instanceof ErrorApi ? err.message : "No se pudo procesar la solicitud."
      );
    } finally {
      setEnviandoRec(false);
    }
  };

  const confirmarRecuperacion = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setRecError(null);
    setEnviandoRec(true);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        "/api/auth/confirmar-recuperacion",
        {
          method: "POST",
          body: JSON.stringify({
            usuario: usuarioRec.trim(),
            codigo: codigoRec.trim(),
            nueva_clave: nuevaClaveRec,
            confirmar_clave: confClaveRec,
          }),
        }
      );
      setRecEstado({ modo: "COMPLETADO", mensaje: resp.mensaje });
      setCodigoRec("");
      setNuevaClaveRec("");
      setConfClaveRec("");
    } catch (err) {
      setRecError(
        err instanceof ErrorApi ? err.message : "No se pudo restablecer la contraseña."
      );
    } finally {
      setEnviandoRec(false);
    }
  };

  useEffect(() => {
    if (!cargandoSesion && usuario) {
      router.replace("/dashboard/tasas");
    }
  }, [usuario, cargandoSesion, router]);

  const manejarCredencialGoogle = useCallback(
    async (resp: GoogleCredentialResponse) => {
      const credencial = (resp?.credential || "").trim();
      if (!credencial) {
        setError("No se recibió la credencial de Google. Intenta nuevamente.");
        return;
      }
      setError(null);
      setEnviandoGoogle(true);
      try {
        await iniciarSesionGoogle(credencial);
        router.replace("/dashboard/tasas");
      } catch (err) {
        if (err instanceof ErrorApi) {
          setError(err.message);
        } else {
          setError("No se pudo validar el acceso con Google.");
        }
      } finally {
        setEnviandoGoogle(false);
      }
    },
    [iniciarSesionGoogle, router]
  );

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID) return;

    const inicializarBoton = () => {
      const gsi = window.google?.accounts?.id;
      const nodo = contenedorGoogleRef.current;
      if (!gsi || !nodo) return;
      gsi.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: (r) => {
          void manejarCredencialGoogle(r);
        },
        auto_select: false,
        cancel_on_tap_outside: true,
      });
      nodo.innerHTML = "";
      gsi.renderButton(nodo, {
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        logo_alignment: "left",
        width: 340,
        locale: "es",
      });
    };

    if (window.google?.accounts?.id) {
      inicializarBoton();
      return;
    }

    const existente = document.querySelector<HTMLScriptElement>(
      'script[src="https://accounts.google.com/gsi/client"]'
    );
    if (existente) {
      existente.addEventListener("load", inicializarBoton);
      return () => existente.removeEventListener("load", inicializarBoton);
    }

    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.onload = inicializarBoton;
    document.head.appendChild(script);
    return () => {
      script.onload = null;
    };
  }, [manejarCredencialGoogle]);

  const manejarEnvio = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);

    if (!correo.trim() || !clave) {
      setError("Ingresa tu nombre de usuario o correo y tu clave de acceso.");
      return;
    }

    setEnviando(true);
    try {
      await iniciarSesion(correo.trim(), clave);
      router.replace("/dashboard/tasas");
    } catch (err) {
      if (err instanceof ErrorApi) {
        setError(err.message);
      } else {
        setError("Ocurrió un error inesperado al iniciar sesión.");
      }
    } finally {
      setEnviando(false);
    }
  };

  const manejarAccesoPasskey = async () => {
    setError(null);
    if (typeof window === "undefined" || !window.PublicKeyCredential) {
      setError("Este navegador no soporta acceso biométrico Passkey (WebAuthn).");
      return;
    }
    setEnviandoPasskey(true);
    try {
      const opciones = await solicitarApi<
        PublicKeyCredentialRequestOptionsJSON & { challenge_token?: string }
      >("/api/auth/passkey/login/options", {
        method: "POST",
        body: JSON.stringify({
          email: correo.includes("@") ? correo.trim() : "",
        }),
      });
      const { challenge_token, ...optionsJSON } = opciones;
      const assertion = await startAuthentication({ optionsJSON });
      const resp = await solicitarApi<RespuestaLogin>(
        "/api/auth/passkey/login/verify",
        {
          method: "POST",
          body: JSON.stringify({
            credential: assertion,
            challenge_token,
          }),
        }
      );
      await establecerSesionDirecta(resp);
      router.replace("/dashboard/tasas");
    } catch (err) {
      if (err instanceof ErrorApi) {
        setError(err.message);
      } else if (err instanceof Error && err.name === "NotAllowedError") {
        setError("Autenticación biométrica cancelada o no completada.");
      } else {
        setError("No se pudo iniciar sesión con Passkey en este dispositivo.");
      }
    } finally {
      setEnviandoPasskey(false);
    }
  };

  const solicitarEnlaceMagico = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setMensajeMagic(null);
    const emailLimpio = correoMagic.trim();
    if (!emailLimpio || !emailLimpio.includes("@")) {
      setError("Ingresa un correo electrónico válido para enviar el enlace mágico.");
      return;
    }
    setEnviandoMagic(true);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        "/api/auth/magic-link/solicitar",
        {
          method: "POST",
          body: JSON.stringify({ email: emailLimpio }),
        }
      );
      setMensajeMagic(resp.mensaje);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo solicitar el enlace mágico."
      );
    } finally {
      setEnviandoMagic(false);
    }
  };

  return (
    <div className="min-h-screen relative flex items-center justify-center p-4 sm:p-8 overflow-hidden">
      {/* Marca de agua ambiental sutil */}
      <div
        aria-hidden="true"
        className="pointer-events-none select-none fixed inset-0 flex items-center justify-center opacity-[0.04]"
      >
        <img
          src="/brand/tekio-isotipo.png"
          alt=""
          className="w-[460px] h-[460px] object-contain"
        />
      </div>

      {/* Tarjeta translúcida corporativa */}
      <div className="relative z-10 w-full max-w-md rounded-3xl bg-white/80 backdrop-blur-xl border border-white/70 shadow-xl overflow-hidden">
        {/* Acento gráfico superior en Naranja Tekio (#E85A28) */}
        <div className="h-1.5 w-full bg-[#E85A28]" />

        <div className="p-7 sm:p-9 space-y-6">
          <div className="text-center space-y-3">
            <div className="flex justify-center">
              <LogoTekio variante="horizontal" tema="claro" tamano="lg" />
            </div>
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#FDF0EB] text-[#E85A28] text-[11px] font-bold uppercase tracking-wider">
                Sistema Administrativo
              </span>
              <p className="text-xs font-medium text-neutral-500">
                Somos tu solución · TEKIO ELECTRONICS 2024, C.A. (RIF
                J-50637518-4)
              </p>
            </div>
          </div>

          <form onSubmit={manejarEnvio} className="space-y-4">
            {error && (
              <div
                className={`flex items-start gap-2.5 rounded-xl p-3.5 text-sm ${
                  error.toLowerCase().includes("bloquead")
                    ? "bg-red-600 text-white border border-red-700 font-bold shadow-sm"
                    : "bg-red-50/90 border border-red-200 text-red-700"
                }`}
              >
                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div className="space-y-1.5">
              <label
                htmlFor="correo"
                className="block text-xs font-bold text-[#191818] uppercase tracking-wider"
              >
                Usuario (Nombre) o Correo
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="correo"
                  type="text"
                  required
                  autoComplete="username"
                  value={correo}
                  onChange={(e) => setCorreo(e.target.value)}
                  placeholder="Tu nombre de usuario (o correo)"
                  className="w-full pl-10 pr-3.5 py-2.5 rounded-xl border border-neutral-200 bg-white/90 text-sm text-[#191818] placeholder:text-neutral-400"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="clave"
                className="block text-xs font-bold text-[#191818] uppercase tracking-wider"
              >
                Clave de acceso
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="clave"
                  type="password"
                  required
                  autoComplete="current-password"
                  value={clave}
                  onChange={(e) => setClave(e.target.value)}
                  placeholder="••••••••"
                  className="w-full pl-10 pr-3.5 py-2.5 rounded-xl border border-neutral-200 bg-white/90 text-sm text-[#191818] placeholder:text-neutral-400"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={enviando}
              className="w-full inline-flex items-center justify-center gap-2 py-3 px-4 rounded-xl bg-[#E85A28] hover:bg-[#D14D1F] disabled:opacity-60 text-white font-bold text-sm shadow-sm transition-colors cursor-pointer"
            >
              <span>
                {enviando ? "Validando credenciales..." : "Ingresar al sistema"}
              </span>
              {!enviando && <ArrowRight className="w-4 h-4" />}
            </button>

            <div className="text-center pt-1">
              <button
                type="button"
                onClick={() => {
                  setModalRec(true);
                  setUsuarioRec(correo);
                  setRecEstado(null);
                  setRecError(null);
                }}
                className="text-xs font-bold text-[#E85A28] hover:underline cursor-pointer"
              >
                ¿Olvidaste tu contraseña?
              </button>
            </div>
          </form>

          {/* Acceso sin contraseña: Passkey + Google + Magic Link */}
          <div className="space-y-3 pt-1">
            <div className="relative flex items-center justify-center">
              <div className="w-full border-t border-neutral-200" />
              <span className="px-3 bg-white/90 text-[11px] font-semibold text-neutral-400 uppercase tracking-wider shrink-0">
                acceso rápido
              </span>
              <div className="w-full border-t border-neutral-200" />
            </div>

            <button
              type="button"
              onClick={() => void manejarAccesoPasskey()}
              disabled={enviandoPasskey}
              className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl border-2 border-[#191818]/15 bg-[#F6F6F6] hover:bg-neutral-200/70 disabled:opacity-60 text-[#191818] font-bold text-sm transition-colors cursor-pointer"
            >
              {enviandoPasskey ? (
                <Loader2 className="w-4 h-4 animate-spin text-[#E85A28]" />
              ) : (
                <Fingerprint className="w-4 h-4 text-[#E85A28]" />
              )}
              <span>
                {enviandoPasskey
                  ? "Verificando biometría..."
                  : "Acceso con Huella / FaceID (Passkey)"}
              </span>
            </button>

            {GOOGLE_CLIENT_ID && (
              <div className="flex flex-col items-center gap-2">
                <div
                  ref={contenedorGoogleRef}
                  className={`flex justify-center w-full min-h-[44px] ${
                    enviandoGoogle ? "opacity-60 pointer-events-none" : ""
                  }`}
                />
                {enviandoGoogle && (
                  <p className="text-xs font-semibold text-[#E85A28]">
                    Validando cuenta de Google...
                  </p>
                )}
              </div>
            )}

            <div className="text-center pt-0.5">
              <button
                type="button"
                onClick={() => {
                  setMostrarMagic((v) => !v);
                  setMensajeMagic(null);
                  if (!correoMagic && correo.includes("@")) {
                    setCorreoMagic(correo.trim());
                  }
                }}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-neutral-500 hover:text-[#E85A28] transition-colors cursor-pointer"
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span>Enviar enlace mágico a mi correo</span>
              </button>
            </div>

            {mostrarMagic && (
              <form
                onSubmit={solicitarEnlaceMagico}
                className="rounded-2xl border border-neutral-200 bg-[#F6F6F6]/90 p-3.5 space-y-2.5"
              >
                <p className="text-[11px] font-bold text-[#191818]">
                  Enlace mágico de 1 solo uso (válido 5 min)
                </p>
                {mensajeMagic && (
                  <div className="flex items-start gap-2 p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
                    <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                    <span>{mensajeMagic}</span>
                  </div>
                )}
                <div className="flex gap-2">
                  <input
                    type="email"
                    required
                    value={correoMagic}
                    onChange={(e) => setCorreoMagic(e.target.value)}
                    placeholder="correo@dominio.com"
                    className="flex-1 px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs text-[#191818]"
                  />
                  <button
                    type="submit"
                    disabled={enviandoMagic}
                    className="px-3.5 py-2 rounded-xl bg-[#191818] hover:bg-neutral-800 disabled:opacity-60 text-white text-xs font-bold cursor-pointer shrink-0"
                  >
                    {enviandoMagic ? "Enviando..." : "Enviar"}
                  </button>
                </div>
              </form>
            )}
          </div>

          {modalRec && (
            <div className="rounded-2xl border border-[#E85A28]/35 bg-[#FDF0EB]/70 p-4 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <p className="font-black text-[#191818]">Recuperar acceso</p>
                <button
                  type="button"
                  onClick={() => setModalRec(false)}
                  className="text-neutral-500 hover:text-[#191818] font-bold cursor-pointer"
                >
                  Cerrar
                </button>
              </div>
              {recError && (
                <div className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-red-700 font-semibold">
                  {recError}
                </div>
              )}
              {recEstado?.mensaje && (
                <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 font-semibold">
                  {recEstado.mensaje}
                </div>
              )}

              {recEstado?.modo !== "SMTP" ? (
                <form onSubmit={solicitarRecuperacion} className="space-y-2.5">
                  <input
                    type="text"
                    required
                    value={usuarioRec}
                    onChange={(e) => setUsuarioRec(e.target.value)}
                    placeholder="Ingresa tu nombre de usuario"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs text-[#191818]"
                  />
                  <button
                    type="submit"
                    disabled={enviandoRec}
                    className="w-full py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D20] disabled:opacity-50 text-white font-bold cursor-pointer"
                  >
                    {enviandoRec ? "Enviando solicitud..." : "Solicitar recuperación"}
                  </button>
                </form>
              ) : (
                <form onSubmit={confirmarRecuperacion} className="space-y-2">
                  <input
                    type="text"
                    required
                    value={codigoRec}
                    onChange={(e) => setCodigoRec(e.target.value)}
                    placeholder="Código de 6 dígitos enviado al correo"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white font-mono text-xs"
                  />
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={nuevaClaveRec}
                    onChange={(e) => setNuevaClaveRec(e.target.value)}
                    placeholder="Nueva contraseña (mínimo 8 caracteres)"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                  />
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={confClaveRec}
                    onChange={(e) => setConfClaveRec(e.target.value)}
                    placeholder="Confirmar nueva contraseña"
                    className="w-full px-3 py-2 rounded-xl border border-neutral-300 bg-white text-xs"
                  />
                  <button
                    type="submit"
                    disabled={enviandoRec}
                    className="w-full py-2 rounded-xl bg-[#E85A28] hover:bg-[#D14D20] disabled:opacity-50 text-white font-bold cursor-pointer"
                  >
                    {enviandoRec ? "Restableciendo..." : "Confirmar nueva contraseña"}
                  </button>
                </form>
              )}
            </div>
          )}

          <p className="text-center text-[11px] text-neutral-400 pt-1">
            Valencia, Edo. Carabobo · Venezuela
          </p>
        </div>
      </div>
    </div>
  );
}
