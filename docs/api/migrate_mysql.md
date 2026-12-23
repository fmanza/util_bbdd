# API — Migración con MySQL (origen y destino)

Añade MySQL a `MigrationPlanner` como origen y como destino. Reutiliza las capas de MariaDB (mismo
`INFORMATION_SCHEMA` y misma sintaxis de tipos) y solo especializa lo que difiere: la lectura de columnas, el
emisor DDL y los dos pares dentro de la familia (MySQL ↔ MariaDB).

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    PL["MigrationPlanner"]
    subgraph Origen_MySQL["Origen MySQL"]
        EXM["MySQLSchemaExtractor\n(hereda de MariaDBSchemaExtractor)"]
        TRX["MariaDBTo{Oracle,SQLServer,PostgreSQL}Transformer"]
        TRMM["MySQLToMariaDBTransformer"]
    end
    subgraph Destino_MySQL["Destino MySQL"]
        TRS["{Oracle,SQLServer,PostgreSQL}ToMariaDBTransformer"]
        TRMY["MariaDBToMySQLTransformer\n(extractor MariaDBFullTypeSchemaExtractor)"]
        EMY["MySQLDDLEmitter\n(hereda de MariaDBDDLEmitter)"]
    end
    OUT["MigrationPlan\n.emit_ddl() / .execute(target)"]

    PL --> EXM
    EXM --> TRX & TRMM
    PL --> TRS & TRMY
    TRS & TRMY --> EMY
    TRX & TRMM & EMY --> OUT
```

## 2. Modelo de Datos / Contratos

### API pública

| Clase / Función | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `MigrationPlanner` | `(source_engine, target_engine, charset, collation, engine, ...)` | Admite `"mysql"` como origen y destino (20 pares) | instancia |
| `MigrationPlanner.plan` | `(connection, schema: str, *, table_filter=None)` | Extrae, transforma y consolida en plan ejecutable; con `table_filter` (`TableFilter.from_patterns` de `util_bbdd.metadata`, 5.9.0) solo las tablas y vistas que casan con los patrones | `MigrationPlan` |
| `MySQLSchemaExtractor` | `(source, *, full_column_types=False)` | Extractor de MySQL; `full_column_types=True` guarda `COLUMN_TYPE` | instancia |
| `MariaDBFullTypeSchemaExtractor` | `(source)` | Extractor de MariaDB con `COLUMN_TYPE` (par MariaDB → MySQL) | instancia |
| `MySQLDDLEmitter` | `(charset, collation, engine="InnoDB")` (`None` en los dos primeros: no se escribe, 9.11.0) | DDL MySQL; enteros sin ancho salvo `TINYINT(1)` | instancia |
| `MariaDBToMySQLTransformer` / `MySQLToMariaDBTransformer` | `()` | Pares de la familia: tipo completo del origen | instancia |
| `validate_mysql_collation` | `(collation: str)` | Valida la collation para MySQL | `str` |
| `DEFAULT_COLLATION_MYSQL` | constante | `utf8mb4_0900_ai_ci` | `str` |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `source_engine` | `str` | Motor origen | `"oracle"`, `"mariadb"`, `"mysql"`, `"sqlserver"` o `"postgresql"` |
| `target_engine` | `str` | Motor destino | Los mismos; distinto del origen |
| `collation` | `str` | COLLATE de las tablas (destinos MariaDB y MySQL) | Con destino `"mysql"`, el valor por defecto se sustituye por `DEFAULT_COLLATION_MYSQL`; `utf8mb4_uca1400_ai_ci` explícita lanza `ValueError` |
| `connection` | `SyncDatabaseManager` o `MetadataSource` | Manager del origen (`db_type="mysql"` si el origen es MySQL) | Lee el catálogo con `metadata_source` (snapshot de `metadata/`, una consulta por tipo de objeto; ADR-003) |
| `schema` | `str` | Schema origen; en MySQL, el nombre de la base de datos | — |
| `table_filter` | `TableFilter \| None` | Tablas y vistas a migrar por patrones *glob* sin distinguir mayúsculas (5.9.0) | Las rutinas no se filtran; si no casa nada, `ValueError`. Una FK hacia una tabla de fuera va como `ALTER TABLE` al final, con el aviso `FK_OUTSIDE_FILTER` |

### Contrato de salida

- **`MigrationPlan.emit_ddl()`** — `str` con el script DDL, ordenado por dependencias FK. Con destino MySQL:
  `ENGINE=InnoDB DEFAULT CHARSET=... COLLATE=utf8mb4_0900_ai_ci` (o la collation indicada).
- **`MigrationPlan.warnings`** — incluye un aviso por cada tipo exclusivo de MariaDB sustituido (`UUID`, `INET4`,
  `INET6`).
- **`MigrationPlan.table_filter`** / **`MigrationPlan.frontier`** (5.9.0) — el filtro aplicado y las tablas de fuera unidas por FK a las del plan (con `TableFilter.frontier`, `True` por defecto); viajan en `to_dict()`/`from_dict()` como claves opcionales (`format_version` no cambia). Las FK hacia tablas de fuera llevan `CanonicalFK.outside_filter=True`. Una vista del plan que lea una tabla de fuera falla en el destino si esa tabla no existe: compruébalo con `validate_views` (modo seco).

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `ValueError` | Motor no soportado, origen igual a destino, o collation no válida en MySQL; ninguna tabla ni vista casa con `table_filter` (5.9.0) |
| `MigrationStatementError` | Una sentencia de `execute()` falla (`stop_on_error=True`); subclase de `DatabaseOperationError` (4.3.0). Contrato completo de `execute()`, `check_target()` y `to_dict()` en [Oracle como origen](migrate_oracle_source.md) |
| Aviso `DEFAULT_EXPRESSION_SKIPPED` | Default con una función del origen sin equivalente en el destino: la columna se crea sin `DEFAULT` (9.7.0). `newid()` y las demás funciones de UUID y de hora UTC sí se traducen |

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `MySQLSchemaExtractor` | Snapshot de `metadata/` → IR; los defaults literales llegan entrecomillados desde `MySQLCatalog` (convenio de MariaDB; `metadata.mariadb.catalog.quote_literal_default`) |
| `MariaDBFullTypeSchemaExtractor` | Igual, con `COLUMN_TYPE` completo y los defaults de MariaDB |
| `MySQLDDLEmitter` | Emisor de MariaDB con enteros sin ancho de visualización |
| `MySQLFamilyTransformer` | Base de los pares MySQL ↔ MariaDB: tipo completo del origen salvo `_TYPE_OVERRIDES` |
| `MariaDBToMySQLTransformer` | `UUID` → `CHAR(36)`, `INET4` → `VARCHAR(15)`, `INET6` → `VARCHAR(39)` |
| `MySQLToMariaDBTransformer` | Tipo completo sin sustituciones |

`COLUMN_TYPE` llega en la consulta común de columnas de `metadata/mariadb/catalog.py` (`MariaDBCatalog`, que
`MySQLCatalog` hereda), el único punto autorizado para SQL de introspección; `full_column_types` solo decide si el
extractor lo guarda en `source_type`.

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `SyncDatabaseManager` con `db_type="mysql"` | Acceso a `INFORMATION_SCHEMA` (origen MySQL) | Sí, si el origen es MySQL | Extracción imposible |
| `pymysql` (extra `util_bbdd[mysql]`) | Driver de MySQL | Sí, para conectar con MySQL | `DriverError` al crear el manager |
| MySQL 8.0+ | Destino | Sí | `utf8mb4_0900_ai_ci` no existe en versiones anteriores |

## 5. Ejemplos Relacionados

- [Ejemplo: Migración MySQL → PostgreSQL](../examples/migrate_mysql.md) — plan, avisos y DDL de un schema MySQL; collation con MySQL como destino
- [Migración MariaDB como origen](migrate_mariadb_source.md) — capas que MySQL reutiliza como origen
