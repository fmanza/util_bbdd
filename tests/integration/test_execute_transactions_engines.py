"""``execute_custom_*`` y ``execute_query_*`` confirman lo que escriben, en motores reales (11.0.0).

La regla está en ``executors/_transaction.py`` (``CallTransaction``): cierra la transacción quien la abre. Requiere
``UTIL_BBDD_TEST_<MOTOR>_URL`` de cada motor (SQL Server, ``MSSQL``); HSQLDB, solo ``UTIL_BBDD_TEST_HSQLDB_JAR`` y Java.
SQLite se ejecuta siempre.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid

from collections.abc import Callable, Coroutine, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.async_utils import maybe_await
from util_bbdd.exceptions import DatabaseOperationError, QueryTimeoutError
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor

pytestmark = [pytest.mark.integration]

SYNC = ["postgresql", "mysql", "mariadb", "oracle", "pymssql", "pyodbc", "mssql_python", "sqlite", "hsqldb"]
ASYNC = ["postgresql", "mysql", "mariadb", "oracle", "aioodbc", "sqlite"]
SQLSERVER = ("pymssql", "pyodbc", "mssql_python", "aioodbc")
ALL = [(kind, "sync") for kind in SYNC] + [(kind, "async") for kind in ASYNC]
#: Sin pool y sin información del driver no se confirma (D-6): esos casos tienen sus propias pruebas.
CLOSED_BY_THE_CALL = [
    (kind, mode, pool)
    for kind, mode in ALL
    for pool in (True, False)
    if not (kind in SQLSERVER and not pool) and not (kind == "hsqldb" and pool)
]


def _engine(kind: str) -> str:
    return "sqlserver" if kind in SQLSERVER else kind


def _params(kind: str, database: Path) -> dict[str, Any]:
    if kind == "sqlite":
        return {"database": str(database)}
    if kind == "hsqldb":
        jar = os.environ.get("UTIL_BBDD_TEST_HSQLDB_JAR") or pytest.skip("sin UTIL_BBDD_TEST_HSQLDB_JAR")
        return {"user": "SA", "password": "", "jdbc_url": f"jdbc:hsqldb:mem:{database.stem}", "jdbc_jar": jar}
    name = "MSSQL" if kind in SQLSERVER else kind.upper()
    raw = os.environ.get(f"UTIL_BBDD_TEST_{name}_URL") or pytest.skip(f"sin UTIL_BBDD_TEST_{name}_URL")
    url = make_url(raw)
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    if kind == "oracle":
        return {**params, "service_name": url.query.get("service_name") or url.database}
    params["database"] = url.database
    if kind in SQLSERVER:
        if kind != "aioodbc":  # es el único async y no se elige
            params["driver"] = kind
        if kind != "pymssql":
            params["tls_mode"] = "require"
        if kind in ("pyodbc", "aioodbc"):
            params["odbc_driver"] = "ODBC Driver 18 for SQL Server"
    return params


class Bench:
    """La misma API para el manager sync y el async, y una conexión aparte para comprobar lo que se ha guardado."""

    def __init__(self, kind: str, mode: str, tmp_path: Path) -> None:
        self.kind, self.mode = kind, mode
        self.params = _params(kind, tmp_path / f"b{uuid.uuid4().hex}.db")
        self.table = f"zz_tx_{uuid.uuid4().hex[:8]}"
        queries = {_engine(kind): {"add": f"INSERT INTO {self.table} VALUES (1)", "all": f"SELECT a FROM {self.table}"}}
        self.queries = tmp_path / "queries.json"
        self.queries.write_text(json.dumps(queries), encoding="utf-8")
        self._runner = asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) if mode == "async" else None
        self._managers: list[Any] = []
        admin = self.params
        if kind in SQLSERVER:
            admin = {**{k: v for k, v in admin.items() if k not in ("odbc_driver", "tls_mode")}, "driver": "pymssql"}
        self._keeper = SyncDatabaseManager(_engine(kind), admin, use_pool=False)
        self.admin(f"CREATE TABLE {self.table} (a INT)")

    def admin(self, sql: str) -> list[Any]:
        connection = self._keeper.get_connection()
        cursor = connection.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall() if cursor.description else []
        cursor.close()
        with suppress(Exception):  # JDBC con autocommit
            connection.commit()
        return rows

    def saved(self) -> list[int]:
        return sorted(int(row[0]) for row in self.admin(f"SELECT a FROM {self.table}"))

    def run(self, value: Any) -> Any:
        return self._runner.run(_wait(value)) if self._runner is not None else value

    def manager(self, *, pool: bool, **extra: Any) -> Any:
        kind = AsyncDatabaseManager if self.mode == "async" else SyncDatabaseManager
        manager = kind(_engine(self.kind), {**self.params, **extra}, queries_file=self.queries, use_pool=pool)
        if self._runner is not None:
            self._runner.run(_wait(manager.init()))
        self._managers.append(manager)
        return manager

    def native(self, manager: Any, sql: str | None = None, *, end: str | None = None) -> None:
        """Ejecuta ``sql`` o ``commit``/``rollback`` en la conexión del manager, como haría el usuario."""

        async def _do() -> None:
            connection = await maybe_await(manager.get_connection())
            if end is not None:
                await maybe_await(getattr(connection, end)())
            if sql is not None:
                cursor = await maybe_await(connection.cursor())
                await maybe_await(cursor.execute(sql))
                if cursor.description:
                    await maybe_await(cursor.fetchall())
                await maybe_await(cursor.close())

        if self._runner is not None:
            self._runner.run(_do())
        else:
            asyncio.run(_do())

    def finish(self, manager: Any) -> None:
        if manager in self._managers:
            self._managers.remove(manager)
            self.run(manager.close())

    def close(self) -> None:
        for manager in list(self._managers):
            with suppress(Exception):
                self.finish(manager)
        with suppress(Exception):
            self.admin(f"DROP TABLE {self.table}")
        self._keeper.close()
        if self._runner is not None:
            self._runner.close()


async def _wait(value: Any) -> Any:
    return await maybe_await(value)


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Callable[[str, str], Bench]]:
    created: list[Bench] = []

    def make(kind: str, mode: str) -> Bench:
        created.append(Bench(kind, mode, tmp_path))
        return created[-1]

    yield make
    for item in created:
        item.close()


Make = Callable[[str, str], Bench]


# --- la llamada confirma --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "mode", "pool"), CLOSED_BY_THE_CALL)
def test_writes_are_saved(kind: str, mode: str, pool: bool, bench: Make) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=pool)
    insert = f"INSERT INTO {b.table} VALUES"
    assert b.run(manager.execute_custom_many(f"{insert} (1)")) == []
    assert b.run(manager.execute_custom_one(f"-- begin {'-' * 80}\n{insert} (2)")) is None  # un comentario no abre nada
    assert b.run(manager.execute_custom_result(f"{insert} (3)")).rows == []
    assert b.run(manager.execute_query_many("add")) == []
    assert b.run(manager.execute_query_one("add")) is None
    assert b.saved() == [1, 1, 1, 2, 3]  # ya guardado, sin cerrar el manager
    assert sorted(b.run(manager.execute_query_many("all"))) == [(1,), (1,), (1,), (2,), (3,)]


@pytest.mark.parametrize(("kind", "mode", "pool"), CLOSED_BY_THE_CALL)
def test_a_previous_read_or_failure_does_not_swallow_the_write(kind: str, mode: str, pool: bool, bench: Make) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=pool)
    b.run(manager.execute_custom_many(f"SELECT a FROM {b.table}"))
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (1)"))
    for call in (manager.execute_custom_many, manager.execute_custom_one):
        with pytest.raises(DatabaseOperationError):
            b.run(call("INSERT INTO zz_no_existe VALUES (1)"))
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (2)"))
    assert b.saved() == [1, 2]


@pytest.mark.parametrize(("kind", "mode", "pool"), CLOSED_BY_THE_CALL)
def test_only_part_of_a_read_leaves_the_connection_usable(kind: str, mode: str, pool: bool, bench: Make) -> None:
    """Confirmar con filas sin leer no puede romper la conexión."""
    b = bench(kind, mode)
    b.admin(f"INSERT INTO {b.table} VALUES (1)")
    b.admin(f"INSERT INTO {b.table} VALUES (2)")
    manager = b.manager(pool=pool)
    query = f"SELECT a FROM {b.table} ORDER BY a"
    assert b.run(manager.execute_custom_one(query)) == (1,)
    assert b.run(manager.execute_custom_many(query, max_rows=1)) == [(1,)]
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (3)"))
    assert b.saved() == [1, 2, 3]


@pytest.mark.parametrize(
    ("kind", "mode", "pool"),
    [c for c in CLOSED_BY_THE_CALL if c[0] in ("postgresql", "mariadb", "sqlite", *SQLSERVER)],
)
def test_a_write_that_returns_rows_is_saved(kind: str, mode: str, pool: bool, bench: Make) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=pool)
    sql = (
        f"INSERT INTO {b.table} OUTPUT inserted.a VALUES (5)"
        if kind in SQLSERVER
        else f"INSERT INTO {b.table} VALUES (5) RETURNING a"
    )
    assert b.run(manager.execute_custom_many(sql)) == [(5,)]
    assert b.run(manager.execute_custom_one(sql)) == (5,)
    assert b.saved() == [5, 5]


BLOCKS = {
    "oracle": "BEGIN INSERT INTO {t} VALUES (1); INSERT INTO {t} VALUES (2); END;",
    "mariadb": "BEGIN NOT ATOMIC INSERT INTO {t} VALUES (1); INSERT INTO {t} VALUES (2); END",
    **dict.fromkeys(SQLSERVER, "BEGIN INSERT INTO {t} VALUES (1); INSERT INTO {t} VALUES (2); END"),
}


@pytest.mark.parametrize(("kind", "mode", "pool"), [c for c in CLOSED_BY_THE_CALL if c[0] in BLOCKS])
def test_a_begin_end_block_does_not_open_a_transaction(kind: str, mode: str, pool: bool, bench: Make) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=pool)
    b.run(manager.execute_custom_many(f"/* bloque */ {BLOCKS[kind].format(t=b.table)}"))
    assert b.saved() == [1, 2]


@pytest.mark.parametrize(("kind", "mode", "pool"), [c for c in CLOSED_BY_THE_CALL if c[0] in ("mysql", "mariadb")])
def test_a_procedure_with_several_results_is_saved(kind: str, mode: str, pool: bool, bench: Make) -> None:
    """El driver de MariaDB no admite ``commit()`` con resultados sin leer («Commands out of sync»)."""
    b = bench(kind, mode)
    procedure = f"{b.table}_pr"
    b.admin(f"CREATE PROCEDURE {procedure}() BEGIN INSERT INTO {b.table} VALUES (1); SELECT 1; SELECT 2; END")
    try:
        manager = b.manager(pool=pool)
        assert b.run(manager.execute_custom_many(f"CALL {procedure}()")) == [(1,)]
        assert b.run(manager.execute_custom_one(f"CALL {procedure}()")) == (1,)
        assert b.run(manager.execute_custom_many(f"SELECT COUNT(*) FROM {b.table}")) == [(2,)]
        assert b.saved() == [1, 1]
        if mode == "sync":
            with pytest.raises(QueryTimeoutError):
                manager.execute_custom_many(f"/* {'x' * 9} */ CALL {procedure}()", timeout=1e-9)
        b.finish(manager)
        assert b.saved() == [1, 1]
    finally:
        b.admin(f"DROP PROCEDURE {procedure}")


# --- la transacción es del usuario ----------------------------------------------------------------------------------

#: asyncpg no tiene ``rollback()``: su caso, con ``BEGIN``, está en la prueba siguiente.
USER = [(kind, mode) for kind, mode in ALL if kind != "hsqldb" and (kind, mode) != ("postgresql", "async")]


@pytest.mark.parametrize(("kind", "mode"), USER)
@pytest.mark.parametrize(("end", "kept"), [("rollback", []), ("commit", [1, 7])])
def test_pending_changes_of_the_user_are_kept(kind: str, mode: str, end: str, kept: list[int], bench: Make) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=False)
    if kind == "sqlite":
        b.native(manager, "BEGIN")
    b.native(manager, f"INSERT INTO {b.table} VALUES (7)")
    b.run(manager.execute_custom_many(f"SELECT a FROM {b.table}"))
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (1)"))
    if kind not in ("postgresql",):  # PostgreSQL anula la transacción entera con el error
        with pytest.raises(DatabaseOperationError):
            b.run(manager.execute_custom_many("INSERT INTO zz_no_existe VALUES (1)"))
    b.native(manager, end=end)
    b.finish(manager)
    assert b.saved() == kept


OPENING = {
    "postgresql": [
        "BEGIN",
        "/* x */ start transaction",
        "-- x\nBEGIN ISOLATION LEVEL SERIALIZABLE",
        "SET TRANSACTION READ WRITE",
    ],
    "mysql": ["BEGIN", "/* x */ start transaction", "BEGIN WORK"],
    "mariadb": ["BEGIN", "/* x */ start transaction", "BEGIN WORK"],
    "sqlite": ["BEGIN", "BEGIN IMMEDIATE", "SAVEPOINT s"],
    "oracle": ["SET TRANSACTION READ WRITE"],
}


@pytest.mark.parametrize(
    ("kind", "mode", "begin"),
    [
        (kind, mode, begin)
        for kind, mode in ALL
        for begin in OPENING.get(kind, [])
        # asyncpg confirma cada sentencia: SET TRANSACTION fuera de una transacción no tiene efecto
        if (mode, begin) != ("async", "SET TRANSACTION READ WRITE") or kind == "oracle"
    ],
)
@pytest.mark.parametrize(("end", "kept"), [("COMMIT", [1, 2]), ("ROLLBACK", [])])
def test_a_transaction_opened_with_sql_groups_the_calls(
    kind: str, mode: str, begin: str, end: str, kept: list[int], bench: Make
) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=False)
    for sql in (begin, f"INSERT INTO {b.table} VALUES (1)", f"INSERT INTO {b.table} VALUES (2)"):
        b.run(manager.execute_custom_many(sql))
    if kind != "sqlite":  # con un escritor, la otra conexión no espera
        assert b.saved() == []
    b.run(manager.execute_custom_many(end))
    if kind == "sqlite" and begin.startswith("SAVEPOINT") and end == "ROLLBACK":
        kept = []
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (3)"))  # la siguiente vuelve a confirmar sola
    assert b.saved() == [*kept, 3]


@pytest.mark.parametrize("ending", ["", "; COMMIT"])
def test_with_a_pool_an_unfinished_transaction_warns(
    ending: str, bench: Make, caplog: pytest.LogCaptureFixture
) -> None:
    b = bench("postgresql", "sync")
    manager = b.manager(pool=True)
    with caplog.at_level(logging.WARNING, logger="util_bbdd.executors"):
        for begin in ("BEGIN", "SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"):
            b.run(manager.execute_custom_many(f"{begin}; INSERT INTO {b.table} VALUES (1){ending}"))
    assert sum("use_pool=False" in record.getMessage() for record in caplog.records) == (0 if ending else 2)
    assert b.saved() == ([1, 1] if ending else [])


def test_with_a_pool_a_function_that_writes_in_an_unfinished_transaction_warns(
    bench: Make, caplog: pytest.LogCaptureFixture
) -> None:
    b = bench("postgresql", "sync")
    manager = b.manager(pool=True)
    name = f"{b.table}_f"
    b.admin(f"CREATE FUNCTION {name}() RETURNS int LANGUAGE sql AS 'INSERT INTO {b.table} VALUES (1) RETURNING a'")
    try:
        for text, warns in ((f"BEGIN; SELECT {name}()", 1), ("BEGIN; SELECT 1", 0), (f"SELECT {name}()", 0)):
            caplog.clear()
            b.run(manager.execute_custom_many(text))
            assert sum("use_pool=False" in record.getMessage() for record in caplog.records) == warns, text
        assert b.saved() == [1]  # solo la que no abre transacción
    finally:
        b.admin(f"DROP FUNCTION {name}()")


# --- SQL Server -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", SQLSERVER)
@pytest.mark.parametrize(
    "text",
    [
        "SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED; INSERT INTO {t} VALUES (1)",
        "BEGIN TRAN; INSERT INTO {t} VALUES (1); COMMIT",
    ],
)
def test_sqlserver_with_a_pool_saves_a_text_that_starts_a_transaction(kind: str, text: str, bench: Make) -> None:
    b = bench(kind, "async" if kind == "aioodbc" else "sync")
    b.run(b.manager(pool=True).execute_custom_many(text.format(t=b.table)))
    assert b.saved() == [1]


@pytest.mark.parametrize("kind", SQLSERVER)
@pytest.mark.parametrize(
    ("text", "saved", "warns"),
    [
        ("BEGIN TRAN; INSERT INTO {t} VALUES (1)", [], 1),
        ("SET XACT_ABORT ON; BEGIN TRANSACTION; INSERT INTO {t} VALUES (1)", [], 1),
        ("DECLARE @x int = 1; IF @x = 1 BEGIN TRAN; INSERT INTO {t} VALUES (1)", [], 1),
        ("BEGIN TRAN; INSERT INTO {t} VALUES (1); ROLLBACK", [], 0),
        ("INSERT INTO {t} VALUES (1); COMMIT", [1], 0),
        ("SELECT 1; COMMIT", [], 0),
        ("SET IMPLICIT_TRANSACTIONS ON; INSERT INTO {t} VALUES (1)", [1], 0),
        ("BEGIN TRAN; INSERT INTO {t} VALUES (1); DENY SELECT ON {t} TO guest", [], 1),
    ],
)
def test_sqlserver_with_a_pool_and_the_level_the_text_leaves(
    kind: str, text: str, saved: list[int], warns: int, bench: Make, caplog: pytest.LogCaptureFixture
) -> None:
    """La llamada no falla, avisa solo si se pierde algo y deja la conexión con su transacción para la siguiente."""
    b = bench(kind, "async" if kind == "aioodbc" else "sync")
    manager = b.manager(pool=True, pool_size=1, max_overflow=0)
    b.run(manager.execute_custom_many(text.format(t=b.table)))
    assert sum("use_pool=False" in record.getMessage() for record in caplog.records) == warns
    assert b.saved() == saved
    with pytest.raises(DatabaseOperationError):  # la conexión sigue con transacción: lo primero también se deshace
        b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (7); INSERT INTO zz_no_existe VALUES (1)"))
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (8)"))
    assert b.saved() == [*saved, 8]


@pytest.mark.parametrize("kind", SQLSERVER)
@pytest.mark.parametrize("moment", ["execute", "read_only", "_commit_own", "_transaction_level"])
def test_sqlserver_a_killed_session_costs_one_call(
    kind: str, moment: str, bench: Make, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Con el único hueco del pool: si la conexión cortada volviera como sana, fallarían también las siguientes."""
    b = bench(kind, "async" if kind == "aioodbc" else "sync")
    manager = b.manager(pool=True, pool_size=1, max_overflow=0)
    session = b.run(manager.execute_custom_one("SELECT @@SPID"))[0]
    pending = [session]
    killer = SyncDatabaseManager("sqlserver", _params("pymssql", tmp_path / "k"), use_pool=False)
    killer.get_connection().autocommit(True)  # KILL no se admite dentro de una transacción

    def kill() -> None:
        if pending:
            killer.get_connection().cursor().execute(f"KILL {pending[0]}")
            pending.clear()
            time.sleep(0.3)

    if moment.startswith("_"):
        executor = AsyncQueryExecutor if kind == "aioodbc" else SyncQueryExecutor
        original = getattr(executor, moment)

        def _killed(*args: Any) -> Any:
            kill()
            return original(*args)

        static = isinstance(executor.__dict__[moment], staticmethod)
        monkeypatch.setattr(executor, moment, staticmethod(lambda *a: (kill(), original(*a))[1]) if static else _killed)
    else:
        kill()
    options = {"read_only": True} if moment == "read_only" else {}
    text = "SELECT 1" if options else f"INSERT INTO {b.table} VALUES (1)"
    if moment == "_transaction_level":  # solo se pregunta si el texto lleva transacciones
        text = f"BEGIN TRAN; {text}; COMMIT"
    failures = 0
    for _ in range(4):
        try:
            b.run(manager.execute_custom_many(text, **options))
        except DatabaseOperationError:
            failures += 1
    killer.close()
    assert (failures, pending) == (1, [])
    assert b.saved() == ([] if options else [1, 1, 1])


@pytest.mark.parametrize("kind", SQLSERVER)
def test_sqlserver_without_a_pool_warns_and_does_not_commit(
    kind: str, bench: Make, caplog: pytest.LogCaptureFixture
) -> None:
    b = bench(kind, "async" if kind == "aioodbc" else "sync")
    manager = b.manager(pool=False)
    with caplog.at_level(logging.WARNING, logger="util_bbdd.executors"):
        b.run(manager.execute_custom_many("SELECT 1"))
        assert caplog.records == []
        b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (1)"))
    assert ["no se ha confirmado" in record.getMessage() for record in caplog.records] == [True]
    b.native(manager, end="rollback")
    assert b.saved() == []
    b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (2)"))
    b.native(manager, end="commit")
    assert b.saved() == [2]


@pytest.mark.parametrize("kind", SQLSERVER)
def test_sqlserver_late_errors_undo_the_whole_text(kind: str, bench: Make) -> None:
    b = bench(kind, "async" if kind == "aioodbc" else "sync")
    manager = b.manager(pool=True)
    text = f"INSERT INTO {b.table} VALUES (1); INSERT INTO {b.table} VALUES (1/0);"
    with pytest.raises(DatabaseOperationError):
        b.run(manager.execute_custom_many(text))
    assert b.saved() == []


@pytest.mark.parametrize("kind", SQLSERVER)
def test_a_sqlserver_procedure_without_exec_that_fails_late_saves_nothing(kind: str, bench: Make) -> None:
    b = bench(kind, "async" if kind == "aioodbc" else "sync")
    procedure = f"{b.table}_pr"
    b.admin(
        f"CREATE PROCEDURE {procedure} @last INT AS BEGIN SET NOCOUNT ON; INSERT INTO {b.table} VALUES (1); "
        f"SELECT 1 AS a; INSERT INTO {b.table} VALUES (1 / @last) END"
    )
    try:
        manager = b.manager(pool=True)
        with pytest.raises(DatabaseOperationError):
            b.run(manager.execute_custom_many(f"{procedure} 0"))
        assert b.saved() == []
        assert b.run(manager.execute_custom_many(f"{procedure} 1")) == [(1,)]
        assert b.saved() == [1, 1]
    finally:
        b.admin(f"DROP PROCEDURE {procedure}")


# --- commit que falla, plazo y cancelación --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "mode", "pool"), [c for c in CLOSED_BY_THE_CALL if c[0] in ("postgresql", "oracle", "sqlite")]
)
def test_a_failed_commit_is_an_error(kind: str, mode: str, pool: bool, bench: Make) -> None:
    b = bench(kind, mode)
    parent, child = f"{b.table}_p", f"{b.table}_h"
    b.admin(f"CREATE TABLE {parent} (id INT PRIMARY KEY)")
    b.admin(f"CREATE TABLE {child} (id INT, FOREIGN KEY (id) REFERENCES {parent}(id) DEFERRABLE INITIALLY DEFERRED)")
    try:
        extra = {"isolation_level": "DEFERRED"} if kind == "sqlite" else {}
        manager = b.manager(pool=pool, **extra)
        with pytest.raises(DatabaseOperationError):
            b.run(manager.execute_custom_many(f"INSERT INTO {child} VALUES (1)"))
        b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (1)"))
        assert b.saved() == [1]
        assert b.admin(f"SELECT id FROM {child}") == []
        b.finish(manager)
    finally:
        b.admin(f"DROP TABLE {child}")
        b.admin(f"DROP TABLE {parent}")


#: Una escritura que tarda un segundo y medio (aioodbc se comprueba aparte).
SLOW = {
    "postgresql": "INSERT INTO {t} SELECT 1 FROM pg_sleep(1.5)",
    "mysql": "INSERT INTO {t} SELECT 1 + SLEEP(1.5)",
    "mariadb": "INSERT INTO {t} SELECT 1 + SLEEP(1.5)",
    "oracle": "BEGIN INSERT INTO {t} VALUES (1); DBMS_SESSION.SLEEP(1.5); END;",
    **dict.fromkeys(SQLSERVER[:3], "INSERT INTO {t} VALUES (1); WAITFOR DELAY '00:00:01.500'"),
}


@pytest.mark.parametrize(("kind", "mode", "pool"), [c for c in CLOSED_BY_THE_CALL if c[0] in SLOW])
def test_a_timeout_saves_nothing(kind: str, mode: str, pool: bool, bench: Make) -> None:
    b = bench(kind, mode)
    manager = b.manager(pool=pool)
    with pytest.raises(QueryTimeoutError):
        b.run(manager.execute_custom_result(SLOW[kind].format(t=b.table), timeout=0.4))
    if pool or mode == "sync":  # sin pool, el driver async puede haber cerrado su única conexión
        b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (2)"))
        assert b.saved() == [2]
    b.finish(manager)
    assert 1 not in b.saved()


@pytest.mark.parametrize(("kind", "pool"), [(k, p) for k, m, p in CLOSED_BY_THE_CALL if m == "async" and k in SLOW])
def test_a_cancellation_saves_nothing(kind: str, pool: bool, bench: Make) -> None:
    b = bench(kind, "async")
    manager = b.manager(pool=pool)

    async def _cancel(call: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.create_task(call)
        await asyncio.sleep(0.4)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    b.run(_cancel(manager.execute_custom_many(SLOW[kind].format(t=b.table))))
    if pool:
        b.run(manager.execute_custom_many(f"INSERT INTO {b.table} VALUES (2)"))
        assert b.saved() == [2]
    b.finish(manager)
    assert 1 not in b.saved()
