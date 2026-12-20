# fix(bulk): ORA-24816 en Oracle 11 con LOB de más de 4000 — PLAN + AUDIT_PLAN

- Fecha: 2026-12-20 · Rama: `develop` (`2bdd69b3`) · Flujo: `fix:` · Origen: hallazgo de B-3
- Objetivo: que `BulkCrud` (y el volcado, que lo usa) inserte y actualice en Oracle 11.2 tablas con `CLOB`, `NCLOB` o
  `BLOB` de más de 4000 caracteres/bytes, sin cambiar cómo se ligan los valores.

## 1. RCA (medido en el contenedor `util_bbdd_bench_oracle11`, oracledb 26.2.0 thick, Instant Client 19.33)

Scripts en `scripts/`, lanzados con la imagen `util_bbdd_oracle11_thick:local` de la sesión de B-3 (`--entrypoint python`).

### 1.1 Qué falla (`probe.py`, `probe_raw.py`)

- SQLAlchemy liga `CLOB`/`NCLOB` como `DB_TYPE_NVARCHAR` (y `BLOB` como `DB_TYPE_RAW`) en `setinputsizes`; con más de
  4000, el valor viaja como LOB/LONG.
- Oracle 11 rechaza (ORA-24816, «Expanded non LONG bind data supplied after actual LONG or LOB column») un bind de
  **texto ligado por tipo** detrás de ese LOB. Con oracledb directo:

| Ligado | INSERT `(id, txt CLOB, nc NCLOB, nv NVARCHAR2)` |
|---|---|
| Sin `setinputsizes` | ok |
| Todo `DB_TYPE_NVARCHAR` (como SQLAlchemy) | ORA-24816 |
| LOB como `DB_TYPE_CLOB`/`NCLOB` | ok |
| LOB como `CLOB`/`NCLOB` + `nv` como `DB_TYPE_NVARCHAR` | ORA-24816 |

- Ligar los LOB como LOB no basta mientras el `NVARCHAR2` se ligue por tipo, que SQLAlchemy necesita (juego de
  caracteres nacional).

### 1.2 Qué puede ir detrás de un LOB (`probe_types.py`, `probe_order.py`)

| Bind detrás de un CLOB > 4000 | Oracle 11 thick | Oracle 23 thick | Oracle 23 thin |
|---|---|---|---|
| `NUMBER`, `int`, `DATE`, `TIMESTAMP` por tipo | ok | ok | ok |
| `CHAR`, `NCHAR`, `NVARCHAR2`, `VARCHAR2` por tipo | **ORA-24816** | ok | ok |
| `VARCHAR2` sin tipo (SQLAlchemy no liga `VARCHAR2` por tipo) | ok | ok | ok |
| Los LOB al final de la sentencia, todo como SQLAlchemy | ok | — | — |

Oracle 23 no tiene la restricción. Oracle 11 sí, y solo con binds de texto ligados por tipo detrás del LOB.

### 1.3 Arreglo verificado (`probe_fix.py`, con SQLAlchemy sin tocar el ligado)

| Caso | 11, PK `NUMBER` | 11, PK `NVARCHAR2` | 23 (thick) |
|---|---|---|---|
| INSERT tal cual | ORA-24816 | ORA-24816 | ok |
| INSERT compilado contra una copia de la tabla con los LOB al final | **ok** | **ok** | ok |
| UPDATE con `ordered_values` (LOB al final del `SET`) | **ok** | ORA-24816 | ok |

Datos completos en los casos ok (CLOB 5000, NCLOB 6000, BLOB 5000, `ñ€`). El UPDATE con PK de texto ligado por tipo
sigue fallando en Oracle 11: el `WHERE` va siempre detrás del `SET`.

## 2. PLAN

| Paso | Cambio | Ficheros |
|---|---|---|
| P1 | INSERT: con dialecto `oracle` y alguna columna LOB (`Text`/`LargeBinary`: `CLOB`, `NCLOB`, `BLOB`, `LONG`) seguida de otra, compilar el `INSERT` contra una copia de la tabla con las columnas LOB al final (mismo orden relativo; `Column._copy()`, como `Table.to_metadata`). El orden de las columnas de un INSERT no cambia el resultado | `bulk/crud.py` (`__insert_stmt`) o un helper en `bulk/_support/` |
| P2 | UPDATE: mismo criterio con `Update.ordered_values` (LOB al final del `SET`) | `bulk/crud.py` (`__execute_update_blocks`) |
| P3 | Tests unitarios: SQL compilado con el dialecto Oracle (LOB al final en INSERT y en el `SET`), sin cambios en otros dialectos ni en tablas sin LOB; la estrategia de tuplas de Oracle sigue leyendo bien `stmt.table` | `tests/unit/bulk/test_oracle_lob_order.py` (nuevo) |
| P4 | Integración: INSERT y UPDATE de `BulkCrud` con `CLOB`, `NCLOB` y `BLOB` > 4000 seguidos de `NVARCHAR2`/`DATE`; se ejecuta en Oracle 23 (banco) y en Oracle 11 (contenedor thick); el test de CLOB de B-3 (`test_bulk_oracle_tuples_e2e.py`) debe pasar en Oracle 11 | `tests/integration/test_bulk_oracle_lob_order.py` (nuevo) |
| P5 | Docs: CHANGELOG `[Unreleased]` «Corregido» y la limitación que queda (§ 3, D-2) en la guía de problemas frecuentes | `CHANGELOG.md`, `docs/guides/troubleshooting.md` |
| P6 | Verificación: ruff, mypy, pytest completo, zensical; integración de Oracle (23) y de bulk en Oracle 11 thick | `build/logs/` |

## 3. Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Versiones de Oracle | a) siempre que haya LOB, en cualquier versión; b) solo con servidor < 12 | **a)**: el orden de las columnas no cambia el resultado (verificado en 23), cubre las 12.x que no podemos probar y evita depender de `server_version_info` |
| D-2 | UPDATE de una columna LOB con PK de texto ligado por tipo (`NVARCHAR2`, `CHAR`, `NCHAR`) en Oracle 11 | a) documentarlo como limitación; b) quitar el tipo a esos binds de la PK en Oracle < 12 | **a)**: b) cambiaría la comparación (`CHAR` con relleno de blancos, juego de caracteres nacional) y podría no encontrar filas. Las PK `NUMBER`, `DATE` o `VARCHAR2` no tienen la limitación |

## 4. Estrategia de pruebas

- Unitarios sin BD (P3): SQL compilado.
- Integración (P4) en Oracle 23 (banco local) y Oracle 11 (`scripts/oracle11/run.sh` de la sesión de B-3, que lanza
  pytest en modo thick); se salta sin `UTIL_BBDD_TEST_ORACLE_URL`.
- Regresión: suites `bulk/` y `dump/`, integración de Oracle.

## Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| Cambiar el INSERT de Oracle para todos | Solo tablas con columnas LOB; el orden de las columnas de un INSERT no altera el resultado; integración en 23 y 11 |
| La copia de la tabla pierde algo (identidad, valores por defecto) | `Column._copy()` copia tipo, `Identity`, `server_default` y `autoincrement`; las tablas de `BulkCrud` son reflejadas |
| Estrategias que leen `stmt.table` (tuplas de Oracle) | Tablas con LOB no van por tuplas; los tipos de la copia son los mismos; test unitario |
| UPDATE con PK de texto en Oracle 11 | D-2 a): documentado |

## Riesgos técnicos

| Riesgo | Mitigación |
|---|---|
| `Column._copy()` es privado | Lo usa `Table.to_metadata()`; cubierto por los tests unitarios con la versión fijada de SQLAlchemy |
| Caché de sentencias compiladas | La copia se crea una vez por tabla y conjunto de columnas (igual que `insert(tabla)`) |

## Riesgos de seguridad

Ninguno: cambia el orden de columnas de sentencias parametrizadas; no hay datos del usuario en el SQL.

## Versión

Corrección compatible → PATCH; entra en la versión única **9.3.0** («Corregido»).

## Veredicto AUDIT_PLAN

GO, a falta de la aprobación del usuario y de D-1 y D-2.
