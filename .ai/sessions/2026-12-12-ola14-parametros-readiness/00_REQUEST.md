# REQUEST

## Session metadata
- id: 2026-12-12-ola14-parametros-readiness
- fecha: 2026-12-12
- rama: `develop` (HEAD `9837d594`, util_bbdd 7.2.1); IMPLEMENT en `feat/ola14-parametros-readiness`
- skill: new_feature (MAJOR: 8.0.0)
- fase solicitada: PLAN y AUDIT_PLAN; detenerse antes de IMPLEMENT

## Solicitud original saneada
Ola 14 de util_bbdd = versión 8.0.0 (MAJOR), fases U-14.1 a U-14.6 de la Entrega B del plan aprobado en
util_bbdd_web (`.ai/sessions/2026-12-12-parametros-readiness/PLAN.md` §2, §3.1–§3.3, §4 G77–G82, §5, AUDIT_PLAN y
decisiones D16-1 a D16-5, aprobadas con la recomendación). Se admite romper la API si el resultado es más usable y
directo. La web guardará los parámetros con los nombres de util_bbdd y migrará con un mapa congelado que se compara
con `migrate_conn_params`: el mapa debe ser completo y determinista. La web usa `kind`
(`secret`/`host`/`port`/`path`/`blocked`) para cifrar y aplicar allowlists: todo parámetro canónico debe tenerlo.

Verificar antes de fijar: semántica de `timeout` en SQL Server, modos TLS que admite python-oracledb, valor por
defecto de `max_allowed_packet` (MySQL 8.4 / MariaDB 11) y umbrales en el banco.

## Objetivo operativo de esta sesión
- U-14.1 `get_connection_spec(db_type, *, locale)` → `ConnectionSpec` con grupos, parámetros tipados, reglas y
  `validate()`; textos es/en; `build_conn_params`/`prepare_and_validate` usan el mismo `validate`.
- U-14.2 vocabulario canónico, retirada de alias y parámetros sin efecto, `CONNECTION_PARAM_RENAMED` y
  `migrate_conn_params`; TLS sin rebajar la seguridad.
- U-14.3 readiness con `locale` y `error_code`; U-14.4 `category`/`purposes` y comprobaciones de escritura y carga;
  U-14.5 `readiness_catalog`; U-14.6 guía de migración, CHANGELOG, `zensical.toml`.

## Restricciones explícitas
- Solo el repositorio util_bbdd; util_bbdd_web solo se lee.
- Readiness solo de lectura; privilegios por `metadata/` (ADR-003) sin romper la Regla #6 de capas.
- Un commit por fase en rama propia; suite completa en verde; release 8.0.0 local, sin push salvo petición.

## Resultado esperado
- Esta carpeta con `00_REQUEST.md`, `PLAN_AUDIT_PLAN.md` y `TRACEABILITY.md`.
- Tras aprobación: rama `feat/ola14-parametros-readiness` con U-14.1…U-14.6 y `release: v8.0.0 - …`.
