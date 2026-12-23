"""DEFAULT con función equivalente en todos los destinos: UUID nuevo y hora UTC (9.7.0, M-4 y M-7).

``normalize_default`` deja estas funciones, vengan del motor que vengan, en :data:`UUID_DEFAULT` o
:data:`UTC_DEFAULT`; aquí se escriben según el motor y el tipo de la columna destino.
"""

from __future__ import annotations

import re

from .._compat.default_normalizer import UTC_DEFAULT, UUID_DEFAULT

_LENGTH = re.compile(r"\((\d+)")
_PRECISION = re.compile(r"^(?:DATETIME|TIMESTAMP)\s*\(\s*([1-6])\s*\)", re.IGNORECASE)
_BINARY_BASES = frozenset({"BINARY", "VARBINARY", "RAW", "BYTEA"})
_TEXT_BASES = frozenset({"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "VARCHAR2", "NVARCHAR2", "TEXT"})
#: Caracteres de un UUID con guiones.
_UUID_CHARS = 36
_ORACLE_UUID_TEXT = (
    "LOWER(REGEXP_REPLACE(RAWTOHEX(SYS_GUID()), '(.{8})(.{4})(.{4})(.{4})(.{12})', '\\1-\\2-\\3-\\4-\\5'))"
)
#: Destino → expresión según dónde se guarda: tipo UUID propio, binario de 16 bytes y texto.
_UUID: dict[str, dict[str, str]] = {
    "postgresql": {
        "native": "gen_random_uuid()",
        "binary": "decode(replace(gen_random_uuid()::text, '-', ''), 'hex')",
        "text": "gen_random_uuid()::text",
    },
    "sqlserver": {
        "native": "NEWID()",
        "binary": "CONVERT(BINARY(16), NEWID())",
        "text": "CONVERT(CHAR(36), NEWID())",
    },
    "mariadb": {"native": "UUID()", "binary": "(UNHEX(REPLACE(UUID(), '-', '')))", "text": "(UUID())"},
    "oracle": {"binary": "SYS_GUID()", "text": _ORACLE_UUID_TEXT},
}


def _storage(target_type: str) -> str | None:
    """``"native"``, ``"binary"`` o ``"text"`` según dónde cabe un UUID; ``None`` si no cabe."""
    base = target_type.split("(")[0].strip().upper()
    length = _LENGTH.search(target_type)
    if base in ("UUID", "UNIQUEIDENTIFIER"):
        return "native"
    if base in _BINARY_BASES:
        return "binary" if length is None or int(length.group(1)) >= 16 else None
    if base in _TEXT_BASES:
        return "text" if length is None or int(length.group(1)) >= _UUID_CHARS else None
    return None


def _utc(target_engine: str, target_type: str) -> str:
    kind = target_type.strip().upper()
    zoned = "TIME ZONE" in kind or kind.startswith("TIMESTAMPTZ")
    if target_engine == "postgresql":
        return "CURRENT_TIMESTAMP" if zoned else "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"
    if target_engine == "sqlserver":
        return "SYSUTCDATETIME()"
    if target_engine == "oracle":
        return "SYSTIMESTAMP" if zoned else "SYS_EXTRACT_UTC(SYSTIMESTAMP)"
    match = _PRECISION.match(kind)
    precision = match.group(1) if match else ""
    if kind.startswith("TIMESTAMP"):  # guarda un instante: con UTC_TIMESTAMP se convertiría dos veces
        return f"CURRENT_TIMESTAMP({precision})" if precision else "CURRENT_TIMESTAMP"
    return f"(UTC_TIMESTAMP({precision}))"


def function_default(target_engine: str, value: str, target_type: str) -> str | None:
    """DEFAULT del destino para :data:`UUID_DEFAULT` o :data:`UTC_DEFAULT`; ``None`` si no es uno o no cabe.

    Args:
        target_engine: ``"postgresql"``, ``"sqlserver"``, ``"mariadb"`` (también MySQL) u ``"oracle"``.
        value: DEFAULT en forma canónica.
        target_type: Tipo de la columna destino.
    """
    if value == UTC_DEFAULT:
        return _utc(target_engine, target_type)
    if value == UUID_DEFAULT:
        storage = _storage(target_type)
        return None if storage is None else _UUID[target_engine].get(storage)
    return None


__all__: list[str] = ["function_default"]
