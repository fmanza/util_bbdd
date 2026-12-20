"""9.2.0 (L1): los avisos de longitud hacia Oracle llevan ``ORACLE_LENGTH_EXCEEDED`` y la alternativa con EXTENDED.

``proposals`` es el tipo que tendría la columna con ``oracle_max_string_size=32767``: solo con ``4000``, si así cabe en
un tipo en línea distinto del emitido. El mensaje y el comentario DDL no cambian (la huella del plan tampoco).
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlanner, MigrationWarning

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit


def _warning(source: str, data_type: str, length: int, **planner_kw: Any) -> MigrationWarning | None:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "txt", 2, data_type, data_type.split("(")[0], length=length),
    ]
    planner = MigrationPlanner(source, "oracle", view_strategy="passthrough", **planner_kw)
    plan = planner.plan(fake_manager(source, *objects), "S")
    column = next(c for c in plan.tables[0].columns if c.original_name == "txt")
    found = [w for w in column.warnings if w.code == "ORACLE_LENGTH_EXCEEDED"]
    assert len(found) <= 1
    return found[0] if found else None


@pytest.mark.parametrize(
    ("source", "data_type", "length", "target", "proposals"),
    [
        ("sqlserver", "nvarchar", 3000, "NCLOB", ("NVARCHAR2(3000)",)),
        ("sqlserver", "nchar", 1500, "NVARCHAR2(1500)", ()),
        ("sqlserver", "nchar", 3000, "NCLOB", ("NVARCHAR2(3000)",)),
        ("sqlserver", "char", 3000, "VARCHAR2(3000 CHAR)", ()),
        ("sqlserver", "char", 8000, "CLOB", ("VARCHAR2(8000 CHAR)",)),
        ("sqlserver", "varchar", 8000, "CLOB", ("VARCHAR2(8000 CHAR)",)),
        ("sqlserver", "varbinary", 3000, "BLOB", ("RAW(3000)",)),
        ("postgresql", "character", 5000, "CLOB", ("VARCHAR2(5000 CHAR)",)),
        ("postgresql", "character varying", 40000, "CLOB", ()),
        ("postgresql", "character varying", 5000, "CLOB", ("VARCHAR2(5000 CHAR)",)),
        ("postgresql", "bit varying", 5000, "CLOB", ("VARCHAR2(5000)",)),
        ("mariadb", "varchar", 5000, "CLOB", ("VARCHAR2(5000 CHAR)",)),
        ("mariadb", "varbinary", 3000, "BLOB", ("RAW(3000)",)),
    ],
)
def test_code_and_extended_proposal(
    source: str, data_type: str, length: int, target: str, proposals: tuple[str, ...]
) -> None:
    warning = _warning(source, data_type, length)
    assert warning is not None
    assert warning.severity == "WARNING"
    assert warning.target_type == target
    assert warning.proposals == proposals


def test_byte_semantics_proposal_without_char() -> None:
    warning = _warning("sqlserver", "char", 8000, oracle_length_semantics="BYTE")
    assert warning is not None
    assert warning.proposals == ("VARCHAR2(8000)",)


def test_extended_plan_has_no_proposals() -> None:
    warning = _warning("sqlserver", "char", 3000, oracle_max_string_size=32767)
    assert warning is not None
    assert warning.target_type == "VARCHAR2(3000 CHAR)"
    assert warning.proposals == ()


@pytest.mark.parametrize(
    ("source", "data_type", "length"),
    [("sqlserver", "nvarchar", 2000), ("sqlserver", "char", 2000), ("mariadb", "varchar", 4000)],
)
def test_within_limit_has_no_code(source: str, data_type: str, length: int) -> None:
    assert _warning(source, data_type, length) is None


def test_message_and_ddl_comment_unchanged() -> None:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "txt", 2, "varchar", "varchar", length=5000),
    ]
    plan = MigrationPlanner("mariadb", "oracle", view_strategy="passthrough").plan(
        fake_manager("mariadb", *objects), "S"
    )
    column = next(c for c in plan.tables[0].columns if c.original_name == "txt")
    assert column.ddl_comment == "-- AVISO: VARCHAR(5000) → CLOB (supera límite VARCHAR2 Oracle 4000)"
    warning = next(w for w in column.warnings if w.code == "ORACLE_LENGTH_EXCEEDED")
    assert warning.message == "VARCHAR(5000) supera límite VARCHAR2 Oracle (4000); mapeado a CLOB"
