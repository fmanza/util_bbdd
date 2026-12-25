"""COR-05: abrir o cerrar un manager desde varias tareas o hilos a la vez no duplica ni deja abiertos sus recursos.

Las esperas usan ``Event`` y ``Barrier``: el orden entre tareas e hilos es siempre el mismo, sin pausas por tiempo.
"""

from __future__ import annotations

import asyncio
import threading

from pathlib import Path
from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.connection.factory import ConnectionFactory
from util_bbdd.exceptions import ConnectionError
from util_bbdd.factory import AsyncSQLAlchemyEngineFactory, SQLAlchemyEngineFactory
from util_bbdd.factory.pool_factory import PoolFactory

#: Plazo para que un bloqueo mutuo falle la prueba en vez de colgarla. No interviene si todo va bien.
GUARD = 20.0


class _Counting:
    """Factoría que cuenta lo que abre y lo que se cierra; con ``gate``, cada apertura espera a que se abra."""

    def __init__(self, create: Any, *, gated: bool = False) -> None:
        self._create = create
        self._gated = gated
        self.calls = 0
        self.open = 0
        self.started: asyncio.Event | None = None
        self.gate: asyncio.Event | None = None

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self._gated:
            assert self.started is not None and self.gate is not None
            self.started.set()
            await self.gate.wait()
        resource = await self._create(*args, **kwargs)
        self.open += 1
        close = resource.close

        async def _close(*a: Any, **kw: Any) -> None:
            await close(*a, **kw)
            self.open -= 1

        resource.close = _close
        return resource

    def arm(self) -> None:
        self.started, self.gate = asyncio.Event(), asyncio.Event()


def _run(coroutine: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coroutine, GUARD))


def test_simultaneous_queries_open_a_single_pool() -> None:
    pools = _Counting(PoolFactory.create_async_pool)
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, pool_factory=pools)

    async def _scenario() -> list[Any]:
        await asyncio.gather(*(manager.execute_custom_many(f"CREATE TABLE t{i} (a INTEGER)") for i in range(5)))
        tables = await manager.execute_custom_many("SELECT count(*) FROM sqlite_master")
        await manager.close()
        return tables

    assert [tuple(row) for row in _run(_scenario())] == [(5,)]  # con un pool por tarea, cada una veía su propia base
    assert (pools.calls, pools.open) == (1, 0)


def test_simultaneous_queries_open_a_single_connection_without_pool() -> None:
    connections = _Counting(ConnectionFactory.create_async_connection)
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, use_pool=False, connection_factory=connections)

    async def _scenario() -> None:
        await asyncio.gather(*(manager.execute_custom_many("SELECT 1") for _ in range(5)))
        await manager.close()

    _run(_scenario())
    assert (connections.calls, connections.open) == (1, 0)


def test_close_waits_for_the_opening_in_progress() -> None:
    """Antes ``close()`` no veía el pool que se estaba abriendo: quedaba abierto en un manager ya cerrado."""
    pools = _Counting(PoolFactory.create_async_pool, gated=True)
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, pool_factory=pools)

    async def _scenario() -> None:
        pools.arm()
        assert pools.started is not None and pools.gate is not None
        opening = asyncio.create_task(manager.init())
        await pools.started.wait()
        closing = asyncio.create_task(manager.close())
        await asyncio.sleep(0)  # deja que close() llegue hasta donde pueda
        pools.gate.set()
        await opening
        await closing

    _run(_scenario())
    assert (pools.calls, pools.open) == (1, 0)
    assert manager.pool_connection is None


def test_cancelling_the_first_opening_does_not_break_the_others() -> None:
    pools = _Counting(PoolFactory.create_async_pool, gated=True)
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, pool_factory=pools)

    async def _scenario() -> Any:
        pools.arm()
        assert pools.started is not None and pools.gate is not None
        first = asyncio.create_task(manager.init())
        await pools.started.wait()
        second = asyncio.create_task(manager.execute_custom_many("SELECT 1"))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        pools.gate.set()
        rows = await second
        await manager.close()
        return rows

    assert [tuple(row) for row in _run(_scenario())] == [(1,)]
    assert pools.open == 0


def test_those_waiting_share_the_failure_and_a_later_call_tries_again() -> None:
    """Con el servidor caído, cada tarea agotaba su plazo detrás de la anterior si solo se turnaban."""
    calls = 0
    release: dict[str, asyncio.Event] = {}

    async def _pool_factory(db_type: str, params: dict[str, Any]) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            await release["event"].wait()
            raise ConnectionError("servidor caído", db_type=db_type)
        return await PoolFactory.create_async_pool(db_type, params)

    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, pool_factory=_pool_factory)

    async def _scenario() -> list[Any]:
        release["event"] = asyncio.Event()
        tasks = [asyncio.create_task(manager.init()) for _ in range(10)]
        await asyncio.sleep(0)
        release["event"].set()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert calls == 1
        await manager.init()
        await manager.close()
        return results

    results = _run(_scenario())
    assert [type(result) for result in results] == [ConnectionError] * 10
    assert calls == 2


def test_the_manager_can_be_reused_in_another_event_loop() -> None:
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"})

    async def _scenario() -> Any:
        rows = await asyncio.gather(*(manager.execute_custom_many("SELECT 1") for _ in range(3)))
        await manager.close()
        return rows

    assert _run(_scenario()) == _run(_scenario())


def test_simultaneous_calls_share_one_async_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[Any] = []
    create = AsyncSQLAlchemyEngineFactory.create_engine

    async def _create(*args: Any, **kwargs: Any) -> Any:
        engine = await create(*args, **kwargs)
        created.append(engine)
        return engine

    monkeypatch.setattr(AsyncSQLAlchemyEngineFactory, "create_engine", staticmethod(_create))
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"})

    async def _scenario() -> list[Any]:
        engines = await asyncio.gather(*(manager.get_sqlalchemy_engine() for _ in range(3)))
        await manager.close()
        return engines

    engines = _run(_scenario())
    assert len(created) == 1
    assert all(engine is created[0] for engine in engines)


def _call_from_threads(action: Any, count: int) -> list[Any]:
    """``action`` en ``count`` hilos que salen a la vez; devuelve lo que devolvió o lanzó cada uno."""
    barrier = threading.Barrier(count)
    results: list[Any] = [None] * count

    def _work(index: int) -> None:
        barrier.wait(GUARD)
        try:
            results[index] = action()
        except Exception as error:
            results[index] = error

    threads = [threading.Thread(target=_work, args=(index,), daemon=True) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(GUARD)
        assert not thread.is_alive()
    return results


def test_threads_share_one_sync_engine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    created: list[Any] = []
    create = SQLAlchemyEngineFactory.create_engine
    entered: list[int] = []
    #: El primero espera a que otro hilo entre también a crear: con un solo Engine no entra nadie y vence el plazo.
    another = threading.Event()

    def _create(*args: Any, **kwargs: Any) -> Any:
        entered.append(threading.get_ident())
        if len(entered) > 1:
            another.set()
        another.wait(0.3)
        engine = create(*args, **kwargs)
        created.append(engine)
        return engine

    monkeypatch.setattr(SQLAlchemyEngineFactory, "create_engine", staticmethod(_create))
    with SyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}) as manager:
        engines = _call_from_threads(manager.get_sqlalchemy_engine, 4)

    assert len(created) == 1
    assert all(engine is created[0] for engine in engines)


def test_the_sync_engine_can_be_requested_again_after_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    create = SQLAlchemyEngineFactory.create_engine
    calls = 0

    def _create(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("servidor caído", db_type="sqlite")
        return create(*args, **kwargs)

    monkeypatch.setattr(SQLAlchemyEngineFactory, "create_engine", staticmethod(_create))
    with SyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
        with pytest.raises(ConnectionError):
            manager.get_sqlalchemy_engine()
        assert manager.get_sqlalchemy_engine() is manager.get_sqlalchemy_engine()
    assert calls == 2
