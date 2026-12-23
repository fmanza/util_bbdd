"""Ejemplo: repasar en Excel un volcado y una migración antes de aplicarlos.

La vista previa del volcado se genera con dos SQLite temporales. El plan de migración necesita un motor de origen: se lee
de la URL de SQLAlchemy de UTIL_BBDD_EXAMPLE_URL, por ejemplo ``mysql+pymysql://reader:secret@mysql-host:3306/ventas``, y
el schema, de UTIL_BBDD_EXAMPLE_SCHEMA (``ventas`` por defecto). Sin la URL se omite esa parte.

Uso:
    python excel_plans.py
"""

import os
import tempfile

from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from util_bbdd import DumpOrchestrator, MigrationPlanner, SyncDatabaseManager
from util_bbdd.dump import DumpConfig, write_dump_plan_excel
from util_bbdd.migrate import write_plan_excel


def crear_bd(ruta: Path, *sentencias: str) -> Engine:
    """SQLite con las tablas dadas."""
    engine = create_engine(f"sqlite:///{ruta}")
    with engine.begin() as conn:
        for sentencia in sentencias:
            conn.execute(text(sentencia))
    return engine


def vista_previa_volcado(carpeta: Path) -> None:
    """Lo que haría el volcado, sin escribir en el destino."""
    origen = crear_bd(
        carpeta / "origen.db",
        "CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT, codigo_antiguo TEXT)",
        "CREATE TABLE pedidos (id INTEGER PRIMARY KEY, cliente_id INTEGER REFERENCES clientes(id))",
        "INSERT INTO clientes VALUES (1, 'Ana', 'A1'), (2, 'Luis', 'L2')",
    )
    destino = crear_bd(carpeta / "destino.db", "CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT)")
    plan = DumpOrchestrator(DumpConfig(source_engine=origen, target_engine=destino)).plan()

    # El plan no cuenta filas: se pasan aparte si se quieren ver
    with origen.connect() as conn:
        filas = {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in ("clientes", "pedidos")}
    informe = write_dump_plan_excel(plan, carpeta / "vista_previa.xlsx", source_rows=filas)
    print(f"Vista previa del volcado: {informe.name} ({len(plan.tables)} tablas, {len(plan.warnings)} avisos)")

    origen.dispose()
    destino.dispose()


def plan_migracion(url: str, schema: str, carpeta: Path) -> None:
    """Plan de MySQL a PostgreSQL en inglés."""
    partes = make_url(url)
    conn_params = {
        "host": partes.host,
        "port": partes.port,
        "user": partes.username,
        "password": partes.password,
        "database": partes.database,
    }
    with SyncDatabaseManager("mysql", conn_params) as origen:
        plan = MigrationPlanner(source_engine="mysql", target_engine="postgresql").plan(origen, schema)
    plan.emit_ddl()  # algunos avisos solo se descubren al emitir el DDL
    informe = write_plan_excel(plan, carpeta / "plan.xlsx", locale="en")
    print(f"Plan de migración: {informe.name} ({len(plan.tables)} tablas, {len(plan.warnings)} avisos)")


def main() -> None:
    with tempfile.TemporaryDirectory() as temporal:
        carpeta = Path(temporal)
        vista_previa_volcado(carpeta)
        url = os.environ.get("UTIL_BBDD_EXAMPLE_URL")
        if url:
            plan_migracion(url, os.environ.get("UTIL_BBDD_EXAMPLE_SCHEMA", "ventas"), carpeta)
        else:
            print("Plan de migración omitido: define UTIL_BBDD_EXAMPLE_URL con la URL del MySQL de origen")


if __name__ == "__main__":
    main()
