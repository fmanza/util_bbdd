"""TY-04 (9.1.0): el texto hacia Oracle se emite en caracteres (``VARCHAR2(n CHAR)``), desde PG, MariaDB y SQL Server."""

from __future__ import annotations

import pytest

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.postgresql_to_oracle import PostgreSQLToOracleTransformer
from util_bbdd.migrate.transformers.sqlserver_to_oracle import SQLServerToOracleTransformer

Transformer = PostgreSQLToOracleTransformer | MariaDBToOracleTransformer | SQLServerToOracleTransformer


def _transform(transformer: Transformer, source_type: str, length: int) -> CanonicalColumn:
    column = CanonicalColumn(
        name="C", original_name="C", source_type=source_type, target_type="", nullable=True, default=None,
        comment="", ordinal=1, char_length=length,
    )  # fmt: skip
    table = CanonicalTable(
        name="T", original_name="T", schema="S", columns=[column], primary_key=[], indexes=[], foreign_keys=[],
        comment="", warnings=[],
    )  # fmt: skip
    return transformer.transform([table])[0].columns[0]


CASES = [
    (PostgreSQLToOracleTransformer(), "CHARACTER VARYING"),
    (MariaDBToOracleTransformer(), "VARCHAR"),
    (SQLServerToOracleTransformer(), "VARCHAR"),
]


@pytest.mark.parametrize(("transformer", "source_type"), CASES, ids=["postgresql", "mariadb", "sqlserver"])
def test_varchar_is_char_semantics_without_warning(transformer: Transformer, source_type: str) -> None:
    column = _transform(transformer, source_type, 200)
    assert column.target_type == "VARCHAR2(200 CHAR)"
    assert column.warnings == []


@pytest.mark.parametrize(("transformer", "source_type"), CASES, ids=["postgresql", "mariadb", "sqlserver"])
def test_long_varchar_warns_about_4000_bytes(transformer: Transformer, source_type: str) -> None:
    column = _transform(transformer, source_type, 1001)
    assert column.target_type == "VARCHAR2(1001 CHAR)"
    assert [(w.severity, "4000 bytes" in w.message) for w in column.warnings] == [("INFO", True)]


def test_sqlserver_nvarchar_keeps_nvarchar2() -> None:
    assert _transform(SQLServerToOracleTransformer(), "NVARCHAR", 50).target_type == "NVARCHAR2(50)"
