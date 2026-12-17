# TRACEABILITY

## Session metadata
- id: 2026-12-17-pools-queries-async
- fecha: 2026-12-17
- rama: develop
- skill: new_feature + refactor (cuatro recomendaciones de la revisión de documentación)
- fase: PLAN + AUDIT_PLAN (dos rondas) + IMPLEMENT + AUDIT_CODE + VERSION (v9.0.0)

## Prompt issued
«Aplicar las recomendaciones PLAN y AUDIT_PLAN» → «R3 se quita ya, R2 necesito entender el motivo de limitar a un
máximo de 15 conexiones. Lo que decidamos en D2 lo aplicaremos al resto (Oracle y PostgreSQL). PLAN y AUDIT_PLAN» →
«R2 opción C y R3 quitarlo ya en 9.0.0».

## Context supplied
- Hallazgos «código fuera de alcance» de la revisión de documentación (commit 5e5a80b1).
- `.github/SHARED_INSTRUCTIONS.md` (SemVer de la API pública, flujo, comandos).

## AI output summary
- R1: `AsyncDatabaseManager(..., queries_file=None)` (al final de la firma); catálogo `DatabaseQueries` creado en
  `__init__` y reutilizado por `init()` al crear `AsyncQueryExecutor`. El fixture `async_manager_with_schema` deja de
  inyectar el registry a mano. Tests: `tests/unit/test_async_named_queries.py`.
- R2 (opción C): `max_overflow` en Oracle y PostgreSQL sync/async (máx. `pool_size + max_overflow`, cierre de extra por
  `timeout`=300 s / `max_idle`); SQL Server async a tamaño fijo `pool_size`. `max_overflow` añadido al payload de
  `OraclePoolConfig`/`PostgreSQLPoolConfig` y excluido del conninfo libpq. Constante
  `connection/oracle/_pool.py::ORACLE_POOL_IDLE_TIMEOUT_SECONDS`. Tests: `tests/unit/connection/test_native_pool_overflow.py`.
- R3: retirados `BulkCrud.get_columna_may_min`/`obtener_valor_max_columna` y el módulo muerto
  `bulk/_support/table_utils.py` (con su código `BULK_COLUMN_NOT_IN_TABLE`; `docs/api/error_codes.md` regenerado).
- R4: `analysis/base.py` `_find_child/parent_relations` → `_outgoing/_incoming_relations`.
- CHANGELOG `[Unreleased]` con SemVer MAJOR 9.0.0; guías async, conexión e instalación actualizadas.
- AUDIT_CODE: ruff, ruff format, mypy (391 ficheros), `gen_arquitectura_capas.py`, `gen_error_codes.py --check`,
  `zensical build --strict` y pytest completo: 8007 passed, 705 skipped (logs en `build/logs/`).
- Commits: d7508e8a (R1), 53ecb869 (R2), 0ed50394 (R3, `BREAKING CHANGE`), 8318ac63 (R4).
- VERSION: CHANGELOG `[9.0.0] - 2026-12-17` (con «Documentation» de los commits 0d3e00eb y 5e5a80b1),
  `pyproject.toml` 9.0.0, campos de versión de README, `docs/index.md`, `docs/roadmap.md`, pie de
  `docs/architecture.md`, líneas de instalación `@v9.0.0`, `.ai/CURRENT_STATE.md` y `SESSIONS_DIGEST.md`.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| IMPLEMENT R1 | `src/util_bbdd/managers/async_mgr.py` | completado |
| IMPLEMENT R2 | `src/util_bbdd/connection/{oracle,postgresql,sqlserver}/*pool*.py`, `connection/config.py` | completado |
| IMPLEMENT R3 | `src/util_bbdd/bulk/crud.py` | completado |
| IMPLEMENT R4 | `src/util_bbdd/analysis/base.py` | completado |

## Directrices para Futuras IAs
- **[pools]**: `max_overflow` solo se aplica en pools nativos que cierran las conexiones extra tras el pico: MySQL sync
  (`QueuePool`), SQL Server sync (pool propio, `_return_to_pool`), Oracle sync/async (`timeout`) y PostgreSQL
  sync/async (`max_idle`). aiomysql y aioodbc guardan siempre la conexión devuelta (`Pool.release`), por eso MariaDB/
  MySQL async y SQL Server async tienen tamaño fijo `pool_size`. MariaDB sync (Connector/Python) no puede crecer.
- **[pools]**: el Engine de SQLAlchemy de cada manager tiene su propio pool (5 + 10 por defecto,
  `factory/_pool_policy.py`), independiente del nativo; `ParallelBulkLoader` mide la capacidad del Engine.
- **[pools]**: el pool sync de PostgreSQL pasa a la URI libpq toda clave que no esté en
  `_CONNINFO_URI_OR_POOL_KEYS`: una clave de pool nueva en el payload debe añadirse ahí.
- **[queries]**: las consultas con nombre (sync y async) devuelven tuplas del driver, como dice su tipo: `Rows` es
  `list[tuple[Any, ...]]` (`results/types.py`). Corregido el 2026-12-17 (`/tech-debt`): antes decía que el tipo
  prometía otra cosa.
- **[release]**: el procedimiento canónico es PR `release/X.Y.Z` → `main` con commit de merge, tag sobre el merge y
  `develop` por fast-forward hasta `main` (`docs/guides/release_guide.md` § 6), como v7.2.0, v7.2.1 y v8.1.0.
- **[versión]**: `sync.instructions.md` § 4 no lista las líneas de instalación `@vX.Y.Z` de README y `docs/`, pero
  `release_guide.md` § 4 sí las cambia en el commit de versión; se siguió la guía de release.
- **[errores]**: `tls_ca` en Oracle thick: la API pública da `CONNECTION_PARAM_NOT_APPLICABLE` (`spec.check()` va antes);
  `CONNECTION_PARAM_INVALID` solo sale llamando a `OracleConnectionConfig.from_params` directamente.

## Veredicto final
Veredicto: CLOSED
Pendientes al cierre:
- Commit `release: v9.0.0` y publicación según `docs/guides/release_guide.md` § 5–7 (wheel, PR a `main`, tag, release).
- Integración contra el banco de los pools de Oracle y PostgreSQL con `max_overflow` (solo probados con dobles).
- `docs/roadmap.md`: la fila de serie «v8.0.0 – v8.1.0» no recoge 9.0.0 (contenido de `docs/`, fuera del alcance del
  cierre).
