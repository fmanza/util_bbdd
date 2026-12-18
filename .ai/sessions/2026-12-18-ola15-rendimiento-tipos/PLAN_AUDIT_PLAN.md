# PLAN + AUDIT_PLAN · Ola 15: rendimiento de `bulk`/`dump` y tipos entre motores

- **Fecha**: 2026-12-18 · **Versiones**: util_bbdd 9.0.1 → **9.1.0** (MINOR) y util_bbdd_web 3.2.2 → **3.3.0** (MINOR),
  cada una con una sola subida de versión.
- **Ramas propuestas**: `feat/ola15-rendimiento-tipos` en los dos repositorios, desde `develop` (util_bbdd `e6916aa9`,
  web `8370766`).
- **Flujo**: `new_feature` (PLAN → AUDIT_PLAN; aquí se para). Historias con su commit (`test`, `fix`, `perf`, `feat`) y
  un único VERSION por repositorio.
- **Fuente**: `../2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md`. Los identificadores P-, D-, TY- y W-
  son los suyos.
- **Autorización**: el usuario autoriza modificar util_bbdd_web desde esta sesión (2026-12-18). La parte web del plan
  está también en `util_bbdd_web/.ai/sessions/2026-12-18-ola15-rendimiento-tipos/PLAN.md`.
- **Estado**: PLAN y AUDIT_PLAN **aprobados** por el usuario el 2026-12-18 con las recomendaciones de D-1, D-2, D-4 y D-5 (D-3: hasta L3.6). IMPLEMENT en curso.

---

# PLAN

## 0. Resumen

Objetivo: acelerar la escritura de `bulk` y `dump` (sobre todo SQL Server con pymssql, LOB y Oracle), corregir las
pérdidas de fidelidad de tipos entre motores, y dar a la web lo necesario para aprovecharlo: menos recuentos repetidos,
opciones del volcado y más tipos elegibles en la migración.

| Hito | Repositorio | Contenido | Commits | Puerta |
|---|---|---|---|---|
| H0 | ambos | Documentación pendiente, ramas y plan | 1 + 1 | G0 |
| H1 | librería | **F0**: banco ampliado, matriz de fidelidad y 4 correcciones de tipos | 6 | Suites en verde y línea base medida |
| H2 | web | **Parte A**: todo lo que no necesita la API nueva | 7 | Suites de la web en verde |
| H3 | librería | **F1**: palancas de bajo riesgo | 5 | A/B por historia (§4) |
| H4 | librería | **F2**: spikes; solo se implementa el que pasa la puerta | 0–5 | A/B por spike (§4) |
| H5 | librería | **F3**: validación previa, políticas de valores y tipos | 7–9 | Matriz de fidelidad |
| H6 | ambos | **Validación cruzada**: la parte B de la web contra la librería local, sin fijar | 0 | Suites de la web en verde |
| H7 | librería | **VERSION 9.1.0** y publicación (tag y wheel) | 1 | `docs/guides/release_guide.md` |
| H8 | web | **Parte B**: fija 9.1.0 y adopta la API nueva | 6–8 | Suites de la web y CI |
| H9 | web | **VERSION 3.3.0** | 1 | `docs/guides/publicar_version.md` |

```mermaid
flowchart LR
  H0[H0 ramas y plan] --> H1[H1 lib F0] --> H3[H3 lib F1] --> H4[H4 lib F2 spikes] --> H5[H5 lib F3]
  H0 --> H2[H2 web parte A]
  H5 --> H6[H6 validación cruzada local]
  H2 --> H6
  H6 --> H7[H7 release util_bbdd 9.1.0]
  H7 --> H8[H8 web parte B: fija 9.1.0]
  H8 --> H9[H9 release web 3.3.0]
```

## 1. Alcance

**Dentro**:
- P-02, P-08, D-01, D-03 (en paralelo; estimado según D-1), D-04 y D-05.
- Spikes con puerta: P-00, P-01, P-03, P-05 y P-07.
- TY-01, TY-02, TY-03, TY-04, TY-05, TY-06, TY-07, TY-08, TY-09, TY-10 y TY-12.
- TY-13: niveles A, B1–B5, C y D (B5, tipo por columna, incluido por D-3).
- W-01, W-02, W-03, W-04, W-05, W-06, W-08, W-10, W-13 y W-14.

**Fuera**:

| ID | Motivo |
|---|---|
| TY-11 (`CanonicalType`) | Refactor estructural de 12 mapas: `/refactor` en su propia versión; `new_feature` prohíbe refactorizar |
| P-04 (`mssql-python`) | Dependencia nueva y dialecto de SQLAlchemy sin verificar; P-02/P-03 cubren el caso |
| P-06 (`LOAD DATA LOCAL INFILE`) | Riesgo de seguridad (`local_infile`) y prioridad baja |
| P-09 (tuplas posicionales en Oracle) | Ganancia pequeña; solo como respaldo si P-01 no pasa la puerta, en otra sesión |
| D-06 (ruta sin pandas, Q8) | Ya medida y aparcada; no se reabre |
| W-07 (variante ODBC de la imagen) | Decisión de despliegue (D13-6), no de código; P-02 acelera pymssql sin tocar la imagen |
| W-09 (`reflect_foreign_keys`) | Medido sin efecto en la web (`util_bbdd_web/.ai/sessions/2026-12-11-rendimiento-carga/`) |
| W-11 (`.csv.gz`, Parquet) y W-12 (`forkserver`) | No son de `bulk`/`dump`; sesiones propias de la web |

## 2. Code reality check (verificado en esta sesión)

| Hecho | Evidencia | Consecuencia |
|---|---|---|
| Suite base en verde | `pytest` 8110 pasados, 710 saltados; `ruff` limpio (`build/logs/plan_ola15_*.txt`) | Punto de partida de cada historia |
| Oracle, SQL Server y SQLite escriben con `DefaultInsertStrategy` | `bulk/_execution/insert_strategies.py:461-477` | P-02 y P-01 entran por el resolver |
| La maquinaria de OPENJSON se puede reutilizar | `mssql_update.py:110-167` (`_with_type`, `_json_column`), `delete_strategies.py:287` (`_openjson_available`) | P-02 no reimplementa las reglas de exactitud |
| `update_via_staging=True` por defecto desde 7.2.0 (MINOR) | `bulk/options.py:166` | Precedente para que `insert_via_openjson=True` sea MINOR |
| Las tablas con identidad de SQL Server van por un `TextClause`, y las estrategias especiales ceden ese caso al `executemany` | `bulk/crud.py:1391-1405`, `:1412-1417`; `insert_strategies.py:49-56` | P-02 tiene que cubrir `SET IDENTITY_INSERT`; si no, el volcado (casi todo con identidad) no gana |
| `get_insert_columns` filtra solo por nombre; `_is_required` ya conoce `computed` | `bulk/_support/validation.py:102-116`; `dump/orchestrator.py:351-359` | TY-08 en el mismo punto, para `bulk` y `dump` |
| `DumpPlan.fingerprint()` cubre `skipped_columns` y `required_target_columns` y «solo puede cambiar en una versión mayor» | `dump/_models.py:407-433` | TY-08 avisa con un aviso nuevo (los avisos no entran en la huella) y no toca esas listas |
| `MigrationPlan.fingerprint()` es estable «mientras el DDL emitido no cambie»; los cambios de DDL que corrigen pérdida de datos salieron como MINOR | `migrate/ir/models.py:433-435`; CHANGELOG 4.3.0 (G28) y 0.31.0 (H-21) | TY-02 (claves), TINYINT y `VARCHAR2 CHAR` caben en 9.1.0, con nota en el CHANGELOG |
| `NUMBER` sin precisión → *fallback*; PK forzada a entero de 32 bits | `type_map_oracle_to_{mariadb:179,postgresql:177,sqlserver:188}`; `transformers/oracle_to_*.py:127`/`:141` | L0.4 |
| `VARCHAR2(n)` sin `CHAR` hacia Oracle | `transformers/postgresql_to_oracle.py:133`, `:151`; `mariadb_to_oracle.py:156` | L0.6 |
| El catálogo de tipos tiene 36 elecciones; el `default` debe ser lo que emite el planificador; la fixture de mapas se regenera a mano | `migrate/_compat/type_choices.py`; `tests/unit/migrate/test_type_overrides.py:75`; `tests/unit/migrate/test_type_maps_reference.py:3-4` | L0.5, L1.5 y L3.3: cada cambio de mapa actualiza el test y regenera la fixture |
| Capas: existen `dump→bulk`, `dump→metadata` y `bulk→metadata`; `migrate` no importa `bulk` | `scripts/gen_arquitectura_capas.py --edges` | TY-13 C con test de contrato, sin import nuevo |
| No hay recuento estimado y el SQL de catálogo solo va en `metadata/` | grep sin resultados; ADR-003 | D-03 estimado: función nueva en `metadata/` |
| `bulk` y `dump` no tienen `async def` | grep | Sin contratos async afectados |
| Web: la ADR-006 descarta instalar la librería desde ruta local; siempre se ha publicado antes la librería | `util_bbdd_web/docs/adr/ADR-006-integracion-util-bbdd.md:49`; `docs/guides/publicar_version.md:22-34` | La parte B de la web va después de la release; H6 valida antes sin fijar (D-2) |
| Web: los parámetros de las operaciones se sirven por `GET /api/v1/operations`, no por `openapi.json` | `backend/app/api/v1/operations.py:20-35` | Solo se regenera el contrato si cambia un esquema `*Out` |
| Web: W-13 no tiene test del valor; relanzar ejecuciones guardadas con `identity` daría 422 si se quitara el valor | `tests/unit/test_migrate_units.py:50` | Traducir el valor, sin quitarlo del `Literal` |
| Web: la estimación de recuentos (D-4) se decidió «No por ahora» | `util_bbdd_web/.ai/sessions/2026-12-15-rendimiento-excel-recuentos/PLAN.md:331-335`, `:365` | D-1 |
| Banco: PG 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022, Oracle 23 Free y XE 11.2 | `docker-compose.bench.yml`; `scripts/bench_env.example.*` | SQL Server y Oracle solo en local (el CI de integración no los tiene) |
| Web: último hueco G83; cabecera de GAPS desfasada («8.1.0») | `util_bbdd_web/docs/plan/UTIL_BBDD_GAPS.md:6`, `:93` | Huecos nuevos desde G84 y cabecera corregida en H8 |

## 3. Coordinación entre repositorios y versiones

1. **Ramas y commits**:
   - Una rama `feat/ola15-rendimiento-tipos` en cada repositorio.
   - Un commit por historia, siempre con las suites en verde; cada historia añade su entrada en `## [Unreleased]` del
     CHANGELOG de su repositorio.
   - Sin push ni PR hasta que el usuario lo pida (regla 8 de la web y SHARED de la librería).
2. **Parte A de la web (H2)**: solo usa API de util_bbdd 9.0.1. Se commitea en cualquier momento, en paralelo con H1–H5.
3. **Parte B de la web (H8)**: usa API nueva y no puede fijar 9.1.0 hasta que exista la release (ADR-006).
   - En **H6** se escribe y se prueba contra la librería local, en un entorno desechable
     (`uv venv` aparte + `uv pip install -e ../util_bbdd`).
   - **No se tocan `pyproject.toml` ni `uv.lock`**; los cambios quedan sin commitear o en una rama local `wip/ola15` que
     no se publica.
   - Tras la release, el primer commit de H8 es la fijación (`chore(backend): util_bbdd 9.1.0`). Después se aplican las
     historias de la parte B, cada una con su commit.
4. **Una sola subida de versión**: `release: v9.1.0 - …` en la librería (H7) y `release: v3.3.0 - …` en la web (H9).
   Ningún commit intermedio toca versiones. Un fallo de API descubierto después de publicar 9.1.0 obligaría a una 9.1.1 y
   rompería la regla. Por eso **H6 es una puerta obligatoria antes de H7**.
5. **Huecos de la web** (`docs/plan/UTIL_BBDD_GAPS.md`):
   - Entradas desde G84 para cada capacidad nueva que consume la web, en estado «Resuelto en util_bbdd 9.1.0».
   - Una línea de ola en `UTIL_BBDD_GAPS_PLAN.md`.
   - Corregir la cabecera; va en el commit de documentación de H8.

## 4. Medición (historias `perf`)

- **Método** (el de la ola 13):
  - Referencia: `git worktree add ../util_bbdd_v901 v9.0.1`.
  - Un script A/B que alterna `PYTHONPATH` entre referencia y rama.
  - 3 repeticiones alternas en la misma franja horaria; mediana y rango intercuartílico.
  - Un solo A/B a la vez contra el banco (evita ORA-00054).
  - Resultados en `build/logs/ola15/` (ignorado) y resumen en `MEDICIONES.md` de esta sesión.
- **Puerta de adopción**:
  - mediana al menos un 15 % mejor y p75 de la rama por debajo del p25 de la referencia;
  - resultado idéntico (recuento y hash por tabla).
- **Puerta de no regresión**: los demás motores y drivers no empeoran más de un 5 %.
- Una historia que no pasa su puerta **no se commitea como `perf`**. Se registra en `TRACEABILITY.md` y en la lista «no
  proponer de nuevo» del informe.

**Métricas de éxito:**

| Métrica | Referencia | Objetivo | Método |
|---|---|---|---|
| INSERT SQL Server + pymssql, 200K y 1M filas | ~2.700 filas/s (`docs/guides/benchmarks.md:68`); se mide en L0.1 | −80 % de tiempo | `scripts/bench_bulk.py`, A/B |
| Volcado de tabla ancha con BLOB de 1 MB: fase de preparación | se mide en L0.1 | −90 % | `scripts/bench_dump.py --profile wide` |
| Volcado entre motores distintos (Oracle→PG, Oracle→SQL Server, SQL Server→PG) | se mide en L0.1 | sin regresión; mejoras por historia | `bench_dump.py --pairs` |
| Volcado en el mismo servidor (P-00) | `bench_dump.py` actual | −50 % | spike L2.1 |
| INSERT Oracle 1M (P-01) | 10,3 s (`benchmarks.md:145`) | −15 % | spike L2.2 |
| `dump_apply` de la web: `COUNT(*)` repetidos | 2 + 3 por tabla en serie | 0 repetidos | test de la web que cuenta las consultas (W-A2) |

## 5. Historias de la librería

Cada historia cierra con `ruff format`, `ruff check`, `mypy src tests/unit/test_protocol_conformance.py` y `pytest`
(salidas en `build/logs/ola15/`), y además `pytest -m integration` de los motores que toca, con el banco levantado.

### F0 · Línea base y correcciones (H1)

**L0.1 · Banco ampliado** · `test(dump): banco con tabla ancha (LOB) y pares de motores distintos`
- `scripts/bench_dump.py`:
  - perfil `wide`: BLOB/CLOB de 4 KB a 1 MB, JSON, `TIMESTAMP WITH TIME ZONE`, `NUMBER` sin precisión y UUID;
  - opción `--pairs` (Oracle→PG, Oracle→SQL Server, Oracle→MariaDB, SQL Server→PG, PG→Oracle);
  - verificación de recuento y hash de LOB por tabla.
- `scripts/bench_bulk.py`: INSERT de SQL Server con pymssql y pyodbc a 200K y 1M, si falta.
- Documentación: `docs/guides/benchmarks.md`.
- Salida: línea base de 9.0.1 en `MEDICIONES.md`. Sin puerta: solo mide.

**L0.2 · Matriz de fidelidad (TY-12)** · `test(dump): fidelidad de tipos entre motores`
- `tests/integration/test_dump_type_fidelity.py` (nuevo): la matriz del Anexo A del informe.
- Cada caso que hoy falla lleva `xfail(strict=True, reason="TY-xx")`: la historia que lo arregla tiene que quitar la
  marca.
- `tests/unit/dump/test_dump_fidelity.py`: casos sin BD (bytes, UUID, NaN, `time`, `timedelta`).

**L0.3 · Columnas generadas del destino (TY-08)** · `fix(dump): no escribir columnas calculadas ni rowversion del destino`
- `bulk/_support/validation.py:102` (`get_insert_columns`): excluir las columnas con `computed` y las `ROWVERSION`/
  `TIMESTAMP` de SQL Server, con aviso en el log. Sirve para `bulk` y `dump`.
- `dump/orchestrator.py`: aviso nuevo `GENERATED_TARGET_COLUMNS` en `DumpPlan.warnings`. **No** cambia `skipped_columns`
  ni `required_target_columns`, para que la huella siga igual.
- Tests:
  - unitarios con SQLite (`GENERATED ALWAYS AS`) y un test que fija la huella de un plan de referencia;
  - integración: computed y `rowversion` en SQL Server, `GENERATED` en PG y MariaDB, columna virtual en Oracle.

**L0.4 · `NUMBER` entero y claves (TY-02, parte de corrección)** · `fix(migrate): NUMBER de Oracle con escala 0 y claves sin precisión, sin pérdida`
- `resolve_number_type_*`: `NUMBER(*,0)` → `NUMERIC(38,0)` / `DECIMAL(38,0)`.
- `transformers/oracle_to_*.py`: una PK `NUMBER` sin precisión pasa a `BIGINT` (hoy `INTEGER`/`INT(11)`; ver D-5), con
  aviso de rango. La FK queda coherente gracias a `_fk_types.py` (G28).
- `NUMBER` sin ninguna restricción **no cambia** (sigue `number_fallback`, `DOUBLE` por defecto): cambiarlo sería
  incompatible. Las opciones exactas llegan en L3.3a.
- Tests: `test_type_map_oracle_to_*.py`, `test_type_overrides.py:75` y caracterización.
- CHANGELOG: «cambia el DDL generado; los planes guardados hay que volver a planificarlos».

**L0.5 · TINYINT de MariaDB → SQL Server** · `fix(migrate): TINYINT de MariaDB hacia SQL Server como SMALLINT`
- `type_map_mariadb_to_sqlserver.py:20` → `SMALLINT`, porque hoy los valores negativos fallan.
- `type_choices.py`: entrada `("mariadb", "sqlserver")["TINYINT"]` con `TINYINT` como alternativa.
- Fixture `tests/fixtures/migrate_type_maps.json` regenerada a mano, con el motivo en el CHANGELOG.

**L0.6 · `VARCHAR2` en caracteres (TY-04, parte de corrección)** · `fix(migrate): VARCHAR2 en caracteres hacia Oracle`
- `postgresql_to_oracle.py:133`, `:151` y `mariadb_to_oracle.py:156` (y el equivalente desde SQL Server si emite
  `VARCHAR2(n)`) → `VARCHAR2(n CHAR)`.
- Aviso cuando la longitud puede superar 4000 bytes. La opción `BYTE` y el `MAX_STRING_SIZE` llegan en L3.3c.

### F1 · Palancas de bajo riesgo (H3)

**L1.1 · INSERT por OPENJSON (P-02)** · `perf(bulk): INSERT por OPENJSON en SQL Server`
- `bulk/_execution/mssql_insert.py` (nuevo), `MSSQLOpenJsonInsertStrategy`:
  - genera `INSERT INTO t (cols) SELECT cols FROM OPENJSON(:j) WITH (…)` reutilizando `_json_column`, `_with_type` y
    `_openjson_available`;
  - si un lote no es exacto o el nivel de compatibilidad es menor que 130, ese lote va por `executemany`.
- Identidad: `SET IDENTITY_INSERT t ON` y `OFF` en la misma sentencia para las rutas `override_identity`
  (`crud.py:1391-1405`) y `should_wrap_identity_insert` (`:1412`).
- `bulk/options.py`: `ExecutionOptions.insert_via_openjson: bool = True` (D-4); conexión en `crud.py` y en el resolver.
- Tests:
  - unitarios con dialecto mssql simulado (como `test_update_mssql_openjson.py`);
  - `tests/integration/test_bulk_insert_mssql.py` (nuevo) con pymssql y pyodbc, equivalencia exacta con `executemany`
    (`DATETIME`, `Decimal`, `nvarchar`, NULL, identidad, binarios por la ruta actual).
- Puerta: pymssql −80 % con 200K y 1M; pyodbc no empeora más de un 5 %. Si pyodbc empeora, por defecto solo se activa
  con pymssql.

**L1.2 · Adaptador de valores por columna (D-01)** · `perf(bulk): adaptador de valores por columna`
- Ficheros: `bulk/normalize.py` (`_normalize_column`, `normalize_sql_literal`, `:312-376`) y
  `bulk/_support/sql_helpers.py:109-135`.
- Conversión decidida una vez por columna con el tipo de destino reflejado:
  - binario → `bytes` sin decodificar;
  - `UUID` → `str`, o 16 bytes hacia un binario de 16;
  - `time` → ISO hacia texto;
  - `timedelta` → µs hacia entero;
  - NaN como hoy (NULL); su política llega en L3.2.
- Tests: `tests/unit/test_normalize.py` (equivalencia con la ruta anterior en todos los casos existentes) y la
  matriz L0.2.
- Puerta: preparación de la tabla con BLOB de 1 MB −90 %. Si el volcado completo no mejora un 15 %, la parte de fidelidad
  (UUID, `time`, `timedelta`) se queda como `fix(bulk)`.

**L1.3 · Huella esperada y recuentos en paralelo (D-04 + D-03)** · `feat(dump): run(expected_fingerprint=…) y recuentos en paralelo`
- `DumpOrchestrator.run(..., expected_fingerprint: str | None = None)`: planifica una vez y, si la huella cambió, lanza
  `DumpPlanChangedError` (nueva en `_core/exceptions.py`, código `DUMP_PLAN_CHANGED`) antes de escribir.
- Recuentos del origen y del destino en paralelo, con dos conexiones (`orchestrator.py:891-893`, `:931-932`,
  `:1658-1666`).
- **Solo si D-1 = sí**:
  - `DumpConfig.row_count_mode: Literal["exact", "estimate"] = "exact"`;
  - función pública `estimate_row_counts(engine, schema, tables)` en `metadata/`, con las consultas de catálogo por
    motor (`pg_class.reltuples`, `ALL_TABLES.NUM_ROWS`, `sys.partitions`, `information_schema.TABLES`).
- Tests: unitarios con SQLite (sin estimación: vuelve al exacto) e integración por motor.

**L1.4 · pyodbc y columnas `(max)` (P-08)** · `perf(bulk): setinputsizes para columnas (max) con pyodbc`
- `bulk/_execution/_driver_quirks.py:28-45`.
- Puerta: tabla con `nvarchar(max)`/`varbinary(max)`, 200K filas; tiempo o memoria pico −15 %. Si no la pasa, se
  descarta.

**L1.5 · Catálogo de tipos ampliado y versión mínima (TY-13 A + B4)** · `feat(migrate): más tipos elegibles y versión mínima por alternativa`
- `migrate/_compat/type_choices.py`: las entradas del nivel A del §4.1 del informe, salvo las de zona horaria (L3.2) y
  `VARCHAR2(32767 CHAR)` (L3.3c).
- `TypeChoice.min_version`, por alternativa.
- `MigrationPlanner.type_choices(src, tgt, *, target_version=None)`, que filtra.
- `MigrationPlanner(..., target_version=None)`: rechaza una alternativa que exige una versión mayor.
- Tests: `test_type_overrides.py` (catálogo, `default` = emisión, versión).

### F2 · Spikes con puerta (H4)

Cada spike se mide primero (`build/logs/ola15/`). Si pasa, se implementa y se commitea; si no, queda en `TRACEABILITY.md`
y en «no proponer de nuevo».

| ID | Commit si pasa | API (opt-in) | Cambios | Puerta |
|---|---|---|---|---|
| L2.1 · P-00 | `perf(dump): copia en el servidor cuando origen y destino comparten servidor` | `DumpConfig.server_side_copy: Literal["off", "auto"] = "off"` | `dump/_server_copy.py` (nuevo): `INSERT … SELECT` por motor, por rangos de PK; misma instancia comprobada por URL y sonda `SELECT … WHERE 1=0`; sin `isolate` | −50 % en el mismo servidor |
| L2.2 · P-01 | `perf(dump): direct path de python-oracledb al escribir en Oracle` | `DumpConfig.oracle_write_mode: Literal["executemany", "direct_path"] = "executemany"` | `bulk/_execution/oracle_direct_path.py` (nuevo); solo thin, con las constraints desactivadas por el dump y `on_error="raise"` | −15 % con 1M y con LOB; identidad verificada |
| L2.3 · P-03 | `perf(dump): bulk_copy de pymssql en el volcado` | `DumpConfig.sqlserver_write_mode` | Solo si gana a L1.1 por un 15 % y es exacto con `DATE`, `decimal`, `datetime2`, `datetimeoffset`, `(max)` y NULL con DEFAULT | −15 % frente a L1.1 |
| L2.4 · P-05 | `perf(bulk): COPY binario en PostgreSQL` | `ExecutionOptions.pg_copy_format: Literal["text", "binary", "auto"] = "text"`; `"auto"` por defecto si pasa | `insert_strategies.py:181-213`; paso directo PG→PG en el volcado | −15 % (tabla ancha y `large`) |
| L2.5 · P-07 | `perf(dump): lotes acotados por bytes` | `BatchOptions.max_batch_bytes`, `DumpConfig.max_chunk_bytes` (`None` = como hoy) | Sustituye el aviso de LOB de MySQL (`orchestrator.py:1721-1752`) por un ajuste automático cuando se fija | Sin errores de paquete con LOB de 1 MB; memoria pico −30 % |

### F3 · Validación previa, políticas y tipos (H5)

**L3.1 · Validación previa de tipos y proyección en el origen (TY-01 + D-02)** · `feat(dump): validación previa de tipos y proyección en el origen`
- `DumpConfig.type_check: Literal["warn", "strict", "off"] = "warn"` y `profile_data: bool = False`.
- Avisos nuevos (solo avisos: la huella no cambia): `TYPE_NARROWING`, `TYPE_LOB_TO_VARCHAR`, `TYPE_TZ_LOSS`,
  `TYPE_UNSUPPORTED_SOURCE`, `ORACLE_EMPTY_STRING`.
- `dump/_source_projection.py` (nuevo): registro `(motor, tipo) → expresión`, solo para los tipos que hoy fallan
  (`money`, BIT de MariaDB, `IntervalYM`, `sql_variant`…).

**L3.2 · Políticas de valores (TY-03, TY-09 y Anexo A)** · `feat(dump): políticas de zona horaria, cadena vacía, NaN, fecha cero y columnas sin soporte`
- `DumpConfig`; todos los valores por defecto conservan el comportamiento actual:
  - `timezone_policy: Literal["naive", "utc", "offset_text"] = "naive"`
  - `empty_string_policy: Literal["null", "space", "error"] = "null"`
  - `nan_policy: Literal["null", "error"] = "null"`
  - `zero_date_policy: Literal["error", "null"] = "error"`
  - `unsupported_columns: Literal["error", "skip", "as_text"] = "error"`
- Entradas de zona horaria del catálogo de tipos (nivel A).

**L3.3 · Tipos exactos y opciones de Oracle** (cuatro commits):
- a · `feat(migrate): NUMBER y NUMERIC exactos (TY-02, TY-06)`:
  - `NumberFallback` + `"NUMERIC"` (el exacto de cada destino), validado en `__init__` (hoy no se valida);
  - `MigrationPlanner.number_fallback_choices(target)`;
  - `numeric_fallback` para el `NUMERIC` sin precisión de PG.
  - Los valores por defecto no cambian.
- b · dos commits:
  - `fix(migrate): UNSIGNED de MariaDB a un tipo mayor (TY-05)`: el IR gana `unsigned`/`display_width`
    (`migrate/extractors/mariadb.py:61-62`, `:92`; `migrate/ir/models.py`);
  - `feat(migrate): tipos con parámetros en las elecciones (TY-13 B1)`: `TINYINT(1)`, `BIT(1)`, `RAW(16)`,
    `NVARCHAR(MAX)`; gana la clave más específica.
- c · `feat(migrate): semántica de longitud y MAX_STRING_SIZE en Oracle (TY-13 B3)`:
  `oracle_length_semantics: Literal["CHAR", "BYTE"] = "CHAR"` y `oracle_max_string_size: Literal[4000, 32767] = 4000`.
- d · `feat(migrate): tipos según la versión del destino; BFILE y XMLTYPE (TY-07, TY-10)`:
  - JSON en Oracle 21c+, BOOLEAN en 23ai, `rowversion` → `binary(8)`/`bytea`/`RAW(8)`, `udt_name` en PG;
  - `DumpConfig.bfile_mode: Literal["path", "content", "skip"] = "path"` (`content` es opt-in) y `XMLSERIALIZE` en la
    proyección.

**L3.4 · Alternativas con conversión de valores (TY-13 C)** · `feat(migrate): alternativas de tipo con conversión de valores`
- `TypeChoice.value_adapter: str | None`.
- Entradas: `RAW(16)` ↔ UUID, `BOOLEAN` → `CHAR(1)`, `INTERVAL` → texto o µs.
- Los adaptadores van en D-01.
- `tests/unit/migrate/test_type_choice_adapters.py` (nuevo): cada `value_adapter` del catálogo existe en `bulk`. Es un
  test de contrato, sin import en tiempo de ejecución.

**L3.5 · `*_from_chunks` en paralelo (D-05)** · `feat(bulk): carga por bloques en paralelo`
- `bulk_insert_from_chunks(..., parallel: ParallelOptions | None = None)`, y las demás `*_from_chunks` que la web
  paraleliza hoy (se verifica en IMPLEMENT).
- Cola acotada hacia N hilos, cada uno con su `BulkCrud`; `disable_indexes` permitido.
- Tests: unitarios con SQLite y `bench_parallel.py`.

**L3.6 · Tipo destino por columna (TY-13 B5)** · `feat(migrate): tipo destino por columna` (en alcance, D-3)
- `MigrationPlanner(column_overrides: Mapping[str, str] | None = None)` con claves `"TABLA.COLUMNA"` (o
  `"ESQUEMA.TABLA.COLUMNA"`).
- Prioridad: `column_overrides` > `type_overrides` > mapeo por defecto.
- Validado contra el mismo catálogo (`type_choices`) que `type_overrides`. Una columna inexistente o una alternativa que
  no es del catálogo dan `InvalidArgumentError` con un código propio antes de emitir DDL.
- Aviso `INFO` `TYPE_CHOICE_AVAILABLE` en cada columna elegible, con las alternativas en `proposals`. Las columnas
  cambiadas siguen llevando `TYPE_OVERRIDDEN`. Los avisos no entran en la huella.
- `column_overrides` se guarda y se carga con el plan (`ir/_serialization.py`, como `type_overrides`); si falta, queda
  vacío, así que los planes guardados con 9.0.1 siguen cargando.
- Con `None` el DDL emitido y `MigrationPlan.fingerprint()` no cambian.
- Tests:
  - prioridad sobre `type_overrides`;
  - errores de validación;
  - aviso en las columnas elegibles y no en las demás;
  - ida y vuelta de la serialización;
  - DDL idéntico sin el parámetro.

### VERSION de la librería (H7)

`release: v9.1.0 - …` según `docs/guides/release_guide.md`:
- CHANGELOG, con una sección «Cambios de comportamiento»: el DDL de L0.4–L0.6 y L3.3b, y cómo volver al anterior
  (`number_fallback`, `type_overrides`, `oracle_length_semantics="BYTE"`).
- Versión y documentación: `pyproject.toml`, README, `docs/index.md`, `docs/roadmap.md`, `.ai/CURRENT_STATE.md` y
  `SESSIONS_DIGEST.md`.
- Guías: `bulk_operations`, volcado, migración y tipos elegibles, benchmarks.
- Comprobaciones: `zensical build --strict`, `scripts/gen_arquitectura_capas.py` y `pytest -m integration` con el banco.
- Publicación: wheel con `.sha256` y release en GitHub.

## 6. Historias de la web

Las rutas son relativas a `util_bbdd_web/`. Se siguen sus reglas:
- solo `backend/app/integrations/util_bbdd/` importa util_bbdd;
- i18n en es y en (los tests comparan las claves);
- ayuda `docs/help/{es,en}` con las mismas anclas;
- CHANGELOG en `[Unreleased]` con los prefijos `**backend**:` y `**frontend**:`.

Al cerrar cada historia:
- backend: `ruff format --check`, `ruff check`, `mypy` y `pytest --cov` (≥ 90);
- frontend: `format:check`, `lint`, `typecheck`, `test:coverage` y `build`;
- `gen:api` sin diferencias.

### Parte A: sin API nueva (H2, en paralelo con H1–H5)

| ID | Commit | Cambios | Tests |
|---|---|---|---|
| W-A1 · W-13 + W-14 | `fix(backend): modo IDENTITY de Oracle en el plan de migración` | `integrations/util_bbdd/migrate.py:79`, `:97` (y el mismo `Literal` en `domain/runs/operations.py:437`): `identity` → `identity_by_default_on_null`; el `Literal` no cambia, así las ejecuciones guardadas siguen valiendo | Construir el `MigrationPlanner` real con cada valor de los `Literal` de `MigratePlanParams` |
| W-A2 · W-01 | `perf(backend): aplicar el volcado sin repetir los recuentos de la vista previa` | `integrations/util_bbdd/dump.py:286-309`: la huella se compara sin `_count` | `tests/unit/test_dump_units.py`, `tests/api/test_dump.py`: número de `COUNT(*)` |
| W-A3 · W-08 | `perf(backend): sin conexiones directas sobrantes en carga y volcado` | `bulk.py:229`, `dump.py:170-171`, `:344-345`, `:387`: engine de `util_bbdd.factory` y `dispose()` | Los existentes de carga y volcado |
| W-A4 · W-03 | `perf(backend): recuentos de la vista previa del volcado en paralelo` | `dump.py:184-198`: hilos acotados sobre el engine con pool (después de W-A3) | `test_dump_units.py` |
| W-A5 · W-05 | `fix(backend): dump_apply y bulk_apply con el límite de trabajos largos` | `domain/runs/operations.py:777-805` → `LONG_JOB_TIMEOUT` (`:657`); ADR-017 y guías `usuarios_y_sesiones`, `troubleshooting`, `volcado`, `carga`, `deployment` | `tests/unit/test_job_limits.py`, `tests/api/test_run_limits.py` |
| W-A6 · W-04 | `feat: opciones de rendimiento del volcado` | `parallel_pk_ranges` (1 o `auto`), `manage_indexes="all"` (solo con truncado y `on_error="raise"`) y `commit_every_n_chunks`, ya en 9.0.1: `operations.py:487-536`, `dump.py:71-131`, `jobs/operations/dump.py:40-53`, `launchLayout.ts:154-172`, i18n, ayuda y guía | Modelo, `tests/api/test_dump.py` y frontend |
| W-A7 · W-10 | `perf(backend): hashes de los artefactos una sola vez` | `jobs/runner.py:175`, `:185`; `workspace/layout.py:161-185` | `test_runs_units.py`, `tests/api/test_runs.py` |

### Parte B: con util_bbdd 9.1.0 (H6 en local, H8 con commits)

| ID | Commit | Depende de | Cambios |
|---|---|---|---|
| W-B0 | `chore(backend): util_bbdd 9.1.0` | H7 | `backend/pyproject.toml` (3 líneas), `uv lock --upgrade-package util-bbdd`, hash contra el `.sha256`, `tests/api/test_health.py:16`, `tests/api/test_runs.py:177` |
| W-B1 · W-02 | `perf(backend): el volcado comprueba la huella sin volver a planificar` | L1.3 | `dump.py:180`, `:307-309`, `:355` → `run(expected_fingerprint=…)`; nuevo error traducido |
| W-B2 · D-03 | `feat: recuento estimado en la vista previa del volcado` | L1.3, D-1 | Opción «Recuento: exacto/estimado»; `*Out` de la vista previa con «≈ N filas»: `openapi.json` + `gen:api` |
| W-B3 · W-06 | `perf(backend): carga en paralelo por bloques sin juntar el fichero` | L3.5 | `integrations/util_bbdd/bulk.py:720-751` sin `pd.concat`; `operations.py:614` permite `disable_indexes` con paralelo |
| W-B4 · TY-13 A/B2/B3/B4 | `feat: tipos de datos y opciones de Oracle en el plan de migración` | L1.5, L3.3 | `MigratePlanParams`: `target_version`, `number_fallback` según la librería, `numeric_fallback`, `oracle_length_semantics`, `oracle_max_string_size`; `TypeChoices.tsx` con la versión mínima; `TypeChoiceOut.min_version` (contrato) |
| W-B5 · TY-13 D + F2 | `feat: grupo «Datos» y escritura del volcado` | L3.1, L3.2, L3.3d y los spikes que pasen | `type_check`, `profile_data`, políticas, `bfile_mode` y, si pasaron, `server_side_copy`, `oracle_write_mode`, `max_chunk_bytes`; visibles según los motores (`SHOWN_WHEN`) |
| W-B6 · TY-13 B5 | `feat: tipo destino por columna en el visor del plan` | L3.6 | Backend: `column_overrides` en `MigratePlanParams`/`PlannerOptions` (contrato, `gen:api`). Frontend: selector en las columnas con `TYPE_CHOICE_AVAILABLE` de `PlanViewer.tsx`, botón «Replanificar» y panel «Tipos elegibles en este esquema» con el número de columnas; i18n y ayuda |
| W-B7 | `docs: huecos G84 en adelante resueltos en util_bbdd 9.1.0` | — | `docs/plan/UTIL_BBDD_GAPS.md` (entradas y cabecera), `UTIL_BBDD_GAPS_PLAN.md` y guías |

**VERSION de la web (H9)**: `release: v3.3.0 - …`.
- Se cambia la versión en 7 sitios: CHANGELOG, `backend/pyproject.toml`, `backend/app/__init__.py`,
  `frontend/package.json` y su lock, `uv.lock`, `info.version` de `openapi.json` y `UBW_TAG` de `.env.example`.
- `tests/integration/test_bench_dump.py` se ejecuta con el banco.

## 7. API pública nueva (todo aditivo, MINOR)

| Dónde | Nuevo | Por defecto (conserva lo actual salvo correcciones) |
|---|---|---|
| `ExecutionOptions` | `insert_via_openjson`; `pg_copy_format` (si pasa L2.4) | `True` (D-4); `"text"` o `"auto"` |
| `BatchOptions` | `max_batch_bytes` (si pasa L2.5) | `None` |
| `DumpConfig` | `row_count_mode` (D-1), `type_check`, `profile_data`, `timezone_policy`, `empty_string_policy`, `nan_policy`, `zero_date_policy`, `unsupported_columns`, `bfile_mode`; `server_side_copy`, `oracle_write_mode`, `max_chunk_bytes` (si pasan F2) | Los de la tabla de L3.2; F2 desactivado |
| `DumpOrchestrator.run` | `expected_fingerprint`; excepción `DumpPlanChangedError` | `None` |
| `MigrationPlanner` | `target_version`, `numeric_fallback`, `oracle_length_semantics`, `oracle_max_string_size`, `column_overrides`; `number_fallback_choices()`; `"NUMERIC"` en `NumberFallback` | `None`, como hoy, `"CHAR"` (corrección L0.6), `4000`, `None` |
| `TypeChoice` / `type_choices` | `min_version`, `value_adapter`; parámetro `target_version` | `None` |
| `metadata` | `estimate_row_counts()` (si D-1) | — |
| `bulk_*_from_chunks` | `parallel` | `None` |

No se elimina ni se renombra nada. `DumpPlan.fingerprint()` no cambia (lo fija un test en L0.3).

## 8. Estrategia de pruebas

- **Unitarios**: SQLite en memoria, en un shell **sin URLs del banco** (puerta de la ola 13).
- **Integración**: banco `docker-compose.bench.yml` y `pytest -m integration` por motor tocado. SQL Server y Oracle solo
  en local.
- **Red de regresión**: la matriz L0.2. Cada `xfail` estricto que pase a XPASS obliga a quitar la marca en la historia que
  lo arregla.
- **Web**: suites completas de backend y frontend por historia. En H6, además, con la librería local en un entorno
  desechable. `tests/integration/test_bench_dump.py` con el banco antes de H9.
- **Documentación**: `zensical build --strict` en los dos repositorios antes de cada VERSION.

---

# AUDIT_PLAN

## Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| P-02 cambia la vía por defecto del INSERT en SQL Server: una conversión no exacta alteraría datos | Mismas reglas que el UPDATE (`_json_column`); el lote que no sea exacto va por `executemany`; test de equivalencia exacta con los dos drivers; `insert_via_openjson=False` para volver |
| Los cambios de DDL (L0.4–L0.6, L3.3b) cambian `MigrationPlan.fingerprint()` y los `statements_hash` de los planes guardados en la web | Son correcciones de pérdida de datos (precedentes MINOR); nota en el CHANGELOG y en la guía de la web («vuelve a planificar»). Según `MigrateApplyParams`, la aplicación usa el plan guardado y su modo seco, sin volver a planificar, así que un plan ya guardado seguiría aplicándose (**a confirmar en W-B0** con un plan guardado con 9.0.1) |
| TY-08 excluye columnas que el usuario de `bulk` podía estar enviando: hoy fallan con error del motor | Aviso en el log y en `DumpPlan.warnings`; es una corrección |
| D-01 toca la normalización común a toda la carga | Tests de equivalencia con la ruta anterior en todos los casos de `test_normalize.py` y matriz L0.2 |
| PK `NUMBER` → `BIGINT`: valores por encima de 9,2·10¹⁸ no caben | Aviso de rango en el plan; D-5 permite elegir `NUMERIC(38,0)` |
| `expected_fingerprint` mal usado bloquea volcados legítimos si el catálogo cambia | Error explícito y traducido en la web, con «volver a la vista previa» |
| Estimaciones de recuento desfasadas (estadísticas viejas) | Opt-in y rotuladas «≈» (D-1); el progreso lo indica |

## Riesgos técnicos (incluye LSP/ISP)

- **LSP**:
  - Las estrategias nuevas (`MSSQLOpenJsonInsertStrategy`, `oracle_direct_path`) implementan
    `InsertExecutionStrategyProtocol` y respetan su *fallback* para los `stmt` que no son `Insert`.
  - Se añaden a `tests/unit/test_protocol_conformance.py`.
  - Sin contratos async (ni `bulk` ni `dump` tienen variante async).
- **ISP**:
  - `DumpConfig` crece en 9–12 campos. Para no crear un objeto «todo en uno», las políticas de valores pueden agruparse
    en un `ValuePolicies` (ver «Simplificaciones»).
  - `MigrationPlanner` crece en 4–5 parámetros con nombre y valor por defecto.
- **Huella del volcado**: ninguna historia puede cambiar `skipped_columns`/`required_target_columns`; lo fija el test de
  L0.3.
- **Fixture de mapas**: se regenera a mano; un cambio de mapa olvidado lo detecta `test_type_maps_reference.py`.
- **Tamaño de la ola**: unos 30 commits en la librería y 15 en la web; las ramas pueden vivir semanas.
  - Mitigación: rebase de `develop` antes de H6 y antes de H7.
  - Los spikes que no pasen se recortan sin afectar a la versión.
- **Banco compartido**: un solo A/B a la vez (ORA-00054); SQL Server y Oracle solo en local. La integración de esos motores
  depende de la máquina del desarrollador.
- **Coordinación**: si H6 descubre un fallo de API, se corrige en la librería antes de H7. Después de H7 rompería la regla
  de una sola subida (9.1.1).

## Riesgos de seguridad

| Riesgo | Mitigación |
|---|---|
| SQL construido con identificadores (OPENJSON, `INSERT … SELECT`, proyección en origen) | `quote_identifier`/`quote_table`/`identifier_preparer` existentes; los valores siempre van en parámetros (el JSON es un parámetro); expresiones de proyección de un registro fijo, sin entrada del usuario |
| P-00 lee el origen con el usuario del destino | Sonda `SELECT … WHERE 1=0`: no concede privilegios ni los amplía; opt-in |
| P-01 se salta triggers y constraints | Solo con las constraints desactivadas por el propio dump, que las valida después; opt-in; commit por lote registrado en la auditoría |
| `bfile_mode="content"` lee ficheros del servidor de Oracle | Opt-in, documentado; solo el contenido de BFILE ya referenciado en la tabla |
| Timeouts más largos en la web (W-05) | Se acotan con `LONG_JOB_TIMEOUT` y `worker_concurrency`, como el resto de operaciones largas |
| Opciones nuevas en la web | `Literal` y rangos de Pydantic; reglas 5 y 6 de la web intactas (secretos y escritura en destino) |

## Simplificaciones posibles

- **Políticas de valores agrupadas**: `DumpConfig.value_policies: ValuePolicies` (dataclass congelada) en lugar de cinco
  campos sueltos. Es más fácil de pasar desde la web y no infla `DumpConfig`. Recomendada.
- **D-04 solo con `expected_fingerprint`**: sin `run(plan=…)`. Basta para la web y evita aceptar planes de otra
  configuración.
- **P-03**: si L1.1 llega a −80 %, el spike L2.3 puede darse por descartado sin medir.
- **L3.6/W-B6 (por columna)**: en alcance por decisión del usuario (D-3). Lo más sencillo es reutilizar la validación y
  la serialización de `type_overrides`. Para avisar antes de cargar de que los datos no caben en el tipo elegido se
  combina con `profile_data` (L3.1).

## Fuera de alcance (confirmado)

TY-11, P-04, P-06, P-09, D-06, W-07, W-09, W-11 y W-12 (motivos en §1).

## Veredicto

**Veredicto: GO_CONDICIONAL**

Condiciones:
1. Respuesta a las decisiones D-1 a D-5.
2. Antes de H1, commit `docs(ia)` con los cambios de documentación pendientes (sesión 2026-12-17, plantilla traducida,
   `standards.md`, este plan), para que las ramas de la ola empiecen limpias.
3. Banco levantado y línea base de L0.1 medida antes de empezar F1.
4. H6 en verde antes de publicar 9.1.0.
5. Cada historia `perf` pasa su puerta (§4); si no, no se commitea como `perf`.
6. Ninguna historia cambia `DumpPlan.fingerprint()` ni elimina o renombra API pública (MINOR).

## Decisiones para el usuario (aprobadas el 2026-12-18: la recomendación de cada fila)

| ID | Decisión | Recomendación |
|---|---|---|
| D-1 | ¿Reabrir la estimación de recuentos (D-4 de la web, «No por ahora»)? Los dos motivos técnicos del descarte desaparecen si la ofrece la librería en `metadata/` | **Sí, como opción** (`row_count_mode="estimate"`); por defecto, exacto |
| D-2 | ¿Validación cruzada H6 con la librería local en un entorno desechable, sin tocar `pyproject.toml` ni `uv.lock` (la ADR-006 queda intacta)? | **Sí**: es lo que permite una sola subida de versión sin riesgo de 9.1.1 |
| D-3 | ¿Alcance de F3? | **Decidido (usuario, 2026-12-18): hasta L3.6**, con el tipo por columna (L3.6/W-B6) incluido |
| D-4 | ¿`insert_via_openjson=True` por defecto (como `update_via_staging` desde 7.2.0)? | **Sí**, si pasa la puerta; solo con pymssql si pyodbc empeora |
| D-5 | PK `NUMBER` de Oracle sin precisión: ¿`BIGINT` o `NUMERIC(38,0)`? | **`BIGINT`** (rendimiento de joins), con aviso de rango y `NUMERIC(38,0)` disponible por `type_overrides` |

## Siguiente paso

Tras la aprobación y las decisiones:
1. Commit `docs(ia)` y creación de las ramas `feat/ola15-rendimiento-tipos` (H0).
2. IMPLEMENT empezando por H1 (L0.1, banco y línea base) y H2 (parte A de la web) en paralelo.
