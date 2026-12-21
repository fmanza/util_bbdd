"""Hotfix 9.2.1 (C-1 y C-3 del inventario R-0 de TY-11): tipos de Oracle con parámetros en medio.

El extractor de Oracle entrega ``TIMESTAMP(6) WITH TIME ZONE``, ``TIMESTAMP(6) WITH LOCAL TIME ZONE``,
``INTERVAL DAY(2) TO SECOND(6)`` e ``INTERVAL YEAR(2) TO MONTH``. Hasta 9.2.0 los transformers cortaban en el primer
``(``: los dos primeros se trataban como ``TIMESTAMP`` (la zona se perdía sin aviso) y los intervalos como tipo
desconocido (``TEXT``/``NVARCHAR(MAX)``), aunque los mapas tenían su entrada.
"""

from __future__ import annotations

import pytest

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.transformers._base_transformer import source_base_type
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer

SOURCE = {
    "TZ": "TIMESTAMP(6) WITH TIME ZONE",
    "TLZ": "TIMESTAMP(6) WITH LOCAL TIME ZONE",
    "IDS": "INTERVAL DAY(2) TO SECOND(6)",
    "IYM": "INTERVAL YEAR(2) TO MONTH",
    "TS": "TIMESTAMP(3)",
}

EXPECTED = {
    "postgresql": {
        "TZ": "TIMESTAMPTZ",
        "TLZ": "TIMESTAMPTZ",
        "IDS": "INTERVAL",
        "IYM": "INTERVAL",
        "TS": "TIMESTAMP(3)",
    },
    "sqlserver": {
        "TZ": "DATETIMEOFFSET",
        "TLZ": "DATETIME2",
        "IDS": "BIGINT",
        "IYM": "VARCHAR(30)",
        "TS": "DATETIME2(3)",
    },
    "mariadb": {"TZ": "DATETIME(6)", "TLZ": "DATETIME(6)", "IDS": "BIGINT", "IYM": "VARCHAR(30)", "TS": "DATETIME(3)"},
}

TRANSFORMERS = {
    "postgresql": OracleToPostgreSQLTransformer,
    "sqlserver": OracleToSQLServerTransformer,
    "mariadb": OracleToMariaDBTransformer,
}


@pytest.mark.parametrize(
    ("source_type", "base"),
    [
        ("TIMESTAMP(6) WITH TIME ZONE", "TIMESTAMP WITH TIME ZONE"),
        ("timestamp(9) with local time zone", "TIMESTAMP WITH LOCAL TIME ZONE"),
        ("INTERVAL DAY(2) TO SECOND(6)", "INTERVAL DAY TO SECOND"),
        ("INTERVAL YEAR(2) TO MONTH", "INTERVAL YEAR TO MONTH"),
        ("VARCHAR2(10 CHAR)", "VARCHAR2"),
        ("NUMBER(*,0)", "NUMBER"),
        ("NUMBER(10,2)", "NUMBER"),
        ("LONG RAW", "LONG RAW"),
        ("TIMESTAMP(3)", "TIMESTAMP"),
    ],
)
def test_source_base_type_drops_every_parameter_group(source_type: str, base: str) -> None:
    assert source_base_type(source_type) == base


def _table() -> CanonicalTable:
    columns = [
        CanonicalColumn(
            name=name,
            original_name=name,
            source_type=source_type,
            target_type="",
            nullable=True,
            default=None,
            comment="",
            ordinal=ordinal,
            char_length=None,
            precision=None,
            scale=3 if name == "TS" else 6,
        )
        for ordinal, (name, source_type) in enumerate(SOURCE.items(), start=1)
    ]
    return CanonicalTable(
        name="T",
        original_name="T",
        schema="TEST",
        columns=columns,
        primary_key=[],
        indexes=[],
        foreign_keys=[],
        comment="",
        warnings=[],
    )


@pytest.mark.parametrize("target", list(TRANSFORMERS))
def test_suffixed_oracle_types_use_their_map_entry(target: str) -> None:
    [table] = TRANSFORMERS[target]().transform([_table()])

    assert {c.name: c.target_type for c in table.columns} == EXPECTED[target]
    for column in table.columns:
        assert not any("no reconocido" in w.message for w in column.warnings), column.name


def test_time_zone_is_kept_where_the_target_has_one() -> None:
    [pg] = OracleToPostgreSQLTransformer().transform([_table()])
    [ss] = OracleToSQLServerTransformer().transform([_table()])
    [mdb] = OracleToMariaDBTransformer().transform([_table()])

    tz = {t: next(c for c in table.columns if c.name == "TZ") for t, table in (("pg", pg), ("ss", ss), ("mdb", mdb))}
    assert [w.severity for w in tz["pg"].warnings] == ["INFO"]
    assert [w.severity for w in tz["ss"].warnings] == ["INFO"]
    # MariaDB no tiene tipo con zona: ahora lo avisa (antes, DATETIME(6) en silencio)
    assert [w.severity for w in tz["mdb"].warnings] == ["WARNING"]
    assert tz["mdb"].ddl_comment is not None
