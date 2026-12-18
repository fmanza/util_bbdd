# INSTANTÁNEA DEL CONTEXTO

## Contexto del repositorio revisado
- `.github/SHARED_INSTRUCTIONS.md`, `CLAUDE.md`, `.github/prompts/new_feature.prompt.md`,
  `.github/agents/plan-architect.agent.md`, `.github/prompts/performance_audit_bulk.prompt.md` (secciones de medición)
- `.ai/standards.md`, `docs/guides/release_guide.md`, `.github/instructions/sync.instructions.md`
- Sesiones de referencia: `2026-12-11-ola13-carga-bulk` (formato de ola, método A/B y puertas),
  `2026-12-12-ola14-parametros-readiness`, `2026-12-17-propuestas-rendimiento-bulk-dump` (fuente)
- Código: `bulk/_execution/{insert_strategies,mssql_update,delete_strategies,_driver_quirks}.py`, `bulk/crud.py`,
  `bulk/options.py`, `bulk/_support/validation.py`, `dump/orchestrator.py`, `dump/_models.py`,
  `migrate/_compat/{type_choices,type_map_*}.py`, `migrate/transformers/*.py`, `migrate/planner.py`
- util_bbdd_web (lectura): `CLAUDE.md`, `.github/SHARED_INSTRUCTIONS.md` (reglas 1–8), ADR-006, ADR-017,
  `docs/guides/publicar_version.md`, `docs/plan/UTIL_BBDD_GAPS.md`, `backend/app/{integrations/util_bbdd,domain/runs,jobs}`,
  `frontend/src/features/runs/{launch,migrate}`, sesiones `2026-12-15-plan-pendientes` y
  `2026-12-15-rendimiento-excel-recuentos`

## Estado actual observado
- Tests de la librería: `pytest` 8110 pasados, 710 saltados (sin URLs del banco), 240 s; `ruff check` limpio
  (`build/logs/plan_ola15_pytest.txt`, `build/logs/plan_ola15_ruff.txt`).
- Cambios locales que no son de esta sesión: traducción de `.ai/sessions/TEMPLATE/`, `.ai/standards.md` e `INDEX.md` y la
  carpeta `2026-12-17-propuestas-rendimiento-bulk-dump/` (sesión anterior, sin commit).
- util_bbdd_web: `develop` limpio en 3.2.2 con util_bbdd 9.0.1 fijada.

## Estado Git relevante
- Rama activa: `develop` (los dos repositorios)
- Cambios locales preexistentes: los de documentación de la sesión 2026-12-17 (ver arriba)
- Último tag / versión publicada: `v9.0.1` (librería), `v3.2.2` (web)

## Clasificación metodológica
- Tipo principal: new_feature con historias `fix`, `perf`, `feat` y `test` (mezcla pedida por el usuario: un plan
  coordinado con un commit por historia)
- Estado real de alcance: amplio; acotado por fases con puertas y con historias opcionales recortables
- Consecuencia: commitear antes los cambios de documentación pendientes (`docs(ia)`) para que la rama de la ola empiece
  limpia

## Control G0 · Contexto listo
Veredicto: GO_CONDICIONAL
Condiciones pendientes (si aplica):
- Decisiones D-1 a D-5 de `PLAN_AUDIT_PLAN.md` § «Decisiones para el usuario».
- Banco (`docker-compose.bench.yml`) disponible para la línea base de F0 antes de empezar F1.
