"""Conversión del texto al tipo de la columna y zona horaria (B-13, B-2 y B-4, 9.5.0)."""

from __future__ import annotations

import datetime as dt
import decimal
import logging

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    text,
)
from sqlalchemy.dialects.mssql import BIT, DATETIME2, DATETIMEOFFSET
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.dialects.oracle import NUMBER

from util_bbdd.bulk import DEFAULT_NULL_MARKERS, BulkCrud
from util_bbdd.bulk._support.coerce import TableCoercer
from util_bbdd.bulk.options import AuditOptions, ExecutionOptions

pytestmark = pytest.mark.unit

UTC = dt.UTC
PLUS_2 = dt.timezone(dt.timedelta(hours=2))


def _coercer(column_type: Any, **options: Any) -> TableCoercer:
    return TableCoercer(Table("t", MetaData(), Column("c", column_type)), **{"coerce": True, **options})


@pytest.mark.parametrize(
    ("column_type", "value", "expected"),
    [
        (Integer(), "01234", 1234),
        (Integer(), "-7", -7),
        (Integer(), "5.00", 5),
        (Integer(), "5.5", "5.5"),  # no es exacto: decide el motor
        (Integer(), "1e3", "1e3"),
        (Integer(), "1,5", "1,5"),
        (Integer(), "\u0661\u0662", "\u0661\u0662"),  # dígitos no ASCII
        (BigInteger(), "18446744073709551615", 2**64 - 1),
        (BigInteger(), "18446744073709551616", "18446744073709551616"),
        (Numeric(10, 2), "1.50", decimal.Decimal("1.50")),
        (Numeric(38, 0), "12345678901234567890123456789012345678", decimal.Decimal("12345678901234567890123456789012345678")),
        (Numeric(10, 2), "Infinity", "Infinity"),
        (Numeric(10, 2), "1_000", "1_000"),
        (NUMBER(), "3", decimal.Decimal(3)),
        (Float(), "0.1", 0.1),
        (Float(), "1e999", "1e999"),
        (Boolean(), "TRUE", True),
        (BIT(), "0", False),
        (Boolean(), "yes", "yes"),
        (TINYINT(1), "true", 1),
        (TINYINT(4), "7", 7),
        (Date(), "2024-02-29", dt.date(2024, 2, 29)),
        (Date(), "2024-02-29 00:00:00", dt.date(2024, 2, 29)),
        (Date(), "2024-02-29 10:00:00", "2024-02-29 10:00:00"),
        (Date(), "2023-02-29", "2023-02-29"),
        (Date(), "03/04/2024", "03/04/2024"),  # ambigua: nunca se adivina
        (DateTime(), "2024-01-02T03:04:05.123456", dt.datetime(2024, 1, 2, 3, 4, 5, 123456)),
        (DateTime(), "2024-01-02 03:04:05.1234567", "2024-01-02 03:04:05.1234567"),
        (DateTime(timezone=True), "2024-01-02T03:04:05Z", dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)),
        (String(10), "01234", "01234"),
        (String(10), "NA", "NA"),
    ],
)  # fmt: skip
def test_only_exact_text_is_converted(column_type: Any, value: str, expected: Any) -> None:
    [result] = _coercer(column_type, null_markers=DEFAULT_NULL_MARKERS).values("c", [value])

    assert result == expected
    assert type(result) is type(expected)


def test_null_markers_only_in_typed_columns() -> None:
    values = ["NA", "", None]

    assert _coercer(Integer(), null_markers=DEFAULT_NULL_MARKERS).values("c", values) == [None, None, None]
    assert _coercer(String(5), null_markers=DEFAULT_NULL_MARKERS).values("c", values) == values
    assert _coercer(Integer()).values("c", values) == values  # por defecto no hay marcadores


def test_typed_values_are_untouched() -> None:
    values: list[Any] = [1.5, 3, decimal.Decimal("2.5"), True, b"x"]

    assert _coercer(Integer()).values("c", values) == values
    assert [type(v) for v in _coercer(Float()).values("c", [1, 2.5, None])] == [float, float, type(None)]


@pytest.mark.parametrize("value", ["2024-07-01T12:00:00+02:00", dt.datetime(2024, 7, 1, 12, tzinfo=PLUS_2)])
@pytest.mark.parametrize(("policy", "hour"), [("naive", 12), ("utc", 10)])
def test_timezone_policy_without_zone_in_the_column(value: Any, policy: str, hour: int) -> None:
    coercer = _coercer(DATETIME2(), timezone_policy=policy)

    assert coercer.values("c", [value]) == [dt.datetime(2024, 7, 1, hour)]
    assert coercer.loses_timezone("c", pd.Series([value], dtype=object)) is (policy == "naive")


def test_timezone_is_kept_when_the_column_stores_it() -> None:
    value = dt.datetime(2024, 7, 1, 12, tzinfo=PLUS_2)
    coercer = _coercer(DATETIMEOFFSET(), timezone_policy="utc")

    [result] = coercer.values("c", [value])

    assert result.utcoffset() == dt.timedelta(hours=2)
    assert not coercer.loses_timezone("c", pd.Series([value], dtype=object))


def test_timezone_policy_is_validated() -> None:
    with pytest.raises(ValueError, match="timezone_policy"):
        ExecutionOptions(timezone_policy="local")  # type: ignore[arg-type]


def test_unconvertible_counts_without_values() -> None:
    coercer = _coercer(Integer(), null_markers=("NA",))

    assert coercer.unconvertible("c", pd.Series(["1", " 2 ", "x", "NA", None, "3.5"], dtype=object)) == 2
    assert coercer.unconvertible("c", pd.Series([1, 2])) == 0


# --- BulkCrud -----------------------------------------------------------------------------------------------------


@pytest.fixture
def crud(tmp_path: Path) -> Any:
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, code VARCHAR(10), n NUMERIC(10, 2), ts DATETIME)"))
        conn.execute(text("CREATE TABLE k (code VARCHAR(10) PRIMARY KEY, v INTEGER)"))
        conn.execute(text('CREATE TABLE "a.b" (id INTEGER PRIMARY KEY, v INTEGER)'))
    yield BulkCrud(
        engine,
        audit=AuditOptions(warn_if_disabled=False),
        execution=ExecutionOptions(null_markers=DEFAULT_NULL_MARKERS),
    )
    engine.dispose()


def _rows(crud: BulkCrud, sql: str) -> list[tuple[Any, ...]]:
    with crud.engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(sql))]


def test_text_frame_round_trip(crud: BulkCrud) -> None:
    df = pd.DataFrame({"id": ["01", "2"], "code": ["007", "NA"], "n": ["1.50", "NA"], "ts": ["2024-01-02", None]})

    crud.bulk_insert_from_df(df, "t", dry_run=False)

    assert _rows(crud, "SELECT id, code, n FROM t ORDER BY id") == [(1, "007", 1.5), (2, "NA", None)]

    crud.bulk_update_from_df(pd.DataFrame({"id": ["2"], "code": ["x"]}), "t", dry_run=False)
    crud.bulk_delete_from_df(pd.DataFrame({"id": ["01"]}), "t", dry_run=False)

    assert _rows(crud, "SELECT id, code FROM t") == [(2, "x")]


def test_delete_finds_the_keys_the_insert_stored(crud: BulkCrud) -> None:
    """B-4: el INSERT recortaba los espacios de la clave y el DELETE la buscaba con ellos."""
    df = pd.DataFrame({"code": [" a ", "b"], "v": [1, 2]})
    crud.bulk_insert_from_df(df, "k", dry_run=False)

    assert crud.preview(df, "k", operation="delete").matches == 2
    crud.bulk_delete_from_df(df, "k", dry_run=False)

    assert _rows(crud, "SELECT * FROM k") == []


def test_preview_reports_unconvertible_and_dropped_zones(crud: BulkCrud) -> None:
    df = pd.DataFrame(
        {"id": ["1", "x"], "code": ["a", "b"], "n": ["1", "abc"], "ts": ["2024-07-01T12:00:00+02:00", None]}
    )

    preview = crud.preview(df, "t", operation="insert")

    assert dict(preview.unconvertible) == {"id": 1, "n": 1}
    assert [(w.code, w.params) for w in preview.warnings] == [("BULK_PREVIEW_TIMEZONE_DROPPED", {"columns": ["ts"]})]
    assert preview.ok


def test_table_with_a_dot_in_its_name(crud: BulkCrud) -> None:
    """B-11: ``a.b`` solo se interpretaba como esquema.tabla."""
    crud.bulk_insert_from_df(pd.DataFrame({"id": [1], "v": [2]}), "a.b", dry_run=False)

    assert _rows(crud, 'SELECT * FROM "a.b"') == [(1, 2)]
    with pytest.raises(Exception, match="no_existe"):
        crud.reflect_table("a.no_existe")


def test_truncated_nanoseconds_are_reported(crud: BulkCrud, caplog: pytest.LogCaptureFixture) -> None:
    exact = pd.DataFrame({"id": [1], "ts": pd.to_datetime(["2024-01-01 00:00:00.000001"]).as_unit("ns")})
    lossy = pd.DataFrame({"id": [2], "ts": pd.to_datetime(["2024-01-01 00:00:00.000000001"]).as_unit("ns")})

    with caplog.at_level(logging.WARNING):
        crud.bulk_insert_from_df(exact, "t", dry_run=False)
        assert "nanosegundos" not in caplog.text
        crud.bulk_insert_from_df(lossy, "t", dry_run=False)

    assert "nanosegundos de ts" in caplog.text


def test_truncated_nanoseconds_are_reported_once_per_stream(crud: BulkCrud, caplog: pytest.LogCaptureFixture) -> None:
    """B-5 (11.1.0): ``bulk_insert_from_chunks`` los recortaba sin avisar."""
    chunks = [
        pd.DataFrame({"id": [i], "ts": pd.to_datetime([f"2024-01-01 00:00:00.00000100{i % 3}"]).as_unit("ns")})
        for i in range(6)  # el primero no pierde nada; el segundo, el tercero y otros dos, sí
    ]

    with caplog.at_level(logging.WARNING):
        assert crud.bulk_insert_from_chunks(chunks, "t") == 6

    assert caplog.text.count("nanosegundos de ts") == 1


def test_row_update_leaves_the_key_out_of_the_set(crud: BulkCrud) -> None:
    """B-12: la PK en el SET falla con IDENTITY y cambia la clave si la intercalación no distingue mayúsculas."""
    from sqlalchemy import event

    statements: list[str] = []
    event.listen(crud.engine, "before_cursor_execute", lambda _c, _cu, sql, *_: statements.append(sql))
    crud.bulk_insert_from_df(pd.DataFrame({"code": ["a"], "v": [1]}), "k", dry_run=False)
    crud.bulk_update_from_df(pd.DataFrame({"code": ["a"], "v": [2]}), "k", dry_run=False)

    [update] = [sql for sql in statements if sql.startswith("UPDATE")]
    assert "code" not in update.split("WHERE")[0]
    assert _rows(crud, "SELECT * FROM k") == [("a", 2)]
