"""Textos de v1 hacia oracle: aviso, nivel, alternativas y comentario DDL por (familia origen, tipo origen).

Generado una vez (R-3 de TY-11, D-2) desde los mapas ``type_map_*_to_oracle`` con
``.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py``. Desde entonces son datos de v2: se editan aquí.
Las claves son también los tipos origen que el destino conoce; uno que no está es desconocido.
"""

from __future__ import annotations

from ._common import Message

MESSAGES: dict[tuple[str, str], Message] = {
    # ── mariadb ──
    ("mariadb", "TINYINT"): Message("NUMBER(3,0)"),
    ("mariadb", "BOOL"): Message(
        "NUMBER(1,0)", warning="BOOL mapeado a NUMBER(1,0); Oracle < 23c no tiene tipo BOOLEAN nativo"
    ),
    ("mariadb", "BOOLEAN"): Message(
        "NUMBER(1,0)", warning="BOOLEAN mapeado a NUMBER(1,0); Oracle < 23c no tiene tipo BOOLEAN nativo"
    ),
    ("mariadb", "SMALLINT"): Message("NUMBER(5,0)"),
    ("mariadb", "MEDIUMINT"): Message("NUMBER(7,0)"),
    ("mariadb", "INT"): Message("NUMBER(10,0)"),
    ("mariadb", "INTEGER"): Message("NUMBER(10,0)"),
    ("mariadb", "BIGINT"): Message("NUMBER(19,0)"),
    ("mariadb", "DECIMAL"): Message("NUMBER"),
    ("mariadb", "NUMERIC"): Message("NUMBER"),
    ("mariadb", "FLOAT"): Message(
        "BINARY_FLOAT",
        warning="FLOAT mapeado a BINARY_FLOAT (IEEE 754 single ~7 dígitos); posible diferencia de precisión",
    ),
    ("mariadb", "DOUBLE"): Message("BINARY_DOUBLE", warning="DOUBLE mapeado a BINARY_DOUBLE (IEEE 754 double)"),
    ("mariadb", "DOUBLE PRECISION"): Message("BINARY_DOUBLE"),
    ("mariadb", "REAL"): Message("BINARY_DOUBLE"),
    ("mariadb", "BIT"): Message(
        "RAW",
        warning="BIT mapeado a RAW en Oracle; BIT(1) puede preferirse como NUMBER(1,0)",
        severity="WARNING",
        proposals=("RAW(n_bytes)", "NUMBER(1,0) para BIT(1)"),
        ddl_comment="-- AVISO: BIT → RAW; revisar si BIT(1) se prefiere como NUMBER(1,0)",
        requires_ddl_comment=True,
    ),
    ("mariadb", "CHAR"): Message("CHAR"),
    ("mariadb", "VARCHAR"): Message("VARCHAR2"),
    ("mariadb", "TINYTEXT"): Message("VARCHAR2", warning="TINYTEXT mapeado a VARCHAR2(255)"),
    ("mariadb", "TEXT"): Message("CLOB", warning="TEXT mapeado a CLOB en Oracle"),
    ("mariadb", "MEDIUMTEXT"): Message("CLOB"),
    ("mariadb", "LONGTEXT"): Message("CLOB"),
    ("mariadb", "BINARY"): Message("RAW"),
    ("mariadb", "VARBINARY"): Message(
        "RAW",
        warning="VARBINARY mapeado a RAW; Oracle RAW tiene límite de 2000 bytes — usar BLOB si n>2000",
        severity="WARNING",
        proposals=("RAW(n) si n<=2000", "BLOB si n>2000"),
        ddl_comment="-- AVISO: VARBINARY → RAW (máx 2000 bytes Oracle); usar BLOB si n>2000",
        requires_ddl_comment=True,
    ),
    ("mariadb", "TINYBLOB"): Message("RAW(255)"),
    ("mariadb", "BLOB"): Message("BLOB"),
    ("mariadb", "MEDIUMBLOB"): Message("BLOB"),
    ("mariadb", "LONGBLOB"): Message("BLOB"),
    ("mariadb", "DATE"): Message(
        "DATE", warning="DATE MariaDB (solo fecha) → DATE Oracle (incluye hora); hora será 00:00:00"
    ),
    ("mariadb", "TIME"): Message(
        "VARCHAR2(15)",
        warning="TIME sin equivalente directo en Oracle; mapeado a VARCHAR2(15) (propuesta A)",
        severity="WARNING",
        proposals=("VARCHAR2(15)", "INTERVAL DAY TO SECOND"),
        ddl_comment="-- AVISO: TIME → VARCHAR2(15) [A] | INTERVAL DAY TO SECOND [B]",
        requires_ddl_comment=True,
    ),
    ("mariadb", "DATETIME"): Message(
        "DATE",
        warning="DATETIME mapeado a DATE Oracle; DATETIME(n) con fracciones de segundo, a TIMESTAMP(n) (hasta 5.10.0, DATE: las perdía)",
    ),
    ("mariadb", "TIMESTAMP"): Message(
        "TIMESTAMP",
        warning="TIMESTAMP MariaDB (UTC internamente) → TIMESTAMP Oracle (sin zona); revisar comportamiento TZ",
        severity="WARNING",
        ddl_comment="-- AVISO: TIMESTAMP MariaDB → TIMESTAMP Oracle; zona horaria no preservada",
        requires_ddl_comment=True,
    ),
    ("mariadb", "YEAR"): Message("NUMBER(4,0)", warning="YEAR MariaDB (1901-2155) mapeado a NUMBER(4,0)"),
    ("mariadb", "JSON"): Message(
        "CLOB",
        warning="JSON mapeado a CLOB; Oracle 21c+ soporta tipo JSON nativo (propuesta B)",
        severity="WARNING",
        proposals=("CLOB", "JSON -- Oracle 21c+"),
        ddl_comment="-- AVISO: JSON → CLOB [A] | JSON Oracle 21c+ [B]",
        requires_ddl_comment=True,
    ),
    ("mariadb", "ENUM"): Message(
        "VARCHAR2",
        warning="ENUM mapeado a VARCHAR2(255); añadir CHECK constraint manualmente para restricción de dominio",
        severity="WARNING",
        proposals=("VARCHAR2(255)", "CHECK (col IN ('v1','v2',...))"),
        ddl_comment="-- AVISO: ENUM → VARCHAR2(255); añadir CHECK constraint para restricción de dominio",
        requires_ddl_comment=True,
    ),
    ("mariadb", "SET"): Message(
        "VARCHAR2",
        warning="SET (múltiples valores) mapeado a VARCHAR2(255); semántica de conjunto no preservada",
        severity="WARNING",
        proposals=("VARCHAR2(255)", "CLOB -- si valores muy largos"),
        ddl_comment="-- AVISO: SET → VARCHAR2(255); semántica de conjunto no preservada",
        requires_ddl_comment=True,
    ),
    ("mariadb", "UUID"): Message(
        "CHAR(36)",
        warning="UUID MariaDB mapeado a CHAR(36) Oracle (formato 8-4-4-4-12); RAW(16) es alternativa compacta",
        proposals=("CHAR(36)", "RAW(16)"),
    ),
    ("mariadb", "GEOMETRY"): Message(
        "CLOB",
        warning="GEOMETRY sin equivalente directo; mapeado a CLOB. Oracle usa SDO_GEOMETRY (Oracle Spatial)",
        severity="ERROR",
        proposals=("CLOB", "SDO_GEOMETRY -- Oracle Spatial"),
        ddl_comment="-- AVISO: GEOMETRY → CLOB [A] | SDO_GEOMETRY Oracle Spatial [B]; requiere revisión",
        requires_ddl_comment=True,
    ),
    ("mariadb", "POINT"): Message(
        "CLOB",
        warning="POINT sin equivalente directo; mapeado a CLOB",
        severity="ERROR",
        ddl_comment="-- AVISO: POINT → CLOB; requiere revisión manual",
        requires_ddl_comment=True,
    ),
    ("mariadb", "LINESTRING"): Message(
        "CLOB",
        warning="LINESTRING sin equivalente directo; mapeado a CLOB",
        severity="ERROR",
        ddl_comment="-- AVISO: LINESTRING → CLOB; requiere revisión manual",
        requires_ddl_comment=True,
    ),
    ("mariadb", "POLYGON"): Message(
        "CLOB",
        warning="POLYGON sin equivalente directo; mapeado a CLOB",
        severity="ERROR",
        ddl_comment="-- AVISO: POLYGON → CLOB; requiere revisión manual",
        requires_ddl_comment=True,
    ),
    # ── sqlserver ──
    ("sqlserver", "INT"): Message("NUMBER(10,0)"),
    ("sqlserver", "BIGINT"): Message("NUMBER(19,0)"),
    ("sqlserver", "SMALLINT"): Message("NUMBER(5,0)"),
    ("sqlserver", "TINYINT"): Message(
        "NUMBER(3,0)", warning="TINYINT SQL Server (0..255 unsigned) mapeado a NUMBER(3,0) Oracle; rango ampliado"
    ),
    ("sqlserver", "BIT"): Message(
        "NUMBER(1,0)",
        warning="BIT SQL Server (0/1/NULL) mapeado a NUMBER(1,0); Oracle < 23c no tiene tipo BOOLEAN nativo",
    ),
    ("sqlserver", "DECIMAL"): Message("NUMBER"),
    ("sqlserver", "NUMERIC"): Message("NUMBER"),
    ("sqlserver", "FLOAT"): Message(
        "BINARY_DOUBLE", warning="FLOAT SQL Server (IEEE 754 double) mapeado a BINARY_DOUBLE Oracle"
    ),
    ("sqlserver", "REAL"): Message(
        "BINARY_FLOAT", warning="REAL SQL Server (IEEE 754 single ~7 dígitos) mapeado a BINARY_FLOAT Oracle"
    ),
    ("sqlserver", "MONEY"): Message(
        "NUMBER(19,4)", warning="MONEY SQL Server mapeado a NUMBER(19,4); precisión monetaria preservada"
    ),
    ("sqlserver", "SMALLMONEY"): Message("NUMBER(10,4)", warning="SMALLMONEY SQL Server mapeado a NUMBER(10,4)"),
    ("sqlserver", "CHAR"): Message("CHAR"),
    ("sqlserver", "VARCHAR"): Message("VARCHAR2"),
    ("sqlserver", "NCHAR"): Message(
        "NCHAR", warning="NCHAR SQL Server (Unicode) mapeado a NCHAR Oracle; verificar juego de caracteres NLS"
    ),
    ("sqlserver", "NVARCHAR"): Message(
        "NVARCHAR2",
        warning="NVARCHAR SQL Server (Unicode) mapeado a NVARCHAR2 Oracle; verificar juego de caracteres NLS",
    ),
    ("sqlserver", "TEXT"): Message(
        "CLOB",
        warning="TEXT SQL Server (obsoleto desde 2005) mapeado a CLOB Oracle",
        severity="WARNING",
        ddl_comment="-- AVISO: TEXT SQL Server obsoleto → CLOB Oracle; considerar VARCHAR2 si datos < 4000 chars",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "NTEXT"): Message(
        "NCLOB",
        warning="NTEXT SQL Server (obsoleto desde 2005) mapeado a NCLOB Oracle",
        severity="WARNING",
        ddl_comment="-- AVISO: NTEXT SQL Server obsoleto → NCLOB Oracle",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "DATE"): Message(
        "DATE", warning="DATE SQL Server (solo fecha) → DATE Oracle (incluye hora); hora será 00:00:00"
    ),
    ("sqlserver", "TIME"): Message(
        "VARCHAR2(15)",
        warning="TIME SQL Server sin equivalente directo en Oracle; mapeado a VARCHAR2(15)",
        severity="WARNING",
        proposals=("VARCHAR2(15)", "INTERVAL DAY TO SECOND"),
        ddl_comment="-- AVISO: TIME → VARCHAR2(15) [A] | INTERVAL DAY TO SECOND [B]",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "DATETIME"): Message(
        "TIMESTAMP(3)",
        warning="DATETIME SQL Server mapeado a TIMESTAMP(3) Oracle (conserva los milisegundos; hasta 5.10.0, DATE); DATE con type_overrides",
    ),
    ("sqlserver", "DATETIME2"): Message(
        "TIMESTAMP",
        warning="DATETIME2 SQL Server mapeado a TIMESTAMP Oracle con las mismas fracciones (hasta 7; Oracle admite 9)",
    ),
    ("sqlserver", "SMALLDATETIME"): Message(
        "DATE", warning="SMALLDATETIME SQL Server (minutos) mapeado a DATE Oracle; segundos siempre 00"
    ),
    ("sqlserver", "DATETIMEOFFSET"): Message(
        "TIMESTAMP WITH TIME ZONE",
        warning="DATETIMEOFFSET SQL Server mapeado a TIMESTAMP WITH TIME ZONE Oracle; verificar comportamiento TZ",
        severity="WARNING",
        ddl_comment="-- AVISO: DATETIMEOFFSET → TIMESTAMP WITH TIME ZONE; verificar preservación de offset",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "BINARY"): Message("RAW"),
    ("sqlserver", "ROWVERSION"): Message(
        "RAW(8)",
        warning="rowversion de SQL Server → RAW(8): se copian los 8 bytes, pero el destino no los actualiza solo",
    ),
    ("sqlserver", "TIMESTAMP"): Message(
        "RAW(8)",
        warning="rowversion de SQL Server → RAW(8): se copian los 8 bytes, pero el destino no los actualiza solo",
    ),
    ("sqlserver", "VARBINARY"): Message(
        "RAW",
        warning="VARBINARY mapeado a RAW; Oracle RAW tiene límite 2000 bytes — usar BLOB si n>2000 o MAX",
        severity="WARNING",
        proposals=("RAW(n) si n<=2000", "BLOB si n>2000 o MAX"),
        ddl_comment="-- AVISO: VARBINARY → RAW (máx 2000 bytes Oracle) | BLOB si n>2000",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "IMAGE"): Message(
        "BLOB",
        warning="IMAGE SQL Server (obsoleto desde 2005) mapeado a BLOB Oracle",
        severity="WARNING",
        ddl_comment="-- AVISO: IMAGE SQL Server obsoleto → BLOB Oracle",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "UNIQUEIDENTIFIER"): Message(
        "CHAR(36)",
        warning="UNIQUEIDENTIFIER SQL Server mapeado a CHAR(36) Oracle (formato 8-4-4-4-12); RAW(16) es alternativa compacta",
        proposals=("CHAR(36)", "RAW(16)"),
    ),
    ("sqlserver", "XML"): Message(
        "CLOB",
        warning="XML SQL Server mapeado a CLOB Oracle; Oracle 12c+ soporta XMLType (propuesta B)",
        severity="WARNING",
        proposals=("CLOB", "XMLType -- Oracle 12c+"),
        ddl_comment="-- AVISO: XML → CLOB [A] | XMLType Oracle 12c+ [B]",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "GEOGRAPHY"): Message(
        "CLOB",
        warning="GEOGRAPHY SQL Server sin equivalente directo; mapeado a CLOB. Oracle usa SDO_GEOMETRY",
        severity="ERROR",
        proposals=("CLOB", "SDO_GEOMETRY -- Oracle Spatial"),
        ddl_comment="-- AVISO: GEOGRAPHY → CLOB [A] | SDO_GEOMETRY Oracle Spatial [B]; requiere revisión",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "GEOMETRY"): Message(
        "CLOB",
        warning="GEOMETRY SQL Server sin equivalente directo; mapeado a CLOB. Oracle usa SDO_GEOMETRY",
        severity="ERROR",
        proposals=("CLOB", "SDO_GEOMETRY -- Oracle Spatial"),
        ddl_comment="-- AVISO: GEOMETRY → CLOB [A] | SDO_GEOMETRY Oracle Spatial [B]; requiere revisión",
        requires_ddl_comment=True,
    ),
    # ── postgresql ──
    ("postgresql", "INTEGER"): Message("NUMBER(10,0)"),
    ("postgresql", "BIGINT"): Message("NUMBER(19,0)"),
    ("postgresql", "SMALLINT"): Message("NUMBER(5,0)"),
    ("postgresql", "NUMERIC"): Message("NUMBER"),
    ("postgresql", "DECIMAL"): Message("NUMBER"),
    ("postgresql", "REAL"): Message(
        "BINARY_FLOAT", warning="REAL PostgreSQL (IEEE 754 single ~7 dígitos) mapeado a BINARY_FLOAT Oracle"
    ),
    ("postgresql", "DOUBLE PRECISION"): Message(
        "BINARY_DOUBLE", warning="DOUBLE PRECISION PostgreSQL (IEEE 754 double) mapeado a BINARY_DOUBLE Oracle"
    ),
    ("postgresql", "MONEY"): Message(
        "NUMBER(19,4)",
        warning="MONEY PostgreSQL mapeado a NUMBER(19,4); el símbolo de moneda se pierde",
        severity="WARNING",
        ddl_comment="-- AVISO: MONEY PostgreSQL → NUMBER(19,4); verificar formato de salida",
        requires_ddl_comment=True,
    ),
    ("postgresql", "CHARACTER VARYING"): Message("VARCHAR2"),
    ("postgresql", "CHARACTER"): Message("CHAR"),
    ("postgresql", "TEXT"): Message(
        "CLOB",
        warning="TEXT PostgreSQL (sin límite) mapeado a CLOB Oracle; considerar VARCHAR2 si datos < 4000 chars",
        ddl_comment="-- AVISO: TEXT → CLOB Oracle; considerar VARCHAR2 si datos < 4000 chars",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BOOLEAN"): Message(
        "NUMBER(1,0)",
        warning="BOOLEAN PostgreSQL (true/false/NULL) mapeado a NUMBER(1,0); Oracle < 23c no tiene tipo BOOLEAN nativo",
        proposals=("NUMBER(1,0)", "CHAR(1) -- '1'/'0'"),
    ),
    ("postgresql", "DATE"): Message(
        "DATE", warning="DATE PostgreSQL (solo fecha) → DATE Oracle (incluye hora); hora será 00:00:00"
    ),
    ("postgresql", "TIME WITHOUT TIME ZONE"): Message(
        "VARCHAR2(15)",
        warning="TIME WITHOUT TIME ZONE PostgreSQL sin equivalente directo en Oracle; mapeado a VARCHAR2(15)",
        severity="WARNING",
        proposals=("VARCHAR2(15)", "INTERVAL DAY TO SECOND"),
        ddl_comment="-- AVISO: TIME → VARCHAR2(15) [A] | INTERVAL DAY TO SECOND [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TIME WITH TIME ZONE"): Message(
        "VARCHAR2(21)",
        warning="TIME WITH TIME ZONE PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(21)",
        severity="WARNING",
        ddl_comment="-- AVISO: TIMETZ → VARCHAR2(21); verificar formato HH:MM:SS+HH:MM",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TIMESTAMP WITHOUT TIME ZONE"): Message("TIMESTAMP"),
    ("postgresql", "TIMESTAMP WITH TIME ZONE"): Message(
        "TIMESTAMP WITH TIME ZONE",
        warning="TIMESTAMP WITH TIME ZONE PostgreSQL mapeado a TIMESTAMP WITH TIME ZONE Oracle; verificar comportamiento TZ",
    ),
    ("postgresql", "INTERVAL"): Message(
        "INTERVAL DAY TO SECOND",
        warning="INTERVAL PostgreSQL (año-mes y día-hora) mapeado a INTERVAL DAY TO SECOND Oracle; intervalos año-mes (YEAR TO MONTH) requieren revisión manual",
        severity="WARNING",
        proposals=("INTERVAL DAY TO SECOND", "INTERVAL YEAR TO MONTH"),
        ddl_comment="-- AVISO: INTERVAL PG → INTERVAL DAY TO SECOND [A] | YEAR TO MONTH [B]; revisar semántica",
        requires_ddl_comment=True,
    ),
    ("postgresql", "UUID"): Message(
        "CHAR(36)",
        warning="UUID PostgreSQL mapeado a CHAR(36) Oracle (formato 8-4-4-4-12); RAW(16) es alternativa compacta",
        proposals=("CHAR(36)", "RAW(16)"),
    ),
    ("postgresql", "JSON"): Message(
        "CLOB",
        warning="JSON PostgreSQL mapeado a CLOB Oracle; Oracle 21c soporta tipo JSON nativo (propuesta B)",
        severity="WARNING",
        proposals=("CLOB", "JSON -- Oracle 21c+"),
        ddl_comment="-- AVISO: JSON → CLOB [A] | JSON nativo Oracle 21c+ [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "JSONB"): Message(
        "CLOB",
        warning="JSONB PostgreSQL (JSON binario) mapeado a CLOB Oracle; Oracle 21c soporta JSON nativo",
        severity="WARNING",
        proposals=("CLOB", "JSON -- Oracle 21c+"),
        ddl_comment="-- AVISO: JSONB → CLOB [A] | JSON nativo Oracle 21c+ [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BYTEA"): Message("BLOB"),
    ("postgresql", "XML"): Message(
        "CLOB",
        warning="XML PostgreSQL mapeado a CLOB Oracle; Oracle 12c+ soporta XMLType (propuesta B)",
        severity="WARNING",
        proposals=("CLOB", "XMLType -- Oracle 12c+"),
        ddl_comment="-- AVISO: XML → CLOB [A] | XMLType Oracle 12c+ [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "INET"): Message(
        "VARCHAR2(45)",
        warning="INET PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(45) (IPv6 máx 39+prefijo)",
        severity="WARNING",
        ddl_comment="-- AVISO: INET → VARCHAR2(45); sin validación de formato en Oracle",
        requires_ddl_comment=True,
    ),
    ("postgresql", "CIDR"): Message(
        "VARCHAR2(45)",
        warning="CIDR PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(45)",
        severity="WARNING",
        ddl_comment="-- AVISO: CIDR → VARCHAR2(45); sin validación de rango en Oracle",
        requires_ddl_comment=True,
    ),
    ("postgresql", "MACADDR"): Message(
        "VARCHAR2(17)",
        warning="MACADDR PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(17) (AA:BB:CC:DD:EE:FF)",
        severity="WARNING",
        ddl_comment="-- AVISO: MACADDR → VARCHAR2(17)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "MACADDR8"): Message(
        "VARCHAR2(23)",
        warning="MACADDR8 PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(23)",
        severity="WARNING",
        ddl_comment="-- AVISO: MACADDR8 → VARCHAR2(23)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BIT"): Message(
        "CHAR",
        warning="BIT(n) PostgreSQL (cadena de bits) mapeado a CHAR(n) Oracle; almacena representación '0'/'1'",
        severity="WARNING",
        ddl_comment="-- AVISO: BIT(n) → CHAR(n); almacena representación textual de bits",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BIT VARYING"): Message(
        "VARCHAR2",
        warning="BIT VARYING PostgreSQL mapeado a VARCHAR2(n) Oracle; almacena representación textual",
        severity="WARNING",
        ddl_comment="-- AVISO: BIT VARYING → VARCHAR2(n); representación textual de bits",
        requires_ddl_comment=True,
    ),
    ("postgresql", "OID"): Message(
        "NUMBER(10,0)",
        warning="OID PostgreSQL (object identifier interno) mapeado a NUMBER(10,0); verificar uso",
        severity="WARNING",
        ddl_comment="-- AVISO: OID → NUMBER(10,0); OID es identificador interno de PostgreSQL",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TSVECTOR"): Message(
        "CLOB",
        warning="TSVECTOR PostgreSQL sin equivalente en Oracle; mapeado a CLOB — revisar implementación de búsqueda",
        severity="ERROR",
        ddl_comment="-- ERROR: TSVECTOR → CLOB; implementar full-text search Oracle Text manualmente",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TSQUERY"): Message(
        "CLOB",
        warning="TSQUERY PostgreSQL sin equivalente en Oracle; mapeado a CLOB — revisar implementación de búsqueda",
        severity="ERROR",
        ddl_comment="-- ERROR: TSQUERY → CLOB; revisar implementación de búsqueda",
        requires_ddl_comment=True,
    ),
    ("postgresql", "POINT"): Message(
        "VARCHAR2(100)",
        warning="POINT PostgreSQL sin equivalente directo en Oracle; mapeado a VARCHAR2(100). Oracle usa SDO_GEOMETRY",
        severity="ERROR",
        proposals=("VARCHAR2(100)", "SDO_GEOMETRY -- Oracle Spatial"),
        ddl_comment="-- ERROR: POINT → VARCHAR2(100) [A] | SDO_GEOMETRY Oracle Spatial [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "LINE"): Message(
        "VARCHAR2(100)",
        warning="LINE PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: LINE → VARCHAR2(100); revisar con Oracle Spatial",
        requires_ddl_comment=True,
    ),
    ("postgresql", "LSEG"): Message(
        "VARCHAR2(100)",
        warning="LSEG PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: LSEG → VARCHAR2(100)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BOX"): Message(
        "VARCHAR2(100)",
        warning="BOX PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: BOX → VARCHAR2(100)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "PATH"): Message(
        "VARCHAR2(200)",
        warning="PATH PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(200)",
        severity="ERROR",
        ddl_comment="-- ERROR: PATH → VARCHAR2(200)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "POLYGON"): Message(
        "VARCHAR2(200)",
        warning="POLYGON PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(200)",
        severity="ERROR",
        ddl_comment="-- ERROR: POLYGON → VARCHAR2(200)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "CIRCLE"): Message(
        "VARCHAR2(100)",
        warning="CIRCLE PostgreSQL sin equivalente en Oracle; mapeado a VARCHAR2(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: CIRCLE → VARCHAR2(100)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "ARRAY"): Message(
        "CLOB",
        warning="Tipo ARRAY PostgreSQL sin equivalente en Oracle; mapeado a CLOB — revisar estructura",
        severity="ERROR",
        ddl_comment="-- ERROR: ARRAY → CLOB; normalizar en tablas separadas (1FN)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "USER-DEFINED"): Message(
        "CLOB",
        warning="Tipo USER-DEFINED (enum/composite) PostgreSQL sin equivalente en Oracle; mapeado a CLOB",
        severity="ERROR",
        ddl_comment="-- ERROR: USER-DEFINED → CLOB; revisar tipo personalizado",
        requires_ddl_comment=True,
    ),
}

__all__: list[str] = ["MESSAGES"]
