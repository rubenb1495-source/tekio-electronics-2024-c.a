from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from app.base_datos import Base, SesionLocal, motor
from app.configuracion import configuracion
from app.core.validacion import formatear_error_validacion_es
from app import modelos_activos_fijos as _modelos_activos_fijos  # noqa: F401
from app import modelos_admin_finanzas as _modelos_admin_finanzas  # noqa: F401
from app import modelos_contabilidad as _modelos_contabilidad  # noqa: F401
from app import modelos_cotizador as _modelos_cotizador  # noqa: F401
from app import modelos_finanzas as _modelos_finanzas  # noqa: F401
from app import modelos_lider as _modelos_lider  # noqa: F401
from app import modelos_logistica as _modelos_logistica  # noqa: F401
from app import modelos_operaciones as _modelos_operaciones  # noqa: F401
from app import modelos_tabulador as _modelos_tabulador  # noqa: F401
from app import modelos_taller as _modelos_taller  # noqa: F401
from app.rutas import activos_fijos, admin_finanzas, almacen_control, apertura_01_12, auditoria_inventario, autenticacion, auth_creator, cashea_conciliacion, catalogo, compensaciones_cxc_cxp, componentes_danados, contabilidad_prestamos, cotizador_expansiones, direccion_tesoreria, egresos_recibo, finanzas, garantias, lider_ventas, liquidaciones_caja, logistica, nivelacion_01_12, nomina_export, operaciones, operaciones_rapidas, preparacion_masiva, recepcion_compras, recepcion_tecnica, respaldo, subalmacenes, tabulador_precios, taller, tasas, usuarios, ventas
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios.contabilidad_service import asegurar_plan_cuentas
from app.servicios.tabulador_precios import asegurar_semilla_tabulador


def asegurar_columnas_compatibles() -> None:
    """Agrega columnas nuevas de forma idempotente en PostgreSQL y SQLite sin perder datos."""
    inspector = inspect(motor)
    if inspector.has_table("sucursales"):
        columnas_suc = {col["name"] for col in inspector.get_columns("sucursales")}
        nuevas_suc = [
            ("telefono", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("tipo", "VARCHAR(30) NOT NULL DEFAULT 'TIENDA'"),
        ]
        for nombre_col, ddl_col in nuevas_suc:
            if nombre_col not in columnas_suc:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE sucursales ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("ventas_detalle"):
        columnas = {col["name"] for col in inspector.get_columns("ventas_detalle")}
        if "descripcion_servicio" not in columnas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas_detalle "
                        "ADD COLUMN descripcion_servicio TEXT NOT NULL DEFAULT ''"
                    )
                )
    if inspector.has_table("instrumentos_financieros"):
        columnas_inst = {col["name"] for col in inspector.get_columns("instrumentos_financieros")}
        nuevas_inst = [
            ("tipo_instrumento", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("cuenta_contable", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("sucursal_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_inst:
            if nombre_col not in columnas_inst:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE instrumentos_financieros ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("terceros"):
        columnas_ter = {col["name"] for col in inspector.get_columns("terceros")}
        nuevas_terceros = [
            ("tipo_persona", "VARCHAR(20) NOT NULL DEFAULT 'NATURAL'"),
            ("tipo_documento", "VARCHAR(5) NOT NULL DEFAULT ''"),
            ("documento", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("direccion", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("saldo_favor_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
        ]
        for nombre_col, ddl_col in nuevas_terceros:
            if nombre_col not in columnas_ter:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE terceros ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("ventas"):
        columnas_vta = {col["name"] for col in inspector.get_columns("ventas")}
        tipo_ts_vta = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_ventas = [
            ("origen_venta", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("datos_entrega_json", "TEXT NOT NULL DEFAULT ''"),
            ("envio_destinatario_nombre", "VARCHAR(180) NOT NULL DEFAULT ''"),
            ("envio_destinatario_documento", "VARCHAR(60) NOT NULL DEFAULT ''"),
            ("envio_destinatario_telefono", "VARCHAR(60) NOT NULL DEFAULT ''"),
            ("envio_agencia_courier", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("envio_direccion_o_agencia", "TEXT NOT NULL DEFAULT ''"),
            ("envio_ciudad_estado", "VARCHAR(140) NOT NULL DEFAULT ''"),
            ("envio_referencia", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("envio_modalidad_pago", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("envio_notas", "TEXT NOT NULL DEFAULT ''"),
            ("sin_cargador", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("motivo_sin_cargador", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("precio_regular_bs", "NUMERIC(16, 2) NOT NULL DEFAULT 0"),
            ("monto_financiado_cashea_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("comision_cashea_venta_total_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("comision_cashea_financiado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("iva_cashea_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("islr_cashea_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("total_deducciones_cashea_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("neto_esperado_cashea_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_numero_orden", "VARCHAR(64) NULL"),
            ("cashea_estado_conciliacion", "VARCHAR(20) NOT NULL DEFAULT 'PENDIENTE'"),
            ("cashea_fecha_conciliacion", f"{tipo_ts_vta} NULL"),
            ("cashea_monto_pagado_real_usd", "NUMERIC(14, 2) NULL"),
            ("cashea_descuento_real_usd", "NUMERIC(14, 2) NULL"),
            ("cashea_diferencia_usd", "NUMERIC(14, 2) NULL"),
            ("cashea_lote_liquidacion_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_ventas:
            if nombre_col not in columnas_vta:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE ventas ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("usuarios"):
        columnas_usr = {col["name"] for col in inspector.get_columns("usuarios")}
        tipo_ts_usr = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_usuarios = [
            ("username", "VARCHAR(80) NULL"),
            ("telefono", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("modalidad", "VARCHAR(20) NOT NULL DEFAULT 'PRESENCIAL'"),
            ("cedula", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("tiene_acceso", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("intentos_fallidos_login", "INTEGER NOT NULL DEFAULT 0"),
            ("bloqueado_hasta", f"{tipo_ts_usr} NULL"),
            ("bloqueado_en", f"{tipo_ts_usr} NULL"),
            ("cuenta_bloqueada", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("debe_cambiar_clave", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("recuperacion_token_hash", "VARCHAR(255) NULL"),
            ("recuperacion_expira_en", f"{tipo_ts_usr} NULL"),
            ("google_sub", "VARCHAR(255) NULL"),
            ("ultimo_acceso_en", f"{tipo_ts_usr} NULL"),
            ("equipo_venta_id", "INTEGER NULL"),
            ("permisos_personalizados", "JSONB NULL" if motor.dialect.name == "postgresql" else "TEXT NULL"),
        ]
        for nombre_col, ddl_col in nuevas_usuarios:
            if nombre_col not in columnas_usr:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE usuarios ADD COLUMN {nombre_col} {ddl_col}")
                    )
        with motor.begin() as conexion:
            conexion.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_usuarios_google_sub "
                    "ON usuarios (google_sub)"
                )
            )
        if motor.dialect.name == "postgresql":
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE usuarios ALTER COLUMN correo DROP NOT NULL")
                )
                conexion.execute(
                    text("ALTER TABLE usuarios ALTER COLUMN clave_hash DROP NOT NULL")
                )
    if inspector.has_table("tasas_diarias"):
        columnas_tasas = {col["name"] for col in inspector.get_columns("tasas_diarias")}
        tipo_ts = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_tasas = [
            ("recargo_confirmado_hoy", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("fuente", "VARCHAR(80) NOT NULL DEFAULT 'manual'"),
            ("ultima_sincronizacion", f"{tipo_ts} NULL"),
            ("fecha_valor_bcv", "DATE"),
            ("verificar_proximo_dia_habil", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("tasa_bcv_eur", "NUMERIC(14, 4) NULL"),
        ]
        for nombre_col, ddl_col in nuevas_tasas:
            if nombre_col not in columnas_tasas:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE tasas_diarias ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("catalogo_articulos"):
        columnas_cat = {col["name"] for col in inspector.get_columns("catalogo_articulos")}
        if "stock_minimo" not in columnas_cat:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE catalogo_articulos ADD COLUMN stock_minimo INTEGER NOT NULL DEFAULT 2")
                )
    if inspector.has_table("prestamos_cuotas"):
        columnas_pc = {col["name"] for col in inspector.get_columns("prestamos_cuotas")}
        if "comprobante_imagen_b64" not in columnas_pc:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE prestamos_cuotas ADD COLUMN comprobante_imagen_b64 TEXT NULL")
                )
    if inspector.has_table("cierres_caja"):
        columnas_cc = {col["name"] for col in inspector.get_columns("cierres_caja")}
        nuevas_cc = [
            ("desglose_asesores_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("resumen_operativo_json", "TEXT NOT NULL DEFAULT '{}'"),
        ]
        for nombre_col, ddl_col in nuevas_cc:
            if nombre_col not in columnas_cc:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE cierres_caja ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("cuentas_por_cobrar"):
        columnas_cxc = {col["name"] for col in inspector.get_columns("cuentas_por_cobrar")}
        nuevas_cxc = [
            ("sucursal_id", "INTEGER NULL"),
            ("nro_nota_anterior", "VARCHAR(60) NOT NULL DEFAULT ''"),
            ("cashea_numero_orden", "VARCHAR(64) NOT NULL DEFAULT ''"),
            ("fecha_venta_original", "DATE NULL"),
            ("fecha_vencimiento", "DATE NULL"),
            ("neto_esperado_usd", "NUMERIC(14, 2) NULL"),
            ("observaciones", "TEXT NOT NULL DEFAULT ''"),
            ("moneda_entrega", "VARCHAR(10) NULL"),
            ("monto_bs", "NUMERIC(14, 2) NULL"),
            ("tipo_tasa", "VARCHAR(20) NULL"),
            ("tasa_aplicada", "NUMERIC(14, 4) NULL"),
            ("comprobante_imagen_b64", "TEXT NULL"),
            ("comprobante_mime", "VARCHAR(40) NULL"),
        ]
        for nombre_col, ddl_col in nuevas_cxc:
            if nombre_col not in columnas_cxc:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE cuentas_por_cobrar ADD COLUMN {nombre_col} {ddl_col}")
                    )
        if motor.dialect.name == "postgresql":
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE cuentas_por_cobrar ALTER COLUMN venta_id DROP NOT NULL")
                )
    if inspector.has_table("compras"):
        columnas_comp = {col["name"] for col in inspector.get_columns("compras")}
        nuevas_comp = [
            ("tipo_compra", "VARCHAR(20) NOT NULL DEFAULT 'NACIONAL'"),
            ("moneda", "VARCHAR(10) NOT NULL DEFAULT 'USD'"),
            ("numero_guia", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("aduana_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("fecha_vencimiento", "DATE NULL"),
            ("saldo_pendiente_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cantidad_esperada", "INTEGER NOT NULL DEFAULT 0"),
            ("descripcion_lote", "TEXT NOT NULL DEFAULT ''"),
            ("taxes_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("envio_miami_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("subtotal_miami_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("gastos_envio_venezuela_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
        ]
        for nombre_col, ddl_col in nuevas_comp:
            if nombre_col not in columnas_comp:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE compras ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        columnas_eq = {col["name"] for col in inspector.get_columns("equipos")}
        nuevas_eq = [
            ("es_consignacion", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("proveedor_consignacion_id", "INTEGER NULL"),
            ("condicion_llegada", "VARCHAR(30) NOT NULL DEFAULT 'BUENO'"),
            ("incluye_cargador", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("observaciones_llegada", "TEXT NOT NULL DEFAULT ''"),
            ("windows_os", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("licencia_bios", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("procesador", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("gpu_video", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("ram_detectada", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("disco_detectado", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("bateria_salud_real", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("mac_address", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("observaciones_tecnico", "TEXT NOT NULL DEFAULT ''"),
            ("fecha_revision_tecnica", "DATE NULL"),
            ("tecnico_revision", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("primer_costo_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("comision_preparacion_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("costo_final_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("proceso_inicial", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("marca_cpu", "VARCHAR(20) NULL"),
            ("familia_cpu", "VARCHAR(40) NULL"),
            ("generacion_cpu", "VARCHAR(40) NULL"),
            ("es_serie_h", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("ram_gb", "INTEGER NULL"),
            ("tipo_ram", "VARCHAR(10) NOT NULL DEFAULT 'DDR4'"),
            ("ssd_gb", "INTEGER NULL"),
            ("pantalla_pulgadas", "VARCHAR(12) NOT NULL DEFAULT '14\"'"),
            ("es_tactil", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("tiene_grafica_dedicada", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("precio_tabulador_usd", "NUMERIC(10, 2) NULL"),
            ("precio_personalizado", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("motivo_precio_personalizado", "TEXT NULL"),
            ("alerta_margen_bajo", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ]
        for nombre_col, ddl_col in nuevas_eq:
            if nombre_col not in columnas_eq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("liquidaciones_comisiones"):
        columnas_liq = {col["name"] for col in inspector.get_columns("liquidaciones_comisiones")}
        tipo_ts = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_liq = [
            ("estado", "VARCHAR(20) NOT NULL DEFAULT 'ACTIVA'"),
            ("anulada_por_id", "INTEGER NULL"),
            ("fecha_anulacion", f"{tipo_ts} NULL"),
            ("motivo_anulacion", "TEXT NOT NULL DEFAULT ''"),
            ("detalle_anulado_json", "TEXT NOT NULL DEFAULT '[]'"),
        ]
        for nombre_col, ddl_col in nuevas_liq:
            if nombre_col not in columnas_liq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE liquidaciones_comisiones ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("casos_postventa"):
        columnas_cp = {col["name"] for col in inspector.get_columns("casos_postventa")}
        nuevas_cp = [
            ("numero_nota_entrega", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("venta_id", "INTEGER NULL"),
            ("ingresa_apagado", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("recibido_por_id", "INTEGER NULL"),
            ("cliente_nombre_manual", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("cliente_telefono_manual", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("es_venta_historica", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("tipo_item", "VARCHAR(20) NOT NULL DEFAULT 'EQUIPO'"),
            ("fecha_compra_original", "DATE NULL"),
            ("nro_nota_historica", "VARCHAR(80) NULL"),
            ("serial_historico", "VARCHAR(120) NULL"),
            ("marca_modelo_historico", "VARCHAR(180) NULL"),
            ("descripcion_componente_historico", "TEXT NULL"),
            ("sucursal_venta_original", "VARCHAR(120) NULL"),
            ("trae_cargador", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("excepcion_fuera_plazo", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("resolucion_tipo", "VARCHAR(40) NULL"),
            ("equipo_sustituto_id", "INTEGER NULL"),
            ("articulo_sustituto_id", "INTEGER NULL"),
            ("costo_garantia_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
        ]
        for nombre_col, ddl_col in nuevas_cp:
            if nombre_col not in columnas_cp:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE casos_postventa ADD COLUMN {nombre_col} {ddl_col}")
                    )
        if motor.dialect.name == "postgresql":
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE casos_postventa ALTER COLUMN venta_id DROP NOT NULL")
                )
    if inspector.has_table("nomina_empleados"):
        columnas_ne = {col["name"] for col in inspector.get_columns("nomina_empleados")}
        for nombre_col, ddl_col in (
            ("categoria_laboral", "VARCHAR(40) NOT NULL DEFAULT 'ASESOR'"),
            ("fecha_egreso", "DATE NULL"),
            ("horas_jornada_diaria", "NUMERIC(4, 2) NOT NULL DEFAULT 8.00"),
            ("esquema_comision", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("porcentaje_comision", "NUMERIC(6, 2) NOT NULL DEFAULT 0"),
            ("comision_pasillo_pct", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("comision_leads_pct", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("notas_laborales", "TEXT NOT NULL DEFAULT ''"),
        ):
            if nombre_col not in columnas_ne:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE nomina_empleados ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("nomina_recibos"):
        columnas_nr = {col["name"] for col in inspector.get_columns("nomina_recibos")}
        for nombre_col, ddl_col in (
            ("dias_base_quincena", "INTEGER NOT NULL DEFAULT 15"),
            ("dias_laborados_prorrateo", "NUMERIC(5, 2) NOT NULL DEFAULT 15.00"),
            ("dias_extras", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("factor_dia_extra", "NUMERIC(4, 2) NOT NULL DEFAULT 1.00"),
            ("horas_extras", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("factor_hora_extra", "NUMERIC(4, 2) NOT NULL DEFAULT 1.50"),
            ("dias_no_trabajados", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("monto_prorrateado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0.00"),
            ("monto_dias_extras_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0.00"),
            ("monto_horas_extras_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0.00"),
            ("monto_descuento_faltas_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0.00"),
            ("sueldo_neto_quincena_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0.00"),
            ("detalle_novedades", "TEXT NOT NULL DEFAULT ''"),
        ):
            if nombre_col not in columnas_nr:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE nomina_recibos ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("gastos_operativos"):
        columnas_go = {col["name"] for col in inspector.get_columns("gastos_operativos")}
        for nombre_col, ddl_col in (
            ("referencia_pago", "VARCHAR(120) NULL"),
            ("subcategoria_servicio", "VARCHAR(120) NULL"),
            ("tipo_tasa_referencia", "VARCHAR(20) NULL"),
            ("tasa_referencia_aplicada", "NUMERIC(14, 4) NULL"),
            ("tasa_usdt_dia", "NUMERIC(14, 4) NULL"),
            ("equivalente_usdt", "NUMERIC(14, 2) NULL"),
            ("comprobante_imagen_b64", "TEXT NULL"),
            ("comprobante_mime", "VARCHAR(40) NULL"),
        ):
            if nombre_col not in columnas_go:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE gastos_operativos ADD COLUMN {nombre_col} {ddl_col}")
                    )

    if inspector.has_table("pagos"):
        columnas_pg = {col["name"] for col in inspector.get_columns("pagos")}
        for nombre_col, ddl_col in (
            ("tipo_tasa_referencia", "VARCHAR(20) NULL"),
            ("tasa_referencia_aplicada", "NUMERIC(14, 4) NULL"),
            ("equivalente_usdt", "NUMERIC(14, 2) NULL"),
            ("comprobante_imagen_b64", "TEXT NULL"),
            ("comprobante_mime", "VARCHAR(40) NULL"),
        ):
            if nombre_col not in columnas_pg:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE pagos ADD COLUMN {nombre_col} {ddl_col}")
                    )

    if inspector.has_table("cierres_caja"):
        # 1. Deduplicar cierres de caja repetidos por (fecha, sucursal_id), conservando
        #    prioritariamente el ya recibido en Administración o el más reciente.
        with motor.begin() as conexion:
            filas = conexion.execute(
                text(
                    """
                    SELECT id, fecha, sucursal_id, resumen_operativo_json
                    FROM cierres_caja
                    ORDER BY fecha ASC, COALESCE(sucursal_id, -1) ASC, id DESC
                    """
                )
            ).fetchall()
            por_clave: dict[tuple[str, int], list[tuple[int, bool]]] = {}
            for row in filas:
                cid = int(row[0])
                clave = (str(row[1]), int(row[2]) if row[2] is not None else -1)
                resumen_txt = str(row[3] or "")
                recibido = '"recibido": true' in resumen_txt or '"recibido":true' in resumen_txt
                por_clave.setdefault(clave, []).append((cid, recibido))

            for _clave, grupo in por_clave.items():
                if len(grupo) <= 1:
                    continue
                grupo_ordenado = sorted(grupo, key=lambda x: (0 if x[1] else 1, -x[0]))
                for dup_id, _rec in grupo_ordenado[1:]:
                    tiene_traslado = conexion.execute(
                        text("SELECT 1 FROM pagos WHERE referencia = :ref LIMIT 1"),
                        {"ref": f"REC-CIERRE-{dup_id}"},
                    ).fetchone()
                    if not tiene_traslado:
                        conexion.execute(
                            text("DELETE FROM cierres_caja WHERE id = :cid"),
                            {"cid": dup_id},
                        )

            # 2. Índice único para impedir cierres duplicados por fecha y sucursal
            conexion.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_cierres_caja_fecha_sucursal "
                    "ON cierres_caja (fecha, COALESCE(sucursal_id, -1))"
                )
            )

    # Tablas de Acceso Seguro de Creador (Passkeys WebAuthn + Magic Link)
    es_pg = motor.dialect.name == "postgresql"
    tipo_pk = "SERIAL PRIMARY KEY" if es_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    tipo_ts = "TIMESTAMPTZ" if es_pg else "DATETIME"
    with motor.begin() as conexion:
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS usuario_passkeys (
                    id {tipo_pk},
                    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
                    credential_id VARCHAR(512) NOT NULL UNIQUE,
                    public_key TEXT NOT NULL,
                    sign_count INTEGER NOT NULL DEFAULT 0,
                    nombre_dispositivo VARCHAR(160) NOT NULL DEFAULT 'Dispositivo Passkey',
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    ultimo_uso_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auth_magic_links (
                    id {tipo_pk},
                    email VARCHAR(180) NOT NULL,
                    token_hash VARCHAR(128) NOT NULL UNIQUE,
                    expira_en {tipo_ts} NOT NULL,
                    usado BOOLEAN NOT NULL DEFAULT FALSE,
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS activos_fijos (
                    id {tipo_pk},
                    codigo_activo VARCHAR(30) NOT NULL UNIQUE,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    sucursal VARCHAR(120) NOT NULL DEFAULT '',
                    ubicacion_interna VARCHAR(160) NOT NULL DEFAULT '',
                    categoria VARCHAR(40) NOT NULL DEFAULT 'MOBILIARIO_EQUIPO',
                    descripcion VARCHAR(255) NOT NULL,
                    marca VARCHAR(100) NOT NULL DEFAULT '',
                    modelo VARCHAR(100) NOT NULL DEFAULT '',
                    serial VARCHAR(120) NOT NULL DEFAULT '',
                    cantidad INTEGER NOT NULL DEFAULT 1,
                    costo_unitario_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    valor_total_usd NUMERIC(14, 2) NOT NULL DEFAULT 0,
                    estado VARCHAR(30) NOT NULL DEFAULT 'OPERATIVO',
                    fecha_adquisicion DATE NULL,
                    responsable VARCHAR(160) NOT NULL DEFAULT '',
                    es_apertura_inicial BOOLEAN NOT NULL DEFAULT TRUE,
                    observaciones TEXT NOT NULL DEFAULT '',
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    actualizado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS activos_fijos_movimientos (
                    id {tipo_pk},
                    activo_id INTEGER NOT NULL REFERENCES activos_fijos(id) ON DELETE CASCADE,
                    tipo_movimiento VARCHAR(40) NOT NULL,
                    sucursal_origen VARCHAR(120) NOT NULL DEFAULT '',
                    sucursal_destino VARCHAR(120) NOT NULL DEFAULT '',
                    usuario_id INTEGER NULL REFERENCES usuarios(id),
                    motivo TEXT NOT NULL DEFAULT '',
                    fecha {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auditorias_inventario (
                    id {tipo_pk},
                    codigo VARCHAR(40) NOT NULL UNIQUE,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    fecha_inicio_periodo DATE NOT NULL,
                    fecha_corte DATE NOT NULL,
                    conteo_ciego BOOLEAN NOT NULL DEFAULT TRUE,
                    estado VARCHAR(20) NOT NULL DEFAULT 'ABIERTA',
                    observaciones TEXT NOT NULL DEFAULT '',
                    creado_por_id INTEGER NOT NULL REFERENCES usuarios(id),
                    cerrado_por_id INTEGER NULL REFERENCES usuarios(id),
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    cerrado_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auditorias_inventario_detalle (
                    id {tipo_pk},
                    auditoria_id INTEGER NOT NULL REFERENCES auditorias_inventario(id) ON DELETE CASCADE,
                    tipo_item VARCHAR(20) NOT NULL,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    equipo_id INTEGER NULL REFERENCES equipos(id),
                    articulo_id INTEGER NULL REFERENCES catalogo_articulos(id),
                    serial VARCHAR(100) NOT NULL DEFAULT '',
                    sku VARCHAR(80) NOT NULL DEFAULT '',
                    descripcion VARCHAR(255) NOT NULL DEFAULT '',
                    categoria VARCHAR(100) NOT NULL DEFAULT '',
                    estado_equipo VARCHAR(30) NOT NULL DEFAULT '',
                    cantidad_teorica INTEGER NOT NULL DEFAULT 0,
                    cantidad_contada INTEGER NULL,
                    diferencia INTEGER NOT NULL DEFAULT 0,
                    estado_verificacion VARCHAR(25) NOT NULL DEFAULT 'PENDIENTE',
                    costo_unitario_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    precio_venta_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    observacion TEXT NOT NULL DEFAULT '',
                    verificado_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS sistema_sync_estado (
                    id INTEGER PRIMARY KEY,
                    version BIGINT NOT NULL DEFAULT 1,
                    ultimo_modulo VARCHAR(100) NOT NULL DEFAULT '',
                    actualizado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        if motor.dialect.name == "postgresql":
            conexion.execute(
                text(
                    "INSERT INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 1, 'inicio') ON CONFLICT (id) DO NOTHING"
                )
            )
        else:
            conexion.execute(
                text(
                    "INSERT OR IGNORE INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 1, 'inicio')"
                )
            )
    if inspector.has_table("ordenes_recepcion_tecnica"):
        columnas_ort = {col["name"] for col in inspector.get_columns("ordenes_recepcion_tecnica")}
        nuevas_ort = [
            ("monto_pagado_ingreso_usd", "NUMERIC(10, 2) NOT NULL DEFAULT 0"),
            ("tipo_pago_ingreso", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("instrumento_pago_id", "INTEGER NULL"),
            ("referencia_pago_ingreso", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("pago_ingreso_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_ort:
            if nombre_col not in columnas_ort:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE ordenes_recepcion_tecnica ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        columnas_eq_et = {col["name"] for col in inspector.get_columns("equipos")}
        tipo_ts_eq = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_eq_et = [
            ("marca", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("serial_provisional", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("especificaciones_verificadas", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("version_etiqueta", "INTEGER NOT NULL DEFAULT 1"),
            ("etiqueta_impresa_en", f"{tipo_ts_eq} NULL"),
            ("sub_almacen", "VARCHAR(30) NULL"),
        ]
        for nombre_col, ddl_col in nuevas_eq_et:
            if nombre_col not in columnas_eq_et:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("compra_recepcion_unidades"):
        columnas_cru = {col["name"] for col in inspector.get_columns("compra_recepcion_unidades")}
        tipo_ts_cru = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_cru = [
            ("serial_provisional", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("especificaciones_verificadas", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("version_etiqueta", "INTEGER NOT NULL DEFAULT 1"),
            ("etiqueta_impresa_en", f"{tipo_ts_cru} NULL"),
        ]
        for nombre_col, ddl_col in nuevas_cru:
            if nombre_col not in columnas_cru:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE compra_recepcion_unidades ADD COLUMN {nombre_col} {ddl_col}")
                    )


@asynccontextmanager
async def ciclo_vida(_app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=motor)
    asegurar_columnas_compatibles()
    bd = SesionLocal()
    try:
        ejecutar_semilla(bd)
        ejecutar_semilla_finanzas(bd)
        asegurar_plan_cuentas(bd)
        asegurar_semilla_tabulador(bd)
        # Reversión idempotente única (14/12/2026) solicitada por Dirección:
        # separar cargadores adjuntos a equipos no vendidos (devolver stock a Depósito y restar costo) + destildar incluye_cargador
        if motor.dialect.name == "postgresql":
            try:
                from app.modelos_admin_finanzas import AuditoriaSistema as _AudSep
                from app.servicios.separar_cargadores_service import separar_cargadores_de_equipos as _sep_carg

                ya_sep = (
                    bd.query(_AudSep.id)
                    .filter(_AudSep.accion == "SEPARAR_CARGADORES_EQUIPOS_1412")
                    .first()
                )
                if ya_sep is None:
                    res_sep = _sep_carg(bd, usuario=None, accion_auditoria="SEPARAR_CARGADORES_EQUIPOS_1412")
                    print(f"[SEPARAR-CARGADORES-1412] OK {res_sep}")

                from app.servicios.separar_cargadores_service import (
                    trasladar_cargadores_a_tekio_central_1412 as _trs_central,
                )

                ya_trs_c = (
                    bd.query(_AudSep.id)
                    .filter(_AudSep.accion == "TRASLADO_CARGADORES_CENTRAL_1412")
                    .first()
                )
                if ya_trs_c is None:
                    res_trs_c = _trs_central(bd)
                    print(f"[TRASLADO-CARGADORES-CENTRAL-1412] OK {res_trs_c}")

                from app.servicios.separar_cargadores_service import (
                    corregir_auditoria_central_y_revertir_trs_1412 as _corr_aud_c,
                )

                ya_corr_c = (
                    bd.query(_AudSep.id)
                    .filter(_AudSep.accion == "CORRECCION_AUD_CENTRAL_1412")
                    .first()
                )
                if ya_corr_c is None:
                    res_corr_c = _corr_aud_c(bd)
                    print(f"[CORRECCION-AUD-CENTRAL-1412] OK {res_corr_c}")

                ya_rev_cashea = (
                    bd.query(_AudSep.id)
                    .filter(_AudSep.accion == "REVERSO_ULTIMO_LOTE_CASHEA_1412")
                    .first()
                )
                if ya_rev_cashea is None:
                    from app.modelos import RolUsuario as _RolRev, Usuario as _UsrRev
                    from app.modelos_finanzas import CasheaLoteLiquidacion as _LoteCashea
                    from app.rutas.cashea_conciliacion import (
                        reversar_lote_cashea_servicio as _rev_lote_cashea,
                    )
                    from app.servicios.auditoria_service import registrar_auditoria as _reg_aud_rev

                    ultimo_lote = (
                        bd.query(_LoteCashea)
                        .order_by(_LoteCashea.id.desc())
                        .first()
                    )
                    usr_dir_rev = (
                        bd.query(_UsrRev)
                        .filter(_UsrRev.rol == _RolRev.DIRECCION.value, _UsrRev.activo.is_(True))
                        .order_by(_UsrRev.id.asc())
                        .first()
                    )
                    if ultimo_lote is not None:
                        res_rev_cashea = _rev_lote_cashea(
                            bd,
                            ultimo_lote,
                            usr_dir_rev,
                            motivo="Reverso solicitado el 14/12 para recargar en BNC 7756",
                        )
                    else:
                        res_rev_cashea = {"ok": False, "motivo": "No existe ningún lote Cashea para reversar."}
                    _reg_aud_rev(
                        bd,
                        usuario=usr_dir_rev,
                        modulo="FINANZAS_CASHEA",
                        accion="REVERSO_ULTIMO_LOTE_CASHEA_1412",
                        entidad_id=str(res_rev_cashea.get("lote_id_reversado") or "NONE"),
                        detalle_anterior={},
                        detalle_nuevo=res_rev_cashea,
                    )
                    bd.commit()
                    print(f"[REVERSO-LOTE-CASHEA-1412] OK {res_rev_cashea}")

                ya_aj_cent = (
                    bd.query(_AudSep.id)
                    .filter(_AudSep.accion == "AJUSTE_CENTAVO_CASHEA_1412")
                    .first()
                )
                if ya_aj_cent is None:
                    from decimal import Decimal as _DC, ROUND_HALF_UP as _RHU
                    from app.modelos import RolUsuario as _RolAj, Usuario as _UsrAj
                    from app.modelos_finanzas import (
                        CasheaLoteLiquidacion as _LoteAj,
                        MonedaInstrumento as _MonAj,
                        Pago as _PagoAj,
                        TipoDocumentoPago as _TdpAj,
                        TipoMovimientoPago as _TmpAj,
                        Venta as _VentaAj,
                    )
                    from app.servicios.auditoria_service import registrar_auditoria as _reg_aud_aj
                    from app.servicios.contabilidad_service import registrar_asiento as _reg_as_aj

                    lote_aj = (
                        bd.query(_LoteAj)
                        .filter(_LoteAj.total_pagado_real_usd == _DC("169.42"))
                        .order_by(_LoteAj.id.desc())
                        .first()
                    )
                    usr_dir_aj = (
                        bd.query(_UsrAj)
                        .filter(_UsrAj.rol == _RolAj.DIRECCION.value, _UsrAj.activo.is_(True))
                        .order_by(_UsrAj.id.asc())
                        .first()
                    )
                    if lote_aj is not None:
                        lote_aj.total_pagado_real_usd = _DC("169.41")
                        lote_aj.total_descuento_real_usd = _DC("25.59")
                        lote_aj.total_diferencia_usd = _DC("-0.01")

                        v_n13 = (
                            bd.query(_VentaAj)
                            .filter(
                                _VentaAj.cashea_lote_liquidacion_id == lote_aj.id,
                                _VentaAj.numero_venta == "N-0013",
                            )
                            .first()
                        )
                        if v_n13 is not None:
                            v_n13.cashea_monto_pagado_real_usd = _DC("65.98")
                            v_n13.cashea_descuento_real_usd = _DC("12.02")
                            v_n13.cashea_diferencia_usd = _DC("-0.01")

                        pg_aj = (
                            bd.query(_PagoAj)
                            .filter(
                                _PagoAj.tipo_documento == _TdpAj.CASHEA.value,
                                _PagoAj.tipo_movimiento == _TmpAj.INGRESO.value,
                                _PagoAj.anulado.is_(False),
                                _PagoAj.nota.like(f"Liquidación Lote Cashea #{lote_aj.id}%"),
                            )
                            .order_by(_PagoAj.id.desc())
                            .first()
                        )
                        nuevo_monto_orig = None
                        if pg_aj is not None:
                            pg_aj.usd_nominal = _DC("169.41")
                            pg_aj.cubre_promo_usd = _DC("169.41")
                            if pg_aj.moneda == _MonAj.BS.value and pg_aj.tasa_bcv_dia and pg_aj.tasa_bcv_dia > 0:
                                pg_aj.monto_moneda_origen = (_DC("169.41") * _DC(str(pg_aj.tasa_bcv_dia))).quantize(_DC("0.01"), rounding=_RHU)
                                if pg_aj.tasa_usdt_dia and pg_aj.tasa_usdt_dia > 0:
                                    pg_aj.usd_real = (pg_aj.monto_moneda_origen / _DC(str(pg_aj.tasa_usdt_dia))).quantize(_DC("0.01"), rounding=_RHU)
                                else:
                                    pg_aj.usd_real = _DC("169.41")
                            else:
                                pg_aj.monto_moneda_origen = _DC("169.41")
                                pg_aj.usd_real = _DC("169.41")
                            nuevo_monto_orig = float(pg_aj.monto_moneda_origen)
                            pg_aj.nota = (pg_aj.nota or "").replace("169.42", "169.41").replace("25.58", "25.59")

                        as_aj = _reg_as_aj(
                            bd,
                            fecha=lote_aj.fecha_deposito,
                            referencia=f"AJ-CENT-CASHEA-{lote_aj.id}",
                            modulo_origen="CASHEA_AJUSTE_CENTAVO",
                            entidad_id=str(lote_aj.id),
                            descripcion=f"Ajuste redondeo $0.01 en Lote Cashea #{lote_aj.id} ($169.42 -> $169.41)",
                            creado_por_id=usr_dir_aj.id if usr_dir_aj else None,
                            lineas=[
                                {
                                    "codigo_cuenta": "6.3.03",
                                    "debe_usd": _DC("0.01"),
                                    "descripcion": f"Ajuste $0.01 comisiones Cashea Lote #{lote_aj.id}",
                                },
                                {
                                    "codigo_cuenta": "1.1.01",
                                    "haber_usd": _DC("0.01"),
                                    "descripcion": f"Ajuste $0.01 ingreso neto real Cashea Lote #{lote_aj.id}",
                                },
                            ],
                        )
                        res_aj_cent = {
                            "ok": True,
                            "lote_id": lote_aj.id,
                            "nuevo_pagado_real_usd": 169.41,
                            "nuevo_descuento_real_usd": 25.59,
                            "pago_id": pg_aj.id if pg_aj else None,
                            "nuevo_monto_moneda_origen": nuevo_monto_orig,
                            "moneda": pg_aj.moneda if pg_aj else None,
                            "asiento_ajuste_id": as_aj.id,
                        }
                    else:
                        res_aj_cent = {"ok": False, "motivo": "No se encontró lote Cashea con total 169.42."}

                    _reg_aud_aj(
                        bd,
                        usuario=usr_dir_aj,
                        modulo="FINANZAS_CASHEA",
                        accion="AJUSTE_CENTAVO_CASHEA_1412",
                        entidad_id=str(res_aj_cent.get("lote_id") or "NONE"),
                        detalle_anterior={"total_pagado_real_usd": 169.42},
                        detalle_nuevo=res_aj_cent,
                    )
                    bd.commit()
                    print(f"[AJUSTE-CENTAVO-CASHEA-1412] OK {res_aj_cent}")
            except Exception as _exc_sep:
                bd.rollback()
                print(f"[SEPARAR-CARGADORES-1412] ERROR {_exc_sep}")
        # Completar username automático en minúsculas para usuarios existentes que aún no lo tengan
        from app.modelos import Usuario as _Usuario
        from app.rutas.usuarios import generar_username_unico

        sin_user = (
            bd.query(_Usuario)
            .filter(
                _Usuario.tiene_acceso.is_(True),
                (_Usuario.username.is_(None)) | (_Usuario.username == ""),
            )
            .all()
        )
        for u in sin_user:
            u.username = generar_username_unico(
                bd, deseado=None, correo=u.correo, nombre=u.nombre, excluir_id=u.id
            )
            bd.flush()

        # Alta/corrección idempotente solicitada por Dirección: iPad 5th Gen 32GB serial DMPVNAMJHLF9 en Tekio Central
        try:
            from datetime import date as _date
            from decimal import Decimal as _Dec
            from sqlalchemy import func as _func, or_ as _or
            from sqlalchemy.orm import joinedload as _joinedload
            from app.modelos import CatalogoArticulo as _CatArt, Sucursal as _Suc, TipoArticulo as _TipoArt
            from app.modelos_logistica import (
                Equipo as _Eq,
                EstadoEquipo as _EstEq,
                MovimientoInventario as _MovInv,
                TipoMovimientoInventario as _TipoMov,
            )

            serial_obj = "DMPVNAMJHLF9"
            palabras_excluir = (
                "cargador", "charger", "cable", "funda", "forro", "estuche", "case",
                "protector", "vidrio", "mica", "adaptador", "adapter", "cubo", "fuente",
                "audifono", "teclado", "lapiz", "pencil", "bateria", "pantalla", "display",
                "touch", "tactil", "flex", "pin", "conector", "5w", "10w", "12w", "18w", "20w",
            )

            def _es_accesorio_texto(txt: str) -> bool:
                t = (txt or "").lower()
                return any(w in t for w in palabras_excluir)

            suc_central = (
                bd.query(_Suc)
                .filter(_Suc.nombre.ilike("%central%"))
                .order_by(_Suc.id.asc())
                .first()
            )

            # 1. Buscar primero otro Equipo iPad ya existente en inventario (fuente más exacta)
            equipos_ipad = (
                bd.query(_Eq)
                .filter(
                    _func.upper(_Eq.serial) != serial_obj,
                    _or(_Eq.modelo.ilike("%ipad%"), _Eq.configuracion.ilike("%ipad%")),
                )
                .order_by(_Eq.id.desc())
                .all()
            )
            equipos_ipad_ok = [
                e for e in equipos_ipad if not _es_accesorio_texto(f"{e.modelo} {e.configuracion}")
            ]
            eq_ref = next(
                (
                    e
                    for e in equipos_ipad_ok
                    if ("5" in f"{e.modelo} {e.configuracion}".lower())
                    and ("32" in f"{e.modelo} {e.configuracion}".lower())
                ),
                None,
            )
            if eq_ref is None:
                eq_ref = next(
                    (e for e in equipos_ipad_ok if "5" in f"{e.modelo} {e.configuracion}".lower()),
                    equipos_ipad_ok[0] if equipos_ipad_ok else None,
                )

            # 2. Buscar en CatalogoArticulo (con o sin filtro tipo=EQUIPO, excluyendo accesorios/cargadores)
            art_ipad = None
            if eq_ref is not None and eq_ref.articulo_id is not None:
                art_ipad = (
                    bd.query(_CatArt)
                    .options(_joinedload(_CatArt.precios))
                    .filter(_CatArt.id == eq_ref.articulo_id)
                    .first()
                )
            if art_ipad is None:
                candidatos_ipad = (
                    bd.query(_CatArt)
                    .options(_joinedload(_CatArt.precios))
                    .filter(
                        _or(
                            _CatArt.descripcion.ilike("%ipad%"),
                            _CatArt.sku.ilike("%ipad%"),
                        )
                    )
                    .order_by(_CatArt.id.asc())
                    .all()
                )
                candidatos_limpios = [
                    a
                    for a in candidatos_ipad
                    if (a.tipo or "").upper() != _TipoArt.ACCESORIO.value
                    and (a.tipo or "").upper() != _TipoArt.COMPONENTE.value
                    and not _es_accesorio_texto(f"{a.sku} {a.descripcion}")
                ]
                art_ipad = next(
                    (
                        a
                        for a in candidatos_limpios
                        if ("5" in f"{a.sku} {a.descripcion}".lower())
                        and ("32" in f"{a.sku} {a.descripcion}".lower())
                    ),
                    None,
                )
                if art_ipad is None:
                    art_ipad = next(
                        (a for a in candidatos_limpios if "5" in f"{a.sku} {a.descripcion}".lower()),
                        candidatos_limpios[0] if candidatos_limpios else None,
                    )

            if suc_central is not None and (art_ipad is not None or eq_ref is not None):
                if eq_ref is None and art_ipad is not None:
                    eq_ref = (
                        bd.query(_Eq)
                        .filter(
                            _Eq.articulo_id == art_ipad.id,
                            _func.upper(_Eq.serial) != serial_obj,
                        )
                        .order_by(_Eq.id.desc())
                        .first()
                    )
                precio_vig = art_ipad.precios[0] if art_ipad and art_ipad.precios else None
                costo_ref = (
                    eq_ref.costo_compra_usd
                    if eq_ref is not None and (eq_ref.costo_compra_usd or _Dec("0")) > 0
                    else (
                        precio_vig.costo_referencia_usd
                        if precio_vig and precio_vig.costo_referencia_usd is not None
                        else _Dec("0")
                    )
                )
                primer_costo = (
                    eq_ref.primer_costo_usd
                    if eq_ref is not None and (eq_ref.primer_costo_usd or _Dec("0")) > 0
                    else costo_ref
                )
                costo_final = (
                    eq_ref.costo_final_usd
                    if eq_ref is not None and (eq_ref.costo_final_usd or _Dec("0")) > 0
                    else costo_ref
                )
                precio_promo = (
                    eq_ref.precio_promo_usd
                    if eq_ref is not None and (eq_ref.precio_promo_usd or _Dec("0")) > 0
                    else (precio_vig.precio_promo_usd if precio_vig else _Dec("0"))
                )
                target_art_id = art_ipad.id if art_ipad is not None else (eq_ref.articulo_id if eq_ref else None)
                modelo_ok = (
                    eq_ref.modelo
                    if eq_ref and eq_ref.modelo
                    else (art_ipad.descripcion if art_ipad else "iPad 5th Gen 32GB")
                )
                config_ok = eq_ref.configuracion if eq_ref and eq_ref.configuracion else "5th Gen 32GB"
                cat_ok = (
                    eq_ref.categoria
                    if eq_ref and eq_ref.categoria
                    else (art_ipad.categoria if art_ipad and art_ipad.categoria else "Tablet")
                )

                ya_existe = (
                    bd.query(_Eq)
                    .filter(_func.upper(_Eq.serial) == serial_obj)
                    .first()
                )
                if ya_existe is None:
                    nuevo_ipad = _Eq(
                        serial=serial_obj,
                        articulo_id=target_art_id,
                        modelo=modelo_ok,
                        configuracion=config_ok,
                        categoria=cat_ok,
                        ubicacion_id=suc_central.id,
                        estado=_EstEq.LISTO.value,
                        costo_compra_usd=costo_ref,
                        primer_costo_usd=primer_costo,
                        costo_final_usd=costo_final,
                        precio_promo_usd=precio_promo,
                        fecha_recepcion=_date.today(),
                        nota="Ingreso directo en Tekio Central (iPad 5th Gen 32GB solicitado por Dirección)",
                    )
                    bd.add(nuevo_ipad)
                    bd.flush()
                    bd.add(
                        _MovInv(
                            tipo=_TipoMov.AJUSTE_POSITIVO.value,
                            articulo_id=target_art_id,
                            equipo_id=nuevo_ipad.id,
                            sucursal_id=suc_central.id,
                            cantidad=1,
                            costo_unitario_usd=costo_final,
                            documento_ref=f"ING-{serial_obj}",
                            motivo="Ingreso directo iPad 5th Gen 32GB en Tekio Central",
                        )
                    )
                    print(f"[IPAD5-SYNC] CREATED serial={serial_obj} art_id={target_art_id} modelo={modelo_ok}", flush=True)
                elif ya_existe.articulo_id != target_art_id or ya_existe.modelo != modelo_ok:
                    ya_existe.articulo_id = target_art_id
                    ya_existe.modelo = modelo_ok
                    ya_existe.configuracion = config_ok
                    ya_existe.categoria = cat_ok
                    ya_existe.ubicacion_id = suc_central.id
                    ya_existe.costo_compra_usd = costo_ref
                    ya_existe.primer_costo_usd = primer_costo
                    ya_existe.costo_final_usd = costo_final
                    ya_existe.precio_promo_usd = precio_promo
                    ya_existe.nota = "Ingreso directo en Tekio Central (iPad 5th Gen 32GB solicitado por Dirección)"
                    mov_ing = (
                        bd.query(_MovInv)
                        .filter(_MovInv.equipo_id == ya_existe.id, _MovInv.documento_ref == f"ING-{serial_obj}")
                        .first()
                    )
                    if mov_ing is not None:
                        mov_ing.articulo_id = target_art_id
                        mov_ing.costo_unitario_usd = costo_final
                        mov_ing.motivo = "Ingreso directo iPad 5th Gen 32GB en Tekio Central"
                    print(f"[IPAD5-SYNC] UPDATED serial={serial_obj} art_id={target_art_id} modelo={modelo_ok}", flush=True)
            else:
                print(f"[IPAD5-SYNC] NOT_FOUND suc={bool(suc_central)} art={bool(art_ipad)} eq_ref={bool(eq_ref)}", flush=True)
        except Exception as _exc_ipad:
            print(f"[IPAD5-SYNC] ERROR {_exc_ipad}", flush=True)
            bd.rollback()

        # Correcciones puntuales idempotentes solicitadas por Dirección (N-0053 y N-0013)
        try:
            from app.modelos import Usuario as _UsuCorr
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CxcCorr,
                InstrumentoFinanciero as _InstCorr,
                Pago as _PagoCorr,
                Venta as _VentaCorr,
            )

            # 1) Nota N-0053: cambiar cobro de Pago móvil Mercantil -> Punto de venta Banesco (misma referencia)
            v53 = (
                bd.query(_VentaCorr)
                .filter(_VentaCorr.numero_venta.ilike("%0053%"))
                .order_by(_VentaCorr.id.desc())
                .first()
            )
            cxc53 = (
                bd.query(_CxcCorr)
                .filter(_CxcCorr.nro_nota_anterior.ilike("%0053%"))
                .order_by(_CxcCorr.id.desc())
                .first()
            )
            inst_pm_merc = (
                bd.query(_InstCorr)
                .filter(_InstCorr.nombre.ilike("%mercantil%"))
                .first()
            )
            inst_pos_ban = (
                bd.query(_InstCorr)
                .filter(_InstCorr.nombre.ilike("%punto%banesco%"))
                .first()
            )
            if inst_pm_merc and inst_pos_ban:
                pagos_merc: list[_PagoCorr] = []
                if v53:
                    pagos_merc = (
                        bd.query(_PagoCorr)
                        .filter(
                            _PagoCorr.venta_id == v53.id,
                            _PagoCorr.instrumento_id == inst_pm_merc.id,
                            _PagoCorr.anulado.is_(False),
                        )
                        .all()
                    )
                if not pagos_merc and cxc53:
                    # Buscar pagos de abono a CxC que mencionen N-0053 o el venta_id de la CxC
                    q_ab = bd.query(_PagoCorr).filter(
                        _PagoCorr.instrumento_id == inst_pm_merc.id,
                        _PagoCorr.anulado.is_(False),
                    )
                    if cxc53.venta_id:
                        pagos_merc = q_ab.filter(_PagoCorr.venta_id == cxc53.venta_id).all()
                    if not pagos_merc:
                        pagos_merc = q_ab.filter(_PagoCorr.nota.ilike("%0053%")).all()
                if not pagos_merc:
                    # Buscar cualquier pago en Mercantil cuya nota mencione 0053
                    pagos_merc = (
                        bd.query(_PagoCorr)
                        .filter(
                            _PagoCorr.instrumento_id == inst_pm_merc.id,
                            _PagoCorr.anulado.is_(False),
                            _PagoCorr.nota.ilike("%0053%"),
                        )
                        .all()
                    )
                for p in pagos_merc:
                    p.instrumento_id = inst_pos_ban.id
                    print(
                        f"[CORRECCION-NOTAS] N-0053 UPDATED pago_id={p.id} ref={p.referencia} monto={p.monto_moneda_origen} -> {inst_pos_ban.nombre}",
                        flush=True,
                    )
                if not pagos_merc:
                    ult_merc = (
                        bd.query(_PagoCorr)
                        .filter(_PagoCorr.instrumento_id == inst_pm_merc.id, _PagoCorr.anulado.is_(False))
                        .order_by(_PagoCorr.id.desc())
                        .limit(5)
                        .all()
                    )
                    resumen_merc = [(p.id, p.venta_id, p.tipo_documento, p.referencia, (p.nota or "")[:40]) for p in ult_merc]
                    print(
                        f"[CORRECCION-NOTAS] N-0053 sin match v53={v53.numero_venta if v53 else None} cxc53={cxc53.id if cxc53 else None} ult_merc={resumen_merc}",
                        flush=True,
                    )

            # 2) Nota N-0013: asignar vendedora/asesora a Jorgelis / Yorgelis
            v13 = (
                bd.query(_VentaCorr)
                .filter(_VentaCorr.numero_venta.ilike("N-0013"))
                .first()
            )
            jorgelis = (
                bd.query(_UsuCorr)
                .filter(_UsuCorr.nombre.ilike("%orgel%"))
                .order_by(_UsuCorr.activo.desc(), _UsuCorr.id.asc())
                .first()
            )
            if v13 and jorgelis:
                if v13.asesor_id != jorgelis.id:
                    prev_asesor = v13.asesor_id
                    v13.asesor_id = jorgelis.id
                    print(
                        f"[CORRECCION-NOTAS] N-0013 UPDATED asesor_id {prev_asesor} -> {jorgelis.id} ({jorgelis.nombre})",
                        flush=True,
                    )
                else:
                    print(
                        f"[CORRECCION-NOTAS] N-0013 ya asignada a {jorgelis.nombre} (id={jorgelis.id})",
                        flush=True,
                    )
            else:
                nombres_usu = [
                    (u.id, u.nombre, u.rol)
                    for u in bd.query(_UsuCorr).filter(_UsuCorr.activo.is_(True)).all()
                ]
                print(
                    f"[CORRECCION-NOTAS] N-0013 lookup v13={bool(v13)} jorgelis=None usuarios={nombres_usu}",
                    flush=True,
                )
        except Exception as _exc_notas:
            print(f"[CORRECCION-NOTAS] ERROR {_exc_notas}", flush=True)
            bd.rollback()

        # Alta idempotente de CxC saldo anterior de noviembre: Danielis Jimenez ($100)
        try:
            from datetime import date as _date_cxc
            from decimal import Decimal as _Dec_cxc
            from app.modelos import Sucursal as _SucCxc
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CxcAlta,
                EstadoCuentaPorCobrar as _EstCxc,
                TipoCuentaPorCobrar as _TipoCxc,
            )
            from app.modelos_logistica import Tercero as _TerCxc, TipoTercero as _TipoTer

            cli_dj = (
                bd.query(_TerCxc)
                .filter(_TerCxc.nombre.ilike("%danielis%jimenez%"))
                .first()
            )
            if cli_dj is None:
                cli_dj = _TerCxc(
                    tipo=_TipoTer.CLIENTE.value,
                    nombre="DANIELIS JIMENEZ",
                    rif_cedula="",
                    telefono="",
                    direccion="",
                )
                bd.add(cli_dj)
                bd.flush()

            ya_cxc_dj = (
                bd.query(_CxcAlta)
                .filter(
                    _CxcAlta.cliente_id == cli_dj.id,
                    _CxcAlta.nro_nota_anterior == "NOV-2026",
                )
                .first()
            )
            if ya_cxc_dj is None:
                suc_def = (
                    bd.query(_SucCxc)
                    .filter(_SucCxc.nombre.ilike("%central%"))
                    .first()
                    or bd.query(_SucCxc).order_by(_SucCxc.id.asc()).first()
                )
                nueva_cxc = _CxcAlta(
                    venta_id=None,
                    sucursal_id=suc_def.id if suc_def else None,
                    tipo=_TipoCxc.CLIENTE.value,
                    cliente_id=cli_dj.id,
                    nro_nota_anterior="NOV-2026",
                    fecha_venta_original=_date_cxc(2026, 11, 30),
                    monto_original_usd=_Dec_cxc("100.00"),
                    saldo_pendiente_usd=_Dec_cxc("100.00"),
                    observaciones="Cuenta por cobrar saldo anterior de noviembre",
                    estado=_EstCxc.PENDIENTE.value,
                )
                bd.add(nueva_cxc)
                bd.flush()
                print(
                    f"[CXC-DANIELIS] CREATED cxc_id={nueva_cxc.id} cliente_id={cli_dj.id} suc={suc_def.nombre if suc_def else None} monto=100.00 nota=NOV-2026",
                    flush=True,
                )
            else:
                print(
                    f"[CXC-DANIELIS] EXISTS cxc_id={ya_cxc_dj.id} saldo={ya_cxc_dj.saldo_pendiente_usd} estado={ya_cxc_dj.estado}",
                    flush=True,
                )
        except Exception as _exc_dj:
            print(f"[CXC-DANIELIS] ERROR {_exc_dj}", flush=True)
            bd.rollback()

        # Carga idempotente de movimientos faltantes auditados en los 4 chats WhatsApp (01-05 Dic 2026)
        try:
            from datetime import date as _d
            from decimal import Decimal as _D
            from app.modelos import Usuario as _UAdm
            from app.modelos_admin_finanzas import GastoOperativo as _GO
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CXC,
                EstadoCuentaPorCobrar as _ECXC,
                EstadoVerificacionPago as _EVP,
                Pago as _PG,
                TipoDocumentoPago as _TDP,
                TipoMovimientoPago as _TMP,
            )

            usu_dir = (
                bd.query(_UAdm)
                .filter(_UAdm.rol == "DIRECCION", _UAdm.activo.is_(True))
                .order_by(_UAdm.id.asc())
                .first()
            )
            uid_dir = usu_dir.id if usu_dir else 1
            creados_sync: list[str] = []

            # A) 3 Cambios de Divisa: Egreso Mercantil (inst=9) -> Ingreso Binance (inst=2)
            cambios = [
                (_d(2026, 12, 1), _D("80249.98"), _D("75.00"), _D("1070.00"), "854584", "362638", "Cambio Bs/USDT · Mayerly Anaya"),
                (_d(2026, 12, 1), _D("104860.00"), _D("98.00"), _D("1070.00"), "784448", "168833", "Cambio Bs/USDT · Arelis"),
                (_d(2026, 12, 4), _D("65230.80"), _D("60.00"), _D("1087.18"), "994360", "406592", "Cambio Bs/USDT · 04/12/26"),
            ]
            for f_op, m_bs, m_usdt, tasa_op, ref_out, ref_in, desc_op in cambios:
                if not bd.query(_PG).filter(_PG.referencia == ref_out).first():
                    bd.add(
                        _PG(
                            venta_id=None,
                            instrumento_id=9,
                            fecha=f_op,
                            tipo_movimiento=_TMP.EGRESO.value,
                            tipo_documento=_TDP.CAMBIO_DIVISA.value,
                            monto_moneda_origen=m_bs,
                            moneda="BS",
                            tasa_bcv_dia=tasa_op,
                            tasa_usdt_dia=tasa_op,
                            usd_nominal=m_usdt,
                            usd_real=m_usdt,
                            cubre_promo_usd=_D("0.00"),
                            referencia=ref_out,
                            estado_verificacion=_EVP.CONFIRMADO.value,
                            nota=f"{desc_op} (Egreso Mercantil -> Binance Ref {ref_in})",
                        )
                    )
                    creados_sync.append(f"CAMBIO_OUT:{ref_out}")
                if not bd.query(_PG).filter(_PG.referencia == ref_in).first():
                    bd.add(
                        _PG(
                            venta_id=None,
                            instrumento_id=2,
                            fecha=f_op,
                            tipo_movimiento=_TMP.INGRESO.value,
                            tipo_documento=_TDP.CAMBIO_DIVISA.value,
                            monto_moneda_origen=m_usdt,
                            moneda="USDT",
                            tasa_bcv_dia=tasa_op,
                            tasa_usdt_dia=tasa_op,
                            usd_nominal=m_usdt,
                            usd_real=m_usdt,
                            cubre_promo_usd=_D("0.00"),
                            referencia=ref_in,
                            estado_verificacion=_EVP.CONFIRMADO.value,
                            nota=f"{desc_op} (Ingreso Binance desde Mercantil Ref {ref_out})",
                        )
                    )
                    creados_sync.append(f"CAMBIO_IN:{ref_in}")

            # B) Nómina faltante: Caira Romero $50 Binance (01/12/26)
            ref_caira = "468816015131779072"
            if not bd.query(_PG).filter(_PG.referencia == ref_caira).first():
                bd.add(
                    _PG(
                        venta_id=None,
                        instrumento_id=2,
                        fecha=_d(2026, 12, 1),
                        tipo_movimiento=_TMP.EGRESO.value,
                        tipo_documento=_TDP.NOMINA.value,
                        monto_moneda_origen=_D("50.00"),
                        moneda="USDT",
                        tasa_bcv_dia=_D("0"),
                        tasa_usdt_dia=_D("0"),
                        usd_nominal=_D("50.00"),
                        usd_real=_D("50.00"),
                        cubre_promo_usd=_D("0.00"),
                        referencia=ref_caira,
                        estado_verificacion=_EVP.CONFIRMADO.value,
                        nota="Pago quincenal · 2026-11-Q2 · CAIRA ROMERO ($50 Binance + $50 abonados a CxC #3)",
                    )
                )
                creados_sync.append("NOMINA:CAIRA_50")

            # C) 7 Gastos Operativos faltantes (GAS-0004 .. GAS-0010) + su Pago EGRESO
            gastos_faltantes = [
                ("GAS-0004", _d(2026, 12, 2), "INSUMOS", 2, "Compra Navidad", "433638240040", "BS", _D("9320.90"), _D("932.09"), _D("10.00"), 9, "2 arbolitos de navidad para decorar Tekio Central"),
                ("GAS-0005", _d(2026, 12, 2), "ALQUILER", 2, "Angélica Álvarez", "ALQ-V41-DIC26", "USD", _D("120.00"), _D("932.09"), _D("120.00"), 18, "Canon de arrendamiento Dic 2026 Local V-41 (Cash)"),
                ("GAS-0006", _d(2026, 12, 3), "INSUMOS", 2, "Tienda Corneta", "074810", "BS", _D("9455.00"), _D("934.30"), _D("10.12"), 9, "Compra de cargador para corneta de Tekio Central"),
                ("GAS-0007", _d(2026, 12, 3), "INSUMOS", 2, "Insumos Tienda", "277716", "BS", _D("6000.00"), _D("1000.00"), _D("6.00"), 9, "Compra de ambientador para tienda"),
                ("GAS-0008", _d(2026, 12, 4), "TRANSPORTE", 3, "Ridery", "050575", "BS", _D("5631.60"), _D("935.48"), _D("6.02"), 9, "Ridery para trasladar a Caira y Yorgelis a Tekio Centro"),
                ("GAS-0009", _d(2026, 12, 4), "HONORARIOS", 2, "Anthony Torcates", "927296", "USDT", _D("80.00"), _D("935.48"), _D("80.00"), 2, "Honorarios Contables Diciembre 2026 · Anthony Torcates"),
                ("GAS-0010", _d(2026, 12, 5), "INSUMOS", 3, "Decoración Navidad", "463077", "BS", _D("17079.96"), _D("935.48"), _D("18.26"), 9, "Compra de adornos navideños para Tekio Centro y copitos para Central"),
            ]
            for cod, f_g, cat, suc_g, prov, ref_g, mon, m_orig, tasa_g, m_usd, inst_g, desc_g in gastos_faltantes:
                if not bd.query(_GO).filter(_GO.codigo == cod).first():
                    pago_g = _PG(
                        venta_id=None,
                        instrumento_id=inst_g,
                        fecha=f_g,
                        tipo_movimiento=_TMP.EGRESO.value,
                        tipo_documento=_TDP.GASTO_OPERATIVO.value,
                        monto_moneda_origen=m_orig,
                        moneda=mon,
                        tasa_bcv_dia=tasa_g,
                        tasa_usdt_dia=tasa_g,
                        usd_nominal=m_usd,
                        usd_real=m_usd,
                        cubre_promo_usd=_D("0.00"),
                        referencia=ref_g,
                        estado_verificacion=_EVP.CONFIRMADO.value,
                        nota=f"{cod} · {cat} · {desc_g}",
                    )
                    bd.add(pago_g)
                    bd.flush()
                    bd.add(
                        _GO(
                            codigo=cod,
                            fecha=f_g,
                            categoria=cat,
                            sucursal_id=suc_g,
                            proveedor=prov,
                            factura_comprobante=ref_g,
                            referencia_pago=ref_g,
                            descripcion=desc_g,
                            moneda=mon,
                            monto_origen=m_orig,
                            tasa_bcv=tasa_g,
                            monto_usd=m_usd,
                            instrumento_id=inst_g,
                            pago_egreso_id=pago_g.id,
                            usuario_id=uid_dir,
                        )
                    )
                    creados_sync.append(f"GASTO:{cod}")

            # D) 2 Egresos de Tesorería / Préstamos en Binance (Joel Campos $1.000 e Iader Jaramillo $32)
            egresos_tes = [
                (_d(2026, 12, 3), _D("1000.00"), "469224606135156736", "Pago CxP / Préstamo Joel Campos · Saldo restante $2.000"),
                (_d(2026, 12, 4), _D("32.00"), "941696", "Reposición a Iader Jaramillo por préstamo a Caja Chica Tekio Centro"),
            ]
            for f_t, m_t, ref_t, nota_t in egresos_tes:
                if not bd.query(_PG).filter(_PG.referencia == ref_t, _PG.anulado.is_(False)).first():
                    bd.add(
                        _PG(
                            venta_id=None,
                            instrumento_id=2,
                            fecha=f_t,
                            tipo_movimiento=_TMP.EGRESO.value,
                            tipo_documento=_TDP.TESORERIA.value,
                            monto_moneda_origen=m_t,
                            moneda="USDT",
                            tasa_bcv_dia=_D("0"),
                            tasa_usdt_dia=_D("0"),
                            usd_nominal=m_t,
                            usd_real=m_t,
                            cubre_promo_usd=_D("0.00"),
                            referencia=ref_t,
                            estado_verificacion=_EVP.CONFIRMADO.value,
                            nota=nota_t,
                        )
                    )
                    creados_sync.append(f"TESORERIA:{ref_t}")

            # E) Cobro y cancelación total de CxC #59 Danielis Jiménez ($100 Binance Ref 843328, 05/12/26)
            ref_dj = "843328"
            cxc_dj_59 = (
                bd.query(_CXC)
                .filter(_CXC.nro_nota_anterior == "NOV-2026", _CXC.monto_original_usd == _D("100.00"))
                .first()
            )
            if cxc_dj_59 and cxc_dj_59.estado != _ECXC.PAGADA.value:
                if not bd.query(_PG).filter(_PG.referencia == ref_dj, _PG.anulado.is_(False)).first():
                    bd.add(
                        _PG(
                            venta_id=None,
                            instrumento_id=2,
                            fecha=_d(2026, 12, 5),
                            tipo_movimiento=_TMP.INGRESO.value,
                            tipo_documento=_TDP.ABONO.value,
                            monto_moneda_origen=_D("100.00"),
                            moneda="USDT",
                            tasa_bcv_dia=_D("0"),
                            tasa_usdt_dia=_D("0"),
                            usd_nominal=_D("100.00"),
                            usd_real=_D("100.00"),
                            cubre_promo_usd=_D("100.00"),
                            referencia=ref_dj,
                            estado_verificacion=_EVP.CONFIRMADO.value,
                            nota="Pago final CxC Danielis Jiménez (saldo anterior noviembre) · Deuda Saldada",
                        )
                    )
                cxc_dj_59.saldo_pendiente_usd = _D("0.00")
                cxc_dj_59.estado = _ECXC.PAGADA.value
                creados_sync.append(f"CXC_PAGADA:DJ_id{cxc_dj_59.id}")

            print(f"[SYNC-CHATS-DIC26] OK creados={len(creados_sync)} detalle={creados_sync}", flush=True)
        except Exception as _exc_sc:
            print(f"[SYNC-CHATS-DIC26] ERROR {_exc_sc}", flush=True)
            bd.rollback()

        # Ajustes idempotentes solicitados por Dirección: CxP Joel Campos ($3.000 - $1.000 = $2.000) y Cambio Iader ($32)
        try:
            from datetime import date as _d2
            from decimal import Decimal as _D2
            from app.modelos import Usuario as _UAdm2
            from app.modelos_contabilidad import Prestamo as _PR, PrestamoCuota as _PRC
            from app.modelos_finanzas import (
                EstadoVerificacionPago as _EVP2,
                Pago as _PG2,
                TipoDocumentoPago as _TDP2,
                TipoMovimientoPago as _TMP2,
            )

            usu_dir2 = (
                bd.query(_UAdm2)
                .filter(_UAdm2.rol == "DIRECCION", _UAdm2.activo.is_(True))
                .order_by(_UAdm2.id.asc())
                .first()
            )
            uid_dir2 = usu_dir2.id if usu_dir2 else 1
            acciones_ji: list[str] = []

            # 1) CxP / Préstamo Joel Campos ($3.000 de Noviembre) + vincular abono $1.000 (Ref 469224606135156736)
            pago_joel = (
                bd.query(_PG2)
                .filter(_PG2.referencia == "469224606135156736", _PG2.anulado.is_(False))
                .first()
            )
            prest_joel = (
                bd.query(_PR)
                .filter(_PR.acreedor.ilike("%joel%campos%"))
                .first()
            )
            if prest_joel is None:
                prest_joel = _PR(
                    acreedor="JOEL CAMPOS",
                    monto_principal_usd=_D2("3000.00"),
                    tasa_interes_anual_pct=_D2("0.0000"),
                    plazo_meses=3,
                    fecha_inicio=_d2(2026, 11, 30),
                    estado="ACTIVO",
                    instrumento_desembolso_id=None,
                    notas="Cuenta por pagar saldo anterior de noviembre ($3.000)",
                    creado_por_id=uid_dir2,
                )
                bd.add(prest_joel)
                bd.flush()
                bd.add_all(
                    [
                        _PRC(
                            prestamo_id=prest_joel.id,
                            nro_cuota=1,
                            fecha_vencimiento=_d2(2026, 12, 3),
                            capital_usd=_D2("1000.00"),
                            interes_usd=_D2("0.00"),
                            cuota_total_usd=_D2("1000.00"),
                            estado="PAGADA",
                            fecha_pago=_d2(2026, 12, 3),
                            pago_egreso_id=pago_joel.id if pago_joel else None,
                            instrumento_pago_id=2,
                            referencia_pago="469224606135156736",
                        ),
                        _PRC(
                            prestamo_id=prest_joel.id,
                            nro_cuota=2,
                            fecha_vencimiento=_d2(2026, 12, 31),
                            capital_usd=_D2("1000.00"),
                            interes_usd=_D2("0.00"),
                            cuota_total_usd=_D2("1000.00"),
                            estado="PENDIENTE",
                        ),
                        _PRC(
                            prestamo_id=prest_joel.id,
                            nro_cuota=3,
                            fecha_vencimiento=_d2(2027, 1, 31),
                            capital_usd=_D2("1000.00"),
                            interes_usd=_D2("0.00"),
                            cuota_total_usd=_D2("1000.00"),
                            estado="PENDIENTE",
                        ),
                    ]
                )
                acciones_ji.append(f"JOEL_CXP_CREATED:id={prest_joel.id}")

            # 2) $32 de Iader: ajustar apertura Caja Chica Gran Bazar (inst=21) de $100 -> $68 y registrar como CAMBIO_DIVISA (-$32 USDT -> +$32 Cash)
            pago_ap_cc = (
                bd.query(_PG2)
                .filter(
                    _PG2.instrumento_id == 21,
                    _PG2.referencia == "APERTURA-SALDOS-2026-12-01",
                    _PG2.anulado.is_(False),
                )
                .first()
            )
            if pago_ap_cc and pago_ap_cc.monto_moneda_origen == _D2("100.00"):
                pago_ap_cc.monto_moneda_origen = _D2("68.00")
                pago_ap_cc.usd_nominal = _D2("68.00")
                pago_ap_cc.usd_real = _D2("68.00")
                pago_ap_cc.nota = "Saldo inicial directo · Caja Chica USD Tekio Gran Bazar (ajustado a $68 reales; +$32 ingresan por cambio Ref 941696)"
                acciones_ji.append(f"APERTURA_CC_GB:100->68(pago_id={pago_ap_cc.id})")

            pago_iader_out = (
                bd.query(_PG2)
                .filter(_PG2.referencia == "941696", _PG2.anulado.is_(False))
                .first()
            )
            if pago_iader_out and pago_iader_out.tipo_documento != _TDP2.CAMBIO_DIVISA.value:
                pago_iader_out.tipo_documento = _TDP2.CAMBIO_DIVISA.value
                pago_iader_out.nota = "Cambio USDT/Cash · Salen $32 Binance (Iader) -> Entran $32 Caja Chica Tekio Gran Bazar ($68 + $32 = $100)"
                acciones_ji.append(f"IADER_OUT_TO_CAMBIO:pago_id={pago_iader_out.id}")

            if not bd.query(_PG2).filter(_PG2.referencia == "941696-IN", _PG2.anulado.is_(False)).first():
                bd.add(
                    _PG2(
                        venta_id=None,
                        instrumento_id=21,
                        fecha=_d2(2026, 12, 4),
                        tipo_movimiento=_TMP2.INGRESO.value,
                        tipo_documento=_TDP2.CAMBIO_DIVISA.value,
                        monto_moneda_origen=_D2("32.00"),
                        moneda="USD",
                        tasa_bcv_dia=_D2("0"),
                        tasa_usdt_dia=_D2("0"),
                        usd_nominal=_D2("32.00"),
                        usd_real=_D2("32.00"),
                        cubre_promo_usd=_D2("0.00"),
                        referencia="941696-IN",
                        estado_verificacion=_EVP2.CONFIRMADO.value,
                        nota="Cambio USDT/Cash · Ingresan $32 efectivo a Caja Chica Tekio Gran Bazar (completando $100 · Ref salida Binance 941696)",
                    )
                )
                acciones_ji.append("IADER_IN_CC_GB:32")

            print(f"[SYNC-JOEL-IADER] OK acciones={acciones_ji}", flush=True)
        except Exception as _exc_ji:
            print(f"[SYNC-JOEL-IADER] ERROR {_exc_ji}", flush=True)
            bd.rollback()

        # Carga idempotente: GAS-0011 Google Workspace ($14 USDT) y unificación de Efectivo divisas en 1 sola caja
        try:
            from datetime import date as _d3
            from decimal import Decimal as _D3
            from app.modelos import Usuario as _UAdm3
            from app.modelos_admin_finanzas import GastoOperativo as _GO3
            from app.modelos_finanzas import (
                EstadoVerificacionPago as _EVP3,
                InstrumentoFinanciero as _IF3,
                Pago as _PG3,
                TipoDocumentoPago as _TDP3,
                TipoMovimientoPago as _TMP3,
            )

            usu_dir3 = (
                bd.query(_UAdm3)
                .filter(_UAdm3.rol == "DIRECCION", _UAdm3.activo.is_(True))
                .order_by(_UAdm3.id.asc())
                .first()
            )
            uid_dir3 = usu_dir3.id if usu_dir3 else 1
            acciones_we: list[str] = []

            # 1) GAS-0011: Google Workspace Dic 2026 ($14 USDT Binance, Ref 903360, 02/12/2026)
            if not bd.query(_GO3).filter(_GO3.codigo == "GAS-0011").first():
                pago_ws = _PG3(
                    venta_id=None,
                    instrumento_id=2,
                    fecha=_d3(2026, 12, 2),
                    tipo_movimiento=_TMP3.EGRESO.value,
                    tipo_documento=_TDP3.GASTO_OPERATIVO.value,
                    monto_moneda_origen=_D3("14.00"),
                    moneda="USDT",
                    tasa_bcv_dia=_D3("932.09"),
                    tasa_usdt_dia=_D3("932.09"),
                    usd_nominal=_D3("14.00"),
                    usd_real=_D3("14.00"),
                    cubre_promo_usd=_D3("0.00"),
                    referencia="903360",
                    estado_verificacion=_EVP3.CONFIRMADO.value,
                    nota="GAS-0011 · SERVICIOS · Google Workspace Diciembre 2026",
                )
                bd.add(pago_ws)
                bd.flush()
                bd.add(
                    _GO3(
                        codigo="GAS-0011",
                        fecha=_d3(2026, 12, 2),
                        categoria="SERVICIOS",
                        sucursal_id=2,
                        proveedor="Google Workspace",
                        factura_comprobante="903360",
                        referencia_pago="903360",
                        descripcion="Google Workspace Diciembre 2026",
                        moneda="USDT",
                        monto_origen=_D3("14.00"),
                        tasa_bcv=_D3("932.09"),
                        monto_usd=_D3("14.00"),
                        instrumento_id=2,
                        pago_egreso_id=pago_ws.id,
                        usuario_id=uid_dir3,
                    )
                )
                acciones_we.append("GASTO:GAS-0011(14_USDT)")

            # 2) Unificar Efectivo divisas (Tekio Central / Gran Bazar / Administración) -> única caja "Efectivo divisas"
            caja_unica = (
                bd.query(_IF3)
                .filter(_IF3.nombre == "Efectivo divisas")
                .first()
            )
            if caja_unica:
                caja_unica.activo = True
                caja_unica.sucursal_id = None
                nombres_viejos = (
                    "Efectivo divisas Tekio Central",
                    "Efectivo divisas Tekio Gran Bazar",
                    "Efectivo divisas Administración",
                )
                viejas = (
                    bd.query(_IF3)
                    .filter(_IF3.nombre.in_(nombres_viejos), _IF3.id != caja_unica.id)
                    .all()
                )
                ids_viejos = [v.id for v in viejas]
                if ids_viejos:
                    n_pagos = (
                        bd.query(_PG3)
                        .filter(_PG3.instrumento_id.in_(ids_viejos))
                        .update({_PG3.instrumento_id: caja_unica.id}, synchronize_session=False)
                    )
                    n_gastos = (
                        bd.query(_GO3)
                        .filter(_GO3.instrumento_id.in_(ids_viejos))
                        .update({_GO3.instrumento_id: caja_unica.id}, synchronize_session=False)
                    )
                    for v in viejas:
                        if v.saldo_inicial and v.saldo_inicial != _D3("0.00"):
                            caja_unica.saldo_inicial = (caja_unica.saldo_inicial or _D3("0.00")) + v.saldo_inicial
                            v.saldo_inicial = _D3("0.00")
                        v.activo = False
                    if n_pagos or n_gastos:
                        acciones_we.append(f"UNIFICADO_EFECTIVO:pagos={n_pagos},gastos={n_gastos}->inst={caja_unica.id}")

                # 3) Cargar saldo inicial al 30/11/2026 ($3.727,00) en Efectivo divisas (idempotente)
                ya_ap_ef = (
                    bd.query(_PG3)
                    .filter(
                        _PG3.instrumento_id == caja_unica.id,
                        _PG3.referencia == "APERTURA-SALDOS-2026-12-01",
                        _PG3.anulado.is_(False),
                    )
                    .first()
                )
                if ya_ap_ef is None:
                    bd.add(
                        _PG3(
                            venta_id=None,
                            instrumento_id=caja_unica.id,
                            fecha=_d3(2026, 12, 1),
                            tipo_movimiento=_TMP3.INGRESO.value,
                            tipo_documento="APERTURA",
                            monto_moneda_origen=_D3("3727.00"),
                            moneda="USD",
                            tasa_bcv_dia=_D3("0"),
                            tasa_usdt_dia=_D3("0"),
                            usd_nominal=_D3("3727.00"),
                            usd_real=_D3("3727.00"),
                            cubre_promo_usd=_D3("0.00"),
                            referencia="APERTURA-SALDOS-2026-12-01",
                            estado_verificacion=_EVP3.CONFIRMADO.value,
                            nota="Saldo inicial directo · Efectivo divisas al 30/11/2026",
                        )
                    )
                    bd.flush()
                    acciones_we.append("APERTURA_EFECTIVO_DIVISAS:3727.00")

                # Calcular saldo actual de Efectivo divisas para log de verificación
                pagos_ef = (
                    bd.query(_PG3)
                    .filter(_PG3.instrumento_id == caja_unica.id, _PG3.anulado.is_(False))
                    .all()
                )
                saldo_ef = caja_unica.saldo_inicial or _D3("0.00")
                for pe in pagos_ef:
                    if pe.tipo_movimiento == _TMP3.INGRESO.value:
                        saldo_ef += pe.monto_moneda_origen
                    elif pe.tipo_movimiento == _TMP3.EGRESO.value:
                        saldo_ef -= pe.monto_moneda_origen
                print(
                    f"[SYNC-WORKSPACE-EFECTIVO] OK acciones={acciones_we} caja_unica_id={caja_unica.id} saldo_ini={caja_unica.saldo_inicial} movs={len(pagos_ef)} saldo_actual={saldo_ef}",
                    flush=True,
                )
        except Exception as _exc_we:
            print(f"[SYNC-WORKSPACE-EFECTIVO] ERROR {_exc_we}", flush=True)
            bd.rollback()

        # Carga idempotente y conciliación automática de extractos Mercantil (inst=9) y Banesco (inst=8) Dic 2026
        try:
            from datetime import date as _dc
            from decimal import Decimal as _DC
            from app.modelos_finanzas import (
                ExtractoBancario as _EXT,
                Pago as _PGC,
                TipoMovimientoPago as _TMPC,
            )

            # (inst_id, fecha, referencia, descripcion, monto_con_signo, repeticiones_esperadas)
            filas_extractos = [
                # --- MERCANTIL (inst=9, 35 movimientos del 01/12/2026 al 07/12/2026) ---
                (9, _dc(2026, 12, 1), "000084731654471", "PAGO MOVIL INTERBANCARIO", _DC("117000.00"), 1),
                (9, _dc(2026, 12, 1), "000082557854584", "PAGO MOVIL COMERCIAL INTERBANCARIO", _DC("-80249.98"), 1),
                (9, _dc(2026, 12, 1), "000084739140766", "PAGO MOVIL INTERBANCARIO", _DC("36270.00"), 1),
                (9, _dc(2026, 12, 1), "000084739649113", "PAGO MOVIL INTERBANCARIO", _DC("169260.00"), 1),
                (9, _dc(2026, 12, 1), "000084735784448", "PAGO MOVIL INTERBANCARIO", _DC("-104860.00"), 1),
                (9, _dc(2026, 12, 1), "000084435784448", "COMISION PAGO MOVIL INTERBANCARIO", _DC("-314.58"), 1),
                (9, _dc(2026, 12, 2), "000085906255506", "PAGO DE SERVICIOS VIA INTERNET", _DC("-44465.24"), 1),
                (9, _dc(2026, 12, 2), "000075000022213", "CONSUMO TARJETA DE DEBITO", _DC("-35600.53"), 1),
                (9, _dc(2026, 12, 2), "000075000022214", "CONSUMO TARJETA DE DEBITO", _DC("-32364.10"), 1),
                (9, _dc(2026, 12, 2), "000002777537701", "TRANSF.ENTRE CUENTAS MISMO TITULAR-EXENTO IT", _DC("-9320.90"), 1),
                (9, _dc(2026, 12, 2), "000010777537701", "COMISION POR TRANSFERENCIA DE FONDOS", _DC("-27.96"), 1),
                (9, _dc(2026, 12, 2), "000084735014815", "PAGO MOVIL INTERBANCARIO", _DC("72702.74"), 1),
                (9, _dc(2026, 12, 2), "000084736734480", "PAGO MOVIL INTERBANCARIO", _DC("230225.34"), 1),
                (9, _dc(2026, 12, 3), "688628000112026", "USO DE CANAL ELECTRONICO", _DC("-684.00"), 1),
                (9, _dc(2026, 12, 3), "000084732074810", "PAGO MOVIL INTERBANCARIO", _DC("-9455.00"), 1),
                (9, _dc(2026, 12, 3), "000084432074810", "COMISION PAGO MOVIL INTERBANCARIO", _DC("-28.36"), 1),
                (9, _dc(2026, 12, 3), "000084733277716", "PAGO MOVIL INTERBANCARIO", _DC("-6000.00"), 1),
                (9, _dc(2026, 12, 3), "000084433277716", "COMISION PAGO MOVIL INTERBANCARIO", _DC("-18.00"), 1),
                (9, _dc(2026, 12, 4), "000020478994360", "CREDITO INMEDIATO CAMARA DE COMPENSACION", _DC("-65230.80"), 1),
                (9, _dc(2026, 12, 4), "000010778994360", "COMISION POR TRANSFERENCIA DE FONDOS", _DC("-195.69"), 1),
                (9, _dc(2026, 12, 4), "000020479050575", "CREDITO INMEDIATO CAMARA DE COMPENSACION", _DC("-5631.60"), 1),
                (9, _dc(2026, 12, 4), "000010779050575", "COMISION POR TRANSFERENCIA DE FONDOS", _DC("-16.89"), 1),
                (9, _dc(2026, 12, 4), "000085948598478", "PAGO DE SERVICIOS VIA INTERNET", _DC("-14296.32"), 1),
                (9, _dc(2026, 12, 4), "000081268162075", "PAGOS A BANAVIH APORTES AHORRO HABITACIONAL", _DC("-14296.32"), 1),
                (9, _dc(2026, 12, 4), "000084735332580", "PAGO MOVIL INTERBANCARIO", _DC("128160.76"), 1),
                (9, _dc(2026, 12, 4), "000084739004109", "PAGO MOVIL INTERBANCARIO", _DC("14269.54"), 1),
                (9, _dc(2026, 12, 7), "000082550463077", "PAGO MOVIL COMERCIAL INTERBANCARIO", _DC("-17079.96"), 1),
                (9, _dc(2026, 12, 7), "000084734471632", "PAGO MOVIL INTERBANCARIO", _DC("73035.44"), 1),
                (9, _dc(2026, 12, 7), "000084730009393", "PAGO MOVIL INTERBANCARIO", _DC("-12859.97"), 1),
                (9, _dc(2026, 12, 7), "000084430009393", "COMISION PAGO MOVIL INTERBANCARIO", _DC("-38.57"), 1),
                (9, _dc(2026, 12, 7), "000084730016675", "PAGO MOVIL INTERBANCARIO", _DC("-109688.01"), 1),
                (9, _dc(2026, 12, 7), "000084430016675", "COMISION PAGO MOVIL INTERBANCARIO", _DC("-329.06"), 1),
                (9, _dc(2026, 12, 7), "000084730021678", "PAGO MOVIL INTERBANCARIO", _DC("-17993.16"), 1),
                (9, _dc(2026, 12, 7), "000084430021678", "COMISION PAGO MOVIL INTERBANCARIO", _DC("-53.97"), 1),
                # --- BANESCO (inst=8, 9 movimientos del 01/12/2026 al 04/12/2026) ---
                (8, _dc(2026, 12, 1), "00020261201", "SERV MTTO POSNATIVA", _DC("-798.31"), 2),
                (8, _dc(2026, 12, 1), "00020261130", "INTERESES", _DC("37.24"), 1),
                (8, _dc(2026, 12, 2), "00020261202", "SERV MTTO POSNATIVA", _DC("-800.11"), 2),
                (8, _dc(2026, 12, 2), "00030112026", "Comision Servicio SMS", _DC("-54.00"), 1),
                (8, _dc(2026, 12, 3), "00020261203", "SERV MTTO POSNATIVA", _DC("-802.00"), 2),
                (8, _dc(2026, 12, 4), "00901945382", "Uso de Canal Electronico", _DC("-684.00"), 1),
            ]

            insertados_ext = 0
            eliminados_dup = 0
            for inst_e, f_e, ref_e, desc_e, monto_e, reps in filas_extractos:
                filas_ex = (
                    bd.query(_EXT)
                    .filter(
                        _EXT.instrumento_id == inst_e,
                        _EXT.fecha == f_e,
                        _EXT.referencia == ref_e,
                        _EXT.monto_con_signo == monto_e,
                    )
                    .order_by(_EXT.conciliado.desc(), _EXT.id.asc())
                    .all()
                )
                if len(filas_ex) > reps:
                    for extra in filas_ex[reps:]:
                        if not extra.conciliado:
                            bd.delete(extra)
                            eliminados_dup += 1
                elif len(filas_ex) < reps:
                    for _ in range(reps - len(filas_ex)):
                        bd.add(
                            _EXT(
                                instrumento_id=inst_e,
                                fecha=f_e,
                                referencia=ref_e,
                                descripcion=desc_e,
                                monto_con_signo=monto_e,
                                conciliado=False,
                            )
                        )
                        insertados_ext += 1
            bd.flush()

            # Conciliación automática inteligente (por sufijo de referencia + monto, y luego monto exacto ±3 días)
            conciliados_nuevos = 0
            for inst_id_c in (9, 8):
                exts_pend = (
                    bd.query(_EXT)
                    .filter(_EXT.instrumento_id == inst_id_c, _EXT.conciliado.is_(False))
                    .order_by(_EXT.fecha.asc(), _EXT.id.asc())
                    .all()
                )
                pagos_pend = (
                    bd.query(_PGC)
                    .filter(
                        _PGC.instrumento_id == inst_id_c,
                        _PGC.anulado.is_(False),
                        _PGC.conciliado.is_(False),
                        _PGC.tipo_documento != "APERTURA",
                    )
                    .order_by(_PGC.fecha.asc(), _PGC.id.asc())
                    .all()
                )
                usados_p: set[int] = set()

                def _monto_firmado(pg: _PGC) -> _DC:
                    return pg.monto_moneda_origen if pg.tipo_movimiento == _TMPC.INGRESO.value else -pg.monto_moneda_origen

                # Pasada 1: sufijo de referencia (>=4 dígitos) + tolerancia monto <= 1.00 Bs
                for ex in exts_pend:
                    if ex.conciliado:
                        continue
                    ref_ex = (ex.referencia or "").strip().lstrip("0")
                    for pg in pagos_pend:
                        if pg.id in usados_p:
                            continue
                        ref_pg = (pg.referencia or "").strip().lstrip("0")
                        if len(ref_pg) >= 4 and (ref_ex.endswith(ref_pg) or ref_pg.endswith(ref_ex)):
                            if abs(_monto_firmado(pg) - ex.monto_con_signo) <= _DC("1.00"):
                                ex.conciliado = True
                                pg.conciliado = True
                                pg.extracto_id = ex.id
                                usados_p.add(pg.id)
                                conciliados_nuevos += 1
                                break

                # Pasada 2: monto exacto (±0.60 Bs) y fecha dentro de ±3 días
                for ex in exts_pend:
                    if ex.conciliado:
                        continue
                    for pg in pagos_pend:
                        if pg.id in usados_p:
                            continue
                        if abs(_monto_firmado(pg) - ex.monto_con_signo) <= _DC("0.60") and abs((ex.fecha - pg.fecha).days) <= 3:
                            ex.conciliado = True
                            pg.conciliado = True
                            pg.extracto_id = ex.id
                            usados_p.add(pg.id)
                            conciliados_nuevos += 1
                            break

            # Reporte de diagnóstico conciso por banco
            for inst_id_c, nom_b in ((9, "MERCANTIL"), (8, "BANESCO")):
                tot_ext = bd.query(_EXT).filter(_EXT.instrumento_id == inst_id_c).all()
                ok_ext = [e for e in tot_ext if e.conciliado]
                pend_ext = [e for e in tot_ext if not e.conciliado]
                pagos_sin_conc = (
                    bd.query(_PGC)
                    .filter(
                        _PGC.instrumento_id == inst_id_c,
                        _PGC.anulado.is_(False),
                        _PGC.conciliado.is_(False),
                        _PGC.tipo_documento != "APERTURA",
                    )
                    .all()
                )
                print(
                    f"[CONC-BM] {nom_b}: insertados={insertados_ext} conc_nuevos={conciliados_nuevos} total_ext={len(tot_ext)} conciliados={len(ok_ext)} sin_conc_banco={len(pend_ext)} sin_conc_sistema={len(pagos_sin_conc)}",
                    flush=True,
                )
                for pe in pend_ext:
                    print(
                        f"[CONC-BM] {nom_b}_PEND_BANCO: {pe.fecha} | ref={pe.referencia} | {pe.monto_con_signo} | {pe.descripcion}",
                        flush=True,
                    )
                for ps in pagos_sin_conc:
                    print(
                        f"[CONC-BM] {nom_b}_PEND_SISTEMA: id={ps.id} | {ps.fecha} | {ps.tipo_documento} | ref={ps.referencia} | {ps.monto_moneda_origen} | {(ps.nota or '')[:45]}",
                        flush=True,
                    )
        except Exception as _exc_cbm:
            print(f"[CONC-BM] ERROR {_exc_cbm}", flush=True)
            bd.rollback()

        # Registro idempotente y conciliación 1:1 de comisiones bancarias, mantenimiento POS e intereses (Mercantil y Banesco)
        try:
            from decimal import Decimal as _DB, ROUND_HALF_UP as _RHU
            from app.modelos import Usuario as _UB
            from app.modelos_admin_finanzas import GastoOperativo as _GOB
            from app.modelos_finanzas import (
                EstadoVerificacionPago as _EVPB,
                ExtractoBancario as _EXTB,
                Pago as _PGB,
                TipoDocumentoPago as _TDPB,
                TipoMovimientoPago as _TMPB,
            )

            usu_dir_b = (
                bd.query(_UB)
                .filter(_UB.rol == "DIRECCION", _UB.activo.is_(True))
                .order_by(_UB.id.asc())
                .first()
            )
            uid_b = usu_dir_b.id if usu_dir_b else 1
            tasa_ref_b = _DB("935.48")
            com_reg = 0

            exts_bco = (
                bd.query(_EXTB)
                .filter(_EXTB.instrumento_id.in_((8, 9)), _EXTB.conciliado.is_(False))
                .order_by(_EXTB.instrumento_id.asc(), _EXTB.fecha.asc(), _EXTB.id.asc())
                .all()
            )
            for ex in exts_bco:
                desc_u = (ex.descripcion or "").upper()
                es_comision = any(
                    k in desc_u
                    for k in ("COMISION", "USO DE CANAL", "SERV MTTO POSNATIVA")
                )
                es_interes = "INTERESES" in desc_u and ex.monto_con_signo > 0
                if not (es_comision or es_interes):
                    continue
                if bd.query(_PGB).filter(_PGB.extracto_id == ex.id, _PGB.anulado.is_(False)).first():
                    ex.conciliado = True
                    continue

                banco_nom = "Banco Mercantil" if ex.instrumento_id == 9 else "Banco Banesco"
                monto_abs = abs(ex.monto_con_signo)
                monto_usd = (monto_abs / tasa_ref_b).quantize(_DB("0.01"), rounding=_RHU)

                if es_comision and ex.monto_con_signo < 0:
                    cod_g = f"COM-BCO-{ex.id}"
                    pago_c = _PGB(
                        venta_id=None,
                        instrumento_id=ex.instrumento_id,
                        fecha=ex.fecha,
                        tipo_movimiento=_TMPB.EGRESO.value,
                        tipo_documento=_TDPB.GASTO_OPERATIVO.value,
                        monto_moneda_origen=monto_abs,
                        moneda="BS",
                        tasa_bcv_dia=tasa_ref_b,
                        tasa_usdt_dia=tasa_ref_b,
                        usd_nominal=monto_usd,
                        usd_real=monto_usd,
                        cubre_promo_usd=_DB("0.00"),
                        referencia=ex.referencia,
                        estado_verificacion=_EVPB.CONFIRMADO.value,
                        conciliado=True,
                        extracto_id=ex.id,
                        nota=f"{cod_g} · COMISIONES_BANCARIAS · {banco_nom} · {ex.descripcion}",
                    )
                    bd.add(pago_c)
                    bd.flush()
                    if not bd.query(_GOB).filter(_GOB.codigo == cod_g).first():
                        bd.add(
                            _GOB(
                                codigo=cod_g,
                                fecha=ex.fecha,
                                categoria="COMISIONES_BANCARIAS",
                                sucursal_id=2,
                                proveedor=banco_nom,
                                factura_comprobante=ex.referencia,
                                referencia_pago=ex.referencia,
                                descripcion=f"{banco_nom} · {ex.descripcion}",
                                moneda="BS",
                                monto_origen=monto_abs,
                                tasa_bcv=tasa_ref_b,
                                monto_usd=monto_usd,
                                instrumento_id=ex.instrumento_id,
                                pago_egreso_id=pago_c.id,
                                usuario_id=uid_b,
                            )
                        )
                    ex.conciliado = True
                    com_reg += 1
                elif es_interes:
                    pago_i = _PGB(
                        venta_id=None,
                        instrumento_id=ex.instrumento_id,
                        fecha=ex.fecha,
                        tipo_movimiento=_TMPB.INGRESO.value,
                        tipo_documento=_TDPB.TESORERIA.value,
                        monto_moneda_origen=monto_abs,
                        moneda="BS",
                        tasa_bcv_dia=tasa_ref_b,
                        tasa_usdt_dia=tasa_ref_b,
                        usd_nominal=monto_usd,
                        usd_real=monto_usd,
                        cubre_promo_usd=_DB("0.00"),
                        referencia=ex.referencia,
                        estado_verificacion=_EVPB.CONFIRMADO.value,
                        conciliado=True,
                        extracto_id=ex.id,
                        nota=f"Intereses bancarios abonados · {banco_nom}",
                    )
                    bd.add(pago_i)
                    ex.conciliado = True
                    com_reg += 1

            bd.flush()
            m_ok = bd.query(_EXTB).filter(_EXTB.instrumento_id == 9, _EXTB.conciliado.is_(True)).count()
            m_pend = bd.query(_EXTB).filter(_EXTB.instrumento_id == 9, _EXTB.conciliado.is_(False)).count()
            b_ok = bd.query(_EXTB).filter(_EXTB.instrumento_id == 8, _EXTB.conciliado.is_(True)).count()
            b_pend = bd.query(_EXTB).filter(_EXTB.instrumento_id == 8, _EXTB.conciliado.is_(False)).count()
            print(
                f"[SYNC-COMISIONES-BANCARIAS] OK reg={com_reg} MERCANTIL(ok={m_ok},pend={m_pend}) BANESCO(ok={b_ok},pend={b_pend})",
                flush=True,
            )
        except Exception as _exc_cb:
            print(f"[SYNC-COMISIONES-BANCARIAS] ERROR {_exc_cb}", flush=True)
            bd.rollback()

        # Registro idempotente y conciliación 1:1 de BANAVIH, IVSS y Reintegro IVSS (04/12/2026 · chat Contabilidad)
        try:
            from datetime import date as _d4
            from decimal import Decimal as _D4
            from app.modelos import Usuario as _U4
            from app.modelos_admin_finanzas import GastoOperativo as _GO4
            from app.modelos_finanzas import (
                EstadoVerificacionPago as _EVP4,
                ExtractoBancario as _EXT4,
                Pago as _PG4,
                TipoDocumentoPago as _TDP4,
                TipoMovimientoPago as _TMP4,
            )

            usu_dir4 = (
                bd.query(_U4)
                .filter(_U4.rol == "DIRECCION", _U4.activo.is_(True))
                .order_by(_U4.id.asc())
                .first()
            )
            uid4 = usu_dir4.id if usu_dir4 else 1
            tasa4 = _D4("935.48")
            creados_c04: list[str] = []

            # 1) GAS-0012: BANAVIH / FAOV Nov 2026 (-14.296,32 Bs · Ref 000081268162075)
            ext_banavih = (
                bd.query(_EXT4)
                .filter(_EXT4.instrumento_id == 9, _EXT4.referencia == "000081268162075")
                .first()
            )
            if not bd.query(_GO4).filter(_GO4.codigo == "GAS-0012").first():
                pg_b = _PG4(
                    venta_id=None,
                    instrumento_id=9,
                    fecha=_d4(2026, 12, 4),
                    tipo_movimiento=_TMP4.EGRESO.value,
                    tipo_documento=_TDP4.GASTO_OPERATIVO.value,
                    monto_moneda_origen=_D4("14296.32"),
                    moneda="BS",
                    tasa_bcv_dia=tasa4,
                    tasa_usdt_dia=tasa4,
                    usd_nominal=_D4("15.28"),
                    usd_real=_D4("15.28"),
                    cubre_promo_usd=_D4("0.00"),
                    referencia="000081268162075",
                    estado_verificacion=_EVP4.CONFIRMADO.value,
                    conciliado=bool(ext_banavih),
                    extracto_id=ext_banavih.id if ext_banavih else None,
                    nota="GAS-0012 · IMPUESTOS · BANAVIH / FAOV Noviembre 2026 (Ref chat 528348)",
                )
                bd.add(pg_b)
                bd.flush()
                bd.add(
                    _GO4(
                        codigo="GAS-0012",
                        fecha=_d4(2026, 12, 4),
                        categoria="IMPUESTOS",
                        sucursal_id=2,
                        proveedor="BANAVIH / FAOV",
                        factura_comprobante="528348",
                        referencia_pago="000081268162075",
                        descripcion="Aporte FAOV / BANAVIH Noviembre 2026",
                        moneda="BS",
                        monto_origen=_D4("14296.32"),
                        tasa_bcv=tasa4,
                        monto_usd=_D4("15.28"),
                        instrumento_id=9,
                        pago_egreso_id=pg_b.id,
                        usuario_id=uid4,
                    )
                )
                if ext_banavih:
                    ext_banavih.conciliado = True
                creados_c04.append("GAS-0012:BANAVIH")

            # 2) GAS-0013: IVSS Nov 2026 (-14.296,32 Bs · Ref 000085948598478)
            ext_ivss = (
                bd.query(_EXT4)
                .filter(_EXT4.instrumento_id == 9, _EXT4.referencia == "000085948598478")
                .first()
            )
            if not bd.query(_GO4).filter(_GO4.codigo == "GAS-0013").first():
                pg_i = _PG4(
                    venta_id=None,
                    instrumento_id=9,
                    fecha=_d4(2026, 12, 4),
                    tipo_movimiento=_TMP4.EGRESO.value,
                    tipo_documento=_TDP4.GASTO_OPERATIVO.value,
                    monto_moneda_origen=_D4("14296.32"),
                    moneda="BS",
                    tasa_bcv_dia=tasa4,
                    tasa_usdt_dia=tasa4,
                    usd_nominal=_D4("15.28"),
                    usd_real=_D4("15.28"),
                    cubre_promo_usd=_D4("0.00"),
                    referencia="000085948598478",
                    estado_verificacion=_EVP4.CONFIRMADO.value,
                    conciliado=bool(ext_ivss),
                    extracto_id=ext_ivss.id if ext_ivss else None,
                    nota="GAS-0013 · IMPUESTOS · IVSS Noviembre 2026 (diferencia Bs 14.269,54 reintegrada Ref 4109)",
                )
                bd.add(pg_i)
                bd.flush()
                bd.add(
                    _GO4(
                        codigo="GAS-0013",
                        fecha=_d4(2026, 12, 4),
                        categoria="IMPUESTOS",
                        sucursal_id=2,
                        proveedor="IVSS",
                        factura_comprobante="598478",
                        referencia_pago="000085948598478",
                        descripcion="Pago IVSS Noviembre 2026 (neto Bs 26,78 tras reintegro Ref 4109)",
                        moneda="BS",
                        monto_origen=_D4("14296.32"),
                        tasa_bcv=tasa4,
                        monto_usd=_D4("15.28"),
                        instrumento_id=9,
                        pago_egreso_id=pg_i.id,
                        usuario_id=uid4,
                    )
                )
                if ext_ivss:
                    ext_ivss.conciliado = True
                creados_c04.append("GAS-0013:IVSS")

            # 3) Ingreso Reintegro IVSS por Maye Anaya (+14.269,54 Bs · Ref 000084739004109)
            ext_reint = (
                bd.query(_EXT4)
                .filter(_EXT4.instrumento_id == 9, _EXT4.referencia == "000084739004109")
                .first()
            )
            if not bd.query(_PG4).filter(_PG4.referencia == "000084739004109", _PG4.anulado.is_(False)).first():
                pg_r = _PG4(
                    venta_id=None,
                    instrumento_id=9,
                    fecha=_d4(2026, 12, 4),
                    tipo_movimiento=_TMP4.INGRESO.value,
                    tipo_documento=_TDP4.TESORERIA.value,
                    monto_moneda_origen=_D4("14269.54"),
                    moneda="BS",
                    tasa_bcv_dia=tasa4,
                    tasa_usdt_dia=tasa4,
                    usd_nominal=_D4("15.25"),
                    usd_real=_D4("15.25"),
                    cubre_promo_usd=_D4("0.00"),
                    referencia="000084739004109",
                    estado_verificacion=_EVP4.CONFIRMADO.value,
                    conciliado=bool(ext_reint),
                    extracto_id=ext_reint.id if ext_reint else None,
                    nota="Reintegro Maye Anaya por diferencia pagada de más en IVSS Noviembre 2026 (Ref 4109)",
                )
                bd.add(pg_r)
                if ext_reint:
                    ext_reint.conciliado = True
                creados_c04.append("REINTEGRO:IVSS_4109")

            bd.flush()
            m_ok4 = bd.query(_EXT4).filter(_EXT4.instrumento_id == 9, _EXT4.conciliado.is_(True)).count()
            m_pend4 = bd.query(_EXT4).filter(_EXT4.instrumento_id == 9, _EXT4.conciliado.is_(False)).count()
            print(
                f"[SYNC-CONTABILIDAD-0412] OK creados={creados_c04} MERCANTIL(ok={m_ok4},pend={m_pend4})",
                flush=True,
            )
        except Exception as _exc_c04:
            print(f"[SYNC-CONTABILIDAD-0412] ERROR {_exc_c04}", flush=True)
            bd.rollback()

        # Registro idempotente y conciliación 1:1 de Comisiones 2da Qna Nov (05/12) + Abonos CxC + GAS-0014 Delivery (06/12)
        try:
            from datetime import date as _d5
            from decimal import Decimal as _D5
            from app.modelos import Usuario as _U5
            from app.modelos_admin_finanzas import GastoOperativo as _GO5
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CXC5,
                EstadoCuentaPorCobrar as _ECXC5,
                EstadoVerificacionPago as _EVP5,
                ExtractoBancario as _EXT5,
                Pago as _PG5,
                TipoDocumentoPago as _TDP5,
                TipoMovimientoPago as _TMP5,
            )

            usu_dir5 = (
                bd.query(_U5)
                .filter(_U5.rol == "DIRECCION", _U5.activo.is_(True))
                .order_by(_U5.id.asc())
                .first()
            )
            uid5 = usu_dir5.id if usu_dir5 else 1
            creados_0512: list[str] = []

            # 1) 3 Pagos de Comisiones 2da Quincena Nov 2026 (05/12/2026 · Mercantil inst=9 -> conciliados con 07/12 banco)
            comisiones_05 = [
                ("000084730009393", _D5("12859.97"), _D5("11.90"), _D5("1080.67"), "Comisiones 2da Qna Nov 2026 · Caira Romero (Ref 009393)"),
                ("000084730016675", _D5("109688.01"), _D5("101.50"), _D5("1080.67"), "Comisiones 2da Qna Nov 2026 · Cristhian Soto ($141,50 - $40 Abono CxC = $101,50 · Ref 016675)"),
                ("000084730021678", _D5("17993.16"), _D5("16.65"), _D5("1080.67"), "Comisiones 2da Qna Nov 2026 · Alejandra Pineda ($22,65 - $6 Abono CxC = $16,65 · Ref 021678)"),
            ]
            for ref_c, m_bs_c, m_usd_c, tasa_c, nota_c in comisiones_05:
                ext_c = (
                    bd.query(_EXT5)
                    .filter(_EXT5.instrumento_id == 9, _EXT5.referencia == ref_c)
                    .first()
                )
                if not bd.query(_PG5).filter(_PG5.referencia == ref_c, _PG5.anulado.is_(False)).first():
                    bd.add(
                        _PG5(
                            venta_id=None,
                            instrumento_id=9,
                            fecha=_d5(2026, 12, 5),
                            tipo_movimiento=_TMP5.EGRESO.value,
                            tipo_documento=_TDP5.LIQUIDACION_COMISION.value,
                            monto_moneda_origen=m_bs_c,
                            moneda="BS",
                            tasa_bcv_dia=_D5("935.48"),
                            tasa_usdt_dia=tasa_c,
                            usd_nominal=m_usd_c,
                            usd_real=m_usd_c,
                            cubre_promo_usd=_D5("0.00"),
                            referencia=ref_c,
                            estado_verificacion=_EVP5.CONFIRMADO.value,
                            conciliado=bool(ext_c),
                            extracto_id=ext_c.id if ext_c else None,
                            nota=nota_c,
                        )
                    )
                    if ext_c:
                        ext_c.conciliado = True
                    creados_0512.append(f"COMISION:{ref_c[-6:]}")

            # 2) Corregir CxC #4 Cristihan Soto (préstamo inicial Nov $115,00 - abono $40,00 de comisiones $141,50 Ref 016675 = saldo $75,00)
            #    y saldar $6 en CxC #6 Alejandra Pineda (6 -> 0 PAGADA)
            from app.modelos_logistica import Tercero as _TER5

            cxc_cris = bd.query(_CXC5).filter(_CXC5.id == 4).first()
            if cxc_cris is None:
                cxc_cris = (
                    bd.query(_CXC5)
                    .join(_TER5, _TER5.id == _CXC5.cliente_id)
                    .filter(_TER5.nombre.ilike("%cris%soto%"))
                    .first()
                )
            obs_cris_obj = (
                "[PRÉSTAMO EMPLEADO] Préstamo inicial Nov corregido a $115,00 | Abono $40,00 descontado de comisiones "
                "2da Qna Nov ($141,50 - $40,00 = $101,50 Ref 016675 Banco Mercantil 05/12/26) | Saldo: $75,00"
            )
            if cxc_cris is not None:
                if (
                    cxc_cris.monto_original_usd != _D5("115.00")
                    or cxc_cris.saldo_pendiente_usd in (_D5("130.00"), _D5("90.00"))
                    or "[PRÉSTAMO EMPLEADO]" not in (cxc_cris.observaciones or "").upper()
                ):
                    cxc_cris.monto_original_usd = _D5("115.00")
                    cxc_cris.neto_esperado_usd = _D5("115.00")
                    if cxc_cris.saldo_pendiente_usd in (_D5("130.00"), _D5("90.00"), _D5("115.00")):
                        cxc_cris.saldo_pendiente_usd = _D5("75.00")
                    cxc_cris.estado = _ECXC5.PENDIENTE.value
                    cxc_cris.observaciones = obs_cris_obj
                    creados_0512.append("CXC_CRISTIHAN:115->75_TAG")

            cxc_ale = bd.query(_CXC5).filter(_CXC5.id == 6).first()
            if cxc_ale and cxc_ale.saldo_pendiente_usd == _D5("6.00"):
                cxc_ale.saldo_pendiente_usd = _D5("0.00")
                cxc_ale.estado = _ECXC5.PAGADA.value
                cxc_ale.observaciones = (cxc_ale.observaciones + " | Cancelada ($6) por descuento en comisiones 2da Qna Nov (05/12/26)").strip(" |")
                creados_0512.append("CXC_ALEJANDRA:6->0_PAGADA")

            # 2b) Corregir cliente de Nota N-0018 -> ALFA IMPORTACIONES C.A. (idempotente)
            from app.modelos_finanzas import Venta as _VTA5
            from app.modelos_logistica import TipoPersona as _TP5, TipoTercero as _TT5

            vta_18 = (
                bd.query(_VTA5)
                .filter(_VTA5.numero_venta.ilike("N-0018"))
                .order_by(_VTA5.id.desc())
                .first()
            )
            if vta_18 is None:
                vta_18 = (
                    bd.query(_VTA5)
                    .filter(_VTA5.numero_venta.ilike("%0018"))
                    .order_by(_VTA5.id.desc())
                    .first()
                )
            if vta_18 is not None:
                alfa_ter = (
                    bd.query(_TER5)
                    .filter(_TER5.nombre.ilike("ALFA IMPORTACIONES C.A.%"))
                    .first()
                )
                if alfa_ter is None:
                    alfa_ter = (
                        bd.query(_TER5)
                        .filter(_TER5.nombre.ilike("%alfa importaciones%"))
                        .first()
                    )
                if alfa_ter is None:
                    alfa_ter = _TER5(
                        nombre="ALFA IMPORTACIONES C.A.",
                        tipo=_TT5.CLIENTE.value,
                        tipo_persona=_TP5.JURIDICO.value,
                        activo=True,
                    )
                    bd.add(alfa_ter)
                    bd.flush()
                elif alfa_ter.nombre != "ALFA IMPORTACIONES C.A.":
                    alfa_ter.nombre = "ALFA IMPORTACIONES C.A."

                if vta_18.cliente_id != alfa_ter.id:
                    vta_18.cliente_id = alfa_ter.id
                    for cxc_18 in bd.query(_CXC5).filter(_CXC5.venta_id == vta_18.id).all():
                        cxc_18.cliente_id = alfa_ter.id
                    creados_0512.append("N-0018:ALFA_IMPORTACIONES")

            # 3) GAS-0014: Pago a Kleiber Delivery (06/12/2026 · Mercantil Bs 7.084,49 / $7 · Ref 118166)
            if not bd.query(_GO5).filter(_GO5.codigo == "GAS-0014").first():
                pg_del = _PG5(
                    venta_id=None,
                    instrumento_id=9,
                    fecha=_d5(2026, 12, 6),
                    tipo_movimiento=_TMP5.EGRESO.value,
                    tipo_documento=_TDP5.GASTO_OPERATIVO.value,
                    monto_moneda_origen=_D5("7084.49"),
                    moneda="BS",
                    tasa_bcv_dia=_D5("1012.07"),
                    tasa_usdt_dia=_D5("1012.07"),
                    usd_nominal=_D5("7.00"),
                    usd_real=_D5("7.00"),
                    cubre_promo_usd=_D5("0.00"),
                    referencia="118166",
                    estado_verificacion=_EVP5.CONFIRMADO.value,
                    nota="GAS-0014 · TRANSPORTE · Pago a Kleiber Delivery ($3 cajas FM->Centro, $1 MRW, $3 adornos/laptop/efectivo 03/12)",
                )
                bd.add(pg_del)
                bd.flush()
                bd.add(
                    _GO5(
                        codigo="GAS-0014",
                        fecha=_d5(2026, 12, 6),
                        categoria="TRANSPORTE",
                        sucursal_id=2,
                        proveedor="Kleiber Delivery",
                        factura_comprobante="118166",
                        referencia_pago="118166",
                        descripcion="Pago a Kleiber Delivery ($3 cajas FM->Centro, $1 MRW, $3 adornos/laptop/efectivo cierre 03/12)",
                        moneda="BS",
                        monto_origen=_D5("7084.49"),
                        tasa_bcv=_D5("1012.07"),
                        monto_usd=_D5("7.00"),
                        instrumento_id=9,
                        pago_egreso_id=pg_del.id,
                        usuario_id=uid5,
                    )
                )
                creados_0512.append("GASTO:GAS-0014(DELIVERY)")

            bd.flush()
            bd.commit()
            m_ok5 = bd.query(_EXT5).filter(_EXT5.instrumento_id == 9, _EXT5.conciliado.is_(True)).count()
            m_pend5 = bd.query(_EXT5).filter(_EXT5.instrumento_id == 9, _EXT5.conciliado.is_(False)).count()
            print(
                f"[SYNC-COMISIONES-0512-DELIVERY] OK creados={creados_0512} MERCANTIL(ok={m_ok5},pend={m_pend5})",
                flush=True,
            )
        except Exception as _exc_0512:
            print(f"[SYNC-COMISIONES-0512-DELIVERY] ERROR {_exc_0512}", flush=True)
            bd.rollback()

        # Nivelación idempotente de porcentaje de comisiones comerciales de 1% -> 2%
        try:
            from decimal import Decimal as _D2pct
            from app.modelos import Usuario as _U2pct
            from app.modelos_admin_finanzas import NominaEmpleado as _NE2pct

            _roles_com = {"ASESORA", "LIDER", "LIDER_VENTAS", "ENCARGADO"}
            _u_roles = {u.id: (u.rol or "").upper() for u in bd.query(_U2pct).all()}
            _actualizados_2pct = 0
            for _emp in bd.query(_NE2pct).all():
                if _u_roles.get(_emp.usuario_id) not in _roles_com:
                    continue
                _cambio = False
                if _emp.porcentaje_comision is not None and _D2pct(str(_emp.porcentaje_comision)) == _D2pct("1"):
                    _emp.porcentaje_comision = _D2pct("2.00")
                    _cambio = True
                if _emp.comision_pasillo_pct is not None and _D2pct(str(_emp.comision_pasillo_pct)) == _D2pct("1"):
                    _emp.comision_pasillo_pct = _D2pct("2.00")
                    _cambio = True
                if _emp.comision_leads_pct is not None and _D2pct(str(_emp.comision_leads_pct)) == _D2pct("1"):
                    _emp.comision_leads_pct = _D2pct("2.00")
                    _cambio = True
                if _emp.esquema_comision and "1%" in _emp.esquema_comision:
                    _emp.esquema_comision = _emp.esquema_comision.replace("1%", "2%")
                    _cambio = True
                if _cambio:
                    _actualizados_2pct += 1
            if _actualizados_2pct:
                bd.flush()
                print(f"[SYNC-COMISIONES-2PCT] Actualizados {_actualizados_2pct} colaboradores de 1% a 2%", flush=True)
        except Exception as _exc_2pct:
            print(f"[SYNC-COMISIONES-2PCT] ERROR {_exc_2pct}", flush=True)
            bd.rollback()

        # Saneamiento idempotente: corregir saldo negativo en "Efectivo Tienda (Por Entregar a Admin)"
        # causado por confirmar cierres históricos cuyo efectivo ya había entrado directo a Efectivo divisas.
        try:
            from decimal import Decimal as _DEf
            from app.modelos_finanzas import (
                InstrumentoFinanciero as _InstEf,
                Pago as _PagoEf,
                TipoMovimientoPago as _TmpEf,
            )

            _inst_tienda = (
                bd.query(_InstEf)
                .filter(_InstEf.nombre.ilike("%efectivo tienda%"))
                .first()
            )
            if _inst_tienda is not None:
                _pagos_t = (
                    bd.query(_PagoEf)
                    .filter(
                        _PagoEf.instrumento_id == _inst_tienda.id,
                        _PagoEf.estado_verificacion != "ANULADO",
                    )
                    .order_by(_PagoEf.id.desc())
                    .all()
                )
                _saldo_t = _DEf(str(_inst_tienda.saldo_inicial or 0))
                for _pt in _pagos_t:
                    _v = _DEf(str(_pt.monto_moneda_origen or 0))
                    _saldo_t = (_saldo_t - _v) if _pt.tipo_movimiento == _TmpEf.EGRESO.value else (_saldo_t + _v)

                _refs_borradas: list[str] = []
                if _saldo_t < _DEf("0.00"):
                    _egresos_trasl = [
                        _p
                        for _p in _pagos_t
                        if _p.tipo_movimiento == _TmpEf.EGRESO.value
                        and _p.tipo_documento == "TRASLADO_CAJA_ADMIN"
                        and (_p.referencia or "").startswith("REC-CIERRE-")
                    ]
                    for _eg in _egresos_trasl:
                        if _saldo_t >= _DEf("0.00"):
                            break
                        _ref_eg = _eg.referencia
                        _monto_eg = _DEf(str(_eg.monto_moneda_origen or 0))
                        # Borrar el par completo (EGRESO en Efectivo Tienda + INGRESO en Efectivo divisas)
                        _pares = (
                            bd.query(_PagoEf)
                            .filter(
                                _PagoEf.tipo_documento == "TRASLADO_CAJA_ADMIN",
                                _PagoEf.referencia == _ref_eg,
                            )
                            .all()
                        )
                        for _pr in _pares:
                            bd.delete(_pr)
                        _saldo_t += _monto_eg
                        _refs_borradas.append(_ref_eg)
                    if _refs_borradas:
                        bd.flush()
                        print(
                            f"[SYNC-FIX-EFECTIVO-TIENDA-NEG] Revertidos traslados duplicados={_refs_borradas} nuevo_saldo={_saldo_t}",
                            flush=True,
                        )
        except Exception as _exc_ef:
            print(f"[SYNC-FIX-EFECTIVO-TIENDA-NEG] ERROR {_exc_ef}", flush=True)
            bd.rollback()

        # Alta idempotente solicitada por Dirección (07/12/2026):
        # 1x Cargador HP Punta Azul 230W (costo $25, venta $90) y 1x Cargador Lenovo Punta Cuadrada 135W (costo $65, venta $90) en Tekio Central
        try:
            from datetime import date as _d_carg
            from decimal import Decimal as _D_carg
            from app.modelos import (
                CatalogoArticulo as _ArtCarg,
                CatalogoPrecio as _PreCarg,
                Sucursal as _SucCarg,
                TipoArticulo as _TipoCarg,
                Usuario as _UsrCarg,
            )
            from app.modelos_logistica import (
                MovimientoInventario as _MovCarg,
                TipoMovimientoInventario as _TipMovCarg,
            )

            _suc_tc = bd.query(_SucCarg).filter(_SucCarg.nombre.ilike("%Tekio Central%")).first()
            _u_dir_c = bd.query(_UsrCarg).filter(_UsrCarg.rol == "DIRECCION").first()
            if _suc_tc is not None:
                _cargadores_alta = [
                    (
                        "CARG-HP-PA-230W",
                        "Cargador HP Punta Azul 230W",
                        _D_carg("25.00"),
                        _D_carg("90.00"),
                        "ALTA-CARG-HP230W-0712",
                    ),
                    (
                        "CARG-LEN-PC-135W",
                        "Cargador Lenovo Punta Cuadrada 135W",
                        _D_carg("65.00"),
                        _D_carg("90.00"),
                        "ALTA-CARG-LEN135W-0712",
                    ),
                ]
                _creados_carg: list[str] = []
                for _sku_c, _desc_c, _costo_c, _venta_c, _doc_c in _cargadores_alta:
                    _art_c = bd.query(_ArtCarg).filter(_ArtCarg.sku == _sku_c).first()
                    if _art_c is None:
                        _art_c = _ArtCarg(
                            sku=_sku_c,
                            descripcion=_desc_c,
                            tipo=_TipoCarg.ACCESORIO.value,
                            categoria="Cargadores",
                            activo=True,
                        )
                        bd.add(_art_c)
                        bd.flush()
                    _pre_ex = (
                        bd.query(_PreCarg)
                        .filter(
                            _PreCarg.articulo_id == _art_c.id,
                            _PreCarg.precio_promo_usd == _venta_c,
                            _PreCarg.costo_referencia_usd == _costo_c,
                        )
                        .first()
                    )
                    if _pre_ex is None:
                        bd.add(
                            _PreCarg(
                                articulo_id=_art_c.id,
                                precio_promo_usd=_venta_c,
                                costo_referencia_usd=_costo_c,
                                fecha_vigencia=_d_carg(2026, 12, 7),
                                creado_por_id=_u_dir_c.id if _u_dir_c else None,
                            )
                        )
                    _mov_ex = (
                        bd.query(_MovCarg)
                        .filter(_MovCarg.documento_ref == _doc_c)
                        .first()
                    )
                    if _mov_ex is None:
                        bd.add(
                            _MovCarg(
                                tipo=_TipMovCarg.AJUSTE_POSITIVO.value,
                                articulo_id=_art_c.id,
                                equipo_id=None,
                                sucursal_id=_suc_tc.id,
                                cantidad=1,
                                costo_unitario_usd=_costo_c,
                                documento_ref=_doc_c,
                                motivo=f"Ingreso inicial solicitado por Dirección · {_desc_c}",
                                usuario_id=_u_dir_c.id if _u_dir_c else None,
                            )
                        )
                        _creados_carg.append(_sku_c)
                if _creados_carg:
                    bd.flush()
                    print(f"[SYNC-CARGADORES-0712] Ingresados en Tekio Central: {_creados_carg}", flush=True)
        except Exception as _exc_carg:
            print(f"[SYNC-CARGADORES-0712] ERROR {_exc_carg}", flush=True)
            bd.rollback()

        # 10x Disco NVMe M.2 2280 256GB (costo $25 c/u) en Depósito (solicitado 10/12)
        try:
            from datetime import date as _d_nvme
            from decimal import Decimal as _D_nvme
            from sqlalchemy import or_ as _or_nvme
            from app.modelos import (
                CatalogoArticulo as _ArtNvme,
                CatalogoPrecio as _PreNvme,
                Sucursal as _SucNvme,
                TipoArticulo as _TipoNvme,
                Usuario as _UsrNvme,
            )
            from app.modelos_logistica import (
                MovimientoInventario as _MovNvme,
                TipoMovimientoInventario as _TipMovNvme,
            )

            _doc_nvme = "ALTA-NVME256-1012"
            if bd.query(_MovNvme).filter(_MovNvme.documento_ref == _doc_nvme).first() is None:
                _suc_dep = (
                    bd.query(_SucNvme)
                    .filter(
                        _or_nvme(
                            _SucNvme.nombre.ilike("%Depósito%"),
                            _SucNvme.nombre.ilike("%Deposito%"),
                            _SucNvme.nombre.ilike("%Bodega%"),
                            _SucNvme.tipo == "BODEGA",
                        )
                    )
                    .order_by(_SucNvme.id.asc())
                    .first()
                )
                _u_dir_n = bd.query(_UsrNvme).filter(_UsrNvme.rol == "DIRECCION").first()
                if _suc_dep is not None:
                    _sku_n = "SSD-NVME-2280-256"
                    _desc_n = "Disco NVMe M.2 2280 256GB"
                    _costo_n = _D_nvme("25.00")
                    _art_n = bd.query(_ArtNvme).filter(_ArtNvme.sku == _sku_n).first()
                    if _art_n is None:
                        _art_n = _ArtNvme(
                            sku=_sku_n,
                            descripcion=_desc_n,
                            tipo=_TipoNvme.COMPONENTE.value,
                            categoria="Almacenamiento",
                            activo=True,
                        )
                        bd.add(_art_n)
                        bd.flush()
                    if (
                        bd.query(_PreNvme)
                        .filter(
                            _PreNvme.articulo_id == _art_n.id,
                            _PreNvme.costo_referencia_usd == _costo_n,
                        )
                        .first()
                        is None
                    ):
                        bd.add(
                            _PreNvme(
                                articulo_id=_art_n.id,
                                precio_promo_usd=_D_nvme("0.00"),
                                costo_referencia_usd=_costo_n,
                                fecha_vigencia=_d_nvme(2026, 12, 10),
                                creado_por_id=_u_dir_n.id if _u_dir_n else None,
                            )
                        )
                    bd.add(
                        _MovNvme(
                            tipo=_TipMovNvme.AJUSTE_POSITIVO.value,
                            articulo_id=_art_n.id,
                            equipo_id=None,
                            sucursal_id=_suc_dep.id,
                            cantidad=10,
                            costo_unitario_usd=_costo_n,
                            documento_ref=_doc_nvme,
                            motivo=f"Ingreso solicitado por Dirección · 10x {_desc_n} ($25 c/u) en {_suc_dep.nombre}",
                            usuario_id=_u_dir_n.id if _u_dir_n else None,
                        )
                    )
                    bd.commit()
                    print(
                        f"[SYNC-NVME256-1012] Ingresadas 10 uds de {_sku_n} ($25 c/u) en {_suc_dep.nombre}",
                        flush=True,
                    )
        except Exception as _exc_nvme:
            print(f"[SYNC-NVME256-1012] ERROR {_exc_nvme}", flush=True)
            bd.rollback()

        # 100x Batería de BIOS (CMOS) (costo $1.50 c/u) como componente en Depósito (solicitado 12/12)
        try:
            from datetime import date as _d_bios
            from decimal import Decimal as _D_bios
            from sqlalchemy import or_ as _or_bios
            from app.modelos import (
                CatalogoArticulo as _ArtBios,
                CatalogoPrecio as _PreBios,
                Sucursal as _SucBios,
                TipoArticulo as _TipoBios,
                Usuario as _UsrBios,
            )
            from app.modelos_logistica import (
                MovimientoInventario as _MovBios,
                TipoMovimientoInventario as _TipMovBios,
            )

            _doc_bios = "ALTA-BATBIOS-1212"
            if bd.query(_MovBios).filter(_MovBios.documento_ref == _doc_bios).first() is None:
                _suc_dep_b = (
                    bd.query(_SucBios)
                    .filter(
                        _or_bios(
                            _SucBios.nombre.ilike("%Depósito%"),
                            _SucBios.nombre.ilike("%Deposito%"),
                            _SucBios.nombre.ilike("%Bodega%"),
                            _SucBios.tipo == "BODEGA",
                        )
                    )
                    .order_by(_SucBios.id.asc())
                    .first()
                )
                _u_dir_b = bd.query(_UsrBios).filter(_UsrBios.rol == "DIRECCION").first()
                if _suc_dep_b is not None:
                    _sku_b = "BAT-BIOS"
                    _desc_b = "Batería de BIOS (CMOS)"
                    _costo_b = _D_bios("1.50")
                    _art_b = (
                        bd.query(_ArtBios)
                        .filter(
                            _or_bios(
                                _ArtBios.sku == _sku_b,
                                _ArtBios.descripcion.ilike("%bater%bios%"),
                            )
                        )
                        .first()
                    )
                    if _art_b is None:
                        _art_b = _ArtBios(
                            sku=_sku_b,
                            descripcion=_desc_b,
                            tipo=_TipoBios.COMPONENTE.value,
                            categoria="Baterías",
                            activo=True,
                        )
                        bd.add(_art_b)
                        bd.flush()
                    else:
                        if _art_b.tipo != _TipoBios.COMPONENTE.value:
                            _art_b.tipo = _TipoBios.COMPONENTE.value
                        _art_b.activo = True
                    if (
                        bd.query(_PreBios)
                        .filter(
                            _PreBios.articulo_id == _art_b.id,
                            _PreBios.costo_referencia_usd == _costo_b,
                        )
                        .first()
                        is None
                    ):
                        bd.add(
                            _PreBios(
                                articulo_id=_art_b.id,
                                precio_promo_usd=_D_bios("0.00"),
                                costo_referencia_usd=_costo_b,
                                fecha_vigencia=_d_bios(2026, 12, 12),
                                creado_por_id=_u_dir_b.id if _u_dir_b else None,
                            )
                        )
                    bd.add(
                        _MovBios(
                            tipo=_TipMovBios.AJUSTE_POSITIVO.value,
                            articulo_id=_art_b.id,
                            equipo_id=None,
                            sucursal_id=_suc_dep_b.id,
                            cantidad=100,
                            costo_unitario_usd=_costo_b,
                            documento_ref=_doc_bios,
                            motivo=f"Ingreso solicitado por Dirección · 100x {_desc_b} ($1.50 c/u) en {_suc_dep_b.nombre}",
                            usuario_id=_u_dir_b.id if _u_dir_b else None,
                        )
                    )
                    bd.commit()
                    _bump_version_sync("inventario")
                    print(
                        f"[SYNC-BATBIOS-1212] Ingresadas 100 uds de {_art_b.sku} ($1.50 c/u) en {_suc_dep_b.nombre}",
                        flush=True,
                    )
        except Exception as _exc_bios:
            print(f"[SYNC-BATBIOS-1212] ERROR {_exc_bios}", flush=True)
            bd.rollback()

        # Regularización automática idempotente: $1.00 comisión de preparación a equipos ya cargados por Carga Masiva (28 cols)
        try:
            from decimal import Decimal as _D_prep
            from sqlalchemy import or_ as _or_prep
            from app.modelos import Usuario as _UsrPrep
            from app.modelos_logistica import Equipo as _EqPrep, EstadoEquipo as _EstEqPrep
            from app.modelos_taller import (
                Preparacion as _PrepAuto,
                ResultadoPreparacion as _ResPrepAuto,
                TipoPreparacion as _TipPrepAuto,
            )

            _cands_prep = (
                bd.query(_EqPrep)
                .filter(
                    _or_prep(
                        _EqPrep.fecha_revision_tecnica.isnot(None),
                        (_EqPrep.tecnico_revision.isnot(None)) & (_EqPrep.tecnico_revision != ""),
                    ),
                    (_EqPrep.comision_preparacion_usd.is_(None))
                    | (_EqPrep.comision_preparacion_usd <= _D_prep("0.00")),
                )
                .all()
            )
            if _cands_prep:
                _usrs_p = bd.query(_UsrPrep).all()
                _u_def = next((u for u in _usrs_p if u.rol == "DIRECCION"), None) or _usrs_p[0]
                _n_reg = 0
                for _eqp in _cands_prep:
                    _com_p = _D_prep("1.00")
                    _eqp.comision_preparacion_usd = _com_p
                    _eqp.costo_taller_usd = (_eqp.costo_taller_usd or _D_prep("0.00")) + _com_p
                    _base_p = _eqp.primer_costo_usd or _D_prep("0.00")
                    if _base_p <= _D_prep("0.00"):
                        _base_p = (_eqp.costo_compra_usd or _D_prep("0.00")) + (_eqp.costo_flete_usd or _D_prep("0.00"))
                        _eqp.primer_costo_usd = _base_p
                    _eqp.costo_final_usd = _base_p + (_eqp.costo_taller_usd or _D_prep("0.00"))
                    _f_p = _eqp.fecha_revision_tecnica or _date.today()
                    if (
                        bd.query(_PrepAuto)
                        .filter(_PrepAuto.equipo_id == _eqp.id, _PrepAuto.fecha == _f_p)
                        .first()
                        is None
                    ):
                        _tnom = (_eqp.tecnico_revision or "").strip().lower()
                        _tid = _u_def.id
                        if _tnom:
                            for _up in _usrs_p:
                                if _tnom in (_up.nombre or "").lower() or (_up.nombre or "").lower() in _tnom:
                                    _tid = _up.id
                                    break
                        _rp = (
                            _ResPrepAuto.HOSPITAL.value
                            if _eqp.estado in (_EstEqPrep.HOSPITAL.value, _EstEqPrep.POR_INCIDENCIA.value)
                            else _ResPrepAuto.LISTO.value
                        )
                        bd.add(
                            _PrepAuto(
                                equipo_id=_eqp.id,
                                tecnico_id=_tid,
                                fecha=_f_p,
                                tipo=_TipPrepAuto.ESTANDAR.value,
                                pago_tecnico_usd=_com_p,
                                resultado=_rp,
                                nota=(_eqp.observaciones_tecnico or "Regularización Carga Masiva de preparación")[:500],
                            )
                        )
                    _n_reg += 1
                bd.commit()
                print(f"[SYNC-PREP-COMISION-1012] Regularizados {_n_reg} equipos con $1.00 de preparación.", flush=True)
        except Exception as _exc_prep_auto:
            print(f"[SYNC-PREP-COMISION-1012] ERROR {_exc_prep_auto}", flush=True)
            bd.rollback()

        # Asignar costo real de CARG-TIPO-C al serial PF242DG2 si aún no lo tiene cargado
        try:
            from decimal import Decimal as _D_c2
            from app.modelos import CatalogoArticulo as _ArtC2, CatalogoPrecio as _PreC2, Usuario as _UsrC2
            from app.modelos_contabilidad import ComponenteInstaladoEquipo as _CompInstC2
            from app.modelos_logistica import Equipo as _EqC2

            _eq_pf = bd.query(_EqC2).filter(_EqC2.serial == "PF242DG2").first()
            _art_ct = bd.query(_ArtC2).filter(_ArtC2.sku == "CARG-TIPO-C").first()
            if _eq_pf is not None and _art_ct is not None:
                _ya_c2 = (
                    bd.query(_CompInstC2)
                    .filter(
                        _CompInstC2.equipo_id == _eq_pf.id,
                        _CompInstC2.articulo_id == _art_ct.id,
                    )
                    .first()
                )
                if _ya_c2 is None:
                    _pre_ct = (
                        bd.query(_PreC2)
                        .filter(_PreC2.articulo_id == _art_ct.id)
                        .order_by(_PreC2.fecha_vigencia.desc(), _PreC2.id.desc())
                        .first()
                    )
                    _costo_ct = _D_c2(str(_pre_ct.costo_referencia_usd)) if (_pre_ct and _pre_ct.costo_referencia_usd) else _D_c2("0.00")
                    if _costo_ct > _D_c2("0.00"):
                        _u_d2 = bd.query(_UsrC2).filter(_UsrC2.rol == "DIRECCION").first()
                        bd.add(
                            _CompInstC2(
                                equipo_id=_eq_pf.id,
                                articulo_id=_art_ct.id,
                                cantidad=1,
                                costo_unitario_usd=_costo_ct,
                                costo_total_usd=_costo_ct,
                                nota="Cargador CARG-TIPO-C incluido en venta (asignado a costo del equipo)",
                                instalado_por_id=_u_d2.id if _u_d2 else None,
                            )
                        )
                        _eq_pf.incluye_cargador = True
                        _eq_pf.costo_taller_usd = (_eq_pf.costo_taller_usd or _D_c2("0.00")) + _costo_ct
                        _base_pf = _eq_pf.primer_costo_usd or _D_c2("0.00")
                        if _base_pf <= _D_c2("0.00"):
                            _base_pf = (_eq_pf.costo_compra_usd or _D_c2("0.00")) + (_eq_pf.costo_flete_usd or _D_c2("0.00"))
                            _eq_pf.primer_costo_usd = _base_pf
                        _eq_pf.costo_final_usd = _base_pf + (_eq_pf.costo_taller_usd or _D_c2("0.00"))
                        bd.commit()
                        print(f"[SYNC-CARG-PF242DG2-1012] Sumado CARG-TIPO-C (${_costo_ct}) a PF242DG2.", flush=True)
                # Recalcular exactamente costo_taller_usd y costo_final_usd de PF242DG2 sin duplicados
                _comps_pf = bd.query(_CompInstC2).filter(_CompInstC2.equipo_id == _eq_pf.id).all()
                _vistos_pf: set[int] = set()
                _suma_comp_pf = _D_c2("0.00")
                _hubo_dup = False
                for _cpf in _comps_pf:
                    if _cpf.articulo_id in _vistos_pf:
                        bd.delete(_cpf)
                        _hubo_dup = True
                    else:
                        _vistos_pf.add(_cpf.articulo_id)
                        _suma_comp_pf += _D_c2(str(_cpf.costo_total_usd or _cpf.costo_unitario_usd or 0))
                _com_pf = _D_c2(str(_eq_pf.comision_preparacion_usd or 0))
                _base_pf = _D_c2(str(_eq_pf.primer_costo_usd or 0))
                if _base_pf <= _D_c2("0.00"):
                    _base_pf = _D_c2(str(_eq_pf.costo_compra_usd or 0)) + _D_c2(str(_eq_pf.costo_flete_usd or 0))
                _taller_exacto = _com_pf + _suma_comp_pf
                _final_exacto = _base_pf + _taller_exacto
                if _hubo_dup or _D_c2(str(_eq_pf.costo_taller_usd or 0)) != _taller_exacto or _D_c2(str(_eq_pf.costo_final_usd or 0)) != _final_exacto:
                    _eq_pf.costo_taller_usd = _taller_exacto
                    _eq_pf.costo_final_usd = _final_exacto
                    bd.commit()
        except Exception as _exc_c2:
            print(f"[SYNC-CARG-PF242DG2-1012] ERROR {_exc_c2}", flush=True)
            bd.rollback()

        # Carga idempotente de Activos Fijos de Tekio Central (50 activos / 57 unidades / $5,690.00)
        try:
            from datetime import date as _d_af
            from decimal import Decimal as _D_af
            from app.modelos import Sucursal as _SucAf, Usuario as _UsrAf
            from app.modelos_activos_fijos import ActivoFijo as _Af, ActivoFijoMovimiento as _AfMov

            _suc_af_tc = bd.query(_SucAf).filter(_SucAf.nombre.ilike("%Tekio Central%")).first()
            _u_af_dir = bd.query(_UsrAf).filter(_UsrAf.rol == "DIRECCION").first()
            if _suc_af_tc is not None:
                # (codigo, ubicacion_interna, categoria, descripcion, marca, modelo, serial, cantidad, costo_unit, fecha_adq, responsable, obs)
                _activos_tc = [
                    ("AF-TC-0001", "Caja / Recepción", "MOBILIARIO_EQUIPO", "MOBILIARIO DE RECEPCIÓN NEGRO CON LOGO", "Genérica", "GENÉRICO", "N/A", 1, "500.00", _d_af(2025, 10, 1), "ENCARGADO", ""),
                    ("AF-TC-0002", "Caja / Recepción", "MOBILIARIO_EQUIPO", "MUEBLE EXHIBIDOR DE LAPTOPS BLANCO", "Genérica", "GENÉRICO", "N/A", 1, "500.00", _d_af(2025, 10, 1), "ENCARGADO", ""),
                    ("AF-TC-0003", "Caja / Recepción", "COMPUTACION_OFICINA", "LAPTOP CHUWI I3 10TH 8GB 256GB", "CHUWI", "LAPTOP", "ZCOBI3CN2H251001731", 1, "289.00", _d_af(2026, 8, 1), "ENCARGADO", ""),
                    ("IMEI863481070972920", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO CENTRAL 04125284961", "HONOR", "HONOR X7C", "AG5HBB5413111233", 1, "100.00", None, "ALEJANDRA", ""),
                    ("IMEI864299085981606", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO LOG 04220329720", "REDMI", "REDMI 15C", "67514/66NP04315", 1, "120.00", None, "ALEJANDRA", ""),
                    ("IMEI352169180464734", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO SOPORTE 04225284961", "SAMSUNG", "GALAXY A07", "R8YY811L8HJ", 1, "150.00", None, "CRISTIHAN", ""),
                    ("IMEI862118083829322", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO ADMIN 04242231879", "HONOR", "HONOR X7D", "A3DTJV6127G00744", 1, "200.00", None, "MAYERLY", ""),
                    ("IMEI864299085981945", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO ASESOR SIN NÚMERO", "REDMI", "REDMI 15C", "67514/66NP04332", 1, "120.00", None, "ENCARGADO", ""),
                    ("IMEI351407083661407", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO ASESOR 04226633885", "INFINIX", "INFINIX SMART 20", "3226224000001130", 1, "120.00", None, "ENCARGADO", "Verificar últimos dígitos de serial (notación científica en planilla)"),
                    ("IMEI354066781786143", "Caja / Recepción", "COMPUTACION_OFICINA", "CELULAR TEKIO REDES SIN NÚMERO", "IPHONE", "IPHONE 13", "89049032007008882600094924844391", 1, "240.00", None, "ENCARGADO", ""),
                    ("AF-TC-0011", "Caja / Recepción", "TV_SENALIZACION", 'TELEVISOR 43" DE SHOW ROOM', "SONEVIEW", "SONEVIEW", "", 1, "200.00", None, "ENCARGADO", ""),
                    ("AF-TC-0012", "OFICINA TEKIO", "AIRE_REFRIGERACION", "FILTRO DE AGUA", "CONDESA", "CONDESA", "", 1, "120.00", None, "ENCARGADO", ""),
                    ("AF-TC-0013", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "ESTANTE DE ALMACENAMIENTO", "Genérica", "GENÉRICO", "", 1, "170.00", None, "ENCARGADO", ""),
                    ("AF-TC-0014", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "MICROONDAS", "OSTER", "OSTER", "", 1, "120.00", None, "ENCARGADO", ""),
                    ("AF-TC-0015", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "CAFETERA", "ACCI", "ACCI 12 TZAS", "", 1, "25.00", None, "ENCARGADO", ""),
                    ("AF-TC-0016", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "CORNETA SANKEY", "SANKEY", "SANKEY", "", 1, "130.00", None, "ENCARGADO", ""),
                    ("AF-TC-0017", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "MUEBLE DE TRABAJO SERVICIO TÉCNICO", "Genérica", "GENÉRICO", "", 1, "700.00", None, "ENCARGADO", ""),
                    ("AF-TC-0018", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "MUEBLE DE CRUZ ROJA", "Genérica", "GENÉRICO", "", 1, "100.00", None, "ENCARGADO", ""),
                    ("AF-TC-0019", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "MUEBLE DE ALMACENAJE CARPETAS Y PR LIMPIEZA", "Genérica", "GENÉRICO", "", 1, "200.00", None, "ENCARGADO", ""),
                    ("AF-TC-0020", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "SILLA DE OFICINA BLANCA PRESIDENCIAL", "Genérica", "GENÉRICO", "", 1, "120.00", None, "ENCARGADO", ""),
                    ("AF-TC-0021", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "SILLA DE OFICINA NEGRA PRESIDENCIAL", "Genérica", "GENÉRICO", "", 1, "120.00", None, "ENCARGADO", ""),
                    ("AF-TC-0022", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "SILLA SECRETARIAL NEGRA", "Genérica", "GENÉRICO", "", 1, "45.00", None, "ENCARGADO", ""),
                    ("AF-TC-0023", "Caja / Recepción", "MOBILIARIO_EQUIPO", "SILLA DE BARRA NEGRA", "Genérica", "GENÉRICO", "", 2, "70.00", None, "ENCARGADO", ""),
                    ("AF-TC-0024", "OFICINA TEKIO", "HERRAMIENTAS_TALLER", "ESCALERA BLANCA", "Genérica", "GENÉRICO", "", 1, "70.00", None, "ENCARGADO", ""),
                    ("AF-TC-0025", "Caja / Recepción", "COMPUTACION_OFICINA", "IMPRESORA CANON", "CANON", "CANON 6030W", "TLZ-NM383", 1, "140.00", None, "ENCARGADO", ""),
                    ("AF-TC-0026", "Caja / Recepción", "MOBILIARIO_EQUIPO", "PROBADOR DE BILLETE", "BANK NOTE", "AL-103A", "", 1, "50.00", None, "ENCARGADO", ""),
                    ("AF-TC-0027", "Caja / Recepción", "COMPUTACION_OFICINA", "PUNTO DE VENTA BANESCO", "SUNMI", "SUNMI P3", "P3442587J0252", 1, "200.00", None, "ENCARGADO", ""),
                    ("AF-TC-0028", "Caja / Recepción", "MOBILIARIO_EQUIPO", "CAJA CHICA METÁLICA", "Genérica", "GENÉRICO", "", 1, "10.00", None, "ENCARGADO", ""),
                    ("AF-TC-0029", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "DISCO M.2 CON CASE 128GB", "Genérica", "GENÉRICO", "", 2, "35.00", None, "TÉCNICO", ""),
                    ("AF-TC-0030", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "DISCOS 2,5 CON CASE", "Genérica", "GENÉRICO", "", 3, "35.00", None, "TÉCNICO", ""),
                    ("AF-TC-0031", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "CASE 2,5 SIN DISCO", "Genérica", "GENÉRICO", "", 1, "10.00", None, "TÉCNICO", ""),
                    ("AF-TC-0032", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "PROGRAMADOR DE BIOS XGECU PRO T76", "XGECU", "XGECU", "", 1, "320.00", None, "TÉCNICO", ""),
                    ("AF-TC-0033", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "PENDRIVE 64GB", "Genérica", "GENÉRICO", "", 2, "20.00", None, "TÉCNICO", ""),
                    ("AF-TC-0034", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "ETIQUETADORA NIIMBOT", "NIIMBOT", "ETIQUETADORA NIIMBOT", "", 1, "80.00", None, "TÉCNICO", ""),
                    ("AF-TC-0035", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", 'MONITOR ACER 24"', "ACER", 'ACER 24"', "", 1, "70.00", None, "TÉCNICO", ""),
                    ("AF-TC-0036", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", 'MONITOR DELL 20"', "DELL", 'DELL 20"', "", 1, "30.00", None, "TÉCNICO", ""),
                    ("AF-TC-0037", "HERRAMIENTAS", "HERRAMIENTAS_TALLER", "JUEGO DE DESTORNILLADORES", "Genérica", "GENÉRICO", "", 1, "10.00", None, "TÉCNICO", ""),
                    ("AF-TC-0038", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "MESA BLANCA PEQUEÑA", "Genérica", "GENÉRICO", "", 1, "50.00", None, "TÉCNICO", ""),
                    ("AF-TC-0039", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "ESCRITORIO", "Genérica", "GENÉRICO", "", 1, "70.00", None, "ENCARGADO", ""),
                    ("AF-TC-0040", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "ARTURITO 3 GAVETAS", "Genérica", "GENÉRICO", "", 1, "70.00", None, "ENCARGADO", ""),
                    ("AF-TC-0041", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "PIZARRA BLANCA", "Genérica", "GENÉRICO", "", 1, "80.00", None, "ENCARGADO", ""),
                    ("AF-TC-0042", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "CAJA PLÁSTICA PARA CARGADORES", "Genérica", "GENÉRICO", "", 1, "30.00", None, "ENCARGADO", ""),
                    ("AF-TC-0043", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "GAVETERO PLÁSTICO", "Genérica", "GENÉRICO", "", 1, "15.00", None, "ENCARGADO", ""),
                    ("AF-TC-0044", "OFICINA TEKIO", "COMPUTACION_OFICINA", "ROUTER LINKSYS", "LINKSYS", "ROUTER", "", 1, "70.00", None, "ENCARGADO", ""),
                    ("AF-TC-0045", "OFICINA TEKIO", "SEGURIDAD_CAMARAS", "NVR Y 4 CÁMARAS", "Genérica", "GENÉRICO", "", 1, "140.00", None, "ENCARGADO", ""),
                    ("AF-TC-0046", "OFICINA TEKIO", "COMPUTACION_OFICINA", "MINI UPS OLAX", "OLAX", "OLAX 20MHP", "", 1, "72.00", None, "ENCARGADO", ""),
                    ("AF-TC-0047", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "CAJA FUERTE ELECTRÓNICA", "Genérica", "GENÉRICO", "", 1, "50.00", None, "ADMINISTRACIÓN", ""),
                    ("AF-TC-0048", "OFICINA TEKIO", "MOBILIARIO_EQUIPO", "BOTELLONES DE AGUA POTABLE", "Genérica", "GENÉRICO", "", 3, "5.00", None, "ENCARGADO", ""),
                    ("AF-TC-0049", "OFICINA TEKIO", "COMPUTACION_OFICINA", "HP 430 G8 I3 11TH 8GB 128GB", "HP", "HP 430 G8", "5CD138D1XJ", 1, "120.00", None, "TÉCNICO", ""),
                    ("AF-TC-0050", "OFICINA TEKIO", "COMPUTACION_OFICINA", "DELL PRECISION 3551 I5 10TH 8GB RAM 256GB", "DELL", "PRECISION 3551", "", 1, "174.00", None, "MAYERLY", ""),
                ]
                _af_creados = 0
                for _cod, _ubi, _cat, _desc, _mar, _mod, _ser, _cant, _cu_s, _fadq, _resp, _obs in _activos_tc:
                    _ex_af = bd.query(_Af).filter(_Af.codigo_activo == _cod).first()
                    _cu = _D_af(_cu_s)
                    _vt = (_cu * _D_af(str(_cant))).quantize(_D_af("0.01"))
                    if _ex_af is not None:
                        if _cod in ("AF-TC-0001", "AF-TC-0002") and _D_af(str(_ex_af.costo_unitario_usd or 0)) == _D_af("0.00"):
                            _ex_af.costo_unitario_usd = _cu
                            _ex_af.valor_total_usd = _vt
                        continue
                    _nuevo_af = _Af(
                        codigo_activo=_cod,
                        sucursal_id=_suc_af_tc.id,
                        sucursal=_suc_af_tc.nombre,
                        ubicacion_interna=_ubi,
                        categoria=_cat,
                        descripcion=_desc,
                        marca=_mar,
                        modelo=_mod,
                        serial=_ser,
                        cantidad=_cant,
                        costo_unitario_usd=_cu,
                        valor_total_usd=_vt,
                        estado="OPERATIVO",
                        fecha_adquisicion=_fadq,
                        responsable=_resp,
                        es_apertura_inicial=True,
                        observaciones=_obs,
                    )
                    bd.add(_nuevo_af)
                    bd.flush()
                    bd.add(
                        _AfMov(
                            activo_id=_nuevo_af.id,
                            tipo_movimiento="ALTA",
                            sucursal_origen="",
                            sucursal_destino=_suc_af_tc.nombre,
                            usuario_id=_u_af_dir.id if _u_af_dir else None,
                            motivo="Carga inicial de inventario de Activos Fijos · Tekio Central",
                        )
                    )
                    _af_creados += 1
                if _af_creados:
                    bd.flush()
                    print(f"[SYNC-ACTIVOS-FIJOS-TEKIO-CENTRAL-0712] Cargados {_af_creados} activos fijos en Tekio Central", flush=True)
        except Exception as _exc_af:
            print(f"[SYNC-ACTIVOS-FIJOS-TEKIO-CENTRAL-0712] ERROR {_exc_af}", flush=True)
            bd.rollback()

        bd.commit()
    finally:
        bd.close()
    yield


app = FastAPI(
    title=configuracion.NOMBRE_APP,
    version="1.0.0",
    lifespan=ciclo_vida,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=configuracion.lista_origenes_cors,
    allow_origin_regex=r"^https://tekio-admin[a-z0-9-]*\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def manejar_error_validacion_422(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    resumen, detalles = formatear_error_validacion_es(list(exc.errors()))
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": resumen, "errores": detalles},
    )


_SYNC_0912_EJECUTADO = False


def _aplicar_correcciones_0912_idempotentes() -> list[str]:
    """Correcciones puntuales idempotentes: N-0018 (ALFA IMPORTACIONES C.A.) y CxC Cristihan Soto ($115 -> $75)."""
    from decimal import Decimal as _D9
    from app.modelos_finanzas import CuentaPorCobrar as _CXC9, EstadoCuentaPorCobrar as _ECXC9, Venta as _VTA9
    from app.modelos_logistica import Tercero as _TER9, TipoPersona as _TP9, TipoTercero as _TT9

    acciones: list[str] = []
    bd = SesionLocal()
    try:
        # 1) Corregir cualquier Tercero mal escrito "ALFA IMPORTASIONES" -> "ALFA IMPORTACIONES C.A."
        mal_escritos = (
            bd.query(_TER9)
            .filter(_TER9.nombre.ilike("%importasion%"))
            .all()
        )
        for ter in mal_escritos:
            anterior = ter.nombre
            ter.nombre = "ALFA IMPORTACIONES C.A."
            acciones.append(f"TERCERO:{ter.id}:{anterior}->ALFA IMPORTACIONES C.A.")

        # Verificar también la Nota N-0018 directamente
        vta_18 = (
            bd.query(_VTA9)
            .filter(_VTA9.numero_venta.ilike("N-0018"))
            .order_by(_VTA9.id.desc())
            .first()
        )
        if vta_18 is not None:
            cli_18 = bd.query(_TER9).filter(_TER9.id == vta_18.cliente_id).first() if vta_18.cliente_id else None
            if cli_18 is None or cli_18.nombre != "ALFA IMPORTACIONES C.A.":
                alfa_ter = (
                    bd.query(_TER9)
                    .filter(_TER9.nombre == "ALFA IMPORTACIONES C.A.")
                    .first()
                )
                if alfa_ter is None:
                    alfa_ter = _TER9(
                        nombre="ALFA IMPORTACIONES C.A.",
                        tipo=_TT9.CLIENTE.value,
                        tipo_persona=_TP9.JURIDICO.value,
                        activo=True,
                    )
                    bd.add(alfa_ter)
                    bd.flush()
                vta_18.cliente_id = alfa_ter.id
                for cxc_18 in bd.query(_CXC9).filter(_CXC9.venta_id == vta_18.id).all():
                    cxc_18.cliente_id = alfa_ter.id
                acciones.append(f"VTA_N0018:{vta_18.id}->ALFA IMPORTACIONES C.A.")

        # 2) Corregir CxC #4 de Cristihan Soto ($115 inicial - $40 abono = $75 saldo + tag [PRÉSTAMO EMPLEADO])
        cxc_cris = bd.query(_CXC9).filter(_CXC9.id == 4).first()
        if cxc_cris is None:
            cxc_cris = (
                bd.query(_CXC9)
                .join(_TER9, _TER9.id == _CXC9.cliente_id)
                .filter(_TER9.nombre.ilike("%cris%soto%"))
                .first()
            )
        if cxc_cris is not None:
            obs_obj = (
                "[PRÉSTAMO EMPLEADO] Préstamo inicial Nov corregido a $115,00 | Abono $40,00 descontado de comisiones "
                "2da Qna Nov ($141,50 - $40,00 = $101,50 Ref 016675 Banco Mercantil 05/12/26) | Saldo: $75,00"
            )
            if (
                cxc_cris.monto_original_usd != _D9("115.00")
                or cxc_cris.saldo_pendiente_usd in (_D9("130.00"), _D9("90.00"), _D9("115.00"))
                or "[PRÉSTAMO EMPLEADO]" not in (cxc_cris.observaciones or "").upper()
            ):
                cxc_cris.monto_original_usd = _D9("115.00")
                cxc_cris.neto_esperado_usd = _D9("115.00")
                if cxc_cris.saldo_pendiente_usd in (_D9("130.00"), _D9("90.00"), _D9("115.00")):
                    cxc_cris.saldo_pendiente_usd = _D9("75.00")
                cxc_cris.estado = _ECXC9.PENDIENTE.value
                cxc_cris.observaciones = obs_obj
                acciones.append(f"CXC_CRISTIHAN:{cxc_cris.id}:115->75")

        # 3) Agregar pago Binance $192.00 a la compra de CHIMENEAS PLUS (idempotente)
        from app.modelos_logistica import Compra as _CompCh
        from app.modelos_finanzas import (
            EstadoVerificacionPago as _EvpCh,
            InstrumentoFinanciero as _InstCh,
            Pago as _PagoCh,
            TipoMovimientoPago as _TmpCh,
        )

        comp_chim = (
            bd.query(_CompCh)
            .join(_TER9, _TER9.id == _CompCh.proveedor_id)
            .filter(_TER9.nombre.ilike("%CHIMENEAS%"))
            .order_by(_CompCh.id.desc())
            .first()
        )
        if comp_chim is None:
            comp_chim = (
                bd.query(_CompCh)
                .filter(
                    (_CompCh.nota.ilike("%CHIMENEAS%"))
                    | (_CompCh.descripcion_lote.ilike("%CHIMENEAS%"))
                )
                .order_by(_CompCh.id.desc())
                .first()
            )
        inst_bin = (
            bd.query(_InstCh)
            .filter(_InstCh.nombre.ilike("%BINANCE%"), _InstCh.activo.is_(True))
            .order_by(_InstCh.id.asc())
            .first()
        )
        if comp_chim is not None and inst_bin is not None:
            monto_bin = _D9("192.00")
            pago_ya = (
                bd.query(_PagoCh)
                .filter(
                    _PagoCh.tipo_documento == "COMPRA",
                    _PagoCh.referencia == comp_chim.numero_compra,
                    _PagoCh.instrumento_id == inst_bin.id,
                    _PagoCh.usd_nominal == monto_bin,
                )
                .first()
            )
            if pago_ya is None:
                saldo_prev = _D9(str(comp_chim.saldo_pendiente_usd or 0))
                bd.add(
                    _PagoCh(
                        venta_id=None,
                        instrumento_id=inst_bin.id,
                        fecha=comp_chim.fecha,
                        tipo_movimiento=_TmpCh.EGRESO.value,
                        tipo_documento="COMPRA",
                        monto_moneda_origen=monto_bin,
                        moneda=inst_bin.moneda,
                        usd_nominal=monto_bin,
                        usd_real=monto_bin,
                        cubre_promo_usd=monto_bin,
                        referencia=comp_chim.numero_compra,
                        estado_verificacion=_EvpCh.CONFIRMADO.value,
                        nota=f"Pago compra {comp_chim.numero_compra} · CHIMENEAS PLUS ({inst_bin.nombre} $192.00)",
                    )
                )
                if saldo_prev > _D9("0.00"):
                    descuento_cxp = min(saldo_prev, monto_bin)
                    comp_chim.saldo_pendiente_usd = (saldo_prev - descuento_cxp).quantize(_D9("0.01"))
                    try:
                        from app.servicios.contabilidad_service import crear_asiento_automatico as _asiento_ch
                        _asiento_ch(
                            bd,
                            fecha=comp_chim.fecha,
                            referencia=f"PAG-{comp_chim.numero_compra}",
                            modulo_origen="COMPRAS_PAGO",
                            descripcion=f"Pago compra {comp_chim.numero_compra} CHIMENEAS PLUS vía {inst_bin.nombre}",
                            lineas=[
                                {"codigo_cuenta": "2.1.01", "debe_usd": descuento_cxp, "descripcion": f"Cancelación CxP {comp_chim.numero_compra}"},
                                {"codigo_cuenta": "1.1.01", "haber_usd": descuento_cxp, "descripcion": f"Egreso {inst_bin.nombre} {comp_chim.numero_compra}"},
                            ],
                        )
                    except Exception:
                        pass
                nota_prev = (comp_chim.nota or "").strip()
                if "BINANCE" not in nota_prev.upper():
                    tag_fin = f"Financiamiento: {inst_bin.nombre} ($192.00)"
                    comp_chim.nota = f"{nota_prev} | {tag_fin}".strip(" |") if nota_prev else tag_fin
                acciones.append(
                    f"COMPRA_CHIMENEAS:{comp_chim.numero_compra}:{inst_bin.nombre}_192.00"
                )

        # 4) Corregir precio_promo_usd erróneo ($192.00) en CARG-TIPO-C cargado por confusión con total de compra
        from app.modelos import CatalogoArticulo as _ArtCt, CatalogoPrecio as _PrecCt

        art_carg_c = bd.query(_ArtCt).filter(_ArtCt.sku == "CARG-TIPO-C").first()
        if art_carg_c is not None:
            precios_err = (
                bd.query(_PrecCt)
                .filter(
                    _PrecCt.articulo_id == art_carg_c.id,
                    _PrecCt.precio_promo_usd == _D9("192.00"),
                )
                .all()
            )
            if precios_err:
                for _pe in precios_err:
                    bd.delete(_pe)
                bd.flush()
                ultimo_p = (
                    bd.query(_PrecCt)
                    .filter(_PrecCt.articulo_id == art_carg_c.id)
                    .order_by(_PrecCt.fecha_vigencia.desc(), _PrecCt.id.desc())
                    .first()
                )
                acciones.append(
                    f"CARG_TIPO_C_PRECIO_FIX:eliminados={len(precios_err)}:vigente={ultimo_p.precio_promo_usd if ultimo_p else 0}"
                )

        if acciones:
            bd.commit()
        return acciones
    except Exception as exc:
        bd.rollback()
        return [f"ERROR:{exc}"]
    finally:
        bd.close()


@app.get("/api/health", tags=["Sistema"])
@app.get("/api/salud", tags=["Sistema"])
def verificar_salud(diagnostico: bool = False) -> dict[str, object]:
    global _SYNC_0912_EJECUTADO
    import os

    sync_res: list[str] = []
    if not _SYNC_0912_EJECUTADO:
        sync_res = _aplicar_correcciones_0912_idempotentes()
        _SYNC_0912_EJECUTADO = True

    entorno = (os.getenv("APP_ENV", "production") or "production").strip().lower()
    resp: dict[str, object] = {
        "estado": "activo",
        "servicio": "Tekio Electronics API - Fase 1",
        "entorno": entorno,
        "sync_0912": sync_res,
    }
    if diagnostico:
        inspector = inspect(motor)
        tablas_req: dict[str, list[str]] = {
            "usuarios": ["permisos_personalizados"],
            "nomina_empleados": ["salario_base_usd", "comision_pasillo_pct", "comision_leads_pct"],
            "usuario_passkeys": [],
            "auth_magic_links": [],
            "gastos_operativos": ["referencia_pago", "subcategoria_servicio"],
            "activos_fijos": [],
            "equipos": ["serial_provisional", "especificaciones_verificadas", "version_etiqueta"],
            "compras_componentes": [],
            "demanda_sin_stock": [],
        }
        estado_tablas: dict[str, bool] = {}
        faltantes: list[str] = []
        for tbl, cols_req in tablas_req.items():
            existe = inspector.has_table(tbl)
            if not existe:
                estado_tablas[tbl] = False
                faltantes.append(tbl)
                continue
            cols_actuales = {c["name"] for c in inspector.get_columns(tbl)}
            cols_falt = [c for c in cols_req if c not in cols_actuales]
            estado_tablas[tbl] = len(cols_falt) == 0
            for cf in cols_falt:
                faltantes.append(f"{tbl}.{cf}")

        balance_cuadrado = False
        diferencia_cuadre_usd: float | None = None
        auditoria_cajas_bancos: dict[str, object] = {}
        bd_diag = SesionLocal()
        try:
            from app.rutas.contabilidad_prestamos import _calcular_balance_general
            from app.rutas.tasas import obtener_fecha_hoy
            from app.modelos_finanzas import InstrumentoFinanciero, Pago, TipoMovimientoPago
            from app.modelos_operaciones import MovimientoTesoreria
            from app.modelos_admin_finanzas import GastoOperativo
            from app.modelos_contabilidad import AsientoContable, AsientoLinea
            from app.utils.tesoreria import es_instrumento_no_liquido
            from sqlalchemy import func as _f_diag

            bal = _calcular_balance_general(bd_diag, obtener_fecha_hoy())
            balance_cuadrado = bool(bal.get("cuadrado", False))
            diferencia_cuadre_usd = float(bal.get("diferencia_cuadre_usd", 0.0))

            # Auditoría estructural de Cajas y Bancos (solo conteos e integridad, sin exponer montos ni PII)
            insts = bd_diag.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True)).all()
            liquidos = [i for i in insts if not es_instrumento_no_liquido(i)]
            liquidos_ids = {i.id for i in liquidos}
            pagos_activos = bd_diag.query(Pago).filter(Pago.anulado.is_(False)).all()

            entradas_cnt = 0
            salidas_cnt = 0
            pagos_tipo_invalido = 0
            pagos_monto_cero_o_neg = 0
            pagos_sin_inst = 0
            saldos_por_inst: dict[int, float] = {i.id: float(getattr(i, "saldo_inicial", 0) or 0) for i in liquidos}
            movs_por_inst: dict[int, dict[str, int]] = {i.id: {"entradas": 0, "salidas": 0} for i in liquidos}

            for p in pagos_activos:
                if p.instrumento_id is None:
                    pagos_sin_inst += 1
                    continue
                if p.instrumento_id not in liquidos_ids:
                    continue
                monto_o = float(p.monto_moneda_origen or 0)
                if monto_o <= 0:
                    pagos_monto_cero_o_neg += 1
                if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value:
                    entradas_cnt += 1
                    saldos_por_inst[p.instrumento_id] = saldos_por_inst.get(p.instrumento_id, 0.0) + monto_o
                    movs_por_inst[p.instrumento_id]["entradas"] += 1
                elif p.tipo_movimiento == TipoMovimientoPago.EGRESO.value:
                    salidas_cnt += 1
                    saldos_por_inst[p.instrumento_id] = saldos_por_inst.get(p.instrumento_id, 0.0) - monto_o
                    movs_por_inst[p.instrumento_id]["salidas"] += 1
                else:
                    pagos_tipo_invalido += 1

            cuentas_saldo_negativo = [
                f"{i.nombre} ({i.moneda})"
                for i in liquidos
                if saldos_por_inst.get(i.id, 0.0) < -0.01
            ]
            resumen_cuentas = [
                {
                    "nombre": i.nombre,
                    "moneda": i.moneda,
                    "entradas": movs_por_inst[i.id]["entradas"],
                    "salidas": movs_por_inst[i.id]["salidas"],
                    "saldo_no_negativo": saldos_por_inst.get(i.id, 0.0) >= -0.01,
                }
                for i in liquidos
            ]

            gastos_sin_pago = (
                bd_diag.query(GastoOperativo)
                .filter(GastoOperativo.pago_egreso_id.is_(None))
                .count()
            )
            movs_tes = bd_diag.query(MovimientoTesoreria).all()
            tes_incompletos = sum(
                1 for m in movs_tes if not m.pago_egreso_id or not m.pago_ingreso_id
            )
            # Asientos contables descuadrados (Debe != Haber)
            asientos_desc = 0
            filas_as = (
                bd_diag.query(
                    AsientoLinea.asiento_id,
                    _f_diag.coalesce(_f_diag.sum(AsientoLinea.debe_usd), 0),
                    _f_diag.coalesce(_f_diag.sum(AsientoLinea.haber_usd), 0),
                )
                .group_by(AsientoLinea.asiento_id)
                .all()
            )
            for _aid, s_debe, s_haber in filas_as:
                if abs(float(s_debe or 0) - float(s_haber or 0)) > 0.01:
                    asientos_desc += 1

            auditoria_cajas_bancos = {
                "cuentas_liquidas_activas": len(liquidos),
                "total_entradas_activas": entradas_cnt,
                "total_salidas_activas": salidas_cnt,
                "pagos_sin_instrumento": pagos_sin_inst,
                "pagos_tipo_invalido": pagos_tipo_invalido,
                "pagos_monto_cero_o_negativo": pagos_monto_cero_o_neg,
                "gastos_sin_egreso_vinculado": gastos_sin_pago,
                "transferencias_o_cambios_incompletos": tes_incompletos,
                "asientos_descuadrados": asientos_desc,
                "cuentas_con_saldo_negativo": cuentas_saldo_negativo,
                "cuentas": resumen_cuentas,
                "integridad_ok": (
                    pagos_sin_inst == 0
                    and pagos_tipo_invalido == 0
                    and pagos_monto_cero_o_neg == 0
                    and tes_incompletos == 0
                    and asientos_desc == 0
                    and balance_cuadrado
                ),
            }
        except Exception as _exc_diag:
            balance_cuadrado = False
            diferencia_cuadre_usd = None
            auditoria_cajas_bancos = {"error": str(_exc_diag)[:200]}
        finally:
            bd_diag.close()

        try:
            from app.modelos_admin_finanzas import AuditoriaSistema as _AudDiag
            import json as _json_diag

            bd_sep = SesionLocal()
            try:
                aud_sep = (
                    bd_sep.query(_AudDiag)
                    .filter(_AudDiag.accion == "SEPARAR_CARGADORES_EQUIPOS_1412")
                    .order_by(_AudDiag.id.desc())
                    .first()
                )
                sep_info = (
                    _json_diag.loads(aud_sep.detalle_nuevo_json)
                    if aud_sep and aud_sep.detalle_nuevo_json
                    else None
                )
                aud_trs_c = (
                    bd_sep.query(_AudDiag)
                    .filter(_AudDiag.accion == "TRASLADO_CARGADORES_CENTRAL_1412")
                    .order_by(_AudDiag.id.desc())
                    .first()
                )
                trs_central_info = (
                    _json_diag.loads(aud_trs_c.detalle_nuevo_json)
                    if aud_trs_c and aud_trs_c.detalle_nuevo_json
                    else None
                )
                aud_corr_c = (
                    bd_sep.query(_AudDiag)
                    .filter(_AudDiag.accion == "CORRECCION_AUD_CENTRAL_1412")
                    .order_by(_AudDiag.id.desc())
                    .first()
                )
                corr_central_info = (
                    _json_diag.loads(aud_corr_c.detalle_nuevo_json)
                    if aud_corr_c and aud_corr_c.detalle_nuevo_json
                    else None
                )
                aud_rev_cashea = (
                    bd_sep.query(_AudDiag)
                    .filter(_AudDiag.accion == "REVERSO_ULTIMO_LOTE_CASHEA_1412")
                    .order_by(_AudDiag.id.desc())
                    .first()
                )
                rev_cashea_info = (
                    _json_diag.loads(aud_rev_cashea.detalle_nuevo_json)
                    if aud_rev_cashea and aud_rev_cashea.detalle_nuevo_json
                    else None
                )
                aud_aj_cent = (
                    bd_sep.query(_AudDiag)
                    .filter(_AudDiag.accion == "AJUSTE_CENTAVO_CASHEA_1412")
                    .order_by(_AudDiag.id.desc())
                    .first()
                )
                aj_cent_info = (
                    _json_diag.loads(aud_aj_cent.detalle_nuevo_json)
                    if aud_aj_cent and aud_aj_cent.detalle_nuevo_json
                    else None
                )
            finally:
                bd_sep.close()
        except Exception:
            sep_info = None
            trs_central_info = None
            corr_central_info = None
            rev_cashea_info = None
            aj_cent_info = None

        resp["diagnostico"] = {
            "motor_bd": motor.dialect.name,
            "tablas_clave_ok": len(faltantes) == 0,
            "tablas": estado_tablas,
            "faltantes": faltantes,
            "balance_cuadrado": balance_cuadrado,
            "diferencia_cuadre_usd": diferencia_cuadre_usd,
            "auditoria_cajas_bancos": auditoria_cajas_bancos,
            "separacion_cargadores_1412": sep_info,
            "traslado_cargadores_central_1412": trs_central_info,
            "correccion_auditoria_central_1412": corr_central_info,
            "reverso_ultimo_lote_cashea_1412": rev_cashea_info,
            "ajuste_centavo_cashea_1412": aj_cent_info,
            "rp_id_efectivo": configuracion.rp_id_efectivo,
            "passkey_configurado": bool(
                configuracion.creator_email_efectivo and configuracion.rp_id_efectivo
            ),
            "google_oauth_configurado": bool(configuracion.google_client_id_efectivo),
            "resend_configurado": bool(
                (configuracion.RESEND_API_KEY or os.getenv("RESEND_API_KEY", "")).strip()
            ),
        }
    return resp


def _extraer_modulo_sync(path: str) -> str:
    partes = [p for p in path.strip("/").split("/") if p and p != "api"]
    if not partes:
        return "sistema"
    if len(partes) >= 2 and not partes[1].isdigit():
        return f"{partes[0]}/{partes[1]}"[:100]
    return partes[0][:100]


def _bump_version_sync(modulo: str) -> None:
    try:
        with motor.begin() as conexion:
            res = conexion.execute(
                text(
                    """
                    UPDATE sistema_sync_estado
                    SET version = version + 1,
                        ultimo_modulo = :mod,
                        actualizado_en = CURRENT_TIMESTAMP
                    WHERE id = 1
                    """
                ),
                {"mod": modulo[:100]},
            )
            if (res.rowcount or 0) == 0:
                if motor.dialect.name == "postgresql":
                    conexion.execute(
                        text(
                            "INSERT INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 2, :mod) ON CONFLICT (id) DO UPDATE SET version = sistema_sync_estado.version + 1, ultimo_modulo = EXCLUDED.ultimo_modulo, actualizado_en = CURRENT_TIMESTAMP"
                        ),
                        {"mod": modulo[:100]},
                    )
                else:
                    conexion.execute(
                        text(
                            "INSERT OR IGNORE INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 2, :mod)"
                        ),
                        {"mod": modulo[:100]},
                    )
    except Exception:
        # Nunca interrumpir una operación de negocio por el marcador de sincronización
        pass


_RUTAS_POST_SOLO_LECTURA = (
    "/simular",
    "/preview",
    "/calcular",
    "/validar",
    "/exportar",
    "/escaner-sesion",
)


@app.middleware("http")
async def middleware_sync_cambios(request: Request, call_next):
    respuesta = await call_next(request)
    ruta_req = request.url.path
    es_solo_lectura = any(frag in ruta_req for frag in _RUTAS_POST_SOLO_LECTURA)
    if (
        request.method in ("POST", "PUT", "PATCH", "DELETE")
        and 200 <= respuesta.status_code < 300
        and ruta_req.startswith("/api/")
        and not ruta_req.startswith("/api/auth")
        and not ruta_req.startswith("/api/sistema/sync-version")
        and not es_solo_lectura
    ):
        _bump_version_sync(_extraer_modulo_sync(ruta_req))
    if (
        request.method == "GET"
        and ruta_req.startswith("/api/")
        and "cache-control" not in respuesta.headers
    ):
        respuesta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        respuesta.headers["Pragma"] = "no-cache"
    return respuesta


def _calcular_huella_bd(conexion) -> str:
    """Calcula una huella liviana (<2ms usando PKs) para detectar cambios en BD aunque no pasen por HTTP."""
    tablas = (
        ("mi", "movimientos_inventario"),
        ("pg", "pagos"),
        ("vt", "ventas"),
        ("gs", "gastos_operativos"),
        ("as", "asientos_contables"),
        ("eq", "equipos"),
        ("cm", "compras"),
        ("cx", "cuentas_por_cobrar"),
        ("ts", "tasas_diarias"),
    )
    partes: list[str] = []
    for alias, tabla in tablas:
        try:
            row = conexion.execute(
                text(f"SELECT COALESCE(MAX(id), 0), COUNT(*) FROM {tabla}")
            ).first()
            if row:
                partes.append(f"{alias}:{int(row[0] or 0)}/{int(row[1] or 0)}")
        except Exception:
            continue
    return "|".join(partes)


@app.get("/api/sistema/sync-version", tags=["Sistema"])
def obtener_version_sync() -> JSONResponse:
    huella = ""
    try:
        with motor.connect() as conexion:
            fila = conexion.execute(
                text(
                    "SELECT version, ultimo_modulo, actualizado_en FROM sistema_sync_estado WHERE id = 1"
                )
            ).first()
            huella = _calcular_huella_bd(conexion)
    except Exception:
        fila = None

    if not fila:
        datos = {
            "version": 1,
            "ultimo_modulo": "",
            "actualizado_en": None,
            "huella": huella,
        }
    else:
        ts = fila[2]
        datos = {
            "version": int(fila[0] or 1),
            "ultimo_modulo": str(fila[1] or ""),
            "actualizado_en": ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None),
            "huella": huella,
        }
    return JSONResponse(
        content=datos,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
        },
    )


app.include_router(autenticacion.enrutador)
app.include_router(auth_creator.enrutador)
app.include_router(activos_fijos.enrutador)
app.include_router(usuarios.enrutador)
app.include_router(tasas.enrutador)
app.include_router(catalogo.enrutador)
app.include_router(logistica.enrutador)
app.include_router(logistica.enrutador_inventario)
app.include_router(auditoria_inventario.enrutador)
app.include_router(recepcion_compras.enrutador)
app.include_router(taller.enrutador)
app.include_router(recepcion_tecnica.enrutador)
app.include_router(lider_ventas.enrutador)
app.include_router(ventas.enrutador)
app.include_router(cotizador_expansiones.enrutador)
app.include_router(finanzas.enrutador)
app.include_router(cashea_conciliacion.enrutador)
app.include_router(liquidaciones_caja.enrutador)
app.include_router(operaciones.enrutador)
app.include_router(direccion_tesoreria.enrutador)
app.include_router(admin_finanzas.enrutador)
app.include_router(apertura_01_12.enrutador)
app.include_router(contabilidad_prestamos.enrutador)
app.include_router(contabilidad_prestamos.enrutador_contabilidad)
app.include_router(respaldo.enrutador)
app.include_router(nivelacion_01_12.enrutador)
app.include_router(preparacion_masiva.enrutador)
app.include_router(operaciones_rapidas.enrutador)
app.include_router(componentes_danados.enrutador)
app.include_router(garantias.enrutador)
app.include_router(tabulador_precios.enrutador)
app.include_router(nomina_export.enrutador)
app.include_router(compensaciones_cxc_cxp.enrutador)
app.include_router(egresos_recibo.enrutador)
app.include_router(subalmacenes.enrutador)
app.include_router(almacen_control.enrutador)
