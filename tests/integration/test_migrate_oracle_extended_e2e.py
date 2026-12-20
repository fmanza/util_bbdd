"""Migración hacia un Oracle con ``MAX_STRING_SIZE=EXTENDED`` (util_bbdd 9.2.0, L4; plan 2026-12-20-ola16-pendientes, I-2).

Con ``oracle_max_string_size=32767``, ``VARCHAR(5000)`` de MariaDB pasa a ``VARCHAR2(5000 CHAR)`` y ``VARBINARY(3000)`` a
``RAW(3000)`` (con ``4000`` serían ``CLOB`` y ``BLOB``); por encima de 32767 bytes, ``BLOB``. El DDL se aplica y los
datos de longitud máxima se leen iguales.

Necesita el Oracle opcional del banco (``docker-compose.bench-oracle-extended.yml``) y MariaDB::

    UTIL_BBDD_TEST_MARIADB_URL="mariadb+pymysql://usuario:clave@servidor:3306/basedatos" \\
    UTIL_BBDD_TEST_ORACLE_EXTENDED_URL="oracle+oracledb://usuario:clave@servidor:1521/?service_name=FREEPDB1" \\
    python -m pytest -m integration tests/integration/test_migrate_oracle_extended_e2e.py

Se salta si falta alguna de las dos. Usa los helpers de ``test_migrate_views_e2e`` con la URL de Oracle apuntando al
servidor ``EXTENDED`` solo durante el test.
"""

from __future__ import annotations

import os

from collections.abc import Iterator

import pytest

from sqlalchemy import text

from .test_migrate_views_e2e import (
    DST,
    SRC,
    MigrationPlanner,
    _create_namespace,
    _drop_namespace,
    _engine,
    _manager,
    _run,
    _source_schema,
)

EXTENDED_ENV = "UTIL_BBDD_TEST_ORACLE_EXTENDED_URL"
MISSING = [env for env in ("UTIL_BBDD_TEST_MARIADB_URL", EXTENDED_ENV) if not os.environ.get(env)]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(MISSING), reason=f"{', '.join(MISSING)} no definida(s)"),
]


@pytest.fixture
def extended_oracle(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("UTIL_BBDD_TEST_ORACLE_URL", os.environ[EXTENDED_ENV])
    _create_namespace("mariadb", SRC)
    _create_namespace("oracle", DST)
    try:
        yield
    finally:
        _drop_namespace("mariadb", SRC)
        _drop_namespace("oracle", DST)


@pytest.mark.usefixtures("extended_oracle")
def test_long_text_and_binary_stay_inline_with_extended() -> None:
    _run(
        "mariadb",
        SRC,
        ["CREATE TABLE zzvw_ty_ext (id INT PRIMARY KEY, v VARCHAR(5000), b VARBINARY(3000), big VARBINARY(33000))"],
    )
    manager = _manager("mariadb")
    try:
        plan = MigrationPlanner(source_engine="mariadb", target_engine="oracle", oracle_max_string_size=32767).plan(
            manager, _source_schema("mariadb")
        )
    finally:
        manager.close()

    table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_ext")
    columns = {c.original_name.lower(): c for c in table.columns}
    assert {k: c.target_type for k, c in columns.items() if k != "id"} == {
        "v": "VARCHAR2(5000 CHAR)",
        "b": "RAW(3000)",
        "big": "BLOB",
    }
    target = _manager("oracle", DST)
    try:
        plan.execute(target)
    finally:
        target.close()

    engine = _engine("oracle", DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name = q(table.name)
        ident, v, b = (q(columns[k].name) for k in ("id", "v", "b"))
        text_value, raw_value = "ñ" + "x" * 4999, bytes(range(256)) * 11 + bytes(184)
        with engine.connect() as conn:
            conn.execute(
                text(f"INSERT INTO {name} ({ident}, {v}, {b}) VALUES (1, :v, :b)"), {"v": text_value, "b": raw_value}
            )
            got = conn.execute(text(f"SELECT {v}, {b} FROM {name}")).one()
        assert (got[0], bytes(got[1])) == (text_value, raw_value)
    finally:
        engine.dispose()
