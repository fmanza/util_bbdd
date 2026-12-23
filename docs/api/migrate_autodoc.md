# Migración DDL

`MigrationPlanner` traduce el esquema de un motor a DDL de otro y devuelve un `MigrationPlan`. Referencia curada por
motor de origen: [Oracle](migrate_oracle_source.md), [MariaDB](migrate_mariadb_source.md),
[SQL Server](migrate_sqlserver_source.md), [PostgreSQL](migrate_postgresql_source.md), [MySQL](migrate_mysql.md) y
[vistas](migrate_views.md).

---

## MigrationPlanner

::: util_bbdd.migrate.planner.MigrationPlanner
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## MigrationPlan

::: util_bbdd.migrate.ir.models.MigrationPlan
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## MigrationWarning

::: util_bbdd.migrate.ir.models.MigrationWarning
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Comprobación del destino y ejecución (4.3.0)

Resultados de `MigrationPlan.check_target()` y `MigrationPlan.execute()`.

::: util_bbdd.migrate.ir.models.TargetCheck
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.ExecutionResult
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.MissingReference
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.SkippedStatement
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.StatementFailure
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.TextSettings
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.LongKey
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Deshacer una ejecución (9.11.0)

Resultado de `MigrationPlan.undo()`.

::: util_bbdd.migrate.ir.models.UndoResult
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.UndoneObject
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.KeptObject
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Crear la base de destino (9.11.0)

::: util_bbdd.migrate.databases.create_database
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.databases.database_creation_options
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.databases.CreatedDatabase
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata.databases.DatabaseCreationOptions
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata.databases.DatabaseCollation
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## write_plan_excel

Plan de migración en Excel, en español o en inglés (9.12.0). Se importa desde `util_bbdd.migrate`.

::: util_bbdd.migrate.reporters.excel.write_plan_excel
    options:
      show_source: false
      heading_level: 3

---

## write_target_excel

Comprobación del destino, resultado de aplicar el plan y de deshacerlo en Excel, en español o en inglés (9.12.0). Se importa
desde `util_bbdd.migrate`.

::: util_bbdd.migrate.reporters.excel.write_target_excel
    options:
      show_source: false
      heading_level: 3

---

## TypeChoice

Elección de tipo destino por tipo origen de `MigrationPlanner.type_choices()` para `type_overrides` (6.0.0).

::: util_bbdd.migrate._compat.type_choices.TypeChoice
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Representación canónica, emisor Oracle y charset

Modelo intermedio (IR) del esquema, emisor DDL de Oracle y validación de charset/collation de MariaDB/MySQL. Se importan desde `util_bbdd.migrate`. Constantes: `DEFAULT_CHARSET = "utf8mb4"` y `DEFAULT_COLLATION = "utf8mb4_uca1400_ai_ci"`. `WarningCategory` y `WarningCode` son los `Literal` de `MigrationWarning.category` y `MigrationWarning.code` (valores en el código fuente de `migrate/ir/models.py`).

::: util_bbdd.migrate.ir.models.CanonicalTable
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.CanonicalColumn
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.CanonicalIndex
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.ir.models.CanonicalRoutine
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.emitters.oracle.OracleDDLEmitter
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.migrate.charset.validate_charset
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.migrate.charset.validate_collation
    options:
      show_source: false
      heading_level: 3
