# Notas de D-6 (`BIT(1)` hacia Oracle)

## Commits

| Commit | Qué |
|---|---|
| `6cf5341e` | PLAN + AUDIT_PLAN y 4 casos `d6-` en la sonda de D-5 |
| `02e330df` | `feat(migrate)`: elección `BIT(1)` hacia Oracle, `column_key(precision=)`, puerta, pruebas y documentación |

## Decisiones aplicadas (D-1 a D-4, todas a)

- **D-1**: los tipos por defecto no cambian. Desde MariaDB/MySQL, `NUMBER(1,0)`; desde PostgreSQL, `CHAR(1)`. Solo se
  añade la elección.
- **D-2**: las alternativas.

  | Origen | Por defecto | Alternativas |
  |---|---|---|
  | MariaDB/MySQL | `NUMBER(1,0)` | `BOOLEAN` (Oracle 23ai), `CHAR(1)` |
  | PostgreSQL | `CHAR(1)` | `NUMBER(1,0)`, `BOOLEAN` (Oracle 23ai) |

  El código es `TYPE_CHOICE_BOOLEAN`, como el de `TINYINT(1)`.
- **D-3**: `column_key` acepta `precision`; `BIT` con bits en `char_length` (PostgreSQL) o `precision` (MariaDB/MySQL)
  da `BIT(n)`. El `BIT` de SQL Server no tiene longitud y no da clave. `BIT VARYING` tampoco, porque su tipo base no es
  `BIT`.
- **D-4**: `feat(migrate)` en `### Added` de `[Unreleased]`.

## El volcado no cambia

`_bits_step` (D-5, G-2) convierte la cadena de bits según el tipo de la columna destino: `Boolean` → `True`/`False`,
numérico → `int(v, 2)`, texto → sin paso. Las 3 alternativas nuevas funcionan sin tocar `dump/`:

| Caso de fidelidad | Destino | Valor leído |
|---|---|---|
| `mdb-bit1-bool-ora` | `BOOLEAN` | `True` |
| `mdb-bit1-char1-ora` | `CHAR(1)` | `'1'` |
| `pg-bit1-char1-ora` | `CHAR(1)` (por defecto) | `'1'` |
| `pg-bit1-number-ora` | `NUMBER(1,0)` | `1` |
| `pg-bit1-bool-ora` | `BOOLEAN` con `B'0'` | `False` |

## Fixtures

Regenerados con v2 (`UTIL_BBDD_UPDATE_GATE=1`, `-k "not v1"`). Revisados con un diff semántico:

- `probes.json`: solo los casos `* > oracle` cambian. Cada resultado añade un aviso INFO `TYPE_CHOICE_AVAILABLE` en la
  columna `C040` (`BIT(1)`). El DDL no cambia.
- `type_choices.json` (G-4):
  - entra `BIT(1)` en `type_choices` de los 3 pares hacia Oracle;
  - `choice_for` de PostgreSQL `C040` deja de ser `null`;
  - hay 4 casos nuevos de `resolve_overrides` por par: `BOOLEAN`, `BOOLEAN` con la versión 22 (error
    `MIGRATE_TYPE_OVERRIDE_UNAVAILABLE`), `CHAR(1)` y `NUMBER(1,0)`.
- El caso «clave en minúsculas y con espacios» toma ahora `BIT(1)` en lugar de `DATETIME`/`BOOLEAN`. La puerta usa
  la primera elección del catálogo ordenado, y lo que comprueba (la normalización de la clave) no cambia.
- Los dorados de IR y `ir_plans.json` no cambian: el IR no cambia, solo el catálogo de elecciones.

## AUDIT_CODE

- `column_key` tiene dos llamadas (`planner.py` y `_column_overrides.py`), y las dos pasan `precision`.
- Las claves y las alternativas existentes no cambian; solo se añaden (regla de `type_choices`).
- `{"BIT(1)": …}` no cambia las columnas `BIT(n > 1)` (`test_type_override_does_not_reach_bit_n`).
- La web consume `type_choices` de forma genérica: no necesita cambios.
- Sin hallazgos.

## Verificación

- `ruff check`, `ruff format` y `mypy src tests/unit/test_protocol_conformance.py` (428 ficheros) sin incidencias.
- Suite completa: 9201 passed, 859 skipped (`build/logs/d6_pytest.txt`).
- Banco con v2 y con v1, 149 passed en cada motor:
  - `test_migrate_types_e2e.py` y `test_dump_type_fidelity.py`: 93 passed;
  - caracterización IR, filtro de tablas y vistas: 56 passed.
- La fidelidad tiene 20 casos de bits, 5 de ellos nuevos.
- `zensical build --strict` sin avisos (`build/logs/d6_zensical.txt`).
