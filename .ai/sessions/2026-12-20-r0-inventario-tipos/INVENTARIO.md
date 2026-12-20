# R-0 · Inventario de tipos para TY-11 (solo lectura)

Etapa R-0 del refactor TY-11 (`.ai/sessions/2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3). No cambia `src/`
ni `tests/`. Base: `develop` en `c1271a95`. Rutas relativas a `src/util_bbdd/migrate/` salvo que se indique otra.

Artefactos de apoyo (en esta carpeta):

- `scripts_r0/gen_matriz.py` → `MATRIZ.md` (matriz completa) y `matriz_sondas.csv` (375 filas).
- `scripts_r0/reproduce_ir_ddl.py`: prototipo offline de la puerta (reproduce el DDL dorado de los IR sin BD).

Decisión de partida (D-3, aprobada): v2 reproduce las contradicciones tal cual; cada una se corrige después con su
`fix:`. Excepción que se propone decidir en § 6 (C-1 y C-3).

## 1. Fuentes: quién decide el tipo destino y en qué orden

### 1.1 El dorado `tests/fixtures/migrate_type_maps.json`

- Lo genera y verifica `tests/unit/migrate/test_type_maps_reference.py:23-38`: recorre los módulos
  `_compat/type_map_*`, toma cada `dict` cuyos valores son dataclasses y guarda los campos en el orden de
  `dataclasses.fields`. No hay generador aparte: si el test falla tras un cambio intencionado, se reescribe a mano
  (docstring, líneas 1-5).
- Clave: `type_map_<origen>_to_<destino>.<NOMBRE_DEL_DICT>` → `{CLAVE_ORIGEN: [...]}` (12 mapas; 32 a 41 entradas).
- Posiciones (campos de `TypeMapping`, `_compat/_type_mapping.py:16-38`):

| Pos. | Campo | Significado |
|---|---|---|
| 0 | `source_base` | Tipo origen sin parámetros, en mayúsculas |
| 1 | `target_type` | Tipo destino **base**; longitud, precisión y escala las pone el transformer. `""` = columna omitida (`ROWID`) |
| 2 | `warning_msg` | Mensaje del aviso `TYPE` (`None`: sin aviso) |
| 3 | `proposals` | Alternativas **en texto** para el aviso (no son las de `type_overrides`) |
| 4 | `requires_ddl_comment` | Si el DDL lleva `ddl_comment` junto a la columna |
| 5 | `ddl_comment` | Comentario DDL |
| 6 | `severity` | `INFO` / `WARNING` / `ERROR` del aviso |

- El dorado solo protege el **contenido de los mapas**, no el tipo final: no ve la lógica de longitudes de los
  transformers, `number_fallback`, `type_choices` ni las entradas que nunca se consultan (§ 1.3).

### 1.2 Cadena de decisión de una columna (`MigrationPlanner._build_plan`, `planner.py:623-700`)

| Paso | Qué decide | Dónde |
|---|---|---|
| 0 | Transformer del par y sus opciones (`number_fallback`, `numeric_fallback`, `charset`, `int_display_width`) | `planner.py:423-546` |
| 1 | Texto hacia Oracle: `oracle_length_semantics` y `oracle_max_string_size` | `planner.py:633-636` → `transformers/_oracle_strings.py:74-80` |
| 2 | `DEFAULT` normalizado (no afecta al tipo) | `planner.py:638-640` |
| 3 | `transformer.transform()` → `_transform_column` por columna | `transformers/_base_transformer.py:121-147` |
| 3a | Origen Oracle: `NUMBER` se resuelve **antes** del mapa con `resolve_number_type*` | `transformers/oracle_to_mariadb.py:139-174`, `oracle_to_postgresql.py:125`, `oracle_to_sqlserver.py:125-164` |
| 3b | Búsqueda en el mapa por `source_type.split("(")[0]` (Oracle, MariaDB, SQL Server) o `source_type` entero (PostgreSQL); sin entrada → tipo de reserva | p. ej. `oracle_to_mariadb.py:137,176-192`; `postgresql_to_oracle.py:62-79` |
| 3c | Parámetros dinámicos: longitud, precisión, fracciones, límites del destino (`_resolve_*`/`_build_target_type`) | p. ej. `mariadb_to_oracle.py:118-146`, `oracle_to_sqlserver.py:227-258` |
| 3d | `UNSIGNED` de MariaDB → tipo más ancho | `_compat/unsigned_ints.py:10-21`; `mariadb_to_oracle.py:82-95` (ídem PG/SS) |
| 3e | Comentario DDL y aviso del mapa (pisa el comentario de 3c si el mapa también lo tiene) | p. ej. `mariadb_to_oracle.py:99-114` |
| 4 | Post-transformación de tabla: PK `NUMBER` sin precisión → `BIGINT`, `AUTO_INCREMENT`/`IDENTITY`/`SERIAL`, `NEXTVAL` | `oracle_to_mariadb.py:276-353`, `oracle_to_sqlserver.py:260-336`, `oracle_to_postgresql.py:249-` |
| 5 | `column_overrides` > `type_overrides` (sustituyen tipo, comentario y avisos `TYPE` por `TYPE_OVERRIDDEN`) y aviso `TYPE_CHOICE_AVAILABLE` | `planner.py:702-802`; catálogo `_compat/type_choices.py:291-530`; `choice_for` `:747-772`; `column_key` `:721-733` |
| 6 | FK con el tipo de la columna referenciada (G28) | `planner.py:649` → `transformers/_fk_types.py` |
| 7 | Emisión: el emitter escribe `target_type` tal cual | `emitters/*.py` (no reinterpreta tipos; verificado con `grep fractional_precision`: solo lo usa `mariadb_to_oracle.py:142`) |

### 1.3 Entradas de mapa que nunca se alcanzan (verificado con los IR dorados)

El extractor de Oracle da `source_type` con parámetros en medio (`TIMESTAMP(6) WITH TIME ZONE`,
`INTERVAL DAY(2) TO SECOND(6)`; `tests/fixtures/metadata_golden/oracle_migrate_ir.json`). `split("(")[0]` deja
`TIMESTAMP` e `INTERVAL DAY`:

- `TIMESTAMP WITH TIME ZONE` y `TIMESTAMP WITH LOCAL TIME ZONE` → se tratan como `TIMESTAMP` (sin aviso).
  Entradas muertas: `type_map_oracle_to_mariadb.py:64,73`, `type_map_oracle_to_postgresql.py:71,77`,
  `type_map_oracle_to_sqlserver.py:76,82`.
- `INTERVAL DAY TO SECOND` / `YEAR TO MONTH` → «tipo desconocido» (`TEXT`, `TEXT`, `NVARCHAR(MAX)`). Entradas
  muertas: `type_map_oracle_to_mariadb.py:91`, `type_map_oracle_to_postgresql.py:92`, `type_map_oracle_to_sqlserver.py:100`
  (y sus `YEAR TO MONTH`).
- `NUMBER` (las tres): nunca llega al mapa (paso 3a).
- `type_choices` sí normaliza (`normalize_type` quita todos los `(n)`, `type_choices.py:125-127`): ofrece elecciones
  para `INTERVAL DAY TO SECOND` con default `BIGINT` mientras el DDL dice `TEXT`/`NVARCHAR(MAX)` (`MATRIZ.md` § C.1).
- Confirmado en el DDL dorado de integración: `oracle_migrate_ir.json` → `"TZ" TIMESTAMP(6)`, `"IDS" TEXT ... desconocido`.

Desde MariaDB, `BOOLEAN` llega como `TINYINT` con `display_width=1` y `JSON` como `LONGTEXT`
(`mariadb_migrate_ir.json`, columnas `bo` y `js`): las claves `BOOL`, `BOOLEAN` y `JSON` de los mapas `mariadb_to_*`
solo las alcanza MySQL (`JSON` sí aparece en `mysql_migrate_ir.json`); `BOOL`/`BOOLEAN` desde MySQL, sin verificar.

## 2. Matriz

Generada por `scripts_r0/gen_matriz.py`; completa en `MATRIZ.md`:

- § A: tipo base de cada mapa agrupado por concepto canónico (desde el dorado).
- § B: tipo **final** que emiten hoy los transformers para 38 conceptos × 4 orígenes × 4 destinos (sondas con
  longitudes 100/1500/5000/20000, fracciones 0/3/6-7, etc.), con avisos (`nivel:código P=proposals`), comentario DDL y
  elección de `type_choices`; más destino Oracle con `oracle_max_string_size=32767`.
- § C: comprobaciones automáticas (`TypeChoice.default` ≠ tipo emitido; entradas de mapa muertas).

Resumen por destino (extracto de `MATRIZ.md` § B; `—` = no existe en el origen):

| Concepto | → Oracle (MA / SS / PG) | → MariaDB (OR / SS / PG) | → SQL Server (OR / MA / PG) | → PostgreSQL (OR / MA / SS) |
|---|---|---|---|---|
| texto var. n=5000 | CLOB / CLOB / CLOB (WARNING) | VARCHAR(5000) ×3 | NVARCHAR(MAX) INFO / INFO / **WARNING** | VARCHAR(5000) ×3 |
| decimal sin precisión | NUMBER(18,0) / NUMBER(18,0) / NUMBER(38,10) | **DOUBLE** / DECIMAL(18,0) / DECIMAL(38,10) | **FLOAT** / DECIMAL(18,0) / NUMERIC(38,10) | **DOUBLE PRECISION** / NUMERIC(18,0) / NUMERIC(18,0) |
| entero 1 byte | NUMBER(3,0) ×2 / — | TINYINT / SMALLINT / — | **TINYINT** / SMALLINT / — | SMALLINT ×3 |
| fecha-hora 3 fracc. | TIMESTAMP(3) / TIMESTAMP(3) o TIMESTAMP / TIMESTAMP | DATETIME(3) / **DATETIME** / DATETIME(6) | DATETIME2(3) / DATETIME2 / DATETIME2(6) | TIMESTAMP(3) / TIMESTAMP / TIMESTAMP |
| fecha-hora con zona | — / TIMESTAMP WITH TIME ZONE / ídem | **DATETIME(6) sin aviso** / VARCHAR(35) / DATETIME(6) | **DATETIME2(6) sin aviso** / — / DATETIMEOFFSET(6) | **TIMESTAMP(6) sin aviso** / — / TIMESTAMPTZ |
| intervalo día-seg. | — / — / INTERVAL DAY TO SECOND | **TEXT (desconocido)** / — / VARCHAR(30) | **NVARCHAR(MAX) (desconocido)** / — / VARCHAR(30) | **TEXT (desconocido)** / — / — |
| tipo desconocido | CLOB ×3 | **TEXT** / LONGTEXT / LONGTEXT | NVARCHAR(MAX) ×3 | TEXT ×3 |

## 3. Contradicciones

Criterio: el **mismo concepto canónico** recibe un trato distinto **en el mismo motor destino** según el motor origen
(o, marcado «intra-par», según el tipo origen dentro de un mismo par). Impacto: **DDL** (tipo distinto), **aviso**
(nivel, código o `proposals`), **comentario** (solo texto). «Latente»: hoy el extractor no produce el caso.

### 3.1 Reales (22)

| ID | Concepto · destino | Qué hace cada par | Impacto | Propuesta (`fix:` futuro) |
|---|---|---|---|---|
| C-1 | Fecha-hora **con zona** · PG, SS, MariaDB | Oracle `TIMESTAMP(n) WITH TIME ZONE` → `TIMESTAMP(6)` / `DATETIME2(6)` / `DATETIME(6)` **sin aviso** (§ 1.3; `oracle_to_postgresql.py:242-244`, `oracle_to_sqlserver.py:253-255`, `oracle_to_mariadb.py:259-261`). SS `DATETIMEOFFSET` → `TIMESTAMPTZ` (`type_map_sqlserver_to_postgresql.py:130`); PG `TSTZ` → `DATETIMEOFFSET(6)` (`type_map_postgresql_to_sqlserver.py:74`), → MariaDB `DATETIME(6)` WARNING (`type_map_postgresql_to_mariadb.py:74`) | DDL + aviso ausente; la zona se pierde en silencio | Normalizar el tipo base de Oracle con `normalize_type` antes de buscar en el mapa; las entradas ya existen |
| C-2 | Fecha-hora **UTC/local** · PG, SS, MariaDB | Oracle `TIMESTAMP WITH LOCAL TIME ZONE` → `TIMESTAMP(6)` / `DATETIME2(6)` / `DATETIME(6)` sin aviso (C-1). MariaDB `TIMESTAMP` (mismo concepto: UTC, se muestra en la zona de sesión) → `TIMESTAMPTZ` INFO con elección (`type_map_mariadb_to_postgresql.py:65`, `type_choices.py:481-487`) y → `DATETIME2` WARNING con alternativa `DATETIMEOFFSET` (`type_choices.py:505-511`). Aun corregido C-1, el mapa Oracle→PG dice `TIMESTAMP` WARNING (`type_map_oracle_to_postgresql.py:77`) frente a `TIMESTAMPTZ` desde MariaDB | DDL + aviso + alternativa | Un único trato para «instante UTC»: `TIMESTAMPTZ` en PG; aviso y alternativa `DATETIMEOFFSET` en SS; `TIMESTAMP` en MariaDB |
| C-3 | **Intervalo día-segundo** · MariaDB, SS, PG | Oracle `INTERVAL DAY(p) TO SECOND(s)` → tipo desconocido (`TEXT`/`NVARCHAR(MAX)`/`TEXT`, WARNING genérico) aunque el mapa dice `BIGINT`/`INTERVAL`/`BIGINT` y `type_choices` anuncia default `BIGINT` (`type_choices.py:432-439,465-472`; `MATRIZ.md` § C.1). PG `INTERVAL` → `VARCHAR(30)` con alternativa `BIGINT` (`type_choices.py:400-402,408-410`) | DDL + aviso (`TYPE_CHOICE_AVAILABLE.proposals[0]` falso) | Igual que C-1; además `type_overrides` sobre esta clave hoy cambia `TEXT` por la alternativa elegida |
| C-4 | **Decimal sin precisión** · todos | Oracle `NUMBER` → `number_fallback="DOUBLE"` por defecto (`planner.py:166`): `DOUBLE`/`DOUBLE PRECISION`/`FLOAT`, WARNING. PG `NUMERIC` → `numeric_fallback="DECIMAL(38,10)"` por defecto (`planner.py:175`): exacto pero trunca a 10 decimales, **sin aviso** (`postgresql_to_*.py`: `:142-147` Oracle, `:169-174` MariaDB, `:172-177` SS). MariaDB/SS/Oracle `DECIMAL` sin precisión → `(18,0)` (`mariadb_to_oracle.py:137`, `sqlserver_to_oracle.py:308-310`, `oracle_to_mariadb.py:248-251`…), latente | DDL + aviso | Un solo valor por defecto exacto para «decimal arbitrario» y aviso en ambos orígenes; cambiar el default de `number_fallback` es cambio de comportamiento (decisión del usuario) |
| C-5 | **Entero de 1 byte** · SQL Server | Oracle `NUMBER(1..2,0)` → `TINYINT` (0-255) con WARNING (`_compat/type_map_oracle_to_sqlserver.py:202-210`). MariaDB `TINYINT` → `SMALLINT` por defecto y `TINYINT` solo como alternativa razonada (`type_choices.py:496-503`) | DDL; un negativo de Oracle falla al cargar | `SMALLINT` por defecto y `TINYINT` como alternativa también desde Oracle |
| C-6 | **Fecha-hora con milisegundos** · MariaDB | SS `DATETIME` (ms) → `DATETIME` (0 fracciones) sin aviso (`type_map_sqlserver_to_mariadb.py:111`). Oracle `TIMESTAMP(3)` → `DATETIME(3)` (`oracle_to_mariadb.py:259-261`); PG → `DATETIME(6)`; SS `DATETIME` → Oracle `TIMESTAMP(3)` «conserva los milisegundos» (`type_map_sqlserver_to_oracle.py:123`) | DDL; se pierden los ms | `DATETIME(3)` |
| C-7 | **Precisión fraccionaria** · todos | Solo Oracle como origen la propaga (`oracle_to_*`: `min(scale, 6/7)`); MariaDB `DATETIME(n)` solo hacia Oracle (`mariadb_to_oracle.py:142-144`), hacia PG `TIMESTAMP` y SS `DATETIME2`; PG `TIMESTAMP(n)` se ignora siempre (`TIMESTAMP`/`DATETIME(6)`/`DATETIME2(6)`); SS `DATETIME2(n)` → Oracle `TIMESTAMP` (6) con mensaje «Oracle soporta 9» (`type_map_sqlserver_to_oracle.py:132`), PG `TIMESTAMP(6)`, MariaDB `DATETIME(6)` | DDL (casi siempre ensancha; `DATETIME2(7)` → Oracle trunca 1 dígito evitable) | Propagar `fractional_precision` acotada a `_MAX_FSP` (`type_choices.py:31`) en todos los pares |
| C-8 | **Texto variable > 4000** · SQL Server | PG → `NVARCHAR(MAX)` con WARNING y comentario (`postgresql_to_sqlserver.py:147-166`); Oracle (`oracle_to_sqlserver.py:230-234`) y MariaDB (`mariadb_to_sqlserver.py:113-117`) → `NVARCHAR(MAX)` solo con el INFO genérico «VARCHAR mapeado a NVARCHAR» (`type_map_oracle_to_sqlserver.py:21,27`; `type_map_mariadb_to_sqlserver.py:52`) | Aviso | Mismo WARNING en los tres |
| C-9 | **Texto variable largo** · MariaDB | PG comprueba `> 65535` → `LONGTEXT` + WARNING (`postgresql_to_mariadb.py:27,115-127,162-163`), con unidad discutible (límite en bytes por fila, comparado con caracteres; utf8mb4 = 16383 caracteres, sin verificar en banco). Oracle `VARCHAR2(n)` y SS `VARCHAR(n)` sin comprobación (`oracle_to_mariadb.py:240-245`, `sqlserver_to_mariadb.py:109-113`); `_MARIADB_VARCHAR_MAX` declarada y sin usar en `sqlserver_to_mariadb.py:26` | DDL (Oracle `EXTENDED` `VARCHAR2(20000)` → `VARCHAR(20000)`) | Un límite en caracteres según charset en las capacidades de MariaDB |
| C-10 | **Binario variable** · SQL Server | MariaDB `VARBINARY(n>8000)` → `VARBINARY(MAX)` (`mariadb_to_sqlserver.py:125-129`); Oracle `RAW(n)` → `VARBINARY(n)` sin límite (`oracle_to_sqlserver.py:248-250`); PG `BIT VARYING` → `VARBINARY(ceil(n/8))` sin límite (`postgresql_to_sqlserver.py`, `_resolve_ss_type`) | DDL inválido (latente: `RAW` > 8000 solo con `EXTENDED`) | Límite 8000 común |
| C-11 | **Booleano** · Oracle | MariaDB `TINYINT(1)` → `NUMBER(3,0)` sin aviso; alternativas `NUMBER(1,0)`, `BOOLEAN` (23), sin `CHAR(1)` (`type_choices.py:319-321`). SS `BIT` → `NUMBER(1,0)` INFO; alternativas `BOOLEAN`, `CHAR(1)` (`:325-333`). PG `BOOLEAN` → `NUMBER(1,0)` **WARNING** + comentario «`CHAR(1)` 'Y'/'N'» (`type_map_postgresql_to_oracle.py:76-84`) mientras la alternativa `CHAR(1)` escribe `'1'`/`'0'` (`type_choices.py:280`, `bulk/normalize.py:333-335`) | Aviso + comentario contradictorio + alternativa | Mismo nivel (INFO) y texto `'1'/'0'`; `CHAR(1)` también para `TINYINT(1)` |
| C-12 | **UUID** · Oracle | PG `UUID` y SS `UNIQUEIDENTIFIER` → `CHAR(36)` con alternativa `RAW(16)` + `uuid_to_bytes` (`type_choices.py:334-336,369`); MariaDB `UUID` → `CHAR(36)` sin elección (`type_map_mariadb_to_oracle.py:169`). `proposals` en el mapa de PG y no en el de SS | Alternativa + aviso | Misma elección para los tres |
| C-13 | **XML** · SS, PG, MariaDB | Oracle `XMLTYPE` → `XML` WARNING con elección (`type_choices.py:453,476`); SS `XML` → PG y PG `XML` → SS: INFO sin elección (`type_map_sqlserver_to_postgresql.py:173`, `type_map_postgresql_to_sqlserver.py:118`). Hacia MariaDB, Oracle propone «`JSON` -- MariaDB 10.2+» para un XML (`type_map_oracle_to_mariadb.py:122`); SS y PG no proponen nada | Aviso + comentario | Mismo nivel; quitar la propuesta `JSON` |
| C-14 | **Charset de texto nacional/LOB** · MariaDB | Oracle `NVARCHAR2`/`NCHAR`/`CLOB`/`NCLOB` → `... CHARACTER SET utf8mb4` fijo (`oracle_to_mariadb.py:243-244,264-265`), ignorando el parámetro `charset` (guardado en `:58`, nunca leído); SS `NVARCHAR`/`NCHAR`/`NTEXT` y PG `TEXT` → sin cláusula | DDL (efecto nulo si la tabla es utf8mb4) | Una regla: cláusula según `charset` del planificador o ninguna |
| C-15 | **Entero de 4 bytes** · MariaDB | Oracle `NUMBER(5..9,0)` → `INT(11)` (`int_display_width`, `oracle_to_mariadb.py:160,270-274`); SS/PG → `INT` | DDL cosmético | Aplicar `int_display_width` a todos los orígenes o a ninguno |
| C-16 | **Tipo desconocido** · MariaDB | Oracle → `TEXT` (64 KB; `oracle_to_mariadb.py:178-190`); SS → `LONGTEXT` (`sqlserver_to_mariadb.py:62`); PG → `LONGTEXT` (`postgresql_to_mariadb.py:97`) | DDL (truncado > 64 KB desde Oracle) | `LONGTEXT` |
| C-17 | **Texto sin límite** · Oracle, SS (intra-par PG y SS) | PG `TEXT` → `CLOB`/`NVARCHAR(MAX)` con elección; PG `CHARACTER VARYING` sin longitud → igual tipo sin aviso ni elección (`postgresql_to_oracle.py:113-114`; `postgresql_to_sqlserver.py`, `_resolve_ss_type`). SS `NVARCHAR(MAX)` → `CLOB` mientras `NVARCHAR(2001..4000)` → `NCLOB` (`sqlserver_to_oracle.py:316-337`) | Alternativa + DDL | Clave de elección también para varchar sin longitud; `NCLOB` para todo texto nacional que no cabe |
| C-18 | **Mensajes del mapa que no describen el tipo final** · Oracle, MariaDB | SS `NVARCHAR(3000)`/`NVARCHAR(MAX)` → `NCLOB`/`CLOB` con INFO «mapeado a NVARCHAR2» (`type_map_sqlserver_to_oracle.py:84`); `NVARCHAR(MAX)` → MariaDB `LONGTEXT` con INFO «mapeado a VARCHAR» (`type_map_sqlserver_to_mariadb.py:86`); `VARBINARY(MAX)`/`VARBINARY(3000)` → `BLOB` con WARNING «mapeado a RAW» y, con `EXTENDED`, `RAW(3000)` con comentario «usar BLOB si n>2000» (`type_map_mariadb_to_oracle.py:89`, `type_map_sqlserver_to_oracle.py:168`); en desbordamiento el comentario del mapa pisa el de `ORACLE_LENGTH_EXCEEDED` (`mariadb_to_oracle.py:173` vs `:99-100`) y salen dos WARNING. PG `BYTEA` → `BLOB` sin aviso | Comentario + aviso duplicado | Mensajes calculados con el tipo final; un solo aviso por decisión |
| C-19 | **Cadena de bits** · Oracle, SS | → Oracle: MariaDB `BIT(n)` → `RAW(ceil(n/8))` o `NUMBER(1,0)` si n=1 (`mariadb_to_oracle.py:190-195`); PG `BIT(n)` → `CHAR(n)` con `'0'/'1'` (`postgresql_to_oracle.py:149-152`). → SS: ambos `BIT` (pierde n>1), con `proposals` solo desde PG (`type_map_postgresql_to_sqlserver.py:159`) | DDL + aviso | Una representación canónica de bits por destino |
| C-20 | **JSON** · MariaDB (intra-par PG) | PG `JSON` → `LONGTEXT` **INFO** con comentario «AVISO»; `JSONB` → `LONGTEXT` **WARNING** (`type_map_postgresql_to_mariadb.py:101-123`); ambos con la misma elección `JSON` (`type_choices.py:383-398`) | Aviso | Mismo nivel |
| C-21 | **Coma flotante 8 bytes** · SQL Server | PG `DOUBLE PRECISION` → `FLOAT` con INFO (`type_map_postgresql_to_sqlserver.py:38`); Oracle `BINARY_DOUBLE` y MariaDB `DOUBLE` → `FLOAT(53)` sin aviso | DDL textual (equivalente) + aviso | `FLOAT(53)` sin aviso |
| C-22 | **Default de la elección ≠ tipo emitido** · Oracle | MariaDB `DATETIME(n>0)` → emite `TIMESTAMP(n)`, pero `TypeChoice["DATETIME"].default = "DATE"` (`type_choices.py:294-301`) y el aviso `TYPE_CHOICE_AVAILABLE` lo pone en `proposals[0]` (`planner.py:800`) | Aviso | `proposals[0]` = tipo emitido (además de C-3) |

### 3.2 Justificadas por el motor origen (12)

| ID | Diferencia | Por qué está justificada |
|---|---|---|
| J-1 | `MONEY` de PG → WARNING; `MONEY` de SS → INFO (Oracle y MariaDB) | `MONEY` de PG depende de `lc_monetary` (`type_choices.py:414`); el de SS es numérico fijo. Sin verificar qué devuelve el driver de PG |
| J-2 | `TINYINT(1)` de MariaDB → `NUMBER(3,0)`/`SMALLINT` por defecto; `BIT`/`BOOLEAN` → tipo lógico | `TINYINT(1)` admite −128..127 (`type_choices.py:285-288`) |
| J-3 | Intervalo: PG `INTERVAL` → texto por defecto; Oracle `INTERVAL DAY TO SECOND` → `BIGINT` (si se corrige C-3) | El `INTERVAL` de PG mezcla meses y no cabe exacto en µs |
| J-4 | SS `TINYINT` → `SMALLINT` en MariaDB; Oracle `NUMBER(2,0)` → `TINYINT` | Rangos distintos (0..255 frente a −99..99): ambos caben en su destino |
| J-5 | → Oracle: MariaDB `DATETIME` → `DATE` por defecto; SS `DATETIME` → `TIMESTAMP(3)` | El `DATETIME` de SS siempre tiene ms (`type_choices.py:343-349`) |
| J-6 | MariaDB `CHAR`/`BINARY` → Oracle sin comprobar el límite; SS/PG con `_fixed_char`/`_raw` | En MariaDB no pasan de 255 |
| J-7 | `VARCHAR` sin longitud: MariaDB/SS → 255; PG → `CLOB`/`LONGTEXT`/`NVARCHAR(MAX)` | Solo PG admite varchar sin límite |
| J-8 | Oracle `RAW(16)` → binario por defecto; PG/SS `UUID` → tipo UUID | `RAW(16)` no siempre guarda un UUID (`type_choices.py:275-278`) |
| J-9 | MariaDB `POINT` → `CLOB` en Oracle; PG `POINT` → `VARCHAR2(100)` | El `POINT` de PG es geométrico nativo, no OGC |
| J-10 | SS `DATETIMEOFFSET` → MariaDB `VARCHAR(35)`; PG `TSTZ` → `DATETIME(6)` | `DATETIMEOFFSET` guarda el desfase; `TIMESTAMPTZ` es un instante UTC |
| J-11 | Oracle `DATE` → `DATETIME`/`TIMESTAMP`/`DATETIME2`; `DATE` del resto → `DATE` | El `DATE` de Oracle tiene hora |
| J-12 | `ENUM`/`SET` con elección `CHECK` solo desde MariaDB | Solo existen en MariaDB/MySQL |

### 3.3 Defectos de un solo par (no son contradicciones; anotados para `fix:`)

- `CHAR(n>255)` y `BINARY(n>255)` hacia MariaDB desde Oracle, SS y PG: DDL inválido; ningún par comprueba el límite
  (no hay constante de MariaDB para `CHAR`; `MATRIZ.md`, «texto fijo n=1500»).
- PG `CHARACTER(n>4000)` → SS `NCHAR(n)` sin límite (`postgresql_to_sqlserver.py`, `_resolve_ss_type`).
- PG `OID` (32 bits sin signo) → SS `INT` (`type_map_postgresql_to_sqlserver.py:180-183`); hacia MariaDB es
  `INT UNSIGNED` y hacia Oracle `NUMBER(10,0)`.
- El dorado de integración `mariadb_migrate_ir.json`/`mysql_migrate_ir.json` no tiene el `TYPE_CHOICE_AVAILABLE` del
  `ENUM` (9.2.0): reproducido sin BD da 6 pares con ese aviso de más (`scripts_r0/reproduce_ir_ddl.py`). Sin verificar
  contra el banco.

## 4. Capacidades por motor y versión (base de R-1)

Hoy repartidas en constantes, literales y textos. Las marcadas «solo texto» no las usa ningún cálculo.

| Capacidad | Oracle | MariaDB / MySQL | SQL Server | PostgreSQL |
|---|---|---|---|---|
| Texto variable en línea | `VARCHAR2` 4000 bytes (`STANDARD`) / 32767 (`EXTENDED`): `transformers/_oracle_strings.py:18,26`; semántica `CHAR`/`BYTE` `:14,72`; 4 bytes/carácter `:30` | 65535 bytes por fila: `postgresql_to_mariadb.py:27` (y sin usar `sqlserver_to_mariadb.py:26`) | `NVARCHAR` 4000: tres copias `mariadb_to_sqlserver.py:26`, `oracle_to_sqlserver.py:34`, `postgresql_to_sqlserver.py:28` | Sin límite |
| Texto nacional | `NVARCHAR2` = 4000 o 32767 / 2 (`_oracle_strings.py:22,114`) | — | (todo es `N`) | — |
| Texto fijo | `CHAR` 2000, `NCHAR` 1000 (`_oracle_strings.py:20,133`) | 255 (**sin constante**) | `NCHAR` 4000 (sin constante) | Sin límite práctico |
| Binario en línea | `RAW` 2000 / 32767 (`_oracle_strings.py:24,26,83-85`) | `BINARY` 255 (sin constante) | `VARBINARY` 8000 (literal `mariadb_to_sqlserver.py:127`) | `BYTEA` sin límite |
| `MAX_STRING_SIZE` | 4000/32767: `planner.py:177,228-238`; `type_choices.py:573-580,599-603`; alternativa `VARCHAR2(32767 CHAR)` `:218` | — | — | — |
| Fracciones de segundo | 9 | 6 | 7 | 6 (`type_choices.py:31`) |
| Decimal máximo | `NUMBER` sin límites | `DECIMAL(65,30)` (`planner.py:42-43,52-53`) | `NUMERIC(38,10)` como «más ancho» (`planner.py:44,54`) | `NUMERIC` sin límites (`planner.py:45`) |
| Enteros sin signo | No (`_compat/unsigned_ints.py:13`) | Sí | No (`unsigned_ints.py:12`); `TINYINT` es 0..255 (`type_map_oracle_to_sqlserver.py:202-210`) | No (`unsigned_ints.py:11`) |
| Ancho de entero | — | `INT(11)` (`oracle_to_mariadb.py:55,270-274`) | — | — |
| Charset | `NLS_LENGTH_SEMANTICS` | `utf8mb4` fijo en Oracle → MariaDB (C-14) | Collation `*_UTF8` 2019+ (solo texto, `type_choices.py:219-222`) | — |
| Tipos por versión (`requires`) | `JSON` 21 (`type_choices.py:226`), `BOOLEAN` 23 (`:227`), `XMLTYPE` «12c+» (solo texto en mapas) | `JSON` MariaDB 10.2 / MySQL 5.7 (`:228`); `UUID` MariaDB 10.7, no MySQL (`:229`) | `JSON` 17 = 2025 (`:230`) | — |
| Identificadores | 30 bytes (`_compat/identifier_rules.py:41`) | 64 (`:37`) | 128 (`:38`) | 63 bytes (`:39`) |
| Sin tipo de hora | Sí (→ `VARCHAR2(15)`) | — | — | — |

Notas para R-1:

- **El nombre `EngineCapabilities` ya existe** y es público: `core/capabilities.py:36`, reexportado en
  `connection/__init__.py:91,109` y `core/__init__.py:6,14` (operaciones por motor, no tipos). R-1 necesita otro
  nombre (p. ej. `TypeCapabilities`) o un módulo privado de `migrate`.
- `parse_version` y el filtro por versión (`type_choices.py:153-198`) son la semilla de «capacidad por versión».

## 5. Puerta de equivalencia v1 = v2

| Salida | Qué comparar | Cubierto hoy | Hueco |
|---|---|---|---|
| 1. DDL | `plan.emit_statements()` por par (incl. `mysql`) | `tests/unit/migrate/test_transformer_*.py`, `test_emitter*.py` (casos sueltos); dorado de integración `tests/fixtures/metadata_golden/*_migrate_ir.json` clave `ddl` (20 pares, **solo con BD**, `tests/integration/metadata/characterization/test_migrate_ir_types.py:341-381`) | **G-1**: test unitario que reproduzca ese dorado sin BD (prototipo `scripts_r0/reproduce_ir_ddl.py`: DDL de tablas 20/20 idéntico; el orden de rutinas del dorado no es el del extractor). **G-2**: dorado de sondas (§ B de `MATRIZ.md` → JSON) con longitudes 100/1500/5000/20000, fracciones, `EXTENDED`, `BYTE`, los 4 `number_fallback` y los 3 `numeric_fallback` |
| 2. Avisos | `code`, `severity`, `message`, `proposals`, `source_type`, `target_type`, **orden** y duplicados (C-18) | Dorado de integración: solo `code:tabla:columna`; tests por par con aserciones parciales | **G-3**: instantánea completa de avisos por sonda y por IR dorado |
| 3. `type_choices()` | Todos los campos de `TypeChoice` (`source_type`, `default`, `alternatives`, `code`, `reason`, `min_version`, `value_adapters`) para los 12 pares + `mysql`, con `oracle_max_string_size` ∈ {`None`, 4000, 32767} y `target_version` ∈ {`None`, justo por debajo y por encima de cada `requires`} | `test_type_choices_max_string_size.py`, `test_type_choices_overflow.py`, `test_type_choices_with_params.py`, `test_type_choice_adapters.py`, `test_column_overrides.py` (casos sueltos) | **G-4**: instantánea exhaustiva. Además `choice_for` por columna (claves `TINYINT(1)`, `RAW(16)`, `NVARCHAR(MAX)`, `NVARCHAR(>2000)`) y los errores de `resolve_overrides` (`MIGRATE_TYPE_OVERRIDE_*`). La web consume `TypeChoice` (`util_bbdd_web/backend/app/integrations/util_bbdd/catalog.py:150-185`) |
| 4. `value_adapters` | Campo de `TypeChoice` (punto 3); los adaptadores de `bulk/normalize.py:359-365` no cambian | `test_type_choice_adapters.py` | Incluido en G-4 |
| 5. `fingerprint()` | Es `sha256` de `emit_statements()` (`ir/models.py:442-458`) | `tests/unit/test_plan_fingerprint.py`, `test_column_overrides.py:49-64` | Queda cubierto por el punto 1 si se compara `emit_statements()`; añadir la comparación explícita por par |
| Extra | `number_fallback_choices`/`numeric_fallback_choices` (públicos, `planner.py:393-414`) | `test_exact_numeric_fallbacks.py` | Mantener en G-2 |
| Extra | `tests/integration/test_dump_type_fidelity.py` (D-4 del plan) | Integración | Sin cambio |

Tipos que **no** aparecen en los IR dorados (necesitan sondas): Oracle `XMLTYPE`, `VARCHAR2(>4000)`, `RAW(16)` como UUID
con datos; MariaDB `UUID`, `JSON` (llega como `LONGTEXT`); SS `NVARCHAR(>2000)`, `GEOMETRY`/`GEOGRAPHY`; PG
`CHARACTER(n>255)`, `TIMESTAMP(0)`, `MONEY` con datos, tipos geométricos y de red (salvo `INET`).

## 6. Riesgos y orden propuesto para R-1..R-3

### Riesgos

| Riesgo | Mitigación |
|---|---|
| Reproducir C-1 y C-3 en v2 obliga a que el lector de Oracle (R-2) asigne a `TIMESTAMP WITH TIME ZONE` el `CanonicalType` de «sin zona» y a `INTERVAL` el de «desconocido»: el modelo canónico nace con el error dentro | **Decisión para el usuario**: corregir C-1 y C-3 como `fix:` (con CHANGELOG y dorados) **antes** de R-2, como excepción acotada a D-3; el resto, después |
| Orden y duplicados de avisos (dos WARNING en desbordamiento, comentario del mapa que pisa al de longitud: C-18) cambian `MigrationPlan` serializado | La puerta compara la lista completa de avisos, no un conjunto |
| `EngineCapabilities` ya es público con otro significado (§ 4) | Otro nombre o módulo privado |
| `TypeChoice` es API pública y la usa la web | No tocar `type_choices.py` en R-1..R-3; v2 lo consume tal cual |
| Los transformers hacen más que tipos (identificadores, PK/identidad, `NEXTVAL`, vistas, FK `ON UPDATE`, rutinas) | R-5 solo puede retirar la parte de tipos (`_transform_column`/`_resolve_*`); el resto se queda o se mueve aparte |
| Opciones que v2 debe replicar: `number_fallback`, `numeric_fallback`, `oracle_length_semantics`, `oracle_max_string_size`, `int_display_width`, `charset` (hoy ignorado, C-14), `UNSIGNED`, `display_width`, `enum_values` | G-2 las recorre todas |
| Las entradas muertas de los mapas (§ 1.3) llevarían a un v2 «fiel al mapa» que no es fiel al DDL | La referencia de la puerta es la salida (DDL/avisos), no `migrate_type_maps.json` |
| MySQL ↔ MariaDB usan transformers propios de paso (`transformers/_mysql_family.py`, `mariadb_to_mysql.py`, `mysql_to_mariadb.py`) | Fuera de TY-11; MySQL como origen u otro destino sí entra (reutiliza MariaDB) |

### Orden propuesto

1. **R-1** (`CanonicalType` + capacidades): empezar por los conceptos de § 2 y las capacidades de § 4; primero cerrar
   G-1..G-4 (tests de la puerta sobre v1), porque sin ellos R-3 no tiene contra qué comparar.
2. **R-2** (lectores): SQL Server y PostgreSQL primero (tipo base limpio, `MAX` = `-1` y `source_type` sin
   parámetros); MariaDB/MySQL después (`display_width`, `unsigned`, `enum_values`, `JSON` como `LONGTEXT`); Oracle el
   último (C-1/C-3 y `NUMBER` con `number_fallback`).
3. **R-3** (escritores), por destino:
   1. **PostgreSQL**: el más simple (sin límites de longitud, sin `MAX_STRING_SIZE`, 3 transformers de 122-336 líneas,
      8 claves de `type_choices`, frente a 27 hacia Oracle); valida el diseño con poco riesgo.
   2. **SQL Server**: límites 4000/8000 y `MAX`; contradicciones C-5, C-8, C-10 bien acotadas.
   3. **MariaDB/MySQL**: `number_fallback`, `int_display_width`, charset, `AUTO_INCREMENT`, dos emitters (MariaDB y
      MySQL) con el mismo escritor.
   4. **Oracle**: el último; concentra `OracleTextMixin`, `MAX_STRING_SIZE`, semántica `CHAR`/`BYTE`, claves por
      desbordamiento, `ORACLE_LENGTH_EXCEEDED` con `proposals` y la mayoría de `type_choices` (27 claves en 3 pares).
