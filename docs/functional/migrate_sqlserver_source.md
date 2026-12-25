# Migración SQL Server como Origen

## 1. Descripción General

Genera automáticamente el script SQL de creación de estructura (DDL) de un schema SQL Server completo, listo para ejecutarse en Oracle, MariaDB, MySQL o PostgreSQL. Cubre tablas, columnas, claves primarias, claves foráneas, índices, vistas y tipos de datos, adaptando cada elemento a las reglas del motor destino.

El flujo de trabajo es idéntico al de otros motores origen: leer los metadatos del schema de las vistas de catálogo `sys.*` → transformar tipos → emitir DDL ordenado por dependencias.

**Precondiciones:**

- Un `SyncDatabaseManager` del SQL Server origen (o una `MetadataSource`): `MigrationPlanner(...).plan(manager, schema)`
  lee el schema con una consulta por tipo de objeto (`metadata/`, ADR-003), con el driver que use el manager
- El parámetro `schema` corresponde a `TABLE_SCHEMA` en SQL Server (habitualmente `'dbo'`)
- La conexión debe apuntar a la base de datos correcta

## 2. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Tipos MAX (char_length = -1) | SQL Server usa `-1` como sentinel para `VARCHAR(MAX)`, `NVARCHAR(MAX)` y `VARBINARY(MAX)` | Sin detección, el tipo LOB no se genera correctamente en el destino |
| Texto hacia Oracle en caracteres (9.1.0) | `VARCHAR(n)` se emite como `VARCHAR2(n CHAR)` (`NVARCHAR(n)` sigue como `NVARCHAR2(n)`, que ya cuenta caracteres): cuenta caracteres, como el origen; con `n > 1000` un aviso `INFO` recuerda que un valor no puede pasar de 4000 bytes (`MAX_STRING_SIZE=STANDARD`) | Antes `VARCHAR2(n)` (bytes por defecto): un texto con tildes o eñes de `n` caracteres no cabía en Oracle |
| Longitudes que Oracle no admite (9.1.1) | `NVARCHAR(n)` por encima de 2000 caracteres (16383 con `oracle_max_string_size=32767`) va a `NCLOB`; `NCHAR(n > 1000)` a `NVARCHAR2(n)` o `NCLOB`; `CHAR(n > 2000)` a `VARCHAR2(n CHAR)` o `CLOB`; con aviso `WARNING` | Antes `NVARCHAR2(n)`, `NCHAR(n)` o `CHAR(n)` y Oracle rechazaba el DDL (ORA-00910) |
| `rowversion` a binario de 8 bytes (9.1.0) | `rowversion` (`TIMESTAMP` en el catálogo) se emite como `BINARY(8)` (MariaDB/MySQL), `BYTEA` (PostgreSQL) o `RAW(8)` (Oracle), con un aviso `INFO`: se copian los 8 bytes, pero el destino no los actualiza en cada `UPDATE` | Antes `LONGTEXT`/`TEXT`/`CLOB` con aviso de tipo desconocido |
| Columnas IDENTITY detectadas en el catálogo | La detección de columnas IDENTITY usa el catálogo del sistema (`sys.*`) | Sin detección, la columna se genera sin autoincremento en el destino |
| Vistas reescritas al destino | El SQL de las vistas se reescribe al dialecto destino con sqlglot (ver [reescritura de vistas](migrate_views.md)); sin sqlglot se emite sin traducir | Aviso de revisión por cada vista |
| Definiciones completas | Vistas y rutinas se leen con `OBJECT_DEFINITION` (sin el límite de 4000 caracteres de `INFORMATION_SCHEMA.VIEW_DEFINITION`); una vista cifrada (`WITH ENCRYPTION`) o sin permiso `VIEW DEFINITION` no tiene definición | Aviso `VIEW_DEFINITION_UNAVAILABLE` y la vista no se emite |
| DEFAULT, columnas calculadas, CHECK e índices filtrados sin permiso `VIEW DEFINITION` | SQL Server dice que existen, pero no su texto: no se pueden traducir | El plan avisa de cada uno (`DEFAULT_EXPRESSION_SKIPPED`, `GENERATED_COLUMN_FLATTENED`, `CHECK_SKIPPED`, `INDEX_PREDICATE_LOST`) y muestra `<expresión>`. Conviene leer el origen con un usuario que tenga ese permiso |
| FKs circulares al final del script | Las dependencias circulares se emiten como `ALTER TABLE ADD CONSTRAINT` al final | El script completo es ejecutable en orden sin desactivar comprobaciones de FK |
| Migración de una parte del schema (5.9.0) | Con un filtro de tablas por patrones (p. ej. `MVG_*`, sin distinguir mayúsculas) solo se migran las tablas y vistas que casan; los procedimientos y funciones se migran siempre | Si ninguna tabla casa, no se genera el plan. Una clave foránea hacia una tabla que queda fuera se crea al final del script con un aviso, y esa tabla debe existir ya en el destino |

## 3. Casos de Uso

### Flujo principal

```mermaid
flowchart TD
    PL["Planificador\n(source='sqlserver')"]
    EX["Extractor SQL Server\n(catálogo sys.*)"]
    TR_OR["Transformador → Oracle"]
    TR_MB["Transformador → MariaDB / MySQL"]
    TR_PG["Transformador → PostgreSQL"]
    EM["Generadores DDL\n(por motor destino)"]
    OUT["Plan de Migración\n.emit_ddl() → .sql\n.execute(target)"]

    PL --> EX
    EX --> TR_OR & TR_MB & TR_PG
    TR_OR & TR_MB & TR_PG --> EM
    EM --> OUT
```

### Flujos alternativos

**Stored procedures y funciones:** El módulo extrae el cuerpo T-SQL (`OBJECT_DEFINITION`) verbatim. La sintaxis T-SQL (variables `@`, `TOP`, `NOLOCK`, `GETDATE()`) no se traduce automáticamente. Va comentado en el script y `execute()` no lo envía (aviso `ROUTINE_PASSTHROUGH`): hay que adaptarlo y crearlo a mano.

**Tipos geoespaciales:** `GEOGRAPHY` y `GEOMETRY` se crean como `GEOMETRY` en MariaDB, MySQL y PostgreSQL, y como `CLOB` en Oracle, siempre con un aviso. PostgreSQL necesita la extensión PostGIS (`CREATE EXTENSION postgis`): sin ella, la tabla no se crea. Hay que convertir los datos a mano. Hasta la 10.3.0 salían como texto, con un aviso de tipo desconocido.

**Límites y exclusiones:**

- Destinos: Oracle, MariaDB, MySQL y PostgreSQL (origen y destino no pueden ser el mismo motor)
- No migra filas de datos, solo la estructura (DDL)
- No soporta columnas computadas, UDTs, tipos alias ni tablas temporales
- Las vistas se reescriben con sqlglot (extra `util_bbdd[migrate]`); sin él, se copian sin reescribir ([reescritura de vistas](migrate_views.md))
- Se migran los comentarios de tablas y columnas (desde 0.21.0) y de vistas hacia PostgreSQL, SQL Server y Oracle
  (desde 0.22.0; MariaDB/MySQL no tienen comentarios de vista: aviso `VIEW_COMMENT_UNSUPPORTED`). Los de rutinas
  se escriben en el script (desde 0.23.0)

## 4. Criterios de Aceptación

Derivados de los tests de la migración con SQL Server como origen.

| ID | Dado | Cuando | Entonces |
|---|---|---|---|
| AC-01 | Columnas `VARCHAR(MAX)`/`NVARCHAR(MAX)` y `VARBINARY(MAX)` (longitud `-1` en el catálogo) | Se transforman a MariaDB, Oracle o PostgreSQL | Se obtiene `LONGTEXT`/`LONGBLOB`, `CLOB`/`BLOB` o `TEXT`/`BYTEA` |
| AC-02 | Una columna `IMAGE` | Se transforma a MariaDB | Pasa a `LONGBLOB` con aviso |
| AC-03 | Una columna IDENTITY | Se extrae y se transforma a Oracle o PostgreSQL | Se marca como autoincremento y lo conserva en el destino; una columna con default `((0))` conserva el default y no es autoincremento |
| AC-04 | Una vista con una definición de más de 4000 caracteres | Se extrae | Se obtiene la definición completa, sin truncar |
| AC-05 | Una vista cuya definición no está disponible (p. ej. cifrada) o con lista de columnas en la cabecera | Se extrae | Queda el aviso `VIEW_DEFINITION_UNAVAILABLE` o `VIEW_HEADER_COLUMNS` |
| AC-06 | Una rutina CLR junto a una T-SQL | Se extraen las rutinas | Solo se migra la de T-SQL |

## 5. Glosario y Términos

| Término | Definición |
|---|---|
| IDENTITY | Mecanismo de autoincremento en SQL Server; equivale a `AUTO_INCREMENT` (MariaDB), `SERIAL` (PostgreSQL) o `SEQUENCE+TRIGGER` (Oracle) |
| T-SQL | Dialecto SQL propietario de SQL Server con extensiones propias (`@variables`, `TOP`, `NOLOCK`, `GETDATE()`) |
| Pass-through | Estrategia que emite el código fuente de rutinas (y de vistas sin sqlglot o con `view_strategy="passthrough"`) sin modificarlo, con aviso de revisión manual |
| `sys.sql_modules` | Vista del catálogo interno de SQL Server que expone el código fuente de procedimientos, funciones y vistas |
