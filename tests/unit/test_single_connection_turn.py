"""Un turno por conexión única: dos hilos sobre la misma conexión no comparten transacción (MP-2, 10.8.0)."""

from __future__ import annotations

import threading
import time

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.exceptions import QueryTimeoutError


@pytest.fixture(params=[False, True], ids=["sin_pool", "con_pool"])
def manager(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[SyncDatabaseManager]:
    """El pool de SQLite tiene una sola conexión: también con él se comparte."""
    with SyncDatabaseManager("sqlite", {"database": str(tmp_path / "t.db")}, use_pool=request.param) as value:
        value.execute_custom_many("CREATE TABLE t (a INTEGER)")
        yield value


class _Paused:
    """Para la consulta de un hilo a la mitad, con la conexión en solo lectura."""

    def __init__(self, manager: SyncDatabaseManager, monkeypatch: pytest.MonkeyPatch) -> None:
        self.inside = threading.Event()
        self.resume = threading.Event()
        executor: Any = manager.sync_query_executor
        original = executor._start_read_only

        def start(conn: Any, prelude: tuple[str, ...]) -> None:
            original(conn, prelude)
            self.inside.set()
            assert self.resume.wait(10)

        monkeypatch.setattr(executor, "_start_read_only", start)


def test_a_write_waits_for_the_read_only_query(manager: SyncDatabaseManager, monkeypatch: pytest.MonkeyPatch) -> None:
    paused = _Paused(manager, monkeypatch)
    with ThreadPoolExecutor(2) as threads:
        reader = threads.submit(manager.execute_custom_many, "SELECT count(*) FROM t", read_only=True)
        assert paused.inside.wait(10)
        writer = threads.submit(manager.execute_custom_many, "INSERT INTO t VALUES (1)")
        time.sleep(0.1)
        assert not writer.done()
        paused.resume.set()
        assert reader.result(10) == [(0,)]
        assert writer.result(10) == []
    assert manager.execute_custom_one("SELECT count(*) FROM t") == (1,)


def test_the_timeout_includes_the_wait(manager: SyncDatabaseManager, monkeypatch: pytest.MonkeyPatch) -> None:
    paused = _Paused(manager, monkeypatch)
    with ThreadPoolExecutor(1) as threads:
        reader = threads.submit(manager.execute_custom_many, "SELECT 1", read_only=True)
        assert paused.inside.wait(10)
        try:
            with pytest.raises(QueryTimeoutError):
                manager.execute_custom_many("SELECT 1", timeout=0.05)
        finally:
            paused.resume.set()
        assert reader.result(10) == [(1,)]
    assert manager.execute_custom_many("SELECT 1", timeout=5) == [(1,)]


def test_catalog_reads_wait_too(manager: SyncDatabaseManager, monkeypatch: pytest.MonkeyPatch) -> None:
    paused = _Paused(manager, monkeypatch)
    with ThreadPoolExecutor(2) as threads:
        reader = threads.submit(manager.execute_custom_many, "SELECT 1", read_only=True)
        assert paused.inside.wait(10)
        tables = threads.submit(manager.get_tables)
        time.sleep(0.1)
        assert not tables.done()
        paused.resume.set()
        reader.result(10)
        assert "t" in str(tables.result(10))


def test_a_nested_call_in_the_same_thread_does_not_block(manager: SyncDatabaseManager) -> None:
    executor: Any = manager.sync_query_executor
    provider = executor.connection_provider
    nested: list[Any] = []

    def provide() -> Any:
        if not nested:
            nested.append(None)
            nested[0] = manager.execute_custom_one("SELECT 2", timeout=5)
        return provider()

    executor.connection_provider = provide
    assert manager.execute_custom_one("SELECT 1", timeout=5) == (1,)
    assert nested == [(2,)]


def test_the_turn_is_released_after_an_error(manager: SyncDatabaseManager) -> None:
    with pytest.raises(Exception, match="no such table"):
        manager.execute_custom_many("SELECT * FROM no_existe")
    with ThreadPoolExecutor(1) as threads:
        assert threads.submit(manager.execute_custom_one, "SELECT 1", timeout=5).result(10) == (1,)
