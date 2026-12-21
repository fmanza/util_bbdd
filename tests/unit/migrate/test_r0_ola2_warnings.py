"""Ola 2 de las contradicciones de R-0 (9.3.0): avisos y mensajes coherentes entre pares.

El DDL no cambia (salvo ``FLOAT`` → ``FLOAT(53)``, que es el mismo tipo en SQL Server): cambian el nivel, el texto y el
número de avisos, para que la misma decisión se avise igual venga del motor que venga.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from util_bbdd.migrate.ir.models import CanonicalColumn
from util_bbdd.migrate.transformers._base_transformer import BaseTransformer
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from util_bbdd.migrate.transformers.postgresql_to_oracle import PostgreSQLToOracleTransformer
from util_bbdd.migrate.transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer
from util_bbdd.migrate.transformers.sqlserver_to_oracle import SQLServerToOracleTransformer

from .test_r0_ola1_limits import _column, _transform


def _type_warnings(column: CanonicalColumn) -> list[tuple[str, str]]:
    return [(w.severity, w.message) for w in column.warnings if w.category == "TYPE"]


# ── C-18: un solo aviso, calculado con el tipo final ─────────────────────────────


@pytest.mark.parametrize(
    ("transformer", "source_type", "length", "target"),
    [
        (MariaDBToOracleTransformer(), "VARCHAR", 5000, "CLOB"),
        (SQLServerToOracleTransformer(), "NVARCHAR", 3000, "NCLOB"),
        (SQLServerToOracleTransformer(), "VARCHAR", 8000, "CLOB"),
        (PostgreSQLToOracleTransformer(), "CHARACTER VARYING", 5000, "CLOB"),
    ],
)
def test_oracle_overflow_gives_one_warning_with_the_final_type(
    transformer: Any, source_type: str, length: int, target: str
) -> None:
    column = _transform(transformer, source_type, char_length=length)
    assert column.target_type == target
    warnings = _type_warnings(column)
    assert len(warnings) == 1
    assert warnings[0][0] == "WARNING"
    assert warnings[0][1].endswith(f"mapeado a {target}")
    assert [w.code for w in column.warnings] == ["ORACLE_LENGTH_EXCEEDED"]


def test_mapping_warning_uses_the_final_type_when_the_resolver_changes_it() -> None:
    col = _column("VARCHAR", char_length=70000)
    new_col = _column("VARCHAR", char_length=70000)
    new_col.target_type = "LONGTEXT"
    mapping = SimpleNamespace(
        target_type="VARCHAR",
        warning_msg="VARCHAR mapeado a VARCHAR",
        severity="INFO",
        proposals=(),
        requires_ddl_comment=True,
        ddl_comment="-- AVISO: VARCHAR → VARCHAR",
    )
    BaseTransformer._add_mapping_warning("T", col, new_col, mapping)
    assert [w.message for w in new_col.warnings] == ["VARCHAR(70000) mapeado a LONGTEXT"]
    assert new_col.ddl_comment is None  # el comentario del mapa describe otro tipo


def test_mapping_warning_is_not_repeated_after_a_limit_warning() -> None:
    col = _column("VARCHAR", char_length=70000)
    new_col = _transform(PostgreSQLToMariaDBTransformer(), "CHARACTER VARYING", char_length=70000)
    before = list(new_col.warnings)
    mapping = SimpleNamespace(
        target_type="VARCHAR",
        warning_msg="otro aviso",
        severity="WARNING",
        proposals=(),
        requires_ddl_comment=False,
        ddl_comment=None,
    )
    BaseTransformer._add_mapping_warning("T", col, new_col, mapping)
    assert new_col.warnings == before


# ── C-8: texto variable > 4000 → SQL Server, el mismo aviso desde los tres orígenes ──


@pytest.mark.parametrize(
    ("transformer", "source_type", "label"),
    [
        (OracleToSQLServerTransformer(), "VARCHAR2", "VARCHAR2(6000)"),
        (MariaDBToSQLServerTransformer(), "VARCHAR", "VARCHAR(6000)"),
        (PostgreSQLToSQLServerTransformer(), "CHARACTER VARYING", "CHARACTER VARYING(6000)"),
    ],
)
def test_long_text_to_sqlserver_warns_the_same_from_every_source(
    transformer: Any, source_type: str, label: str
) -> None:
    column = _transform(transformer, source_type, char_length=6000)
    assert column.target_type == "NVARCHAR(MAX)"
    assert _type_warnings(column) == [
        ("WARNING", f"{label} supera el límite de SQL Server (4000); mapeado a NVARCHAR(MAX)")
    ]
    assert column.ddl_comment == f"-- AVISO: {label} → NVARCHAR(MAX) (supera el límite de SQL Server 4000)"


# ── C-4a: NUMERIC sin precisión de PostgreSQL ────────────────────────────────────


@pytest.mark.parametrize(
    ("transformer", "target"),
    [
        (PostgreSQLToOracleTransformer(), "NUMBER(38,10)"),
        (PostgreSQLToOracleTransformer("BINARY_DOUBLE"), "BINARY_DOUBLE"),
        (PostgreSQLToMariaDBTransformer(), "DECIMAL(38,10)"),
        (PostgreSQLToMariaDBTransformer("DOUBLE"), "DOUBLE"),
        (PostgreSQLToMariaDBTransformer("DECIMAL(65,30)"), "DECIMAL(65,30)"),
        (PostgreSQLToSQLServerTransformer(), "NUMERIC(38,10)"),
        (PostgreSQLToSQLServerTransformer("FLOAT"), "FLOAT"),
    ],
)
def test_numeric_without_precision_warns(transformer: Any, target: str) -> None:
    column = _transform(transformer, "NUMERIC")
    assert column.target_type == target
    warnings = _type_warnings(column)
    assert len(warnings) == 1
    severity, message = warnings[0]
    assert severity == "WARNING"
    assert message.startswith(f"NUMERIC sin precisión mapeado a {target};")
    assert ("coma flotante" in message) == (target in ("BINARY_DOUBLE", "DOUBLE", "FLOAT"))


def test_numeric_without_precision_to_unbounded_oracle_number_does_not_warn() -> None:
    column = _transform(PostgreSQLToOracleTransformer("NUMBER"), "NUMERIC")
    assert column.target_type == "NUMBER"
    assert _type_warnings(column) == []


@pytest.mark.parametrize(
    "transformer",
    [PostgreSQLToOracleTransformer(), PostgreSQLToMariaDBTransformer(), PostgreSQLToSQLServerTransformer()],
)
def test_numeric_with_precision_does_not_warn(transformer: Any) -> None:
    column = _transform(transformer, "NUMERIC", precision=10, scale=2)
    assert column.target_type.endswith("(10,2)")
    assert _type_warnings(column) == []


# ── C-11a, C-13, C-20, C-21: mismo nivel entre pares ─────────────────────────────


def test_boolean_to_oracle_is_info_like_sqlserver_bit() -> None:
    pg = _transform(PostgreSQLToOracleTransformer(), "BOOLEAN")
    ss = _transform(SQLServerToOracleTransformer(), "BIT")
    assert pg.target_type == ss.target_type == "NUMBER(1,0)"
    assert [w.severity for w in pg.warnings] == [w.severity for w in ss.warnings] == ["INFO"]
    assert pg.ddl_comment is None
    assert all("'Y'/'N'" not in p for w in pg.warnings for p in w.proposals)


@pytest.mark.parametrize(
    ("transformer", "target"),
    [(OracleToSQLServerTransformer(), "XML"), (OracleToPostgreSQLTransformer(), "XML")],
)
def test_xmltype_to_native_xml_is_info(transformer: Any, target: str) -> None:
    column = _transform(transformer, "XMLTYPE")
    assert column.target_type == target
    assert [w.severity for w in column.warnings] == ["INFO"]
    assert column.ddl_comment is None


def test_xmltype_to_mariadb_does_not_propose_json() -> None:
    column = _transform(OracleToMariaDBTransformer(), "XMLTYPE")
    assert column.target_type == "LONGTEXT"
    assert [w.severity for w in column.warnings] == ["WARNING"]
    assert all("JSON" not in p for w in column.warnings for p in w.proposals)
    assert column.ddl_comment is not None
    assert "JSON" not in column.ddl_comment


@pytest.mark.parametrize("source_type", ["JSON", "JSONB"])
def test_json_and_jsonb_to_mariadb_warn_the_same(source_type: str) -> None:
    column = _transform(PostgreSQLToMariaDBTransformer(), source_type)
    assert column.target_type == "LONGTEXT"
    assert [(w.severity, w.proposals) for w in column.warnings] == [("WARNING", ("LONGTEXT", "JSON -- MariaDB 10.2+"))]


@pytest.mark.parametrize(
    ("transformer", "source_type"),
    [
        (OracleToSQLServerTransformer(), "BINARY_DOUBLE"),
        (MariaDBToSQLServerTransformer(), "DOUBLE"),
        (PostgreSQLToSQLServerTransformer(), "DOUBLE PRECISION"),
    ],
)
def test_double_to_sqlserver_is_float53_without_warning(transformer: Any, source_type: str) -> None:
    column = _transform(transformer, source_type)
    assert column.target_type == "FLOAT(53)"
    assert column.warnings == []


@pytest.mark.parametrize(
    ("transformer", "source_type", "length", "target"),
    [
        (MariaDBToSQLServerTransformer(), "TEXT", 65535, "NVARCHAR(MAX)"),
        (MariaDBToSQLServerTransformer(), "LONGBLOB", 4294967295, "VARBINARY(MAX)"),
        (OracleToSQLServerTransformer(), "CLOB", 4000, "NVARCHAR(MAX)"),
    ],
)
def test_lob_to_max_is_not_an_overflow(transformer: Any, source_type: str, length: int, target: str) -> None:
    # El catálogo da longitud a TEXT/BLOB, pero su destino natural ya es (MAX): no es un desbordamiento
    column = _transform(transformer, source_type, char_length=length)
    assert column.target_type == target
    assert column.ddl_comment is None
    assert not any("supera" in w.message for w in column.warnings)
