# Correcciones del AUDIT_CODE de `452ae864` (N-1, N-2) — PLAN + AUDIT_PLAN

Sesión `2026-12-22-correcciones-auditoria` (librería). Origen: `2026-12-22-retirar-unsigned-ints/AUDIT_CODE.md`.
`b2cf4fe2` (`2026-12-22-mypy-lambdas-lectores/AUDIT_CODE.md`) no tiene hallazgos. Esta sesión se detiene tras
AUDIT_PLAN.

## PLAN

### Hechos

| # | Hecho | Dónde |
|---|---|---|
| N-1 | El docstring cita `unsigned_ints.py` como fuente («retirado tras R-5») y sigue diciendo que `test_capabilities.py` «comprueba que cada valor coincide con esas constantes». Desde `452ae864`, para los enteros sin signo compara con los escritores, no con una constante | `src/util_bbdd/migrate/_types/capabilities.py:3-8` |
| N-2 | `test_unsigned_integers` solo comprueba `hasattr(writer, "_UNSIGNED_WIDER")`. Un escritor con la tabla vacía o sin un tamaño seguiría en verde. Los tamaños los cubren G-2 y `types/test_writers.py`, así que no se ha perdido cobertura real | `tests/unit/migrate/types/test_capabilities.py:111-121` |
| — | Tablas reales: PostgreSQL y SQL Server `{2, 4, 8}`; Oracle `{3, 8}` (los de 1, 2 y 4 bytes ya caben en su `NUMBER` por tipo base); MariaDB, sin tabla | `writers/postgresql.py:24`, `writers/sqlserver.py:39`, `writers/oracle.py:44` |

### Pasos

| # | Qué | Dónde |
|---|---|---|
| 1 | Docstring: la lista de fuentes de R-1 queda como historia («de donde salió»), y la frase de la prueba dice qué compara hoy: las constantes que siguen vivas y, para los enteros sin signo, los `_UNSIGNED_WIDER` de los escritores | `migrate/_types/capabilities.py` |
| 2 | `test_unsigned_integers`: además de la aserción actual, los tamaños esperados por motor (`{2, 4, 8}`, `{2, 4, 8}`, `{3, 8}`, ninguno para MariaDB/MySQL) | `tests/unit/migrate/types/test_capabilities.py` |
| 3 | Comprobaciones y commit `test(migrate): tamaños de _UNSIGNED_WIDER y docstring de capabilities` | — |

### Comprobaciones

- ruff, `ruff format --check`, `mypy src tests/unit/test_protocol_conformance.py` (mypy 2.5).
- `test_capabilities.py`, la puerta G-1 a G-5 sin `UTIL_BBDD_UPDATE_GATE` y `types/`.

### Riesgos de regresión

- Ninguno en el producto: un docstring y una prueba. La prueba nueva fija los tamaños: si un cambio futuro de los
  escritores los toca, tendrá que actualizarla a propósito.

## AUDIT_PLAN

### Decisiones para el usuario

| # | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Hacerlo | a) sí, un commit pequeño en `develop`; b) no: son *nits* y no hay cobertura perdida | **a)**: cinco minutos y deja la prueba diciendo lo que promete. b) es razonable si prefieres no tocar más la librería ahora |
| D-2 | Tipo de commit | a) `test(migrate)` (prueba + docstring); b) dos commits (`docs` y `test`) | **a)**: un único cambio sin efecto funcional |
| D-3 | CHANGELOG | a) sin entrada; b) `[Unreleased]` | **a)**: interno |

### Cumplimiento

| Regla | Estado |
|---|---|
| Sin cambio de API ni de comportamiento; puerta como red | ✅ |
| Sin refactor fuera de alcance (las demás constantes de v1 siguen en D-3 de `2026-12-22-retirar-unsigned-ints`) | ✅ |

### Veredicto

**GO**: listo para IMPLEMENT al aprobar D-1 a D-3.
