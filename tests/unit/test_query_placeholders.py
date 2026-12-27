"""Marcadores con nombre de los ejecutores: qué se envía y cómo lo recibe cada driver (COR-10 y COR-11, 10.8.0)."""

from __future__ import annotations

import json
import sqlite3

from pathlib import Path
from typing import Any

import pytest

from util_bbdd.executors._placeholders import to_asyncpg, to_pyformat, used_params
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor
from util_bbdd.query.registry import QueryRegistry


class _Cursor:
    description = (("a",),)

    def __init__(self, sent: list[tuple[Any, ...]]) -> None:
        self.sent = sent

    def execute(self, *args: Any) -> None:
        self.sent.append(args)

    def fetchall(self) -> list[tuple[Any, ...]]:
        return [(1,)]

    def fetchone(self) -> tuple[Any, ...]:
        return (1,)

    def close(self) -> None: ...


def _connection(root: str) -> Any:
    """Conexión de mentira que dice ser del driver ``root`` y guarda lo que recibe en ``sent``."""

    class Connection:
        sent: list[tuple[Any, ...]] = []

        def cursor(self) -> _Cursor:
            return _Cursor(self.sent)

    Connection.__module__ = root
    Connection.sent = []
    return Connection()


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT TO_CHAR(d, 'HH24:MI') FROM t", {}),
        ("SELECT TO_CHAR(d, 'HH24:MI') FROM t WHERE id = :id", {"id": 1}),
        ("SELECT 1 -- :id\nFROM t", {}),
        ("SELECT 1 /* :id */ FROM t", {}),
        ('SELECT ":id" FROM t', {}),
        ("SELECT $$ :id $$, $x$ :MI $x$", {}),
        (r"SELECT E'\' :id'", {}),
        ("SELECT q'[it's :id]' FROM dual", {}),
        ("SELECT '¿?' , '%s' FROM t", {}),
        ("SELECT * FROM t WHERE id = :ID", {"id": 1}),
        ("SELECT * FROM t LIMIT:id", {"id": 1}),
        ("SELECT * FROM t WHERE id = :id AND b = @MI", {"id": 1, "MI": 2}),
        ("SELECT * FROM t WHERE id = ?", {"id": 1, "MI": 2, "otro": 3}),
        ("SELECT * FROM t WHERE id = %s", {"id": 1, "MI": 2, "otro": 3}),
        ("SELECT * FROM t WHERE id = :falta", {"id": 1, "MI": 2, "otro": 3}),
    ],
)
def test_only_the_params_with_a_marker_are_sent(sql: str, expected: dict[str, Any]) -> None:
    assert used_params(sql, {"id": 1, "MI": 2, "otro": 3}) == expected


def test_mysql_strings_and_comments() -> None:
    params = {"id": 1, "MI": 2}
    assert used_params(r"SELECT 'it\'s :MI', :id", params, "mysql") == {"id": 1}
    assert used_params("SELECT :id # :MI", params, "mariadb") == {"id": 1}
    assert used_params("SELECT 5--:id", params, "mysql") == {"id": 1}  # sin espacio no es un comentario


@pytest.mark.parametrize("root", ["psycopg", "pymysql", "aiomysql"])
def test_named_markers_become_pyformat_and_percents_are_escaped(root: str) -> None:
    sql = "SELECT ':id', 7 % 4, a::text FROM t WHERE a LIKE 'x%' AND b = '%(id)s' AND id = :id AND :otro"
    sent = to_pyformat(_connection(root), sql, {"id": 3})
    assert sent % {"id": 3} == sql.replace("id = :id", "id = 3")


def test_mariadb_connector_does_not_format() -> None:
    sql = "SELECT DATE_FORMAT(d, '%Y-%m') FROM t WHERE id = :id"
    assert to_pyformat(_connection("mariadb"), sql, {"id": 3}) == sql.replace(":id", "%(id)s")


def test_mixed_styles_keep_the_user_escapes() -> None:
    sql = "SELECT '100%%', '5%' FROM t WHERE a = %(a)s AND b = :b"
    sent = to_pyformat(_connection("psycopg"), sql, {"a": 1, "b": 2})
    assert sent == "SELECT '100%%', '5%%' FROM t WHERE a = %(a)s AND b = %(b)s"


@pytest.mark.parametrize("root", ["sqlite3", "oracledb", "pyodbc", "pymssql", "asyncpg"])
def test_other_drivers_receive_the_text_as_is(root: str) -> None:
    sql = "SELECT '5%' FROM t WHERE id = :id"
    assert to_pyformat(_connection(root), sql, {"id": 3}) is sql


def test_without_named_markers_the_text_is_not_touched() -> None:
    connection = _connection("psycopg")
    for sql in ("SELECT '5%%' WHERE a = %(id)s", "SELECT a[1:id], ':id', '1'::id", "SELECT 1"):
        assert to_pyformat(connection, sql, {"id": 3}) is sql
    assert to_pyformat(connection, "SELECT :id", None) == "SELECT :id"


def test_asyncpg_ignores_dollar_quotes_and_escape_strings() -> None:
    assert to_asyncpg(r"SELECT $$:id$$, E'\':id', :id", {"id": 3}) == (r"SELECT $$:id$$, E'\':id', $1", [3])


def _registry(tmp_path: Path, db_type: str, sql: str) -> QueryRegistry:
    path = tmp_path / "queries.json"
    path.write_text(json.dumps({db_type: {"consulta": sql}}), encoding="utf-8")
    return QueryRegistry(path)


SQL = "SELECT DATE_FORMAT(d, '%Y') FROM t WHERE id = :id"


@pytest.mark.parametrize(
    ("root", "db_type", "expected"),
    [
        ("psycopg", "postgresql", "SELECT DATE_FORMAT(d, '%%Y') FROM t WHERE id = %(id)s"),
        ("pymysql", "mysql", "SELECT DATE_FORMAT(d, '%%Y') FROM t WHERE id = %(id)s"),
        ("mariadb", "mariadb", "SELECT DATE_FORMAT(d, '%Y') FROM t WHERE id = %(id)s"),
        ("oracledb", "oracle", SQL),
    ],
)
def test_sync_executor_sends_what_the_driver_understands(
    tmp_path: Path, root: str, db_type: str, expected: str
) -> None:
    connection = _connection(root)
    executor = SyncQueryExecutor(lambda: connection, lambda _c: None, registry=_registry(tmp_path, db_type, SQL))

    executor.execute_query_many("consulta", db_type, {"id": 1, "sobra": 2})
    executor.execute_custom_many(SQL, {"id": 1})

    assert connection.sent == [(expected, {"id": 1})] * 2


@pytest.mark.parametrize("db_type", ["mysql", "mariadb"])
@pytest.mark.asyncio
async def test_async_executor_translates_for_aiomysql(tmp_path: Path, db_type: str) -> None:
    connection = _connection("aiomysql")

    async def provide() -> Any:
        return connection

    async def release(_connection: Any) -> None: ...

    executor = AsyncQueryExecutor(provide, release, registry=_registry(tmp_path, db_type, SQL))
    await executor.execute_query_many("consulta", db_type, {"id": 1, "sobra": 2})
    await executor.execute_custom_many(SQL, {"id": 1})

    assert connection.sent == [("SELECT DATE_FORMAT(d, '%%Y') FROM t WHERE id = %(id)s", {"id": 1})] * 2


def test_a_time_format_in_a_literal_is_not_a_parameter(tmp_path: Path) -> None:
    """Antes, ``:MI`` hacía enviar un parámetro que la consulta no usa, y Oracle la rechazaba (ORA-01036)."""
    connection = _connection("oracledb")
    registry = _registry(tmp_path, "oracle", "SELECT TO_CHAR(d, 'HH24:MI') FROM {tabla}")
    SyncQueryExecutor(lambda: connection, lambda _c: None, registry=registry).execute_query_many(
        "consulta", "oracle", {"tabla": "t"}
    )
    assert connection.sent == [("SELECT TO_CHAR(d, 'HH24:MI') FROM t",)]


def test_sqlite_still_accepts_its_other_marker_styles() -> None:
    connection = sqlite3.connect(":memory:")
    params = {"a": 1, "b": 2, "c": 3, "sobra": 4}
    sql = "SELECT :a, @b, $c"
    assert connection.execute(sql, used_params(sql, params)).fetchone() == (1, 2, 3)
    connection.close()


# ── Lo que ya funcionaba con ``%(nombre)s`` ──────────────────────────────────


@pytest.mark.parametrize("db_type", ["mysql", "mariadb", "postgresql", "sqlserver"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT NOW() - INTERVAL '%(id)s' DAY",
        "SELECT [it's] FROM t WHERE a = %(id)s AND [o's] = 1",
        "SELECT /* a /* it's */ b */ 1 FROM t WHERE a = %(id)s",
    ],
)
def test_pyformat_drivers_fill_every_marker_even_inside_a_text(sql: str, db_type: str) -> None:
    assert used_params(sql, {"id": 3, "otro": 1}, db_type) == {"id": 3}


def test_an_escaped_marker_is_not_a_marker() -> None:
    assert used_params("SELECT '%%(id)s' FROM t", {"id": 3}, "mysql") == {}


@pytest.mark.parametrize("executor", [SyncQueryExecutor, AsyncQueryExecutor])
@pytest.mark.parametrize("before", [r"a = 'it\'s' AND", "1 = 1 # don't\n AND"])
def test_mysql_percent_is_escaped_after_its_own_strings_and_comments(executor: Any, before: str) -> None:
    sql = f"SELECT 1 FROM t WHERE {before} b = %(b)s AND c LIKE 'x%'"
    assert executor._sql_uses_bind_params(sql, {"b": 1}, "mysql")
