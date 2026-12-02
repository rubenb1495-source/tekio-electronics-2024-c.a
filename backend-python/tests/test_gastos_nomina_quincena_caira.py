from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.modelos import RolUsuario, Usuario  # noqa: E402
from app.modelos_admin_finanzas import NominaEmpleado  # noqa: E402
from app.rutas.tasas import obtener_fecha_hoy  # noqa: E402
from test_fase5 import _preparar_escenario_base, cliente  # noqa: E402, F401


def _sesion_test(cli: TestClient):
    gen = cli.app.dependency_overrides[obtener_bd]()
    return gen, next(gen)


def test_gasto_servicios_con_subcategoria_y_referencia_pago(cliente: TestClient) -> None:
    """Valida registro y consulta de gasto en SERVICIOS con subcategoria_servicio y referencia_pago."""
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]

    insts = cliente.get("/api/finanzas/instrumentos?solo_liquidos=true", headers=cab).json()
    inst_usd = next(i for i in insts if i["moneda"] == "USD")

    r_gasto = cliente.post(
        "/api/finanzas/gastos",
        headers=cab,
        json={
            "fecha": obtener_fecha_hoy().isoformat(),
            "categoria": "SERVICIOS",
            "subcategoria_servicio": "Internet / Fibra",
            "proveedor": "Inter Fibra",
            "factura_comprobante": "FAC-INT-001",
            "referencia_pago": "REF-ZELLE-998811",
            "descripcion": "Mensualidad fibra óptica tienda principal",
            "moneda": "USD",
            "monto_origen": 65.0,
            "instrumento_id": inst_usd["id"],
        },
    )
    assert r_gasto.status_code == 201, r_gasto.text
    creado = r_gasto.json()
    assert creado["subcategoria_servicio"] == "Internet / Fibra"
    assert creado["referencia_pago"] == "REF-ZELLE-998811"

    r_list = cliente.get(
        "/api/finanzas/gastos?categoria=SERVICIOS&subcategoria_servicio=Internet / Fibra",
        headers=cab,
    )
    assert r_list.status_code == 200
    items = r_list.json()
    assert any(
        g["id"] == creado["id"]
        and g["subcategoria_servicio"] == "Internet / Fibra"
        and g["referencia_pago"] == "REF-ZELLE-998811"
        for g in items
    )


def test_nomina_faltante_bloqueo_quincena_adelantos_pdf_y_perfil_caira(cliente: TestClient) -> None:
    """
    Valida:
    1. Perfil de Caira (ASESORA, categoria ASESOR, sueldo $200 mensual / $100 quincenal).
    2. Cálculo automático de faltante_sueldo en pago parcial ($60 -> faltante $40).
    3. Al pagar el resto ($40 -> 100%), bloquea con 400 otro pago de sueldo en esa quincena.
    4. Permite ADELANTO_SUELDO aun con quincena bloqueada y lo refleja en /nomina/deudas-empleados.
    5. Comprobante imprimible PDF (200 OK, application/pdf) con firmas para sueldo y adelanto.
    """
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]
    sucursal_id = cliente.get("/api/sucursales", headers=cab).json()[0]["id"]
    insts = cliente.get("/api/finanzas/instrumentos?solo_liquidos=true", headers=cab).json()
    inst_usd = next(i for i in insts if i["moneda"] == "USD")

    # 1. Crear usuario Caira con rol ASESORA y ficha laboral ($200 mensual, bono $0 -> $100 quincenal)
    r_usr = cliente.post(
        "/api/usuarios",
        headers=cab,
        json={
            "nombre": "Caira",
            "correo": "caira@tekio.com",
            "clave": "ClaveTest123!",
            "rol": "ASESORA",
            "sucursal_id": sucursal_id,
        },
    )
    assert r_usr.status_code in (200, 201), r_usr.text
    caira_usr_id = r_usr.json()["id"]
    assert r_usr.json()["rol"] == "ASESORA"

    r_ficha = cliente.post(
        "/api/finanzas/nomina/empleados",
        headers=cab,
        json={
            "usuario_id": caira_usr_id,
            "cedula": "V-24555666",
            "cargo": "Asesora Comercial",
            "categoria_laboral": "ASESOR",
            "sucursal_id": sucursal_id,
            "salario_base_usd": 200.0,
            "bono_cestaticket_usd": 0.0,
            "datos_bancarios": "BNC 0191-0000",
        },
    )
    assert r_ficha.status_code in (200, 201), r_ficha.text
    caira_emp_id = r_ficha.json()["id"]

    # Verificar perfil de Caira en BD
    gen, bd = _sesion_test(cliente)
    try:
        u_c = bd.query(Usuario).filter(Usuario.id == caira_usr_id).first()
        e_c = bd.query(NominaEmpleado).filter(NominaEmpleado.id == caira_emp_id).first()
        assert u_c is not None and u_c.rol == RolUsuario.ASESORA.value
        assert e_c is not None and e_c.categoria_laboral == "ASESOR" and float(e_c.salario_base_usd) == 200.00
    finally:
        gen.close()

    quincena_cod = "2026-11-Q2"

    # 2. Estado inicial de quincena: asignado $100, pagado $0, faltante $100
    r_est0 = cliente.get(
        f"/api/finanzas/nomina/estado-quincena?empleado_id={caira_emp_id}&quincena={quincena_cod}",
        headers=cab,
    )
    assert r_est0.status_code == 200, r_est0.text
    est0 = r_est0.json()
    assert est0["sueldo_quincenal_asignado"] == 100.00
    assert est0["faltante_sueldo"] == 100.00
    assert est0["quincena_pagada_completa"] is False

    # Pago parcial de $60
    r_p1 = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab,
        json={
            "empleado_id": caira_emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": quincena_cod,
            "monto_usd": 60.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "REF-Q2-PARCIAL-1",
            "fecha_pago": "2026-11-28",
        },
    )
    assert r_p1.status_code == 201, r_p1.text
    comp_sueldo_id = r_p1.json()["comprobante_id"]

    # Verificar faltante = $40
    est1 = cliente.get(
        f"/api/finanzas/nomina/estado-quincena?empleado_id={caira_emp_id}&quincena={quincena_cod}",
        headers=cab,
    ).json()
    assert est1["total_pagado_quincena"] == 60.00
    assert est1["faltante_sueldo"] == 40.00
    assert est1["quincena_pagada_completa"] is False

    # Completar pago restante ($40)
    r_p2 = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab,
        json={
            "empleado_id": caira_emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": quincena_cod,
            "monto_usd": 40.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "REF-Q2-PARCIAL-2",
            "fecha_pago": "2026-11-30",
        },
    )
    assert r_p2.status_code == 201, r_p2.text

    # 3. Quincena al 100% -> intentar pagar otro sueldo en 2026-11-Q2 debe devolver 400
    r_dup = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab,
        json={
            "empleado_id": caira_emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": quincena_cod,
            "monto_usd": 10.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "REF-Q2-BLOQUEADO",
            "fecha_pago": "2026-11-30",
        },
    )
    assert r_dup.status_code == 400, f"Esperaba 400 al pagar quincena completa, obtuvo {r_dup.status_code}: {r_dup.text}"

    # 4. Mientras esté bloqueada, sí permite ADELANTO_SUELDO y aparece en /nomina/deudas-empleados
    r_adl = cliente.post(
        "/api/finanzas/nomina/pago-rapido",
        headers=cab,
        json={
            "empleado_id": caira_emp_id,
            "tipo_pago": "ADELANTO_SUELDO",
            "quincena": quincena_cod,
            "monto_usd": 30.0,
            "instrumento_id": inst_usd["id"],
            "referencia_pago": "REF-ADL-CAIRA-01",
            "fecha_pago": "2026-11-30",
            "notas": "Adelanto para descontar en 1ra de diciembre",
        },
    )
    assert r_adl.status_code == 201, r_adl.text
    comp_adelanto_id = r_adl.json()["comprobante_id"]

    r_deudas = cliente.get("/api/finanzas/nomina/deudas-empleados", headers=cab)
    assert r_deudas.status_code == 200, r_deudas.text
    fila_caira = next(d for d in r_deudas.json() if d["empleado_id"] == caira_emp_id)
    assert fila_caira["total_adelantos_otorgados_usd"] == 30.00
    assert fila_caira["saldo_pendiente_usd"] == 30.00
    assert len(fila_caira["historial"]) >= 1

    # 5. Comprobante PDF imprimible con firma de recibido (tanto para pago de nómina como para adelanto)
    r_pdf1 = cliente.get(f"/api/finanzas/nomina/pagos/{comp_sueldo_id}/comprobante-pdf", headers=cab)
    assert r_pdf1.status_code == 200
    assert r_pdf1.headers.get("content-type") == "application/pdf"
    assert r_pdf1.content.startswith(b"%PDF")

    r_pdf2 = cliente.get(f"/api/finanzas/nomina/pagos/{comp_adelanto_id}/comprobante-pdf", headers=cab)
    assert r_pdf2.status_code == 200
    assert r_pdf2.headers.get("content-type") == "application/pdf"
    assert r_pdf2.content.startswith(b"%PDF")


def test_nuevo_ingreso_unificado_y_ficha_integral_empleado(cliente: TestClient) -> None:
    """Valida el registro unificado de nuevo ingreso (usuario + ficha laboral) y consulta del expediente."""
    ctx = _preparar_escenario_base(cliente)
    cab = ctx["headers_dir"]
    sucursal_id = cliente.get("/api/sucursales", headers=cab).json()[0]["id"]

    r_ing = cliente.post(
        "/api/finanzas/nomina/nuevo-ingreso",
        headers=cab,
        json={
            "nombre": "Andrea Nuevo Ingreso",
            "cedula": "V-27888999",
            "telefono": "0412-5556677",
            "rol": "ASESORA",
            "modalidad": "PRESENCIAL",
            "sucursal_id": sucursal_id,
            "tiene_acceso": True,
            "correo": "andrea.ingreso@tekio.com",
            "clave": "ClaveIngreso123!",
            "cargo": "Asesora de Ventas",
            "categoria_laboral": "ASESOR",
            "fecha_ingreso": "2026-12-01",
            "salario_base_usd": 240.0,
            "bono_cestaticket_usd": 40.0,
            "esquema_comision": "Comisión Asesora 2% ventas",
            "porcentaje_comision": 2.0,
            "datos_bancarios": "Banesco PM 0412-5556677",
            "notas_laborales": "Turno mañana",
        },
    )
    assert r_ing.status_code == 201, r_ing.text
    exp = r_ing.json()
    uid = exp["usuario_id"]
    assert exp["tiene_ficha_laboral"] is True
    assert exp["compensacion"]["salario_base_mensual_usd"] == 240.00
    assert exp["compensacion"]["salario_quincenal_usd"] == 120.00
    assert exp["compensacion"]["total_quincenal_usd"] == 140.00
    assert exp["compensacion"]["porcentaje_comision"] == 2.0

    # Consultar expediente en cualquier momento por usuario_id
    r_ficha = cliente.get(f"/api/finanzas/nomina/ficha-empleado/{uid}", headers=cab)
    assert r_ficha.status_code == 200, r_ficha.text
    ficha = r_ficha.json()
    assert ficha["datos_personales"]["nombre"] == "Andrea Nuevo Ingreso"
    assert ficha["datos_personales"]["tiene_acceso"] is True
    assert ficha["compensacion"]["esquema_comision"] == "Comisión Asesora 2% ventas"
    assert ficha["estado_quincena_actual"]["sueldo_quincenal_asignado"] == 140.00
