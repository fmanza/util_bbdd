# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-h2-version-antigua
- fecha: 2026-12-20
- rama: develop (`2cdc7da9`)
- skill: medición (sin cambios en `src/`)
- fase: PLAN + AUDIT_PLAN + medición

## Solicitud recibida

1. (2026-12-20) «Sí, súbelo todo y sigue con H-2»
2. (2026-12-20) «Sí, súbelo cuando acabe y sigue con B-4»

## Resumen de lo ejecutado por la IA

- Worktree de `v0.16.1` en `build/h2/v0.16.1` (fuera del repo versionado); importa y vuelca con el entorno actual.
- A/B en la misma tanda, alternado, 5 motores × 2 repeticiones (`scripts/ab.sh`): `develop` más rápida en todos
  (−8 % a −33 %). Detalle y conclusión en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | GO |
| Script | `scripts/ab.sh` | completado |
| Resultados | `results/` (`ab.txt`, `results.jsonl` por versión, ruta del `util_bbdd` importado) | completado |
| Notas | `NOTAS.md` | completado |

## Directrices para Futuras IAs

- **[banco/versiones antiguas]**: para medir un tag antiguo sin instalarlo, `git worktree add --detach build/<x> <tag>`
  y lanza su propio `scripts/bench_dump.py one` con `PYTHONPATH=<worktree>/src`; registra `util_bbdd.__file__` para
  probar qué código se midió.
- **[rendimiento/Q8]**: las cifras de Q8 (2026-09, Python 3.12) no son referencia en el entorno actual: la misma
  v0.16.1 tarda aquí unas 3,3 veces más. Compara siempre con la versión antigua medida en la misma tanda.

## Veredicto final

Veredicto: GO. H-2 cerrada: sin regresión de la librería; la diferencia con Q8 es del entorno.
