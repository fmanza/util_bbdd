"""Modelo del límite por fila de MariaDB/MySQL frente al servidor real (9.3.0, sesión 2026-12-21-limite-fila-mariadb).

Genera tablas aleatorias (semilla fija) cerca de los dos límites: 65535 bytes por fila y la página de InnoDB. Comprueba
que ``fit_row_size`` predice lo mismo que ``CREATE TABLE`` (cabe si y solo si se crea) y que, con ``policy="fit"``, la
tabla ajustada se crea siempre que el plan no avise de ``TABLE_ROW_TOO_LARGE``. Un falso positivo del modelo cambiaría
el tipo de una tabla que hoy se crea bien.

Necesita el banco (las URLs no van en el repo)::

    UTIL_BBDD_TEST_MARIADB_URL="mariadb+pymysql://usuario:clave@servidor:3306/basedatos" \\
    UTIL_BBDD_TEST_MYSQL_URL="mysql+pymysql://usuario:clave@servidor:3306/basedatos" \\
    python -m pytest -m integration tests/integration/test_migrate_row_size_e2e.py

``basedatos`` tiene que ser una base de usuario: InnoDB no aplica el límite de página a las tablas de la base interna
``mysql``, y allí el modelo parecería equivocado.
"""

from __future__ import annotations

import copy
import os
import random

from collections.abc import Callable, Iterator

import pytest
import sqlalchemy as sa

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers._mariadb_row_size import PAGE_LIMIT, ROW_LIMIT, column_cost, fit_row_size

pytestmark = pytest.mark.integration

URLS = {"mariadb": "UTIL_BBDD_TEST_MARIADB_URL", "mysql": "UTIL_BBDD_TEST_MYSQL_URL"}
TABLE = "zz_row_size_e2e"
TRIALS = 40
SYSTEM_DATABASES = {"mysql", "sys", "information_schema", "performance_schema"}

_PAGE_TYPES: list[Callable[[random.Random], str]] = [
    lambda r: f"VARCHAR({r.randint(1, 70)})",
    lambda r: f"VARCHAR({r.randint(60, 300)})",
    lambda r: f"CHAR({r.randint(1, 255)})",
    lambda r: f"VARBINARY({r.randint(1, 300)})",
    lambda r: f"BINARY({r.randint(1, 64)})",
    lambda r: f"DECIMAL({r.randint(1, 38)},{r.randint(0, 1)})",
    lambda r: f"DATETIME({r.randint(0, 6)})",
    lambda r: r.choice(["INT", "BIGINT", "SMALLINT", "DOUBLE", "DATE", "TEXT", "BLOB", "JSON", "BIT(5)"]),
]
_ROW_TYPES: list[Callable[[random.Random], str]] = [
    lambda r: f"VARCHAR({r.randint(500, 9000)})",
    lambda r: f"VARBINARY({r.randint(500, 20000)})",
    lambda r: f"VARCHAR({r.randint(1, 255)})",
    lambda r: r.choice(["INT", "BIGINT", "TEXT", "LONGTEXT", "DATETIME(6)"]),
]


@pytest.fixture(params=sorted(URLS))
def family(request: pytest.FixtureRequest) -> Iterator[tuple[str, sa.Engine]]:
    url = os.environ.get(URLS[request.param])
    if not url:
        pytest.skip(f"{URLS[request.param]} no definida")
    database = sa.make_url(url).database or ""
    if database.lower() in SYSTEM_DATABASES:
        pytest.fail(f"{URLS[request.param]} apunta a la base interna '{database}': usa una base de datos de usuario")
    engine = sa.create_engine(url, isolation_level="AUTOCOMMIT")
    yield request.param, engine
    with engine.connect() as conn:
        conn.execute(sa.text(f"DROP TABLE IF EXISTS {TABLE}"))
    engine.dispose()


def _random_table(rng: random.Random, charset: str, mysql: bool) -> CanonicalTable:
    """Tabla que acaba cerca de uno de los dos límites (``PAGE_LIMIT`` o ``ROW_LIMIT``, ±3 %)."""
    by_page = rng.random() < 0.6
    pool, limit = (_PAGE_TYPES, PAGE_LIMIT) if by_page else (_ROW_TYPES, ROW_LIMIT)
    goal = limit * rng.uniform(0.97, 1.03)
    pk = rng.choice([None, "INT", "BIGINT"])
    columns = [CanonicalColumn("id", "id", "SRC", pk, False, None, "", 0)] if pk else []
    total = 0
    while total < goal and len(columns) < 1000:
        target = rng.choice(pool)(rng)
        column = CanonicalColumn(f"c{len(columns)}", f"c{len(columns)}", "SRC", target, rng.random() < 0.7, None, "",
                                 len(columns))  # fmt: skip
        columns.append(column)
        cost = column_cost(target, charset=charset, mysql=mysql)
        total += cost.page if by_page else cost.row
    return CanonicalTable(
        name=TABLE, original_name=TABLE, schema="S", columns=columns, primary_key=["id"] if pk else [], indexes=[],
        foreign_keys=[], comment="", warnings=[],
    )  # fmt: skip


def _create(engine: sa.Engine, table: CanonicalTable, charset: str) -> str | None:
    cols = [f"`{c.name}` {c.target_type}{'' if c.nullable else ' NOT NULL'}" for c in table.columns]
    if table.primary_key:
        cols.append(f"PRIMARY KEY (`{table.primary_key[0]}`)")
    with engine.connect() as conn:
        conn.execute(sa.text(f"DROP TABLE IF EXISTS {TABLE}"))
        try:
            conn.execute(sa.text(f"CREATE TABLE {TABLE} ({', '.join(cols)}) ENGINE=InnoDB DEFAULT CHARSET={charset}"))
            return None
        except sa.exc.DBAPIError as exc:
            return str(exc.orig)[:160]
        finally:
            conn.execute(sa.text(f"DROP TABLE IF EXISTS {TABLE}"))


def _too_large(table: CanonicalTable) -> bool:
    return any(w.code == "TABLE_ROW_TOO_LARGE" for w in table.warnings)


@pytest.mark.parametrize("charset", ["latin1", "utf8mb4"])
def test_model_matches_create_table(family: tuple[str, sa.Engine], charset: str) -> None:
    name, engine = family
    mysql = name == "mysql"
    rng = random.Random(f"{name}-{charset}-9.3.0")
    mismatches: list[str] = []
    created = refused = 0
    for trial in range(TRIALS):
        table = _random_table(rng, charset, mysql)
        warned = copy.deepcopy(table)
        fit_row_size([warned], charset=charset, mysql=mysql, storage_engine="InnoDB", policy="warn")
        error = _create(engine, table, charset)
        created += error is None
        refused += error is not None
        if _too_large(warned) != (error is not None):
            mismatches.append(f"#{trial}: modelo {'no cabe' if _too_large(warned) else 'cabe'}; servidor {error}")
            continue
        fitted = copy.deepcopy(table)
        fit_row_size([fitted], charset=charset, mysql=mysql, storage_engine="InnoDB", policy="fit")
        if not _too_large(fitted) and (error := _create(engine, fitted, charset)) is not None:
            mismatches.append(f"#{trial}: la tabla ajustada no se crea: {error}")
    assert not mismatches, "\n".join(mismatches)
    assert created and refused, f"las tablas no rodean el límite (creadas {created}, rechazadas {refused})"
