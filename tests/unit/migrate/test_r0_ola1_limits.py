"""Ola 1 de las contradicciones de R-0 (9.3.0): DDL inválido o pérdida de datos.

Límites medidos en MariaDB 11.4, MySQL 8.4 y SQL Server (``.ai/sessions/2026-12-21-r0-contradicciones/scripts/
s0_limites.py``): ``CHAR``/``BINARY`` hasta 255 y ``VARCHAR`` hasta 16383 caracteres en utf8mb4 en MariaDB/MySQL;
``VARBINARY`` hasta 8000 y ``NCHAR`` hasta 4000 en SQL Server.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers._mariadb_limits import varchar_max
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from util_bbdd.migrate.transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer
from util_bbdd.migrate.transformers.sqlserver_to_mariadb import SQLServerToMariaDBTransformer
from util_bbdd.migrate.transformers.sqlserver_to_oracle import SQLServerToOracleTransformer


def _column(source_type: str, **kwargs: Any) -> CanonicalColumn:
    return CanonicalColumn(
        name="C",
        original_name="C",
        source_type=source_type,
        target_type="",
        nullable=True,
        default=None,
        comment="",
        ordinal=1,
        **kwargs,
    )


def _transform(transformer: Any, source_type: str, **kwargs: Any) -> CanonicalColumn:
    column = _column(source_type, **kwargs)
    table = CanonicalTable(
        name="T",
        original_name="T",
        schema="S",
        columns=[column],
        primary_key=[],
        indexes=[],
        foreign_keys=[],
        comment="",
        warnings=[],
    )
    result: CanonicalColumn = transformer.transform([table])[0].columns[0]
    return result


def _limit_warnings(column: CanonicalColumn) -> list[str]:
    return [w.message for w in column.warnings if "supera" in w.message]


class TestPostgreSQLBitToMariaDB:
    """9.3.0 (R-1, D-4): MariaDB/MySQL admiten hasta ``BIT(64)`` (error 1439 por encima, medido en 11.4 y 8.4)."""

    @pytest.mark.parametrize("bits", [1, 8, 64])
    def test_up_to_64_keeps_bit(self, bits: int) -> None:
        col = _transform(PostgreSQLToMariaDBTransformer(), "BIT", char_length=bits)
        assert col.target_type == f"BIT({bits})"
        assert _limit_warnings(col) == []

    @pytest.mark.parametrize(("bits", "expected"), [(65, "CHAR(65)"), (70, "CHAR(70)"), (300, "VARCHAR(300)")])
    def test_over_64_goes_to_text_with_warning(self, bits: int, expected: str) -> None:
        col = _transform(PostgreSQLToMariaDBTransformer(), "BIT", char_length=bits)
        assert col.target_type == expected
        [warning] = [w for w in col.warnings if "supera" in w.message]
        assert warning.severity == "WARNING"
        assert warning.source_type == f"BIT({bits})"
        assert "BIT(64)" in warning.message


@pytest.mark.parametrize(
    ("charset", "expected"), [("utf8mb4", 16383), ("utf8", 21844), ("latin1", 65532), ("UTF8MB4", 16383)]
)
def test_varchar_max_matches_the_measured_limits(charset: str, expected: int) -> None:
    assert varchar_max(charset) == expected


class TestMariaDBTextLimits:
    """C-9 y § 3.3: VARCHAR por encima de su límite → LONGTEXT; CHAR/BINARY > 255 → VARCHAR/VARBINARY."""

    @pytest.mark.parametrize(
        ("length", "expected", "warned"), [(16383, "VARCHAR(16383)", False), (16384, "LONGTEXT", True)]
    )
    def test_postgresql_varchar_boundary(self, length: int, expected: str, warned: bool) -> None:
        col = _transform(PostgreSQLToMariaDBTransformer(), "CHARACTER VARYING", char_length=length)
        assert col.target_type == expected
        assert bool(_limit_warnings(col)) is warned

    def test_postgresql_varchar_limit_follows_the_charset(self) -> None:
        col = _transform(PostgreSQLToMariaDBTransformer(charset="latin1"), "CHARACTER VARYING", char_length=20000)
        assert col.target_type == "VARCHAR(20000)"
        assert _limit_warnings(col) == []

    def test_postgresql_long_char_becomes_varchar(self) -> None:
        col = _transform(PostgreSQLToMariaDBTransformer(), "CHARACTER", char_length=300)
        assert col.target_type == "VARCHAR(300)"
        assert _limit_warnings(col) == ["CHAR(300) supera el máximo de MariaDB/MySQL (255); mapeado a VARCHAR(300)"]

    @pytest.mark.parametrize(
        ("source", "length", "expected"),
        [("CHAR", 255, "CHAR(255)"), ("CHAR", 8000, "VARCHAR(8000)"), ("NCHAR", 4000, "VARCHAR(4000)")],
    )
    def test_sqlserver_char(self, source: str, length: int, expected: str) -> None:
        col = _transform(SQLServerToMariaDBTransformer(), source, char_length=length)
        assert col.target_type == expected
        assert bool(_limit_warnings(col)) is (length > 255)

    @pytest.mark.parametrize(("length", "expected"), [(255, "BINARY(255)"), (8000, "VARBINARY(8000)")])
    def test_sqlserver_binary(self, length: int, expected: str) -> None:
        col = _transform(SQLServerToMariaDBTransformer(), "BINARY", char_length=length)
        assert col.target_type == expected
        assert bool(_limit_warnings(col)) is (length > 255)

    @pytest.mark.parametrize(
        ("source", "length", "expected"),
        [
            ("VARCHAR2", 4000, "VARCHAR(4000)"),
            ("VARCHAR2", 32767, "LONGTEXT"),
            ("CHAR", 2000, "VARCHAR(2000)"),
            ("NVARCHAR2", 16383, "VARCHAR(16383)"),  # utf8mb4 como la tabla: hereda su collation
            ("NVARCHAR2", 16384, "LONGTEXT"),
        ],
    )
    def test_oracle_text(self, source: str, length: int, expected: str) -> None:
        col = _transform(OracleToMariaDBTransformer(), source, char_length=length)
        assert col.target_type == expected

    def test_oracle_unknown_type_is_longtext(self) -> None:
        """C-16: TEXT (64 KB) truncaba; LONGTEXT como desde SQL Server y PostgreSQL."""
        col = _transform(OracleToMariaDBTransformer(), "SDO_GEOMETRY")
        assert col.target_type == "LONGTEXT"
        assert col.ddl_comment is not None and "LONGTEXT" in col.ddl_comment


class TestSQLServerLimits:
    """C-10 y § 3.3: VARBINARY > 8000 → VARBINARY(MAX) y NCHAR > 4000 → NVARCHAR(MAX), con el mismo aviso."""

    @pytest.mark.parametrize(("length", "expected"), [(8000, "VARBINARY(8000)"), (8001, "VARBINARY(MAX)")])
    def test_oracle_raw(self, length: int, expected: str) -> None:
        col = _transform(OracleToSQLServerTransformer(), "RAW", char_length=length)
        assert col.target_type == expected
        assert bool(_limit_warnings(col)) is (length > 8000)

    def test_mariadb_varbinary_warns_like_the_others(self) -> None:
        col = _transform(MariaDBToSQLServerTransformer(), "VARBINARY", char_length=9000)
        assert col.target_type == "VARBINARY(MAX)"
        assert _limit_warnings(col) == [
            "VARBINARY(9000) supera el límite de SQL Server (8000); mapeado a VARBINARY(MAX)"
        ]

    @pytest.mark.parametrize(("bits", "expected"), [(8000, "VARCHAR(8000)"), (8001, "VARCHAR(MAX)")])
    def test_postgresql_bit_varying(self, bits: int, expected: str) -> None:
        """La cadena de bits como texto desde D-5 (9.3.0): el límite es el de ``VARCHAR`` (8000 caracteres)."""
        col = _transform(PostgreSQLToSQLServerTransformer(), "BIT VARYING", char_length=bits)
        assert col.target_type == expected
        assert bool(_limit_warnings(col)) is (bits > 8000)

    @pytest.mark.parametrize(("length", "expected"), [(4000, "NCHAR(4000)"), (4001, "NVARCHAR(MAX)")])
    def test_postgresql_character(self, length: int, expected: str) -> None:
        col = _transform(PostgreSQLToSQLServerTransformer(), "CHARACTER", char_length=length)
        assert col.target_type == expected
        assert bool(_limit_warnings(col)) is (length > 4000)

    def test_postgresql_oid_is_bigint(self) -> None:
        """OID es un entero de 32 bits sin signo: INT desbordaba por encima de 2^31 - 1."""
        assert _transform(PostgreSQLToSQLServerTransformer(), "OID").target_type == "BIGINT"


class TestFractionalSeconds:
    """C-6 y C-7a: no perder fracciones de segundo que el destino admite."""

    def test_sqlserver_datetime_keeps_milliseconds_in_mariadb(self) -> None:
        assert _transform(SQLServerToMariaDBTransformer(), "DATETIME").target_type == "DATETIME(3)"

    @pytest.mark.parametrize(("fsp", "expected"), [(7, "TIMESTAMP(7)"), (0, "TIMESTAMP(0)"), (None, "TIMESTAMP")])
    def test_sqlserver_datetime2_keeps_its_fractions_in_oracle(self, fsp: int | None, expected: str) -> None:
        col = _transform(SQLServerToOracleTransformer(), "DATETIME2", fractional_precision=fsp)
        assert col.target_type == expected
