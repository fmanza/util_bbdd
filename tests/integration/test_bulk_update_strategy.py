"""Estrategia del UPDATE en la vista previa contra motores reales (U-13.2, util_bbdd_web G72).

Con el usuario del banco (``UTIL_BBDD_TEST_<MOTOR>_URL``), la vista previa dice ``staging``; con un usuario de prueba sin
el privilegio de la tabla temporal (PostgreSQL ``TEMP``, MySQL/MariaDB ``CREATE TEMPORARY TABLES``), ``row_by_row``, y
la carga real va fila a fila con el mismo resultado. El test crea el usuario (y en PostgreSQL una base de datos propia,
para revocar ``TEMP`` a ``PUBLIC`` sin tocar la del banco) y lo borra al terminar; necesita un usuario administrador:
el del banco en PostgreSQL (superusuario) y ``root`` (misma contraseña) en MySQL/MariaDB.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator

import pandas as pd
import pytest

from sqlalchemy import URL, Column, Engine, Integer, MetaData, String, Table, create_engine, select, text
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

ENGINES = ("postgresql", "mysql", "mariadb")
PASSWORD = "Zz_ubb_2026!"


def _url(key: str) -> URL:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{key.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{key.upper()}_URL")
    return make_url(raw)


def _frame() -> pd.DataFrame:
    return pd.DataFrame({"id": [1, 2, 3], "nombre": ["x", "y", "z"]})


def _table(name: str) -> Table:
    return Table(
        name,
        MetaData(),
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("nombre", String(20)),
    )


@pytest.fixture(params=ENGINES)
def setup(request: pytest.FixtureRequest) -> Iterator[tuple[Engine, Engine, Table]]:
    """``(engine del banco, engine sin privilegio, tabla con 3 filas)``; borra todo al terminar."""
    key: str = request.param
    url = _url(key)
    suffix = uuid.uuid4().hex[:8]
    user = f"zz_ubb_{suffix}"
    table = _table(f"zz_util_bbdd_it_{suffix}")
    if key == "postgresql":
        yield from _postgresql(url, user, table)
    else:
        yield from _mysql(url, user, table)


def _postgresql(url: URL, user: str, table: Table) -> Iterator[tuple[Engine, Engine, Table]]:
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    database = f"{user}_db"
    with admin.connect() as conn:
        conn.execute(text(f"CREATE ROLE \"{user}\" LOGIN PASSWORD '{PASSWORD}'"))
        conn.execute(text(f'CREATE DATABASE "{database}"'))
    owner = create_engine(url.set(database=database))
    limited = create_engine(url.set(username=user, password=PASSWORD, database=database))
    try:
        with owner.begin() as conn:
            conn.execute(text(f'REVOKE TEMP ON DATABASE "{database}" FROM PUBLIC'))
            table.create(conn)
            conn.execute(table.insert(), _frame().to_dict(orient="records"))
            conn.execute(text(f'GRANT SELECT, UPDATE ON "{table.name}" TO "{user}"'))
        yield owner, limited, table
    finally:
        limited.dispose()
        owner.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{user}"'))
        admin.dispose()


def _mysql(url: URL, user: str, table: Table) -> Iterator[tuple[Engine, Engine, Table]]:
    bench = create_engine(url)
    admin = create_engine(url.set(username="root"))
    limited = create_engine(url.set(username=user, password=PASSWORD))
    schema = url.database
    try:
        with bench.begin() as conn:
            table.create(conn)
            conn.execute(table.insert(), _frame().to_dict(orient="records"))
        with admin.begin() as conn:
            conn.execute(text(f"CREATE USER '{user}'@'%' IDENTIFIED BY '{PASSWORD}'"))
            conn.execute(text(f"GRANT SELECT, UPDATE ON `{schema}`.`{table.name}` TO '{user}'@'%'"))
        yield bench, limited, table
    finally:
        limited.dispose()
        with admin.begin() as conn:
            conn.execute(text(f"DROP USER IF EXISTS '{user}'@'%'"))
        admin.dispose()
        table.drop(bench, checkfirst=True)
        bench.dispose()


def test_preview_says_staging_with_privilege_and_row_by_row_without(setup: tuple[Engine, Engine, Table]) -> None:
    bench, limited, table = setup
    df = _frame().assign(nombre=["a", "b", "c"])

    granted = BulkCrud(bench).preview(df, table.name, operation="update", count_matches=False).update_strategy
    assert granted is not None
    assert (granted.kind, granted.reason, granted.verified) == ("staging", "BULK_UPDATE_STAGING_AVAILABLE", True)

    crud = BulkCrud(limited)
    denied = crud.preview(df, table.name, operation="update").update_strategy
    assert denied is not None
    assert (denied.kind, denied.reason) == ("row_by_row", "BULK_UPDATE_TEMP_PRIVILEGE_MISSING")

    crud.bulk_update_from_df(df, table.name, generar_sql=False)  # la carga real va fila a fila, sin error
    with bench.connect() as conn:
        assert [r[0] for r in conn.execute(select(table.c.nombre).order_by(table.c.id))] == ["a", "b", "c"]
