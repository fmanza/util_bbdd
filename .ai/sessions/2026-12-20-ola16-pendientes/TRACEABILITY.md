# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-20-ola16-pendientes
- fecha: 2026-12-20
- rama: develop
- skill: new_feature (planificación)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT (bloque I)

## Solicitud recibida
1. (2026-12-20) «Pendiene de la ola 16. PLAN y AUDIT_PLAN»
2. (2026-12-20) «Incluir Backlog con condición de entrada (Fase B), una sesión por elemento:»
3. (2026-12-20) «Sí, apruebo con tus recomendaciones y súbelo. D-1, URLs de los motores de prueba: las sacas tu»

## Contexto aportado
- Ver `00_CONTEXT_SNAPSHOT.md`.

## Resumen de lo ejecutado por la IA
- Contraste con el código: tamaño de mapas (12 ficheros, 2793 líneas) y transformers (14, 2609); integración de L5 solo
  MariaDB → PostgreSQL; Oracle del banco en `STANDARD`; la condición de entrada de D-06 ya se cumple.
- PLAN_AUDIT_PLAN emitido: bloques I (integración), R (TY-11 por etapas R-0 a R-5) y B (Fase B, una sesión por
  elemento, B-1 a B-7); decisiones D-1 a D-6.

- D-1 = b): URLs compuestas en tiempo de ejecución desde las variables de los contenedores del banco (script en el
  scratchpad de la sesión; la clave no se escribe ni se muestra).
- Línea base: `test_migrate_types_e2e.py` 6 passed (`build/logs/ola16_pendientes_integracion_base.txt`).
- I-1 `5edb6ff0`: L5 parametrizado a PostgreSQL, SQL Server y Oracle con valores con comilla y coma: 3 passed.
- I-2 `60c27aba`: Oracle 23.26 aparte (`util_bbdd_bench_oracle_ext`, 51523) convertido a `EXTENDED` en el PDB con
  `utl32k.sql` (sin ORA-); `VARCHAR2(5000 CHAR)`, `RAW(3000)` y `BLOB` aplicados y leídos iguales: 1 passed; sin URL
  se salta.
- Pasada final: 9 passed (`build/logs/ola16_pendientes_integracion.txt`); `zensical build --strict` limpio.
- R-0 (`2726a526`): inventario de tipos en `../2026-12-20-r0-inventario-tipos/` (22 contradicciones reales). De ahí
  salió el hotfix 9.2.1 de C-1 y C-3 (`../2026-12-20-hotfix-921-oracle-tz-interval/`, publicado: PR #47, tag `v9.2.1`).
- B-1 (W-07, util_bbdd_web): medido y cerrado sin cambios en la imagen por decisión del usuario.
- B-2 (D-06): `../2026-12-20-d06-ruta-sin-pandas/`. D-06 cerrada; H-1 (tuplas antes del DataFrame) implementado en
  `../2026-12-20-h1-dataframe-tuplas/` (−33 % PostgreSQL, −20 % MariaDB, −16 % Oracle, −9 % MySQL); H-2 (totales 2–3× Q8)
  pendiente de decisión.
- Decisión del usuario (2026-12-20): «Seguimos con lo pendiente y subiremos tod a una versión». H-1, B-3 y lo que siga
  quedan en `[Unreleased]` hasta una única publicación; con la opción pública de B-3 (D-1 = a) será **9.3.0**.
- B-3 (P-09): `../2026-12-20-p09-oracle-tuplas/`. INSERT de Oracle con tuplas, −23 % en 1M filas con los mismos datos;
  opción `ExecutionOptions.insert_via_tuples_oracle`. Oracle 11 sin probar (sin Instant Client).
- H-2: `../2026-12-20-h2-version-antigua/`. Cerrada: en el mismo entorno, `develop` es más rápida que v0.16.1 en los 5
  motores (−8 % a −33 %); la diferencia con Q8 es del entorno.
- B-4 (P-04), spike: `../2026-12-20-p04-mssql-python/`. Dialecto verificado; `bulkcopy` −21 % pero fuera de la
  transacción; OPENJSON sobre `mssql-python` −14 %. Decisión del usuario: b) admitir `mssql_python` con OPENJSON.
- B-4 (P-04), implementación: driver `mssql_python` (extra `sqlserver-mssql-python`; pymssql sigue por defecto). Con el
  código real, −6 % en 1M filas frente a pymssql (6 rondas alternas; el −14 % del spike era variación entre tandas).
  Hallazgo: UPDATE/DELETE por PK `DATETIME` con milisegundos que no acaban en 0 fallan con pyodbc y mssql_python.
- Fix de ese hallazgo: `../2026-12-20-fix-mssql-pk-datetime/`. PK de fecha comparada en ms con `CAST`, por OPENJSON y
  por la vía fila a fila; 24/24 combinaciones con los tres drivers (antes fallaban 14).
- Golden de metadatos (`tests/fixtures/metadata_golden/{postgresql,mysql,mariadb,sqlserver,oracle}.json`): fallaban los
  cinco desde 9.2.0 porque el IR de `migrate` ganó `enum_values` y `check_values` (L5, `cf9a4598`) sin regenerarlos.
  Regenerados con `UTIL_BBDD_UPDATE_GOLDEN=1` tras comprobar por programa que, sin esos dos campos, son idénticos a los
  anteriores y que los dos valen `None` en todas las columnas (el esquema de prueba no tiene `ENUM`). 46 passed.
- ORA-24816 en Oracle 11: `../2026-12-20-fix-oracle11-clob/`. Los LOB van al final del INSERT y del `SET` en Oracle;
  verificado en Oracle 11.2 thick y 23. Hallazgo previo: 7 tests de `bulk` no pasan en Oracle 11 (pendiente aparte).
- B-5 (P-06): `../2026-12-20-p06-load-data-local/`. `/security-review`: S-1 (MariaDB con `local_infile` activo por
  defecto) remediado en `security(connection)`. Spike: 1M filas, mejor cota −28 % (corte −30 %) → cerrado sin código.
- Contradicciones de R-0: `../2026-12-21-r0-contradicciones/`. Tres olas `fix(migrate)`: DDL inválido o con pérdida
  (`523db00a`), avisos coherentes entre pares (`2496d6b9`) y decisiones de diseño (`54314445`: fracciones, instantes,
  `NCLOB`, elecciones nuevas). C-15, C-19 y C-4b sin cambios; `type_choices` compatible con 9.2.1. En `[Unreleased]`.
- R-1 de TY-11: `../2026-12-21-r1-canonical-type/`. `BIT(n)` de PostgreSQL a MariaDB/MySQL (`08bf9ae2`, en
  `[Unreleased]`), puerta de equivalencia G-1 a G-4 sin BD (`9cedd5ad`) y `migrate/_types/` privado con
  `CanonicalType` y `TypeCapabilities` (`2a8be1cf`). Siguiente: R-2.
- R-2 de TY-11: `../2026-12-21-r2-type-readers/`. Lectores IR → `CanonicalType` (`0e048776`) con sondas gemelas
  (`ad888d93`) y prueba de suficiencia frente a v1 (15 distinciones del origen). Dos incoherencias de v1 anotadas para
  un `fix`. Siguiente: R-3.
- B-6 (W-11, util_bbdd_web): `util_bbdd_web/.ai/sessions/2026-12-21-w11-carga-gz-parquet/`. `.csv.gz` y Parquet en la
  carga, con tope descomprimido medido en la subida (en Parquet, también lo leído sin expandir diccionarios). Puerta:
  1M de filas desde `.csv.gz` en PostgreSQL y MariaDB. Web `d29021c`, en `[Unreleased]`.
- B-7 (W-12, util_bbdd_web): `util_bbdd_web/.ai/sessions/2026-12-21-w12-forkserver/`. `forkserver` con precarga en el
  worker: arranque de job de 3,36 s a 0,16 s (mediana, worker real) y 200 jobs sin fugas. Web `ddda04f`, en
  `[Unreleased]`.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` | aprobado |
| I-1 | `tests/integration/test_migrate_types_e2e.py` | completado |
| I-2 | `tests/integration/test_migrate_oracle_extended_e2e.py`, `docker-compose.bench-oracle-extended.yml`, `scripts/bench_oracle_extended/10-extended.sh` | completado |
| B-2 | `.ai/sessions/2026-12-20-d06-ruta-sin-pandas/` | completado (D-06 cerrada) |
| B-3 | `.ai/sessions/2026-12-20-p09-oracle-tuplas/` | completado (en `[Unreleased]`, 9.3.0) |
| B-4 | `.ai/sessions/2026-12-20-p04-mssql-python/` | completado (en `[Unreleased]`, 9.3.0) |
| Fix PK de fecha (SQL Server) | `.ai/sessions/2026-12-20-fix-mssql-pk-datetime/` | completado (en `[Unreleased]`, 9.3.0) |
| Fix ORA-24816 (Oracle 11) | `.ai/sessions/2026-12-20-fix-oracle11-clob/` | completado (en `[Unreleased]`, 9.3.0) |
| B-5 (P-06) `LOAD DATA LOCAL` | `.ai/sessions/2026-12-20-p06-load-data-local/` | S-1 remediado (9.3.0); B-5 cerrado sin código |
| Contradicciones de R-0 | `.ai/sessions/2026-12-21-r0-contradicciones/` | completado (en `[Unreleased]`, 9.3.0) |
| R-1 de TY-11 | `.ai/sessions/2026-12-21-r1-canonical-type/` | completado (D-4 en `[Unreleased]`, 9.3.0) |
| R-2 de TY-11 | `.ai/sessions/2026-12-21-r2-type-readers/` | completado (sin cambio funcional) |
| B-6 (W-11) | `util_bbdd_web/.ai/sessions/2026-12-21-w11-carga-gz-parquet/` | completado (web, en `[Unreleased]`) |
| B-7 (W-12) | `util_bbdd_web/.ai/sessions/2026-12-21-w12-forkserver/` | completado (web, en `[Unreleased]`) |

## Veredicto final
Veredicto: GO (aprobado el 2026-12-20; D-1 = b, D-2 a D-6 según recomendación)

## Directrices para Futuras IAs
- **[migrate/TY-11]**: la puerta de equivalencia v1 = v2 compara DDL, avisos, `type_choices`, `value_adapters` y huella,
  no solo el DDL: `type_choices.py` y `_oracle_strings.py` comparten reglas con los mapas.
- **[banco/Oracle]**: `MAX_STRING_SIZE=EXTENDED` es irreversible en una base; usar un contenedor y un volumen propios.
- **[banco/Oracle EXTENDED]**: en la imagen gvenzl *slim* basta convertir el PDB (`CLOSE`, `OPEN UPGRADE`,
  `MAX_STRING_SIZE=EXTENDED`, `utl32k.sql`, `OPEN`, `SAVE STATE`) desde `/container-entrypoint-initdb.d`; tarda unos
  2 minutos y no hace falta tocar el CDB.
- **[tests/integración]**: los helpers de `test_migrate_views_e2e` leen la URL del entorno en cada llamada; para otro
  servidor del mismo motor basta `monkeypatch.setenv` dentro del test.
- **[Fase B]**: una sesión por elemento, abierta solo cuando se cumple su condición de entrada (§ 4 del plan).
