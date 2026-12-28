"""Nombres con dos puntos, horas de MySQL hacia texto y cancelación en paralelo (11.2.0)."""

from __future__ import annotations

import datetime as dt

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from sqlalchemy import create_engine
from sqlalchemy.dialects import mysql
from sqlalchemy.types import VARCHAR

from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.dump._value_policies import build_chunk_policy
from util_bbdd.exceptions import OperationCancelledError
from util_bbdd.progress import CancellationToken, ProgressEvent

pytestmark = pytest.mark.unit


def _databases(tmp_path: Path, ddl: list[str], rows: list[str]) -> tuple[Any, Any]:
    engines = [create_engine(f"sqlite:///{tmp_path / name}.db") for name in ("origen", "destino")]
    for engine, statements in zip(engines, ([*ddl, *rows], ddl), strict=True):
        with engine.begin() as conn:
            for statement in statements:
                conn.exec_driver_sql(statement)
    return engines[0], engines[1]


@pytest.mark.parametrize("ranges", [1, 2])
def test_a_column_or_table_name_with_a_colon_is_dumped(tmp_path: Path, ranges: int) -> None:
    ddl = ['CREATE TABLE "t :x" ("id :pk" INTEGER PRIMARY KEY, "imp :eur" INTEGER)']
    rows = ['INSERT INTO "t :x" VALUES (1, 10), (2, 20), (3, 30)']
    source, target = _databases(tmp_path, ddl, rows)
    with target.begin() as conn:
        conn.exec_driver_sql('INSERT INTO "t :x" VALUES (9, 90)')

    config = DumpConfig(
        source, target, truncate_target=True, parallel_pk_ranges=ranges, profile_data=True, output_dir=tmp_path / "out"
    )
    result = DumpOrchestrator(config).run()

    assert [(r.status, r.error_msg) for r in result.table_results] == [("success", "")]
    with target.connect() as conn:
        assert conn.exec_driver_sql('SELECT * FROM "t :x" ORDER BY 1').all() == [(1, 10), (2, 20), (3, 30)]


def test_a_mysql_time_is_written_to_a_text_column_as_the_server_writes_it() -> None:
    pairs = [({"name": "h", "type": mysql.TIME(fsp=6)}, {"name": "h", "type": VARCHAR(20)})]
    policy = build_chunk_policy(
        "t",
        "mysql",
        "postgresql",
        pairs,
        timezone_policy="naive",
        empty_string_policy="null",
        nan_policy="keep",
        zero_date_policy="error",
    )
    values = [
        dt.timedelta(hours=1, minutes=30),
        dt.timedelta(hours=-838, minutes=-59, seconds=-59),
        -dt.timedelta(seconds=1, microseconds=500_000),
        None,
    ]
    chunk = policy.apply(pd.DataFrame({"h": pd.Series(values, dtype=object)}))

    assert list(chunk["h"]) == ["01:30:00", "-838:59:59", "-00:00:01.500000", None]


def test_cancelling_in_parallel_still_reports_the_tables_that_finished(tmp_path: Path) -> None:
    names = ["a", "b", "c"]
    ddl = [f"CREATE TABLE {n} (id INTEGER PRIMARY KEY)" for n in names]
    source, target = _databases(tmp_path, ddl, [f"INSERT INTO {n} VALUES (1)" for n in names])
    events: list[ProgressEvent] = []
    original = DumpOrchestrator._load_one_table

    def load(self: DumpOrchestrator, src_table: str, *args: Any) -> Any:
        if src_table == "a":
            raise OperationCancelledError("cancelado")
        return original(self, src_table, *args)

    def failed_first(futures: Any) -> Any:
        """El peor orden: la tabla que se cancela sale antes que las terminadas."""
        return sorted(futures, key=lambda future: futures[future])

    config = DumpConfig(source, target, max_parallel_tables=2, output_dir=tmp_path / "out")
    orchestrator = DumpOrchestrator(config)
    with (
        patch.object(DumpOrchestrator, "_load_one_table", load),
        patch("util_bbdd.dump.orchestrator.as_completed", failed_first),
        pytest.raises(OperationCancelledError),
    ):
        orchestrator.run(on_progress=events.append, cancel_token=CancellationToken())

    assert [e.message for e in events if e.phase == "tables" and e.current] == ["b", "c"]
