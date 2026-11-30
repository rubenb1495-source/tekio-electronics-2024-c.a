from __future__ import annotations

import io
import zlib
import re
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas


def _extraer_texto_pdf_raw(pdf_bytes: bytes) -> str:
    """Extrae texto descomprimiendo los streams ASCII85/FlateDecode del PDF generado por ReportLab."""
    import base64

    partes: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for m in re.finditer(rb"stream[\r\n]+(.*?)[\r\n]*endstream", pdf_bytes, re.S):
        chunk = m.group(1).strip()
        sin_fin = chunk[:-2] if chunk.endswith(b"~>") else chunk
        for fn in (
            lambda b: zlib.decompress(base64.a85decode(sin_fin)),
            lambda b: zlib.decompress(b),
            lambda b: base64.a85decode(sin_fin),
        ):
            try:
                partes.append(fn(chunk).decode("latin-1", errors="ignore"))
                break
            except Exception:
                continue
    return "\n".join(partes)


@pytest.fixture()
def entorno():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)

    suc = bd.query(Sucursal).filter(Sucursal.tipo == "TIENDA").first() or bd.query(Sucursal).first()
    assert suc is not None

    asesora = Usuario(
        nombre="María Ventas",
        username="maria_ventas_test",
        correo="maria_ventas@tekio.local",
        clave_hash=generar_hash_clave("Asesora123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id,
        telefono="0412-9998877",
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    director = Usuario(
        nombre="Director Lista Test",
        username="dir_lista_test",
        correo="dir_lista@tekio.local",
        clave_hash=generar_hash_clave("Director123!"),
        rol=RolUsuario.DIRECCION.value,
        sucursal_id=suc.id,
        telefono="0424-4152658",
        activo=True,
        tiene_acceso=True,
        debe_cambiar_clave=False,
    )
    bd.add_all([asesora, director])
    bd.flush()

    bd.add(
        Equipo(
            serial="SN-LP-TEST-01",
            modelo="Dell Latitude 5420",
            configuracion="Core i5 / 16GB / 512GB SSD",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("200.00"),
            precio_promo_usd=Decimal("380.00"),
        )
    )
    asesora_id = asesora.id
    bd.commit()
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    try:
        with TestClient(app) as client:
            yield client, asesora_id
    finally:
        app.dependency_overrides.clear()


def test_lista_precios_pdf_excel_y_json_usan_telefono_asesora_y_no_admin(entorno):
    client, asesora_id = entorno

    # 1. Login como ASESORA
    r_log = client.post(
        "/api/auth/login",
        json={"correo": "maria_ventas@tekio.local", "password": "Asesora123!"},
    )
    assert r_log.status_code == 200, r_log.text
    h_asesora = {"Authorization": f"Bearer {r_log.json()['token']}"}

    # JSON lista de precios (WhatsApp)
    r_json = client.get("/api/catalogo/lista-precios?tipo_precio=PROMO", headers=h_asesora)
    assert r_json.status_code == 200, r_json.text
    contacto = r_json.json()["contacto_asesora"]
    assert contacto["nombre"] == "María Ventas"
    assert contacto["telefono"] == "0412-9998877"

    # PDF lista de precios (ambas rutas)
    for ruta in ("/api/catalogo/lista-precios-pdf?tipo_precio=PROMO", "/api/inventario/lista-precios/pdf?tipo_precio=PROMO"):
        r_pdf = client.get(ruta, headers=h_asesora)
        assert r_pdf.status_code == 200, r_pdf.text
        assert r_pdf.content[:4] == b"%PDF"
        texto_pdf = _extraer_texto_pdf_raw(r_pdf.content)
        assert "0412-9998877" in texto_pdf
        assert "0424-4152658" not in texto_pdf
        assert "Refurbished" in texto_pdf

    # Excel lista de precios
    r_xlsx = client.get("/api/catalogo/lista-precios-excel?tipo_precio=PROMO", headers=h_asesora)
    assert r_xlsx.status_code == 200, r_xlsx.text
    wb = load_workbook(io.BytesIO(r_xlsx.content))
    ws = wb.active
    celdas = " ".join(str(v) for row in ws.iter_rows(values_only=True) for v in row if v is not None)
    assert "0412-9998877" in celdas
    assert "María Ventas" in celdas
    assert "0424-4152658" not in celdas

    # 2. Login como DIRECCION eligiendo asesora_id explícito
    r_dir = client.post(
        "/api/auth/login",
        json={"correo": "dir_lista@tekio.local", "password": "Director123!"},
    )
    assert r_dir.status_code == 200, r_dir.text
    h_dir = {"Authorization": f"Bearer {r_dir.json()['token']}"}
    r_pdf_dir = client.get(
        f"/api/catalogo/lista-precios-pdf?tipo_precio=PROMO&asesora_id={asesora_id}",
        headers=h_dir,
    )
    assert r_pdf_dir.status_code == 200
    texto_dir = _extraer_texto_pdf_raw(r_pdf_dir.content)
    assert "0412-9998877" in texto_dir
    assert "0424-4152658" not in texto_dir
