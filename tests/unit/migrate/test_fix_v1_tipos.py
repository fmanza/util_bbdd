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
