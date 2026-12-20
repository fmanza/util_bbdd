# B-2 (D-06) — ruta sin pandas del volcado, medida de nuevo frente a Q8 (2026-12-20)

Código de `v9.2.0`/`v9.2.1` (`develop`; el hotfix 9.2.1 no toca la ruta de lectura ni de escritura). Python 3.15.3,
pandas 3.1.2, numpy 2.5.5, SQLAlchemy 2.1.10. Mismos datos y método que Q8
(`../2026-09-26z-q8-medicion/NOTAS.md`): banco `large` (3,5M filas: `customers` 500K, `orders` 1M, `order_items` 2M),
`scripts/bench_dump.py run --variants baseline --repeat 2` y `q8_pandas_cost.py` de Q8 sin cambios.

## 1. Volcado completo

Mediana de 2 repeticiones; 20/20 con verificación (COUNT y SUM(PK)) e identidad correctas. «Con tuplas» es el mismo
banco con el lector construyendo el DataFrame desde tuplas (§ 3), parcheado en el proceso del banco
(`scripts/bench_tuplas.py`); `src/` no se ha tocado.

| Motor | Q8 (v0.16.1, 2026-09) | Hoy | Hoy, con tuplas | Δ con tuplas | Repeticiones (hoy / con tuplas) |
|---|---|---|---|---|---|
| PostgreSQL | 12,6 s | 36,4 s | 35,7 s | −2 % (ruido) | 36,3 · 36,5 / 37,2 · 34,2 |
| MariaDB | 30,6 s | 76,9 s | 63,7 s | **−17 %** | 78,5 · 75,3 / 64,3 · 63,2 |
| MySQL | 39,0 s | 72,5 s | 68,3 s | −6 % (ruido) | 74,9 · 70,2 / 65,5 · 71,0 |
| SQL Server (pymssql) | 59,1 s | 112,7 s | 93,8 s | **−17 %** | 117,2 · 108,2 / 95,9 · 91,8 |
| Oracle | 43,1 s | 96,0 s | 93,9 s | −2 % (ruido) | 96,6 · 95,5 / 96,3 · 91,4 |

«Ruido»: los intervalos de las dos repeticiones se solapan. En MariaDB y SQL Server no se solapan.

Los totales de hoy son 2–3 veces los de Q8. No es comparable en absoluto: cambian Python (3.12 → 3.15), SQLAlchemy
(2.0 → 2.1) y la carga de Docker (8 contenedores del banco en una VM de 7,6 GiB). En § 2, la parte que es CPU pura de
Python (`tuples`) va 1,5–1,9 veces más lenta y `fetch` de PostgreSQL 2,2 veces. Ver § 5.

## 2. Coste de la etapa pandas, aislado (`q8_pandas_cost.py`)

`order_items` (2M filas), segundos. El resto de tablas, en `results/q8_pandas_cost.txt`; PostgreSQL repetido en
reposo (`results/q8_pandas_cost_pg_reposo.txt`: `df` = 9,59 s, igual).

| Origen | fetch (Q8 → hoy) | df | rebatch | records | tuples | diferencia pandas − tuplas |
|---|---|---|---|---|---|---|
| PostgreSQL | 2,06 → 4,53 | 0,63 → **10,35** | 0,12 → 0,26 | 1,56 → 2,76 | 0,71 → 1,22 | 1,61 → 12,15 |
| MySQL | 9,34 → 9,68 | 0,64 → **10,49** | 0,07 → 0,11 | 1,62 → 2,85 | 0,75 → 1,31 | 1,58 → 12,14 |
| MariaDB | 1,35 → 8,92 | 0,52 → **9,81** | 0,06 → 0,11 | 1,59 → 2,59 | 0,75 → 1,11 | 1,42 → 11,40 |
| SQL Server | 5,28 → 6,66 | 0,54 → **9,96** | 0,07 → 0,12 | 1,58 → 2,26 | 0,76 → 1,47 | 1,42 → 10,87 |
| Oracle | 2,79 → 4,55 | 0,55 → **9,92** | 0,06 → 0,11 | 1,56 → 2,36 | 0,88 → 1,35 | 1,29 → 11,04 |

`df` (`pd.DataFrame(rows, columns=keys, dtype=object)`) es ahora 16–19 veces lo que era en Q8; el resto, 1,4–2,2 veces.

## 3. Causa del salto de `df`: filas `Row`, no tuplas

`scripts/df_row.py` (sin BD de banco: SQLite en memoria, 400 lotes de 5000 filas = 2M; `results/df_row.txt`):

| Construcción | Segundos |
|---|---|
| `pd.DataFrame(rows, columns=keys, dtype=object)` con `rows` = `Row` de SQLAlchemy 2.1.10 (hoy) | 9,57 |
| `pd.DataFrame([tuple(r) for r in rows], ...)` | 0,59 |
| `pd.DataFrame(list(map(tuple, rows)), ...)` | 0,58 |
| solo `list(map(tuple, rows))` | 0,20 |

Mismo DataFrame (`equals`) y mismos registros de `dataframe_to_sql_records`. `Row` de SQLAlchemy 2.1 es una
`Sequence` pero no una `tuple`, y pandas 3.1 la construye por su camino genérico, fila a fila. Con SQLAlchemy 2.0.59 en
Python 3.15 (sin extensión compilada: `_py_row`) también es lento (5,16 s). Con tuplas sintéticas
(`scripts/df_micro.py`, `results/df_micro.txt`) el constructor de hoy tarda 0,39 s y es el más rápido de los probados;
construir por columnas o con `from_records` no mejora. No se ha podido reproducir el entorno de Q8 (Python 3.12) para
saber por qué entonces no pasaba.

Único punto afectado de la librería: `src/util_bbdd/dump/_source_reader.py:_read_chunks` (línea 33), usado por la
lectura normal y por la de rangos (`orchestrator.py:1313` y `:1418`). No hay más `pd.DataFrame` construidos desde
filas en `src/`.

## 4. Cota de la ruta sin pandas (D-06), con las tuplas ya aplicadas

Lo que quedaría por quitar con una ruta sin DataFrame, para las 3 tablas (3,5M filas): `df` desde tuplas (≈ 1,0 s),
`rebatch` (0,2–0,4 s) y `records − tuples`:

| Motor | Total con tuplas | Cota de la ganancia | % |
|---|---|---|---|
| PostgreSQL | 35,7 s | ≈ 3,7 s | ≈ 10 % |
| MariaDB | 63,7 s | ≈ 3,5 s | ≈ 5 % |
| MySQL | 68,3 s | ≈ 3,1 s | ≈ 5 % |
| SQL Server | 93,8 s | ≈ 2,8 s | ≈ 3 % |
| Oracle | 93,9 s | ≈ 2,7 s | ≈ 3 % |

Es una cota superior, como en Q8: suma CPU como si todo estuviera en el camino crítico. En PostgreSQL, quitar 17 s de
CPU de `df` no movió el total (§ 1), así que el camino crítico allí no es la preparación. La ruta sin pandas seguiría
teniendo que alinear columnas, quitar la PK autoincremental, restaurar binarios y normalizar valores, y habría que
llevarla a las 4 estrategias de INSERT, a `ParallelBulkLoader` y a los tests de fidelidad (riesgo medio-alto, Q8 § 3).

## 5. Conclusión

- **D-06 se cierra**: la condición de salida del plan (mejora clara sobre Q8: ≈ 15 % en PostgreSQL, 3–7 % en el resto)
  no se cumple. La cota es ≈ 10 % en PostgreSQL, donde además la preparación no es el camino crítico, y 3–5 % en el
  resto.
- **Hallazgo nuevo (H-1)**: convertir las filas a tuplas antes del DataFrame en `_read_chunks`
  (`pd.DataFrame(list(map(tuple, rows)), columns=keys, dtype=object)`) da el mismo DataFrame y mide −17 % en el
  volcado a MariaDB y a SQL Server; en PostgreSQL, MySQL y Oracle, dentro del ruido. Es un cambio de una línea en un
  punto; como cambio de rendimiento va por su propia sesión (`perf(dump)`), con test de equivalencia del DataFrame.
- **Pregunta abierta (H-2)**: los totales son 2–3 veces los de Q8. Con lo medido, se explica sobre todo por el
  entorno (CPU pura de Python 1,5–1,9×, lectura 1,0–6,6× según motor), pero no se ha descartado una regresión de la
  librería entre v0.16.1 y 9.2.1. Para separarlo: medir un tag antiguo compatible con Python 3.15 y `v9.2.1` en el
  mismo entorno y la misma tanda.
