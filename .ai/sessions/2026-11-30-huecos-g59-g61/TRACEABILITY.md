# TRACEABILITY

## Session metadata
- id: 2026-11-30-huecos-g59-g61
- fecha: 2026-11-30
- rama: develop
- skill: new_feature (+ refactor F3/F6, version_closure)
- fase: PLAN + AUDIT_PLAN (v1–v3) + IMPLEMENT F1–F7 + AUDIT_CODE por fase + VERSION 6.0.0

## Prompt issued
Revisa los huecos que tenemos en util_bbdd resuelva G59, G60, G61 y mira si queda alguno más como deuda. plan Y AUDIT_PLAN
→ «No, incluir toda la deuda en el PLAN y AUDIT_PLAN y proponer fases para su implementación»
→ «D1. Una solo por todo. D8. Hacer ya 6.0.0. El resto lo recomendado» → «continua».

## Context supplied
- `util_bbdd_web/docs/plan/UTIL_BBDD_GAPS.md` (G58–G61 abiertos; G7 y G16 informativos)
- `util_bbdd_web/.ai/sessions/2026-11-29-ejecuciones-resultados/PLAN.md` y `TRACEABILITY.md` (E5/E6, P2/P3)
- `.ai/CURRENT_STATE.md` y `.ai/sessions/2026-11-25-i18n-resultados/TRACEABILITY.md`

## AI output summary
- PLAN v1 (G59–G61) → v2 (toda la deuda, F1–F7 + FW) → v3 (D1 release única, D8 6.0.0 ya): GO.
- F1 `05b73c0c`: G60 `table_filter` + `count_graph_tables`; G61 tandas con `prefetch` (300 tablas: 169,4 s → 21,1 s con 4
  procesos, `build/logs/graph_parallel_bench.txt`); I-2 tamaño de PostgreSQL numérico.
- F2 `8367b32f`: G59 `type_overrides`/`type_choices`, `fractional_precision` (P2 y P3 cerradas), D3 `TIMESTAMP(n)`.
- F3 `82860f34`: una dataclass `TypeMapping` para los 12 mapas (foto de referencia sin cambios) y 12 alternativas
  nativas más tomadas de los `proposals`.
- F4 `d692abb4`: `code`/`params` en `DatabaseException`, `default_code` por clase, `InvalidArgumentError`/
  `InvalidArgumentTypeError` en ~170 `raise`; `scripts/gen_error_codes.py` → `docs/api/error_codes.md`.
- F5 `2bdb7acb`: recomendaciones de `EngineReadinessAdvisor` en es/en (`advice`, 59 claves).
- F6 `9325c1e8` + `f70173a5`: re-alcance (ver PLAN): `comparar/` sin llamadas al catálogo, excepción en ADR-003; el
  commit de F6 duplicó `table_names` (ruff F811) y se corrigió en `f70173a5`.
- F7 `0d54150c`: retirado `markdown.mkdocs_yml`; `carried(error)` para no perder `code` al envolver.
- VERSION 6.0.0: `pyproject.toml`, CHANGELOG `[6.0.0]`, README, `docs/index.md`, roadmap, pie de `architecture.md`,
  `docs/guides/api_6_0_migration.md`, CURRENT_STATE y SESSIONS_DIGEST.
- Puerta de cada fase: ruff, `ruff format`, mypy (379 ficheros), pytest en shell sin URLs del banco (final: 7427
  passed, 627 skipped, 0 failed), `zensical build --strict`.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | .ai/sessions/2026-11-30-huecos-g59-g61/PLAN_AUDIT_PLAN.md | aprobado (v3) |
| Benchmark G61 | build/logs/graph_parallel_bench.txt | medido |
| Catálogo de códigos | docs/api/error_codes.md (generado) | completado |
| Guía de migración | docs/guides/api_6_0_migration.md | completado |

## Directrices para Futuras IAs
- **[analysis]**: `generate_all_tables_graphs_ext` renderiza por tandas de `render_workers × _TABLES_PER_CHUNK_PER_WORKER` tablas con `prefetch`; en SVG, `dot -O` con varios grafos antepone `pageN,M_` a los `id` (normalizarlo al comparar salidas).
- **[migrate]**: las alternativas de tipo viven en `migrate/_compat/type_choices.py` (catálogo estructurado, `{p}` = precisión fraccionaria); los `proposals` de `type_map_*.py` son solo texto del aviso. El test de coherencia exige que el `default` del catálogo sea lo que emite el planner sin override.
- **[migrate]**: `type_overrides` se aplica en `MigrationPlanner._build_plan` tras `transform()` y antes de `align_fk_types`, no en los transformers.
- **[migrate]**: `tests/fixtures/migrate_type_maps.json` es la foto de los 12 mapas; un cambio de mapeo intencionado exige regenerarla.
- **[exceptions]**: toda excepción tiene `code` (`default_code` derivado del nombre de la clase) y `params`; los nuevos `raise` de validación usan `InvalidArgumentError`/`InvalidArgumentTypeError` con `code` explícito; al envolver con otra clase, `**carried(error)`. `tests/unit/test_error_codes.py` falla si aparece un `raise ValueError/TypeError` fuera de su lista y si `docs/api/error_codes.md` no está regenerada (`python scripts/gen_error_codes.py`).
- **[connection]**: las recomendaciones del advisor se construyen con `advice("clave", ...)` desde `data/i18n/es/advisor.json`; añadir una exige la clave en `es` y `en` (test de paridad y de uso).
- **[comparar]**: no migrar `comparar` a `SchemaSnapshot`: compara tipos genéricos de SQLAlchemy (excepción registrada en ADR-003).
- **[técnica]**: para cambios masivos de `raise` sirvió una herramienta por AST/paréntesis con especificaciones JSON (fichero, línea, código, params); escribir scripts con Write, no con heredocs (Bash pierde barras invertidas).
- **[proceso]**: pasar `ruff check` antes de cada commit de fase (F6 se hizo sin él y duplicó una función).

## Veredicto final
Veredicto: CLOSED (VERSION 6.0.0 preparada en local)
Pendientes al cierre:
- Publicación (usuario): push de `develop`, tag anotado `v6.0.0`, fast-forward de `main`, wheel y notas en GitHub
  Releases (`docs/guides/release_guide.md` §5–7); después, líneas de instalación `@v6.0.0` en README y `docs/index.md`.
- util_bbdd_web (FW): fijar 6.0.0; E5 (`type_choices`/`type_overrides`), E6 (`table_filter`, `count_graph_tables`,
  `UBW_GRAPH_WORKERS` → `render_workers`), mensajes por `code`/`params` (G58) y `locale` del advisor; actualizar
  G58–G61 y la cabecera de `UTIL_BBDD_GAPS.md` (W-1).
- Opcional: issue ORA-03106 (`.ai/sessions/2026-10-01y-ora03106-repro/ISSUE_DRAFT.md`), lo publica el usuario.
