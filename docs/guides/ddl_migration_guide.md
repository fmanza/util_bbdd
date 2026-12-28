# Guía: Migración DDL entre motores

## 1. Objetivo

Generar automáticamente el script de creación de estructura (DDL) de un esquema completo de un
motor para ejecutarlo en otro, adaptando tipos, autoincremento y FKs circulares al dialecto
destino. Es un **how-to operativo**; para casos de uso y reglas de negocio por motor, ver la
documentación funcional de migración (p. ej. [Oracle como origen](../functional/migrate_oracle_source.md))
y la [referencia técnica](../api/migrate_oracle_source.md).

La migración produce **solo DDL** (estructura), no copia filas. Para mover los datos una vez creada
la estructura, usa la [guía de volcado de datos](dump_guide.md).

**Motores soportados** (origen ≠ destino: cualquier par de dos motores distintos, 5 × 4 = 20 flujos; en código,
`MigrationPlanner.supported_sources()` y `supported_targets()`):

| Rol | Motores |
|---|---|
| Origen | `oracle`, `mariadb`, `mysql`, `sqlserver`, `postgresql` |
| Destino | `oracle`, `mariadb`, `mysql`, `sqlserver`, `postgresql` |

## 2. Requisitos Previos

- Python 3.15+ con `util_bbdd` y el driver del motor **origen** instalado (ver [Instalación](../installation.md)).
- Un `SyncDatabaseManager` **activo** del motor origen (o un `MetadataSource`) con permiso para leer su catálogo: el
  usuario debe ver los objetos del schema (en Oracle, en las vistas `ALL_*` del owner).
- El nombre del **schema/owner** a migrar (en Oracle, en mayúsculas; en SQL Server, el schema, p. ej. `dbo`; en
  MariaDB/MySQL, la base de datos).
- Opcional: un manager del motor **destino** si se desea ejecutar el DDL directamente.

## 3. Pasos

### 3.1 Conectar al motor origen

```python
from util_bbdd.managers import SyncDatabaseManager

source = SyncDatabaseManager("oracle", {
    "host": "ora-prod", "port": 1521, "service_name": "ORCL",
    "user": "hr", "password": "<reemplazar>",
})
```

### 3.2 Configurar el planificador

`MigrationPlanner` valida la configuración en el constructor (lanza `ValueError` si el par
origen/destino no es válido). Los parámetros opcionales dependen del destino:

```python
from util_bbdd.migrate import MigrationPlanner

planner = MigrationPlanner(
    source_engine="oracle",
    target_engine="mariadb",
    number_fallback="DOUBLE",   # tipo para NUMBER Oracle sin precisión
    charset="utf8mb4",                  # opcional, solo MariaDB/MySQL; sin indicarlo, el de la base
    collation="utf8mb4_uca1400_ai_ci",  # opcional; requiere MariaDB ≥ 10.10
)
```

Variaciones según destino:

```python
# Oracle → SQL Server
planner = MigrationPlanner(
    source_engine="oracle", target_engine="sqlserver",
    sql_server_collation="SQL_Latin1_General_CP1_CI_AS",  # opcional
)

# Oracle → PostgreSQL
planner = MigrationPlanner(
    source_engine="oracle", target_engine="postgresql",
    pg_schema="hr",  # emite SET search_path = hr;
)
```

**Elegir el tipo destino (6.0.0).** Para algunos tipos (sobre todo de fecha y hora) no hay una única traducción correcta: por
ejemplo, `DATETIME` de MariaDB/MySQL a Oracle puede ir a `DATE` (sin fracciones de segundo) o a `TIMESTAMP`. Con
`type_overrides` se elige el tipo destino por tipo origen; `MigrationPlanner.type_choices(origen, destino)` lista los
tipos con alternativas (tipo origen, destino por defecto, alternativas, `code` estable y motivo) para pintar un selector.

```python
from util_bbdd.migrate import MigrationPlanner

for choice in MigrationPlanner.type_choices("mariadb", "oracle"):
    print(choice.source_type, choice.default, choice.alternatives)
# DATETIME DATE ('TIMESTAMP',)
# JSON CLOB ('JSON',)
# LONGTEXT CLOB ('VARCHAR2(4000 CHAR)', 'VARCHAR2(32767 CHAR)')
# MEDIUMTEXT CLOB ('VARCHAR2(4000 CHAR)', 'VARCHAR2(32767 CHAR)')
# TEXT CLOB ('VARCHAR2(4000 CHAR)', 'VARCHAR2(32767 CHAR)')
# TIME VARCHAR2(15) ('INTERVAL DAY TO SECOND',)
# TIMESTAMP TIMESTAMP ('TIMESTAMP WITH LOCAL TIME ZONE',)
# TINYINT(1) NUMBER(3,0) ('NUMBER(1,0)', 'BOOLEAN')

# 9.2.0: con el MAX_STRING_SIZE de la BD Oracle destino, sin lo que exige EXTENDED
MigrationPlanner.type_choices("mariadb", "oracle", oracle_max_string_size=4000)  # TEXT: ('VARCHAR2(4000 CHAR)',)

planner = MigrationPlanner("mariadb", "oracle", type_overrides={"DATETIME": "TIMESTAMP"})

# 9.1.0: con la versión del destino, solo las alternativas que existen en ella
[c.source_type for c in MigrationPlanner.type_choices("postgresql", "oracle", target_version="19")]
# ['TEXT', 'TIME WITHOUT TIME ZONE', 'XML']   (sin BOOLEAN, de 23ai, ni JSON, de 21c)
```

| Par | Tipo origen | Por defecto | Alternativas |
|---|---|---|---|
| MariaDB/MySQL → Oracle | `DATETIME` | `DATE`; `TIMESTAMP(n)` si la columna es `DATETIME(n)` con `n > 0` | `TIMESTAMP` |
| MariaDB/MySQL → Oracle | `TIME` | `VARCHAR2(15)` | `INTERVAL DAY TO SECOND` |
| MariaDB/MySQL → Oracle | `TIMESTAMP` | `TIMESTAMP` | `TIMESTAMP WITH LOCAL TIME ZONE` |
| SQL Server → Oracle | `DATETIME` | `TIMESTAMP(3)` | `DATE` |
| SQL Server → Oracle | `TIME` | `VARCHAR2(15)` | `INTERVAL DAY TO SECOND` |
| Oracle → MariaDB/MySQL | `DATE` | `DATETIME` | `DATE` |
| Oracle → PostgreSQL | `DATE` | `TIMESTAMP` | `DATE`, `TIMESTAMP(0)` |
| Oracle → SQL Server | `DATE` | `DATETIME2` | `DATE`, `DATETIME2(0)` |
| MariaDB/MySQL → PostgreSQL | `TIMESTAMP` | `TIMESTAMPTZ` | `TIMESTAMP` |
| MariaDB/MySQL → SQL Server | `TIMESTAMP` | `DATETIME2` | `DATETIMEOFFSET` |
| MariaDB/MySQL → SQL Server | `TINYINT` | `SMALLINT` (9.1.0; antes `TINYINT`, 0–255, y los negativos fallaban) | `TINYINT` (si la columna no tiene negativos) |
| SQL Server → MariaDB/MySQL | `DATETIMEOFFSET` | `VARCHAR(35)` | `DATETIME` |
| SQL Server → MariaDB/MySQL | `TINYINT` | `SMALLINT` | `TINYINT UNSIGNED` |
| Oracle → MariaDB/MySQL | `TIMESTAMP WITH TIME ZONE` | `DATETIME(6)` (hasta 9.2.0 también hacia PostgreSQL y SQL Server, sin aviso; desde 9.2.1, `TIMESTAMPTZ` y `DATETIMEOFFSET`) | `VARCHAR(35)` |
| MariaDB/MySQL → Oracle | `JSON` | `CLOB` | `JSON` (Oracle 21c+) |
| PostgreSQL → Oracle | `JSON`, `JSONB` | `CLOB` | `JSON` (Oracle 21c+) |
| PostgreSQL → Oracle | `TIME WITHOUT TIME ZONE` | `VARCHAR2(15)` | `INTERVAL DAY TO SECOND` |
| PostgreSQL / SQL Server → Oracle | `XML` | `CLOB` | `XMLTYPE` |
| Oracle → PostgreSQL | `XMLTYPE` | `XML` | `TEXT` |
| Oracle → SQL Server | `XMLTYPE` | `XML` | `NVARCHAR(MAX)` |
| MariaDB/MySQL → PostgreSQL | `JSON` | `JSONB` | `JSON` |
| PostgreSQL → MariaDB/MySQL | `JSON` | `LONGTEXT` | `JSON` |
| SQL Server → PostgreSQL | `MONEY` | `NUMERIC(19,4)` | `MONEY` |
| PostgreSQL, MariaDB/MySQL, SQL Server → Oracle (9.1.0) | `TEXT`, `MEDIUMTEXT`, `LONGTEXT`, `NTEXT` | `CLOB` | `VARCHAR2(4000 CHAR)` (si todos los valores caben: admite `=`, `GROUP BY` e índice); `VARCHAR2(32767 CHAR)` (solo con `oracle_max_string_size=32767`, `MAX_STRING_SIZE=EXTENDED`) |
| Oracle, PostgreSQL, MariaDB/MySQL → SQL Server (9.1.0) | `CLOB`, `NCLOB`, `TEXT`, `MEDIUMTEXT`, `LONGTEXT` | `NVARCHAR(MAX)` | `VARCHAR(MAX)` (solo con collation `*_UTF8`, SQL Server 2019+) |
| PostgreSQL, SQL Server → MariaDB (9.1.0) | `UUID`, `UNIQUEIDENTIFIER` | `CHAR(36)` | `UUID` (MariaDB 10.7+; MySQL no lo tiene) |
| PostgreSQL → MariaDB/MySQL (9.1.0) | `JSONB` | `LONGTEXT` | `JSON` (MariaDB 10.2+, MySQL 5.7+) |
| PostgreSQL, MariaDB/MySQL → SQL Server (9.7.0) | `TEXT`, `MEDIUMTEXT`, `LONGTEXT`, `CHARACTER VARYING` sin longitud | `NVARCHAR(MAX)` | `NVARCHAR(450)` (admite clave e índice) |
| PostgreSQL → MariaDB/MySQL (9.7.0) | `TEXT`, `CHARACTER VARYING` sin longitud | `LONGTEXT` | `VARCHAR(255)` (admite clave primaria y, en MySQL, índice) |
| PostgreSQL, MariaDB/MySQL → SQL Server (9.1.0) | `JSON`, `JSONB` | `NVARCHAR(MAX)` | `JSON` (SQL Server 2025) |
| PostgreSQL, SQL Server → Oracle (9.1.0) | `BOOLEAN`, `BIT` | `NUMBER(1,0)` | `BOOLEAN` (Oracle 23ai) |
| MariaDB/MySQL → PostgreSQL (9.1.0) | `TINYINT(1)` | `SMALLINT` | `BOOLEAN` (si la columna solo guarda 0 y 1) |
| MariaDB/MySQL → SQL Server (9.1.0) | `TINYINT(1)` | `SMALLINT` | `BIT`, `TINYINT` |
| MariaDB/MySQL → Oracle (9.1.0) | `TINYINT(1)` | `NUMBER(3,0)` | `NUMBER(1,0)`, `BOOLEAN` (Oracle 23ai) |
| SQL Server → Oracle (9.1.0) | `NVARCHAR(MAX)`, `VARCHAR(MAX)` | `CLOB` | `VARCHAR2(4000 CHAR)` |
| MariaDB/MySQL → Oracle (9.3.0) | `BIT(1)` | `NUMBER(1,0)` | `BOOLEAN` (Oracle 23ai), `CHAR(1)` (`'0'`/`'1'`) |
| PostgreSQL → Oracle (9.3.0) | `BIT(1)` | `CHAR(1)` (`'0'`/`'1'`) | `NUMBER(1,0)`, `BOOLEAN` (Oracle 23ai) |
| Oracle → PostgreSQL / SQL Server / MariaDB (9.1.0) | `RAW(16)` | `BYTEA` / `VARBINARY(16)` | `UUID` / `UNIQUEIDENTIFIER` / `UUID` (MariaDB 10.7+) ⇄ |
| PostgreSQL, SQL Server → Oracle (9.1.0) | `UUID`, `UNIQUEIDENTIFIER` | `CHAR(36)` | `RAW(16)` ⇄ |
| PostgreSQL, SQL Server → Oracle (9.1.0) | `BOOLEAN`, `BIT` | `NUMBER(1,0)` | `CHAR(1)` (`'1'`/`'0'`) ⇄ |
| Oracle → MariaDB/MySQL, SQL Server (9.1.0) | `INTERVAL DAY TO SECOND` | `BIGINT` (microsegundos) | `VARCHAR(30)` (ISO 8601, `P1DT2H3M4S`) ⇄ |
| PostgreSQL → MariaDB/MySQL, SQL Server (9.1.0) | `INTERVAL` | `VARCHAR(30)` (ISO 8601) | `BIGINT` (microsegundos) ⇄ |
| SQL Server → Oracle (9.2.0) | `NVARCHAR(>2000)`, `NCHAR(>2000)` | `NCLOB` | `VARCHAR2(n CHAR)` (solo con `oracle_max_string_size=4000`; hasta 4000 bytes) |
| MariaDB/MySQL → PostgreSQL / SQL Server / Oracle (9.2.0) | `ENUM` | `TEXT` / `NVARCHAR(255)` / `VARCHAR2(255 CHAR)` | `VARCHAR(n) CHECK` / `NVARCHAR(n) CHECK` / `VARCHAR2(n CHAR) CHECK` |

⇄: la alternativa convierte los valores al copiar los datos (`TypeChoice.value_adapters`, 9.1.0); `BulkCrud` y
`DumpOrchestrator` lo hacen solos según el tipo de la columna destino. Los 16 bytes de un `RAW(16)` se leen en orden
RFC 4122 (el de `SYS_GUID()` y el de `uuid.UUID(bytes=…)`).

`n` es la longitud de cada columna: la declarada (`NVARCHAR(3000)`) o, en un `ENUM`, la de su valor más largo. La
alternativa `... CHECK` de un `ENUM` (9.2.0) añade `CHECK (columna IN (...))` con sus valores, que rechaza cualquier otro;
`CanonicalColumn.enum_values` guarda los valores del origen y `check_values` los del `CHECK`. `SET` no tiene elección (un
`CHECK` de conjuntos no es fiable) y sigue como texto. Hacia SQL Server y Oracle, el texto de 255 crece si el valor más
largo no cabe (en un `SET`, todos sus valores separados por comas); si pasa de 4000, es `NVARCHAR(MAX)` o `CLOB` (11.2.0).

Los `proposals` de los avisos que no están en la tabla piden trabajo manual (`CHECK`, `CREATE TYPE … AS ENUM`, tipos
espaciales) o ya se aplican solos según la longitud (`VARBINARY` > 2000): siguen siendo solo texto del
aviso.

- La elección es por tipo origen, para todas las columnas de ese tipo (una FK y su columna referenciada reciben el
  mismo tipo). Las claves y los valores no distinguen mayúsculas ni parámetros (`"datetime(3)"` vale como `DATETIME`),
  salvo las claves con parámetros del catálogo (9.1.0): `TINYINT(1)`, `NVARCHAR(MAX)`/`VARCHAR(MAX)` y `BIT(1)` (9.3.0)
  son elecciones propias y ganan a la del tipo base (`{"TINYINT": "TINYINT"}` no cambia las columnas `tinyint(1)`, y
  `{"BIT(1)": "CHAR(1)"}` no cambia las `BIT(12)`). Al volcar, el bit de `BIT(1)` se convierte según el tipo
  elegido (`'1'` → `True`, `1` o `'1'`).
- **Fechas con zona de Oracle al volcar (9.2.1)**: `python-oracledb` entrega `TIMESTAMP WITH TIME ZONE` sin zona. Para
  copiarlo a `TIMESTAMPTZ` o `DATETIMEOFFSET` conservando el instante, usa `DumpConfig(timezone_policy="utc")`; con
  `"naive"` (por defecto) la vista previa avisa con `TYPE_TZ_LOSS`.
- Las alternativas con fracciones de segundo (`TIMESTAMP`, `INTERVAL DAY TO SECOND`, `DATETIMEOFFSET`, `DATETIME`)
  llevan la precisión de cada columna origen (`DATETIME(3)` → `TIMESTAMP(3)`), acotada al máximo del destino.
- Un tipo sin alternativas o una alternativa que no está en la tabla → `ValueError` en el constructor.
- **`MAX_STRING_SIZE` (9.2.0)**: `type_choices(..., oracle_max_string_size=4000)` no ofrece `VARCHAR2(32767 CHAR)`, que
  exige `MAX_STRING_SIZE=EXTENDED`; sin el argumento (o con `32767`) se ofrece. El aviso `TYPE_CHOICE_AVAILABLE` del plan
  sigue el `oracle_max_string_size` del planificador. Elegirla con `4000` sigue dando `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`.
- **Texto nacional largo hacia Oracle (9.2.0)**: de SQL Server con `oracle_max_string_size=4000`, `NVARCHAR(n)` y
  `NCHAR(n)` de 2001 a 4000 caracteres van a `NCLOB`; las claves `NVARCHAR(>2000)` y `NCHAR(>2000)` ofrecen
  `VARCHAR2(n CHAR)` (en línea: admite `=`, `GROUP BY` e índice). `n` es la longitud de cada columna: en
  `column_overrides` se escribe `"VARCHAR2(n CHAR)"` o esa longitud (`"VARCHAR2(3000 CHAR)"`), y en `type_overrides`
  solo `n`. Sigue limitado a 4000 bytes: con `AL32UTF8` y texto con caracteres de varios bytes puede no caber, así que
  conviene perfilar antes (`DumpConfig(profile_data=True)`). Con `32767` no hay elección: la columna ya es `NVARCHAR2(n)`.
- **Binarios hacia Oracle (9.2.0)**: `VARBINARY(n)`/`BINARY(n)` van a `RAW(n)` mientras quepan (2000 bytes con
  `oracle_max_string_size=4000`, 32767 con `32767`) y si no a `BLOB`, con aviso `ORACLE_LENGTH_EXCEEDED`.
  `TINYBLOB` de MariaDB/MySQL (255 bytes) va a `RAW(255)`, como `TINYTEXT` a `VARCHAR2(255)` (9.3.0; antes `BLOB`).
  `BLOB` y `MEDIUMBLOB` siguen en `BLOB`: no caben en `RAW` ni con `32767`.
- **Versión mínima (9.1.0)**: `TypeChoice.min_version` da, por alternativa, la versión del destino desde la que existe
  (`None`: cualquiera). `type_choices()` no ofrece las que el motor destino no tiene (`UUID` hacia MySQL) y, con
  `target_version`, tampoco las de una versión posterior. `MigrationPlanner(..., target_version="10.6")` rechaza esa
  alternativa en `type_overrides` (`MIGRATE_TYPE_OVERRIDE_UNAVAILABLE`); sin `target_version` solo se comprueba el motor.
- Cada columna cambiada lleva un aviso `TYPE_OVERRIDDEN` (`INFO`) en lugar del aviso del mapeo; `plan.type_overrides`
  guarda la elección y viaja en `to_dict()`/`from_dict()`.
- **Por columna (9.1.0)**: `column_overrides={"TABLA.COLUMNA": tipo}` (o `"ESQUEMA.TABLA.COLUMNA"`, con los nombres del
  origen) elige el tipo de una sola columna y gana a `type_overrides`. Admite las mismas alternativas, las del tipo origen
  de la columna. La columna se busca en `plan()`, primero con las mayúsculas exactas y si no sin distinguirlas:
  - una que no existe: `MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN`;
  - una FK hacia otra tabla del esquema: `MIGRATE_COLUMN_OVERRIDE_FK_COLUMN`, porque toma el tipo de la columna
    referenciada (elige el tipo en esa);
  - una sin alternativas: `MIGRATE_COLUMN_OVERRIDE_NO_CHOICES`;
  - un tipo que no es una alternativa: `MIGRATE_COLUMN_OVERRIDE_INVALID` o `MIGRATE_COLUMN_OVERRIDE_UNAVAILABLE`.

  Cada columna con alternativas (salvo las FK internas) lleva un aviso `TYPE_CHOICE_AVAILABLE` (`INFO`) con el tipo por
  defecto y las alternativas en `proposals`, para pintar un selector por columna. `plan.column_overrides` viaja en
  `to_dict()`/`from_dict()`; sin la opción, el DDL y la huella no cambian.

```python
planner = MigrationPlanner("mariadb", "oracle", column_overrides={"PEDIDOS.BAJA": "DATE"})
```
- **Cambio de comportamiento en 6.0.0**: sin `type_overrides`, `DATETIME(n)` de MariaDB/MySQL con fracciones va a
  `TIMESTAMP(n)` y `DATETIME` de SQL Server a `TIMESTAMP(3)` (hasta 5.10.0 iban a `DATE` y se perdían las fracciones).
- **Límites de longitud del destino (9.3.0)**: el plan ya no emite tipos que el destino rechaza. Cada cambio lleva un
  aviso `WARNING` con el límite.
  - **MariaDB/MySQL**: `CHAR(n)`/`BINARY(n)` por encima de 255 pasan a `VARCHAR(n)`/`VARBINARY(n)`, y se pierde el
    relleno con espacios. Un `VARCHAR(n)` que no cabe pasa a `LONGTEXT`. El límite es `(65535 - 3) / bytes por
    carácter` del `charset` del planificador: 16383 en `utf8mb4`, 21844 en `utf8` y 65532 en `latin1`. Lo cumplen
    Oracle, SQL Server y PostgreSQL como origen.
  - **`VARBINARY`** admite hasta 65532 bytes. Por encima pasa a `LONGBLOB`.
  - **Límite por fila (9.3.0)**: MariaDB y MySQL rechazan con el error 1118 una tabla cuya fila no cabe, y hay dos
    límites:
    - **65535 bytes por fila**, con cualquier motor de almacenamiento. Un `VARCHAR(n)` cuenta `n` por los bytes por
      carácter del `charset`, más 1 o 2; un `TEXT` o `BLOB`, entre 9 y 12. Con utf8mb4 y una PK `INT` ya no cabe un
      `VARCHAR(16383)`.
    - **La página de InnoDB**, unos 8100 bytes de dato en línea (página de 16 KB y `innodb_strict_mode`, los valores
      por defecto). En MariaDB, un `VARCHAR` de hasta 255 bytes cuenta entero y uno más largo o un `TEXT`, 21 bytes.
      Bastan 33 `VARCHAR(63)` en utf8mb4 para pasarlo. En MySQL cada columna variable cuenta como mucho 41 bytes.

    Con `mariadb_row_size="fit"` (por defecto), el plan pasa columnas `VARCHAR`, `CHAR`, `VARBINARY` o `BINARY` a
    `TEXT`/`BLOB` hasta que la fila cabe. Va primero la que más bytes libera y, en empate, la última. Cada una lleva el
    aviso `TYPE_ROW_SIZE_TEXT`: los datos caben igual, pero se pierde la longitud máxima y, en `CHAR`, el relleno con
    espacios. No se tocan:
    - las columnas de la PK, de un índice o de una FK (propia o referenciada);
    - las elegidas con `type_overrides`/`column_overrides`;
    - hacia MySQL, las que tienen `DEFAULT` (MySQL no lo admite en `TEXT`).

    Si aun así no cabe, el plan lleva un `ERROR` `TABLE_ROW_TOO_LARGE`. Con `mariadb_row_size="warn"` el plan no cambia
    tipos: avisa con `TABLE_ROW_TOO_LARGE`, con las columnas que pasaría a `TEXT`/`BLOB` en `proposals`. El aviso es
    `ERROR` si pasa de 65535 bytes y `WARNING` si solo pasa de la página, porque ese límite depende del servidor (otro
    `innodb_page_size` o `innodb_strict_mode=OFF`). Con un `engine` distinto de InnoDB solo cuenta el de 65535 bytes.

    ```python
    planner = MigrationPlanner("oracle", "mariadb", mariadb_row_size="warn")
    ```
  - **SQL Server**: `VARBINARY(n)` por encima de 8000 pasa a `VARBINARY(MAX)`, venga de Oracle (`RAW` con `EXTENDED`)
    o de MariaDB. `CHARACTER(n)` de PostgreSQL por encima de 4000 pasa a `NVARCHAR(MAX)`.
  - **`BIT(n)` de PostgreSQL a MariaDB/MySQL**: hasta `BIT(64)` se mantiene; por encima pasa a `CHAR(n)` (o
    `VARCHAR(n)` por encima de 255) con la cadena de bits (`'0101…'`).
- **Cadenas de bits (9.3.0)**: si el destino no tiene un tipo de bits que las admita, van como texto `'0'`/`'1'`
  (`'0101…'`). El texto conserva la longitud exacta y los ceros a la izquierda, y el volcado las copia tal cual.

  | Origen | SQL Server | Oracle | MariaDB/MySQL | PostgreSQL |
  |---|---|---|---|---|
  | `BIT(1)` de MariaDB/MySQL | `BIT` | `NUMBER(1,0)` | — | `BIT(1)` |
  | `BIT(n > 1)` de MariaDB/MySQL | `CHAR(n)` | `CHAR(n)` | — | `BIT(n)` |
  | `BIT(1)` de PostgreSQL | `BIT` | `CHAR(1)` | `BIT(1)` | — |
  | `BIT(n > 1)` de PostgreSQL | `CHAR(n)`; por encima de 8000, `VARCHAR(MAX)` | `CHAR(n)`; por encima de 2000, `VARCHAR2`/`CLOB` | `BIT(n)` hasta 64; por encima, `CHAR(n)`/`VARCHAR(n)` | — |
  | `BIT VARYING(n)` de PostgreSQL | `VARCHAR(n)`; por encima de 8000, `VARCHAR(MAX)` | `VARCHAR2(n)`; por encima del límite, `CLOB` | `VARCHAR(n)`; si no cabe con el `charset`, `LONGTEXT` | — |

  `BIT VARYING` sin longitud pasa a texto sin límite: `VARCHAR(MAX)`, `CLOB` o `LONGTEXT` (10.8.0; antes, `VARCHAR(1)`).
  Hasta 9.2.x, `BIT(n > 1)` iba a SQL Server como `BIT` y perdía los bits. `BIT(n > 1)` de MariaDB iba a Oracle como
  `RAW`, y `BIT VARYING` iba a `VARBINARY` en SQL Server y MariaDB. El volcado de esos casos fallaba.
  Hacia Oracle, `BIT(1)` admite otro tipo con `type_overrides` o `column_overrides` (elecciones de tipo, 9.3.0).
- **Decimales por encima del máximo del destino (10.8.0)**: se ajustan con un aviso `WARNING`, conservando primero las cifras
  enteras. `DECIMAL(65,30)` de MySQL pasa a `NUMBER(38,3)` en Oracle. Para repartir las cifras de otra forma, cambia el tipo en
  el script.

  | Destino | Cifras en total | Decimales |
  |---|---|---|
  | Oracle, SQL Server | 38 | 38 en SQL Server |
  | MariaDB | 65 | 38 |
  | MySQL | 65 | 30 |

  Un `NUMBER(5,10)` o un `NUMBER(4,-2)` de Oracle, con más decimales que cifras o con decimales negativos, toma el tipo que guarda
  todos sus valores: `NUMERIC(10,10)` e `INT` en SQL Server.
- **Otros cambios de tipo por defecto en 9.3.0**:

  | Par | Origen | Hasta 9.2.x | Desde 9.3.0 | Motivo |
  |---|---|---|---|---|
  | Oracle → SQL Server | `NUMBER(1,0)`, `NUMBER(2,0)` | `TINYINT` (con aviso) | `SMALLINT` | `TINYINT` es 0–255 y un negativo fallaba al cargar |
  | SQL Server → MariaDB/MySQL | `DATETIME` | `DATETIME` | `DATETIME(3)` | Se perdían los milisegundos |
  | SQL Server → Oracle | `DATETIME2(n)` | `TIMESTAMP` (6) | `TIMESTAMP(n)` | Truncaba el 7.º dígito |
  | Oracle → MariaDB/MySQL | Tipo desconocido | `TEXT` (64 KB) | `LONGTEXT` | Truncaba; como desde SQL Server y PostgreSQL |
  | PostgreSQL → SQL Server | `OID` | `INT` | `BIGINT` | `OID` es de 32 bits sin signo |
  | Oracle → PostgreSQL | `TIMESTAMP WITH LOCAL TIME ZONE` | `TIMESTAMP` | `TIMESTAMPTZ` | Es un instante, como el `TIMESTAMP` de MariaDB |
  | SQL Server → Oracle | `NVARCHAR(MAX)`, `NTEXT` | `CLOB` | `NCLOB` | Texto nacional, como `NVARCHAR(2001..4000)`; `CLOB` queda como alternativa |
  | Todos | Fecha y hora con fracciones (`DATETIME(3)`, `TIMESTAMP(3)`…) | 6 o 7 fracciones, o las del destino por defecto | Las del origen, acotadas al máximo del destino | Mismo tipo que el origen; `DATETIME2(7)` → `TIMESTAMP(6)` en PostgreSQL |

- **Elecciones añadidas en 9.3.0** (ninguna de 9.2.x desaparece):
  - `TIMESTAMP WITH LOCAL TIME ZONE` de Oracle: `TIMESTAMP` en PostgreSQL, `DATETIMEOFFSET` en SQL Server y
    `TIMESTAMP` en MariaDB/MySQL. En MariaDB/MySQL el valor por defecto sigue siendo `DATETIME`, porque su
    `TIMESTAMP` solo admite fechas de 1970 a 2038.
  - Hacia Oracle: `CHAR(1)` para `TINYINT(1)` de MariaDB y `RAW(16)` para su `UUID`, como desde PostgreSQL y SQL Server.
  - `CHARACTER VARYING` sin longitud de PostgreSQL: la misma elección que `TEXT`, con la clave
    `CHARACTER VARYING(MAX)`.
- **`charset` y `collation` (Oracle → MariaDB/MySQL)**: el texto (`VARCHAR2`, `CHAR`, `CLOB`, `LONG`) usa el
  `charset` del planificador y los tipos nacionales (`NVARCHAR2`, `NCHAR`, `NCLOB`), `utf8mb4`, si se indica `charset` o
  `collation`.
  - El tipo de la columna lleva `CHARACTER SET` solo si su charset no es el de la tabla. Pasa con un tipo nacional
    cuando el `charset` no es `utf8mb4`. Si no lo lleva, la columna hereda el charset y la `collation` de la tabla.
  - Sin indicar ninguno (por defecto desde 10.0.0), todas las columnas toman los de la base de datos. Ver
    [Charset y collation de la base](#charset-y-collation-de-la-base-1000).
  - Un `CHARACTER SET` explícito sin `COLLATE` toma la collation por defecto de ese charset en el servidor, no la de
    la tabla. Por eso, con `charset="latin1"`, un `NVARCHAR2` va en `utf8mb4` con la collation por defecto de
    `utf8mb4` (`utf8mb4_uca1400_ai_ci` en MariaDB 11, `utf8mb4_0900_ai_ci` en MySQL 8).

- **Avisos coherentes entre pares (9.3.0)**: la misma decisión se avisa igual venga del motor que venga.
  - Un solo aviso por columna, calculado con el tipo final. Si el tipo cambia por la longitud, el aviso es el del
    límite, no el del mapa.
  - El `NUMERIC` sin precisión de PostgreSQL avisa (`WARNING`) cuando `numeric_fallback` lo lleva a un tipo acotado.
    Solo `numeric_fallback="NUMERIC"` hacia Oracle (`NUMBER`) no avisa.
  - Hacia SQL Server, el texto de más de 4000 caracteres que pasa a `NVARCHAR(MAX)` avisa (`WARNING`) desde los tres
    orígenes.

### 3.3 Generar el plan

```python
plan = planner.plan(connection=source, schema="HR")
```

`plan()` extrae los metadatos del origen, transforma los tipos al dialecto destino y consolida un
`MigrationPlan` ejecutable. **No modifica** la base de datos origen.

**Migrar solo parte del schema (5.9.0).** Con `table_filter`, el plan lleva solo las tablas y vistas que casan con sus
patrones. La semántica es la del filtro de la documentación: patrones *glob* (`*`, `?`, `[ABC]`) sin distinguir
mayúsculas, y `exclude` gana a `include`. Las rutinas no se filtran.

```python
from util_bbdd.metadata import TableFilter

filtro = TableFilter.from_patterns(include=["MVG_*", "COB_*"], exclude=["*_BAK", "TMP_*"])
plan = planner.plan(connection=source, schema="HR", table_filter=filtro)
plan.frontier   # tablas de fuera unidas por FK a las del plan: ['AUX_PAIS', ...]
```

- Una FK de una tabla del plan hacia una tabla que queda fuera se emite como `ALTER TABLE` al final del script, con el
  aviso `FK_OUTSIDE_FILTER`. Esa tabla debe existir ya en el destino.
- Una vista del plan que lea una tabla de fuera se reescribe igual que sin filtro, pero fallará en el destino si esa
  tabla no existe. Lo detecta el modo seco (`plan.validate_views(target)` o `plan.check_target(target, validate_views=True)`).
- Si no casa ninguna tabla ni vista, `plan()` lanza `ValueError`.
- `to_dict()`/`from_dict()` conservan el filtro (`plan.table_filter`) y la frontera (`plan.frontier`).
- Los nombres solo se hacen únicos dentro de cada plan. Si divides el schema en varios y dos tablas de planes distintos tienen una FK con
  el mismo nombre, fuera de PostgreSQL la segunda falla al crearse: ponlas en el mismo plan.

**Qué se adapta además de los tipos (9.7.0).** Lo que el destino admite se traduce; lo demás se avisa (§4), nunca se
pierde en silencio:

| Elemento | Hacia el destino | Si no hay equivalente |
|---|---|---|
| Índice parcial (`WHERE`) | Entre PostgreSQL y SQL Server, con comparaciones, `IS [NOT] NULL`, `IN` y `AND` | Único: no se crea y queda comentado en el script. No único: se crea sobre toda la tabla |
| Orden `DESC` | Todos | — |
| Clave `UNIQUE` a la que apunta una FK del plan (10.7.0) | Todos: dentro del `CREATE TABLE`, sin `DESC`. En SQL Server, si tiene columnas `INCLUDE`, además se crea su índice | — |
| Índice que empieza por la columna `AUTO_INCREMENT` (10.7.0) | MySQL y MariaDB: dentro del `CREATE TABLE`, que no se crea sin él | Se añade una clave sobre esa columna |
| Nombre de FK repetido en dos tablas (10.8.0) | PostgreSQL | En los demás, la segunda pasa a llamarse `<tabla>_<nombre>`, con el aviso `FK_RENAMED` |
| `DEFAULT` con la fecha y hora actuales en una columna `DATE` (10.8.0) | Oracle: `TRUNC(SYSDATE)`, para no guardar la hora. MySQL: `(CURRENT_DATE)` | — |
| `DEFAULT` con la fecha, o la fecha y hora, actuales en una columna de texto (11.2.0) | Oracle: `TO_CHAR(SYSDATE, 'YYYY-MM-DD HH24:MI:SS')`, para no depender del formato de la sesión | — |
| `DEFAULT` con la hora actual, o con la fecha y hora actuales en una columna `TIME` o de texto (11.2.0) | MySQL: entre paréntesis, `(CURRENT_TIME(6))` o `(CURRENT_TIMESTAMP)` | — |
| `ON DELETE` y `ON UPDATE` que llegan más de una vez a la misma tabla (11.2.0) | Todos menos SQL Server | SQL Server: la FK se crea sin la acción que cierra el ciclo o repite la tabla, con aviso |
| Columnas `INCLUDE` | PostgreSQL y SQL Server | Se quitan |
| Índice `FULLTEXT`, `GIN`, `BITMAP`… o con prefijo (`c(10)`) | — | Índice normal sobre la columna entera |
| Inicio e incremento del autoincremental | Todos; MySQL y MariaDB, solo el inicio | Incremento 1 |
| `CHECK` | Comparaciones, `IS [NOT] NULL`, `IN`, `BETWEEN`, `AND`, `OR` y `+ - *` | No se crea |
| Columna calculada | `+ - *` sobre columnas numéricas normales | Columna normal, sin fórmula |
| UUID nuevo y hora UTC como `DEFAULT` | La función de cada motor | — |
| Otro `DEFAULT` con funciones | — | Sin `DEFAULT` |
| `ON UPDATE CURRENT_TIMESTAMP` | Entre MySQL y MariaDB | No se migra |

- Las expresiones se reconstruyen con sqlglot (extra `migrate`): el texto del origen no se copia al DDL. Sin sqlglot, los
  índices parciales, los `CHECK` y las columnas calculadas siguen la última columna de la tabla.
- Un `CHECK` sobre textos solo se traduce si el destino no va a rechazar por mayúsculas o acentos filas válidas en el
  origen: `estado = 'A'` pasa de PostgreSQL a MySQL, pero no al revés.
- El destino calcula el valor de una columna calculada: no se puede insertar. El volcado (`dump`) ya la excluye.
- Sin su `DEFAULT`, un `INSERT` que no incluya una columna `NOT NULL` falla. El aviso lo indica.

### 3.4 Exportar el DDL (o ejecutarlo)

```python
ddl = plan.emit_ddl()                       # script SQL completo (str)
nombre = plan.suggested_filename()          # <schema>_<origen>_to_<destino>.sql: hr_oracle_to_mariadb.sql
with open(nombre, "w", encoding="utf-8") as f:
    f.write(ddl)
```

Para aplicarlo directamente en el destino (tras revisar los avisos, ver §4):

```python
# target = SyncDatabaseManager("mariadb", {...})
plan.execute(target_connection)             # ejecuta sentencia a sentencia
```

`execute()` aplica las sentencias por una sola conexión del destino, con `commit` tras cada una (con `pg_schema`, el
`SET search_path` inicial afecta a todo el plan; si el destino es un `Engine` tuyo, la conexión recupera al terminar el
que tenía, 10.7.0). Las sentencias que solo contienen comentarios (rutinas sin cuerpo,
miembros de PACKAGE) no se envían. Devuelve un `ExecutionResult` (sentencias, aplicadas y fallidas). Si una sentencia
falla, lanza `MigrationStatementError` (subclase de `DatabaseOperationError`, 4.3.0) con su posición y su sentencia;
las anteriores quedan aplicadas. Con `stop_on_error=False` la registra en `ExecutionResult.failures` y sigue; antes de
ejecutar, `plan.check_target(target)` detecta los objetos que ya existen en el destino y `plan.execute(None,
dry_run=True)` comprueba el plan sin conectar.

**Validar todos los objetos antes de ejecutar (9.7.0).** `validate_objects=True` comprueba también tablas, índices,
claves y comentarios:

```python
check = plan.check_target(target, validate_views=True, validate_objects=True)
for fallo in check.objects:
    print(fallo.statement, "→", fallo.error)
check.ok        # False con conflictos, vistas inválidas u objetos rechazados
check.partial   # True si no se pudo comprobar todo
```

| Destino | Qué hace |
|---|---|
| PostgreSQL y SQL Server | Crea todo en una transacción que se deshace. No toca las tablas que ya existen y espera como mucho 5 segundos por un bloqueo |
| MySQL, MariaDB y Oracle | Su DDL no se puede deshacer: no crea nada. Solo comprueba las reglas conocidas (tipos largos en claves e índices, tamaño de fila), y `check.partial` es `True` |

Algunos errores de SQL Server deshacen la transacción entera. En ese caso se empieza otra sin la sentencia rechazada,
hasta 10 veces; si hay más, `check.partial` es `True`.

#### Claves a tablas que el plan no crea (10.0.0)

Una clave foránea puede apuntar a una tabla de otro schema del origen o que el filtro deja fuera. `check_target()` dice
si esa tabla está en el destino y si la clave es posible:

```python
check = plan.check_target(target)
for clave in check.missing_references:
    print(clave.table, clave.constraint, clave.reason, clave.detail)

resultado = plan.execute(target, skip_missing_references=True)   # todo menos esas claves
resultado.skipped        # sentencias omitidas, con su motivo
resultado.pending_sql    # el SQL que queda por lanzar cuando exista la tabla
```

`reason` es `table`, `column`, `type` o `collation`. El script escribe la tabla referenciada sin schema: si el destino tiene
otra tabla con ese nombre, la clave apuntará a ella.

#### Si una sentencia falla (10.0.0)

```python
resultado = plan.execute(target, stop_on_error=False)
for fallo in resultado.failures:
    print(fallo.position, fallo.message, fallo.detail, fallo.caused_by)
```

- `detail`: la causa que MariaDB y MySQL no ponen en el error (`errno 150` → «Referenced table … not found»).
- `caused_by`: la posición del fallo anterior que lo provoca (un índice de una tabla que no se creó).

#### Deshacer una ejecución (10.0.0)

`undo` borra lo que creó una ejecución. Necesita sus posiciones y **el mismo destino**:

```python
previa = plan.undo(target, resultado.applied_positions, dry_run=True)   # no borra nada
hecho = plan.undo(target, resultado.applied_positions)
hecho.undone                                                # lo borrado
[(q.name, q.reason, q.detail) for q in hecho.kept]          # lo que se queda y por qué
```

Una tabla se queda si tiene filas (`has_rows`), si sus columnas ya no son las del plan (`changed`) o si la referencia otra
que se queda (`referenced`). No usa `CASCADE` ni desactiva la comprobación de claves. Si se detuvo con un error, las
posiciones están en `error.result.applied_positions` (también al cancelar).

Para tener el informe completo y además dejar el destino como estaba, ejecuta con `stop_on_error=False` y deshaz solo si hay
fallos. Las posiciones pueden tener huecos y `resultado` no cambia al deshacer:

```python
resultado = plan.execute(target, stop_on_error=False)
if resultado.failures:
    hecho = plan.undo(target, resultado.applied_positions)
```

Si cancelas `undo` a medias, vuelve a poner las claves que había quitado a las tablas que siguen (10.8.0). El resultado, en
`error.result`, lleva `interrupted=True` y `complete=False`; la clave que no se pudo reponer sale en `kept`, con el motivo.

Una tabla que se queda conserva sus claves. Solo pierde una si la tabla a la que apuntaba ya se ha borrado, y `detail` lo dice.

Límites:

- `execute()` sustituye una vista que ya existía con el mismo nombre; `undo` borra la nueva y no
  recupera la anterior. `check_target()` avisa antes (`conflicts`).
- Fuera de PostgreSQL, una vista ajena que lea una tabla borrada queda inválida.
- En Oracle el `DROP` no puede bloquear antes la tabla: la tabla va a la papelera, sin `PURGE`.
- Una política de seguridad de filas de SQL Server u Oracle puesta después puede ocultar filas a este usuario.
- Las rutinas no se borran (`unsupported`).

#### Crear la base de destino (10.0.0)

En MariaDB, MySQL, PostgreSQL y SQL Server, conectado a cualquier base del servidor:

```python
from util_bbdd.migrate import create_database, database_creation_options

[b.name for b in servidor.get_databases() if not b.system]     # las que hay
opciones = database_creation_options(servidor)
opciones.can_create, opciones.default_charset, opciones.default_collation
create_database(servidor, "ventas", collation="utf8mb4_spanish_ci")
```

Charset y collation tienen que estar en `opciones`; si no van juntos, se rechaza sin crear nada. Una base que ya existe no se
toca. Para migrar a la nueva hace falta otra conexión, abierta en ella. En PostgreSQL, un `charset` distinto de `UTF8` suele
necesitar también `collation`: la del servidor solo admite su codificación.

#### Charset y collation de la base (10.0.0)

```python
planner = MigrationPlanner(source_engine="oracle", target_engine="mariadb")
check = planner.plan(origen, "HR").check_target(target, validate_objects=True)
check.text.charset, check.text.collation, check.text.collation_origin
```

| `charset` | `collation` | Resultado en MariaDB y MySQL |
|---|---|---|
| `None` | `None` | Los de la base de datos |
| fijado | `None` | La collation que el servidor tiene por defecto para ese charset, no la de la base |
| `None` | fijada | El charset de la collation |

- Es el valor por defecto desde 10.0.0. Hasta 9.10, sin indicar nada, `utf8mb4` y una collation fija.
- Si la base es `latin1`, también lo serán las columnas nacionales de Oracle (`NVARCHAR2`): indica `charset="utf8mb4"` si
  guardan otros caracteres.
- Sin charset conocido, las longitudes se calculan con `utf8mb4`, el que más ocupa.
- PostgreSQL: `pg_collation`. SQL Server: `sql_server_collation`. Sin ellas, la de la base, como hasta ahora.
- `check.text.unicode` es `False` si algún carácter Unicode no cabe. Solo avisa: no cambia `check.ok`.
- `check.long_keys`: claves de más de 3072 bytes con ese charset. MySQL las rechaza. MariaDB rechaza la clave primaria y el
  índice de varias columnas, recorta el índice de una y crea la clave única con `USING HASH`.

### 3.5 Vistas: reescritura al dialecto destino

El SQL de cada vista se reescribe al dialecto destino con [sqlglot](https://github.com/tobymao/sqlglot), una
dependencia **opcional**:

```bash
pip install "util_bbdd[migrate] @ git+https://github.com/fmanza/util_bbdd.git@v9.0.1"
```

El parámetro `view_strategy` decide cómo se migran las vistas:

| Valor | Comportamiento |
|---|---|
| `"auto"` (por defecto) | Reescribe con sqlglot si está instalado; si no, copia el SQL sin reescribir |
| `"transpile"` | Reescribe siempre; `ImportError` si sqlglot no está instalado |
| `"passthrough"` | Copia el SQL sin reescribir, con aviso de revisión (comportamiento hasta 0.19.0) |

```python
planner = MigrationPlanner(source_engine="mysql", target_engine="postgresql", view_strategy="auto")
```

Al reescribir, cada vista:

- usa los nombres de tablas, vistas y columnas **del plan** (con las comillas del destino) y pierde el prefijo del
  schema origen;
- traduce funciones y sintaxis del dialecto (`IFNULL`/`ISNULL`/`NVL`, concatenación, `LIMIT`/`TOP`/`FETCH FIRST`,
  funciones de fecha…) y la aritmética de fechas con la unidad y el resultado del origen (`fecha + 30` de Oracle o
  PostgreSQL es una suma de días, `fecha + 1/24` de Oracle, una hora, y `DATEDIFF` de SQL Server cuenta cambios de
  unidad; 10.7.0);
- convierte construcciones propias del origen: el outer join `(+)` de Oracle en `LEFT JOIN`; `ROWNUM <= n` en
  `LIMIT`/`TOP`/`FETCH FIRST` (en el top-N con subconsulta ordenada, el límite va dentro de la subconsulta); `ILIKE`
  en `LOWER(...) LIKE LOWER(...)` hacia SQL Server; los agregados de texto (`GROUP_CONCAT`, `LISTAGG`) en
  `STRING_AGG` con el valor convertido a texto hacia PostgreSQL; los nombres de columna declarados en la cabecera de
  la vista (`CREATE VIEW v (a, b) AS ...`) en alias, venga del motor que venga (10.8.0; antes, solo de SQL Server); las jerarquías simples de Oracle (`START WITH` +
  `CONNECT BY PRIOR a = b`, con `AND LEVEL <= n` opcional, `LEVEL`, `SYS_CONNECT_BY_PATH`, `CONNECT_BY_ROOT` y
  `CONNECT_BY_ISLEAF`; `NOCYCLE` y `CONNECT_BY_ISCYCLE` hacia los cuatro destinos; `ORDER SIBLINGS BY` por columnas
  de la tabla, sin el orden en SQL Server) y el generador `FROM dual CONNECT BY LEVEL <= n` en una CTE
  recursiva, con un aviso `WARNING` «VIEW (jerarquía)» sobre el límite de recursión del destino y los ciclos;
- pone entre comillas los nombres que son palabras reservadas del destino, como `"Order"` (10.8.0). En Oracle quedan en
  mayúsculas y en PostgreSQL en minúsculas, como los demás;
- lleva un aviso `INFO` de revisión y, si el origen o el destino es Oracle, un `WARNING` de semántica: en Oracle la
  cadena vacía es `NULL` y `||` ignora los `NULL`.

Una vista que no se puede reescribir de forma fiable se copia **sin reescribir** con un aviso `WARNING` que dice el
motivo: `CONNECT BY` fuera del subconjunto convertible (`ORDER SIBLINGS BY` por una expresión, joins, condiciones distintas de `PRIOR a = b [AND LEVEL <= n]`…), `ROWNUM` fuera de un límite de filas (en la lista de columnas o junto a un `ORDER BY` de la misma consulta),
límites en `PERCENT` o `WITH TIES`, funciones y formatos de fecha sin un equivalente comprobado (10.7.0; lista en
[reescritura de vistas](../functional/migrate_views.md)) o SQL que sqlglot no analiza o no sabe generar. Una vista copiada
puede fallar al crearse: filtra `VIEW_NOT_REWRITTEN` y adáptala antes de ejecutar el plan. Las vistas que usan objetos
fuera del schema migrado se reescriben con un aviso de referencia externa.

Antes de ejecutar el plan, valida las vistas contra el destino con `plan.validate_views(destino)`:

```python
for resultado in plan.validate_views(target):   # SyncDatabaseManager (o Engine) del destino
    if not resultado.valid:
        print(resultado.view, resultado.method, resultado.error)
```

| Destino | Método | Qué comprueba |
|---|---|---|
| PostgreSQL, SQL Server | `"transaction"` | Crea las tablas del plan y cada vista en una transacción que se deshace: detecta funciones, columnas y sintaxis inválidas. No deja nada |
| MySQL, MariaDB, Oracle | `"syntax"` | El DDL confirma solo, así que únicamente analiza la sintaxis con sqlglot (`"none"` sin sqlglot) |

Con `include_tables=False` no se crean las tablas (deben existir ya en el destino). Detalle funcional y de API:
[Migración de vistas](../functional/migrate_views.md) y [API Vistas](../api/migrate_views.md).

## 4. Verificación

Antes de ejecutar, **revisa los avisos** y confirma que no hay errores de severidad `ERROR`:

```python
print(f"Avisos: {plan.error_count} ERROR / {plan.warning_count} WARNING / {plan.info_count} INFO")

for w in plan.warnings:
    if w.severity == "ERROR":
        print(f"  [{w.severity}] {w.table}.{w.column}: {w.message}")
```

Los comentarios de tablas y columnas se migran en todos los pares y llegan a la base de datos destino: `COMMENT`
en MariaDB/MySQL, `COMMENT ON` en PostgreSQL y Oracle, y la propiedad extendida `MS_Description` en SQL Server (en el
schema por defecto del usuario destino). Los de vistas se leen de PostgreSQL, SQL Server y Oracle (MySQL/MariaDB no
los admiten) y se aplican después de crear las vistas en PostgreSQL (`COMMENT ON VIEW`), Oracle (`COMMENT ON TABLE`)
y SQL Server (`MS_Description` de tipo `VIEW`); con destino MySQL/MariaDB quedan como `--` en el script, con un aviso
`COMMENT`. Los de rutinas se leen de MySQL/MariaDB (`ROUTINE_COMMENT`), SQL Server (`MS_Description`) y PostgreSQL
(sin sobrecargas: con varias funciones del mismo nombre no se asigna) y van al script como línea `-- COMMENT:`; no se
aplican como sentencia, porque las rutinas se copian tal cual del origen. Oracle no admite comentarios de rutinas.

Cada aviso (`MigrationWarning`) indica **qué** es con `category` y, cuando trata de un tipo de datos, **cuál** con
`source_type` (el tipo en el motor origen):

| `category` | Qué indica | `source_type` |
|---|---|---|
| `TYPE` | Conversión del tipo de una columna | Tipo en el origen |
| `DEFAULT` | Valor por defecto sin traducción fiable | Tipo de la columna |
| `IDENTIFIER` | Nombre truncado al límite del destino | — |
| `IDENTIFIER_CASE_COLLISION` | Nombres que solo difieren en mayúsculas | — |
| `AUTO_INCREMENT` | Autoincrementales, secuencias e identidades | Tipo de la PK, si aplica |
| `FOREIGN_KEY` | Claves foráneas (acciones no soportadas, FK aplazadas, tipo alineado con la columna referenciada) | — |
| `INDEX` | Índices (p. ej. renombrados por colisión de nombre) | — |
| `VIEW` | Vistas (reescritura, construcciones sin traducción) | — |
| `ROUTINE` | Procedimientos, funciones y packages | — |
| `COMMENT` | Comentario recortado al límite del destino (MySQL/MariaDB 1024/2048 caracteres, Oracle 4000 bytes, SQL Server 7500 bytes), o comentario de vista que MySQL/MariaDB no pueden guardar | — |
| `TABLE` | Tabla sin columnas activas (`ERROR`: `execute()` no empieza), `CHECK`, columnas calculadas e intercalación que no se migran | — |

`target_type` es el tipo destino en `TYPE`, el nombre nuevo en `IDENTIFIER` y una etiqueta legible en el resto
(`"VIEW (reescrita)"`, `"(no body)"`…), cuyo texto puede cambiar. Para filtrar esos avisos en código, usa `code`
(desde 0.22.0): un subtipo estable dentro de la categoría. Los avisos de tipos e identificadores no llevan código
(`None`), salvo `TYPE_OVERRIDDEN`, `TYPE_CHOICE_AVAILABLE`, `ORACLE_LENGTH_EXCEEDED`, `TEXT_KEY_UNSUPPORTED`,
`TIME_RANGE_REDUCED` y `PRECISION_REDUCED`.

| `code` | `category` | Qué indica |
|---|---|---|
| `COLUMN_OMITTED` | `TYPE` | Columna sin equivalente en el destino (`ROWID`), omitida |
| `AUTO_INCREMENT_NO_SEQUENCE` | `AUTO_INCREMENT` | Oracle destino sin `SEQUENCE`/`TRIGGER` para el autoincremental |
| `AUTO_INCREMENT_LOST` | `AUTO_INCREMENT` | Columnas autoincrementales que pasan a columnas normales, porque MySQL, MariaDB, SQL Server y Oracle (con `oracle_identity_mode="identity_by_default_on_null"`) solo admiten una por tabla. Se queda la de la clave primaria o, si no hay, la primera; a las demás tiene que darles valor el `INSERT` (`WARNING`, 11.2.0) |
| `FK_DEFERRED` | `FOREIGN_KEY` | FK de un ciclo, añadida con `ALTER TABLE` al final |
| `FK_OUTSIDE_FILTER` | `FOREIGN_KEY` | FK hacia una tabla que `table_filter` deja fuera del plan, añadida con `ALTER TABLE` al final; la tabla debe existir en el destino (`target_type` = esa tabla, 5.9.0) |
| `FK_RENAMED` | `FOREIGN_KEY` | FK con otro nombre, porque en el destino ya lo usa otra restricción (`WARNING`, 10.8.0). `target_type` es el nombre nuevo |
| `FK_ON_UPDATE_IGNORED` | `FOREIGN_KEY` | `ON UPDATE` sin equivalente en Oracle o, desde 11.2.0, que SQL Server rechazaría porque la cascada llega más de una vez a la misma tabla (error 1785): la cláusula se omite |
| `FK_ON_DELETE_IGNORED` | `FOREIGN_KEY` | `ON DELETE SET DEFAULT` no existe en Oracle: la cláusula se omite y no se puede borrar una fila que tenga hijas (`WARNING`, 11.1.0). Desde 11.2.0, también el `ON DELETE` que SQL Server rechazaría (error 1785); el mensaje nombra la FK y las tablas |
| `FK_TYPE_ALIGNED` | `FOREIGN_KEY` | La columna FK toma el tipo destino de la columna que referencia (`INFO`, 4.3.0) |
| `FK_TYPE_UNRESOLVED` | `FOREIGN_KEY` | La columna FK no puede tomar ese tipo: referenciada inexistente u omitida, o dos FK hacia tipos distintos (`ERROR`, 4.3.0) |
| `FK_TARGET_NOT_UNIQUE` | `FOREIGN_KEY` | La FK de MySQL o MariaDB apunta a columnas que no son clave primaria ni única; solo MariaDB la admite y el destino rechazaría la tabla (`ERROR`, 10.7.0) |
| `INDEX_EXPRESSION_SKIPPED` | `INDEX` | Índice sobre expresiones que no se migra (crearlo a mano) |
| `ORACLE_LENGTH_EXCEEDED` | `TYPE` | Longitud de texto o binario que no cabe en el tipo en línea de Oracle (`VARCHAR2`, `NVARCHAR2`, `CHAR`, `NCHAR`, `RAW`): `target_type` es el tipo que cabe (otro en línea o un LOB) y, con `oracle_max_string_size=4000`, `proposals` lleva el que tendría con `32767` si así no fuera LOB (`WARNING`, 9.2.0) |
| `TYPE_CHOICE_AVAILABLE` | `TYPE` | La columna admite otro tipo destino con `column_overrides`; el tipo por defecto y las alternativas van en `proposals` (`INFO`, 9.1.0). `target_type` es el tipo que emite el plan y `proposals[0]`, el tipo por defecto del catálogo de elecciones, que puede no coincidir (p. ej. `DATETIME(3)` de MariaDB → Oracle emite `TIMESTAMP(3)` y `proposals` es `DATE`, `TIMESTAMP`) |
| `PRECISION_REDUCED` | `TYPE` | Columnas de la tabla que guardan menos cifras en el destino: menos fracciones de segundo, como `TIMESTAMP(9)` → `DATETIME(6)`, o un `FLOAT` de Oracle de más de 53 bits en un doble: los valores que no caben se redondean o se recortan. No cubre las que pasan a texto, a `INTERVAL`, a `DATE` ni a `DATETIME2`. Un aviso por tabla; `proposals` lleva cada columna con sus dos tipos (`WARNING`, 11.1.0) |
| `TYPE_OVERRIDDEN` | `TYPE` | Tipo destino elegido con `type_overrides` o `column_overrides` (`INFO`, 6.0.0) |
| `VIEW_PASSTHROUGH` | `VIEW` | Vista copiada sin reescribir por la estrategia `"passthrough"` (o sin sqlglot) |
| `VIEW_NOT_REWRITTEN` | `VIEW` | Vista sin traducción fiable, copiada sin reescribir (motivo en `message`) |
| `VIEW_REWRITTEN` | `VIEW` | Vista reescrita con sqlglot (`INFO`) |
| `VIEW_ORACLE_SEMANTICS` | `VIEW` | Cadena vacía y `NULL` en Oracle |
| `VIEW_HIERARCHY` | `VIEW` | `CONNECT BY` convertido en CTE recursiva |
| `VIEW_EXTERNAL_REFERENCE` | `VIEW` | La vista usa objetos fuera del schema migrado |
| `VIEW_HEADER_COLUMNS` | `VIEW` | Vista de SQL Server con columnas en la cabecera |
| `VIEW_DEFINITION_UNAVAILABLE` | `VIEW` | Definición no disponible (`WITH ENCRYPTION` o sin permiso). Sin `VIEW DEFINITION` en un origen SQL Server, los `DEFAULT`, columnas calculadas, `CHECK` y condiciones de índice tampoco se leen: sus avisos muestran `<expresión>` (10.4.0) |
| `VIEW_MANUAL_REVIEW` | `VIEW` | Construcción de Oracle que la reescritura léxica no traduce |
| `VIEW_LEXICAL_REWRITE` | `VIEW` | Sustitución léxica de una función de Oracle |
| `VIEW_USER_PSEUDOCOLUMN` | `VIEW` | Pseudocolumna `USER` sustituida |
| `ROUTINE_PASSTHROUGH` | `ROUTINE` | Rutina copiada sin reescribir su cuerpo |
| `ROUTINE_NO_BODY` | `ROUTINE` | Rutina sin cuerpo disponible |
| `ROUTINE_PACKAGE_MEMBER` | `ROUTINE` | Miembro de un PACKAGE de Oracle |
| `COMMENT_TRUNCATED` | `COMMENT` | Comentario recortado al límite del destino |
| `VIEW_COMMENT_UNSUPPORTED` | `COMMENT` | Comentario de vista que MySQL/MariaDB no guardan |
| `TABLE_NO_COLUMNS` | `TABLE` | Tabla sin columnas activas (`ERROR`) |
| `CHECK_SKIPPED` | `TABLE` | `CHECK` sin traducción, que no se crean |
| `CONSTRAINT_DISABLED_IN_SOURCE` | `TABLE` | `CHECK`, claves foráneas y, en Oracle, claves primarias y únicas que el origen tiene desactivadas o sin validar: `NOT ENFORCED` en MySQL, `NOT VALID` en PostgreSQL, `NOCHECK` en SQL Server, `DISABLE` o `NOVALIDATE` en Oracle. Se crean activas y la carga falla con los datos que no las cumplen. Una `UNIQUE` desactivada en Oracle no se crea. Una diferible (`DEFERRABLE`) se crea única, pero el destino la comprueba en cada sentencia (11.2.0) |
| `GENERATED_COLUMN_FLATTENED` | `TABLE` | Columnas calculadas que pasan a columnas normales |
| `COLLATION_LOST` | `TABLE` | Columnas con intercalación propia, que toman la del destino |
| `IDENTITY_SEED_LOST` | `AUTO_INCREMENT` | Inicio menor que 1 o incremento distinto de 1 hacia MySQL/MariaDB |
| `ON_UPDATE_LOST` | `DEFAULT` | `ON UPDATE CURRENT_TIMESTAMP` fuera de MySQL y MariaDB |
| `DEFAULT_EXPRESSION_SKIPPED` | `DEFAULT` | `DEFAULT` sin equivalente, omitido |
| `INDEX_PREDICATE_TRANSLATED` | `INDEX` | Condición de un índice parcial reescrita para el destino (`INFO`) |
| `INDEX_PREDICATE_LOST` | `INDEX` | Condición sin equivalente: el índice único no se crea; el no único cubre toda la tabla |
| `INDEX_METHOD_LOST` | `INDEX` | `FULLTEXT`, `GIN`, `BITMAP`… que pasa a índice normal |
| `INDEX_PREFIX_LOST` | `INDEX` | Prefijo de MySQL/MariaDB que pasa a la columna entera |
| `INDEX_INCLUDE_LOST` | `INDEX` | Columnas `INCLUDE` en un destino que no las tiene |
| `TEXT_KEY_UNSUPPORTED` | `TYPE` | Clave o índice sobre un tipo que el destino no admite en ellos: esa sentencia fallará. MariaDB solo los rechaza en claves primarias y foráneas. Elige un tipo con longitud con `column_overrides` |
| `TIME_RANGE_REDUCED` | `TYPE` | `TIME` de MySQL/MariaDB (de −838 a 838 horas) hacia una hora del día. Desde 11.2.0, también `TIME(1)` a `TIME(6)` hacia el `VARCHAR2` de Oracle, donde no caben las horas negativas o de 100 en adelante: elige `INTERVAL DAY TO SECOND` con `column_overrides` |

Los códigos de la 9.7.0 (de `CHECK_SKIPPED` en adelante) salen una vez por tabla, con `column=None` y todos los elementos
afectados en `proposals`. Son `WARNING`, salvo el indicado: no impiden `execute()`.

```python
tipos = [w for w in plan.warnings if w.category == "TYPE"]
clobs = [w for w in plan.warnings if w.source_type == "CLOB"]
sin_reescribir = [w for w in plan.warnings if w.code == "VIEW_NOT_REWRITTEN"]
```

El plan es seguro de aplicar cuando `plan.error_count == 0`. Si hay errores, el DDL puede contener
columnas comentadas o tipos que requieren revisión manual; corrige el origen o el script antes de
`execute()`. Para un informe legible, usa los reporters:

```python
from util_bbdd.migrate import format_plan_markdown, format_plan_text, write_plan_excel

print(format_plan_text(plan))          # resumen de avisos por severidad
# format_plan_markdown(plan) → tabla Markdown para adjuntar a un PR

plan.emit_ddl()  # algunos avisos solo se descubren al emitir el DDL
write_plan_excel(plan, "informes/plan.xlsx")  # libro para repasarlo entre varias personas (10.0.0)
```

El libro tiene seis hojas: Resumen, Tablas, Columnas (tipo en el origen y en el destino), Avisos (con código y propuestas),
Vistas y Rutinas. No lleva SQL. Con `locale="en"` sale en inglés, también los avisos; fuera del Excel, usa
`aviso.localized("en")`.

Lo que pasó en el destino va en otro libro. Pasa lo que tengas de `check_target()`, `execute()` y `undo()`:

```python
from util_bbdd.migrate import write_target_excel

check = plan.check_target(target, validate_objects=True)
write_target_excel("informes/comprobacion.xlsx", check=check)

resultado = plan.execute(target, stop_on_error=False)
write_target_excel("informes/resultado.xlsx", check=check, result=resultado)
```

Tiene un resumen y una hoja por cada cosa que hay que corregir: conflictos, objetos y vistas rechazados, claves que no
encajan, claves largas, sentencias con error y claves omitidas. De cada sentencia sale la primera línea, y de cada error, el
mensaje sin valores de filas. Los errores del motor salen en el idioma del servidor.

## 5. Variantes y Solución de Problemas

| Escenario / Error | Causa probable | Solución |
|---|---|---|
| `ValueError` al construir `MigrationPlanner` | Par origen/destino no soportado o `source == target` | Usa motores distintos de la matriz soportada (§1) |
| `plan.error_count > 0` | Tipos sin equivalente directo en el destino | Revisa los avisos `ERROR`, ajusta `number_fallback` o edita el DDL antes de ejecutar |
| Pérdida de exactitud en `NUMBER` (Oracle) | `NUMBER` sin precisión usa el fallback por defecto (`DOUBLE`) | Usa `number_fallback="DECIMAL(38,10)"` |
| Stored procedures sin traducir | El cuerpo de las rutinas no se traduce (pass-through, aviso `ROUTINE_PASSTHROUGH`). Entre MySQL y MariaDB se crean con `execute()` (el `CREATE` se reconstruye desde `INFORMATION_SCHEMA`, sin `DEFINER`); en el resto de pares van comentadas en el script y `execute()` no las envía | Adapta manualmente las rutinas comentadas al dialecto destino. Para crear **funciones** en MySQL con el binlog activo hace falta `SUPER` o `log_bin_trust_function_creators=1` (error 1419) |
| Vistas sin reescribir | sqlglot no instalado, `view_strategy="passthrough"` o construcción sin traducción fiable (aviso `VIEW (sin reescribir)`) | Instalar el extra `migrate` (§3.5); si persiste, adapta esa vista a mano |
| `FK_TARGET_NOT_UNIQUE` (`ERROR`) | FK de MySQL o MariaDB hacia un índice no único | Crea la clave única en el origen, si los datos lo permiten, o quita la FK |
| Vista reescrita con otro resultado | Semántica distinta entre motores (Oracle: cadena vacía = `NULL`) | Revisa los avisos `VIEW (semántica Oracle)` y los datos con cadenas vacías |
| FKs a tablas fuera del schema migrado | Referencias externas excluidas del script | Gestiona esas FKs manualmente tras la migración |
| Identificadores demasiado largos | Superan el límite del motor destino | Se truncan con sufijo hash determinista; cada truncado queda como aviso |
| Columnas `ROWID`/`UROWID` (Oracle) | Sin equivalente en el destino | Se omiten con un comentario SQL explicativo en su lugar |
| Un plan da otro tipo de columna desde 9.3.0 | Debería dar lo mismo: el motor de tipos nuevo está comprobado contra el anterior (§5.1) | Informa del caso (origen, tipo y opciones). Para obtener el DDL de antes, fija 9.2.1 |
| Aviso «`UTIL_BBDD_TYPE_ENGINE` se ignora» en el log | La variable sigue definida, pero desde 9.4.0 no hace nada (§5.1) | Quita la variable del entorno |

### 5.1 Motor de tipos

Desde 9.3.0, `MigrationPlanner` decide el tipo de cada columna con un motor de tipos nuevo. Primero lee el tipo del
origen y obtiene un tipo independiente del motor. Después lo escribe en el destino según sus límites, su versión y las
opciones del planificador. Antes había una tabla de tipos por cada par de motores.

El resultado es el mismo. Para cada caso de prueba (tipos de cada origen, esquemas reales, todas las entradas de las
tablas anteriores y combinaciones de opciones) los dos motores daban el mismo DDL, los mismos avisos, las mismas
alternativas de `type_choices()` y la misma huella de `MigrationPlan.fingerprint()`.

- **9.3.0** mantuvo el motor anterior como respaldo con la variable de entorno `UTIL_BBDD_TYPE_ENGINE=v1`.
- **9.4.0** lo retiró. Si la variable sigue definida, con cualquier valor, el planificador la ignora y deja un aviso
  `WARNING` en el log al crearse. Un valor no válido ya no lanza `MIGRATE_TYPE_ENGINE_INVALID`.
- Los transformers usados sin planificador también usan el motor nuevo, con las opciones de su constructor.
- Entre MariaDB y MySQL el tipo se copia tal cual.

Para un script completo por motor origen, ver los ejemplos de migración
([Oracle](../examples/migrate_oracle_mariadb.md), [MariaDB](../examples/migrate_mariadb_source.md),
[MySQL](../examples/migrate_mysql.md), [SQL Server](../examples/migrate_sqlserver_source.md), [PostgreSQL](../examples/migrate_postgresql_source.md)).
