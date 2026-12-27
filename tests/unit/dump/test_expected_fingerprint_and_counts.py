"""L1.3 de la ola 15 (9.1.0): ``run(expected_fingerprint=…)``, recuentos en paralelo y recuento estimado.

- ``run`` con la huella revisada planifica una sola vez y, si cambió, lanza ``DumpPlanChangedError`` sin escribir.
- Los ``COUNT(*)`` de origen y destino de cada tabla van a la vez (salvo mismo engine o SQLite).
- ``row_count_mode="estimate"``: ``source_rows`` de las estadísticas del catálogo; el destino, exacto.
"""

from __future__ import annotations

import threading

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import create_engine, text

from util_bbdd.dump import DumpConfig, DumpOrchestrator, DumpPlanChangedError
from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.metadata import estimate_row_counts

pytestmark = pytest.mark.unit

DDL = "CREATE TABLE cliente (id INTEGER PRIMARY KEY, nombre VARCHAR(20))"


def _engine(path: Path, *rows: str) -> Any:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text(DDL))
        for row in rows:
            conn.execute(text(f"INSERT INTO cliente VALUES {row}"))
    return engine


@pytest.fixture
def config(tmp_path: Path) -> DumpConfig:
    out = tmp_path / "out"
    out.mkdir()
    return DumpConfig(
        source_engine=_engine(tmp_path / "src.db", "(1, 'ana')", "(2, 'luis')"),
        target_engine=_engine(tmp_path / "dst.db", "(9, 'previa')"),
        tables=["cliente"],
        output_dir=out,
        truncate_target=True,
    )


def _target_ids(config: DumpConfig) -> list[int]:
    with config.target_engine.connect() as conn:
        return [row[0] for row in conn.execute(text("SELECT id FROM cliente ORDER BY id"))]


def test_run_with_the_reviewed_fingerprint_loads_and_plans_once(
    config: DumpConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    fingerprint = DumpOrchestrator(config).plan().fingerprint()
    orchestrator = DumpOrchestrator(config)
    calls: list[int] = []
    real = orchestrator._analysis
    monkeypatch.setattr(orchestrator, "_analysis", lambda: calls.append(1) or real())

    result = orchestrator.run(expected_fingerprint=fingerprint)

    assert calls == [1]
    assert [r.status for r in result.table_results] == ["success"]
    assert _target_ids(config) == [1, 2]


def test_the_same_orchestrator_sees_the_changes_after_plan(config: DumpConfig) -> None:
    """DP-8 (10.6.0): con el catálogo guardado, la huella coincidía y la columna nueva del origen se perdía."""
    orchestrator = DumpOrchestrator(config)
    fingerprint = orchestrator.plan().fingerprint()
    with config.target_engine.begin() as conn:
        conn.execute(text("ALTER TABLE cliente DROP COLUMN nombre"))

    with pytest.raises(DumpPlanChangedError) as raised:
        orchestrator.run(expected_fingerprint=fingerprint)

    assert raised.value.actual == DumpOrchestrator(config).plan().fingerprint()
    assert _target_ids(config) == [9]


def _execute(engine: Any, sql: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # el origen gana una columna que el destino ya tenía
        (["dst: ALTER TABLE cliente ADD COLUMN edad INTEGER"], ["src: ALTER TABLE cliente ADD COLUMN edad INTEGER"]),
        # «nombre» pasa a ir a otra columna del destino
        ([], ["dst: ALTER TABLE cliente RENAME COLUMN nombre TO Nombre"]),
    ],
)
def test_a_change_in_the_copied_columns_writes_nothing(config: DumpConfig, before: list[str], after: list[str]) -> None:
    engines = {"src": config.source_engine, "dst": config.target_engine}

    def apply(statements: list[str]) -> None:
        for statement in statements:
            side, sql = statement.split(": ", 1)
            _execute(engines[side], sql)

    apply(before)
    fingerprint = DumpOrchestrator(config).plan().fingerprint()
    apply(after)
    with pytest.raises(DumpPlanChangedError):
        DumpOrchestrator(config).run(expected_fingerprint=fingerprint)
    assert _target_ids(config) == [9]


def test_a_type_change_keeps_the_fingerprint(config: DumpConfig) -> None:
    fingerprint = DumpOrchestrator(config).plan().fingerprint()
    _execute(config.source_engine, "ALTER TABLE cliente RENAME TO viejo")
    _execute(config.source_engine, "CREATE TABLE cliente (id INTEGER PRIMARY KEY, nombre TEXT)")
    assert DumpOrchestrator(config).plan().fingerprint() == fingerprint


def test_a_second_run_loads_the_columns_added_in_between(config: DumpConfig) -> None:
    orchestrator = DumpOrchestrator(config)
    orchestrator.run()
    for engine in (config.source_engine, config.target_engine):
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE cliente ADD COLUMN edad INTEGER"))
    with config.source_engine.begin() as conn:
        conn.execute(text("UPDATE cliente SET edad = 30"))

    orchestrator.run()

    with config.target_engine.connect() as conn:
        assert conn.execute(text("SELECT id, edad FROM cliente ORDER BY id")).all() == [(1, 30), (2, 30)]


def test_run_with_another_fingerprint_writes_nothing(config: DumpConfig) -> None:
    with pytest.raises(DumpPlanChangedError) as raised:
        DumpOrchestrator(config).run(expected_fingerprint="0" * 64)

    exc = raised.value
    assert (exc.code, exc.expected) == ("DUMP_PLAN_CHANGED_ERROR", "0" * 64)
    assert exc.actual == DumpOrchestrator(config).plan().fingerprint()
    assert _target_ids(config) == [9]  # sin vaciar ni cargar
    assert not list(config.output_dir.iterdir())  # sin informe


def test_pair_counts_run_source_and_target_at_the_same_time(config: DumpConfig) -> None:
    orchestrator = DumpOrchestrator(config)
    source, target = MagicMock(), MagicMock()
    source.dialect.name, target.dialect.name = "oracle", "postgresql"
    object.__setattr__(orchestrator, "_cfg", MagicMock(source_engine=source, target_engine=target))
    barrier = threading.Barrier(2, timeout=5)
    seen: dict[str, str] = {}

    def count(engine: Any, table: str, schema: Any) -> int:
        seen[table] = threading.current_thread().name
        barrier.wait()  # solo pasa si los dos recuentos están en marcha a la vez
        return 3 if engine is source else 1

    orchestrator._safe_count = count  # type: ignore[method-assign]

    assert orchestrator._pair_counts("a", "b") == (3, 1)
    assert seen["a"] != seen["b"] and seen["b"].startswith("dump-count")


def test_pair_counts_are_sequential_with_sqlite(config: DumpConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    orchestrator = DumpOrchestrator(config)
    threads: set[str] = set()
    real = orchestrator._safe_count
    monkeypatch.setattr(
        orchestrator, "_safe_count", lambda *a: threads.add(threading.current_thread().name) or real(*a)
    )

    assert orchestrator._pair_counts("cliente", "cliente") == (2, 1)
    assert threads == {threading.current_thread().name}


def test_estimate_mode_takes_source_rows_from_the_catalog(config: DumpConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    estimated = replace(config, row_count_mode="estimate")
    monkeypatch.setattr(
        "util_bbdd.dump.orchestrator.estimate_row_counts", lambda engine, schema, tables: dict.fromkeys(tables, 1000)
    )

    result = DumpOrchestrator(estimated).run()

    table = result.table_results[0]
    assert (table.source_rows, table.target_rows_before, table.target_rows_after) == (1000, 0, 2)  # destino vaciado


def test_estimate_mode_counts_tables_without_statistics(config: DumpConfig) -> None:
    from dataclasses import replace

    result = DumpOrchestrator(replace(config, row_count_mode="estimate")).run()  # SQLite: sin estimación

    assert result.table_results[0].source_rows == 2


def test_row_count_mode_is_validated(config: DumpConfig) -> None:
    from dataclasses import replace

    with pytest.raises(InvalidArgumentError) as raised:
        replace(config, row_count_mode="aprox")  # type: ignore[arg-type]
    assert raised.value.code == "DUMP_ROW_COUNT_MODE_INVALID"


def test_estimate_row_counts_without_catalog_statistics(config: DumpConfig) -> None:
    assert estimate_row_counts(config.source_engine, None, ["cliente", "otra"]) == {"cliente": None, "otra": None}


@pytest.mark.parametrize(
    ("dialect", "rows", "expected"),
    [
        ("postgresql", [("cliente", 1203311.0), ("vacia", -1.0)], {"Cliente": 1203311, "vacia": None, "nada": None}),
        ("oracle", [("CLIENTE", 7), ("VACIA", None)], {"Cliente": 7, "vacia": None, "nada": None}),
    ],
)
def test_estimate_row_counts_reads_the_catalog(dialect: str, rows: list[Any], expected: dict[str, Any]) -> None:
    engine = MagicMock()
    engine.dialect.name = dialect
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.return_value.all.return_value = rows

    assert estimate_row_counts(engine, "ventas", ["Cliente", "vacia", "nada"]) == expected
    params = conn.execute.call_args.args[1]
    assert params == {"schema": "VENTAS" if dialect == "oracle" else "ventas"}
