"""H-1 (B-2, 2026-12-20): ``_read_chunks`` construye el DataFrame desde tuplas y no desde ``Row`` de SQLAlchemy.

El DataFrame tiene que ser el mismo que con las filas tal cual (PD-05: ``dtype=object``, cada valor como lo da el
driver), también con valores ``None`` y ``bytes`` y con nombres de columna repetidos.
"""

from __future__ import annotations

import pandas as pd
import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Row

from util_bbdd.dump.orchestrator import _read_chunks

pytestmark = pytest.mark.unit

SQL = "SELECT id, name, price, data, id AS id, note FROM t ORDER BY id"


@pytest.fixture
def conn():
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        connection.exec_driver_sql("CREATE TABLE t (id INTEGER, name TEXT, price NUMERIC(10, 2), data BLOB, note TEXT)")
        connection.execute(
            text("INSERT INTO t VALUES (:id, :name, :price, :data, :note)"),
            [
                {
                    "id": i,
                    "name": f"n{i}",
                    "price": "12.34",
                    "data": bytes([i % 256]) * 3,
                    "note": None if i % 2 else "x",
                }
                for i in range(1, 8)
            ],
        )
        yield connection
    engine.dispose()


def _expected(connection, chunk_size: int) -> list[pd.DataFrame]:
    """Los DataFrames de antes de H-1: ``pd.DataFrame(rows)`` con las filas ``Row`` tal cual."""
    result = connection.execute(text(SQL))
    keys = list(result.keys())
    frames = []
    while rows := result.fetchmany(chunk_size):
        assert all(isinstance(row, Row) and not isinstance(row, tuple) for row in rows)
        frames.append(pd.DataFrame(rows, columns=keys, dtype=object))
    return frames


@pytest.mark.parametrize("chunk_size", [3, 100])
def test_same_dataframes_as_from_rows(conn, chunk_size):
    got = list(_read_chunks(conn, SQL, chunk_size))
    expected = _expected(conn, chunk_size)

    assert len(got) == len(expected) == -(-7 // chunk_size)
    for frame, ref in zip(got, expected, strict=True):
        assert frame.equals(ref)
        assert list(frame.columns) == ["id", "name", "price", "data", "id", "note"]
        assert all(dtype == "object" for dtype in frame.dtypes)


def test_values_keep_driver_values_and_types(conn):
    frame = next(_read_chunks(conn, SQL, 100))
    rows = conn.execute(text(SQL)).fetchall()

    for i, row in enumerate(rows):
        values = frame.iloc[i].tolist()
        assert values == list(row)
        assert [type(v) for v in values] == [type(v) for v in row]
    assert frame.iloc[0].tolist() == [1, "n1", 12.34, b"\x01\x01\x01", 1, None]


def test_empty_result_yields_nothing(conn):
    assert list(_read_chunks(conn, "SELECT * FROM t WHERE id < 0", 10)) == []
