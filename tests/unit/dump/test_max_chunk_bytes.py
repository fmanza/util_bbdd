"""Lotes de lectura acotados por bytes en el volcado (L2.5 de la ola 15, P-07).

Con ``DumpConfig(max_chunk_bytes=…)`` cada tabla se lee en lotes de ``max_chunk_bytes // bytes por fila`` filas
(estimados con una muestra), como mucho ``chunk_size``. Sin la opción, lotes de ``chunk_size`` como siempre.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import create_engine, text

from util_bbdd.dump import DumpConfig, DumpOrchestrator, orchestrator as orchestrator_module
from util_bbdd.exceptions import InvalidArgumentError

pytestmark = pytest.mark.unit


def _engine(path: Path, rows: int, payload: int) -> Any:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE doc (id INTEGER PRIMARY KEY, body BLOB)"))
        for i in range(rows):
            conn.execute(text("INSERT INTO doc VALUES (:i, :b)"), {"i": i, "b": bytes([i % 256]) * payload})
    return engine


def _config(tmp_path: Path, rows: int = 50, payload: int = 1000, **kw: Any) -> DumpConfig:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    return DumpConfig(
        source_engine=_engine(tmp_path / "src.db", rows, payload),
        target_engine=_engine(tmp_path / "dst.db", 0, 0),
        tables=["doc"],
        output_dir=out,
        chunk_size=100,
        **kw,
    )


def _read_sizes(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    sizes: list[int] = []
    original = orchestrator_module._read_chunks

    def spy(conn: Any, sql: str, chunk_size: int, params: Any = None) -> Any:
        sizes.append(chunk_size)
        return original(conn, sql, chunk_size, params)

    monkeypatch.setattr(orchestrator_module, "_read_chunks", spy)
    return sizes


def test_without_the_option_tables_are_read_in_chunk_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sizes = _read_sizes(monkeypatch)
    result = DumpOrchestrator(_config(tmp_path)).run()

    assert sizes == [100]
    assert result.table_results[0].target_rows_after == 50


def test_chunks_are_bounded_by_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sizes = _read_sizes(monkeypatch)
    # ~1008 bytes por fila (1000 del BLOB + 8 del id): 10 KB → 10 filas por lote.
    result = DumpOrchestrator(_config(tmp_path, max_chunk_bytes=10_240)).run()

    assert sizes == [10]
    assert (result.table_results[0].status, result.table_results[0].target_rows_after) == ("success", 50)


def test_never_more_than_chunk_size_nor_less_than_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sizes = _read_sizes(monkeypatch)
    DumpOrchestrator(_config(tmp_path / "a", max_chunk_bytes=10**9)).run()
    DumpOrchestrator(_config(tmp_path / "b", max_chunk_bytes=1)).run()

    assert sizes == [100, 1]


def test_oracle_sample_does_not_need_oracle_12(tmp_path: Path) -> None:
    """9.9.1: ``FETCH FIRST`` da ORA-00933 en Oracle 11 y el tope se ignoraba."""
    conn = MagicMock()
    conn.dialect.name = "oracle"
    conn.execute.return_value.fetchall.return_value = [("x" * 1024,)] * 32
    size = DumpOrchestrator(_config(tmp_path, max_chunk_bytes=10_240))._table_chunk_size(conn, "t", "SELECT c FROM t")
    assert size == 10
    assert str(conn.execute.call_args.args[0]) == "SELECT * FROM (SELECT c FROM t) WHERE ROWNUM <= 32"


@pytest.mark.parametrize("value", [0, -1, 1.5, True])
def test_max_chunk_bytes_is_validated(tmp_path: Path, value: Any) -> None:
    with pytest.raises(InvalidArgumentError, match="max_chunk_bytes") as info:
        _config(tmp_path, max_chunk_bytes=value)
    assert info.value.code == "DUMP_MAX_CHUNK_BYTES_INVALID"
