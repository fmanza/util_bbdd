"""Ola 3 de las contradicciones de R-0 (9.3.0): decisiones de diseño.

- C-7b: el tipo destino de fecha y hora lleva la precisión fraccionaria del origen, acotada al máximo del destino.
- C-2: ``TIMESTAMP WITH LOCAL TIME ZONE`` de Oracle (un instante) → ``TIMESTAMPTZ`` en PostgreSQL, con elección hacia
  los tres destinos.
- C-11b, C-12: ``CHAR(1)`` para ``TINYINT(1)`` y ``RAW(16)`` para el ``UUID`` de MariaDB hacia Oracle.
- C-14: el ``CLOB`` de Oracle → MariaDB lleva el ``charset`` del planificador.
- C-17: elección para el ``CHARACTER VARYING`` sin longitud; ``NCLOB`` para el texto nacional de SQL Server que no cabe.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate._compat.type_choices import choice_for, column_key
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable, MigrationWarning
from util_bbdd.migrate.transformers.mariadb_to_mysql import MariaDBToMySQLTransformer
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.mariadb_to_postgresql import MariaDBToPostgreSQLTransformer
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from util_bbdd.migrate.transformers.postgresql_to_oracle import PostgreSQLToOracleTransformer
from util_bbdd.migrate.transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer
from util_bbdd.migrate.transformers.sqlserver_to_mariadb import SQLServerToMariaDBTransformer
from util_bbdd.migrate.transformers.sqlserver_to_oracle import SQLServerToOracleTransformer
from util_bbdd.migrate.transformers.sqlserver_to_postgresql import SQLServerToPostgreSQLTransformer

from .test_r0_ola1_limits import _transform

# ── C-7b: precisión fraccionaria ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("transformer", "source_type", "fsp", "target"),
    [
        (MariaDBToPostgreSQLTransformer(), "DATETIME", 3, "TIMESTAMP(3)"),
        (MariaDBToPostgreSQLTransformer(), "TIMESTAMP", 0, "TIMESTAMPTZ(0)"),
        (MariaDBToSQLServerTransformer(), "DATETIME", 3, "DATETIME2(3)"),
        (MariaDBToSQLServerTransformer(), "DATETIME", 0, "DATETIME2(0)"),
        (MariaDBToSQLServerTransformer(), "TIME", 2, "TIME(2)"),
        (PostgreSQLToMariaDBTransformer(), "TIMESTAMP WITHOUT TIME ZONE", 3, "DATETIME(3)"),
        (PostgreSQLToMariaDBTransformer(), "TIMESTAMP WITHOUT TIME ZONE", 0, "DATETIME"),  # 0 es el defecto
        (PostgreSQLToSQLServerTransformer(), "TIMESTAMP WITH TIME ZONE", 3, "DATETIMEOFFSET(3)"),
        (PostgreSQLToOracleTransformer(), "TIMESTAMP WITHOUT TIME ZONE", 3, "TIMESTAMP(3)"),
        (SQLServerToPostgreSQLTransformer(), "DATETIME2", 7, "TIMESTAMP(6)"),  # acotada al máximo
        (SQLServerToPostgreSQLTransformer(), "DATETIME", 3, "TIMESTAMP(3)"),
        (SQLServerToMariaDBTransformer(), "DATETIME2", 3, "DATETIME(3)"),
        (SQLServerToOracleTransformer(), "DATETIMEOFFSET", 7, "TIMESTAMP(7) WITH TIME ZONE"),
        (OracleToSQLServerTransformer(), "TIMESTAMP(6) WITH LOCAL TIME ZONE", 6, "DATETIME2(6)"),
    ],
)
def test_target_keeps_the_source_fractions(transformer: Any, source_type: str, fsp: int, target: str) -> None:
    table = CanonicalTable(
        name="T",
        original_name="T",
        schema="S",
        columns=[
            CanonicalColumn(
                name="C",
                original_name="C",
                source_type=source_type,
                target_type="",
                nullable=True,
                default=None,
                comment="",
                ordinal=1,
                fractional_precision=fsp,
            )
        ],
        primary_key=[],
        indexes=[],
        foreign_keys=[],
        comment="",
        warnings=[],
    )
    column = transformer.transform([table])[0].columns[0]
    assert column.target_type == target
    assert all(w.target_type != target.split("(")[0] for w in column.warnings)  # los avisos llevan el tipo nuevo


def test_fractions_are_not_applied_to_non_temporal_or_unknown_precision() -> None:
    transformer = MariaDBToSQLServerTransformer()
    assert _transform(transformer, "DATETIME").target_type == "DATETIME2"  # sin precisión conocida
    assert _transform(transformer, "VARCHAR", char_length=10).target_type == "NVARCHAR(10)"


def test_fractions_are_not_touched_within_the_mysql_family() -> None:
    column = _transform(MariaDBToMySQLTransformer(), "DATETIME(3)", fractional_precision=3)
    assert column.target_type == "DATETIME(3)"


def test_fraction_change_updates_the_warning_target() -> None:
    transformer = OracleToSQLServerTransformer()
    column = _transform(transformer, "TIMESTAMP(3) WITH LOCAL TIME ZONE", fractional_precision=3)
    assert column.target_type == "DATETIME2(3)"
    assert [w.target_type for w in column.warnings if w.category == "TYPE"] == ["DATETIME2(3)"]
    assert isinstance(column.warnings[0], MigrationWarning)


# ── C-2: TIMESTAMP WITH LOCAL TIME ZONE ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("target", "default", "alternative", "rendered"),
    [
        ("postgresql", "TIMESTAMPTZ", "TIMESTAMP", "TIMESTAMP(3)"),
        ("sqlserver", "DATETIME2", "DATETIMEOFFSET", "DATETIMEOFFSET(3)"),
        ("mariadb", "DATETIME", "TIMESTAMP", "TIMESTAMP(3)"),
    ],
)
def test_local_time_zone_has_a_choice(target: str, default: str, alternative: str, rendered: str) -> None:
    choice = choice_for("oracle", target, "TIMESTAMP(3) WITH LOCAL TIME ZONE")
    assert choice is not None
    assert (choice.default, choice.alternatives) == (default, (alternative,))
    assert choice.render(alternative, 3, target) == rendered


def test_local_time_zone_to_postgresql_is_an_instant() -> None:
    column = _transform(OracleToPostgreSQLTransformer(), "TIMESTAMP(6) WITH LOCAL TIME ZONE", fractional_precision=6)
    assert column.target_type == "TIMESTAMPTZ(6)"
    assert [w.severity for w in column.warnings] == ["INFO"]
    assert column.ddl_comment is None


def test_local_time_zone_to_mariadb_keeps_datetime_by_default() -> None:
    # TIMESTAMP de MariaDB/MySQL solo admite 1970–2038: queda como alternativa, no por defecto
    column = _transform(OracleToMariaDBTransformer(), "TIMESTAMP(6) WITH LOCAL TIME ZONE", fractional_precision=6)
    assert column.target_type == "DATETIME(6)"


# ── C-11b y C-12: alternativas hacia Oracle ──────────────────────────────────────


def test_mariadb_tinyint1_to_oracle_offers_char1() -> None:
    choice = choice_for("mariadb", "oracle", "TINYINT", specific="TINYINT(1)")
    assert choice is not None
    assert choice.alternatives == ("NUMBER(1,0)", "BOOLEAN", "CHAR(1)")
    assert dict(zip(choice.alternatives, choice.value_adapters, strict=True))["CHAR(1)"] == "bool_to_char"
    # BOOLEAN sigue exigiendo Oracle 23ai
    (old,) = [
        c
        for c in MigrationPlanner.type_choices("mariadb", "oracle", target_version="19")
        if c.source_type == "TINYINT(1)"
    ]
    assert old.alternatives == ("NUMBER(1,0)", "CHAR(1)")


@pytest.mark.parametrize(
    ("source", "source_type"), [("mariadb", "UUID"), ("sqlserver", "UNIQUEIDENTIFIER"), ("postgresql", "UUID")]
)
def test_uuid_to_oracle_offers_raw16_from_every_source(source: str, source_type: str) -> None:
    choice = choice_for(source, "oracle", source_type)
    assert choice is not None
    assert (choice.default, choice.alternatives, choice.value_adapters) == (
        "CHAR(36)",
        ("RAW(16)",),
        ("uuid_to_bytes",),
    )


@pytest.mark.parametrize(
    ("transformer", "source_type"),
    [(MariaDBToOracleTransformer(), "UUID"), (SQLServerToOracleTransformer(), "UNIQUEIDENTIFIER")],
)
def test_uuid_to_oracle_warning_proposes_raw16(transformer: Any, source_type: str) -> None:
    column = _transform(transformer, source_type)
    assert [w.proposals for w in column.warnings] == [("CHAR(36)", "RAW(16)")]


# ── C-14: charset de Oracle → MariaDB ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("charset", "national"),
    [("utf8mb4", ""), ("UTF8MB4", ""), ("latin1", " CHARACTER SET utf8mb4")],
)
def test_oracle_text_keeps_the_table_collation(charset: str, national: str) -> None:
    """C-14 y corrección F-1 (9.3.0): ``CHARACTER SET`` solo si el de la columna no es el de la tabla.

    Uno explícito sin ``COLLATE`` toma la collation por defecto del servidor y no la de la tabla. ``CLOB`` va con el
    charset del planificador (como ``LONG``); los nacionales, siempre en utf8mb4.
    """
    transformer = OracleToMariaDBTransformer(charset=charset)
    assert _transform(transformer, "CLOB").target_type == "LONGTEXT"
    assert _transform(transformer, "LONG").target_type == "LONGTEXT"
    assert _transform(transformer, "NCLOB").target_type == f"LONGTEXT{national}"
    assert _transform(transformer, "NVARCHAR2", char_length=10).target_type == f"VARCHAR(10){national}"
    assert _transform(transformer, "NCHAR", char_length=10).target_type == f"CHAR(10){national}"


# ── C-17: texto sin límite ───────────────────────────────────────────────────────


def test_postgresql_varchar_without_length_has_its_own_key() -> None:
    assert column_key("CHARACTER VARYING") == "CHARACTER VARYING(MAX)"
    assert column_key("CHARACTER VARYING(10)", char_length=10) is None
    for target, default in (("oracle", "CLOB"), ("sqlserver", "NVARCHAR(MAX)")):
        assert choice_for("postgresql", target, "CHARACTER VARYING", specific="CHARACTER VARYING(MAX)") is not None
        choice = choice_for("postgresql", target, "CHARACTER VARYING", specific="CHARACTER VARYING(MAX)")
        assert choice is not None and choice.default == default
        # Un VARCHAR con longitud no tiene elección
        assert choice_for("postgresql", target, "CHARACTER VARYING(10)", char_length=10) is None


@pytest.mark.parametrize(
    ("source_type", "kwargs"),
    [("NVARCHAR", {"char_length": -1}), ("NTEXT", {}), ("NVARCHAR", {"char_length": 5000})],
)
def test_sqlserver_national_text_that_does_not_fit_is_nclob(source_type: str, kwargs: dict[str, Any]) -> None:
    column = _transform(SQLServerToOracleTransformer(), source_type, **kwargs)
    assert column.target_type == "NCLOB"
    assert _transform(SQLServerToOracleTransformer(), "VARCHAR", char_length=-1).target_type == "CLOB"


@pytest.mark.parametrize("key", ["NVARCHAR(MAX)", "NTEXT"])
def test_sqlserver_national_text_keeps_clob_as_alternative(key: str) -> None:
    choice = choice_for("sqlserver", "oracle", key.split("(")[0], specific=key)
    assert choice is not None
    assert choice.default == "NCLOB"
    assert "CLOB" in choice.alternatives  # el de 9.2.x: un type_overrides guardado sigue siendo válido
