"""Normalización de valores DEFAULT según el motor origen (H4).

Los emitters traducen defaults de un dialecto «canónico» (literales entrecomillados, números, ``NULL``,
``CURRENT_TIMESTAMP``, ``CURRENT_DATE``...). Sin este paso, la sintaxis propia de cada origen llegaba tal cual al
destino y el DDL no era válido: casts de PostgreSQL (``'x'::character varying``), paréntesis de SQL Server
(``((0))``, ``(N'x')``), ``SYSDATE`` de Oracle o ``current_timestamp()`` de MariaDB. Los literales de MariaDB llegan
con sus escapes de barra (``'C:\\\\x'``, ``\\n``) y se decodifican (A4); los emitters de MariaDB/MySQL vuelven a escapar
la barra.

Forma canónica que produce ``normalize_default``:

- literal de texto entrecomillado con comillas simples (``'x'``, comillas internas duplicadas);
- número sin comillas; ``NULL``;
- ``CURRENT_TIMESTAMP`` / ``CURRENT_TIMESTAMP(n)`` / ``CURRENT_DATE``;
- booleanos y bits sueltos (``b'1'``) como ``1`` / ``0``;
- ``UUID()`` (UUID nuevo) y ``UTC_TIMESTAMP()`` (hora UTC), vengan de la función que vengan (9.7.0).

Lo que no se reconoce se devuelve sin cambios (p. ej. ``SEQ.NEXTVAL``, que los transformers de Oracle usan para
detectar secuencias); si es una expresión que el destino no reconoce, el planificador la omite con aviso.
"""

from __future__ import annotations

import re

#: Forma canónica del DEFAULT de fecha y hora actual.
_CURRENT_TIMESTAMP = "CURRENT_TIMESTAMP"
#: Forma canónica de un UUID nuevo y de la hora UTC (9.7.0): :mod:`..emitters._default_functions` las traduce.
UUID_DEFAULT = "UUID()"
UTC_DEFAULT = "UTC_TIMESTAMP()"
#: Funciones que generan un UUID aleatorio o secuencial en algún origen (en mayúsculas y sin espacios).
_UUID_FUNCTIONS: frozenset[str] = frozenset(
    {"UUID()", "NEWID()", "NEWSEQUENTIALID()", "GEN_RANDOM_UUID()", "UUID_GENERATE_V4()", "SYS_GUID()"}
)
_UTC_FUNCTIONS: frozenset[str] = frozenset(
    {
        "GETUTCDATE()",
        "SYSUTCDATETIME()",
        "UTC_TIMESTAMP()",
        "UTC_TIMESTAMP",
        "SYS_EXTRACT_UTC(SYSTIMESTAMP)",
        # Cómo guarda PostgreSQL ``now() AT TIME ZONE 'utc'`` (12-, 14+)
        "TIMEZONE('UTC'::TEXT,NOW())",
        "TIMEZONE('UTC'::TEXT,CURRENT_TIMESTAMP)",
        "NOW()ATTIMEZONE'UTC'::TEXT",
        "CURRENT_TIMESTAMPATTIMEZONE'UTC'::TEXT",
    }
)
_UTC_WITH_PRECISION_RE: re.Pattern[str] = re.compile(r"^UTC_TIMESTAMP\(\d\)$")
_BIT_LITERAL_RE: re.Pattern[str] = re.compile(r"^b'([01])'$", re.I)
#: MariaDB y MySQL comparten las funciones de fecha y hora de un DEFAULT.
_MYSQL_TIMESTAMP_FUNCTIONS: frozenset[str] = frozenset(
    {_CURRENT_TIMESTAMP, "CURRENT_TIMESTAMP()", "NOW()", "LOCALTIMESTAMP", "LOCALTIMESTAMP()"}
)
_TIMESTAMP_FUNCTIONS: dict[str, frozenset[str]] = {
    "postgresql": frozenset(
        {"NOW()", _CURRENT_TIMESTAMP, "LOCALTIMESTAMP", "STATEMENT_TIMESTAMP()", "TRANSACTION_TIMESTAMP()"}
    ),
    "sqlserver": frozenset({"GETDATE()", "SYSDATETIME()", _CURRENT_TIMESTAMP}),
    "oracle": frozenset({"SYSDATE", "SYSTIMESTAMP", _CURRENT_TIMESTAMP, "LOCALTIMESTAMP"}),
    "mariadb": _MYSQL_TIMESTAMP_FUNCTIONS,
    "mysql": _MYSQL_TIMESTAMP_FUNCTIONS,
}
_DATE_FUNCTIONS: frozenset[str] = frozenset({"CURRENT_DATE", "CURRENT_DATE()", "CURDATE()"})
_TIMESTAMP_WITH_PRECISION_RE: re.Pattern[str] = re.compile(r"^(?:CURRENT_TIMESTAMP|NOW)\s*\(\s*(\d+)\s*\)$", re.I)
#: Tipo de un cast de PostgreSQL tras el último ``::`` (``character varying``, ``numeric(10,2)``, ``text[]``). La
#: precisión se reconoce sin validar su forma: viene del catálogo, ya es válida. Sin ``\s*`` final (el valor llega
#: sin espacios alrededor) para que ninguna parte del patrón se solape con otra: sin backtracking.
_PG_CAST_TYPE_RE: re.Pattern[str] = re.compile(r'\s*[A-Za-z_"][\w\s".]*(?:\([\d\s,]*\))?(?:\[\])*')
_PG_NUMERIC_CAST_RE: re.Pattern[str] = re.compile(
    r"::\s*(smallint|integer|bigint|int\d?|numeric|decimal|real|double precision|float\d?)\b", re.I
)
_NUMBER_RE: re.Pattern[str] = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def _is_number(value: str) -> bool:
    return bool(_NUMBER_RE.match(value))


def is_quoted_literal(value: str) -> bool:
    """True si ``value`` es un único literal ``'...'`` (las comillas internas van duplicadas)."""
    if len(value) < 2 or not (value.startswith("'") and value.endswith("'")):
        return False
    return "'" not in value[1:-1].replace("''", "")


def _strip_outer_parens(value: str) -> str:
    """Quita paréntesis que envuelven el valor completo: ``((0))`` → ``0`` (no toca ``f(x)`` ni ``(a) + (b)``)."""
    while value.startswith("(") and value.endswith(")"):
        depth = 0
        wraps_all = True
        for index, char in enumerate(value):
            depth += char == "("
            depth -= char == ")"
            if depth == 0 and index < len(value) - 1:
                wraps_all = False
                break
        if not wraps_all:
            break
        value = value[1:-1].strip()
    return value


def _strip_pg_cast(value: str) -> str:
    """``value`` sin el cast final ``::tipo``; sin cambios si no termina en uno.

    El cast solo puede empezar en el último ``::``: ``:`` no cabe en el tipo (``_PG_CAST_TYPE_RE``).
    """
    index = value.rfind("::")
    if index >= 0 and _PG_CAST_TYPE_RE.fullmatch(value, index + 2):
        return value[:index]
    return value


def _normalize_postgresql(value: str) -> str:
    numeric_cast: bool = bool(_PG_NUMERIC_CAST_RE.search(value))
    while True:
        stripped = _strip_pg_cast(value).strip()
        if stripped == value:
            break
        value = stripped
    value = _strip_outer_parens(value)
    if numeric_cast and is_quoted_literal(value) and _is_number(value[1:-1]):
        return value[1:-1]
    upper = value.upper()
    if upper == "TRUE":
        return "1"
    if upper == "FALSE":
        return "0"
    return value


def _normalize_sqlserver(value: str) -> str:
    value = _strip_outer_parens(value)
    if value[:2].upper() == "N'" and is_quoted_literal(value[1:]):
        value = value[1:]
    return value


#: Escapes de un literal MySQL/MariaDB (``\%`` y ``\_`` conservan la barra); cualquier otro ``\x`` es ``x``.
_MYSQL_ESCAPES: dict[str, str] = {
    "0": "\0",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "Z": "\x1a",
    "%": "\\%",
    "_": "\\_",
}


def _decode_mariadb_literal(value: str) -> str:
    """Literal de ``COLUMN_DEFAULT`` de MariaDB (``'C:\\\\x\\n'``, con escapes de barra) → literal canónico (A4).

    MariaDB devuelve los literales con su sintaxis: la barra escapada (``\\\\``), los saltos de línea como ``\\n`` y la
    comilla duplicada. La forma canónica solo duplica la comilla. Si ``value`` no es exactamente un literal, se devuelve
    sin cambios.
    """
    if len(value) < 2 or value[0] != "'" or value[-1] != "'":
        return value
    chars: list[str] = []
    index, end = 1, len(value) - 1
    while index < end:
        char = value[index]
        if char == "\\" and index + 1 < end:
            escaped = value[index + 1]
            chars.append(_MYSQL_ESCAPES.get(escaped, escaped))
            index += 2
        elif char == "'":
            if index + 1 < end and value[index + 1] == "'":
                chars.append("'")
                index += 2
            else:
                return value  # comilla sin duplicar: no es un único literal (p. ej. 'a' + 'b')
        else:
            chars.append(char)
            index += 1
    return "'" + "".join(chars).replace("'", "''") + "'"


def _portable_function(value: str) -> str | None:
    """:data:`UUID_DEFAULT` o :data:`UTC_DEFAULT` si ``value`` es una función equivalente; ``None`` si no."""
    compact = "".join(_strip_outer_parens(value).upper().split())
    if compact in _UUID_FUNCTIONS:
        return UUID_DEFAULT
    if compact in _UTC_FUNCTIONS or _UTC_WITH_PRECISION_RE.match(compact):
        return UTC_DEFAULT
    return None


def normalize_default(source_engine: str, value: str | None) -> str | None:
    """Devuelve ``value`` (DEFAULT tal como lo extrae el motor ``source_engine``) en forma canónica."""
    if value is None:
        return None
    normalized: str = value.strip()
    if not normalized:
        return None

    source: str = source_engine.strip().lower()
    if (function := _portable_function(normalized)) is not None:
        return function
    if source == "postgresql":
        normalized = _normalize_postgresql(normalized)
    elif source == "sqlserver":
        normalized = _normalize_sqlserver(normalized)
    elif source == "mariadb":
        normalized = _decode_mariadb_literal(normalized)

    upper: str = normalized.upper()
    if upper == "NULL":
        return "NULL"
    if source == "oracle" and upper in ("TRUE", "FALSE"):  # BOOLEAN de Oracle 23ai
        return "1" if upper == "TRUE" else "0"
    if bit := _BIT_LITERAL_RE.match(normalized):
        return bit.group(1)
    if upper in _TIMESTAMP_FUNCTIONS.get(source, frozenset()):
        return _CURRENT_TIMESTAMP
    if upper in _DATE_FUNCTIONS:
        return "CURRENT_DATE"
    precision = _TIMESTAMP_WITH_PRECISION_RE.match(normalized)
    if precision and source in {"mariadb", "mysql", "postgresql"}:
        return f"CURRENT_TIMESTAMP({precision.group(1)})"
    return normalized


__all__: list[str] = ["UTC_DEFAULT", "UUID_DEFAULT", "is_quoted_literal", "normalize_default"]
