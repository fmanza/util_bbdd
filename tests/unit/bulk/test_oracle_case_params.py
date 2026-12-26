"""Parámetros que solo difieren en mayúsculas en Oracle (10.7.0).

Oracle no distingue mayúsculas en ``:Foo`` y ``:foo``: con las dos columnas en la tabla, una recibía el valor de la otra. Van
entre comillas (``:"Foo"``). Sin BD: el dialecto real y una conexión simulada; con Oracle, en
``tests/integration/test_oracle_exact_column_names.py``.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any
from unittest.mock import MagicMock

import pandas as pd
import pytest

from sqlalchemy import CLOB, JSON, Column, Integer, MetaData, Table, create_engine
from sqlalchemy.dialects import oracle

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.delete_strategies import DeleteStrategyResolver
from util_bbdd.bulk._execution.match_count import _legacy_count
from util_bbdd.bulk._support.sql_helpers import case_repeated_params, value_binds

pytest.importorskip("oracledb")

pytestmark = pytest.mark.unit


class _Connection:
    """Guarda cada sentencia compilada y sus parámetros, con los nombres que recibe el driver."""

    def __init__(self, dialect: Any) -> None:
        self.dialect = dialect
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def execute(self, stmt: Any, records: list[dict[str, Any]]) -> None:
        compiled = stmt.compile(dialect=self.dialect, column_keys=list(records[0]))
        names = compiled.escaped_bind_names or {}
        params = compiled.construct_params(records[0])
        self.sent.append((" ".join(str(compiled).split()), {names.get(k, k): v for k, v in params.items()}))


def _send(
    monkeypatch: pytest.MonkeyPatch, table: Table, operation: str, row: dict[str, Any], url: str = "oracle+oracledb://"
) -> tuple[str, dict[str, Any]]:
    """Lo que ``operation`` envía por la vía con parámetros con nombre (en el INSERT de Oracle, la de las tablas con LOB)."""
    crud = BulkCrud(create_engine(url))
    connection = _Connection(crud.engine.dialect)
    monkeypatch.setattr(crud, "reflect_table", lambda *_args, **_kwargs: table)
    if operation == "insert":
        stmt = crud._BulkCrud__insert_stmt(table, list(row))  # type: ignore[attr-defined]
        crud._batch_statement_executor.insert_strategy.execute(connection=connection, stmt=stmt, records=[row])
        return connection.sent[0]

    def execute(*, records: Any, stmt: Any, strategy: Any, **_kwargs: Any) -> None:
        strategy.execute(connection=connection, stmt=stmt, records=records)

    monkeypatch.setattr(crud, "_BulkCrud__blocks_transaction", nullcontext)
    monkeypatch.setattr(crud._batch_statement_executor, "execute", execute)
    crud._BulkCrud__prepare_update_operation(pd.DataFrame([row]), "t").execute()  # type: ignore[attr-defined]
    return connection.sent[0]


def _table(*names: str, keys: tuple[str, ...] = ("id",)) -> Table:
    columns = [Column(name, Integer, primary_key=name in keys, autoincrement=False) for name in (*keys, *names)]
    return Table("t", MetaData(), *columns, Column("doc", CLOB))


@pytest.mark.parametrize(
    ("names", "dialect", "expected"),
    [
        (["id", "Foo", "foo"], "oracle", {"Foo", "foo"}),
        (["Pk_Id", "pk_id", "x"], "oracle", {"Pk_Id", "pk_id"}),
        (["id", "foo", "bar"], "oracle", set()),
        (["foo", "foo"], "oracle", set()),
        (["id", "Foo", "foo"], "postgresql", set()),
    ],
)
def test_case_repeated_params(names: list[str], dialect: str, expected: set[str]) -> None:
    assert case_repeated_params(names, dialect) == expected


def test_insert_sends_each_value_to_its_column(monkeypatch: pytest.MonkeyPatch) -> None:
    row = {"id": 1, "Foo": 10, "foo": 20, "otra": 30, "doc": "x"}

    sql, params = _send(monkeypatch, _table("Foo", "foo", "otra"), "insert", row)

    assert sql == 'INSERT INTO t (id, "Foo", foo, otra, doc) VALUES (:id, :"Foo", :"foo", :otra, :doc)'
    assert params == {"id": 1, '"Foo"': 10, '"foo"': 20, "otra": 30, "doc": "x"}


def test_update_sends_each_value_to_its_column(monkeypatch: pytest.MonkeyPatch) -> None:
    sql, params = _send(
        monkeypatch, _table("Foo", "foo", "otra"), "update", {"id": 1, "Foo": 10, "foo": 20, "otra": 30}
    )

    assert sql == 'UPDATE t SET "Foo"=:"Foo", foo=:"foo", otra=:otra WHERE t.id = :pk_id'
    assert params == {'"Foo"': 10, '"foo"': 20, "otra": 30, "pk_id": 1}


def test_update_with_keys_that_only_differ_in_case(monkeypatch: pytest.MonkeyPatch) -> None:
    table = _table("v", keys=("Id", "id"))

    sql, params = _send(monkeypatch, table, "update", {"Id": 1, "id": 2, "v": 3})

    assert sql == 'UPDATE t SET v=:v WHERE t."Id" = :"pk_Id" AND t.id = :"pk_id"'
    assert params == {"v": 3, '"pk_Id"': 1, '"pk_id"': 2}


def test_update_with_a_column_called_like_the_key_parameter(monkeypatch: pytest.MonkeyPatch) -> None:
    _, params = _send(monkeypatch, _table("Pk_Id"), "update", {"id": 1, "Pk_Id": 7})

    assert params == {'"Pk_Id"': 7, '"pk_id"': 1}


def test_delete_looks_for_the_whole_key() -> None:
    """Con un solo valor para las dos, ``(1, 2)`` borraba la fila ``(2, 2)``."""
    table = _table(keys=("Id", "id"))
    connection = _Connection(create_engine("oracle+oracledb://").dialect)

    DeleteStrategyResolver().resolve("oracle").execute(
        connection=connection, table=table, batch_df=pd.DataFrame({"Id": [1], "id": [2]}), pk_cols=["Id", "id"]
    )

    assert connection.sent == [('DELETE FROM t WHERE t."Id" = :"Id" AND t.id = :"id"', {'"Id"': 1, '"id"': 2})]


def test_preview_counts_with_the_whole_key() -> None:
    """``Id_1`` e ``id_1`` también son el mismo parámetro."""
    connection = MagicMock()
    connection.dialect = create_engine("oracle+oracledb://").dialect
    connection.execute.return_value.scalar_one.return_value = 1
    columns = list(_table(keys=("Id", "id")).primary_key.columns)

    assert _legacy_count(connection, columns[0].table, columns, [(1, 2), (3, 4)]) == 1

    params = connection.execute.call_args.args[0].compile(dialect=connection.dialect).params
    assert sorted(params.values()) == [1, 2, 3, 4]
    assert len({name.upper() for name in params}) == 4


@pytest.mark.parametrize("operation", ["insert", "update"])
def test_without_repeated_names_nothing_is_quoted(monkeypatch: pytest.MonkeyPatch, operation: str) -> None:
    _, params = _send(monkeypatch, _table("Foo", "otra"), operation, {"id": 1, "Foo": 10, "otra": 30, "doc": "x"})

    assert {"Foo", "otra"} <= set(params)


def test_json_column_keeps_its_type_when_quoted() -> None:
    table = Table("t", MetaData(), Column("Doc", JSON), Column("doc", JSON), Column("n", Integer))

    binds = value_binds(table, ["Doc", "doc", "n"], frozenset({"Doc", "doc"}))
    plain = value_binds(table, ["Doc", "n"], frozenset())

    assert (list(binds), list(plain)) == (["Doc", "doc"], ["Doc"])
    assert type(binds["Doc"].type) is type(plain["Doc"].type)
    assert str(binds["Doc"].compile(dialect=oracle.oracledb.dialect())) == ':"Doc"'
