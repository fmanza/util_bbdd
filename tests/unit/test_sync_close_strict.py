"""Unit tests for strict sync close contract (timeout/force/leak-safe)."""

from __future__ import annotations

import importlib
import logging
import sys
import threading
import time
import types

from queue import LifoQueue
from threading import Lock
from typing import Any, cast

import pytest

from util_bbdd.connection.protocols import ConnectionPoolProtocol
from util_bbdd.exceptions import DatabaseOperationError, PoolTimeoutError
from util_bbdd.managers import SyncDatabaseManager


def _import_mariadb_pool_module(monkeypatch: pytest.MonkeyPatch):
    sys.modules.pop("util_bbdd.connection.mariadb.pool_connection_mariadb", None)
    fake_mariadb = types.SimpleNamespace(Connection=object, ConnectionPool=object)
    monkeypatch.setitem(sys.modules, "mariadb", fake_mariadb)
    return importlib.import_module("util_bbdd.connection.mariadb.pool_connection_mariadb")


def _import_oracle_pool_module(monkeypatch: pytest.MonkeyPatch):
    sys.modules.pop("util_bbdd.connection.oracle.pool_connection_oracle", None)
    fake_oracledb = types.SimpleNamespace(ConnectionPool=object)
    monkeypatch.setitem(sys.modules, "oracledb", fake_oracledb)
    return importlib.import_module("util_bbdd.connection.oracle.pool_connection_oracle")


class _BlockingCloseWithTerminate:
    def __init__(self) -> None:
        self.terminated = False

    def close(self) -> None:
        threading.Event().wait()

    def terminate(self) -> None:
        self.terminated = True


class _BlockingOracleClose:
    def __init__(self) -> None:
        self.force_used = False

    def close(self, force: bool = False) -> None:
        if force:
            self.force_used = True
            return
        threading.Event().wait()


class _BlockingClose:
    def close(self) -> None:
        threading.Event().wait()


class _CountedConnection:
    def __init__(self) -> None:
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1


class _PoolForManager:
    def __init__(self) -> None:
        self.called_with: tuple[float | None, bool] | None = None

    def get_connection(self) -> Any:
        raise NotImplementedError

    def close_connection(self, connection: Any) -> None:
        _ = connection

    def close(self, timeout_seconds: float | None = None, force: bool = False) -> None:
        self.called_with = (timeout_seconds, force)
        raise RuntimeError("pool close failed")


class _CursorForManager:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _ConnForManager:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_mariadb_pool_force_close_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _import_mariadb_pool_module(monkeypatch)
    pool_connection_class = module.PoolConnection

    pool = object.__new__(pool_connection_class)
    pool.logger = logging.getLogger(__name__)
    pool._closed = False
    pool._close_timeout_seconds = 0.01
    fake_pool = _BlockingCloseWithTerminate()
    pool.pool = cast(Any, fake_pool)

    pool.close(timeout_seconds=None, force=True)

    assert fake_pool.terminated is True
    assert pool.pool is None


def test_postgresql_pool_force_close_on_timeout() -> None:
    from util_bbdd.connection.postgresql.pool_connection_postgresql import PoolConnection

    pool = object.__new__(PoolConnection)
    pool.logger = logging.getLogger(__name__)
    pool._closed = False
    pool._close_timeout_seconds = 0.01
    fake_pool = _BlockingCloseWithTerminate()
    pool.pool = cast(Any, fake_pool)

    pool.close(timeout_seconds=None, force=True)

    assert fake_pool.terminated is True
    assert pool.pool is None


def test_oracle_pool_force_close_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _import_oracle_pool_module(monkeypatch)
    pool_connection_class = module.PoolConnection

    pool = object.__new__(pool_connection_class)
    pool.logger = logging.getLogger(__name__)
    pool._closed = False
    pool._close_timeout_seconds = 0.01
    fake_pool = _BlockingOracleClose()
    pool.pool = cast(Any, fake_pool)

    pool.close(timeout_seconds=None, force=True)

    assert fake_pool.force_used is True
    assert pool.pool is None


def test_sqlite_pool_raises_timeout_without_force() -> None:
    from util_bbdd.connection.sqlite.pool_connection_sqlite import PoolConnection

    pool = object.__new__(PoolConnection)
    pool.logger = logging.getLogger(__name__)
    pool._closed = False
    pool._close_timeout_seconds = 0.01
    pool.connection = _BlockingClose()

    with pytest.raises(PoolTimeoutError):
        pool.close(timeout_seconds=None, force=False)


def test_sqlserver_pool_close_also_closes_leased_connections() -> None:
    from util_bbdd.connection.sqlserver.pool_connection_sqlserver import PoolConnection

    available_conn = _CountedConnection()
    leased_conn = _CountedConnection()

    pool = object.__new__(PoolConnection)
    pool.logger = logging.getLogger(__name__)
    pool._closed = False
    pool._close_timeout_seconds = 0.1
    pool.pool_size = 1
    pool.max_overflow = 1
    pool.pool_timeout = 1
    pool._available = LifoQueue(maxsize=1)
    pool._available.put_nowait(available_conn)
    pool._lock = Lock()
    pool._total_connections = 2
    pool._leased_connections = {id(leased_conn): leased_conn}
    pool._created_at = {}
    pool._idle_since = {}

    pool.close(timeout_seconds=None, force=False)

    assert available_conn.close_calls == 1
    assert leased_conn.close_calls == 1
    assert pool._leased_connections == {}
    assert pool._total_connections == 0


def test_database_manager_close_propagates_errors_and_attempts_all_resources() -> None:
    fake_pool = _PoolForManager()
    manager = object.__new__(SyncDatabaseManager)
    manager.logger = logging.getLogger(__name__)
    manager.db_type = "sqlite"
    manager._default_close_timeout_seconds = 0.1
    manager.pool_connection = cast(ConnectionPoolProtocol, fake_pool)
    manager.cursor = _CursorForManager()
    manager._connection = _ConnForManager()

    with pytest.raises(DatabaseOperationError):
        manager.close(timeout_seconds=None, force=False)

    assert manager.pool_connection is None
    assert manager.cursor is None
    assert manager._connection is None
    assert fake_pool.called_with == (0.1, False)


class _BusyOraclePool:
    """Como el pool de python-oracledb: sin ``force`` no se cierra mientras haya conexiones prestadas."""

    def __init__(self) -> None:
        self.busy = True
        self.open = True

    def close(self, force: bool = False) -> None:
        if not self.open:
            raise RuntimeError("DPY-1002: connection pool is not open")
        if self.busy and not force:
            raise RuntimeError("DPY-1005: connection pool cannot be closed because connections are busy")
        self.open = False


def _oracle_manager(monkeypatch: pytest.MonkeyPatch, native: Any) -> SyncDatabaseManager:
    pool = object.__new__(_import_oracle_pool_module(monkeypatch).PoolConnection)
    pool.logger = logging.getLogger(__name__)
    pool._closed = False
    pool._close_timeout_seconds = 0.05
    pool.pool = native
    manager = object.__new__(SyncDatabaseManager)
    manager.logger = logging.getLogger(__name__)
    manager.db_type = "oracle"
    manager._default_close_timeout_seconds = 0.05
    manager.pool_connection = cast(ConnectionPoolProtocol, pool)
    manager.cursor = None
    manager._connection = None
    return manager


@pytest.mark.parametrize("force", [True, False])
def test_oracle_close_can_be_repeated_after_it_fails(monkeypatch: pytest.MonkeyPatch, force: bool) -> None:
    """Con conexiones prestadas el cierre falla; antes se soltaba el pool y repetirlo no hacía nada."""
    native = _BusyOraclePool()
    manager = _oracle_manager(monkeypatch, native)
    with pytest.raises(DatabaseOperationError):
        manager.close()
    assert native.open and manager.pool_connection is not None

    native.busy = force  # sin force, después de devolver las conexiones
    manager.close(force=force)
    assert not native.open
    assert manager.pool_connection is None
    manager.close()  # cerrado: no hace nada


def test_oracle_close_repeated_after_a_timeout_that_ended_closing(monkeypatch: pytest.MonkeyPatch) -> None:
    native = _BusyOraclePool()
    blocked = _BlockingOracleClose()
    manager = _oracle_manager(monkeypatch, blocked)
    pool = cast(Any, manager.pool_connection)
    with pytest.raises(DatabaseOperationError):
        manager.close()
    native.open = False
    pool.pool = native
    manager.close()
    assert manager.pool_connection is None


def test_oracle_forced_close_that_fails_is_not_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Broken:
        def close(self, force: bool = False) -> None:
            raise RuntimeError("DPY-4011: the database or network closed the connection")

    manager = _oracle_manager(monkeypatch, _Broken())
    with pytest.raises(DatabaseOperationError):
        manager.close(force=True)
    assert manager.pool_connection is None


class _SlowOraclePool:
    """El primer cierre agota su tiempo, pero termina antes de que empiece el forzado."""

    def __init__(self) -> None:
        self.closed = threading.Event()
        self.calls = 0

    def close(self, force: bool = False) -> None:
        self.calls += 1
        if self.calls == 1:
            time.sleep(0.2)
            self.closed.set()
            return
        assert self.closed.wait(5)
        raise RuntimeError("DPY-1002: connection pool is not open")


def test_oracle_forced_close_accepts_that_the_first_one_finished_late(monkeypatch: pytest.MonkeyPatch) -> None:
    native = _SlowOraclePool()
    _oracle_manager(monkeypatch, native).close(force=True)
    assert native.calls == 2
