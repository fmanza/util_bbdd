"""Restauración fiel, diario y errores de fila con otra clase (B-10 y B-8, 9.5.0)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import MetaData, Table
from sqlalchemy.dialects import mssql, oracle, postgresql
from sqlalchemy.exc import DataError, OperationalError, ProgrammingError

from util_bbdd.bulk import ParallelBulkLoader
from util_bbdd.bulk._support import dialect as dialect_mod
from util_bbdd.bulk._support.dialect import integrity_restore_sql, without_already_disabled
from util_bbdd.bulk._support.rejects import is_row_error
from util_bbdd.bulk.options import ParallelOptions
from util_bbdd.dump._constraints import ConstraintManager

pytestmark = pytest.mark.unit

TABLE = Table("t", MetaData(), schema="s")


def test_postgresql_puts_back_the_non_default_triggers(monkeypatch: pytest.MonkeyPatch) -> None:
    states = [("audit", "D"), ("Repl", "R"), ("siempre", "A")]
    monkeypatch.setattr(dialect_mod.facts, "non_default_triggers", lambda *_: states)
    monkeypatch.setattr(dialect_mod.facts, "unvalidated_constraints", lambda *_: [])

    assert integrity_restore_sql(MagicMock(), postgresql.dialect(), TABLE) == [
        "ALTER TABLE s.t ENABLE TRIGGER ALL",
        'ALTER TABLE s.t DISABLE TRIGGER "audit"',
        'ALTER TABLE s.t ENABLE REPLICA TRIGGER "Repl"',
        'ALTER TABLE s.t ENABLE ALWAYS TRIGGER "siempre"',
    ]


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        ([("fk", False, False), ("ck", False, False)], ["ALTER TABLE s.t WITH CHECK CHECK CONSTRAINT ALL"]),
        ([("fk", True, False), ("ck", False, False)], ["ALTER TABLE s.t WITH CHECK CHECK CONSTRAINT [ck]"]),
        ([("fk", True, False)], []),
        # 9.6.0: la que estaba activa pero sin validar vuelve a quedar sin validar
        (
            [("fk", False, True), ("ck", False, False)],
            [
                "ALTER TABLE s.t WITH CHECK CHECK CONSTRAINT [ck]",
                "ALTER TABLE s.t WITH NOCHECK CHECK CONSTRAINT [fk]",
            ],
        ),
    ],
)
def test_sqlserver_only_enables_what_was_enabled(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    states: list[tuple[str, bool, bool]],
    expected: list[str],
) -> None:
    monkeypatch.setattr(dialect_mod.facts, "constraint_states", lambda *_: states)

    assert integrity_restore_sql(MagicMock(), mssql.dialect(), TABLE) == expected
    assert ("ya estaban desactivados" in caplog.text) is any(disabled for _, disabled, _unvalidated in states)


def test_oracle_skips_what_was_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dialect_mod.facts, "disabled_constraints", lambda *_: {"FK_A"})

    assert without_already_disabled(MagicMock(), oracle.dialect(), TABLE, ["FK_A", "FK_B"]) == ["FK_B"]


def _loader(monkeypatch: pytest.MonkeyPatch, journal: Path) -> ParallelBulkLoader:
    monkeypatch.setattr(dialect_mod.facts, "constraint_states", lambda *_: [("fk", False, False)])
    monkeypatch.setattr(dialect_mod.facts, "server_identity", lambda _conn: ("srv", "ventas"))
    engine = MagicMock()
    engine.dialect = mssql.dialect()
    options = ParallelOptions(max_workers=2, disable_constraints=True, constraints_journal=journal)
    loader = ParallelBulkLoader(engine, parallel=options)
    monkeypatch.setattr(loader, "_resolve_table", lambda _name: TABLE)
    return loader


def test_journal_lives_while_constraints_are_off_and_dump_reads_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    journal = tmp_path / "j" / "constraints.json"
    loader = _loader(monkeypatch, journal)

    with loader._hoist_constraints_for_workers("s.t"):
        manager = ConstraintManager.from_journal(loader._engine, journal)
        assert (manager._schema, manager._nocheck_tables) == ("s", ["t"])
        monkeypatch.setattr(dialect_mod.facts, "server_identity", lambda _conn: ("srv", "otra"))
        with pytest.raises(ValueError, match="otra"):  # DP-12 (11.1.0)
            ConstraintManager.from_journal(loader._engine, journal)

    assert not journal.exists()


def test_pending_journal_stops_the_load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    journal = tmp_path / "constraints.json"
    journal.write_text("{}", encoding="utf-8")
    loader = _loader(monkeypatch, journal)

    with pytest.raises(ValueError, match="restore_constraints"), loader._hoist_constraints_for_workers("s.t"):
        pass

    sent = [
        str(call.args[0]) for call in loader._engine.begin.return_value.__enter__.return_value.execute.call_args_list
    ]
    assert not any("NOCHECK" in sql for sql in sent)
    assert journal.exists()


class _Mssql(Exception):
    ddbc_error = "[Microsoft][SQL Server]Arithmetic overflow error (8115)"


class _MssqlNative(Exception):
    """Como mssql-python 1.19: el número va en ``native_error`` y no en el mensaje."""

    def __init__(self, native_error: int | None, ddbc_error: str) -> None:
        super().__init__(f"Driver Error: x; DDBC Error: {ddbc_error}")
        self.native_error = native_error
        self.ddbc_error = ddbc_error


@pytest.mark.parametrize(
    ("dialect", "error", "expected"),
    [
        ("mysql", OperationalError("s", {}, Exception(1292, "Incorrect date value")), True),
        ("mariadb", OperationalError("s", {}, Exception(4025, "CONSTRAINT failed")), True),
        ("mysql", OperationalError("s", {}, Exception(1213, "Deadlock")), False),
        ("mssql", OperationalError("s", {}, Exception(8115, b"overflow")), True),
        ("mssql", OperationalError("s", {}, Exception(245, b"conversion failed")), False),
        (
            "mssql",
            ProgrammingError("s", {}, Exception("42000", "[42000] truncated: 'x'. (2628) (SQLExecDirectW); (3621)")),
            True,
        ),
        # Un número entre paréntesis dentro de un dato no es el número del error.
        (
            "mssql",
            ProgrammingError("s", {}, Exception("42000", "[42000] value '(2628)'. (102) (SQLExecDirectW)")),
            False,
        ),
        ("mssql", ProgrammingError("s", {}, _Mssql()), True),
        ("mssql", ProgrammingError("s", {}, _MssqlNative(2628, "String or binary data would be truncated")), True),
        ("mssql", ProgrammingError("s", {}, _MssqlNative(102, "Incorrect syntax near '(2628)'")), False),
        ("mssql", OperationalError("s", {}, Exception(8152, b"truncated")), True),  # compatibilidad menor que 150
        # fast_executemany: pyodbc rechaza el texto sin enviarlo, sin número y con los argumentos al revés.
        (
            "mssql",
            ProgrammingError("s", {}, Exception("String data, right truncation: length 30 buffer 6", "HY000")),
            True,
        ),
        ("mssql", ProgrammingError("s", {}, Exception("The SQL contains 0 parameter markers", "HY000")), False),
        (
            "mysql",
            ProgrammingError("s", {}, Exception("String data, right truncation: length 30 buffer 6", "HY000")),
            False,
        ),
        ("postgresql", OperationalError("s", {}, Exception(1292, "x")), False),
        ("postgresql", DataError("s", {}, Exception("x")), True),
        ("mysql", RuntimeError("x"), False),
    ],
)
def test_row_errors(dialect: str, error: Any, expected: bool) -> None:
    assert is_row_error(error, dialect) is expected
