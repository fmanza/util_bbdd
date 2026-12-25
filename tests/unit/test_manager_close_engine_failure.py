"""COR-17: si falla el cierre del Engine, ``close()`` cierra igualmente el pool e informa de todos los fallos."""

from __future__ import annotations

import asyncio

from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError


class _BrokenEngine:
    """Engine cuyo cierre falla."""

    def dispose(self, close: bool = True) -> None:
        raise RuntimeError("fallo del Engine")


class _BrokenAsyncEngine:
    async def dispose(self) -> None:
        raise RuntimeError("fallo del Engine")


def _fail_after(close: Any) -> Any:
    def _close(*args: Any, **kwargs: Any) -> None:
        close(*args, **kwargs)
        raise RuntimeError("fallo del pool")

    return _close


@pytest.mark.parametrize("pool_fails", [False, True])
def test_sync_close_releases_the_pool(pool_fails: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    manager = SyncDatabaseManager("sqlite", {"database": ":memory:"})
    pool: Any = manager.pool_connection
    if pool_fails:
        monkeypatch.setattr(pool, "close", _fail_after(pool.close))
    manager._sqlalchemy_engine = _BrokenEngine()  # type: ignore[assignment]

    with pytest.raises(DatabaseOperationError) as raised:
        manager.close()

    assert pool._closed
    assert "fallo del Engine" in str(raised.value)
    assert ("fallo del pool" in str(raised.value)) is pool_fails
    assert isinstance(raised.value.__cause__, RuntimeError)
    manager.close()  # no queda nada por cerrar


def test_async_close_releases_the_pool() -> None:
    async def _scenario() -> None:
        manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"})
        await manager.init()
        closed: list[bool] = []
        close = manager.pool_connection.close

        async def _close(*args: Any, **kwargs: Any) -> None:
            await close(*args, **kwargs)
            closed.append(True)

        manager.pool_connection.close = _close
        manager._sqlalchemy_engine = _BrokenAsyncEngine()

        with pytest.raises(DatabaseOperationError, match="fallo del Engine") as raised:
            await manager.close()

        assert closed == [True]
        assert isinstance(raised.value.__cause__, RuntimeError)
        assert manager.pool_connection is None
        await manager.close()  # no queda nada por cerrar

    asyncio.run(_scenario())
