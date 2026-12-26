# IMPLEMENT

Hecho según [01_PLAN.md](01_PLAN.md), con las decisiones de [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md). Base: `v10.6.0` (`8711c24d`).

## Cambios

| Área | Ficheros (bajo `src/util_bbdd/migrate/`) | Hallazgos |
|---|---|---|
| Aritmética de fechas | `views/_dates.py` (nuevo) | MB-1, MB-3, MB-7, MB-8 |
| Límites de filas, conversiones, máscaras y textos | `views/_fidelity.py` (nuevo) | MB-2, MB-4, MB-5, MB-6, MB-9, MB-12 |
| Tipos de cada expresión | `views/_nodes.py` (nuevo) | Base de los dos anteriores |
| Vistas que leen otras vistas, nombres y CTE | `views/transpiler.py` | MB-8 |
| Claves dentro de su tabla | `emitters/_inline_keys.py` (nuevo) y los cuatro emisores | MA-1, MA-2 |
| `FK_TARGET_NOT_UNIQUE` | `transformers/_fk_types.py` | MA-1 (D-3) |
| `search_path` de la conexión | `_execution.py` | MA-4 |
| Motivos de los avisos | `data/i18n/{es,en}/migrate_warnings.json` | — |

## Añadido durante las revisiones

No estaba en el plan. Sigue su criterio: mismo resultado o sin reescribir.

- Nombre de vista con espacio, guion o punto: `plan()` se detenía.
- Fecha de hoy sin hora hacia SQL Server y Oracle.
- Una suma con un operando de tipo desconocido no se da por numérica.
- Números y fechas concatenados con un texto o convertidos a texto sin formato.
- Fechas comparadas con un texto hacia y desde Oracle.
- `CAST` a `FLOAT`, `BIT`, `DATETIME` y `NVARCHAR` de SQL Server, y los decimales de los segundos.
- CTE recursivas: palabra `RECURSIVE`, lista de columnas en Oracle y tipo de sus columnas.
- CTE con el mismo nombre que una tabla del plan; hacia SQL Server queda sin reescribir.
- Un `BIT` convertido a texto hacia PostgreSQL, que daba `true`.
- Tablas cuyos nombres solo difieren en mayúsculas, al buscar la clave de una FK.

## Diferencias con el plan

- `MigrationPlan.from_dict` rechaza un plan guardado si sus sentencias han cambiado (`MigrationPlanValidationError`). El plan decía que
  se cargaba; el CHANGELOG pide volver a planificar.
