"""Decimales hacia columnas enteras: el script del modo seco guarda lo mismo que la carga (11.2.6)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from sqlalchemy import BigInteger, Column, Integer, MetaData, Table, create_engine, insert
from sqlalchemy.dialects import mssql, mysql, oracle, postgresql, sqlite
from sqlalchemy.pool import StaticPool

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._support.sql_helpers import generate_insert_sql, generate_update_sql

pytestmark = pytest.mark.unit

TABLE = Table("t", MetaData(), Column("id", Integer, primary_key=True), Column("a", BigInteger))
DIALECTS: dict[str, Any] = {
    "sqlite": sqlite.dialect(),
    "postgresql": postgresql.dialect(),
    "mysql": mysql.dialect(),
    "mssql": mssql.dialect(),
    "oracle": oracle.dialect(),
}


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("value", "expected", "in_mysql"),
    [
        (0.5, "0.5", "0.5e0"),
        (-2.5, "-2.5", "-2.5e0"),
        (np.float64(1.5), "1.5", "1.5e0"),
        (1e-7, "0.0000001", "1e-07"),
        (Decimal("2.50"), "2.50", "2.50"),
        (Decimal("1E-7"), "0.0000001", "0.0000001"),
        (3.0, "3", "3"),
        (Decimal("3.00"), "3", "3"),
        (7, "7", "7"),
        (None, "NULL", "NULL"),
    ],
)
def test_the_literal_keeps_the_decimals(dialect: str, value: Any, expected: str, in_mysql: str) -> None:
    wanted = in_mysql if dialect == "mysql" else expected
    # La segunda fila tiene otras claves: va por el camino por fila.
    records: list[dict[str, Any]] = [{"id": 1, "a": value}, {"a": value}]

    lines = generate_insert_sql(insert(TABLE), records, DIALECTS[dialect])

    assert [f"(1, {wanted})" in lines[0], f"({wanted})" in lines[1]] == [True, True], lines


@pytest.mark.parametrize("dialect", DIALECTS)
def test_the_update_keeps_the_decimals(dialect: str) -> None:
    lines = generate_update_sql(
        table=TABLE,
        records=[{"id": 1, "a": Decimal("1.5")}, {"id": None, "a": Decimal("1.5")}],
        update_cols=["a"],
        pk_param_map={"id": "id"},
        pk_cols=["id"],
        dialect=DIALECTS[dialect],
    )

    assert all("a=1.5 " in line for line in lines), lines


@pytest.mark.parametrize("values", [[0.5, 2.5, -1.5, 3.0], [Decimal("0.5"), 7, None, Decimal("1E-7")]])
@pytest.mark.parametrize("operation", ["insert", "update"])
def test_the_script_stores_the_same_as_the_load(operation: str, values: list[Any], tmp_path: Path) -> None:
    df = pd.DataFrame({"id": range(4), "a": pd.Series(values, dtype=object)})
    results: list[list[Any]] = []
    for dry_run in (False, True):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY, a INTEGER)")
            if operation == "update":
                conn.exec_driver_sql("INSERT INTO t VALUES (0, 9), (1, 9), (2, 9), (3, 9)")
        getattr(BulkCrud(engine), f"bulk_{operation}_from_df")(
            df, "t", dry_run=dry_run, path_sql=tmp_path / str(dry_run)
        )
        with engine.begin() as conn:
            if dry_run:
                script = next((tmp_path / "True").rglob("*.sql")).read_text(encoding="utf-8")
                for line in script.splitlines():
                    if line.startswith(("INSERT", "UPDATE")):
                        conn.exec_driver_sql(line)
            results.append([row[0] for row in conn.exec_driver_sql("SELECT a FROM t ORDER BY id")])

    assert results[1] == results[0] == [None if value is None else float(value) for value in values]
