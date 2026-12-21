"""G-5 de la puerta de tipos (R-5 de TY-11): las entradas de los mapas de tipos de v1, que ya no existen.

Hasta 9.3.0 los tipos de cada par salían de los mapas ``_compat/type_map_<origen>_to_<destino>.py`` (v1). Antes de
retirarlos, R-5 comprobó que v2 daba lo mismo en todas sus entradas (barrido de la sesión
``.ai/sessions/2026-12-21-r5-retirar-v1``) y fijó aquí el resultado: los tipos origen de los 12 mapas, escritos a mano
(``MAP_TYPES``), con las variantes de longitud, precisión, escala y fracción que puede dar un extractor real
(``realistic_variants``).

Las reglas de ``irreal`` salen de los dorados de IR (``tests/fixtures/metadata_golden/*_migrate_ir.json``) y de los
límites de cada motor. Ejemplos: las fechas llevan siempre ``fractional_precision``, el ``TIMESTAMP`` de Oracle además
``scale`` igual, ``SMALLMONEY`` es (10,4) y ``-1`` solo es el ``MAX`` de SQL Server. Los tipos que el catálogo no
devuelve nunca (el ``INTEGER`` de Oracle llega como ``NUMBER``) se prueban con todas las variantes, como IR construido
a mano.
"""

from __future__ import annotations

from typing import Any

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable

#: Tipos origen de los 12 mapas de v1, por familia origen (MySQL usaba los de MariaDB).
MAP_TYPES: dict[str, tuple[str, ...]] = {
    "oracle": (
        "BFILE",
        "BINARY_DOUBLE",
        "BINARY_FLOAT",
        "BLOB",
        "CHAR",
        "CLOB",
        "DATE",
        "DECIMAL",
        "DOUBLE PRECISION",
        "FLOAT",
        "INT",
        "INTEGER",
        "INTERVAL DAY TO SECOND",
        "INTERVAL YEAR TO MONTH",
        "LONG",
        "LONG RAW",
        "NCHAR",
        "NCLOB",
        "NUMBER",
        "NUMERIC",
        "NVARCHAR2",
        "RAW",
        "REAL",
        "ROWID",
        "SMALLINT",
        "TIMESTAMP",
        "TIMESTAMP WITH LOCAL TIME ZONE",
        "TIMESTAMP WITH TIME ZONE",
        "UROWID",
        "VARCHAR",
        "VARCHAR2",
        "XMLTYPE",
    ),
    "mariadb": (
        "BIGINT",
        "BINARY",
        "BIT",
        "BLOB",
        "BOOL",
        "BOOLEAN",
        "CHAR",
        "DATE",
        "DATETIME",
        "DECIMAL",
        "DOUBLE",
        "DOUBLE PRECISION",
        "ENUM",
        "FLOAT",
        "GEOMETRY",
        "INT",
        "INTEGER",
        "JSON",
        "LINESTRING",
        "LONGBLOB",
        "LONGTEXT",
        "MEDIUMBLOB",
        "MEDIUMINT",
        "MEDIUMTEXT",
        "NUMERIC",
        "POINT",
        "POLYGON",
        "REAL",
        "SET",
        "SMALLINT",
        "TEXT",
        "TIME",
        "TIMESTAMP",
        "TINYBLOB",
        "TINYINT",
        "TINYTEXT",
        "UUID",
        "VARBINARY",
        "VARCHAR",
        "YEAR",
    ),
    "sqlserver": (
        "BIGINT",
        "BINARY",
        "BIT",
        "CHAR",
        "DATE",
        "DATETIME",
        "DATETIME2",
        "DATETIMEOFFSET",
        "DECIMAL",
        "FLOAT",
        "GEOGRAPHY",
        "GEOMETRY",
        "IMAGE",
        "INT",
        "MONEY",
        "NCHAR",
        "NTEXT",
        "NUMERIC",
        "NVARCHAR",
        "REAL",
        "ROWVERSION",
        "SMALLDATETIME",
        "SMALLINT",
        "SMALLMONEY",
        "TEXT",
        "TIME",
        "TIMESTAMP",
        "TINYINT",
        "UNIQUEIDENTIFIER",
        "VARBINARY",
        "VARCHAR",
        "XML",
    ),
    "postgresql": (
        "ARRAY",
        "BIGINT",
        "BIT",
        "BIT VARYING",
        "BOOLEAN",
        "BOX",
        "BYTEA",
        "CHARACTER",
        "CHARACTER VARYING",
        "CIDR",
        "CIRCLE",
        "DATE",
        "DECIMAL",
        "DOUBLE PRECISION",
        "INET",
        "INTEGER",
        "INTERVAL",
        "JSON",
        "JSONB",
        "LINE",
        "LSEG",
        "MACADDR",
        "MACADDR8",
        "MONEY",
        "NUMERIC",
        "OID",
        "PATH",
        "POINT",
        "POLYGON",
        "REAL",
        "SMALLINT",
        "TEXT",
        "TIME WITH TIME ZONE",
        "TIME WITHOUT TIME ZONE",
        "TIMESTAMP WITH TIME ZONE",
        "TIMESTAMP WITHOUT TIME ZONE",
        "TSQUERY",
        "TSVECTOR",
        "USER-DEFINED",
        "UUID",
        "XML",
    ),
}

_LENGTHS = (1, 10, 255, 256, 1000, 2000, 2001, 3000, 4000, 4001, 8000, 8001, 16383, 16384, 21845, 32767, 32768)
_LENGTHS += (65532, 65535, 65536, 16777215, 4294967295, -1, 1073741823, 2147483647)
_NUMBERS: tuple[tuple[int | None, int | None], ...] = (
    (None, 0),
    *((p, 0) for p in (1, 2, 3, 4, 5, 7, 9, 10, 11, 16, 18, 19, 20, 32, 38, 64)),
    (10, 2),
    (10, 4),
    (19, 4),
    (38, 10),
    (65, 30),
    (5, -2),
    *((p, None) for p in (12, 22, 24, 53, 126)),
)

#: Variantes de una columna (cada una cambia una dimensión, o las que van juntas).
VARIANTS: tuple[dict[str, Any], ...] = (
    {},
    *({"char_length": n} for n in _LENGTHS),
    *({"precision": p, "scale": s} for p, s in _NUMBERS),
    *({"fractional_precision": f} for f in (0, 3, 6, 7, 9)),
    *({"scale": f, "fractional_precision": f} for f in (0, 3, 6, 9)),
    {"unsigned": True},
    *({"precision": p, "scale": 0, "unsigned": True} for p in (3, 5, 7, 10, 19, 20)),
    *(
        {"precision": p, "scale": 0, "display_width": w}
        for p, w in ((3, 1), (3, 4), (5, 6), (7, 9), (10, 11), (19, 20))
    ),
    {"enum_values": ["a", "bb", "ccc"], "char_length": 3},
    {"enum_values": ["x" * 300], "char_length": 300},
    {"check_values": ["0", "1"]},
    {"is_primary_key": True},
    {"is_primary_key": True, "precision": 10, "scale": 0},
    {"is_primary_key": True, "precision": 19, "scale": 0},
    {"is_primary_key": True, "precision": 64, "scale": 0},
    {"is_primary_key": True, "char_length": 36},
)

#: Longitud máxima por familia y tipo; obligatoria salvo en ``_OPTIONAL_LENGTH``.
_MAX_LENGTH: dict[str, dict[str, int]] = {
    "oracle": {"CHAR": 2000, "NCHAR": 1000, "VARCHAR2": 32767, "NVARCHAR2": 16383, "RAW": 32767},
    "mariadb": {"CHAR": 255, "BINARY": 255, "VARCHAR": 65535, "VARBINARY": 65535},
    "sqlserver": {"CHAR": 8000, "BINARY": 8000, "VARCHAR": 8000, "VARBINARY": 8000, "NCHAR": 4000, "NVARCHAR": 4000},
    "postgresql": {"CHARACTER": 10485760, "CHARACTER VARYING": 10485760, "BIT": 83886080, "BIT VARYING": 83886080},
}
_OPTIONAL_LENGTH = {("postgresql", "CHARACTER VARYING"), ("postgresql", "BIT VARYING")}
#: Longitud que da siempre el catálogo.
_FIXED_LENGTH: dict[str, dict[str, int]] = {
    "mariadb": {
        "TINYTEXT": 255,
        "TINYBLOB": 255,
        "TEXT": 65535,
        "BLOB": 65535,
        "MEDIUMTEXT": 16777215,
        "MEDIUMBLOB": 16777215,
        "LONGTEXT": 4294967295,
        "LONGBLOB": 4294967295,
    },
    "sqlserver": {"TEXT": 2147483647, "NTEXT": 1073741823, "IMAGE": 2147483647},
}
_SQLSERVER_MAX = {"VARCHAR", "NVARCHAR", "VARBINARY"}
#: Precisión y escala que da siempre el catálogo.
_FIXED_NUMBER: dict[str, dict[str, tuple[int | None, int | None]]] = {
    "sqlserver": {
        "MONEY": (19, 4),
        "SMALLMONEY": (10, 4),
        "FLOAT": (53, None),
        "REAL": (24, None),
        "TINYINT": (3, 0),
        "SMALLINT": (5, 0),
        "INT": (10, 0),
        "BIGINT": (19, 0),
    },
    "postgresql": {
        "SMALLINT": (16, 0),
        "INTEGER": (32, 0),
        "BIGINT": (64, 0),
        "REAL": (24, None),
        "DOUBLE PRECISION": (53, None),
    },
    "mariadb": {"TINYINT": (3, 0), "SMALLINT": (5, 0), "MEDIUMINT": (7, 0), "INT": (10, 0), "BIGINT": (19, 0)},
}
#: Tipos con precisión o escala libres.
_FREE_NUMBER: dict[str, set[str]] = {
    "oracle": {"NUMBER", "FLOAT", "INTERVAL DAY TO SECOND", "INTERVAL YEAR TO MONTH"},
    "mariadb": {"DECIMAL", "NUMERIC", "FLOAT", "DOUBLE", "BIT"},
    "sqlserver": {"DECIMAL", "NUMERIC"},
    "postgresql": {"NUMERIC", "DECIMAL"},
}
_NOT_FRACTIONAL = {("sqlserver", "TIMESTAMP"), ("mariadb", "YEAR")}
_MAX_FRACTION = {"oracle": 9, "sqlserver": 7, "mariadb": 6, "postgresql": 6}
#: Tipos de los mapas que el catálogo no devuelve nunca: se prueban como IR construido a mano (todas las variantes).
_NEVER_FROM_CATALOG: dict[str, set[str]] = {
    "oracle": {"INTEGER", "INT", "SMALLINT", "REAL", "DOUBLE PRECISION", "NUMERIC", "DECIMAL", "VARCHAR"},
    "mariadb": {"BOOL", "BOOLEAN", "INTEGER", "REAL", "DOUBLE PRECISION"},
}


def _temporal(family: str, base: str) -> bool:
    if (family, base) in _NOT_FRACTIONAL or base.startswith("INTERVAL"):
        return False
    return "TIME" in base or "DATE" in base


def _length_problem(family: str, base: str, attrs: dict[str, Any]) -> str | None:
    length = attrs.get("char_length")
    fixed = _FIXED_LENGTH.get(family, {}).get(base)
    maximum = _MAX_LENGTH.get(family, {}).get(base)
    if fixed is not None:
        return None if length == fixed else f"longitud siempre {fixed}"
    if maximum is None:
        return None if length is None or "enum_values" in attrs else "sin longitud"
    if length is None:
        return None if (family, base) in _OPTIONAL_LENGTH else "longitud obligatoria"
    return f"máximo {maximum}" if length > maximum else None


def _number_problem(family: str, base: str, attrs: dict[str, Any]) -> str | None:
    precision, scale, fraction = attrs.get("precision"), attrs.get("scale"), attrs.get("fractional_precision")
    if _temporal(family, base):
        if fraction is None or fraction > _MAX_FRACTION[family] or (base == "DATE" and fraction != 0):
            return "fracción imposible"
        if family == "oracle" and base.startswith("TIMESTAMP"):
            return None if scale == fraction and precision is None else "TIMESTAMP de Oracle: scale = fracción"
        return None if precision is None and scale is None else "fecha sin precisión ni escala"
    if fraction is not None:
        return "fracción en un tipo que no es de fecha"
    fixed = _FIXED_NUMBER.get(family, {}).get(base)
    if fixed is not None:
        expected = (20, 0) if family == "mariadb" and base == "BIGINT" and attrs.get("unsigned") else fixed
        return None if (precision, scale) == expected else f"precisión siempre {expected}"
    if (precision is not None or scale is not None) and base not in _FREE_NUMBER.get(family, set()):
        return "sin precisión ni escala"
    return None


def irreal(family: str, source_type: str, kw: dict[str, Any]) -> str | None:
    """Por qué ``kw`` no lo puede dar un extractor para ``source_type`` de ``family``; ``None`` si puede."""
    base = source_type.upper()
    attrs = {k: v for k, v in kw.items() if k not in ("is_primary_key", "check_values")}
    if attrs.get("char_length") == -1 and not (family == "sqlserver" and base in _SQLSERVER_MAX):
        return "-1 (MAX) solo en VARCHAR/NVARCHAR/VARBINARY de SQL Server"
    if base in _NEVER_FROM_CATALOG.get(family, set()):
        return None
    problem = _length_problem(family, base, attrs) or _number_problem(family, base, attrs)
    if problem:
        return problem
    if ("unsigned" in attrs or "display_width" in attrs) and (
        family != "mariadb" or (base not in _FIXED_NUMBER["mariadb"] and base not in _FREE_NUMBER["mariadb"])
    ):
        return "unsigned/display_width solo en números de MariaDB/MySQL"
    if ("enum_values" in attrs) != (base in ("ENUM", "SET")):
        return "enum_values solo (y siempre) en ENUM/SET"
    return None


def table_name(source_type: str) -> str:
    return "T_" + "_".join(source_type.replace("-", " ").split())


def tables(source: str) -> list[CanonicalTable]:
    """Una tabla por tipo de los mapas del origen, con una columna ``C<n>`` por variante real (``n``: su posición)."""
    family = "mariadb" if source == "mysql" else source
    result: list[CanonicalTable] = []
    for source_type in MAP_TYPES[family]:
        columns = [
            CanonicalColumn(
                name=f"C{i:03d}",
                original_name=f"C{i:03d}",
                source_type=source_type,
                target_type="",
                nullable=not kw.get("is_primary_key", False),
                default=None,
                comment="",
                ordinal=i,
                **kw,
            )
            for i, kw in enumerate(VARIANTS, start=1)
            if irreal(family, source_type, kw) is None
        ]
        name = table_name(source_type)
        result.append(
            CanonicalTable(
                name=name,
                original_name=name,
                schema="S",
                columns=columns,
                primary_key=[c.name for c in columns if c.is_primary_key],
                indexes=[],
                foreign_keys=[],
                comment="",
                warnings=[],
            )
        )
    return result
