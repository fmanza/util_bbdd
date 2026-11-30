# PLAN + AUDIT_PLAN — Huecos G59–G61 y toda la deuda abierta de util_bbdd

- Fecha: 2026-11-30 · Rama base: `develop` (HEAD `3dc4ccdb`, util_bbdd 5.10.0)
- Fuentes: `util_bbdd_web/docs/plan/UTIL_BBDD_GAPS.md` (G58–G61 abiertos, G7/G16 informativos), su sesión
  `2026-11-29-ejecuciones-resultados` (E5/E6, P2/P3), `.ai/CURRENT_STATE.md` (F5) y el cierre de 5.10.0
  (`.ai/sessions/2026-11-25-i18n-resultados/TRACEABILITY.md`, opcionales I-1/I-2).
- Estado: **PLAN + AUDIT_PLAN v3, aprobado** el 2026-11-30 (v1 cubría solo G59–G61; v2 añadió toda la deuda en
  fases). Decisiones del usuario: **D1 = una sola release**, **D8 = hacer ya la 6.0.0**, resto según la
  recomendación. Consecuencia: **todas las fases F1–F7 van en una única release 6.0.0 (MAJOR)**; las líneas
  «VERSION 5.x» de cada fase quedan como cierre de fase (CHANGELOG `[Unreleased]` + AUDIT_CODE), sin tag.

---

## 1. Inventario completo (verificado contra el código)

| ID | Deuda | Verificación en 5.10.0 | Fase |
|---|---|---|---|
| G60 | Sin filtro de tablas en el grafo de todas las tablas | `generate_all_tables_graphs_ext` (`analysis/graphviz_ext.py:1148`) usa `_get_all_table_names()` sin filtro; `TableFilter` (`metadata/table_filter.py:28`) ya lo usan doc, plan y dump | F1 |
| G61 | Grafos de todas las tablas en serie | `_generate_all_tables_batch` (`analysis/base.py:808`) recorre tabla a tabla con un `dot.pipe` por página; `prefetch()` (`graphviz_ext.py:707`, lotes `dot -O` de hasta 200 grafos, `render_workers` en paralelo) solo lo usa la documentación | F1 |
| I-2 | El tamaño del inventario de almacenamiento llega al Excel como texto (no suma ni ordena) | `ExcelGenerator._build_storage_row` (`doc/infrastructure/renderers/excel_generator.py`) convierte solo `numeric_columns`; el resto, `str(value)`. **Causa exacta por confirmar en F1** (columna no marcada como numérica o tamaño ya formateado con unidades en la consulta) | F1 |
| G59 | No se puede elegir el tipo destino en `MigrationPlanner` | Mapas privados `migrate/_compat/type_map_*.py`; `proposals` son texto libre (41 entradas); `MARIADB_TO_ORACLE["DATETIME"] = DATE` (INFO, pierde fracciones) | F2 |
| P2 | ¿Origen MySQL con los mapas de MariaDB? | **Sí**: `planner.py:283-308` usa `MariaDBTo{Oracle,SQLServer,PostgreSQL}Transformer` | F2 (cerrada) |
| P3 | ¿El IR conserva la precisión fraccionaria? | **No**: `CanonicalColumn` (`ir/models.py:147`) no tiene campo; el extractor MariaDB pone `source_type = base_type.upper()`. El `COLUMN_TYPE` (`datetime(3)`) sí está en `ColumnMeta.data_type` | F2 |
| DT-1 | 41 `proposals` de texto libre que mezclan tipo y comentario (`"NUMBER(1,0) para BIT(1)"`, `"JSON -- Oracle 21c+"`) | `grep proposals= type_map_*.py` | F3 |
| DT-2 | 12 dataclasses de mapeo casi idénticas (`TypeMappingMariaToOracle`, `TypeMapping`, `TypeMappingSQLServer`…) | `migrate/_compat/type_map_*.py` | F3 |
| G58 | Excepciones solo en español; la web las interpola en frases en inglés | `DatabaseException` (`_core/exceptions.py:17`) tiene `message/operation/db_type/details`, sin código estable. `raise ValueError/TypeError`: bulk 46, connection 30, migrate 16, _core 15, metadata 8, dump 7, doc 7, audit 5, query 4, analysis 4, resto ≤3. Excepciones propias: connection 63, audit 27, managers 26, doc 21, factory 17, migrate 16, comparar 15… | F4 |
| I-1 | Recomendaciones de `EngineReadinessAdvisor` sin traducir | `AdvisoryFinding(level, param, current, recommendation)` (`connection/_advisory.py:35`) con texto en español; informe cacheado por `Engine` (`performance_advisor.py:105`, `WeakKeyDictionary`) sin idioma | F5 |
| G7 | `SchemaComparator` sobre `Inspector`, no sobre `SchemaSnapshot` (ADR-003) | `comparar/comparator.py:95` (`compare(source: Inspector, target: Inspector, …)`), 1 663 líneas en `comparar/`, 11 ficheros de test | F6 |
| F5a | Retirar `markdown.mkdocs_yml` (anunciado para 6.0.0) | `markdown_generator.py:477-482` (aviso de desuso desde 5.6.0) | F7 |
| F5b | Issue ORA-03106 sin publicar | `.ai/sessions/2026-10-01y-ora03106-repro/ISSUE_DRAFT.md`; lo publica el usuario | F7 (externo) |
| W-1 | Cabecera desfasada de `UTIL_BBDD_GAPS.md` («Versión analizada: 4.0.0») y estados de G58–G61 | Repo util_bbdd_web | FW |
| G16 | `init_command` de MariaDB ejecuta SQL arbitrario | Informativo: la web lo bloquea (`kind=blocked`); no es un defecto de la librería | Sin acción (§4) |

---

## 2. Fases

Orden por valor para la web y por dependencias. Cada fase sigue IMPLEMENT → AUDIT_CODE → (VERSION si cierra una
release). Puerta de cada fase: `ruff check`, `ruff format`, `mypy` completo, `pytest` en shell limpio sin URLs del
banco, `zensical build --strict`; `gen_arquitectura_capas.py` si cambia algún import entre paquetes.

```mermaid
flowchart LR
  F1["F1 analysis: G60 + G61 + I-2"] --> F2["F2 migrate: G59 (+P3)"] --> F3["F3 refactor mapas: DT-1 + DT-2"]
  F3 --> F4["F4 códigos de error: G58"] --> F5["F5 advisor i18n: I-1"] --> F6["F6 comparar sobre SchemaSnapshot: G7"]
  F6 --> F7["F7 retirar mkdocs_yml y desusos (F5a)"] --> R(["release 6.0.0"])
  R -.-> FW["FW web: E5, E6, códigos de error, locale del advisor"]
```

Cada fase termina con su AUDIT_CODE y su commit (Conventional Commits, entrada en `CHANGELOG.md` `[Unreleased]`);
el único VERSION es el de 6.0.0, al final.

### F1 — `analysis` y `doc`: filtro y paralelo de grafos, tamaños numéricos

Desbloquea la entrega E6 de la web. Tipo: `feat(analysis)`, `perf(analysis)`, `fix(doc)`.

**G60 — filtro**

| # | Cambio | Dónde |
|---|---|---|
| 1.1 | `generate_all_tables_graphs_ext(..., table_filter: TableFilter \| None = None)`; filtra antes de `_select_tables_to_process`; sin coincidencias → `ValueError` (criterio de `MigrationPlanner.plan`) | `graphviz_ext.py`, helper `_filter_table_names` en `base.py` |
| 1.2 | Mismo parámetro en `generate_all_tables_graphs` de matplotlib (comparte el lote) | `matplotlib_graph.py` |
| 1.3 | Semántica: el filtro elige las **tablas centrales**; los vecinos por FK de fuera **se siguen dibujando**; `TableFilter.frontier` no aplica (documentado) | docstrings, `docs/` |
| 1.4 | `count_graph_tables(table_filter=None, skip_tables_without_relations=True) -> int` sin renderizar (estimación previa que pide la web) | `base.py` |

**G61 — paralelo** (reutiliza `prefetch`, ya probado en la documentación)

| Punto | Decisión |
|---|---|
| Mecánica | En Graphviz, `_generate_all_tables_batch` procesa **tandas**: `self.prefetch(lambda t: self.pipe_paginated_graph_ext(t, …), tanda)` y después escribe tabla a tabla; cada `pipe` real recoge su `Future` |
| Tanda | Acotada en tablas (p. ej. `render_workers × 25`; constante privada medida en el banco) para que progreso y cancelación no esperen minutos |
| Progreso | Sin cambios de contrato: un evento `"tables"` por tabla escrita |
| Cancelación | `reporter.check` antes de cada tanda y de cada tabla; una tanda en curso termina (latencia máxima = una tanda; documentado) |
| Errores | Sin cambios: el `Future` de un grafo fallido lleva la excepción exacta (garantía de `prefetch` desde 2.2.3) |
| Memoria | Solo los bytes de una tanda |
| `prefetch` del usuario | Se descarta al empezar (docstring) |
| Salida | Idéntica byte a byte a 5.10.0 (test serie vs. paralelo) |
| Aceptación | ≥ 3× con `render_workers=4` en un schema SQLite sintético de ~300 tablas; resultado en `build/logs/graph_parallel_bench.txt` |

**I-2 — tamaños numéricos en Excel**: confirmar la causa; si la consulta devuelve texto con unidades, añadir una
columna numérica en bytes (la de texto se conserva por compatibilidad) y marcarla en `numeric_columns`; si solo falta
marcarla, marcarla. Test: celda `int`/`float` en la hoja de almacenamiento.

**Tests**: filtro include/exclude; `ValueError` sin coincidencias; vecinos fuera del filtro presentes en el DOT;
total del progreso igual al filtrado; matplotlib con filtro; `count_graph_tables`; serie = paralelo byte a byte;
cancelación entre tandas; grafo fallido dentro de una tanda; I-2.

**Cierre de F1** (sin tag): CHANGELOG `[Unreleased]`, guía de `analysis`, `docs/guides/` de documentación (I-2).

### F2 — `migrate`: elegir el tipo destino (G59, P3)

Desbloquea la entrega E5 de la web. Tipo: `feat(migrate)`.

| # | Cambio | Dónde |
|---|---|---|
| 2.1 | Catálogo estructurado `TypeChoice(source_type, default, alternatives, code, reason)` (frozen) en **un** fichero de datos, independiente de los `proposals` | `migrate/_compat/type_choices.py` (nuevo) |
| 2.2 | `CanonicalColumn.fractional_precision: int \| None = None`, leído por los extractores MariaDB/MySQL (`datetime(n)`, `timestamp(n)`, `time(n)` de `COLUMN_TYPE`), SQL Server (`datetime2(n)`, `time(n)`; `datetime` = 3) y Oracle (`TIMESTAMP(n)`); campo opcional en `to_dict` (sin subir `FORMAT_VERSION`) | `ir/models.py`, `ir/_serialization.py`, `extractors/*.py` |
| 2.3 | Sustitución genérica en `BaseTransformer._transform_table`, tras `_transform_column`: si el tipo origen está en `type_overrides`, `target_type` = alternativa con `(n)` = `fractional_precision` cuando aplica; aviso `TYPE_OVERRIDDEN` (INFO) en lugar del del mapa | `transformers/_base_transformer.py` |
| 2.4 | `MigrationPlanner(..., type_overrides: Mapping[str, str] \| None = None)` validado en el constructor (`ValueError` con tipo, par y alternativas válidas); `MigrationPlanner.type_choices(source, target)` estático; `TypeChoice` exportado en `util_bbdd.migrate` | `planner.py`, `migrate/__init__.py` |
| 2.5 | `MigrationPlan.type_overrides` (opcional en `to_dict`/`from_dict`) | `ir/models.py` |
| 2.6 | Valor por defecto con `fsp > 0` (D3): `DATETIME(n)` → Oracle `TIMESTAMP(n)`; SQL Server `DATETIME` → Oracle `TIMESTAMP(3)`; con `fsp = 0`, `DATE` como hoy | mapas + transformers |

Catálogo inicial (fecha y hora; el resto de alternativas entra en F3):

| Par | Tipo origen | Por defecto | Alternativas |
|---|---|---|---|
| MariaDB/MySQL → Oracle | `DATETIME` | `DATE` / `TIMESTAMP(n)` si `fsp>0` | `TIMESTAMP`, `DATE` |
| MariaDB/MySQL → Oracle | `TIME` | `VARCHAR2(15)` | `INTERVAL DAY TO SECOND` |
| MariaDB/MySQL → Oracle | `TIMESTAMP` | `TIMESTAMP` | `TIMESTAMP WITH LOCAL TIME ZONE` |
| SQL Server → Oracle | `DATETIME` | `TIMESTAMP(3)` | `DATE` |
| SQL Server → Oracle | `TIME` | `VARCHAR2(15)` | `INTERVAL DAY TO SECOND` |
| Oracle → MariaDB/MySQL | `DATE` | `DATETIME` | `DATE` |
| Oracle → PostgreSQL | `DATE` | `TIMESTAMP` | `DATE`, `TIMESTAMP(0)` |
| Oracle → SQL Server | `DATE` | `DATETIME2` | `DATE`, `DATETIME2(0)` |
| MariaDB/MySQL → PostgreSQL | `TIMESTAMP` | `TIMESTAMPTZ` | `TIMESTAMP` |
| MariaDB/MySQL → SQL Server | `TIMESTAMP` | `DATETIME2` | `DATETIMEOFFSET` |
| SQL Server → MariaDB/MySQL | `DATETIMEOFFSET` | `VARCHAR(35)` | `DATETIME(6)` |

**Tests**: `type_choices` por par (MySQL = MariaDB, MySQL↔MariaDB vacío); validación de `type_overrides`; coherencia
catálogo ↔ mapas (el `default` es lo que produce el transformer sin override); DDL de los 11 casos con IR sintético;
`fsp` 0/3/6; FK alineada con override (`align_fk_types`); `to_dict`/`from_dict` con `statements_sha256` estable;
extractores con `ColumnMeta` de prueba. Banco opcional (`integration`): MariaDB → Oracle con `DATETIME(6)`.

### F3 — `migrate`: unificar los mapas de tipos (DT-1, DT-2)

Tipo: `refactor(migrate)`; **sin cambio funcional** (el DDL generado no cambia).

| # | Cambio |
|---|---|
| 3.1 | Una sola dataclass `TypeMapping(source_base, target_type, warning_msg, proposals, requires_ddl_comment, ddl_comment, severity)` para los 12 mapas; los nombres antiguos quedan como alias privados (son de `_compat`, no API pública) |
| 3.2 | Los `proposals` que son un tipo aplicable pasan al catálogo de F2 como alternativas (`JSON` Oracle 21c+, `NUMBER(1,0)` para `BIT(1)`, `BLOB` para `VARBINARY(n>2000)`…); los que son consejo (`CHECK (col IN …)`) se quedan como texto del aviso |
| 3.3 | Red de seguridad antes de tocar nada: test de referencia que genera el DDL de un IR sintético con **todos** los tipos de los 12 mapas y lo compara byte a byte antes/después |

**Cierre de F2 + F3** (sin tag): CHANGELOG `[Unreleased]` con nota de **cambio de comportamiento** de 2.6, guías
`migrate_*` («Elegir el tipo destino» con la tabla del catálogo).

### F4 — Códigos de error estables (G58)

Tipo: `feat(exceptions)`. Aditivo: nada deja de ser la clase que era.

| # | Cambio |
|---|---|
| 4.1 | `DatabaseException(..., code: str \| None = None, params: Mapping[str, object] \| None = None)`; atributos `code` y `params` (inmutable). Mensaje en español sin cambios |
| 4.2 | Para los `ValueError`/`TypeError` de validación: subclases que heredan **también** de `ValueError`/`TypeError` (patrón ya usado por `MigrationPlanValidationError`, `DocumentationConfigError`, `AuditConfigError`), de modo que `except ValueError` sigue funcionando |
| 4.3 | Catálogo de códigos en un único módulo (`_core/error_codes.py`, constantes `StrEnum`) y página `docs/api/error_codes.md` generada o comprobada por test (código único, documentado, con sus `params`) |
| 4.4 | Alcance por tandas, empezando por lo que llega a la web: **4a** `migrate` (incluido el catálogo de F2), `metadata/table_filter`, `doc`, `dump`, `analysis` (~34 `raise ValueError` + excepciones propias de esos paquetes); **4b** `connection`, `factory`, `managers`, `_drivers`; **4c** `bulk`, `audit`, `query`, `validators`, `progress`, `executors`, `_core` |
| 4.5 | Test de inventario: todo `raise` de una excepción pública en `src/` lleva `code` (lista de excepciones explícitas para lo que no se migre, con motivo) |

### F5 — Recomendaciones del advisor traducibles (I-1)

Tipo: `feat(connection)`. Reutiliza el patrón de F4.

| # | Cambio |
|---|---|
| 5.1 | `AdvisoryFinding` añade `code` y `params` (opcionales); `recommendation` se sigue rellenando en español (compatibilidad) |
| 5.2 | La caché por `Engine` guarda hallazgos **sin idioma** (código + parámetros); el texto se compone al leer con el `Translator` de 5.10.0 (`locale`); catálogos `data/i18n/{es,en}/advisor.json` |
| 5.3 | Salidas que lo muestran (sección «Condiciones del motor» de `doc`, `bulk`, `dump`) usan el `locale` de la operación |
| 5.4 | Test con `tests/unit/i18n/_leftovers.py`: ninguna recomendación en español con `locale="en"` |

**Cierre de F4 + F5** (sin tag): CHANGELOG `[Unreleased]`, `docs/api/error_codes.md`, guía para consumidores
(«componer el mensaje por `code` y `params`»).

### F6 — `SchemaComparator` sobre `SchemaSnapshot` (G7) — **re-alcance en IMPLEMENT (ver nota)**

Tipo: `refactor(comparar)` con una ampliación aditiva de entrada; se recomienda ejecutarla con `/metadata-centralization`.

| # | Cambio |
|---|---|
| 6.1 | `compare()` acepta `Inspector` **o** `MetadataSource`/`SchemaSnapshot`; internamente, un adaptador lee columnas, PK, índices, FK, vistas y rutinas del snapshot (una consulta por tipo y schema, ADR-003) |
| 6.2 | Con `Inspector` y motor con `CatalogDialect`, se construye el snapshot; sin `CatalogDialect` (p. ej. un dialecto SQLAlchemy no registrado) se mantiene el camino `Inspector` actual |
| 6.3 | Red de seguridad: `SchemaDiff` idéntico por ambos caminos en SQLite y en los motores del banco (`integration`) |
| 6.4 | Medición del número de consultas antes/después (debe bajar en MariaDB/MySQL/SQL Server) |

**Cierre de F6** (sin tag): CHANGELOG `[Unreleased]`.

> **Nota de IMPLEMENT (2026-11-30)**: 6.3 («`SchemaDiff` idéntico») no es posible. `comparar` compara `str()` de los
> tipos genéricos de SQLAlchemy (`VARCHAR(50)`), que es lo que permite comparar motores distintos; `SchemaSnapshot` da
> el tipo nativo (`character varying(50)`) y cambiaría todos los diffs y marcaría como distintos todos los tipos entre
> motores. Se aplicó la parte sin riesgo: `comparar/` deja de llamar al catálogo (`metadata.reflection.table_names`/
> `view_names`; las vistas ya salían del snapshot) y se registra la excepción en ADR-003. 6.1, 6.2 y 6.4 no se hacen.

### F7 — Retiradas de la 6.0.0 (MAJOR) y externos (F5a, F5b)

| # | Cambio |
|---|---|
| 7.1 | Retirar `markdown.mkdocs_yml` y la función `mkdocs_yml` del sitio Markdown; opción desconocida → `DocumentationConfigError` con mensaje de migración |
| 7.2 | Revisar en el mismo MAJOR los demás «en desuso» del CHANGELOG (inventario en la propia fase; no se inventan aquí) |
| 7.3 | Guía de migración 5.x → 6.0 en el CHANGELOG y `docs/guides/` |
| 7.4 | ORA-03106: lo publica el usuario desde `ISSUE_DRAFT.md` (no se publica nada sin su permiso) |

Se ejecuta en esta release (D8). Al ser MAJOR, F7 es también el momento de convertir en incompatibles los cambios
que en F1–F6 se diseñaron aditivos solo si el inventario 7.2 lo justifica; por defecto se mantienen aditivos.

**VERSION 6.0.0** (cierre de todo el plan): `pyproject.toml` → `6.0.0`, CHANGELOG `[6.0.0]` con «Cambios
incompatibles» (7.1, 7.2) y «Cambios de comportamiento» (2.6), guía de migración 5.x → 6.0, líneas de instalación
`@v6.0.0`, `sync.instructions.md`, `zensical build --strict`, wheel. `TRACEABILITY.md` con «Directrices para Futuras IAs».

### FW — util_bbdd_web (fuera de este repo; registro de dependencias)

Todo llega a la vez con util_bbdd 6.0.0 publicada (D1): E5 y E6 esperan a que terminen F1–F7.

| Hueco | En la web tras 6.0.0 |
|---|---|
| G60/G61 | E6: «Incluir/Excluir» con «Probar patrones» y estimación (`count_graph_tables`) en `relationship_graph`; `UBW_GRAPH_WORKERS` → `render_workers` |
| G59 | E5: grupo «Tipos de datos» desde `type_choices`; `MigratePlanParams.type_overrides` |
| G58 / I-1 | Mensajes por `code`/`params` (ADR-015); `locale` del advisor |
| F7 | Comprobar que no usa `markdown.mkdocs_yml` (no lo usa desde G55) ni lo retirado en 7.2 |
| W-1 | Cabecera de `UTIL_BBDD_GAPS.md` y G58–G61 → «Resuelto en util_bbdd 6.0.0» |

La release la publica el usuario (push, tag, wheel y notas, `docs/guides/release_guide.md` §5–7).

---

## 3. Release

| Release | Fases | Tipo | Desbloquea |
|---|---|---|---|
| **6.0.0** | F1–F7 | MAJOR (retiradas de F7; cambio de comportamiento 2.6) | E5, E6, errores y advisor en inglés en la web |

Consecuencia aceptada de D1: la web no recibe E6 hasta que termine todo el plan. Si en algún momento corre prisa,
`develop` queda estable al cierre de cada fase y se podría publicar una 5.11.0 intermedia con F1 (no planificado).

---

## 4. Fuera de alcance justificado

- **G16** (`init_command`): la librería debe permitirlo (es una opción legítima del driver); la protección es de la
  web. Se cierra como informativo, sin acción.
- **Selector de tipo por columna** (M-D de la web): sobre F2, en una fase posterior si la web lo pide.
- **S-1** (`bulk` con procesos) y las dos limitaciones de driver de `docs/roadmap.md`: siguen aparcados (NO_GO
  hasta ≥ 10M filas por tabla).

---

## 5. Decisiones (aprobadas el 2026-11-30)

| # | Decisión | Elegida |
|---|---|---|
| D1 | Releases | **Una sola release** con todas las fases (usuario; distinta de la recomendación) |
| D2 | Granularidad de `type_overrides` | Por tipo origen (recomendada) |
| D3 | Valor por defecto con `fsp > 0` (2.6) | `TIMESTAMP(n)` por defecto (recomendada) |
| D4 | Semántica del filtro en grafos | Tablas centrales, vecinos visibles (recomendada) |
| D5 | Filtro también en matplotlib y `count_graph_tables` | Sí (recomendada) |
| D6 | G58: ¿códigos o mensajes traducidos? | `code` + `params`, la web compone (recomendada) |
| D7 | G58: alcance | 4a–4c completo, con test de inventario (recomendada) |
| D8 | 6.0.0 | **Hacerla ya**, en esta misma release (usuario; distinta de la recomendación) |

Con D1 + D8, la única release es **6.0.0**.

---

## 6. AUDIT_PLAN

| Criterio | Resultado | Nota |
|---|---|---|
| Inventario completo | ✅ | G58–G61, G7, G16, I-1, I-2, DT-1, DT-2, F5a/F5b, W-1; P2/P3 resueltas en el análisis |
| Rutas y símbolos verificados | ✅ | `planner.py:100,182,283`, `base.py:808`, `graphviz_ext.py:45,707,1148`, `table_filter.py:28`, `ir/models.py:147,343`, `_core/exceptions.py:17,182`, `_advisory.py:35`, `performance_advisor.py:105`, `comparator.py:95`, `markdown_generator.py:477` |
| Fases separadas por tipo (feat/perf/refactor/fix) | ✅ | F3 y F6 son refactor sin cambio funcional, con red de seguridad byte a byte o `SchemaDiff` idéntico |
| Contrato público / SemVer | ✅ | F1–F6 aditivos; 2.6 cambia DDL generado; F7 rompe → la release única es 6.0.0 (MAJOR) con guía de migración |
| Riesgo D1: release grande | Mitigado | Commit y AUDIT_CODE por fase; `develop` estable al cierre de cada fase; puerta completa en cada una |
| SOLID / DRY | ✅ | Catálogo de tipos aparte (SRP); sustitución en la base (OCP); F1 reutiliza `prefetch`; F4 un único catálogo de códigos; F5 reutiliza `Translator` |
| ADR-003 | ✅ | F2 lee `ColumnMeta` ya obtenido; F6 lo completa en `comparar` |
| Tests deterministas sin BD | ✅ | IR sintético y SQLite; banco solo `integration` |
| Riesgo F1: cancelación más lenta | Aceptado | ≤ una tanda acotada; documentado |
| Riesgo F2: FK con tipos distintos | Mitigado | Override por tipo origen + `align_fk_types` + test |
| Riesgo F2: P3 en origen Oracle/PostgreSQL | Abierto menor | Confirmar qué trae `ColumnMeta`; si no llega, `fractional_precision=None` y sin `(n)` |
| Riesgo F4: volumen (~140 `ValueError` + ~230 excepciones propias) | Mitigado | Tandas 4a–4c y test de inventario; herencia de `ValueError` mantiene los `except` existentes |
| Riesgo F5: caché del advisor | Mitigado | Hallazgos sin idioma en caché; texto al leer |
| Riesgo F6: diferencias Inspector vs. snapshot | Mitigado | Camino `Inspector` como respaldo y comparación de `SchemaDiff` en el banco |
| Riesgo I-2: causa sin confirmar | Abierto menor | Primer paso de F1; arreglo pequeño en cualquier caso |
| Documentación | ✅ | Por fase: CHANGELOG, guías `analysis`/`migrate`/`doc`, `docs/api/error_codes.md`, guía 6.0 |
| Publicación | ✅ | Push, tags y wheels, el usuario |

**Veredicto: GO** — D1–D8 decididas. Quedan dos riesgos menores (P3 en Oracle/PostgreSQL e I-2) que se cierran en el
primer paso de F2 y F1 y no cambian el plan.
