"""UPDATE, DELETE y recuento de ``preview`` tocan solo la fila de la clave pedida (BK-01, BK-04, BK-16 y BK-17, 10.1.0).

Cada motor convierte a su manera una clave que no es del tipo de la PK: recortaba el texto, redondeaba los decimales o
comparaba como números dos textos distintos, y cambiaba filas que nadie había pedido.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid

from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import CHAR, Column, Engine, Integer, MetaData, Numeric, String, Table, create_engine, select

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk.options import ExecutionOptions
from util_bbdd.bulk.preview import count_matches

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

ENGINES = ("postgresql", "mysql", "mariadb", "mssql", "oracle")
#: Motores y drivers que guardan un ``float`` entero sin ``.0`` en una columna de texto.
PLAIN_FLOAT = frozenset({"mysql", "mariadb", "oracle", "mssqlpython"})

MakeTable = Callable[..., Table]


@pytest.fixture(params=ENGINES)
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{request.param.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{request.param.upper()}_URL")
    current = create_engine(raw)
    yield current
    current.dispose()


@pytest.fixture
def make_table(engine: Engine) -> Iterator[MakeTable]:
    created: list[Table] = []

    def build(column_type: Any, keys: list[Any], composite: bool = False, text_length: int = 9) -> Table:
        table = Table(
            f"zz_key_{uuid.uuid4().hex[:8]}",
            MetaData(),
            Column("k", column_type, primary_key=True, autoincrement=False),
            Column("b", Integer, primary_key=composite, autoincrement=False, nullable=False),
            Column("v", String(text_length)),
        )
        table.create(engine)
        created.append(table)
        if keys:
            with engine.begin() as conn:
                conn.execute(table.insert(), [{"k": key, "b": 1, "v": "x"} for key in keys])
        return table

    yield build  # type: ignore[misc]
    for table in created:
        table.drop(engine)


def _text(key: Any) -> str:
    """La clave como texto; los ``Decimal``, sin ceros finales (Oracle los quita)."""
    return f"{key.normalize():f}" if isinstance(key, Decimal) else str(key).strip()


def _changed(engine: Engine, table: Table) -> list[Any]:
    with engine.connect() as conn:
        return [_text(k) for k in conn.execute(select(table.c.k).where(table.c.v == "NEW")).scalars()]


def _left(engine: Engine, table: Table) -> set[str]:
    with engine.connect() as conn:
        return {_text(k) for k in conn.execute(select(table.c.k)).scalars()}


def _check(engine: Engine, table: Table, key: Any, expected: list[str], composite: bool) -> None:
    """La clave ``key`` cuenta, actualiza y borra exactamente las filas ``expected``."""
    keys = pd.DataFrame({"k": [key], "b": [1]}) if composite else pd.DataFrame({"k": [key]})
    before = _left(engine, table)
    assert BulkCrud(engine).preview(keys, table.name, operation="delete").matches == len(expected)
    for staging in (True, False):
        crud = BulkCrud(engine, execution=ExecutionOptions(update_via_staging=staging))
        crud.bulk_update_from_df(keys.assign(v="NEW"), table.name)
        assert _changed(engine, table) == expected, f"update_via_staging={staging}"
        with engine.begin() as conn:
            conn.execute(table.update().values(v="x"))
    BulkCrud(engine).bulk_delete_from_df(keys, table.name)
    assert before - _left(engine, table) == set(expected)


@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize("key", [1234, 1234.0])
def test_number_against_a_text_key(engine: Engine, make_table: Any, key: Any, composite: bool) -> None:
    """BK-04: ``1234`` cambiaba también ``01234`` y ``1234.0``."""
    table = make_table(String(10), ["1234", "01234", "1234.0", "7"], composite)
    plain = isinstance(key, int) or bool(PLAIN_FLOAT & {engine.dialect.name, engine.dialect.driver})
    _check(engine, table, key, ["1234" if plain else "1234.0"], composite)


@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize(
    ("column_type", "stored", "key"),
    [
        (Numeric(6, 2), Decimal("1.23"), Decimal("1.234")),
        (Numeric(6, 2), Decimal("1.23"), 1.234),
        (Integer(), 2, Decimal("1.5")),
        (Integer(), 2, 1.5),
    ],
)
def test_number_that_would_be_rounded(
    engine: Engine, make_table: Any, column_type: Any, stored: Any, key: Any, composite: bool
) -> None:
    """BK-01 y BK-17: la clave se redondeaba y cambiaba la fila vecina."""
    table = make_table(column_type, [stored], composite)
    keys = pd.DataFrame({"k": pd.Series([key], dtype=object), "b": [1]}) if composite else pd.DataFrame({"k": [key]})
    for staging in (True, False):
        crud = BulkCrud(engine, execution=ExecutionOptions(update_via_staging=staging))
        crud.bulk_update_from_df(keys.assign(v="NEW"), table.name)
        assert _changed(engine, table) == [], f"update_via_staging={staging}"
    BulkCrud(engine).bulk_delete_from_df(keys, table.name)
    assert len(_left(engine, table)) == 1


@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize("column_type", [String(5), CHAR(5)])
def test_text_longer_than_the_key(engine: Engine, make_table: Any, column_type: Any, composite: bool) -> None:
    """BK-01: PostgreSQL recortaba ``abcdeXYZ`` a ``abcde`` y borraba esa fila."""
    table = make_table(column_type, ["abcde"], composite)
    keys = pd.DataFrame({"k": ["abcdeXYZ"], "b": [1]}) if composite else pd.DataFrame({"k": ["abcdeXYZ"]})
    BulkCrud(engine).bulk_delete_from_df(keys, table.name)
    assert _left(engine, table) == {"abcde"}
    assert BulkCrud(engine).preview(keys, table.name, operation="delete").matches == 0


@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize(
    ("column_type", "stored", "key"),
    [
        (Numeric(6, 2), Decimal("1.10"), Decimal("1.1")),
        (Numeric(6, 2), Decimal("1.23"), 1.23),
        (Integer(), 1234, 1234.0),
        (Integer(), 1234, "01234"),
    ],
)
def test_keys_that_do_match_still_do(
    engine: Engine, make_table: Any, column_type: Any, stored: Any, key: Any, composite: bool
) -> None:
    table = make_table(column_type, [stored], composite)
    _check(engine, table, key, [_text(stored)], composite)


@pytest.mark.parametrize("composite", [False, True])
@pytest.mark.parametrize("key", ["ab", "ñ", "abcde"])
def test_short_text_in_a_char_key(engine: Engine, make_table: Any, key: str, composite: bool) -> None:
    """En Oracle, ``preview`` contaba 0 si el texto era más corto que la columna."""
    _check(engine, make_table(CHAR(5), ["ab", "abc", "ñ", "abcde"], composite), key, [key], composite)


def test_char_keys_with_and_without_padding_are_the_same_row(engine: Engine, make_table: Any) -> None:
    table = make_table(CHAR(5), ["ab", "abc"])
    keys = [("ab",), ("ab   ",), ("abc",), ("zz",), ("abcdeXYZ",)]
    assert count_matches(engine, table, keys, ["k"]) == 2


@pytest.mark.parametrize("key", ["abc", "1234abc"])
def test_text_that_is_not_a_number(engine: Engine, make_table: Any, key: str) -> None:
    """BK-16: MariaDB lo leía como 0 o como 1234 y borraba esa fila."""
    table = make_table(Integer(), [0, 1234])
    with pytest.raises(Exception) as info:
        BulkCrud(engine).bulk_delete_from_df(pd.DataFrame({"k": [key]}), table.name)
    if engine.dialect.name in ("mysql", "mariadb"):
        assert isinstance(info.value, InvalidArgumentError)
        assert BulkCrud(engine).preview(pd.DataFrame({"k": [key]}), table.name, operation="delete").matches == 0
    assert _left(engine, table) == {"0", "1234"}


def test_mixed_cells_to_text_match_the_dry_run_script(engine: Engine, make_table: Any, tmp_path: Path) -> None:
    """G104 de util_bbdd_web (11.2.0): números y textos en la misma columna, y la clave encuentra después su fila."""
    keys = pd.DataFrame({"k": ["x", 7, 1.5, Decimal("2.10"), Decimal("3")], "b": 1, "v": [1, "y", 0.5, None, 28001]})
    _check_script_and_load(engine, make_table(String(10), []), keys, tmp_path)


def test_booleans_to_text_match_the_dry_run_script(engine: Engine, make_table: Any, tmp_path: Path) -> None:
    """Oracle anterior a 23 guarda ``1`` y ``0``; desde 23, ``TRUE`` y ``FALSE``."""
    keys = pd.DataFrame({"k": ["a", "b"], "b": 1, "v": [True, False]})
    _check_script_and_load(engine, make_table(String(10), []), keys, tmp_path)


def test_floats_with_exponent_to_text_match_the_dry_run_script(engine: Engine, make_table: Any, tmp_path: Path) -> None:
    """11.2.7: con pyodbc, el script dejaba en seis cifras el número que la carga guarda entero."""
    values = [1.23456789012e30, -1.23456789012e-9, 1e16, 1e-7]
    table = make_table(String(10), [], text_length=60)
    rows = pd.DataFrame({"k": list("abcd"), "b": 1, "v": values})
    query = select(table.c.v).order_by(table.c.k)
    crud = BulkCrud(engine)

    crud.bulk_insert_from_df(rows, table.name)
    with engine.connect() as conn:
        loaded = list(conn.execute(query).scalars())
    crud.bulk_delete_from_df(rows[["k"]], table.name)
    crud.bulk_insert_from_df(rows, table.name, dry_run=True, path_sql=tmp_path)
    script = next(tmp_path.rglob("*.sql")).read_text(encoding="utf-8")
    with engine.begin() as conn:
        for line in script.splitlines():
            if line.startswith("INSERT"):
                conn.exec_driver_sql(line.removesuffix(";"))
    with engine.connect() as conn:
        written = list(conn.execute(query).scalars())

    assert [float(text) for text in loaded] == values
    assert [float(text) for text in written] == values
    if engine.dialect.driver == "pyodbc":
        assert written == loaded


@pytest.mark.parametrize(
    "cells",
    [
        ["01234", 1e-7],
        [1.5e300, "01234"],
        [1e16, Decimal("2.10")],
        ["01234", True],
        [True, "01234"],
        [False, 7],
        ["20240102", dt.date(2024, 1, 2)],
        [dt.datetime(2024, 1, 2, 3, 4, 5), "20240102"],
    ],
    ids=str,
)
@pytest.mark.parametrize("operation", ["insert", "update"])
def test_a_value_does_not_change_the_others_of_its_column(
    engine: Engine, make_table: Any, cells: list[Any], operation: str
) -> None:
    """11.2.1: cada valor se guarda igual que si la columna solo llevara valores como él, también las celdas de texto."""
    if engine.dialect.name == "oracle" and any(isinstance(cell, dt.date) for cell in cells):
        pytest.skip("Oracle rechaza las fechas junto con textos")
    table = make_table(String(10), ["a", "b"] if operation == "update" else [], text_length=400)
    crud = BulkCrud(engine)
    query = select(table.c.v).order_by(table.c.k)

    def stored(values: list[Any]) -> list[Any]:
        rows = pd.DataFrame({"k": ["a", "b"], "b": 1, "v": pd.Series(values, dtype=object)})
        if operation == "insert":
            crud.bulk_insert_from_df(rows, table.name)
        else:
            crud.bulk_update_from_df(rows, table.name)
        with engine.connect() as conn:
            result = list(conn.execute(query).scalars())
        if operation == "insert":
            crud.bulk_delete_from_df(rows[["k"]], table.name)
        return result

    expected = [stored([cell, cell])[0] for cell in cells]

    assert stored(cells) == expected
    assert all(value == cell for value, cell in zip(expected, cells, strict=True) if isinstance(cell, str))


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize("fast", [True, False])
@pytest.mark.parametrize(
    "value", [1.5e300, 0.1 + 0.2, 0.0931234567890123, 1234567890123456.0, Decimal("12345678901234567.123456")], ids=str
)
def test_one_row_stores_the_same_text_as_several(
    engine: Engine, make_table: Any, value: Any, fast: bool, coerce: bool
) -> None:
    """11.2.1: con pyodbc, el texto de un número se recortaba si la carga era de una fila."""
    if engine.dialect.driver == "pyodbc" and isinstance(value, Decimal) and fast and not coerce:
        pytest.skip("fast_executemany no admite Decimal hacia texto sin coerce_to_table")
    table = make_table(String(10), [], text_length=400)
    crud = BulkCrud(engine, execution=ExecutionOptions(fast_executemany=fast, coerce_to_table=coerce))
    crud.bulk_insert_from_df(pd.DataFrame({"k": ["a", "b"], "b": 1, "v": [value, value]}), table.name)
    crud.bulk_insert_from_df(pd.DataFrame({"k": ["c"], "b": 1, "v": [value]}), table.name)

    with engine.connect() as conn:
        stored = set(conn.execute(select(table.c.v)).scalars())
    assert len(stored) == 1
    if engine.dialect.driver == "pyodbc":
        assert type(value)(stored.pop()) == value


def _check_script_and_load(engine: Engine, table: Table, keys: pd.DataFrame, tmp_path: Path) -> None:
    """La carga y el SQL del modo seco dejan las mismas filas, y el borrado por clave las encuentra."""
    crud = BulkCrud(engine)
    query = select(table.c.k, table.c.v).order_by(table.c.k)

    crud.bulk_insert_from_df(keys, table.name)
    with engine.connect() as conn:
        loaded = list(map(tuple, conn.execute(query)))
    assert len(loaded) == len(keys)
    assert crud.preview(keys[["k"]], table.name, operation="delete").matches == len(keys)
    crud.bulk_delete_from_df(keys[["k"]], table.name)
    assert _left(engine, table) == set()

    crud.bulk_insert_from_df(keys, table.name, dry_run=True, path_sql=tmp_path)
    script = next(tmp_path.rglob("*.sql")).read_text(encoding="utf-8")
    with engine.begin() as conn:
        for line in script.splitlines():
            if line.startswith("INSERT"):
                conn.exec_driver_sql(line.removesuffix(";"))
    with engine.connect() as conn:
        assert list(map(tuple, conn.execute(query))) == loaded
