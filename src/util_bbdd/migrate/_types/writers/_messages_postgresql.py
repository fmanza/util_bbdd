"""Textos de v1 hacia postgresql: aviso, nivel, alternativas y comentario DDL por (familia origen, tipo origen).

Generado una vez (R-3 de TY-11, D-2) desde los mapas ``type_map_*_to_postgresql`` con
``.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py``. Desde entonces son datos de v2: se editan aquí.
Las claves son también los tipos origen que el destino conoce; uno que no está es desconocido.
"""

from __future__ import annotations

from ._common import Message

MESSAGES: dict[tuple[str, str], Message] = {
    # ── oracle ──
    ("oracle", "VARCHAR2"): Message("VARCHAR"),
    ("oracle", "VARCHAR"): Message("VARCHAR"),
    ("oracle", "NVARCHAR2"): Message(
        "VARCHAR", warning="NVARCHAR2 mapeado a VARCHAR (PostgreSQL es Unicode-native, no requiere N-prefix)"
    ),
    ("oracle", "CHAR"): Message("CHAR"),
    ("oracle", "NCHAR"): Message("CHAR", warning="NCHAR mapeado a CHAR (PostgreSQL es Unicode-native)"),
    ("oracle", "INTEGER"): Message("INTEGER"),
    ("oracle", "INT"): Message("INTEGER"),
    ("oracle", "SMALLINT"): Message("SMALLINT"),
    ("oracle", "NUMBER"): Message(
        "DOUBLE PRECISION",
        warning="NUMBER sin precisión explícita mapeado a DOUBLE PRECISION",
        severity="WARNING",
        ddl_comment="-- AVISO: NUMBER sin precisión → DOUBLE PRECISION (pérdida de exactitud posible)",
        requires_ddl_comment=True,
    ),
    ("oracle", "NUMERIC"): Message("NUMERIC"),
    ("oracle", "DECIMAL"): Message("NUMERIC"),
    ("oracle", "FLOAT"): Message("DOUBLE PRECISION"),
    ("oracle", "REAL"): Message("DOUBLE PRECISION"),
    ("oracle", "DOUBLE PRECISION"): Message("DOUBLE PRECISION"),
    ("oracle", "BINARY_FLOAT"): Message(
        "REAL", warning="BINARY_FLOAT (24 bits IEEE) mapeado a REAL; posible diferencia de precisión extrema"
    ),
    ("oracle", "BINARY_DOUBLE"): Message("DOUBLE PRECISION"),
    ("oracle", "DATE"): Message(
        "TIMESTAMP",
        warning="DATE Oracle incluye componente horario; mapeado a TIMESTAMP en PostgreSQL",
        severity="WARNING",
        ddl_comment="-- AVISO: DATE Oracle contiene hora; usar TIMESTAMP",
        requires_ddl_comment=True,
    ),
    ("oracle", "TIMESTAMP"): Message("TIMESTAMP"),
    ("oracle", "TIMESTAMP WITH TIME ZONE"): Message(
        "TIMESTAMPTZ", warning="TIMESTAMP WITH TIME ZONE mapeado a TIMESTAMPTZ; zona horaria preservada"
    ),
    ("oracle", "TIMESTAMP WITH LOCAL TIME ZONE"): Message(
        "TIMESTAMPTZ",
        warning="TIMESTAMP WITH LOCAL TIME ZONE (instante normalizado a la zona de la BD) mapeado a TIMESTAMPTZ; se muestra en la zona de la sesión, como en Oracle",
    ),
    ("oracle", "INTERVAL YEAR TO MONTH"): Message(
        "INTERVAL", warning="INTERVAL YEAR TO MONTH mapeado a INTERVAL nativo de PostgreSQL"
    ),
    ("oracle", "INTERVAL DAY TO SECOND"): Message(
        "INTERVAL", warning="INTERVAL DAY TO SECOND mapeado a INTERVAL nativo de PostgreSQL"
    ),
    ("oracle", "CLOB"): Message("TEXT"),
    ("oracle", "NCLOB"): Message("TEXT"),
    ("oracle", "BLOB"): Message("BYTEA"),
    ("oracle", "LONG"): Message("TEXT", warning="LONG (deprecated en Oracle) mapeado a TEXT"),
    ("oracle", "LONG RAW"): Message("BYTEA"),
    ("oracle", "RAW"): Message("BYTEA"),
    ("oracle", "BFILE"): Message(
        "TEXT",
        warning="BFILE sin equivalente en PostgreSQL; mapeado a TEXT para ruta (propuesta A)",
        severity="WARNING",
        proposals=("TEXT -- ruta de archivo",),
        ddl_comment="-- AVISO: BFILE → TEXT ruta [A]; revisar lógica de aplicación",
        requires_ddl_comment=True,
    ),
    ("oracle", "XMLTYPE"): Message(
        "XML", warning="XMLType mapeado a XML nativo de PostgreSQL (propuesta A)", proposals=("XML", "TEXT")
    ),
    ("oracle", "ROWID"): Message(
        "",
        warning="ROWID sin equivalente semántico en PostgreSQL; columna omitida",
        severity="ERROR",
        ddl_comment="-- AVISO: ROWID omitido (sin equivalente en PostgreSQL)",
        requires_ddl_comment=True,
    ),
    ("oracle", "UROWID"): Message(
        "",
        warning="UROWID sin equivalente semántico en PostgreSQL; columna omitida",
        severity="ERROR",
        ddl_comment="-- AVISO: UROWID omitido (sin equivalente en PostgreSQL)",
        requires_ddl_comment=True,
    ),
    # ── mariadb ──
    ("mariadb", "TINYINT"): Message(
        "SMALLINT", warning="TINYINT MariaDB (-128..127) mapeado a SMALLINT PostgreSQL (-32768..32767); rango ampliado"
    ),
    ("mariadb", "BOOL"): Message("BOOLEAN"),
    ("mariadb", "BOOLEAN"): Message("BOOLEAN"),
    ("mariadb", "SMALLINT"): Message("SMALLINT"),
    ("mariadb", "MEDIUMINT"): Message("INTEGER"),
    ("mariadb", "INT"): Message("INTEGER"),
    ("mariadb", "INTEGER"): Message("INTEGER"),
    ("mariadb", "BIGINT"): Message("BIGINT"),
    ("mariadb", "DECIMAL"): Message("NUMERIC"),
    ("mariadb", "NUMERIC"): Message("NUMERIC"),
    ("mariadb", "FLOAT"): Message("REAL"),
    ("mariadb", "DOUBLE"): Message("DOUBLE PRECISION"),
    ("mariadb", "DOUBLE PRECISION"): Message("DOUBLE PRECISION"),
    ("mariadb", "REAL"): Message("DOUBLE PRECISION"),
    ("mariadb", "BIT"): Message("BIT"),
    ("mariadb", "CHAR"): Message("CHAR"),
    ("mariadb", "VARCHAR"): Message("VARCHAR"),
    ("mariadb", "TINYTEXT"): Message("VARCHAR(255)"),
    ("mariadb", "TEXT"): Message("TEXT"),
    ("mariadb", "MEDIUMTEXT"): Message("TEXT"),
    ("mariadb", "LONGTEXT"): Message("TEXT"),
    ("mariadb", "BINARY"): Message(
        "BYTEA", warning="BINARY mapeado a BYTEA; longitud fija no preservada (BYTEA es variable)"
    ),
    ("mariadb", "VARBINARY"): Message("BYTEA"),
    ("mariadb", "TINYBLOB"): Message("BYTEA"),
    ("mariadb", "BLOB"): Message("BYTEA"),
    ("mariadb", "MEDIUMBLOB"): Message("BYTEA"),
    ("mariadb", "LONGBLOB"): Message("BYTEA"),
    ("mariadb", "DATE"): Message("DATE"),
    ("mariadb", "TIME"): Message("TIME"),
    ("mariadb", "DATETIME"): Message("TIMESTAMP"),
    ("mariadb", "TIMESTAMP"): Message(
        "TIMESTAMPTZ",
        warning="TIMESTAMP MariaDB (UTC internamente) mapeado a TIMESTAMPTZ; verificar comportamiento de zona horaria",
    ),
    ("mariadb", "YEAR"): Message("SMALLINT", warning="YEAR MariaDB (1901-2155) mapeado a SMALLINT"),
    ("mariadb", "JSON"): Message(
        "JSONB",
        warning="JSON mapeado a JSONB (indexable, binario); usar JSON si se requiere preservar orden de claves",
        proposals=("JSONB", "JSON"),
    ),
    ("mariadb", "ENUM"): Message(
        "TEXT",
        warning="ENUM mapeado a TEXT; considerar CREATE TYPE ... AS ENUM (...) para restricción de dominio",
        severity="WARNING",
        proposals=("TEXT", "CREATE TYPE name AS ENUM (...)"),
        ddl_comment="-- AVISO: ENUM → TEXT; considerar CREATE TYPE AS ENUM para restricción de dominio",
        requires_ddl_comment=True,
    ),
    ("mariadb", "SET"): Message(
        "TEXT",
        warning="SET mapeado a TEXT; considerar TEXT[] para múltiples valores en PostgreSQL",
        severity="WARNING",
        proposals=("TEXT", "TEXT[]"),
        ddl_comment="-- AVISO: SET → TEXT; considerar TEXT[] para semántica de múltiples valores",
        requires_ddl_comment=True,
    ),
    ("mariadb", "UUID"): Message("UUID"),
    ("mariadb", "GEOMETRY"): Message(
        "GEOMETRY",
        warning="GEOMETRY mapeado a GEOMETRY; requiere extensión PostGIS (CREATE EXTENSION postgis)",
        severity="WARNING",
        ddl_comment="-- AVISO: GEOMETRY → GEOMETRY PostGIS; requiere CREATE EXTENSION postgis",
        requires_ddl_comment=True,
    ),
    ("mariadb", "POINT"): Message(
        "POINT", warning="POINT mapeado a POINT nativo PostgreSQL; verificar compatibilidad de datos con datos MariaDB"
    ),
    ("mariadb", "LINESTRING"): Message(
        "GEOMETRY",
        warning="LINESTRING mapeado a GEOMETRY PostGIS; requiere CREATE EXTENSION postgis",
        severity="WARNING",
        ddl_comment="-- AVISO: LINESTRING → GEOMETRY PostGIS; requiere extensión PostGIS",
        requires_ddl_comment=True,
    ),
    ("mariadb", "POLYGON"): Message(
        "POLYGON", warning="POLYGON mapeado a POLYGON nativo PostgreSQL; verificar compatibilidad de datos"
    ),
    # ── sqlserver ──
    ("sqlserver", "INT"): Message("INTEGER"),
    ("sqlserver", "BIGINT"): Message("BIGINT"),
    ("sqlserver", "SMALLINT"): Message("SMALLINT"),
    ("sqlserver", "TINYINT"): Message(
        "SMALLINT", warning="TINYINT SQL Server (0..255 unsigned) mapeado a SMALLINT PostgreSQL; rango ampliado"
    ),
    ("sqlserver", "BIT"): Message("BOOLEAN", warning="BIT SQL Server (0/1/NULL) mapeado a BOOLEAN PostgreSQL"),
    ("sqlserver", "DECIMAL"): Message("NUMERIC"),
    ("sqlserver", "NUMERIC"): Message("NUMERIC"),
    ("sqlserver", "FLOAT"): Message(
        "DOUBLE PRECISION", warning="FLOAT SQL Server (IEEE 754 double) mapeado a DOUBLE PRECISION PostgreSQL"
    ),
    ("sqlserver", "REAL"): Message("REAL", warning="REAL SQL Server (IEEE 754 single) mapeado a REAL PostgreSQL"),
    ("sqlserver", "MONEY"): Message(
        "NUMERIC(19,4)",
        warning="MONEY SQL Server mapeado a NUMERIC(19,4) PostgreSQL; considerar tipo MONEY nativo de PG",
        proposals=("NUMERIC(19,4)", "MONEY -- tipo nativo PostgreSQL"),
    ),
    ("sqlserver", "SMALLMONEY"): Message(
        "NUMERIC(10,4)", warning="SMALLMONEY SQL Server mapeado a NUMERIC(10,4) PostgreSQL"
    ),
    ("sqlserver", "CHAR"): Message("CHAR"),
    ("sqlserver", "VARCHAR"): Message("VARCHAR"),
    ("sqlserver", "NCHAR"): Message(
        "CHAR", warning="NCHAR SQL Server (Unicode) mapeado a CHAR PostgreSQL (Unicode-native)"
    ),
    ("sqlserver", "NVARCHAR"): Message(
        "VARCHAR", warning="NVARCHAR SQL Server (Unicode) mapeado a VARCHAR PostgreSQL (Unicode-native)"
    ),
    ("sqlserver", "TEXT"): Message(
        "TEXT",
        warning="TEXT SQL Server (obsoleto desde 2005) mapeado a TEXT PostgreSQL",
        severity="WARNING",
        ddl_comment="-- AVISO: TEXT SQL Server obsoleto → TEXT PostgreSQL",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "NTEXT"): Message(
        "TEXT",
        warning="NTEXT SQL Server (obsoleto desde 2005) mapeado a TEXT PostgreSQL",
        severity="WARNING",
        ddl_comment="-- AVISO: NTEXT SQL Server obsoleto → TEXT PostgreSQL",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "DATE"): Message("DATE"),
    ("sqlserver", "TIME"): Message("TIME"),
    ("sqlserver", "DATETIME"): Message(
        "TIMESTAMP", warning="DATETIME SQL Server mapeado a TIMESTAMP PostgreSQL (sin zona horaria)"
    ),
    ("sqlserver", "DATETIME2"): Message(
        "TIMESTAMP(6)",
        warning="DATETIME2 SQL Server (hasta 7 fracciones de segundo) mapeado a TIMESTAMP(6) PostgreSQL; última fracción truncada",
    ),
    ("sqlserver", "SMALLDATETIME"): Message(
        "TIMESTAMP", warning="SMALLDATETIME SQL Server (precisión minutos) mapeado a TIMESTAMP PostgreSQL"
    ),
    ("sqlserver", "DATETIMEOFFSET"): Message(
        "TIMESTAMPTZ", warning="DATETIMEOFFSET SQL Server mapeado a TIMESTAMPTZ PostgreSQL; verificar comportamiento TZ"
    ),
    ("sqlserver", "BINARY"): Message(
        "BYTEA", warning="BINARY SQL Server (longitud fija) mapeado a BYTEA PostgreSQL (variable)"
    ),
    ("sqlserver", "VARBINARY"): Message("BYTEA"),
    ("sqlserver", "ROWVERSION"): Message(
        "BYTEA",
        warning="rowversion de SQL Server → BYTEA: se copian los 8 bytes, pero el destino no los actualiza solo",
    ),
    ("sqlserver", "TIMESTAMP"): Message(
        "BYTEA",
        warning="rowversion de SQL Server → BYTEA: se copian los 8 bytes, pero el destino no los actualiza solo",
    ),
    ("sqlserver", "IMAGE"): Message(
        "BYTEA",
        warning="IMAGE SQL Server (obsoleto desde 2005) mapeado a BYTEA PostgreSQL",
        severity="WARNING",
        ddl_comment="-- AVISO: IMAGE SQL Server obsoleto → BYTEA PostgreSQL",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "UNIQUEIDENTIFIER"): Message(
        "UUID", warning="UNIQUEIDENTIFIER SQL Server mapeado a UUID PostgreSQL (tipo nativo)"
    ),
    ("sqlserver", "XML"): Message(
        "XML", warning="XML SQL Server mapeado a XML PostgreSQL (tipo nativo); verificar compatibilidad de contenido"
    ),
    ("sqlserver", "GEOGRAPHY"): Message(
        "GEOMETRY",
        warning="GEOGRAPHY SQL Server (coordenadas esféricas) mapeado a GEOMETRY PostGIS; requiere CREATE EXTENSION postgis y conversión de datos",
        severity="ERROR",
        ddl_comment="-- AVISO: GEOGRAPHY SS → GEOMETRY PostGIS; requiere extensión PostGIS y conversión de datos",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "GEOMETRY"): Message(
        "GEOMETRY",
        warning="GEOMETRY SQL Server mapeado a GEOMETRY PostGIS; requiere CREATE EXTENSION postgis; verificar compatibilidad de datos espaciales",
        severity="WARNING",
        ddl_comment="-- AVISO: GEOMETRY SS → GEOMETRY PostGIS; requiere CREATE EXTENSION postgis",
        requires_ddl_comment=True,
    ),
}

__all__: list[str] = ["MESSAGES"]
