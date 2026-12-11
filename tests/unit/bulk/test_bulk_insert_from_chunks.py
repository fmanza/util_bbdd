"""Tests del streaming bulk_insert_from_chunks (carga de gran volumen)."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from unittest.mock import patch

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine

import util_bbdd.bulk.crud as crud_mod

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd.bulk._models import MaintenanceScopeResult
from util_bbdd.bulk.crud import BulkCrud
from util_bbdd.bulk.options import BatchOptions
from util_bbdd.exceptions import OperationCancelledError
from util_bbdd.progress import CancellationToken


def _make_sqlite_engine() -> Engine:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
    return engine


def _count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.exec_driver_sql("SELECT COUNT(*) FROM items").scalar() or 0)


class TestBulkInsertFromChunks:
    def test_inserts_all_rows_from_multiple_chunks(self) -> None:
        engine = _make_sqlite_engine()
        crud = BulkCrud(engine, batch=BatchOptions(chunk_size=2))
        chunks = [
            pd.DataFrame({"id": [1, 2], "name": ["a", "b"]}),
            pd.DataFrame({"id": [3, 4], "name": ["c", "d"]}),
            pd.DataFrame({"id": [5], "name": ["e"]}),
        ]

        total = crud.bulk_insert_from_chunks(iter(chunks), "items")

        assert total == 5
        assert _count(engine) == 5

    def test_returns_zero_for_no_chunks(self) -> None:
        engine = _make_sqlite_engine()
        crud = BulkCrud(engine)
        assert crud.bulk_insert_from_chunks(iter([]), "items") == 0
        assert _count(engine) == 0

    def test_skips_empty_chunks(self) -> None:
        engine = _make_sqlite_engine()
        crud = BulkCrud(engine)
        chunks = [
            pd.DataFrame({"id": [], "name": []}),
            pd.DataFrame({"id": [1], "name": ["a"]}),
        ]
        total = crud.bulk_insert_from_chunks(iter(chunks), "items")
        assert total == 1
        assert _count(engine) == 1

    def test_resolves_insert_columns_once_across_chunks(self) -> None:
        engine = _make_sqlite_engine()
        crud = BulkCrud(engine, batch=BatchOptions(chunk_size=10))
        chunks = [pd.DataFrame({"id": [i], "name": [f"n{i}"]}) for i in range(1, 5)]

        with patch.object(crud_mod, "get_insert_columns", wraps=crud_mod.get_insert_columns) as spy:
            crud.bulk_insert_from_chunks(iter(chunks), "items")

        # Resolución de columnas una sola vez pese a 4 chunks
        assert spy.call_count == 1

    def test_respects_commit_cadence(self) -> None:
        engine = _make_sqlite_engine()
        crud = BulkCrud(engine, batch=BatchOptions(chunk_size=1, commit_every_n_chunks=2))
        chunks = [pd.DataFrame({"id": [i], "name": [f"n{i}"]}) for i in range(1, 6)]

        total = crud.bulk_insert_from_chunks(iter(chunks), "items")

        assert total == 5
        assert _count(engine) == 5
        assert crud._batch_statement_executor.cadence.batches == 0

    def test_exclude_autoincrement_pk(self) -> None:
        # PK INTEGER autoincremental en SQLite: excluida del INSERT → la asigna el motor
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
        crud = BulkCrud(engine, batch=BatchOptions(chunk_size=5))
        chunks = [pd.DataFrame({"name": ["a", "b"]}), pd.DataFrame({"name": ["c"]})]

        total = crud.bulk_insert_from_chunks(iter(chunks), "items", exclude_autoincrement_pk=True)

        assert total == 3
        with engine.connect() as conn:
            ids = [r[0] for r in conn.exec_driver_sql("SELECT id FROM items ORDER BY id").fetchall()]
        assert ids == [1, 2, 3]  # autoincrement asignó las PKs


class TestDisableIndexesInChunks:
    """``bulk_insert_from_chunks(disable_indexes=...)`` (U-13.3, util_bbdd_web G71)."""

    @staticmethod
    def _chunks() -> list[pd.DataFrame]:
        return [pd.DataFrame({"id": [1, 2], "name": ["a", "b"]}), pd.DataFrame({"id": [3], "name": ["c"]})]

    def test_all_and_invalid_values_are_rejected_before_writing(self) -> None:
        engine = _make_sqlite_engine()
        crud = BulkCrud(engine)
        with pytest.raises(InvalidArgumentError) as all_mode:
            crud.bulk_insert_from_chunks(iter(self._chunks()), "items", disable_indexes="all")  # type: ignore[arg-type]
        assert all_mode.value.code == "BULK_CHUNKS_DISABLE_INDEXES_ALL"
        with pytest.raises(InvalidArgumentError):
            crud.bulk_insert_from_chunks(iter(self._chunks()), "items", disable_indexes="otro")  # type: ignore[arg-type]
        assert _count(engine) == 0

    def test_sqlite_loads_and_reports_no_index(self) -> None:
        engine = _make_sqlite_engine()
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE INDEX ix_items_name ON items (name)")
        crud = BulkCrud(engine)

        assert crud.bulk_insert_from_chunks(iter(self._chunks()), "items", disable_indexes=True) == 3
        assert _count(engine) == 3
        result = crud.last_maintenance_result
        assert result is not None and result.index_results == [] and result.constraint_results == []

        crud.bulk_insert_from_chunks(iter([pd.DataFrame({"id": [9], "name": ["z"]})]), "items")
        assert crud.last_maintenance_result is None  # sin disable_indexes, la propiedad vuelve a None

    def test_disable_and_restore_wrap_the_chunks_inside_the_session(self) -> None:
        """Orden: desactivar → bloques → restaurar, todo dentro de la sesión (con su conexión); con error, igual."""
        events: list[str] = []

        class FakeMaintenance:
            def __init__(self, **kwargs: object) -> None:
                self.session = kwargs["session"]

            @contextmanager
            def scope(self, tabla: object, tabla_destino: str, **kwargs: object) -> Iterator[MaintenanceScopeResult]:
                assert kwargs["disable_constraints"] is False and kwargs["index_mode"] == "secondary"
                assert self.session.connection is not None  # type: ignore[attr-defined]
                events.append("disable")
                try:
                    yield MaintenanceScopeResult()
                except BaseException as exc:
                    events.append(f"restore-after-{type(exc).__name__}")
                    raise
                events.append("restore")

        engine = _make_sqlite_engine()
        crud = BulkCrud(engine, batch=BatchOptions(chunk_size=10))

        def chunks(fail: bool) -> Generator[pd.DataFrame]:
            for index, chunk in enumerate(self._chunks()):
                events.append(f"chunk{index}")
                yield chunk if not (fail and index == 1) else pd.DataFrame({"id": [1], "name": ["dup"]})

        with patch.object(crud_mod, "TableMaintenance", FakeMaintenance):
            crud.bulk_insert_from_chunks(chunks(False), "items", disable_indexes="secondary")
            assert events == ["disable", "chunk0", "chunk1", "restore"]
            assert isinstance(crud.last_maintenance_result, MaintenanceScopeResult)

            events.clear()
            with pytest.raises(Exception):  # noqa: B017, PT011 - PK duplicada en el segundo bloque
                crud.bulk_insert_from_chunks(chunks(True), "items", disable_indexes=True)
        assert events[0] == "disable" and events[-1].startswith("restore-after-")
        assert _count(engine) == 3  # el segundo intento se deshace entero
        assert crud.last_maintenance_result is not None

    def test_cancellation_restores(self) -> None:
        events: list[str] = []

        class FakeMaintenance:
            def __init__(self, **kwargs: object) -> None:
                pass

            @contextmanager
            def scope(self, *args: object, **kwargs: object) -> Iterator[MaintenanceScopeResult]:
                events.append("disable")
                try:
                    yield MaintenanceScopeResult()
                except BaseException as exc:
                    events.append(f"restore-after-{type(exc).__name__}")
                    raise
                events.append("restore")

        engine = _make_sqlite_engine()
        crud = BulkCrud(engine, batch=BatchOptions(chunk_size=1))
        token = CancellationToken()

        def chunks() -> Generator[pd.DataFrame]:
            yield pd.DataFrame({"id": [1], "name": ["a"]})
            token.cancel()
            yield pd.DataFrame({"id": [2], "name": ["b"]})

        with patch.object(crud_mod, "TableMaintenance", FakeMaintenance), pytest.raises(OperationCancelledError):
            crud.bulk_insert_from_chunks(chunks(), "items", disable_indexes=True, cancel_token=token)
        assert events == ["disable", "restore-after-OperationCancelledError"]
        assert _count(engine) == 0
