# Guía: Volcado de datos entre motores

## 1. Objetivo

Copiar todos los datos de un esquema origen a otro destino (mismo motor o motores distintos)
respetando automáticamente el orden de las claves foráneas, con limpieza opcional del destino e
informe Excel de auditoría. Es un **how-to operativo**: para el detalle de las 7 fases y los
contratos completos, ver la [documentación funcional](../functional/dump_data_export.md) y la
[referencia técnica](../api/dump.md).

El volcado mueve **solo datos, nunca DDL**: las tablas destino deben existir previamente. Si
necesitas crear primero la estructura en otro motor, usa la
[guía de migración DDL](ddl_migration_guide.md).

## 2. Requisitos Previos

- Python 3.15+ con `util_bbdd` instalado y los drivers de **ambos** motores (ver [Instalación](../installation.md)).
- Dos engines SQLAlchemy **conectables**:
    - Origen: permiso `SELECT` sobre las tablas a volcar.
    - Destino: permisos `INSERT`, `DELETE`/`TRUNCATE` y gestión de constraints.
- Las **tablas destino ya creadas** (el volcado no aplica DDL).
- Un directorio donde escribir el informe Excel.

## 3. Pasos

### 3.1 Obtener los engines de origen y destino

Usa `SyncDatabaseManager.get_sqlalchemy_engine()` para que el engine incluya `pool_pre_ping=True`
y `pool_recycle=3600` (evita `Server has gone away` en MariaDB/MySQL):

```python
from util_bbdd.managers import SyncDatabaseManager

src_mgr = SyncDatabaseManager("postgresql", {
    "host": "prod-db", "user": "reader",
    "password": "<reemplazar>", "database": "ventas",
})
dst_mgr = SyncDatabaseManager("sqlserver", {
    "host": "analytics-db", "user": "writer",
    "password": "<reemplazar>", "database": "ventas_bi",
})
```

### 3.2 Configurar el volcado

```python
from pathlib import Path
from util_bbdd.dump import DumpConfig, DumpOrchestrator

config = DumpConfig(
    source_engine=src_mgr.get_sqlalchemy_engine(),
    target_engine=dst_mgr.get_sqlalchemy_engine(),
    source_schema="public",   # None = schema por defecto del engine
    target_schema="dbo",
    tables=None,              # None = todas las tablas del origen
    chunk_size=5000,          # bájalo si en MariaDB/MySQL un lote con TEXT/JSON supera max_allowed_packet
    truncate_target=True,     # vaciar destino antes de cargar (full refresh); por defecto False (append, 5.0.0)
    output_dir=Path("reports"),
)
```

### 3.3 Ejecutar y recoger el resultado

```python
result = DumpOrchestrator(config).run()
```

`run()` ejecuta las 7 fases (introspección → análisis topológico FK → desactivar constraints →
limpieza → carga best-effort → rehabilitar constraints → informe Excel) y devuelve **siempre** un
`DumpResult`, incluso si alguna tabla falla (cada tabla es independiente).

### 3.4 Volcar solo parte del schema (5.9.0)

En lugar de la lista exacta `tables`, puedes elegir las tablas por patrones con `table_filter`. La semántica es la del
filtro de la documentación: *glob* sin distinguir mayúsculas, y `exclude` gana a `include`. `tables` y `table_filter`
son incompatibles.

```python
from util_bbdd.metadata import TableFilter

config = DumpConfig(
    source_engine=src_engine,
    target_engine=dst_engine,
    table_filter=TableFilter.from_patterns(include="MVG_*", exclude="*_BAK"),
    output_dir=Path("reports"),
)
plan = DumpOrchestrator(config).plan()   # vista previa: qué tablas entran y en qué orden
```

Los patrones se resuelven contra el catálogo del origen en cada `plan()` y `run()`. Las FK hacia tablas que quedan
fuera dan el aviso `OUTSIDE_REFERENCES`: sus filas deben existir ya en el destino. Si no casa ninguna tabla, `plan()` y
`run()` lanzan `DumpError`.

## 4. Verificación

Inspecciona el `DumpResult` y abre el informe Excel:

```python
print("Orden de carga:", result.load_order)
print("Ciclos FK:", result.cycles_detected)
print("Informe:", result.report)

errores = [t for t in result.table_results if t.status == "error"]
for t in errores:
    print("ERROR:", t.table_name, "→", t.error_msg)
```

El volcado es correcto cuando: `errores` está vacío, `result.report` apunta a un fichero
`reports/dump_report_<timestamp>.xlsx` existente, y:
- Sus hojas **Auditoría Tablas**, **Tablas Faltantes** y **Columnas Inexistentes** no listan incidencias inesperadas.
- La hoja **Errores de Reactivación** **no debe existir** (solo aparece si hay error general de reactivación de constraints).
- Con `bulk_audit_path`, la hoja **Auditoría Bulk** no debe tener celdas resaltadas en rojo ni naranja.
- Con `sync_pk_sequences=True` (por defecto), la hoja **Secuencias PK** no debe tener estados `ERROR`. Desde 9.5.0 los
  contadores solo avanzan, salvo con `truncate_target=True`, que los iguala al máximo volcado.

## 5. Variantes y Solución de Problemas

| Escenario / Error | Causa probable | Solución |
|---|---|---|
| Tabla con `status="missing_target"` | Existe en origen pero no en destino | Crea la estructura primero (migración DDL); el volcado no aplica DDL |
| Columna en `skipped_columns` | No existe en la tabla destino | Alinea el esquema destino o ignórala si es intencional (best-effort) |
| `Server has gone away` (MariaDB) | Engine sin `pool_pre_ping` y chunks grandes | Usa `get_sqlalchemy_engine()` y baja `chunk_size` a 500 |
| Duplicados tras el volcado | `truncate_target=False` (append) sobre datos ya existentes | Usa `truncate_target=True` para un full refresh |
| Volcado lento con millones de filas | Carga secuencial y atómica por defecto | Activa palancas opt-in (ver abajo) |
| `DumpReportError` al terminar | No se pudo escribir el Excel (permisos, fichero abierto, disco lleno); la carga ya se hizo | Recuperar el resultado de `exc.result` y revisar `exc.output_path` |
| `DumpConstraintError` «Hay un diario de constraints pendiente» (4.4.0) | Un volcado anterior con el mismo `output_dir` murió a mitad (SQL Server, PostgreSQL, Oracle) y pudo dejar constraints desactivadas | `restore_constraints(target_engine, "reports/constraints_journal.json")` y repetir el volcado ([detalle](../api/dump.md)) |
| `DUMP_JOURNAL_DATABASE_MISMATCH` al restaurar (11.1.0) | El engine no está en la base donde se escribió el diario | Usa el engine de esa base; si es la misma con otro nombre o en otro servidor, `check_database=False` |
| Aviso `TRUNCATE_CHILDREN_UNKNOWN` (11.1.0) | En MariaDB/MySQL, el usuario no ve todas las tablas del destino: vaciar una puede dejar huérfanas las filas de otra | Da al usuario `SELECT` sobre toda la base y repite la vista previa |
| Tabla en `error`: «No se pudo vaciar la tabla en el destino» (9.6.0) | Una tabla que no se vuelca la referencia por FK, o falta permiso | Incluye esa tabla en el volcado, vacíala antes o da el permiso; `plan()` lo avisa con `TRUNCATE_OUTSIDE_CHILDREN` |
| Tabla en `error`: «vaciarla cambiaría filas de tablas que no se vuelcan» (10.1.0) | Otra tabla la referencia con `ON DELETE CASCADE`, `SET NULL` o `SET DEFAULT` y no está en el volcado | Incluye esa tabla en el volcado ([detalle](../api/dump.md#tablas-que-no-se-vuelcan-1010)) |
| `DUMP_SOURCE_TABLES_NOT_FOUND` (10.1.0) | Una tabla de `tables` no está en el origen o el usuario no puede leerla | Corrige el nombre, `source_schema` o los permisos; no se ha tocado el destino |
| `row_difference` distinto de `0` (9.6.0) | Alguien escribió en el origen o en el destino durante el volcado, o el destino descarta filas (un trigger) | Compara las dos tablas y repite el volcado sin actividad |
| `DUMP_TIME_OUT_OF_RANGE` (9.6.0) | Un `TIME` de MySQL/MariaDB negativo o de 24 h o más | Corrige el dato, usa una columna de texto en el destino o `on_error="isolate"` |
| `server_side_copy="auto"` y `server_copy="different_server"` (9.6.0) | No se pudo demostrar que los dos lados son el mismo servidor | Ninguna: la tabla se copia por la vía normal, más lenta e igual de exacta |

| `DUMP_CONSISTENT_READ_UNAVAILABLE` (9.10.0) | El origen no puede dar una foto única; el mensaje dice por qué | En SQL Server, que el administrador active `ALLOW_SNAPSHOT_ISOLATION`; en el resto, ver la sección siguiente |
| `ORA-01466` con `read_consistency="snapshot"` | La estructura de la tabla cambió justo antes o durante el volcado | Repite el volcado |
| `ORA-01555` con `read_consistency="snapshot"` | Oracle ya no guarda los datos de ese instante | Vuelca en horas de menos escrituras o amplía el *undo* |

### El origen recibe escrituras durante el volcado

!!! warning "Por defecto no hay una foto única del origen"
    Cada tabla se lee en su propio momento. Una tabla hija puede traer filas cuyo padre no estaba al copiar la suya. Si la
    relación es una FK, sale como `failed`; **si no está declarada, nada lo indica**: `row_difference` da `0`.

| Opción | Cuándo |
|---|---|
| `read_consistency="snapshot"` (9.10.0) | El origen sigue en uso. Todas las tablas se leen en el mismo instante |
| *Database snapshot* de SQL Server | Quieres conservar el paralelo. Lo crea un administrador y la conexión de origen apunta a él; no hace falta la opción |
| Origen parado o réplica sin aplicar cambios | Puedes parar las escrituras |

Coste de `"snapshot"`:

- **Tiempo**: solo PostgreSQL conserva el paralelo; los demás leen tabla a tabla. Tampoco se copia dentro del servidor, y eso
  es lo que más se nota si lo usabas: en la medida del [ADR-007](../adr/ADR-007-lectura-consistente-volcado.md), unas cuatro veces más en
  SQL Server.
- **Origen**: queda una transacción abierta hasta que acaba la carga. El servidor guarda las versiones antiguas de las filas, y en
  PostgreSQL y MySQL un `ALTER` o un `TRUNCATE` de esas tablas espera al final.

### Palancas de rendimiento

Todas están desactivadas por defecto y se pueden combinar:

| Palanca | Parámetro `DumpConfig` | Efecto | Contrapartida |
|---|---|---|---|
| Cadencia de commit | `commit_every_n_chunks=N` | Commit cada N lotes; acota el undo log | La carga de la tabla deja de ser atómica |
| Gestión de índices | `manage_indexes=True` | Deshabilita índices secundarios no únicos durante la carga | DROP+recreate en PostgreSQL y MySQL/MariaDB InnoDB (destructivo; el DDL se loguea antes de borrar) |
| Paralelismo por tabla | `max_parallel_tables=N` | Tablas independientes en paralelo | Solo dentro del mismo nivel topológico FK |
| Paralelismo por rangos PK | `parallel_pk_ranges=N` o `"auto"` | Particiona una tabla con PK entera en N rangos; con `"auto"` (v3.0.0) solo donde las mediciones dicen que gana (hoy, destino SQL Server desde 3,5M filas) | Requiere destino sin triggers per-fila |

Para un script completo y la medición del impacto, ver el
[ejemplo ejecutable de volcado](../examples/dump_data_export.md) y la guía de
[Performance & Benchmarks](benchmarks.md).
