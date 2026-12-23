# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-23-plan-ficheros-consistencia-listados-excel
- fecha: 2026-12-23
- rama: `refactor/division-ficheros-9.9.2` (tema 1), en `.claude/worktrees/division-9.9.2`; publicado en la 9.9.2
- skill: refactor y new_feature
- fase: PLAN y AUDIT_PLAN de los cuatro temas; IMPLEMENT y AUDIT_CODE del tema 1

## Solicitud recibida
En [00_REQUEST.md](00_REQUEST.md).

## Contexto aportado
- En [00_CONTEXT_SNAPSHOT.md](00_CONTEXT_SNAPSHOT.md).

## Resumen de lo ejecutado por la IA
- Lectura del código de los cuatro temas en los dos repositorios, sin modificarlo.
- Medidas de solo lectura: tamaño y uso en pruebas de los 13 módulos grandes, y sustituciones por grupo en `orchestrator.py`.
- Consulta de la documentación oficial de siete motores.
- Prueba con dos ficheros SQLite temporales, fuera de los repositorios: volcado en `success` con una fila huérfana.
- AUDIT_PLAN: citas `fichero:línea` comprobadas con un script; correcciones anotadas en cada documento.
- **No ejecutado en la planificación**: suites, linters, compilaciones, motores del banco y medidas de rendimiento.
- **Tema 1**: siete ficheros divididos. Suite, `ruff`, `mypy`, capas, códigos de error y documentación en verde; detalle en [01](01_DIVISION_FICHEROS.md).
- **Integración del tema 1** contra los cinco motores del banco: sin fallos.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Plan general | `00_PLAN_GENERAL.md` | emitido |
| División de ficheros | `01_DIVISION_FICHEROS.md` | implementado (9.9.2) |
| Lectura consistente | `02_LECTURA_CONSISTENTE.md` | emitido |
| Borrador de ADR-007 | `02_ADR_BORRADOR_lectura_consistente.md` | borrador |
| Listados | `03_LISTADOS.md` | emitido |
| Excel | `04_EXCEL.md` | emitido |

## Directrices para Futuras IAs
- **[dump/pruebas]**: 75 sustituciones apuntan a nombres de `util_bbdd.dump.orchestrator`. El código que usa `_read_chunks`, `ConstraintManager`, `BulkCrud`, `ParallelBulkLoader` o `copy_table` no se puede mudar sin adaptarlas: dejarían de interceptar sin fallar.
- **[dump/consistencia]**: `row_difference = 0` no demuestra que las tablas correspondan al mismo instante; compara cada tabla consigo misma.
- **[dump/lectura]**: `_read_chunks` no cierra el cursor. Hoy lo hace el cierre de la conexión; con una conexión compartida habría que cerrarlo.
- **[migrate/rewrites]**: el bloque `CONNECT BY` de `_rewrites.py` solo depende de `_nodes` y `CONNECT_BY_CTE`.
- **[comparar/sql_reporter]**: el SQL autorizado en `tests/unit/test_architecture_metadata_rules.py` está ahora en `comparar/reporters/_sql_syntax.py`.
- **[división]**: los módulos separados en 9.9.2 no importan la clase de la que salen; reciben lo que necesitan. Sus registros conservan el nombre del módulo original.
- **[división/alias]**: `HtmlGenerator`, `WordGenerator`, `SchemaComparator` y `DumpOrchestrator` conservan nombres `_privados` como alias o métodos finos porque las pruebas los usan.
- **[doc/word]**: `tests/unit/test_doc_word_template_codes.py` lee el código de `word_generator.py` y de `word/*.py`. Un módulo nuevo fuera de esa carpeta quedaría sin vigilar.
- **[banco]**: `tests/integration/test_dump_same_server.py` necesita `root` en MySQL y MariaDB y `SYSTEM` en Oracle; las URLs de `scripts/bench_env.example.sh` usan `bench`, sin permiso para crear esquemas.
- **[banco/tiempo]**: la integración se puede repartir en un proceso por motor, cada uno solo con su URL, y otro final con las pruebas que cruzan motores.
- **[pruebas]**: `tests/unit/test_bulk_crud_helpers.py` falla si se ejecuta solo (cuatro pruebas); no es una regresión.
- **[doc/excel]**: las tablas del Excel de documentación ya llevan filtro (`Table` de openpyxl); buscar `auto_filter` no lo encuentra.
- **[web/letras]**: `initialOf` (web) e `index_letter` (librería) agrupan distinto las tildes y los dígitos.
- **[docs/MySQL]**: `dev.mysql.com` responde 403 a `curl`; se lee con el navegador.

## Veredicto final
Veredicto: GO_CONDICIONAL

Pendientes al cierre:
- Decisiones del [plan general](00_PLAN_GENERAL.md): **aprobadas todas** el 2026-12-23 («Apruebo todo»). Publicar cada versión sigue pidiendo confirmación.
- Temas 2, 3 y 4, en ese orden.
