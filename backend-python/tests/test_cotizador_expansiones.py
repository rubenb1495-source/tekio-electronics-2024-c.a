from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.modelos_cotizador import PrecioExpansion
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import crear_token_acceso, generar_hash_clave


def _crear_usuario_y_token(
    bd,
    *,
    nombre: str,
    username: str,
    rol: str,
    permisos_personalizados: list[str] | None = None,
) -> tuple[Usuario, dict[str, str]]:
    suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    if suc is None:
        suc = Sucursal(nombre="Tekio Central", direccion="Valencia", tipo="TIENDA")
        bd.add(suc)
        bd.flush()
    u = Usuario(
        nombre=nombre,
        username=username,
        correo=f"{username}@tekio.test",
        clave_hash=generar_hash_clave("Clave1234!"),
        rol=rol,
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
        permisos_personalizados=(
            json.dumps(permisos_personalizados) if permisos_personalizados is not None else None
        ),
    )
    bd.add(u)
    bd.flush()
    return u, {"Authorization": f"Bearer {crear_token_acceso(u)}"}


def _contiene_claves_prohibidas(obj: Any, ruta: str = "") -> list[str]:
    hallazgos: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            k_low = str(k).lower()
            if k_low.startswith("costo_") or "margen" in k_low:
                hallazgos.append(f"{ruta}.{k}")
            hallazgos.extend(_contiene_claves_prohibidas(v, f"{ruta}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hallazgos.extend(_contiene_claves_prohibidas(item, f"{ruta}[{idx}]"))
    return hallazgos


def test_cotizador_expansiones_sin_bloqueo_rbac_y_blindaje():
    sufijo = uuid.uuid4().hex[:6].upper()
    with TestClient(app) as client:
        with SesionLocal() as bd:
            _, hdr_dir = _crear_usuario_y_token(
                bd, nombre="Director Test", username=f"dir_cot_{sufijo}", rol=RolUsuario.DIRECCION.value
            )
            usr_asesora, hdr_asesora = _crear_usuario_y_token(
                bd, nombre="Asesora Test", username=f"ase_cot_{sufijo}", rol=RolUsuario.ASESORA.value
            )
            suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
            assert suc is not None

            # Asegurar tasa vigente del día para cálculo en Bs
            hoy = date.today()
            tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first()
            if tasa is None:
                tasa = TasaDiaria(
                    fecha=hoy,
                    tasa_bcv=Decimal("100.00"),
                    tasa_usdt=Decimal("110.00"),
                    recargo_porcentaje=Decimal("20.00"),
                    origen="MANUAL",
                )
                bd.add(tasa)

            # Crear componente con STOCK 0 para verificar cero bloqueos
            sku_sin_stock = f"RAM-ZERO-{sufijo}"
            art_ram = CatalogoArticulo(
                sku=sku_sin_stock,
                descripcion="RAM 8GB DDR4 Test Sin Stock",
                tipo=TipoArticulo.COMPONENTE.value,
                categoria="RAM",
                activo=True,
            )
            bd.add(art_ram)

            art_eq = CatalogoArticulo(
                sku=f"EQ-COT-{sufijo}",
                descripcion=f"Lenovo ThinkPad T14 Test {sufijo}",
                tipo=TipoArticulo.EQUIPO.value,
                categoria="LAPTOP",
                activo=True,
            )
            bd.add(art_eq)
            bd.flush()

            eq = Equipo(
                articulo_id=art_eq.id,
                serial=f"SN-COT-{sufijo}",
                modelo=f"ThinkPad T14 {sufijo}",
                estado=EstadoEquipo.LISTO.value,
                ubicacion_id=suc.id,
                procesador="AMD Ryzen 5 PRO 4650U",
                ram_gb=8,
                tipo_ram="DDR4",
                ssd_gb=256,
                pantalla_pulgadas='14"',
                costo_compra_usd=Decimal("180.00"),
                costo_final_usd=Decimal("195.00"),
                precio_promo_usd=Decimal("300.00"),
            )
            bd.add(eq)
            bd.commit()
            asesora_id = usr_asesora.id

        # 1. RBAC: Asesora sin permiso gestionar_precios_expansion recibe 403
        r_forb_get = client.get("/api/admin/precios-expansion", headers=hdr_asesora)
        assert r_forb_get.status_code == 403

        r_forb_post = client.post(
            "/api/admin/precios-expansion",
            headers=hdr_asesora,
            json={
                "codigo": f"RAM_8G_{sufijo}",
                "tipo": "RAM",
                "modalidad": "ADICIONAL",
                "etiqueta": "+8GB RAM DDR4 Adicional",
                "sku_componente_referencia": sku_sin_stock,
                "precio_venta_usd": 35.0,
                "activo": True,
                "orden_visual": 1,
            },
        )
        assert r_forb_post.status_code == 403

        # 2. Dirección crea expansiones (RAM con SKU stock=0 y Disco SSD)
        r_ram = client.post(
            "/api/admin/precios-expansion",
            headers=hdr_dir,
            json={
                "codigo": f"RAM_8G_{sufijo}",
                "tipo": "RAM",
                "modalidad": "ADICIONAL",
                "etiqueta": "+8GB RAM DDR4 Adicional",
                "sku_componente_referencia": sku_sin_stock,
                "precio_venta_usd": 35.0,
                "activo": True,
                "orden_visual": 1,
            },
        )
        assert r_ram.status_code == 201, r_ram.text
        ram_id = r_ram.json()["id"]

        r_ssd = client.post(
            "/api/admin/precios-expansion",
            headers=hdr_dir,
            json={
                "codigo": f"SSD_512G_{sufijo}",
                "tipo": "DISCO",
                "modalidad": "CAMBIO",
                "etiqueta": "Cambio SSD 256GB → 512GB",
                "sku_componente_referencia": None,
                "precio_venta_usd": 45.0,
                "activo": True,
                "orden_visual": 2,
            },
        )
        assert r_ssd.status_code == 201, r_ssd.text
        ssd_id = r_ssd.json()["id"]

        # 3. Asesora consulta modelos disponibles y expansiones -> 200 OK y CERO costos/márgenes
        r_mod = client.get(
            f"/api/ventas/cotizador/modelos-disponibles?q={sufijo}",
            headers=hdr_asesora,
        )
        assert r_mod.status_code == 200, r_mod.text
        data_mod = r_mod.json()
        assert data_mod["total_modelos"] >= 1
        assert _contiene_claves_prohibidas(data_mod) == []

        r_exp = client.get("/api/ventas/cotizador/expansiones", headers=hdr_asesora)
        assert r_exp.status_code == 200, r_exp.text
        data_exp = r_exp.json()
        assert any(x["id"] == ram_id for x in data_exp["ram"])
        assert any(x["id"] == ssd_id for x in data_exp["disco"])
        assert _contiene_claves_prohibidas(data_exp) == []

        # 4. Cálculo con componente en stock 0 -> 200 OK sin bloqueos y suma exacta
        r_calc = client.post(
            "/api/ventas/cotizador/calcular",
            headers=hdr_asesora,
            json={
                "precio_base_usd": 300.0,
                "expansion_ram_id": ram_id,
                "expansion_ssd_id": ssd_id,
                "incluir_cashea": True,
            },
        )
        assert r_calc.status_code == 200, r_calc.text
        data_calc = r_calc.json()
        assert data_calc["precio_base_usd"] == 300.0
        assert data_calc["precio_expansion_ram_usd"] == 35.0
        assert data_calc["precio_expansion_ssd_usd"] == 45.0
        assert data_calc["precio_total_contado_usd"] == 380.0
        assert data_calc["precio_total_bs_ref"] > 0
        assert data_calc["cashea"] is not None
        assert _contiene_claves_prohibidas(data_calc) == []

        # 5. Activar permiso delegable gestionar_precios_expansion a la asesora -> ahora 200 OK
        with SesionLocal() as bd:
            u = bd.query(Usuario).filter(Usuario.id == asesora_id).first()
            assert u is not None
            u.permisos_personalizados = json.dumps(["ventas_pos", "cotizaciones", "gestionar_precios_expansion"])
            bd.commit()

        r_ok_get = client.get("/api/admin/precios-expansion", headers=hdr_asesora)
        assert r_ok_get.status_code == 200, r_ok_get.text
        assert r_ok_get.json()["puede_ver_costo_referencial"] is False
        assert _contiene_claves_prohibidas(r_ok_get.json()) == []

        r_ok_patch = client.patch(
            f"/api/admin/precios-expansion/{ram_id}",
            headers=hdr_asesora,
            json={"precio_venta_usd": 38.0},
        )
        assert r_ok_patch.status_code == 200, r_ok_patch.text
        assert r_ok_patch.json()["precio_venta_usd"] == 38.0

        # Limpieza de registros de prueba
        r_del1 = client.delete(f"/api/admin/precios-expansion/{ram_id}", headers=hdr_dir)
        r_del2 = client.delete(f"/api/admin/precios-expansion/{ssd_id}", headers=hdr_dir)
        assert r_del1.status_code == 200
        assert r_del2.status_code == 200
