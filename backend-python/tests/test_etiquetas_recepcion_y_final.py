"""Tests de regresión para etiquetas PDF tipo=recepcion y tipo=final (RAM, Disco, S/N, NIIMBOT 50x30 y Carta)."""
from __future__ import annotations

from decimal import Decimal
import base64
import re
import uuid
import zlib

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import crear_token_acceso


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    """Extrae texto literal de streams ASCII85+FlateDecode, FlateDecode y planos generados por ReportLab."""
    partes: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.DOTALL):
        raw = m.group(1).strip()
        try:
            partes.append(zlib.decompress(raw).decode("latin-1", errors="ignore"))
            continue
        except Exception:
            pass
        try:
            a85_src = raw[:-2] if raw.endswith(b"~>") else raw
            a85 = base64.a85decode(a85_src, adobe=False)
            partes.append(zlib.decompress(a85).decode("latin-1", errors="ignore"))
        except Exception:
            pass
    return "\n".join(partes)


def _headers_dir() -> dict[str, str]:
    with SesionLocal() as bd:
        usr = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value, Usuario.activo.is_(True)).first()
        assert usr is not None
        return {"Authorization": f"Bearer {crear_token_acceso(usr)}"}


def test_etiquetas_recepcion_sin_ram_y_final_con_ram_disco() -> None:
    sufijo = uuid.uuid4().hex[:6].upper()
    sn_rec = f"REC-{sufijo}"
    sn_fin = f"FIN-{sufijo}"
    eq_ids: list[int] = []

    with TestClient(app) as client:
        headers = _headers_dir()
        with SesionLocal() as bd:
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None
            eq_rec = Equipo(
                serial=sn_rec,
                marca="Lenovo",
                modelo="Lenovo T495",
                procesador="",
                ram_detectada="",
                disco_detectado="",
                configuracion="",
                categoria="Laptop",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.POR_PREPARAR.value,
                especificaciones_verificadas=False,
                costo_compra_usd=Decimal("180.00"),
                precio_promo_usd=Decimal("0.00"),
            )
            eq_fin = Equipo(
                serial=sn_fin,
                marca="Lenovo",
                modelo="Lenovo T495",
                procesador="Ryzen 5 Pro 3500U",
                ram_detectada="16GB",
                disco_detectado="512GB SSD",
                configuracion="Ryzen 5 Pro 3500U / 16GB / 512GB SSD",
                categoria="Laptop",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.LISTO.value,
                especificaciones_verificadas=True,
                costo_compra_usd=Decimal("200.00"),
                precio_promo_usd=Decimal("360.00"),
            )
            bd.add_all([eq_rec, eq_fin])
            bd.commit()
            bd.refresh(eq_rec)
            bd.refresh(eq_fin)
            eq_ids = [eq_rec.id, eq_fin.id]

        try:
            # 1. Etiqueta de Recepción (50x30) para equipo sin RAM ni disco -> 200 OK + Sin RAM / Sin Disco
            r_rec = client.get(
                f"/api/inventario/equipos/{sn_rec}/etiqueta-pdf?formato=termica&tipo=recepcion",
                headers=headers,
            )
            assert r_rec.status_code == 200, r_rec.text
            assert "application/pdf" in r_rec.headers.get("content-type", "")
            assert r_rec.headers.get("x-etiqueta-tipo") == "recepcion"
            txt_rec = _extraer_texto_pdf(r_rec.content)
            assert "RECEPCION" in txt_rec
            assert "Lenovo T495" in txt_rec
            assert f"S/N: {sn_rec}" in txt_rec
            assert "Sin RAM" in txt_rec and "Sin Disco" in txt_rec

            # 2. Etiqueta Final (50x30) con RAM 16GB y 512GB SSD -> 200 OK + specs + Garantía + versión incrementa
            r_fin_1 = client.get(
                f"/api/inventario/equipos/{sn_fin}/etiqueta-pdf?formato=termica&tipo=final",
                headers=headers,
            )
            assert r_fin_1.status_code == 200, r_fin_1.text
            assert "application/pdf" in r_fin_1.headers.get("content-type", "")
            assert r_fin_1.headers.get("x-etiqueta-tipo") == "final"
            v1 = int(r_fin_1.headers.get("x-etiqueta-version") or 0)
            txt_fin = _extraer_texto_pdf(r_fin_1.content)
            assert "Lenovo T495" in txt_fin
            assert "16GB RAM" in txt_fin
            assert "512GB SSD" in txt_fin
            assert f"S/N: {sn_fin}" in txt_fin
            assert "Garantia 6 meses" in txt_fin

            # Reimpresión en Carta incrementa version_etiqueta
            r_fin_2 = client.get(
                f"/api/inventario/equipos/{sn_fin}/etiqueta-pdf?formato=carta&tipo=final",
                headers=headers,
            )
            assert r_fin_2.status_code == 200, r_fin_2.text
            v2 = int(r_fin_2.headers.get("x-etiqueta-version") or 0)
            assert v2 == v1 + 1
            txt_carta = _extraer_texto_pdf(r_fin_2.content)
            assert "16GB RAM" in txt_carta
            assert "512GB SSD" in txt_carta
        finally:
            with SesionLocal() as bd:
                bd.query(Equipo).filter(Equipo.id.in_(eq_ids)).delete(synchronize_session=False)
                bd.commit()
