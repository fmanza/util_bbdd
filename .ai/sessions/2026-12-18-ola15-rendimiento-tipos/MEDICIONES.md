# MEDICIONES · ola 15

Mediciones de la ola 15 contra el banco Docker (`docker-compose.bench.yml`, proyecto `util_bbdd_bench`). Los ficheros
crudos están en `build/logs/ola15/` (no versionado).

## Entorno

- Windows 11, Python 3.15.3, pandas 3.1.2, NumPy 2.5.5, SQLAlchemy 2.1.10.
- Servidores del banco en el mismo equipo: PostgreSQL 17, MariaDB 11.4, SQL Server 2022 (16.0.4335.5), Oracle 23 Free.
- SQL Server con **pymssql**. Solo está instalado el driver ODBC antiguo «SQL Server» (sin ODBC 17/18), así que con
  pyodbc no hay `fast_executemany` y sus cifras no son representativas: la puerta de pyodbc de L1.1 y P-08 (L1.4)
  quedan sin medir en este equipo.
- Referencia: worktree de la etiqueta `v9.0.1` (`../util_bbdd_v901`) con `PYTHONPATH` alternado. Cada línea de
  `results.jsonl` guarda la ruta del `util_bbdd` que midió.
- Ruido: parte de la línea base del volcado ancho coincidió con la suite de la web y con tests de la librería (la
  misma máquina). Las rondas alternan las dos versiones, así que el ruido afecta a las dos por igual.

## L0.1 · Línea base

### Volcado con tabla ancha (`scripts/bench_dump_wide.py`)

400 filas por par (`payload` de 4 KB a 1 MB por turnos, unos 130 MB de BLOB por tabla), 3 rondas alternas
v9.0.1 / rama tras F0. El origen se repuebla antes de cada medición, fuera del tiempo medido.

| Par | Etiqueta | OK/n | Total (mediana, s) | p25–p75 (s) | Preparación (s) | Escritura (s) | Lectura (s) | RSS MB |
|---|---|---|---|---|---|---|---|---|
| mssql:postgresql | rama-F0 | 3/3 | 4.56 | 4.56–4.69 | 2.81 | 0.00 | 1.43 | 281 |
| mssql:postgresql | v9.0.1 | 3/3 | 4.76 | 4.53–4.87 | 2.95 | 0.00 | 1.44 | 280 |
| oracle:mariadb | rama-F0 | 3/3 | 10.37 | 9.80–10.63 | 8.46 | 0.00 | 1.56 | 435 |
| oracle:mariadb | v9.0.1 | 3/3 | 9.30 | 9.07–9.52 | 7.49 | 0.00 | 1.40 | 434 |
| oracle:mssql | rama-F0 | 0/3 | — | — | — | — | — | — |
| oracle:mssql | v9.0.1 | 0/3 | — | — | — | — | — | — |
| oracle:postgresql | rama-F0 | 3/3 | 4.85 | 4.82–5.05 | 3.06 | 0.00 | 1.36 | 434 |
| oracle:postgresql | v9.0.1 | 3/3 | 4.92 | 4.90–5.28 | 3.01 | 0.00 | 1.57 | 434 |
| postgresql:oracle | rama-F0 | 3/3 | 15.52 | 14.22–16.42 | 0.05 | 6.58 | 3.57 | 550 |
| postgresql:oracle | v9.0.1 | 3/3 | 13.49 | 11.77–14.15 | 0.12 | 7.87 | 3.05 | 550 |

Lectura:

- **Sin cambio entre 9.0.1 y F0**: los rangos intercuartílicos se solapan en todos los pares. F0 solo corrige tipos y
  DDL; no toca la ruta de escritura.
- **Con destino PostgreSQL o MariaDB, la escritura cuenta en «Preparación»**: la carga va por COPY o por el
  `executemany` del driver dentro de la estrategia, fuera de la instrumentación de `write`. Ahí está el 60–80 % del
  tiempo, que es lo que ataca L1.2 (adaptador por columna).
- **Hallazgo H-1 · `oracle:mssql` no termina en ninguna versión**: tras 250–308 s de escritura el servidor corta la
  conexión (`DB-Lib error 20017: Unexpected EOF from the server`), con una memoria pico de 1,0–1,3 GB y 0 filas en el
  destino. El lote de 400 filas lleva unos 130 MB de `VARBINARY(MAX)` y pymssql envía los binarios como literales
  hexadecimales dentro del texto de la sentencia. Queda como historia de F1 (lote de escritura acotado por bytes con
  LOB hacia SQL Server + pymssql); OPENJSON (L1.1) no la resuelve, porque los binarios no van por esa vía.
- Una primera línea base se descartó: `zz_wide` es el origen de un par y el destino de otro, y al recrear el destino se
  vaciaba el origen del par siguiente (desde la 5.ª medición el origen tenía 0 filas). El script repuebla ahora el
  origen antes de cada medición y un origen vacío no verifica.

### INSERT masivo en SQL Server (`scripts/bench_bulk.py`)

200 000 filas, tabla de 10 columnas sin índices secundarios, `chunk_size` automático, 3 repeticiones, v9.0.1:

| Motor | Driver | Operación | Filas | Mediana (s) | Filas/s |
|---|---|---|---|---|---|
| SQL Server 2022 | pymssql | insert | 200 000 | 58.909 | 3 395 |

Es la referencia de la puerta de L1.1 (pymssql −80 %).

## L1.1 · INSERT por OPENJSON en SQL Server (pymssql)

`scripts/bench_bulk.py --engines mssql --ops insert`, alternando v9.0.1 (worktree, `PYTHONPATH`) y la rama.
Logs: `build/logs/ola15/bulk_200k_*` y `build/logs/ola15/bulk_1m_*`.

| Filas | v9.0.1 (s) | Rama L1.1 (s) | Mediana | ¿Solapan? |
|---:|---|---|---:|---|
| 200K | 58,65 · 58,91 · 58,97 | 4,78 · 5,07 · 5,38 | −91 % | No |
| 1M | 272,03 · 275,13 | 27,13 · 25,33 | −90 % | No |

Puerta (−80 % con pymssql, 200K y 1M): **superada**. La puerta de pyodbc no se puede medir en este equipo (solo el
driver ODBC «SQL Server» heredado); la vía OPENJSON solo se activa con pymssql, así que pyodbc no cambia.

## L1.4 · pyodbc y columnas `(max)` (P-08), medida el 2026-12-19

Con ODBC Driver 18 for SQL Server instalado (pyodbc 5.5.0, `fast_executemany`). Spike fuera de `src/`
(`l14_spike.py` en el scratchpad de la sesión): `BulkCrud.bulk_insert_from_df` de 200K filas en una tabla
`id INT, txt NVARCHAR(MAX), bin VARBINARY(MAX)` (~200 caracteres con tildes y 512 bytes por fila). A = código actual; B =
lo mismo con `cursor.setinputsizes((SQL_WVARCHAR, 0, 0) / (SQL_VARBINARY, 0, 0))` en las columnas `(max)` de cada
`executemany` (40 llamadas por carga). Cada ejecución en su proceso; memoria = `PeakWorkingSetSize`; datos verificados
(recuento, longitudes y una fila). 10 rondas alternadas. Log: `build/logs/ola15/l14_results.jsonl`.

| | Mediana (s) | Mín–máx (s) | Memoria pico (MB) |
|---|---:|---|---:|
| A (actual) | 7,10 | 6,36–11,28 | 293,0 |
| B (`setinputsizes`) | 7,27 | 6,67–8,71 | 293,1 |

Puerta (−15 % de tiempo o de memoria pico): **no superada** (+2,4 % de tiempo, misma memoria). Las 4 primeras rondas
daban −16,6 %, por las primeras ejecuciones de A (11,3 y 9,3 s); con 10 rondas desaparece. L1.4 se descarta. Con estos
valores, pyodbc 5.5 no paga el *data-at-execution* que describían las issues #617 y #867; no proponerlo de nuevo salvo
con LOB grandes (MB por fila).

## L1.2 · Adaptador de valores por columna

Preparación de un bloque (`dataframe_to_sql_columns` + `restore_binary_values`), 200 filas con BLOB de 1 MB, mediana
de 7 (`build/logs/ola15/l12_prep_blob.txt`):

| BLOB | Antes | L1.2 |
|---|---:|---:|
| UTF-8 válido | 218,1 ms | 0,1 ms |
| Aleatorio | 92,8 ms | 0,1 ms |

Volcado completo (`bench_dump_wide.py`, 400 filas, 3 rondas alternas; `build/logs/ola15/wide_l12/`):

| Par | v9.0.1 (s) | Rama L1.2 (s) | Mediana |
|---|---|---|---:|
| oracle:mariadb | 9,09 · 9,48 · 9,90 | 8,80 · 9,29 · 9,69 | −2 % |
| oracle:postgresql | 4,59 · 4,62 · 4,96 | 4,38 · 4,40 · 4,77 | −5 % |
| mssql:postgresql | 4,33 · 4,48 · 4,84 | 4,37 · 4,42 · 4,55 | −1 % |
| postgresql:oracle | 10,67 · 10,96 · 11,46 | 10,46 · 11,61 · 12,13 | +6 % |

Puerta del volcado (−15 %): **no superada**; la preparación de los BLOB no era el cuello de botella (lo son el driver y la
red). L1.2 se publica como `fix(bulk)` por la fidelidad (5 casos de L0.2 pasan) y la preparación más barata.

## H-1 · LOB hacia SQL Server con pymssql

`bench_dump_wide.py run --pairs oracle:mssql --rows 400` (`build/logs/ola15/wide_h1/`), trozos de 16 MB:

| Versión | OK/n | Total (s) | Escritura (s) | RSS pico |
|---|---|---|---|---|
| v9.0.1 y rama F0 (L0.1) | 0/3 | — (corte tras 250–308 s) | — | 1,0–1,3 GB |
| Rama H-1 | 3/3 | 59,4 · 52,1 · 52,0 | 55,0 · 49,8 · 50,0 | 602 MB |

## L2.4 · COPY binario en PostgreSQL (spike con puerta)

Spike (`build/logs/ola15/spike_l24_copy_binary.txt`): COPY de psycopg directo, texto frente a binario, −27 % con 1M filas
mixtas y con 2000 BLOB de 64 KB. Cota superior de extremo a extremo (parche sin comprobaciones): 5,13 / 5,45 s → 4,04 /
3,82 s.

`scripts/bench_bulk.py --engines postgresql --ops insert --sizes 1000000`, alternando v9.0.1 y la rama
(`build/logs/ola15/l24_*`):

| v9.0.1 (s) | Rama L2.4 (s) | Mediana | p75 rama < p25 ref |
|---|---|---:|---|
| 5,07 · 5,21 · 6,01 | 4,13 · 4,26 · 5,29 | −18 % | Sí (4,77 < 5,14) |

Volcado con tabla ancha hacia PostgreSQL (`build/logs/ola15/wide_l24/`, 3 rondas alternas):

| Par | v9.0.1 (s) | Rama L2.4 (s) | Mediana |
|---|---|---|---:|
| mssql:postgresql | 4,57 · 4,74 · 4,78 | 3,82 · 3,95 · 4,07 | −17 % |
| oracle:postgresql | 4,78 · 5,00 · 5,37 | 4,59 · 4,68 · 4,71 | −6 % |

Puerta (−15 %): **superada** en el INSERT de 1M y en `mssql:postgresql`; con origen Oracle domina la lectura. Se adopta
con `pg_copy_format="auto"` por defecto.

## L2.3 · `bulk_copy` de pymssql (spike, descartado)

Cota superior: `MSSQLOpenJsonInsertStrategy.execute` parcheada con `Connection.bulk_copy` de pymssql 2.4.8, sin
comprobar la exactitud de los tipos (`build/logs/ola15/spike_l23_*`), 200K filas, alternando:

| OPENJSON (L1.1) (s) | `bulk_copy` (s) | Mediana |
|---|---|---:|
| 5,27 · 5,13 | 4,72 · 4,42 | −12 % |

Puerta (−15 % frente a L1.1): **no superada**, y faltaría verificar `DATE`, `datetime2`, `datetimeoffset`, `(max)` y
NULL con DEFAULT. No se implementa.

## L2.2 · Direct path de python-oracledb (spike, descartado)

Cota superior: `Connection.direct_path_load` (oracledb 26.2, thin) en lugar de `executemany`, un `direct_path_load` por
lote del `BulkCrud` (`build/logs/ola15/spike_l22_*`), 200K filas, alternando:

| `executemany` (s) | Direct path (s) |
|---|---|
| 5,44 · 3,25 | 16,26 · 17,27 |

Puerta (−15 %): **no superada**; es 3–5 veces más lento con lotes del tamaño del volcado (cada carga directa prepara y
cierra el segmento). Para que compense haría falta una sola carga por tabla, incompatible con el progreso por lote, la
cancelación y `commit_every_n_chunks`. No se implementa.

## L2.1 · Copia en el servidor (`server_side_copy="auto"`)

`scripts/bench_dump.py` (mismo servidor, `dump_src` → `dump_dst`, 3 tablas con FK), volumen `medium` (850K filas),
variantes `baseline` y `server_copy` alternadas, 3 rondas (`build/logs/ola15/l21_dump/`). Todas verificadas (COUNT,
SUM(PK) y sonda de identidad). SQL Server no se midió: `bench_dump.py` usa pyodbc y aquí no hay controlador ODBC.

| Motor | `baseline` (s) | `server_copy` (s) | Mediana |
|---|---|---|---:|
| PostgreSQL | 8,40 · 8,56 · 11,00 | 3,12 · 3,43 · 4,96 | −60 % |
| MariaDB | 14,93 · 15,14 · 15,73 | 5,19 · 5,40 · 6,48 | −64 % |
| Oracle (otro usuario) | 20,39 · 21,17 · 33,26 | 13,47 · 15,36 · 18,29 | −27 % |

Puerta (−50 % en el mismo servidor): **superada** en PostgreSQL y MariaDB. En Oracle la copia se usa (no hay lectura ni
escritura en el cliente), pero el `INSERT … SELECT` entre usuarios cuesta en el propio servidor. Opt-in (`"off"` por
defecto), como decía el plan.

## L2.5 · Lotes de lectura acotados por bytes (`max_chunk_bytes`)

Spike (`build/logs/ola15/l25_wide/`): tabla ancha (400 filas, BLOB de 4 KB a 1 MB), `chunk_size` 5000 frente a 48 filas:
memoria pico 435 → 275 MB hacia MariaDB (−37 %) y 434 → 323 MB hacia PostgreSQL (−25 %), sin errores.

Implementación (`build/logs/ola15/l25_impl/`), 3 rondas alternas, por defecto frente a `max_chunk_bytes=16 MiB`:

| Par | Por defecto: s · RSS MB | 16 MiB: s · RSS MB | Memoria | Tiempo |
|---|---|---|---:|---:|
| oracle:mariadb | 10,02–10,73 · 434 | 8,87–9,57 · 293 | −33 % | −9 % |
| oracle:postgresql | 4,52–4,70 · 434 | 4,19–4,27 · 278 | −36 % | −9 % |

Puerta (sin errores de paquete con LOB de 1 MB; memoria pico −30 %): **superada**. Opt-in (`None` por defecto).
