# Guía: Validación de Parámetros de Rendimiento (EngineReadinessAdvisor)

## Introducción

`EngineReadinessAdvisor` verifica automáticamente parámetros críticos de base de datos antes de ejecutar operaciones masivas (bulk INSERT/UPDATE/DELETE, volcado de datos). Detecta configuraciones subóptimas sin requerir permisos de administrador.

**Uso típico:**

```python
from util_bbdd import SyncDatabaseManager
from util_bbdd.connection import EngineReadinessAdvisor

# Crear manager
manager = SyncDatabaseManager(
    db_type="postgresql",
    conn_params={"host": "localhost", "user": "app", "password": "<reemplazar>", "database": "mydb", "pool_size": 10},
)

# Verificar readiness (una sola vez por Engine en el proceso; BulkCrud lo hace al crearse)
advisor = EngineReadinessAdvisor()
advisor.report_once(manager.get_sqlalchemy_engine())

# O el informe completo, sin pasar por el LOG: hallazgos + condiciones de la verificación
report = manager.get_engine_readiness()
print(report.supported, report.dynamic, [(f.level, f.check) for f in report.findings])

# 8.0.0: en inglés y solo lo que importa para escribir (solo lectura, privilegios, límites de sesión…)
report = manager.get_engine_readiness(locale="en", purpose="write")
```

Además del LOG, los hallazgos aparecen en los documentos y los Excel de auditoría (ver
[Informes: documentación y Excel de auditoría](#6-informes-documentacion-y-excel-de-auditoria)).

---

## Parámetros Validados por Motor

### MySQL / MariaDB

| Parámetro | Tipo | Rango | Recomendación |
|-----------|------|-------|----------------|
| `innodb_flush_log_at_trx_commit` | Dinámico | 0, 1, 2 | **1** (único valor ACID; OK). **2** se informa (INFO): más rápido en cargas, pero pierde hasta ~1 s de commits si cae el sistema operativo; solo durante una ventana de carga y volver a 1. **0** se avisa (WARNING): pierde también si cae `mysqld` |
| `innodb_redo_log_capacity` (MySQL 8.0.30+) | Dinámico | ≥512 MB | **1–2 GB** (evita checkpoints frecuentes del redo log en datasets >10 GB); si existe, se evalúa esta y no `innodb_log_file_size` |
| `innodb_log_file_size` (MariaDB, MySQL < 8.0.30) | Estático* | ≥512 MB | **1–2 GB** (evita rotación frecuente redo log >10GB datasets) |
| `innodb_write_io_threads` | Estático en MySQL | ≥1 | **nCPU/2** en SSD (paralelismo escritura; en `my.cnf`, requiere reinicio) |
| `innodb_buffer_pool_size` | Dinámico | ≥1 GB | **25–50% RAM** (25% mínimo, 50% óptimo) |
| `max_allowed_packet` | Dinámico | ≥16 MB | **64 MB** (INSERT multi-fila de ~1000 filas): WARNING por debajo de 16 MB, INFO por debajo de 64 MB (8.0.0) |

**Escritura y carga (8.0.0)**, leídas con una sola consulta `SHOW VARIABLES WHERE Variable_name IN (...)`:

| Comprobación | Nivel |
|---|---|
| `read_only` / `super_read_only` activo | CRITICAL: no se puede escribir |
| Privilegio de tablas temporales (`CREATE TEMPORARY TABLES`) | WARNING sin él (el UPDATE masivo va fila a fila); INFO si no se puede saber |
| `sql_mode` sin `STRICT_TRANS_TABLES` ni `STRICT_ALL_TABLES` | WARNING: los valores que no caben se truncan en silencio |
| `character_set_server` distinto de `utf8mb4` | INFO |
| `net_read_timeout` < 30, `net_write_timeout` < 60, `wait_timeout` < 600, `innodb_lock_wait_timeout` < 50 (s) | INFO |
| `log_bin` activo | INFO: la carga escribe también el binlog |

**\*MySQL 8.0.30+ ignora `innodb_log_file_size` (obsoleta): el advisor evalúa allí `innodb_redo_log_capacity`, que se
ajusta en caliente. MySQL 5.7/8.0 anteriores a 8.0.30 y MariaDB anteriores a 10.9: en `my.cnf`, requiere reinicio.**

**Ejemplo de hallazgos:**

```
✅ OK — innodb_buffer_pool_size = 1 GB
ℹ️ INFO — innodb_flush_log_at_trx_commit = 2 (durabilidad reducida; volver a 1 al terminar la carga)
⚠️ WARNING — innodb_flush_log_at_trx_commit = 0 (pierde commits también si cae mysqld)
```

---

### PostgreSQL

| Parámetro | Tipo | Rango | Recomendación |
|-----------|------|-------|----------------|
| `shared_buffers` | Estático* | ≥256 MB | **1 GB** (25% RAM, requiere reinicio) |
| `effective_cache_size` | Dinámico | ≥512 MB | **4 GB** (50% RAM, hint al planner) |
| `work_mem` | Dinámico | ≥16 MB | **64 MB** (sort/hash en memoria) |
| `maintenance_work_mem` | Dinámico | ≥64 MB | **256 MB** (CREATE INDEX post-bulk) |
| `random_page_cost` | Dinámico | 0.1–4.0 | **1.1** en SSD; **4.0** en HDD |
| `synchronous_commit` | Dinámico | on/off/local | **on** en producción; **off** en staging |

**Escritura y carga (8.0.0):**

| Comprobación | Nivel |
|---|---|
| `transaction_read_only = on` o réplica en recuperación (`pg_is_in_recovery()`) | CRITICAL: no se puede escribir |
| Privilegio `TEMPORARY` sobre la base de datos | WARNING sin él; INFO si no se puede saber |
| `max_wal_size` < 4 GB | INFO: checkpoints forzados en cargas grandes |
| `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout` distintos de 0 | WARNING: pueden cortar una carga larga |
| `server_encoding` distinto de `UTF8` | WARNING |
| `DateStyle` que no empieza por `ISO` | INFO |
| `TimeZone` | OK (informativo) |

**\*Estático: requiere reinicio en postgresql.conf**

**Ejemplo:**

```python
advisor = EngineReadinessAdvisor()
findings = advisor.check("postgresql", {"pool_size": 10}, connection=conn)

# Hallazgos posibles:
# ℹ️ INFO — effective_cache_size = 2 GB (aumentar a 4+ GB)
# ✅ OK — shared_buffers = 1 GB
```

---

### SQL Server

| Parámetro | Tipo | Rango | Recomendación |
|-----------|------|-------|----------------|
| `max_degree_of_parallelism` (MAXDOP) | Dinámico | 0–64 | **nCPU/2** (evita overhead en queries pequeñas) |
| `cost_threshold_for_parallelism` | Dinámico | ≥1 | **50–100** (umbral de costo para paralelismo; por debajo de 50, incluido el 5 por defecto, se informa como INFO) |
| `fill_factor` | Dinámico | 0–100 | **0 (100%)** para carga inicial masiva |
| `recovery_model` | Dinámico | FULL/BULK_LOGGED/SIMPLE | **BULK_LOGGED** durante carga masiva |

**Escritura y carga (8.0.0):**

| Comprobación | Nivel |
|---|---|
| `DATABASEPROPERTYEX(..., 'Updateability') = READ_ONLY` | CRITICAL |
| Nivel de compatibilidad < 130 | WARNING: sin `OPENJSON`, la carga usa vías más lentas |
| Log de transacciones ≥ 80 % usado | WARNING (error 9002 posible); crecimiento en porcentaje: INFO; sin `VIEW DATABASE STATE`: INFO |
| `READ_COMMITTED_SNAPSHOT` desactivado | INFO: las escrituras largas bloquean a los lectores |

**Ejemplo:**

```python
advisor.report("mssql", {"pool_size": 10, "database": "mydb"}, connection=conn)
# ℹ️ INFO — max_degree_of_parallelism = 0 (ajustar a nCPU/2)
# ✅ OK — cost_threshold_for_parallelism = 75
```

---

### Oracle

| Parámetro | Tipo | Rango | Recomendación |
|-----------|------|-------|----------------|
| `pga_aggregate_target` | Dinámico | ≥256 MB | **1–4 GB** (memoria proceso, sort/hash) |
| `sga_target` | Dinámico | ≥512 MB | **4–16 GB** (buffer cache, log buffer) |
| `undo_retention` | Dinámico | ≥900 s | **≥3600 s** (evita "snapshot too old" en queries largas) |
| `cursor_sharing` | Dinámico | EXACT/FORCE | **EXACT** (FORCE invalida bind variables) |

**Escritura y carga (8.0.0):**

| Comprobación | Nivel |
|---|---|
| `NLS_DATE_FORMAT` / `NLS_TIMESTAMP_FORMAT` de la sesión sin año de 4 cifras | WARNING (no necesitan `V$PARAMETER`) |
| `NLS_NUMERIC_CHARACTERS` con coma decimal | INFO |
| `NLS_CHARACTERSET` distinto de `AL32UTF8` | INFO |
| `OPEN_MODE` de `V$DATABASE` en solo lectura | CRITICAL (sin acceso a `V$DATABASE` no se informa) |
| `MAX_STRING_SIZE = STANDARD` | INFO: VARCHAR2 de 4000 bytes como máximo |
| Cuota en el tablespace por defecto | WARNING sin cuota (ORA-01536) o con ≥ 90 % usado; OK con `UNLIMITED TABLESPACE` |

El INFO de `arraysize`/`prefetchrows` se retiró en 8.0.0: son parámetros del cursor, no de la conexión.

---

### SQLite

| Parámetro | Tipo | Rango | Recomendación |
|-----------|------|-------|----------------|
| `journal_mode` | Dinámico | DELETE/WAL/... | **WAL** (mejora escritura concurrente) |
| `synchronous` | Dinámico | OFF/NORMAL/FULL/EXTRA | **NORMAL** en bulk (reduce fsync) |
| `cache_size` | Dinámico | ≥512 KB | **-65536** (64 MB en KiB negativos) |
| `temp_store` | Dinámico | FILE/MEMORY | **MEMORY** (acelera temporales) |
| `foreign_keys` (8.0.0) | Dinámico | 0/1 | **1**, el valor de los Engine de la librería (11.0.0): desactivado se informa (INFO), SQLite admite filas huérfanas |
| `query_only` (8.0.0) | Dinámico | 0/1 | **0**: activado es CRITICAL (no se puede escribir) |

Con `database=":memory:"` no se leen los PRAGMA (solo los checks estáticos).

---

## Niveles de Hallazgos

| Nivel | Significado | Acción |
|-------|-------------|--------|
| **OK** | ✅ Parámetro óptimo | Ninguna (procede) |
| **INFO** | ℹ️ Mejora sugerida | Opcional; recomendado para grandes volúmenes |
| **WARNING** | ⚠️ Por debajo de recomendado | Considerar ajuste antes de bulk |
| **CRITICAL** | 🔴 Inseguro / bloqueante | Ajustar inmediatamente antes de producción |

---

## Uso Avanzado

### 1. Checks Estáticos (sin conexión)

```python
advisor = EngineReadinessAdvisor()

# Solo valida parámetros de pool/config (sin conectar)
findings = advisor.check(
    db_type="postgresql",
    conn_params={
        "pool_size": 5,
        "max_overflow": 10,
        "pool_timeout": 30,
        "tls_mode": "disable"  # ℹ️ INFO: sin cifrado en tránsito
    }
)

for f in findings:
    print(f"{f.level}: {f.param} = {f.current}")
    if f.recommendation:
        print(f"  → {f.recommendation}")
```

### 2. Checks Dinámicos (con conexión)

```python
# Valida parámetros de servidor vía SHOW/consultas
with manager.get_sqlalchemy_engine().connect() as conn:
    findings = advisor.check(
        db_type="postgresql",
        conn_params=manager.conn_params,
        connection=conn
    )
```

### 3. Reportes Consolidados

```python
# Emite un único log estructurado con todos los hallazgos
advisor.report(
    db_type="mysql",
    conn_params=manager.conn_params,
    connection=conn
)

# Salida de ejemplo:
# ╔═══════════════════════════════════╗
# ║  ENGINE READINESS REPORT  ·  mysql  ║
# ╚═══════════════════════════════════╝
#   [⚠️ WARN]  innodb_flush_log_at_trx_commit=0    → Volver a 1 (pierde commits si cae mysqld)
#   [⚠️ WARN]  innodb_buffer_pool_size=256 MB     → Recomendado ≥1 GB
#   [✅ OK]    pool_size=10
# ─────────────────────────────────────
#   Resumen: 2 WARNING · 1 OK
```

### 4. Verificación Única por Engine

```python
from util_bbdd import BulkCrud

engine = manager.get_sqlalchemy_engine()
advisor = EngineReadinessAdvisor()

# Primera vez en el proceso → verifica, escribe el bloque en el LOG y guarda el informe
assert advisor.report_once(engine) is True

# Siguientes → no repite (tampoco BulkCrud, que llama a report_once al crearse)
for df in particiones:
    BulkCrud(engine).bulk_insert_from_df(df, "users", generar_sql=False)
assert advisor.report_once(engine) is False
```

`report_once()` es seguro con varios hilos y la clave es el objeto `Engine`, no su URL: dos engines al mismo servidor se
verifican por separado y `engine.dispose()` no provoca una nueva verificación.

### 5. Informe estructurado (`EngineReadinessReport`)

| Método | Devuelve | Cuándo usarlo |
|---|---|---|
| `check(db_type, conn_params, *, connection=None, facts=None)` | `list[AdvisoryFinding]` | Hallazgos sueltos, ordenados por severidad |
| `report(db_type, conn_params, *, connection=None, facts=None)` | `list[AdvisoryFinding]` | Igual que `check`, y además escribe el bloque en el LOG |
| `assess(db_type, conn_params, *, engine=None, locale="es", purpose=None, facts=None)` | `EngineReadinessReport` | Hallazgos más las condiciones de la verificación. Los checks estáticos usan `conn_params`; `engine` solo aporta la conexión para los dinámicos; `facts=CatalogReadinessFacts` añade los hechos del catálogo |
| `report_once(engine, *, facts=None)` | `bool` | Verifica e informa una vez por engine; guarda el informe |
| `readiness_catalog(db_type, *, locale="es")` | `tuple[ReadinessCheckInfo, ...]` | Qué se comprueba en cada motor y por qué, sin conectar (8.0.0) |
| `engine_report(engine, *, timeout=60.0)` | `EngineReadinessReport` | El informe guardado por `report_once()`, sin nueva conexión. Si el engine no se había verificado, lo verifica; si otro hilo lo está verificando, espera hasta `timeout` |
| `describe_engine(engine)` | `str` | `dialecto · host:puerto/base`, sin usuario ni contraseña |
| `SyncDatabaseManager.get_engine_readiness(*, locale="es", purpose=None)` | `EngineReadinessReport` | `assess()` con los `conn_params` del manager, una conexión de `get_sqlalchemy_engine()` y los hechos del catálogo |
| `await AsyncDatabaseManager.get_engine_readiness(*, locale="es", purpose=None)` | `EngineReadinessReport` | `assess_async()` con los `conn_params` del manager, una conexión de su `AsyncEngine` y los hechos del catálogo |

`EngineReadinessReport` (de `util_bbdd.connection`) distingue «sin hallazgos» de «no verificado»:

| Campo | Significado |
|---|---|
| `db_type` | Motor verificado |
| `findings` | Hallazgos, por severidad descendente |
| `checked_at` | Momento de la verificación, en UTC |
| `dynamic` | `True` si hubo conexión y se intentaron los checks de variables del servidor |
| `supported` | `False` si el motor no tiene checks (p.ej. HSQLDB); `findings` vacío |
| `error_code` | Por qué no hubo checks dinámicos (`READINESS_STATIC_ONLY`, `READINESS_NO_ENGINE`, `READINESS_NO_CONNECTION`, `READINESS_UNAVAILABLE`, `READINESS_INTERNAL_ERROR`); `error_params` solo lleva el tipo de la excepción, nunca su mensaje (puede contener la URL) |
| `error` | El texto de `error_code` en el idioma del informe (`locale`) |

Cada hallazgo lleva `check` (p. ej. `mysql.pool_size`), `category` (`connection`, `pool`, `server`, `session`,
`privileges`, `storage`) y `purposes` (`read`, `write`, `bulk`).

```python
report = EngineReadinessAdvisor().assess("mysql", {"pool_size": 2})
report.dynamic, report.error_code, report.error   # (False, 'READINESS_STATIC_ONLY', 'Sin engine: solo checks estáticos')
report.in_locale("en").error                      # 'No engine: static checks only'
[(f.level, f.check) for f in report.findings]     # [('WARNING', 'mysql.pool_size')]
```

`engine_report()` y `report_once()` nunca lanzan excepciones: si la verificación falla, el informe lleva el motivo en
`error_code` y quien lo usa (carga, volcado, documentación) sigue adelante.

### 6. Informes: documentación y Excel de auditoría

Los mismos hallazgos, con la misma presentación (verificación, resumen por severidad y hallazgos ordenados), aparecen en:

| Salida | Dónde | Cuándo |
|---|---|---|
| `DatabaseDocumentation` (Word, Excel, HTML) | Sección «Condiciones del motor», al final | Con `imprimir={"condiciones_motor": {"imprimir_condiciones_motor": True}}` ([referencia](../api/database_documentation.md#seccion-condiciones-del-motor)) |
| `dump_report_*.xlsx` de `DumpOrchestrator` | Última hoja, «Condiciones del motor», con un bloque para el origen y otro para el destino | Siempre ([referencia](../api/dump_reporter.md)) |
| `auditoria.xlsx` de `AuditManager.exportar_resumen_excel()` | Última hoja, `Condiciones_motor` | Con `crud.audit_manager`, siempre; con un `AuditManager` creado aparte, si recibe `engine=` ([referencia](../api/bulk_audit.md)) |

```python
from pathlib import Path

from util_bbdd import BulkCrud
from util_bbdd.bulk import AuditManager
from util_bbdd.bulk.options import AuditOptions

crud = BulkCrud(engine, audit=AuditOptions(csv_path=Path("audit/audit.csv")))  # verifica el engine al crearse
crud.bulk_insert_from_df(df, "users", generar_sql=False)
crud.audit_manager.exportar_resumen_excel()  # ... + hoja Condiciones_motor, sin nueva conexión

# Tras ParallelBulkLoader, con un AuditManager propio:
AuditManager(Path("audit/audit.csv")).exportar_resumen_excel(engine=engine)
```

Los textos de esa presentación salen de un único sitio, `util_bbdd.audit.readiness.ReadinessRows`: cambiar uno cambia
todas las salidas.

---

## Permisos Requeridos

| Motor | Permisos Mínimos | Notas |
|-------|-----------------|-------|
| **MySQL** | INFORMATION_SCHEMA | Sin SUPER required |
| **PostgreSQL** | Conexión estándar | SHOW es público |
| **SQL Server** | VIEW SERVER STATE (opcional) | Fallback graceful si no disponible |
| **Oracle** | SELECT ANY DICTIONARY (opcional) | SELECT_CATALOG_ROLE alternativa |
| **SQLite** | Ninguno | Acceso directo al archivo |

---

## Troubleshooting

### Parámetro no validado

**Causa:** Motor/versión vieja sin el parámetro.  
**Solución:** No genera error; se omite el check (graceful fallback).

### "Snapshot too old" en Oracle

**Causa:** `undo_retention` muy bajo para queries largas.  
**Solución:**
```sql
ALTER SYSTEM SET undo_retention=3600;
ALTER SYSTEM SET undo_tablespace=UNDOTBS1;
```

### PostgreSQL `shared_buffers` baja

**Causa:** Default ~128 MB, insuficiente en bulk.  
**Solución:** Reinicio requerido.
```bash
# postgresql.conf
shared_buffers = 1GB  # 25% RAM típica

# Luego:
sudo systemctl restart postgresql
```

### SQL Server MAXDOP ilimitado

**Causa:** `max_degree_of_parallelism = 0`.  
**Solución:**
```sql
-- Todo el servidor (opción avanzada: requiere 'show advanced options' = 1)
EXEC sp_configure 'max degree of parallelism', 4;
RECONFIGURE;

-- Solo esta base de datos (SQL Server 2016+)
ALTER DATABASE SCOPED CONFIGURATION SET MAXDOP = 4;

-- Solo una consulta
SELECT ... OPTION (MAXDOP 4);
```

No existe `SET MAXDOP` como sentencia de sesión.

---

## Integración con BulkCrud / DumpOrchestrator

```python
from util_bbdd import BulkCrud, DumpOrchestrator, SyncDatabaseManager
from util_bbdd.dump import DumpConfig
from util_bbdd.bulk.options import AuditOptions

manager = SyncDatabaseManager(db_type="mysql", conn_params={...})
engine = manager.get_sqlalchemy_engine()

# BulkCrud.__init__ llama a report_once(engine): primera instancia verifica, las demás no
bulk = BulkCrud(engine, audit=AuditOptions(csv_path="audit.csv"))
for partition in partitions:
    bulk.bulk_insert_from_df(partition, "users", generar_sql=False)

# DumpOrchestrator verifica origen y destino al empezar (una vez por engine en el proceso)
# y los muestra en la hoja «Condiciones del motor» del informe Excel
DumpOrchestrator(DumpConfig(source_engine=origen, target_engine=engine, truncate_target=True)).run()
```

---

## Referencias

- [EngineReadinessAdvisor API](../api/engine_readiness_advisor.md)
- [Connection Guide](./connection_guide.md)
- [Benchmarks](./benchmarks.md)
- [Performance Audit Constraints](./performance_audit_constraints_guide.md)
