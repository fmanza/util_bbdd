# PLAN + AUDIT_PLAN · Pendientes de la ola 16

- **Fecha**: 2026-12-20, tras publicar util_bbdd 9.2.0 y util_bbdd_web 3.4.0 (desplegada en el servidor local).
- **Origen**: «Pendientes» de `../2026-12-19-ola16-plan-migracion-tipos/TRACEABILITY.md` y § 6 de su
  `PLAN_AUDIT_PLAN.md` (Fase R y Fase B). Identificadores TY-, P-, D- y W- de
  `../2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md`.
- **Flujo**: PLAN → AUDIT_PLAN; **aquí se para** hasta la aprobación. Cada bloque sigue después su propio flujo:
  - I: commits `test:` sin versión;
  - R: `/refactor`;
  - B: un spike o `/new-feature` por elemento.
- **Estado**: **aprobado** por el usuario el 2026-12-20 con las recomendaciones de D-2 a D-6. D-1 = b): las URLs
  se componen desde `docker-compose.bench.yml` (contenedores de prueba locales), solo en variables de entorno de la
  sesión, nunca en el repositorio. IMPLEMENT del bloque I en curso.

---

# PLAN

## 0. Resumen

Quedan tres bloques. Ninguno es un hueco abierto: las releases 9.2.0 y 3.4.0 están cerradas.

| Bloque | Qué | Repositorio | Flujo | Versión | Puerta |
|---|---|---|---|---|---|
| **I** | Integración que no se ejecutó en la ola 16: L5 (`ENUM` con `CHECK`) contra los tres destinos y L4 con `MAX_STRING_SIZE=EXTENDED` | librería | commits `test:` | ninguna (solo tests y, si hace falta, el banco) | Pruebas en verde contra motores reales |
| **R** | TY-11: motor de tipos con `CanonicalType`, lector y escritor por motor y tabla de capacidades | librería | `/refactor`, sesión propia | 9.2.x (PATCH) si no cambia nada público | DDL, avisos y `type_choices` idénticos en todos los dorados |
| **B** | Backlog con condición de entrada (Fase B): W-07, D-06, P-09, P-04, P-06, W-11, W-12 | ambos | **una sesión por elemento** (spike o `/new-feature`) | la de cada elemento | La de cada elemento (§ 4) |

```mermaid
flowchart LR
  I1[I-1 L5 en 3 destinos] --> I3[I-3 cierre ola 16]
  I2[I-2 Oracle EXTENDED y L4] --> I3
  I3 --> R0[R-0 inventario de contradicciones]
  R0 --> R1[R-1..R-5 TY-11]
  I3 -.-> B1[B-1 medir W-07]
  I3 -.-> B2[B-2 medir D-06]
  B1 -.-> B3[B-3..B-7 resto del backlog]
```

## 1. Contraste con el código real (2026-12-20)

| Hecho | Dónde | Consecuencia |
|---|---|---|
| L5 solo tiene integración de MariaDB a PostgreSQL | `tests/integration/test_migrate_types_e2e.py:140` (`test_mariadb_enum_with_check_rejects_other_values`) | Faltan SQL Server (`NVARCHAR(n) CHECK`) y Oracle (`VARCHAR2(n CHAR) CHECK`), cuyos emitters escriben el `CHECK` desde 9.2.0 |
| Las pruebas de integración se saltan sin `UTIL_BBDD_TEST_*_URL` | `tests/integration/conftest.py` | En esta sesión no están definidas y no se buscan credenciales (D-1) |
| El Oracle del banco es 23 Free con `MAX_STRING_SIZE=STANDARD`; hay también un 11g XE | `docker-compose.bench.yml:115`, `:128` | El caso `EXTENDED` de L4 (`RAW(n)` hasta 32767, `VARCHAR2(32767 CHAR)`) necesita otra base (D-2) |
| Mapas de tipos: 12 ficheros, 2793 líneas | `src/util_bbdd/migrate/_compat/type_map_*.py` | Alcance de TY-11 |
| Transformers por par: 14 ficheros, 2609 líneas (12 pares y 2 auxiliares, uno es `_oracle_strings.py` de la ola 16) | `src/util_bbdd/migrate/transformers/` | Alcance de TY-11 |
| `type_choices.py` tiene 790 líneas y depende de los mapas | `src/util_bbdd/migrate/_compat/type_choices.py` | TY-11 debe dar las mismas elecciones, no solo el mismo DDL |
| Dorados: tabla de mapeos (4060 líneas) e IR de migración por motor | `tests/fixtures/migrate_type_maps.json`, `tests/fixtures/metadata_golden/*_migrate_ir.json` | Puerta de TY-11 |
| No existe `type_engine` en `src/` | — | El interruptor de TY-11 es nuevo (D-4) |
| La puerta de D-06 («cuando P-00, P-01, P-02 y P-05 hayan desplazado el cuello de botella») ya se cumple: P-00, P-02 y P-05 entraron en 9.1.0; P-01 se cerró sin llegar a su puerta | `../2026-12-18-ola15-rendimiento-tipos/TRACEABILITY.md:55-63` | D-06 se puede volver a medir |
| La mejora de pymssql con OPENJSON está medida en la librería (200K filas: 58,9 s → 5,1 s) | `docs/guides/benchmarks.md:68` | Falta medirla frente a pyodbc para decidir W-07 (D13-6) |

## 2. Bloque I · Integración pendiente de la ola 16

| ID | Commit | Cambios | Criterio de aceptación |
|---|---|---|---|
| I-1 | `test(migrate): ENUM con CHECK contra SQL Server y Oracle (L5)` | Parametrizar `test_mariadb_enum_with_check_rejects_other_values` con `mariadb→sqlserver` y `mariadb→oracle`, con la alternativa de cada destino; valor con comilla (`b'c`) y un valor fuera del `ENUM` | Inserta el valor válido; el no válido da `IntegrityError` en los tres destinos |
| I-2 | `test(migrate): RAW y VARCHAR2 largos con MAX_STRING_SIZE=EXTENDED (L4)` | Banco `docker-compose.bench-oracle-extended.yml` (D-2); prueba marcada que exige `UTIL_BBDD_TEST_ORACLE_EXTENDED_URL`: `VARBINARY(3000)` → `RAW(3000)` y `VARCHAR(5000)` con `VARCHAR2(5000 CHAR)` elegido, con inserción de 3000 bytes y 5000 caracteres | Plan con `oracle_max_string_size=32767`, DDL aplicado y datos leídos iguales |
| I-3 | `docs(ai): integración de la ola 16 ejecutada` | `TRACEABILITY.md` de la ola 16 y de esta sesión; `docs/guides/benchmarks.md` (cómo levantar el Oracle `EXTENDED`) | Sin pendientes de integración |

Notas:

- **Base `EXTENDED`.** El cambio a `EXTENDED` es **irreversible** en una base. Se hace en un contenedor y un volumen
  propios, en otro puerto, con un script de arranque: `STARTUP UPGRADE`, `ALTER SYSTEM SET MAX_STRING_SIZE=EXTENDED`
  y `utl32k.sql` en el CDB y en el PDB.
  - Antes, comprobar el valor por defecto de la imagen con `SELECT value FROM v$parameter WHERE
    name = 'max_string_size'`.
  - Si 23 Free ya arranca en `EXTENDED`, basta con el contenedor nuevo, sin script. Esto está sin verificar.
- **Pool de 9.0.1.** Con el banco levantado se puede repetir también `tests/integration/test_pool_overflow_engines.py`,
  el pendiente del hotfix de 9.0.1. No es de la ola 16; entra solo si se aprueba (D-1).

## 3. Bloque R · TY-11 (`/refactor`, sesión propia)

Este plan solo fija las etapas y la puerta; el detalle va en la sesión de `/refactor`.

| Etapa | Qué | Cambia comportamiento |
|---|---|---|
| R-0 | **Inventario** (solo lectura): matriz origen × destino generada desde `migrate_type_maps.json`, más la lista de límites y valores por defecto contradictorios entre pares (p. ej. longitudes máximas o `NUMBER` sin precisión tratados de forma distinta según el origen) | No |
| R-1 | `CanonicalType` inmutable y `EngineCapabilities` por motor y versión (límites de texto y binario, `MAX_STRING_SIZE`, tipos disponibles por versión) | No (solo código nuevo) |
| R-2 | Un lector por motor origen (Oracle, MariaDB/MySQL, SQL Server, PostgreSQL): IR → `CanonicalType` | No |
| R-3 | Un escritor por motor destino: `CanonicalType` + capacidades → tipo destino, avisos y elecciones. Camino `v2` tras el interruptor (D-4) | No: test de equivalencia v1 = v2 |
| R-4 | `v2` por defecto; `v1` se mantiene una versión como respaldo | No (puerta) |
| R-5 | Retirar los mapas y transformers por par (módulos privados `_compat`) | No |

**Puerta de R-3 y R-4**: para cada fila de `migrate_type_maps.json` y cada IR dorado, v1 y v2 dan lo mismo en estos
cinco puntos:

1. DDL;
2. avisos (`code`, nivel, mensaje y `proposals`);
3. `type_choices()` con y sin `oracle_max_string_size`, y con `target_version`;
4. `value_adapters`;
5. `MigrationPlan.fingerprint()`.

Además, `tests/integration/test_dump_type_fidelity.py` debe estar en verde.

**Versiones**: R-1 a R-3 sin release; R-4 en 9.2.x (PATCH), si nada público cambia; R-5 en la versión siguiente.

## 4. Bloque B · Backlog con condición de entrada (Fase B, una sesión por elemento)

Cada elemento tiene **su propia sesión** en `.ai/sessions/` del repositorio indicado, con su PLAN y AUDIT_PLAN, y su
propio commit y versión. Ninguno comparte rama ni release con otro, ni con los bloques I y R. Una sesión solo se abre
cuando se cumple su condición de entrada.

| # | ID | Sesión propuesta | Repositorio | Qué | Flujo | Condición de entrada | Puerta de salida |
|---|---|---|---|---|---|---|---|
| B-1 | W-07 | `AAAA-MM-DD-w07-imagen-odbc` | web (mide con la librería) | Medir INSERT de 200K y 1M filas en SQL Server: pymssql + OPENJSON frente a pyodbc, con `scripts/bench_*.py` | Medición → decisión | Banco de SQL Server disponible (D-1) | Decides si hay imagen ODBC (D13-6 dijo «no» por la EULA de msodbcsql18 y el tamaño) |
| B-2 | D-06 | `AAAA-MM-DD-d06-ruta-sin-pandas` | librería | Volver a medir la ruta sin pandas (método de Q8) sobre 9.2.0 | Spike `perf:` | Cumplida: P-00, P-02 y P-05 en 9.1.0; P-01 cerrada (§ 1) | Mejora clara sobre Q8 (≈15 % en PostgreSQL, 3–7 % en el resto); si no, se cierra |
| B-3 | P-09 | `AAAA-MM-DD-p09-oracle-tuplas` | librería | Tuplas posicionales y `setinputsizes` en `executemany` de Oracle | Spike `perf:` | Banco de Oracle 23 disponible | −10 % en INSERT de 1M en Oracle 23 (A/B alternado) |
| B-4 | P-04 | `AAAA-MM-DD-p04-mssql-python` | librería | Driver `mssql-python` (`bulkcopy`) como extra opcional | Spike → `/new-feature` | Dialecto de SQLAlchemy para `mssql-python` verificado (hoy sin verificar) | −20 % frente a OPENJSON en INSERT de 1M |
| B-5 | P-06 | `AAAA-MM-DD-p06-load-data-local` | librería | `LOAD DATA LOCAL INFILE` opcional en MySQL/MariaDB | `/security-review` → spike | `/security-review` aprobado (`local_infile` solo con opción explícita) | −30 % en INSERT de 1M |
| B-6 | W-11 | `AAAA-MM-DD-w11-carga-gz-parquet` | web | `.csv.gz` y Parquet en la carga; `upload_max_mb` frente a `bulk_max_rows` | `/new-feature` en la web | Plan propio aprobado, con tope de tamaño descomprimido | Suites de la web y carga de 1M filas desde `.csv.gz` |
| B-7 | W-12 | `AAAA-MM-DD-w12-forkserver` | web | `forkserver` con precarga en lugar de `spawn` por job | Spike en la web | Medición del arranque actual de un job (línea base) | Arranque de job −50 % sin fugas de memoria |

Criterio de orden: primero lo que solo mide (B-1, B-2), porque decide si siguen los demás; después las mejoras de
rendimiento por motor (B-3, B-4); P-06 al final, porque exige revisión de seguridad; las de la web, cuando haya plan
propio.

## 5. Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Cómo obtener las URLs del banco para la integración | a) Las exportas tú (`UTIL_BBDD_TEST_*_URL`) antes de I-1; b) me autorizas a componerlas desde `docker-compose.bench.yml` (contenedores de prueba locales) | **a)**. Si es b), dilo expresamente. Aparte: si se repite también la prueba de pool de 9.0.1 |
| D-2 | Base de Oracle `EXTENDED` para I-2 | a) Contenedor y volumen nuevos, en otro puerto; b) convertir el Oracle 23 del banco | **a)**: el cambio es irreversible y b) alteraría las mediciones del banco |
| D-3 | Contradicciones que encuentre R-0 entre pares | a) `v2` las reproduce tal cual y se corrigen después, cada una como `fix:` con CHANGELOG; b) se corrigen dentro del refactor | **a)**: un refactor no cambia comportamiento y la puerta de equivalencia exige v1 = v2 |
| D-4 | Interruptor de TY-11 | a) Privado (constante de módulo o variable de entorno `UTIL_BBDD_TYPE_ENGINE`), sin API nueva → PATCH; b) argumento público `type_engine=` en `MigrationPlanner` → MINOR | **a)** |
| D-5 | Qué sesiones del backlog se abren ahora (cada una por separado) | a) Solo B-1 y B-2 (medir) y decidir el resto con los números; b) todas en orden, una tras otra; c) ninguna hasta terminar R | **a)** |
| D-6 | Orden de los bloques | a) I → R-0 → (R y B-1/B-2 en paralelo); b) I → R completo → B | **a)**: R-0 es solo lectura y B-1/B-2 son mediciones; no se pisan |

## 6. Estrategia de pruebas

- **I**: `pytest -m integration tests/integration/test_migrate_types_e2e.py` con las URLs de D-1. Resultados en
  `build/logs/ola16_pendientes_integracion.txt`. Si no hay URL, las pruebas se saltan y el bloque no se da por
  cerrado.
- **R**: la suite completa en cada etapa, más el test de equivalencia v1 = v2 sobre todos los dorados (§ 3). Dorados
  sin cambios: cualquier diferencia es un error del refactor.
- **B**: protocolo A/B alternado de `docs/guides/benchmarks.md`, con al menos 3 repeticiones por variante.

---

# AUDIT_PLAN

## Riesgos funcionales

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| I-1 descubre que el `CHECK` de SQL Server u Oracle falla con valores con comilla o con mayúsculas | Media | Medio (DDL o datos rechazados) | Es justo lo que busca I-1; si falla, `/hotfix` en 9.2.1 |
| I-2: `VARCHAR2(5000 CHAR)` con texto multibyte pasa de 32767 bytes | Baja | Bajo | Usar 5000 caracteres ASCII y otro caso con `ñ`; el aviso de L3 ya lo advierte |
| R: una diferencia sutil entre v1 y v2 (aviso, orden de `proposals`) cambia la huella de planes guardados | Media | Medio | La puerta compara avisos, elecciones y huella, no solo el DDL |
| R-0 encuentra contradicciones que el usuario quiere corregir ya | Media | Bajo | D-3: se corrigen fuera del refactor, cada una con su `fix:` |
| B: una mejora medida en el banco no se reproduce en el servidor real (red remota, como el MariaDB del volcado `01MA8FB2…`) | Media | Medio | Medir también con latencia (`tc`) o contra el servidor real si el usuario lo autoriza |

## Riesgos técnicos

- **Equivalencia de TY-11**: `type_choices.py` (790 líneas) y `_oracle_strings.py` comparten reglas con los mapas. El
  test de equivalencia debe cubrir `type_choices` con todas las combinaciones de `target_version` y
  `oracle_max_string_size`, no solo los mapas.
- **Tamaño de R**: unas 5400 líneas afectadas. Por eso va por etapas, con `v1` vivo hasta R-4; nunca en un solo commit.
- **Banco `EXTENDED`**: la conversión con `utl32k.sql` tarda y puede fallar en la imagen *slim*. Si no se puede,
  I-2 se documenta como no verificable y se apoya en la documentación de Oracle (como en la ola 16).
- **ADR-006 (web)**: ningún bloque cambia la fijación de la web salvo que R o B publiquen una versión. Entonces se
  sigue `publicar_version.md` de la web.
- **Capas**: R no añade paquetes de primer nivel. Si los añadiera, habría que ejecutar `scripts/gen_arquitectura_capas.py`.

## Riesgos de seguridad

- **D-1**: no se buscan ni se escriben credenciales en el repositorio. Las URLs se pasan por variables de entorno de la
  sesión.
- **P-06**: `local_infile` permite que el servidor pida ficheros del cliente. `/security-review` va antes de cualquier
  código, y la opción es explícita y desactivada por defecto.
- **W-11**: un `.csv.gz` puede ser una bomba de descompresión. Hace falta un tope de bytes descomprimidos y lectura por
  bloques.
- **I-1**: los valores de `ENUM` llegan al DDL como literales escapados (cubierto en AUDIT_CODE de L5). I-1 añade la
  comprobación contra motores reales.

## Simplificaciones posibles

- Si D-1 no se resuelve pronto, I-1 se puede hacer con el banco ya levantado en este equipo, en cuanto haya URLs. I-2
  puede esperar sin bloquear nada.
- R-5 (retirar v1) puede quedarse fuera indefinidamente si `v1` no estorba; el beneficio de TY-11 llega en R-4.

## Veredicto AUDIT_PLAN

**GO_CONDICIONAL**: el plan es ejecutable con las recomendaciones de D-1 a D-6. Nada se implementa hasta la
aprobación. El bloque I no puede cerrarse sin las URLs de D-1.
