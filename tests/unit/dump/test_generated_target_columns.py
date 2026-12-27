"""TY-08 (9.1.0): columnas que calcula el motor en el destino (calculadas y ``rowversion``).

Antes, el volcado y ``BulkCrud`` enviaban un valor a esas columnas y el INSERT fallaba en todos los motores. Ahora no se
leen ni se escriben, el plan avisa con ``GENERATED_TARGET_COLUMNS`` y la huella del plan no cambia.
"""

from __future__ import annotations

import logging

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Column, Integer, MetaData, Table, create_engine, text
from sqlalchemy.dialects.mssql import TIMESTAMP as MSSQL_TIMESTAMP

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._support.validation import generated_column_names, get_insert_columns, is_generated_column
from util_bbdd.dump import DumpConfig, DumpOrchestrator

SOURCE_DDL = [
    "CREATE TABLE pedido (id INTEGER PRIMARY KEY, cantidad INTEGER, precio INTEGER, total INTEGER)",
    "INSERT INTO pedido VALUES (1, 2, 10, 999)",
    "INSERT INTO pedido VALUES (2, 3, 5, 999)",
]
TARGET_DDL = [
    "CREATE TABLE pedido (id INTEGER PRIMARY KEY, cantidad INTEGER, precio INTEGER, "
    "total INTEGER GENERATED ALWAYS AS (cantidad * precio) VIRTUAL)",
]
#: Fija la fórmula de la 11.0.0: solo puede cambiar en otra versión mayor.
FINGERPRINT_110 = "b6b24bfb36ffc0f4f066ac7d1f87d7fba341cb8c2ae2a02086a8076534e1cd9f"


def _engine(path: Path, ddl: list[str]) -> Any:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for statement in ddl:
            conn.execute(text(statement))
    return engine


@pytest.fixture
def config(tmp_path: Path) -> DumpConfig:
    out = tmp_path / "out"
    out.mkdir()
    return DumpConfig(
        source_engine=_engine(tmp_path / "src.db", SOURCE_DDL),
        target_engine=_engine(tmp_path / "dst.db", TARGET_DDL),
        tables=["pedido"],
        output_dir=out,
        truncate_target=True,
    )


def test_plan_warns_and_keeps_fingerprint(config: DumpConfig) -> None:
    plan = DumpOrchestrator(config).plan()

    codes = [(w.code, w.table) for w in plan.warnings]
    assert ("GENERATED_TARGET_COLUMNS", "pedido") in codes
    entry = plan.tables[0]
    assert entry.skipped_columns == ()
    assert entry.required_target_columns == ()
    assert entry.columns == (("id", "id"), ("cantidad", "cantidad"), ("precio", "precio"))
    assert plan.fingerprint() == FINGERPRINT_110


def test_run_does_not_write_generated_columns(config: DumpConfig) -> None:
    result = DumpOrchestrator(config).run()

    assert [r.status for r in result.table_results] == ["success"]
    assert result.table_results[0].skipped_columns == []
    with config.target_engine.connect() as conn:
        rows = conn.execute(text("SELECT id, total FROM pedido ORDER BY id")).all()
    assert [tuple(r) for r in rows] == [(1, 20), (2, 15)]


def test_bulk_insert_skips_generated_columns(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    engine = _engine(tmp_path / "dst.db", TARGET_DDL)
    df = pd.DataFrame({"id": [1], "cantidad": [4], "precio": [3], "total": [0]})

    with caplog.at_level(logging.WARNING):
        BulkCrud(engine).bulk_insert_from_df(df, "pedido")

    with engine.connect() as conn:
        assert conn.execute(text("SELECT total FROM pedido")).scalar_one() == 12
    assert any("total" in r.getMessage() and "calculadas" in r.getMessage() for r in caplog.records)


def test_is_generated_column_rules() -> None:
    assert is_generated_column({"name": "x", "computed": {"sqltext": "a + b"}})
    assert is_generated_column({"name": "rv", "type": MSSQL_TIMESTAMP()})
    assert not is_generated_column({"name": "x", "type": Integer(), "computed": None})

    table = Table("t", MetaData(), Column("id", Integer, primary_key=True), Column("rv", MSSQL_TIMESTAMP()))
    assert generated_column_names(table) == ["rv"]
    assert get_insert_columns(["id", "rv"], table) == ["id"]
