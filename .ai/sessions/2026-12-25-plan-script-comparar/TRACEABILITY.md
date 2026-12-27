# TRAZABILIDAD

- id: 2026-12-25-plan-script-comparar
- rama: claude/script-comparar-bff26a, desde `c30835eb`
- skill: hotfix
- fase: VERSION (10.7.0)

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado, con las opciones recomendadas |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | GO_CONDICIONAL |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | Ver veredicto |
| [scripts/](scripts/) | Reproducciones por motor. Leen la URL de `B4_URL` |

## Directrices para Futuras IAs

- **[comparar]**: `DdlNormalizer.opaque(engine)` es el punto canónico de qué es literal, comentario o nombre citado en cada motor. Toda sustitución sobre una definición pasa por `map_code`; toda búsqueda de una palabra clave, por `blank`.
- **[comparar]**: `Side.written()` da la definición como va en el script y `Side.bare()`, como se compara. No llamar a `unqualify` por separado.
- **[comparar]**: `referred_schema` solo está si la tabla referenciada es de otro schema (`Side.with_schema`). Vacío significa «el propio».
- **[comparar]**: tras `..` (rango de PL/pgSQL y PL/SQL) empieza un nombre nuevo; tras un solo punto, no.
- **[SQL Server]**: una función de usuario se llama siempre con dos partes, y `SCHEMABINDING` las exige en todo. `CREATE OR ALTER` no cambia la clase de una función (error 2010).
- **[PostgreSQL]**: el `Inspector` de SQLAlchemy da `referred_schema=None` si la tabla está en el `search_path`; el catálogo, no.
- **[MySQL]**: `information_schema` de la 8 escapa las expresiones (`_utf8mb4\'a\'`); la 5.7, MariaDB y `SHOW CREATE TABLE`, no.
- **[SQLAlchemy]**: el `NUMBER` de Oracle es `Integer` y `Numeric` a la vez: hay que mirar `Numeric` antes.
- **[Oracle]**: `MODIFY (c GENERATED ALWAYS AS …)` sin tipo lo deduce de la expresión; `MODIFY (c <tipo>)` sin la expresión da ORA-54027. Van siempre juntos.
- **[comparar]**: una función nueva va antes de lo que la usa (`DefinitionSql.new_functions_used`); se busca en el texto ya generado.
- **[tests]**: `SchemaComparator.compare` no compara rutinas por defecto (`include_routines=False`).
- **[tests]**: `tests/conftest.py` antepone el `src/` de su propio árbol: para probar una copia, las pruebas van dentro de ella.
