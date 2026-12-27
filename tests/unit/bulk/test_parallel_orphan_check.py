"""Filas huérfanas tras una carga paralela sin FK en PostgreSQL (BK-06, 10.6.0).

``ENABLE TRIGGER`` no valida lo cargado: la carga guardaba filas sin su fila referenciada y no lo decía. PostgreSQL real:
``tests/integration/test_bulk_parallel_orphans.py``.
"""

from __future__ import annotations

import logging

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock

import pandas as pd
import pytest

from sqlalchemy.exc import OperationalError

from util_bbdd.bulk import ParallelBulkLoader
from util_bbdd.bulk._execution import parallel_loader as pl_mod
from util_bbdd.bulk._models import MaintenanceScopeConstraintResult
from util_bbdd.bulk.options import ParallelOptions

pytestmark = pytest.mark.unit

FAILED = MaintenanceScopeConstraintResult(constraint_name="h_fk", status="failed", error_msg="huérfanas")


def _load(
    monkeypatch: pytest.MonkeyPatch,
    *,
    dialect: str = "postgresql",
    hoisted: bool = True,
    error: Exception | None = None,
) -> tuple[Any, list[str]]:
    events: list[str] = []
    engine = MagicMock()
    engine.dialect.name = dialect

    @contextmanager
    def hoist(_self: object, _table: str, _errors: list[Exception]) -> Generator[bool]:
        yield hoisted
        events.append("reactivadas")

    def check(*_args: object) -> list[MaintenanceScopeConstraintResult]:
        events.append("comprobadas")
        if error is not None:
            raise error
        return [FAILED]

    maintenance = MagicMock()
    maintenance.check_fk_orphans.side_effect = check
    monkeypatch.setattr(pl_mod, "BulkCrud", MagicMock())
    monkeypatch.setattr(ParallelBulkLoader, "_hoist_constraints_for_workers", hoist)
    monkeypatch.setattr(ParallelBulkLoader, "_maintenance", lambda *_: (maintenance, MagicMock()))
    loader = ParallelBulkLoader(engine, parallel=ParallelOptions(max_workers=1, disable_constraints=True))
    return loader.load("h", [lambda: iter([pd.DataFrame({"id": [1]})])]), events


def test_orphans_are_looked_for_after_enabling_and_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    result, events = _load(monkeypatch)

    assert events == ["reactivadas", "comprobadas"]
    assert result.constraint_results == [FAILED]
    assert result.partition_errors == []  # aviso, no error: las filas ya están guardadas


@pytest.mark.parametrize(("dialect", "hoisted"), [("postgresql", False), ("mssql", True), ("oracle", True)])
def test_no_check_if_the_engine_validates_or_nothing_was_disabled(
    monkeypatch: pytest.MonkeyPatch, dialect: str, hoisted: bool
) -> None:
    result, events = _load(monkeypatch, dialect=dialect, hoisted=hoisted)

    assert events == ["reactivadas"]
    assert result.constraint_results == []


def test_a_failed_check_keeps_the_result_of_the_load(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        result, _events = _load(monkeypatch, error=OperationalError("SELECT 1", {}, Exception("conexión cerrada")))

    assert len(result.partition_results) == 1
    assert [(r.constraint_name, r.status) for r in result.constraint_results] == [("*", "unverified")]
    assert "huérfanas" in caplog.text
