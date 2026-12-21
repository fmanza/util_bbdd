# NOTAS — B-5 (P-06): spike de `LOAD DATA LOCAL INFILE`

## 1. Remediación de S-1 (commit `d5efa056`)

- `MariaDBConnectionConfig.to_driver_kwargs` envía `local_infile=False`. Es el punto único que usan `mariadb.connect`,
  `mariadb.ConnectionPool` (comprobado: acepta la clave) y aiomysql. El `creator` de SQLAlchemy pasa por
  `MariaDBConnection.connect`.
- Tests:
  - `tests/unit/connection/mariadb/test_mariadb_local_infile.py`: 7 tests.
  - `tests/integration/test_mariadb_local_infile.py`: `connect` y pool contra MariaDB 11.4. Pasa con el arreglo y los
    2 fallan sin él.
- Resultados:
  - Suite completa con las URLs del banco: 9355 passed, 38 skipped, 1 error (`build/logs/s1_pytest.txt`). El error es
    previo: el contenedor Oracle EXTENDED está parado.
  - Integración MySQL/MariaDB: 325 passed (`build/logs/s1_integracion_mariadb.txt`).
- S-6: `docs/guides/benchmarks.md` corregido. La fase `write` de `bench_dump.py` mide
  `BatchStatementExecutor.execute`; MariaDB carga con el `executemany` del conector, fuera de él.

## 2. Diseño probado (S-3, diseño 1)

- `scripts/p06_loader.py`: `BufferLoadConnection`, una subclase de `pymysql.connections.Connection` con
  `local_infile=True`.
  - Su `_read_query_result` usa `_BufferResult`, que sustituye `_read_load_local_packet`: envía el búfer pendiente
    (una sola vez), o nada si no hay búfer. Nunca abre un fichero.
  - Es API interna de PyMySQL 2.2.8.
- **Seguridad** (`scripts/check_p06.py rogue` contra `scripts/rogue_server.py`): en un `SELECT 1`, el servidor falso
  que pide el fichero señuelo recibe un fichero vacío.
- **Fidelidad** (`check_p06.py fidelity`, MariaDB 11.4): 13 valores hostiles vuelven idénticos y sin avisos:
  tabulador, LF, CR, `\`, `\N` literal, NUL, Unicode fuera del BMP, vacío, espacios, `a\tb`, `\` final, NULL, NaN y
  ±0.

## 3. Rendimiento (INSERT de 1M filas, tabla de `scripts/bench_bulk.py`, MariaDB 11.4)

| Variante | Mediana | Frente a la vía actual | Fuente |
|---|---|---|---|
| Vía actual: `BulkCrud`, `MariaDBConnectorInsertStrategy` | 10,42 s | — | `results/ab_p06_1m.jsonl` (2 × 3) |
| `LOAD DATA LOCAL`, lotes de 100 000, `to_csv` | 13,53 s | **+30 %** | ídem |
| `LOAD DATA LOCAL`, un lote, `to_csv` | 13,77 s | **+32 %** | ídem |
| `LOAD DATA LOCAL`, serializador rápido y solape (hilo) | 7,82 s (vía actual 10,80 s) | **−28 %** (tandas −21 % / −28 %) | `results/ab_p06_solape_1m.txt` (2 × 3) |

- Desglose de una ejecución en un lote: serializar con `to_csv` cuesta 7,99 s (125 MB); `LOAD` + commit, 5,79 s. El
  serializador rápido (numpy + `join`, `scripts/pipeline_p06.py`) tarda 6,27 s, así que sin solape tampoco gana.
- La cota de −28 % es **optimista**: la variante con `LOAD DATA` no pasa por la normalización, la validación, la
  auditoría ni la cancelación de `BulkCrud`, y el serializador rápido no se probó con los valores hostiles.
- pyarrow y polars no están instalados; exigirlos sería una dependencia nueva.

## 4. Decisión

Criterio acordado con el usuario: si no llega al −30 %, cerrar B-5 sin código. **B-5 queda cerrado sin código.**

- La mejor cota es −28 % y es optimista.
- Exige sustituir una función interna de PyMySQL en una ruta sensible de seguridad.
- Solo serviría en MariaDB: MySQL 8.4 trae `local_infile=OFF` en el servidor (S-5).

Reabrir solo si cambia alguna de estas premisas:
- un serializador nativo (pyarrow/polars) pasa a ser dependencia de la librería;
- PyMySQL o MariaDB Connector ofrecen una API pública para enviar un flujo propio en `LOAD DATA LOCAL`;
- el cuello de botella de una carga real pasa a ser el `executemany` del conector.
