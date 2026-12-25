"""Pruebas de materialización de LOB Oracle en ejecutores."""

from __future__ import annotations

import asyncio
import json

from unittest.mock import AsyncMock, MagicMock

import pytest

from util_bbdd.exceptions import DatabaseOperationError
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor
from util_bbdd.query.registry import QueryRegistry


class _FakeOracleLob:
    def __init__(self, text: str, conn_state: dict[str, bool]) -> None:
        self._text = text
        self._conn_state = conn_state

    def read(self) -> str:
        if not self._conn_state.get("open", False):
            raise RuntimeError("DPY-1001: not connected to database")
        return self._text


def _build_oracle_registry(tmp_path) -> QueryRegistry:
    queries_file = tmp_path / "oracle_queries.json"
    queries_file.write_text(
        json.dumps(
            {
                "oracle": {
                    "create_table": "SELECT DBMS_METADATA.GET_DDL('TABLE', 'USERS', 'HR') AS DDL FROM DUAL",
                }
            }
        ),
        encoding="utf-8",
    )
    return QueryRegistry(queries_file=queries_file)


def test_sync_executor_materializes_oracle_lob_before_releasing_connection(tmp_path) -> None:
    conn_state = {"open": True}
    fake_lob = _FakeOracleLob("CREATE TABLE USERS (ID NUMBER)", conn_state)

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = (fake_lob,)
    mock_conn.cursor.return_value = mock_cursor

    def _release(_conn) -> None:
        conn_state["open"] = False

    executor = SyncQueryExecutor(
        connection_provider=MagicMock(return_value=mock_conn),
        connection_releaser=_release,
        registry=_build_oracle_registry(tmp_path),
    )

    result = executor.execute_query_one("create_table", "oracle", {})

    assert result == ("CREATE TABLE USERS (ID NUMBER)",)
    assert conn_state["open"] is False


@pytest.mark.asyncio
async def test_async_executor_materializes_oracle_lob_before_releasing_connection(tmp_path) -> None:
    conn_state = {"open": True}
    fake_lob = _FakeOracleLob("CREATE TABLE USERS (ID NUMBER)", conn_state)

    mock_conn = AsyncMock()
    mock_cursor = AsyncMock()
    mock_cursor.fetchone.return_value = (fake_lob,)
    mock_conn.cursor.return_value = mock_cursor

    def _release_sync(_conn) -> None:
        conn_state["open"] = False

    async def _release_async(_conn) -> None:
        await asyncio.sleep(0)
        _release_sync(_conn)

    executor = AsyncQueryExecutor(
        connection_provider=AsyncMock(return_value=mock_conn),
        connection_releaser=_release_async,
        registry=_build_oracle_registry(tmp_path),
    )

    result = await executor.execute_query_one("create_table", "oracle", {})

    assert result == ("CREATE TABLE USERS (ID NUMBER)",)
    assert conn_state["open"] is False


class _FakeAsyncOracleLob:
    """Como ``oracledb.AsyncLOB``: ``read()`` es una corrutina."""

    def __init__(self, text: str, conn_state: dict[str, bool]) -> None:
        self._text = text
        self._conn_state = conn_state

    async def read(self) -> str:
        await asyncio.sleep(0)
        if not self._conn_state.get("open", False):
            raise RuntimeError("DPY-1001: not connected to database")
        return self._text


def _async_executor(rows: object, conn_state: dict[str, bool], tmp_path, *, one: bool) -> AsyncQueryExecutor:
    mock_conn = AsyncMock()
    mock_cursor = AsyncMock()
    if one:
        mock_cursor.fetchone.return_value = rows
    else:
        mock_cursor.fetchall.return_value = rows
    mock_conn.cursor.return_value = mock_cursor

    async def _release(_conn) -> None:
        conn_state["open"] = False

    return AsyncQueryExecutor(
        connection_provider=AsyncMock(return_value=mock_conn),
        connection_releaser=_release,
        registry=_build_oracle_registry(tmp_path),
    )


@pytest.mark.asyncio
async def test_async_executor_awaits_async_lob_read(tmp_path) -> None:
    """B1 (2026-12-17): con ``oracledb`` async el resultado traía la corrutina de ``read()``, no el contenido."""
    conn_state = {"open": True}
    executor = _async_executor((_FakeAsyncOracleLob("DDL", conn_state), 7), conn_state, tmp_path, one=True)

    result = await executor.execute_query_one("create_table", "oracle", {})

    assert result == ("DDL", 7)
    assert conn_state["open"] is False


@pytest.mark.asyncio
async def test_async_executor_materializes_async_lobs_in_every_row(tmp_path) -> None:
    conn_state = {"open": True}
    rows = [(_FakeAsyncOracleLob(f"fila {i}", conn_state), i) for i in range(3)]
    executor = _async_executor(rows, conn_state, tmp_path, one=False)

    result = await executor.execute_query_many("create_table", "oracle", {})

    assert result == [("fila 0", 0), ("fila 1", 1), ("fila 2", 2)]


@pytest.mark.asyncio
async def test_async_executor_lob_read_failure_is_an_error(tmp_path) -> None:
    conn_state = {"open": False}  # COR-06: read() falla y antes la celda llegaba como ""
    executor = _async_executor((_FakeAsyncOracleLob("DDL", conn_state), 1), conn_state, tmp_path, one=True)

    with pytest.raises(DatabaseOperationError):
        await executor.execute_query_one("create_table", "oracle", {})


@pytest.mark.asyncio
async def test_async_executor_without_lobs_returns_rows_unchanged(tmp_path) -> None:
    rows = [(1, "a"), (2, "b")]
    executor = _async_executor(rows, {"open": True}, tmp_path, one=False)

    assert await executor.execute_query_many("create_table", "oracle", {}) == rows
