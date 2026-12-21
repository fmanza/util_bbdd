# Notas de los fallos de `bulk` en Oracle 11

## Commits

| Commit | Qué |
|---|---|
| `63190de1` | PLAN + AUDIT_PLAN y las sondas de `scripts/` |
| `3a37ccce` | `fix(metadata)`: `NVL(index_owner, owner)` en `metadata/oracle/indexes.py` y `metadata/oracle/catalog.py` (C-2); pruebas unitaria y de integración; CHANGELOG |
| `361eb678` | `fix(bulk)`: bisección si `batcherrors` da `ORA-03106` (C-1); pruebas; `troubleshooting.md` |
| `cb8ea681` | `test(bulk)`: 4 pruebas de `test_bulk_engines.py` se omiten en Oracle 11 con su motivo (C-3, C-4) |

## Decisiones aplicadas (D-1 a D-5, todas a)

- **D-1**: `oracle_batch_errors.unreliable(errors)` detecta `ORA-03106` (por `code`, `full_code` o el principio de
  `message`). `rejects._run_batch_errors` devuelve `False` en ese caso, tras volver al SAVEPOINT. Entonces
  `run_records`, `run_frame` y `run_columns` bisecan el lote. Vale para cualquier versión y vía; no detecta versiones
  ni columnas.
- **D-2**: `NVL(c.index_owner, c.owner) = i.owner` en la consulta de índices de `bulk` y en el `LEFT JOIN` de
  `Kind.INDEXES`. En 12+ `INDEX_OWNER` viene relleno y el resultado no cambia.
- **D-3**: `_skip_identity_before_oracle_12(engine)` en las dos pruebas de identidad.
- **D-4**: `_skip_without_get_ddl(engine, table_name)` en las dos pruebas de `disable_indexes="all"` que recrean un
  índice con `DBMS_METADATA.GET_DDL`. Se comprueba tras crear la tabla, dentro del `try`, para que la limpieza se haga.
  `troubleshooting.md` documenta `ORA-39212`.
- **D-5**: tres commits, CHANGELOG en `### Corregido` (las dos entradas en el commit de `fix(metadata)`).

## AUDIT_CODE

- **API pública**: sin cambios. `unreliable` es interno (`bulk/_support/`).
- **ADR-003**: el SQL de catálogo sigue en `metadata/`.
- **Rendimiento**: sin `ORA-03106` el camino no cambia (un envío por lote). Con él, el lote se repite por bisección:
  el mismo coste que `on_error="isolate"` sin `batcherrors`.
- **Riesgo**: un `ORA-03106` real (protocolo roto de verdad) también lleva a bisecar; si la conexión está rota, la
  bisección falla con el error del driver, como antes.
- Veredicto: **GO**.

## Verificación

| Comprobación | Resultado | Log |
|---|---|---|
| ruff, ruff format, mypy (429 ficheros), zensical estricto | sin incidencias | — |
| Unitarias `bulk` + `metadata` | 1767 passed | — |
| Oracle 11, antes (`-k "oracle and (bulk or dump)"`) | 7 failed | `build/logs/o11bulk_antes.txt` |
| Oracle 11, después (`-k "oracle and (bulk or dump or index_owner)"`) | 65 passed, 29 skipped, 0 failed; las 4 omitidas con su motivo | `build/logs/o11bulk_despues.txt` |
| Oracle 23, integración `-k oracle` | 137 passed, 19 skipped | `build/logs/o11bulk_o23.txt` |
| Suite completa | 10104 passed, 39 skipped | `build/logs/o11bulk_pytest.txt` |

Los 29 skipped de Oracle 11 incluyen las 4 previstas; el resto son pruebas de otros motores sin URL en el contenedor.
