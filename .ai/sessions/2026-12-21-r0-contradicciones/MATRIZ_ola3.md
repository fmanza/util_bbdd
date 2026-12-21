# MATRIZ R-0 · TY-11 (generada; no editar a mano)

Generada por `scripts_r0/gen_matriz.py` desde `tests/fixtures/migrate_type_maps.json` y los transformers
de `src/util_bbdd/migrate/transformers/`. Ver `INVENTARIO.md` para el análisis.

## A. Tipo base de los mapas por concepto canónico (desde el dorado)

Celda: `CLAVE_ORIGEN → tipo_base [nivel]`; `+P` si la entrada tiene `proposals`, `+C` si lleva comentario DDL.
El tipo base **no** es el DDL final: los transformers añaden longitud, precisión y fracciones (§ B).

### Destino oracle

| Concepto | mariadb | sqlserver | postgresql |
|---|---|---|---|
| JSON | `JSON` → `CLOB` [WARNING]+P+C | — | `JSON` → `CLOB` [WARNING]+P+C<br>`JSONB` → `CLOB` [WARNING]+P+C |
| UUID | `UUID` → `CHAR(36)` [INFO]+P | `UNIQUEIDENTIFIER` → `CHAR(36)` [INFO]+P | `UUID` → `CHAR(36)` [INFO]+P |
| XML | — | `XML` → `CLOB` [WARNING]+P+C | `XML` → `CLOB` [WARNING]+P+C |
| año | `YEAR` → `NUMBER(4,0)` [INFO] | — | — |
| binario fijo | `BINARY` → `RAW` [INFO] | `BINARY` → `RAW` [INFO] | — |
| binario sin límite | `BLOB` → `BLOB` [INFO]<br>`LONGBLOB` → `BLOB` [INFO]<br>`MEDIUMBLOB` → `BLOB` [INFO] | `IMAGE` → `BLOB` [WARNING]+C | `BYTEA` → `BLOB` [INFO] |
| binario variable | `VARBINARY` → `RAW` [WARNING]+P+C | `VARBINARY` → `RAW` [WARNING]+P+C | — |
| binario variable (255) | `TINYBLOB` → `BLOB` [INFO] | — | — |
| booleano | `BOOL` → `NUMBER(1,0)` [INFO]<br>`BOOLEAN` → `NUMBER(1,0)` [INFO] | `BIT` → `NUMBER(1,0)` [INFO] | `BOOLEAN` → `NUMBER(1,0)` [INFO]+P |
| cadena de bits | `BIT` → `RAW` [WARNING]+P+C | — | `BIT` → `CHAR` [WARNING]+C |
| cadena de bits variable | — | — | `BIT VARYING` → `VARCHAR2` [WARNING]+C |
| coma flotante 4 bytes | `FLOAT` → `BINARY_FLOAT` [INFO]<br>`REAL` → `BINARY_FLOAT` [INFO] | `REAL` → `BINARY_FLOAT` [INFO] | `REAL` → `BINARY_FLOAT` [INFO] |
| coma flotante 8 bytes | `DOUBLE` → `BINARY_DOUBLE` [INFO]<br>`DOUBLE PRECISION` → `BINARY_DOUBLE` [INFO] | `FLOAT` → `BINARY_DOUBLE` [INFO] | `DOUBLE PRECISION` → `BINARY_DOUBLE` [INFO] |
| conjunto | `SET` → `VARCHAR2` [WARNING]+P+C | — | — |
| decimal (p,s) | `DECIMAL` → `NUMBER` [INFO]<br>`NUMERIC` → `NUMBER` [INFO] | `DECIMAL` → `NUMBER` [INFO]<br>`NUMERIC` → `NUMBER` [INFO] | `DECIMAL` → `NUMBER` [INFO]<br>`NUMERIC` → `NUMBER` [INFO] |
| entero 1 byte | `TINYINT` → `NUMBER(3,0)` [INFO] | `TINYINT` → `NUMBER(3,0)` [INFO] | — |
| entero 2 bytes | `SMALLINT` → `NUMBER(5,0)` [INFO] | `SMALLINT` → `NUMBER(5,0)` [INFO] | `SMALLINT` → `NUMBER(5,0)` [INFO] |
| entero 3 bytes | `MEDIUMINT` → `NUMBER(7,0)` [INFO] | — | — |
| entero 4 bytes | `INT` → `NUMBER(10,0)` [INFO]<br>`INTEGER` → `NUMBER(10,0)` [INFO] | `INT` → `NUMBER(10,0)` [INFO] | `INTEGER` → `NUMBER(10,0)` [INFO] |
| entero 8 bytes | `BIGINT` → `NUMBER(19,0)` [INFO] | `BIGINT` → `NUMBER(19,0)` [INFO] | `BIGINT` → `NUMBER(19,0)` [INFO] |
| enumerado | `ENUM` → `VARCHAR2` [WARNING]+P+C | — | — |
| espacial | `GEOMETRY` → `CLOB` [ERROR]+P+C<br>`LINESTRING` → `CLOB` [ERROR]+C<br>`POINT` → `CLOB` [ERROR]+C<br>`POLYGON` → `CLOB` [ERROR]+C | `GEOGRAPHY` → `CLOB` [ERROR]+P+C<br>`GEOMETRY` → `CLOB` [ERROR]+P+C | `BOX` → `VARCHAR2(100)` [ERROR]+C<br>`CIRCLE` → `VARCHAR2(100)` [ERROR]+C<br>`LINE` → `VARCHAR2(100)` [ERROR]+C<br>`LSEG` → `VARCHAR2(100)` [ERROR]+C<br>`PATH` → `VARCHAR2(200)` [ERROR]+C<br>`POINT` → `VARCHAR2(100)` [ERROR]+P+C<br>`POLYGON` → `VARCHAR2(200)` [ERROR]+C |
| fecha | `DATE` → `DATE` [INFO] | `DATE` → `DATE` [INFO] | `DATE` → `DATE` [INFO] |
| fecha con hora (fracciones) | `DATETIME` → `DATE` [INFO] | `DATETIME` → `TIMESTAMP(3)` [INFO]<br>`DATETIME2` → `TIMESTAMP` [INFO] | `TIMESTAMP WITHOUT TIME ZONE` → `TIMESTAMP` [INFO] |
| fecha con hora (s) | — | `SMALLDATETIME` → `DATE` [INFO] | — |
| fecha con hora UTC/local | `TIMESTAMP` → `TIMESTAMP` [WARNING]+C | — | — |
| fecha con hora y zona | — | `DATETIMEOFFSET` → `TIMESTAMP WITH TIME ZONE` [WARNING]+C | `TIMESTAMP WITH TIME ZONE` → `TIMESTAMP WITH TIME ZONE` [INFO] |
| hora | `TIME` → `VARCHAR2(15)` [WARNING]+P+C | `TIME` → `VARCHAR2(15)` [WARNING]+P+C | `TIME WITHOUT TIME ZONE` → `VARCHAR2(15)` [WARNING]+P+C |
| hora con zona | — | — | `TIME WITH TIME ZONE` → `VARCHAR2(21)` [WARNING]+C |
| intervalo día-segundo | — | — | `INTERVAL` → `INTERVAL DAY TO SECOND` [WARNING]+P+C |
| moneda | — | `MONEY` → `NUMBER(19,4)` [INFO]<br>`SMALLMONEY` → `NUMBER(10,4)` [INFO] | `MONEY` → `NUMBER(19,4)` [WARNING]+C |
| otros | — | `ROWVERSION` → `RAW(8)` [INFO]<br>`TIMESTAMP` → `RAW(8)` [INFO] | `ARRAY` → `CLOB` [ERROR]+C<br>`OID` → `NUMBER(10,0)` [WARNING]+C<br>`TSQUERY` → `CLOB` [ERROR]+C<br>`TSVECTOR` → `CLOB` [ERROR]+C<br>`USER-DEFINED` → `CLOB` [ERROR]+C |
| red | — | — | `CIDR` → `VARCHAR2(45)` [WARNING]+C<br>`INET` → `VARCHAR2(45)` [WARNING]+C<br>`MACADDR` → `VARCHAR2(17)` [WARNING]+C<br>`MACADDR8` → `VARCHAR2(23)` [WARNING]+C |
| texto fijo | `CHAR` → `CHAR` [INFO] | `CHAR` → `CHAR` [INFO] | `CHARACTER` → `CHAR` [INFO] |
| texto nacional fijo | — | `NCHAR` → `NCHAR` [INFO] | — |
| texto nacional variable | — | `NVARCHAR` → `NVARCHAR2` [INFO] | — |
| texto sin límite | `LONGTEXT` → `CLOB` [INFO]<br>`MEDIUMTEXT` → `CLOB` [INFO]<br>`TEXT` → `CLOB` [INFO] | `NTEXT` → `NCLOB` [WARNING]+C<br>`TEXT` → `CLOB` [WARNING]+C | `TEXT` → `CLOB` [INFO]+C |
| texto variable | `VARCHAR` → `VARCHAR2` [INFO] | `VARCHAR` → `VARCHAR2` [INFO] | `CHARACTER VARYING` → `VARCHAR2` [INFO] |
| texto variable (255) | `TINYTEXT` → `VARCHAR2` [INFO] | — | — |

### Destino mariadb

| Concepto | oracle | sqlserver | postgresql |
|---|---|---|---|
| JSON | — | — | `JSON` → `LONGTEXT` [WARNING]+P+C<br>`JSONB` → `LONGTEXT` [WARNING]+P+C |
| UUID | — | `UNIQUEIDENTIFIER` → `CHAR(36)` [INFO] | `UUID` → `CHAR(36)` [INFO] |
| XML | `XMLTYPE` → `LONGTEXT` [WARNING]+C | `XML` → `LONGTEXT` [WARNING]+C | `XML` → `LONGTEXT` [WARNING]+C |
| binario fijo | — | `BINARY` → `BINARY` [INFO] | — |
| binario sin límite | `BLOB` → `LONGBLOB` [INFO]<br>`LONG RAW` → `LONGBLOB` [INFO] | `IMAGE` → `LONGBLOB` [WARNING]+C | `BYTEA` → `LONGBLOB` [INFO] |
| binario variable | `RAW` → `VARBINARY` [INFO] | `VARBINARY` → `VARBINARY` [INFO] | — |
| booleano | — | `BIT` → `TINYINT(1)` [INFO] | `BOOLEAN` → `TINYINT(1)` [INFO] |
| cadena de bits | — | — | `BIT` → `BIT` [INFO] |
| cadena de bits variable | — | — | `BIT VARYING` → `VARBINARY` [WARNING]+C |
| coma flotante 4 bytes | `BINARY_FLOAT` → `FLOAT` [INFO]<br>`REAL` → `FLOAT` [INFO] | `REAL` → `FLOAT` [INFO] | `REAL` → `FLOAT` [INFO] |
| coma flotante 8 bytes | `BINARY_DOUBLE` → `DOUBLE` [INFO]<br>`DOUBLE PRECISION` → `DOUBLE` [INFO]<br>`FLOAT` → `DOUBLE` [INFO] | `FLOAT` → `DOUBLE` [INFO] | `DOUBLE PRECISION` → `DOUBLE` [INFO] |
| decimal (p,s) | `DECIMAL` → `DECIMAL` [INFO]<br>`NUMERIC` → `DECIMAL` [INFO] | `DECIMAL` → `DECIMAL` [INFO]<br>`NUMERIC` → `DECIMAL` [INFO] | `DECIMAL` → `DECIMAL` [INFO]<br>`NUMERIC` → `DECIMAL` [INFO] |
| decimal sin precisión (NUMBER) | `NUMBER` → `DOUBLE` [WARNING]+C | — | — |
| entero 1 byte | — | `TINYINT` → `SMALLINT` [WARNING]+P+C | — |
| entero 2 bytes | `SMALLINT` → `SMALLINT` [INFO] | `SMALLINT` → `SMALLINT` [INFO] | `SMALLINT` → `SMALLINT` [INFO] |
| entero 4 bytes | `INT` → `INT` [INFO]<br>`INTEGER` → `INT` [INFO] | `INT` → `INT` [INFO] | `INTEGER` → `INT` [INFO] |
| entero 8 bytes | — | `BIGINT` → `BIGINT` [INFO] | `BIGINT` → `BIGINT` [INFO] |
| espacial | — | `GEOGRAPHY` → `GEOMETRY` [ERROR]+C<br>`GEOMETRY` → `GEOMETRY` [WARNING]+C | `BOX` → `POLYGON` [WARNING]+C<br>`CIRCLE` → `VARCHAR(100)` [ERROR]+C<br>`LINE` → `VARCHAR(100)` [ERROR]+C<br>`LSEG` → `VARCHAR(100)` [ERROR]+C<br>`PATH` → `LINESTRING` [WARNING]+C<br>`POINT` → `POINT` [INFO]<br>`POLYGON` → `POLYGON` [INFO] |
| fecha | — | `DATE` → `DATE` [INFO] | `DATE` → `DATE` [INFO] |
| fecha con hora (fracciones) | `TIMESTAMP` → `DATETIME` [INFO] | `DATETIME` → `DATETIME(3)` [INFO]<br>`DATETIME2` → `DATETIME(6)` [INFO] | `TIMESTAMP WITHOUT TIME ZONE` → `DATETIME(6)` [INFO] |
| fecha con hora (s) | `DATE` → `DATETIME` [WARNING]+C | `SMALLDATETIME` → `DATETIME` [INFO] | — |
| fecha con hora UTC/local | `TIMESTAMP WITH LOCAL TIME ZONE` → `DATETIME(6)` [WARNING]+C | — | — |
| fecha con hora y zona | `TIMESTAMP WITH TIME ZONE` → `DATETIME(6)` [WARNING]+P+C | `DATETIMEOFFSET` → `VARCHAR(35)` [WARNING]+P+C | `TIMESTAMP WITH TIME ZONE` → `DATETIME(6)` [WARNING]+C |
| hora | — | `TIME` → `TIME` [INFO] | `TIME WITHOUT TIME ZONE` → `TIME(6)` [INFO] |
| hora con zona | — | — | `TIME WITH TIME ZONE` → `VARCHAR(21)` [WARNING]+C |
| intervalo año-mes | `INTERVAL YEAR TO MONTH` → `VARCHAR(30)` [WARNING]+P+C | — | — |
| intervalo día-segundo | `INTERVAL DAY TO SECOND` → `BIGINT` [WARNING]+P+C | — | `INTERVAL` → `VARCHAR(30)` [WARNING]+C |
| moneda | — | `MONEY` → `DECIMAL(19,4)` [INFO]<br>`SMALLMONEY` → `DECIMAL(10,4)` [INFO] | `MONEY` → `DECIMAL(19,4)` [WARNING]+C |
| otros | `BFILE` → `VARCHAR(512)` [WARNING]+P+C<br>`ROWID` → `(omitida)` [ERROR]+C<br>`UROWID` → `(omitida)` [ERROR]+C | `ROWVERSION` → `BINARY(8)` [INFO]<br>`TIMESTAMP` → `BINARY(8)` [INFO] | `ARRAY` → `LONGTEXT` [ERROR]+C<br>`OID` → `INT UNSIGNED` [WARNING]+C<br>`TSQUERY` → `LONGTEXT` [ERROR]+C<br>`TSVECTOR` → `LONGTEXT` [ERROR]+C<br>`USER-DEFINED` → `LONGTEXT` [ERROR]+C |
| red | — | — | `CIDR` → `VARCHAR(45)` [WARNING]+C<br>`INET` → `VARCHAR(45)` [WARNING]+C<br>`MACADDR` → `VARCHAR(17)` [WARNING]+C<br>`MACADDR8` → `VARCHAR(23)` [WARNING]+C |
| texto fijo | `CHAR` → `CHAR` [INFO] | `CHAR` → `CHAR` [INFO] | `CHARACTER` → `CHAR` [INFO] |
| texto nacional fijo | `NCHAR` → `CHAR` [INFO] | `NCHAR` → `CHAR` [INFO] | — |
| texto nacional variable | `NVARCHAR2` → `VARCHAR` [INFO] | `NVARCHAR` → `VARCHAR` [INFO] | — |
| texto sin límite | `CLOB` → `LONGTEXT` [INFO]<br>`LONG` → `LONGTEXT` [INFO]<br>`NCLOB` → `LONGTEXT` [INFO] | `NTEXT` → `LONGTEXT` [WARNING]+C<br>`TEXT` → `LONGTEXT` [WARNING]+C | `TEXT` → `LONGTEXT` [INFO] |
| texto variable | `VARCHAR` → `VARCHAR` [INFO]<br>`VARCHAR2` → `VARCHAR` [INFO] | `VARCHAR` → `VARCHAR` [INFO] | `CHARACTER VARYING` → `VARCHAR` [INFO] |

### Destino sqlserver

| Concepto | oracle | mariadb | postgresql |
|---|---|---|---|
| JSON | — | `JSON` → `NVARCHAR(MAX)` [WARNING]+C | `JSON` → `NVARCHAR(MAX)` [WARNING]+C<br>`JSONB` → `NVARCHAR(MAX)` [WARNING]+C |
| UUID | — | `UUID` → `UNIQUEIDENTIFIER` [INFO] | `UUID` → `UNIQUEIDENTIFIER` [INFO] |
| XML | `XMLTYPE` → `XML` [INFO]+P | — | `XML` → `XML` [INFO] |
| año | — | `YEAR` → `SMALLINT` [INFO] | — |
| binario fijo | — | `BINARY` → `BINARY` [INFO] | — |
| binario sin límite | `BLOB` → `VARBINARY(MAX)` [INFO]<br>`LONG RAW` → `VARBINARY(MAX)` [INFO] | `BLOB` → `VARBINARY(MAX)` [INFO]<br>`LONGBLOB` → `VARBINARY(MAX)` [INFO]<br>`MEDIUMBLOB` → `VARBINARY(MAX)` [INFO] | `BYTEA` → `VARBINARY(MAX)` [INFO] |
| binario variable | `RAW` → `VARBINARY` [INFO] | `VARBINARY` → `VARBINARY` [INFO] | — |
| binario variable (255) | — | `TINYBLOB` → `VARBINARY(255)` [INFO] | — |
| booleano | — | `BOOL` → `BIT` [INFO]<br>`BOOLEAN` → `BIT` [INFO] | `BOOLEAN` → `BIT` [INFO] |
| cadena de bits | — | `BIT` → `BIT` [WARNING]+C | `BIT` → `BIT` [WARNING]+P+C |
| cadena de bits variable | — | — | `BIT VARYING` → `VARBINARY` [WARNING]+C |
| coma flotante 4 bytes | `BINARY_FLOAT` → `REAL` [INFO]<br>`REAL` → `REAL` [INFO] | `FLOAT` → `REAL` [INFO]<br>`REAL` → `REAL` [INFO] | `REAL` → `REAL` [INFO] |
| coma flotante 8 bytes | `BINARY_DOUBLE` → `FLOAT(53)` [INFO]<br>`DOUBLE PRECISION` → `FLOAT(53)` [INFO]<br>`FLOAT` → `FLOAT` [INFO] | `DOUBLE` → `FLOAT(53)` [INFO]<br>`DOUBLE PRECISION` → `FLOAT(53)` [INFO] | `DOUBLE PRECISION` → `FLOAT(53)` [INFO] |
| conjunto | — | `SET` → `NVARCHAR(255)` [WARNING]+C | — |
| decimal (p,s) | `DECIMAL` → `DECIMAL` [INFO]<br>`NUMERIC` → `NUMERIC` [INFO] | `DECIMAL` → `DECIMAL` [INFO]<br>`NUMERIC` → `NUMERIC` [INFO] | `DECIMAL` → `DECIMAL` [INFO]<br>`NUMERIC` → `NUMERIC` [INFO] |
| decimal sin precisión (NUMBER) | `NUMBER` → `FLOAT` [WARNING]+C | — | — |
| entero 1 byte | — | `TINYINT` → `SMALLINT` [INFO] | — |
| entero 2 bytes | `SMALLINT` → `SMALLINT` [INFO] | `SMALLINT` → `SMALLINT` [INFO] | `SMALLINT` → `SMALLINT` [INFO] |
| entero 3 bytes | — | `MEDIUMINT` → `INT` [INFO] | — |
| entero 4 bytes | `INT` → `INT` [INFO]<br>`INTEGER` → `INT` [INFO] | `INT` → `INT` [INFO]<br>`INTEGER` → `INT` [INFO] | `INTEGER` → `INT` [INFO] |
| entero 8 bytes | — | `BIGINT` → `BIGINT` [INFO] | `BIGINT` → `BIGINT` [INFO] |
| enumerado | — | `ENUM` → `NVARCHAR` [WARNING]+C | — |
| espacial | — | `GEOMETRY` → `GEOMETRY` [WARNING]+C<br>`LINESTRING` → `GEOMETRY` [INFO]<br>`POINT` → `GEOMETRY` [INFO]<br>`POLYGON` → `GEOMETRY` [INFO] | `BOX` → `VARCHAR(100)` [ERROR]+C<br>`CIRCLE` → `VARCHAR(100)` [ERROR]+C<br>`LINE` → `VARCHAR(100)` [ERROR]+C<br>`LSEG` → `VARCHAR(100)` [ERROR]+C<br>`PATH` → `VARCHAR(200)` [ERROR]+C<br>`POINT` → `VARCHAR(100)` [ERROR]+P+C<br>`POLYGON` → `VARCHAR(200)` [ERROR]+P+C |
| fecha | — | `DATE` → `DATE` [INFO] | `DATE` → `DATE` [INFO] |
| fecha con hora (fracciones) | `TIMESTAMP` → `DATETIME2` [INFO] | `DATETIME` → `DATETIME2` [INFO] | `TIMESTAMP WITHOUT TIME ZONE` → `DATETIME2(6)` [INFO] |
| fecha con hora (s) | `DATE` → `DATETIME2` [WARNING]+C | — | — |
| fecha con hora UTC/local | `TIMESTAMP WITH LOCAL TIME ZONE` → `DATETIME2` [WARNING]+C | `TIMESTAMP` → `DATETIME2` [WARNING]+C | — |
| fecha con hora y zona | `TIMESTAMP WITH TIME ZONE` → `DATETIMEOFFSET` [INFO] | — | `TIMESTAMP WITH TIME ZONE` → `DATETIMEOFFSET(6)` [INFO] |
| hora | — | `TIME` → `TIME` [INFO] | `TIME WITHOUT TIME ZONE` → `TIME(6)` [INFO] |
| hora con zona | — | — | `TIME WITH TIME ZONE` → `VARCHAR(21)` [WARNING]+C |
| intervalo año-mes | `INTERVAL YEAR TO MONTH` → `VARCHAR(30)` [WARNING]+P+C | — | — |
| intervalo día-segundo | `INTERVAL DAY TO SECOND` → `BIGINT` [WARNING]+P+C | — | `INTERVAL` → `VARCHAR(30)` [WARNING]+C |
| moneda | — | — | `MONEY` → `MONEY` [INFO] |
| otros | `BFILE` → `VARCHAR(512)` [WARNING]+P+C<br>`ROWID` → `(omitida)` [ERROR]+C<br>`UROWID` → `(omitida)` [ERROR]+C | — | `ARRAY` → `NVARCHAR(MAX)` [ERROR]+C<br>`OID` → `BIGINT` [WARNING]+C<br>`TSQUERY` → `NVARCHAR(MAX)` [ERROR]+C<br>`TSVECTOR` → `NVARCHAR(MAX)` [ERROR]+C<br>`USER-DEFINED` → `NVARCHAR(MAX)` [ERROR]+C |
| red | — | — | `CIDR` → `VARCHAR(45)` [WARNING]+C<br>`INET` → `VARCHAR(45)` [WARNING]+C<br>`MACADDR` → `VARCHAR(17)` [WARNING]+C<br>`MACADDR8` → `VARCHAR(23)` [WARNING]+C |
| texto fijo | `CHAR` → `NCHAR` [INFO] | `CHAR` → `NCHAR` [INFO] | `CHARACTER` → `NCHAR` [INFO] |
| texto nacional fijo | `NCHAR` → `NCHAR` [INFO] | — | — |
| texto nacional variable | `NVARCHAR2` → `NVARCHAR` [INFO] | — | — |
| texto sin límite | `CLOB` → `NVARCHAR(MAX)` [INFO]<br>`LONG` → `NVARCHAR(MAX)` [INFO]<br>`NCLOB` → `NVARCHAR(MAX)` [INFO] | `LONGTEXT` → `NVARCHAR(MAX)` [INFO]<br>`MEDIUMTEXT` → `NVARCHAR(MAX)` [INFO]<br>`TEXT` → `NVARCHAR(MAX)` [INFO] | `TEXT` → `NVARCHAR(MAX)` [INFO] |
| texto variable | `VARCHAR` → `NVARCHAR` [INFO]<br>`VARCHAR2` → `NVARCHAR` [INFO] | `VARCHAR` → `NVARCHAR` [INFO] | `CHARACTER VARYING` → `NVARCHAR` [INFO] |
| texto variable (255) | — | `TINYTEXT` → `NVARCHAR(255)` [INFO] | — |

### Destino postgresql

| Concepto | oracle | mariadb | sqlserver |
|---|---|---|---|
| JSON | — | `JSON` → `JSONB` [INFO]+P | — |
| UUID | — | `UUID` → `UUID` [INFO] | `UNIQUEIDENTIFIER` → `UUID` [INFO] |
| XML | `XMLTYPE` → `XML` [INFO]+P | — | `XML` → `XML` [INFO] |
| año | — | `YEAR` → `SMALLINT` [INFO] | — |
| binario fijo | — | `BINARY` → `BYTEA` [INFO] | `BINARY` → `BYTEA` [INFO] |
| binario sin límite | `BLOB` → `BYTEA` [INFO]<br>`LONG RAW` → `BYTEA` [INFO] | `BLOB` → `BYTEA` [INFO]<br>`LONGBLOB` → `BYTEA` [INFO]<br>`MEDIUMBLOB` → `BYTEA` [INFO] | `IMAGE` → `BYTEA` [WARNING]+C |
| binario variable | `RAW` → `BYTEA` [INFO] | `VARBINARY` → `BYTEA` [INFO] | `VARBINARY` → `BYTEA` [INFO] |
| binario variable (255) | — | `TINYBLOB` → `BYTEA` [INFO] | — |
| booleano | — | `BOOL` → `BOOLEAN` [INFO]<br>`BOOLEAN` → `BOOLEAN` [INFO] | `BIT` → `BOOLEAN` [INFO] |
| cadena de bits | — | `BIT` → `BIT` [INFO] | — |
| coma flotante 4 bytes | `BINARY_FLOAT` → `REAL` [INFO]<br>`REAL` → `REAL` [INFO] | `FLOAT` → `REAL` [INFO]<br>`REAL` → `REAL` [INFO] | `REAL` → `REAL` [INFO] |
| coma flotante 8 bytes | `BINARY_DOUBLE` → `DOUBLE PRECISION` [INFO]<br>`DOUBLE PRECISION` → `DOUBLE PRECISION` [INFO]<br>`FLOAT` → `DOUBLE PRECISION` [INFO] | `DOUBLE` → `DOUBLE PRECISION` [INFO]<br>`DOUBLE PRECISION` → `DOUBLE PRECISION` [INFO] | `FLOAT` → `DOUBLE PRECISION` [INFO] |
| conjunto | — | `SET` → `TEXT` [WARNING]+P+C | — |
| decimal (p,s) | `DECIMAL` → `NUMERIC` [INFO]<br>`NUMERIC` → `NUMERIC` [INFO] | `DECIMAL` → `NUMERIC` [INFO]<br>`NUMERIC` → `NUMERIC` [INFO] | `DECIMAL` → `NUMERIC` [INFO]<br>`NUMERIC` → `NUMERIC` [INFO] |
| decimal sin precisión (NUMBER) | `NUMBER` → `DOUBLE PRECISION` [WARNING]+C | — | — |
| entero 1 byte | — | `TINYINT` → `SMALLINT` [INFO] | `TINYINT` → `SMALLINT` [INFO] |
| entero 2 bytes | `SMALLINT` → `SMALLINT` [INFO] | `SMALLINT` → `SMALLINT` [INFO] | `SMALLINT` → `SMALLINT` [INFO] |
| entero 3 bytes | — | `MEDIUMINT` → `INTEGER` [INFO] | — |
| entero 4 bytes | `INT` → `INTEGER` [INFO]<br>`INTEGER` → `INTEGER` [INFO] | `INT` → `INTEGER` [INFO]<br>`INTEGER` → `INTEGER` [INFO] | `INT` → `INTEGER` [INFO] |
| entero 8 bytes | — | `BIGINT` → `BIGINT` [INFO] | `BIGINT` → `BIGINT` [INFO] |
| enumerado | — | `ENUM` → `TEXT` [WARNING]+P+C | — |
| espacial | — | `GEOMETRY` → `GEOMETRY` [WARNING]+C<br>`LINESTRING` → `GEOMETRY` [WARNING]+C<br>`POINT` → `POINT` [INFO]<br>`POLYGON` → `POLYGON` [INFO] | `GEOGRAPHY` → `GEOMETRY` [ERROR]+C<br>`GEOMETRY` → `GEOMETRY` [WARNING]+C |
| fecha | — | `DATE` → `DATE` [INFO] | `DATE` → `DATE` [INFO] |
| fecha con hora (fracciones) | `TIMESTAMP` → `TIMESTAMP` [INFO] | `DATETIME` → `TIMESTAMP` [INFO] | `DATETIME` → `TIMESTAMP` [INFO]<br>`DATETIME2` → `TIMESTAMP(6)` [INFO] |
| fecha con hora (s) | `DATE` → `TIMESTAMP` [WARNING]+C | — | `SMALLDATETIME` → `TIMESTAMP` [INFO] |
| fecha con hora UTC/local | `TIMESTAMP WITH LOCAL TIME ZONE` → `TIMESTAMPTZ` [INFO] | `TIMESTAMP` → `TIMESTAMPTZ` [INFO] | — |
| fecha con hora y zona | `TIMESTAMP WITH TIME ZONE` → `TIMESTAMPTZ` [INFO] | — | `DATETIMEOFFSET` → `TIMESTAMPTZ` [INFO] |
| hora | — | `TIME` → `TIME` [INFO] | `TIME` → `TIME` [INFO] |
| intervalo año-mes | `INTERVAL YEAR TO MONTH` → `INTERVAL` [INFO] | — | — |
| intervalo día-segundo | `INTERVAL DAY TO SECOND` → `INTERVAL` [INFO] | — | — |
| moneda | — | — | `MONEY` → `NUMERIC(19,4)` [INFO]+P<br>`SMALLMONEY` → `NUMERIC(10,4)` [INFO] |
| otros | `BFILE` → `TEXT` [WARNING]+P+C<br>`ROWID` → `(omitida)` [ERROR]+C<br>`UROWID` → `(omitida)` [ERROR]+C | — | `ROWVERSION` → `BYTEA` [INFO]<br>`TIMESTAMP` → `BYTEA` [INFO] |
| texto fijo | `CHAR` → `CHAR` [INFO] | `CHAR` → `CHAR` [INFO] | `CHAR` → `CHAR` [INFO] |
| texto nacional fijo | `NCHAR` → `CHAR` [INFO] | — | `NCHAR` → `CHAR` [INFO] |
| texto nacional variable | `NVARCHAR2` → `VARCHAR` [INFO] | — | `NVARCHAR` → `VARCHAR` [INFO] |
| texto sin límite | `CLOB` → `TEXT` [INFO]<br>`LONG` → `TEXT` [INFO]<br>`NCLOB` → `TEXT` [INFO] | `LONGTEXT` → `TEXT` [INFO]<br>`MEDIUMTEXT` → `TEXT` [INFO]<br>`TEXT` → `TEXT` [INFO] | `NTEXT` → `TEXT` [WARNING]+C<br>`TEXT` → `TEXT` [WARNING]+C |
| texto variable | `VARCHAR` → `VARCHAR` [INFO]<br>`VARCHAR2` → `VARCHAR` [INFO] | `VARCHAR` → `VARCHAR` [INFO] | `VARCHAR` → `VARCHAR` [INFO] |
| texto variable (255) | — | `TINYTEXT` → `VARCHAR(255)` [INFO] | — |

## B. Tipo final emitido hoy (sondas sobre los transformers)

Celda: `tipo destino` + avisos `TYPE` `[NIVEL:CÓDIGO P=proposals]` + `+C` si hay comentario DDL +
`⇄clave: default / alternativas` si `type_choices` ofrece elección. Oracle destino con `CHAR` y
`MAX_STRING_SIZE=STANDARD` (4000); `number_fallback="DOUBLE"` y `numeric_fallback="DECIMAL(38,10)"` (los
valores por defecto de `MigrationPlanner`). Solo `_transform_column`: no incluye el paso de PK
(`NUMBER` sin precisión en PK → `BIGINT`) ni `align_fk_types`.

### Destino oracle

| Concepto | mariadb | sqlserver | postgresql |
|---|---|---|---|
| texto variable n=100 | VARCHAR (char_length=100): `VARCHAR2(100 CHAR)` | VARCHAR (char_length=100): `VARCHAR2(100 CHAR)` | CHARACTER VARYING (char_length=100): `VARCHAR2(100 CHAR)` |
| texto variable n=1500 | VARCHAR (char_length=1500): `VARCHAR2(1500 CHAR)` [INFO] | VARCHAR (char_length=1500): `VARCHAR2(1500 CHAR)` [INFO] | CHARACTER VARYING (char_length=1500): `VARCHAR2(1500 CHAR)` [INFO] |
| texto variable n=5000 | VARCHAR (char_length=5000): `CLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=VARCHAR2(5000 CHAR)] +C | VARCHAR (char_length=5000): `CLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=VARCHAR2(5000 CHAR)] +C | CHARACTER VARYING (char_length=5000): `CLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=VARCHAR2(5000 CHAR)] +C |
| texto variable n=20000 | VARCHAR (char_length=20000): `CLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=VARCHAR2(20000 CHAR)] +C | — | CHARACTER VARYING (char_length=20000): `CLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=VARCHAR2(20000 CHAR)] +C |
| texto nacional variable n=100 | — | NVARCHAR (char_length=100): `NVARCHAR2(100)` [INFO] | — |
| texto nacional variable n=3000 | — | NVARCHAR (char_length=3000): `NCLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=NVARCHAR2(3000)] +C ⇄NVARCHAR(>2000): NCLOB / VARCHAR2(n CHAR) | — |
| texto sin límite | LONGTEXT (char_length=4294967295): `CLOB` ⇄LONGTEXT: CLOB / VARCHAR2(4000 CHAR) | VARCHAR (char_length=-1): `CLOB` ⇄VARCHAR(MAX): CLOB / VARCHAR2(4000 CHAR)<br>NVARCHAR (char_length=-1): `NCLOB` [INFO] ⇄NVARCHAR(MAX): NCLOB / VARCHAR2(4000 CHAR), CLOB | TEXT: `CLOB` [INFO] +C ⇄TEXT: CLOB / VARCHAR2(4000 CHAR)<br>CHARACTER VARYING: `CLOB` ⇄CHARACTER VARYING(MAX): CLOB / VARCHAR2(4000 CHAR) |
| texto fijo n=10 | CHAR (char_length=10): `CHAR(10)` | CHAR (char_length=10): `CHAR(10)`<br>NCHAR (char_length=10): `NCHAR(10)` [INFO] | CHARACTER (char_length=10): `CHAR(10)` |
| texto fijo n=1500 | — | CHAR (char_length=1500): `CHAR(1500)` | CHARACTER (char_length=1500): `CHAR(1500)` |
| binario variable n=16 | VARBINARY (char_length=16): `RAW(16)` [WARNING P=RAW(n) si n<=2000¦BLOB si n>2000] +C | VARBINARY (char_length=16): `RAW(16)` [WARNING P=RAW(n) si n<=2000¦BLOB si n>2000 o MAX] +C | BYTEA: `BLOB` |
| binario variable n=3000 | VARBINARY (char_length=3000): `BLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=RAW(3000)] +C | VARBINARY (char_length=3000): `BLOB` [WARNING:ORACLE_LENGTH_EXCEEDED P=RAW(3000)] +C | — |
| binario fijo n=300 | BINARY (char_length=255): `RAW(255)` | BINARY (char_length=300): `RAW(300)` | — |
| binario sin límite | LONGBLOB (char_length=4294967295): `BLOB` | VARBINARY (char_length=-1): `BLOB` [WARNING P=RAW(n) si n<=2000¦BLOB si n>2000 o MAX] | BYTEA: `BLOB` |
| entero 1 byte | TINYINT (precision=3,display_width=4): `NUMBER(3,0)` | TINYINT (precision=3): `NUMBER(3,0)` [INFO] | — |
| entero 4 bytes | INT (precision=10,display_width=11): `NUMBER(10,0)` | INT (precision=10): `NUMBER(10,0)` | INTEGER (precision=32): `NUMBER(10,0)` |
| entero 8 bytes | BIGINT (precision=19,display_width=20): `NUMBER(19,0)` | BIGINT (precision=19): `NUMBER(19,0)` | BIGINT (precision=64): `NUMBER(19,0)` |
| decimal (12,2) | DECIMAL (precision=12,scale=2): `NUMBER(12,2)` | DECIMAL (precision=12,scale=2): `NUMBER(12,2)` | NUMERIC (precision=12,scale=2): `NUMBER(12,2)` |
| decimal sin precisión | DECIMAL: `NUMBER(18,0)` | DECIMAL: `NUMBER(18,0)` | NUMERIC: `NUMBER(38,10)` [WARNING] |
| coma flotante 4 bytes | FLOAT (precision=12): `BINARY_FLOAT` [INFO] | REAL (precision=24): `BINARY_FLOAT` [INFO] | REAL (precision=24): `BINARY_FLOAT` [INFO] |
| coma flotante 8 bytes | DOUBLE (precision=22): `BINARY_DOUBLE` [INFO] | FLOAT (precision=53): `BINARY_DOUBLE` [INFO] | DOUBLE PRECISION (precision=53): `BINARY_DOUBLE` [INFO] |
| booleano | TINYINT (precision=3,display_width=1): `NUMBER(3,0)` ⇄TINYINT(1): NUMBER(3,0) / NUMBER(1,0), BOOLEAN, CHAR(1) | BIT: `NUMBER(1,0)` [INFO] ⇄BIT: NUMBER(1,0) / BOOLEAN, CHAR(1) | BOOLEAN: `NUMBER(1,0)` [INFO P=NUMBER(1,0)¦CHAR(1) -- '1'/'0'] ⇄BOOLEAN: NUMBER(1,0) / BOOLEAN, CHAR(1) |
| fecha | DATE: `DATE` [INFO] | DATE: `DATE` [INFO] | DATE: `DATE` [INFO] |
| fecha con hora sin fracciones | DATETIME: `DATE` [INFO] ⇄DATETIME: DATE / TIMESTAMP | SMALLDATETIME: `DATE` [INFO] | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=0): `TIMESTAMP(0)` |
| fecha con hora, 3 fracciones | DATETIME (fractional_precision=3): `TIMESTAMP(3)` [INFO] ⇄DATETIME: DATE / TIMESTAMP | DATETIME (fractional_precision=3): `TIMESTAMP(3)` [INFO] ⇄DATETIME: TIMESTAMP(3) / DATE<br>DATETIME2 (fractional_precision=3): `TIMESTAMP(3)` [INFO] | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=3): `TIMESTAMP(3)` |
| fecha con hora, 6-7 fracciones | DATETIME (fractional_precision=6): `TIMESTAMP(6)` [INFO] ⇄DATETIME: DATE / TIMESTAMP | DATETIME2 (fractional_precision=7): `TIMESTAMP(7)` [INFO] | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=6): `TIMESTAMP(6)` |
| fecha con hora y zona | — | DATETIMEOFFSET (fractional_precision=7): `TIMESTAMP(7) WITH TIME ZONE` [WARNING] +C | TIMESTAMP WITH TIME ZONE (fractional_precision=6): `TIMESTAMP(6) WITH TIME ZONE` [INFO] |
| fecha con hora UTC/local | TIMESTAMP: `TIMESTAMP` [WARNING] +C ⇄TIMESTAMP: TIMESTAMP / TIMESTAMP WITH LOCAL TIME ZONE | — | — |
| hora | TIME: `VARCHAR2(15)` [WARNING P=VARCHAR2(15)¦INTERVAL DAY TO SECOND] +C ⇄TIME: VARCHAR2(15) / INTERVAL DAY TO SECOND | TIME: `VARCHAR2(15)` [WARNING P=VARCHAR2(15)¦INTERVAL DAY TO SECOND] +C ⇄TIME: VARCHAR2(15) / INTERVAL DAY TO SECOND | TIME WITHOUT TIME ZONE (fractional_precision=6): `VARCHAR2(15)` [WARNING P=VARCHAR2(15)¦INTERVAL DAY TO SECOND] +C ⇄TIME WITHOUT TIME ZONE: VARCHAR2(15) / INTERVAL DAY TO SECOND |
| intervalo día-segundo | — | — | INTERVAL: `INTERVAL DAY TO SECOND` [WARNING P=INTERVAL DAY TO SECOND¦INTERVAL YEAR TO MONTH] +C |
| UUID | UUID: `CHAR(36)` [INFO P=CHAR(36)¦RAW(16)] ⇄UUID: CHAR(36) / RAW(16) | UNIQUEIDENTIFIER: `CHAR(36)` [INFO P=CHAR(36)¦RAW(16)] ⇄UNIQUEIDENTIFIER: CHAR(36) / RAW(16) | UUID: `CHAR(36)` [INFO P=CHAR(36)¦RAW(16)] ⇄UUID: CHAR(36) / RAW(16) |
| JSON | JSON: `CLOB` [WARNING P=CLOB¦JSON -- Oracle 21c+] +C ⇄JSON: CLOB / JSON | — | JSON: `CLOB` [WARNING P=CLOB¦JSON -- Oracle 21c+] +C ⇄JSON: CLOB / JSON<br>JSONB: `CLOB` [WARNING P=CLOB¦JSON -- Oracle 21c+] +C ⇄JSONB: CLOB / JSON |
| XML | — | XML (char_length=-1): `CLOB` [WARNING P=CLOB¦XMLType -- Oracle 12c+] +C ⇄XML: CLOB / XMLTYPE | XML: `CLOB` [WARNING P=CLOB¦XMLType -- Oracle 12c+] +C ⇄XML: CLOB / XMLTYPE |
| moneda | — | MONEY (precision=19,scale=4): `NUMBER(19,4)` [INFO] | MONEY: `NUMBER(19,4)` [WARNING] +C |
| cadena de bits n=3 | BIT (precision=3): `RAW(1)` [WARNING P=RAW(n_bytes)¦NUMBER(1,0) para BIT(1)] +C | — | BIT (char_length=3): `CHAR(3)` [WARNING] +C |
| cadena de bits n=1 | BIT (precision=1): `NUMBER(1,0)` [WARNING P=RAW(n_bytes)¦NUMBER(1,0) para BIT(1)] | — | BIT (char_length=1): `CHAR(1)` [WARNING] +C |
| tipo desconocido | FOO: `CLOB` [WARNING] +C | SQL_VARIANT: `CLOB` [WARNING] +C | FOO: `CLOB` [WARNING] +C |

### Destino mariadb

| Concepto | oracle | sqlserver | postgresql |
|---|---|---|---|
| texto variable n=100 | VARCHAR2 (char_length=100): `VARCHAR(100)` | VARCHAR (char_length=100): `VARCHAR(100)` | CHARACTER VARYING (char_length=100): `VARCHAR(100)` |
| texto variable n=1500 | VARCHAR2 (char_length=1500): `VARCHAR(1500)` | VARCHAR (char_length=1500): `VARCHAR(1500)` | CHARACTER VARYING (char_length=1500): `VARCHAR(1500)` |
| texto variable n=5000 | VARCHAR2 (char_length=5000): `VARCHAR(5000)` | VARCHAR (char_length=5000): `VARCHAR(5000)` | CHARACTER VARYING (char_length=5000): `VARCHAR(5000)` |
| texto variable n=20000 | VARCHAR2 (char_length=20000): `LONGTEXT` [WARNING] | — | CHARACTER VARYING (char_length=20000): `LONGTEXT` [WARNING] |
| texto nacional variable n=100 | NVARCHAR2 (char_length=100): `VARCHAR(100) CHARACTER SET utf8mb4` [INFO] | NVARCHAR (char_length=100): `VARCHAR(100)` [INFO] | — |
| texto nacional variable n=3000 | NVARCHAR2 (char_length=3000): `VARCHAR(3000) CHARACTER SET utf8mb4` [INFO] | NVARCHAR (char_length=3000): `VARCHAR(3000)` [INFO] | — |
| texto sin límite | CLOB: `LONGTEXT CHARACTER SET utf8mb4`<br>NCLOB: `LONGTEXT CHARACTER SET utf8mb4` | VARCHAR (char_length=-1): `LONGTEXT`<br>NVARCHAR (char_length=-1): `LONGTEXT` [INFO] | TEXT: `LONGTEXT`<br>CHARACTER VARYING: `LONGTEXT` |
| texto fijo n=10 | CHAR (char_length=10): `CHAR(10)` | CHAR (char_length=10): `CHAR(10)`<br>NCHAR (char_length=10): `CHAR(10)` [INFO] | CHARACTER (char_length=10): `CHAR(10)` |
| texto fijo n=1500 | CHAR (char_length=1500): `VARCHAR(1500)` [WARNING] | CHAR (char_length=1500): `VARCHAR(1500)` [WARNING] | CHARACTER (char_length=1500): `VARCHAR(1500)` [WARNING] |
| binario variable n=16 | RAW (char_length=16): `VARBINARY(16)` ⇄RAW(16): VARBINARY(16) / UUID | VARBINARY (char_length=16): `VARBINARY(16)` | BYTEA: `LONGBLOB` |
| binario variable n=3000 | RAW (char_length=3000): `VARBINARY(3000)` | VARBINARY (char_length=3000): `VARBINARY(3000)` | — |
| binario fijo n=300 | — | BINARY (char_length=300): `VARBINARY(300)` [WARNING] | — |
| binario sin límite | BLOB: `LONGBLOB` | VARBINARY (char_length=-1): `LONGBLOB` | BYTEA: `LONGBLOB` |
| entero 1 byte | NUMBER (precision=2,scale=0): `TINYINT` | TINYINT (precision=3): `SMALLINT` [WARNING P=SMALLINT¦TINYINT UNSIGNED] +C ⇄TINYINT: SMALLINT / TINYINT UNSIGNED | — |
| entero 4 bytes | NUMBER (precision=9,scale=0): `INT(11)` | INT (precision=10): `INT` | INTEGER (precision=32): `INT` |
| entero 8 bytes | NUMBER (precision=18,scale=0): `BIGINT` | BIGINT (precision=19): `BIGINT` | BIGINT (precision=64): `BIGINT` |
| entero sin precisión (38 dígitos) | NUMBER (scale=0): `DECIMAL(38,0)` | — | — |
| decimal (12,2) | NUMBER (precision=12,scale=2): `DECIMAL(12,2)` | DECIMAL (precision=12,scale=2): `DECIMAL(12,2)` | NUMERIC (precision=12,scale=2): `DECIMAL(12,2)` |
| decimal sin precisión | NUMBER: `DOUBLE` [WARNING] +C | DECIMAL: `DECIMAL(18,0)` | NUMERIC: `DECIMAL(38,10)` [WARNING] |
| coma flotante 4 bytes | BINARY_FLOAT: `FLOAT` [INFO] | REAL (precision=24): `FLOAT` [INFO] | REAL (precision=24): `FLOAT` [INFO] |
| coma flotante 8 bytes | BINARY_DOUBLE: `DOUBLE` | FLOAT (precision=53): `DOUBLE` [INFO] | DOUBLE PRECISION (precision=53): `DOUBLE` [INFO] |
| booleano | — | BIT: `TINYINT(1)` [INFO] | BOOLEAN: `TINYINT(1)` |
| fecha | — | DATE: `DATE` | DATE: `DATE` |
| fecha con hora sin fracciones | DATE: `DATETIME` [WARNING] +C ⇄DATE: DATETIME / DATE | SMALLDATETIME: `DATETIME` [INFO] | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=0): `DATETIME(0)` |
| fecha con hora, 3 fracciones | TIMESTAMP(3) (scale=3,fractional_precision=3): `DATETIME(3)` | DATETIME (fractional_precision=3): `DATETIME(3)`<br>DATETIME2 (fractional_precision=3): `DATETIME(3)` [INFO] | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=3): `DATETIME(3)` |
| fecha con hora, 6-7 fracciones | TIMESTAMP(6) (scale=6,fractional_precision=6): `DATETIME(6)` | DATETIME2 (fractional_precision=7): `DATETIME(6)` [INFO] | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=6): `DATETIME(6)` |
| fecha con hora y zona | TIMESTAMP(6) WITH TIME ZONE (scale=6,fractional_precision=6): `DATETIME(6)` [WARNING P=DATETIME(6)¦VARCHAR(35) -- guardar como ISO8601] +C ⇄TIMESTAMP WITH TIME ZONE: DATETIME(6) / VARCHAR(35) | DATETIMEOFFSET (fractional_precision=7): `VARCHAR(35)` [WARNING P=VARCHAR(35)¦DATETIME -- si se descarta el offset] +C ⇄DATETIMEOFFSET: VARCHAR(35) / DATETIME | TIMESTAMP WITH TIME ZONE (fractional_precision=6): `DATETIME(6)` [WARNING] +C |
| fecha con hora UTC/local | TIMESTAMP(6) WITH LOCAL TIME ZONE (scale=6,fractional_precision=6): `DATETIME(6)` [WARNING] +C ⇄TIMESTAMP WITH LOCAL TIME ZONE: DATETIME / TIMESTAMP | — | — |
| hora | — | TIME: `TIME` | TIME WITHOUT TIME ZONE (fractional_precision=6): `TIME(6)` |
| intervalo día-segundo | INTERVAL DAY(2) TO SECOND(6) (precision=2,scale=6): `BIGINT` [WARNING P=BIGINT -- microsegundos¦VARCHAR(30)] +C ⇄INTERVAL DAY TO SECOND: BIGINT / VARCHAR(30) | — | INTERVAL: `VARCHAR(30)` [WARNING] +C ⇄INTERVAL: VARCHAR(30) / BIGINT |
| intervalo año-mes | INTERVAL YEAR(2) TO MONTH (precision=2): `VARCHAR(30)` [WARNING P=VARCHAR(30)¦INT -- meses totales] +C | — | — |
| UUID | RAW (char_length=16): `VARBINARY(16)` ⇄RAW(16): VARBINARY(16) / UUID | UNIQUEIDENTIFIER: `CHAR(36)` [INFO] ⇄UNIQUEIDENTIFIER: CHAR(36) / UUID | UUID: `CHAR(36)` [INFO] ⇄UUID: CHAR(36) / UUID |
| JSON | — | — | JSON: `LONGTEXT` [WARNING P=LONGTEXT¦JSON -- MariaDB 10.2+] +C ⇄JSON: LONGTEXT / JSON<br>JSONB: `LONGTEXT` [WARNING P=LONGTEXT¦JSON -- MariaDB 10.2+] +C ⇄JSONB: LONGTEXT / JSON |
| XML | XMLTYPE: `LONGTEXT` [WARNING] +C | XML (char_length=-1): `LONGTEXT` [WARNING] +C | XML: `LONGTEXT` [WARNING] +C |
| moneda | — | MONEY (precision=19,scale=4): `DECIMAL(19,4)` [INFO] | MONEY: `DECIMAL(19,4)` [WARNING] +C |
| cadena de bits n=3 | — | — | BIT (char_length=3): `BIT(3)` [INFO] |
| cadena de bits n=1 | — | — | BIT (char_length=1): `BIT(1)` [INFO] |
| tipo desconocido | SDO_GEOMETRY: `LONGTEXT` [WARNING] +C | SQL_VARIANT: `LONGTEXT` [WARNING] +C | FOO: `LONGTEXT` [WARNING] +C |

### Destino sqlserver

| Concepto | oracle | mariadb | postgresql |
|---|---|---|---|
| texto variable n=100 | VARCHAR2 (char_length=100): `NVARCHAR(100)` [INFO] | VARCHAR (char_length=100): `NVARCHAR(100)` [INFO] | CHARACTER VARYING (char_length=100): `NVARCHAR(100)` |
| texto variable n=1500 | VARCHAR2 (char_length=1500): `NVARCHAR(1500)` [INFO] | VARCHAR (char_length=1500): `NVARCHAR(1500)` [INFO] | CHARACTER VARYING (char_length=1500): `NVARCHAR(1500)` |
| texto variable n=5000 | VARCHAR2 (char_length=5000): `NVARCHAR(MAX)` [WARNING] +C | VARCHAR (char_length=5000): `NVARCHAR(MAX)` [WARNING] +C | CHARACTER VARYING (char_length=5000): `NVARCHAR(MAX)` [WARNING] +C |
| texto variable n=20000 | VARCHAR2 (char_length=20000): `NVARCHAR(MAX)` [WARNING] +C | VARCHAR (char_length=20000): `NVARCHAR(MAX)` [WARNING] +C | CHARACTER VARYING (char_length=20000): `NVARCHAR(MAX)` [WARNING] +C |
| texto nacional variable n=100 | NVARCHAR2 (char_length=100): `NVARCHAR(100)` | — | — |
| texto nacional variable n=3000 | NVARCHAR2 (char_length=3000): `NVARCHAR(3000)` | — | — |
| texto sin límite | CLOB: `NVARCHAR(MAX)` ⇄CLOB: NVARCHAR(MAX) / VARCHAR(MAX)<br>NCLOB: `NVARCHAR(MAX)` ⇄NCLOB: NVARCHAR(MAX) / VARCHAR(MAX) | LONGTEXT (char_length=4294967295): `NVARCHAR(MAX)` ⇄LONGTEXT: NVARCHAR(MAX) / VARCHAR(MAX) | TEXT: `NVARCHAR(MAX)` ⇄TEXT: NVARCHAR(MAX) / VARCHAR(MAX)<br>CHARACTER VARYING: `NVARCHAR(MAX)` ⇄CHARACTER VARYING(MAX): NVARCHAR(MAX) / VARCHAR(MAX) |
| texto fijo n=10 | CHAR (char_length=10): `NCHAR(10)` [INFO] | CHAR (char_length=10): `NCHAR(10)` [INFO] | CHARACTER (char_length=10): `NCHAR(10)` |
| texto fijo n=1500 | CHAR (char_length=1500): `NCHAR(1500)` [INFO] | — | CHARACTER (char_length=1500): `NCHAR(1500)` |
| binario variable n=16 | RAW (char_length=16): `VARBINARY(16)` ⇄RAW(16): VARBINARY(16) / UNIQUEIDENTIFIER | VARBINARY (char_length=16): `VARBINARY(16)` | BYTEA: `VARBINARY(MAX)` |
| binario variable n=3000 | RAW (char_length=3000): `VARBINARY(3000)` | VARBINARY (char_length=3000): `VARBINARY(3000)` | — |
| binario fijo n=300 | — | BINARY (char_length=255): `BINARY(255)` | — |
| binario sin límite | BLOB: `VARBINARY(MAX)` | LONGBLOB (char_length=4294967295): `VARBINARY(MAX)` | BYTEA: `VARBINARY(MAX)` |
| entero 1 byte | NUMBER (precision=2,scale=0): `SMALLINT` | TINYINT (precision=3,display_width=4): `SMALLINT` ⇄TINYINT: SMALLINT / TINYINT | — |
| entero 4 bytes | NUMBER (precision=9,scale=0): `INT` | INT (precision=10,display_width=11): `INT` | INTEGER (precision=32): `INT` |
| entero 8 bytes | NUMBER (precision=18,scale=0): `BIGINT` | BIGINT (precision=19,display_width=20): `BIGINT` | BIGINT (precision=64): `BIGINT` |
| entero sin precisión (38 dígitos) | NUMBER (scale=0): `NUMERIC(38,0)` | — | — |
| decimal (12,2) | NUMBER (precision=12,scale=2): `NUMERIC(12,2)` | DECIMAL (precision=12,scale=2): `DECIMAL(12,2)` | NUMERIC (precision=12,scale=2): `NUMERIC(12,2)` |
| decimal sin precisión | NUMBER: `FLOAT` [WARNING] +C | DECIMAL: `DECIMAL(18,0)` | NUMERIC: `NUMERIC(38,10)` [WARNING] |
| coma flotante 4 bytes | BINARY_FLOAT: `REAL` [INFO] | FLOAT (precision=12): `REAL` | REAL (precision=24): `REAL` |
| coma flotante 8 bytes | BINARY_DOUBLE: `FLOAT(53)` | DOUBLE (precision=22): `FLOAT(53)` | DOUBLE PRECISION (precision=53): `FLOAT(53)` |
| booleano | — | TINYINT (precision=3,display_width=1): `SMALLINT` ⇄TINYINT(1): SMALLINT / BIT, TINYINT | BOOLEAN: `BIT` [INFO] |
| fecha | — | DATE: `DATE` | DATE: `DATE` |
| fecha con hora sin fracciones | DATE: `DATETIME2` [WARNING] +C ⇄DATE: DATETIME2 / DATE, DATETIME2(0) | DATETIME: `DATETIME2` | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=0): `DATETIME2(0)` |
| fecha con hora, 3 fracciones | TIMESTAMP(3) (scale=3,fractional_precision=3): `DATETIME2(3)` | DATETIME (fractional_precision=3): `DATETIME2(3)` | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=3): `DATETIME2(3)` |
| fecha con hora, 6-7 fracciones | TIMESTAMP(6) (scale=6,fractional_precision=6): `DATETIME2(6)` | DATETIME (fractional_precision=6): `DATETIME2(6)` | TIMESTAMP WITHOUT TIME ZONE (fractional_precision=6): `DATETIME2(6)` |
| fecha con hora y zona | TIMESTAMP(6) WITH TIME ZONE (scale=6,fractional_precision=6): `DATETIMEOFFSET(6)` [INFO] | — | TIMESTAMP WITH TIME ZONE (fractional_precision=6): `DATETIMEOFFSET(6)` [INFO] |
| fecha con hora UTC/local | TIMESTAMP(6) WITH LOCAL TIME ZONE (scale=6,fractional_precision=6): `DATETIME2(6)` [WARNING] +C ⇄TIMESTAMP WITH LOCAL TIME ZONE: DATETIME2 / DATETIMEOFFSET | TIMESTAMP: `DATETIME2` [WARNING] +C ⇄TIMESTAMP: DATETIME2 / DATETIMEOFFSET | — |
| hora | — | TIME: `TIME` | TIME WITHOUT TIME ZONE (fractional_precision=6): `TIME(6)` |
| intervalo día-segundo | INTERVAL DAY(2) TO SECOND(6) (precision=2,scale=6): `BIGINT` [WARNING P=BIGINT -- microsegundos¦VARCHAR(30)] +C ⇄INTERVAL DAY TO SECOND: BIGINT / VARCHAR(30) | — | INTERVAL: `VARCHAR(30)` [WARNING] +C ⇄INTERVAL: VARCHAR(30) / BIGINT |
| intervalo año-mes | INTERVAL YEAR(2) TO MONTH (precision=2): `VARCHAR(30)` [WARNING P=VARCHAR(30)¦INT -- meses totales] +C | — | — |
| UUID | RAW (char_length=16): `VARBINARY(16)` ⇄RAW(16): VARBINARY(16) / UNIQUEIDENTIFIER | UUID: `UNIQUEIDENTIFIER` | UUID: `UNIQUEIDENTIFIER` [INFO] |
| JSON | — | JSON: `NVARCHAR(MAX)` [WARNING] +C ⇄JSON: NVARCHAR(MAX) / JSON | JSON: `NVARCHAR(MAX)` [WARNING] +C ⇄JSON: NVARCHAR(MAX) / JSON<br>JSONB: `NVARCHAR(MAX)` [WARNING] +C ⇄JSONB: NVARCHAR(MAX) / JSON |
| XML | XMLTYPE: `XML` [INFO P=XML¦NVARCHAR(MAX)] ⇄XMLTYPE: XML / NVARCHAR(MAX) | — | XML: `XML` [INFO] |
| moneda | — | — | MONEY: `MONEY` [INFO] |
| cadena de bits n=3 | — | BIT (precision=3): `BIT` [WARNING] +C | BIT (char_length=3): `BIT` [WARNING P=BIT -- si n=1¦VARBINARY(n) -- si n>1] +C |
| cadena de bits n=1 | — | BIT (precision=1): `BIT` [WARNING] +C | BIT (char_length=1): `BIT` [WARNING P=BIT -- si n=1¦VARBINARY(n) -- si n>1] +C |
| tipo desconocido | SDO_GEOMETRY: `NVARCHAR(MAX)` [WARNING] +C | FOO: `NVARCHAR(MAX)` [WARNING] +C | FOO: `NVARCHAR(MAX)` [WARNING] +C |

### Destino postgresql

| Concepto | oracle | mariadb | sqlserver |
|---|---|---|---|
| texto variable n=100 | VARCHAR2 (char_length=100): `VARCHAR(100)` | VARCHAR (char_length=100): `VARCHAR(100)` | VARCHAR (char_length=100): `VARCHAR(100)` |
| texto variable n=1500 | VARCHAR2 (char_length=1500): `VARCHAR(1500)` | VARCHAR (char_length=1500): `VARCHAR(1500)` | VARCHAR (char_length=1500): `VARCHAR(1500)` |
| texto variable n=5000 | VARCHAR2 (char_length=5000): `VARCHAR(5000)` | VARCHAR (char_length=5000): `VARCHAR(5000)` | VARCHAR (char_length=5000): `VARCHAR(5000)` |
| texto variable n=20000 | VARCHAR2 (char_length=20000): `VARCHAR(20000)` | VARCHAR (char_length=20000): `VARCHAR(20000)` | — |
| texto nacional variable n=100 | NVARCHAR2 (char_length=100): `VARCHAR(100)` [INFO] | — | NVARCHAR (char_length=100): `VARCHAR(100)` [INFO] |
| texto nacional variable n=3000 | NVARCHAR2 (char_length=3000): `VARCHAR(3000)` [INFO] | — | NVARCHAR (char_length=3000): `VARCHAR(3000)` [INFO] |
| texto sin límite | CLOB: `TEXT`<br>NCLOB: `TEXT` | LONGTEXT (char_length=4294967295): `TEXT` | VARCHAR (char_length=-1): `TEXT`<br>NVARCHAR (char_length=-1): `TEXT` [INFO] |
| texto fijo n=10 | CHAR (char_length=10): `CHAR(10)` | CHAR (char_length=10): `CHAR(10)` | CHAR (char_length=10): `CHAR(10)`<br>NCHAR (char_length=10): `CHAR(10)` [INFO] |
| texto fijo n=1500 | CHAR (char_length=1500): `CHAR(1500)` | — | CHAR (char_length=1500): `CHAR(1500)` |
| binario variable n=16 | RAW (char_length=16): `BYTEA` ⇄RAW(16): BYTEA / UUID | VARBINARY (char_length=16): `BYTEA` | VARBINARY (char_length=16): `BYTEA` |
| binario variable n=3000 | RAW (char_length=3000): `BYTEA` | VARBINARY (char_length=3000): `BYTEA` | VARBINARY (char_length=3000): `BYTEA` |
| binario fijo n=300 | — | BINARY (char_length=255): `BYTEA` [INFO] | BINARY (char_length=300): `BYTEA` [INFO] |
| binario sin límite | BLOB: `BYTEA` | LONGBLOB (char_length=4294967295): `BYTEA` | VARBINARY (char_length=-1): `BYTEA` |
| entero 1 byte | NUMBER (precision=2,scale=0): `SMALLINT` | TINYINT (precision=3,display_width=4): `SMALLINT` [INFO] | TINYINT (precision=3): `SMALLINT` [INFO] |
| entero 4 bytes | NUMBER (precision=9,scale=0): `INTEGER` | INT (precision=10,display_width=11): `INTEGER` | INT (precision=10): `INTEGER` |
| entero 8 bytes | NUMBER (precision=18,scale=0): `BIGINT` | BIGINT (precision=19,display_width=20): `BIGINT` | BIGINT (precision=19): `BIGINT` |
| entero sin precisión (38 dígitos) | NUMBER (scale=0): `NUMERIC(38,0)` | — | — |
| decimal (12,2) | NUMBER (precision=12,scale=2): `NUMERIC(12,2)` | DECIMAL (precision=12,scale=2): `NUMERIC(12,2)` | DECIMAL (precision=12,scale=2): `NUMERIC(12,2)` |
| decimal sin precisión | NUMBER: `DOUBLE PRECISION` [WARNING] +C | DECIMAL: `NUMERIC(18,0)` | DECIMAL: `NUMERIC(18,0)` |
| coma flotante 4 bytes | BINARY_FLOAT: `REAL` [INFO] | FLOAT (precision=12): `REAL` | REAL (precision=24): `REAL` [INFO] |
| coma flotante 8 bytes | BINARY_DOUBLE: `DOUBLE PRECISION` | DOUBLE (precision=22): `DOUBLE PRECISION` | FLOAT (precision=53): `DOUBLE PRECISION` [INFO] |
| booleano | — | TINYINT (precision=3,display_width=1): `SMALLINT` [INFO] ⇄TINYINT(1): SMALLINT / BOOLEAN | BIT: `BOOLEAN` [INFO] |
| fecha | — | DATE: `DATE` | DATE: `DATE` |
| fecha con hora sin fracciones | DATE: `TIMESTAMP` [WARNING] +C ⇄DATE: TIMESTAMP / DATE, TIMESTAMP(0) | DATETIME: `TIMESTAMP` | SMALLDATETIME: `TIMESTAMP` [INFO] |
| fecha con hora, 3 fracciones | TIMESTAMP(3) (scale=3,fractional_precision=3): `TIMESTAMP(3)` | DATETIME (fractional_precision=3): `TIMESTAMP(3)` | DATETIME (fractional_precision=3): `TIMESTAMP(3)` [INFO]<br>DATETIME2 (fractional_precision=3): `TIMESTAMP(3)` [INFO] |
| fecha con hora, 6-7 fracciones | TIMESTAMP(6) (scale=6,fractional_precision=6): `TIMESTAMP(6)` | DATETIME (fractional_precision=6): `TIMESTAMP(6)` | DATETIME2 (fractional_precision=7): `TIMESTAMP(6)` [INFO] |
| fecha con hora y zona | TIMESTAMP(6) WITH TIME ZONE (scale=6,fractional_precision=6): `TIMESTAMPTZ(6)` [INFO] | — | DATETIMEOFFSET (fractional_precision=7): `TIMESTAMPTZ(6)` [INFO] |
| fecha con hora UTC/local | TIMESTAMP(6) WITH LOCAL TIME ZONE (scale=6,fractional_precision=6): `TIMESTAMPTZ(6)` [INFO] ⇄TIMESTAMP WITH LOCAL TIME ZONE: TIMESTAMPTZ / TIMESTAMP | TIMESTAMP: `TIMESTAMPTZ` [INFO] ⇄TIMESTAMP: TIMESTAMPTZ / TIMESTAMP | — |
| hora | — | TIME: `TIME` | TIME: `TIME` |
| intervalo día-segundo | INTERVAL DAY(2) TO SECOND(6) (precision=2,scale=6): `INTERVAL` [INFO] | — | — |
| intervalo año-mes | INTERVAL YEAR(2) TO MONTH (precision=2): `INTERVAL` [INFO] | — | — |
| UUID | RAW (char_length=16): `BYTEA` ⇄RAW(16): BYTEA / UUID | UUID: `UUID` | UNIQUEIDENTIFIER: `UUID` [INFO] |
| JSON | — | JSON: `JSONB` [INFO P=JSONB¦JSON] ⇄JSON: JSONB / JSON | — |
| XML | XMLTYPE: `XML` [INFO P=XML¦TEXT] ⇄XMLTYPE: XML / TEXT | — | XML (char_length=-1): `XML` [INFO] |
| moneda | — | — | MONEY (precision=19,scale=4): `NUMERIC(19,4)` [INFO P=NUMERIC(19,4)¦MONEY -- tipo nativo PostgreSQL] ⇄MONEY: NUMERIC(19,4) / MONEY |
| cadena de bits n=3 | — | BIT (precision=3): `BIT(3)` | — |
| cadena de bits n=1 | — | BIT (precision=1): `BIT(1)` | — |
| tipo desconocido | SDO_GEOMETRY: `TEXT` [WARNING] +C | FOO: `TEXT` [WARNING] +C | SQL_VARIANT: `TEXT` [WARNING] +C |

### Destino oracle con `oracle_max_string_size=32767`

| Concepto | mariadb | sqlserver | postgresql |
|---|---|---|---|
| texto variable n=5000 | VARCHAR (char_length=5000): `VARCHAR2(5000 CHAR)` | VARCHAR (char_length=5000): `VARCHAR2(5000 CHAR)` | CHARACTER VARYING (char_length=5000): `VARCHAR2(5000 CHAR)` |
| texto variable n=20000 | VARCHAR (char_length=20000): `VARCHAR2(20000 CHAR)` [INFO] | — | CHARACTER VARYING (char_length=20000): `VARCHAR2(20000 CHAR)` [INFO] |
| texto nacional variable n=3000 | — | NVARCHAR (char_length=3000): `NVARCHAR2(3000)` [INFO] | — |
| binario variable n=3000 | VARBINARY (char_length=3000): `RAW(3000)` [WARNING P=RAW(n) si n<=2000¦BLOB si n>2000] +C | VARBINARY (char_length=3000): `RAW(3000)` [WARNING P=RAW(n) si n<=2000¦BLOB si n>2000 o MAX] +C | — |
| texto fijo n=1500 | — | CHAR (char_length=1500): `CHAR(1500)` | CHARACTER (char_length=1500): `CHAR(1500)` |

## C. Comprobaciones automáticas

### C.1 `TypeChoice.default` distinto del tipo emitido

- `mariadb→oracle` `DATETIME (fractional_precision=3)`: emite `TIMESTAMP(3)`, pero `TypeChoice[DATETIME].default` = `DATE` (el aviso `TYPE_CHOICE_AVAILABLE` lista ese default en `proposals[0]`)
- `mariadb→oracle` `DATETIME (fractional_precision=6)`: emite `TIMESTAMP(6)`, pero `TypeChoice[DATETIME].default` = `DATE` (el aviso `TYPE_CHOICE_AVAILABLE` lista ese default en `proposals[0]`)
- `oracle→mariadb` `TIMESTAMP(6) WITH LOCAL TIME ZONE (scale=6,fractional_precision=6)`: emite `DATETIME(6)`, pero `TypeChoice[TIMESTAMP WITH LOCAL TIME ZONE].default` = `DATETIME` (el aviso `TYPE_CHOICE_AVAILABLE` lista ese default en `proposals[0]`)
- `oracle→sqlserver` `TIMESTAMP(6) WITH LOCAL TIME ZONE (scale=6,fractional_precision=6)`: emite `DATETIME2(6)`, pero `TypeChoice[TIMESTAMP WITH LOCAL TIME ZONE].default` = `DATETIME2` (el aviso `TYPE_CHOICE_AVAILABLE` lista ese default en `proposals[0]`)
- `oracle→postgresql` `TIMESTAMP(6) WITH LOCAL TIME ZONE (scale=6,fractional_precision=6)`: emite `TIMESTAMPTZ(6)`, pero `TypeChoice[TIMESTAMP WITH LOCAL TIME ZONE].default` = `TIMESTAMPTZ` (el aviso `TYPE_CHOICE_AVAILABLE` lista ese default en `proposals[0]`)

### C.2 Entradas de mapa Oracle que no se alcanzan

El transformer busca `source_type.split('(')[0]`: `TIMESTAMP(6) WITH TIME ZONE` → `TIMESTAMP`;
`INTERVAL DAY(2) TO SECOND(6)` → `INTERVAL DAY` (sin entrada → tipo desconocido). `NUMBER` se resuelve
antes con `resolve_number_type*` y nunca llega al mapa.

- `type_map_oracle_to_mariadb.TIMESTAMP WITH TIME ZONE` → `DATETIME(6)` [WARNING]: no se alcanza
- `type_map_oracle_to_mariadb.TIMESTAMP WITH LOCAL TIME ZONE` → `DATETIME(6)` [WARNING]: no se alcanza
- `type_map_oracle_to_mariadb.INTERVAL DAY TO SECOND` → `BIGINT` [WARNING]: no se alcanza
- `type_map_oracle_to_mariadb.INTERVAL YEAR TO MONTH` → `VARCHAR(30)` [WARNING]: no se alcanza
- `type_map_oracle_to_mariadb.NUMBER` → `DOUBLE` [WARNING]: no se alcanza
- `type_map_oracle_to_postgresql.TIMESTAMP WITH TIME ZONE` → `TIMESTAMPTZ` [INFO]: no se alcanza
- `type_map_oracle_to_postgresql.TIMESTAMP WITH LOCAL TIME ZONE` → `TIMESTAMPTZ` [INFO]: no se alcanza
- `type_map_oracle_to_postgresql.INTERVAL DAY TO SECOND` → `INTERVAL` [INFO]: no se alcanza
- `type_map_oracle_to_postgresql.INTERVAL YEAR TO MONTH` → `INTERVAL` [INFO]: no se alcanza
- `type_map_oracle_to_postgresql.NUMBER` → `DOUBLE PRECISION` [WARNING]: no se alcanza
- `type_map_oracle_to_sqlserver.TIMESTAMP WITH TIME ZONE` → `DATETIMEOFFSET` [INFO]: no se alcanza
- `type_map_oracle_to_sqlserver.TIMESTAMP WITH LOCAL TIME ZONE` → `DATETIME2` [WARNING]: no se alcanza
- `type_map_oracle_to_sqlserver.INTERVAL DAY TO SECOND` → `BIGINT` [WARNING]: no se alcanza
- `type_map_oracle_to_sqlserver.INTERVAL YEAR TO MONTH` → `VARCHAR(30)` [WARNING]: no se alcanza
- `type_map_oracle_to_sqlserver.NUMBER` → `FLOAT` [WARNING]: no se alcanza
