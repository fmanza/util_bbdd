# Migración MariaDB como Origen

## 1. Descripción General

Genera automáticamente el script SQL de creación de estructura (DDL) de un schema MariaDB completo, listo para ejecutarse en Oracle, MySQL, SQL Server o PostgreSQL. Cubre tablas, columnas, claves primarias, claves foráneas, índices, vistas y tipos de datos, adaptando cada elemento a las reglas del motor destino sin modificar la base de datos origen ni la de destino hasta que el usuario lo autorice.

Responde a la pregunta "¿cómo paso mi estructura MariaDB a otro motor sin reescribir el DDL a mano?" de forma reproducible y auditada: cada decisión de conversión queda registrada como aviso con nivel de severidad.

**Precondiciones:**

- Un `SyncDatabaseManager` del MariaDB origen (o una `MetadataSource`), con permisos de lectura sobre
  `INFORMATION_SCHEMA` del schema a migrar: `MigrationPlanner(...).plan(manager, schema)`
- Nombre del schema MariaDB a migrar identificado (equivale a `TABLE_SCHEMA`)
- Motor destino decidido: Oracle, MySQL, SQL Server o PostgreSQL
- Opcional: conexión activa al servidor destino si se desea ejecución directa

## 2. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Nombres preservados por defecto | Tablas, columnas, índices y FKs conservan el nombre original MariaDB | Solo se truncan si superan el límite del motor destino |
| Truncado determinista de identificadores | Nombres demasiado largos se recortan con sufijo hash de 4 chars; límites: Oracle 30 bytes, SQL Server 128 caracteres, PostgreSQL 63 bytes, MySQL 64 caracteres | El sufijo garantiza unicidad; cada truncado queda en el plan como aviso |
| `AUTO_INCREMENT` → equivalente destino | Columnas `AUTO_INCREMENT` se convierten al mecanismo equivalente del motor destino | El mecanismo de autoincremento queda funcional en el motor destino |
| Texto hacia Oracle en caracteres (9.1.0) | `VARCHAR(n)`, `TINYTEXT`, `ENUM` y `SET` se emiten como `VARCHAR2(n CHAR)` (`255 CHAR` en los tres últimos; más en `ENUM` y `SET` si su valor más largo no cabe, 11.2.0): cuenta caracteres, como el origen; con `n > 1000` un aviso `INFO` recuerda que un valor no puede pasar de 4000 bytes (`MAX_STRING_SIZE=STANDARD`) | Antes `VARCHAR2(n)` (bytes por defecto): un texto con tildes o eñes de `n` caracteres no cabía en Oracle |
| Enteros `UNSIGNED` a un tipo mayor (9.1.0) | `SMALLINT UNSIGNED` → `INTEGER`/`INT`, `INT UNSIGNED` → `BIGINT` y `BIGINT UNSIGNED` → `NUMERIC(20,0)` en PostgreSQL y SQL Server; hacia Oracle `MEDIUMINT UNSIGNED` → `NUMBER(8,0)` y `BIGINT UNSIGNED` → `NUMBER(20,0)`. Aviso `INFO` por columna | Antes se usaba el tipo con signo y los valores altos fallaban al cargar |
| `TEXT`/`LONGTEXT` → tipos equivalentes | Tipos de texto largo se mapean al tipo más cercano del motor destino | Posible cambio de límite máximo de caracteres; aviso registrado en plan |
| FKs que referencian tablas externas omitidas | Claves foráneas fuera del schema migrado se excluyen del script | Aviso registrado; el desarrollador gestiona esas referencias manualmente |
| FKs circulares al final del script | Las dependencias circulares se emiten como `ALTER TABLE ADD CONSTRAINT` al final | El script completo es ejecutable en orden sin desactivar comprobaciones de FK |
| Vistas reescritas al destino | El SQL de las vistas se reescribe al dialecto destino con sqlglot (ver [reescritura de vistas](migrate_views.md)); sin sqlglot se copia sin reescribir | Aviso de revisión por cada vista |
| Migración de una parte del schema (5.9.0) | Con un filtro de tablas por patrones (p. ej. `MVG_*`, sin distinguir mayúsculas) solo se migran las tablas y vistas que casan; los procedimientos y funciones se migran siempre | Si ninguna tabla casa, no se genera el plan. Una clave foránea hacia una tabla que queda fuera se crea al final del script con un aviso, y esa tabla debe existir ya en el destino |

## 3. Casos de Uso

### Flujo principal

```mermaid
sequenceDiagram
    actor Dev as Desarrollador / DBA
    participant Plan as Planificador de Migración
    participant Ext as Extractor MariaDB
    participant Tra as Transformador de Tipos
    participant Emi as Generador DDL

    Dev->>Plan: Configurar (mariadb → destino, parámetros)
    Dev->>Plan: Planificar (conexión MariaDB, nombre schema)
    Plan->>Ext: Extraer tablas, columnas, PKs, FKs, índices, vistas
    Note over Ext: Consultas INFORMATION_SCHEMA
    Ext-->>Plan: Modelo intermedio canónico
    Plan->>Tra: Mapear tipos MariaDB al dialecto destino
    Tra-->>Plan: Estructura transformada y lista de avisos
    Plan->>Emi: Generar script DDL ordenado por dependencias
    Emi-->>Plan: Plan de migración listo

    alt Exportar como fichero SQL
        Dev->>Plan: Obtener DDL
        Plan-->>Dev: Script SQL completo
    else Ejecutar directamente en destino
        Dev->>Plan: Ejecutar en destino
        Plan-->>Dev: DDL aplicado sentencia a sentencia
    end
```

### Flujos alternativos

**Vistas con SQL MariaDB-específico:** el SQL de las vistas se reescribe al dialecto destino (ver [reescritura de vistas](migrate_views.md)); las construcciones sin traducción fiable se copian sin reescribir con aviso de revisión manual.

**Límites y exclusiones:**

- Destinos: Oracle, MySQL, SQL Server y PostgreSQL (origen y destino no pueden ser el mismo motor)
- No migra filas de datos, solo la estructura (DDL)
- Los procedimientos y funciones se emiten verbatim (pass-through, aviso `ROUTINE_PASSTHROUGH`): la sintaxis no se
  traduce. Hacia MySQL se crean con `execute()`; hacia Oracle, SQL Server y PostgreSQL van comentados en el script y
  `execute()` no los envía. No migra triggers
- Las vistas se reescriben con sqlglot (extra `util_bbdd[migrate]`); sin él, se copian sin reescribir ([reescritura de vistas](migrate_views.md))
- No modifica ni consulta la base de datos MariaDB de forma destructiva

## 4. Criterios de Aceptación

Derivados de los tests de la migración con MariaDB como origen.

| ID | Dado | Cuando | Entonces |
|---|---|---|---|
| AC-01 | Una columna `TEXT` | Se transforma a Oracle, SQL Server o PostgreSQL | Se obtiene `CLOB`, `NVARCHAR(MAX)` o `TEXT` respectivamente |
| AC-02 | Una columna `AUTO_INCREMENT` de la clave primaria | Se transforma a cualquiera de los tres destinos | Conserva el autoincremento |
| AC-03 | Un nombre de tabla de 40 caracteres | Se transforma a Oracle | Se recorta a 30 con aviso |
| AC-04 | Un nombre de tabla de 70 caracteres | Se transforma a PostgreSQL | Se recorta a 63 con aviso |
| AC-05 | Un nombre de tabla de 40 caracteres, o de 140 | Se transforma a SQL Server | El de 40 se conserva sin aviso; el de 140 se recorta a 128 con aviso |
| AC-06 | Una columna `ENUM` | Se transforma a PostgreSQL | Pasa a `TEXT` con un aviso `WARNING` |
| AC-07 | Una clave foránea a una tabla fuera del schema migrado | Se transforma | Queda marcada con aviso para gestionarla a mano |

## 5. Glosario y Términos

| Término | Definición |
|---|---|
| DDL | Data Definition Language: sentencias SQL que definen la estructura de la base de datos |
| Pass-through | Estrategia que emite el código fuente (rutinas; vistas sin sqlglot o con `view_strategy="passthrough"`) sin modificarlo, con un aviso de revisión manual |
| Plan de migración | Objeto que contiene el DDL generado, los avisos y métodos para exportar o ejecutar el script |
| `TABLE_SCHEMA` | Nombre del schema en MariaDB tal como aparece en `INFORMATION_SCHEMA.TABLES` |
