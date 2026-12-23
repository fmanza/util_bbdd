# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-23-plan-ficheros-consistencia-listados-excel
- fecha: 2026-12-23
- rama: `refactor/division-ficheros-9.9.2` (tema 1), en `.claude/worktrees/division-9.9.2`; publicado en la 9.9.2. `feature/lectura-consistente-9.10.0` (tema 2), en la misma carpeta; 9.10.0
- rama del tema 4: `claude/excel-9-12-0-2ca582` (librería, 10.0.0)
- skill: refactor y new_feature
- fase: PLAN y AUDIT_PLAN de los cuatro temas; IMPLEMENT y AUDIT_CODE del tema 1 y de la parte de librería del 2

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

- **Tema 4, librería (10.0.0, sin publicar)**: E1 a E6. `write_plan_excel`, `write_dump_plan_excel` y `write_target_excel`; hoja de comentarios y autofiltro; avisos de volcado y migración en inglés (decisión del usuario del 2026-12-23).
- Medido (600 tablas, 7 200 avisos): el Excel del plan añade unos 2,2 s y sube el pico de 78 a 182 MB; en inglés, 0,12 s más de CPU. Vista previa del volcado: +0,2 s y +3 MB.
- `write_target_excel` probado con los cinco motores reales (`tests/integration/test_migrate_target_excel_e2e.py`). **No probado**: los libros en LibreOffice.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Plan general | `00_PLAN_GENERAL.md` | emitido |
| División de ficheros | `01_DIVISION_FICHEROS.md` | implementado (9.9.2) |
| Lectura consistente | `02_LECTURA_CONSISTENTE.md` | librería implementada (9.10.0); web pendiente |
| Borrador de ADR-007 | `02_ADR_BORRADOR_lectura_consistente.md` | sustituido por `docs/adr/ADR-007-lectura-consistente-volcado.md` |
| Listados | `03_LISTADOS.md` | emitido |
| Excel | `04_EXCEL.md` | librería implementada (10.0.0, sin publicar); web pendiente |

## Directrices para Futuras IAs
- **[dump/pruebas]**: 75 sustituciones apuntan a nombres de `util_bbdd.dump.orchestrator`. El código que usa `_read_chunks`, `ConstraintManager`, `BulkCrud`, `ParallelBulkLoader` o `copy_table` no se puede mudar sin adaptarlas: dejarían de interceptar sin fallar.
- **[dump/consistencia]**: `row_difference = 0` no demuestra que las tablas correspondan al mismo instante; compara cada tabla consigo misma.
- **[dump/lectura]**: toda lectura de datos del origen pide su conexión a `DumpOrchestrator._reads()` (`dump/_source_snapshot.py`). Un `source_engine.connect()` directo en la carga quedaría fuera de la foto.
- **[dump/foto]**: SQL Server y SQLite fijan la foto en la primera lectura, no al abrir la transacción. Oracle la pierde sin error si el engine está en `AUTOCOMMIT`.
- **[dump/Oracle]**: una transacción de solo lectura da `ORA-01466` con tablas creadas segundos antes; las pruebas esperan a que se puedan leer.
- **[banco/usuarios]**: solo `test_dump_same_server.py` y `test_dump_read_consistency.py` necesitan administrador; las cruzadas de Oracle fallan como `SYSTEM`.
- **[banco/entorno]**: `scripts/bench_env.example.sh` deja las URL en la terminal; una suite local lanzada después ejecuta también la integración contra el banco.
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

- **[excel]**: `_core/excel_sheets.py` (`SheetWriter`) es el punto canónico para escribir hojas. En `migrate` se importa dentro de la función: arriba cargaría pandas y openpyxl con `import util_bbdd.migrate`.
- **[migrate/i18n]**: los avisos se escriben en español y se traducen al mostrarlos (`migrate/_warning_texts.py`, plantillas de `migrate_warnings.json`). Un aviso nuevo necesita su plantilla en `es` y `en`; `test_warning_texts.py` lo exige.
- **[migrate/i18n]**: los comentarios `-- AVISO` del DDL no se traducen: forman parte de `statements_sha256`.
- **[pruebas]**: `tests/fixtures/migrate_gate/ir_plans.json` depende de `metadata_golden`: se regeneran juntos.

## Veredicto final
Veredicto: GO_CONDICIONAL

Pendientes al cierre:
- Decisiones del [plan general](00_PLAN_GENERAL.md): **aprobadas todas** el 2026-12-23 («Apruebo todo»). Publicar cada versión sigue pidiendo confirmación.
- Publicar la 10.0.0.
- Web 3.14.0 (H10 y H11 del tema 2), tema 3 y web del tema 4 (E7 a E9), en ese orden. La web genera siempre el Excel del plan de migración (decisión del usuario del 2026-12-23).
