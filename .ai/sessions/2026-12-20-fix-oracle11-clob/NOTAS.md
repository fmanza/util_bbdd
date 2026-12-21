# fix(bulk): ORA-24816 en Oracle 11 con LOB de más de 4000 — notas (2026-12-20)

RCA y arreglo medido: `PLAN_AUDIT_PLAN.md` § 1. Aprobación: «Sí, apruebo con tus recomendaciones e implementa el fix»
(D-1 a: en cualquier versión de Oracle; D-2 a: el UPDATE de un LOB con PK de texto en Oracle 11 queda documentado).

## 1. Implementación

- `bulk/_support/oracle_lob_order.py` (nuevo): `lob_columns_last`, `needs_lob_reorder` (solo dialecto `oracle` y solo si
  un LOB va delante de otra columna) e `insert_table` (copia de la tabla con `Column._copy()` y los LOB al final; si no
  hace falta, la misma tabla).
- `bulk/crud.py`: `__insert_stmt` compila contra `insert_table(...)`; el UPDATE usa `ordered_values` con los LOB al
  final del `SET`.

## 2. Verificación

- Integración nueva `tests/integration/test_bulk_oracle_lob_order.py` (CLOB 5000, NCLOB 6000, BLOB 5000 delante de
  `NVARCHAR2` y `DATE`; INSERT y UPDATE con valores grandes, cortos y nulos) y el test de CLOB de B-3:
  - Oracle 23: 4 passed.
  - Oracle 11.2 thick (`scripts/oracle11/run.sh` de B-3): 4 passed. Con el `crud.py` anterior (`git stash`): 2 failed
    con ORA-24816.
- Integración de Oracle 23 (`-k oracle`): 127 passed, 18 skipped; 1 error previo (el contenedor EXTENDED está parado).
- Integración de Oracle 11 (`-k "oracle and (bulk or dump)"`): 60 passed, 7 failed. Los mismos 7 fallan con el código
  anterior (§ 3); con el código anterior fallaban además los 2 de LOB.

## 3. Hallazgo previo: 7 tests de `bulk` que no pasan en Oracle 11

No los introduce este cambio (fallan igual con `crud.py` anterior). Dependen de funciones que Oracle 11 no tiene o hace
de otra forma:

| Test (`tests/integration/`) | Síntoma |
|---|---|
| `test_bulk_audit_20261001.py::test_oracle_batch_errors_isolate_errors_the_bisection_could_not` | `batcherrors` aparta menos filas de las esperadas |
| `test_bulk_engines.py::test_generated_insert_without_pk_runs_and_keeps_pyformat_text` | ORA-01400: sin columnas identidad (Oracle 12c+) |
| `test_bulk_engines.py::test_maintenance_scope_all_restores_uniques_and_inbound_fks` | índice único `SYS_C…` `skipped` en lugar de restaurado |
| `test_bulk_engines.py::test_oracle_all_recreates_unique_indexes_without_constraint` | `skipped` en lugar de `recreated` |
| `test_bulk_engines.py::test_oracle_all_duplicates_leave_the_unique_index_dropped_with_its_ddl` | ORA-00001 al cargar con el índice único |
| `test_bulk_engines.py::test_parallel_all_restores_uniques_and_inbound_fks` | como el de `maintenance_scope` |
| `test_bulk_engines.py::test_sync_pk_sequences_with_name_that_needs_quoting` | `ValueError` al leer la secuencia (sin identidad) |

Logs: `build/logs/o11clob_integracion_o11.txt` (con el arreglo) y `build/logs/o11clob_integracion_o11_antes.txt` (sin él).
Pendiente aparte: decidir si Oracle 11 es un destino admitido para esas funciones o se documenta como no soportado.
