# TRACEABILITY

## Session metadata
- id: 2026-12-17-tech-debt-fase-media
- fecha: 2026-12-17
- rama: develop
- skill: tech_debt (fase media) + hotfix (B1) + fix (G83)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE

## Prompt issued
«Seguimos con Fase media (cambio acotado, necesita test). PLAN y AUDIT_PLAN» → «Añadir al plan: G83_peticion_util_bbdd.md»
→ «sí, aprobado: implementa B1, G83, FM1, FM2, FM4 y FM5».

## Context supplied
- Informe `/tech-debt` del 2026-12-17 (veredicto DEUDA_MENOR; quick wins QW1–QW5 en `b737001b` y `ed7174d1`).
- Petición G83 de util_bbdd_web (`odbc_driver` de SQL Server sin valor por defecto en el catálogo).

## AI output summary
- PLAN/AUDIT_PLAN: FM1 medido función a función con `ast` (solo ~45 líneas de duplicación real; el resto difiere en
  `await`); FM3 descartado; hallazgo B1; G83 verificado contra el código. Veredicto GO_CONDICIONAL, aprobado.
- B1: `AsyncQueryExecutor._materialize_lob_value` es `async` y espera `read()` (`oracledb.AsyncLOB.read` es corrutina,
  comprobado con oracledb 26.2.0). Tests con un LOB de `read()` asíncrono en
  `tests/unit/test_oracle_lob_executor_materialization.py` (fallan sin el fix).
- G83: `"default": null` en `data/connection_spec.json` (`odbc_driver`), ayuda es/en con el respaldo, test en
  `tests/unit/connection/test_connection_spec.py`.
- FM1: `executors/_shared.py` (`QueryExecutorSharedMixin`); `DatabaseManagerSharedMixin._readiness_without_engine`.
  Tests en `tests/unit/test_executor_shared_mixin.py` (incluye la rama `READINESS_NO_ENGINE`, antes sin test).
- FM2: `core.capabilities.NATIVE_POOL_DB_TYPES`; `get_supported_db_types()` en `query/queries.py`; quitado
  `_BUILD_SUPPORTED_TYPES` (siempre verdadero tras `validate_db_type`); `["hsqldb"]` de `_manager_lifecycle_sync.py`.
  Tests en `tests/unit/test_engine_lists_single_source.py`.
- FM4: cobertura `driver_validator` 57→98 %, `migrate/reporters/markdown` 62→100 %, `connection/factory` 67→100 %,
  `_manager_lifecycle_sync` 66→71 % (lo que falta es código muerto, ver pendientes).
- FM5: `tests/integration/test_pool_overflow_engines.py`. Ejecutado contra PostgreSQL 17.11 y MySQL 8.4.11 en
  contenedores locales temporales: 3 pasan; los 2 de Oracle se saltan (sin servidor).
- Verificación: ruff, `ruff format --check`, mypy (`src` + `test_protocol_conformance.py`), `gen_arquitectura_capas.py`
  (pie de figura a 391 ficheros), suite completa, `zensical build --strict`, `git diff --check`.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| Mixin de ejecutores | `src/util_bbdd/executors/_shared.py` | completado |
| Tests nuevos | `tests/unit/test_executor_shared_mixin.py`, `test_engine_lists_single_source.py`, `test_lifecycle_sync_validation.py`, `connection/test_connection_factory_dispatch.py` | completado |
| Integración | `tests/integration/test_pool_overflow_engines.py` | completado |
| CHANGELOG | `CHANGELOG.md` § `[Unreleased]` | completado |

## Directrices para Futuras IAs
- **[executors]**: lo que es idéntico entre `SyncQueryExecutor` y `AsyncQueryExecutor` y no necesita `await` va en
  `executors/_shared.py` (`QueryExecutorSharedMixin`); `execute_custom_*`/`execute_query_one` solo difieren en `await`
  y se dejan duplicados a propósito.
- **[executors]**: en async, `read()` de un LOB puede ser corrutina (`oracledb.AsyncLOB`). Se buscan primero los LOB sin
  `await` (`_collect_lobs`) y solo si hay alguno se leen y se sustituyen (`_replace_lobs`): un resultado grande sin LOB
  no crea una corrutina por celda. Un test con `read()` síncrono no detecta este fallo.
- **[motores]**: los 7 motores salen de `data/database_types.json` (`get_supported_db_types()`); los 6 con pool nativo,
  de `core.capabilities.NATIVE_POOL_DB_TYPES`. `MotorErrorCodeEntry.motor` es un `Literal` (estático) contrastado por
  `tests/unit/test_engine_lists_single_source.py`.
- **[catálogo de conexión]**: `"default": null` explícito en `connection_spec.json` evita que `spec._build_param` tome el
  default de la `*Config` cuando este es solo un respaldo (G83, `odbc_driver`).
- **[pools]**: `pool_timeout` acota la espera de conexión con el pool agotado (hotfix B2): Oracle con
  `POOL_GETMODE_TIMEDWAIT` + `wait_timeout` (DPY-4005 → `PoolTimeoutError`, `oracle/_pool.py::is_pool_wait_timeout`); los
  pools async de PostgreSQL, MariaDB, MySQL y SQL Server con `connection/_pool_acquire.py::acquire_within`, que cancela
  la petición al vencer y devuelve al pool la conexión que llegue justo entonces. En asyncpg, el `timeout` de
  `create_pool` es el de conexión, no el de espera. `mariadb.ConnectionPool` (sync) no espera: falla al instante.
- **[charset MariaDB]**: si falla restaurar `SET NAMES` tras la lectura binaria, la conexión no contamina al siguiente
  usuario: el pool reinicia la sesión y reaplica `init_command` en cada `get_connection()`, y sin pool
  `release_connection` cierra la conexión (FM3 descartado).

## Veredicto final
Veredicto: GO_CONDICIONAL (implementación completa; quedan dos decisiones del usuario)
Pendientes al cierre:
- B2: `pool_timeout` ignorado al pedir conexión en Oracle sync y en todos los pools async → corregido con `/hotfix`
  (`connection/_pool_acquire.py`, tests en `tests/unit/connection/test_pool_acquire_timeout.py`). Sin verificar
  contra motores reales tras el fix (Docker no disponible); lo cubre `tests/integration/test_pool_overflow_engines.py`.
- `SyncLifecycleManager.initialize_pool` y `create_connection` no se usan (duplican `_init_pool`/`_connect` de
  `SyncDatabaseManager`): retirarlos.
- Rama inalcanzable en `DriverValidator._check_sqlserver_driver` (líneas 203-210).
