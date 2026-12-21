# NOTAS — Contradicciones de tipos de R-0

## Ola 1 — DDL inválido o pérdida de datos

### S-0: límites medidos (`scripts/s0_limites.py`, `build/logs/r0c_s0_limites.txt`)

| Motor | Tipo | Límite | Error al pasarlo |
|---|---|---|---|
| MariaDB 11.4 / MySQL 8.4 | `CHAR`, `BINARY` | 255 | 1074 |
| MariaDB 11.4 / MySQL 8.4 | `VARCHAR` utf8mb4 / utf8mb3 / latin1 | 16383 / 21844 / 65532 = `(65535 - 3) // bytes por carácter` | 1074 |
| MariaDB 11.4 | `VARBINARY` | 65532 | 1074 |
| MariaDB 11.4 / MySQL 8.4 | Fila (suma de columnas) | 65535 bytes | 1118: hasta `VARCHAR(16383)` con una PK `INT` falla por la fila |
| SQL Server | `VARBINARY`, `CHAR` / `NCHAR`, `NVARCHAR` | 8000 / 4000 | 131 / 2717 |

El límite por fila no se comprueba (hace falta sumar la tabla entera); queda documentado en la guía.

### Implementado

- Nuevos módulos:
  - `migrate/transformers/_mariadb_limits.py`: `varchar_max(charset)`, `text_type`, `binary_type`.
  - `migrate/transformers/_sqlserver_limits.py`: `VARBINARY_MAX`, `NVARCHAR_MAX`, `too_long`.
- **MariaDB/MySQL como destino**:
  - Los tres transformers que tienen MariaDB/MySQL como destino reciben el `charset` del planificador (antes solo
    Oracle).
  - Aplican `text_type`/`binary_type` (C-9 y D-a).
  - Oracle: tipo desconocido → `LONGTEXT` (C-16).
- **SQL Server como destino**:
  - `RAW(n > 8000)` de Oracle, `VARBINARY(n > 8000)` de MariaDB y `BIT VARYING` de PostgreSQL de más de 8000 bytes
    pasan a `VARBINARY(MAX)`, con el mismo aviso (C-10).
  - `CHARACTER(n > 4000)` de PostgreSQL pasa a `NVARCHAR(MAX)` (D-b); `OID` pasa a `BIGINT` (D-c).
- **Fecha y rango**:
  - Oracle `NUMBER(1..2,0)` → SQL Server `SMALLINT` (C-5).
  - SQL Server `DATETIME` → MariaDB `DATETIME(3)` (C-6).
  - SQL Server `DATETIME2(n)` → Oracle `TIMESTAMP(n)` (C-7a).
- **D-d**: los dorados de integración `mariadb_migrate_ir.json` y `mysql_migrate_ir.json` pasan contra el banco. El
  aviso «de más» de R-0 venía de reproducirlos sin BD. Se cierra sin cambios.

### Diferencias con el plan

- **C-5 sin alternativa `TINYINT`**: hacía falta una clave nueva (`NUMBER(2,0)`), y `column_key` no genera claves para
  `NUMBER`. Queda `SMALLINT` por defecto, sin elección. No se quita nada de lo que existía.
- **C-10**: el aviso de `VARBINARY(MAX)` se añade también a MariaDB → SQL Server, que no lo tenía. Así los tres
  orígenes dicen lo mismo, y una columna `(MAX)` no se puede indexar.

### Hallazgo nuevo (fuera de la ola 1)

- `BIT(n > 64)` de PostgreSQL → MariaDB `BIT(n)`: MariaDB admite hasta 64, así que el DDL es inválido. No se ha medido
  en el banco. Hacia SQL Server pasa a `BIT` y pierde `n > 1`. Encaja en C-19 (bits), que el plan deja para R-1.

### Verificación

- Unitarios de `tests/unit/migrate`: 2125 passed, 2 skipped. Incluye `test_r0_ola1_limits.py` (nuevo, 31 tests) y 5
  ficheros con las expectativas antiguas actualizadas.
- Dorados:
  - `migrate_type_maps.json`: solo `OID`, `DATETIME` (SS → MariaDB) y el texto de `DATETIME2` (SS → Oracle).
  - `sqlserver_migrate_ir.json`: `DATETIME(3)`, `TIMESTAMP(7)` y `TIMESTAMP(3)`.
- Matriz regenerada (`matriz_sondas_ola1.csv` frente a `matriz_sondas_actual.csv`): 11 filas cambian, todas de IDs de
  la ola 1.
- Integración `tests/integration/test_migrate_types_e2e.py`: 13 passed con el arreglo. Sin él, fallan los 5 tests
  nuevos (C-5, C-6 + D-a, C-9 + D-a, C-10 + D-b + D-c, C-7a).
- ruff, mypy (406 ficheros) y `zensical build --strict`: limpios. Diagrama de capas: 405 ficheros, sin cambios de dibujo.

## Ola 2 — Avisos y mensajes coherentes entre pares

### Implementado

- **C-18**: `BaseTransformer._add_mapping_warning` sustituye el bloque «comentario DDL + aviso del mapa» de los 12
  transformers.
  - No añade el aviso del mapa si ya hay un `ORACLE_LENGTH_EXCEEDED` o un `WARNING` de tipo con el mismo
    `target_type`. Así sale un solo aviso por decisión.
  - Si el tipo final no es el del mapa, el mensaje pasa a «`<origen>(n)` mapeado a `<tipo final>`» y no se escribe
    el comentario DDL del mapa.
- **C-8**: `_sqlserver_limits.mark_max` da el mismo `WARNING` y comentario al `(MAX)` por longitud desde Oracle y
  MariaDB. PostgreSQL usa `_too_long` con el mismo texto.
  - No avisa si el mapa ya lleva el tipo a `(MAX)` (`TEXT`, `BLOB`, `CLOB`, `JSON`), aunque el catálogo les dé
    longitud. El dorado de MariaDB lo destapó; hay test (`test_lob_to_max_is_not_an_overflow`).
- **C-4a**: `BaseTransformer._numeric_without_precision` avisa (`WARNING`) del `NUMERIC` sin precisión de PostgreSQL
  hacia los tres destinos, con el `numeric_fallback` o sin él. Solo `NUMBER` (Oracle, `numeric_fallback="NUMERIC"`) no
  avisa.
- **C-11a**: `BOOLEAN` de PostgreSQL → Oracle pasa a `INFO`, sin comentario DDL, y la propuesta dice `CHAR(1) -- '1'/'0'`.
- **C-13**: `XMLTYPE` → `XML` (SQL Server y PostgreSQL) pasa a `INFO`, sin comentario. Hacia MariaDB se quita la
  propuesta `JSON` (no es alternativa de `type_choices`).
- **C-20**: `JSON` (antes `INFO`) y `JSONB` de PostgreSQL → MariaDB, los dos `WARNING` con la propuesta `JSON` nativo.
- **C-21**: `DOUBLE PRECISION` de PostgreSQL → SQL Server pasa a `FLOAT(53)` sin aviso.
- **C-22**: solo documentación (guía § 4, tabla de códigos). `target_type` es el tipo emitido y `proposals[0]` el por
  defecto del catálogo de elecciones.

### Diferencias con el plan

- **C-22 sin cambio de código**: cambiar el orden o el primer elemento de `proposals` rompe el `choiceForProposals` de
  la web, que reconoce la elección comparando `proposals` con `[default, ...alternatives]`.
- **C-4a solo para PostgreSQL**: el `DECIMAL` sin precisión de MariaDB, SQL Server u Oracle no llega nunca al
  transformer, porque el catálogo siempre da precisión. Se documenta y no se programa.

### Verificación

- Unitarios de `tests/unit/migrate`: 2157 passed, 2 skipped.
  - Incluye `test_r0_ola2_warnings.py` (nuevo, 32 tests).
  - Hay 3 ficheros con las expectativas antiguas actualizadas.
- Dorados:
  - `migrate_type_maps.json`: solo las entradas de C-11a, C-13, C-20 y C-21.
  - IR (`build/logs/r0c_ola2_ir_diff.txt`): comentarios de `JSONB` y `BOOLEAN`, `FLOAT(53)`, el aviso nuevo de `n`
    (`NUMERIC` sin precisión) y el comentario de `VARBINARY(MAX)` → `BLOB`.
- Matriz regenerada (`matriz_sondas_ola2.csv` frente a `matriz_sondas_ola1.csv`): 20 filas cambian, todas de IDs de
  la ola 2.
  - Incluye 2 filas de C-18 sin comentario DDL: `VARBINARY(MAX)` → `BLOB` y `BIT(1)` → `NUMBER(1,0)` hacia Oracle.
    Mantienen el aviso.

## Ola 3 — Decisiones de diseño

### Implementado

- **C-7b**: `BaseTransformer._apply_fractions`, en `transform()`, después de transformar cada tabla.
  - Lleva la `fractional_precision` del origen al tipo destino de fecha y hora, acotada al máximo de la familia:
    Oracle 9, SQL Server 7, PostgreSQL y MariaDB 6. Ejemplos: `DATETIME2`, `TIMESTAMPTZ`,
    `TIMESTAMP(n) WITH TIME ZONE`.
  - Solo actúa con origen de fecha y hora (el tipo base contiene `TIME`) con precisión conocida.
  - `_TARGET_FAMILY` (ClassVar) en los 12 transformers entre familias. En MariaDB ↔ MySQL no se toca.
  - En MariaDB/MySQL el 0 no se escribe (`DATETIME`); en el resto sí (`DATETIME2(0)`, `TIMESTAMP(0)`), porque su valor
    por defecto es 6 o 7.
  - Los avisos con el tipo anterior pasan a llevar el nuevo.
- **C-2**: Oracle `TIMESTAMP WITH LOCAL TIME ZONE` → PostgreSQL pasa a `TIMESTAMPTZ` (`INFO`). Elección nueva hacia
  los tres destinos: `TIMESTAMP` (PG), `DATETIMEOFFSET` (SS) y `TIMESTAMP` (MariaDB).
- **C-11b**: `TINYINT(1)` de MariaDB → Oracle añade `CHAR(1)` (`bool_to_char`).
- **C-12**:
  - `UUID` de MariaDB → Oracle tiene la elección `RAW(16)` (`uuid_to_bytes`).
  - Los mapas de MariaDB y de SQL Server llevan `proposals` `CHAR(36)|RAW(16)`, como el de PostgreSQL.
  - `bulk/normalize.py`: el texto UUID canónico va como 16 bytes en destino binario. Lo necesitan el `UUID` de
    MariaDB y el `UNIQUEIDENTIFIER` de pyodbc y mssql-python. La vía binaria se usa también con la dtype `string`.
- **C-14**: el `CLOB` de Oracle → MariaDB usa `self._charset`; `NCLOB`, `NVARCHAR2` y `NCHAR` siguen en `utf8mb4`.
- **C-17**:
  - `column_key` da `CHARACTER VARYING(MAX)` para el `CHARACTER VARYING` sin longitud. Tiene elección como `TEXT`
    hacia Oracle y SQL Server.
  - SQL Server `NVARCHAR(MAX)` y `NTEXT` → Oracle pasan a `NCLOB`, con `CLOB` como alternativa.
- **Compatibilidad de `type_choices`**:
  - `tests/fixtures/migrate_type_choices_9_2_1.json` es el catálogo de la etiqueta `v9.2.1`.
  - `test_type_choices_compat.py` comprueba que todas sus claves siguen y que todos sus tipos (default y
    alternativas) se siguen admitiendo.
- **No se tocan** (D-1): C-15 (`int_display_width`), C-19 (bits, para R-1) y C-4b (`number_fallback` por defecto).

### Diferencias con el plan

- **C-2 hacia MariaDB**: el plan decía `TIMESTAMP` por defecto. Queda `DATETIME(n)` por defecto y `TIMESTAMP` como
  alternativa, porque el `TIMESTAMP` de MariaDB/MySQL solo admite 1970–2038. Un valor fuera de ese rango se perdería.
- **C-14**: el plan decía «`charset` del planificador» para la cláusula. Se aplica al `CLOB`. Los tipos nacionales
  siguen en `utf8mb4`: con `charset="latin1"` perderían caracteres.
- **C-12 necesitó un cambio en `bulk`**: sin él, la elección `RAW(16)` del `UUID` de MariaDB fallaba al cargar
  (ORA-12899, 36 > 16). Es un cambio de comportamiento acotado: solo afecta al texto con forma exacta de UUID en
  columna binaria, que antes se guardaba como 36 bytes UTF-8 o fallaba.
- **Matriz**: `gen_matriz.py` (R-0) llama a `_transform_column` y no ve C-7b.
  `scripts/gen_matriz_con_fracciones.py` lo envuelve sin tocarlo.

### Verificación

- Unitarios de `tests/unit/migrate`:
  - nuevos `test_r0_ola3_design.py` (36) y `test_type_choices_compat.py` (12 pares);
  - 5 ficheros con expectativas actualizadas.
- `tests/unit/bulk`: 2 tests nuevos de UUID en texto.
- Dorados:
  - `migrate_type_maps.json`: UUID, `NTEXT`, `TIMESTAMP WITH LOCAL TIME ZONE` y textos de `DATETIME`;
  - IR (`build/logs/r0c_ola3_ir_diff.txt`): fracciones, `TIMESTAMPTZ`, `NCLOB` y los avisos
    `TYPE_CHOICE_AVAILABLE` nuevos.
- Matriz (`matriz_sondas_ola3.csv` frente a `matriz_sondas_ola2.csv`): 28 filas, todas de C-2, C-7b, C-11b, C-12 y
  C-17.
- Integración:
  - `test_migrate_types_e2e.py`: 17 passed. Sin el arreglo fallan los 4 nuevos (C-2 + C-7b, C-7b ×2, C-17).
  - `test_dump_type_fidelity.py`: 51 passed, con 4 casos nuevos. Sin el arreglo falla `mdb-uuid-raw16-ora`.
