"""Lógica común de los ejecutores sync y async (``executors/_shared.py``, FM1 de tech-debt 2026-12-17)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError
from util_bbdd.executors._shared import QueryExecutorSharedMixin
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor


class _Lob:
    def __init__(self, text: str, *, fails: bool = False) -> None:
        self.text = text
        self.fails = fails
        self.reads = 0

    def read(self) -> str:
        self.reads += 1
        if self.fails:
            raise RuntimeError("lectura fallida")
        return self.text


def _sync_executor() -> SyncQueryExecutor:
    return SyncQueryExecutor(connection_provider=lambda: None, connection_releaser=lambda _c: None)


@pytest.mark.parametrize("cls", [SyncQueryExecutor, AsyncQueryExecutor])
def test_both_executors_use_the_shared_mixin(cls: type) -> None:
    assert issubclass(cls, QueryExecutorSharedMixin)
    for name in ("_get_bound_resolver", "_sql_uses_bind_params", "_is_lob_value", "_collect_lobs", "_replace_lobs"):
        assert name not in vars(cls), f"{cls.__name__}.{name} vuelve a estar duplicado"


@pytest.mark.parametrize(
    ("sql", "params", "expected"),
    [
        ("SELECT 1", {}, False),
        ("SELECT * FROM t WHERE id = %(id)s", {"id": 1}, True),
        ("SELECT * FROM t WHERE id = %s", {"id": 1}, True),
        ("SELECT * FROM t WHERE id = ?", {"id": 1}, True),
        ("SELECT * FROM t WHERE id = :id", {"id": 1}, True),
        ("SELECT '2024-01-01'::date", {"id": 1}, False),
        ("SELECT 1", {"id": 1}, False),
    ],
)
def test_sql_uses_bind_params(sql: str, params: dict[str, Any], expected: bool) -> None:
    assert QueryExecutorSharedMixin._sql_uses_bind_params(sql, params) is expected


def test_bound_resolver_is_cached_per_normalized_engine() -> None:
    executor = _sync_executor()
    executor.resolver = MagicMock()
    executor.resolver.bind.side_effect = lambda db_type: f"resolver:{db_type}"

    assert executor._get_bound_resolver(" Oracle ") == "resolver:oracle"
    assert executor._get_bound_resolver("oracle") == "resolver:oracle"
    executor.resolver.bind.assert_called_once_with("oracle")


def test_collect_and_replace_lobs_in_nested_rows() -> None:
    first, second = _Lob("a"), _Lob("b")
    rows = [(first, 1), (2, [second])]
    lobs: list[Any] = []

    QueryExecutorSharedMixin._collect_lobs(rows, lobs)

    assert lobs == [first, second]
    replaced = QueryExecutorSharedMixin._replace_lobs(rows, {id(first): "A", id(second): "B"})
    assert replaced == [("A", 1), (2, ["B"])]


def test_sync_materialize_without_lobs_returns_the_same_object() -> None:
    rows = [(1, "a"), (2, "b")]

    assert _sync_executor()._materialize_lob_value(rows) is rows


def test_sync_materialize_reads_each_lob_once() -> None:
    shared = _Lob("texto")

    result = _sync_executor()._materialize_lob_value([(shared, 2), (shared, 3)])

    assert result == [("texto", 2), ("texto", 3)]
    assert shared.reads == 1


def test_sync_lob_read_failure_is_an_error() -> None:
    """COR-06: antes la celda llegaba como ``""``, igual que un documento vacío."""
    cursor = MagicMock(description=[("doc",)])
    cursor.fetchall.return_value = [(_Lob("x", fails=True),)]
    executor = SyncQueryExecutor(MagicMock(return_value=MagicMock(**{"cursor.return_value": cursor})), MagicMock())

    with pytest.raises(DatabaseOperationError):
        executor.execute_custom_many("SELECT doc FROM t")


def test_sync_materialize_single_value() -> None:
    assert _sync_executor()._materialize_lob_value(_Lob("solo")) == "solo"
    assert _sync_executor()._materialize_lob_value(None) is None


def test_sync_engine_readiness_without_engine_reports_the_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    with SyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
        monkeypatch.setattr(manager, "get_sqlalchemy_engine", MagicMock(side_effect=OSError("sin engine")))
        report = manager.get_engine_readiness()

    assert report.supported is True
    assert report.error_code == "READINESS_NO_ENGINE"
    assert report.error_params == {"exception": "OSError"}


@pytest.mark.asyncio
async def test_async_engine_readiness_without_engine_reports_the_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    async with AsyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
        monkeypatch.setattr(manager, "get_sqlalchemy_engine", AsyncMock(side_effect=OSError("sin engine")))
        report = await manager.get_engine_readiness()

    assert report.supported is True
    assert report.error_code == "READINESS_NO_ENGINE"
    assert report.error_params == {"exception": "OSError"}
