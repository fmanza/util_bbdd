# INSTANTÁNEA DEL CONTEXTO

## Contexto del repositorio revisado
- `.github/SHARED_INSTRUCTIONS.md` de los dos repositorios y `.ai/HANDOFF.md` de la librería.
- `.ai/sessions/2026-12-22-plan-correcciones-modulos/` y `2026-12-22-auditoria-modulos/INFORME_DUMP.md`.
- Librería: los 13 módulos de 1000 líneas o más, `dump/` completo, los generadores de informes y las plantillas HTML.
- Web: `frontend/src/features/` y `components/`, `integrations/util_bbdd/`, ADR-009, ADR-016 y ADR-017.
- Documentación oficial de PostgreSQL, MySQL, MariaDB, SQL Server, Oracle, SQLite y HSQLDB (enlaces en el ADR).

## Estado actual observado
- Versiones: util_bbdd 9.9.1 y util_bbdd_web 3.13.1.
- Tests, lint y mypy: **no ejecutados** en esta sesión.
- `.ai/HANDOFF.md` iba una versión por detrás de la web; lo actualiza otra sesión.

## Estado Git relevante
- Librería: `release/9.9.1`, `06ba1547`, limpio. Web: `release/3.13.1`, `c6880e7`, limpio.
- Cambios locales preexistentes: ninguno.

## Clasificación metodológica
- Tipo principal: mezclado (un refactor y tres funcionalidades).
- Consecuencia: un documento y una versión por tema; el refactor no comparte versión con nada.

## Control G0 · Contexto listo
Veredicto: GO
