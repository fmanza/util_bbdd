# PLAN + AUDIT_PLAN · Ola 16: «Plan de migración DDL» con los tipos de util_bbdd 9.1.x y huecos pendientes

- **Fecha**: 2026-12-19; ampliado el 2026-12-20 a petición del usuario («añádelo todo al PLAN»): huecos y propuestas
  pendientes, limpieza de documentación y backlog.
- **Versiones**:
  - util_bbdd 9.1.1 → **9.2.0** (MINOR), una sola subida para L1–L5.
  - util_bbdd_web 3.3.0 → **3.3.1** (PATCH, fijación a 9.1.1, D-3) y después **3.4.0** (MINOR), una sola subida para
    W-1–W-7.
  - TY-11 (refactor) va después, con su propia versión (Fase R). El backlog (Fase B) no entra en estas versiones.
- **Ramas propuestas**: `feat/ola16-plan-migracion-tipos` en los dos repositorios, desde `develop` (util_bbdd
  `ef89d96d`; web tras el commit de W-0).
- **Flujo**: `new_feature` (PLAN → AUDIT_PLAN; aquí se para). Una historia, un commit; VERSION único por repositorio.
  TY-11 va por `/refactor` y cada elemento del backlog en su propia sesión.
- **Origen**:
  - respuestas del 2026-12-19 (mejoras de «Plan de migración DDL») y del 2026-12-20 (huecos pendientes);
  - identificadores TY-, P-, D- y W- de `../2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md`;
  - identificadores G- de `util_bbdd_web/docs/plan/UTIL_BBDD_GAPS.md`.
- **Estado**: PLAN y AUDIT_PLAN **aprobados** por el usuario el 2026-12-20 con las recomendaciones de D-2 a D-7 (D-1:
  L3 dentro) y autorización para modificar util_bbdd_web. IMPLEMENT en curso.

---

# PLAN

## 0. Resumen

**Objetivo.**

- La pantalla «Plan de migración DDL» de la web debe aprovechar lo que util_bbdd 9.1.x ya sabe de tipos.
- La librería debe cerrar los huecos de tipos hacia Oracle y MariaDB que quedan abiertos.
- La documentación de sesiones y huecos debe quedar al día.
- Lo aparcado o estructural queda planificado con su flujo y su puerta.

| Hito | Repositorio | Contenido | Commits | Puerta |
|---|---|---|---|---|
| H0 | ambos | **Limpieza** (Z-1 a Z-3) y **web 3.3.1** (W-0, D-3) | 2 + 1 + release | Suites de la web y CI |
| H1 | librería | L1 código del aviso de longitud; L2 `type_choices` según `MAX_STRING_SIZE` | 2 | Suites en verde; dorados de `migrate` sin cambios |
| H2 | librería | L3 alternativas para el texto que acaba en LOB; L4 `RAW` hacia Oracle; L5 `ENUM`/`SET` | 3 | Suites en verde; dorados cambiados solo donde dice la historia |
| H3 | web | **Parte A**, sin API nueva: W-1 conversión y versión mínima; W-2 tipo real de los *fallback* | 2 | Suites de la web |
| H4 | ambos | **Validación cruzada**: W-4, W-5 y W-6 contra la librería local, sin fijar | 0 | Suites de la web |
| H5 | librería | **VERSION 9.2.0** y publicación (tag y wheel) | 1 | `docs/guides/release_guide.md` |
| H6 | web | **Parte B**: W-3 fija 9.2.0; W-4, W-5, W-6 y W-7 | 5 | Suites de la web y CI |
| H7 | web | **VERSION 3.4.0** | 1 | `docs/guides/publicar_version.md` de la web |
| R | librería | **TY-11** por `/refactor`, después de 9.2.0 (D-6) | sesión propia | DDL idéntico (dorados) |
| B | ambos | **Backlog con puerta**: P-04, P-06, P-09, D-06, W-07, W-11, W-12 (§ 6) | sesión por elemento | La de cada elemento |

```mermaid
flowchart LR
  H0[H0 limpieza y web 3.3.1] --> H3[H3 web parte A]
  H1[H1 lib L1 L2] --> H2[H2 lib L3 L4 L5]
  H2 --> H4[H4 validación cruzada]
  H3 --> H4
  H4 --> H5[H5 release util_bbdd 9.2.0]
  H5 --> H6[H6 web parte B]
  H6 --> H7[H7 release web 3.4.0]
  H5 --> R[R TY-11 refactor]
  H7 -.-> B[B backlog con puerta]
```

## 1. Alcance

**Dentro de 9.2.0 / 3.4.0**: Z-1 a Z-3, W-0 a W-7 y L1 a L5.

**Planificado aparte (no bloquea las releases)**:

- Fase R: TY-11.
- Fase B: P-04, P-06, P-09, D-06, W-07, W-11 y W-12.

**Sin acción (cerrados o informativos)**:

| Elemento | Motivo |
|---|---|
| P-01 (L2.2), P-03 (L2.3), P-08 (L1.4), W-09 | Medidos en la ola 15 sin llegar a la puerta: cerrados |
| G16, G69, G70 | Informativos: la web mantiene a propósito su bloqueo o su defensa |
| G7 | Cerrado el 2026-12-16 (no es deuda) |
| Panel «tipos de este esquema» en el selector por tipo del formulario | Necesita un plan previo; la pestaña «Tipos elegibles» del visor ya da el recuento |
| Cambiar mensajes de avisos existentes | La web agrupa el resumen por mensaje; cambiar el texto no aporta |

## 2. Contraste con el código real

| Hecho | Evidencia | Historia |
|---|---|---|
| Los avisos de 9.1.1 se crean sin `code` ni `proposals` | `migrate/transformers/_oracle_strings.py` (`_overflow`) | L1 |
| Los avisos de texto → `CLOB` y `VARBINARY` → `BLOB` anteriores a 9.1.1 tampoco tienen `code` | `sqlserver_to_oracle.py:132-144`, `:154-167`; `mariadb_to_oracle.py:152-187`; `postgresql_to_oracle.py:112-133` | L1 (D-2) |
| `WarningCode` es un `Literal` público; un valor nuevo es API nueva | `migrate/ir/models.py:53-80` | L1 → MINOR |
| La huella del plan es el hash del DDL; los avisos no entran | `migrate/ir/models.py:439-446` | L1 y L2 no cambian `fingerprint()` |
| `type_choices()` ofrece `VARCHAR2(32767 CHAR)` aunque el plan use `4000` | `_compat/type_choices.py:190`, `:461-480` | L2 |
| Esa elección con `4000` se rechaza con `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED` (la web ya lo traduce) | `planner.py:247-259`; `util_bbdd_web/backend/app/jobs/operations/migrate.py:93` | L2, W-4 |
| La clave específica de una columna solo existe para `TINYINT(1)`, `RAW(n)` y `(MAX)`; no hay claves por longitud | `_compat/type_choices.py:584-596` (`column_key`) | L3 |
| **Fallo**: `BINARY(n)` de SQL Server (hasta 8000) se emite como `RAW(n)` sin límite; Oracle admite `RAW` hasta 2000 bytes con `STANDARD` (32767 con `EXTENDED`, según su documentación) | `sqlserver_to_oracle.py:116-117` | L4 |
| `_ORACLE_RAW_MAX = 2000` es fijo, no sigue `oracle_max_string_size` | `sqlserver_to_oracle.py:29`, `mariadb_to_oracle.py:31` | L4 |
| `ENUM`/`SET` de MariaDB van a texto; el IR guarda solo la longitud, no los valores; no hay `CHECK` en el IR ni en los emitters | `extractors/mariadb.py:43-60`; `mariadb_to_postgresql.py:125-126`; sin `check` en `ir/models.py` ni en `emitters/` | L5 |
| `TYPE_CHOICE_AVAILABLE` lleva `proposals = (default, *alternativas)` | `planner.py:758-778` | W-1 casa por `proposals` |
| `RAW(16)` llega como `source_type="RAW"`: no se puede casar por `source_type` | `column_key` usa `char_length` | W-1 |
| `number_fallback_choices()`/`numeric_fallback_choices()` existen desde 9.1.0; la web no los usa | `planner.py:385-408` | W-2 |
| `PlanWarning.code` de la web es `str \| None` | `schemas_migrate.py:24` | Un código nuevo no cambia el contrato |
| El selector por tipo de la web quita en silencio las elecciones que dejan de valer | `TypeChoices.tsx:30-43` | W-4 |
| La ola 15 está publicada (9.1.0 y web 3.3.0), pero su trazabilidad dice «IMPLEMENT en curso» y su fila del índice `IN_PROGRESS`; en la web, la sesión no tiene `TRACEABILITY.md` | `../2026-12-18-ola15-rendimiento-tipos/TRACEABILITY.md`; `INDEX.md:327`; `util_bbdd_web/.ai/sessions/2026-12-18-ola15-rendimiento-tipos/` | Z-1, Z-2 |
| La cabecera de huecos de la web dice «versión fijada hoy: 9.1.0» | `util_bbdd_web/docs/plan/UTIL_BBDD_GAPS.md:6` | Z-3 |

## 3. Limpieza de documentación (H0)

| ID | Commit | Repositorio | Cambios |
|---|---|---|---|
| Z-1 | `docs(ai): cierre de la ola 15` | librería | `../2026-12-18-ola15-rendimiento-tipos/TRACEABILITY.md`: estado `CLOSED`, commits de H7–H9 (`b7da5ec4`, `ef89d96d` y los de la web) y 9.1.1 como continuación. Fila de `INDEX.md` a `CLOSED`. Esta sesión pasa a `IN_PROGRESS` |
| Z-2 | `docs(ai): cierre de la ola 15` | web | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/TRACEABILITY.md` (nuevo, desde la plantilla de la web) con W-A1–W-A7, W-B0–W-B7 y la release 3.3.0; `INDEX.md` de la web. Copia de la parte web de este plan en `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/PLAN.md` |
| Z-3 | dentro de W-0 | web | Cabecera de `docs/plan/UTIL_BBDD_GAPS.md`: versión fijada 9.1.1 |

## 4. Historias de la librería (util_bbdd 9.2.0)

### L1 · `feat(migrate): código ORACLE_LENGTH_EXCEEDED y alternativa EXTENDED en los avisos de longitud hacia Oracle`

- **API**: `WarningCode` gana `"ORACLE_LENGTH_EXCEEDED"` (nombre en D-2: cubre texto y binario).
- **Qué avisos lo llevan** (`category="TYPE"`, `severity="WARNING"`, sin cambiar mensaje ni comentario DDL):
  - los de 9.1.1 (`OracleTextMixin._overflow`);
  - con D-2, los de texto → `CLOB` y `VARBINARY` → `BLOB` por longitud de los tres transformers `* → Oracle`;
  - los nuevos de L4 (`BINARY`).
- **`proposals`**: el tipo que tendría la columna con `oracle_max_string_size=32767`, solo si el plan usa `4000`, ese
  tipo no es un LOB y es distinto del emitido. Si no, `()`.

  | Origen (con `4000`) | Emitido | `proposals` |
  |---|---|---|
  | `NVARCHAR(n)`, 2000 < n ≤ 4000 (SQL Server) | `NCLOB` | `NVARCHAR2(n)` (límite `EXTENDED`: 16383) |
  | `NCHAR(n)`, n > 2000 | `NCLOB` | `NVARCHAR2(n)` |
  | `NCHAR(n)`, 1000 < n ≤ 2000 | `NVARCHAR2(n)` | `()` |
  | `CHAR(n)`/`CHARACTER(n)`/`BIT(n)`, 2000 < n ≤ 4000 | `VARCHAR2(n CHAR)` | `()` |
  | Los mismos y `VARCHAR`/`CHARACTER VARYING(n)` (D-2), 4000 < n ≤ 32767 | `CLOB` | `VARCHAR2(n CHAR)` (`VARCHAR2(n)` con `BYTE`) |
  | `BIT VARYING(n)`, 4000 < n ≤ 32767 | `CLOB` | `VARCHAR2(n)` |
  | `VARBINARY(n)`/`BINARY(n)` (L4), 2000 < n ≤ 32767 | `BLOB` | `RAW(n)` |
  | Cualquiera con n > límite `EXTENDED` | LOB | `()` |

- **Código**: un método pequeño en `OracleTextMixin` calcula la alternativa con `EXTENDED`. `_overflow` y los avisos
  existentes añaden `code=` y `proposals=`, sin reescribir los métodos.
- **Docs**: docstring de `MigrationWarning.code`; lista de códigos de `docs/guides/ddl_migration_guide.md`.
- **Tests**:
  - `test_oracle_char_limits.py` y `test_transformer_sqlserver.py`/`_postgresql.py`/`_mariadb`: cada fila, con `4000`
    y con `32767`;
  - `test_warning_codes.py` en verde;
  - dorados (`tests/fixtures/migrate_type_maps.json`, caracterización) **sin cambios**: el DDL y la huella no cambian.

### L2 · `feat(migrate): tipos elegibles según oracle_max_string_size`

- **API**: `MigrationPlanner.type_choices(source, target, *, target_version=None, oracle_max_string_size=None)` y la
  función de `_compat/type_choices.py`.
  - `None`: como hoy, sin filtrar.
  - `4000`: quita las alternativas que exigen `EXTENDED` (`VARCHAR2(32767 CHAR)` y las de L3 que lo exijan).
  - `32767`: sin filtrar.
  - Con destino distinto de Oracle se ignora.
  - Otro valor: `InvalidArgumentError` con el código existente `MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID`.
- **Planificador**: el catálogo de `TYPE_CHOICE_AVAILABLE` (`planner.py:703-706`) se filtra con el valor de la
  instancia. Es un cambio de comportamiento: va en el CHANGELOG. No cambia el DDL ni la huella.
- **Sin cambios**: `resolve_overrides` y `planner.py:251-259`. Elegir `32767` con `4000` sigue dando el error
  específico.
- **Tests**:
  - `test_type_overrides.py` / `test_column_overrides.py`: con `4000`, `32767`, `None` y destino no Oracle, y con un
    valor inválido;
  - `proposals` de `TYPE_CHOICE_AVAILABLE` según el valor.
- **Docs**: docstring y ejemplo de `type_choices`; `docs/guides/ddl_migration_guide.md`.

### L3 · `feat(migrate): alternativas para el texto que no cabe en Oracle` (TY-13 B7)

- **Qué**: las columnas de L1 que acaban en LOB con `4000` admiten `column_overrides` con un tipo en línea. Por
  ejemplo: `NVARCHAR(3000)` → `NCLOB` (por defecto) | `VARCHAR2(3000 CHAR)`.
- **Mecanismo**: una clave por desbordamiento en `column_key`/`choice_for`, p. ej. `NVARCHAR(>2000)` para SQL Server
  → Oracle. La forma exacta la decide D-5. La alternativa se valida en `_column_overrides.py` con la longitud de la
  columna.
- **Motivo de la elección**: código nuevo `TYPE_CHOICE_INLINE_TEXT_MAY_NOT_FIT`. El texto dice que, con
  `AL32UTF8` y texto multibyte, `n CHAR` puede pasar de 4000 bytes (ya avisado por `varchar2_char`) y recomienda
  perfilar antes (`DumpConfig(profile_data=True)`).
- **Por defecto**: no cambia (el LOB de 9.1.1). Los dorados solo ganan avisos `TYPE_CHOICE_AVAILABLE`; el DDL no
  cambia.
- **Tests**: `test_column_overrides.py` y `test_type_choices_with_params.py` (clave, alternativa, longitud fuera de
  rango, FK interna); un caso en la matriz de fidelidad L0.2 si el banco de Oracle lo permite.

### L4 · `fix(migrate): BINARY de SQL Server y RAW hacia Oracle según MAX_STRING_SIZE`

- **Fallo**: `BINARY(n)` de SQL Server con n > 2000 genera `RAW(n)`, que Oracle rechaza con `STANDARD`.
- **Corrección**:
  - límite de `RAW` = 2000 con `oracle_max_string_size=4000` y 32767 con `32767`, en los dos transformers que hoy usan
    `_ORACLE_RAW_MAX`;
  - por encima del límite, `BLOB` con aviso `ORACLE_LENGTH_EXCEEDED` (L1);
  - con `32767`, `VARBINARY(n ≤ 32767)` pasa a `RAW(n)` en lugar de `BLOB`.
- **Cambio de DDL**:
  - `BINARY(n > 2000)` de SQL Server: antes fallaba en Oracle.
  - `VARBINARY(2000 < n ≤ 32767)` solo cuando se pide `32767`.
  - Cambia la huella en esos casos: CHANGELOG, «Cambios de comportamiento».
- **Tests**: transformers SQL Server y MariaDB con los dos valores; dorados regenerados **solo** en esas filas.
  Integración: `BINARY(3000)` → `BLOB` en Oracle 23 (`STANDARD`). El caso `EXTENDED` no se puede verificar con el
  banco (riesgo anotado).

### L5 · `feat(migrate): ENUM y SET de MariaDB con sus valores en el destino` (TY-13 B6)

- **IR**: `CanonicalColumn` guarda los valores de `enum(...)`/`set(...)`; hoy el extractor solo saca la longitud
  (`extractors/mariadb.py:43-60`).
- **Alternativas por tipo origen** (`type_overrides` y `column_overrides`), con el valor por defecto igual que hoy:
  - `ENUM` → PostgreSQL: `TEXT` (por defecto) | `VARCHAR(n)` con `CHECK (col IN (...))` | tipo `ENUM` propio
    (`CREATE TYPE … AS ENUM`, según D-5);
  - `ENUM` → SQL Server y Oracle: `VARCHAR(n)`/`VARCHAR2(n CHAR)` (por defecto) | con `CHECK`;
  - `SET` → solo texto (un `CHECK` de conjuntos no es fiable); se documenta.
- **Emitters**: `CHECK` de columna en los emitters de PostgreSQL, SQL Server y Oracle. Si D-5 elige tipo propio,
  `CREATE TYPE` antes de las tablas, en orden estable.
- **Huella**: sin elección, el DDL no cambia. Con elección, el DDL nuevo.
- **Tests**:
  - extractor con valores con comillas y comas;
  - transformers y emitters de los tres destinos;
  - dorados sin cambios por defecto;
  - integración: tabla con `ENUM` → PostgreSQL con `CHECK`, e inserción de un valor fuera de la lista rechazada.

### VERSION de la librería (H5)

- **Commit**: `release: v9.2.0 - avisos, tipos elegibles y límites de longitud hacia Oracle; ENUM con sus valores`.
- **CHANGELOG**:
  - «Added»: `ORACLE_LENGTH_EXCEEDED`, `type_choices(oracle_max_string_size=)`, las alternativas de L3 y L5 y el
    `CHECK` de columna.
  - «Fixed»: L4.
  - «Cambios de comportamiento»: `proposals` y códigos de los avisos; DDL de `RAW` con `32767`; huella solo en L4.
- **Publicación**: `zensical build --strict`, `python -m build`, tag y wheel según `docs/guides/release_guide.md`.

## 5. Historias de la web (util_bbdd_web)

Rutas relativas a `util_bbdd_web/`. Se siguen sus reglas:

- ADR-006: fijación por versión publicada y hash en `uv.lock`;
- si cambia un `*Out`, contrato `openapi.json` + `gen:api`;
- i18n es/en;
- suites de backend y frontend en cada historia.

| ID | Commit | Depende de | Cambios | Criterio de aceptación |
|---|---|---|---|---|
| W-0 | `chore(backend): util_bbdd 9.1.1` + `release: v3.3.1` | — | Lo ya preparado sin commit, más Z-3. `docs/guides/migracion.md`: «vuelve a planificar» los planes hacia Oracle con `NVARCHAR` > 2000, `NCHAR` > 1000 o `CHAR` > 2000 | Suites y CI en verde; hash del wheel = `.sha256` de la release |
| W-1 | `feat: conversión de valores y versión mínima en los tipos elegibles` | — | `TypeChoices.tsx`: «convierte valores: …» por alternativa con `value_adapters`. `ColumnChoices.tsx`: busca la elección en `useTypeChoices` comparando `proposals` con `(default, *alternativas)`, y muestra la conversión y la versión mínima. i18n de los 5 adaptadores de `VALUE_ADAPTERS` (`defaultValue` = nombre) | `RAW(16)` → `UUID` muestra `uuid_from_bytes`; `TINYINT(1)` y `NVARCHAR(MAX)` casan; sin elección encontrada no se rompe |
| W-2 | `feat: tipo real de number_fallback y numeric_fallback` | — | Backend: `GET /api/v1/engines/migration/fallback-choices?target=` (`FallbackChoicesOut`, desde `integrations/util_bbdd/catalog.py`); contrato + `gen:api`. Frontend: etiquetas «Exacto: DECIMAL(65,30)» según el destino. Test: las claves coinciden con los `Literal` de `MigratePlanParams` | Con MariaDB, `NUMERIC` se muestra como `DECIMAL(65,30)`; con PostgreSQL, como `NUMERIC` |
| W-3 | `chore(backend): util_bbdd 9.2.0` | H5 | `backend/pyproject.toml`, `uv lock --upgrade-package util-bbdd`, versiones en `tests/api/test_health.py` y `test_runs.py`; cabecera de `UTIL_BBDD_GAPS.md` | Hash = `.sha256` |
| W-4 | `feat: tipos elegibles según MAX_STRING_SIZE de Oracle` | L2 | `engines.py`: query `oracle_max_string_size` (`Literal["4000","32767"]`) hasta `catalog.py`. `useEngines.ts`, `TypeChoices.tsx`, `LaunchForm.tsx`: pasan el valor del formulario. Aviso visible al quitar una elección. Contrato + `gen:api` | Con `4000` no se ofrece `VARCHAR2(32767 CHAR)`; al pasar de `32767` a `4000` la elección se quita y se avisa |
| W-5 | `feat: aviso de longitud hacia Oracle con la alternativa EXTENDED` | L1, L4 | `PlanViewer`/`planWarnings.ts`: `ORACLE_LENGTH_EXCEEDED` traducido y, con `proposals`, «con MAX_STRING_SIZE=EXTENDED (32767): NVARCHAR2(3000)». El resumen agrupa por código | Plan de fixture con texto y binario, con y sin `proposals` |
| W-6 | `feat: motivos de las elecciones nuevas y ayuda de MAX_STRING_SIZE` | L3, L4, L5 | i18n de los códigos de motivo nuevos (`runs.types.reason.*`: el de L3 y los de L5); ayuda de `oracle_max_string_size` («también `RAW` hasta 32767»); `docs/guides/migracion.md` (`ENUM` con `CHECK`) | Las elecciones de `ENUM` aparecen en el selector por tipo y la de L3 en «Tipos elegibles», sin código propio |
| W-7 | `docs: huecos G90-G93 resueltos en util_bbdd 9.2.0` | W-3 | `docs/plan/UTIL_BBDD_GAPS.md`: G90 (avisos sin código y `32767` ofrecido con `4000`), G91 (texto desbordado sin alternativa), G92 (`BINARY`/`RAW` hacia Oracle), G93 (`ENUM`/`SET` sin valores). También `UTIL_BBDD_GAPS_PLAN.md`, `ROADMAP.md` y CHANGELOG | — |

**VERSION de la web (H7)**: `release: v3.4.0 - …` según `docs/guides/publicar_version.md`.

## 6. Fase R y Fase B: después de las releases

### Fase R · TY-11 (`/refactor`, sesión propia)

- **Qué**: `CanonicalType` inmutable, más un lector y un escritor por motor y una tabla de capacidades por motor y
  versión. Así son 2N módulos en lugar de los 12 mapas y 12 transformers por par.
- **Cómo**: progresivo, detrás de `type_engine="v2"`, comparando con `tests/fixtures/migrate_type_maps.json`.
- **Puerta**: DDL idéntico en todos los dorados y la matriz de fidelidad en verde. Sin cambio de API: 9.2.x (PATCH)
  si no toca nada público.
- **Por qué después**: `new_feature` prohíbe refactorizar, y L1–L5 tocan los mismos transformers. Hacerlo antes
  obligaría a rehacer esas historias.

### Fase B · Backlog con puerta (una sesión por elemento; ninguno bloquea 9.2.0 ni 3.4.0)

| ID | Repositorio | Qué | Flujo | Puerta para implementar |
|---|---|---|---|---|
| P-04 | librería | Driver `mssql-python` para SQL Server | Spike → `/new-feature` (`perf:`) | Dialecto de SQLAlchemy verificado, extra opcional y −20 % frente a OPENJSON (L1.1) en INSERT 1M |
| P-06 | librería | `LOAD DATA LOCAL INFILE` en MySQL/MariaDB | `/security-review` previo → spike | Revisión de seguridad aprobada (`local_infile` solo por opción explícita) y −30 % en INSERT 1M |
| P-09 | librería | Tuplas posicionales en `executemany` de Oracle | Spike `perf:` | −10 % en INSERT 1M de Oracle 23 (A/B alternado) |
| D-06 | librería | Ruta de `bulk`/`dump` sin pandas | Spike (Q8 reabierta) | Medición nueva que mejore la de Q8; si no, se cierra |
| W-07 | web | Variante de la imagen Docker con ODBC (pyodbc) | Decisión de despliegue (D13-6) | Decisión del usuario; con OPENJSON (L1.1) la diferencia de pymssql bajó: medir antes |
| W-11 | web | `.csv.gz` y Parquet en la carga; `upload_max_mb` frente a `bulk_max_rows` | `/new-feature` en la web | Plan propio de la web |
| W-12 | web | Subproceso `spawn` por job (`forkserver`, `worker_concurrency`) | Spike en la web | Arranque de job −50 % sin fugas de memoria |

## 7. Estrategia de pruebas

- **Librería**: comandos de `SHARED_INSTRUCTIONS.md` § «Comandos de desarrollo» (`ruff check`, `ruff format`, `mypy`
  con `test_protocol_conformance.py`, `pytest`, `zensical build --strict`). Resultados `.txt` en `build/logs/`.
  - L1, L2 y L3 no cambian el DDL por defecto: dorados sin cambios.
  - L4 cambia el DDL solo en las filas de `BINARY`/`RAW`. L5 no lo cambia por defecto.
  - Integración con Oracle 23 (`STANDARD`) para L4 y con PostgreSQL para L5.
- **Web**: suites completas de backend y frontend por historia; `openapi.json` regenerado y `gen:api` sin diferencias
  en W-2 y W-4.
- **H4**: W-4, W-5 y W-6 contra la librería local en un entorno desechable, sin tocar `pyproject.toml` ni `uv.lock`
  (ADR-006 intacta), antes de publicar 9.2.0.

## 8. Riesgos (resumen; detalle en AUDIT_PLAN)

- Que L1–L3 cambien el DDL por accidente: los dorados no deben cambiar.
- L4 con `EXTENDED` no se puede verificar en el banco: se apoya en la documentación de Oracle.
- L5 es la historia más grande (IR, extractor, tres emitters): si se alarga, puede salir de la release (D-7).
- Planes guardados con 9.1.x que ofrecen `32767` con `4000`: «Replanificar» da un error ya traducido.

---

# AUDIT_PLAN

## Riesgos funcionales

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| Una `proposal` de L1 o una alternativa de L3 sugiere un tipo en línea que no cabe con texto multibyte | Media | Medio (falla al volcar) | Aviso `INFO` existente de `varchar2_char`; motivo de L3 explícito; `type_check="warn"` del volcado (9.1.0) lo detecta antes de escribir |
| `32767` elegido sin `MAX_STRING_SIZE=EXTENDED` en la BD | Media | Medio (falla en `migrate_apply`) | Ayuda del formulario; modo seco de `migrate_apply` |
| L4 cambia la huella de planes con `BINARY(n > 2000)` de SQL Server | Baja | Bajo (esos planes fallaban en Oracle) | CHANGELOG y «vuelve a planificar» en la guía de la web |
| L5: valores de `ENUM` con comillas, comas o mayúsculas distintas | Media | Medio (un `CHECK` mal escrito rechaza datos buenos) | Literales escapados por el emitter; tests con esos casos; integración con inserción real |
| L5: `CHECK` sensible a la collation (MariaDB compara `ENUM` sin distinguir mayúsculas) | Media | Medio | El `CHECK` usa los valores tal cual se declararon; documentarlo; el volcado copia los valores del origen, que ya están normalizados |
| Planes guardados con 9.1.x que ofrecen `32767` con `4000` | Baja | Bajo | Error ya traducido; el plan nuevo no lo ofrece |
| W-4 quita una elección del usuario | Media | Bajo | Aviso visible |
| W-1: varios tipos origen con las mismas `proposals` | Alta | Nulo | Los construye el mismo helper: mismos `min_version` y `value_adapters` |

## Riesgos técnicos

- **LSP/ISP**:
  - `type_choices` gana un argumento solo por palabra clave, con valor por defecto: compatible.
  - `WarningCode` gana un valor: un `match` exhaustivo bajo mypy lo verá (CHANGELOG).
  - `CanonicalColumn` (IR interno) gana los valores de `ENUM`: el IR se serializa en el plan (`ir/_serialization.py`),
    así que un plan guardado con 9.1.x debe seguir cargándose. El campo nuevo es opcional al leer.
  - No hay contratos sync/async implicados.
- **Huella y dorados**: solo L4 los cambia por defecto. Cualquier otro cambio de dorado es un error de la historia.
- **Emitters**: el `CHECK` y el posible `CREATE TYPE` de L5 añaden sentencias. El orden debe ser estable, y
  `MigrationPlan.execute` debe ejecutarlos en orden (tipos antes que tablas).
- **Web**:
  - W-2 y W-4 cambian el OpenAPI. W-1, W-5 y W-6 no.
  - W-4, W-5 y W-6 se validan en H4 sin fijar (ADR-006).
- **Tamaño**: 5 commits en la librería (L5 es el grande) y unos 9 en la web. Las fases R y B no alargan las ramas.
- **Fase R tras L1–L5**: TY-11 parte de transformers ya cambiados. Bien hecho en ese orden; al revés, conflicto seguro.

## Riesgos de seguridad

- **Entradas nuevas**: `oracle_max_string_size` (`Literal` en la web, validado en la librería) y `target` del endpoint
  de W-2 (mismo patrón y autenticación `CurrentUser` que `type-choices`).
- **L5**: los valores de `ENUM` vienen del catálogo origen y acaban en DDL (`CHECK`, `CREATE TYPE`). Deben ir como
  literales escapados (comilla doblada), nunca interpolados sin escapar. Es una condición de AUDIT_CODE, con un test de
  un valor `a'); DROP TABLE x; --`.
- **Fase B, P-06**: `local_infile` permite leer ficheros del cliente. Exige `/security-review` antes de cualquier
  código.
- Las `proposals` y los motivos son texto de la librería; la web los pinta como texto, sin HTML.

## Simplificaciones posibles

- **W-1 sin cambios en la librería** (casar por `proposals`). Recomendada.
- **L5 solo con `CHECK`**, sin `CREATE TYPE`: un único mecanismo en los tres destinos y sin objetos DDL nuevos.
  Recomendada en D-5.
- **L3 sin clave por rango**: dejar solo la `proposal` de L1 (EXTENDED). Fue la recomendación anterior de D-1. El
  usuario pidió incluirlo todo, así que L3 queda dentro, pero es la primera candidata a salir si L5 se alarga (D-7).
- **W-2 copiando la tabla en la web**: descartada (es el patrón de copia de W-13/W-14).
- **L2 solo en la web**: descartada (la regla quedaría copiada).

## Decisiones

| ID | Pregunta | Recomendación / estado |
|---|---|---|
| D-1 | ¿L3 entra en esta ola? | **Dentro**, por petición del usuario (2026-12-20). Sale primero si hay que recortar (D-7) |
| D-2 | ¿El código nuevo va también en los avisos de longitud anteriores a 9.1.1 (texto y binario)? ¿Nombre `ORACLE_LENGTH_EXCEEDED`? | **Sí y sí** (antes `ORACLE_TEXT_LENGTH_EXCEEDED`; se generaliza porque L4 añade el binario) |
| D-3 | ¿Publicar ya la web 3.3.1 con util_bbdd 9.1.1? | **Sí** |
| D-4 | ¿Se autoriza modificar util_bbdd_web desde esta sesión en IMPLEMENT (Z-2, W-0 a W-7)? | Necesario |
| D-5 | L3: forma de la clave (`NVARCHAR(>2000)` por par frente a un rango genérico). L5: ¿`CHECK` o también `CREATE TYPE … AS ENUM` en PostgreSQL? | Clave por par (como `TINYINT(1)`); **solo `CHECK`** |
| D-6 | ¿TY-11 justo después de 9.2.0 o más adelante? | Después de 9.2.0, en su propia sesión `/refactor`, cuando la web haya fijado 9.2.0 |
| D-7 | Si L5 no está en verde a tiempo, ¿sale de 9.2.0 (a 9.3.0) o se espera? | **Sale**: 9.2.0 con L1–L4 (y L3 si está) y L5 en 9.3.0 con W-6 parcial |

## Veredicto

**GO_CONDICIONAL**

## Condiciones

1. Decisiones D-2 a D-7 tomadas por el usuario (D-1 ya tomada).
2. Línea base: suites de la librería y de la web en verde antes del primer commit de IMPLEMENT.
3. Dorados de `migrate` sin cambios en L1, L2, L3 y L5 por defecto; en L4, solo las filas de `BINARY`/`RAW`.
4. Test de escapado de valores de `ENUM` (L5) antes de cerrar AUDIT_CODE.
5. H4 en verde antes de publicar 9.2.0 (si no, se corrige en la librería antes de H5).
6. Fases R y B: cada una con su propia sesión, PLAN y AUDIT_PLAN; ninguna empieza sin aprobación.
7. Sin push, PR ni tag hasta que el usuario lo pida.
