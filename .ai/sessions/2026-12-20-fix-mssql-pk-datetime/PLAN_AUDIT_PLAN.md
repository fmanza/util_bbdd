# fix(bulk): UPDATE y DELETE de SQL Server por PK de fecha — PLAN + AUDIT_PLAN

- Fecha: 2026-12-20 · Rama: `develop` (`7201b0b4`) · Flujo: `fix:` · Origen: hallazgo de B-4
- Objetivo: que `bulk_update_from_df` y `bulk_delete_from_df` encuentren las mismas filas con los tres drivers de SQL
  Server cuando la PK es `DATETIME`/`SMALLDATETIME` (y, en el DELETE, `DATETIME2`), sin cambiar nada más.

## 1. RCA (medido contra SQL Server 2022, `scripts/`)

### 1.1 Síntoma

`scripts/rca_bulkcrud.py`: 5 filas con PK `DATETIME` (`.000`, `.990`, `.997`, `.998999`, `.123456`, un segundo distinto
cada una), insertadas con `BulkCrud`; después UPDATE y DELETE de `BulkCrud` con los mismos valores del DataFrame.

| Driver | UPDATE: filas actualizadas | DELETE: filas que quedan |
|---|---|---|
| pymssql | 5/5 | 0/5 |
| pyodbc | 2/5 | 3/5 |
| mssql_python | 2/5 | 3/5 |

`scripts/rca_bulkcrud_datetime2.py`, con PK `DATETIME2`: el UPDATE va bien con los tres; el **DELETE de pymssql deja
2/5** (los dos valores con microsegundos que no son múltiplo de 1000).

### 1.2 Causa

1. **Ni el UPDATE ni el DELETE van por OPENJSON con una PK de fecha.** `_json_column` solo admite `datetime` en
   `DATETIME` si la columna se actualiza, no si es PK (`mssql_update.py`, `legacy_datetime=name in self._update_cols`), y
   `_openjson_payload` del DELETE rechaza todas las fechas (`delete_strategies.py`, `_fits`). Así, esos lotes caen al
   `executemany` (UPDATE, `crud.py:1635`) o al `IN (…)`/`executemany` (DELETE, `SqlBasedDeleteStrategy` y
   `GenericDeleteStrategy`) con `columna = ?`.
2. **En esa comparación el parámetro no se redondea como la columna.** pyodbc y mssql-python ligan el `datetime` como
   `datetime2`; con nivel de compatibilidad ≥ 130, SQL Server convierte el `DATETIME` guardado a `datetime2` con su valor
   exacto (`.997` es `.9966667`) y no coincide con `.997000` ni con `.998`. Solo coinciden los ms que acaban en 0
   (`.000`, `.990`: valores exactos en 1/300 s). pymssql envía el valor como texto, que el servidor convierte a
   `DATETIME` (el tipo de la columna) con el mismo redondeo que al insertar: por eso coincide.
3. **DATETIME2 con pymssql**: pymssql corta los microsegundos del parámetro (B-4, `NOTAS.md` § 5.2); en el `IN (…)` del
   DELETE no coincide con el valor guardado. El UPDATE no lo sufre porque ya va por OPENJSON con PK `DATETIME2`.

### 1.3 Solución verificada (`scripts/probe_cast.py`, 6 valores incluido `.999999`)

| Driver | `col = CAST(? AS DATETIME)`, valor tal cual | `CAST` con el valor truncado a ms | OPENJSON en ms + `CAST(… AS DATETIME)` |
|---|---|---|---|
| pymssql | 6/6 | 6/6 | 6/6 |
| pyodbc | 5/6 | **6/6** | **6/6** |
| mssql_python | 5/6 | **6/6** | **6/6** |

Truncar a milisegundos (lo que hacen pymssql y el INSERT por OPENJSON, D-3 de B-4) **y** convertir a `DATETIME` en el
servidor da el mismo valor que se guardó al insertar, con los tres drivers. El `CAST` va sobre el parámetro, no sobre la
columna: el índice de la PK se sigue usando.

## 2. PLAN

| Paso | Cambio | Ficheros |
|---|---|---|
| P1 | UPDATE por OPENJSON: admitir PK `DATETIME`/`SMALLDATETIME` (JSON en ms, `WITH … DATETIME2(7)` como hoy) y comparar `ON t.pk = CAST(s.pk AS <tipo de la columna>)` | `bulk/_execution/mssql_update.py` |
| P2 | DELETE por OPENJSON: admitir PK de fecha. `DATETIME`/`SMALLDATETIME`: JSON en ms y `CAST(… AS <tipo>)`; `DATETIME2`: ISO completo (microsegundos), como ya hace el UPDATE. PK simple y compuesta | `bulk/_execution/delete_strategies.py` |
| P3 | Vías de respaldo (nivel de compatibilidad < 130, o lote con otra columna que no va por OPENJSON): en SQL Server, `col = CAST(:p AS <tipo>)` para las PK `DATETIME`/`SMALLDATETIME` y el valor truncado a ms con los tres drivers, en el WHERE del UPDATE (`crud.py`) y en `SqlBasedDeleteStrategy`/`GenericDeleteStrategy` | `bulk/crud.py`, `bulk/_execution/delete_strategies.py`, `bulk/_execution/mssql_update.py` (`legacy_datetimes_as_driver`: la PK con todos los drivers) |
| P4 | Tests unitarios: SQL generado (ON/IN con `CAST`, solo en `DATETIME`/`SMALLDATETIME`, nada en otros motores ni en otros tipos), payload JSON en ms y en µs para `DATETIME2`, truncado de la PK | `tests/unit/bulk/test_update_mssql_openjson.py`, `tests/unit/bulk/test_delete_mssql_openjson.py`, `tests/unit/bulk/test_delete_mssql.py`, `tests/unit/connection/test_sqlserver_mssql_python.py` |
| P5 | Integración (3 drivers): UPDATE y DELETE con PK `DATETIME` (simple y compuesta), `SMALLDATETIME` y `DATETIME2`, por OPENJSON y por la vía de respaldo (`update_via_staging=False` y lote con binarios), mismos resultados que pymssql | `tests/integration/test_bulk_mssql_pk_datetime.py` (nuevo) |
| P6 | Docs: CHANGELOG `[Unreleased]` «Fixed»; quitar la limitación de `drivers.md` y de la entrada de B-4; nota en `bulk_crud.md` | `CHANGELOG.md`, `docs/guides/drivers.md`, `docs/api/bulk_crud.md` |
| P7 | Verificación: ruff, mypy, pytest completo, zensical, integración SQL Server con los tres drivers | `build/logs/` |

## 3. Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Alcance | a) solo `DATETIME`/`SMALLDATETIME` (el hallazgo); b) además PK `DATETIME2` en el DELETE por OPENJSON (arregla el DELETE de pymssql con microsegundos) | **b)**: mismo fichero y mismo patrón que el UPDATE, que ya admite `DATETIME2` como PK |
| D-2 | Vía de respaldo | a) `CAST` también en el WHERE de respaldo (P3); b) solo OPENJSON (P1–P2) y documentar el respaldo | **a)**: sin P3, un lote con binarios o una base con compatibilidad < 130 seguiría fallando con pyodbc y mssql_python |

## 4. Estrategia de pruebas

- Unitarios sin BD (P4): SQL compilado con el dialecto `mssql` y payload JSON.
- Integración (P5) parametrizada por driver; se salta sin `UTIL_BBDD_TEST_MSSQL_URL` o sin el driver.
- Regresión: suites `bulk/` y la integración existente de SQL Server (`test_bulk_update_mssql.py`,
  `test_bulk_insert_mssql.py`, `test_sqlserver_mssql_python.py`).

## Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| Cambiar el UPDATE o DELETE de pymssql, que hoy va bien | Mismo resultado medido (6/6 en las tres variantes); test de integración comparando los tres drivers |
| Filas que antes no se tocaban y ahora sí | Solo las que coinciden con el valor que se guardó al insertar el mismo `datetime`; es el contrato del UPDATE/DELETE por PK |
| `SMALLDATETIME` (redondeo a minutos) | Mismo `CAST` al tipo de la columna; caso en la integración |
| PK con zona horaria (`DATETIMEOFFSET`) | Sin cambios: OPENJSON la sigue rechazando y el respaldo no lleva `CAST` |

## Riesgos técnicos

| Riesgo | Mitigación |
|---|---|
| Plan de ejecución peor | El `CAST` va sobre el parámetro, no sobre la columna (búsqueda por índice); se comprueba el plan de una sentencia en P7 |
| SQL generado en modo `generar_sql=True` | No se toca (literal en texto, lo convierte el servidor como pymssql); fuera de alcance |

## Riesgos de seguridad

Ninguno nuevo: el `CAST` lleva el tipo compilado de la columna reflejada, no datos del usuario; los valores siguen
como parámetros.

## Versión

Corrección compatible → PATCH; entra en la versión única **9.3.0** (`[Unreleased]`, «Fixed»).

## Veredicto AUDIT_PLAN

GO, a falta de la aprobación del usuario y de D-1 y D-2.
