"""TY-13 B3 (9.1.0, L3.3c): ``oracle_length_semantics`` y ``oracle_max_string_size`` hacia Oracle.

- ``CHAR`` (por defecto) emite ``VARCHAR2(n CHAR)``; ``BYTE`` vuelve al ``VARCHAR2(n)`` anterior a 9.1.0.
- ``32767`` (``MAX_STRING_SIZE=EXTENDED``) sube el límite a partir del que el texto va a ``CLOB`` y permite elegir
  ``VARCHAR2(32767 CHAR)`` en ``type_overrides``.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlanner

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit


def _target(source: str, data_type: str, length: int | None, **planner_kw: Any) -> str:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "txt", 2, data_type, data_type.split("(")[0], length=length),
    ]
    planner = MigrationPlanner(source, "oracle", view_strategy="passthrough", **planner_kw)
    plan = planner.plan(fake_manager(source, *objects), "S")
    return next(c.target_type for c in plan.tables[0].columns if c.original_name == "txt")


SOURCES = [("mariadb", "varchar(100)"), ("postgresql", "character varying"), ("sqlserver", "varchar(100)")]


@pytest.mark.parametrize(("source", "data_type"), SOURCES)
def test_length_semantics(source: str, data_type: str) -> None:
    assert _target(source, data_type, 100) == "VARCHAR2(100 CHAR)"
    assert _target(source, data_type, 100, oracle_length_semantics="BYTE") == "VARCHAR2(100)"


@pytest.mark.parametrize(("source", "data_type"), SOURCES)
def test_max_string_size(source: str, data_type: str) -> None:
    assert _target(source, data_type, 8000) == "CLOB"
    assert _target(source, data_type, 8000, oracle_max_string_size=32767) == "VARCHAR2(8000 CHAR)"


def test_enum_follows_the_length_semantics() -> None:
    assert _target("mariadb", "enum('a','b')", None, oracle_length_semantics="BYTE") == "VARCHAR2(255)"


def test_extended_varchar2_override_needs_32767() -> None:
    overrides = {"TEXT": "VARCHAR2(32767 CHAR)"}
    with pytest.raises(InvalidArgumentError) as info:
        MigrationPlanner("postgresql", "oracle", type_overrides=overrides)
    assert info.value.code == "MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED"

    planner = MigrationPlanner("postgresql", "oracle", type_overrides=overrides, oracle_max_string_size=32767)
    assert planner._type_overrides == overrides


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"oracle_length_semantics": "CHARS"}, "MIGRATE_ORACLE_LENGTH_SEMANTICS_INVALID"),
        ({"oracle_max_string_size": 8000}, "MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID"),
    ],
)
def test_invalid_options(kwargs: dict[str, Any], code: str) -> None:
    with pytest.raises(InvalidArgumentError) as info:
        MigrationPlanner("postgresql", "oracle", **kwargs)
    assert info.value.code == code
