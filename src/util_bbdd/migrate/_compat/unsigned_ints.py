"""Enteros ``UNSIGNED`` de MariaDB/MySQL hacia motores sin enteros sin signo (9.1.0, TY-05, L3.3b).

El mapeo por tipo base (``INT`` → ``INTEGER``…) no ve el ``UNSIGNED``: un ``INT UNSIGNED`` (hasta 4 294 967 295) no cabe
en el ``INTEGER`` de PostgreSQL ni en el ``INT`` de SQL Server, y la carga falla con los valores altos. Aquí está el tipo
destino que cubre el rango sin signo; los tipos que ya lo cubren (``TINYINT UNSIGNED`` → ``SMALLINT``…) no aparecen.
"""

from __future__ import annotations

_WIDER: dict[str, dict[str, str]] = {
    "postgresql": {"SMALLINT": "INTEGER", "INT": "BIGINT", "INTEGER": "BIGINT", "BIGINT": "NUMERIC(20,0)"},
    "sqlserver": {"SMALLINT": "INT", "INT": "BIGINT", "INTEGER": "BIGINT", "BIGINT": "NUMERIC(20,0)"},
    "oracle": {"MEDIUMINT": "NUMBER(8,0)", "BIGINT": "NUMBER(20,0)"},
}


def unsigned_target(target_engine: str, mariadb_base: str) -> str | None:
    """Tipo destino de un entero ``UNSIGNED`` de MariaDB/MySQL, o ``None`` si el mapeo por tipo base ya cubre su rango."""
    return _WIDER.get(target_engine, {}).get(mariadb_base.upper())


__all__: list[str] = ["unsigned_target"]
