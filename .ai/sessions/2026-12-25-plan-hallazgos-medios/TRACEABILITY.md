# TRAZABILIDAD

- id: 2026-12-25-plan-hallazgos-medios
- rama: `claude/hallazgos-medios-7d7a24`, desde `a5272580` (10.5.0)
- skill: hotfix
- fase: VERSION (10.6.0). PR #75; la versión incluye también la PR #76

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado con las opciones recomendadas |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | GO_CONDICIONAL |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | APROBADO |

## Directrices para Futuras IAs

- **[bulk]**: `ColumnMatcher` (`bulk/_support/validation.py`) es el punto canónico para saber a qué columna va cada una del
  `DataFrame`. `sendable_columns` dice cuáles envía la operación. La carga y `preview` tienen que usar los dos.
- **[dump]**: las columnas de origen y destino se emparejan con `dump/_column_match.match_columns`, nunca con `.lower()`.
- **[dump]**: las columnas se emparejan otra vez al cargar cada tabla, con el destino ya vacío. Un rechazo nuevo va en el análisis.
- **[tipos]**: para mirar el tipo de una columna de PostgreSQL, pasar antes por `key_values.base_type`: un `DOMAIN` no es instancia de
  su tipo base.
- **[bulk]**: las claves del DELETE pasan por la conversión del INSERT (`key_column_as_inserted`). No hacer otra parecida: con una copia
  parcial, `bytes` hacia una clave de texto borraba 0 filas.
- **[dump]**: `Inspector` guarda en caché lo que lee. Para ver cambios del catálogo hay que llamar a `clear_cache()`.
- **[tests]**: `tests/conftest.py` antepone el `src` de su carpeta. Para probar con otra versión del código hay que copiar también
  `tests/`; con `PYTHONPATH` no basta.

## Veredicto

GO. Los hallazgos que siguen abiertos se llevan fuera del repositorio.
