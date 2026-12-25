# SESSIONS DIGEST — util_bbdd

Resumen comprimido de todas las sesiones de trabajo.  
**Sesiones hasta 2026-05-28** → archivadas en `.ai/doc_old/sessions/` (detalle completo allí).  
**Sesiones desde 2026-05-31** → activas en `.ai/sessions/`.

Para el índice maestro detallado ver `INDEX.md`. Para decisiones tomadas ver `.ai/DECISIONS_LOG.md`.

---

## FASE 1 — Refactorización inicial (Mar 2026) → `doc_old/`

| Fecha | Sesión | Cambio principal | Estado |
|-------|--------|-----------------|--------|
| 2026-03-22 | Refactor v0.6.0 | Refactorización relaciones N niveles | CLOSED → `doc_old/` |
| 2026-03-24 | Metodología IA + v0.6.1 HTML | Primer slice HTML reports | CLOSED → `doc_old/` |
| 2026-03-25 | Metodología IA + v0.6.2 | Consolidación semántica | CLOSED → `doc_old/` |

---

## FASE 2 — Foundation y reporters (Abr 2026) → `doc_old/`

| Fecha | Sesión | Cambio principal | Estado |
|-------|--------|-----------------|--------|
| 2026-04-10 | v0.6.7 maturity + tech-debt | Refactor facades legacy; release v0.6.7 | CLOSED → `doc_old/` |
| 2026-04-13 | audit-code capabilities | Duplicación `_core` detectada | CLOSED → `doc_old/` |
| 2026-04-13b | tech-debt comparar/ D1-D6 | Gaps multimotor Fases 0-3 | CLOSED → `doc_old/` |
| 2026-04-13c | version-closure v0.6.7 | Release final v0.6.7 | CLOSED → `doc_old/` |
| 2026-04-13d | v0.6.8-dev init | Phase 4 L1/L2/L3 planificadas | IN_PROGRESS → `doc_old/` |
| 2026-04-14 | SchemaDiff reporters | HTML/Excel/Word/Markdown en `comparar/reporters/` | CLOSED → `doc_old/` |
| 2026-04-15/16 | Reporters OOP + SQL | SqlDiffReporter 7 dialectos; HTML Mermaid tabbed | CLOSED → `doc_old/` |
| 2026-04-16d | Excepciones comparar/ | `ComparerError` + 3 subclases | CLOSED → `doc_old/` |
| 2026-04-18 | Logging typed 36 clases | v0.6.8 Phase 4B logging completo | CLOSED → `doc_old/` |
| 2026-04-20 | Refactor managers/ | `MetadataRequestBuilder`, `CharsetCollationParser`, `DDLNormalizer` (v0.6.9) | CLOSED → `doc_old/` |
| 2026-04-21 | Legacy cleanup | 31 funciones deprecated eliminadas | CLOSED → `doc_old/` |
| 2026-04-21b | tech-debt inventario | 21 ítems `comparar/+doc/`; plan Fases 1-3 | CLOSED → `doc_old/` |
| 2026-04-21c | Refactor estructural comparar/ | RoutineFetcherRegistry, DdlNormalizer, ports split | CLOSED → `doc_old/` |

---

## FASE 3 — DDL Migration + Documentación (May 2026 parte 1) → `doc_old/`

| Fecha | Sesión | Cambio principal | Estado |
|-------|--------|-----------------|--------|
| 2026-05-02 | Documentation Fases 1-6 | SyncDatabaseManager piloto; docs funcional+técnica+ejemplos | CLOSED → `doc_old/` |
| 2026-05-14 | config_review IA | 7 refs `project_copy` eliminadas; Python 3.12+ | CLOSED → `doc_old/` |
| 2026-05-14b | docs-audit 11 hallazgos | Extras pip reales; arquitectura real; v0.8.0 | CLOSED → `doc_old/` |
| 2026-05-18 | migrate/ Oracle→MariaDB | Pipeline 3 capas; 30+ tipos; 82 tests; docs | CLOSED → `doc_old/` |
| 2026-05-19 | migrate/ refactor prod | `int_display_width`; FK externas; PK→AUTO_INCREMENT | CLOSED → `doc_old/` |
| 2026-05-19b | reporters complejidad | `markdown.py` 25→≤2; `text.py` 22→≤2 | CLOSED → `doc_old/` |
| 2026-05-19c | emitter refactor | `_topological_sort` 29→0 | CLOSED → `doc_old/` |
| 2026-05-19d | docs-audit migrate/ | 2 L1 + 5 L2 aplicados; typo "pérdida" | CLOSED → `doc_old/` |
| 2026-05-19g | hotfix NUMBER PK v3 | NUMBER PK→INT(11) AUTO_INCREMENT definitivo | CLOSED → `doc_old/` |
| 2026-05-20 | migrate/ Oracle→SQLServer | `OracleToSQLServerTransformer`; 113 tests | CLOSED → `doc_old/` |
| 2026-05-20b | migrate/ Oracle→PostgreSQL | SERIAL/BIGSERIAL; `pg_schema`; 122 tests | CLOSED → `doc_old/` |
| 2026-05-20c | migrate/ vistas 3 targets | `CanonicalView` IR; `rewrite_oracle_view()`; 93 tests | CLOSED → `doc_old/` |
| 2026-05-20d | migrate/ MariaDB→Oracle/SS/PG | `MariaDBSchemaExtractor`; 177 tests | CLOSED → `doc_old/` |
| 2026-05-21 | migrate/ SQLServer→3 targets | Completa matriz 3×3; ~184 tests | CLOSED → `doc_old/` |
| 2026-05-21b | migrate/ PostgreSQL→3 targets | Completa matriz 4×3 (12 flujos); 205 tests | CLOSED → `doc_old/` |
| 2026-05-21c | tech-debt migrate/ P1-P2 | 8 bugs (SEQ/TRG duplicados, FK RESTRICT, etc.) | CLOSED → `doc_old/` |
| 2026-05-21d | SQL desacoplado extractors | `migrate/sql/` creado (luego eliminado en 2026-05-22) | CLOSED → `doc_old/` |
| 2026-05-21e | docs full audit 6 fases | 72 ficheros verificados; nav sincronizado | CLOSED → `doc_old/` |
| 2026-05-21f | hotfix MariaDB charset crash | `SET NAMES 'binary'` vía SQL; 18 tests | CLOSED → `doc_old/` |
| 2026-05-21g | hotfix PostgreSQL schema | `schema` campo añadido a config + conninfo | CLOSED → `doc_old/` |
| 2026-05-21h | tech-debt metadata async | `get_running_loop`; SqlServerAsyncAdapter Protocol | CLOSED → `doc_old/` |
| 2026-05-22 | comparar/ short report names | `_build_short_label()`; IP último octeto; 11 tests | CLOSED → `doc_old/` |
| 2026-05-22b | comparar/ IP hostname | IPv4 último octeto en labels | CLOSED → `doc_old/` |
| 2026-05-22c | hotfix package-data templates | `diff_report.html.j2` ausente en wheel | CLOSED → `doc_old/` |
| 2026-05-22d | governance IA metadata rules | REGLAS #1–#6 metadata access formalizada | CLOSED → `doc_old/` |
| 2026-05-22e | migrate/ routines | `CanonicalRoutine` IR; 4 extractores+emisores; 67 tests | CLOSED → `doc_old/` |
| 2026-05-22f | hotfix masked_pass | password con `@` enviaba `***` al servidor | CLOSED → `doc_old/` |
| 2026-05-22g | hotfix sqlserver routines | `execute()` API inválida → `_query()`; 4 tests | CLOSED → `doc_old/` |
| 2026-05-22h | hotfix mariadb autoincrement | AUTO_INCREMENT siempre `INT(11)` | CLOSED → `doc_old/` |
| 2026-05-22i | hotfix PythonFinalizationError | `sys.is_finalizing()` guard en pool PG | CLOSED → `doc_old/` |
| 2026-05-22j | reporters rutinas | Markdown+Text con body PROCEDURE/FUNCTION | CLOSED → `doc_old/` |
| 2026-05-22k | hotfix sqlserver tests | Tests reescritos tras cambio API routines | CLOSED → `doc_old/` |
| 2026-05-22l | PACKAGE BODY Oracle | `_fetch_routine_body("PACKAGE BODY")`; source info | CLOSED → `doc_old/` |
| 2026-05-22m | hotfix SS FUNCTION | `sys.objects FN/IF/TF`; 3 tests | CLOSED → `doc_old/` |
| 2026-05-22n | hotfix package member body | `_emit_create_routine` return anticipado eliminado | CLOSED → `doc_old/` |
| 2026-05-24 | hotfix Oracle routine exact copy | Body verbatim sin CREATE OR REPLACE | CLOSED → `doc_old/` |
| 2026-05-25 | dump/ módulo nuevo | `DumpOrchestrator`, `DumpPlanner`, `DumpReporter`; 50 tests; docs | CLOSED → `doc_old/` |
| 2026-05-25b | bulk override_identity | `OVERRIDING SYSTEM VALUE` PG GENERATED ALWAYS | CLOSED → `doc_old/` |
| 2026-05-25c | migrate oracle_identity_mode | `sequence_trigger` vs `identity_by_default_on_null` | CLOSED → `doc_old/` |
| 2026-05-25d | bulk sqlserver IDENTITY INSERT | `SET IDENTITY_INSERT ON/OFF` automático | CLOSED → `doc_old/` |
| 2026-05-25e | bulk exclude_autoincrement_pk | Excluye PK autoincremental del INSERT | CLOSED → `doc_old/` |
| 2026-05-26 | bulk audit+fix | Bug inmutabilidad DataFrame; timing; dead code | CLOSED → `doc_old/` |
| 2026-05-26b | dump tech-debt D1-D8 | Import circular→`_models.py`; quoting→`_sql_utils.py` | CLOSED → `doc_old/` |
| 2026-05-26c | dump audit+fix | `_disabled_pg` tracking; FK BFS; Oracle batch | CLOSED → `doc_old/` |
| 2026-05-26d | BulkInserter Protocol | `dump/_protocols.py`; desacopla dump de BulkCrud | CLOSED → `doc_old/` |
| 2026-05-26e | dump+comparar audit | B1-B3 quoting, NULL DDL, default guard | CLOSED → `doc_old/` |
| 2026-05-26f | comparar audit+fix | FK anónimas; SS functions; PG overloads; password `@` | CLOSED → `doc_old/` |
| 2026-05-26g | comparar tech-debt D1-D12+N1-N19 | TC006/RUF/BLE001/PERF401/TID252; 279 tests | CLOSED → `doc_old/` |
| 2026-05-26h | tech-debt cross dump+comparar | CP1-CP4, RF1-RF2, ciclos FK PG BFS; S3776 | CLOSED → `doc_old/` |
| 2026-05-28 | hotfix migrate routine header | `-- PROCEDURE: name` antes del NOTE | CLOSED → `doc_old/` |

---

## FASE 4 — Performance + Estabilización (May-31 – Jun-05 2026) → ACTIVAS

| Fecha | Sesión | Cambio principal | Estado |
|-------|--------|-----------------|--------|
| 2026-05-31 | dump cross-engine + DumpAuditSummary | 6 bugs cross-engine; `DumpAuditSummary` dataclass; 3440 passed | CLOSED |
| 2026-05-31b | perf bulk/dump | hot-path triple str-key; `fast_executemany`; `execute_values`; TRUNCATE híbrido SS | CLOSED |
| 2026-05-31c | dump performance | Identity Map `_table_cache`; `bulk_session(atomic=True)`; `collect_row_counts` | CLOSED |
| 2026-05-31d | hotfix Oracle DEFAULT doble comillado MariaDB | Strip comillas externas en `_format_default` | CLOSED |
| 2026-05-31e | hotfix mismo DEFAULT PG+SS | Mismo fix en `postgresql.py` y `sqlserver.py` | CLOSED |
| 2026-05-31f | PKSequenceSyncer | Auto-sync contadores PK tras bulk; 4 motores; 28 tests | CLOSED |
| 2026-06-01 | dump comparator columns case-insensitive | `_compare_columns_from_raw` case-insensitive; 5 tests | CLOSED |
| 2026-06-01b | dump sin comparación de esquemas | Eliminada cascada N+1 `SchemaComparator.compare()` | CLOSED |
| 2026-06-01c | v0.9.0 palancas rendimiento | `commit_every_n_chunks`, `IndexManager`, `ParallelBulkLoader`, `bulk_insert_from_chunks`; v0.9.0 | CLOSED |
| 2026-06-01d | v0.10.0 fast paths INSERT | `PostgresCopyStrategy` (~10×); `MySQLMultiRowInsertStrategy`; `InsertStrategyResolver`; v0.10.0 | CLOSED |
| 2026-06-01e | SonarQube+Pylance fixes | S1244 float; reportArgumentType; BLE001 async | CLOSED |
| 2026-06-01f | SQL template caching MySQL | `_sql_template_cache` por `(num_rows, cols_tuple)`; 5-20% mejora; 11 tests | CLOSED |
| 2026-06-01g | MySQL variables auto-config | `MySQLVariableValidator`, `MySQLOptimalConfig`, `__validate_mysql_config()`; 26 tests; PR #18 | CLOSED |
| 2026-06-02 | maintenance_scope bug crítico | `RuntimeError` explícito sin `bulk_session`; PG superuser fix | CLOSED |
| 2026-06-02b | RangePartitioner + métricas | `PartitionResult`, `ParallelLoadResult`; `maintenance_scope` por worker | CLOSED |
| 2026-06-02c | Paralelismo safe + HashPartitioner | `_resolve_max_workers` acota pool_size; constraints one-time DDL; 77 tests; 3826 passed | CLOSED |
| 2026-06-03 | Estándar documental v2 | 5 arquetipos × 5 secciones; 7 nav; autodoc alias fix; `mkdocs build --strict` 0 errores | CLOSED |
| 2026-06-04 | hotfix MariaDB collation UCA1400 | `DEFAULT_COLLATION` → `utf8mb4_uca1400_ai_ci`; MariaDB ≥ 10.10 | CLOSED |
| 2026-06-04b | Zenical migration impl. | `zensical.toml` 634L; CI/CD; instrucciones IA; rama `migrate/zenical-pure` lista | CLOSED |
| 2026-06-05 | Bootstrap IA cross-project | `.github/prompts/bootstrap_ai_config.prompt.md`; modelo PULL; 5 plataformas; commit `cd22520` | CLOSED |
| 2026-06-05b | `--verify-tools` + `--verify-build` | Modificadores Documentation Generator; `docs/doc_verification_guide.md` | CLOSED |

---

## FASE 5 — Reglas de dependencia y capas (Sep 2026) → ACTIVAS

| Fecha | Sesión | Cambio principal | Estado |
|-------|--------|-----------------|--------|
| 2026-09-21 | Regla #6: capas estrictas y ciclo `connection`⇄`factory` | Ciclo eliminado reescribiendo `UpdateAutoIncrement` (`Engine`, Inspector; commit `92e6c7c`); Regla #6 con 7 capas (`LAYER` como fuente única) y guarda `test_architecture_import_rules.py`; `metadata`/`analysis`/`doc` dependen de Protocols y solo el `__init__` raíz importa `managers`; capas sin commitear | IN_PROGRESS |
| 2026-09-23 | Performance audit de `bulk/` | Solo lectura con benchmarks SQLite 1K–1M; veredicto SIGNIFICATIVO; P-05 DELETE SQL Server >2100 parámetros (hotfix pendiente), vía MySQL multi-fila 8× más lenta que PyMySQL nativo, fast_executemany inefectivo en INSERT MSSQL, normalización = 62 % del INSERT | CLOSED |
| 2026-09-24 | Banco de pruebas bulk (Fase 0) | `scripts/bench_bulk.py` + `docker-compose.bench.yml` + tests de integración por motor (P-05 como xfail estricto); línea base con 6 motores reales (P-02 ~2× y P-04 confirmados; nuevo P-17 SQL Server+pymssql) | CLOSED |
| 2026-09-24 | Hotfix P-18 + P-01 (SQL Server + pyodbc) | fast_executemany vía dialecto en lugar de listener: UPDATE con DATETIME corregido e INSERT ~12× | CLOSED |
| 2026-09-24 | Hotfix P-05 (DELETE en SQL Server) | Troceo ≤ 2000 parámetros y PK compuesta sin constructor de fila; DELETE 1M con pyodbc en 8,9 s | CLOSED |
| 2026-09-24 | Refactor P-02 (INSERT MySQL/MariaDB + PyMySQL) | executemany del driver sin tipos: ~2,1× con valores idénticos; nuevo P-19 (UPDATE corrompe JSON) | CLOSED |
| 2026-09-24 | Hotfix P-19 (JSON serializado dos veces) | Columnas JSON enlazadas sin procesador: UPDATE PG/MySQL/SQLite e INSERT SQLite corregidos; nuevo P-20 (generar_sql con JSON) | CLOSED |
| 2026-09-24 | Hotfix P-22 (filas en la tabla equivocada, MySQL/MariaDB) | Clave de caché de plantillas con la tabla; nuevo P-21 (UPDATE BLOB UTF-8) | CLOSED |
| 2026-09-24 | Feature P-04 (UPDATE vía tabla temporal, MySQL/MariaDB) | `update_via_staging=True` por defecto: ~12,5× con estado final idéntico | CLOSED |
| 2026-09-24 | Fallback `update_via_staging` + hotfix P-21 (binarios UTF-8) | Sin privilegio → UPDATE fila a fila con WARNING; bytes UTF-8 intactos en columnas binarias (6 motores) | CLOSED |
| 2026-09-24 | Refactor P-03 (preparación por columnas) | Resultado idéntico; preparación 2,9× (~5,6 s menos por millón de filas en todos los motores) | CLOSED |
| 2026-09-24 | P-17 descartada (pymssql `bulk_copy`) | No aplica CHECK/FK; se recomienda pyodbc + ODBC 17/18 con un INFO en el log | CLOSED |
| 2026-09-24 | Hotfix P-20 (generar_sql con JSON) | JSON como literal de cadena; nuevo P-23 (`%` duplicados en el SQL generado) | CLOSED |
| 2026-09-24 | Hotfix P-23 (`%` en el SQL generado) | Duplicación deshecha en PostgreSQL y MySQL/MariaDB; nuevo P-24 (generar_sql con Oracle por service_name) | CLOSED |
| 2026-09-24 | Hotfix P-24 (nombre del fichero de generar_sql) | Oracle por service_name y SQLite con ruta absoluta corregidos | CLOSED |
| 2026-09-24 | Cierre de versión v0.12.0 | CHANGELOG `[0.12.0]` + `pyproject.toml`; checklist verde (4558 passed / 68 skipped, build 0.12.0) | CLOSED |
| 2026-09-24 | Refactor P-09 + copia superficial | UPDATE solo con PK + columnas actualizables (3,1×); nuevos P-25 y P-26 | CLOSED |
| 2026-09-24 | Hotfix P-25 + P-26 | Alias de PK sin colisión; DELETE dentro de `bulk_session`; nuevo P-27 CRÍTICA (PostgreSQL + `commit_every_n_chunks`) | CLOSED |
| 2026-09-24 | Hotfix P-27 (PostgreSQL + `commit_every_n_chunks`) | Transacción iniciada antes del cursor del driver: 0/10 → 10/10 filas (psycopg 3 y psycopg2); nuevo P-28 | CLOSED |
| 2026-09-24 | Hotfix P-28 (errores del driver en PostgreSQL) | `IntegrityError`/`OperationalError` de SQLAlchemy; `ParallelBulkLoader` anota el error de la partición en lugar de abortar | CLOSED |
| 2026-09-24 | Hotfix P-13 (límite de parámetros) | INSERT multi-fila y DELETE troceados a ≤ 65.535 parámetros (MariaDB + conector `mariadb`) | CLOSED |
| 2026-09-24 | P-10 (DELETE de PostgreSQL por arrays) | `ANY` / `unnest`: 2,3–2,8× con psycopg 3 y 24–27× con psycopg2 | CLOSED |
| 2026-09-24 | P-06 (`generar_sql` por plantilla) + fix P-29 | 17–50× con salida idéntica; sin RETURNING/OUTPUT en el INSERT generado; `%(nombre)s` conservado | CLOSED |
| 2026-09-24 | P-07 (por bloques) | Memoria adicional con 200K filas 70–176 MB → 4–7 MB, mismo tiempo | CLOSED |
| 2026-09-24 | P-08 descartado | Coste por partición < 2%; escalado 1,6–3,9× con 4 hilos (SQLite no escala) | CLOSED |
| 2026-09-24 | Hotfix loader + paquete de tests | `partition_errors` recoge cualquier excepción; `metadata/__init__.py` deja de tapar el driver `mariadb` | CLOSED |
| 2026-09-24 | Cierre de versión v0.13.0 | CHANGELOG `[0.13.0]` + `pyproject.toml`; checklist verde (4727 passed / 164 skipped, build 0.13.0, integración 162/24) | CLOSED |
| 2026-09-24 | Independencia de los contenedores del banco | Puertos en `127.0.0.1` y configurables; base `bench` en SQL Server; plantillas de URLs; fixtures de `localhost:5432` eliminadas; `postgres_db` intacto | CLOSED |
| 2026-09-24 | Saltos y aviso de la suite | Aviso (`__del__` de Oracle) y test de `matplotlib` corregidos; sin saltos "no aplica"; MariaDB `bench` con permisos `zz_util_bbdd_*`; 0 avisos; con URLs 0 saltos y 0 errores | CLOSED |
| 2026-09-24 | Avisos de `mkdocs --strict` | Referencias a `INSTALLATION.md`/`ROADMAP.md` con el nombre exacto; mkdocs y zensical estrictos limpios; test de enlaces | CLOSED |
| 2026-09-24 | audit_code de bulk + hotfix 1–3 | `chunk_size` validado; `maintenance_scope` no oculta errores y restaura con `commit_every_n_chunks`; loader sin conexión retenida; 4–8 pendientes | CLOSED |
| 2026-09-24 | Hotfix hallazgos 4–8 (+9) | Loader con tabla reflejada; `pk_sync` en PostgreSQL/Oracle (Oracle nunca funcionaba); nombre de fichero saneado; DELETE con `commit_every_n_chunks`; `DISABLE KEYS` solo MyISAM/Aria | CLOSED |
| 2026-09-25 | Cierre de versión v0.14.0 | CHANGELOG `[0.14.0]` + `pyproject.toml`; checklist verde (4783/160, con URLs 4943/0, build 0.14.0, docs estrictas sin avisos) | CLOSED |
| 2026-09-25 | Serialización SQL (P-31 a P-34) | `generar_sql` ~2,5× más rápido con el mismo SQL: 1M filas INSERT 12,6 → 4,9 s; P-35 descartado tras medir | CLOSED |
| 2026-09-25 | Hotfix literales binarios (C-1/P-30) | Literal hexadecimal por motor; Oracle corrompía `b"abc"` sin avisar; 9/9 en los 6 motores | CLOSED |
| 2026-09-25 | Cierre de versión v0.15.0 | CHANGELOG `[0.15.0]` + `pyproject.toml`; checklist verde (4938/165, build 0.15.0, docs estrictas sin avisos); tag `v0.15.0` | CLOSED |
| 2026-09-25 | Auditoría delta de `dump` + banco real | `scripts/bench_dump.py` real; línea base v0.15.0 en 6 motores; PD-01…PD-09 abiertos | CLOSED |
| 2026-09-25/26 | Hotfixes PD-01…PD-12 | 12 fallos de `dump`/`bulk` corregidos y verificados en servidores reales | CLOSED |
| 2026-09-26 | Fase 1 de rendimiento (Q1–Q4) | Oracle `arraysize` −29 %; cursor de servidor (memoria −60/−81 %); solape lectura/escritura −15/−29 %; guía de rangos | CLOSED |
| 2026-09-26 | MariaDB Connector/Python (PF-09) | `executemany` del driver con tipos uniformes: `dump` 80 → 29 s | CLOSED |
| 2026-09-26 | Fase 2 (Q5, Q6, 2.3) + 3.4 | `write_batch_size` (PG −22 %); guía `manage_indexes`; aviso LOB; resumen de auditoría incremental; Q9 replanteado | CLOSED |
| 2026-09-26 | Cierre de versión v0.16.0 | CHANGELOG `[0.16.0]` + `pyproject.toml`; checklist verde (5054/165; integración 303/0; build 0.16.0; docs estrictas); tag `v0.16.0` | CLOSED |
| 2026-09-26 | Tests de integración de `dump` | 28 tests contra 5 servidores (origen PostgreSQL); 17 fallan con v0.15.0; hallazgo PD-13 | CLOSED |
| 2026-09-26 | Hotfix PD-13 + audit-code + A1–A3 | DECIMAL exacto con pymssql; auditoría independiente (APROBADO CON CONDICIONES) y sus 3 hallazgos corregidos | CLOSED |
| 2026-09-26 | Cierre de versión v0.16.1 | CHANGELOG `[0.16.1]` + `pyproject.toml`; checklist verde (5067/193; integración 331/0; build 0.16.1); tag `v0.16.1` | CLOSED |
| 2026-09-26 | Q8: medición de la etapa pandas | Cota de la ruta sin pandas ≈ 1,7–2,0 s por 3,5M filas (PG ≈ 15 %, resto 3–7 %); aparcado | CLOSED |
| 2026-09-26 | Q9: FK por esquema en SQL Server | `sys.foreign_keys` en una consulta para el orden de carga y la limpieza; 200 tablas 33,9 → 15,8 s; SQL en `metadata/sqlserver` | CLOSED |
| 2026-09-26 | Q9b: reflexión sin FK | `BulkCrud(reflect_foreign_keys=False)` en dump (SQL Server 32 → 16 ms/tabla); 200 tablas 15,8 → 14,3 s (−58 % vs v0.16.1) | CLOSED |
| 2026-09-26 | 3.3: Oracle APPEND_VALUES | Descartada: +20 % sin commit por lote; con commit por lote las tablas crecen 10–127× | CLOSED |
| 2026-09-26 | Cierre de versión v0.17.0 | CHANGELOG `[0.17.0]` + `pyproject.toml`; checklist verde (5079/199; integración 338/0; build 0.17.0); enlaces de CONSTRAINTS_AUDIT_INDEX corregidos; tag `v0.17.0` | CLOSED |
| 2026-09-26 | Refactor de reutilización bulk/dump + fix DumpConfig | R1–R10 sin cambios funcionales (código movido idéntico por AST, sabotaje por punto de uso); `DumpConfig` valida antes de vaciar el destino | CLOSED |
| 2026-09-26 | Cierre de versión v0.17.1 | CHANGELOG `[0.17.1]` + `pyproject.toml`; checklist verde (5089/199; integración 338/0; build 0.17.1); `[Unreleased]` históricos corregidos; tag `v0.17.1` | CLOSED |
| 2026-09-26 | Cierre de versión v0.17.2 | R11, R12, R14 sin cambios funcionales; fix de `rows_committed`; checklist verde (5095/199; integración 338/0; build 0.17.2); tag `v0.17.2` | CLOSED |
| 2026-09-27 | Cierre de versión v0.17.3 | R15 y R16 sin cambios funcionales; plan de reutilización de bulk/dump completo; checklist verde (5095/199; integración 338/0; build 0.17.3); tag `v0.17.3` | CLOSED |
| 2026-09-27 | Pendientes de bulk/dump → v0.17.4 y v0.18.0 | fix de `rows_committed` con DELETE en la sesión; regla de pool `size + max_overflow` con una conexión por worker; `rows_committed` con DELETE; `AuditError` bajo `DatabaseException`; `BulkInserter` retirado (incompatible) | CLOSED |
| 2026-09-28 | Exportación de informes → v0.18.3 | El Excel de `dump` no se generaba: CSV de auditoría re-guardado fuera de la librería (líneas entre comillas) → `KeyError 'timestamp'` tras la carga. Resumen tolerante, `DumpReportError.result`, CSV con cabecera no válida apartado, lock del CSV sin `resolve()` (perdía filas en Windows), `_core/export_safety` en los informes Excel y Word; checklist verde (5288/199) | CLOSED |
| 2026-09-28 | Revisión de la configuración IA | Commands finos sobre prompts gemelos, `/performance-audit-constraints`, tipos de commit ampliados, `DOCUMENTATION_STANDARD` canónico, `applyTo` sobre rutas reales, `.claude/settings.json` versionado; 12 ficheros retirados | CLOSED |
| 2026-09-29 | Revisión de documentación y hotfixes → v0.18.4 | README al día; `docs/` a minúsculas con guion bajo; Pages roto desde `11fb9f8` (deploy sin build); ZIP offline de Releases sin `start-server.py`; `docs-zip-release.yml` nunca ejecutado por YAML inválido; checklist verde (5295/199) | CLOSED |
| 2026-09-29 | Motor MySQL propio + hotfixes → v0.19.0 | `mysql` con PyMySQL/aiomysql (MariaDB ya usaba Connector/Python en sync); adapters por registro; `migrate` 20 pares; 6 defectos previos hallados al probar contra servidores reales (incl. pool PostgreSQL sin `sslmode`); checklist verde (5483/205, integración 344) | CLOSED |
| 2026-09-30 | Vistas de migrate + auditoría de migrate → v0.20.0 | Vistas reescritas con sqlglot (V0 spike → V1–V4, `validate_views`, `CONNECT BY` → CTE); auditoría de `migrate/` contra el banco: `execute()` solo funcionaba hacia MySQL (A1) y 8 defectos más del DDL (A2–A9, B1), todos con test-first en el e2e de 20 pares; plan de deuda D1–D3 para 0.21.0 | `2026-09-29c-migrate-views`, `2026-09-29d-migrate-audit` |
| 2026-09-30 | Deuda de migrate + auditoría → v0.21.0 | D1 extractores por schema (823 → 8 consultas; destapó un producto cartesiano en las FK compuestas de Oracle → hotfix); D2 `oracle_type` → `source_type` + `category` (corte directo con guía de migración); D3 comentarios desde/hacia PostgreSQL y SQL Server; auditoría de la 0.21.0: comentarios recortados al límite del destino (C1), filas por tabla sin distinguir mayúsculas (H1), tabla sin columnas = ERROR (H2) | `2026-09-30-migrate-d1-extract-batching`, `2026-09-30b`…`2026-09-30d` |
| 2026-09-30 | Deuda de la 0.21.0 + auditoría → v0.22.0 | E3 `CONNECT BY` (`AND LEVEL <= n`, `CONNECT_BY_ISLEAF`, `NOCYCLE` hacia PostgreSQL con array de antepasados, comparado con Oracle); E2 comentarios de vistas; E1 `MigrationWarning.code`; auditoría: `NOCYCLE` con claves VARCHAR/NUMERIC (C1) y NULL (C2), `SELECT *` en jerarquías (H1), emisión idempotente (L1), guardián de códigos (L2) | `2026-09-30e`…`2026-09-30h` |
| 2026-10-01 | Deuda de la 0.22.0 → v0.23.0 | F2 `CONNECT_BY_ISCYCLE` (semántica medida en Oracle); F3 `NOCYCLE` hacia MySQL/MariaDB/SQL Server con `_KeyPath` por destino y búsqueda binaria; F1 `ORDER SIBLINGS BY` (CTE de hermanos + `cb_order`); F4 comentarios de rutinas; hotfix `exp.Expr`; R4 (rutinas no ejecutables) confirmado y pendiente | `2026-10-01-migrate-connect-by-3`, `2026-10-01b`, `2026-10-01c` |
| 2026-10-01 | Hotfixes → v0.23.1 | R4: rutinas en `execute()` (`CREATE` reconstruido en MySQL/MariaDB, nombre y `CREATE OR REPLACE` en Oracle, rutinas de otro dialecto comentadas); firma de `on_post_build` del plugin ZIP; rutinas de Oracle con nombre y owner en los adaptadores de metadatos; MySQL del banco con `--log-bin-trust-function-creators=1` | `2026-10-01d`…`2026-10-01f` |
| 2026-10-01 | Performance-audit de bulk → v0.24.0 | Auditoría por objetivos (1M filas, 6 motores; SIGNIFICATIVO) e implementación de las Fases 0–2: UPDATE PG por staging 2,4×, DELETE SQL Server con OPENJSON 3,4× (10K 20×), INSERT por tuplas, nota de lote en errores, reintentos por código + backoff, `*_from_chunks`, checkpoints y reanudación, `ParallelBulkLoader.update/delete`; deadlock InnoDB en DELETE paralelo → 2 reintentos mínimos | `2026-10-01h` |
| 2026-10-01 | B-04, audit-code y hotfix → v0.25.0 | Lote por motor y operación (`chunk_size=None`: PG INSERT −15 %, DELETE −11 %, SQL Server DELETE −20 %; tope de 5000 en `DELETE … IN` de MySQL/MariaDB); audit-code de Fases 0–2 + B-04 RECHAZADO por A1 (OPENJSON borraba filas no pedidas con claves fuera del tipo de la PK, en la 0.24.0) y A2 (lock wait de `mariadb` sin reintento) → hotfix con test-first | `2026-10-01i`, `2026-10-01j` |
| 2026-10-02 | rejects_scope y audit-code de isolate → v0.28.0 | Deuda «`_tag_rejects` privado usado por el loader» → `BulkCrud.rejects_scope`; al analizarlo, bug de la 0.27.0 con `disable_constraints` (posición y `max_rejects` por chunk); audit-code de `isolate` de extremo a extremo: B-1 a B-4 + dos abiertos de la 0.27.0 | `2026-10-02`, `2026-10-02b` |
| 2026-10-02 | Módulo de auditoría centralizado → v0.29.0 | Prompt `audit_module` + inventario `INV-*` de la auditoría de `bulk`/`dump`/`migrate`; paquete `util_bbdd.audit` (capa 3, ADR-002) en fases F0–F5 con CSV congelado byte a byte; `/audit-code` (APROBADO CON CONDICIONES, 4 hallazgos corregidos) y endurecimiento de la construcción de eventos en los 4 emisores | `2026-10-02c`, `2026-10-02d` |
| 2026-10-03 | Auditoría de `comparar` → v0.30.0 | `/audit-code` de `comparar` (RECHAZADO: routines, mayúsculas entre motores, SQL inválido e inyectable) y tres entregas: fix B1–B7/S1, perf con `get_multi_*` y consultas por schema (PG ×28, Oracle ×20, SQL Server ×14), refactor (`_ddl.py`, SQL a `metadata`, tipos); FKs e índices con nombre generado; hotfix de `fetch_routines_sql` (agregados); `scripts/bench_compare.py` | `2026-10-02g` |
| 2026-10-03 | Centralización de metadatos → v0.31.0 | `/metadata-centralization` (PLAN/AUDIT_PLAN, ADR-003) e IMPLEMENT por grupos: hotfixes H-10/H-17, `CatalogSource`/`SchemaSnapshot` y `CatalogDialect` de 6 motores, consumidores migrados (C1–C5, D1–D2, E1), `get_*` tipados y retirada de registry, adaptadores, cachés y Redshift/Snowflake (E2a–E2d), trinquete a cero (G2), ADR publicado (H); `/audit-code` APROBADO CON CONDICIONES → F1/F2 corregidos | `2026-10-03-metadata-centralization` |
| 2026-10-01 | MariaDB Connector/Python y audit-code → v0.27.1 | El driver por defecto de la librería para MariaDB no se probaba (banco con PyMySQL): motor `mariadb_connector` en la integración y el banco (INSERT 1,9×, UPDATE 1,67×); ORA-03106 reproducido en 3 versiones de oracledb; audit-code de la 0.27.0: M-1 conciliación, B-1, B-2 | `2026-10-01v` a `2026-10-01z` |
| 2026-10-01 | Pendientes de bulk → v0.27.0 | Escalado de `ParallelBulkLoader` re-medido (la guía daba 2,6× en PostgreSQL de antes de B-03/B-04; hoy 1,05×); spike S-5 `batcherrors` (datos idénticos, ORA-03106 en UPDATE con LOB); `isolate` en Oracle por `batcherrors`, en `ParallelBulkLoader` (columna `particion`, sin reintento con rechazos) y en `dump` (tabla `success` con `rows_rejected`) | `2026-10-01p` a `2026-10-01u` |
| 2026-10-01 | Fase 3 de bulk → v0.26.0 | P-1 filtro de OPENJSON por columna (2,47 → 2,17 s); spikes S-1..S-4; `prefetch_blocks` (opt-in); `on_error="isolate"` con CSV de rechazos (opt-in); audit-code: M-1 (fallo del CSV de rechazos) y B-1/B-3/B-4 (XACT_ABORT ON, sqlite3 `autocommit=True` perdía filas, lock y cabecera del CSV) | `2026-10-01l`, `2026-10-01m`, `2026-10-01n`, `2026-10-01o` |
| 2026-10-01 | Deuda del audit-code → v0.25.1 | A3: `*_from_chunks` dentro de un `bulk_session` abierto → `RuntimeError`; A4: nota del COMMIT periódico fallido sin culpar al lote; A5: `__batch_note` tipado; test-first | `2026-10-01k` |
| 2026-10-08 | FASE 1 de `drivers-connections-audit` (sin bump; v0.35.4) | `/audit-code` de connection/metadata/_drivers/managers RECHAZADO: S1 URLs de engine sin escapar (redirección de host reproducida), B1 lista blanca JSON rechaza `oracle_thick_mode`/`close_timeout`/…, B2 thick mode Oracle muerto, S4 camino SQLAlchemy sin TLS/charset, T1 tests rojos; skill corregida a v1.0.3 (10 premisas refutadas); campos de versión sincronizados a 0.35.4 | `2026-10-08-drivers-connections-audit-fase1` |
| 2026-10-08 | Hotfix P0 de drivers → v0.35.5 | S1 credenciales escapadas con `URL.create`; S4 Engine con `creator`/`async_creator` sobre `ConnectionFactory` (+ `found_rows` para no perder `CLIENT.FOUND_ROWS`); B1 lista blanca JSON alineada con `*Config` (+ guardián); B2 thick mode Oracle; T1 charset CLEAN con servidor latin1 (decisión del usuario); suite 5201 passed, integración 551 passed + 1 fallo Oracle preexistente | `2026-10-08b-hotfix-drivers-p0` |
| 2026-10-08 | P1 de drivers → v0.35.6 | Y3 TLS aiomysql (`SSLContext`) + bug sync `ssl_verify_*`; Q1 `encryption` en pymssql con verificación fail-closed (FreeTDS de Windows no cifra); bug CNX-02 `Server={host},puerto` (pyodbc/aioodbc no conectaban desde v0.11.0) y `Encrypt=yes/no`; Y2/M3 charset adaptativo con pool MySQL y en async; M1 `SET NAMES <charset>`; P1 extra `postgresql`; suite 5231 passed, integración 552 passed | `2026-10-08c-fix-drivers-p1` |
| 2026-10-08 | P2 de drivers → v0.35.7 | Regresión M1 de v0.35.6 revertida (Connector/Python solo admite utf8mb4: `charset="latin1"` no conectaba); `encoding_errors` obsoleto (ningún driver lo admite: nunca se aplicó); sync ya no envía `charset`/`encoding_errors` (2 reintentos y 2 WARNING por conexión); S3 `password` fuera de `repr`; G1 Engine cacheado por manager; suite 5246 passed, integración 552 passed | `2026-10-08d-fix-drivers-p2` |
| 2026-10-08 | Resto de P2 de drivers → v0.35.8 | `close()` sin ejecutor ya no lanza (bloque pegado desde v0.6.6); G2 errores de pool visibles; H1 firma de `jaydebeapi.connect` corregida (HSQLDB nativo no funcionaba) + `connection_properties`; H2 Engine HSQLDB con error claro; O2 `protocol=tcps` en Oracle (`_dsn.py` único); P2–P6 asyncpg `sslmode`/`timeout`, `schema` validado, IPv6, `PoolTimeoutError`; Q2 pool SQL Server sin lock al conectar; L1, M5–M7; suite 5281 passed, integración 552 passed | `2026-10-08e-fix-drivers-p2b` |
| 2026-10-09 | Hotfix advisor/dispose → v0.40.1 (`2026-10-09h-hotfix-advisor-dispose`) | `/audit-code` de un log de `pruebas_util`: el advisor no es lento (9–12 ms; el minuto es el INSERT de 1M); H1 el informe de MariaDB/MySQL ya no da por buenos `autocommit`/timeouts no leídos; H2 `dispose(close=False)` del Engine sync en la finalización del intérprete | CLOSED |
| 2026-10-09 | Hotfix init_command → v0.40.2 (`2026-10-09i-hotfix-init-command`) | `/audit-code` de un traceback de `pruebas_util`: `init_command` con dos sentencias (límite del servidor, no regresión); F2 `ValidationError` al validar `conn_params`; F1 `DatabaseConfigurationError` con `db_type` en su sitio; guía § 6 | CLOSED |
| 2026-10-09 | Hotfix reset del pool MariaDB → v0.40.3 (`2026-10-09j-hotfix-pool-reset`) | Log de `pruebas_util`: documentación MariaDB con `use_pool=True` falla con `SystemError … fetchrows`; RCA: `mariadb.ConnectionPool` reinicia la sesión (latin1 del servidor) sin repetir `init_command`; fix: reaplicarlo en cada `get_connection()` | CLOSED |
| 2026-10-09 | Auditoría de arquitectura de `doc/` + `analysis/` → v0.41.0 (`2026-10-09k-doc-architecture-audit`) | 26 hallazgos; diagramas Graphviz por lotes (`dot -O`: el coste es arrancar `dot`), un generador por documentación (B-02), almacenamiento declarativo (B-01), API de `util_bbdd.doc` reducida con `DocumentationConfigError`/`DocumentationRenderError`; cobertura 61 % → 81 %. Plan de pendientes en `2026-10-09l-plan-pendientes-doc` |
| 2026-10-10 | Pendientes de la auditoría de `doc/` → v0.41.1 (`2026-10-09l-plan-pendientes-doc`) | B-04 DDL de HSQLDB (`LISTAGG` sin `WITHIN GROUP`, rama de vistas con columna inexistente, relleno `CHAR`); S-02 entidades en el DDL de HTML (ningún motor las devuelve); orden total del inventario; docstrings con `DatabaseConnectionError` |
| 2026-10-10 | Plan de pendientes global → v0.41.2 (`2026-10-10-plan-pendientes-global`) | H1 confirmado con sondas y corregido (lecturas de catálogo sin fin de transacción: PostgreSQL `idle in transaction`, MySQL con metadatos obsoletos); H2 no reproducido; P5–P7 de doc publicados |
| 2026-10-10 | Plan de pendientes global, Q3 → v0.41.3 (`2026-10-10-plan-pendientes-global`) | F3/F4 confirmados en SQL Server (PK/FK vacías para tablas inexistentes; mezcla de `Users`/`users` con collation CS) y corregidos; F5 (`clear_cache` dirigido con usuario Oracle entrecomillado) corregido; H2 fijado con test |
| 2026-10-10 | Plan de pendientes global, Q4–Q5 → v0.42.0 (`2026-10-10-plan-pendientes-global`) | CI de integración (PostgreSQL/MySQL/MariaDB, manual y nocturno; simulado en local); DDL de HSQLDB con PK; `routine_parameters` indexado (0,91 s → 0,003 s con 2000 routines) |
| 2026-10-10 | `/audit-code` de v0.41.2–v0.42.0 → v0.42.1 (`2026-10-10-plan-pendientes-global`) | APROBADO CON CONDICIONES → resueltas: CI con MariaDB Connector/C y `skip_reason()`; H1 en SQL Server fijado con tests (`@@TRANCOUNT` = 1 desde que conectan pymssql/pyodbc/aioodbc); 12 tests unitarios que fallaban sin el banco |
| 2026-10-10 | API pública 1.0, fase 0.43.0 → v0.43.0 (`2026-10-10-api-1-0`) | Raíz de 56 a 13 símbolos con carga perezosa (`import util_bbdd` ~1,1 s → ~0,3 s); `util_bbdd.exceptions` público; 46 alias con `DeprecationWarning`; `init`/`release_connection` en ambos managers; guía `docs/guides/api_1_0_migration.md` |
| 2026-10-10 | Módulo público de las excepciones → v0.44.0 (`2026-10-10-exceptions-module-name`) | `__module__ = "util_bbdd.exceptions"` en las 40 excepciones (trazas, logs, pickle); pickle de v0.43.0 sigue cargando (test con bytes reales del tag) |
| 2026-10-10 | API 1.0 final → v1.0.0 (`2026-10-10-api-1-0-final`) | 46 alias de la raíz y `close_connection()` retirados; README reescrito; instalación, drivers PostgreSQL, extra `doc` inexistente, `SchemaDiffReporter` y métodos inexistentes corregidos en docs; cobertura 91 % |
| 2026-10-10 | Pendientes tras 1.0 → v1.1.0 (`2026-10-10-plan-pendientes-post-1-0`) | `main` en v1.0.0; rutas `str` en `bulk`/`dump` (`output_dir` como `str` perdía el `DumpResult`); hotfix: consultas async de PostgreSQL (asyncpg) rotas desde v0.5.6, filas de pyodbc anidadas desde v0.5.0 y pool async de SQL Server sin `driver_name`; `BulkCrud` 1943 → 1564 líneas (`TableMaintenance`, `RejectsCoordinator`); 340 → 0 `ResourceWarning` con `--cov`; guías de rendimiento/constraints/migrate revisadas; `doc_agents.yml` retirado |
| 2026-10-10 / 11 | Revisión de docs nivel 2 + 2 hotfix de `doc` → v1.1.1 (`2026-10-10-docs-review-nivel-2`, `2026-10-11-hotfix-doc-auto-filename`, `2026-10-11-hotfix-doc-render-error`) | 82 páginas revisadas contra el código (2 consolidadas; 17 ejemplos ejecutados, SQLite y banco); `doc`: nombre de salida sin caracteres prohibidos en Windows y `DocumentationRenderError` al preparar la salida; `PoolExhaustedError`/`DiffReportGenerationError` reservadas (retirada en 2.0.0) | CLOSED |
| 2026-10-14 | Reactivación de constraints, retirada de excepciones reservadas y validadores del advisor → v1.2.0, v2.0.0, v2.1.0 (`2026-10-14-dump-constraint-reactivation`, `2026-10-14-remove-reserved-exceptions`) | `DumpResult.constraint_reactivation_error` y su hoja; MAJOR 2.0.0 sin `PoolExhaustedError`/`DiffReportGenerationError`; 9 validadores de rendimiento | CLOSED |
| 2026-10-15 / 16 | Condiciones del motor + audit-code v1.0.0→v2.1.0 + tech-debt + T-06 → v2.2.0 (`2026-10-15-engine-conditions-doc`, `2026-10-15-engine-readiness-audit-sheets`, `2026-10-15-refactor-doc-readiness`, `2026-10-15b-audit-code-v1.0.0-v2.1.0`, `2026-10-16-refactor-advisor-strategy`) | Sección/hojas «Condiciones del motor»; audit-code APROBADO CON CONDICIONES (A-01/A-02/A-04/D-01 hotfix; A-05/A-07 decididas); deuda T-01–T-11 cerrada; advisor como Strategy (732 → 501 líneas) con caracterización de 205 casos; SQL Server del banco en 51833 | CLOSED |
| 2026-10-16 | Riesgos residuales del advisor de MySQL → v2.2.1 (`2026-10-16b-fix-mysql-redo-variables`) | `read_variables` con `WHERE Variable_name =` y filas inesperadas omitidas; MySQL 8.0.30+ evaluado con `innodb_redo_log_capacity` (banco: 48 MB ignorados → 100 MB reales) | CLOSED |
| 2026-10-16 | Avisos de SonarLint y Pylance → v2.2.2 (`2026-10-16c-sonarlint-cleanup`) | ~35 avisos en `analysis`, `bulk`, `comparar`, `connection`, `factory`, `metadata`, `migrate`; `_connect_by_hierarchy` (complejidad 81) y `_transpile_view` divididas con comparación antes/después (1086 casos, 0 diferencias); `logger.exception` en las 14 conexiones | CLOSED |
| 2026-10-16 | Pendientes de la auditoría de v2.2.2 → v2.2.3 (`2026-10-16d-audit-followups-v2.2.2`) | Precarga de Graphviz sin `Future` sin resolver (podía bloquearse); `_CURRENT_TIMESTAMP`; `_rejected_optional_param` única; tests de `_strip_pg_cast` y de dialectos del planner | CLOSED |
| 2026-10-16 | Etiqueta Origen/Destino de `comparar` en Oracle → v2.2.4 (`2026-10-16e-hotfix-comparar-oracle-label`) | `_build_label` oculta solo la contraseña (usuario visible) y añade `[default_schema_name]` sin schema explícito | CLOSED |
| 2026-10-16 | API 3.0 de `bulk` → v3.0.0 (`2026-10-16f-bulk-options-parallel-planner`) | Paquetes de opciones comunes (workers con `BulkOptions.for_worker`); `ParallelPlanner` puro con reglas del banco (≥ 1,5×, umbral 50K en INSERT); fachada paralela en `BulkCrud`; `parallel_pk_ranges="auto"` | CLOSED |
| 2026-10-16 | Deuda de la carga paralela → v3.0.1 (`2026-10-16g-tech-debt-parallel-followups`) | `dump` usa el `COUNT(*)` del origen en `"auto"`; TEMP cacheado en el loader; banco `scripts/bench_parallel.py` (calentamiento + tandas alternas); Oracle no gana en paralelo | CLOSED |
| 2026-10-16 | Avisos de Pylance y SonarLint → v3.0.2 (`2026-10-16h-static-analysis-fixes`) | `default_factory=lambda: X()` para dataclasses con descriptor (pyright); S7632 lee comas tras `# noqa:`; S5886/S2068 falsos positivos con `NOSONAR` | CLOSED |
| 2026-10-16 | Revisión de documentación (niveles 1–3) → v3.0.3 (`2026-10-16i-documentation-review`) | griffe trata `Example:` como aviso (el `>>>` sale como texto; `Examples:` lo publica como código); estructura funcional de 5 secciones en el bloque de dominio, no en el núcleo compartido; los ejemplos con servidor leen `UTIL_BBDD_EXAMPLE_*` y tienen test contra el banco | CLOSED |
| 2026-10-18 | `medir_tiempo` propio y fuera la dependencia `util` → v3.1.0 (`2026-10-18-timing-decorator`) | Un decorador con `-> Any` borraba la firma de los métodos públicos de `BulkCrud` (`py.typed`); guarda `disallow_any_decorated` solo en `bulk.crud`; rechazar corrutinas y generadores (medirían su creación); simular un paquete ausente con un homónimo que lanza `ImportError` en `PYTHONPATH` | CLOSED |
| 2026-10-18/19 | Modos de índices en `bulk`/`dump` (PLAN + AUDIT_PLAN + G0) , hotfixes de SQL Server → v3.1.1 y de Oracle en paralelo → v3.1.2, entrega de índices → v3.2.0, compatibilidad con SQLAlchemy 2.1 → v3.2.1 y modo `"all"` + `validate_fks_after` → v3.3.0 (`2026-10-18b-index-modes-bulk-dump`) | `ALTER INDEX ALL … DISABLE` en un heap deshabilita la PK NONCLUSTERED y con ella las FK entrantes, que `REBUILD` no reactiva; MariaDB 11.4 deja borrar un índice requerido por FK con `FOREIGN_KEY_CHECKS=0` (MySQL 8.4 no); dentro de una sesión, consultar `sys.indexes` desde otra conexión se bloquea tras `ALTER INDEX … DISABLE` | CLOSED |
| 2026-10-20 | CI de GitHub recuperado: mypy con pandas-stubs 3.0.5, recogida sin extras, dorado de SQLite y entorno `.[dev-full]` en el CI → v4.0.1 (`2026-10-20-ci-recovery`) | El venv local tapaba ~95 fallos por drivers que el CI no instalaba; validar en venv limpio `.[dev-full]` y contenedor Linux; comprobar el CI con `gh run list` |
| 2026-10-25/26 | Plan de huecos de util_bbdd_web (PLAN + AUDIT_PLAN, D1-D5) y ola 1 (12 fases, un commit cada una) → v4.1.0 (`2026-10-25-web-gaps-plan`) | Antes de cambiar un valor por defecto, comprobar si el comportamiento está documentado (G2 lo estaba: se corrigió la clave, no la ventana); `OperationCancelledError` es `DatabaseException`: comprobar la cancelación fuera de los `except DatabaseException` |
| 2026-10-26 | Ola 2 del plan de huecos de util_bbdd_web (comparación, 4 fases) → v4.2.0 (`2026-10-26-web-gaps-ola2`) | El SRI de Mermaid se calcula sobre el tarball de npm (jsDelivr bloqueado en el contenedor); verificar el informe HTML sin red con Playwright | CLOSED |
| 2026-10-26 | Ola 3 del plan de huecos de util_bbdd_web (migración, 5 fases) → v4.3.0 (`2026-10-26-web-gaps-ola3`) | La FK se alinea en `transformers/_fk_types.py` tras `transform()`; `from_dict` exige el mismo `statements_sha256`; G28 verificado contra el banco con Oracle de origen | CLOSED |
| 2026-10-27 | Ola 4 del plan de huecos de util_bbdd_web (volcado, 8 fases) → v4.4.0 (`2026-10-27-web-gaps-ola4`) | G32 estaba en `bulk/_support/oracle_batch_errors.py` (lote de una fila → `execute`); diario de constraints en `output_dir`; `error_msg` con `dump/_sql_utils.py::error_message` | CLOSED |
| 2026-10-27 | Ola 5 del plan de huecos de util_bbdd_web (carga bulk, 4 fases) → v4.5.0 (`2026-10-27-web-gaps-ola5`) | Contadores en `RowLedger` (también sin cadencia); progreso y cancelación en los ejecutores (`bulk/_execution/progress.py::BatchProgress`, compartido con los workers paralelos) | CLOSED |
| 2026-10-27 | Ola 6 del plan de huecos de util_bbdd_web (catálogo, conexiones y explorador, 8 fases) → v4.6.0 (`2026-10-27-web-gaps-ola6`) | Matriz declarativa en `core/capabilities.py` contrastada por test; `kinds` en `database_types.json`; ping/versión/schemas en los dialectos de catálogo (`ServerInfoCatalogDialect`); `executors/_read_only.py` | CLOSED |
| 2026-10-29 | Ola 8 del plan de huecos de util_bbdd_web (Grupo 8, 6 fases) → v5.0.0 MAJOR (`2026-10-29-web-gaps-ola8`) | Guía `api_5_0_migration.md`; `CustomQueryResult` en `util_bbdd.results`; `FullServerVersionCatalogDialect` (Oracle `VERSION_FULL` desde 18c, sin consultas que fallen) | CLOSED |
| 2026-10-29 | Ola 9 del plan de huecos de util_bbdd_web (U-9.1, G44) → v5.1.0 MINOR como corrección (`2026-10-29-web-gaps-ola9`) | `outputtypehandler` solo en el cursor de las consultas (`executors/_oracle_numbers.py`); `AsyncCursor` de oracledb lo admite (R9-3); `FLOAT` es `DB_TYPE_NUMBER` con precisión > 0 | CLOSED |
| 2026-10-30 | Ola 10 del plan de huecos de util_bbdd_web (U-10.1 a U-10.4, G48, G47, G46, G45) → v5.2.0 MINOR (`2026-10-30-web-gaps-ola10`) | Fechas en texto por valor en VALUES/SET (el WHERE ya iba por `coerce_compared_value`); Mermaid busca `%%{…}%%` en cualquier parte del texto; SRI de Mermaid sobre el tarball de npm y plantilla comprobada en Chromium | CLOSED |
| 2026-11-05/06 | Documentación Markdown de `DatabaseDocumentation` (grupos A–F, ADR-006) → v5.3.0 MINOR (`2026-11-05-doc-markdown`) | `erDiagram`: `%`/`\` sueltos rompen el alias, `PK`/`FK`/`UK` reservados (escape por entidades `#37;`); Zensical solo carga Mermaid de unpkg si no hay `window.mermaid`; cardinalidad con todas las columnas de la FK; `ruff format` sobre `docs/examples` rompe los snippets `--8<--` | CLOSED |
| 2026-11-06 | Ola 11 del plan de huecos de util_bbdd_web (U-11.1 G50, U-11.2 G51) → v5.4.0 MINOR (`2026-11-06-gaps-g50-g51`) | `extra_javascript` local ausente: `build --strict` no avisa y Zensical/Material cargan `mermaid@11` de unpkg; pasar de copia a referencia en la misma ruta borraba la copia como huérfana (`publish(keep=…)`); títulos de `pages` desde el valor original, no desescapando el H1 | CLOSED |
| 2026-11-16 | Filtro de tablas en migración DDL y volcado → v5.9.0 MINOR (`2026-11-16-filtro-tablas-migrate-dump`) | `TableFilter` pasa a `metadata` (capa 5) para que lo usen `migrate` y `dump`; el planner filtra tras transformar todo (las vistas se reescriben con todo el schema) y las FK hacia fuera van al final (`FK_OUTSIDE_FILTER`) |
| 2026-11-23 | Documentación al día con 5.5–5.9 y agente con guías → v5.9.1 PATCH (`2026-11-23-docs-al-dia-guias`) | `mkdocstrings` 1.0.4 + `pymdown-extensions` 13 rompen `zensical build` (`Highlight.__init__() ... 'md'`): mínimo 1.0.8; el agente Documentation Generator no contemplaba `docs/guides/`; contrastar el CHANGELOG con `docs/` por símbolos (`grep`) detecta las páginas desfasadas sin releerlas todas | CLOSED |
| 2026-11-25 | i18n de los resultados (`locale` es/en) → v5.10.0 MINOR (`2026-11-25-i18n-resultados`) | Catálogos por namespace en `data/i18n/{es,en}/` cargados con `Path(__file__)` (`importlib.resources` falla con el paquete raíz a medio importar); referencia de no regresión con 74 salidas sobre SQLite; títulos de `manifest.json` = H1 en el idioma; recomendaciones de `EngineReadinessAdvisor` fuera de alcance | CLOSED |
| 2026-11-30 | Huecos G58–G61 de util_bbdd_web y toda la deuda abierta (F1–F7) → v6.0.0 MAJOR (`2026-11-30-huecos-g59-g61`) | `prefetch` por tandas da 8× en grafos de todas las tablas; los `proposals` de los mapas de tipos son texto, no tipos (catálogo `type_choices` aparte); `comparar` debe seguir con el `Inspector` (compara tipos genéricos de SQLAlchemy); `default_code` por clase evita tocar cada `raise` propio; los envoltorios `X(str(e)) from e` pierden `code` (`carried`) |
| 2026-12-09 | Compatibilidad con Python 3.15 y subida del mínimo a 3.15 → v7.0.0 MAJOR (`2026-12-09-python-3-15`) | Todas las dependencias tienen wheels cp315 y `src/` no usa nada eliminado en 3.15; ruff `py315` reescribe `except` (PEP 758) y `Generator`; los tests de `zensical build` usan el `zensical` del PATH |
| 2026-12-10 | Mínimos de dependencias con wheels cp315 → v7.0.1 PATCH (`2026-12-09-python-3-15`) | Con `--resolution lowest-direct` los mínimos anteriores (pandas 3.0, matplotlib 3.11, pyodbc 5.2…) compilaban y `certifi` sin mínimo instalaba la 0.0.1 de Python 2; los nuevos mínimos pasan los 7368 tests |
| 2026-12-11 | Rendimiento de la carga bulk (G71-G76 de util_bbdd_web) → v7.2.0 MINOR (`2026-12-11-ola13-carga-bulk`) | A/B alternado frente a un worktree de v7.1.0 con puerta ≥ 15 %; el `IN` de filas es 46× más lento en Oracle; OPENJSON gana a `#tmp` en el UPDATE de SQL Server (pymssql −96 %); en InnoDB la carga atómica no desactiva índices; G74 descartada |
| 2026-12-17 | Revisión de la configuración IA (`2026-12-17-config-review`) y de toda la documentación contra el código → base de v9.0.0 | `settings.json` versionado solo con hooks; prompts de centralización de metadatos retirados; `migrate_matrix.md` con los 20 pares; release canónica por PR `release/X.Y.Z` con commit de merge | CLOSED |
| 2026-12-17 | Queries con nombre en async, `max_overflow` en pools nativos, retirada de métodos de `BulkCrud` → v9.0.0 MAJOR (`2026-12-17-pools-queries-async`) | aiomysql y aioodbc guardan siempre la conexión devuelta: `max_overflow` solo donde las extra se cierran (Oracle `timeout`, PostgreSQL `max_idle`, `QueuePool`); el pool sync de PostgreSQL manda a libpq las claves que no excluye | CLOSED |
| 2026-12-17 | Deuda técnica (quick wins y fase media), LOB de Oracle async, `odbc_driver` sin default y `pool_timeout` acotado → v9.0.1 PATCH (`2026-12-17-tech-debt-fase-media`) | `oracledb.AsyncLOB.read()` es corrutina: se espera cada LOB; el `timeout` de `asyncpg.create_pool` es de conexión, no de espera, y ningún pool async acotaba la espera: `acquire_within` cancela y devuelve al pool la conexión tardía; Oracle usa `POOL_GETMODE_TIMEDWAIT` (DPY-4005); `\"default\": null` en `connection_spec.json` evita heredar el default de la `*Config` |
| 2026-11-13 | Columnas de los diagramas Mermaid: nombre antes que tipo → v5.8.0 MINOR (`2026-11-13c-mermaid-nombre-tipo`) | Mermaid dibuja los atributos en el orden del texto y no los reordena: se escribe `nombre tipo` (ambos tokens comparten gramática; validado con 11.17.2 y 12.3.0); `attribute_order="type_name"` para el texto canónico; leyenda en la portada; hash del front matter no afectado |
| 2026-11-13 | Pendientes tras v5.6.0 → v5.7.0 MINOR (`2026-11-13b-plan-pendientes-post-5-6`) | `validate_trace_map` público reutiliza `TraceMap.load` (G49) y los mensajes usan `strerror` (el `str()` de `OSError` lleva la ruta); ODBC Driver por defecto el más reciente (`connection/sqlserver/_odbc_driver.py`, 4 sitios antes duplicados); PR #26 aplicada a mano (Dependabot la cerró solo); `hsqldb` en `dev-full`; banco SQL Server sin arrancar (51833 reservado) |
| 2026-11-13 | Zensical 0.1.1 único generador con `zensical.toml` → v5.6.0 MINOR (`2026-11-13-zensical-only`) | `mkdocs.yml`, MkDocs Material y el plugin `documentation_zip` fuera (el ZIP lo hace solo el script); el `mermaid@11` de jsDelivr tapaba el Mermaid 12 de Zensical; Mermaid 12.3.0 local para el ZIP offline (`privacy` descartado: prefijo de `site_url`); salida Markdown con `markdown.zensical_toml`, `mkdocs_yml` en desuso; G55 en util_bbdd_web |
| 2026-11-12 | Comentarios de util_bbdd_web sobre la documentación Markdown → v5.5.0 MINOR (`2026-11-12-doc-filtro-relaciones`) | La «profundidad 2» era 1 nivel en cada sentido; los enlaces existían pero faltaban las FK entrantes; filtro en un único punto (`DocumentationBootstrap.build`); `filter` en catálogo solo con filtro para no cambiar las salidas sin él | CLOSED |
| 2026-10-19 | `oracledb` al extra `oracle` (BREAKING), índices únicos sin constraint de Oracle en `"all"`, fallos de la auditoría v3.0.3..HEAD y `Args:` de D4 → v4.0.0 (`2026-10-19-oracle-unique-index-all`, `2026-10-19b-docs-args-d4`) | El recuento «28» de D4 no estaba guardado: se rehízo con `ast` (métodos públicos con parámetros sin `Args:`) acotado a los módulos que nombraba D4 más `metadata.facts`; `skipped` = DDL no obtenido, no recreación fallida |

> Las sesiones del 2026-06-07 al 2026-06-16 (documentación) constan en `INDEX.md`; este digest no las recoge.

---

## Notas

- **Total sesiones archivadas** en `doc_old/sessions/`: ~65 sesiones (Mar-04 a May-28).
- **Total sesiones activas**: 21 sesiones (May-31 a Jun-05).
- **Test suite**: creció de ~1800 (Abr) → 3826 (Jun-05) → 3859 passed / 4 skipped (Sep-22).
- **Versiones**: v0.6.0 (Mar) → v0.6.7 → v0.6.8 (logging) → v0.6.9 → v0.8.0 → v0.9.0 (Jun-01c) → v0.10.0 (Jun-01d).
| 2026-12-22 | R-5 de TY-11 → v9.4.0 MINOR (`2026-12-21-r5-retirar-v1`, `2026-12-22-release-940`): motor de tipos v1 retirado; `UTIL_BBDD_TYPE_ENGINE` ignorada con aviso; transformers sin planificador con escritor propio; puerta G-5 | Antes de borrar una referencia, fijar lo que da en una puerta (G-5) y hacer un barrido fila a fila con entradas solo reales: el único caso distinto (fracción del `TIMESTAMP` de Oracle sin `fractional_precision`) se corrigió en v2 antes de seguir |
| 2026-12-25 | Pérdida de datos → v10.1.0 MINOR (`2026-12-25-plan-perdida-de-datos`): correcciones de `bulk`, `dump` y conexión para no cambiar, borrar ni perder datos sin avisar; columnas `CHAR` en PostgreSQL y en `preview` de Oracle | El motor convierte la clave a su manera (recorta, redondea, compara como número): hay que comparar con el tipo de la PK y descartar lo que no cabe exacto. El orden de vaciado sale de las FK del destino, no de las del origen |
| 2026-12-24 | Cinco pendientes → v10.0.2 PATCH (sesión en la web, `2026-12-24-plan-resto-pendientes`): código privado sin uso fuera del generador Excel de `doc`, sin cambiar el Excel generado, y el ejemplo `migrate_oracle_mariadb` explicado para Oracle 11 | El modo thin no conecta con Oracle 11; el thick se pide en la URL. En Oracle 11 XE un usuario sin `DEFAULT TABLESPACE` crea en `SYSTEM` (`ORA-01950`) |
| 2026-12-24 | Texto demasiado largo en SQL Server → v10.0.1 PATCH (sin carpeta de sesión): en SQL Server, una fila con un texto demasiado largo se aparta con `on_error="isolate"` también con `mssql-python` (1.19 o posterior), con pyodbc y `fast_executemany`, y con compatibilidad menor que 150, en vez de fallar la carga entera | `mssql-python` da el número del error en `native_error` solo desde la 1.19; pyodbc con `fast_executemany` rechaza el texto antes de enviarlo, sin número y con los argumentos al revés; el servidor da 8152 en vez de 2628 si la compatibilidad es menor que 150 |
| 2026-12-23 | Excel y migraciones → v10.0.0 MAJOR (`2026-12-23-plan-ficheros-consistencia-listados-excel`, `2026-12-23-plan-migrate-destino-fallos`): planes, vista previa del volcado y resultado en el destino en Excel; avisos en inglés; `undo()`, claves a tablas que faltan, creación de la base y su charset por defecto | Los avisos de migración se traducen desde el texto en español con plantillas (`migrate_warnings.json`): valen los planes guardados. Al regenerar `metadata_golden` hay que regenerar también `migrate_gate` (`UTIL_BBDD_UPDATE_GATE=1`) |
| 2026-12-23 | Lectura consistente del volcado → v9.10.0 MINOR (`2026-12-23-plan-ficheros-consistencia-listados-excel`): todas las tablas del volcado se pueden leer en el mismo instante del origen; por defecto, apagado | Un engine en `AUTOCOMMIT` cierra en silencio la transacción de solo lectura de Oracle: fijar el aislamiento de la conexión antes de abrir la foto |
| 2026-12-23 | División de ficheros grandes → v9.9.2 PATCH (`2026-12-23-plan-ficheros-consistencia-listados-excel`): siete ficheros divididos por tema; sin cambios de comportamiento ni de API | Una prueba que lee código por ruta deja de vigilar en silencio cuando el código se muda: buscar `__file__` y `getsource` antes de mover |
| 2026-12-23 | hotfix `dump` → v9.9.1 PATCH (`2026-12-23-hotfix-dump-oracle11`): en Oracle 11, un volcado sobre la misma tabla se rechaza en vez de vaciarla, y se aplica `max_chunk_bytes` | Una comprobación de seguridad que falla en silencio equivale a no tenerla: avisar en `WARNING` y probarla en la versión mínima del motor |
| 2026-12-23 | `doc` → v9.9.0 MINOR (`2026-12-22-plan-correcciones-modulos`): `doc` recoge `CHECK`, triggers, secuencias y detalle de los índices, dice qué deja fuera y da un DDL que se puede ejecutar | Revisar el diff de un dorado antes de regenerarlo: ocultaba filas que la prueba dejaba de leer |
| 2026-12-23 | `comparar` → v9.8.0 MINOR (`2026-12-22-plan-correcciones-modulos`): `comparar` detecta diferencias que pasaban por iguales, dice qué no ha comparado y genera un script SQL que no pierde nada | Un campo nuevo en `metadata/model.py` obliga a regenerar los dorados |
| 2026-12-23 | `migrate` → v9.7.0 MINOR (`2026-12-22-plan-correcciones-modulos`): `migrate` traduce o avisa lo que el DDL perdía, el modo seco puede validar todos los objetos y planificar con muchas vistas es más rápido | Los dorados de Oracle necesitan el usuario `bench` |
| 2026-12-23 | `dump` → v9.6.0 MINOR (`2026-12-22-plan-correcciones-modulos`): copia en el servidor solo si se demuestra que es el mismo, vaciado fallido sin carga, constraints como estaban y valores exactos | «Mismo servidor» solo se afirma con la marca de `dump/_same_server.py`; ante la duda, vía normal |
| 2026-12-23 | `bulk` → v9.5.0 MINOR (`2026-12-22-auditoria-modulos`, `2026-12-22-plan-correcciones-modulos`): conversión al tipo de la tabla destino, lectura fiel de CSV y Excel, `target_identity`, contadores que no retroceden | Las pruebas de integración no se pueden repartir en procesos que compartan motor: usan las mismas bases y se cortan las sesiones |
| 2026-12-20 | Ola 16 → v9.2.0 MINOR (`2026-12-19-ola16-plan-migracion-tipos`): tipos hacia Oracle con alternativa `EXTENDED`, texto nacional largo y `ENUM` con `CHECK` elegibles, `BINARY`/`RAW` según `MAX_STRING_SIZE`; hotfix `validate_fks_after` (ejecución 01MA8FB2… de la web) | Plantilla `{n}` en `TypeChoice` (longitud de la columna); claves por desbordamiento `TIPO(>N)`; tras un error con la conexión invalidada hace falta `rollback()` o todo lo siguiente da «Can't reconnect until invalid transaction is rolled back»; `read_timeout` de MariaDB/MySQL es 30 s por defecto |
| 2026-12-19 | Continuación de la ola 15 → v9.1.1 PATCH (`2026-12-18-ola15-rendimiento-tipos`, «Cierre»); util_bbdd_web 3.3.1 la fija | `NVARCHAR2` cuenta caracteres nacionales (2 bytes en `AL16UTF16`): 2000 con `STANDARD`, 16383 con `EXTENDED`; `NCHAR` 1000 y `CHAR` 2000 con cualquiera; un MagicMock pasa por `sa.inspect()` solo si otro test importó antes `sqlalchemy.orm` |
| 2026-12-18 | Ola 15: rendimiento de `bulk`/`dump` y selección de tipos entre motores, coordinada con util_bbdd_web → v9.1.0 MINOR (`2026-12-18-ola15-rendimiento-tipos`) | `DumpPlan.fingerprint()` solo cambia en una MAJOR: lo nuevo va a `DumpPlan.warnings`; la web valida la parte B contra la librería local en un venv desechable (ADR-006) y fija la versión después del release; un plan de un hilo deja `bulk_*_from_chunks(parallel=)` en serie y atómica; repartir un diff con `-U0` rompe ficheros: reconstruir desde la versión completa |
