"""Cadenas de bits en el plan de migración (D-5, sesión ``2026-12-21-d5-cadenas-de-bits``, util_bbdd 9.3.0).

Una cadena de bits sin tipo nativo en el destino va como texto ``'0'``/``'1'``: ``CHAR(n)`` para ``BIT(n)`` y
``VARCHAR(n)`` para ``BIT VARYING(n)``, como ya hacían PostgreSQL → Oracle y PostgreSQL ``BIT(n > 64)`` → MariaDB/MySQL.
``BIT(1)`` → SQL Server ``BIT`` es exacto y va sin aviso. Cada caso se comprueba con el escritor propio del
transformer y con el del planificador (``_both``; hasta R-5 de TY-11, v1 y v2).
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate._types.engine import type_writer
from util_bbdd.migrate._types.writers import WriterOptions
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from util_bbdd.migrate.transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer

pytestmark = pytest.mark.unit

OPTIONS = WriterOptions(number_fallback="DOUBLE", numeric_fallback="DECIMAL(38,10)")
_LABEL = {"mariadb": "MariaDB", "mysql": "MariaDB", "postgresql": "PostgreSQL"}


def _column(source_type: str, **attrs: Any) -> CanonicalColumn:
    return CanonicalColumn("C", "C", source_type, "", True, None, "", 1, **attrs)


def _table(column: CanonicalColumn) -> CanonicalTable:
    return CanonicalTable("T", "T", "S", [column], [], [], [], "", [])


def _both(transformer: Any, source: str, target: str, column: CanonicalColumn, options: WriterOptions) -> list[Any]:
    """Columna transformada con el escritor propio del transformer y con el del planificador (``options``)."""
    own = transformer.transform([_table(column)])[0].columns[0]
    writer = type_writer(source, target, options)
    assert writer is not None
    transformer.use_type_writer(writer)
    return [own, transformer.transform([_table(column)])[0].columns[0]]


def _bit(source: str, bits: int, base: str = "BIT") -> CanonicalColumn:
    """``BIT(n)`` del IR de ``source``: MariaDB/MySQL guardan los bits en ``precision``; PostgreSQL, en ``char_length``."""
    if source == "postgresql":
        return _column(base, char_length=bits)
    return _column(base, precision=bits)


def _to_sqlserver(source: str) -> Any:
    return PostgreSQLToSQLServerTransformer() if source == "postgresql" else MariaDBToSQLServerTransformer()


@pytest.mark.parametrize("source", ["mariadb", "mysql", "postgresql"])
def test_bit1_is_bit_in_sqlserver_without_warning(source: str) -> None:
    for column in _both(_to_sqlserver(source), source, "sqlserver", _bit(source, 1), OPTIONS):
        assert column.target_type == "BIT"
        assert column.warnings == []
        assert not column.ddl_comment


@pytest.mark.parametrize("bits", [2, 12, 64])
@pytest.mark.parametrize("source", ["mariadb", "mysql", "postgresql"])
def test_bit_keeps_every_bit_in_sqlserver(source: str, bits: int) -> None:
    """Antes ``BIT``, que solo guarda un bit (y el volcado fallaba)."""
    for column in _both(_to_sqlserver(source), source, "sqlserver", _bit(source, bits), OPTIONS):
        assert column.target_type == f"CHAR({bits})"
        [warning] = column.warnings
        assert (warning.severity, warning.target_type) == ("WARNING", f"CHAR({bits})")
        assert warning.message == (
            f"BIT(n) {_LABEL[source]} (cadena de bits) mapeado a CHAR(n) SQL Server; almacena representación '0'/'1'"
        )
        assert column.ddl_comment == "-- AVISO: BIT(n) → CHAR(n); almacena representación textual de bits"


@pytest.mark.parametrize(
    ("base", "bits", "expected"),
    [
        ("BIT", 8000, "CHAR(8000)"),
        ("BIT", 8001, "VARCHAR(MAX)"),
        ("BIT VARYING", 1, "VARCHAR(1)"),
        ("BIT VARYING", 9, "VARCHAR(9)"),
        ("BIT VARYING", 8000, "VARCHAR(8000)"),
        ("BIT VARYING", 8001, "VARCHAR(MAX)"),
    ],
)
def test_postgresql_bits_in_sqlserver_up_to_the_limit(base: str, bits: int, expected: str) -> None:
    """``CHAR``/``VARCHAR`` admiten 8000; por encima, ``VARCHAR(MAX)`` con el aviso de longitud (antes ``VARBINARY``)."""
    transformer = PostgreSQLToSQLServerTransformer()
    for column in _both(transformer, "postgresql", "sqlserver", _bit("postgresql", bits, base), OPTIONS):
        assert column.target_type == expected
        [warning] = column.warnings
        assert warning.severity == "WARNING"
        if expected == "VARCHAR(MAX)":
            assert warning.message == f"{base}({bits}) supera el límite de SQL Server (8000); mapeado a VARCHAR(MAX)"


@pytest.mark.parametrize(("bits", "expected"), [(1, "NUMBER(1,0)"), (2, "CHAR(2)"), (64, "CHAR(64)")])
@pytest.mark.parametrize("source", ["mariadb", "mysql"])
def test_mariadb_bit_in_oracle(source: str, bits: int, expected: str) -> None:
    """``BIT(n > 1)`` → ``CHAR(n)`` como ``BIT(n)`` de PostgreSQL (antes ``RAW(ceil(n/8))``); ``BIT(1)`` no cambia."""
    options = WriterOptions(number_fallback="NUMBER", numeric_fallback="NUMBER")
    for column in _both(MariaDBToOracleTransformer(), source, "oracle", _bit(source, bits), options):
        assert column.target_type == expected
        [warning] = column.warnings
        assert warning.severity == "WARNING"
        if bits > 1:
            assert warning.message == (
                "BIT(n) MariaDB (cadena de bits) mapeado a CHAR(n) Oracle; almacena representación '0'/'1'"
            )


@pytest.mark.parametrize(
    ("charset", "bits", "expected"),
    [
        ("utf8mb4", 12, "VARCHAR(12)"),
        ("utf8mb4", 16_383, "VARCHAR(16383)"),
        ("utf8mb4", 16_384, "LONGTEXT"),
        ("latin1", 65_532, "VARCHAR(65532)"),
        ("latin1", 65_533, "LONGTEXT"),
    ],
)
@pytest.mark.parametrize("target", ["mariadb", "mysql"])
def test_postgresql_bit_varying_in_mariadb(target: str, charset: str, bits: int, expected: str) -> None:
    """``VARCHAR(n)`` hasta el máximo del charset; por encima, ``LONGTEXT`` con un aviso (antes ``VARBINARY``/F-4)."""
    options = WriterOptions(number_fallback="DOUBLE", numeric_fallback="DECIMAL(38,10)", charset=charset)
    transformer = PostgreSQLToMariaDBTransformer(numeric_fallback="DECIMAL(38,10)", charset=charset)
    for column in _both(transformer, "postgresql", target, _bit("postgresql", bits, "BIT VARYING"), options):
        assert column.target_type == expected
        [warning] = column.warnings
        assert (warning.severity, warning.target_type) == ("WARNING", expected)
        if expected == "LONGTEXT":
            assert warning.message.startswith(f"VARCHAR({bits}) supera el máximo de MariaDB/MySQL")
