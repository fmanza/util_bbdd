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
| 4 | Unitarias del escritor | Además, una **prueba diferencial** v1 ↔ v2 (`test_writers.py::test_writer_matches_v1`; en R-3a se llamaba `test_writers_postgresql.py`) | La puerta solo tiene las sondas de R-0; la diferencial recorre los 104 tipos conocidos más desconocidos, con las variantes de atributos que da el extractor. Quitar la regla de `BFILE` la hace fallar y la puerta no lo ve |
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

## R-3b · SQL Server (2026-12-21)

### Qué se hizo

- `writers/sqlserver.py` y `writers/_messages_sqlserver.py`: 113 textos de Oracle, MariaDB y PostgreSQL.
- `V2_TARGETS = {"postgresql", "sqlserver"}`.
- `_common.py` gana dos piezas que se reutilizarán hacia MariaDB y Oracle:
  - `too_long`: comentario y aviso «supera el límite de …»;
  - `numeric_without_precision`: aviso C-4a del `NUMERIC` sin precisión de PostgreSQL.
- `source_base` de PostgreSQL usa el tipo entero, como su transformer (no corta en el `(`).
- La prueba diferencial pasa a ser genérica por destino (`test_writers.py`):
  - compara los 8 pares con escritor;
  - los orígenes Oracle y PostgreSQL se prueban con cada `number_fallback` o `numeric_fallback`;
  - las longitudes de las variantes respetan el máximo que puede declarar cada tipo origen (`CHAR` de Oracle hasta
    2000, de MariaDB hasta 255…);
  - incluye longitudes justo en el límite y justo por encima (4000/4001, 8000/8001).

### Reglas del escritor

- Por `TypeKind` con los límites de `TypeCapabilities`:
  - texto: `nvarchar_max` y `nchar_max` (4000);
  - binario y `BIT VARYING`: `varbinary_max` (8000);
  - por encima, `(MAX)` con comentario y aviso.
- Por nombre (`_BY_NAME`, 23):
  - `INTEGER`/`INT`/`SMALLINT`, `FLOAT`, `REAL`, `BFILE` y `DATE` de Oracle;
  - `REAL`, `BLOB`/`MEDIUMBLOB`, `ENUM` y `SET` de MariaDB;
  - red (`INET`, `CIDR`, `MACADDR`, `MACADDR8`) y geometría (7) de PostgreSQL.
- Ramas por familia donde v1 difiere por origen:
  - `DECIMAL`/`NUMERIC` conservan su nombre desde Oracle y MariaDB; desde PostgreSQL siempre `NUMERIC`, con escala 10
    por defecto y `numeric_fallback` sin precisión;
  - fecha y hora: `DATETIME2(p)` desde Oracle, `DATETIME2(6)`/`DATETIMEOFFSET(6)` desde PostgreSQL y `DATETIME2`
    desde MariaDB;
  - el aviso de longitud lleva el nombre original de la columna y el tipo en mayúsculas desde PostgreSQL.

### Hallazgo: distinción que la puerta no veía

`BLOB(65535)` y `VARBINARY(65535)` de MariaDB dan el mismo `CanonicalType` (binario de 65535). En v1:

- `BLOB` va a `VARBINARY(MAX)` sin aviso;
- `VARBINARY(65535)` va a `VARBINARY(MAX)` con el aviso de «supera el límite».

R-2 no la detectó porque ninguna sonda tiene un `VARBINARY` de 65535. Se resuelve por nombre. No cambia el tipo, solo
el aviso; no es una incoherencia que corregir.

### Verificación

- Mutación: `length >= limit` en lugar de `>` hace fallar la puerta en v2 (10 casos Oracle → SQL Server).
- Puerta G-1 a G-3 en v1 y v2 y las pruebas de `types` (335) en verde.
- Integración contra el banco con `UTIL_BBDD_TYPE_ENGINE=v2` (PostgreSQL y SQL Server ya en v2): 75 passed en 124 s.

## R-3c · MariaDB y MySQL (2026-12-21)

### Qué se hizo

- `writers/mariadb.py` y `writers/_messages_mariadb.py`: 105 textos de Oracle, SQL Server y PostgreSQL.
- Un solo escritor para los dos motores (`WRITERS["mariadb"]`; `caps.family` es `"mariadb"` también para MySQL).
- `V2_TARGETS = {"postgresql", "sqlserver", "mariadb", "mysql"}`. Entre MariaDB y MySQL sigue sin escritor: el tipo
  completo del origen pasa tal cual (`type_writer` devuelve `None`).
- La prueba diferencial compara 6 pares más (Oracle, SQL Server y PostgreSQL → MariaDB y → MySQL):
  - las factorías de v1 reciben ya las `WriterOptions`;
  - hacia MariaDB/MySQL se prueba también con `charset` latin1 (y `int_display_width=0`) y utf8mb3 (y 4);
  - las variantes de decimal añaden las precisiones frontera (2, 3, 4, 9 y 19).

### Reglas del escritor

- Límites de `TypeCapabilities`:
  - `CHAR` y `BINARY` hasta 255;
  - `VARCHAR` según el charset (16383 en utf8mb4);
  - `VARBINARY` hasta 65532;
  - `BIT` hasta 64.
  - Por encima, el tipo que cabe (`VARCHAR(n)`, `LONGTEXT`, `VARBINARY(n)`, `LONGBLOB`) con el aviso de v1 y sin
    comentario DDL.
- El texto nacional de Oracle (`NVARCHAR2`, `NCHAR`, `NCLOB`) va siempre en utf8mb4, con `CHARACTER SET` en el tipo y
  con el límite de utf8mb4. `CLOB` lleva el charset del planificador. El `NVARCHAR` de SQL Server usa el charset del
  planificador y no lleva `CHARACTER SET` en el tipo, como en v1.
- `int_display_width` solo se aplica desde Oracle (`INT` → `INT(w)`), como en v1.
- Por nombre (`_BY_NAME`, 19):
  - de Oracle: `INTEGER`/`INT`/`SMALLINT`, `REAL` → `FLOAT` (D-5), `BFILE`, y `LONG` → `LONGTEXT` sin charset (D-5);
  - de SQL Server: `DATETIMEOFFSET` → `VARCHAR(35)`;
  - de PostgreSQL: `OID` → `INT UNSIGNED`, red (4) y geometría (7).
- Fecha y hora: una sola regla para los tres orígenes. Sin zona, `DATETIME(p)` con `p = min(fsp, 6)` (6 si no se
  declara; `DATETIME` si es 0). Con zona, `DATETIME(6)`. Coincide con los literales de v1 (`DATETIME(3)`, `DATETIME`,
  `DATETIME(6)`) antes de `_apply_fractions`, y después en todos los casos.
- `MONEY` sale de la precisión y la escala del `CanonicalType` (19,4; 10,4 en `SMALLMONEY`), como hacia PostgreSQL.

### Incoherencia de v1 anotada (sin corregir)

`BIT VARYING(n)` de PostgreSQL va a `VARBINARY(ceil(n/8))` sin comprobar el límite de 65532: por encima de 524 256 bits
el DDL no es válido. v2 lo reproduce. Se corrige junto a las de D-5.

### Verificación

- Mutaciones:
  - `NUMBER(3)` → `TINYINT`: la detectan la puerta en v2 y, tras añadir las precisiones frontera, la diferencial (12);
  - `CHAR(255)` fuera del límite: falla la diferencial (28).
- Pruebas de `types`, puerta G-1 a G-3 en v1 y v2 y códigos de error: 511 passed.
- Integración contra el banco con `UTIL_BBDD_TYPE_ENGINE=v2` (PostgreSQL, SQL Server, MariaDB y MySQL ya en v2):
  75 passed en 111 s.
- Suite completa: 9108 passed, 836 skipped (`build/logs/r3c_pytest.txt`). ruff y mypy (426 ficheros) limpios.

## R-3d · Oracle (2026-12-21)

### Qué se hizo

- `writers/oracle.py` y `writers/_messages_oracle.py`: 113 textos de MariaDB, SQL Server y PostgreSQL.
- `V2_TARGETS` tiene ya los cinco destinos. Con `UTIL_BBDD_TYPE_ENGINE=v2`, todo plan entre motores distintos usa
  escritor; MariaDB ↔ MySQL sigue en v1 (copia el tipo completo).
- El escritor reproduce `OracleTextMixin` sin importarlo. Los límites salen de `TypeCapabilities`, que se construye
  con `oracle_max_string_size` y `oracle_length_semantics`:
  - `VARCHAR2`: 4000 o 32767;
  - `NVARCHAR2`: la mitad;
  - `RAW`: 2000 o 32767;
  - `CHAR`: 2000 y `NCHAR`: 1000.
- La prueba diferencial compara 4 pares más (MariaDB, MySQL, SQL Server y PostgreSQL → Oracle). Cada uno se prueba con
  `MAX_STRING_SIZE` 4000/32767 y semántica `CHAR`/`BYTE`. Las longitudes añaden las fronteras del aviso `INFO` de
  `VARCHAR2(n CHAR)`: 1000/1001 en `STANDARD` y 8191/8192 en `EXTENDED`.

### Reglas del escritor

- Hay dos formatos de aviso por longitud, los dos con código `ORACLE_LENGTH_EXCEEDED` y `proposals` para `EXTENDED`:
  - `_overflow`, el del mixin: «supera el límite de NVARCHAR2 en Oracle (2000)». Lo usan `CHAR`/`NCHAR`,
    `NVARCHAR2`, `BINARY` y `BIT VARYING`;
  - `_lob_overflow`, el de los transformers: «supera límite Oracle (4000)» y «supera límite VARCHAR2 Oracle (4000)»
    desde MariaDB. Lo usan el texto variable y `VARBINARY`.
- Los avisos de longitud llevan el nombre original de la columna (`original_name`), como en v1. El resto lleva el
  nombre de la columna.
- Ramas por familia donde v1 difiere por origen:
  - fecha y hora: desde MariaDB, `DATETIME` → `TIMESTAMP(n)` o `DATE` y `TIMESTAMP` sin zona; desde SQL Server y
    PostgreSQL, `TIMESTAMP(n)`; `TIMESTAMP WITH TIME ZONE` para `DATETIMEOFFSET` y la zona de PostgreSQL;
  - `CHAR` de MariaDB va a `CHAR(n)` sin comprobar el límite (cabe siempre);
  - `BIT` de MariaDB va a número o `RAW`; el de PostgreSQL, a la cadena de bits como texto;
  - `DECIMAL`/`NUMERIC` sin precisión desde PostgreSQL toman `numeric_fallback`.
- `ENUM`/`SET` de MariaDB van a `VARCHAR2(255)` también sin valores.
- Por nombre (`_BY_NAME`, 16):
  - de MariaDB: `REAL` (D-5) y `TINYBLOB`/`BLOB`/`MEDIUMBLOB` → `BLOB` (D-5);
  - de SQL Server: `SMALLDATETIME` → `DATE`, distinto de un `DATETIME2(0)`;
  - de PostgreSQL: red (4) y geometría (7).

### Verificación

- Mutaciones:
  - `proposals` con `<` en lugar de `<=`: falla la puerta en v2 y la diferencial (8);
  - `DATETIME` de MariaDB con fracciones 0 a `TIMESTAMP(0)`: fallan las dos (9);
  - aviso `INFO` de `VARCHAR2(n CHAR)` con `<`: no lo detectaba ninguna. Tras añadir 1000/1001 y 8191/8192 a las
    longitudes, falla la diferencial (6).
- Pruebas de `types`, puerta G-1 a G-3 en v1 y v2 y códigos de error: 532 passed. ruff y mypy (428 ficheros) limpios.
- Integración contra el banco con `UTIL_BBDD_TYPE_ENGINE=v2` (los cinco destinos en v2): 75 passed en 120 s.
- Suite completa: 9128 passed y 1 fallo, `test_warning_codes`. El test reconoce por nombre los `_warning(vista, code,
  …)` del transpilador, y el ayudante del escritor se llamaba igual. Renombrado a `_length_warning`; después,
  `tests/unit/migrate` da 2644 passed y la suite completa, 9129 passed y 836 skipped (`build/logs/r3d_pytest_2.txt`).
