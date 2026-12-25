# TRAZABILIDAD

- id: 2026-12-25-plan-objetos-no-visibles
- rama: `claude/gifted-mcnulty-4eadfd`, desde 7243cee2 (10.4.0)
- skill: hotfix
- fase: AUDIT_CODE. Falta publicar la 10.5.0

## Resumen de lo ejecutado

- Casos reproducidos en contenedores propios, ya borrados: SQL Server 2022, MySQL 8.4, MariaDB 11.4, Oracle 23 y PostgreSQL 17.
- Corregidos `comparar` y `bulk`. Revisión independiente en dos pasadas.

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado con las opciones recomendadas |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | GO_CONDICIONAL; condiciones cumplidas |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | APROBADO |
| [scripts/](scripts/) | Reproducciones. Leen las contraseñas de variables de entorno |

## Directrices para Futuras IAs

- **[metadata]**: `metadata/visibility.py` es el punto canónico para saber si una lista del catálogo está completa. Antes de dar algo por
  inexistente, hay que preguntarle.
- **[SQL Server]**: `HAS_PERMS_BY_NAME` da 0 tanto sin permiso como si el objeto o el schema no existe.
- **[SQL Server]**: con un `DENY VIEW DEFINITION` en la base o el servidor, el usuario no ve ese `DENY`, pero tampoco se ve a sí mismo en
  `sys.database_principals`.
- **[MySQL, MariaDB]**: `information_schema` no incluye los privilegios que vienen de un rol; `SHOW GRANTS`, sí. Si encajan varias
  concesiones con una base, el servidor aplica solo la que no lleva comodines.
- **[MySQL, MariaDB]**: `DELETE`, `CREATE`, `DROP`, `ALTER` e `INDEX` enseñan la tabla, pero no sus columnas.
- **[MariaDB]**: con solo `SELECT`, `REFERENTIAL_CONSTRAINTS` y `TABLE_CONSTRAINTS` salen vacías. `migrate`, `dump` y `doc` leen la
  primera: sin comprobar qué hacen en ese caso.
- **[Oracle]**: `SELECT` tabla a tabla no permite saber si hay más tablas. Los dorados de `characterization` se generaron con un usuario
  normal (`bench`): con `system` fallan.
- **[tests]**: con varios motores a la vez, cada proceso necesita su propio `TMP`: `characterization` usa un fichero fijo.

## Veredicto

GO. Pendiente: que el usuario autorice publicar.
