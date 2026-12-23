# TRAZABILIDAD

- **Sesión**: 2026-12-23-plan-migrate-destino-fallos
- **Skill**: new_feature. **Fases**: PLAN y AUDIT_PLAN
- **Solicitud**: [00_REQUEST.md](00_REQUEST.md)

## Resumen de lo ejecutado

- Lectura, sin escribir, del plan, el modo seco y la aplicación fallida en la instancia local.
- Lectura del código de `migrate`, `metadata` y `connection`, y del flujo de aplicar en la web.
- Pruebas en contenedores propios: `errno 150`, permisos, bases visibles y borrado con ciclos en MariaDB, PostgreSQL, SQL Server y Oracle; causa real, continuar y borrado ordenado con los drivers de la librería en MariaDB y MySQL.
- Ampliación: crear la base con charset y collation. Probado en MariaDB, MySQL, PostgreSQL y SQL Server, con usuarios con y sin permiso.
- Segunda ampliación: charset y collation de las tablas. Probado en MariaDB, MySQL, PostgreSQL, SQL Server y Oracle, y en el planificador de la librería.
- No se ha cambiado código, no hay commits y no se han ejecutado suites.

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Emitido |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | Emitido |

## Directrices para Futuras IAs

- **[migrate]**: el comentario `-- FK externa` forma parte de la sentencia y de `statements_sha256`. Cambiar su texto invalida los planes guardados.
- **[migrate]**: `errno 150` de MariaDB no distingue tabla inexistente de tipo distinto. `SHOW WARNINGS`, en la misma conexión y antes del `rollback`, sí.
- **[migrate]**: con `foreign_key_checks=0`, MariaDB borra una tabla referenciada desde otra base. No usarlo para deshacer.
- **[migrate]**: hasta la 9.10, con destino MariaDB o MySQL cada `CREATE TABLE` lleva charset y collation del plan; los de la base no influyen. Ningún motor los exige.
- **[migrate]**: en MariaDB y MySQL, un `CHARACTER SET` sin `COLLATE` toma la collation por defecto del servidor para ese charset, no la de la base ni la de la tabla.
- **[metadata]**: MariaDB deja sin charset las collations `uca1400_*` en `information_schema.collations`; el nombre completo está en `COLLATION_CHARACTER_SET_APPLICABILITY.FULL_COLLATION_NAME`.

## Veredicto

GO_CONDICIONAL. Pendiente: decisiones M-1 a M-13.
