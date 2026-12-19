"""9.1.1: longitudes de ``NVARCHAR2``, ``NCHAR`` y ``CHAR`` hacia Oracle que no caben (ORA-00910 medido en el banco).

``NVARCHAR2`` admite 2000 caracteres (``AL16UTF16``) con ``MAX_STRING_SIZE=STANDARD`` y 16383 con ``EXTENDED``;
``NCHAR`` 1000 y ``CHAR`` 2000 con cualquiera. Por encima el transformer emite el tipo que cabe y avisa con WARNING.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlanner

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit


def _column(source: str, data_type: str, length: int | None, **planner_kw: Any) -> Any:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "txt", 2, data_type, data_type.split("(")[0], length=length),
    ]
    planner = MigrationPlanner(source, "oracle", view_strategy="passthrough", **planner_kw)
    plan = planner.plan(fake_manager(source, *objects), "S")
    return next(c for c in plan.tables[0].columns if c.original_name == "txt")


def _target(source: str, data_type: str, length: int, **planner_kw: Any) -> str:
    return str(_column(source, data_type, length, **planner_kw).target_type)


def _warned(source: str, data_type: str, length: int, **planner_kw: Any) -> bool:
    column = _column(source, data_type, length, **planner_kw)
    return any(w.severity == "WARNING" and w.target_type == column.target_type for w in column.warnings)


@pytest.mark.parametrize(
    ("data_type", "length", "expected"),
    [
        ("nvarchar", 2000, "NVARCHAR2(2000)"),
        ("nvarchar", 2001, "NCLOB"),
        ("nvarchar", 4000, "NCLOB"),
        ("nchar", 1000, "NCHAR(1000)"),
        ("nchar", 1001, "NVARCHAR2(1001)"),
        ("nchar", 2001, "NCLOB"),
        ("char", 2000, "CHAR(2000)"),
        ("char", 2001, "VARCHAR2(2001 CHAR)"),
        ("char", 8000, "CLOB"),
    ],
)
def test_sqlserver_standard(data_type: str, length: int, expected: str) -> None:
    assert _target("sqlserver", data_type, length) == expected


@pytest.mark.parametrize(
    ("data_type", "length", "expected"),
    [
        ("nvarchar", 4000, "NVARCHAR2(4000)"),
        ("nchar", 4000, "NVARCHAR2(4000)"),
        ("char", 8000, "VARCHAR2(8000 CHAR)"),
    ],
)
def test_sqlserver_extended(data_type: str, length: int, expected: str) -> None:
    assert _target("sqlserver", data_type, length, oracle_max_string_size=32767) == expected


def test_sqlserver_byte_semantics() -> None:
    assert _target("sqlserver", "char", 2001, oracle_length_semantics="BYTE") == "VARCHAR2(2001)"


@pytest.mark.parametrize(("data_type", "length"), [("nvarchar", 2001), ("nchar", 1001), ("char", 2001)])
def test_sqlserver_overflow_warns(data_type: str, length: int) -> None:
    assert _warned("sqlserver", data_type, length)


@pytest.mark.parametrize(("data_type", "length"), [("nvarchar", 2000), ("nchar", 1000), ("char", 2000)])
def test_sqlserver_within_limit_does_not_warn(data_type: str, length: int) -> None:
    assert not _warned("sqlserver", data_type, length)


@pytest.mark.parametrize(
    ("data_type", "length", "expected"),
    [
        ("character", 2000, "CHAR(2000)"),
        ("character", 2001, "VARCHAR2(2001 CHAR)"),
        ("character", 5000, "CLOB"),
        ("bit", 2000, "CHAR(2000)"),
        ("bit", 2001, "VARCHAR2(2001 CHAR)"),
        ("bit varying", 4000, "VARCHAR2(4000)"),
        ("bit varying", 4001, "CLOB"),
    ],
)
def test_postgresql(data_type: str, length: int, expected: str) -> None:
    assert _target("postgresql", data_type, length) == expected
    if length > 2000 and data_type != "bit varying" or length > 4000:
        assert _warned("postgresql", data_type, length)
