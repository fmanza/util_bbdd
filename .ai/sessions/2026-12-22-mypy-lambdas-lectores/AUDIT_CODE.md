# AUDIT_CODE independiente — `b2cf4fe2 refactor(migrate): factoría de enteros en los lectores de SQL Server y PostgreSQL`

Auditoría de solo lectura (2026-12-22), según `.github/prompts/audit_code.prompt.md`. Sin cambios en el código.

## PLAN

- **Alcance**: el commit `b2cf4fe2` frente a `PLAN_AUDIT_PLAN.md` y `NOTAS.md` de esta sesión (D-1 a D-4, todas a).
- **Archivos analizados**: `src/util_bbdd/migrate/_types/readers/sqlserver.py`, `src/util_bbdd/migrate/_types/readers/postgresql.py`,
  `readers/mariadb.py` (precedente de `_integer`), `tests/unit/migrate/_gate.py` y `test_gate_*.py`,
  `tests/unit/migrate/types/`.

## AUDIT_PLAN

- **Funcionales**: que alguna regla de entero cambie su `byte_size` (cierre tardío de la variable del bucle).
- **Técnicos**: que la puerta G-1 a G-5 cambie; que el patrón siga fallando con algún mypy.
- **Seguridad**: ninguno (lectores de tipos puros, sin E/S).

## AUDIT_CODE

| Aspecto | Resultado | Evidencia |
|---|---|---|
| Hace lo que dice el plan y nada más | ✅ Confirmado. Dos ficheros de `src`, +8 −2: `_integer(size) -> _Rule` y la línea del `_RULES` que la usa. Sin cambios de nombres, reglas ni `__all__` | `git show b2cf4fe2 -- src` |
| Cierre tardío | ✅ No hay: `_integer(size)` crea un ámbito por llamada, así que cada nombre conserva su tamaño, igual que con `n=size` | `readers/sqlserver.py:30-31`, `readers/postgresql.py:22-23` |
| Igual que el precedente | ✅ Mismo nombre y patrón que `readers/mariadb.py:49` (allí la regla también lee `display_width`) | — |
| mypy | ✅ Sin errores con **2.5.0** (venv) y con **2.4.1** (`uvx --from mypy==2.4.1 … src/util_bbdd/migrate/_types/readers`) | ejecutado en esta auditoría |
| ruff | ✅ `ruff check src/util_bbdd/migrate tests/unit/migrate/types`: sin incidencias | ejecutado |
| Puerta de tipos G-1 a G-5 | ✅ Igual. `git diff --name-only 822b2570 452ae864` no toca `tests/unit/migrate/_gate.py`, `test_gate_*.py` ni `tests/fixtures/metadata_golden/`. `test_gate_ir.py`, `test_gate_probes.py`, `test_gate_type_choices.py`, `test_gate_map_rows.py` y `types/`: **422 passed** sin `UTIL_BBDD_UPDATE_GATE` | ejecutado sobre `develop` (`452ae864`) |
| Contratos públicos sync/async | ✅ Sin cambios: módulos privados (`_types/readers`) | — |
| Compatibilidad, rendimiento, seguridad | Sin impacto | — |
| Tipado | ✅ Sin `Any` nuevos ni `# type: ignore` | — |
| Tests | Suficientes: G-2 sondea `SMALLINT`/`INT`/`INTEGER`/`BIGINT` de los dos motores y G-5 las filas de los mapas | `_gate.py:232` y siguientes |
| CI | ✅ Los dos commits de la librería se subieron juntos: run `50937830537` (CI) y `50937830669` (Docs) de `452ae864`, **success** | `gh run list --branch develop` |

**Hallazgos**: ninguno.

**Veredicto:** `APROBADO`

## VERSION

- Sin cambios derivados.
- Prueba sugerida (opcional, no bloquea): ninguna adicional; la puerta ya fija el `byte_size` de cada nombre.
