# Notas: retirar `migrate/_compat/unsigned_ints.py`

## Decisiones aplicadas (aprobadas el 2026-12-22 «con las recomendaciones»)

- **D-1 a)**: módulo retirado.
- **D-2 b)**: `test_unsigned_integers` ya no mira `_WIDER`. Ahora comprueba contra el código vivo: los escritores de los
  destinos sin enteros sin signo (Oracle, PostgreSQL, SQL Server) tienen `_UNSIGNED_WIDER`, y MariaDB/MySQL no.
- **D-3 a)**: las demás constantes de v1 que compara `test_capabilities.py` quedan para una revisión `/tech-debt`
  aparte.
- **D-4 a)**: sin entrada en el CHANGELOG (módulo privado).
- **D-5 a)**: en `develop`, sin versión propia.

## IMPLEMENT

| Fichero | Cambio |
|---|---|
| `src/util_bbdd/migrate/_compat/unsigned_ints.py` | Borrado (`git rm`) |
| `tests/unit/migrate/types/test_capabilities.py` | Sin import de `unsigned_ints`; importa los 4 escritores y la aserción nueva (D-2) |
| `src/util_bbdd/migrate/_types/capabilities.py` | Docstring: `unsigned_ints.py` retirado tras R-5, los escritores llevan su `_UNSIGNED_WIDER` |
| `.ai/CURRENT_STATE.md` | «Tras v9.4.0»: los dos pendientes de la librería hechos; quedan los 4 y 5 de la web |

| Comprobación | Resultado | Log |
|---|---|---|
| `ruff check` y `ruff format --check` (`src`, `tests`) | sin incidencias (tras ordenar los imports con `--fix`) | — |
| `mypy src tests/unit/test_protocol_conformance.py` (mypy 2.5.0) | sin errores | — |
| `grep -rn "unsigned_ints\|unsigned_target" src tests docs scripts` | solo el docstring de `capabilities.py` | — |
| `test_capabilities.py`, `test_unsigned_ints.py` y puerta G-1 a G-5, sin `UTIL_BBDD_UPDATE_GATE` | 96 passed | — |
| `scripts/gen_arquitectura_capas.py --edges` | sin error (no cambia ningún paquete de primer nivel) | — |
| `pytest` completo | 8863 passed, 868 skipped (177,3 s) | `build/logs/pytest_unsigned_ints.txt` |

## Directriz para futuras IAs

- **[migrate/_compat]**: tras R-5 quedan `identifier_rules`, `type_choices`, `default_normalizer` y `sql_view_header`,
  todos en uso. Los tipos mayores para `UNSIGNED` están solo en los escritores (`_UNSIGNED_WIDER` de
  `_types/writers/{oracle,postgresql,sqlserver}.py`).
