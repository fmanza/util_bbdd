"""U-V3 (G31 de util_bbdd_web): diario de constraints y ``restore_constraints`` tras un volcado interrumpido."""

from __future__ import annotations

import json

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from sqlalchemy.exc import SQLAlchemyError

from util_bbdd._core.exceptions import DumpConstraintError, InvalidArgumentError
from util_bbdd.dump import (
    ConstraintManager,
    DumpConfig,
    DumpOrchestrator,
    _constraints as constraints_mod,
    restore_constraints,
)
from util_bbdd.dump._constraints import JOURNAL_FILENAME

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _nothing_disabled_before(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constraints_mod, "integrity_states", lambda *_: [])
    monkeypatch.setattr(constraints_mod.facts, "disabled_constraints", lambda *_: set())
    monkeypatch.setattr(constraints_mod.facts, "unvalidated_constraints", lambda *_: [])
    monkeypatch.setattr(constraints_mod.facts, "server_identity", lambda _conn: (None, None))


def _engine(dialect: str, executed: list[str], *, fail: str | None = None) -> MagicMock:
    """Engine simulado que registra cada sentencia; ``fail`` hace fallar las que lo contienen."""
    engine = MagicMock()
    engine.dialect.name = dialect
    engine.dialect.identifier_preparer.quote.side_effect = lambda name: name
    engine.dialect.identifier_preparer.format_table.side_effect = lambda table: table.name
    engine.dialect.normalize_name.side_effect = lambda name: name
    conn = MagicMock()
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)

    def execute(statement: Any, *_args: Any) -> MagicMock:
        sql = str(statement)
        executed.append(sql)
        if fail is not None and fail in sql:
            raise SQLAlchemyError(f"fallo en {sql}")
        return MagicMock()

    conn.execute.side_effect = execute
    engine.connect.return_value = conn
    engine.begin.return_value = conn
    return engine


def _oracle_snapshot() -> Any:
    named = lambda *names: [SimpleNamespace(name=n) for n in names]  # noqa: E731
    return SimpleNamespace(
        foreign_keys=lambda table: named(f"fk_{table}"),
        checks=lambda table: named("SYS_C001", f"ck_{table}"),
        uniques=lambda table: named(),
    )


def _journal(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


@pytest.mark.parametrize("dialect", ["mssql", "postgresql"])
def test_journal_is_written_before_disabling_and_restore_reenables(tmp_path: Path, dialect: str) -> None:
    journal = tmp_path / "out" / JOURNAL_FILENAME
    executed: list[str] = []
    engine = _engine(dialect, executed)
    seen_journal: list[bool] = []
    original = engine.connect.return_value.execute.side_effect

    def spy(statement: Any, *args: Any) -> Any:
        seen_journal.append(journal.exists())
        return original(statement, *args)

    engine.connect.return_value.execute.side_effect = spy

    ConstraintManager(engine, "dbo", journal_path=journal).disable_all(["padre", "hija"])  # y el proceso «muere»

    assert seen_journal and all(seen_journal)  # el diario existía antes de la primera sentencia
    data = _journal(journal)
    assert (data["dialect"], data["schema"], data["tables"]) == (dialect, "dbo", ["padre", "hija"])

    executed.clear()
    with patch.object(ConstraintManager, "_snapshot", return_value=SimpleNamespace(foreign_keys=lambda _t: [])):
        results = restore_constraints(_engine(dialect, executed), journal)

    keyword = "CHECK CONSTRAINT ALL" if dialect == "mssql" else "ENABLE TRIGGER ALL"
    assert [s for s in executed if keyword in s] == [s for s in executed if "padre" in s or "hija" in s]
    assert sum(keyword in s for s in executed) == 2
    assert all(r.status == "enabled" for r in results)
    assert not journal.exists()
    assert restore_constraints(_engine(dialect, []), journal) == []  # idempotente: ya restaurado


def test_oracle_journal_lists_each_constraint(tmp_path: Path) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    executed: list[str] = []
    with patch.object(ConstraintManager, "_snapshot", return_value=_oracle_snapshot()):
        ConstraintManager(_engine("oracle", executed), journal_path=journal).disable_all(["padre"])

    assert _journal(journal)["constraints"] == [["padre", "fk_padre"], ["padre", "ck_padre"]]
    assert [s for s in executed if "DISABLE" in s] == [
        "ALTER TABLE padre DISABLE CONSTRAINT fk_padre",
        "ALTER TABLE padre DISABLE CONSTRAINT ck_padre",
    ]

    executed.clear()
    results = restore_constraints(_engine("oracle", executed), str(journal))

    # Al revés que al desactivar: una UNIQUE tiene que estar activa antes que las FK que la usan (11.2.0)
    assert executed == [
        "ALTER TABLE padre ENABLE VALIDATE CONSTRAINT ck_padre",
        "ALTER TABLE padre ENABLE VALIDATE CONSTRAINT fk_padre",
    ]
    assert [(r.constraint_name, r.status) for r in results] == [("fk_padre", "enabled"), ("ck_padre", "enabled")]
    assert not journal.exists()


@pytest.mark.parametrize("dialect", ["mssql", "postgresql"])
def test_previous_state_survives_a_dead_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dialect: str) -> None:
    """D-5 (9.6.0): lo que ya estaba desactivado o sin validar se restaura igual, también desde el diario."""
    states = [("apagada", "D"), ("sin_validar", "N"), ("normal", "O")][:2]
    monkeypatch.setattr(constraints_mod, "integrity_states", lambda *_: states)
    seen: list[Any] = []

    def restore(_conn: Any, _dialect: Any, table: Any, given: Any) -> list[str]:
        seen.append((table.name, list(given)))
        return ["RESTAURA"]

    monkeypatch.setattr(constraints_mod, "integrity_restore_sql", restore)
    journal = tmp_path / JOURNAL_FILENAME
    ConstraintManager(_engine(dialect, []), "dbo", journal_path=journal).disable_all(["t"])
    assert _journal(journal)["previous_states"] == [["t", "apagada", "D"], ["t", "sin_validar", "N"]]

    with patch.object(ConstraintManager, "_snapshot", return_value=SimpleNamespace(foreign_keys=lambda _t: [])):
        results = restore_constraints(_engine(dialect, []), journal)

    assert seen == [("t", states)]
    assert ("sin_validar", "unverified") in [(r.constraint_name, r.status) for r in results]
    assert "failed" not in [r.status for r in results]


def test_oracle_leaves_disabled_and_unvalidated_as_they_were(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _engine("oracle", executed := [])
    engine.dialect.denormalize_name.side_effect = lambda name: name
    monkeypatch.setattr(constraints_mod.facts, "disabled_constraints", lambda *_: {"ck_padre"})
    monkeypatch.setattr(constraints_mod.facts, "unvalidated_constraints", lambda *_: ["fk_padre"])
    with patch.object(ConstraintManager, "_snapshot", return_value=_oracle_snapshot()):
        with ConstraintManager(engine, journal_path=tmp_path / JOURNAL_FILENAME) as manager:
            manager.disable_all(["padre"])

    assert [s for s in executed if s.startswith("ALTER")] == [
        "ALTER TABLE padre DISABLE CONSTRAINT fk_padre",
        "ALTER TABLE padre ENABLE NOVALIDATE CONSTRAINT fk_padre",
    ]
    assert [(r.constraint_name, r.status) for r in manager.constraint_results] == [("fk_padre", "unverified")]


def test_normal_exit_removes_the_journal(tmp_path: Path) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    with ConstraintManager(_engine("mssql", []), journal_path=journal) as manager:
        manager.disable_all(["t"])
        assert journal.exists()
    assert not journal.exists()
    assert [r.status for r in manager.constraint_results] == ["enabled"]


def test_a_failed_reactivation_keeps_the_journal(tmp_path: Path) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    engine = _engine("mssql", [], fail="WITH CHECK")
    with ConstraintManager(engine, journal_path=journal) as manager:
        manager.disable_all(["t"])

    assert [r.status for r in manager.constraint_results] == ["failed"]
    assert journal.exists()  # para reintentar con restore_constraints tras corregir los datos


def test_session_level_dialects_have_no_journal(tmp_path: Path) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    engine = _engine("mysql", [])
    with patch("util_bbdd.dump._constraints.event"):
        ConstraintManager(engine, journal_path=journal, validate_fks_after=False).disable_all(["t"])
    assert not journal.exists()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("no es json", "JSON no válido"),
        ('{"format": "otro"}', "format"),
        ('{"format": "util_bbdd.dump_constraints_journal", "format_version": 9}', "format_version"),
        (
            '{"format": "util_bbdd.dump_constraints_journal", "format_version": 1, "dialect": "mysql"}',
            "sin diario",
        ),
        (
            '{"format": "util_bbdd.dump_constraints_journal", "format_version": 1, "dialect": "oracle", '
            '"constraints": [["t"]]}',
            "constraints",
        ),
        (
            '{"format": "util_bbdd.dump_constraints_journal", "format_version": 1, "dialect": "oracle", '
            '"constraints": [["t", "ck"]], "previous_states": [["t", "ck"]]}',
            "previous_states",
        ),
    ],
)
def test_invalid_journal(tmp_path: Path, content: str, message: str) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    journal.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        restore_constraints(_engine("oracle", []), journal)
    assert journal.exists()


def test_journal_of_another_engine(tmp_path: Path) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    ConstraintManager(_engine("mssql", []), journal_path=journal).disable_all(["t"])
    with pytest.raises(ValueError, match="es de mssql"):
        restore_constraints(_engine("postgresql", []), journal)


def test_unwritable_journal_stops_before_disabling(tmp_path: Path) -> None:
    blocker = tmp_path / "fichero"
    blocker.write_text("x", encoding="utf-8")
    executed: list[str] = []
    with pytest.raises(DumpConstraintError, match="diario"):
        ConstraintManager(_engine("mssql", executed), journal_path=blocker / JOURNAL_FILENAME).disable_all(["t"])
    assert executed == []


def _orchestrator(dialect: str, output_dir: Path) -> DumpOrchestrator:
    orchestrator = DumpOrchestrator.__new__(DumpOrchestrator)
    engine = _engine(dialect, [])
    orchestrator._cfg = DumpConfig(engine, engine, output_dir=output_dir, truncate_target=True)
    return orchestrator


def test_dump_refuses_to_start_with_a_pending_journal(tmp_path: Path) -> None:
    orchestrator = _orchestrator("oracle", tmp_path)
    assert orchestrator._constraints_journal_path() == tmp_path / JOURNAL_FILENAME
    (tmp_path / JOURNAL_FILENAME).write_text("{}", encoding="utf-8")
    with pytest.raises(DumpConstraintError, match="restore_constraints"):
        orchestrator._constraints_journal_path()


def test_dump_without_journal_for_other_engines(tmp_path: Path) -> None:
    assert _orchestrator("sqlite", tmp_path)._constraints_journal_path() is None
    assert _orchestrator("mariadb", tmp_path)._constraints_journal_path() is None


def _identity(monkeypatch: pytest.MonkeyPatch, server: str | None, database: str | None) -> None:
    monkeypatch.setattr(constraints_mod.facts, "server_identity", lambda _conn: (server, database))


@pytest.mark.parametrize("dialect", ["mssql", "postgresql"])
@pytest.mark.parametrize("current", [("srv", "otra"), ("otro", "ventas")])
def test_journal_of_another_database_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dialect: str, current: tuple[str, str]
) -> None:
    """DP-12 (11.1.0): restaurar en otra base borraba el diario y dejaba la primera desactivada."""
    journal = tmp_path / JOURNAL_FILENAME
    _identity(monkeypatch, "srv", "ventas")
    ConstraintManager(_engine(dialect, []), "dbo", journal_path=journal).disable_all(["t"])
    assert (_journal(journal)["server"], _journal(journal)["database"]) == ("srv", "ventas")

    _identity(monkeypatch, *current)
    executed: list[str] = []
    with pytest.raises(InvalidArgumentError, match="check_database=False") as caught:
        restore_constraints(_engine(dialect, executed), journal)
    assert caught.value.code == "DUMP_JOURNAL_DATABASE_MISMATCH"
    assert executed == [] and journal.exists()

    with patch.object(ConstraintManager, "_snapshot", return_value=SimpleNamespace(foreign_keys=lambda _t: [])):
        restore_constraints(_engine(dialect, executed), journal, check_database=False)
    assert executed and not journal.exists()


@pytest.mark.parametrize(
    ("written", "current"),
    [
        (("srv", "ventas"), ("srv", "ventas")),
        ((None, "ventas"), ("srv", "ventas")),  # sin permiso para leer el servidor en uno de los dos
        (("srv", "ventas"), (None, None)),
        ((None, None), ("srv", "ventas")),
    ],
)
def test_what_is_not_known_is_not_compared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, written: tuple[Any, Any], current: tuple[Any, Any]
) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    _identity(monkeypatch, *written)
    ConstraintManager(_engine("mssql", []), "dbo", journal_path=journal).disable_all(["t"])
    _identity(monkeypatch, *current)

    assert [r.status for r in restore_constraints(_engine("mssql", []), journal)] == ["enabled"]


def test_journal_without_database_is_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Los diarios anteriores a la 11.1.0 no llevan ``server`` ni ``database``."""
    journal = tmp_path / JOURNAL_FILENAME
    ConstraintManager(_engine("mssql", []), "dbo", journal_path=journal).disable_all(["t"])
    data = {key: value for key, value in _journal(journal).items() if key not in ("server", "database")}
    journal.write_text(json.dumps(data), encoding="utf-8")
    _identity(monkeypatch, "srv", "ventas")

    assert [r.status for r in restore_constraints(_engine("mssql", []), journal)] == ["enabled"]


def test_unreadable_identity_does_not_stop_the_dump(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    journal = tmp_path / JOURNAL_FILENAME
    monkeypatch.setattr(constraints_mod.facts, "server_identity", MagicMock(side_effect=SQLAlchemyError("permiso")))

    ConstraintManager(_engine("mssql", []), "dbo", journal_path=journal).disable_all(["t"])

    assert (_journal(journal)["server"], _journal(journal)["database"]) == (None, None)


def test_unread_foreign_keys_keep_the_journal(tmp_path: Path) -> None:
    """DP-11 (11.1.0): PostgreSQL borraba el diario sin resultados aunque no hubiera validado ninguna FK."""
    journal = tmp_path / JOURNAL_FILENAME
    manager = ConstraintManager(_engine("postgresql", []), "dbo", journal_path=journal)
    manager.disable_all(["a", "b"])

    with patch.object(ConstraintManager, "_snapshot", return_value=None):
        results = manager.enable_all()

    assert [(r.table_name, r.constraint_name, r.status) for r in results] == [
        ("a", "FOREIGN KEYS", "unverified"),
        ("b", "FOREIGN KEYS", "unverified"),
    ]
    assert journal.exists()  # para reintentar la validación
    with patch.object(ConstraintManager, "_snapshot", return_value=SimpleNamespace(foreign_keys=lambda _t: [])):
        assert restore_constraints(_engine("postgresql", []), journal) == []
    assert not journal.exists()
