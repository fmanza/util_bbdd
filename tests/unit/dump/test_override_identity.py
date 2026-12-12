"""El volcado pide ``override_identity`` a ``bulk`` con destino PostgreSQL (``GENERATED ALWAYS AS IDENTITY``).

Antes de 7.2.1 no lo pasaba y una tabla destino con ``GENERATED ALWAYS`` quedaba en error sin cargar nada
(``BULK_IDENTITY_ALWAYS_NEEDS_OVERRIDE``). El caso real, con PostgreSQL, está en
``tests/integration/test_dump_engines.py::test_dump_into_generated_always_identity``.
"""

from __future__ import annotations

import threading

from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.dump.orchestrator import _AuditCounters

pytestmark = pytest.mark.unit


def _orchestrator(target_dialect: str) -> DumpOrchestrator:
    source = MagicMock()
    source.dialect.name = "sqlite"  # sin hilo de prefetch
    source.dialect.identifier_preparer.quote.side_effect = lambda n: n
    target = MagicMock()
    target.dialect.name = target_dialect
    orch = DumpOrchestrator.__new__(DumpOrchestrator)
    orch._cfg = DumpConfig(source_engine=source, target_engine=target, write_batch_size=1)
    orch._tables_done, orch._tables_total = 0, 1
    return orch


@pytest.mark.parametrize(("dialect", "expected"), [("postgresql", True), ("mssql", False), ("oracle", False)])
def test_override_identity_only_with_postgresql_target(dialect: str, expected: bool) -> None:
    assert _orchestrator(dialect)._override_identity() is expected


@pytest.mark.parametrize(("dialect", "expected"), [("postgresql", True), ("mysql", False)])
def test_whole_table_load_passes_override_identity(dialect: str, expected: bool) -> None:
    orch = _orchestrator(dialect)
    crud = MagicMock()
    chunks = iter([pd.DataFrame({"id": [1], "v": ["a"]}, dtype=object)])
    with (
        patch("util_bbdd.dump.orchestrator._read_chunks", return_value=chunks),
        patch.object(DumpOrchestrator, "_typed_chunks", lambda _self, _t, c: c),
    ):
        errors = orch._load_whole_table("t", ["id", "v"], {}, "t", crud)

    assert errors == []
    assert crud.bulk_insert_from_chunks.call_args.kwargs == {"override_identity": expected}


def test_pk_range_load_passes_override_identity() -> None:
    orch = _orchestrator("postgresql")
    conn = MagicMock()
    conn.__enter__.return_value.execute.return_value.one.return_value = (1, 10)
    orch._cfg.source_engine.connect.return_value = conn
    orch._audit_lock = threading.Lock()
    orch._loader_audit = _AuditCounters()
    calls: list[dict[str, Any]] = []

    def fake_load(_self: Any, _table: str, _readers: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return MagicMock(partition_errors=[], rows_rejected=0)

    with patch("util_bbdd.dump.orchestrator.ParallelBulkLoader.load", fake_load):
        orch._load_in_pk_ranges("t", ["id"], {}, "id", "t", 2)

    assert calls == [{"override_identity": True}]
