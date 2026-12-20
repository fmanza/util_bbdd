# INSTANTÁNEA DEL CONTEXTO

## Contexto del repositorio revisado

util_bbdd:

- `CLAUDE.md`, `.github/SHARED_INSTRUCTIONS.md`, `.github/prompts/new_feature.prompt.md`,
  `.github/agents/plan-architect.agent.md`
- `CHANGELOG.md` (9.1.0 y 9.1.1)
- `src/util_bbdd/migrate/planner.py` (constructor, `type_choices`, `number_fallback_choices`,
  `numeric_fallback_choices`, aplicación de `column_overrides` y aviso `TYPE_CHOICE_AVAILABLE`)
- `src/util_bbdd/migrate/_compat/type_choices.py` (`TypeChoice`, `_for_engine`, `_engine_choices`, `type_choices`,
  `resolve_overrides`, `column_key`, `choice_for`, `ORACLE_EXTENDED_VARCHAR2`)
- `src/util_bbdd/migrate/transformers/_oracle_strings.py` (`OracleTextMixin`, `_nvarchar2`, `_fixed_char`,
  `_overflow` de 9.1.1)
- `src/util_bbdd/migrate/transformers/{sqlserver,postgresql,mariadb}_to_oracle.py` (avisos de texto a `CLOB`)
- `src/util_bbdd/migrate/ir/models.py` (`MigrationWarning`, `WarningCode`, `MigrationPlan.fingerprint`)
- `src/util_bbdd/bulk/normalize.py` (`VALUE_ADAPTERS`)
- `tests/unit/migrate/test_warning_codes.py`, `test_oracle_char_limits.py`, `test_type_overrides.py`,
  `test_column_overrides.py`, `test_type_choice_adapters.py`
- Sesiones `2026-12-17-propuestas-rendimiento-bulk-dump/` (TY-13) y `2026-12-18-ola15-rendimiento-tipos/` (W-B4, W-B6)

util_bbdd_web (solo lectura):

- `backend/pyproject.toml`, `CHANGELOG.md`, `docs/plan/UTIL_BBDD_GAPS.md` (G84–G89), `docs/adr/ADR-006-*`
- `backend/app/api/v1/engines.py`, `schemas.py` (`TypeChoiceOut`), `schemas_migrate.py` (`PlanWarning.code: str | None`)
- `backend/app/domain/runs/operations.py` (`MigratePlanParams`), `backend/app/integrations/util_bbdd/catalog.py`,
  `migrate.py`, `backend/app/jobs/operations/migrate.py` (traducción de errores)
- `frontend/src/features/runs/migrate/TypeChoices.tsx`, `ColumnChoices.tsx`, `PlanViewer.tsx`, `planWarnings.ts`,
  `frontend/src/features/engines/useEngines.ts`, `frontend/src/features/runs/launch/LaunchForm.tsx`, `launchLayout.ts`

## Estado actual observado
- Tests, lint y mypy: **no ejecutados** en esta fase (solo lectura). Suites en verde: condición G0 antes de IMPLEMENT.
- util_bbdd: `.ai/sessions/2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md` modificado por el
  usuario; no pertenece a esta sesión.
- util_bbdd_web: fijación a util_bbdd 9.1.1 a medio hacer y sin commit (`backend/pyproject.toml`, `uv.lock`,
  `CHANGELOG.md`, `docs/guides/conexiones.md`, `docs/plan/ROADMAP.md`, `tests/api/test_health.py`,
  `tests/api/test_runs.py`).
- Lo que la web 3.3.0 ya tiene de 9.1.0 (W-B4, W-B6): selector por tipo con versión mínima, `target_version`,
  `number_fallback` con `NUMERIC`, `numeric_fallback`, `oracle_length_semantics`, `oracle_max_string_size`, tipo por
  columna con «Replanificar», test de los `Literal` contra la librería (W-13/W-14) y traducción de
  `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`.

## Estado Git relevante
- Rama activa: `develop` en los dos repositorios
- Cambios locales preexistentes: los dos citados arriba (ninguno de esta sesión)
- Último tag / versión publicada: `v9.1.1` (librería), `v3.3.0` (web)

## Clasificación metodológica
- Tipo principal: new_feature (librería MINOR 9.2.0 y web MINOR 3.4.0)
- Estado real de alcance: acotado; una historia opcional (L3) queda como decisión D-1
- Consecuencia: PLAN y AUDIT_PLAN; parar antes de IMPLEMENT

## Control G0 · Contexto listo
Veredicto: GO_CONDICIONAL
Condiciones pendientes (si aplica):
- Suites de la librería y de la web en verde al empezar IMPLEMENT (línea base).
- Autorización para modificar util_bbdd_web (D-4).
