"""TY-02 (9.1.0): ``NUMBER`` entero de Oracle sin precisión, hacia MariaDB, PostgreSQL y SQL Server.

- ``NUMBER(*,0)`` e ``INTEGER`` de Oracle (precisión nula, escala 0) pasan a un decimal exacto de 38 dígitos; antes caían
  en el fallback de coma flotante y perdían exactitud por encima de 2**53.
- Una PK ``NUMBER`` sin precisión pasa a ``BIGINT`` (antes ``INT``/``INTEGER``), con un aviso de rango, y las FK que la
  referencian toman el mismo tipo.
- ``NUMBER`` sin ninguna restricción no cambia: sigue el ``number_fallback``.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalFK, CanonicalTable
from util_bbdd.migrate.transformers._fk_types import align_fk_types
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer

#: Transformer de Oracle, decimal exacto y ``number_fallback`` por defecto (hasta R-5 de TY-11, los ``resolve_number_type*``
#: de los mapas de v1).
TRANSFORMERS: list[tuple[Any, str, str]] = [
    (OracleToMariaDBTransformer, "DECIMAL(38,0)", "DOUBLE"),
    (OracleToPostgreSQLTransformer, "NUMERIC(38,0)", "DOUBLE PRECISION"),
    (OracleToSQLServerTransformer, "NUMERIC(38,0)", "FLOAT"),
]


@pytest.mark.parametrize(("transformer", "exact", "fallback"), TRANSFORMERS)
def test_number_star_zero_is_exact(transformer: Any, exact: str, fallback: str) -> None:
    column = _transform(transformer, scale=0)
    assert (column.target_type, column.ddl_comment) == (exact, None)


@pytest.mark.parametrize(("transformer", "exact", "fallback"), TRANSFORMERS)
def test_unrestricted_number_keeps_fallback(transformer: Any, exact: str, fallback: str) -> None:
    column = _transform(transformer, scale=None)
    assert column.target_type == fallback
    assert column.ddl_comment is not None


def _transform(transformer: Any, *, scale: int | None) -> CanonicalColumn:
    column = CanonicalColumn("C", "C", "NUMBER", "", True, None, "", 1, scale=scale)
    table = CanonicalTable("T", "T", "S", [column], [], [], [], "", [])
    result: CanonicalColumn = transformer().transform([table])[0].columns[0]
    return result


def _column(name: str, *, pk: bool = False) -> CanonicalColumn:
    return CanonicalColumn(
        name=name,
        original_name=name,
        source_type="NUMBER",
        target_type="",
        nullable=not pk,
        default=None,
        comment="",
        ordinal=1,
        char_length=None,
        precision=None,
        scale=None,
        is_primary_key=pk,
    )


def _table(name: str, columns: list[CanonicalColumn], pk: list[str], fks: list[CanonicalFK]) -> CanonicalTable:
    return CanonicalTable(
        name=name,
        original_name=name,
        schema="TEST",
        columns=columns,
        primary_key=pk,
        indexes=[],
        foreign_keys=fks,
        comment="",
        warnings=[],
    )


@pytest.mark.parametrize(
    "transformer",
    [OracleToMariaDBTransformer(), OracleToPostgreSQLTransformer(), OracleToSQLServerTransformer()],
    ids=["mariadb", "postgresql", "sqlserver"],
)
def test_pk_without_precision_is_bigint_and_fk_follows(
    transformer: OracleToMariaDBTransformer | OracleToPostgreSQLTransformer | OracleToSQLServerTransformer,
) -> None:
    parent = _table("PADRE", [_column("ID", pk=True)], ["ID"], [])
    fk = CanonicalFK("FK_HIJA", "FK_HIJA", ["PADRE_ID"], "PADRE", ["ID"], "NO ACTION", "NO ACTION")
    child = _table("HIJA", [_column("ID", pk=True), _column("PADRE_ID")], ["ID"], [fk])

    result = transformer.transform([parent, child])
    align_fk_types(result)  # el paso del planificador tras transformar (planner.py, G28)

    pk = result[0].columns[0]
    assert pk.target_type == "BIGINT"
    assert any(w.severity == "INFO" and "BIGINT" in w.message for w in pk.warnings)
    fk_column = next(c for c in result[1].columns if c.name == "PADRE_ID")
    assert fk_column.target_type == "BIGINT"
