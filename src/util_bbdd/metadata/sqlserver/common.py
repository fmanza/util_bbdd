"""Helpers puros compartidos para metadata SQL Server.

Proporciona mapeos de tipos T-SQL a tipos genéricos, escaping de identificadores,
y funciones de normalización.
"""

from __future__ import annotations


def fetch_compatibility_level_sql() -> str:
    """SQL que devuelve el nivel de compatibilidad de la base de datos actual.

    Lo usa el DELETE masivo de ``bulk`` en SQL Server: ``OPENJSON`` exige nivel ≥ 130 (SQL Server 2016).

    Returns:
        str: SQL con una fila y un entero.
    """
    return "SELECT compatibility_level FROM sys.databases WHERE name = DB_NAME()"


def fetch_log_space_sql() -> str:
    """SQL del uso del log de la base de datos actual: una fila con el porcentaje usado y si crece en porcentaje.

    ``sys.dm_db_log_space_usage`` exige ``VIEW DATABASE STATE`` (8.0.0, readiness).

    Returns:
        str: SQL con una fila ``(used_percent FLOAT, percent_growth INT)``.
    """
    return (
        "SELECT CAST(u.used_log_space_in_percent AS FLOAT), "
        "(SELECT MAX(CAST(f.is_percent_growth AS INT)) FROM sys.database_files AS f WHERE f.type = 1) "
        "FROM sys.dm_db_log_space_usage AS u"
    )


def fetch_server_and_database_sql() -> str:
    """SQL con ``(equipo\\instancia, base de datos)`` de la conexión."""
    return "SELECT CAST(SERVERPROPERTY('ServerName') AS NVARCHAR(256)), DB_NAME()"
