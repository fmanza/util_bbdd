# Correcciones de tipos de v1 antes de R-4 (TY-11)

Tipo de commit: `fix(migrate)`. Corrige en v1 y v2 a la vez las incoherencias que R-3 reprodujo a propósito (D-5 de
R-3). Añade un fallo que apareció al revisarlas: la collation de algunas columnas hacia MariaDB/MySQL. Va en 9.3.0, con
entrada en `### Corregido` del CHANGELOG. La puerta sigue exigiendo v1 = v2: cada corrección cambia el transformer de
v1 y el escritor de v2 en el mismo commit y regenera las fixtures.

## PLAN

### Hechos comprobados (banco, 2026-12-21)

Se han medido con `scripts/sonda_collation.py` y `scripts/sonda_real.py`: tablas temporales en el banco, creadas y
borradas en la misma ejecución.

- **Collation.** Una columna con `CHARACTER SET` explícito y sin `COLLATE` **no hereda la collation de la tabla**:
  toma la collation por defecto de ese charset. Tabla `DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_spanish_ci`:
  - `a LONGTEXT` queda en `utf8mb4_spanish_ci`;
  - `b LONGTEXT CHARACTER SET utf8mb4` queda en `utf8mb4_uca1400_ai_ci` (MariaDB 11) y en `utf8mb4_0900_ai_ci`
    (MySQL 8).
- **`REAL` no llega del catálogo.** MariaDB y MySQL guardan `REAL` como `double` (`DATA_TYPE` y `COLUMN_TYPE`). Oracle
  lo guarda como `FLOAT` con `DATA_PRECISION=63`. Las reglas `REAL` de v1 solo actúan con IR construido a mano.
- `TINYBLOB` (MariaDB/MySQL) y `LONG` (Oracle) sí llegan con ese nombre.

### Correcciones

| ID | Par | Hoy (v1 = v2) | Corregido | Efecto real |
|---|---|---|---|---|
| F-1 | Oracle → MariaDB/MySQL | `CLOB` → `LONGTEXT CHARACTER SET {charset}`; `NVARCHAR2`/`NCHAR`/`NCLOB` → `… CHARACTER SET utf8mb4`. Las cuatro pierden la collation del planificador (comparaciones, orden, índices únicos). `LONG` → `LONGTEXT` sí la hereda | `CHARACTER SET` solo si el charset de la columna es distinto del de la tabla. Es el caso de un tipo nacional (siempre utf8mb4) con un `charset` del planificador que no es utf8mb4 (D-1, D-2) | Con el `charset` por defecto (utf8mb4) las cuatro heredan charset y collation. `CLOB` y `LONG` quedan iguales (`LONGTEXT`): desaparece la incoherencia de D-5 |
| F-2 | MariaDB/MySQL → Oracle | `TINYBLOB` → `BLOB`, frente a `TINYTEXT` → `VARCHAR2(255)` | `TINYBLOB` → `RAW(255)`, como hacia SQL Server (`VARBINARY(255)`) | Columna en línea en lugar de LOB. `BLOB` y `MEDIUMBLOB` siguen en `BLOB`: no caben en `RAW` ni con `EXTENDED` |
| F-3 | Oracle y MariaDB/MySQL → todos | `REAL` (8 bytes en los dos orígenes) → tipo de 4 bytes: `REAL` (PostgreSQL, SQL Server), `FLOAT` (MariaDB), `BINARY_FLOAT` (Oracle) | Tipo de 8 bytes: `DOUBLE PRECISION`, `FLOAT(53)`, `DOUBLE`, `BINARY_DOUBLE`, como `DOUBLE`/`FLOAT(63)` del mismo origen | Ninguno con IR del catálogo; solo coherencia de los mapas (D-3) |
| F-4 | PostgreSQL → MariaDB/MySQL | `BIT VARYING(n)` → `VARBINARY(ceil(n/8))` sin límite: con más de 524 256 bits el DDL no es válido (error 1074) | Por encima de 65 532 bytes, `LONGBLOB` con el aviso de binario de v1 («supera el máximo de MariaDB/MySQL») | DDL válido; los demás destinos ya comprobaban el límite |

### Qué se toca por corrección

- **v1**: el transformer y, si cambia el tipo por defecto, su mapa en `_compat/type_map_*`:
  - F-1: `oracle_to_mariadb.py`;
  - F-2: `mariadb_to_oracle.py` y `type_map_mariadb_to_oracle.py`;
  - F-3: los 6 mapas con `REAL` de Oracle o de MariaDB;
  - F-4: `postgresql_to_mariadb.py`.
- **v2**:
  - el escritor (`writers/mariadb.py`, `writers/oracle.py`; F-3 también `postgresql.py` y `sqlserver.py`);
  - el `target` del texto en `_messages_*.py`.
  Con F-2 y F-3 salen 6 entradas de `_BY_NAME`: `TINYBLOB` hacia Oracle y `REAL` en 5 escritores.
- **Fixtures**, regeneradas en v1 y comprobadas en v2:
  - `tests/fixtures/migrate_gate/` (`UTIL_BBDD_UPDATE_GATE=1`);
  - `tests/fixtures/migrate_type_maps.json` (foto de los mapas);
  - los dorados de IR contra el banco que cambien (`UTIL_BBDD_UPDATE_GOLDEN=1`).
  Cada diferencia de las fixtures se revisa: solo deben cambiar las columnas del par corregido.
- **Tests existentes** que fijan el comportamiento anterior: `test_r0_ola1_limits.py` y `test_r0_ola3_design.py`
  (`CHARACTER SET`), `test_sufficiency.py` y `test_writers.py`.
- **Sin cambios**: `type_choices` (ninguna clave ni alternativa depende de estos tipos; la fixture G-4 no cambia),
  códigos de aviso y textos de aviso. F-4 reutiliza el texto del binario que no cabe.

### Pruebas nuevas

| Prueba | Qué comprueba |
|---|---|
| Unitarias por corrección (v1 y v2) | F-1 con `charset` utf8mb4 y latin1: `CLOB`, `LONG`, `NVARCHAR2`, `NCHAR`, `NCLOB`. F-2 `TINYBLOB` con `MAX_STRING_SIZE` 4000 y 32767. F-3 `REAL` de los dos orígenes hacia los cuatro destinos. F-4 en 524 256 y 524 264 bits (65 532 y 65 533 bytes) |
| Integración F-1 (banco) | Oracle → MariaDB y → MySQL con `collation` distinta de la del servidor (`utf8mb4_spanish_ci`): la collation de las columnas `CLOB`/`NVARCHAR2`/`NCLOB` creadas es la de la tabla. Con `charset="latin1"`, las nacionales siguen en utf8mb4 |
| Integración F-2 (banco) | Volcado MariaDB `TINYBLOB` → Oracle `RAW(255)` valor a valor (`test_dump_type_fidelity.py`) |
| Puerta | v1 y v2 contra las fixtures regeneradas |

### Rutas afectadas

| Ruta | Cambio |
|---|---|
| `src/util_bbdd/migrate/transformers/{oracle_to_mariadb,mariadb_to_oracle,postgresql_to_mariadb}.py` | F-1, F-2, F-4 |
| `src/util_bbdd/migrate/_compat/type_map_*.py` | F-2, F-3 (tipo por defecto) |
| `src/util_bbdd/migrate/_types/writers/*.py` | Las cuatro correcciones en v2 |
| `tests/fixtures/migrate_gate/*.json`, `tests/fixtures/migrate_type_maps.json`, dorados de IR | Regenerados |
| `tests/unit/migrate/…`, `tests/integration/…` | Tests nuevos y ajustados |
| `CHANGELOG.md` | `### Corregido` de `[Unreleased]`; se reescribe la entrada C-14 (CLOB con `CHARACTER SET` del `charset`), que F-1 sustituye antes de publicarse |
| `docs/guides/ddl_migration_guide.md` | Collation de los tipos nacionales de Oracle hacia MariaDB/MySQL y `TINYBLOB` → `RAW(255)` |

### Riesgos de regresión

- **F-1 cambia el DDL de toda migración Oracle → MariaDB/MySQL con `CLOB` o tipos nacionales.** Con el `charset` por
  defecto, el tipo pierde ` CHARACTER SET utf8mb4`, que ya era el de la tabla. El charset no cambia; cambia la
  collation, que pasa a ser la elegida en el planificador. Es el arreglo, pero una comparación o un índice único
  puede comportarse distinto si alguien contaba con la collation por defecto del servidor. Se explica en el CHANGELOG.
- **F-2** cambia un LOB por `RAW(255)`: el volcado ya maneja `RAW` (es el tipo de `BINARY`/`VARBINARY`). La integración
  lo comprueba valor a valor.
- **Fixtures regeneradas**: el riesgo es aceptar sin revisar un cambio de más. Mitigación: se mira el diff de cada
  fixture y se anotan las columnas que cambian en las notas de la sesión.
- **v2**: la puerta en v2 contra las fixtures nuevas confirma que los dos caminos siguen iguales.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Cómo conservar la collation en Oracle → MariaDB/MySQL (F-1) | a) `CHARACTER SET` solo si el charset de la columna es distinto del de la tabla; si es el mismo, la columna lo hereda todo; b) mantener `CHARACTER SET` y añadir `COLLATE {collation}` del planificador cuando coincide el charset; c) no tocarlo y documentarlo | **a)**: es el DDL más simple, deja la collation en un solo sitio (la tabla) y `CLOB` = `LONG` sin regla aparte. b) da el mismo resultado con DDL más largo |
| D-2 | Tipo nacional con un `charset` del planificador que no es utf8mb4 (p. ej. latin1) | a) `CHARACTER SET utf8mb4` sin `COLLATE` (la collation por defecto de utf8mb4 en el servidor, como hoy) y documentado; b) deducir una collation utf8mb4 del sufijo de la del planificador (`latin1_spanish_ci` → `utf8mb4_spanish_ci`) | **a)**: la collation del planificador es de otro charset y no se puede aplicar; deducirla adivina nombres que no siempre existen |
| D-3 | `REAL` de Oracle y de MariaDB (F-3), que el catálogo nunca da | a) corregirlo: mapas coherentes y 5 reglas menos en `_BY_NAME`; b) dejarlo y documentar que no llega del catálogo | **a)**: coste bajo, sin efecto en migraciones reales, y quita casos especiales de v2 antes de R-4 |
| D-4 | Commits | a) uno por corrección (`fix(migrate): …`), cada uno con v1, v2, fixtures y tests, y la puerta verde; b) uno para todo | **a)**: cada `fix` se entiende y se revierte por separado, y el diff de fixtures de cada uno es pequeño |
| D-5 | `BIT(n > 1)` de MariaDB y PostgreSQL → SQL Server `BIT` pierde los bits (C-19 de R-0; hoy con aviso `WARNING`) | a) fuera de esta sesión: necesita convertir los valores en el volcado (`BINARY(ceil(n/8))` o texto), no solo el DDL; sesión propia; b) incluirlo | **a)**: no es una incoherencia de mapa sino una decisión de representación con efecto en `dump`; hoy está avisada |

C-15 (`int_display_width` solo desde Oracle) y C-4b (`number_fallback` por defecto `DOUBLE`) ya se decidieron en R-0 y
no se tocan.

### Verificaciones previstas (por commit)

- ruff, ruff format, mypy y la suite completa.
- La puerta en v1 y en v2 contra las fixtures regeneradas, con el diff de fixtures revisado.
- Integración contra el banco con v1 y con `UTIL_BBDD_TYPE_ENGINE=v2`:
  - dorados de IR y tipos extremo a extremo;
  - fidelidad de volcado;
  - la prueba nueva de collation (F-1).
- `zensical build --strict` tras el cambio de la guía.

### Cumplimiento

- **D-3 de la ola 16**: cada contradicción, su `fix:` con CHANGELOG; ninguna mezclada con el refactor.
- **`type_choices`**: no cambian claves, alternativas, códigos ni el orden de `proposals`.
- **API pública**: sin cambios de firma; cambia el DDL generado en los cuatro casos y se documenta como corrección.
- **SOLID**: cada corrección está en la regla del par (transformer o escritor), sin lógica nueva compartida, salvo el
  límite de `VARBINARY`, que ya existe en `_mariadb_limits.py` y en `TypeCapabilities`.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-5.
