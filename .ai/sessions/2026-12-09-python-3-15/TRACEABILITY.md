# TRACEABILITY

## Session metadata
- id: 2026-12-09-python-3-15
- fecha: 2026-12-09
- rama: `chore/python-3.15` (PR #28, fusionada en `develop` en `4149568c`) y cierre en `develop`
- skill: tech_debt (compatibilidad de versión de Python) + version_closure
- fase: PLAN + IMPLEMENT + AUDIT_CODE (CI) + VERSION

## Prompt issued
Revisar la compatibilidad de las librerías con Python 3.15 y ver si se recomienda subir de versión en util_bbdd y
util_bbdd_web. Después: «solo 3.15», con mínimo `>=3.15` (decisión explícita del usuario) y publicar v7.0.0.

## Context supplied
- `pyproject.toml`, `.github/workflows/*.yml`, `CHANGELOG.md`, `docs/guides/release_guide.md`
- What's New de Python 3.15, PEP 790 y devguide (ciclo de vida); API JSON de PyPI (wheels cp315)

## AI output summary
- Inventario: `requires-python >=3.12`, CI 3.12–3.14. Python 3.15.0 salió el 2026-10-09 (3.15.3 el 2026-12-08).
- PyPI: todas las dependencias compiladas (pandas, numpy, oracledb, psycopg, asyncpg, pymssql, pyodbc, JPype1, lxml,
  greenlet, matplotlib…) publican wheels cp315 o son puras/abi3; mariadb sigue sin wheel de Linux (se compila).
- Búsqueda en `src/` de lo eliminado en 3.15 (`sre_*`, `ByteString`, `co_lnotab`, `load_module`,
  `no_type_check_decorator`, política de event loop…): sin usos.
- Suite con 3.15.0 (Windows, `dev-full`): 7434 passed, 627 skipped, 3 failed (zensical global roto en el equipo).
- `requires-python >=3.15`, classifier 3.15, ruff `py315`, mypy 3.15, todos los workflows en 3.15; ruff aplicó
  UP043/UP037 y PEP 758 en 20 ficheros. CI de la PR #28 en verde (Ubuntu y Windows).
- Cierre v7.0.0: CHANGELOG, `pyproject.toml`, README, `docs/index.md`, `docs/roadmap.md`, pie de
  `docs/architecture.md` (378 ficheros), líneas `@v7.0.0`, `.ai/CURRENT_STATE.md`, `SESSIONS_DIGEST.md` y la línea
  de `requires-python` de `sync.instructions.md` § 4.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| Cambio de versión de Python | PR #28 (`3a69a6c0`) | fusionado |
| Cierre de versión | `CHANGELOG.md` § 7.0.0 | completado |

## Directrices para Futuras IAs
- **[python]**: desde 7.0.0 util_bbdd solo admite Python 3.15 (`requires-python >=3.15`); decisión explícita del usuario el 2026-12-09, no la bajes sin preguntar.
- **[ruff]**: con `target-version = "py315"` ruff 0.17 reescribe `except (A, B):` como `except A, B:` (PEP 758) y `Generator[X, None, None]` como `Generator[X]`; es sintaxis válida en 3.14+, no la revierta.
- **[tests]**: `test_zensical_strict_build*` (3 tests en `tests/unit/test_doc_markdown_*.py`) llaman a `zensical` del PATH, no al del venv; un `zensical` global de otro Python da `returncode=1` sin salida. Ejecuta con el `Scripts/` del venv delante en el PATH.
- **[herramientas]**: en Git Bash, `sed -i` sobre ficheros CRLF los reescribe en LF y deja diffs solo de finales de línea; para editar ficheros del repo usa un script que respete `\r\n` (o `git diff --ignore-cr-at-eol` para revisar).
- **[dependencias]**: para comprobar wheels de una versión nueva de Python, la API JSON de PyPI (`/pypi/<pkg>/json`, ficheros `cp3XX-`) es suficiente; `abi3` y `py3-none-any` valen para cualquier versión.

## Veredicto final
Veredicto: CLOSED
Pendientes al cierre:
- util_bbdd_web sigue en util_bbdd 6.1.0 (ya en Python 3.15); adoptar 7.0.0 es opcional (sin cambios de API).
