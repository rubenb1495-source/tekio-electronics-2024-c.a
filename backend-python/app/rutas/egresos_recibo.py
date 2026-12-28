from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.modelos_admin_finanzas import GastoOperativo
from app.modelos_finanzas import CuentaPorCobrar, Pago
from app.modelos_logistica import Compra
from app.seguridad import requerir_roles
from app.servicios.auditoria_service import registrar_auditoria
from app.servicios.recibo_egreso_pdf import construir_recibo_egreso_por_tipo
from app.utils.recibo_prestamo_doc import normalizar_imagen_comprobante

enrutador = APIRouter(prefix="/api/egresos", tags=["Egresos · Recibos PDF y Comprobantes"])
ROLES_RECIBO_EGRESO = (RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
TIPOS_COMPROBANTE_VALIDOS = {"GASTO", "ADELANTO", "COMPRA_CXP", "PAGO"}


def _resolver_entidad_comprobante(bd: Session, tipo: str, entidad_id: int) -> tuple[Any, str]:
    t = (tipo or "").strip().upper()
    if t not in TIPOS_COMPROBANTE_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tipo inválido '{tipo}'. Permitidos: {', '.join(sorted(TIPOS_COMPROBANTE_VALIDOS))}.",
        )
    if t == "GASTO":
        obj = bd.query(GastoOperativo).filter(GastoOperativo.id == entidad_id).first()
        if obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gasto no encontrado.")
        return obj, f"GASTO-{obj.codigo}"
    if t == "ADELANTO":
        obj = bd.query(CuentaPorCobrar).filter(CuentaPorCobrar.id == entidad_id).first()
        if obj is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Adelanto de personal no encontrado.")
        return obj, f"ADELANTO-{obj.id}"
    if t == "COMPRA_CXP":
        pago_rel = (
            bd.query(Pago)
            .filter(Pago.id == entidad_id)
            .first()
        )
        compra = bd.query(Compra).filter(Compra.id == entidad_id).first()
        if compra is not None:
            p_compra = (
                bd.query(Pago)
                .filter(Pago.anulado.is_(False), Pago.nota.ilike(f"%{compra.numero_compra}%"))
                .order_by(Pago.id.desc())
                .first()
            )
            if p_compra is not None:
                return p_compra, f"CXP-{compra.numero_compra}"
        if pago_rel is not None:
            return pago_rel, f"PAGO-{pago_rel.id}"
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pago de compra/CxP no encontrado.")
    obj = bd.query(Pago).filter(Pago.id == entidad_id).first()
    if obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pago no encontrado.")
    return obj, f"PAGO-{obj.id}"


@enrutador.get("/recibo-pdf")
def descargar_recibo_egreso_unificado_pdf(
    tipo: str = Query(
        ...,
        description="GASTO | COMPRA_CXP | NOMINA_PERSONAL | ADELANTO | DEVOLUCION | CUENTA_CORRIENTE | PRESTAMO",
    ),
    id: int = Query(..., gt=0, description="ID del movimiento o documento de egreso"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_RECIBO_EGRESO)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    pdf_bytes, filename = construir_recibo_egreso_por_tipo(
        bd,
        tipo=tipo,
        movimiento_id=id,
        usuario_actual=usuario_actual,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@enrutador.post("/comprobante")
async def subir_comprobante_egreso(
    tipo: str = Query(..., description="GASTO | ADELANTO | COMPRA_CXP | PAGO"),
    id: int = Query(..., gt=0),
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_RECIBO_EGRESO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Adjunta o reemplaza el comprobante (JPG, PNG, WEBP o PDF, máx 10 MB) con paridad 1:1 con préstamos."""
    entidad, ref_aud = _resolver_entidad_comprobante(bd, tipo, id)
    raw = await archivo.read()
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío.")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="El comprobante supera el límite máximo de 10 MB.",
        )

    ct = (archivo.content_type or "").lower()
    fname = (archivo.filename or "").lower()
    es_pdf = ct == "application/pdf" or fname.endswith(".pdf") or raw.startswith(b"%PDF-")

    if es_pdf:
        stored_bytes = raw
        mime_final = "application/pdf"
    else:
        try:
            jpg_bytes, _w, _h = normalizar_imagen_comprobante(raw)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Formato no válido. Sube una imagen JPG, PNG, WEBP o un archivo PDF.",
            )
        stored_bytes = jpg_bytes
        mime_final = "image/jpeg"

    entidad.comprobante_imagen_b64 = base64.b64encode(stored_bytes).decode("ascii")
    entidad.comprobante_mime = mime_final

    # Sincronizar con el pago_egreso asociado si es un GastoOperativo
    if isinstance(entidad, GastoOperativo) and entidad.pago_egreso_id:
        p = bd.query(Pago).filter(Pago.id == entidad.pago_egreso_id).first()
        if p is not None:
            p.comprobante_imagen_b64 = entidad.comprobante_imagen_b64
            p.comprobante_mime = mime_final

    registrar_auditoria(
        bd,
        usuario_actual,
        "EGRESOS",
        "ADJUNTAR_COMPROBANTE",
        ref_aud,
        {},
        {"tipo": tipo.upper(), "id": id, "mime": mime_final, "bytes": len(stored_bytes)},
    )
    bd.commit()
    return {
        "ok": True,
        "tipo": tipo.upper(),
        "id": id,
        "tiene_comprobante": True,
        "mime": mime_final,
        "bytes": len(stored_bytes),
    }


@enrutador.get("/comprobante")
def ver_comprobante_egreso(
    tipo: str = Query(..., description="GASTO | ADELANTO | COMPRA_CXP | PAGO"),
    id: int = Query(..., gt=0),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_RECIBO_EGRESO)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    entidad, ref_aud = _resolver_entidad_comprobante(bd, tipo, id)
    b64 = getattr(entidad, "comprobante_imagen_b64", None)
    if not b64:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Este movimiento no tiene comprobante adjunto.")
    raw = base64.b64decode(b64)
    mime = getattr(entidad, "comprobante_mime", None) or "image/jpeg"
    ext = "pdf" if mime == "application/pdf" else "jpg"
    return Response(
        content=raw,
        media_type=mime,
        headers={"Content-Disposition": f'inline; filename="Comprobante_{ref_aud}.{ext}"'},
    )


@enrutador.delete("/comprobante")
def eliminar_comprobante_egreso(
    tipo: str = Query(..., description="GASTO | ADELANTO | COMPRA_CXP | PAGO"),
    id: int = Query(..., gt=0),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_RECIBO_EGRESO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    entidad, ref_aud = _resolver_entidad_comprobante(bd, tipo, id)
    entidad.comprobante_imagen_b64 = None
    entidad.comprobante_mime = None
    registrar_auditoria(
        bd,
        usuario_actual,
        "EGRESOS",
        "ELIMINAR_COMPROBANTE",
        ref_aud,
        {},
        {"tipo": tipo.upper(), "id": id},
    )
    bd.commit()
    return {"ok": True, "tipo": tipo.upper(), "id": id, "tiene_comprobante": False}
