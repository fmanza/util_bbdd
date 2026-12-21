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
    ``VARCHAR(MAX)`` (la cadena de bits como texto desde D-5) y ``OID`` → ``BIGINT`` (antes DDL inválido, o desbordaba
    por encima de 2^31 - 1)."""
    source, target = pair
    _run(
        source, SRC, ["CREATE TABLE zzvw_ty_pgss (id INT PRIMARY KEY, c CHARACTER(5000), bv BIT VARYING(64008), o OID)"]
    )

    table, columns = _plan_table(source, target, "zzvw_ty_pgss")

    assert [columns[k].target_type for k in ("c", "bv", "o")] == ["NVARCHAR(MAX)", "VARCHAR(MAX)", "BIGINT"]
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


def _catalog_types(target: str, table: str) -> dict[str, tuple[str, int | None]]:
    """``{columna: (tipo, precisión fraccionaria)}`` de ``table`` según el catálogo del destino (en minúsculas)."""
    if target == "oracle":
        sql = (
            "SELECT LOWER(column_name), data_type, data_scale FROM all_tab_columns WHERE LOWER(table_name) = LOWER(:t)"
        )
    else:
        sql = (
            "SELECT LOWER(column_name), LOWER(data_type), datetime_precision FROM information_schema.columns "
            "WHERE LOWER(table_name) = LOWER(:t)"
        )
    engine = _engine(target, DST)
    try:
        with engine.connect() as conn:
            return {row[0]: (str(row[1]), row[2]) for row in conn.execute(text(sql), {"t": table})}
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("oracle", "postgresql")], indirect=True, ids=["oracle-postgresql"])
def test_oracle_local_time_zone_is_an_instant_in_postgresql(pair: tuple[str, str]) -> None:
    """C-2 y C-7b de R-0 (9.3.0): ``TIMESTAMP(3) WITH LOCAL TIME ZONE`` → ``TIMESTAMPTZ(3)`` (antes ``TIMESTAMP``, sin
    zona) y ``TIMESTAMP(3) WITH TIME ZONE`` → ``TIMESTAMPTZ(3)`` (antes con 6 fracciones)."""
    source, target = pair
    _run(
        source,
        SRC,
        [
            "CREATE TABLE zzvw_ty_ltz (id NUMBER(9) PRIMARY KEY, tlz TIMESTAMP(3) WITH LOCAL TIME ZONE, "
            "tz TIMESTAMP(3) WITH TIME ZONE)"
        ],
    )

    table, columns = _plan_table(source, target, "zzvw_ty_ltz")

    assert [columns[k].target_type for k in ("tlz", "tz")] == ["TIMESTAMPTZ(3)", "TIMESTAMPTZ(3)"]
    types = _catalog_types(target, table.name)
    assert types["tlz"] == types["tz"] == ("timestamp with time zone", 3)


@pytest.mark.parametrize("pair", [("postgresql", "mariadb")], indirect=True, ids=["postgresql-mariadb"])
def test_postgresql_fractions_reach_mariadb(pair: tuple[str, str]) -> None:
    """C-7b de R-0 (9.3.0): ``TIMESTAMP(3)`` → ``DATETIME(3)`` y ``TIME(2)`` → ``TIME(2)`` (antes 6 fracciones)."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_fsp (id INT PRIMARY KEY, ts TIMESTAMP(3), t TIME(2), t0 TIMESTAMP(0))"])

    table, columns = _plan_table(source, target, "zzvw_ty_fsp")

    assert [columns[k].target_type for k in ("ts", "t", "t0")] == ["DATETIME(3)", "TIME(2)", "DATETIME"]
    types = _catalog_types(target, table.name)
    assert (types["ts"], types["t"], types["t0"]) == (("datetime", 3), ("time", 2), ("datetime", 0))
    engine = _engine(target, DST)
    try:
        with engine.connect() as conn:
            conn.execute(text(f"INSERT INTO {table.name} (id, ts) VALUES (1, '2026-01-02 03:04:05.123')"))
            assert conn.execute(text(f"SELECT ts FROM {table.name}")).scalar_one().microsecond == 123000
    finally:
        engine.dispose()


@pytest.mark.parametrize("pair", [("mariadb", "sqlserver")], indirect=True, ids=["mariadb-sqlserver"])
def test_mariadb_fractions_reach_sqlserver(pair: tuple[str, str]) -> None:
    """C-7b de R-0 (9.3.0): ``DATETIME(3)`` → ``DATETIME2(3)`` y ``DATETIME`` → ``DATETIME2(0)`` (antes ``DATETIME2``,
    7 fracciones)."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_mfsp (id INT PRIMARY KEY, dt3 DATETIME(3), dt0 DATETIME)"])

    table, columns = _plan_table(source, target, "zzvw_ty_mfsp")

    assert [columns[k].target_type for k in ("dt3", "dt0")] == ["DATETIME2(3)", "DATETIME2(0)"]
    types = _catalog_types(target, table.name)
    assert (types["dt3"], types["dt0"]) == (("datetime2", 3), ("datetime2", 0))


@pytest.mark.parametrize("pair", [("sqlserver", "oracle")], indirect=True, ids=["sqlserver-oracle"])
def test_sqlserver_national_text_without_limit_is_nclob(pair: tuple[str, str]) -> None:
    """C-17 de R-0 (9.3.0): ``NVARCHAR(MAX)`` y ``NTEXT`` → ``NCLOB`` (antes ``CLOB``), como ``NVARCHAR(2001..4000)``."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_nclob (id INT PRIMARY KEY, nv NVARCHAR(MAX), nt NTEXT)"])

    table, columns = _plan_table(source, target, "zzvw_ty_nclob")

    assert [columns[k].target_type for k in ("nv", "nt")] == ["NCLOB", "NCLOB"]
    types = _catalog_types(target, table.name)
    assert (types["nv"][0], types["nt"][0]) == ("NCLOB", "NCLOB")
    value = "Año ñandú 漢字 " * 2000
    engine = _engine(target, DST)
    try:
        q = engine.dialect.identifier_preparer.quote
        name, ident, nv = q(table.name), q(columns["id"].name), q(columns["nv"].name)
        with engine.connect() as conn:
            conn.execute(text(f"INSERT INTO {name} ({ident}, {nv}) VALUES (1, :v)"), {"v": value})
            assert conn.execute(text(f"SELECT {nv} FROM {name}")).scalar_one() == value
    finally:
        engine.dispose()


COLLATION_CASES = [
    (target, charset, collation)
    for target in ("mariadb", "mysql")
    for charset, collation in (("utf8mb4", "utf8mb4_spanish_ci"), ("latin1", "latin1_spanish_ci"))
]


@pytest.mark.parametrize(
    ("target", "charset", "collation"), COLLATION_CASES, ids=[f"oracle-{t}-{c}" for t, c, _ in COLLATION_CASES]
)
def test_oracle_text_keeps_the_planner_collation(target: str, charset: str, collation: str) -> None:
    """Corrección F-1 (9.3.0): las columnas de texto de Oracle → MariaDB/MySQL tienen la collation del planificador.

    Un ``CHARACTER SET`` explícito sin ``COLLATE`` toma la collation por defecto del servidor (hasta 9.2.x, ``CLOB`` y
    los tipos nacionales). Con ``charset`` utf8mb4 todas heredan la de la tabla; con latin1, los nacionales siguen en
    utf8mb4 (con la collation por defecto de utf8mb4, D-2) y el resto toma la de la tabla.
    """
    source = "oracle"
    _create_namespace(source, SRC)
    _create_namespace(target, DST)
    try:
        _run(
            source,
            SRC,
            [
                "CREATE TABLE zzvw_ty_coll (id NUMBER(9) PRIMARY KEY, v VARCHAR2(20), cl CLOB, "
                "nv NVARCHAR2(20), nc NCHAR(2), ncl NCLOB)"
            ],
        )
        manager = _manager(source)
        try:
            plan = MigrationPlanner(
                source_engine=source, target_engine=target, charset=charset, collation=collation
            ).plan(manager, _source_schema(source))
        finally:
            manager.close()
        table = next(t for t in plan.tables if t.original_name.lower() == "zzvw_ty_coll")
        _execute(plan, target)
        engine = _engine(target, DST)
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT LOWER(column_name), character_set_name, collation_name FROM information_schema.columns "
                        "WHERE table_schema = DATABASE() AND table_name = :t AND character_set_name IS NOT NULL"
                    ),
                    {"t": table.name},
                ).all()
        finally:
            engine.dispose()
    finally:
        _drop_namespace(source, SRC)
        _drop_namespace(target, DST)

    got = {name: (cs, coll) for name, cs, coll in rows}
    national = {"nv", "nc", "ncl"}
    for name in ("v", "cl"):
        assert got[name] == (charset, collation), name
    for name in national:
        if charset == "utf8mb4":
            assert got[name] == (charset, collation), name
        else:
            assert got[name][0] == "utf8mb4", name


@pytest.mark.parametrize(
    "pair", [("postgresql", "mariadb"), ("postgresql", "mysql")], indirect=True, ids=["pg-mariadb", "pg-mysql"]
)
def test_postgresql_long_bit_varying_fits_mariadb(pair: tuple[str, str]) -> None:
    """D-5 (9.3.0): ``BIT VARYING(n)`` → la cadena de bits como texto: ``VARCHAR(n)`` o, si no cabe con el charset,
    ``LONGTEXT``. Antes ``VARBINARY(ceil(n/8))`` (``VARBINARY(75000)``, que MariaDB/MySQL rechazan con el error 1074;
    F-4 lo llevó a ``LONGBLOB``) y el volcado no podía llenarlo."""
    source, target = pair
    _run(source, SRC, ["CREATE TABLE zzvw_ty_bv (id INT PRIMARY KEY, b BIT VARYING(600000), s BIT VARYING(16))"])

    _table, columns = _plan_table(source, target, "zzvw_ty_bv")

    assert [columns[k].target_type for k in ("b", "s")] == ["LONGTEXT", "VARCHAR(16)"]
