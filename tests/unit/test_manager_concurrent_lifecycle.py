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
from util_bbdd.exceptions import ConnectionError, DatabaseOperationError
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


def test_close_does_not_wait_forever_for_an_opening_that_hangs() -> None:
    """``connect_timeout`` no cubre todo: aiomysql, por ejemplo, espera sin límite el saludo del servidor."""
    pools = _Counting(PoolFactory.create_async_pool, gated=True)
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:", "close_timeout": 0.05}, pool_factory=pools)

    async def _scenario() -> None:
        pools.arm()
        assert pools.started is not None and pools.gate is not None
        opening = asyncio.create_task(manager.init())
        waiting = asyncio.create_task(manager.execute_custom_many("SELECT 1"))
        await pools.started.wait()
        await manager.close()
        assert not opening.done()

        pools.gate.set()  # el servidor responde tarde: lo abierto se cierra y quien esperaba recibe un error
        for task in (opening, waiting):
            with pytest.raises(DatabaseOperationError, match="se cerró mientras"):
                await task
        assert (pools.calls, pools.open) == (1, 0)
        assert manager.pool_connection is None

        assert len(await manager.execute_custom_many("SELECT 1")) == 1  # se puede volver a abrir
        await manager.close()

    _run(_scenario())
    assert pools.open == 0


def test_the_engine_can_be_requested_while_close_waits_for_a_connection() -> None:
    """Quien tiene una conexión puede pedir el Engine antes de devolverla: con un solo turno, los dos se esperaban."""
    closing = asyncio.Event()
    released = asyncio.Event()

    async def _pool_factory(db_type: str, params: dict[str, Any]) -> Any:
        pool = await PoolFactory.create_async_pool(db_type, params)
        close = pool.close

        async def _close(*args: Any, **kwargs: Any) -> None:
            closing.set()
            await released.wait()  # como un cierre "graceful" con una conexión prestada
            await close(*args, **kwargs)

        pool.close = _close
        return pool

    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, pool_factory=_pool_factory)

    async def _scenario() -> None:
        await manager.init()
        close = asyncio.create_task(manager.close("graceful"))
        await closing.wait()
        engine = await asyncio.wait_for(manager.get_sqlalchemy_engine(), GUARD / 4)
        released.set()
        await close
        assert manager._sqlalchemy_engine is None  # close() cierra también el Engine creado mientras esperaba
        assert engine is not None

    _run(_scenario())


def test_cancelling_close_while_the_engine_closes_leaves_nothing_open() -> None:
    pools = _Counting(PoolFactory.create_async_pool)
    manager = AsyncDatabaseManager("sqlite", {"database": ":memory:"}, pool_factory=pools)
    disposing: list[asyncio.Event] = []
    disposed: list[bool] = []

    class _SlowEngine:
        async def dispose(self) -> None:
            if not disposing:
                disposing.append(asyncio.Event())
                started.set()
                await disposing[0].wait()
            disposed.append(True)

    started = asyncio.Event()

    async def _scenario() -> None:
        await manager.init()
        manager._sqlalchemy_engine = _SlowEngine()
        close = asyncio.create_task(manager.close())
        await started.wait()
        close.cancel()
        with pytest.raises(asyncio.CancelledError):
            await close
        await manager.close()

    _run(_scenario())
    assert pools.open == 0
    assert disposed == [True]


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


def test_sync_close_does_not_wait_forever_for_an_engine_being_created(monkeypatch: pytest.MonkeyPatch) -> None:
    create = SQLAlchemyEngineFactory.create_engine
    started, gate = threading.Event(), threading.Event()
    disposed: list[bool] = []

    def _create(*args: Any, **kwargs: Any) -> Any:
        engine = create(*args, **kwargs)
        dispose = engine.dispose
        engine.dispose = lambda *a, **kw: (dispose(*a, **kw), disposed.append(True))  # type: ignore[method-assign]
        started.set()
        assert gate.wait(GUARD)
        return engine

    monkeypatch.setattr(SQLAlchemyEngineFactory, "create_engine", staticmethod(_create))
    manager = SyncDatabaseManager("sqlite", {"database": ":memory:"})
    results: list[Any] = []

    def _request() -> None:
        try:
            results.append(manager.get_sqlalchemy_engine())
        except Exception as error:
            results.append(error)

    thread = threading.Thread(target=_request, daemon=True)
    thread.start()
    assert started.wait(GUARD)
    manager.close(timeout_seconds=0.05)
    assert disposed == []
    gate.set()
    thread.join(GUARD)

    assert [type(result) for result in results] == [DatabaseOperationError]
    assert disposed == [True]
    assert manager._sqlalchemy_engine is None


class _Pool:
    def __init__(self) -> None:
        self.closed = False

    async def close(self, mode: str = "immediate") -> None:
        self.closed = True


class _SlowPools:
    """Cada apertura espera su propia orden: ``release(i)`` la termina, con un pool o con un error."""

    def __init__(self) -> None:
        self.waiting: list[asyncio.Future[None]] = []
        self.pools: list[_Pool] = []

    async def __call__(self, *_args: Any) -> _Pool:
        gate = asyncio.get_running_loop().create_future()
        self.waiting.append(gate)
        await gate
        self.pools.append(_Pool())
        return self.pools[-1]

    async def started(self, count: int) -> None:
        async with asyncio.timeout(GUARD / 4):
            while len(self.waiting) < count:
                await asyncio.sleep(0)

    @property
    def open(self) -> int:
        return sum(not pool.closed for pool in self.pools)


def _slow_manager() -> tuple[AsyncDatabaseManager, _SlowPools]:
    pools = _SlowPools()
    params = {"database": ":memory:", "close_timeout": 0.05}
    return AsyncDatabaseManager("sqlite", params, pool_factory=pools), pools


def test_a_hung_opening_does_not_block_the_manager_after_close() -> None:
    manager, pools = _slow_manager()

    async def _scenario() -> None:
        hung = asyncio.create_task(manager.init())
        await pools.started(1)
        await manager.close()

        again = asyncio.create_task(manager.init())
        await pools.started(2)
        pools.waiting[1].set_result(None)
        await again
        current = manager.pool_connection

        pools.waiting[0].set_result(None)  # la colgada termina después: cierra lo suyo y no toca lo nuevo
        with pytest.raises(DatabaseOperationError, match="se cerró mientras"):
            await hung
        assert manager.pool_connection is current
        assert pools.open == 1
        await manager.close()

    _run(_scenario())
    assert pools.open == 0


def test_a_discarded_opening_that_fails_does_not_hide_the_next_one_from_close() -> None:
    manager, pools = _slow_manager()

    async def _scenario() -> None:
        first = asyncio.create_task(manager.init())
        await pools.started(1)
        await manager.close()
        second = asyncio.create_task(manager.init())
        await asyncio.sleep(0)
        pools.waiting[0].set_exception(RuntimeError("sin respuesta"))
        with pytest.raises(Exception, match="sin respuesta"):
            await first
        await pools.started(2)

        await manager.close()
        pools.waiting[1].set_result(None)
        with pytest.raises(DatabaseOperationError, match="se cerró mientras"):
            await second

    _run(_scenario())
    assert pools.open == 0


def test_a_close_that_stopped_waiting_does_not_drop_a_new_pool() -> None:
    manager, pools = _slow_manager()

    class _SlowEngine:
        async def dispose(self) -> None:
            await asyncio.sleep(0.1)

    async def _scenario() -> None:
        hung = asyncio.create_task(manager.init())
        await pools.started(1)
        manager._sqlalchemy_engine = _SlowEngine()
        close = asyncio.create_task(manager.close())
        while manager._sqlalchemy_engine is not None:  # close() ya no espera a la apertura y está cerrando el Engine
            await asyncio.sleep(0.005)
        pools.waiting[0].set_result(None)
        with pytest.raises(DatabaseOperationError):
            await hung
        again = asyncio.create_task(manager.init())
        while len(pools.waiting) < 2:
            await asyncio.sleep(0.005)
        pools.waiting[1].set_result(None)
        await asyncio.gather(again, close)
        assert manager.pool_connection is pools.pools[-1]
        await manager.close()

    _run(_scenario())
    assert pools.open == 0


def test_cancelling_the_late_opening_does_not_leave_its_pool_open() -> None:
    manager, pools = _slow_manager()
    closing = asyncio.Event()

    class _SlowClosing(_Pool):
        async def close(self, mode: str = "immediate") -> None:
            closing.set()
            await asyncio.sleep(0.05)
            self.closed = True

    async def _factory(*args: Any) -> _Pool:
        await pools(*args)
        pools.pools[-1] = _SlowClosing()
        return pools.pools[-1]

    manager._pool_factory = _factory

    async def _scenario() -> None:
        hung = asyncio.create_task(manager.init())
        await pools.started(1)
        await manager.close()
        pools.waiting[0].set_result(None)
        await closing.wait()
        hung.cancel()
        with pytest.raises(asyncio.CancelledError):
            await hung

    _run(_scenario())
    assert pools.open == 0


def test_a_hung_sync_engine_does_not_block_the_manager_after_close(monkeypatch: pytest.MonkeyPatch) -> None:
    create = SQLAlchemyEngineFactory.create_engine
    started, gate = threading.Event(), threading.Event()
    calls: list[int] = []

    def _create(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            started.set()
            assert gate.wait(GUARD)
        return create(*args, **kwargs)

    monkeypatch.setattr(SQLAlchemyEngineFactory, "create_engine", staticmethod(_create))
    manager = SyncDatabaseManager("sqlite", {"database": ":memory:"})
    errors: list[Exception] = []

    def _hung() -> None:
        try:
            manager.get_sqlalchemy_engine()
        except Exception as error:
            errors.append(error)

    engines: list[Any] = []
    hung = threading.Thread(target=_hung, daemon=True)
    hung.start()
    assert started.wait(GUARD)
    manager.close(timeout_seconds=0.05)

    again = threading.Thread(target=lambda: engines.append(manager.get_sqlalchemy_engine()), daemon=True)
    again.start()
    again.join(GUARD / 4)
    assert len(engines) == 1

    gate.set()
    hung.join(GUARD)
    assert [type(error) for error in errors] == [DatabaseOperationError]
    assert manager.get_sqlalchemy_engine() is engines[0]
    manager.close()


def test_sync_close_accepts_an_infinite_timeout() -> None:
    manager = SyncDatabaseManager("sqlite", {"database": ":memory:"}, use_pool=False)
    engine = manager.get_sqlalchemy_engine()

    manager.close(timeout_seconds=float("inf"))

    assert engine is not None
    assert manager._sqlalchemy_engine is None


def test_sync_close_with_an_infinite_timeout_waits_for_the_pool() -> None:
    manager = SyncDatabaseManager("sqlite", {"database": ":memory:", "close_timeout": 0.05})
    received: list[float | None] = []
    manager.pool_connection.close = lambda timeout_seconds, force: received.append(timeout_seconds)  # type: ignore

    manager.close(timeout_seconds=float("inf"))

    assert received == [threading.TIMEOUT_MAX]  # None sería el ``close_timeout`` del pool, 0,05 s
