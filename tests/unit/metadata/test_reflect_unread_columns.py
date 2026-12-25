"""``reflect_table`` en SQL Server: DEFAULT y columnas calculadas cuyo texto no se puede leer (10.5.0).

El caso real: ``tests/integration/metadata/sqlserver/test_without_view_definition.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from sqlalchemy import Engine, MetaData, Table, create_engine

from util_bbdd.metadata import reflection
from util_bbdd.metadata.model import UNKNOWN_EXPRESSION

pytestmark = pytest.mark.unit


@pytest.fixture
def engine() -> Engine:
    eng = create_engine("sqlite://")
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY, d INTEGER NOT NULL, c INTEGER, n INTEGER)")
    return eng


def _reflect(engine: Engine) -> Table:
    table = Table("t", MetaData())
    reflection.reflect_table(engine, table)
    return table


def test_unread_columns_are_marked(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    unread: dict[str, Any] = {"d": None, "c": 1}
    monkeypatch.setattr(reflection, "_mssql_unread_columns", lambda _conn, _table: unread)
    monkeypatch.setattr(engine.dialect, "name", "mssql")
    columns = _reflect(engine).columns
    assert str(columns["d"].server_default.arg) == UNKNOWN_EXPRESSION  # type: ignore[union-attr]
    assert columns["d"].computed is None
    assert columns["c"].computed is not None
    assert (str(columns["c"].computed.sqltext), columns["c"].computed.persisted) == (UNKNOWN_EXPRESSION, True)
    assert (columns["n"].server_default, columns["n"].computed) == (None, None)


def test_other_engines_do_not_ask(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any) -> None:
        raise AssertionError("consulta de SQL Server en otro motor")

    monkeypatch.setattr(reflection, "_mssql_unread_columns", fail)
    assert [c.name for c in _reflect(engine).columns] == ["id", "d", "c", "n"]
