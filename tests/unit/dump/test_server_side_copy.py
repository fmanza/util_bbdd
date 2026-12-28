"""Copia en el servidor del volcado (L2.1 de la ola 15, P-00): configuración y cuándo se intenta.

``DumpConfig(server_side_copy="auto")`` copia cada tabla con un ``INSERT … SELECT`` en el destino si los dos lados son
el mismo motor (PostgreSQL, MySQL/MariaDB, SQL Server, Oracle) y ``on_error="raise"``. Con SQLite, con
``on_error="isolate"`` o con ``"off"`` (por defecto) no se intenta. La copia real está en
``tests/integration/test_dump_server_copy.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import create_engine, text

from util_bbdd.dump import DumpConfig, DumpOrchestrator, _server_copy
from util_bbdd.exceptions import InvalidArgumentError

pytestmark = pytest.mark.unit


def _engine(path: Path, *rows: str) -> Any:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE cliente (id INTEGER PRIMARY KEY, nombre VARCHAR(20))"))
        for row in rows:
            conn.execute(text(f"INSERT INTO cliente VALUES {row}"))
    return engine


def _config(tmp_path: Path, **kw: Any) -> DumpConfig:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    return DumpConfig(
        source_engine=_engine(tmp_path / "src.db", "(1, 'ana')"),
        target_engine=_engine(tmp_path / "dst.db"),
        tables=["cliente"],
        output_dir=out,
        **kw,
    )


def test_server_side_copy_is_off_by_default_and_validated(tmp_path: Path) -> None:
    assert _config(tmp_path / "a").server_side_copy == "off"
    with pytest.raises(InvalidArgumentError, match="server_side_copy") as info:
        _config(tmp_path / "b", server_side_copy="always")
    assert info.value.code == "DUMP_SERVER_SIDE_COPY_INVALID"


def test_sqlite_never_tries_the_server_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    copy = MagicMock()
    monkeypatch.setattr("util_bbdd.dump.orchestrator.copy_table", copy)
    result = DumpOrchestrator(_config(tmp_path, server_side_copy="auto")).run()

    copy.assert_not_called()
    assert [t.status for t in result.table_results] == ["success"]


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("postgresql", "postgresql", True),
        ("mssql", "mssql", True),
        ("mariadb", "mariadb", True),
        ("oracle", "oracle", True),
        ("postgresql", "mssql", False),
        ("sqlite", "sqlite", False),
    ],
)
def test_same_dialect(source: str, target: str, expected: bool) -> None:
    def engine(name: str) -> Any:
        engine = MagicMock()
        engine.dialect.name = name
        return engine

    assert _server_copy.same_dialect(engine(source), engine(target)) is expected


@pytest.mark.parametrize(
    ("server_side_copy", "on_error", "tried"),
    [("auto", "raise", True), ("auto", "isolate", False), ("off", "raise", False)],
)
def test_copy_is_only_tried_with_auto_and_raise(server_side_copy: str, on_error: str, tried: bool) -> None:
    orchestrator = DumpOrchestrator.__new__(DumpOrchestrator)
    orchestrator._cfg = MagicMock(server_side_copy=server_side_copy, on_error=on_error)
    orchestrator._cfg.source_engine.dialect.name = "postgresql"
    orchestrator._cfg.target_engine.dialect.name = "postgresql"
    orchestrator.logger = MagicMock()
    orchestrator._read_plans, orchestrator._server_copy_status = {}, {}
    orchestrator._source_location, orchestrator._is_same_server = MagicMock(), True
    crud = MagicMock()
    crud.reflect_table.return_value.c = {"id": object()}
    copy = MagicMock(return_value=3)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("util_bbdd.dump.orchestrator.copy_table", copy)
        copied = orchestrator._copy_in_server("cliente", ["id"], {}, "cliente", crud, 3)

    assert (
        orchestrator._server_copy_status
        == {
            ("auto", "raise"): {"cliente": "applied"},
            ("auto", "isolate"): {"cliente": "isolate"},
            ("off", "raise"): {},
        }[(server_side_copy, on_error)]
    )
    assert copied is tried
    assert copy.called is tried


def test_a_failed_copy_falls_back_to_the_normal_path() -> None:
    orchestrator = DumpOrchestrator.__new__(DumpOrchestrator)
    orchestrator._cfg = MagicMock(server_side_copy="auto", on_error="raise")
    orchestrator._cfg.source_engine.dialect.name = "mssql"
    orchestrator._cfg.target_engine.dialect.name = "mssql"
    orchestrator.logger = MagicMock()
    orchestrator._read_plans, orchestrator._server_copy_status = {}, {}
    orchestrator._source_location, orchestrator._is_same_server = MagicMock(), True
    crud = MagicMock()
    crud.reflect_table.return_value.c = {"id": object()}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("util_bbdd.dump.orchestrator.copy_table", MagicMock(return_value=None))
        assert orchestrator._copy_in_server("cliente", ["id"], {}, "cliente", crud, 3) is False
    assert orchestrator._server_copy_status == {"cliente": "rejected_by_engine"}


def test_unknown_source_location_does_not_try_the_copy() -> None:
    """DP-15 (11.1.0): sin ella, la tabla del origen se citaba sin base y el destino se copiaba a sí mismo."""
    orchestrator = DumpOrchestrator.__new__(DumpOrchestrator)
    orchestrator._cfg = MagicMock(server_side_copy="auto", on_error="raise")
    orchestrator._cfg.source_engine.dialect.name = orchestrator._cfg.target_engine.dialect.name = "mssql"
    orchestrator._read_plans, orchestrator._server_copy_status = {}, {}
    orchestrator._source_location, orchestrator._is_same_server = None, True
    with pytest.MonkeyPatch.context() as mp:
        copy = MagicMock(return_value=3)
        mp.setattr("util_bbdd.dump.orchestrator.copy_table", copy)
        assert orchestrator._copy_in_server("cliente", ["id"], {}, "cliente", MagicMock(), 3) is False
    copy.assert_not_called()
    assert orchestrator._server_copy_status == {"cliente": "different_server"}


def test_other_server_and_conversions_do_not_try_the_copy() -> None:
    """D-1 (9.6.0): mismo motor no es mismo servidor; ``server_copy`` dice por qué fue por la vía normal."""
    orchestrator = DumpOrchestrator.__new__(DumpOrchestrator)
    orchestrator._cfg = MagicMock(server_side_copy="auto", on_error="raise")
    orchestrator._cfg.source_engine.dialect.name = orchestrator._cfg.target_engine.dialect.name = "mysql"
    orchestrator._read_plans, orchestrator._is_same_server = {}, False
    assert orchestrator._server_copy_obstacle("t") == "different_server"
    orchestrator._read_plans = {"t": MagicMock(blocks_server_copy=True)}
    assert orchestrator._server_copy_obstacle("t") == "value_conversion"
    orchestrator._cfg.target_engine.dialect.name = "postgresql"
    assert orchestrator._server_copy_obstacle("t") == "different_engine"
