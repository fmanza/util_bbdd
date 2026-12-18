"""``BulkCrud.bulk_*_from_chunks(parallel=...)`` y ``ParallelBulkLoader.load_chunks`` (9.1.0, L3.5, D-05).

Como en ``test_crud_parallel.py``: SQLite admite un solo escritor, así que los tests que necesitan varios hilos quitan
SQLite de ``SINGLE_WRITER_DIALECTS`` y usan una BD en fichero (las transacciones se serializan en el lock de SQLite).
"""

from __future__ import annotations

import threading

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Column, Engine, Integer, MetaData, String, Table, create_engine, text

from util_bbdd.bulk import BulkCrud, ParallelLoadResult
from util_bbdd.bulk._execution import parallel_planner
from util_bbdd.bulk._execution.parallel_loader import ParallelBulkLoader
from util_bbdd.bulk.options import AuditOptions, ParallelOptions
from util_bbdd.exceptions import ParallelLoadError


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}", connect_args={"timeout": 30})
    metadata = MetaData()
    Table("items", metadata, Column("id", Integer, primary_key=True), Column("v", String(20)))
    metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def several_writers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parallel_planner, "SINGLE_WRITER_DIALECTS", frozenset())


def _items(ids: range | list[int], value: str = "x") -> pd.DataFrame:
    return pd.DataFrame({"id": list(ids), "v": [f"{value}{i}" for i in ids]})


def _chunks(start: int, stop: int, size: int, value: str = "x") -> Iterator[pd.DataFrame]:
    for first in range(start, stop, size):
        yield _items(range(first, min(first + size, stop)), value)


def _rows(engine: Engine) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text("SELECT * FROM items ORDER BY 1"))]


def _crud(engine: Engine) -> BulkCrud:
    return BulkCrud(engine, audit=AuditOptions(warn_if_disabled=False))


@pytest.mark.usefixtures("several_writers")
class TestChunksInParallel:
    def test_insert_counts_every_chunk(self, engine: Engine) -> None:
        crud = _crud(engine)
        total = crud.bulk_insert_from_chunks(_chunks(1, 26, 4), "items", parallel=ParallelOptions(max_workers=3))

        assert total == 25
        assert [row[0] for row in _rows(engine)] == list(range(1, 26))
        result = crud.last_parallel_result
        assert isinstance(result, ParallelLoadResult)
        assert len(result.partition_results) == 7  # un PartitionResult por bloque
        assert sorted(pr.index for pr in result.partition_results) == list(range(7))

    def test_empty_chunks_are_skipped(self, engine: Engine) -> None:
        chunks = [_items([1, 2]), _items([]), _items([3])]
        total = _crud(engine).bulk_insert_from_chunks(iter(chunks), "items", parallel=ParallelOptions(max_workers=2))
        assert total == 3

    def test_update_and_delete(self, engine: Engine) -> None:
        crud = _crud(engine)
        crud.bulk_insert_from_chunks(_chunks(1, 11, 3), "items")
        updated = crud.bulk_update_from_chunks(_chunks(1, 11, 3, "y"), "items", parallel=ParallelOptions(max_workers=2))
        assert updated == 10
        assert {row[1] for row in _rows(engine)} == {f"y{i}" for i in range(1, 11)}

        deleted = crud.bulk_delete_from_chunks(
            (chunk[["id"]] for chunk in _chunks(1, 7, 2)), "items", parallel=ParallelOptions(max_workers=2)
        )
        assert deleted == 6
        assert [row[0] for row in _rows(engine)] == [7, 8, 9, 10]

    def test_failed_chunk_raises_and_the_others_stay_committed(self, engine: Engine) -> None:
        crud = _crud(engine)
        crud.bulk_insert_from_chunks(iter([_items([5])]), "items")
        with pytest.raises(ParallelLoadError) as info:
            crud.bulk_insert_from_chunks(_chunks(1, 13, 4), "items", parallel=ParallelOptions(max_workers=2))

        result = info.value.result
        assert len(result.partition_errors) == 1  # el bloque 5..8 choca con la PK 5 y se deshace entero
        assert [row[0] for row in _rows(engine)] == [1, 2, 3, 4, 5, 9, 10, 11, 12]

    def test_without_parallel_nothing_changes(self, engine: Engine) -> None:
        crud = _crud(engine)
        assert crud.bulk_insert_from_chunks(_chunks(1, 6, 2), "items") == 5
        assert crud.last_parallel_result is None


class TestSerialWhenThePlanGivesOneThread:
    """Con un hilo (SQLite, ``require_atomic``, ``mode="off"``…) la vía por bloques sigue en serie y atómica."""

    @pytest.mark.parametrize(
        "options",
        [ParallelOptions(max_workers=2), ParallelOptions(max_workers=2, require_atomic=True)],
        ids=["un_escritor", "require_atomic"],
    )
    def test_a_failing_chunk_rolls_back_the_whole_sequence(
        self, engine: Engine, options: ParallelOptions, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if options.require_atomic:  # que el motor no sea el motivo
            monkeypatch.setattr(parallel_planner, "SINGLE_WRITER_DIALECTS", frozenset())
        crud = _crud(engine)
        crud.bulk_insert_from_chunks(iter([_items([5])]), "items")
        with pytest.raises(Exception) as info:
            crud.bulk_insert_from_chunks(_chunks(1, 13, 4), "items", parallel=options)

        assert not isinstance(info.value, ParallelLoadError)
        assert [row[0] for row in _rows(engine)] == [5]
        assert crud.last_parallel_result is None


class TestBoundedReading:
    def test_never_reads_more_than_twice_the_workers_ahead(
        self, engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Con hilos bloqueados, el generador no se consume más allá de ``2 × hilos`` bloques pendientes."""
        monkeypatch.setattr(parallel_planner, "SINGLE_WRITER_DIALECTS", frozenset())
        release = threading.Event()
        produced: list[int] = []
        original = ParallelBulkLoader._load_partition

        def slow(self: ParallelBulkLoader, *args: Any, **kwargs: Any) -> Any:
            assert release.wait(timeout=30)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(ParallelBulkLoader, "_load_partition", slow)

        def chunks() -> Iterator[pd.DataFrame]:
            for index in range(10):
                produced.append(index)
                yield _items([index + 1])

        loader = ParallelBulkLoader(
            engine, audit=AuditOptions(warn_if_disabled=False), parallel=ParallelOptions(max_workers=2)
        )
        outcome: dict[str, ParallelLoadResult] = {}
        worker = threading.Thread(
            target=lambda: outcome.setdefault("r", loader.load_chunks("insert", "items", chunks()))
        )
        worker.start()
        try:
            worker.join(timeout=1)
            # 4 enviados (2 × 2 hilos) + 1 leído y a la espera de hueco
            assert len(produced) <= 5
        finally:
            release.set()
            worker.join(timeout=60)
        assert outcome["r"].total_rows == 10
        assert len(_rows(engine)) == 10
