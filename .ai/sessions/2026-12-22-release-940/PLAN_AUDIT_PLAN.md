# Release 9.4.0 (librería) — PLAN + AUDIT_PLAN

Sesión `2026-12-22-release-940`. Contrato: `.github/prompts/version_closure.prompt.md`, agente Version Closer y
`.github/instructions/sync.instructions.md`. Mismo esquema que 9.3.0 (`2026-12-21-release-930`), sin fase de la web
salvo decisión (D-1).

## PLAN

### Estado de partida (2026-12-22)

- `pyproject.toml`: `9.3.0`. `develop` = `origin/develop` = `3d759bce`; árbol limpio. `main` está en 9.3.0.
- **`[Unreleased]`**:
  - **Migración**: `UTIL_BBDD_TYPE_ENGINE` se ignora con aviso; el DDL, los avisos y la huella no cambian.
  - **Removed**: motor de tipos v1 (mapas `_compat/type_map_*`, parte de tipos de los transformers, interruptor) y el
    código `MIGRATE_TYPE_ENGINE_INVALID`.
  - **Changed**: los transformers sin planificador usan el motor nuevo con las opciones de su constructor.
  - **Fixed**: `TIMESTAMP` de Oracle en un IR sin `fractional_precision`.
- **Versión**: MINOR, decidida en R-5 (D-5). Sin cambios en la raíz ni en los submódulos públicos. La variable y el
  código de error estaban fuera de la API estable.
- **Web**: fija 9.3.0 (web 3.5.0). 9.4.0 no le cambia nada: no usa la variable, ni el código retirado, ni los
  transformers directamente. Solo los nombra en notas antiguas (G59 de `UTIL_BBDD_GAPS.md`).
- **Sesión R-5 sin cerrar**: no tiene `TRACEABILITY.md` (solo `00_REQUEST.md`, `PLAN_AUDIT_PLAN.md`, `NOTAS.md` y
  `scripts/`), y su fila de `INDEX.md` dice «PLAN».

### Fase L: util_bbdd 9.4.0

| Paso | Qué | Detalle |
|---|---|---|
| L-1 | Verificación previa | `ruff check` y `ruff format --check`; `mypy src tests/unit/test_protocol_conformance.py` (se esperan los 2 errores de antes en `readers/{sqlserver,postgresql}.py`, ver Riesgos); `pytest` completo; `scripts/gen_arquitectura_capas.py` (da N ficheros); `zensical build --strict`; `python -m build` y el wheel instalado en un venv limpio (importar la API pública y planificar sin BD Oracle → PostgreSQL). Integración contra el banco según D-2 |
| L-2 | Campos de versión (sync § 4) | `pyproject.toml` `9.4.0`; CHANGELOG `[Unreleased]` → `[9.4.0] - <fecha>` con párrafo de resumen; `README.md` (cabecera, `pip install …@v9.4.0` y «Current Version»); `docs/index.md` (cabecera e instalación); `docs/roadmap.md` («Versión vigente» y «En curso»); pie de figura de `docs/architecture.md` (v9.4.0, fecha, N ficheros); `.ai/CURRENT_STATE.md` (cabecera, fila de 9.4.0, «Tests actuales», «Próximos pasos»); `.ai/sessions/SESSIONS_DIGEST.md` e `INDEX.md` (R-5 y esta sesión); `.ai/HANDOFF.md` (pendientes 2 y 3 hechos). `tests/unit/test_docs_version.py` comprueba los de `docs/`, README y CHANGELOG |
| L-3 | Cierre de sesiones | `TRACEABILITY.md` de `2026-12-21-r5-retirar-v1` (resumen, artefactos, directrices, veredicto `CLOSED`) y de esta sesión. Nota en `NOTAS.md` de R-5: `barrido_v1_v2.py` y los scripts que importan v1 ya no se pueden ejecutar desde 9.4.0 (quedan como registro) |
| L-4 | Commit | `release: v9.4.0 - motor de tipos v1 retirado (R-5 de TY-11)` en `develop`. Sin push hasta L-5 |
| L-5 | Publicación (con confirmación) | Push de `develop`; rama `release/9.4.0` → PR a `main` → merge; tag `v9.4.0` sobre `main`; release de GitHub con el wheel y su `.sha256` (el ZIP de la documentación lo añade `docs-release.yml` con el tag); `develop` sincronizado con `main` |

### Fase W (solo con D-1 b)

Web 3.5.1: fija 9.4.0 (versión, URL del wheel, `uv lock` con el hash de la release) y CHANGELOG. Sin cambios de código;
suites del backend. Publicación y despliegue local, con confirmación.

### Riesgos

- **Cambio interno grande** (unas 11 200 líneas menos). Lo cubren la puerta de tipos sin cambios (G-1 a G-4), G-5 con
  las entradas de los mapas, la AUDIT_CODE de R-5 y, si D-2, la integración del banco.
- **mypy**: los 2 errores «Cannot infer type of lambda» de los lectores ya estaban en 9.3.0. El CI (`tests.yml`) pasó
  con ellos en 9.3.0, así que no bloquean, pero quedan como deuda (ver Pendientes).
- **Banco**: la VM de Docker tiene 8 GB. Se comprueba con `docker ps --filter name=bench` antes de lanzar la
  integración, con el Oracle `EXTENDED` parado.

### Rollback

- Antes de L-5: `git reset` del commit de release en `develop` (no está subido).
- Después: la web sigue en 9.3.0 (salvo D-1 b), así que nada depende de 9.4.0. Quien necesite el motor v1 fija 9.3.0
  (`UTIL_BBDD_TYPE_ENGINE=v1`). El tag no se borra; un fallo se corrige con 9.4.1.

### Pendientes que no entran

- Los 2 errores de mypy de los lectores, para una sesión `fix` pequeña.
- `_compat/unsigned_ints.py` sin uso en `src` (solo lo usa `test_capabilities.py`).
- Pendientes 4 y 5 del HANDOFF (web).

## AUDIT_PLAN

### Decisiones para el usuario

| Id | Pregunta | Opciones | Recomendación |
|---|---|---|---|
| D-1 | ¿La web fija 9.4.0 ahora? | a) no: sigue en 9.3.0 hasta que necesite algo de una versión posterior; b) web 3.5.1 que solo fija 9.4.0 | **a)**: 9.4.0 no cambia nada que la web use, y una release de la web solo para fijarla no aporta nada al usuario |
| D-2 | Integración contra el banco | a) solo el bloque de migración y tipos (`tests/integration` de `migrate`) con los 5 motores, si el banco está arriba; b) la integración completa; c) ninguna, solo la suite unitaria | **a)**: R-5 solo toca `migrate`. Si el banco no está arriba, se dice y se sigue con la suite unitaria |
| D-3 | Fecha de la versión | a) la del commit de release (2026-12-22); b) otra | **a)** |

### Cumplimiento

- **SemVer**: MINOR (D-5 de R-5). Sin cambios incompatibles en la raíz ni en los submódulos públicos.
- **sync.instructions.md**: § 1 (CHANGELOG), § 4 (campos de versión) y § 6 (`TRACEABILITY.md` con directrices) en
  L-2 y L-3; § 5 (`zensical build --strict`) en L-1.
- **Version Closer**: el commit se propone y lo ejecuto solo con la aprobación de este plan. Las publicaciones de L-5
  se confirman en su momento.
- **Commits**: `release:`, Conventional Commits.

### Verificaciones previstas

Las de L-1, más `test_docs_version.py` después de L-2 y, tras L-5, que la release de GitHub tenga el wheel, el
`.sha256` y el ZIP de la documentación.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT (L-1 a L-4) cuando se aprueben D-1 a D-3. La publicación (L-5) se confirma
aparte.

## Aprobación

D-1 a D-3 aprobadas con la opción a) el 2026-12-22 («Sí, todas con la opción recomendada»).

Ampliación de D-2 en IMPLEMENT, pedida por el responsable: además de la a), el banco se levantó entero
(«Hazlo» para Oracle `EXTENDED`, «Levanta Oracle 11 y prueba») y se pasaron también la prueba de Oracle `EXTENDED`
y el bloque de Oracle 11 (`bulk`, `dump`, índices) de 9.3.0.
