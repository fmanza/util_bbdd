# B-4 (P-04) — spike de `mssql-python` en SQL Server (2026-12-20)

Venv aparte en el scratchpad (no el del proyecto): Python 3.15.3, SQLAlchemy 2.1.10, pandas 3.1.2, `mssql-python`
1.20.0, `pymssql` 2.4.8; `util_bbdd` por `PYTHONPATH=src` (`develop`, `a02a3325`). SQL Server 2022 (16.0.4335.5) del
banco.

## 1. Condición de entrada: dialecto `mssql+mssqlpython` (`scripts/probe.py`)

Cumplida. SQLAlchemy 2.1 trae el dialecto (`sqlalchemy/dialects/mssql/mssqlpython.py`, «versionadded 2.1.0b2»).
Conecta (con `TrustServerCertificate=yes` en el banco), refleja, inserta con `executemany`, el *rollback* deshace y
`DATETIME2` conserva los microsegundos.

`util_bbdd` no admite hoy este driver: `data/database_types.json` solo declara `pymssql` y `pyodbc`, y el resolver de
INSERT solo usa OPENJSON con `pymssql`. Con un engine `mssql+mssqlpython`, `BulkCrud` usaría `executemany`.

## 2. `bulkcopy` va por otra conexión

Docstring de `Cursor.bulkcopy` (1.20.0): «Bulk copy uses a separate connection; the parent connection's rollback
cannot undo its writes». Consecuencias para `BulkCrud`:

- No entra en su transacción: se pierde la atomicidad por defecto, `bulk_session()` y la cadencia de
  `commit_every_n_chunks` (las filas quedan confirmadas al copiarse).
- `on_error="isolate"` no puede usar SAVEPOINT.
- Puede quedar bloqueada por la conexión principal si su transacción ya tiene bloqueos sobre la tabla (p. ej.
  `maintenance_scope`, o un DELETE/UPDATE previo en la misma sesión).

## 3. INSERT de 1M filas (`scripts/bench_p04.py`, `scripts/ab.sh`)

Tabla y datos de `scripts/bench_bulk.py` (10 columnas: enteros, `float` con NaN, textos con `None`, `DATETIME2`),
`BulkCrud` con lotes por defecto, un proceso por medición, 3 rondas con el orden rotado. Las 9 mediciones verifican
COUNT y SUM(id); el contador da 200 lotes por `bulkcopy` en su variante (`results/ab_1m.jsonl`).

| Vía | Rondas | Mediana | Δ frente a hoy |
|---|---|---|---|
| `pymssql` + OPENJSON (hoy) | 27,73 · 29,13 · 28,33 s | 28,33 s | — |
| `mssql-python` + OPENJSON | 23,48 · 24,23 · 24,43 s | 24,23 s | **−14 %** |
| `mssql-python` + `bulkcopy` (prototipo) | 22,68 · 20,95 · 22,36 s | 22,36 s | **−21 %** |
| `mssql-python` + `executemany` (20K filas) | 13,86 s | — | ~18× más lento que OPENJSON (0,75 s) |

## 4. Conclusión

- `bulkcopy` pasa el umbral por poco (−21 %), pero frente a OPENJSON **con el mismo driver** solo gana un −8 %, y a
  cambio rompe la transacción de `BulkCrud` (§ 2). No compensa como vía por defecto.
- La mayor parte de la ganancia es del driver: OPENJSON sobre `mssql-python` ya da −14 % sin cambiar la semántica.
- Fidelidad de tipos con `mssql-python` (decimales, binarios, zonas horarias, `DATETIME` heredado, NaN) **sin medir**:
  la estrategia OPENJSON y los trozos de 16 MB de los binarios se escribieron pensando en pymssql.

Opciones (decisión del usuario):

| Opción | Qué | Coste | Ganancia |
|---|---|---|---|
| a) Cerrar P-04 sin cambios | Anotar el resultado | ninguno | — |
| b) `mssql-python` como driver admitido, con OPENJSON | `/new-feature`: extra opcional, `database_types.json`, resolver de INSERT/UPDATE/DELETE para `mssqlpython`, fidelidad de tipos, docs | medio | −14 % en INSERT frente a pymssql (sin tocar la semántica) |
| c) b) + `bulkcopy` opcional, desactivado por defecto | Opción explícita, no atómica, rechazada con `bulk_session`, `isolate` o `commit_every_n_chunks` | alto | −8 % más sobre b) |

## 5. Implementación (opción b, D-1 a D-3 según recomendación)

Decisión del usuario: «Sí, admite mssql-python con OPENJSON y súbelo todo» y «Sí, apruebo con tus recomendaciones e
implementa B-4». Detalle por paso en `PLAN_AUDIT_PLAN.md`; lo medido:

### 5.1 INSERT de 1M filas con el código real (`scripts/bench_src.py`, `scripts/ab_src.sh`)

`BulkCrud(engine)` sin opciones (las dos vías por `MSSQLOpenJsonInsertStrategy`), 2 tandas × 3 rondas, orden alternado.
Las 12 cargas verifican COUNT, SUM(id) y estrategia (`results/ab_src_1m.jsonl`).

| Ronda | pymssql | mssql_python | Δ |
|---|---|---|---|
| t1 r0 | 27,58 s | 26,49 s | −4 % |
| t1 r1 | 25,47 s | 24,89 s | −2 % |
| t1 r2 | 24,95 s | 23,53 s | −6 % |
| t2 r0 | 33,09 s | 26,42 s | −20 % (pymssql atípico) |
| t2 r1 | 26,88 s | 25,15 s | −6 % |
| t2 r2 | 26,83 s | 25,42 s | −5 % |
| **Mediana** | **26,86 s** | **25,29 s** | **−6 %** |

mssql_python gana en las 6 rondas, pero menos que en el spike (−14 %): los dos venv tienen las mismas versiones (Python
3.15.3, pymssql 2.4.8, pandas 3.1.2, SQLAlchemy 2.1.10) y pymssql tardó allí 28,3 s; es variación entre tandas. La cifra
publicada es −6 %.

### 5.2 Fidelidad (`tests/integration/test_sqlserver_mssql_python.py`)

- INSERT (OPENJSON y, con binarios, `executemany`), UPDATE y DELETE dejan la tabla igual que pymssql, con `DECIMAL(38,10)`,
  `NVARCHAR(MAX)` con `ñ€` y `DATETIME` `.998999` → `.997` en los dos (D-3).
- **Hallazgo**: por `executemany`, pymssql corta `DATETIME2` a milisegundos (`.998000`) y mssql-python conserva los
  microsegundos (`.998999`). Más fiel; documentado.
- `on_error="isolate"` aparta una PK duplicada.

### 5.3 Hallazgo previo: PK `DATETIME` en UPDATE/DELETE con pyodbc y mssql_python

Prueba aparte (5 filas con PK `DATETIME` en `.000`, `.990`, `.997`, `.998999` y `.123456`; UPDATE y DELETE de
`BulkCrud` con los mismos valores):

| Driver | Filas actualizadas | Filas que quedan tras el DELETE |
|---|---|---|
| pymssql | 5/5 | 0/5 |
| pyodbc | 2/5 | 3/5 |
| mssql_python | 2/5 | 3/5 |

Solo coinciden los milisegundos que acaban en 0: pyodbc y mssql-python envían el valor como `datetime2` y SQL Server
compara el `DATETIME` guardado (`.997` = `.9966667`) sin redondear el parámetro; pymssql lo envía como texto, que sí se
convierte a `DATETIME`. No es de B-4 (pyodbc ya lo tenía): queda documentado como limitación y pendiente aparte
(posible arreglo: `CAST(? AS DATETIME)` en el WHERE para esas columnas, que toca también a pyodbc).
