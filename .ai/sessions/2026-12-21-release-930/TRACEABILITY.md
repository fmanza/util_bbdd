# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-release-930
- fecha: 2026-12-21
- rama: develop
- skill: version_closure (librería) + new_feature (web), coordinada
- fase: PLAN + AUDIT_PLAN + fase L (L-1 y L-2); L-3 (publicación) y fase W pendientes

## Solicitud recibida
1. «Sigue con la release 9.3.0, PLAN y AUDIT_PLAN» (2026-12-21).
2. «Sí, apruebo con tus recomendaciones e implementa la fase L»: D-1 a D-5, todas a.

## Resumen de lo ejecutado por la IA
- PLAN + AUDIT_PLAN (`32c56808`).
- L-1, verificación (logs en `build/logs/r930_*.txt`):
  - ruff, ruff format y mypy (429 ficheros) limpios;
  - `pytest` completo: 10104 passed, 39 skipped (con las URLs del banco);
  - integración contra el banco con v2: 897 passed, 35 skipped (Oracle `EXTENDED` parado; la salida no desglosa los
    motivos de las omisiones);
  - bloque de tipos y migración con v1: 153 passed;
  - Oracle 11.2 (`bulk`, `dump`, índices): 65 passed, 29 skipped;
  - `gen_arquitectura_capas.py`: figura sin cambios, 428 ficheros;
  - `zensical build --strict`: sin incidencias;
  - `python -m build`: el wheel se instala en un entorno limpio (versión 9.3.0, 13 puntos de entrada, datos
    empaquetados, `mariadb_row_size`) y trae los 472 ficheros de `src/util_bbdd`.
- L-2: commit `release: v9.3.0` con la versión, el CHANGELOG (resumen y «Migración»), README, `docs/index.md`,
  `docs/roadmap.md`, el pie de la figura de capas y `.ai/CURRENT_STATE.md`.
- Corrección al plan: v2 por sí solo no cambia el DDL (R-4 lo garantiza). El DDL distinto viene de las correcciones, así
  que para recuperar el de antes hay que fijar 9.2.1; `UTIL_BBDD_TYPE_ENGINE=v1` no basta. Así lo dice «Migración».

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-release-930/PLAN_AUDIT_PLAN.md` | aprobado |
| Wheel y sdist | `dist/util_bbdd-9.3.0-py3-none-any.whl`, `dist/util_bbdd-9.3.0.tar.gz` | construidos (sin publicar) |

## Directrices para Futuras IAs
- **[release]**: con `UTIL_BBDD_TYPE_ENGINE`, v1 y v2 dan el mismo resultado (puerta de R-4). La vuelta atrás de un
  cambio de DDL entre versiones es fijar la versión anterior, no cambiar de motor.
- **[release]**: para comprobar el wheel, compara su lista con `src/util_bbdd` excluyendo `__pycache__` y
  `.mypy_cache` (hay una caché de mypy dentro de `src/`).
- **[pruebas]**: añade `-rs` a la integración del banco para que el log desglose las omisiones.

## Veredicto final
Fase L: GO para publicar. Pendiente: L-3 (PR a `main`, tag `v9.3.0`, release con wheel y `.sha256`) con confirmación; fase W.
