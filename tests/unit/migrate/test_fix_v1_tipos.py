"""Correcciones de tipos de v1 antes de R-4 (sesión ``2026-12-21-fix-v1-tipos``, util_bbdd 9.3.0).

Cada caso se comprueba en v1 (transformer) y en v2 (escritor de tipos, ``UTIL_BBDD_TYPE_ENGINE=v2``): las dos vías
tienen que dar lo mismo. F-1 (collation) está en ``test_r0_ola3_design.py`` y en la integración.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate._types.engine import type_writer
from util_bbdd.migrate._types.writers import WriterOptions
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.mariadb_to_postgresql import MariaDBToPostgreSQLTransformer
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer

pytestmark = pytest.mark.unit


def _column(source_type: str, **attrs: Any) -> CanonicalColumn:
    return CanonicalColumn("C", "C", source_type, "", True, None, "", 1, **attrs)


def _table(column: CanonicalColumn) -> CanonicalTable:
    return CanonicalTable(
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


def _both(transformer: Any, source: str, target: str, column: CanonicalColumn, options: WriterOptions) -> list[Any]:
    """Columna transformada por v1 y por v2 (mismo transformer con el escritor enganchado)."""
    v1 = transformer.transform([_table(column)])[0].columns[0]
    writer = type_writer("v2", source, target, options)
    assert writer is not None
    transformer.use_type_writer(writer)
    v2 = transformer.transform([_table(column)])[0].columns[0]
    return [v1, v2]


@pytest.mark.parametrize("size", [4000, 32767])
@pytest.mark.parametrize("source", ["mariadb", "mysql"])
def test_tinyblob_fits_raw_in_oracle(source: str, size: int) -> None:
    """F-2: ``TINYBLOB`` (255 bytes) → ``RAW(255)``, como ``TINYTEXT`` → ``VARCHAR2(255)``; antes ``BLOB``."""
    options = WriterOptions(number_fallback="NUMBER", numeric_fallback="NUMBER", oracle_max_string_size=size)
    transformer = MariaDBToOracleTransformer().configure_oracle_text(max_string_size=size)  # type: ignore[arg-type]
    for column in _both(transformer, source, "oracle", _column("tinyblob", char_length=255), options):
        assert (column.target_type, column.ddl_comment, column.warnings) == ("RAW(255)", None, [])
    for blob in ("BLOB", "MEDIUMBLOB"):  # no caben en RAW ni con EXTENDED: siguen en BLOB
        transformer = MariaDBToOracleTransformer().configure_oracle_text(max_string_size=size)  # type: ignore[arg-type]
        for column in _both(transformer, source, "oracle", _column(blob, char_length=65535), options):
            assert column.target_type == "BLOB"


#: (origen, destino) → tipo de 8 bytes de ``REAL`` (F-3), y el transformer de v1 del par.
_REAL: dict[tuple[str, str], tuple[str, Any]] = {
    ("oracle", "postgresql"): ("DOUBLE PRECISION", OracleToPostgreSQLTransformer),
    ("oracle", "sqlserver"): ("FLOAT(53)", OracleToSQLServerTransformer),
    ("oracle", "mariadb"): ("DOUBLE", OracleToMariaDBTransformer),
    ("mariadb", "postgresql"): ("DOUBLE PRECISION", MariaDBToPostgreSQLTransformer),
    ("mariadb", "sqlserver"): ("FLOAT(53)", MariaDBToSQLServerTransformer),
    ("mariadb", "oracle"): ("BINARY_DOUBLE", MariaDBToOracleTransformer),
}


@pytest.mark.parametrize(("source", "target"), list(_REAL), ids=[f"{s}-{t}" for s, t in _REAL])
def test_real_keeps_eight_bytes(source: str, target: str) -> None:
    """F-3: ``REAL`` es de 8 bytes en Oracle (``FLOAT(63)``) y en MariaDB/MySQL (``DOUBLE``); antes iba a uno de 4.

    El catálogo no da ``REAL`` (lo guarda como ``FLOAT``/``double``): solo llega con IR construido a mano.
    """
    expected, transformer_cls = _REAL[source, target]
    options = WriterOptions(number_fallback="DOUBLE", numeric_fallback="DOUBLE")
    for column in _both(transformer_cls(), source, target, _column("REAL"), options):
        assert column.target_type == expected


@pytest.mark.parametrize(("bits", "expected"), [(524_256, "VARBINARY(65532)"), (524_264, "LONGBLOB")])
@pytest.mark.parametrize("target", ["mariadb", "mysql"])
def test_long_bit_varying_fits_mariadb(target: str, bits: int, expected: str) -> None:
    """F-4: ``BIT VARYING(n)`` → ``VARBINARY(ceil(n/8))`` hasta 65 532 bytes y ``LONGBLOB`` por encima (con aviso).

    Antes ``VARBINARY(65533)`` o más, que MariaDB/MySQL rechazan (error 1074).
    """
    options = WriterOptions(number_fallback="DOUBLE", numeric_fallback="DECIMAL(38,10)")
    transformer = PostgreSQLToMariaDBTransformer(numeric_fallback="DECIMAL(38,10)")
    for column in _both(transformer, "postgresql", target, _column("BIT VARYING", char_length=bits), options):
        assert column.target_type == expected
        if expected == "LONGBLOB":
            [warning] = column.warnings
            assert (warning.severity, warning.target_type) == ("WARNING", "LONGBLOB")
            assert warning.message == "VARBINARY(65533) supera el máximo de MariaDB/MySQL; mapeado a LONGBLOB"
