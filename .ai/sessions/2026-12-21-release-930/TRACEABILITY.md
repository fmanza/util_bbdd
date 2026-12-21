# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-release-930
- fecha: 2026-12-21
- rama: develop
- skill: version_closure (librería) + new_feature (web), coordinada
- fase: cerrada (fase L publicada, fase W publicada y desplegada en local)

## Solicitud recibida
1. «Sigue con la release 9.3.0, PLAN y AUDIT_PLAN» (2026-12-21).
2. «Sí, apruebo con tus recomendaciones e implementa la fase L»: D-1 a D-5, todas a.
3. «Sí, publica la 9.3.0 y sigue con la fase W».
4. «Sí, publica la web 3.5.0 y despliégala en local».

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

- L-3: PR #48 con la CI en verde (Ubuntu y Windows), fusionada con commit de merge (`c9f2f58a`); tag `v9.3.0`; el
  workflow de documentación crea la release al poner el tag (con el ZIP), así que el wheel recompilado desde `main` y
  su `.sha256` (`dc9c6ae1…`) se suben a esa release con `gh release upload` y las notas, con `gh release edit`;
  `develop` sincronizada con `main` y rama borrada.
- Fase W (util_bbdd_web, `92e5e9d` + `febbd78`):
  - W-1: util_bbdd 9.3.0 en `pyproject.toml`; el hash de `uv.lock` coincide con el `.sha256` publicado;
  - W-2: `TYPE_ROW_SIZE_TEXT` y `TABLE_ROW_TOO_LARGE` traducidos en `planWarnings.ts` (es/en); las `proposals` de
    `TABLE_ROW_TOO_LARGE` son columnas y se muestran como tales;
  - W-3: `mariadb_row_size` (`fit`/`warn`, grupo `mysql`) hasta `MigrationPlanner`; prueba con origen Oracle simulado.
    Las opciones del formulario no están en `openapi.json` (las sirve el catálogo de operaciones): no cambia;
  - W-4: backend 1126 passed, 112 skipped (dos pruebas fijaban la versión 9.2.0); frontend 376 passed. Única
    diferencia de tipos: `TINYINT(1)` de MariaDB hacia Oracle ofrece también `CHAR(1)` (documentado en 9.3.0);
  - W-5: `migracion.md`, CHANGELOG `[3.5.0]`, ROADMAP;
  - W-6: imagen `util_bbdd_web:3.5.0` (1,05 GB); E2E local sobre ella en una instancia aparte (SQLite): 22 passed,
    2 skipped; CI de la PR #73 en verde (backend, frontend, imagen, E2E con banco); `main` avanzada en rápido a
    `febbd78` (como la 3.4.0), tag `v3.5.0` y release de GitHub con las notas;
  - W-7: copia `ubw-backup-20261221T210220Z` (3.4.0, revisión 0019) verificada; `UBW_TAG=3.5.0` y `docker compose
    up -d`; `/api/health` en el 8081: 3.5.0, util_bbdd 9.3.0, worker ok; worker con `start_method=forkserver`;
    procesos de job por `forkserver` en el contenedor: 1,66 s el primero (precarga) y unos 0,04 s los siguientes.
    No se lanzó un job `noop` por la API (requiere sesión de usuario en la instancia).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-release-930/PLAN_AUDIT_PLAN.md` | aprobado |
| Wheel y `.sha256` | release `v9.3.0` de GitHub | publicados |
| Web 3.5.0 | release `v3.5.0` de util_bbdd_web, imagen `util_bbdd_web:3.5.0` | publicada y desplegada en local |

## Directrices para Futuras IAs
- **[release]**: con `UTIL_BBDD_TYPE_ENGINE`, v1 y v2 dan el mismo resultado (puerta de R-4). La vuelta atrás de un
  cambio de DDL entre versiones es fijar la versión anterior, no cambiar de motor.
- **[release]**: para comprobar el wheel, compara su lista con `src/util_bbdd` excluyendo `__pycache__` y
  `.mypy_cache` (hay una caché de mypy dentro de `src/`).
- **[pruebas]**: añade `-rs` a la integración del banco para que el log desglose las omisiones.
- **[release]**: en util_bbdd, `docs-release.yml` crea la release de GitHub al subir el tag: sube después el wheel con
  `gh release upload` (no `gh release create`). En util_bbdd_web, `main` avanza en rápido desde la rama de release.
- **[web]**: con la VM de Docker de 8 GB y el banco arriba, `docker compose build` de los dos servicios a la vez corta
  BuildKit (EOF): construye solo `web` (comparten imagen). En Git Bash, `MSYS_NO_PATHCONV=1` para rutas `/data/...` en
  `docker compose exec`; la instancia local publica el 8081. Un script para `forkserver` dentro del contenedor no
  puede ir por stdin (el hijo recarga `__main__`) y el rootfs es de solo lectura: va por stdin a `/tmp` con
  `PYTHONPATH=/app`.
- **[web]**: `.ai/product.md` de la web sigue diciendo 1.22.0 como versión actual (desfasado desde antes de esta sesión).

## Veredicto final
GO: util_bbdd 9.3.0 y util_bbdd_web 3.5.0 publicadas; la 3.5.0 desplegada en local. Pendiente para otra sesión: R-5
(retirar v1), revisión de seguridad de Parquet manipulado e `isolated.py` con `forkserver`.
