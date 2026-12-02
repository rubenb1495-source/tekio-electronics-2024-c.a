from __future__ import annotations

import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _construir_xlsx_activos(filas: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append([
        "sucursal_o_almacen",
        "ubicacion_interna",
        "codigo_activo (opcional)",
        "categoria",
        "descripcion",
        "marca",
        "modelo",
        "serial",
        "cantidad",
        "costo_unitario_usd",
        "estado",
        "fecha_adquisicion",
        "responsable",
        "observaciones",
    ])
    for fila in filas:
        ws.append(fila)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


def test_activos_fijos_plantilla_carga_masiva_balance_traslado_acta_y_rbac(
    cliente: TestClient,
) -> None:
    ctx = _preparar_escenario_base(cliente)
    cab_dir = ctx["headers_dir"]
    cab_as = ctx["headers_as"]
    hoy = obtener_fecha_hoy().isoformat()

    # 0. RBAC estricto: rol operativo ASESORA recibe 403 Forbidden
    assert cliente.get("/api/activos-fijos", headers=cab_as).status_code == 403
    assert cliente.get("/api/activos-fijos/plantilla-excel", headers=cab_as).status_code == 403
    assert (
        cliente.post(
            "/api/activos-fijos",
            headers=cab_as,
            json={"sucursal": "Sambil", "descripcion": "Mesa", "cantidad": 1, "costo_unitario_usd": 100},
        ).status_code
        == 403
    )

    # 1. Descargar Plantilla_Activos_Fijos.xlsx (200 OK)
    r_tpl = cliente.get("/api/activos-fijos/plantilla-excel", headers=cab_dir)
    assert r_tpl.status_code == 200
    assert "spreadsheetml" in (r_tpl.headers.get("content-type") or "")
    assert len(r_tpl.content) > 1000

    # Obtener 2 sedes/almacenes reales del sistema
    sucs = cliente.get("/api/sucursales", headers=cab_dir).json()
    assert len(sucs) >= 2
    sede_a = sucs[0]["nombre"]
    sede_b = sucs[1]["nombre"]

    # Snapshot de Balance General y P&L antes de la carga masiva de apertura
    bg_antes = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir).json()
    pl_antes = cliente.get(
        f"/api/finanzas/estados/pl-escalonado?fecha_inicio={hoy[:8]}01&fecha_fin={hoy}",
        headers=cab_dir,
    ).json()

    # 2. Carga masiva en 2 pasos (preview + confirmar) en 2 sedes distintas ($700 + $450 = $1,150)
    xlsx_bytes = _construir_xlsx_activos([
        [sede_a, "Vitrina Principal", "", "MOBILIARIO_EQUIPO", "Vitrina Exhibidora 2m", "Tekio", "V2", "", 2, 350.0, "OPERATIVO", hoy, "Encargado A", "Apertura"],
        [sede_b, "Mesón Taller", "", "HERRAMIENTAS_TALLER", "Estación de Soldadura", "Hakko", "FX-888D", "SN-HK-01", 1, 450.0, "OPERATIVO", hoy, "Técnico B", "Apertura"],
    ])
    r_prev = cliente.post(
        "/api/activos-fijos/importar/preview",
        headers=cab_dir,
        files={"archivo": ("activos.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev_data = r_prev.json()
    assert prev_data["validas"] == 2
    assert prev_data["con_error"] == 0
    assert prev_data["valor_total_usd"] == 1150.00

    r_conf = cliente.post(
        "/api/activos-fijos/importar/confirmar",
        headers=cab_dir,
        json={"filas": prev_data["filas"]},
    )
    assert r_conf.status_code == 201, r_conf.text
    assert r_conf.json()["cantidad_creados"] == 2
    assert r_conf.json()["valor_total_usd"] == 1150.00

    # Verificar Balance General cuadrado (+$1,150 en activos_fijos_usd) y P&L sin alteración
    bg_desp = cliente.get("/api/finanzas/estados/balance-general", headers=cab_dir).json()
    assert bg_desp["cuadrado"] is True
    assert abs(float(bg_desp["diferencia_cuadre_usd"])) < 0.01
    assert round(float(bg_desp["activos"]["activos_fijos_usd"]) - float(bg_antes["activos"]["activos_fijos_usd"]), 2) == 1150.00

    pl_desp = cliente.get(
        f"/api/finanzas/estados/pl-escalonado?fecha_inicio={hoy[:8]}01&fecha_fin={hoy}",
        headers=cab_dir,
    ).json()
    assert round(float(pl_desp["utilidad_neta_usd"]), 2) == round(float(pl_antes["utilidad_neta_usd"]), 2)

    # 3. Trasladar un activo de sede_a -> sede_b y verificar historial + PDF traslado
    listado = cliente.get("/api/activos-fijos", headers=cab_dir).json()
    af_mover = next(it for it in listado["items"] if it["sucursal"] == sede_a)
    r_trs = cliente.post(
        f"/api/activos-fijos/{af_mover['id']}/trasladar",
        headers=cab_dir,
        json={
            "sucursal_destino": sede_b,
            "ubicacion_interna": "Depósito Central",
            "motivo": "Reubicación de mobiliario por remodelación",
        },
    )
    assert r_trs.status_code == 200, r_trs.text
    mov_id = r_trs.json()["movimiento_id"]
    activo_act = r_trs.json()["activo"]
    assert activo_act["sucursal"] == sede_b
    assert any(m["tipo_movimiento"] == "TRASLADO" and m["sucursal_origen"] == sede_a and m["sucursal_destino"] == sede_b for m in activo_act["movimientos"])

    r_pdf_trs = cliente.get(f"/api/activos-fijos/movimientos/{mov_id}/comprobante-pdf", headers=cab_dir)
    assert r_pdf_trs.status_code == 200
    assert r_pdf_trs.headers.get("content-type") == "application/pdf"
    assert r_pdf_trs.content.startswith(b"%PDF")

    # 4. Acta PDF por sede + Reporte Excel
    r_acta = cliente.get(f"/api/activos-fijos/acta-pdf?sucursal={sede_b}", headers=cab_dir)
    assert r_acta.status_code == 200
    assert r_acta.headers.get("content-type") == "application/pdf"
    assert r_acta.content.startswith(b"%PDF")

    r_rep = cliente.get("/api/activos-fijos/reporte-excel", headers=cab_dir)
    assert r_rep.status_code == 200
    assert "spreadsheetml" in (r_rep.headers.get("content-type") or "")
