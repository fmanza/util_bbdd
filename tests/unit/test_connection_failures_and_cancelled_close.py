"""Pool que no se abre, Engine con la consulta de prueba fallida y ``close()`` cancelado (M-4, MP-3 a MP-5, 10.8.0)."""

from __future__ import annotations

import asyncio
import logging

from pathlib import Path
from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import ConnectionError, DatabaseConfigurationError, PoolOpeningError
from util_bbdd.factory.async_sqlalchemy_engine_factory import AsyncSQLAlchemyEngineFactory
from util_bbdd.factory.pool_factory import PoolFactory
from util_bbdd.factory.sqlalchemy_engine_factory import SQLAlchemyEngineFactory
from util_bbdd.managers._manager_lifecycle import close_async_resources

PARAMS = {"host": "127.0.0.1", "port": 1, "user": "u", "password": "p", "database": "d"}


class Error(Exception):
    """Clase base de los errores de un driver (DB-API)."""


class _DriverError(Error): ...


def _manager_with_pool_error(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(PoolFactory, "create_pool", fail)
    SyncDatabaseManager("postgresql", dict(PARAMS))


@pytest.mark.parametrize("error", [_DriverError("no responde"), OSError("red"), TimeoutError("plazo")])
def test_pool_that_does_not_open(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    with pytest.raises(ConnectionError) as raised:
        _manager_with_pool_error(monkeypatch, error)
    assert isinstance(raised.value, PoolOpeningError)
    assert not isinstance(raised.value, DatabaseConfigurationError)  # 11.0.0
    assert raised.value.code == "DATABASE_CONFIGURATION_ERROR"
    assert raised.value.__cause__ is error
    assert raised.value.db_type == "postgresql"


@pytest.mark.parametrize(
    ("db_type", "driver", "extra"),
    [
        ("postgresql", "psycopg", {"pool_timeout": 3}),
        ("mariadb", "mariadb", {}),
        ("mysql", "pymysql", {}),
        ("oracle", "oracledb", {"service_name": "x"}),
        ("sqlserver", "pymssql", {"driver": "pymssql"}),
    ],
)
def test_a_closed_port_is_a_connection_error(db_type: str, driver: str, extra: dict[str, Any]) -> None:
    """Con el driver real, sin servidor: nada escucha en el puerto 1."""
    pytest.importorskip(driver)
    params = {**PARAMS, "connect_timeout": 2, **extra}
    if db_type == "oracle":
        del params["database"]
    with pytest.raises(PoolOpeningError) as raised:
        SyncDatabaseManager(db_type, params)
    assert isinstance(raised.value, ConnectionError) and not isinstance(raised.value, DatabaseConfigurationError)


@pytest.mark.parametrize("error", [TypeError("x"), KeyError("x"), RuntimeError("x"), ImportError("x")])
def test_a_programming_error_keeps_its_class(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    with pytest.raises(DatabaseConfigurationError) as raised:
        _manager_with_pool_error(monkeypatch, error)
    assert not isinstance(raised.value, ConnectionError)


def test_sync_engine_is_disposed_if_its_test_query_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    disposed: list[Any] = []
    from sqlalchemy.engine import Engine

    original = Engine.dispose
    monkeypatch.setattr(Engine, "dispose", lambda self, close=True: (disposed.append(self), original(self, close))[1])
    monkeypatch.setattr(SQLAlchemyEngineFactory, "_get_test_query", staticmethod(lambda _db: "SELECT * FROM no_existe"))
    params = {"database": str(tmp_path / "t.db")}
    with pytest.raises(ConnectionError):
        SQLAlchemyEngineFactory.create_engine("sqlite", params, params["database"])
    assert len(disposed) == 1


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.asyncio
async def test_async_engine_is_disposed_if_its_test_query_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancelled: bool
) -> None:
    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

    disposed: list[Any] = []
    original = AsyncEngine.dispose

    async def dispose(self: AsyncEngine, close: bool = True) -> None:
        await original(self, close)
        disposed.append(self)

    started = asyncio.Event()

    async def execute(*_args: Any, **_kwargs: Any) -> Any:
        started.set()
        if not cancelled:
            raise _DriverError("no responde")
        await asyncio.sleep(60)

    monkeypatch.setattr(AsyncEngine, "dispose", dispose)
    monkeypatch.setattr(AsyncConnection, "execute", execute)
    params = {"database": str(tmp_path / "t.db")}
    task = asyncio.create_task(AsyncSQLAlchemyEngineFactory.create_engine("sqlite", params, params["database"]))
    await started.wait()
    if cancelled:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if cancelled else ConnectionError):
        await task
    assert len(disposed) == 1


class _Slow:
    """Pool, conexión o Engine que tarda en cerrarse."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.closed = 0

    async def close(self, mode: str | None = None) -> None:
        self.started.set()
        await self.finish.wait()
        self.closed += 1

    dispose = close


@pytest.mark.parametrize("resource", ["pool_connection", "connection"])
@pytest.mark.asyncio
async def test_cancelled_close_finishes_closing(resource: str) -> None:
    slow = _Slow()
    resources: dict[str, Any] = {"pool_connection": None, "connection": None, resource: slow}
    task = asyncio.create_task(
        close_async_resources(**resources, close_mode="immediate", logger=logging.getLogger("prueba"))
    )
    await slow.started.wait()
    task.cancel()
    await asyncio.sleep(0)
    slow.finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert slow.closed == 1


@pytest.mark.asyncio
async def test_the_next_close_disposes_the_engine_left_by_a_cancelled_one(tmp_path: Path) -> None:
    manager = AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "t.db")})
    first, second = _Slow(), _Slow()
    manager._sqlalchemy_engine = first
    task = asyncio.create_task(manager.close())
    await first.started.wait()
    manager._sqlalchemy_engine = second  # otra tarea ya ha pedido uno nuevo
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (first.closed, second.closed) == (0, 0)

    first.finish.set()
    second.finish.set()
    await manager.close()
    assert (first.closed, second.closed) == (1, 1)
    await manager.close()
    assert (first.closed, second.closed) == (1, 1)


@pytest.mark.asyncio
async def test_an_engine_that_fails_to_close_does_not_stop_the_others(tmp_path: Path) -> None:
    class Broken:
        async def dispose(self) -> None:
            raise RuntimeError("no se cierra")

    manager = AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "t.db")})
    slow = _Slow()
    slow.finish.set()
    manager._undisposed_engines.append(Broken())
    manager._sqlalchemy_engine = slow
    with pytest.raises(Exception, match="no se cierra"):
        await manager.close()
    assert slow.closed == 1
    await manager.close()


@pytest.mark.asyncio
async def test_async_manager_reopens_after_close(tmp_path: Path) -> None:
    """D-8: comportamiento documentado."""
    manager = AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "t.db")})
    assert await manager.execute_custom_one("SELECT 1") == (1,)
    await manager.close()
    assert await manager.execute_custom_one("SELECT 2") == (2,)
    await manager.close()


def test_pool_whose_driver_error_comes_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    """SQL Server: el pool lanza ``ConnectionError`` con el error del driver en ``__cause__``."""
    wrapped = ConnectionError("Error conectando", db_type="sqlserver", details="no responde")
    wrapped.__cause__ = cause = _DriverError("no responde")
    with pytest.raises(PoolOpeningError) as raised:
        _manager_with_pool_error(monkeypatch, wrapped)
    assert (raised.value.code, raised.value.message, raised.value.details) == (
        "CONNECTION_ERROR",
        "Error conectando",
        "no responde",
    )
    assert raised.value.__cause__ is cause

    plain = ConnectionError("Falta oracle_client_path", db_type="oracle")
    with pytest.raises(ConnectionError) as kept:
        _manager_with_pool_error(monkeypatch, plain)
    assert kept.value is plain
