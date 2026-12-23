# División de los ficheros grandes: PLAN + AUDIT_PLAN (util_bbdd 9.9.2)

Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que cada fichero tenga un motivo para cambiar, sin tocar el comportamiento ni la API pública.

## Hallazgos

Hay 13 módulos de 1000 líneas o más. El tamaño solo no decide: cuenta si mezclan responsabilidades y cuánto los atan las pruebas.

| Fichero | Líneas | Mezcla | Atadura de las pruebas | Decisión |
|---|---|---|---|---|
| `dump/orchestrator.py` | 2401 | Planificar, vaciar, tipos, rangos, cargar, auditar | 75 sustituciones por nombre | **Dividir** |
| `bulk/crud.py` | 2367 | CRUD, vista previa, paralelo, mantenimiento, SQL | 5 sustituciones; nombres `__privados` usados en pruebas | **Dividir en parte** |
| `doc/infrastructure/renderers/html_generator.py` | 1957 | Páginas, colecciones, datos de detalle, diagramas | Unas 30 funciones privadas llamadas desde pruebas | **Dividir** |
| `comparar/reporters/sql_reporter.py` | 1668 | Tablas, columnas por motor, constraints, vistas, rutinas | 4 funciones privadas | **Dividir** |
| `comparar/comparator.py` | 1380 | Comparar y, aparte, normalizar y emparejar | 5 sustituciones | **Dividir** |
| `doc/infrastructure/renderers/word_generator.py` | 1379 | Secciones, rutinas, diagramas | 17 funciones privadas | **Dividir en parte** |
| `migrate/views/_rewrites.py` | 1212 | Reescrituras cortas y todo `CONNECT BY` | Ninguna | **Dividir** (el primero) |
| `doc/infrastructure/renderers/excel_generator.py` | 1313 | Una hoja tras otra | Baja | No |
| `analysis/graphviz_ext.py` | 1294 | Un solo tema: el grafo | La web importa esta ruta | No |
| `bulk/_execution/parallel_loader.py` | 1238 | Un solo tema: cargar por particiones | Alta | No |
| `managers/sync_mgr.py` | 1045 | API pública fina, espejo de `async_mgr.py` | Media | No |
| `migrate/ir/models.py` | 1002 | Modelo de datos; lo importan 57 ficheros | 67 ficheros de prueba | No |
| `migrate/planner.py` | 1000 | Un solo tema: planificar | 7 sustituciones | No |

**Por qué no los otros seis**: son grandes, pero hablan de una sola cosa. Partirlos obligaría a saltar entre ficheros sin aclarar nada.

### Lo que hace segura la división del orquestador

Las 75 sustituciones apuntan a nombres de `util_bbdd.dump.orchestrator` (`_read_chunks` 27, `ConstraintManager` 21, `BulkCrud` 10, `ParallelBulkLoader` 7, `copy_table` 4…). Si el código que los usa se mudara, esas pruebas dejarían de interceptar **sin avisar**.

Se ha medido grupo a grupo: ninguno de los siete que se proponen mover usa esos nombres. La carga, que sí los usa, se queda.

## Historias

Cada una es un commit de solo movimiento.

| ID | Qué sale | A dónde |
|---|---|---|
| S1 | `CONNECT BY` completo: `migrate/views/_rewrites.py:361-1178` | `migrate/views/_connect_by.py` |
| S2a | Metadatos de los dos lados y columnas comunes: `dump/orchestrator.py:2129-2230` | `dump/_catalog.py` |
| S2b | Plan, colisiones y avisos de tipos: `dump/orchestrator.py:338-569` y `dump/orchestrator.py:1349-1403` | `dump/_planning.py` |
| S2c | Proyecciones y políticas de lectura: `dump/orchestrator.py:145-152` y `dump/orchestrator.py:1268-1347` | `dump/_read_plans.py` |
| S2d | Vaciado del destino: `dump/orchestrator.py:985-1121` | `dump/_cleanup.py` |
| S2e | Rangos de PK, hilos y avisos del pool: `dump/orchestrator.py:1660-1785`, `dump/orchestrator.py:2009-2073` y `dump/orchestrator.py:2310-2401` | `dump/_concurrency.py` |
| S3 | Creación de tablas, columnas por motor, constraints y comentarios, vistas y rutinas: `comparar/reporters/sql_reporter.py:786-1609` | Módulos `comparar/reporters/_sql_*.py` |
| S4 | Colecciones: `doc/infrastructure/renderers/html_generator.py:849-1202`; datos de detalle y diagramas: `doc/infrastructure/renderers/html_generator.py:1333-1957` | `doc/infrastructure/renderers/html/` |
| S5 | Funciones puras de normalizar y emparejar: `comparar/comparator.py:1054-1357` | `comparar/_matching.py` |
| S6 | Vista previa `bulk/crud.py:1071-1177`, paralelo `bulk/crud.py:1179-1454`, mantenimiento `bulk/crud.py:2157-2275` y ficheros SQL `bulk/crud.py:2277-2327` | Módulos privados en `bulk/` |
| S7 | Diagramas `doc/infrastructure/renderers/word_generator.py:572-824` y rutinas `doc/infrastructure/renderers/word_generator.py:853-994` | `doc/infrastructure/renderers/word/` |

Los nombres de los módulos nuevos se confirman en IMPLEMENT, al comprobar que no chocan con los que hay.

Resultado estimado: `orchestrator.py` baja a unas 1600 líneas, `_rewrites.py` a unas 400, `sql_reporter.py` a unas 850 y `html_generator.py` a unas 1000. `crud.py` queda cerca de 1850: lo que resta es su API pública.

**Cómo se mueve**

- El colaborador recibe lo que necesita. Nada de *mixins*: ocultan de dónde sale cada cosa y cambian los nombres `__privados`.
- La clase original conserva un método fino para lo que ya llaman las pruebas. Es el patrón de `_fk_graph` (`dump/orchestrator.py:2287`) y de `dump/_source_reader.py:3-5`.
- Los registros mantienen su nombre actual, como ya hace `dump/_fk_graph.py:19`.

## Fases

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Suite completa y lista de nombres públicos, como referencia | Verde |
| F1 | S1, de ensayo | Verde |
| F2 | S2a a S2e, en ese orden | Verde tras cada commit; integración de `dump` contra los motores |
| F3 | S3, S4 y S5 | Verde; dorados sin cambios |
| F4 | S6 y S7 | Verde |
| F5 | AUDIT_CODE y publicación de la 9.9.2 | Tu confirmación |

## Criterios de aceptación

- Las rutas de importación públicas y las que usa la web siguen igual: `analysis.graphviz_ext`, `connection.builder` y `connection.migrate_params`.
- Mismo número de pruebas superadas que en F0. Los dorados no cambian ni un byte.
- El cuerpo de cada función movida es el mismo: se compara su árbol sintáctico antes y después, salvo `self`.
- Las 75 sustituciones siguen interceptando.
- `mypy`, `ruff` y `scripts/gen_arquitectura_capas.py` en verde.

## Pruebas

- La suite actual es la red. No se añaden pruebas de comportamiento.
- Integración de `dump` y `comparar` contra los cinco motores al cerrar F2 y F3.

## Reparto y compatibilidad

- **Librería**: todo. **Web**: nada.
- PATCH: sin cambios en la API. Quien importe funciones privadas de estos módulos puede verse afectado; se dice en el CHANGELOG.

# AUDIT_PLAN

## Contraste con el código

| Afirmación | Resultado |
|---|---|
| `CONNECT BY` es separable | **Confirmado**: el bloque solo usa de fuera `CONNECT_BY_CTE` y `_nodes`, y nada de fuera usa el bloque. Solo lo importa `migrate/views/transpiler.py:28-30` |
| Los grupos de S2 no usan nombres sustituidos | **Confirmado** en los siete grupos medidos |
| Los grupos de S2 son independientes | **Corregido**: S2b, S2c y S2e usan `_side_meta`, que está en S2a. Por eso S2a va primero |
| Mover S3 es solo mover | **Corregido**: `tests/unit/test_architecture_metadata_rules.py:58` autoriza `sql_reporter.py` por su ruta. Hay que mover esa entrada con el SQL que ampara |
| Mover S2b no toca documentación | **Corregido**: `docs/api/error_codes.md:125` y `docs/api/error_codes.md:129` citan el módulo que lanza el error. Hay que actualizarla |
| Las 75 sustituciones son todas por texto | **Corregido en IMPLEMENT**: también hay `patch.object` y `setattr` sobre la clase o la instancia. Se han medido todas, no solo esas 75 (ver IMPLEMENT) |
| `crud.py` se puede partir igual | **Corregido**: el paralelo usa ocho métodos `__privados`. Se divide al final y solo por cuatro costuras |

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Técnico | Una sustitución deja de interceptar y la prueba pasa sin probar nada | No se mueve código que use esos nombres; recuento de llamadas en cada commit |
| Técnico | Importaciones circulares | Los módulos nuevos no importan la clase de la que salen |
| Técnico | Pruebas que crean la clase sin `__init__` | Los `getattr(self, …)` actuales se conservan |
| Proceso | Choque con una corrección urgente en los mismos ficheros | Commits pequeños por fichero; la urgente va primero |
| Rendimiento | Ninguno previsto: no cambia ningún bucle | Si una medida dijera lo contrario, se para y se consulta |

## Simplificaciones aplicadas

- No se unifica código repetido, aunque aparezca. Se anota.
- No se fija un tope de líneas en el CI: seis ficheros grandes están bien como están.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| F-1 | Ficheros que se dividen | **Los siete**. Si prefieres menos, S1 a S5 dan casi todo el beneficio; S6 y S7 son prescindibles |
| F-2 | Adaptar pruebas | **Solo rutas de importación**, en el mismo commit que el movimiento |

## Veredicto: GO_CONDICIONAL

Condiciones: tu respuesta a F-1 y F-2, y S2 terminado antes de empezar el tema 2.

# IMPLEMENT (2026-12-23)

Hecho en la rama `refactor/division-ficheros-9.9.2`, en un árbol de trabajo aparte. Un commit por historia; la S2, en cinco partes.

| Historia | Fichero | Antes | Después | Módulos nuevos |
|---|---|---|---|---|
| S1 | `migrate/views/_rewrites.py` | 1212 | 388 | `_connect_by.py` |
| S2 | `dump/orchestrator.py` | 2401 | 1657 | `_catalog.py`, `_planning.py`, `_read_plans.py`, `_cleanup.py`, `_concurrency.py`, `_engine_warnings.py`; `_fk_graph.py` crece |
| S3 | `comparar/reporters/sql_reporter.py` | 1668 | 419 | `_sql_syntax.py`, `_sql_source.py`, `_sql_tables.py`, `_sql_columns.py`, `_sql_definitions.py` |
| S4 | `doc/infrastructure/renderers/html_generator.py` | 1957 | 984 | `html/`: `_text.py`, `_collections.py`, `_payloads.py`, `_diagrams.py` |
| S5 | `comparar/comparator.py` | 1380 | 1171 | `_matching.py`, `_labels.py` |
| S6 | `bulk/crud.py` | 2367 | 2213 | `_execution/parallel_dispatch.py`; `preview.py` crece |
| S7 | `doc/infrastructure/renderers/word_generator.py` | 1379 | 1006 | `word/`: `_diagrams.py`, `_routines.py` |

## Diferencias con el plan

- **`crud.py` baja menos de lo previsto** (2213, no 1850). Lo que quedaba en mantenimiento, vista previa y ficheros SQL es documentación de métodos públicos: el código ya estaba en otros módulos.
- **`orchestrator.py`** conserva el análisis, la comprobación de mismo servidor y la precarga de metadatos: las pruebas los sustituyen por nombre.
- **Dos módulos de más**: `dump/_engine_warnings.py` y `comparar/_labels.py`. Su código no encajaba en los previstos.
- **Tres pruebas adaptadas**, solo en rutas: `tests/comparar/test_comparator.py` (dónde está la función que sustituye), `tests/unit/test_architecture_metadata_rules.py` (qué fichero está autorizado) y `tests/unit/test_doc_word_template_codes.py` (lee también `word/`; sin eso dejaba de vigilar «Heading 3» sin fallar).

# AUDIT_CODE

| Comprobación | Resultado |
|---|---|
| Suite completa | 9224 correctas y 1063 omitidas: lo mismo que en F0 |
| Sustituciones de las pruebas, medidas en `develop` y en la rama | 1841 en ambas; 555 llegan a usarse en ambas. Única diferencia: la prueba cuya ruta cambió |
| Cuerpos de las funciones | Iguales salvo cómo reciben los datos. Ningún comentario perdido; tres de `crud.py` pasan a la descripción de `ParallelDispatch` |
| API pública | Sin cambios |
| `ruff`, `mypy` (457 ficheros), capas y códigos de error | Correctos |
| Documentación (`zensical build --strict`) | Sin incidencias |
| Módulos nuevos importados de uno en uno | 23 de 23 |
| Integración contra PostgreSQL, MySQL, MariaDB, SQL Server y Oracle 23 | Sin fallos. `test_dump_same_server.py` crea esquemas y necesita el administrador del banco (`root`, `SYSTEM`): con el usuario `bench` da error de permisos |

**Sin comprobar**

- HSQLDB, TLS con CA propia, Oracle `EXTENDED`, Oracle 11 y el driver `mssql_python`: no estaban en el banco levantado.

**Hallazgos ajenos a este cambio** (no se tocan)

- `tests/unit/test_bulk_crud_helpers.py`: cuatro pruebas fallan si el fichero se ejecuta solo. También en `develop`; pasan en la suite completa. Dependen de lo que se ejecute antes.
- `html_generator.py`: `_summarize_storage_entries`, `build_diagram_navigation_tips` y `build_hidden_levels_help` no los usa nadie.

## Veredicto: GO

Publicación confirmada por el usuario el 2026-12-23 («Sí, hasta publicar»).
