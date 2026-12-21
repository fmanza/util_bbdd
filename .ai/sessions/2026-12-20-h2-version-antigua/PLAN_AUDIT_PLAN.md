# H-2 — versión antigua frente a la actual en el mismo entorno: PLAN + AUDIT_PLAN

- Fecha: 2026-12-20 · Rama: `develop` (`2cdc7da9`) · Tipo: medición (sin cambios en `src/`)

## PLAN

| Paso | Qué | Cómo |
|---|---|---|
| P1 | Código antiguo sin instalar nada | `git worktree` de `v0.16.1` (la versión de Q8) en `build/h2/v0.16.1`; cada medición con su propio `scripts/bench_dump.py one` y `PYTHONPATH=<worktree>/src` (mismo venv: Python 3.15.3, pandas 3.1.2, SQLAlchemy 2.1.10) |
| P2 | Mismo método que Q8 y H-1 | Banco `large` (3,5M filas), variante `baseline`, una medición por proceso, verificación COUNT y SUM(PK) |
| P3 | Misma tanda, alternado | 5 motores × 2 repeticiones; en la 1.ª `v0.16.1` primero, en la 2.ª `develop` primero (`scripts/ab.sh`) |
| P4 | Conclusión | Si `v0.16.1` no es más rápida que `develop` en ningún motor, no hay regresión de la librería y la diferencia con Q8 es del entorno |

## AUDIT_PLAN

| Riesgo | Mitigación |
|---|---|
| El código antiguo no funcione con pandas 3 / SQLAlchemy 2.1 | Comprobado en PostgreSQL (prueba suelta): importa, vuelca y verifica. Un motor que falle se anota como no medible |
| Medir el código equivocado | El proceso `one` se lanza directamente con `PYTHONPATH` al worktree (no `run`, que lanza subprocesos); se registra la ruta de `util_bbdd` importada |
| Ruido entre tandas (hasta 17 %) | Todo en la misma tanda, alternado |
| Credenciales | La clave sale del contenedor en tiempo de ejecución y no se escribe |

Veredicto: GO (medición sin cambios en el código; autorizada con «sigue con H-2»).
