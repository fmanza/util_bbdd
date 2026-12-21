"""Textos de v1 hacia mariadb: aviso, nivel, alternativas y comentario DDL por (familia origen, tipo origen).

Generado una vez (R-3 de TY-11, D-2) desde los mapas ``type_map_*_to_mariadb`` con
``.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py``. Desde entonces son datos de v2: se editan aquí.
Las claves son también los tipos origen que el destino conoce; uno que no está es desconocido.
"""

from __future__ import annotations

from ._common import Message

MESSAGES: dict[tuple[str, str], Message] = {
    # ── oracle ──
    ("oracle", "VARCHAR2"): Message("VARCHAR"),
    ("oracle", "VARCHAR"): Message("VARCHAR"),
    ("oracle", "NVARCHAR2"): Message("VARCHAR", warning="NVARCHAR2 mapeado a VARCHAR CHARACTER SET utf8mb4"),
    ("oracle", "CHAR"): Message("CHAR"),
    ("oracle", "NCHAR"): Message("CHAR"),
    ("oracle", "INTEGER"): Message("INT"),
    ("oracle", "INT"): Message("INT"),
    ("oracle", "SMALLINT"): Message("SMALLINT"),
    ("oracle", "NUMBER"): Message(
        "DOUBLE",
        warning="NUMBER sin precisión explícita mapeado a DOUBLE",
        severity="WARNING",
        ddl_comment="-- AVISO: NUMBER sin precisión → DOUBLE (pérdida de exactitud posible)",
        requires_ddl_comment=True,
    ),
    ("oracle", "NUMERIC"): Message("DECIMAL"),
    ("oracle", "DECIMAL"): Message("DECIMAL"),
    ("oracle", "FLOAT"): Message("DOUBLE"),
    ("oracle", "REAL"): Message("DOUBLE"),
    ("oracle", "DOUBLE PRECISION"): Message("DOUBLE"),
    ("oracle", "BINARY_FLOAT"): Message(
        "FLOAT", warning="BINARY_FLOAT (24 bits IEEE) mapeado a FLOAT; posible diferencia de precisión extrema"
    ),
    ("oracle", "BINARY_DOUBLE"): Message("DOUBLE"),
    ("oracle", "DATE"): Message(
        "DATETIME",
        warning="DATE Oracle incluye componente horario; mapeado a DATETIME en MariaDB",
        severity="WARNING",
        ddl_comment="-- AVISO: DATE Oracle contiene hora; usar DATETIME en MariaDB",
        requires_ddl_comment=True,
    ),
    ("oracle", "TIMESTAMP"): Message("DATETIME"),
    ("oracle", "TIMESTAMP WITH TIME ZONE"): Message(
        "DATETIME(6)",
        warning="TIMESTAMP WITH TIME ZONE: MariaDB no tiene tipo TZ nativo; información de zona perdida",
        severity="WARNING",
        proposals=("DATETIME(6)", "VARCHAR(35) -- guardar como ISO8601"),
        ddl_comment="-- AVISO: TIMESTAMP WITH TIME ZONE → DATETIME; zona horaria no preservada",
        requires_ddl_comment=True,
    ),
    ("oracle", "TIMESTAMP WITH LOCAL TIME ZONE"): Message(
        "DATETIME(6)",
        warning="TIMESTAMP WITH LOCAL TIME ZONE convertido a DATETIME; zona horaria no preservada",
        severity="WARNING",
        ddl_comment="-- AVISO: TIMESTAMP WITH LOCAL TIME ZONE → DATETIME; zona horaria perdida",
        requires_ddl_comment=True,
    ),
    ("oracle", "INTERVAL YEAR TO MONTH"): Message(
        "VARCHAR(30)",
        warning="INTERVAL YEAR TO MONTH sin equivalente en MariaDB; mapeado a VARCHAR(30) (propuesta A)",
        severity="WARNING",
        proposals=("VARCHAR(30)", "INT -- meses totales"),
        ddl_comment="-- AVISO: INTERVAL YEAR TO MONTH → VARCHAR(30) [A] | INT meses [B]",
        requires_ddl_comment=True,
    ),
    ("oracle", "INTERVAL DAY TO SECOND"): Message(
        "BIGINT",
        warning="INTERVAL DAY TO SECOND sin equivalente en MariaDB; mapeado a BIGINT (microsegundos, propuesta A)",
        severity="WARNING",
        proposals=("BIGINT -- microsegundos", "VARCHAR(30)"),
        ddl_comment="-- AVISO: INTERVAL DAY TO SECOND → BIGINT µs [A] | VARCHAR(30) [B]",
        requires_ddl_comment=True,
    ),
    ("oracle", "CLOB"): Message("LONGTEXT"),
    ("oracle", "NCLOB"): Message("LONGTEXT"),
    ("oracle", "BLOB"): Message("LONGBLOB"),
    ("oracle", "LONG"): Message("LONGTEXT", warning="LONG (deprecated en Oracle) mapeado a LONGTEXT"),
    ("oracle", "LONG RAW"): Message("LONGBLOB"),
    ("oracle", "RAW"): Message("VARBINARY"),
    ("oracle", "BFILE"): Message(
        "VARCHAR(512)",
        warning="BFILE sin equivalente en MariaDB; mapeado a VARCHAR(512) para ruta (propuesta A)",
        severity="WARNING",
        proposals=("VARCHAR(512) -- ruta de archivo",),
        ddl_comment="-- AVISO: BFILE → VARCHAR(512) ruta [A]; revisar lógica de aplicación",
        requires_ddl_comment=True,
    ),
    ("oracle", "XMLTYPE"): Message(
        "LONGTEXT",
        warning="XMLType sin equivalente nativo en MariaDB; mapeado a LONGTEXT; sin validación de estructura XML",
        severity="WARNING",
        ddl_comment="-- AVISO: XMLType → LONGTEXT; MariaDB no tiene tipo XML nativo",
        requires_ddl_comment=True,
    ),
    ("oracle", "ROWID"): Message(
        "",
        warning="ROWID sin equivalente semántico en MariaDB; columna omitida",
        severity="ERROR",
        ddl_comment="-- AVISO: ROWID omitido (sin equivalente en MariaDB)",
        requires_ddl_comment=True,
    ),
    ("oracle", "UROWID"): Message(
        "",
        warning="UROWID sin equivalente semántico en MariaDB; columna omitida",
        severity="ERROR",
        ddl_comment="-- AVISO: UROWID omitido (sin equivalente en MariaDB)",
        requires_ddl_comment=True,
    ),
    # ── sqlserver ──
    ("sqlserver", "INT"): Message("INT"),
    ("sqlserver", "BIGINT"): Message("BIGINT"),
    ("sqlserver", "SMALLINT"): Message("SMALLINT"),
    ("sqlserver", "TINYINT"): Message(
        "SMALLINT",
        warning="TINYINT SQL Server (0..255 unsigned) mapeado a SMALLINT MariaDB; usar TINYINT UNSIGNED en MariaDB si se desea preservar el rango exacto",
        severity="WARNING",
        proposals=("SMALLINT", "TINYINT UNSIGNED"),
        ddl_comment="-- AVISO: TINYINT SS (0-255) → SMALLINT MariaDB; considerar TINYINT UNSIGNED",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "BIT"): Message(
        "TINYINT(1)", warning="BIT SQL Server (0/1/NULL) mapeado a TINYINT(1) MariaDB (equivalente a BOOL)"
    ),
    ("sqlserver", "DECIMAL"): Message("DECIMAL"),
    ("sqlserver", "NUMERIC"): Message("DECIMAL"),
    ("sqlserver", "FLOAT"): Message("DOUBLE", warning="FLOAT SQL Server (IEEE 754 double) mapeado a DOUBLE MariaDB"),
    ("sqlserver", "REAL"): Message("FLOAT", warning="REAL SQL Server (IEEE 754 single) mapeado a FLOAT MariaDB"),
    ("sqlserver", "MONEY"): Message("DECIMAL(19,4)", warning="MONEY SQL Server mapeado a DECIMAL(19,4) MariaDB"),
    ("sqlserver", "SMALLMONEY"): Message(
        "DECIMAL(10,4)", warning="SMALLMONEY SQL Server mapeado a DECIMAL(10,4) MariaDB"
    ),
    ("sqlserver", "CHAR"): Message("CHAR"),
    ("sqlserver", "VARCHAR"): Message("VARCHAR"),
    ("sqlserver", "NCHAR"): Message(
        "CHAR", warning="NCHAR SQL Server (Unicode) mapeado a CHAR MariaDB; usar charset utf8mb4 en la BD destino"
    ),
    ("sqlserver", "NVARCHAR"): Message(
        "VARCHAR",
        warning="NVARCHAR SQL Server (Unicode) mapeado a VARCHAR MariaDB; usar charset utf8mb4 en la BD destino",
    ),
    ("sqlserver", "TEXT"): Message(
        "LONGTEXT",
        warning="TEXT SQL Server (obsoleto desde 2005) mapeado a LONGTEXT MariaDB",
        severity="WARNING",
        ddl_comment="-- AVISO: TEXT SQL Server obsoleto → LONGTEXT MariaDB",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "NTEXT"): Message(
        "LONGTEXT",
        warning="NTEXT SQL Server (obsoleto desde 2005) mapeado a LONGTEXT MariaDB",
        severity="WARNING",
        ddl_comment="-- AVISO: NTEXT SQL Server obsoleto → LONGTEXT MariaDB",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "DATE"): Message("DATE"),
    ("sqlserver", "TIME"): Message("TIME"),
    ("sqlserver", "DATETIME"): Message("DATETIME(3)"),
    ("sqlserver", "DATETIME2"): Message(
        "DATETIME(6)",
        warning="DATETIME2 SQL Server (hasta 7 fracciones) mapeado a DATETIME(6) MariaDB; última fracción truncada",
    ),
    ("sqlserver", "SMALLDATETIME"): Message(
        "DATETIME", warning="SMALLDATETIME SQL Server (precisión minutos) mapeado a DATETIME MariaDB"
    ),
    ("sqlserver", "DATETIMEOFFSET"): Message(
        "VARCHAR(35)",
        warning="DATETIMEOFFSET SQL Server (con offset TZ) mapeado a VARCHAR(35) MariaDB; MariaDB no tiene tipo datetime con zona horaria nativo",
        severity="WARNING",
        proposals=("VARCHAR(35)", "DATETIME -- si se descarta el offset"),
        ddl_comment="-- AVISO: DATETIMEOFFSET → VARCHAR(35) MariaDB; zona horaria no preservada semánticamente",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "BINARY"): Message("BINARY"),
    ("sqlserver", "ROWVERSION"): Message(
        "BINARY(8)",
        warning="rowversion de SQL Server → BINARY(8): se copian los 8 bytes, pero el destino no los actualiza solo",
    ),
    ("sqlserver", "TIMESTAMP"): Message(
        "BINARY(8)",
        warning="rowversion de SQL Server → BINARY(8): se copian los 8 bytes, pero el destino no los actualiza solo",
    ),
    ("sqlserver", "VARBINARY"): Message("VARBINARY"),
    ("sqlserver", "IMAGE"): Message(
        "LONGBLOB",
        warning="IMAGE SQL Server (obsoleto desde 2005) mapeado a LONGBLOB MariaDB",
        severity="WARNING",
        ddl_comment="-- AVISO: IMAGE SQL Server obsoleto → LONGBLOB MariaDB",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "UNIQUEIDENTIFIER"): Message(
        "CHAR(36)", warning="UNIQUEIDENTIFIER SQL Server mapeado a CHAR(36) MariaDB (formato 8-4-4-4-12)"
    ),
    ("sqlserver", "XML"): Message(
        "LONGTEXT",
        warning="XML SQL Server mapeado a LONGTEXT MariaDB; sin validación de esquema XML",
        severity="WARNING",
        ddl_comment="-- AVISO: XML → LONGTEXT MariaDB; sin validación XSD",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "GEOGRAPHY"): Message(
        "GEOMETRY",
        warning="GEOGRAPHY SQL Server (coordenadas esféricas) mapeado a GEOMETRY MariaDB; formato de datos puede requerir conversión",
        severity="ERROR",
        ddl_comment="-- AVISO: GEOGRAPHY SS → GEOMETRY MariaDB; formato de datos distinto; revisar manualmente",
        requires_ddl_comment=True,
    ),
    ("sqlserver", "GEOMETRY"): Message(
        "GEOMETRY",
        warning="GEOMETRY SQL Server mapeado a GEOMETRY MariaDB; verificar compatibilidad de datos espaciales",
        severity="WARNING",
        ddl_comment="-- AVISO: GEOMETRY SS → GEOMETRY MariaDB; verificar compatibilidad de datos",
        requires_ddl_comment=True,
    ),
    # ── postgresql ──
    ("postgresql", "INTEGER"): Message("INT"),
    ("postgresql", "BIGINT"): Message("BIGINT"),
    ("postgresql", "SMALLINT"): Message("SMALLINT"),
    ("postgresql", "NUMERIC"): Message("DECIMAL"),
    ("postgresql", "DECIMAL"): Message("DECIMAL"),
    ("postgresql", "REAL"): Message("FLOAT", warning="REAL PostgreSQL (IEEE 754 single) mapeado a FLOAT MariaDB"),
    ("postgresql", "DOUBLE PRECISION"): Message(
        "DOUBLE", warning="DOUBLE PRECISION PostgreSQL mapeado a DOUBLE MariaDB"
    ),
    ("postgresql", "MONEY"): Message(
        "DECIMAL(19,4)",
        warning="MONEY PostgreSQL mapeado a DECIMAL(19,4) MariaDB; el símbolo de moneda se pierde",
        severity="WARNING",
        ddl_comment="-- AVISO: MONEY → DECIMAL(19,4); verificar formato de salida",
        requires_ddl_comment=True,
    ),
    ("postgresql", "CHARACTER VARYING"): Message("VARCHAR"),
    ("postgresql", "CHARACTER"): Message("CHAR"),
    ("postgresql", "TEXT"): Message("LONGTEXT"),
    ("postgresql", "BOOLEAN"): Message("TINYINT(1)"),
    ("postgresql", "DATE"): Message("DATE"),
    ("postgresql", "TIME WITHOUT TIME ZONE"): Message("TIME(6)"),
    ("postgresql", "TIME WITH TIME ZONE"): Message(
        "VARCHAR(21)",
        warning="TIME WITH TIME ZONE PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(21)",
        severity="WARNING",
        ddl_comment="-- AVISO: TIMETZ → VARCHAR(21); sin soporte de zona horaria en TIME MariaDB",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TIMESTAMP WITHOUT TIME ZONE"): Message("DATETIME(6)"),
    ("postgresql", "TIMESTAMP WITH TIME ZONE"): Message(
        "DATETIME(6)",
        warning="TIMESTAMP WITH TIME ZONE PostgreSQL mapeado a DATETIME(6) MariaDB; la información de zona horaria se pierde — almacenar en UTC recomendado",
        severity="WARNING",
        ddl_comment="-- AVISO: TIMESTAMPTZ → DATETIME(6); zona horaria no preservada",
        requires_ddl_comment=True,
    ),
    ("postgresql", "INTERVAL"): Message(
        "VARCHAR(30)",
        warning="INTERVAL PostgreSQL sin equivalente directo en MariaDB; mapeado a VARCHAR(30)",
        severity="WARNING",
        ddl_comment="-- AVISO: INTERVAL → VARCHAR(30); revisar lógica de cálculo de intervalos",
        requires_ddl_comment=True,
    ),
    ("postgresql", "UUID"): Message(
        "CHAR(36)", warning="UUID PostgreSQL mapeado a CHAR(36) MariaDB (formato 8-4-4-4-12)"
    ),
    ("postgresql", "JSON"): Message(
        "LONGTEXT",
        warning="JSON PostgreSQL mapeado a LONGTEXT MariaDB; MariaDB 10.2+ soporta tipo JSON nativo con validación (propuesta B)",
        severity="WARNING",
        proposals=("LONGTEXT", "JSON -- MariaDB 10.2+"),
        ddl_comment="-- AVISO: JSON → LONGTEXT [A] | JSON nativo MariaDB 10.2+ [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "JSONB"): Message(
        "LONGTEXT",
        warning="JSONB PostgreSQL (JSON binario) mapeado a LONGTEXT MariaDB; MariaDB 10.2+ soporta tipo JSON nativo con validación (propuesta B)",
        severity="WARNING",
        proposals=("LONGTEXT", "JSON -- MariaDB 10.2+"),
        ddl_comment="-- AVISO: JSONB → LONGTEXT [A] | JSON nativo MariaDB 10.2+ [B]",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BYTEA"): Message("LONGBLOB"),
    ("postgresql", "XML"): Message(
        "LONGTEXT",
        warning="XML PostgreSQL mapeado a LONGTEXT MariaDB; sin validación de estructura XML",
        severity="WARNING",
        ddl_comment="-- AVISO: XML → LONGTEXT; MariaDB no tiene tipo XML nativo",
        requires_ddl_comment=True,
    ),
    ("postgresql", "INET"): Message(
        "VARCHAR(45)",
        warning="INET PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(45)",
        severity="WARNING",
        ddl_comment="-- AVISO: INET → VARCHAR(45); sin validación de formato IP en MariaDB",
        requires_ddl_comment=True,
    ),
    ("postgresql", "CIDR"): Message(
        "VARCHAR(45)",
        warning="CIDR PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(45)",
        severity="WARNING",
        ddl_comment="-- AVISO: CIDR → VARCHAR(45); sin validación de rango CIDR en MariaDB",
        requires_ddl_comment=True,
    ),
    ("postgresql", "MACADDR"): Message(
        "VARCHAR(17)",
        warning="MACADDR PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(17)",
        severity="WARNING",
        ddl_comment="-- AVISO: MACADDR → VARCHAR(17)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "MACADDR8"): Message(
        "VARCHAR(23)",
        warning="MACADDR8 PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(23)",
        severity="WARNING",
        ddl_comment="-- AVISO: MACADDR8 → VARCHAR(23)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BIT"): Message(
        "BIT", warning="BIT(n) PostgreSQL mapeado a BIT(n) MariaDB; verificar semántica de comparaciones"
    ),
    ("postgresql", "BIT VARYING"): Message(
        "VARCHAR",
        warning="BIT VARYING PostgreSQL mapeado a VARCHAR(n) MariaDB; sin tipo BIT VARYING nativo, almacena representación '0'/'1'",
        severity="WARNING",
        ddl_comment="-- AVISO: BIT VARYING → VARCHAR(n); representación textual de bits",
        requires_ddl_comment=True,
    ),
    ("postgresql", "OID"): Message(
        "INT UNSIGNED",
        warning="OID PostgreSQL (object identifier interno) mapeado a INT UNSIGNED MariaDB; verificar uso",
        severity="WARNING",
        ddl_comment="-- AVISO: OID → INT UNSIGNED; OID es identificador interno de PostgreSQL",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TSVECTOR"): Message(
        "LONGTEXT",
        warning="TSVECTOR PostgreSQL sin equivalente en MariaDB; mapeado a LONGTEXT — revisar full-text search",
        severity="ERROR",
        ddl_comment="-- ERROR: TSVECTOR → LONGTEXT; implementar FULLTEXT INDEX MariaDB manualmente",
        requires_ddl_comment=True,
    ),
    ("postgresql", "TSQUERY"): Message(
        "LONGTEXT",
        warning="TSQUERY PostgreSQL sin equivalente en MariaDB; mapeado a LONGTEXT",
        severity="ERROR",
        ddl_comment="-- ERROR: TSQUERY → LONGTEXT; revisar implementación de búsqueda",
        requires_ddl_comment=True,
    ),
    ("postgresql", "POINT"): Message(
        "POINT", warning="POINT PostgreSQL mapeado a POINT MariaDB (tipo espacial nativo disponible)"
    ),
    ("postgresql", "LINE"): Message(
        "VARCHAR(100)",
        warning="LINE PostgreSQL sin equivalente directo en MariaDB; mapeado a VARCHAR(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: LINE → VARCHAR(100); MariaDB no tiene tipo LINE",
        requires_ddl_comment=True,
    ),
    ("postgresql", "LSEG"): Message(
        "VARCHAR(100)",
        warning="LSEG PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: LSEG → VARCHAR(100)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "BOX"): Message(
        "POLYGON",
        warning="BOX PostgreSQL mapeado a POLYGON MariaDB (aproximación espacial)",
        severity="WARNING",
        ddl_comment="-- AVISO: BOX → POLYGON MariaDB; verificar compatibilidad espacial",
        requires_ddl_comment=True,
    ),
    ("postgresql", "PATH"): Message(
        "LINESTRING",
        warning="PATH PostgreSQL mapeado a LINESTRING MariaDB (aproximación espacial)",
        severity="WARNING",
        ddl_comment="-- AVISO: PATH → LINESTRING MariaDB",
        requires_ddl_comment=True,
    ),
    ("postgresql", "POLYGON"): Message(
        "POLYGON", warning="POLYGON PostgreSQL mapeado a POLYGON MariaDB (tipo espacial nativo disponible)"
    ),
    ("postgresql", "CIRCLE"): Message(
        "VARCHAR(100)",
        warning="CIRCLE PostgreSQL sin equivalente en MariaDB; mapeado a VARCHAR(100)",
        severity="ERROR",
        ddl_comment="-- ERROR: CIRCLE → VARCHAR(100); MariaDB no tiene tipo CIRCLE",
        requires_ddl_comment=True,
    ),
    ("postgresql", "ARRAY"): Message(
        "LONGTEXT",
        warning="Tipo ARRAY PostgreSQL sin equivalente en MariaDB; mapeado a LONGTEXT — revisar estructura",
        severity="ERROR",
        ddl_comment="-- ERROR: ARRAY → LONGTEXT; normalizar en tablas separadas (1FN)",
        requires_ddl_comment=True,
    ),
    ("postgresql", "USER-DEFINED"): Message(
        "LONGTEXT",
        warning="Tipo USER-DEFINED (enum/composite) PostgreSQL sin equivalente en MariaDB; mapeado a LONGTEXT",
        severity="ERROR",
        ddl_comment="-- ERROR: USER-DEFINED → LONGTEXT; revisar tipo personalizado",
        requires_ddl_comment=True,
    ),
}

__all__: list[str] = ["MESSAGES"]
