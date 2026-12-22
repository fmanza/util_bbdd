# AUDIT_CODE independiente — `452ae864 refactor(migrate): retirar _compat/unsigned_ints.py, sin uso tras R-5`

Auditoría de solo lectura (2026-12-22), según `.github/prompts/audit_code.prompt.md`. Sin cambios en el código.

## PLAN

- **Alcance**: el commit `452ae864` frente a `PLAN_AUDIT_PLAN.md` y `NOTAS.md` de esta sesión (D-1 a, D-2 b, D-3 a,
  D-4 a, D-5 a).
- **Archivos analizados**: `src/util_bbdd/migrate/_compat/unsigned_ints.py` (borrado),
  `src/util_bbdd/migrate/_types/capabilities.py`, `tests/unit/migrate/types/test_capabilities.py`,
  `src/util_bbdd/migrate/_types/writers/{mariadb,oracle,postgresql,sqlserver}.py`, `.ai/CURRENT_STATE.md`.

## AUDIT_PLAN

- **Funcionales**: un import oculto del módulo; perder la cobertura de los enteros `UNSIGNED` hacia Oracle,
  PostgreSQL y SQL Server.
- **Técnicos**: que la prueba sustituta (D-2 b) no compruebe nada útil; que cambie la puerta G-1 a G-5.
- **Seguridad**: ninguno.

## AUDIT_CODE

| Aspecto | Resultado | Evidencia |
|---|---|---|
| Hace lo que dice el plan y nada más | ✅ Confirmado: módulo borrado, aserción sustituida (D-2 b), docstring y `CURRENT_STATE.md`. Sin entrada en el CHANGELOG (D-4 a) | `git show 452ae864` |
| Imports restantes | ✅ `grep -rn "unsigned_ints\|unsigned_target" src tests docs scripts`: solo el docstring de `capabilities.py:4` (y el nombre del fichero de pruebas `test_unsigned_ints.py`, que no lo importa) | ejecutado |
| Cobertura de `UNSIGNED` | ✅ La tienen los escritores: `_UNSIGNED_WIDER` en `writers/oracle.py:44`, `writers/postgresql.py:24`, `writers/sqlserver.py:39`; el escritor de MariaDB no lo tiene | grep |
| Prueba nueva | ✅ Pasa en los 5 motores. Comprueba que `unsigned_integers is not hasattr(writer, "_UNSIGNED_WIDER")` | `test_capabilities.py:111-121` |
| Puerta G-1 a G-5 | ✅ Igual: ningún fichero de la puerta ni de sus fixtures cambia (`git diff --name-only 822b2570 452ae864`); 422 passed (puerta + `types/`) sin `UTIL_BBDD_UPDATE_GATE` | ejecutado |
| Contratos públicos | ✅ Sin cambios: `_compat/__init__.py` no lo exportaba; la web no lo importa (grep del plan) | — |
| Capas | ✅ Sin cambios de paquetes de primer nivel | — |
| Tipado y lint | ✅ ruff sin incidencias; mypy 2.5.0 sin errores en `migrate/_types` | ejecutado |
| CI | ✅ Run `50937830537` (CI) y `50937830669` (Docs), **success** | `gh run list --branch develop` |

### Hallazgos (ninguno bloquea)

| # | Gravedad | Hallazgo | Dónde |
|---|---|---|---|
| N-1 | nit | El docstring sigue diciendo que `test_capabilities.py` «comprueba que cada valor coincide con esas constantes», y la lista ahora incluye un módulo retirado que ya no se compara | `src/util_bbdd/migrate/_types/capabilities.py:3-8` |
| N-2 | nit | La prueba nueva solo mira si existe el atributo `_UNSIGNED_WIDER`, no su contenido: si un escritor lo dejara vacío o le faltara un tamaño (p. ej. 4 bytes en PostgreSQL), seguiría en verde. Los tamaños concretos ya los fijan G-2 y `types/test_writers.py`, así que no hay pérdida de cobertura real | `tests/unit/migrate/types/test_capabilities.py:121` |

**Veredicto:** `APROBADO`

## VERSION

- Si se quieren corregir los *nits*: `refactor(migrate): docstring de capabilities y prueba de _UNSIGNED_WIDER por
  tamaños`.
- Prueba sugerida (opcional): que `set(_UNSIGNED_WIDER)` de PostgreSQL y SQL Server sea `{2, 4, 8}` y el de Oracle
  `{3, 8}`.
