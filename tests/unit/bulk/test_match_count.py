"""Recuento de coincidencias por PK con una consulta por motor (U-13.1, util_bbdd_web G73)."""

from __future__ import annotations

import datetime
import decimal
import inspect

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sqlalchemy import Column, DateTime, Engine, Integer, MetaData, Numeric, String, Table, create_engine, insert
from sqlalchemy.dialects import mssql, oracle, postgresql
from sqlalchemy.types import CHAR, NVARCHAR, Float

from util_bbdd.bulk._execution import match_count
from util_bbdd.bulk._execution.match_count import (
    _count_mssql,
    _count_oracle,
    _count_postgresql,
    _fast_counter,
    _legacy_count,
    _oracle_collection_type,
    _pg_column_ok,
    count_pk_matches,
)
from util_bbdd.bulk.preview import count_matches


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    yield eng
    eng.dispose()


def _tables(engine: Engine) -> tuple[Table, Table]:
    metadata = MetaData()
    simple = Table("simple", metadata, Column("id", Integer, primary_key=True, autoincrement=False))
    composite = Table(
        "composite",
        metadata,
        Column("k1", Integer, primary_key=True, autoincrement=False),
        Column("k2", String(10), primary_key=True),
    )
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(simple), [{"id": i} for i in range(1, 1501)])
        conn.execute(insert(composite), [{"k1": i, "k2": f"x{i % 3}"} for i in range(1, 1501)])
    return simple, composite


def _legacy(engine: Engine, table: Table, keys: list[tuple[Any, ...]], pk: list[str]) -> int:
    unique = [key for key in dict.fromkeys(keys) if None not in key]
    with engine.connect() as conn:
        return _legacy_count(conn, table, [table.c[name] for name in pk], unique) if unique else 0


def test_signature_is_stable() -> None:
    """util_bbdd_web importa ``count_matches`` de ``util_bbdd.bulk.preview`` (R1 del AUDIT_PLAN de la ola 13)."""
    assert list(inspect.signature(count_matches).parameters) == ["engine", "table", "keys", "pk"]
    assert inspect.signature(count_matches).return_annotation in (int, "int")


def test_simple_pk_matches_legacy(engine: Engine) -> None:
    simple, _ = _tables(engine)
    keys = [(i,) for i in range(1000, 2600)] + [(1000,), (1001,), (None,)]

    assert count_matches(engine, simple, keys, ["id"]) == 501 == _legacy(engine, simple, keys, ["id"])


@pytest.mark.parametrize("batch", [7, 1000])
def test_composite_pk_uses_row_in_and_matches_legacy(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, batch: int
) -> None:
    _, composite = _tables(engine)
    monkeypatch.setattr(match_count, "ROW_IN_BATCH", batch)
    keys = [(i, f"x{i % 3}") for i in range(1200, 1700)]  # 301 existen
    keys += [(5, "x0"), (5, "x2"), (6, "x0"), (6, "x0"), (7, None), (None, "x1")]  # (5, x2) y (6, x0) existen

    expected = _legacy(engine, composite, keys, ["k1", "k2"])
    assert expected == 303
    assert count_pk_matches(engine, composite, keys, ["k1", "k2"]) == expected


def test_numpy_scalars_and_empty(engine: Engine) -> None:
    simple, composite = _tables(engine)

    assert count_matches(engine, simple, [(np.int64(3),), (np.int64(3),), (np.int32(4),)], ["id"]) == 2
    assert count_matches(engine, composite, [(np.int64(3), "x0")], ["k1", "k2"]) == 1
    assert count_matches(engine, simple, [], ["id"]) == 0
    assert count_matches(engine, simple, [(None,)], ["id"]) == 0


@pytest.mark.parametrize(
    ("dialect", "pk_size", "fast"),
    [
        ("postgresql", 1, "_count_postgresql"),
        ("postgresql", 2, "_count_postgresql"),
        ("mssql", 1, "_count_mssql"),
        ("mssql", 2, "_count_mssql"),
        ("mysql", 2, "_count_row_in"),
        ("mariadb", 2, "_count_row_in"),
        ("oracle", 2, None),  # el IN de filas es ~46 veces más lento en Oracle 23
        ("sqlite", 2, "_count_row_in"),
        ("mysql", 1, None),
        ("oracle", 1, "_count_oracle"),  # 8.1.0 (B2): colección SYS.ODCI*LIST
        ("hsqldb", 2, None),
    ],
)
def test_dispatch_by_dialect(dialect: str, pk_size: int, fast: str | None) -> None:
    counter, batch = _fast_counter(dialect, pk_size)

    assert (counter.__name__ if counter else None) == fast
    assert batch >= 1


@pytest.mark.parametrize(
    ("values", "column_type", "ok"),
    [
        ([1, 2], Integer(), True),
        (["1", "2"], Integer(), True),  # CSV leído como texto: CAST(text[] AS integer[])
        ([1.0, 2.5], Integer(), False),  # un float no debe redondearse a una clave entera
        ([1, "2"], Integer(), False),  # tipos mezclados
        ([decimal.Decimal("1.5")], Numeric(10, 2), True),
        ([1.5], Float(), True),
        (["a"], String(5), True),
        ([1], String(5), False),
        ([datetime.datetime(2026, 1, 1)], DateTime(), True),
        ([True], Integer(), False),
    ],
)
def test_pg_column_ok(values: list[Any], column_type: Any, ok: bool) -> None:
    assert _pg_column_ok(values, column_type) is ok


class _FakeConnection:
    """Conexión que guarda la sentencia y devuelve un recuento fijo."""

    def __init__(self, dialect: Any) -> None:
        self.dialect = dialect
        self.engine = None
        self.executed: list[tuple[str, dict[str, Any]]] = []

    def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
        self.executed.append((str(stmt), params or {}))
        return self

    def scalar_one(self) -> int:
        return 7


def _pg_table() -> Table:
    return Table(
        "t",
        MetaData(),
        Column("a", Integer, primary_key=True),
        Column("b", String(10), primary_key=True),
    )


def test_postgresql_sql_simple_and_composite() -> None:
    table = _pg_table()
    conn = _FakeConnection(postgresql.dialect())

    assert _count_postgresql(conn, table, [table.c.a], [(1,), (2,)]) == 7  # type: ignore[arg-type]
    sql, params = conn.executed[-1]
    assert "= ANY(CAST(:k0 AS INTEGER[]))" in sql and params == {"k0": [1, 2]}

    assert _count_postgresql(conn, table, [table.c.a, table.c.b], [(1, "x"), (2, "y")]) == 7  # type: ignore[arg-type]
    sql, params = conn.executed[-1]
    assert "unnest(CAST(:k0 AS INTEGER[]), CAST(:k1 AS VARCHAR[]))" in sql
    assert params == {"k0": [1, 2], "k1": ["x", "y"]}


def test_postgresql_falls_back_when_types_do_not_fit() -> None:
    table = _pg_table()
    conn = _FakeConnection(postgresql.dialect())

    assert _count_postgresql(conn, table, [table.c.a], [(1.5,)]) is None  # type: ignore[arg-type]
    assert conn.executed == []


def test_mssql_falls_back_without_touching_the_server_when_keys_do_not_fit() -> None:
    table = _pg_table()
    conn = _FakeConnection(mssql.dialect())

    assert _count_mssql(conn, table, [table.c.b], [("demasiado largo",)]) is None  # type: ignore[arg-type]
    assert conn.executed == []


def test_mssql_sql_composite(monkeypatch: pytest.MonkeyPatch) -> None:
    table = _pg_table()
    conn = _FakeConnection(mssql.dialect())
    monkeypatch.setattr(
        match_count.MSSQLOpenJsonDeleteStrategy, "_openjson_available", classmethod(lambda cls, connection: True)
    )

    assert _count_mssql(conn, table, [table.c.a, table.c.b], [(1, "x")]) == 7  # type: ignore[arg-type]
    sql, params = conn.executed[-1]
    assert "OPENJSON(:keys_json) WITH (a INTEGER '$[0]', b VARCHAR(10) '$[1]')" in sql
    assert params == {"keys_json": '[[1, "x"]]'}


# --- 8.1.0 (B2 del plan 2026-12-15 de util_bbdd_web): PK simple de Oracle con una colección SYS.ODCI*LIST ------------


@pytest.mark.parametrize(
    ("values", "column_type", "expected"),
    [
        ([1, 2, 10**37], Integer(), "SYS.ODCINUMBERLIST"),
        ([decimal.Decimal("1.5"), decimal.Decimal(2)], Numeric(10, 2), "SYS.ODCINUMBERLIST"),
        (["a", "b"], String(20), "SYS.ODCIVARCHAR2LIST"),
        (["ñ" * 2000], String(4000), "SYS.ODCIVARCHAR2LIST"),  # 4000 bytes justos
        (["ñ" * 2001], String(4000), None),  # más de 4000 bytes
        (["ñ" * 1000], CHAR(2000), "SYS.ODCIVARCHAR2LIST"),  # 2000 bytes: el máximo de un CHAR
        (["ñ" * 1001], CHAR(2000), None),
        (["1", "2"], Integer(), None),  # claves de un CSV en una PK numérica: vía de 7.1.0
        ([1.0, 2.0], Float(), None),
        ([1, 2], Float(), None),
        ([1, "2"], Integer(), None),
        ([True, False], Integer(), None),
        ([1, 2], String(10), None),
        (["a"], NVARCHAR(10), None),  # NVARCHAR2: la colección convertiría al juego de caracteres de la base
        ([datetime.datetime(2026, 1, 1)], DateTime(), None),
    ],
)
def test_oracle_collection_type(values: list[Any], column_type: Any, expected: str | None) -> None:
    assert _oracle_collection_type(Column("k", column_type), values) == expected


class _OracleConnection:
    """Conexión de SQLAlchemy de mentira: ``gettype`` del driver y ``execute`` que guarda SQL y parámetros."""

    def __init__(self, fail_gettype: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.created: list[tuple[str, list[Any]]] = []
        fail = fail_gettype
        created = self.created

        class _Type:
            def __init__(self, name: str) -> None:
                self.name = name

            def newobject(self, values: list[Any]) -> tuple[str, list[Any]]:
                created.append((self.name, values))
                return (self.name, values)

        class _Driver:
            def gettype(self, name: str) -> _Type:
                if fail:
                    raise RuntimeError("ORA-04043")
                return _Type(name)

        self.connection = type("Fairy", (), {"driver_connection": _Driver()})()
        self.dialect = oracle.dialect()

    def execute(self, statement: Any, params: dict[str, Any]) -> Any:
        self.calls.append((str(statement), params))
        return type("Result", (), {"scalar_one": staticmethod(lambda: 7)})()


def test_count_oracle_binds_one_collection() -> None:
    table = Table("t", MetaData(), Column("id", Integer, primary_key=True))
    conn = _OracleConnection()

    assert _count_oracle(conn, table, [table.c.id], [(1,), (2,)]) == 7  # type: ignore[arg-type]
    ((sql, params),) = conn.calls
    assert sql == "SELECT count(*) FROM t WHERE id IN (SELECT column_value FROM TABLE(:keys))"
    assert params == {"keys": ("SYS.ODCINUMBERLIST", [1, 2])}


def test_count_oracle_compares_char_keys_as_char() -> None:
    """Contra un ``VARCHAR2``, ``'ab'`` no coincide con ``'ab   '``: se contaban 0 filas (hasta 10.0.2)."""
    table = Table("t", MetaData(), Column("k", CHAR(5), primary_key=True))
    conn = _OracleConnection()

    assert _count_oracle(conn, table, [table.c.k], [("ab",), ("abc",)]) == 7  # type: ignore[arg-type]
    ((sql, _),) = conn.calls
    assert sql == "SELECT count(*) FROM t WHERE k IN (SELECT CAST(column_value AS CHAR(3 CHAR)) FROM TABLE(:keys))"


def test_count_oracle_falls_back_without_collection() -> None:
    table = Table("t", MetaData(), Column("id", Integer, primary_key=True))
    assert _count_oracle(_OracleConnection(fail_gettype=True), table, [table.c.id], [(1,)]) is None  # type: ignore[arg-type]
    conn = _OracleConnection()
    assert _count_oracle(conn, table, [table.c.id], [("1",)]) is None  # type: ignore[arg-type]
    assert conn.calls == [] and conn.created == []
