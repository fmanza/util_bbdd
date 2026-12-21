"""Mapeo exhaustivo de tipos MariaDB → SQL Server.

Cubre los tipos más comunes de MariaDB con sus equivalentes SQL Server.
Los parámetros de longitud, precisión y escala se resuelven dinámicamente
en el transformer según los metadatos de la columna.
"""

from __future__ import annotations

from ._type_mapping import TypeMapping

TypeMappingMariaToSQLServer = TypeMapping  # alias (6.0.0): la dataclass común de _type_mapping.py


# Mapeo canónico MariaDB → SQL Server.
# Clave: DATA_TYPE de INFORMATION_SCHEMA en MAYÚSCULAS, sin parámetros.
MARIADB_TO_SQLSERVER: dict[str, TypeMappingMariaToSQLServer] = {
    # ── Enteros ──────────────────────────────────────────────────────────────────
    # TINYINT: MariaDB signed (-128..127) vs SQL Server unsigned (0..255). SMALLINT cubre los dos rangos (9.1.0; antes
    # TINYINT con aviso y los negativos fallaban al cargar). TINYINT sigue disponible en type_overrides.
    "TINYINT": TypeMappingMariaToSQLServer("TINYINT", "SMALLINT"),
    "BOOL": TypeMappingMariaToSQLServer("BOOL", "BIT"),
    "BOOLEAN": TypeMappingMariaToSQLServer("BOOLEAN", "BIT"),
    "SMALLINT": TypeMappingMariaToSQLServer("SMALLINT", "SMALLINT"),
    "MEDIUMINT": TypeMappingMariaToSQLServer("MEDIUMINT", "INT"),
    "INT": TypeMappingMariaToSQLServer("INT", "INT"),
    "INTEGER": TypeMappingMariaToSQLServer("INTEGER", "INT"),
    "BIGINT": TypeMappingMariaToSQLServer("BIGINT", "BIGINT"),
    # ── Decimales y punto flotante ───────────────────────────────────────────────
    "DECIMAL": TypeMappingMariaToSQLServer("DECIMAL", "DECIMAL"),
    "NUMERIC": TypeMappingMariaToSQLServer("NUMERIC", "NUMERIC"),
    "FLOAT": TypeMappingMariaToSQLServer("FLOAT", "REAL"),
    "DOUBLE": TypeMappingMariaToSQLServer("DOUBLE", "FLOAT(53)"),
    "DOUBLE PRECISION": TypeMappingMariaToSQLServer("DOUBLE PRECISION", "FLOAT(53)"),
    # REAL es de 8 bytes en el origen (FLOAT(63) en Oracle; DOUBLE en MariaDB/MySQL): corrección F-3, 9.3.0
    "REAL": TypeMappingMariaToSQLServer("REAL", "FLOAT(53)"),
    # BIT(1) → BIT sin aviso (lo resuelve el transformer); BIT(n > 1) → CHAR(n) con la cadena de bits ('0101…'):
    # SQL Server no tiene cadenas de bits (D-5, 9.3.0; antes BIT, que perdía los bits)
    "BIT": TypeMappingMariaToSQLServer(
        "BIT",
        "CHAR",
        warning_msg="BIT(n) MariaDB (cadena de bits) mapeado a CHAR(n) SQL Server; almacena representación '0'/'1'",
        severity="WARNING",
        ddl_comment="-- AVISO: BIT(n) → CHAR(n); almacena representación textual de bits",
        requires_ddl_comment=True,
    ),
    # ── Strings ──────────────────────────────────────────────────────────────────
    # SQL Server usa N-prefix para Unicode nativo; VARCHAR→NVARCHAR, CHAR→NCHAR
    "CHAR": TypeMappingMariaToSQLServer(
        "CHAR",
        "NCHAR",
        warning_msg="CHAR mapeado a NCHAR (Unicode nativo en SQL Server)",
        severity="INFO",
    ),
    "VARCHAR": TypeMappingMariaToSQLServer(
        "VARCHAR",
        "NVARCHAR",
        warning_msg="VARCHAR mapeado a NVARCHAR (Unicode nativo en SQL Server)",
        severity="INFO",
    ),
    "TINYTEXT": TypeMappingMariaToSQLServer("TINYTEXT", "NVARCHAR(255)"),
    "TEXT": TypeMappingMariaToSQLServer("TEXT", "NVARCHAR(MAX)"),
    "MEDIUMTEXT": TypeMappingMariaToSQLServer("MEDIUMTEXT", "NVARCHAR(MAX)"),
    "LONGTEXT": TypeMappingMariaToSQLServer("LONGTEXT", "NVARCHAR(MAX)"),
    # ── Binarios ─────────────────────────────────────────────────────────────────
    "BINARY": TypeMappingMariaToSQLServer("BINARY", "BINARY"),
    "VARBINARY": TypeMappingMariaToSQLServer("VARBINARY", "VARBINARY"),
    "TINYBLOB": TypeMappingMariaToSQLServer("TINYBLOB", "VARBINARY(255)"),
    "BLOB": TypeMappingMariaToSQLServer("BLOB", "VARBINARY(MAX)"),
    "MEDIUMBLOB": TypeMappingMariaToSQLServer("MEDIUMBLOB", "VARBINARY(MAX)"),
    "LONGBLOB": TypeMappingMariaToSQLServer("LONGBLOB", "VARBINARY(MAX)"),
    # ── Fecha y hora ─────────────────────────────────────────────────────────────
    "DATE": TypeMappingMariaToSQLServer("DATE", "DATE"),
    "TIME": TypeMappingMariaToSQLServer("TIME", "TIME"),
    "DATETIME": TypeMappingMariaToSQLServer("DATETIME", "DATETIME2"),
    "TIMESTAMP": TypeMappingMariaToSQLServer(
        "TIMESTAMP",
        "DATETIME2",
        warning_msg="TIMESTAMP MariaDB (UTC internamente) → DATETIME2 SQL Server (sin zona); revisar comportamiento TZ",
        severity="WARNING",
        ddl_comment="-- AVISO: TIMESTAMP MariaDB → DATETIME2 SQL Server; zona horaria no preservada",
        requires_ddl_comment=True,
    ),
    "YEAR": TypeMappingMariaToSQLServer(
        "YEAR",
        "SMALLINT",
        warning_msg="YEAR MariaDB (1901-2155) mapeado a SMALLINT",
        severity="INFO",
    ),
    # ── JSON y tipos especiales ──────────────────────────────────────────────────
    "JSON": TypeMappingMariaToSQLServer(
        "JSON",
        "NVARCHAR(MAX)",
        warning_msg="JSON mapeado a NVARCHAR(MAX); SQL Server 2016+ tiene funciones JSON pero no tipo nativo",
        severity="WARNING",
        ddl_comment="-- AVISO: JSON → NVARCHAR(MAX); SQL Server 2016+ soporta JSON functions",
        requires_ddl_comment=True,
    ),
    "ENUM": TypeMappingMariaToSQLServer(
        "ENUM",
        "NVARCHAR",
        warning_msg="ENUM mapeado a NVARCHAR(255); añadir CHECK constraint manualmente",
        severity="WARNING",
        ddl_comment="-- AVISO: ENUM → NVARCHAR(255); añadir CHECK constraint para restricción de dominio",
        requires_ddl_comment=True,
    ),
    "SET": TypeMappingMariaToSQLServer(
        "SET",
        "NVARCHAR(255)",
        warning_msg="SET mapeado a NVARCHAR(255); semántica de conjunto no preservada",
        severity="WARNING",
        ddl_comment="-- AVISO: SET → NVARCHAR(255); semántica de conjunto no preservada",
        requires_ddl_comment=True,
    ),
    "UUID": TypeMappingMariaToSQLServer("UUID", "UNIQUEIDENTIFIER"),
    # ── Tipos espaciales ─────────────────────────────────────────────────────────
    "GEOMETRY": TypeMappingMariaToSQLServer(
        "GEOMETRY",
        "GEOMETRY",
        warning_msg="GEOMETRY mapeado a GEOMETRY SQL Server (tipo nativo); verificar compatibilidad de datos",
        severity="WARNING",
        ddl_comment="-- AVISO: GEOMETRY → GEOMETRY SQL Server; verificar compatibilidad de datos",
        requires_ddl_comment=True,
    ),
    "POINT": TypeMappingMariaToSQLServer("POINT", "GEOMETRY"),
    "LINESTRING": TypeMappingMariaToSQLServer("LINESTRING", "GEOMETRY"),
    "POLYGON": TypeMappingMariaToSQLServer("POLYGON", "GEOMETRY"),
}


def resolve_mariadb_type_sqlserver(mariadb_type: str) -> TypeMappingMariaToSQLServer | None:
    """Busca el mapeo para un tipo MariaDB hacia SQL Server (sin parámetros).

    Args:
        mariadb_type: Tipo MariaDB en crudo (ej. "INT", "VARCHAR", "DATETIME").

    Returns:
        TypeMappingMariaToSQLServer si existe, None si el tipo es desconocido.
    """
    key = mariadb_type.strip().upper()
    return MARIADB_TO_SQLSERVER.get(key)


__all__: list[str] = [
    "TypeMappingMariaToSQLServer",
    "MARIADB_TO_SQLSERVER",
    "resolve_mariadb_type_sqlserver",
]
