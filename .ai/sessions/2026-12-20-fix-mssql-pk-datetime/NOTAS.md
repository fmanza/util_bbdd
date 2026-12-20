# fix(bulk): UPDATE y DELETE de SQL Server por PK de fecha — notas (2026-12-20)

RCA y solución medida: `PLAN_AUDIT_PLAN.md` § 1. Aprobación: «Sí, apruebo con tus recomendaciones e implementa el fix»
(D-1 b: también `DATETIME2` en el DELETE por OPENJSON; D-2 a: `CAST` también en la vía de respaldo).

## 1. Implementación

- `bulk/_execution/mssql_datetime.py` (nuevo): detección de `DATETIME`/`SMALLDATETIME`, truncado a ms (también
  `pandas.Timestamp`), bind con `CAST(:p AS DATETIME)` y un `TypeDecorator` que trunca el parámetro, marcador de texto
  para el `IN (…)`, forma JSON de las fechas y comparación del `ON` con `CAST`.
- UPDATE por OPENJSON (`mssql_update.py`): la PK de fecha entra en el payload (ms) y el `ON` compara con `CAST`.
- DELETE por OPENJSON (`delete_strategies.py`): PK de fecha en el payload (`DATETIME2` con µs, heredadas en ms) y
  `CAST(CAST([value] AS DATETIME2(7)) AS DATETIME)` (simple) o `CAST` en el `ON` (compuesta).
- Vía de respaldo: WHERE del UPDATE (`crud.py`), `SqlBasedDeleteStrategy` (`IN`) y `GenericDeleteStrategy`
  (compuesta), solo con dialecto `mssql` y solo en fechas heredadas.

## 2. Verificación

- Integración `tests/integration/test_bulk_mssql_pk_datetime.py`: 3 drivers × 4 formas de PK (`DATETIME`,
  `SMALLDATETIME`, `DATETIME2`, compuesta con `DATETIME`) × 2 vías (OPENJSON y respaldo simulando compatibilidad < 130),
  7 valores (`.000`, `.990`, `.997`, `.998999`, `.123456`, `.999999`, `.002500`): **24/24**. Con el `src/` anterior
  (`git stash`): **14/24 fallaban**, entre ellas una que no estaba en la RCA: pymssql por OPENJSON con PK
  `SMALLDATETIME`.
- Plan de ejecución con 200.000 filas (`SET SHOWPLAN_TEXT`): UPDATE y DELETE con `CAST` hacen `Clustered Index Seek`,
  igual que el DELETE por OPENJSON de una PK `INT`. Con la tabla vacía el DELETE salía con `Scan`: no sirve para juzgarlo.

## 3. Fuera de alcance

- `generar_sql=True` (SQL en texto): sin cambios; el literal lo convierte el servidor al tipo de la columna.
- DATETIME2 con pymssql por la vía de respaldo: pymssql corta los µs al insertar y al comparar, así que coincide
  consigo mismo; con OPENJSON (compatibilidad ≥ 130) conserva los µs.
