"""Fallos a mitad del volcado, columnas que no se copian, FK a otro schema y pool compartido (10.8.0)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pandas as pd
import pytest

from openpyxl import load_workbook
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import QueuePool

from util_bbdd.bulk._support.secondary_indexes import IndexStep
from util_bbdd.dump import DumpConfig, DumpError, DumpOrchestrator, IndexManager, _fk_graph, _planning, orchestrator
from util_bbdd.dump._concurrency import LoadLimits
from util_bbdd.exceptions import OperationCancelledError

pytestmark = pytest.mark.unit

DDL = ["CREATE TABLE {t} (id INTEGER PRIMARY KEY, g INTEGER)"]


def _engine(path: Path, *statements: str) -> Engine:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
    return engine


@pytest.fixture
def config(tmp_path: Path) -> Iterator[DumpConfig]:
    tables = [DDL[0].format(t=t) for t in ("a", "b")]
    rows = [f"INSERT INTO {t} VALUES (1, 2), (2, 3), (3, 4)" for t in ("a", "b")]
    source, target = _engine(tmp_path / "s.db", *tables, *rows), _engine(tmp_path / "d.db", *tables)
    yield DumpConfig(source, target, tables=["a", "b"], output_dir=tmp_path)
    source.dispose()
    target.dispose()


# ── Error no previsto en una tabla ──────────────────────────────────────────────────────────────────────────────


def _break_table(monkeypatch: pytest.MonkeyPatch, table: str, error: BaseException) -> None:
    real = orchestrator._read_chunks

    def broken(conn: Any, sql: str, *args: Any, **kwargs: Any) -> Iterator[pd.DataFrame]:
        for chunk in real(conn, sql, *args, **kwargs):
            if f'"{table}"' in sql or f"FROM {table}" in sql:
                raise error
            yield chunk

    monkeypatch.setattr(orchestrator, "_read_chunks", broken)


@pytest.mark.parametrize("how", ["serie", "paralelo", "rangos"])
def test_unexpected_error_is_of_its_table_and_the_rest_is_loaded(
    config: DumpConfig, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    _break_table(monkeypatch, "a", OverflowError("Python int too large to convert to SQLite INTEGER"))
    if how != "serie":  # SQLite admite un escritor: se fuerza la vía
        monkeypatch.setattr(LoadLimits, "_single_writer_target", lambda *_a: False)
        config = replace(config, **{"max_parallel_tables" if how == "paralelo" else "parallel_pk_ranges": 2})

    result = DumpOrchestrator(config).run()

    found = {r.table_name: r for r in result.table_results}
    assert (found["a"].status, found["b"].status) == ("error", "success")
    assert "too large" in found["a"].error_msg
    assert (found["a"].source_rows, found["a"].target_rows_after, found["b"].target_rows_after) == (3, 0, 3)
    assert result.report.exists()


@pytest.mark.parametrize("error", [OperationCancelledError("cancelado"), MemoryError()])
def test_cancelling_and_running_out_of_memory_still_stop_it(
    config: DumpConfig, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    monkeypatch.setattr(DumpOrchestrator, "_load_whole_table", MagicMock(side_effect=error))

    with pytest.raises(type(error)):
        DumpOrchestrator(config).run()


# ── Columnas que no se copian ───────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def without_g(config: DumpConfig, monkeypatch: pytest.MonkeyPatch) -> DumpConfig:
    """``g`` como si el origen no la supiera leer, con ``unsupported_columns="skip"``."""

    def plans(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"a": orchestrator._ReadPlan(skip={"g"})}

    monkeypatch.setattr(orchestrator, "build_read_plans", plans)
    monkeypatch.setattr(_planning, "build_read_plans", plans)
    return replace(config, unsupported_columns="skip")


def test_omitted_columns_are_in_the_result(without_g: DumpConfig) -> None:
    result = DumpOrchestrator(without_g).run()

    assert [r.skipped_columns for r in result.table_results] == [["g"], []]
    rows = list(load_workbook(result.report)["Columnas Inexistentes"].iter_rows(min_row=2, values_only=True))
    assert [(row[0], row[1], row[3]) for row in rows] == [("a", "g", "Omitida por opción: no se ha copiado")]


def test_the_columns_not_read_are_neither_copied_nor_in_the_fingerprint(
    config: DumpConfig, without_g: DumpConfig
) -> None:
    plan, less = DumpOrchestrator(config).plan(), DumpOrchestrator(without_g).plan()

    assert [t.columns for t in plan.tables] == [(("id", "id"), ("g", "g"))] * 2
    assert [t.columns for t in less.tables] == [(("id", "id"),), (("id", "id"), ("g", "g"))]
    assert [t.skipped_columns for t in less.tables] == [(), ()]
    assert plan.fingerprint() != less.fingerprint()
    result = DumpOrchestrator(without_g).run(expected_fingerprint=less.fingerprint())
    assert [r.status for r in result.table_results] == ["success"] * 2


# ── Claves foráneas a otro schema ───────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("dialect", "schema", "referred_schema", "expected"),
    [
        ("postgresql", "ventas", "archivo", "archivo.b"),
        ("postgresql", "ventas", "ventas", "b"),
        ("postgresql", "ventas", None, "public.b"),  # sin schema: el de la ruta de búsqueda
        ("postgresql", None, None, "b"),
        ("postgresql", "public", None, "b"),
        ("oracle", "VENTAS", "ventas", "b"),
        ("mysql", "ventas", None, "b"),
        ("mssql", None, "public", "b"),
    ],
)
def test_referred_table_of_another_schema(
    monkeypatch: pytest.MonkeyPatch, dialect: str, schema: str | None, referred_schema: str | None, expected: str
) -> None:
    fk = {"referred_table": "b", "referred_schema": referred_schema}
    monkeypatch.setattr(_fk_graph, "prefetch_table_metadata", lambda *_a, **_k: SimpleNamespace(get=lambda *_: [fk]))
    inspector: Any = SimpleNamespace(default_schema_name="public", dialect=SimpleNamespace(name=dialect))

    assert _fk_graph.referred_tables(["a"], inspector, schema) == {"a": [expected]}


# ── Un solo pool para los dos lados ─────────────────────────────────────────────────────────────────────────────


def _limits(size: int, *, shared: bool = True, **options: Any) -> LoadLimits:
    source, target = (
        SimpleNamespace(dialect=SimpleNamespace(name="postgresql"), pool=QueuePool(MagicMock(), size, 0))
        for _ in range(2)
    )
    cfg: Any = SimpleNamespace(
        source_engine=source,
        target_engine=source if shared else target,
        **{"server_side_copy": "off", "read_consistency": "off", **options},
    )
    return LoadLimits(cfg, orchestrator.pool_capacity)


def test_shared_pool_halves_the_loads(caplog: pytest.LogCaptureFixture) -> None:
    assert (_limits(4).max_workers(4), _limits(4, shared=False).max_workers(4)) == (2, 4)
    assert (_limits(8).range_count(4, 2), _limits(8, shared=False).range_count(4, 2)) == (2, 4)
    assert "origen y destino lo comparten" in caplog.text


def test_the_snapshot_connection_is_not_for_the_loads() -> None:
    """Con 10 conexiones y una guardando la foto, 5 cargas de dos conexiones agotaban el pool."""
    assert _limits(10, read_consistency="snapshot")._known_pool_capacity() == 4
    assert _limits(10, shared=False, read_consistency="snapshot")._known_pool_capacity() == 9


def test_one_shared_connection_fails_before_touching_the_target() -> None:
    with pytest.raises(DumpError) as info:
        _limits(1).check_shared_pool()
    assert info.value.code == "DUMP_POOL_TOO_SMALL"
    for limits in (_limits(2), _limits(1, shared=False), _limits(1, server_side_copy="auto")):
        limits.check_shared_pool()


# ── Reconstrucción de índices ───────────────────────────────────────────────────────────────────────────────────


def _index_steps() -> list[IndexStep]:
    ddl = "CREATE INDEX {} ON t (a)"
    return [
        IndexStep("t", "t", n, "DROP", ddl.format(n), "recreated", recovery_ddl=ddl.format(n)) for n in ("i1", "i2")
    ]


@pytest.mark.parametrize("built", [0, 1])
def test_lost_connection_reports_the_indexes_that_are_missing(built: int) -> None:
    lost = OperationalError("x", {}, Exception("conexión perdida"))
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    conn = engine.connect.return_value.__enter__.return_value
    engine.connect.return_value.__exit__.return_value = False
    if built:
        conn.execute.side_effect = [None, lost]
        conn.rollback.side_effect = lost
    else:
        engine.connect.side_effect = lost
    manager = IndexManager(engine)
    manager._disabled = _index_steps()

    with manager:
        pass

    actions = [(r.index_name, r.action) for r in manager.index_results]
    assert actions == [("i1", "recreated" if built else "failed"), ("i2", "failed")]
    assert "CREATE INDEX i2 ON t (a)" in manager.index_results[1].error_msg
