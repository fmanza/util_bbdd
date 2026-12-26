# PLAN

Solicitud: [00_REQUEST.md](00_REQUEST.md). Revisión y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md).

## Objetivo

Que `dump` y `bulk` no terminen en `success` después de perder o cambiar un dato.

## 1. Hallazgos

Reproducidos en la 10.3.0 con servidores reales en contenedores propios, o en SQLite si el fallo se da ahí.

| Id | Dónde se ha probado | Qué pasaba |
|---|---|---|
| DP-4 | PostgreSQL 17 | `dump`: con `"Nombre"` y `nombre`, un valor se pierde y el otro va a la columna equivocada |
| BK-11 | SQLite | `bulk`: dos columnas que solo difieren en mayúsculas van a la misma; se guarda la última |
| DP-10 | PostgreSQL 17 | `dump`: un `DOMAIN` sobre JSON o `interval` cambia el valor (`1 mon 2 days` → `32 days`) |
| DP-8 | SQLite | `dump`: si se reutiliza el orquestador, la huella no ve los cambios y una columna se pierde |
| BK-05 | MySQL 8.4 y SQLite | DELETE con `UUID` en una clave binaria: MySQL borra 0 filas sin error; SQLite falla |
| BK-06 | PostgreSQL 17 | Carga paralela sin FK: guarda filas huérfanas y no lo dice |
| BK-09 | SQLite | `bulk_session()` dentro de otra: lo posterior se guarda aunque la exterior falle |

## 2. Arreglo mínimo

| # | Id | Arreglo | Dónde |
|---|---|---|---|
| 1 | BK-11 | Primero el nombre exacto. Si dos columnas van a la misma, o no se sabe a cuál va una, error antes de escribir. `preview` y el reparto en hilos usan la misma regla | `bulk/_support/validation.py`, `bulk/crud.py`, `bulk/preview.py`, `bulk/_execution/parallel_dispatch.py` |
| 2 | DP-4 | La misma idea entre origen y destino. Si hay duda, error en el análisis, antes de vaciar nada | `dump/_column_match.py` (nuevo) y quienes emparejan columnas |
| 3 | DP-10 | Las reglas de lectura miran el tipo base | `dump/_value_policies.py`, `bulk/_support/key_values.py` |
| 4 | DP-8 | `clear_cache()` de los dos `Inspector` en cada análisis | `dump/orchestrator.py` |
| 5 | BK-05 | Las claves del DELETE pasan por la conversión del INSERT | `bulk/_support/coerce.py`, `bulk/normalize.py` |
| 6 | BK-06 | Al reactivar las FK, la misma comprobación que `maintenance_scope` | `bulk/_execution/parallel_loader.py` |
| 7 | BK-09 | `RuntimeError` al abrir la segunda, como ya hacen los `*_from_chunks` | `bulk/crud.py` |

El 1 va antes que el 2: aunque `dump` empareje bien, `bulk` volvería a juntar las columnas al pasar los nombres a minúsculas.

## 3. Cambios de comportamiento

| Antes | Después |
|---|---|
| Dos columnas del `DataFrame` hacia la misma: se guardaba la última | Error, sin escribir nada |
| `dump` con columnas que chocan en mayúsculas: `success` con datos perdidos | Cada una a la suya; si no se sabe cuál es, error antes de tocar el destino |
| DELETE con `UUID` en clave binaria: 0 filas en MySQL | Borra las filas pedidas |
| Volcado de un `DOMAIN` sobre JSON o `interval`: valor alterado | Valor exacto |
| Carga paralela en PostgreSQL sin FK: sin comprobar | Una consulta más por FK. Las huérfanas se avisan, no se borran |
| Sesión dentro de otra: se permitía | `RuntimeError` |

## 4. Impacto en `util_bbdd_web`

Leído en la 3.18.8: no necesita cambios para actualizarse. No usa `bulk_session` ni desactiva constraints en la carga paralela, crea un
orquestador en cada paso y su vista previa ya bloquea las columnas repetidas. Mejora opcional: un texto propio para `DUMP_COLUMN_COLLISION`.
