# B-3 (P-09) — INSERT de Oracle con tuplas posicionales: PLAN + AUDIT_PLAN

- Fecha: 2026-12-20 · Rama: `develop` · Tipo: `perf(bulk)` · Origen: spike de `NOTAS.md` (−30 % en 1M filas, datos iguales)

## 1. Contraste con el código real

| Hecho | Dónde | Consecuencia |
|---|---|---|
| Oracle cae en `DefaultInsertStrategy` (dict por fila + `connection.execute`) | `src/util_bbdd/bulk/_execution/insert_strategies.py` (`InsertStrategyResolver.resolve`) | Nueva rama `oracle` + `oracledb` |
| `_RawInsertStrategy` ya resuelve lo común: lote vacío, `stmt` que no es `Insert` (UPDATE, `override_identity`), bloques por columnas (`supports_columns`) | mismo fichero | La nueva estrategia hereda de ella |
| `BulkCrud` usa los bloques por columnas si el ejecutor `supports_columns` | `src/util_bbdd/bulk/crud.py:716` | No hay que tocar `crud.py` para la ruta principal |
| Las opciones análogas son públicas y activas por defecto: `insert_via_openjson` (SQL Server), `pg_copy_format` (PostgreSQL); se ignoran con `insert_resolver` | `src/util_bbdd/bulk/options.py:155-179`, `crud.py:337` | Misma forma para Oracle |
| El volcado escribe con `BulkCrud` | `dump/` | El volcado a Oracle también gana |

## 2. PLAN

| Paso | Cambio | Fichero |
|---|---|---|
| P1 | `OracleTuplesInsertStrategy(_RawInsertStrategy)`, `supports_columns=True`: lista segura de tipos (`Integer`, `Numeric`, `Float`, `String`, `DateTime`, `Date`, `Boolean`, `RAW`, `DATE` de Oracle; fuera LOB, `JSON`, `Interval`); por columna `bind_processor` y `setinputsizes` como SQLAlchemy; `executemany` del driver con `:1…:n`; si una columna no es segura, el lote va por `connection.execute(stmt, registros)`. También para la entrada por registros (`execute`) | `src/util_bbdd/bulk/_execution/insert_strategies.py` |
| P2 | `InsertStrategyResolver(oracle_tuples=True)`: `oracle` con driver `oracledb` → la nueva estrategia | mismo fichero |
| P3 | `ExecutionOptions.insert_via_tuples_oracle: bool = True` (docstring como `insert_via_openjson`), pasado al resolver | `src/util_bbdd/bulk/options.py`, `crud.py:337` |
| P4 | Tests unitarios sin BD: SQL y `setinputsizes` generados, `bind_processor` aplicado, vuelta a la vía de hoy con LOB/`JSON`/`INTERVAL`, `stmt` no `Insert`, lote vacío, opción desactivada y resolver por driver | `tests/unit/bulk/test_oracle_tuples_insert.py` (nuevo) |
| P5 | Test de integración contra Oracle (se salta sin URL): las dos pruebas de fidelidad del spike (tabla ancha y `CLOB`) | `tests/integration/test_bulk_oracle_tuples_e2e.py` (nuevo) |
| P6 | Docs: CHANGELOG `[Unreleased]` («Added» la opción, «Performance» la mejora), tabla de estrategias de `docs/api/bulk_crud.md`, `docs/guides/benchmarks.md` y `performance_readiness_guide.md` donde citan las estrategias por motor | `CHANGELOG.md`, `docs/` |
| P7 | Verificación: `ruff`, `mypy`, `pytest` completo, `zensical build --strict`; contra el banco: integración de bulk y de volcado con Oracle (`-m integration -k oracle`), Oracle 11 (`util_bbdd_bench_oracle11`) si conecta, y A/B de 1M filas con el código real (`variant` con `insert_via_tuples_oracle=False` frente a la de por defecto) | `build/logs/`, `build/bench/p09_src/` |

## 3. Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Interruptor | a) Opción pública `ExecutionOptions.insert_via_tuples_oracle` (por defecto `True`), como `insert_via_openjson` → la versión única pasa a ser **MINOR 9.3.0**; b) sin opción pública, siempre activa (solo `insert_resolver` para volver atrás) → PATCH | **a)**: deja volver a la vía de hoy sin escribir un resolver, igual que en SQL Server y PostgreSQL; la versión única ya es MINOR si entra cualquier otra opción nueva |

## 4. Estrategia de pruebas

- Unitarios (P4) con conexión simulada: sin BD externa.
- Integración (P5) y A/B (P7) contra el banco.
- Regresión: suites de `bulk/`, `dump/` y la fidelidad del volcado a Oracle.

## Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| Valores distintos a los de SQLAlchemy | Se aplican los mismos `bind_processor` y `setinputsizes`; pruebas de fidelidad con tipos límite (P5) |
| LOB, `JSON`, `INTERVAL` o tipos raros | Lista segura: fuera de ella, la vía de hoy |
| `on_error="isolate"` (aislar las filas que fallan) | Sin verificar cómo reintenta hoy con una estrategia `supports_columns`: se revisa en IMPLEMENT y se cubre en P4 con un lote que falla |
| Errores del driver distintos (mensajes `ORA-`) | Mismo `ORA-` que hoy: el error viene del servidor |

## Riesgos técnicos

| Riesgo | Mitigación |
|---|---|
| `include_set_input_sizes` solo existe en los dialectos de Oracle de SQLAlchemy | `getattr(dialect, "include_set_input_sizes", ())`; la estrategia solo se resuelve con `oracledb` |
| Modo thick y Oracle 11 | Misma API del driver; P7 con Oracle 11 |
| Cursor del driver fuera de SQLAlchemy | Se cierra siempre (`finally`); va en la misma transacción de la conexión |

## Riesgos de seguridad

Ninguno nuevo: los valores van como parámetros enlazados; los nombres de tabla y columnas, citados por el
`identifier_preparer` del dialecto, como en las estrategias de PostgreSQL y MySQL.

## Simplificaciones posibles

Sin la opción pública (D-1 b) se ahorra P3 y la entrada «Added» del CHANGELOG.

## Veredicto AUDIT_PLAN

GO, a falta de la aprobación del usuario y de D-1.
