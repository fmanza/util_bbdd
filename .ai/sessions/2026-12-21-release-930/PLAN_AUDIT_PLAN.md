# Release 9.3.0 (librería) y web 3.5.0 — PLAN + AUDIT_PLAN

Sesión `2026-12-21-release-930`. Primero se publica la librería (fase L) y después la web la fija y se publica (fase W),
como en 9.2.0 + 3.4.0.

## PLAN

### Estado de partida (2026-12-21)

- `pyproject.toml`: `9.2.1`. `develop` está al día con `origin/develop` en los dos repositorios.
- **`[Unreleased]` de la librería**: 4 `Added`, 2 `Performance`, 1 `Changed`, 1 `Deprecated`, 16 `Corregido` y
  1 `Security`.
  - Added: `insert_via_tuples_oracle`, driver `mssql_python`, elección `BIT(1)` hacia Oracle y
    `MigrationPlanner(mariadb_row_size=)`.
  - Changed: el motor de tipos v2 pasa a ser el de por defecto (R-4).
  - Deprecated: v1 (`UTIL_BBDD_TYPE_ENGINE=v1`), que se retira en la versión siguiente (R-5).
  - Security: `local_infile` desactivado en MariaDB.
- **Versión**: MINOR. Hay opciones públicas nuevas y ningún cambio de firma; el DDL de algunos pares cambia (v2 y los
  arreglos de tipos), pero con aviso y documentado.
- **`[Unreleased]` de la web**: W-11 (`.csv.gz` y Parquet) y W-12 (`forkserver`). Sigue fijada a util_bbdd 9.2.0.
- **La web y 9.3.0**:
  - traduce los avisos con código (`planWarnings.ts` + i18n). Faltan los dos nuevos de 9.3.0: `TYPE_ROW_SIZE_TEXT` y
    `TABLE_ROW_TOO_LARGE`;
  - pasa sus opciones a `MigrationPlanner` desde `MigratePlanParams`. `mariadb_row_size` cabe en el grupo `mysql`, junto
    a `charset`;
  - el driver `mssql_python` necesita un extra y cambios en la imagen. Fuera, salvo decisión (D-2).
- **Pendiente de la release**: el pie de la figura de capas de `docs/architecture.md` (hoy dice v9.2.1 y 405
  ficheros).

### Fase L: util_bbdd 9.3.0

| Paso | Qué | Detalle |
|---|---|---|
| L-1 | Verificación previa | ruff, ruff format, mypy completo, `pytest` completo, puerta de tipos sin cambios (`test_gate_*`), integración contra el banco con v2 y con v1 (los 5 motores + Oracle 11 con `run.sh`), `scripts/gen_arquitectura_capas.py`, `zensical build --strict`, `python -m build` y comprobación del wheel (instalar en un venv limpio e importar la API pública) |
| L-2 | Commit `release: v9.3.0 - …` | `pyproject.toml` `9.3.0`; CHANGELOG: `[Unreleased]` → `[9.3.0] - <fecha>` con un párrafo de resumen y una nota de migración (DDL distinto por v2; vuelta atrás con `UTIL_BBDD_TYPE_ENGINE=v1` hasta R-5); versión en `README.md`, `docs/index.md`, `docs/roadmap.md` y `.ai/CURRENT_STATE.md`; pie de la figura de capas regenerado; `INDEX.md` y `TRACEABILITY.md` de esta sesión |
| L-3 | Publicación (con confirmación) | Rama `release/9.3.0` → PR a `main` → merge. Tag `v9.3.0` sobre `main`. Release de GitHub con el wheel y su `.sha256` (el ZIP de documentación lo añade `docs-release.yml` con el tag). `develop` se sincroniza con `main` |

### Fase W: util_bbdd_web 3.5.0

| Paso | Qué | Detalle |
|---|---|---|
| W-1 | Fijar 9.3.0 (ADR-006) | `backend/pyproject.toml`: versión y URL del wheel de `v9.3.0`; `uv lock` con el hash de la release (se compara con el `.sha256`) |
| W-2 | Avisos nuevos | `TYPE_ROW_SIZE_TEXT` y `TABLE_ROW_TOO_LARGE` en `planWarnings.ts` y en i18n (es/en). `TABLE_ROW_TOO_LARGE` con `"warn"` lista en `proposals` las columnas que se pasarían a `TEXT`/`BLOB`: se muestran como en `ORACLE_LENGTH_EXCEEDED`. Pruebas en `planWarnings.test.ts` |
| W-3 | Opción `mariadb_row_size` | `MigratePlanParams.mariadb_row_size: Literal["fit", "warn"] = "fit"`, en el grupo `mysql` (solo con destino MariaDB/MySQL); `MigrateOptions.kwargs()` la pasa; openapi y `schema.d.ts` regenerados; prueba de API: el plan con `"warn"` deja la tabla tal cual y avisa |
| W-4 | Comprobar el cambio de motor de tipos | Suites de la web con 9.3.0. Si alguna prueba fija un DDL que v2 cambia, se revisa caso a caso: se actualiza si el DDL nuevo es el correcto según el CHANGELOG, y si no, se anota como hueco para la librería |
| W-5 | Documentación | `docs/guides/migracion.md` (opción y avisos nuevos, motor v2), `CHANGELOG.md` `[3.5.0]` con W-11, W-12 y lo de 9.3.0 |
| W-6 | Release (con confirmación) | Commit `release: v3.5.0 - …`, imagen construida y probada (E2E con el banco si está arriba), PR `release/3.5.0` → `main`, tag `v3.5.0` |
| W-7 | Despliegue local (D-4) | Imagen 3.5.0 en el servidor local, como la 3.4.0 |

### Riesgos

- **Cambio de DDL por v2 (R-4)**: es el cambio más visible para quien migre esquemas. Lo mitigan la nota de migración
  del CHANGELOG, `UTIL_BBDD_TYPE_ENGINE=v1` y la puerta v1 = v2 (que ya pasó en R-4).
- **Imagen de la web**: crece 233 MB con `pyarrow` (W-11). Se avisa en el CHANGELOG de la web.
- **`forkserver` (W-12)**: es el primer despliegue real. Si algo falla, `UBW_WORKER_START_METHOD=spawn` sin imagen
  nueva.
- **Banco**: la VM de Docker tiene 8 GB. La integración de L-1 se lanza con el Oracle `EXTENDED` parado y comprobando
  antes `docker ps --filter name=bench`.

### Rollback

- **Librería**: la web fija la versión por wheel y hash. Volver a 9.2.1 es cambiar la fijación; el tag no se borra.
- **Web**: desplegar de nuevo la imagen 3.4.0 (el esquema de la BD no cambia en 3.5.0, sin migraciones de Alembic).
  Para W-12 basta con `UBW_WORKER_START_METHOD=spawn`.

## AUDIT_PLAN

### Decisiones para el usuario

| Id | Pregunta | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Qué adopta la web de 9.3.0 | a) fijación + los dos avisos + la opción `mariadb_row_size`; b) solo la fijación y los avisos | **a)**: la opción son pocas líneas (un `Literal` en el grupo `mysql`) y sin ella no hay forma de pedir el plan sin cambios de tipo |
| D-2 | Driver `mssql_python` en la web | a) fuera de esta release; b) ofrecerlo (extra nuevo en la imagen y opción en la conexión) | **a)**: en la medición de B-4 solo mejora un 6 % frente a pymssql, y es otra dependencia nativa en la imagen. Queda como candidato |
| D-3 | Versión de la web | a) 3.5.0; b) 4.0.0 | **a)**: funcionalidad nueva sin cambios incompatibles en la API HTTP |
| D-4 | Despliegue | a) desplegar 3.5.0 en el servidor local tras publicarla; b) solo publicar | **a)**, como con la 3.4.0 |
| D-5 | Orden de publicación | a) librería publicada antes de tocar la fijación de la web (ADR-006); b) fijar la web a un wheel local mientras tanto | **a)**: es lo que pide ADR-006 |

### Cumplimiento

- **SemVer**: MINOR en las dos. Sin cambios incompatibles en la raíz ni en los submódulos públicos.
- **ADR-006**: la web fija solo el wheel publicado, con hash.
- **Commits**: Conventional Commits; `release:` para el cierre de cada versión.
- **Publicación**: PR, tag y release solo tras confirmación expresa en cada paso de publicación (L-3, W-6, W-7).

### Verificaciones previstas

- Librería: las de L-1, más que la release de GitHub tenga el wheel, el `.sha256` y el ZIP de la documentación.
- Web:
  - backend: ruff, mypy, pytest y openapi;
  - frontend: lint, tipos, vitest con `--maxWorkers=4` y build;
  - `zensical build --strict`;
  - imagen construida y E2E;
  - tras el despliegue, `/api/health` en `ok` y un job corto (`noop`) con `forkserver`.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-5. Las publicaciones (L-3, W-6 y W-7) se
confirman en su momento.
