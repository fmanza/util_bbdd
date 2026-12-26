# TRAZABILIDAD

- id: 2026-12-25-plan-vistas-fk-migrate
- rama: `claude/vistas-fk-migrate-dc3192`, desde `8711c24d` (v10.6.0)
- skill: hotfix
- fase: AUDIT_CODE; sale en la 10.7.0

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado por el usuario con las opciones recomendadas |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | Condiciones cumplidas |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | Ver resultado |
| [scripts/](scripts/) | Banco de cinco motores. Lee la contraseña de `PLAN_B5_PW` |

## Directrices para Futuras IAs

- **[migrate/views]**: `_fidelity.py` y `_dates.py` deciden si una expresión da lo mismo en el destino. Si no se puede asegurar, lanzan
  `NotTranslatable` y la vista se copia con `VIEW_NOT_REWRITTEN`. El motivo tiene que estar en `data/i18n/*/migrate_warnings.json`.
- **[migrate/views]**: `target_sql()` copia sus operandos. Las conversiones anidadas se tratan de dentro afuera; al revés, la de dentro se
  pierde.
- **[migrate/views]**: `cte_of()` dice si un nombre es una CTE o una tabla. No basta con comparar nombres: la CTE puede llamarse igual que
  la tabla que lee.
- **[sqlglot]**: SQL Server y Oracle no tienen la palabra `RECURSIVE`. Sin marcarla, sqlglot no da tipo a las columnas de la CTE.
- **[sqlglot]**: hacia SQL Server lleva las CTE de las subconsultas al principio de la consulta.
- **[Oracle]**: una CTE recursiva exige la lista de columnas (ORA-32039).
- **[PostgreSQL]**: no mezcla booleanos con números, `floor(integer)` da `double` y no hay `round(double, n)`.
- **[SQL Server]**: un `FLOAT` convertido a texto da `1e+006` desde un millón, y `+` suma en cuanto un operando es número.
- **[MySQL 8.4]**: rechaza una clave foránea hacia un índice no único (error 6125).
- **[tests]**: `test_migrate_views_e2e.py` necesita en Oracle un usuario normal. Con `system`, su schema trae tablas internas y falla.
- **[tests]**: para las vistas no basta con que se creen. Hay que comparar las filas del origen y del destino, con horas y decimales.
