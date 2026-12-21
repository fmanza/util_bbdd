# Traspaso — util_bbdd y util_bbdd_web (2026-12-21)

Estado de los dos proyectos al traspasarlos y qué queda pendiente. Detalle de cada trabajo: su sesión en
`.ai/sessions/` (índice en `.ai/sessions/INDEX.md`). Este documento no contiene credenciales.

## 1. Estado

| | util_bbdd (librería) | util_bbdd_web (web) |
|---|---|---|
| Ruta local | `c:\Desarrollo\python\libs\util_bbdd` | `c:\Desarrollo\python\libs\util_bbdd_web` |
| Última versión | **9.3.0** (2026-12-21): tag `v9.3.0`; release de GitHub con wheel, `.sha256` y ZIP de documentación | **3.5.0** (2026-12-21): tag `v3.5.0`; fija util_bbdd 9.3.0 |
| Ramas | `develop` con todo subido; `main` = 9.3.0 | `develop` = `main` (+ un commit de índice) |
| Trabajo a medias | 9.4.0 (R-5) cerrada en `develop` el 2026-12-22, **sin publicar** (§ 3, n.º 3) | Ninguno |

**Despliegue local de la web**: 3.5.0 con `docker-compose.yml` del propio repositorio (`UBW_TAG=3.5.0` en `.env`,
contenedores `util_bbdd_web-web-1` y `util_bbdd_web-worker-1`), en `http://127.0.0.1:8081`. El worker arranca los
jobs con `forkserver`. Copia de la 3.4.0 anterior al despliegue, verificada: `/data/backups/ubw-backup-20261221T210220Z`
(volumen `data`). Vuelta atrás: `UBW_TAG=3.4.0` y `docker compose up -d` (la 3.5.0 no trae migraciones de Alembic); si
solo falla `forkserver`, `UBW_WORKER_START_METHOD=spawn` sin cambiar de imagen.

## 2. Por dónde empezar

1. `.github/SHARED_INSTRUCTIONS.md` y `CLAUDE.md` de cada repositorio: arquitectura, comandos, Conventional Commits y
   el flujo **PLAN → AUDIT_PLAN → aprobación → IMPLEMENT → AUDIT_CODE → VERSION**.
2. `docs/guides/onboarding_dev.md` de cada repositorio (entorno, pruebas, E2E de la web).
3. `.ai/CURRENT_STATE.md` y `.ai/sessions/INDEX.md` de la librería; `.ai/sessions/INDEX.md` de la web.
4. La sección «Directrices para Futuras IAs» de los `TRACEABILITY.md` recientes: recoge lo aprendido en cada sesión.
5. Publicar y desplegar la web: `docs/guides/publicar_version.md` y `docs/guides/deployment.md` (web).

## 3. Pendientes, en orden sugerido

| # | Qué | Repositorio | Estado | Dónde |
|---|---|---|---|---|
| 1 | Corregir la «Versión actual» de `.ai/product.md` (dice 1.22.0) | web | **Hecho** (2026-12-21, `f852660`); desde entonces la actualiza el cierre de versión de la web | `.ai/product.md` |
| 2 | **R-5 de TY-11**: retirar el motor de tipos v1 (`UTIL_BBDD_TYPE_ENGINE`, mapas `_compat/type_map_*`) | librería | **Hecho** (D-1 a D-7 en a; `25833656` y `3d759bce`): barrido v1 = v2 limpio tras un fix del lector de Oracle | `.ai/sessions/2026-12-21-r5-retirar-v1/` |
| 3 | Publicar util_bbdd 9.4.0 con R-5 (MINOR) | librería | Cerrada en `develop` (commit `release:`); falta la publicación (PR a `main`, tag, release), con confirmación. La web sigue en 9.3.0 (D-1) | `.ai/sessions/2026-12-22-release-940/` |
| 4 | `/security-review`: Parquet manipulado con tamaños de página falsos en la carga bulk | web | Riesgo residual anotado | `.ai/sessions/2026-12-21-w11-carga-gz-parquet/NOTAS.md` (web) |
| 5 | Pasar a `forkserver` la ejecución aislada (`isolated.py`) | web | Candidato a sesión propia | `.ai/sessions/2026-12-21-w12-forkserver/NOTAS.md` (web) |

**Sobre R-5**: es un refactor grande con red de seguridad. Lo primero es el escritor propio de los transformers y un
barrido v1 = v2 de todas las entradas de los mapas; si el barrido da una sola diferencia, se para (D-6). No conviene
empezarlo sin terminarlo: el primer paso deja v1 y v2 conviviendo. Antes, lee las sesiones de TY-11 (`r0`, `r1`, `r2`,
`r3`, `r4` del 2026-12-20 y 2026-12-21).

## 4. Reglas que no son obvias

- **Publicar** (push a `main`, PR, tag, release, despliegue) solo con confirmación expresa del responsable, en cada
  publicación.
- **La web nunca modifica util_bbdd**, y solo `backend/app/integrations/util_bbdd/` la importa.
- **ADR-006**: la web solo fija versiones publicadas de util_bbdd: URL del wheel de la release en
  `backend/pyproject.toml` y su hash en `uv.lock`, que se compara con el `.sha256` publicado.
- **`type_choices`**: nunca se quitan claves ni alternativas (solo se añaden), no cambian los códigos de aviso y no se
  reordenan las `proposals`. La web depende de ellas.
- **Release de la librería**: rama `release/X.Y.Z` → PR a `main` (merge commit) → tag. El workflow `docs-release.yml`
  crea la release de GitHub al subir el tag; el wheel y su `.sha256` se añaden después con `gh release upload`.
- **Release de la web**: commit `release: vX.Y.Z` con los ficheros de versión (ver el de 3.5.0, `febbd78`), PR
  `release/X.Y.Z` y, con la CI en verde, `main` avanza en rápido hasta esa rama; tag y release con las notas.
- Logs de pruebas y medidas (`.txt`) en `build/logs/`.

## 5. Entorno: problemas ya resueltos

- **Python**: 3.15. Librería con `venv/Scripts/python`; backend de la web con `backend/.venv/Scripts/python`.
  `uv sync --frozen` quita los extras instalados a mano: usa `uv sync --frozen --extra odbc`.
- **Banco de motores**: `docker-compose.bench.yml` (PostgreSQL, MariaDB, MySQL, Oracle 23, SQL Server, Oracle 11;
  `oracle_ext` con `MAX_STRING_SIZE=EXTENDED`, parado). Las pruebas de integración leen `UTIL_BBDD_TEST_POSTGRESQL_URL`,
  `_MYSQL_`, `_MARIADB_`, `_MSSQL_`, `_ORACLE_` y `_ORACLE_EXTENDED_URL`, y se saltan sin ellas. Lanza la integración
  con `-rs` para ver por qué se omite cada prueba.
- **Oracle 11**: ejecutor `bash .ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11/run.sh <args de pytest>`
  (contenedor Linux con Instant Client 19c).
- **Docker**: la VM tiene 8 GB y el banco ocupa unos 5,7. Construye la imagen de la web con un solo servicio
  (`UBW_TAG=X.Y.Z docker compose build web`; `web` y `worker` comparten imagen): los dos a la vez cortan BuildKit.
- **Git Bash**: `MSYS_NO_PATHCONV=1` antes de `docker compose exec ... /data/...`, o convierte la ruta. Comprueba
  el código de salida: `| tail` oculta los fallos.
- **Frontend**: `npx vitest run --maxWorkers=4` (con más hilos, las pruebas caducan a los 5 s); antes del E2E,
  `npx playwright install chromium`. E2E local en una instancia aparte (`COMPOSE_PROJECT_NAME=ubw-e2e UBW_PORT=8082`)
  con **una sola** contraseña de admin por instancia (ver `onboarding_dev.md` de la web).
- **Imágenes locales de pruebas**: `util_bbdd_web:w12` y `util_bbdd_web:backend-dev` se pueden borrar.

## 6. Credenciales

No están en ningún repositorio ni en este documento. Pide al responsable, por un canal seguro, las del banco (para las
`UTIL_BBDD_TEST_*_URL`), el acceso a GitHub (`gh`) y los secretos de la instancia local de la web (`secrets/*.txt`,
que tampoco van en las copias de seguridad). Defínelas solo en tu entorno.
