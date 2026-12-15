# Migración a la API 8.0

## 1. Objetivo

Adaptar el código que usa `util_bbdd` 7.x a 8.0.0. La 8.0.0 normaliza los parámetros de conexión (mismos nombres en
todos los motores, rechazo de los nombres viejos) y amplía la verificación de condiciones del motor
(`EngineReadinessAdvisor`): idioma, códigos de error, categorías, propósitos y comprobaciones de escritura.

Si tus `conn_params` solo usan `host`, `port`, `user`, `password`, `database`/`schema` y `pool_size`, y no lees
`EngineReadinessReport.error` ni construyes informes a mano, puedes actualizar sin tocar nada (salvo en Oracle, que ya
no acepta `database`: ver §3).

## 2. Qué cambia

| Área | 7.x | 8.0 |
|---|---|---|
| Nombres de parámetros | Distintos por motor (`sslmode`, `ssl_ca`, `encryption`, `login_timeout`…); los desconocidos se descartaban en silencio | Vocabulario común (`tls_mode`, `tls_ca`, `connect_timeout`, `query_timeout`…); un nombre viejo da `InvalidArgumentError` con `CONNECTION_PARAM_RENAMED` (y `replacement`) o `CONNECTION_PARAM_REMOVED`, y uno desconocido `CONNECTION_PARAM_UNKNOWN` |
| Catálogo de parámetros | `connection_params` de `get_db_type_info_static()` y `get_required_params()`/`get_optional_params()` | `get_connection_spec(db_type, locale=...)` y `ConnectionSpec.validate(conn_params)` |
| TLS | Opciones propias de cada driver | `tls_mode` (`disable`, `prefer`, `require`, `verify-ca`, `verify-full`) con `tls_ca`/`tls_cert`/`tls_key`; un modo que el driver no cumple da `CONNECTION_TLS_MODE_UNSUPPORTED` |
| MySQL sin opciones TLS | PyMySQL 2.x negociaba TLS (sin validar) aunque no se pidiera | Igual, ahora explícito: `tls_mode="prefer"` por defecto; `"disable"` sí lo apaga |
| Informe del readiness | `error` (texto en español); recomendaciones en español | `error_code` + `error_params`; `error` es el texto en `locale`; `locale=`, `purpose=`; hallazgos con `check`/`category`/`purposes` |

## 3. Parámetros de conexión

`migrate_conn_params(db_type, conn_params)` traduce un diccionario de 7.x a 8.0 con el mismo comportamiento efectivo.
Devuelve `MigratedParams(params, renamed, dropped, notes)`; `notes` son avisos sin valores (`ParamIssue`).

```python
from util_bbdd.connection import migrate_conn_params

migrated = migrate_conn_params("sqlserver", {"host": "db", "user": "app", "password": "...", "database": "ventas",
                                             "sql_server_driver": "pyodbc", "encryption": "require", "timeout": 60})
migrated.params   # {..., "driver": "pyodbc", "tls_mode": "require", "query_timeout": 60}
migrated.renamed  # (("sql_server_driver", "driver"), ("encryption", "tls_mode"), ("timeout", "query_timeout"))
```

### 3.1 Renombrados

| Motor | 7.x | 8.0 |
|---|---|---|
| PostgreSQL | `dbname` | `database` |
| PostgreSQL | `sslmode` | `tls_mode` (`allow` pasa a `prefer`) |
| MySQL | `ssl_ca`, `ssl_cert`, `ssl_key` | `tls_ca`, `tls_cert`, `tls_key` |
| MySQL | `ssl_verify_cert`, `ssl_verify_identity` | `tls_mode` |
| MariaDB | `ssl`, `ssl_verify_cert` | `tls_mode` |
| MariaDB | `ssl_ca`, `ssl_cert`, `ssl_key` | `tls_ca`, `tls_cert`, `tls_key` |
| SQL Server | `login_timeout` | `connect_timeout` |
| SQL Server | `timeout` | `query_timeout` |
| SQL Server | `sql_server_driver` | `driver` |
| SQL Server | `driver_name` | `odbc_driver` |
| SQL Server | `encryption`, `trust_cert` | `tls_mode` |
| Oracle | `database` | `service_name` |
| Oracle | `protocol` | `tls_mode` |
| Oracle | `oracle_thick_mode` | `oracle_client_mode` (`thin`/`thick`). Con `oracle_client_path`, siempre `thick`: 7.x ya iniciaba el Instant Client con solo la ruta (nota `ORACLE_CLIENT_MODE_EFFECTIVE`, desde 8.0.1) |
| Oracle | `max_lifetime` | `pool_recycle` |
| SQLite | `timeout` | `lock_timeout` |
| SQLite | `filepath` | `database` |

### 3.2 Retirados

| Motor | Parámetros | Motivo |
|---|---|---|
| PostgreSQL | `options`, `fallback_application_name`, `tcp_keepalives_*`, `target_session_attrs` | Sin efecto o sustituidos por `query_timeout`/`lock_timeout` |
| MariaDB | `pool_name` | El pool genera uno propio |
| SQL Server | `as_dict` | Los resultados ya son diccionarios |
| Oracle | `encoding` | python-oracledb siempre usa UTF-8 |
| SQLite | `check_same_thread`, `cached_statements`, `pool_size` | Los fija la librería |

### 3.3 TLS por motor

| Motor (driver) | Modos | Notas |
|---|---|---|
| PostgreSQL | los cinco | `verify-*` validan con `tls_ca` |
| MySQL | los cinco | `verify-full` exige `tls_ca` |
| MariaDB (sync) | `disable`, `require`, `verify-ca` | `verify-full` → `CONNECTION_TLS_MODE_UNSUPPORTED` (el conector no comprueba el host) |
| MariaDB (async) | `disable`, `require`, `verify-ca`, `verify-full` | — |
| SQL Server (pyodbc, aioodbc) | `disable`, `prefer`, `require`, `verify-full` | — |
| SQL Server (pymssql) | `disable`, `prefer`, `require` | La validación la decide FreeTDS |
| Oracle | `disable`, `verify-ca` (solo thin), `verify-full` | TCPS |

## 4. Informe del readiness

| Tu código en 7.x | En 8.0 |
|---|---|
| `report.error == "Sin engine: solo checks estáticos"` | `report.error_code == "READINESS_STATIC_ONLY"` |
| `EngineReadinessReport(..., error="...")` | `EngineReadinessReport(..., error_code="READINESS_…", error_params={...})` |
| `finding.recommendation_in(Translator(...))` | `assess(..., locale="en")` o `report.in_locale("en")` |
| `finding.current == "sin permiso"` / `"0 (ilimitado)"` | `""` / `"0"` (la recomendación lo explica) |
| Códigos `postgresql_sslmode_info`, `oracle_max_lifetime_warning`, `sqlite_timeout_warning`, `sqlserver_sql_server_driver_info` | `postgresql_tls_mode_info`, `oracle_pool_recycle_warning`, `sqlite_lock_timeout_warning`, `sqlserver_driver_info` |
| INFO `arraysize/prefetchrows` de Oracle | Retirado |

Códigos de `error_code`: `READINESS_STATIC_ONLY`, `READINESS_NO_ENGINE`, `READINESS_NO_CONNECTION`,
`READINESS_UNAVAILABLE` y `READINESS_INTERNAL_ERROR`; `error_params` solo lleva `exception` (el tipo, nunca el
mensaje).

```python
report = manager.get_engine_readiness(locale="en", purpose="write")
for finding in report.findings:
    print(finding.level, finding.check, finding.category, finding.recommendation)
```

Las comprobaciones de privilegios y espacio (tablas temporales, log de SQL Server, cuota de Oracle) leen el catálogo:
los managers y `BulkCrud` lo hacen solos; con `EngineReadinessAdvisor` directo, pasa
`facts=CatalogReadinessFacts` (`util_bbdd.metadata.readiness_facts`) o saldrán como INFO
`readiness_check_skipped`.

## 5. Verificación

1. Pasa cada `conn_params` guardado por `migrate_conn_params` y guarda `migrated.params`.
2. `get_connection_spec(db_type).validate(params)` no debe devolver ningún `ParamIssue` de nivel `error`.
3. Busca en tu código `.error ==`, `error=` y los códigos renombrados del §4.
