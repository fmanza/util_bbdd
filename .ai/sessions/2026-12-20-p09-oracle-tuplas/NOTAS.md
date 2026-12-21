# B-3 (P-09) — INSERT de Oracle con tuplas posicionales: spike (2026-12-20)

Propuesta: `../2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md` § P-09. Puerta de salida del plan
(`../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 4): −10 % en INSERT de 1M filas en Oracle 23, A/B alternado.

Entorno: Oracle 23 del banco (`util_bbdd_bench_oracle`, `FREEPDB1`), python-oracledb en modo thin, SQLAlchemy 2.1.10,
Python 3.15.3. Código de `develop` (`a08afcb6`). `src/` sin tocar: el prototipo vive en `scripts/`.

## 1. Qué hace hoy y qué cambia

Hoy Oracle usa `DefaultInsertStrategy`: un `dict` por fila y `connection.execute(insert(tabla), registros)`, con el
procesado de parámetros de SQLAlchemy. El prototipo (`scripts/p09_strategy.py`) es una estrategia `supports_columns`:

- las tuplas salen de los bloques por columnas que ya prepara `BulkCrud` (sin un `dict` por fila);
- por columna aplica el `bind_processor` del tipo en el dialecto, igual que SQLAlchemy (p. ej. `NUMBER(10,2)`
  cuantiza un `float` a `Decimal`; `Float`, `Boolean`);
- fija en `setinputsizes` el tipo DBAPI que fijaría SQLAlchemy (`include_set_input_sizes` del dialecto) y deja que
  el driver infiera el resto;
- `cursor.executemany("INSERT … VALUES (:1, …)", tuplas)` del driver;
- si alguna columna no está en la lista segura (LOB, `JSON`, `INTERVAL`, tipos desconocidos), el lote va por la vía de
  hoy.

La v1 del prototipo no aplicaba los `bind_processor` ni los `setinputsizes` de SQLAlchemy (los datos del banco salían
iguales, pero `NUMBER(p,s)` con `float` dependía del redondeo de Oracle). Se descartó por fidelidad; sus cifras quedan
en `results/v1/`.

## 2. Fidelidad (contra Oracle 23, comparando filas leídas con la vía de hoy y con el prototipo)

| Prueba | Script | Resultado |
|---|---|---|
| Tabla del banco (`Integer`, `Float` con NaN, `String` con `None` en la primera fila, `DateTime`), 20K filas | `scripts/fidelity_p09.py` | Iguales, mismos tipos de Python |
| Tabla ancha: `NUMBER(10,2)` con `float` límite (2.675, 0.1+0.2, 1.005, 12345678.995), `NUMBER(12,6)` con `Decimal`, `NUMBER(1)` con `bool`, `CHAR`, `NVARCHAR2` con `ñ` y `€`, `RAW`, `DATE`, `TIMESTAMP(6)`, `BINARY_DOUBLE`, todas con `None` | `scripts/fidelity_types_p09.py` | Iguales; 3 lotes por el prototipo |
| Tabla con `CLOB` de 5000+ caracteres | `scripts/fidelity_types_p09.py` | Iguales; 0 lotes por el prototipo (va por la vía de hoy) |

Al ampliar la lista segura salió que `BINARY_DOUBLE` cuelga de `Float`, que en SQLAlchemy 2.1 ya no hereda de
`Numeric`: la lista segura tiene que nombrar `Float` aparte.

## 3. Rendimiento: INSERT de 1M filas (`bench_bulk.py --ops insert --sizes 1000000`)

`scripts/bench_p09.py` añade la variante al banco en el mismo proceso (`bench_bulk` no lanza subprocesos; un contador
confirma 200 lotes por la estrategia en cada medición `p09` y 0 en `baseline`). `scripts/ab.sh` alterna las variantes
en 3 rondas (orden invertido en la 2.ª).

| Variante | Ronda 1 | Ronda 2 | Ronda 3 | Mediana | Δ |
|---|---|---|---|---|---|
| Hoy (`DefaultInsertStrategy`) | 14,87 s | 14,97 s | 14,95 s | 14,95 s | — |
| P-09 v2 (con `bind_processor` y `setinputsizes` de SQLAlchemy) | 10,58 s | 9,71 s | 10,49 s | 10,49 s | **−30 %** |

La v1 (sin conversiones) dio 17,26 s → 11,23 s (−35 %) en otra tanda: aplicar las conversiones de SQLAlchemy cuesta
poco.

## 4. Conclusión

Pasa la puerta (−30 % frente a −10 %) sin cambiar los datos. Siguiente paso: llevarlo a `src/` con su PLAN
(`PLAN_AUDIT_PLAN.md`).

## 5. Implementación en `src/` (IMPLEMENT, 2026-12-20)

A/B con el código real (`scripts/bench_src.py` + `scripts/ab_src.sh`): `baseline` (tuplas, por defecto) frente a
`oracle-sqlalchemy` (`ExecutionOptions(insert_via_tuples_oracle=False)`), alternados en 3 rondas, 1M filas en Oracle 23.
El contador da 200 envíos por la estrategia en cada `baseline` y 0 en cada `oracle-sqlalchemy` (`results/src/ab.txt`).

| Variante | Ronda 1 | Ronda 2 | Ronda 3 | Mediana | Δ |
|---|---|---|---|---|---|
| `oracle-sqlalchemy` (vía anterior) | 16,25 s | 14,93 s | 15,52 s | 15,52 s | — |
| `baseline` (tuplas) | 11,97 s | 12,05 s | 10,23 s | 11,97 s | **−23 %** |

Menos que el −30 % del prototipo en otra tanda (ruido entre tandas de hasta un 17 %, ver B-2), y lejos del umbral del
−10 %. Las cifras publicadas (CHANGELOG, docs) son las del código real.

`on_error="isolate"`: en Oracle el aislamiento usa `batcherrors` mediante un listener de `do_executemany` de
SQLAlchemy, que no ve lo que va por el cursor del driver, y `Isolator.run_columns` aislaba por bisección (que no aparta
ORA-12899 ni ORA-01400). Solución: la estrategia lee el colector activo (`oracle_batch_errors.active_sink()`) y usa
`batcherrors` ella misma (`supports_batch_errors`), y `run_columns` envía el bloque una vez con `batcherrors` si la
estrategia lo admite. Lo prueba la integración (PK duplicada y ORA-12899 apartadas en un solo envío).
