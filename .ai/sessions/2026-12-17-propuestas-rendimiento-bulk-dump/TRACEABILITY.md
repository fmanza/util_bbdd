# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-17-propuestas-rendimiento-bulk-dump
- fecha: 2026-12-17 (ampliación 2026-12-18: tipos elegibles desde la web)
- rama: `develop` (HEAD `e6916aa9`, util_bbdd 9.0.1)
- skill: performance_audit (bulk + dump) + revisión de tipos entre motores, en modo propuesta
- fase: PLAN (propuestas); sin IMPLEMENT

## Solicitud recibida
Necesitamos obtener mejor rendimiento en bulk y dump, sin olvidarnos de util_bbdd_web, también ver si se puede mejorar
la selección de tipos de datos entre los diferentes motores para dump, sin olvidar tipos especiales como blob de oracle,
busca información en internet si es necesario, solo propuestas de mejora.

Ampliación (2026-12-18): «Dime en el mapeo de tipos cuáles serían seleccionables desde la web. Sigue. Todo en español».

## Contexto aportado
- `CLAUDE.md` y `.github/SHARED_INSTRUCTIONS.md`.
- Roadmaps previos: `.ai/sessions/2026-10-01h-performance-audit-bulk-todo/`, `.ai/sessions/2026-09-25b-performance-audit-dump-delta/`.
- Sesiones Q8 (`2026-09-26z`), P-17 (`2026-09-24-refactor-p17-…`), ola 13 (`2026-12-11-ola13-carga-bulk`).
- util_bbdd_web (solo lectura): `backend/app/integrations/util_bbdd/`, `backend/app/jobs/`, `backend/app/domain/runs/`,
  `docker/Dockerfile` y su sesión `.ai/sessions/2026-12-11-rendimiento-carga/`.

## Resumen de lo ejecutado por la IA
- Lectura de la ruta de lectura/preparación/escritura de `dump` y de las estrategias INSERT de `bulk`.
- Tres revisiones delegadas en paralelo (web, tipos de `migrate` + ruta de datos, investigación de drivers en internet);
  afirmaciones clave contrastadas en el código: W-01, W-05, W-07, TY-02, TY-08.
- Comprobado en el `venv`: oracledb 26.2.0 con `direct_path_load` y `execute(fetch_lobs=…)`; pymssql 2.4.8 con
  `bulk_copy` que conserva la identidad; SQLAlchemy 2.1.10 con `auto_convert_lobs=True`; sin `mssql-python` ni `pyarrow`.
- Micro-mediciones sin BD (`scratchpad/micro_bench.py`, fuera del repo): doble pasada UTF-8 de BLOB ≈ 1,1 ms/MB
  (UTF-8 válido) y ≈ 0,4 ms/MB (binario); proyección del DELETE por lote 15 ms/1M → descartada.
- Ampliación 2026-12-18 (`PROPUESTAS_MEJORA.md` §4.1, TY-13, W-13, W-14, pasos 0.6, 1.6 y 3.6):
  - Revisión del mecanismo existente: `MigrationPlanner(type_overrides=…)` y `type_choices` en la librería; grupo
    «Tipos de datos» de `migrate_plan` en la web.
  - Catálogo actual listado en el `venv`: 36 elecciones en 17 de los 20 pares.
  - Destinos por defecto de los tipos candidatos leídos de los mapas `type_map_*`.
  - Bug W-13 reproducido: `oracle_identity_mode="identity"` → `MIGRATE_ORACLE_IDENTITY_MODE_INVALID`.
- 2026-12-18, a petición del usuario («traduce la plantilla al español»):
  - Traducidos los títulos de `.ai/sessions/TEMPLATE/` (`TRACEABILITY.md`, `00_REQUEST.md`, `00_CONTEXT_SNAPSHOT.md`) y
    los de esta sesión.
  - Ajustadas las dos menciones de «Gate G0» en `.ai/sessions/INDEX.md`.
  - Añadida esta sesión al índice.
  - Después, también a petición del usuario: título de `INDEX.md` («ÍNDICE DE SESIONES») y de `.ai/standards.md`
    («Estándares y control de calidad»; sección «Control de calidad»).
  - Por último, el resto de `.ai/standards.md` traducido al español, sin cambiar ninguna regla ni valor. Nadie cita sus
    secciones por nombre, solo el fichero (agentes, `TEMPLATE/00_CONTEXT_SNAPSHOT.md`, `docs/guides/release_guide.md`).
- Sin cambios en `src/`, tests ni util_bbdd_web. Sin commits.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| REQUEST | `.ai/sessions/2026-12-17-propuestas-rendimiento-bulk-dump/00_REQUEST.md` | emitido |
| Propuestas + hoja de ruta | `.ai/sessions/2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md` | emitido |

## Directrices para Futuras IAs
- **[dump/Oracle LOB]**: el dump ya lee BLOB/CLOB como `bytes`/`str` sin localizadores: la lectura usa `text()` y se
  aplica el `outputtypehandler` de conexión de SQLAlchemy (`auto_convert_lobs=True`, búfer de 128 KB). No propongas
  `fetch_lobs=False` como mejora; sí el tamaño de lote por bytes (P-07).
- **[dump/tipos]**: el dump no crea tablas ni compara tipos; empareja columnas solo por nombre
  (`orchestrator.py:1632-1646`). El tipo de destino lo decide `migrate/_compat` cuando se crearon las tablas.
- **[bulk/SQL Server]**: pymssql 2.4.8 `Connection.bulk_copy` documenta `BCPKEEPIDENTITY`; el descarte P-17 se basó en
  2.3.13. Sigue sin `KEEPNULLS` y hace commit por `batch_size`: comprobar antes de reabrirlo (P-03).
- **[bulk/Oracle]**: oracledb ≥ 3.4 tiene `Connection.direct_path_load` (solo thin, commit implícito); no confundir con
  `APPEND_VALUES`, ya descartado.
- **[migrate/Oracle]**: `resolve_number_type_postgresql` devuelve el *fallback* (`DOUBLE PRECISION`) siempre que
  `precision is None`, también con escala 0; el transformer fuerza `INTEGER` en la PK (32 bits).
- **[bulk/validación]**: `get_insert_columns` filtra solo por nombre: no excluye columnas calculadas ni `rowversion`.
- **[banco]**: `scripts/bench_dump.py` mide mismo servidor (`dump_src` → `dump_dst`), 3 tablas y sin LOB: no sirve para
  juzgar cambios de LOB ni entre motores distintos, y sobrevalora la copia en el servidor (P-00).
- **[pandas 3]**: `df[lista_de_columnas]` con Copy-on-Write es casi gratis (15 ms por 1M filas en 100 lotes); no lo
  propongas como optimización.
- **[migrate/elección de tipos]**:
  - El punto canónico es `migrate/_compat/type_choices.py` (`_CATALOG`).
  - La web lo pinta sin código propio por par (`GET /api/v1/engines/migration/type-choices`), así que una entrada nueva
    en el catálogo llega sola al formulario.
  - Las `proposals` de los mapas `type_map_*` son solo texto del aviso: no son elegibles.
  - La clave es el tipo sin `(n)`/`(p,s)`, aunque `(MAX)` no se quita.
- **[sesiones/plantilla]**:
  - Desde el 2026-12-18 los títulos de `.ai/sessions/TEMPLATE/` están en español: «Metadatos de la sesión»,
    «Solicitud recibida», «Contexto aportado», «Resumen de lo ejecutado por la IA» y «Control G0 · Contexto listo».
  - Las sesiones anteriores conservan los títulos en inglés: no se reescriben.
  - Se mantienen los identificadores de proceso (`G0`, `skill`, veredictos `GO`/`NO_GO`/`CLOSED`), los nombres de
    fichero y `## Directrices para Futuras IAs`, que cita `SHARED_INSTRUCTIONS.md`.
- **[web/opciones copiadas]**:
  - La web copia como `Literal` las enumeraciones de `MigrationPlanner` (`number_fallback`, `oracle_identity_mode`).
  - `identity` no existe en la librería (W-13).
  - Antes de proponer una opción nueva para la web, compara su `Literal` con el de la librería.

## Veredicto final
Veredicto: CLOSED (solo propuestas)
Pendientes al cierre:
- Decidir qué propuestas pasan a implementación (Fase 0 de `PROPUESTAS_MEJORA.md` §7 recomendada primero).
- Las propuestas de util_bbdd_web (W-xx) se registran en su repositorio cuando se aborden.
- W-13 es un bug real de la web: conviene corregirlo aunque no se aborde nada más (paso 0.6).
