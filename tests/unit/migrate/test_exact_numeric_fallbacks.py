"""TY-02/TY-06 (9.1.0, L3.3a): ``NUMBER`` de Oracle y ``NUMERIC`` de PostgreSQL sin precisión, con tipo exacto elegible.

- ``number_fallback="NUMERIC"``: el tipo exacto más amplio de cada destino para el ``NUMBER`` sin precisión.
- ``numeric_fallback``: el tipo del ``NUMERIC`` sin precisión de PostgreSQL (por defecto ``DECIMAL(38,10)``, como antes).
- Ambos se validan en el constructor; los valores por defecto no cambian el DDL.
"""

from __future__ import annotations

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from util_bbdd.migrate.transformers.postgresql_to_oracle import PostgreSQLToOracleTransformer
from util_bbdd.migrate.transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("postgresql", {"DOUBLE": "DOUBLE PRECISION", "NUMERIC": "NUMERIC"}),
        ("mariadb", {"DOUBLE": "DOUBLE", "NUMERIC": "DECIMAL(65,30)"}),
        ("mysql", {"DOUBLE": "DOUBLE", "NUMERIC": "DECIMAL(65,30)"}),
        ("sqlserver", {"DOUBLE": "FLOAT", "NUMERIC": "NUMERIC(38,10)"}),
    ],
)
def test_number_fallback_choices(target: str, expected: dict[str, str]) -> None:
    choices = MigrationPlanner.number_fallback_choices(target)

    assert list(choices) == ["DOUBLE", "DECIMAL(38,10)", "DECIMAL(18,4)", "NUMERIC"]
    assert {key: choices[key] for key in expected} == expected
    assert choices["DECIMAL(18,4)"] == "DECIMAL(18,4)"


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("oracle", ["NUMBER(38,10)", "NUMBER", "BINARY_DOUBLE"]),
        ("mariadb", ["DECIMAL(38,10)", "DECIMAL(65,30)", "DOUBLE"]),
        ("sqlserver", ["NUMERIC(38,10)", "NUMERIC(38,10)", "FLOAT"]),
    ],
)
def test_numeric_fallback_choices(target: str, expected: list[str]) -> None:
    choices = MigrationPlanner.numeric_fallback_choices(target)

    assert list(choices) == ["DECIMAL(38,10)", "NUMERIC", "DOUBLE"]
    assert list(choices.values()) == expected


def test_pg_numeric_fallback_is_exact_and_without_warning() -> None:
    column = CanonicalColumn("C", "C", "NUMBER", "", True, None, "", 1)
    table = CanonicalTable("T", "T", "S", [column], [], [], [], "", [])
    result = OracleToPostgreSQLTransformer(number_fallback="NUMERIC").transform([table])[0].columns[0]
    assert (result.target_type, result.ddl_comment, result.warnings) == ("NUMERIC", None, [])


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"number_fallback": "FLOAT"}, "MIGRATE_NUMBER_FALLBACK_INVALID"),
        ({"numeric_fallback": "DECIMAL(10,2)"}, "MIGRATE_NUMERIC_FALLBACK_INVALID"),
    ],
)
def test_invalid_fallbacks_are_rejected(kwargs: dict[str, str], code: str) -> None:
    with pytest.raises(InvalidArgumentError) as info:
        MigrationPlanner("oracle", "postgresql", **kwargs)  # type: ignore[arg-type]
    assert info.value.code == code


def _numeric(precision: int | None, scale: int | None) -> CanonicalColumn:
    return CanonicalColumn(
        name="importe",
        original_name="importe",
        source_type="NUMERIC",
        target_type="",
        nullable=True,
        default=None,
        comment="",
        ordinal=1,
        char_length=None,
        precision=precision,
        scale=scale,
    )


TRANSFORMERS = [
    (PostgreSQLToOracleTransformer, "NUMBER(38,10)", "NUMBER"),
    (PostgreSQLToMariaDBTransformer, "DECIMAL(38,10)", "DECIMAL(65,30)"),
    (PostgreSQLToSQLServerTransformer, "NUMERIC(38,10)", "NUMERIC(38,10)"),
]


@pytest.mark.parametrize(("transformer", "default", "exact"), TRANSFORMERS)
def test_unconstrained_pg_numeric(transformer: type, default: str, exact: str) -> None:
    assert transformer()._column_for("t", _numeric(None, None)).target_type == default
    assert transformer(numeric_fallback=exact)._column_for("t", _numeric(None, None)).target_type == exact


@pytest.mark.parametrize(("transformer", "default", "exact"), TRANSFORMERS)
def test_pg_numeric_with_precision_ignores_the_fallback(transformer: type, default: str, exact: str) -> None:
    column = transformer(numeric_fallback="DOUBLE")._column_for("t", _numeric(10, 2))
    assert "10,2" in column.target_type.replace(" ", "")
