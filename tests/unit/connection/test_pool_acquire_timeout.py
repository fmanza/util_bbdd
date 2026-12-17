"""``pool_timeout`` acota la espera de una conexión con el pool agotado (hotfix B2, 2026-12-17).

Antes, Oracle sync (``POOL_GETMODE_WAIT`` sin ``wait_timeout``) y los pools async (``acquire()`` sin plazo) esperaban
sin límite: con el pool agotado, la petición no terminaba nunca en lugar de dar ``PoolTimeoutError``.
"""

from __future__ import annotations

import asyncio
import time

from typing import Any

import pytest

from util_bbdd.connection._pool_acquire import acquire_within
from util_bbdd.connection.mariadb.async_pool_connection_mariadb import AsyncMariaDBPool
from util_bbdd.connection.mysql.async_pool_connection_mysql import AsyncMySQLPool
from util_bbdd.connection.oracle.async_pool_connection_oracle import AsyncOraclePool
from util_bbdd.connection.postgresql.async_pool_connection_postgresql import AsyncPostgreSQLPool
from util_bbdd.connection.sqlserver.async_pool_connection_sqlserver import AsyncSQLServerPool
from util_bbdd.exceptions import PoolTimeoutError

ORACLE: dict[str, Any] = {"host": "h", "port": 1521, "user": "u", "password": "p", "service_name": "s"}


class _ExhaustedPool:
    """Pool agotado: ``acquire()`` no termina. Con ``deliver_on_cancel`` entrega la conexión justo al cancelarse."""

    def __init__(self, *, deliver_on_cancel: bool = False) -> None:
        self.deliver_on_cancel = deliver_on_cancel
        self.cancelled = False
        self.released: list[Any] = []

    async def _acquire(self) -> Any:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            if self.deliver_on_cancel:
                return "conexión-tardía"
            raise
        raise AssertionError("inalcanzable")

    def acquire(self) -> Any:
        return self._acquire()

    async def release(self, connection: Any) -> None:
        self.released.append(connection)


class _FreePool:
    def __init__(self, result: Any = "conexión") -> None:
        self.result = result

    async def acquire(self) -> Any:
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result

    async def release(self, connection: Any) -> None:  # pragma: no cover - no se usa
        raise AssertionError("no debe devolverse")


# --- acquire_within --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_exhausted_pool_raises_pool_timeout_after_pool_timeout() -> None:
    pool = _ExhaustedPool()
    start = time.monotonic()

    with pytest.raises(PoolTimeoutError) as info:
        await acquire_within(pool, timeout_seconds=0.05, db_type="postgresql")

    assert time.monotonic() - start < 2
    assert (info.value.timeout_seconds, info.value.db_type) == (0.05, "postgresql")
    assert pool.cancelled is True
    assert pool.released == []


@pytest.mark.asyncio
async def test_free_connection_is_returned() -> None:
    assert await acquire_within(_FreePool(), timeout_seconds=1, db_type="mysql") == "conexión"
    assert await acquire_within(_FreePool(), timeout_seconds=0, db_type="mysql") == "conexión"
    assert await acquire_within(_FreePool(), timeout_seconds=None, db_type="mysql") == "conexión"


@pytest.mark.asyncio
async def test_driver_errors_propagate() -> None:
    with pytest.raises(OSError, match="red caída"):
        await acquire_within(_FreePool(OSError("red caída")), timeout_seconds=1, db_type="mysql")


@pytest.mark.asyncio
async def test_connection_delivered_when_the_wait_expires_goes_back_to_the_pool() -> None:
    pool = _ExhaustedPool(deliver_on_cancel=True)

    with pytest.raises(PoolTimeoutError):
        await acquire_within(pool, timeout_seconds=0.05, db_type="sqlserver")

    assert pool.released == ["conexión-tardía"]


@pytest.mark.asyncio
async def test_caller_cancellation_cancels_the_request_and_returns_a_late_connection() -> None:
    pool = _ExhaustedPool(deliver_on_cancel=True)
    waiter = asyncio.ensure_future(acquire_within(pool, timeout_seconds=30, db_type="mariadb"))
    await asyncio.sleep(0.01)

    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    assert pool.cancelled is True
    assert pool.released == ["conexión-tardía"]


# --- pools async con acquire_within ----------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("pool_cls", "db_type"),
    [
        (AsyncPostgreSQLPool, "postgresql"),
        (AsyncMariaDBPool, "mariadb"),
        (AsyncMySQLPool, "mysql"),
        (AsyncSQLServerPool, "sqlserver"),
    ],
)
async def test_async_pools_time_out_when_exhausted(pool_cls: type, db_type: str) -> None:
    native = _ExhaustedPool()
    pool = pool_cls(native, None, acquire_timeout_seconds=0.05)

    with pytest.raises(PoolTimeoutError) as info:
        await pool.acquire()

    assert info.value.db_type == db_type
    assert native.cancelled is True


@pytest.mark.asyncio
async def test_async_pool_without_acquire_timeout_keeps_waiting() -> None:
    """Sin ``acquire_timeout_seconds`` (constructor anterior) no hay plazo: se mantiene el comportamiento previo."""
    pool = AsyncPostgreSQLPool(_ExhaustedPool(), None)

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(pool.acquire(), timeout=0.05)


@pytest.mark.asyncio
async def test_postgresql_async_create_passes_pool_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncpg

    async def _create_pool(**_kwargs: Any) -> object:
        return object()

    monkeypatch.setattr(asyncpg, "create_pool", _create_pool)
    pool = await AsyncPostgreSQLPool.create(
        {"host": "h", "port": 5432, "user": "u", "password": "p", "database": "d", "pool_timeout": 7}
    )

    assert pool._acquire_timeout_seconds == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("pool_cls", [AsyncMariaDBPool, AsyncMySQLPool])
async def test_aiomysql_pools_create_passes_pool_timeout(pool_cls: type, monkeypatch: pytest.MonkeyPatch) -> None:
    import aiomysql

    async def _create_pool(**_kwargs: Any) -> object:
        return object()

    monkeypatch.setattr(aiomysql, "create_pool", _create_pool)
    pool = await pool_cls.create(
        {"host": "h", "port": 3306, "user": "u", "password": "p", "database": "d", "pool_timeout": 9}
    )

    assert pool._acquire_timeout_seconds == 9


@pytest.mark.asyncio
async def test_sqlserver_async_create_passes_pool_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import aioodbc

    async def _create_pool(**_kwargs: Any) -> object:
        return object()

    monkeypatch.setattr(aioodbc, "create_pool", _create_pool)
    pool = await AsyncSQLServerPool.create(
        {"host": "h", "user": "u", "password": "p", "database": "d", "driver": "pyodbc", "pool_timeout": 11}
    )

    assert pool._acquire_timeout_seconds == 11


# --- Oracle ----------------------------------------------------------------------------------------------------------


def _dpy_4005() -> Exception:
    errors = pytest.importorskip("oracledb.errors")
    error = errors._create_err(errors.ERR_POOL_NO_CONNECTION_AVAILABLE)
    return error.exc_type(error)


def test_is_pool_wait_timeout_recognises_only_dpy_4005() -> None:
    from util_bbdd.connection.oracle._pool import is_pool_wait_timeout

    assert is_pool_wait_timeout(_dpy_4005()) is True
    assert is_pool_wait_timeout(RuntimeError("DPY-4005")) is False
    assert is_pool_wait_timeout(Exception()) is False


def test_oracle_sync_pool_waits_at_most_pool_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    oracledb = pytest.importorskip("oracledb")
    from util_bbdd.connection.oracle import pool_connection_oracle

    captured: dict[str, Any] = {}

    class _Pool:
        def acquire(self) -> Any:
            raise _dpy_4005()

    def _create_pool(**kwargs: Any) -> object:
        captured.update(kwargs)
        return _Pool()

    monkeypatch.setattr(pool_connection_oracle.oracledb, "create_pool", _create_pool)
    pool = pool_connection_oracle.PoolConnection({**ORACLE, "pool_timeout": 4})
    try:
        assert captured["getmode"] == oracledb.POOL_GETMODE_TIMEDWAIT
        assert captured["wait_timeout"] == 4000
        with pytest.raises(PoolTimeoutError) as info:
            pool.get_connection()
        assert (info.value.timeout_seconds, info.value.db_type) == (4.0, "oracle")
    finally:
        pool._closed = True  # sin pool real que cerrar en __del__


def test_oracle_sync_pool_propagates_other_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("oracledb")
    from util_bbdd.connection.oracle import pool_connection_oracle

    class _Pool:
        def acquire(self) -> Any:
            raise OSError("ORA-12541")

    monkeypatch.setattr(pool_connection_oracle.oracledb, "create_pool", lambda **_kw: _Pool())
    pool = pool_connection_oracle.PoolConnection(dict(ORACLE))
    try:
        with pytest.raises(OSError, match="ORA-12541"):
            pool.get_connection()
    finally:
        pool._closed = True


def test_oracle_async_pool_params_use_timed_wait() -> None:
    class _Module:
        POOL_GETMODE_WAIT = 1
        POOL_GETMODE_TIMEDWAIT = 3

        def makedsn(self, host: str, port: int, service_name: str | None = None, sid: str | None = None) -> str:
            return f"{host}:{port}/{service_name or sid}"

    timed = AsyncOraclePool._build_pool_params(_Module(), dict(ORACLE), pool_timeout=6)
    untimed = AsyncOraclePool._build_pool_params(_Module(), dict(ORACLE))

    assert (timed["getmode"], timed["wait_timeout"]) == (3, 6000)
    assert untimed["getmode"] == 1 and "wait_timeout" not in untimed


@pytest.mark.asyncio
async def test_oracle_async_acquire_translates_dpy_4005() -> None:
    class _Native:
        async def acquire(self) -> Any:
            raise _dpy_4005()

    pool = AsyncOraclePool(_Native(), None, acquire_timeout_seconds=6)

    with pytest.raises(PoolTimeoutError) as info:
        await pool.acquire()

    assert (info.value.timeout_seconds, info.value.db_type) == (6, "oracle")
