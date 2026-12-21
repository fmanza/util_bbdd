# R-3 de TY-11 · Notas de implementación

## R-3a · PostgreSQL (2026-12-21)

D-1 a D-5 aprobados con las recomendaciones.

### Qué se hizo

- **Infraestructura**:
  - `migrate/_types/engine.py`: `type_engine()`, `V2_TARGETS` y `TypeWriter` (lector + escritor con capacidades y
    opciones resueltas);
  - `migrate/_types/writers/`: `ColumnType`, `WriterOptions`, `_common.py` (reglas de v1 alrededor de los textos:
    un aviso por decisión, mensaje recalculado, desconocido, omitida) y `Writer`;
  - enganche `_column_for` en `_base_transformer.py`;
  - el planificador lee el interruptor en `__init__` y pasa el escritor en `_build_plan`.
- **Escritor hacia PostgreSQL**: `writers/postgresql.py` y `writers/_messages_postgresql.py`, con 104 textos generados
  por `scripts/gen_messages.py` (Oracle, MariaDB y SQL Server).
- `V2_TARGETS = {"postgresql"}`.

### Desviaciones del plan

| # | Plan | Hecho | Motivo |
|---|---|---|---|
| 1 | Enganche solo en `_base_transformer.py` | También una línea en `oracle_to_{postgresql,mariadb,sqlserver}.py` | Los tres redefinen `_transform_table` entero y no pasan por el del transformer base. Con v1 llaman a lo mismo |
| 2 | Lectores de R-2 sin cambios | Oracle lee `INT`, `SMALLINT`, `NUMERIC`, `DECIMAL`, `REAL` y `DOUBLE PRECISION` (alias ANSI, antes `UNKNOWN`). MariaDB lee `BOOL`/`BOOLEAN` por nombre como booleano (antes entero) | v1 los conoce por nombre en todos sus mapas. Ninguno llega del catálogo (Oracle da `NUMBER`/`FLOAT`, MariaDB `TINYINT`), por eso no había sonda |
| 3 | G-4 (`type_choices`) también en v2 | Solo en v1 | `type_choices` es catálogo: no pasa por los transformers ni por el escritor. Ejecutarlo en v2 no prueba nada |
| 4 | Unitarias del escritor | Además, una **prueba diferencial** v1 ↔ v2 (`test_writers_postgresql.py::test_writer_matches_v1`) | La puerta solo tiene las sondas de R-0; la diferencial recorre los 104 tipos conocidos más desconocidos, con las variantes de atributos que da el extractor. Quitar la regla de `BFILE` la hace fallar y la puerta no lo ve |
| 5 | Error claro con un valor no válido | `ValueError` desde `engine.py` al crear el planificador | Interruptor privado: sin código de error público. Añadido a `ALLOWED_BUILTIN_RAISES` |

### Equivalencia: qué cubre

- Se exige v1 = v2 sobre **IR que producen los extractores** (sondas, gemelas, dorados y la diferencial).
- No se exige con combinaciones que ningún extractor da: `TEXT` de MariaDB con 40 caracteres, `FLOAT` de SQL Server con
  precisión 5, `MONEY` con precisión 20 o un `TIMESTAMP(3)` de Oracle con escala 2. v1 usa el atributo crudo y v2 el
  `CanonicalType`.
- Las variantes de la diferencial salen de los dorados de IR:
  - `TIMESTAMP(n)` de Oracle con `scale = fractional_precision = n`;
  - `MONEY` 19,4 y `SMALLMONEY` 10,4;
  - `FLOAT` de SQL Server con precisión 53 (`float(n ≤ 24)` llega como `real`);
  - familia `TEXT`/`BLOB` de MariaDB con su máximo.

### Reglas por nombre del escritor (`_BY_NAME`, 11)

- Distinciones de `SOURCE_DISTINCTIONS` (R-2):
  - `INTEGER` de Oracle;
  - `DATE` de Oracle;
  - `DATETIME2` de SQL Server;
  - `POINT`/`POLYGON` de MariaDB.
- Sin sonda en la puerta (cubiertas por la diferencial):
  - `INT`/`SMALLINT` de Oracle;
  - `BFILE`.
- **Incoherencia de v1 nueva** (D-5, para el `fix` aparte): `REAL` de Oracle (`FLOAT(63)`) y de MariaDB (alias de
  `DOUBLE`) va a `REAL` de 4 bytes. Lo mismo hacia SQL Server (`REAL`), MariaDB (`FLOAT`) y Oracle (`BINARY_FLOAT`).

### Verificación

- Mutación: `_INTEGER[1] = "INTEGER"` hace fallar la puerta en v2 (33 casos de MariaDB, MySQL y SQL Server → PostgreSQL)
  y v1 sigue verde.
- Puerta G-1 a G-3 en v1 y v2: 46 tests en unos 4,5 s.
- Integración contra el banco con `UTIL_BBDD_TYPE_ENGINE=v2`:
  - `test_migrate_ir_types.py`, `test_migrate_types_e2e.py` y `test_dump_type_fidelity.py`;
  - 75 passed en 156 s.
