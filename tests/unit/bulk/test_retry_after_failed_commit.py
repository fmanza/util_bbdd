"""Un INSERT no se reintenta si se pierde la conexión durante el COMMIT: puede estar ya guardado (11.0.2).

Hasta la 11.0.1, en una tabla sin PK ni clave única el reintento duplicaba las filas sin ningún error.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from util_bbdd.bulk import BulkCrud, ParallelBulkLoader, ParallelLoadResult
from util_bbdd.bulk.options import AuditOptions, BatchOptions, ParallelOptions, RetryOptions

pytestmark = pytest.mark.unit

_UNCERTAIN = "resultado del COMMIT es incierto"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE items (id INTEGER, name TEXT)")  # sin PK ni clave única
        conn.exec_driver_sql("CREATE TABLE keyed (id INTEGER PRIMARY KEY, name TEXT)")
    yield eng
    eng.dispose()


class _DriverError(Exception):
    """Error de driver con ``sqlstate``, como los de psycopg."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__("fallo en el COMMIT")
        self.sqlstate = sqlstate


def _fail_commit(engine: Engine, number: int = 1, *, saved: bool = True, sqlstate: str = "08006") -> None:
    """El COMMIT ``number`` da error; con ``saved``, después de que el servidor lo haya guardado."""
    dialect: Any = engine.dialect
    real = dialect.do_commit
    calls = {"n": 0}

    def do_commit(dbapi_connection: Any) -> None:
        calls["n"] += 1
        if calls["n"] != number:
            real(dbapi_connection)
            return
        if saved:
            real(dbapi_connection)
        else:
            dbapi_connection.rollback()
        lost = sqlstate.startswith("08")
        raise OperationalError("COMMIT", {}, _DriverError(sqlstate), connection_invalidated=lost)

    dialect.do_commit = do_commit


def _frame(ids: list[int], name: str = "n") -> pd.DataFrame:
    return pd.DataFrame({"id": ids, "name": [name] * len(ids)})


def _ids(engine: Engine, table: str = "items") -> list[int]:
    with engine.connect() as conn:
        return [row[0] for row in conn.execute(text(f"SELECT id FROM {table} ORDER BY id"))]


def _load(engine: Engine, *, every: int | None = None, retries: int = 2, **options: Any) -> ParallelLoadResult:
    parallel = ParallelOptions(
        max_workers=1,
        disable_constraints=options.pop("disable_constraints", False),
        retry=RetryOptions(max_retries=retries, backoff=(0, 0), retry_on=options.pop("retry_on", None)),
    )
    loader = ParallelBulkLoader(
        engine, batch=BatchOptions(chunk_size=1, commit_every_n_chunks=every), parallel=parallel, **options
    )
    return loader.load("items", [lambda: iter([_frame([1, 2, 3])])])


@pytest.mark.parametrize("every", [None, 5], ids=["atomica", "commit final con cadencia"])
def test_an_insert_saved_by_a_lost_commit_is_not_repeated(engine: Engine, every: int | None) -> None:
    _fail_commit(engine)
    result = _load(engine, every=every)
    assert _ids(engine) == [1, 2, 3]
    assert result.partition_results[0].retries == 0
    assert result.total_rows == 0  # sin confirmación del servidor no se cuentan
    assert _UNCERTAIN in result.partition_errors[0]


def test_a_lost_periodic_commit_is_not_repeated(engine: Engine) -> None:
    _fail_commit(engine, number=2)
    result = _load(engine, every=1)
    assert _ids(engine) == [1, 2]
    assert (result.total_rows, result.partition_results[0].retries) == (1, 0)
    assert _UNCERTAIN in result.partition_errors[0]


def test_the_path_with_maintenance_scope_does_not_repeat_either(engine: Engine) -> None:
    _fail_commit(engine)
    result = _load(engine, disable_constraints=True)
    assert _ids(engine) == [1, 2, 3]
    assert _UNCERTAIN in result.partition_errors[0]


def test_a_custom_criterion_does_not_repeat_it_either(engine: Engine) -> None:
    _fail_commit(engine)
    result = _load(engine, retry_on=lambda exc: True)
    assert _ids(engine) == [1, 2, 3]
    assert _UNCERTAIN in result.partition_errors[0]


def test_the_error_says_it_without_retries_too(engine: Engine) -> None:
    _fail_commit(engine)
    assert _UNCERTAIN in _load(engine, retries=0).partition_errors[0]


def test_with_strict_audit_the_error_does_not_say_the_rows_are_missing(engine: Engine, tmp_path: Path) -> None:
    _fail_commit(engine)
    result = _load(engine, audit=AuditOptions(csv_path=tmp_path / "audit.csv", strict=True))
    assert _ids(engine) == [1, 2, 3]
    assert _UNCERTAIN in result.partition_errors[0]
    assert "sin datos en la BD" not in result.partition_errors[0]


@pytest.mark.parametrize("sqlstate", ["40001", "40P01"])
def test_a_commit_rejected_by_the_server_is_retried(engine: Engine, sqlstate: str) -> None:
    """Conflicto de serialización o deadlock: el servidor ha deshecho la transacción y lo dice."""
    _fail_commit(engine, saved=False, sqlstate=sqlstate)
    result = _load(engine)
    assert _ids(engine) == [1, 2, 3]
    assert (result.partition_errors, result.partition_results[0].retries) == ([], 1)


def test_a_connection_lost_before_the_commit_is_retried(engine: Engine) -> None:
    attempts: list[int] = []

    def reader() -> Iterator[pd.DataFrame]:
        attempts.append(1)
        yield _frame([1, 2])
        if len(attempts) == 1:
            raise OperationalError("INSERT", {}, _DriverError("08006"), connection_invalidated=True)

    loader = ParallelBulkLoader(
        engine, parallel=ParallelOptions(max_workers=1, retry=RetryOptions(max_retries=1, backoff=(0, 0)))
    )
    assert loader.load("items", [reader]).partition_errors == []
    assert _ids(engine) == [1, 2]


@pytest.mark.parametrize("operation", ["update", "delete"])
def test_update_and_delete_are_still_retried(engine: Engine, operation: str) -> None:
    """Por PK, repetirlos deja la tabla igual."""
    BulkCrud(engine).bulk_insert_from_df(_frame([1, 2, 3]), "keyed", False)
    _fail_commit(engine)
    loader = ParallelBulkLoader(engine, parallel=ParallelOptions(max_workers=1, retry=RetryOptions(backoff=(0, 0))))
    frame = _frame([1, 2], "x") if operation == "update" else _frame([1, 2])[["id"]]
    result = getattr(loader, operation)("keyed", [lambda: iter([frame])])
    assert (result.partition_errors, result.partition_results[0].retries) == ([], 1)
    assert _ids(engine, "keyed") == ([1, 2, 3] if operation == "update" else [3])


@pytest.mark.parametrize("every", [None, 5])
def test_bulk_crud_adds_a_note_to_the_error(engine: Engine, every: int | None) -> None:
    _fail_commit(engine)
    crud = BulkCrud(engine, batch=BatchOptions(commit_every_n_chunks=every))
    with pytest.raises(DBAPIError) as info:
        crud.bulk_insert_from_df(_frame([1]), "items", False)
    assert any(_UNCERTAIN in note for note in info.value.__notes__)
