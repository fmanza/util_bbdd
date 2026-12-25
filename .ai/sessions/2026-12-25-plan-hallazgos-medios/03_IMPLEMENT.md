# IMPLEMENT

Rama `claude/hallazgos-medios-7d7a24` sobre `develop` `a5272580` (10.5.0). Se empezó sobre la 10.4.0.

| Hallazgo | Contenido |
|---|---|
| BK-11 | `ColumnMatcher` y `sendable_columns` en `bulk/_support/validation.py`; los usan la carga, `preview` y el reparto en hilos |
| DP-4 | `dump/_column_match.py`; el choque se detecta en el análisis, antes de vaciar nada |
| DP-10 | `key_values.base_type`, compartida por `bulk` y `dump` |
| DP-8 | `_analysis` limpia la caché de los dos `Inspector` y vuelve a leer el catálogo |
| BK-05 | `normalize.key_column_as_inserted`: la misma función que convierte la columna en el INSERT |
| BK-06 | `ParallelLoadResult.constraint_results` y `TableMaintenance.check_fk_orphans` |
| BK-09 | `bulk_session(atomic=True)` dentro de otra lanza `RuntimeError` |

Un commit por hallazgo, otro con las pruebas de integración y otro con la documentación. Los de la revisión están en
[04_AUDIT_CODE.md](04_AUDIT_CODE.md).

## Los hallazgos seguían abiertos en la 10.4.0

Con el código de la 10.4.0, las pruebas nuevas fallan: 24 en cinco ficheros. Los dos `test_columns_by_exact_name.py` no se pueden
importar, porque prueban funciones nuevas.

## Diferencias con el plan

- Una columna que coincide con varias de la tabla en mayúsculas es un error propio, `BULK_AMBIGUOUS_COLUMN`. El plan solo nombraba el de
  las repetidas.
