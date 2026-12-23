# Notas: correcciones del AUDIT_CODE de `452ae864`

## Decisiones aplicadas (aprobadas el 2026-12-22 «Aprobar recomendaciones»)

- **D-1 a)**: hecho. **D-2 a)**: un commit `test(migrate)`. **D-3 a)**: sin entrada en el CHANGELOG.

## IMPLEMENT

| Fichero | Cambio |
|---|---|
| `src/util_bbdd/migrate/_types/capabilities.py` | Docstring: la lista de fuentes es la historia de R-1; la prueba compara con las constantes que siguen vivas y, para los enteros sin signo, con los `_UNSIGNED_WIDER` de los escritores (N-1) |
| `tests/unit/migrate/types/test_capabilities.py` | `test_unsigned_integers` comprueba además los tamaños de cada tabla: Oracle `{3, 8}`, PostgreSQL y SQL Server `{2, 4, 8}`, MariaDB/MySQL sin tabla (N-2) |

| Comprobación | Resultado |
|---|---|
| `ruff check src tests`, `ruff format --check src tests` | sin incidencias |
| `mypy src tests/unit/test_protocol_conformance.py` (2.5.0) | sin errores, 415 ficheros |
| `types/` + puerta G-1 a G-5, sin `UTIL_BBDD_UPDATE_GATE` | 422 passed; ninguna fixture cambia |

## Directriz para futuras IAs

- **[migrate/_types/writers]**: los tamaños de `_UNSIGNED_WIDER` por motor están fijados en
  `tests/unit/migrate/types/test_capabilities.py::test_unsigned_integers`; si un escritor cambia su tabla, esa prueba
  se actualiza en el mismo cambio.
