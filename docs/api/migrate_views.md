# API — Migración de vistas entre motores

Reescritura del SQL de las vistas al dialecto destino con sqlglot (`view_strategy` de `MigrationPlanner`) y
validación de las vistas de un plan contra el destino (`MigrationPlan.validate_views`). Código en
`src/util_bbdd/migrate/views/`.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    PL["MigrationPlanner(view_strategy)"]
    RS["resolve_view_strategy\n(_dialects.py)"]
    EX["Extractor del origen\n(CanonicalView con SQL nativo)"]
    TR["transpile_views\n(transpiler.py)"]
    RW["Reescrituras por par\n(_rewrites.py)"]
    PT["Transformer del par\n(pass-through)"]
    PLAN["MigrationPlan\n.views / .warnings"]
    VAL["validate_plan_views\n(validation.py)"]

    PL --> RS
    PL --> EX
    EX -->|"transpile"| TR
    TR --> RW
    EX -->|"passthrough"| PT
    TR & PT --> PLAN
    PLAN -->|".validate_views(target)"| VAL
```

`transpile_view` analiza el SQL con el dialecto sqlglot del origen, cualifica columnas con el esquema de tipos del
plan, aplica las reescrituras del par (`_rewrites.py`, `_dates.py`, `_fidelity.py`, `_functions.py`, `_fixed_chars.py`, `_booleans.py`, `_zones.py`), sustituye los nombres por los del plan y genera el SQL con el
dialecto destino; al final comprueba que el destino tiene las funciones que usa ese SQL (`_missing.py`). `transpile_views` resuelve cada vista después de las que lee, para conocer el tipo de sus columnas.
Si algún paso falla o detecta una construcción sin traducción fiable, devuelve la vista sin
reescribir con un aviso.

## 2. Modelo de Datos / Contratos

### API pública

| Clase / Función | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `MigrationPlanner` | `(source_engine, target_engine, ..., view_strategy="auto")` | Estrategia de vistas del plan | instancia |
| `MigrationPlan.validate_views` | `(target_connection=None, *, include_tables=True, audit_sink=None)` | Valida las vistas del plan en el destino sin dejar cambios | `list[ViewValidationResult]` |
| `ViewValidationResult` | dataclass `(view, valid, method, error)` | Resultado por vista | — |
| `ViewStrategy` | `Literal["auto", "transpile", "passthrough"]` | Tipo de `view_strategy` | — |
| `migrate.views.resolve_view_strategy` | `(strategy: str)` | Normaliza la estrategia; `"auto"` → `"transpile"` o `"passthrough"` | `str` |
| `migrate.views.sqlglot_available` | `()` | Indica si sqlglot se puede importar | `bool` |
| `migrate.views.transpiler.transpile_views` | `(views, ctx: ViewTranspileContext)` | Reescribe una lista de vistas | `list[CanonicalView]` |

`ViewStrategy` y `ViewValidationResult` se exportan desde `util_bbdd.migrate`.

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `view_strategy` | `str` | `"auto"`, `"transpile"` o `"passthrough"` (sin distinguir mayúsculas) | `"transpile"` exige sqlglot |
| `target_connection` | `SyncDatabaseManager`, `Engine` o `Connection` | Destino de la validación | Obligatorio con destino PostgreSQL o SQL Server; se ignora en el resto. Un `Engine` no debe estar en `AUTOCOMMIT` |
| `include_tables` | `bool` | Crear también las tablas del plan en la transacción de validación | Con `False`, las tablas deben existir ya en el destino |

### Contrato de salida

- **`CanonicalView.query`** — SQL del `SELECT` en el dialecto destino (sin `CREATE VIEW`); lo envuelve el emisor DDL.
- **`CanonicalView.warnings`** — avisos por vista (`category="VIEW"`); para filtrarlos, usa `code` (estable desde
  0.22.0), no el texto de `target_type`:

| `code` | `target_type` | Severidad | Significado |
|---|---|---|---|
| `VIEW_REWRITTEN` | `VIEW (reescrita)` | `INFO` | Vista reescrita al dialecto destino; revisar |
| `VIEW_ORACLE_SEMANTICS` | `VIEW (semántica Oracle)` | `WARNING` | Origen o destino Oracle: cadena vacía = `NULL`, `\|\|` ignora `NULL` |
| `VIEW_EXTERNAL_REFERENCE` | `VIEW (referencia externa)` | `WARNING` | Usa objetos fuera del schema migrado |
| `VIEW_HIERARCHY` | `VIEW (jerarquía)` | `WARNING` | `CONNECT BY` convertido en CTE recursiva: límite de recursión del destino, ciclos (o `NOCYCLE` con el camino de antepasados: array en PostgreSQL, texto en el resto), orden |
| `VIEW_NOT_REWRITTEN` | `VIEW (sin reescribir)` | `WARNING` | Copiada sin reescribir (construcción sin traducción, error de sqlglot o sin sqlglot); con `CONNECT BY`, el motivo entre paréntesis |

- **`ViewValidationResult`** — `view` (nombre en el destino), `valid` (`True`/`False`, o `None` si no se validó),
  `method` (`"transaction"`, `"syntax"` o `"none"`) y `error` (primera línea del error del motor o de sqlglot, o el
  motivo de no validar). Las vistas sin SQL no aparecen.

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `ValueError` | `view_strategy` no válida; `validate_views` con destino PostgreSQL o SQL Server sin `target_connection` |
| `ImportError` | `view_strategy="transpile"` sin sqlglot (mensaje con `pip install "util_bbdd[migrate]"`) |
| `valid=None`, `method="none"` | Destino MySQL, MariaDB u Oracle sin sqlglot: no se puede validar sin dejar objetos |

## 3. Componentes y Clases

| Componente | Responsabilidad |
|---|---|
| `views/_dialects.py` | `ViewStrategy`, `SQLGLOT_DIALECT` (MariaDB usa el dialecto `mysql`), `resolve_view_strategy`, `sqlglot_available` |
| `views/transpiler.py` | `ViewTranspileContext` (motores, schema origen, nombres, tipos y columnas enteras del plan) y `transpile_view(s)` |
| `views/_nodes.py` | Tipos de los nodos (`annotate`, con el tipo que da cada motor a la resta de fechas), SQL ya resuelto del destino (`target_sql`) y `NotTranslatable`, el motivo para no reescribir (10.7.0) |
| `views/_dates.py` | `date_arithmetic`: sumas, restas y diferencias de fechas con la unidad y el resultado del origen (10.7.0) |
| `views/_fidelity.py` | Límites de filas, conversiones de tipo, formatos y funciones de fecha: traduce lo comprobado y renuncia con el resto (10.7.0) |
| `views/_functions.py` | Funciones con el mismo nombre y otro resultado: `AVG`, `ROUND`, `GREATEST`, longitudes, `SUBSTR`, `INSTR` y concatenación con `NULL` (10.8.0) |
| `views/_fixed_chars.py` | Espacios finales de los textos `CHAR(n)`: qué columnas lo son, también desde una subconsulta, y dónde cambian el resultado (10.8.0) |
| `views/_booleans.py` | `BIT`, `BOOLEAN` y comparaciones usadas como valor (10.8.0) |
| `views/_zones.py` | `AT TIME ZONE`, `FROM_TZ` y fechas con zona (10.8.0) |
| `views/_missing.py` | Funciones que no existen en cada destino, medidas en motor real (10.8.0) |
| `views/_rewrites.py` | Artefactos del catálogo (`CONVERT ... USING`, `TO_DAYS`, casts de PostgreSQL), `(+)`, `ROWNUM`, `ILIKE`, agregados de texto, tipos de Oracle, construcciones sin traducción |
| `views/_connect_by.py` | `CONNECT BY` → CTE recursiva (`oracle_connect_by`) y sus límites por destino |
| `views/validation.py` | `ViewValidationResult` y `validate_plan_views`: transacción con un *savepoint* por sentencia en PostgreSQL/SQL Server; sintaxis con sqlglot en el resto |
| `_compat/sql_view_header.py` | Separa la cabecera `CREATE VIEW v (a, b) AS` de SQL Server del `SELECT` |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `sqlglot>=30,<31` (extra `util_bbdd[migrate]`) | Análisis y generación de SQL por dialecto | No | `"auto"` copia sin reescribir; `"transpile"` lanza `ImportError`; validación `"none"` en destinos no transaccionales |
| Conexión al destino | Validación transaccional | Solo con destino PostgreSQL o SQL Server | `ValueError` |

## 5. Ejemplos Relacionados

- [Ejemplo: Migración de Vistas (PostgreSQL → MySQL)](../examples/migrate_views.md) — vista reescrita con sqlglot, su aviso `VIEW_REWRITTEN` y la validación sintáctica
- Guía paso a paso: [Migración DDL entre motores § 3.5](../guides/ddl_migration_guide.md)
