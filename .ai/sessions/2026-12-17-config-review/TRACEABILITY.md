# TRACEABILITY

## Session metadata
- id: 2026-12-17-config-review
- fecha: 2026-12-17
- rama: develop
- skill: config_review
- fase: ANÁLISIS + PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION

## Prompt issued
`/config-review` con `Modo: completa` (interpretado como Modo `repo` · Foco `todo` · Ficheros `todos` · Fases `completo`).
Decisiones del propietario tras AUDIT_PLAN (`GO_CONDICIONAL`): retirar `metadata_centralization_*`,
`api_single_entry_point_audit` y `/metadata-centralization`; quitar Redshift y Snowflake; quitar los permisos de
`.claude/settings.json`.

## Context supplied
- `.github/agents/config-reviewer.agent.md`, `.github/prompts/config_review.prompt.md`
- `.github/SHARED_INSTRUCTIONS.md`, `.github/AGENTS.md`, entry points, `.github/instructions/`, `.ai/*.md`, `.claude/`
- Contraste con `pyproject.toml`, `src/util_bbdd/__init__.py`, `src/util_bbdd/data/database_types.json` y `git log`

## AI output summary
- ANÁLISIS: 2 hallazgos altos (A1 permisos versionados en `settings.json`; A2 Python `>=3.12` en 9 sitios), 7 medios, 8 bajos.
  Duplicación en entry points 5,5 % (≈29 / 524 LOC); 4 huérfanos.
- IMPLEMENT (34 ficheros; +106 / −201 líneas):
  - G1: `.claude/settings.json` solo con `hooks` (36 permisos retirados).
  - G2: Python → `requires-python` de `pyproject.toml` (hoy `>=3.15`) en `python.instructions.md`, `.ai/{runtime,standards}.md`
    y los prompts `performance_audit_{bulk,dump}`, `code_reusability_architecture{,_quick}` y `onboarding_dev`.
  - G3: `.ai/standards.md` (tags `vX.Y.Z`, cambios incompatibles solo en MAJOR), `.ai/product.md` (7 motores),
    `.ai/runtime.md` y `.claude/README.md` (`.[dev-full]`, comandos por referencia a SHARED).
  - G4: `.github/skills/*/SKILL.md` en la gobernanza (SHARED), en el inventario de Config Reviewer y en `AGENTS.md`;
    lista de prompts de `AGENTS.md` sin conteo fijo y con `doc_architecture_audit` y `zensical_nav_update`;
    ruta `doc_architecture_audit` en Workflow Director.
  - G5: nueva sección SHARED § «Verificación contra el código real»; GEMINI, AGENTS (Codex) y Copilot la referencian.
    Quitada la tarea pendiente de SHARED § «Comandos de desarrollo». Bloque de hooks de `CLAUDE.md` reducido con
    enlace a `.claude/README.md`. Fases de GEMINI en una línea.
  - G6: eliminados `.claude/commands/metadata-centralization.md`,
    `.github/prompts/metadata_centralization_audit_and_refactor.prompt.md` y
    `.github/prompts/api_single_entry_point_audit.prompt.md`. Referencias retiradas de `CLAUDE.md`, `.github/AGENTS.md`,
    `docs/ai-config/claude.md`, `docs/guides/claude_code_guide.md` y `web_project_bootstrap.prompt.md`.
    Registros de la auditoría de drivers movidos a `.ai/audit/drivers_connections/`. Snowflake sustituido por HSQLDB en la
    cadena de `/documentation-architecture-audit` (command, prompt y skill) y retirado de `engine_readiness_integration`.
    Política de API de esa cadena convertida en input `Compatibilidad` (por defecto `compatible`).
    Enlaces relativos corregidos en `skills/documentation-architecture-audit/README.md`.
  - G7: fechas «Actualizado» alineadas.
- AUDIT_CODE: sin residuos de `/metadata-centralization`, `api_single_entry_point`, Snowflake/Redshift ni `>=3.12` en la
  configuración viva. `git diff --check` limpio. `zensical build --strict`: sin incidencias
  (`build/logs/config_review_zensical.txt`). Veredicto `APROBADO CON CONDICIONES` (pendientes abajo).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| ANÁLISIS + PLAN + AUDIT_PLAN | respuesta de la sesión | emitido |
| IMPLEMENT | ficheros de configuración IA listados arriba | completado |
| Log de build | `build/logs/config_review_zensical.txt` | generado |

## Directrices para Futuras IAs
- **[config/claude]**: `.claude/settings.json` solo lleva `hooks`. Claude Code guarda las aprobaciones en `settings.local.json`; si reaparece un bloque `permissions` en `settings.json` (ya pasó en `1fb54a6e`), es una regresión.
- **[config/python]**: no escribas la versión de Python a mano en instrucciones ni prompts: remite a `requires-python` de `pyproject.toml`. El commit `3a69a6c0` (3.15 como única versión soportada) dejó 10 menciones obsoletas.
- **[config/motores]**: los motores soportados son los 7 de `data/database_types.json`. `src/util_bbdd/metadata/{redshift,snowflake}/` solo contienen `__pycache__` sin versionar: no indican soporte.
- **[config/verificación]**: la regla «prioriza el código real y comprueba que existe» vive solo en SHARED § «Verificación contra el código real»; los entry points la referencian.
- **[config/skills]**: `.github/skills/*/` es configuración viva (gobernanza de SHARED e inventario de Config Reviewer). Sus enlaces relativos parten de `.github/skills/<skill>/`: a la raíz hay tres niveles (`../../../`).
- **[herramientas]**: en Windows, los ficheros del repo tienen CRLF en disco aunque `grep -c $'\r'` desde Git Bash devuelva 0. Los scripts de reemplazo deben leer con `newline=""` y normalizar.

## Veredicto final
Veredicto: CLOSED (AUDIT_CODE: APROBADO CON CONDICIONES)
Pendientes al cierre:
- `.github/skills/drivers-connections-audit/SKILL.md` (auditoría cerrada) cita unas 20 rutas que ya no existen: moverla entera a `.ai/audit/drivers_connections/` o marcarla como histórica.
- `.github/GITHUB_ACTIONS_{SETUP,FINAL_SETUP,SUMMARY}.md` y `.github/workflows/*.md` mencionan Python 3.12: documentación de CI, fuera del alcance de Config Reviewer.
- `code_reusability_architecture.prompt.md:39` cita `_execution/batch.py`, que no existe. `skills/documentation-architecture-audit/SKILL.md:76` usa rutas `doc/pg/…` de ejemplo.
- Comentario de código `src/util_bbdd/dump/_models.py:76` menciona Snowflake (código, no configuración).
- Este cambio no tiene versión ni entrada en el CHANGELOG: la registrará el próximo `/version-closure`.
