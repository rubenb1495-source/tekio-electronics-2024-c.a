from __future__ import annotations

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Usuario
from app.seguridad import crear_token_acceso


def _headers_rol(rol: str) -> dict[str, str]:
    with SesionLocal() as bd:
        usr = bd.query(Usuario).filter(Usuario.rol == rol, Usuario.activo.is_(True)).first()
        assert usr is not None, f"No existe usuario activo con rol {rol}"
        token = crear_token_acceso(usr)
        return {"Authorization": f"Bearer {token}"}


def test_flujo_componentes_danados_y_rbac() -> None:
    with TestClient(app) as client:
        headers_dir = _headers_rol(RolUsuario.DIRECCION.value)
        headers_ase = _headers_rol(RolUsuario.ASESORA.value)

        # 1. Registrar componente dañado por descripción libre (origen TALLER_PREPARACION)
        creado = client.post(
            "/api/inventario/componentes-danados",
            headers=headers_dir,
            json={
                "descripcion": "Batería Interna Lenovo Test",
                "cantidad": 2,
                "origen": "TALLER_PREPARACION",
                "estado": "PENDIENTE_REVISION",
                "motivo_falla": "Batería inflada al preparar equipo",
                "serial_equipo": "TEST-SERIAL-999",
                "descontar_stock": False,
                "costo_unitario_usd": 18.50,
            },
        )
        assert creado.status_code == 201, creado.text
        data = creado.json()
        assert data["codigo"].startswith("DAN-")
        assert data["cantidad"] == 2
        assert data["origen"] == "TALLER_PREPARACION"
        assert data["costo_total_usd"] == 37.0
        danado_id = data["id"]

        # 2. Listar como DIRECCION (debe ver costos)
        listado = client.get(
            "/api/inventario/componentes-danados?buscar=Lenovo+Test",
            headers=headers_dir,
        )
        assert listado.status_code == 200, listado.text
        body = listado.json()
        assert body["resumen"]["total_registros"] >= 1
        assert "costo_total_activo_usd" in body["resumen"]

        # 3. Listar como ASESORA (NO debe ver costos ni poder cambiar destino)
        listado_ase = client.get(
            "/api/inventario/componentes-danados?buscar=Lenovo+Test",
            headers=headers_ase,
        )
        assert listado_ase.status_code == 200, listado_ase.text
        body_ase = listado_ase.json()
        assert "costo_total_activo_usd" not in body_ase["resumen"]
        for it in body_ase["items"]:
            assert "costo_unitario_usd" not in it
            assert "costo_total_usd" not in it

        bloqueado = client.patch(
            f"/api/inventario/componentes-danados/{danado_id}",
            headers=headers_ase,
            json={"estado": "DESECHO_MERMA"},
        )
        assert bloqueado.status_code == 403

        # 4. Cambiar destino a RECLAMO_PROVEEDOR como DIRECCION
        upd = client.patch(
            f"/api/inventario/componentes-danados/{danado_id}",
            headers=headers_dir,
            json={
                "estado": "RECLAMO_PROVEEDOR",
                "observacion_resolucion": "Separado para devolución al proveedor",
            },
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["estado"] == "RECLAMO_PROVEEDOR"

        # 5. Limpiar registro de prueba
        rem = client.delete(
            f"/api/inventario/componentes-danados/{danado_id}",
            headers=headers_dir,
        )
        assert rem.status_code == 200, rem.text
        assert rem.json()["ok"] is True
