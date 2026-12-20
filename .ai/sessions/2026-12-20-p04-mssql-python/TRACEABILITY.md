# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-p04-mssql-python
- fecha: 2026-12-20
- rama: develop (spike en `a02a3325`; PLAN en `caa1043a`)
- skill: spike + `/new-feature` (B-4 de la ola 16, P-04)
- fase: VERSION (commit local; sin push hasta que el usuario lo pida); en `[Unreleased]`, para 9.3.0

## Solicitud recibida

Ver `00_REQUEST.md`. Decisiones del usuario: «Sí, admite mssql-python con OPENJSON y súbelo todo» (opción b) y «Sí,
apruebo con tus recomendaciones e implementa B-4» (D-1 `"mssql_python"`, D-2 pymssql sigue por defecto, D-3 `DATETIME`
a milisegundos por las dos vías).

## Resumen de lo ejecutado por la IA

- Spike (venv aparte): dialecto `mssql+mssqlpython` verificado; `bulkcopy` −21 % pero por otra conexión, descartado;
  OPENJSON sobre `mssql-python` −14 % en esa tanda (`NOTAS.md` § 1–4).
- IMPLEMENT (P1–P8 de `PLAN_AUDIT_PLAN.md`):
  - Validación y ficha del driver (`driver_validator.py`, `config.py`, `database_types.json`, `connection_spec.json`,
    i18n), extra `sqlserver-mssql-python` y `test-drivers`.
  - Conexión raw (`connection_sqlserver.py`): cadena sin `Driver=`, TLS como pyodbc, timeout de login en `connect` y
    de consulta en `Connection.timeout`, pool interno del driver desactivado una vez por proceso.
  - Engine `mssql+mssqlpython`, `paramstyle` `pyformat` del catálogo, etiquetas en `BulkCrud.db_info` y en el
    asesor de rendimiento, reintentos por `sqlstate`/`ddbc_error`, OPENJSON en el resolver de INSERT.
  - D-3: `legacy_datetimes_as_driver` en el respaldo `executemany` del INSERT y del UPDATE por OPENJSON.
  - Tests: 21 unitarios nuevos, 3 ficheros de drivers ajustados, 5 de integración nuevos.
  - Docs: CHANGELOG, `drivers.md`, `connection_guide.md`, `installation.md`, README, `onboarding_dev.md`,
    `bulk_crud.md`, `benchmarks.md`, `connection_factory.md`, `migrate_sqlserver_source.md`, `drivers_selection.md`.
- Verificación:
  - ruff y `ruff format` limpios; mypy sin errores (402 ficheros).
  - pytest completo: 8540 passed, 794 skipped (`build/logs/p04_pytest.txt`).
  - `zensical build --strict` sin incidencias.
  - Diagrama de capas sin cambios.
  - Integración SQL Server (`-k "mssql or sqlserver"`): 177 passed, 1 skipped, 1 failed. El fallo es previo: al golden
    `sqlserver.json` le falta `check_values` desde 9.2.0, como al de Oracle (`build/logs/p04_integracion.txt`).
  - A/B con el código real: −6 % (`NOTAS.md` § 5.1).
- AUDIT_CODE: sin hallazgos bloqueantes. Hallazgo previo, documentado y pendiente: UPDATE/DELETE por PK `DATETIME`
  con pyodbc y mssql_python (`NOTAS.md` § 5.3).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Notas | `NOTAS.md` | completado |
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado e implementado |
| Scripts del spike | `scripts/probe.py`, `scripts/bench_p04.py`, `scripts/ab.sh`, `scripts/fidelity_p04.py`, `scripts/api_p04.py` | completado |
| Scripts de la implementación | `scripts/smoke_src.py`, `scripts/bench_src.py`, `scripts/ab_src.sh` | completado |
| Resultados | `results/ab_1m.jsonl` (spike), `results/ab_src_1m.jsonl` (código real) | completado |
| Tests | `tests/unit/connection/test_sqlserver_mssql_python.py`, `tests/integration/test_sqlserver_mssql_python.py` | completado |

## Directrices para Futuras IAs

- **[SQL Server/mssql-python]**: `cursor.bulkcopy` abre otra conexión: no entra en la transacción de SQLAlchemy ni
  admite SAVEPOINT. No lo uses dentro de `BulkCrud` sin una opción explícita que declare la carga no atómica.
- **[SQL Server/mssql-python]**: su `executemany` es ~18× más lento que OPENJSON; el resolver le da OPENJSON
  (`"mssqlpython" in drivername` en `insert_strategies.py`).
- **[SQL Server/mssql-python]**: el valor del driver es `"mssql_python"` (config, validador, `database_types.json`); el
  `drivername` de SQLAlchemy es `mssql+mssqlpython` y `dialect.driver == "mssqlpython"`: no los confundas.
- **[SQL Server/mssql-python]**: la cadena de conexión rechaza `Driver=`, `MARS_Connection` y los timeouts; el de login va
  en `connect(timeout=)` y el de consulta en `Connection.timeout` (`connection_sqlserver.py`).
- **[SQL Server/DATETIME]**: pyodbc y mssql-python ligan `datetime` como `datetime2`; con PK `DATETIME` el WHERE solo
  coincide si los milisegundos acaban en 0. pymssql envía texto y no tiene el problema (`NOTAS.md` § 5.3).
- **[banco]**: no publiques la cifra de un spike sin repetir el A/B con el código real: aquí −14 % pasó a −6 %. Usa al
  menos dos tandas con el orden alternado.
- **[banco/drivers nuevos]**: prueba drivers nuevos en un venv aparte con `PYTHONPATH=src`, sin tocar el del proyecto.

## Veredicto final

GO. B-4 implementado y verificado; en `[Unreleased]` hasta la publicación conjunta de 9.3.0. Pendientes que deja: PK
`DATETIME` en UPDATE/DELETE con pyodbc y mssql_python; golden `sqlserver.json` sin `check_values` (junto al de Oracle).
