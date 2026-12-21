"""Índice de la PK en Oracle 11 y 12+ (sesión 2026-12-21-oracle11-bulk, C-2).

Oracle 11 deja ``all_constraints.index_owner`` a ``NULL``. Antes de 9.3.0 el índice de la PK salía también como índice
único suelto en ``facts.unique_indexes`` (``bulk`` con ``disable_indexes="all"`` lo saltaba) y sin la marca ``primary``
en el catálogo (``migrate`` lo copiaba como índice único; ``doc`` lo mostraba como normal). Pasa en cualquier Oracle::

    UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://usuario:clave@servidor:1521/?service_name=FREEPDB1" \\
    python -m pytest -m integration tests/integration/test_oracle_index_owner_e2e.py
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator

import pytest
import sqlalchemy as sa

from util_bbdd.metadata import Kind, facts
from util_bbdd.metadata.source import CatalogSource

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get("UTIL_BBDD_TEST_ORACLE_URL"), reason="UTIL_BBDD_TEST_ORACLE_URL no definida"),
]


@pytest.fixture
def table() -> Iterator[tuple[sa.Engine, str]]:
    engine = sa.create_engine(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
    name = f"ZZ_IOWN_{uuid.uuid4().hex[:8].upper()}"
    with engine.begin() as conn:
        conn.execute(sa.text(f"CREATE TABLE {name} (id NUMBER PRIMARY KEY, code VARCHAR2(20) UNIQUE, a NUMBER)"))
        conn.execute(sa.text(f"CREATE UNIQUE INDEX UX_{name} ON {name} (a)"))
    try:
        yield engine, name
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f"DROP TABLE {name} PURGE"))
        engine.dispose()


def test_pk_and_unique_indexes_are_not_listed_as_loose_unique_indexes(table: tuple[sa.Engine, str]) -> None:
    engine, name = table
    with engine.connect() as conn:
        found = facts.unique_indexes(conn, None, name)
    kinds = sorted((fact.kind, fact.columns) for fact in found)
    assert kinds == [("pk", ("ID",)), ("unique_constraint", ("CODE",)), ("unique_index", ("A",))]


def test_catalog_marks_the_pk_index(table: tuple[sa.Engine, str]) -> None:
    engine, name = table
    with engine.connect() as conn:
        schema = conn.execute(sa.text("SELECT USER FROM DUAL")).scalar()
    snapshot = CatalogSource.from_engine(engine).snapshot(schema, kinds=(Kind.TABLES, Kind.INDEXES))
    primary = {index.columns: index.primary for index in snapshot.indexes(name)}
    assert primary == {("ID",): True, ("CODE",): False, ("A",): False}
