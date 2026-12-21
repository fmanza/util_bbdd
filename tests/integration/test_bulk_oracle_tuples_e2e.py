"""INSERT de Oracle con tuplas posicionales contra un servidor real (P-09, B-3 de la ola 16).

Con ``UTIL_BBDD_TEST_ORACLE_URL`` (``oracle+oracledb``): el INSERT por defecto (``OracleTuplesInsertStrategy``) deja la
tabla igual, valor a valor y tipo a tipo, que el ``executemany`` de SQLAlchemy (``insert_via_tuples_oracle=False``) con
``NUMBER(10,2)`` y ``float`` en el límite del redondeo, ``NUMBER(12,6)`` con ``Decimal``, ``NUMBER(1)`` con booleanos,
``CHAR``, ``NVARCHAR2`` con ñ y €, ``RAW``, ``DATE``, ``TIMESTAMP(6)``, ``BINARY_DOUBLE`` y nulos. Una tabla con ``CLOB``
va por la vía de hoy. Con ``on_error="isolate"`` se apartan con ``batcherrors`` las filas con PK duplicada y con un
valor demasiado largo (ORA-12899), en un envío por lote.

    UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://usuario:clave@servidor:1521/?service_name=FREEPDB1" \\
        python -m pytest tests/integration/test_bulk_oracle_tuples_e2e.py
"""

from __future__ import annotations

import csv
import datetime
import decimal
import os
import uuid

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.insert_strategies import OracleTuplesInsertStrategy
from util_bbdd.bulk.options import BatchOptions, ExecutionOptions, RejectOptions

URL_ENV = "UTIL_BBDD_TEST_ORACLE_URL"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.cross_db,
    pytest.mark.skipif(not os.environ.get(URL_ENV), reason=f"{URL_ENV} no definida"),
]

_N = 3000
_FLOATS = [2.675, 0.1 + 0.2, 1.005, -0.125, 1e-7, 12345678.995]

_WIDE = (
    "CREATE TABLE {name} (id NUMBER(10) PRIMARY KEY, n102 NUMBER(10,2), dec NUMBER(12,6), flag NUMBER(1), "
    "ch CHAR(3), nv NVARCHAR2(40), rw RAW(10), dt DATE, ts TIMESTAMP(6), bd BINARY_DOUBLE)"
)
_CLOB = "CREATE TABLE {name} (id NUMBER(10) PRIMARY KEY, txt CLOB, nv NVARCHAR2(40))"
_SHORT = "CREATE TABLE {name} (id NUMBER(10) PRIMARY KEY, code VARCHAR2(5))"


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = create_engine(make_url(os.environ[URL_ENV]).set(drivername="oracle+oracledb"))
    yield eng
    eng.dispose()


@pytest.fixture
def tables(engine: Engine) -> Iterator[list[str]]:
    created: list[str] = []
    yield created
    with engine.begin() as conn:
        for name in created:
            conn.exec_driver_sql(
                f"BEGIN EXECUTE IMMEDIATE 'DROP TABLE {name} PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;"
            )


def _create(engine: Engine, tables: list[str], ddl: str) -> str:
    name = f"zz_p09_{uuid.uuid4().hex[:10]}"
    with engine.begin() as conn:
        conn.exec_driver_sql(ddl.format(name=name))
    tables.append(name)
    return name


def _wide_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": range(1, _N + 1),
            "n102": [_FLOATS[i % len(_FLOATS)] if i % 9 else None for i in range(_N)],
            "dec": [decimal.Decimal("123.456789") if i % 5 else None for i in range(_N)],
            "flag": [bool(i % 2) if i % 7 else None for i in range(_N)],
            "ch": [("ab" if i % 3 else None) for i in range(_N)],
            "nv": [f"ñandú {i} €" if i % 4 else None for i in range(_N)],
            "rw": [bytes([i % 256, 0, 255]) if i % 6 else None for i in range(_N)],
            "dt": [datetime.date(2026, 1, 1 + i % 28) if i % 8 else None for i in range(_N)],
            "ts": [datetime.datetime(2026, 1, 1, 12, 30, 15, 123456) if i % 10 else None for i in range(_N)],
            "bd": [1.5 + i if i % 3 else None for i in range(_N)],
        }
    )


def _rows(engine: Engine, name: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.exec_driver_sql(f"SELECT * FROM {name} ORDER BY id")]


def _load(engine: Engine, name: str, df: pd.DataFrame, *, tuples: bool, calls: list[int] | None = None) -> None:
    crud = BulkCrud(
        engine,
        batch=BatchOptions(chunk_size=1000),
        execution=ExecutionOptions(insert_via_tuples_oracle=tuples),
    )
    strategy = crud._batch_statement_executor.insert_strategy
    assert isinstance(strategy, OracleTuplesInsertStrategy) is tuples
    if calls is not None and isinstance(strategy, OracleTuplesInsertStrategy):
        original = strategy._executemany

        def counted(*args: Any) -> None:
            calls.append(len(args[2]))
            original(*args)

        strategy._executemany = counted  # type: ignore[method-assign]
    crud.bulk_insert_from_df(df, name, generar_sql=False)


def _assert_same(base: list[tuple[Any, ...]], tup: list[tuple[Any, ...]], expected: int) -> None:
    assert len(base) == len(tup) == expected
    assert base == tup
    assert [[type(v) for v in row] for row in base] == [[type(v) for v in row] for row in tup]


def test_wide_table_is_identical_to_sqlalchemy_executemany(engine: Engine, tables: list[str]) -> None:
    df = _wide_frame()
    base, tup = _create(engine, tables, _WIDE), _create(engine, tables, _WIDE)
    calls: list[int] = []

    _load(engine, base, df, tuples=False)
    _load(engine, tup, df, tuples=True, calls=calls)

    assert calls == [1000, 1000, 1000]  # los tres lotes por tuplas
    _assert_same(_rows(engine, base), _rows(engine, tup), _N)


def test_clob_tables_keep_the_current_path(engine: Engine, tables: list[str]) -> None:
    df = pd.DataFrame({"id": range(1, 301), "txt": ["x" * (5000 + i) for i in range(300)], "nv": ["é"] * 300})
    base, tup = _create(engine, tables, _CLOB), _create(engine, tables, _CLOB)
    calls: list[int] = []

    _load(engine, base, df, tuples=False)
    _load(engine, tup, df, tuples=True, calls=calls)

    assert calls == []
    with engine.connect() as conn:
        read = [
            tuple(row) for row in conn.exec_driver_sql(f"SELECT id, TO_CHAR(DBMS_LOB.GETLENGTH(txt)), nv FROM {tup}")
        ]
    assert sorted(read) == sorted((i, str(5000 + i - 1), "é") for i in range(1, 301))
    assert len(_rows(engine, base)) == 300


def test_isolate_sets_aside_duplicates_and_too_long_values_with_batcherrors(
    engine: Engine, tables: list[str], tmp_path: Path
) -> None:
    name = _create(engine, tables, _SHORT)
    df = pd.DataFrame({"id": [1, 2, 2, 3, 4, 5], "code": ["a", "b", "dup", "toolong", "c", None]})
    rejects = tmp_path / "rechazos.csv"
    crud = BulkCrud(engine, rejects=RejectOptions(on_error="isolate", csv_path=rejects))
    assert isinstance(crud._batch_statement_executor.insert_strategy, OracleTuplesInsertStrategy)
    sends: list[int] = []
    original = OracleTuplesInsertStrategy._executemany

    def counted(*args: Any) -> None:
        sends.append(len(args[2]))
        original(*args)

    crud._batch_statement_executor.insert_strategy._executemany = counted  # type: ignore[attr-defined]

    crud.bulk_insert_from_df(df, name, generar_sql=False)

    assert sends == [6]  # un envío con batcherrors, sin bisección
    assert _rows(engine, name) == [(1, "a"), (2, "b"), (4, "c"), (5, None)]
    with rejects.open(encoding="utf-8") as handle:
        errors = list(csv.DictReader(handle, delimiter="\t"))
    assert len(errors) == 2
    text = " ".join(" ".join(str(v) for v in row.values()) for row in errors)
    assert "ORA-00001" in text and "ORA-12899" in text
