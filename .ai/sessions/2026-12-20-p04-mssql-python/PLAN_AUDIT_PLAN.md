# B-4 (P-04) — `mssql-python` como driver admitido de SQL Server, con OPENJSON: PLAN + AUDIT_PLAN

- Fecha: 2026-12-20 · Rama: `develop` (`204c5063`) · Flujo: `/new-feature` · Origen: spike (`NOTAS.md`), opción b) elegida
  por el usuario («Sí, admite mssql-python con OPENJSON y súbelo todo»)
- Objetivo: `sql_server_driver="mssql_python"` en managers, pools, engines, `BulkCrud` y `dump`, con OPENJSON en el
  INSERT (−14 % frente a pymssql + OPENJSON en 1M filas) y sin cambiar la semántica de transacciones. Sin `bulkcopy`.

## 1. Contraste con el código real

Mapa completo de dependencias del driver (40 ficheros): informe del agente de exploración, resumido aquí. Verificado
además con `scripts/api_p04.py` y `scripts/fidelity_p04.py` contra SQL Server 2022.

| Hecho | Dónde | Consecuencia |
|---|---|---|
| Dos listas blancas de driver (`pymssql`, `pyodbc`) y un enum | `_drivers/driver_validator.py:172-202`, `connection/config.py:791-797`, `data/connection_spec.json:813-821` | Añadir el valor en las tres |
| `database_types.json["drivers"]` exige el nombre importable (`driver_status` hace `find_spec`) | `data/database_types.json:159-224`, `_drivers/driver_status.py:33-49` | El valor público será `mssql_python` (como `pymssql`/`pyodbc`, que coinciden con su módulo) |
| La URL del engine elige dialecto con `"mssql+pyodbc" if driver == "pyodbc" else "mssql+pymssql"` | `factory/sqlalchemy_engine_factory.py:194-196` | Rama `mssql+mssqlpython` (hoy caería en pymssql) |
| La conexión nativa (también el `creator` del engine y el pool) despacha por driver | `connection/sqlserver/connection_sqlserver.py:58-63` | `_connect_mssql_python` |
| mssql-python rechaza en la cadena `Driver=`, `MARS_Connection`, `Connect Timeout`, `LoginTimeout` (medido); `connect(..., timeout=)` y `Connection.timeout` existen | `scripts/api_p04.py` | Cadena `Server=host,port;Database;UID;PWD;Encrypt;TrustServerCertificate` (mismo escape ODBC que pyodbc) |
| El driver trae pool propio (`mssql_python.pooling`); el dialecto lo desactiva solo al crear un engine | dialecto `mssqlpython.py` | Desactivarlo también en la conexión nativa (pool de la librería sin engine) |
| `paramstyle = "pyformat"`; `@@TRANCOUNT = 1` al conectar (autocommit `False`) | `scripts/api_p04.py` | Entrada explícita en `managers/_catalog_executor.py:47-62` |
| Excepciones con `sqlstate` (p. ej. `42S02`), `driver_error` y `ddbc_error`; `args[0]` es el mensaje | `scripts/api_p04.py` | `bulk/_support/retry.py` clasifica por `sqlstate` (los mismos SQLSTATE de pyodbc); hoy no reintentaría deadlocks |
| `DECIMAL(38,10)` exacto por `executemany` | `scripts/api_p04.py` | Sin ajuste de decimales |
| INSERT con OPENJSON solo si `"pymssql" in drivername` | `bulk/_execution/insert_strategies.py:775-777` | Añadir `mssqlpython` |
| UPDATE y DELETE OPENJSON no miran el driver | `mssql_update.py`, `delete_strategies.py` | Entran solos; verificar fidelidad |
| Con binarios, el lote va por `executemany`: mssql-python guarda `DATETIME2` con microsegundos (pymssql los trunca) y redondea `DATETIME` desde los microsegundos (`.998999` → `:06`), mientras OPENJSON envía milisegundos (`.997`) | `scripts/fidelity_p04.py` | Un mismo `DATETIME` acabaría distinto según la vía del lote: decisión D-3 |
| Valor demasiado largo → `ProgrammingError` (no `DataError`): `on_error="isolate"` no lo aísla; PK y NOT NULL → `IntegrityError` | `scripts/fidelity_p04.py` | Misma limitación documentada que pyodbc/pymssql; se documenta |
| Etiquetas por driver: `db_info`, asesor de rendimiento | `bulk/crud.py:372-393`, `connection/performance_advisor.py:615-616`, `connection/sqlserver/_variables.py:80-90` | Rama propia (hoy se etiquetaría como pymssql) |
| No hay versión async del driver | `async_connection_sqlserver.py`, `async_pool_connection_sqlserver.py:44` (fuerza pyodbc) | El manager async sigue con aioodbc; se documenta |

## 2. PLAN

| Paso | Cambio | Ficheros |
|---|---|---|
| P1 | Registro del driver: valor `mssql_python` en las dos listas blancas, el enum y su ayuda i18n; entrada en `database_types.json` (pip `mssql-python`, import `mssql_python`); extra `sqlserver-mssql-python = ["mssql-python>=1.15"]`, añadido a `test-drivers`; override de mypy si no trae tipos | `_drivers/driver_validator.py`, `connection/config.py`, `data/connection_spec.json`, `data/i18n/{es,en}/connection.json`, `data/database_types.json`, `pyproject.toml` |
| P2 | Conexión: `SQLServerConnection._connect_mssql_python` (cadena sin `Driver=`, `Encrypt`/`TrustServerCertificate` desde `tls_mode` como pyodbc, incluido `verify-full`; `connect_timeout` → `connect(timeout=)`, `query_timeout` → `Connection.timeout`; pool del driver desactivado una vez por proceso) | `connection/sqlserver/connection_sqlserver.py` |
| P3 | Engine y etiquetas: URL `mssql+mssqlpython`; `paramstyle` en el ejecutor de catálogo; `db_info` de `BulkCrud`; asesor de rendimiento | `factory/sqlalchemy_engine_factory.py`, `managers/_catalog_executor.py`, `bulk/crud.py`, `connection/performance_advisor.py`, `connection/sqlserver/_variables.py` |
| P4 | Bulk: resolver de INSERT con OPENJSON también para `mssqlpython`; D-3 (`DATETIME` igual por las dos vías); reintentos por `sqlstate` | `bulk/_execution/insert_strategies.py`, `bulk/_execution/mssql_insert.py` (D-3), `bulk/_support/retry.py`, docstrings de `bulk/options.py` |
| P5 | Tests unitarios: validación, URL, cadena de conexión y TLS, timeouts, resolver, clasificación de reintentos, etiquetas; ampliar los que fijan la lista de drivers | `tests/unit/...` (los del informe: `test_driver_validator.py`, `test_driver_info_default.py`, `test_driver_extras.py`, `test_insert_mssql_openjson.py`, `test_retry_classification.py`, `test_engine_factory_credentials.py`, `connection/test_connection_spec.py`…) y `tests/unit/connection/test_sqlserver_mssql_python.py` (nuevo) |
| P6 | Integración contra SQL Server (se salta sin URL o sin el driver): `SyncDatabaseManager` con pool y sin él, consultas y catálogo; `BulkCrud` INSERT/UPDATE/DELETE con las mismas filas que pymssql (salvo la precisión de fechas de D-3), `on_error="isolate"` con PK duplicada; volcado pymssql → mssql-python | `tests/integration/test_sqlserver_mssql_python.py` (nuevo) |
| P7 | Docs: CHANGELOG `[Unreleased]` «Added»; guía de conexión y de drivers (instalación, TLS, timeouts, sin async, limitación de `isolate`); `bulk_crud.md` y `benchmarks.md` (vía por driver y −14 %) | `CHANGELOG.md`, `docs/guides/connection_guide.md`, `docs/guides/drivers.md`, `docs/api/bulk_crud.md`, `docs/guides/benchmarks.md` |
| P8 | Verificación: `pip install -e ".[dev-full]"` (añade mssql-python al venv del proyecto), `ruff`, `mypy`, `pytest` completo, `zensical build --strict`, `gen_arquitectura_capas`; integración SQL Server con los tres drivers; A/B de 1M filas con el código real (pymssql frente a mssql-python) | `build/logs/`, `build/bench/p04_src/` |

## 3. Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Nombre del valor | a) `"mssql_python"` (nombre del módulo, como `pymssql`/`pyodbc`); b) `"mssql-python"` (nombre de pip) | **a)**: `driver_status` necesita el nombre importable y los otros dos valores ya siguen esa regla |
| D-2 | Driver por defecto | a) sigue `pymssql`; b) pasa a `mssql_python` | **a)**: cambiar el defecto cambia la conexión de todos los usuarios (TLS, mensajes, async); se puede revisar en otra versión |
| D-3 | `DATETIME` heredado en los lotes que van por `executemany` (con binarios, etc.) | a) truncar a milisegundos antes de enviarlo, como OPENJSON y como hace pymssql: mismo valor por las dos vías y por los dos drivers; b) dejarlo como lo envía el driver (redondeo exacto del servidor, pero distinto según la vía del lote) | **a)**: el resultado no debe depender de cómo se troceó la carga. `DATETIME2` no se toca (OPENJSON y mssql-python ya conservan los microsegundos) |

## 4. Estrategia de pruebas

- Unitarios sin BD (P5): cadena de conexión, URL, resolver, reintentos con excepciones simuladas con `sqlstate`.
- Integración contra el banco (P6), parametrizada por driver; se salta sin `UTIL_BBDD_TEST_MSSQL_URL` o sin
  `mssql_python`.
- Regresión: suites de `connection/`, `bulk/`, `dump/` y la integración existente de SQL Server con pymssql y pyodbc.

## Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| Cambiar el comportamiento de pymssql o pyodbc | Ramas nuevas, sin tocar las existentes; la regresión de P8 con los dos drivers actuales |
| Fechas `DATETIME` distintas según la vía | D-3 a) y test de integración con `.998999` |
| `isolate` no aísla el valor demasiado largo | Igual que con pyodbc/pymssql; se documenta |
| El timeout de `connect(timeout=)` resulta ser de consulta y no de login | Se mide en IMPLEMENT con un host inalcanzable; si no es de login, `attrs_before` con `SQL_ATTR_LOGIN_TIMEOUT` |

## Riesgos técnicos

| Riesgo | Mitigación |
|---|---|
| Dos pools (el del driver y el de la librería) | `mssql_python.pooling(enabled=False)` al cargar el driver, como hace el dialecto |
| Sin wheel del driver para alguna plataforma | Extra opcional; `DriverError` con la instrucción de instalación si falta |
| Diagrama de capas | No se añaden paquetes ni imports entre paquetes; se ejecuta `gen_arquitectura_capas` igualmente |

## Riesgos de seguridad

- La clave va en la cadena de conexión con el mismo escape `{...}` que pyodbc (sin inyección de claves); no se registra.
- `verify-full` valida el certificado (`TrustServerCertificate=no`), como pyodbc con ODBC Driver 18.

## Versión

Funcionalidad nueva y compatible → MINOR. Entra en la versión única **9.3.0** (ya MINOR por B-3).

## Veredicto AUDIT_PLAN

GO, a falta de la aprobación del usuario y de D-1, D-2 y D-3.
