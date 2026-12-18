"""``estimate_row_counts`` contra servidores reales (L1.3 de la ola 15, 9.1.0).

Con ``UTIL_BBDD_TEST_<MOTOR>_URL`` (``source scripts/bench_env.example.sh`` con el banco): tras recoger estadísticas,
la estimación de una tabla de 250 filas es exacta en PostgreSQL, Oracle, SQL Server y MariaDB/MySQL (con tablas tan
pequeñas el muestreo lo recorre todo), y una tabla desconocida da ``None``.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator

import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd.metadata import estimate_row_counts

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

URL_ENV = {
    "postgresql": "UTIL_BBDD_TEST_POSTGRESQL_URL",
    "oracle": "UTIL_BBDD_TEST_ORACLE_URL",
    "mssql": "UTIL_BBDD_TEST_MSSQL_URL",
    "mariadb": "UTIL_BBDD_TEST_MARIADB_URL",
    "mysql": "UTIL_BBDD_TEST_MYSQL_URL",
}
ROWS = 250


@pytest.fixture(params=sorted(URL_ENV))
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    url = os.environ.get(URL_ENV[request.param])
    if not url:
        pytest.skip(f"sin {URL_ENV[request.param]}")
    eng = create_engine(url)
    yield eng
    eng.dispose()


def _gather_statistics(engine: Engine, table: str) -> None:
    name = engine.dialect.name
    with engine.begin() as conn:
        if name == "postgresql":
            conn.execute(text(f"ANALYZE {table}"))
        elif name == "oracle":
            conn.execute(text(f"BEGIN DBMS_STATS.GATHER_TABLE_STATS(USER, '{table.upper()}'); END;"))
        elif name in ("mariadb", "mysql"):
            conn.execute(text(f"ANALYZE TABLE {table}"))
        # SQL Server: sys.partitions.rows lo mantiene el motor


def test_estimate_after_statistics(engine: Engine) -> None:
    table = f"zz_util_bbdd_est_{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, v VARCHAR(10))"))
        conn.execute(text(f"INSERT INTO {table} (id, v) VALUES (:id, 'x')"), [{"id": i} for i in range(ROWS)])
    try:
        _gather_statistics(engine, table)

        estimates = estimate_row_counts(engine, None, [table, "zz_util_bbdd_no_existe"])

        assert estimates == {table: ROWS, "zz_util_bbdd_no_existe": None}
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE {table}"))
