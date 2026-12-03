from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.seguridad import crear_token_acceso, generar_hash_clave


def test_cierre_caja_impide_duplicados_y_permite_eliminar_a_direccion(tmp_path):
    db_file = tmp_path / "test_cierre_unico.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_cierres_caja_fecha_sucursal "
                "ON cierres_caja (fecha, COALESCE(sucursal_id, -1))"
            )
        )

    def override_bd():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[obtener_bd] = override_bd
    try:
        with TestingSessionLocal() as bd:
            suc = Sucursal(nombre="Tekio Central", estado="ACTIVA")
            bd.add(suc)
            bd.flush()

            dir_u = Usuario(
                nombre="Ruben Direccion",
                username="ruben_dir_cierre",
                correo="ruben_cierre@tekio.com",
                clave_hash=generar_hash_clave("Dir2026!"),
                rol=RolUsuario.DIRECCION.value,
                sucursal_id=suc.id,
                tiene_acceso=True,
                activo=True,
            )
            asesora = Usuario(
                nombre="Alejandra Asesora",
                username="alejandra_cierre",
                correo="alejandra_cierre@tekio.com",
                clave_hash=generar_hash_clave("Ase2026!"),
                rol=RolUsuario.ASESORA.value,
                sucursal_id=suc.id,
                tiene_acceso=True,
                activo=True,
            )
            bd.add_all([dir_u, asesora])
            bd.commit()
            suc_id = suc.id
            tok_dir = crear_token_acceso(dir_u)
            tok_ase = crear_token_acceso(asesora)

        cliente = TestClient(app)
        h_dir = {"Authorization": f"Bearer {tok_dir}"}
        h_ase = {"Authorization": f"Bearer {tok_ase}"}
        hoy = date.today().isoformat()

        # 1. Primer cierre de Alejandra -> 201 Created
        r1 = cliente.post(
            "/api/finanzas/cierre-caja",
            headers=h_ase,
            json={
                "fecha": hoy,
                "sucursal_id": suc_id,
                "efectivo_declarado_usd": 100,
                "observaciones": "Primer cierre del día",
            },
        )
        assert r1.status_code == 201, r1.text
        cierre_id = r1.json()["id"]

        # 2. Segundo intento en la misma fecha y sucursal -> 409 Conflict
        r2 = cliente.post(
            "/api/finanzas/cierre-caja",
            headers=h_ase,
            json={
                "fecha": hoy,
                "sucursal_id": suc_id,
                "efectivo_declarado_usd": 100,
                "observaciones": "Intento duplicado",
            },
        )
        assert r2.status_code == 409, r2.text

        # 3. Asesora no puede eliminar el cierre -> 403
        r_del_forb = cliente.delete(f"/api/finanzas/cierre-caja/{cierre_id}", headers=h_ase)
        assert r_del_forb.status_code == 403

        # 4. Dirección sí puede eliminar el cierre -> 200 OK
        r_del_ok = cliente.delete(f"/api/finanzas/cierre-caja/{cierre_id}", headers=h_dir)
        assert r_del_ok.status_code == 200, r_del_ok.text
    finally:
        app.dependency_overrides.pop(obtener_bd, None)
        engine.dispose()
