"""Lectura consistente del volcado (``DumpConfig.read_consistency``, 9.10.0, ADR-007) con SQLite en fichero.

El comportamiento en servidores reales está en ``tests/integration/test_dump_read_consistency.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from sqlalchemy import Engine, create_engine, event, text

from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.dump._source_snapshot import DirectReads, check_available
from util_bbdd.exceptions import DumpError, InvalidArgumentError

pytestmark = pytest.mark.unit


def _engine(path: Path, *, rows: bool = False) -> Engine:
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        conn.execute(text("CREATE TABLE padre (id INTEGER PRIMARY KEY, v INTEGER)"))
        conn.execute(text("CREATE TABLE hija (id INTEGER PRIMARY KEY, padre_id INTEGER REFERENCES padre (id))"))
        if rows:
            conn.execute(text("INSERT INTO padre VALUES (1, 1), (2, 2)"))
            conn.execute(text("INSERT INTO hija VALUES (1, 1), (2, 2)"))
    return engine


@pytest.fixture
def config(tmp_path: Path) -> Callable[..., DumpConfig]:
    source, target = _engine(tmp_path / "origen.db", rows=True), _engine(tmp_path / "destino.db")

    def build(**kw: Any) -> DumpConfig:
        options: dict[str, Any] = {"source_engine": source, "target_engine": target, "output_dir": tmp_path, **kw}
        return DumpConfig(**options)

    return build


def _ids(engine: Engine, table: str) -> list[int]:
    with engine.connect() as conn:
        return list(conn.execute(text(f"SELECT id FROM {table} ORDER BY id")).scalars())


def _write_after_first_table(cfg: DumpConfig) -> Callable[[Any], None]:
    def on_progress(progress: Any) -> None:
        if progress.phase == "tables" and progress.current == 1:
            with cfg.source_engine.begin() as conn:
                conn.execute(text("INSERT INTO padre VALUES (3, 3)"))
                conn.execute(text("INSERT INTO hija VALUES (3, 3)"))

    return on_progress


def test_off_by_default_and_validated(config: Callable[..., DumpConfig]) -> None:
    assert config().read_consistency == "off"
    with pytest.raises(InvalidArgumentError, match="read_consistency") as caught:
        config(read_consistency="serializable")
    assert caught.value.code == "DUMP_READ_CONSISTENCY_INVALID"


@pytest.mark.parametrize(("mode", "children"), [("off", [1, 2, 3]), ("snapshot", [1, 2])])
def test_a_write_between_two_tables(config: Callable[..., DumpConfig], mode: str, children: list[int]) -> None:
    """Con ``"off"`` llega una fila huérfana y nada lo indica; con ``"snapshot"`` no llega."""
    cfg = config(read_consistency=mode)
    result = DumpOrchestrator(cfg).run(on_progress=_write_after_first_table(cfg))
    assert (_ids(cfg.target_engine, "padre"), _ids(cfg.target_engine, "hija")) == ([1, 2], children)
    assert result.row_differences == {}
    assert result.consistent_read == (None if mode == "off" else "single")


def test_every_source_read_uses_the_snapshot_connection(config: Callable[..., DumpConfig]) -> None:
    """Entre abrir y cerrar la foto no se pide ninguna otra conexión al origen."""
    cfg = config(read_consistency="snapshot", max_chunk_bytes=1_000_000, max_parallel_tables=4)
    dump = DumpOrchestrator(cfg)
    taken: list[bool] = []

    @event.listens_for(cfg.source_engine, "checkout")
    def _checkout(*_: Any) -> None:
        taken.append(not isinstance(dump._source_reads, DirectReads))

    dump.run()
    assert taken.count(True) == 0


def test_lost_transaction_leaves_the_rest_in_error(config: Callable[..., DumpConfig]) -> None:
    cfg = config(read_consistency="snapshot")
    dump = DumpOrchestrator(cfg)

    def lose(progress: Any) -> None:
        if progress.phase == "tables" and progress.current == 1:
            dump._source_reads._holder.connection.dbapi_connection.rollback()  # type: ignore[attr-defined]

    result = dump.run(on_progress=lose)
    assert [(r.table_name, r.status) for r in result.table_results] == [("padre", "success"), ("hija", "error")]
    assert "lectura consistente" in result.table_results[1].error_msg
    assert _ids(cfg.target_engine, "hija") == []


def test_unavailable_before_touching_the_target(config: Callable[..., DumpConfig], tmp_path: Path) -> None:
    source = config().source_engine
    same = config(target_engine=create_engine(source.url), read_consistency="snapshot")
    memory = config(source_engine=create_engine("sqlite://"), read_consistency="snapshot")
    small = config(
        source_engine=create_engine("postgresql+psycopg://h/b", pool_size=1, max_overflow=0),
        read_consistency="snapshot",
    )
    shared = create_engine("postgresql+psycopg://h/b", pool_size=2, max_overflow=0)
    both = config(source_engine=shared, target_engine=shared, read_consistency="snapshot")
    check_available(config(source_engine=shared, read_consistency="snapshot"))
    for cfg, reason in (
        (same, "same_file"),
        (memory, "in_memory"),
        (small, "pool_too_small"),
        (both, "pool_too_small"),
    ):
        with pytest.raises(DumpError) as caught:
            check_available(cfg)
        assert caught.value.code == "DUMP_CONSISTENT_READ_UNAVAILABLE"
        assert caught.value.params["reason"] == reason
    with pytest.raises(DumpError, match="mismo fichero"):
        DumpOrchestrator(same).plan()


def test_plan_warns_and_keeps_its_fingerprint(config: Callable[..., DumpConfig]) -> None:
    plain = DumpOrchestrator(config(max_parallel_tables=4)).plan()
    plan = DumpOrchestrator(config(max_parallel_tables=4, read_consistency="snapshot")).plan()
    assert "CONSISTENT_READ_SERIALIZED" in {w.code for w in plan.warnings}
    assert "CONSISTENT_READ_SERIALIZED" not in {w.code for w in plain.warnings}
    assert plan.fingerprint() == plain.fingerprint()


@pytest.mark.parametrize(
    ("locale", "label", "value"),
    [
        ("es", "Lectura consistente del origen", "Sí: una sola conexión, tabla a tabla"),
        ("en", "Consistent source read", "Yes: a single connection, table by table"),
    ],
)
def test_report_says_how_it_was_read(config: Callable[..., DumpConfig], locale: str, label: str, value: str) -> None:
    result = DumpOrchestrator(config(read_consistency="snapshot", locale=locale)).run()
    sheet = openpyxl.load_workbook(result.report).worksheets[0]
    assert [c.value for c in sheet[5][:2]] == [label, value]
    without = DumpOrchestrator(config(locale=locale)).run()
    assert openpyxl.load_workbook(without.report).worksheets[0].max_row == 3
