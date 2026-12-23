# API — Matriz de pares de migración

`MigrationPlanner` admite 5 motores como origen y los mismos 5 como destino: Oracle, MariaDB, MySQL, SQL Server y
PostgreSQL. Cualquier par de motores distintos está soportado, así que hay 20 flujos. Esta página dice qué
extractor, qué transformer y qué emitter usa cada par, y qué opciones del constructor le afectan. Las páginas de
cada motor de origen explican el detalle.

## 1. Arquitectura y Diseño

Cada flujo tiene tres capas. El extractor lee el catálogo del origen (por lotes, ADR-003). El transformer traduce los
tipos y los identificadores al modelo canónico (IR) del destino. El emitter genera el DDL ordenado por dependencias
FK. `MigrationPlanner.plan()` elige las tres piezas según el par (`_plan_from_<origen>` en `migrate/planner.py`).

```mermaid
flowchart LR
    SRC["Origen\noracle · mariadb · mysql\nsqlserver · postgresql"]
    EX["Extractor\ndel origen"]
    TR["Transformer\norigen → destino"]
    EM["Emitter\ndel destino"]
    PLAN["MigrationPlan\nemit_ddl() · execute()"]

    SRC --> EX --> TR --> EM --> PLAN
```

MariaDB y MySQL forman la familia MySQL (`_MYSQL_FAMILY_TARGETS`). Cuando el destino es uno de los dos, Oracle,
SQL Server y PostgreSQL usan el mismo transformer «→ MariaDB». El emitter sí cambia: `MariaDBDDLEmitter` o
`MySQLDDLEmitter`, que hereda de él. Cuando el origen es MySQL y el destino es Oracle, SQL Server o PostgreSQL,
MySQL reutiliza los transformers de MariaDB, porque los dos motores comparten los `DATA_TYPE`.

## 2. Modelo de Datos / Contratos

### Los 20 pares

| Origen | Destino | Extractor | Transformer | Emitter |
|---|---|---|---|---|
| Oracle | MariaDB | `OracleSchemaExtractor` | `OracleToMariaDBTransformer` | `MariaDBDDLEmitter` |
| Oracle | MySQL | `OracleSchemaExtractor` | `OracleToMariaDBTransformer` | `MySQLDDLEmitter` |
| Oracle | SQL Server | `OracleSchemaExtractor` | `OracleToSQLServerTransformer` | `SQLServerDDLEmitter` |
| Oracle | PostgreSQL | `OracleSchemaExtractor` | `OracleToPostgreSQLTransformer` | `PostgreSQLDDLEmitter` |
| MariaDB | Oracle | `MariaDBSchemaExtractor` | `MariaDBToOracleTransformer` | `OracleDDLEmitter` |
| MariaDB | MySQL | `MariaDBFullTypeSchemaExtractor` | `MariaDBToMySQLTransformer` | `MySQLDDLEmitter` |
| MariaDB | SQL Server | `MariaDBSchemaExtractor` | `MariaDBToSQLServerTransformer` | `SQLServerDDLEmitter` |
| MariaDB | PostgreSQL | `MariaDBSchemaExtractor` | `MariaDBToPostgreSQLTransformer` | `PostgreSQLDDLEmitter` |
| MySQL | Oracle | `MySQLSchemaExtractor` | `MariaDBToOracleTransformer` | `OracleDDLEmitter` |
| MySQL | MariaDB | `MySQLSchemaExtractor` (tipo completo) | `MySQLToMariaDBTransformer` | `MariaDBDDLEmitter` |
| MySQL | SQL Server | `MySQLSchemaExtractor` | `MariaDBToSQLServerTransformer` | `SQLServerDDLEmitter` |
| MySQL | PostgreSQL | `MySQLSchemaExtractor` | `MariaDBToPostgreSQLTransformer` | `PostgreSQLDDLEmitter` |
| SQL Server | Oracle | `SQLServerSchemaExtractor` | `SQLServerToOracleTransformer` | `OracleDDLEmitter` |
| SQL Server | MariaDB | `SQLServerSchemaExtractor` | `SQLServerToMariaDBTransformer` | `MariaDBDDLEmitter` |
| SQL Server | MySQL | `SQLServerSchemaExtractor` | `SQLServerToMariaDBTransformer` | `MySQLDDLEmitter` |
| SQL Server | PostgreSQL | `SQLServerSchemaExtractor` | `SQLServerToPostgreSQLTransformer` | `PostgreSQLDDLEmitter` |
| PostgreSQL | Oracle | `PostgreSQLSchemaExtractor` | `PostgreSQLToOracleTransformer` | `OracleDDLEmitter` |
| PostgreSQL | MariaDB | `PostgreSQLSchemaExtractor` | `PostgreSQLToMariaDBTransformer` | `MariaDBDDLEmitter` |
| PostgreSQL | MySQL | `PostgreSQLSchemaExtractor` | `PostgreSQLToMariaDBTransformer` | `MySQLDDLEmitter` |
| PostgreSQL | SQL Server | `PostgreSQLSchemaExtractor` | `PostgreSQLToSQLServerTransformer` | `SQLServerDDLEmitter` |

Entre MySQL y MariaDB, en los dos sentidos, se conserva el tipo completo de la columna (`COLUMN_TYPE`): MariaDB → MySQL
usa `MariaDBFullTypeSchemaExtractor` y MySQL → MariaDB pasa `full_column_types=True` a `MySQLSchemaExtractor`. Hacia el
resto de destinos se lee el `DATA_TYPE`.

Un origen igual al destino lanza `InvalidArgumentError` con el código `MIGRATE_SAME_ENGINE`. Un motor fuera de la lista
lanza `MIGRATE_SOURCE_ENGINE_UNSUPPORTED` o `MIGRATE_TARGET_ENGINE_UNSUPPORTED`. `supported_sources()` y
`supported_targets()` devuelven las dos listas.

### Opciones del constructor por destino

Una opción que no corresponde al par se acepta y no tiene efecto.

| Opción | Afecta a | Por defecto | Notas |
|---|---|---|---|
| `charset` | Destino MariaDB o MySQL | `utf8mb4` | Se valida en el constructor (`validate_charset`). `None` (9.11.0): el de `collation` o el de la base |
| `collation` | Destino MariaDB o MySQL | `utf8mb4_uca1400_ai_ci` | Con destino MySQL, el valor por defecto pasa a `utf8mb4_0900_ai_ci`. El par charset/collation se valida. `None` (9.11.0): la del servidor para `charset` o, sin `charset`, la de la base |
| `pg_collation` | Destino PostgreSQL | `None` | 9.11.0. `COLLATE` de las columnas de texto. `None`: la de la base |
| `engine` | Destino MariaDB o MySQL | `InnoDB` | Motor de almacenamiento (`validate_storage_engine`) |
| `int_display_width` | Oracle → MariaDB o MySQL | `11` | Ancho de visualización de `INT`. El emitter de MySQL lo quita (obsoleto en MySQL 8) salvo en `TINYINT(1)` |
| `number_fallback` | Origen Oracle | `DOUBLE` | Tipo para un `NUMBER` sin precisión ni escala (desde 9.1.0, `NUMBER(*,0)` e `INTEGER` van a un decimal exacto de 38 dígitos y una PK `NUMBER` sin precisión a `BIGINT`). Con destino SQL Server, `DOUBLE` se emite como `FLOAT`; con destino PostgreSQL, como `DOUBLE PRECISION`. `NUMERIC` (9.1.0) es el exacto más amplio del destino: `NUMERIC` en PostgreSQL, `DECIMAL(65,30)` en MariaDB/MySQL y `NUMERIC(38,10)` en SQL Server. El tipo emitido de cada valor lo da `MigrationPlanner.number_fallback_choices(destino)`. Un valor desconocido lanza `MIGRATE_NUMBER_FALLBACK_INVALID` |
| `oracle_length_semantics` | Destino Oracle | `CHAR` | 9.1.0. `CHAR`: `VARCHAR2(n CHAR)`, cuenta caracteres como el origen. `BYTE`: `VARCHAR2(n)` como antes de 9.1.0 (rige `NLS_LENGTH_SEMANTICS`, bytes por defecto). Otro valor: `MIGRATE_ORACLE_LENGTH_SEMANTICS_INVALID` |
| `oracle_max_string_size` | Destino Oracle | `4000` | 9.1.0. `4000` (`MAX_STRING_SIZE=STANDARD`) o `32767` (`EXTENDED`): longitud a partir de la que el texto va a `CLOB`. Con `32767`, `type_overrides` admite `VARCHAR2(32767 CHAR)` para el texto largo (sin él: `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`). Otro valor: `MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID` |
| `numeric_fallback` | Origen PostgreSQL | `DECIMAL(38,10)` | 9.1.0. Tipo para un `NUMERIC`/`DECIMAL` sin precisión. `DECIMAL(38,10)` (como antes), `NUMERIC` (exacto: `NUMBER` en Oracle, `DECIMAL(65,30)` en MariaDB/MySQL, `NUMERIC(38,10)` en SQL Server) o `DOUBLE`. Tipos emitidos: `MigrationPlanner.numeric_fallback_choices(destino)`. Un valor desconocido lanza `MIGRATE_NUMERIC_FALLBACK_INVALID` |
| `sql_server_collation` | Destino SQL Server | `None` | `COLLATE` en las columnas de texto. Con `None` no se emite y rige la collation de la base de datos |
| `pg_schema` | Destino PostgreSQL | `None` | Si se indica, el script empieza con `SET search_path = <schema>;` |
| `oracle_identity_mode` | Destino Oracle | `sequence_trigger` | Acepta `sequence_trigger` o `identity_by_default_on_null`. Otro valor lanza `MIGRATE_ORACLE_IDENTITY_MODE_INVALID` |
| `view_strategy` | Todos los pares | `auto` | Acepta `auto`, `transpile` o `passthrough`. Ver [API Vistas](migrate_views.md) |
| `type_overrides` | Todos los pares | `None` | Las alternativas válidas de cada par las da `MigrationPlanner.type_choices(origen, destino)`. MySQL ↔ MariaDB no tiene ninguna |
| `column_overrides` | Todos los pares | `None` | 9.1.0. Tipo destino por columna (`"TABLA.COLUMNA"` o `"ESQUEMA.TABLA.COLUMNA"`), con las alternativas de su tipo origen; gana a `type_overrides`. Se valida en `plan()` (`MIGRATE_COLUMN_OVERRIDE_*`). Las columnas elegibles llevan el aviso `TYPE_CHOICE_AVAILABLE` |
| `mariadb_row_size` | Destino MariaDB/MySQL | `fit` | 9.3.0. Tabla cuya fila no cabe (65535 bytes por fila o, con `engine="InnoDB"`, la página; error 1118). `fit`: pasa columnas de texto o binario fuera de claves e índices a `TEXT`/`BLOB` hasta que cabe (aviso `TYPE_ROW_SIZE_TEXT`); `warn`: no cambia tipos. Si no cabe, `TABLE_ROW_TOO_LARGE`. Otro valor: `MIGRATE_ROW_SIZE_POLICY_INVALID` |

### Rutinas

| Par | Comportamiento |
|---|---|
| MySQL → MariaDB y MariaDB → MySQL | El `CREATE` reconstruido se envía en `execute()` (`MySQLFamilyTransformer._ROUTINES_EXECUTABLE`). Aviso `ROUTINE_PASSTHROUGH`: el cuerpo no se reescribe |
| Los otros 18 pares | El cuerpo va comentado línea a línea en el script y `execute()` no lo envía. Aviso `ROUTINE_PASSTHROUGH`: hay que adaptarlo a mano |

## 3. Componentes y Clases

| Pieza | Ubicación | Clases |
|---|---|---|
| Planificador | `migrate/planner.py` | `MigrationPlanner`, `MigrationPlan` |
| Extractores | `migrate/extractors/` | `OracleSchemaExtractor`, `MariaDBSchemaExtractor`, `MariaDBFullTypeSchemaExtractor`, `MySQLSchemaExtractor`, `SQLServerSchemaExtractor`, `PostgreSQLSchemaExtractor` |
| Transformers | `migrate/transformers/` | 14 transformers por par. MySQL ↔ MariaDB heredan de `MySQLFamilyTransformer` |
| Emitters | `migrate/emitters/` | `MariaDBDDLEmitter`, `MySQLDDLEmitter`, `OracleDDLEmitter`, `SQLServerDDLEmitter`, `PostgreSQLDDLEmitter` |

Los 20 pares usan 14 transformers. Los 6 pares restantes reutilizan uno: Oracle, SQL Server y PostgreSQL → MySQL usan
el transformer «→ MariaDB», y MySQL → Oracle, SQL Server y PostgreSQL usan el de MariaDB. La referencia generada de
todas las clases está en [Migración DDL (autodoc)](migrate_autodoc.md).

## 4. Dependencias y Requisitos

- El origen se lee con la `MetadataSource` de un `SyncDatabaseManager` o con `CatalogSource.from_engine(engine)`. El
  driver del origen tiene que estar instalado (extras por motor en [Instalación](../installation.md)).
- `execute()` necesita una conexión al destino y su driver. `emit_ddl()` solo genera el script y no se conecta.

## 5. Ejemplos Relacionados

| Origen | Funcional | Referencia técnica | Ejemplo |
|---|---|---|---|
| Oracle | [Oracle como origen](../functional/migrate_oracle_source.md) | [API Oracle](migrate_oracle_source.md) | [Oracle → MariaDB / SQL Server / PostgreSQL](../examples/migrate_oracle_mariadb.md) |
| MariaDB | [MariaDB como origen](../functional/migrate_mariadb_source.md) | [API MariaDB](migrate_mariadb_source.md) | [MariaDB como origen](../examples/migrate_mariadb_source.md) |
| MySQL | [MySQL origen y destino](../functional/migrate_mysql.md) | [API MySQL](migrate_mysql.md) | [MySQL como origen](../examples/migrate_mysql.md) |
| SQL Server | [SQL Server como origen](../functional/migrate_sqlserver_source.md) | [API SQL Server](migrate_sqlserver_source.md) | [SQL Server como origen](../examples/migrate_sqlserver_source.md) |
| PostgreSQL | [PostgreSQL como origen](../functional/migrate_postgresql_source.md) | [API PostgreSQL](migrate_postgresql_source.md) | [PostgreSQL como origen](../examples/migrate_postgresql_source.md) |

Guía de uso de principio a fin: [Migración DDL](../guides/ddl_migration_guide.md).
