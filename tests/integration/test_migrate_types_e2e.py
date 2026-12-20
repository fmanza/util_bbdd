"""Tipos de la migración DDL contra motores reales (ola 15, util_bbdd 9.1.0).

- ``test_oracle_integer_numbers_are_exact``: TY-02. ``INTEGER`` y ``NUMBER(*,0)`` de Oracle llegan al extractor con
  precisión nula y escala 0 y pasan a un decimal exacto de 38 dígitos; la PK ``NUMBER`` sin precisión pasa a ``BIGINT``.
  El destino guarda ``2**53 + 1`` sin redondear.
- ``test_mariadb_tinyint_keeps_negative_values``: ``TINYINT`` de MariaDB pasa a ``SMALLINT`` en SQL Server y admite
  ``-128`` (``TINYINT`` de SQL Server es 0–255).
- ``test_text_to_oracle_counts_characters``: TY-04. ``VARCHAR(5)`` de PostgreSQL pasa a ``VARCHAR2(5 CHAR)`` y admite
  ``ñáéíó`` (10 bytes en ``AL32UTF8``).

Usa las conexiones, los espacios de nombres y la limpieza (``ZZVW*`` en Oracle) de ``test_migrate_views_e2e``.
"""

from __future__ import annotations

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


@pytest.mark.parametrize("pair", [("mariadb", "postgresql")], indirect=True, ids=["mariadb-postgresql"])
def test_mariadb_enum_with_check_rejects_other_values(pair: tuple[str, str]) -> None:
    """9.2.0 (L5): ``ENUM`` con la alternativa ``VARCHAR(n) CHECK`` restringe la columna a sus valores."""
    from sqlalchemy.exc import IntegrityError

    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_enum (id INT PRIMARY KEY, e ENUM('a', 'b''c'))"])
    manager = _manager(source)
    try:
        plan = MigrationPlanner(
            source_engine=source, target_engine=target, pg_schema=DST, type_overrides={"ENUM": "VARCHAR(n) CHECK"}
        ).plan(manager, _source_schema(source))
    finally:
        manager.close()

    table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_enum")
    column = next(c for c in table.columns if c.original_name.lower() == "e")
    assert (column.target_type, column.check_values) == ("VARCHAR(3)", ["a", "b'c"])
    _execute(plan, target)
    engine = _engine(target, DST)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO zzvw_ty_enum (id, e) VALUES (1, 'b''c')"))
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("INSERT INTO zzvw_ty_enum (id, e) VALUES (2, 'z')"))
    finally:
        engine.dispose()
