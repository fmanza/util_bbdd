"""Cargas paralelas que terminan mal: no se pierde la cuenta de lo confirmado ni quedan constraints de más (10.8.0)."""

from __future__ import annotations

import logging

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, MetaData, Table, create_engine, text
from sqlalchemy.dialects import mssql, oracle
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from util_bbdd.audit import AuditEvent
from util_bbdd.bulk import BulkCrud, ParallelBulkLoader
from util_bbdd.bulk._execution import parallel_loader as pl_mod, parallel_planner
from util_bbdd.bulk._support import dialect as dialect_mod
from util_bbdd.bulk.options import AuditOptions, ParallelOptions
from util_bbdd.exceptions import ParallelLoadError

pytestmark = pytest.mark.unit

TABLE = Table("t", MetaData(), schema="s")


class _Sink:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def write(self, events: Any) -> None:
        self.events.extend(events)


@pytest.fixture(autouse=True)
def _known_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dialect_mod.facts, "server_identity", lambda _conn: ("srv", "ventas"))


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    monkeypatch.setattr(parallel_planner, "SINGLE_WRITER_DIALECTS", frozenset())
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}", connect_args={"timeout": 30})
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY)"))
    yield engine
    engine.dispose()


def _count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM items")).scalar_one())


def _blocks(*, repeated: bool = False) -> Iterator[pd.DataFrame]:
    yield pd.DataFrame({"id": range(10)})
    yield pd.DataFrame({"id": [0] if repeated else range(10, 20)})
    raise OSError("origen caído")


# ── El origen falla a mitad ─────────────────────────────────────────────────────────────────────────────────────


def test_source_error_keeps_the_count_of_what_was_saved(engine: Engine) -> None:
    sink = _Sink()
    crud = BulkCrud(engine, audit=AuditOptions(sink=sink))

    with pytest.raises(OSError, match="origen caído"):
        crud.bulk_insert_from_chunks(_blocks(), "items", parallel=ParallelOptions(max_workers=2))

    assert _count(engine) == 20
    assert crud.rows_committed == crud.last_operation_rows_committed == 20
    assert crud.last_parallel_result is not None
    assert crud.last_parallel_result.total_rows == 20
    run = sink.events[-1]
    assert (run.kind, run.rows, run.status) == ("run", 20, "failed")
    assert "origen caído" in (run.message or "")


def test_source_error_wins_over_partition_errors_which_stay_in_the_result(engine: Engine) -> None:
    crud = BulkCrud(engine, audit=AuditOptions(warn_if_disabled=False))

    with pytest.raises(OSError, match="origen caído"):
        crud.bulk_insert_from_chunks(_blocks(repeated=True), "items", parallel=ParallelOptions(max_workers=2))

    result = crud.last_parallel_result
    assert result is not None
    assert len(result.partition_errors) == 1
    assert crud.rows_committed == _count(engine) == result.total_rows


# ── No se puede restaurar una constraint ────────────────────────────────────────────────────────────────────────


class _Conn:
    """Conexión de mentira: apunta las sentencias y falla en las que contengan alguno de los textos de ``fails``."""

    def __init__(self, fails: tuple[str, ...], sent: list[str]) -> None:
        self._fails, self._sent = fails, sent

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, statement: Any, *_args: Any) -> None:
        sql = str(statement)
        self._sent.append(sql)
        if any(text_ in sql for text_ in self._fails):
            raise OperationalError(sql, {}, Exception("filas que la incumplen"))


class _Engine:
    def __init__(self, dialect: Any, *fails: str) -> None:
        self.dialect, self.sent = dialect, []  # type: ignore[var-annotated]
        self._fails = fails

    def begin(self) -> _Conn:
        return _Conn(self._fails, self.sent)

    connect = begin


def _loader(monkeypatch: pytest.MonkeyPatch, engine: _Engine, journal: Path | None = None) -> ParallelBulkLoader:
    options = ParallelOptions(max_workers=1, disable_constraints=True, constraints_journal=journal)
    loader = ParallelBulkLoader(engine, parallel=options)  # type: ignore[arg-type]
    monkeypatch.setattr(loader, "_resolve_table", lambda _name: TABLE)
    monkeypatch.setattr(loader, "_load_partition", lambda *_a, **_k: pl_mod.PartitionResult(0, 5, 0.1))
    return loader


def _mssql_states(monkeypatch: pytest.MonkeyPatch, engine: _Engine, names: list[str]) -> None:
    """Desactivadas, las que diga ``NOCHECK`` y no se hayan vuelto a activar."""

    def states(*_args: Any) -> list[tuple[str, bool, bool]]:
        off = any("NOCHECK CONSTRAINT ALL" in sql for sql in engine.sent)
        return [(name, off, False) for name in names]

    monkeypatch.setattr(dialect_mod.facts, "constraint_states", states)


def test_sqlserver_one_bad_constraint_does_not_leave_the_others_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    journal = tmp_path / "constraints.json"
    engine = _Engine(mssql.dialect(), "CHECK CHECK CONSTRAINT ALL", "[fk_mala]")
    _mssql_states(monkeypatch, engine, ["ck", "fk_mala", "fk"])
    loader = _loader(monkeypatch, engine, journal)

    with pytest.raises(ParallelLoadError, match="5 filas quedaron confirmadas") as info:
        loader.load("s.t", [lambda: iter([])])

    assert engine.sent[-3:] == [
        "ALTER TABLE s.t WITH CHECK CHECK CONSTRAINT [ck]",
        "ALTER TABLE s.t WITH CHECK CHECK CONSTRAINT [fk_mala]",
        "ALTER TABLE s.t WITH CHECK CHECK CONSTRAINT [fk]",
    ]
    assert info.value.result.total_rows == 5
    assert isinstance(info.value.__cause__, SQLAlchemyError)
    assert "restore_constraints" in str(info.value)
    assert journal.exists()


def test_sqlserver_a_failure_that_goes_away_is_not_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    journal = tmp_path / "constraints.json"
    engine = _Engine(mssql.dialect(), "CHECK CHECK CONSTRAINT ALL")
    _mssql_states(monkeypatch, engine, ["ck"])

    assert _loader(monkeypatch, engine, journal).load("s.t", [lambda: iter([])]).total_rows == 5
    assert not journal.exists()


@pytest.mark.parametrize("disabled", [True, False])
def test_the_journal_stays_only_if_something_was_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, disabled: bool
) -> None:
    """Un diario sin nada desactivado impedía la carga siguiente."""
    journal = tmp_path / "constraints.json"
    engine = _Engine(mssql.dialect(), "CHECK CHECK CONSTRAINT" if disabled else "t NOCHECK CONSTRAINT ALL")
    _mssql_states(monkeypatch, engine, ["ck"])

    with pytest.raises(ParallelLoadError if disabled else OperationalError):
        _loader(monkeypatch, engine, journal).load("s.t", [lambda: iter([])])

    assert journal.exists() is disabled


@pytest.mark.parametrize(
    ("fails", "error", "kept"),
    [
        (("DISABLE CONSTRAINT",), False, False),
        (('ENABLE VALIDATE CONSTRAINT "FK_A"',), True, True),
        ((), False, False),
    ],
)
def test_oracle_journal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fails: tuple[str, ...], error: bool, kept: bool
) -> None:
    journal = tmp_path / "constraints.json"
    engine = _Engine(oracle.dialect(), *fails)
    monkeypatch.setattr(pl_mod, "without_already_disabled", lambda _c, _d, _t, names: names)
    loader = _loader(monkeypatch, engine, journal)

    class _Maintenance:
        def _oracle_fetch_constraint_names(self, _table: Table) -> list[str]:
            return ["FK_A", "FK_B"]

    monkeypatch.setattr(loader, "_maintenance", lambda _name: (_Maintenance(), TABLE))

    if error:
        with pytest.raises(ParallelLoadError, match="FK_A|incumplen") as info:
            loader.load("s.t", [lambda: iter([])])
        assert info.value.result.total_rows == 5
        assert any('ENABLE VALIDATE CONSTRAINT "FK_B"' in sql for sql in engine.sent)
    else:
        assert loader.load("s.t", [lambda: iter([])]).total_rows == 5
    assert journal.exists() is kept


def test_restore_failure_is_logged_and_the_audit_is_written(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine = _Engine(mssql.dialect(), "CHECK CHECK CONSTRAINT")
    _mssql_states(monkeypatch, engine, ["ck"])
    loader = _loader(monkeypatch, engine)
    written: list[int] = []
    monkeypatch.setattr(loader, "_write_load_events", lambda result, *_a: written.append(result.total_rows))

    with caplog.at_level(logging.ERROR), pytest.raises(ParallelLoadError):
        loader.load("s.t", [lambda: iter([])])

    assert written == [5]
    assert "No se pudo restaurar la integridad" in caplog.text


# ── Vista previa ────────────────────────────────────────────────────────────────────────────────────────────────


def test_preview_accepts_integer_column_names(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'p.sqlite'}")
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE p (id INTEGER PRIMARY KEY, "2024" TEXT)'))
    crud = BulkCrud(engine, audit=AuditOptions(warn_if_disabled=False))
    df = pd.DataFrame({"id": [1, 2], 2024: ["a", "b"]})

    preview = crud.preview(df, "p", operation="insert")
    assert (preview.issues, preview.mapping) == ((), {"id": "id", "2024": "2024"})
    assert list(df.columns) == ["id", 2024]

    crud.bulk_insert_from_df(df, "p", generar_sql=False)
    assert crud.preview(df, "p", operation="update").matches == 2
    engine.dispose()
