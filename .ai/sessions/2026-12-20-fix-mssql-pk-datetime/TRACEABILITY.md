# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-fix-mssql-pk-datetime
- fecha: 2026-12-20
- rama: develop (PLAN en `5d3b8f84`)
- skill: `fix:` con PLAN → AUDIT_PLAN → aprobación → IMPLEMENT → AUDIT_CODE → VERSION
- fase: VERSION (commit local; sin push hasta que el usuario lo pida); en `[Unreleased]`, para 9.3.0

## Solicitud recibida

Ver `00_REQUEST.md`. Aprobación: «Sí, apruebo con tus recomendaciones e implementa el fix» (D-1 b, D-2 a).

## Resumen de lo ejecutado por la IA

- RCA medida con los tres drivers (`scripts/rca_bulkcrud.py`, `scripts/rca_bulkcrud_datetime2.py`) y solución probada
  antes de tocar `src/` (`scripts/probe_cast.py`).
- IMPLEMENT: módulo `bulk/_execution/mssql_datetime.py`; UPDATE y DELETE por OPENJSON con PK de fecha; `CAST` en el
  WHERE de la vía de respaldo (`crud.py`, `SqlBasedDeleteStrategy`, `GenericDeleteStrategy`). Detalle en `NOTAS.md` § 1.
- Tests:
  - `tests/unit/bulk/test_mssql_pk_datetime.py` (nuevo, 11), con un caso de SQLite que no cambia.
  - Casos nuevos en `test_delete_mssql_openjson.py` y `test_update_mssql_openjson.py`; dos expectativas antiguas
    («`DATETIME` como PK no va por OPENJSON») cambiadas a la nueva semántica.
  - `tests/integration/test_bulk_mssql_pk_datetime.py` (nuevo, 24): 24/24 con el arreglo; con el código anterior
    fallaban 14.
- Docs:
  - CHANGELOG `[Unreleased]` «Corregido».
  - Quitada la limitación de la entrada de B-4 y de `docs/guides/drivers.md`.
  - `docs/api/bulk_crud.md` (`update_via_staging`).
  - Pie de figura de `docs/architecture.md`: 402 ficheros.
- Verificación:
  - ruff y `ruff format` limpios; mypy sin errores (403 ficheros).
  - pytest completo (`build/logs/pkdt_pytest.txt`): 8560 passed, 818 skipped.
  - `zensical build --strict` sin incidencias.
  - Diagrama de capas sin cambios de dibujo.
  - Integración SQL Server (`-k "mssql or sqlserver"`): 201 passed, 1 skipped, 1 failed. El fallo es previo: al golden
    `sqlserver.json` le falta `check_values` (`build/logs/pkdt_integracion.txt`).
  - Plan de ejecución: `Clustered Index Seek` con `CAST` (`NOTAS.md` § 2).
- AUDIT_CODE: sin hallazgos. El `CAST` solo se añade con dialecto `mssql` y en `DATETIME`/`SMALLDATETIME`; el tipo
  viene de la columna reflejada (no de datos del usuario) y los valores siguen como parámetros.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Solicitud | `00_REQUEST.md` | completado |
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado e implementado |
| Notas | `NOTAS.md` | completado |
| Scripts | `scripts/rca_bulkcrud.py`, `scripts/rca_bulkcrud_datetime2.py`, `scripts/probe_cast.py` | completado |
| Código | `src/util_bbdd/bulk/_execution/mssql_datetime.py` (nuevo), `mssql_update.py`, `delete_strategies.py`, `bulk/crud.py` | completado |
| Tests | `tests/unit/bulk/test_mssql_pk_datetime.py`, `tests/integration/test_bulk_mssql_pk_datetime.py` (nuevos) | completado |

## Directrices para Futuras IAs

- **[SQL Server/fechas]**: una PK `DATETIME`/`SMALLDATETIME` se compara siempre como `col = CAST(<valor truncado a ms>
  AS <tipo>)`; el punto canónico es `bulk/_execution/mssql_datetime.py` (`pk_bind`, `pk_placeholder`/`pk_value`,
  `pk_match`, `datetime_json`). No compares con el `datetime` tal cual: pyodbc y mssql-python lo ligan como
  `datetime2` y, con compatibilidad ≥ 130, no coincide con el valor guardado.
- **[SQL Server/fechas]**: truncar a ms **y** hacer `CAST` son necesarios los dos: solo el `CAST` falla con `.999999`
  en pyodbc y mssql-python (`scripts/probe_cast.py`).
- **[SQL Server/OPENJSON]**: una fecha heredada se lee en el `WITH` como `DATETIME2(7)` (con `DATETIME`, más de 3
  decimales dan error 241) y se convierte después al tipo de la columna.
- **[SQL Server/planes]**: para juzgar si un `CAST` impide la búsqueda por índice, mira `SHOWPLAN_TEXT` con datos y
  estadísticas; con la tabla vacía el optimizador elige `Scan` igualmente.
- **[tests/integración]**: para la vía de respaldo de SQL Server basta parchear
  `MSSQLOpenJsonDeleteStrategy._openjson_available` (lo usan el INSERT, el UPDATE y el DELETE por OPENJSON).

## Veredicto final

GO. Arreglo implementado y verificado; en `[Unreleased]` («Corregido») hasta la publicación conjunta de 9.3.0.
