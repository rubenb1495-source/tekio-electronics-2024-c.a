from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.seguridad import requerir_roles
from app.servicios.recibo_egreso_pdf import construir_recibo_egreso_por_tipo

enrutador = APIRouter(prefix="/api/egresos", tags=["Egresos · Recibos PDF Unificados"])
ROLES_RECIBO_EGRESO = (RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)


@enrutador.get("/recibo-pdf")
def descargar_recibo_egreso_unificado_pdf(
    tipo: str = Query(
        ...,
        description="GASTO | COMPRA_CXP | NOMINA_PERSONAL | DEVOLUCION | CUENTA_CORRIENTE | PRESTAMO",
    ),
    id: int = Query(..., gt=0, description="ID del movimiento o documento de egreso"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_RECIBO_EGRESO)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """
    Endpoint unificado de Comprobante de Egreso / Recibo de Pago en PDF
    con diseño 1:1 idéntico al recibo oficial de préstamos de Tekio Electronics.
    """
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
