"""Qué atributos de columna puede dar un extractor real para cada tipo origen (barrido de R-5).

Hechos tomados de los dorados de IR (``tests/fixtures/metadata_golden/*_migrate_ir.json``, que salen de bases reales;
``atributos_dorados.py`` los lista) y de los límites de cada motor. Una variante irreal (``CHAR(-1)`` de Oracle,
``TIMESTAMP`` sin fracción, ``SMALLMONEY`` sin su precisión) no es una diferencia de migración: ningún esquema la
produce. Los tipos de los mapas que el catálogo no devuelve nunca (``INTEGER`` de Oracle, que llega como ``NUMBER``)
se prueban con todas las variantes, como IR construido a mano.
"""

from __future__ import annotations

from typing import Any

#: Longitud máxima por familia y tipo; con longitud obligatoria salvo en ``OPTIONAL_LENGTH``.
MAX_LENGTH: dict[str, dict[str, int]] = {
    "oracle": {"CHAR": 2000, "NCHAR": 1000, "VARCHAR2": 32767, "VARCHAR": 32767, "NVARCHAR2": 16383, "RAW": 32767},
    "mariadb": {"CHAR": 255, "BINARY": 255, "VARCHAR": 65535, "VARBINARY": 65535},
    "sqlserver": {"CHAR": 8000, "BINARY": 8000, "VARCHAR": 8000, "VARBINARY": 8000, "NCHAR": 4000, "NVARCHAR": 4000},
    "postgresql": {"CHARACTER": 10485760, "CHARACTER VARYING": 10485760, "BIT": 83886080, "BIT VARYING": 83886080},
}
OPTIONAL_LENGTH = {("postgresql", "CHARACTER VARYING"), ("postgresql", "BIT VARYING")}
#: Tipos cuyo catálogo da siempre la misma longitud.
FIXED_LENGTH: dict[str, dict[str, int]] = {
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
#: Tipos de SQL Server con ``MAX`` (``char_length=-1``).
SQLSERVER_MAX = {"VARCHAR", "NVARCHAR", "VARBINARY"}
#: Precisión y escala que da siempre el catálogo (``unsigned`` de MariaDB: ``BIGINT`` da 20).
FIXED_NUMBER: dict[str, dict[str, tuple[int | None, int | None]]] = {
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
    "mariadb": {
        "TINYINT": (3, 0),
        "SMALLINT": (5, 0),
        "MEDIUMINT": (7, 0),
        "INT": (10, 0),
        "INTEGER": (10, 0),
        "BIGINT": (19, 0),
    },
}
#: Tipos con precisión o escala libres.
NUMERIC: dict[str, set[str]] = {
    "oracle": {"NUMBER", "NUMERIC", "DECIMAL", "FLOAT", "INTEGER", "INT", "SMALLINT", "REAL", "DOUBLE PRECISION"},
    "oracle_interval": {"INTERVAL DAY TO SECOND", "INTERVAL YEAR TO MONTH"},
    "mariadb": {"DECIMAL", "NUMERIC", "FLOAT", "DOUBLE", "REAL", "BIT", "DOUBLE PRECISION"},
    "sqlserver": {"DECIMAL", "NUMERIC"},
    "postgresql": {"NUMERIC", "DECIMAL"},
}
#: Tipos de fecha y hora sin fracción en el catálogo.
NOT_FRACTIONAL = {("sqlserver", "TIMESTAMP"), ("mariadb", "YEAR")}
#: Fracción máxima por familia.
MAX_FRACTION = {"oracle": 9, "sqlserver": 7, "mariadb": 6, "postgresql": 6}
#: Tipos que el catálogo nunca devuelve (se prueban como IR construido a mano: cualquier variante).
NEVER_FROM_CATALOG: dict[str, set[str]] = {
    "oracle": {"INTEGER", "INT", "SMALLINT", "REAL", "DOUBLE PRECISION", "NUMERIC", "DECIMAL", "VARCHAR", "LONG VARCHAR"},
}


def _temporal(family: str, base: str) -> bool:
    if (family, base) in NOT_FRACTIONAL or base.startswith("INTERVAL"):
        return False
    return "TIME" in base or "DATE" in base


def irreal(family: str, source_type: str, kw: dict[str, Any]) -> str | None:  # noqa: C901, PLR0911, PLR0912
    """Motivo por el que ``kw`` es irreal para ``source_type`` de ``family``, o ``None`` si un extractor la puede dar."""
    base = source_type.upper()
    attrs = {k: v for k, v in kw.items() if k not in ("is_primary_key", "check_values")}
    length = attrs.get("char_length")
    # -1 es el MAX de SQL Server: ni a mano tiene sentido en otro motor (v1 daba VARCHAR(-1), DDL inválido)
    if length == -1 and not (family == "sqlserver" and base in SQLSERVER_MAX):
        return "char_length=-1 (MAX) solo en VARCHAR/NVARCHAR/VARBINARY de SQL Server"
    if base in NEVER_FROM_CATALOG.get(family, set()):
        return None
    precision, scale = attrs.get("precision"), attrs.get("scale")
    fraction = attrs.get("fractional_precision")

    fixed_length = FIXED_LENGTH.get(family, {}).get(base)
    maximum = MAX_LENGTH.get(family, {}).get(base)
    if fixed_length is not None:
        if length != fixed_length:
            return f"{base} de {family} tiene siempre longitud {fixed_length}"
    elif length == -1:
        if not (family == "sqlserver" and base in SQLSERVER_MAX):
            return "char_length=-1 (MAX) solo en VARCHAR/NVARCHAR/VARBINARY de SQL Server"
    elif maximum is not None:
        if length is None and (family, base) not in OPTIONAL_LENGTH and "enum_values" not in attrs:
            return f"{base} de {family} tiene siempre longitud"
        if length is not None and length > maximum:
            return f"{base} de {family} no pasa de {maximum}"
    elif length is not None and "enum_values" not in attrs:
        return f"{base} de {family} no tiene longitud"

    if _temporal(family, base):
        if fraction is None:
            return f"{base} de {family}: el catálogo da siempre la fracción"
        if fraction > MAX_FRACTION[family] or (base == "DATE" and fraction != 0):
            return f"fracción {fraction} imposible en {base} de {family}"
        if family == "oracle" and base.startswith("TIMESTAMP"):
            if scale != fraction or precision is not None:
                return "TIMESTAMP de Oracle: el catálogo da scale = fracción y sin precisión"
        elif precision is not None or scale is not None:
            return f"{base} de {family} no tiene precisión ni escala"
    elif fraction is not None:
        return f"{base} de {family} no es de fecha y hora"

    fixed_number = FIXED_NUMBER.get(family, {}).get(base)
    if fixed_number is not None:
        expected = {fixed_number}
        if family == "mariadb" and base == "BIGINT" and attrs.get("unsigned"):
            expected = {(20, 0)}
        if (precision, scale) not in expected:
            return f"{base} de {family} tiene siempre precisión y escala {sorted(expected)[0]}"
    elif (precision is not None or scale is not None) and not _temporal(family, base):
        if base not in NUMERIC.get(family, set()) and base not in NUMERIC.get(f"{family}_interval", set()):
            return f"{base} de {family} no tiene precisión ni escala"

    if ("unsigned" in attrs or "display_width" in attrs) and (
        family != "mariadb" or (base not in FIXED_NUMBER["mariadb"] and base not in NUMERIC["mariadb"])
    ):
        return "unsigned/display_width solo en números de MariaDB/MySQL"
    if ("enum_values" in attrs) != (base in ("ENUM", "SET")):
        return "enum_values solo (y siempre) en ENUM/SET"
    return None


#: Variantes reales que el barrido añade a las genéricas (fracción con escala, precisiones fijas, ENUM con longitud).
EXTRA_VARIANTS: list[dict[str, Any]] = [
    *({"scale": f, "fractional_precision": f} for f in (0, 3, 6, 9)),
    {"precision": 19, "scale": 4},
    {"precision": 10, "scale": 4},
    *({"precision": p, "scale": 0} for p in (7, 16, 32, 64)),
    {"precision": 20, "scale": 0, "unsigned": True},
    *({"precision": p, "scale": None} for p in (12, 22)),
    *({"precision": p, "scale": 0, "display_width": w} for p, w in ((3, 1), (3, 4), (5, 6), (7, 9), (10, 11), (19, 20))),
    {"enum_values": ["a", "bb", "ccc"], "char_length": 3},
    {"enum_values": ["x" * 300], "char_length": 300},
    {"is_primary_key": True, "precision": 19, "scale": 0},
    {"is_primary_key": True, "precision": 64, "scale": 0},
    {"is_primary_key": True, "char_length": 36},
]
