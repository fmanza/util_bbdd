"""Tipos de la migración DDL contra motores reales (ola 15, util_bbdd 9.1.0).

- ``test_oracle_integer_numbers_are_exact``: TY-02. ``INTEGER`` y ``NUMBER(*,0)`` de Oracle llegan al extractor con
  precisión nula y escala 0 y pasan a un decimal exacto de 38 dígitos; la PK ``NUMBER`` sin precisión pasa a ``BIGINT``.
  El destino guarda ``2**53 + 1`` sin redondear.
- ``test_mariadb_tinyint_keeps_negative_values``: ``TINYINT`` de MariaDB pasa a ``SMALLINT`` en SQL Server y admite
  ``-128`` (``TINYINT`` de SQL Server es 0–255).
- ``test_text_to_oracle_counts_characters``: TY-04. ``VARCHAR(5)`` de PostgreSQL pasa a ``VARCHAR2(5 CHAR)`` y admite
  ``ñáéíó`` (10 bytes en ``AL32UTF8``).
- ``test_mariadb_enum_with_check_rejects_other_values``: L5 (9.2.0). ``ENUM`` de MariaDB con la alternativa con
  ``CHECK`` de PostgreSQL, SQL Server y Oracle solo admite sus valores (con comilla y con coma).

Usa las conexiones, los espacios de nombres y la limpieza (``ZZVW*`` en Oracle) de ``test_migrate_views_e2e``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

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
    pytestmark,  # noqa: F401  (integration + skip sin URLs)
)

BIG = 2**53 + 1


@pytest.fixture
def pair(request: pytest.FixtureRequest) -> Iterator[tuple[str, str]]:
    source, target = request.param
    _create_namespace(source, SRC)
    _create_namespace(target, DST)
    try:
        yield source, target
    finally:
        _drop_namespace(source, SRC)
        _drop_namespace(target, DST)


def _plan(source: str, target: str) -> object:
    manager = _manager(source)
    try:
        return MigrationPlanner(
            source_engine=source, target_engine=target, pg_schema=DST if target == "postgresql" else None
        ).plan(manager, _source_schema(source))
    finally:
        manager.close()


def _execute(plan: object, target: str) -> None:
    manager = _manager(target, DST)
    try:
        plan.execute(manager)  # type: ignore[attr-defined]
    finally:
        manager.close()


ORACLE_PAIRS = [("oracle", t) for t in ("postgresql", "sqlserver", "mariadb")]
EXACT = {"postgresql": "NUMERIC(38,0)", "sqlserver": "NUMERIC(38,0)", "mariadb": "DECIMAL(38,0)"}


@pytest.mark.parametrize("pair", ORACLE_PAIRS, indirect=True, ids=[f"{s}-{t}" for s, t in ORACLE_PAIRS])
def test_oracle_integer_numbers_are_exact(pair: tuple[str, str]) -> None:
    source, target = pair
    _run(
        source,
        SRC,
        ["CREATE TABLE zzvw_ty_num (id NUMBER PRIMARY KEY, n_int INTEGER, n_star NUMBER(*,0), n_free NUMBER)"],
    )

    plan = _plan(source, target)

    table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_num")  # type: ignore[attr-defined]
    columns = {c.original_name.lower(): c for c in table.columns}
    assert columns["id"].target_type == "BIGINT"
    assert columns["n_int"].target_type == EXACT[target]
    assert columns["n_star"].target_type == EXACT[target]
    assert columns["n_free"].target_type != EXACT[target]  # NUMBER sin restricción: sigue number_fallback
    _execute(plan, target)
    engine = _engine(target, DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name, n_int, n_star = q(table.name), q(columns["n_int"].name), q(columns["n_star"].name)
        with engine.connect() as conn:
            conn.execute(text(f"INSERT INTO {name} ({n_int}, {n_star}) VALUES ({BIG}, {BIG})"))
            got = conn.execute(text(f"SELECT {n_int}, {n_star} FROM {name}")).one()
        assert [int(v) for v in got] == [BIG, BIG]
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("mariadb", "sqlserver")], indirect=True, ids=["mariadb-sqlserver"])
def test_mariadb_tinyint_keeps_negative_values(pair: tuple[str, str]) -> None:
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_tiny (id INT PRIMARY KEY, t TINYINT)"])

    plan = _plan(source, target)

    table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_tiny")  # type: ignore[attr-defined]
    assert {c.original_name.lower(): c.target_type for c in table.columns}["t"] == "SMALLINT"
    _execute(plan, target)
    engine = _engine(target, DST)
    try:
        with engine.connect() as conn:
            conn.execute(text("INSERT INTO zzvw_ty_tiny (id, t) VALUES (1, -128)"))
            assert conn.execute(text("SELECT t FROM zzvw_ty_tiny")).scalar_one() == -128
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("postgresql", "oracle")], indirect=True, ids=["postgresql-oracle"])
def test_text_to_oracle_counts_characters(pair: tuple[str, str]) -> None:
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_txt (id INT PRIMARY KEY, v VARCHAR(5))"])

    plan = _plan(source, target)

    table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_txt")  # type: ignore[attr-defined]
    assert {c.original_name.lower(): c.target_type for c in table.columns}["v"] == "VARCHAR2(5 CHAR)"
    _execute(plan, target)
    engine = _engine(target, DST)
    try:
        with engine.connect() as conn:
            conn.execute(text("INSERT INTO zzvw_ty_txt (id, v) VALUES (1, :v)"), {"v": "ñáéíó"})
            assert conn.execute(text("SELECT v FROM zzvw_ty_txt")).scalar_one() == "ñáéíó"
    finally:
        engine.dispose()


ENUM_PAIRS = [("mariadb", t) for t in ("postgresql", "sqlserver", "oracle")]
ENUM_CHECK = {
    "postgresql": ("VARCHAR(n) CHECK", "VARCHAR(3)"),
    "sqlserver": ("NVARCHAR(n) CHECK", "NVARCHAR(3)"),
    "oracle": ("VARCHAR2(n CHAR) CHECK", "VARCHAR2(3 CHAR)"),
}


@pytest.mark.parametrize("pair", ENUM_PAIRS, indirect=True, ids=[f"{s}-{t}" for s, t in ENUM_PAIRS])
def test_mariadb_enum_with_check_rejects_other_values(pair: tuple[str, str]) -> None:
    """9.2.0 (L5): ``ENUM`` con la alternativa con ``CHECK`` de cada destino restringe la columna a sus valores.

    Valores con comilla y con coma: el emitter los escribe como literales escapados dentro de ``IN (...)``.
    """
    from sqlalchemy.exc import IntegrityError

    source, target = pair
    choice, expected_type = ENUM_CHECK[target]
    _run(source, SRC, ["CREATE TABLE zzvw_ty_enum (id INT PRIMARY KEY, e ENUM('a', 'b''c', 'x,y'))"])
    manager = _manager(source)
    try:
        plan = MigrationPlanner(
            source_engine=source,
            target_engine=target,
            pg_schema=DST if target == "postgresql" else None,
            type_overrides={"ENUM": choice},
        ).plan(manager, _source_schema(source))
    finally:
        manager.close()

    table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_enum")
    column = next(c for c in table.columns if c.original_name.lower() == "e")
    assert (column.target_type, column.check_values) == (expected_type, ["a", "b'c", "x,y"])
    _execute(plan, target)
    engine = _engine(target, DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name, ident, col = (
            q(table.name),
            q(next(c.name for c in table.columns if c.original_name.lower() == "id")),
            q(column.name),
        )
        insert = text(f"INSERT INTO {name} ({ident}, {col}) VALUES (:id, :e)")
        with engine.connect() as conn:
            conn.execute(insert, [{"id": 1, "e": "b'c"}, {"id": 2, "e": "x,y"}])
            assert sorted(conn.execute(text(f"SELECT {col} FROM {name}")).scalars()) == ["b'c", "x,y"]
        for bad in ("z", "x"):
            with pytest.raises(IntegrityError), engine.connect() as conn:
                conn.execute(insert, {"id": 3, "e": bad})
    finally:
        engine.dispose()


def _plan_table(source: str, target: str, name: str) -> tuple[Any, dict[str, Any]]:
    """Planifica, ejecuta el DDL en el destino y devuelve la tabla ``name`` con sus columnas por nombre de origen."""
    plan = _plan(source, target)
    table = next(t for t in plan.tables if t.original_name.lower() == name)  # type: ignore[attr-defined]
    _execute(plan, target)
    return table, {c.original_name.lower(): c for c in table.columns}


@pytest.mark.parametrize("pair", [("oracle", "sqlserver")], indirect=True, ids=["oracle-sqlserver"])
def test_oracle_small_number_keeps_negative_values(pair: tuple[str, str]) -> None:
    """C-5 de R-0 (9.3.0): ``NUMBER(2,0)`` pasa a ``SMALLINT`` (``TINYINT`` es 0–255 y rechazaba los negativos)."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_n2 (id NUMBER(9) PRIMARY KEY, n NUMBER(2,0))"])

    table, columns = _plan_table(source, target, "zzvw_ty_n2")

    assert columns["n"].target_type == "SMALLINT"
    engine = _engine(target, DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name, n = q(table.name), q(columns["n"].name)  # la PK entera pasa a IDENTITY: no se inserta
        with engine.connect() as conn:
            conn.execute(text(f"INSERT INTO {name} ({n}) VALUES (-99)"))
            assert conn.execute(text(f"SELECT {n} FROM {name}")).scalar_one() == -99
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("sqlserver", "mariadb")], indirect=True, ids=["sqlserver-mariadb"])
def test_sqlserver_to_mariadb_keeps_milliseconds_and_long_fixed_types(pair: tuple[str, str]) -> None:
    """C-6 y § 3.3 de R-0 (9.3.0): ``DATETIME`` → ``DATETIME(3)``; ``CHAR(1500)``/``BINARY(300)`` → ``VARCHAR``/
    ``VARBINARY`` (MariaDB admite hasta 255 en ``CHAR`` y ``BINARY``: antes el DDL fallaba)."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_ss (id INT PRIMARY KEY, dt DATETIME, c CHAR(1500), b BINARY(300))"])

    table, columns = _plan_table(source, target, "zzvw_ty_ss")

    assert [columns[k].target_type for k in ("dt", "c", "b")] == ["DATETIME(3)", "VARCHAR(1500)", "VARBINARY(300)"]
    engine = _engine(target, DST)
    try:
        with engine.connect() as conn:
            conn.execute(text("INSERT INTO zzvw_ty_ss (id, dt) VALUES (1, '2026-01-02 03:04:05.997')"))
            assert conn.execute(text("SELECT dt FROM zzvw_ty_ss")).scalar_one().microsecond == 997000
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("postgresql", "mariadb")], indirect=True, ids=["postgresql-mariadb"])
def test_postgresql_long_text_fits_mariadb(pair: tuple[str, str]) -> None:
    """C-9 y § 3.3 de R-0 (9.3.0): ``VARCHAR(20000)`` → ``LONGTEXT`` (16383 en utf8mb4) y ``CHAR(300)`` →
    ``VARCHAR(300)``; antes la tabla no se creaba (error 1074)."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_pgtxt (id INT PRIMARY KEY, v VARCHAR(20000), c CHAR(300))"])

    table, columns = _plan_table(source, target, "zzvw_ty_pgtxt")

    assert [columns[k].target_type for k in ("v", "c")] == ["LONGTEXT", "VARCHAR(300)"]
    engine = _engine(target, DST)
    try:
        with engine.connect() as conn:
            conn.execute(text("INSERT INTO zzvw_ty_pgtxt (id, v) VALUES (1, :v)"), {"v": "ñ" * 20000})
            assert len(conn.execute(text("SELECT v FROM zzvw_ty_pgtxt")).scalar_one()) == 20000
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("postgresql", "sqlserver")], indirect=True, ids=["postgresql-sqlserver"])
def test_postgresql_long_types_fit_sqlserver(pair: tuple[str, str]) -> None:
    """C-10 y § 3.3 de R-0 (9.3.0): ``CHARACTER(5000)`` → ``NVARCHAR(MAX)``, ``BIT VARYING(64008)`` →
    ``VARBINARY(MAX)`` y ``OID`` → ``BIGINT`` (antes DDL inválido, o desbordaba por encima de 2^31 - 1)."""
    source, target = pair
    _run(
        source, SRC, ["CREATE TABLE zzvw_ty_pgss (id INT PRIMARY KEY, c CHARACTER(5000), bv BIT VARYING(64008), o OID)"]
    )

    table, columns = _plan_table(source, target, "zzvw_ty_pgss")

    assert [columns[k].target_type for k in ("c", "bv", "o")] == ["NVARCHAR(MAX)", "VARBINARY(MAX)", "BIGINT"]
    engine = _engine(target, DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name, ident, o = q(table.name), q(columns["id"].name), q(columns["o"].name)
        with engine.connect() as conn:
            conn.execute(text(f"INSERT INTO {name} ({ident}, {o}) VALUES (1, 4294967295)"))
            assert conn.execute(text(f"SELECT {o} FROM {name}")).scalar_one() == 4294967295
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("sqlserver", "oracle")], indirect=True, ids=["sqlserver-oracle"])
def test_sqlserver_datetime2_keeps_seven_digits_in_oracle(pair: tuple[str, str]) -> None:
    """C-7 de R-0 (9.3.0): ``DATETIME2(7)`` → ``TIMESTAMP(7)``; ``TIMESTAMP`` (6) truncaba el 7.º dígito."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_dt7 (id INT PRIMARY KEY, dt DATETIME2(7))"])

    table, columns = _plan_table(source, target, "zzvw_ty_dt7")

    assert columns["dt"].target_type == "TIMESTAMP(7)"
    engine = _engine(target, DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name, ident, dt = q(table.name), q(columns["id"].name), q(columns["dt"].name)
        with engine.connect() as conn:
            conn.execute(
                text(f"INSERT INTO {name} ({ident}, {dt}) VALUES (1, TIMESTAMP '2026-01-02 03:04:05.1234567')")
            )
            assert conn.execute(text(f"SELECT TO_CHAR({dt}, 'FF7') FROM {name}")).scalar_one() == "1234567"
    finally:
        engine.dispose()
