# Notas de D-5 (cadenas de bits)

## Commits

| Commit | Qué |
|---|---|
| `ac328327` | PLAN + AUDIT_PLAN y la sonda `scripts/sonda_bits.py` |
| `9b3c5cd6` | `fix(migrate)` G-1: cadena de bits sin tipo nativo → texto, en v1 y v2; fixtures, dorados y foto de mapas |
| `602fc750` | `fix(dump)` G-2: `BIT(1)` de MariaDB como texto y paso de bits por columna destino; fidelidad de volcado |

## Decisiones aplicadas (D-1 a D-7, todas a)

- **D-1**: texto `'0'`/`'1'`.
  - `BIT(n > 1)` → `CHAR(n)` en SQL Server (desde MariaDB/MySQL y PostgreSQL) y en Oracle (desde MariaDB/MySQL).
  - `BIT VARYING(n)` → `VARCHAR(n)` en SQL Server y en MariaDB/MySQL.
  - Por encima del límite: `VARCHAR(MAX)` (SQL Server, 8000) o `LONGTEXT` (MariaDB/MySQL, según el `charset`), con
    el aviso de longitud de siempre.
- **D-2**: `BIT(1)` → SQL Server `BIT` sin aviso. En v1, cada transformer devuelve antes de añadir el aviso del mapa;
  en v2, `writers/sqlserver.write` devuelve `ColumnType("BIT")` antes de `with_message`.
- **D-3, D-4, D-5**: en `dump/_value_policies.py`:
  - `projection` lee también MariaDB `BIT(1)` como `LPAD(BIN(x), 1, '0')`;
  - `_bits_step` actúa solo con origen PostgreSQL o MariaDB/MySQL y columna origen `BIT`;
  - hacia un `Boolean`: `'0'`/`'1'` → `False`/`True`, y otro valor se deja;
  - hacia `Integer`/`Numeric`: la cadena de bits → `int(v, 2)`;
  - con otro destino no hay paso.
- **D-6**: `BIT(1)` hacia Oracle sin tocar: `NUMBER(1,0)` desde MariaDB y `CHAR(1)` desde PostgreSQL. Los dos volcados
  funcionan ya (`mdb-bit1-ora` en la fidelidad).
- **D-7**: dos commits de código, más este cierre.

## Fixtures

- Dorados de IR regenerados contra el banco (`UTIL_BBDD_UPDATE_GOLDEN=1`). Cambian solo las columnas `bt` (`BIT(3)`)
  y `vb` (`BIT VARYING(5)`) de MariaDB, MySQL y PostgreSQL: 8 líneas.
- Puerta regenerada con v2 (`UTIL_BBDD_UPDATE_GATE=1`). Revisión por caso con `gatediff.py`:
  - solo cambian columnas de bits (`RAW` → `CHAR`, `BIT` → `CHAR`, `VARBINARY` → `VARCHAR`/`LONGTEXT`);
  - hay un aviso menos en cada caso con `BIT(1)` → SQL Server.
- `migrate_type_maps.json`: las cinco entradas `BIT`/`BIT VARYING` de los mapas tocados.
- Pruebas que fijaban el comportamiento anterior, ajustadas:
  - `test_r0_ola1_limits.py` (`BIT VARYING` → SQL Server, el límite es 8000);
  - `test_transformer_{mariadb_to_oracle,postgresql_to_mariadb,postgresql_to_sqlserver}.py`;
  - dos pruebas de integración de `test_migrate_types_e2e.py`;
  - la de F-4, que sale de `test_fix_v1_tipos.py`: D-5 la sustituye antes de publicarse.

## Verificaciones

- ruff, ruff format y mypy completo (428 ficheros): limpios.
- `tests/unit/migrate`: 2692 passed; `tests/unit/dump`: 514 passed.
- Suite completa sin URLs de banco: 9189 passed, 854 skipped (`build/logs/d5_pytest.txt`).
- Banco: IR de `migrate`, tipos extremo a extremo, fidelidad de volcado, vistas y filtro de tablas. **144 passed con v2 y
  144 con v1.** Los 2 warnings son el `SAWarning` de `INTERVAL YEAR TO MONTH`, que ya existía.
- Fidelidad, sin G-2 (con `_value_policies.py` guardado en `git stash`): fallan los 5 casos de `BIT(1)`. Los de
  `BIT(n > 1)` y `BIT VARYING` pasan ya con el DDL de G-1, como preveía el plan.
- `zensical build --strict` sin incidencias (`build/logs/d5_zensical.txt`).

## AUDIT_CODE

- **Correcto**: v1 = v2 en todos los pares con bits (`bitplan.py` con los dos motores y la puerta). El paso de bits no
  toca el `BIT` de SQL Server como origen, que es booleano (prueba unitaria).
- **Contrato**:
  - sin cambios de firma, de `type_choices` ni de códigos de aviso;
  - cambia el DDL de cinco casos, todos con volcado imposible hasta ahora, y está documentado en el CHANGELOG y en la
    guía;
  - `BulkCrud` no cambia.
- **Sin hallazgos bloqueantes.** Pendiente de diseño (D-6): unificar `BIT(1)` hacia Oracle.
