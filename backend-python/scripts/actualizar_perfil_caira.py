"""
Script idempotente de migración y actualización de perfil de Caira en PostgreSQL (Neon):
1. Agrega columnas `referencia_pago` y `subcategoria_servicio` en `gastos_operativos` si no existen.
2. Actualiza a Caira en `usuarios` (`rol = 'ASESORA'`) y `nomina_empleados`
   (`categoria_laboral = 'ASESOR'`, `salario_base_usd = 200.00`, `cargo = 'Asesora Comercial'`).
"""
from __future__ import annotations

import os
import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.configuracion import normalizar_url_base_datos  # noqa: E402


def ejecutar(database_url: str) -> None:
    url = normalizar_url_base_datos(database_url)
    engine = create_engine(url)
    with engine.begin() as conn:
        # 1. Migración segura de columnas en gastos_operativos
        conn.execute(text("ALTER TABLE gastos_operativos ADD COLUMN IF NOT EXISTS referencia_pago VARCHAR(120) NULL"))
        conn.execute(text("ALTER TABLE gastos_operativos ADD COLUMN IF NOT EXISTS subcategoria_servicio VARCHAR(120) NULL"))

        # 2. Buscar y actualizar a Caira en usuarios y nomina_empleados
        filas = conn.execute(
            text(
                "SELECT id, nombre, rol, sucursal_id FROM usuarios "
                "WHERE LOWER(nombre) LIKE '%caira%' OR LOWER(COALESCE(username,'')) LIKE '%caira%' "
                "OR LOWER(COALESCE(correo,'')) LIKE '%caira%'"
            )
        ).fetchall()

        if not filas:
            print("AVISO: No se encontró ningún usuario con nombre 'Caira' en esta base de datos.")
            return

        for uid, nombre, rol_ant, suc_id in filas:
            conn.execute(
                text("UPDATE usuarios SET rol = 'ASESORA' WHERE id = :uid"),
                {"uid": uid},
            )
            emp = conn.execute(
                text("SELECT id, categoria_laboral, salario_base_usd, bono_cestaticket_usd FROM nomina_empleados WHERE usuario_id = :uid"),
                {"uid": uid},
            ).fetchone()
            if emp is None:
                conn.execute(
                    text(
                        "INSERT INTO nomina_empleados "
                        "(usuario_id, cedula, cargo, categoria_laboral, sucursal_id, salario_base_usd, bono_cestaticket_usd, datos_bancarios, activo) "
                        "VALUES (:uid, '', 'Asesora Comercial', 'ASESOR', :suc_id, 200.00, 0.00, '', TRUE)"
                    ),
                    {"uid": uid, "suc_id": suc_id},
                )
                print(f"Caira (usuario #{uid} '{nombre}'): rol {rol_ant} -> ASESORA | Ficha laboral creada ($200.00 mensual, ASESOR).")
            else:
                emp_id, cat_ant, sal_ant, bono_ant = emp
                conn.execute(
                    text(
                        "UPDATE nomina_empleados "
                        "SET categoria_laboral = 'ASESOR', cargo = 'Asesora Comercial', "
                        "salario_base_usd = 200.00, bono_cestaticket_usd = 0.00 "
                        "WHERE id = :emp_id"
                    ),
                    {"emp_id": emp_id},
                )
                print(
                    f"Caira (usuario #{uid} '{nombre}', ficha #{emp_id}): "
                    f"rol {rol_ant} -> ASESORA | categoria {cat_ant} -> ASESOR | "
                    f"salario {sal_ant} -> 200.00 | bono {bono_ant} -> 0.00."
                )


if __name__ == "__main__":
    db_url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or ""
    if not db_url:
        print("ERROR: Define DATABASE_URL o POSTGRES_URL antes de ejecutar.")
        sys.exit(1)
    ejecutar(db_url)
