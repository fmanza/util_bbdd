# TRACEABILITY

## Session metadata
- id: 2026-12-11-ola13-carga-bulk
- fecha: 2026-12-11
- rama: `feat/ola13-carga-bulk` (desde `develop` `1aec3631`, util_bbdd 7.1.0)
- skill: new_feature (+ protocolo de medición de performance_audit_bulk)
- fase: PLAN + AUDIT_PLAN (GO_CONDICIONAL) → aprobado con las recomendadas (D1–D10) → IMPLEMENT
- estado: IN_PROGRESS

## Prompt issued
Entrega B de util_bbdd_web: ola 13 (util_bbdd 7.2.0), huecos de rendimiento de la carga bulk G71–G76. Ver
[00_REQUEST.md](00_REQUEST.md). → «Sí, las recomendadas» (D1–D10).

## Context supplied
- util_bbdd: `CLAUDE.md`, `.github/SHARED_INSTRUCTIONS.md`, `.github/prompts/new_feature.prompt.md`,
  `.github/agents/plan-architect.agent.md`, `.claude/commands/{new-feature,performance-audit-bulk}.md`
- util_bbdd 7.1.0: `bulk/{crud,preview,options}.py`, `bulk/_execution/{maintenance,staging_update,insert_strategies,
  delete_strategies,batch,executors}.py`, `bulk/_support/rejects.py`, `metadata/facts.py`, `scripts/bench_bulk.py`,
  `scripts/bench_index_modes.py`, `docker-compose.bench.yml`
- util_bbdd_web (solo lectura): `docs/plan/UTIL_BBDD_GAPS.md` (G71–G76), `docs/plan/UTIL_BBDD_GAPS_PLAN.md` (Grupo 13),
  `.ai/sessions/2026-12-11-rendimiento-carga/{PLAN,TRACEABILITY}.md`, `backend/app/integrations/util_bbdd/bulk.py`
  (import de `count_matches`)

## AI output summary
- [PLAN_AUDIT_PLAN.md](PLAN_AUDIT_PLAN.md): code reality check de G71–G76, F0 (banco extendido + A/B frente a
  `v7.1.0`), historias U-13.1 a U-13.6 con cambios, API, tests y medición; todo MINOR (7.2.0).
- Veredicto: **GO_CONDICIONAL** (decisiones D1–D10, F0 antes de tocar `src/`, spikes G0 de G74/G76 y verificación
  de G75 en el banco).
- Hallazgos que cambian la petición de la web: la web importa `util_bbdd.bulk.preview.count_matches` (firma a
  conservar); en Oracle una GTT es DDL que confirma la transacción (se propone `JSON_TABLE` sin DDL); en SQL Server se
  propone medir OPENJSON frente a `#tmp`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| REQUEST | `.ai/sessions/2026-12-11-ola13-carga-bulk/00_REQUEST.md` | emitido |
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-11-ola13-carga-bulk/PLAN_AUDIT_PLAN.md` | emitido, pendiente de aprobación |

## Directrices para Futuras IAs
- (Se completan en VERSION.)

## Veredicto final
Pendiente (sesión abierta).
