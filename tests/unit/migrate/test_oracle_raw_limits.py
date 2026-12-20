"""9.2.0 (L4): ``RAW`` hacia Oracle con el límite de ``MAX_STRING_SIZE``.

``RAW`` admite 2000 bytes con ``STANDARD`` y 32767 con ``EXTENDED`` (documentación de Oracle). Hasta 9.1.1 el límite
era fijo (2000) y ``BINARY(n)`` de SQL Server se emitía ``RAW(n)`` sin comprobarlo: con n > 2000 Oracle rechazaba el DDL.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlanner

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit


def _column(source: str, data_type: str, length: int, **planner_kw: Any) -> Any:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "bin", 2, data_type, data_type, length=length),
    ]
    planner = MigrationPlanner(source, "oracle", view_strategy="passthrough", **planner_kw)
    plan = planner.plan(fake_manager(source, *objects), "S")
    return next(c for c in plan.tables[0].columns if c.original_name == "bin")


@pytest.mark.parametrize(
    ("source", "data_type", "length", "standard", "extended"),
    [
        ("sqlserver", "binary", 2000, "RAW(2000)", "RAW(2000)"),
        ("sqlserver", "binary", 3000, "BLOB", "RAW(3000)"),
        ("sqlserver", "varbinary", 2000, "RAW(2000)", "RAW(2000)"),
        ("sqlserver", "varbinary", 8000, "BLOB", "RAW(8000)"),
        ("mariadb", "varbinary", 3000, "BLOB", "RAW(3000)"),
        ("mariadb", "varbinary", 40000, "BLOB", "BLOB"),
        ("mariadb", "binary", 255, "RAW(255)", "RAW(255)"),
    ],
)
def test_raw_limit_follows_max_string_size(
    source: str, data_type: str, length: int, standard: str, extended: str
) -> None:
    assert _column(source, data_type, length).target_type == standard
    assert _column(source, data_type, length, oracle_max_string_size=32767).target_type == extended


def test_sqlserver_binary_over_limit_warns_with_extended_proposal() -> None:
    column = _column("sqlserver", "binary", 3000)
    warning = next(w for w in column.warnings if w.code == "ORACLE_LENGTH_EXCEEDED")
    assert warning.severity == "WARNING"
    assert warning.source_type == "BINARY(3000)"
    assert warning.proposals == ("RAW(3000)",)
    assert column.ddl_comment == "-- AVISO: BINARY(3000) → BLOB (supera el límite de RAW en Oracle (2000))"


def test_extended_message_names_the_extended_limit() -> None:
    column = _column("mariadb", "varbinary", 40000, oracle_max_string_size=32767)
    warning = next(w for w in column.warnings if w.code == "ORACLE_LENGTH_EXCEEDED")
    assert "(32767)" in warning.message
    assert warning.proposals == ()


def test_varbinary_message_unchanged_by_default() -> None:
    # El comentario DDL de VARBINARY es el genérico del mapa de tipos (anterior a 9.2.0, sin cambios); el aviso de
    # longitud conserva su mensaje.
    column = _column("mariadb", "varbinary", 3000)
    warning = next(w for w in column.warnings if w.code == "ORACLE_LENGTH_EXCEEDED")
    assert warning.message == "VARBINARY(3000) supera límite RAW Oracle (2000); mapeado a BLOB"
