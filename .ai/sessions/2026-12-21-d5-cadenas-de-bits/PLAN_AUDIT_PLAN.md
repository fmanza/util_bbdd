# D-5: cadenas de bits en la migración DDL y el volcado

Tipo de commit: `fix(migrate)` y `fix(dump)`. Va en 9.3.0, con entradas en `### Corregido`.

D-5 nació como «`BIT(n > 1)` → `BIT` de SQL Server pierde los bits». La sonda contra el banco muestra que es más
amplio. Hoy fallan **nueve volcados con cadenas de bits**, y en ocho de ellos el DDL del plan es válido. Este plan
corrige el tipo destino y la conversión de valores con una regla común: **una cadena de bits sin tipo nativo en el
destino va como texto `'0'`/`'1'`**. Es lo que ya hacen PostgreSQL → Oracle y PostgreSQL `BIT(n > 64)` → MariaDB/MySQL
(C-19 de R-0).

## PLAN

### Hechos comprobados (banco, 2026-12-21)

Sonda: `scripts/sonda_bits.py`. Usa el test de fidelidad de volcado, con tablas `zzfid_*` creadas y borradas en cada
caso; el valor de prueba es `000000000101` (12 bits).

| Par (origen → destino del plan de hoy) | Volcado hoy | Causa |
|---|---|---|
| MariaDB/MySQL `BIT(1)` → SQL Server `BIT` | **falla**: `Not a boolean value: '\x01'` | MariaDB `BIT(1)` llega como `bytes`; el `Boolean` de SQLAlchemy solo acepta booleanos |
| PostgreSQL `BIT(1)` → SQL Server `BIT` | **falla**: `Not a boolean value: '1'` | psycopg da la cadena `'1'` |
| MariaDB/MySQL `BIT(12)` → SQL Server `BIT` | **falla** (y el tipo pierde 11 bits) | Llega `'000000000101'` (proyección `LPAD(BIN(x), n, '0')`) |
| PostgreSQL `BIT(12)` → SQL Server `BIT` | **falla** (y el tipo pierde 11 bits) | Igual |
| MariaDB/MySQL `BIT(1)` → Oracle `NUMBER(1,0)` | **falla**: ORA-01722 | Llegan los `bytes` `\x01` |
| MariaDB/MySQL `BIT(1)` → PostgreSQL `BIT(1)` | **falla**: `"\x01" is not a valid binary digit` | Igual |
| MariaDB/MySQL `BIT(12)` → Oracle `RAW(2)` | **falla**: ORA-12899 (12 > 2) | El texto `'0101…'` se guarda como sus 12 caracteres, no como 2 bytes |
| PostgreSQL `BIT VARYING(12)` → SQL Server `VARBINARY(2)` | **falla**: error 2628 (truncado) | Igual |
| PostgreSQL `BIT VARYING(12)` → MariaDB/MySQL `VARBINARY(2)` | **falla**: error 1406 | Igual |
| MariaDB `BIT(12)` → PostgreSQL `BIT(12)`; PostgreSQL `BIT(n)` → Oracle `CHAR(n)`, → MariaDB `BIT(n)`; PostgreSQL `BIT VARYING` → Oracle `VARCHAR2(n)` | correcto | Texto `'0'`/`'1'` o tipo nativo |
| SQL Server `BIT` → PostgreSQL `BOOLEAN`, → MariaDB `TINYINT(1)`, → Oracle `NUMBER(1,0)` | correcto | — |
| Candidatas hacia SQL Server: `VARCHAR(12)` desde MariaDB y desde PostgreSQL | **correcto sin tocar el volcado** | Texto `'0'`/`'1'` |
| Candidatas hacia SQL Server: `BINARY(2)` desde MariaDB y desde PostgreSQL | falla (2628) | Necesitaría convertir bits → bytes en el volcado |

Otros hechos:

- El aviso de MariaDB `BIT` → SQL Server `BIT` («revisar si n > 1») sale también con `BIT(1)`, donde `BIT` es exacto.
- `type_choices` no tiene claves de `BIT` desde MariaDB/MySQL ni desde PostgreSQL hacia SQL Server, Oracle o
  MariaDB. Este plan no la toca.
- El volcado proyecta MariaDB `BIT(n)` como texto solo con `n > 1` (`dump/_value_policies.projection`). `BulkCrud`
  convierte la cadena de bits a entero solo cuando el destino es `BIT(n)` de MariaDB/MySQL (`column_targets` →
  `"bits"`).

### Correcciones

**G-1 · DDL (`fix(migrate)`, en v1 y v2; D-1, D-2).** Cadena de bits sin tipo nativo en el destino → texto `'0'`/`'1'`:

| Origen | Destino | Hoy | Corregido |
|---|---|---|---|
| MariaDB/MySQL y PostgreSQL `BIT(n > 1)` | SQL Server | `BIT` (pierde bits) | `CHAR(n)`; con más de 8000, `VARCHAR(MAX)` con el aviso de longitud |
| MariaDB/MySQL y PostgreSQL `BIT(1)` | SQL Server | `BIT` con aviso `WARNING` | `BIT` **sin aviso** (exacto) |
| MariaDB/MySQL `BIT(n > 1)` | Oracle | `RAW(ceil(n/8))` | `CHAR(n)`, como PostgreSQL `BIT(n)` → Oracle |
| PostgreSQL `BIT VARYING(n)` | SQL Server | `VARBINARY(ceil(n/8))` | `VARCHAR(n)`; con más de 8000, `VARCHAR(MAX)` con aviso |
| PostgreSQL `BIT VARYING(n)` | MariaDB/MySQL | `VARBINARY(ceil(n/8))`; `LONGBLOB` desde F-4 | `VARCHAR(n)` con el límite de texto de `text_type` (por encima, `LONGTEXT` con aviso), como `BIT(n > 64)` |

Sin cambios: MariaDB ↔ PostgreSQL `BIT(n)` (nativo en los dos), PostgreSQL `BIT(n ≤ 64)` → MariaDB `BIT(n)`, PostgreSQL →
Oracle y los `BIT(1)` hacia Oracle (`NUMBER(1,0)` desde MariaDB y `CHAR(1)` desde PostgreSQL; ver D-6).

Se toca:

- **v1**:
  - transformers `mariadb_to_sqlserver.py`, `postgresql_to_sqlserver.py`, `mariadb_to_oracle.py`
    (`_resolve_bit_type`) y `postgresql_to_mariadb.py`;
  - las entradas `BIT` y `BIT VARYING` de sus mapas `_compat/type_map_*`.
- **v2**: `_bits` de `writers/sqlserver.py`, `writers/oracle.py` y `writers/mariadb.py`, y sus `_messages_*`.
- **Fixtures**: se regeneran con v2 (D-1 de R-4) y v1 tiene que dar lo mismo:
  - `probes.json`;
  - `migrate_type_maps.json`;
  - los dorados de IR que tengan bits, si los hay.

**G-2 · Volcado (`fix(dump)`; D-3, D-4, D-5).** Todos los orígenes entregan la cadena de bits como texto, y el volcado
la adapta según la columna destino:

- MariaDB/MySQL `BIT(1)` también se proyecta como texto (`LPAD(BIN(x), 1, '0')`), igual que `n > 1`. Así los tres
  orígenes dan siempre `'0'`/`'1'`.
- Hay un paso nuevo en `build_chunk_policy`. Se aplica solo si la columna **origen** es una cadena de bits (PostgreSQL
  `BIT`/`BIT VARYING`, MariaDB/MySQL `BIT`) y depende de la columna **destino**:
  - `Boolean` (SQL Server `BIT`, PostgreSQL `BOOLEAN`): `'0'`/`'1'` → `False`/`True`;
  - entero o numérico (Oracle `NUMBER(1,0)`, `TINYINT`…): cadena de bits → entero;
  - cualquier otro destino, sin cambios. Eso cubre el texto, el `BIT(n)` nativo de PostgreSQL y el de MariaDB/MySQL,
    que ya convierte `BulkCrud`.
- Un valor que no se puede convertir sin perder información se deja como está y el driver da el error. Es el caso de
  `'0101'` hacia un `Boolean` elegido con `column_overrides`.

`BulkCrud` no cambia: la conversión depende del tipo del origen, que solo conoce el volcado.

### Pruebas

| Prueba | Qué comprueba |
|---|---|
| Unitarias `migrate` (v1 y v2, como `test_fix_v1_tipos.py`) | Cada fila de G-1, con los límites: `BIT(1)`, `BIT(2)`, `BIT(64)`; PostgreSQL `BIT(8000)`/`BIT(8001)` y `BIT VARYING(8000)`/`(8001)` hacia SQL Server; `BIT VARYING` en el límite de `VARCHAR` de MariaDB con `utf8mb4` y `latin1` |
| Unitarias `dump` | La proyección de MariaDB `BIT(1)`. El paso de bits con destino `Boolean`, numérico, texto y binario, con un origen que no es de bits (no cambia nada) y con valores no convertibles |
| Fidelidad de volcado (banco) | Los nueve casos de la tabla, con el tipo nuevo del plan, valor a valor. Más `BIT(1)` con `0` y con `NULL` hacia SQL Server |
| Puerta | Fixtures regeneradas con v2; v1 tiene que dar lo mismo; el diff se revisa por caso (`gatediff.py`) |

### Rutas afectadas

| Ruta | Cambio |
|---|---|
| `src/util_bbdd/migrate/transformers/{mariadb_to_sqlserver,postgresql_to_sqlserver,mariadb_to_oracle,postgresql_to_mariadb}.py` | G-1 (v1) |
| `src/util_bbdd/migrate/_compat/type_map_{mariadb_to_sqlserver,postgresql_to_sqlserver,mariadb_to_oracle,postgresql_to_mariadb}.py` | Entradas `BIT` y `BIT VARYING` |
| `src/util_bbdd/migrate/_types/writers/{sqlserver,oracle,mariadb}.py`, `_messages_*.py` | G-1 (v2) |
| `src/util_bbdd/dump/_value_policies.py` | G-2: proyección de `BIT(1)` y el paso de bits |
| `tests/unit/migrate/…`, `tests/unit/dump/…`, `tests/integration/test_dump_type_fidelity.py` | Pruebas nuevas y ajustadas |
| `tests/fixtures/migrate_gate/*.json`, `tests/fixtures/migrate_type_maps.json` | Regeneradas |
| `CHANGELOG.md` | `### Corregido`. La entrada de F-4 (`BIT VARYING` → `LONGBLOB`) se reescribe, porque G-1 la sustituye antes de publicarse |
| `docs/guides/ddl_migration_guide.md`, `docs/guides/dump_guide.md` | Representación de las cadenas de bits por destino y cómo las copia el volcado |

### Riesgos de regresión

- **Cambia el DDL de cinco casos ya publicados**:
  - MariaDB/PostgreSQL `BIT(n > 1)` → SQL Server;
  - MariaDB `BIT(n > 1)` → Oracle;
  - PostgreSQL `BIT VARYING` → SQL Server y → MariaDB/MySQL.

  Mitigación: con el DDL de hoy, **el volcado de esos casos falla siempre** (sonda), así que nadie puede tener datos
  migrados con ellos. Quien solo usara el DDL verá otro tipo, y se explica en el CHANGELOG.
- **Tamaño**: el texto ocupa `n` bytes en lugar de `n/8`. Es aceptable para las longitudes habituales (MariaDB ≤ 64
  bits). Para cadenas muy largas hay aviso de longitud y `VARCHAR(MAX)`/`LONGTEXT`.
- **Paso nuevo del volcado**: solo actúa con origen de bits, así que el resto de columnas no cambia. Las pruebas
  unitarias lo comprueban con un origen que no es de bits.
- **F-4 se reescribe** (`LONGBLOB` → `LONGTEXT`) antes de publicarse: se revisa su prueba de integración.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Representación de una cadena de bits sin tipo nativo en el destino | a) texto `'0'`/`'1'` en todos los destinos: `CHAR(n)` para `BIT`, `VARCHAR(n)` para `BIT VARYING` (como PostgreSQL → Oracle y `BIT(n > 64)` → MariaDB); b) binario: `BINARY`/`VARBINARY(ceil(n/8))` y `RAW`, con conversión bits → bytes en el volcado, y PostgreSQL → Oracle también a `RAW` (pierde `n` si no es múltiplo de 8); c) mínimo: solo `BIT(n > 1)` → SQL Server `CHAR(n)`, y arreglar en el volcado los binarios de hoy | **a)**: es exacta (conserva `n` y los ceros a la izquierda), es legible, ya es la regla en dos pares y el volcado funciona sin convertir bytes. c) deja C-19 a medias |
| D-2 | `BIT(1)` → SQL Server `BIT` | a) sin aviso, porque es exacto; b) mantener el aviso de hoy | **a)**: el aviso habla de `n > 1`, que ahora va a `CHAR(n)` |
| D-3 | Dónde se convierten los valores | a) en el volcado, por columna origen y destino (`ChunkPolicy`); b) en `BulkCrud`, solo por el destino (`column_targets`) | **a)**: solo el volcado sabe que el origen es una cadena de bits. En b) un `'0101'` que un usuario inserte con `BulkCrud` en un `BIT` o un `NUMBER` cambiaría de significado |
| D-4 | Lectura de MariaDB/MySQL `BIT(1)` en el volcado | a) proyectarlo como texto, igual que `n > 1`; b) convertir los `bytes` en el paso nuevo | **a)**: una sola representación de entrada para los tres orígenes |
| D-5 | Valor de bits que no cabe en el destino (p. ej. `'0101'` hacia un `Boolean` puesto con `column_overrides`) | a) dejarlo como está: el driver falla y el informe del volcado lo muestra; b) convertirlo con pérdida (≠ 0 → `True`) | **a)**: nunca se pierden bits en silencio |
| D-6 | `BIT(1)` hacia Oracle: `NUMBER(1,0)` desde MariaDB y `CHAR(1)` desde PostgreSQL | a) no se toca en esta sesión (los dos volcados funcionarán; la diferencia es de diseño, no un fallo); b) unificarlo ahora | **a)**: cambiar un tipo que funciona necesita su propia decisión. Queda anotado como pendiente de C-19 |
| D-7 | Commits | a) dos: `fix(migrate)` (G-1, v1 y v2, fixtures) y `fix(dump)` (G-2 y la fidelidad de volcado), más `docs(ai)`; b) uno | **a)**: cada uno se entiende y se revierte por separado. G-2 sirve también con el DDL de hoy para los `BIT(1)` |

### Cumplimiento

- **v1 = v2 estricto hasta R-5** (D-2 de R-4): G-1 cambia los dos caminos en el mismo commit, y la puerta con v1 lo
  confirma.
- **`type_choices`**: no cambian claves, alternativas, códigos ni el orden de `proposals`.
- **Avisos**: no hay códigos nuevos. Cambian los textos de los avisos de bits que dependen del tipo, y desaparece el
  aviso de `BIT(1)` → SQL Server. Los de longitud reutilizan los de hoy (`too_long`, `text_type`).
- **API pública**: sin cambios de firma. Cambia el DDL generado en cinco casos y el volcado deja de fallar en nueve.
  Todo va como corrección en el CHANGELOG.
- **SOLID**: la regla de representación queda en cada escritor y transformer del par, y la conversión de valores en la
  política del volcado, que es quien conoce origen y destino. `BulkCrud` no cambia.

### Verificaciones previstas (por commit)

- ruff, ruff format, mypy completo y la suite completa.
- La puerta con v2 (regenera) y con v1, con el diff de fixtures revisado por caso.
- Banco con v2 y con `UTIL_BBDD_TYPE_ENGINE=v1`: todas las pruebas de integración de `migrate` y la fidelidad de
  volcado, con los casos nuevos.
- `zensical build --strict`.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-7.
