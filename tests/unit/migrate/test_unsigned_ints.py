"""TY-05 (9.1.0, L3.3b): enteros ``UNSIGNED`` de MariaDB/MySQL hacia PostgreSQL, SQL Server y Oracle.

El extractor marca ``CanonicalColumn.unsigned`` y el transformer elige un tipo que cubre el rango sin signo, con un aviso
INFO. Sin ``UNSIGNED`` el tipo no cambia.
"""

from __future__ import annotations

import pytest

from util_bbdd.metadata.model import ColumnMeta
from util_bbdd.migrate.extractors.mariadb import MariaDBSchemaExtractor
from util_bbdd.migrate.ir.models import CanonicalColumn
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.mariadb_to_postgresql import MariaDBToPostgreSQLTransformer
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer

pytestmark = pytest.mark.unit


def _column(base: str, *, unsigned: bool) -> CanonicalColumn:
    return CanonicalColumn(
        name="n",
        original_name="n",
        source_type=base,
        target_type="",
        nullable=True,
        default=None,
        comment="",
        ordinal=1,
        unsigned=unsigned,
    )


CASES = [
    (MariaDBToPostgreSQLTransformer, "SMALLINT", "SMALLINT", "INTEGER"),
    (MariaDBToPostgreSQLTransformer, "INT", "INTEGER", "BIGINT"),
    (MariaDBToPostgreSQLTransformer, "BIGINT", "BIGINT", "NUMERIC(20,0)"),
    (MariaDBToSQLServerTransformer, "SMALLINT", "SMALLINT", "INT"),
    (MariaDBToSQLServerTransformer, "INT", "INT", "BIGINT"),
    (MariaDBToSQLServerTransformer, "BIGINT", "BIGINT", "NUMERIC(20,0)"),
    (MariaDBToOracleTransformer, "MEDIUMINT", "NUMBER(7,0)", "NUMBER(8,0)"),
    (MariaDBToOracleTransformer, "BIGINT", "NUMBER(19,0)", "NUMBER(20,0)"),
]


@pytest.mark.parametrize(("transformer", "base", "signed", "unsigned"), CASES)
def test_unsigned_integers_get_a_wider_type(transformer: type, base: str, signed: str, unsigned: str) -> None:
    assert transformer()._transform_column("t", _column(base, unsigned=False)).target_type == signed

    column = transformer()._transform_column("t", _column(base, unsigned=True))

    assert column.target_type == unsigned
    assert any(w.severity == "INFO" and "UNSIGNED" in w.message for w in column.warnings)


@pytest.mark.parametrize("transformer", [MariaDBToPostgreSQLTransformer, MariaDBToSQLServerTransformer])
def test_tinyint_unsigned_already_fits(transformer: type) -> None:
    column = transformer()._transform_column("t", _column("TINYINT", unsigned=True))
    assert column.target_type == "SMALLINT"
    assert not any("UNSIGNED" in w.message for w in column.warnings)


@pytest.mark.parametrize(("column_type", "expected"), [("int(10) unsigned", True), ("int(11)", False)])
def test_extractor_marks_unsigned(column_type: str, expected: bool) -> None:
    meta = ColumnMeta(table="t", name="n", ordinal=1, data_type=column_type, base_type="int", nullable=True)
    assert (
        MariaDBSchemaExtractor._column(MariaDBSchemaExtractor.__new__(MariaDBSchemaExtractor), meta).unsigned
        is expected
    )
