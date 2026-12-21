# Notas de IMPLEMENT — R-5 (retirar el motor de tipos v1)

## Aprobación

2026-12-21: el usuario aprueba D-1 a D-7 con la opción a) de `PLAN_AUDIT_PLAN.md` («Ignorarla con aviso» en D-1).

## Paso 1 — escritor propio de cada transformer (hecho, sin commit)

Sin cambio de resultado: `tests/unit/migrate` sigue en 2776 pruebas pasadas y 2 omitidas, igual que antes del cambio.
v1 sigue presente y `_column_for` no cambia: el escritor propio solo se usa si se fuerza.

- `transformers/_base_transformer.py`: `_SOURCE_ENGINE`/`_TARGET_ENGINE`, `_writer_options()` (con las opciones de
  `configure_oracle_text` en los de destino Oracle) y `_own_type_writer()`, cacheado por par y opciones (`_own_writer`).
- Los 12 transformers por par declaran sus motores y, los que tienen opciones de constructor, su `_writer_options`.
- `_types/writers/_options.py`: `numeric_fallback: str | None`. Con `None` (transformer de PostgreSQL usado sin
  planificador), los escritores de Oracle, MariaDB y SQL Server dan `NUMBER`/`DECIMAL`/`NUMERIC(38, escala o 10)`, como
  v1. El planificador pasa siempre un valor: su resultado no cambia.
- mypy: los 2 errores de `_types/readers/{sqlserver,postgresql}.py` («Cannot infer type of lambda») ya estaban en
  `develop` antes del cambio (comprobado con `git stash`).

## Paso 2 — barrido v1 = v2: **se detiene (D-6)**

Scripts en `scripts/`; log en `build/logs/r5_barrido.txt`.

- `barrido_v1_v2.py`: para cada tipo origen de los 12 mapas (145 tipos), compara v1 con v2. A: el planificador en los
  20 pares y los 11 juegos de opciones de la puerta, con el plan entero (sentencias, avisos completos, huella y, columna
  a columna, tipo, comentario y `omit`). B: los 12 transformers sin planificador frente a su escritor propio, en 47
  combinaciones de opciones. C: los 13 `test_transformer*.py` con el escritor propio forzado (`barrido_forzar.py`).
- `realismo.py`: qué atributos puede dar un extractor real para cada tipo, con los hechos de los dorados de IR
  (`atributos_dorados.py` los lista). Por ejemplo, las columnas de fecha y hora llevan siempre `fractional_precision`,
  el `TIMESTAMP` de Oracle además `scale` igual a la fracción, `SMALLMONEY` es siempre (10,4), el `FLOAT` de SQL Server
  es siempre 53 (`float(24)` llega como `REAL`) y `-1` solo es `MAX` de SQL Server. El barrido genera solo variantes
  reales; con `--todas` genera también las irreales.
- `clasificar_barrido.py --todas`: separa las diferencias con todas las variantes en irreales y reales
  (`build/logs/r5_barrido_clasificado.txt`).

### Resultado

| Parte | Casos | Diferencias |
|---|---|---|
| A — planificador, entradas reales | 220 (par × juego de opciones) | **0** |
| B — transformers sin planificador, entradas reales | 47 | **0** |
| C — `test_transformer*.py` con escritor propio | 375 pruebas | **2 fallan** |

Con todas las variantes, v1 y v2 difieren en unas 40 000 columnas × campo. Todas son entradas que ningún catálogo
produce, como `CHAR(-1)` de Oracle, un `TIMESTAMP` sin fracción, `SMALLMONEY` sin su precisión o un `TINYTEXT` de
longitud 10. En varias, v1 daba DDL inválido (`VARCHAR(-1)`).

### La diferencia real

Las dos pruebas que fallan construyen a mano un `TIMESTAMP` de Oracle con `scale=3` y **sin** `fractional_precision`:

- `test_transformer_postgresql.py::TestColumnTypeMapping::test_timestamp_maps_to_timestamp_with_precision`:
  v1 da `TIMESTAMP(3)` y el escritor propio, `TIMESTAMP(6)`.
- `test_transformer_sqlserver.py::TestColumnTypeMapping::test_timestamp_maps_to_datetime2_with_precision`: lo mismo
  hacia SQL Server (`DATETIME2`).

v1 toma la fracción de `scale`; v2 la toma de `fractional_precision` (y `_apply_fractions`, también). Desde el
planificador no pasa nunca, porque el extractor rellena siempre las dos. Pasa con un transformer público usado sin
planificador sobre IR construido a mano con la convención anterior a la fracción. D-2 promete para ese uso el mismo
resultado que hoy.

### Corrección posible (pendiente de decisión, D-6 a)

En el lector de v2 de Oracle, si un `TIMESTAMP` no trae `fractional_precision`, tomarla de `scale`. Un extractor real
siempre la trae, así que el planificador no cambia. Va en una sesión `fix(migrate)` antes de seguir con R-5. Tras
ella hay que repetir el barrido, que debe dar 0 en A, B y C.

## Fix (D-6 a): fracción del `TIMESTAMP` de Oracle en el lector de v2

Aprobado por el usuario el 2026-12-21. El cambio está en `_types/readers/oracle.py`: la fracción es la de
`fractional_precision`; sin ella, la de `scale`; sin ninguna de las dos, queda sin declarar, aunque `source_type` lleve
`(n)`, como en v1.

- `timestamp_a_mano.py` lo comprueba con IR construido a mano: `TIMESTAMP`, `(6)` y `(9)`, con y sin zona horaria, y
  `scale` vacía, 0, 3, 6 o 9. Hacia MariaDB, PostgreSQL y SQL Server da 0 diferencias. Con «`scale`, y si no, la
  `(n)` del nombre» quedaba una: v1 da `DATETIME2(7)` para `TIMESTAMP(6)` sin `scale`, y v2, `DATETIME2(6)`.
- Prueba nueva: `tests/unit/migrate/types/test_readers.py::test_oracle_timestamp_fraction` (6 casos).
- El planificador no cambia, porque el extractor rellena siempre la fracción: la puerta (G-1 a G-4) pasa sin tocar las
  fixtures.
- Sin entrada en el CHANGELOG: en 9.3.0 el lector de v2 solo se usa desde el planificador, así que nada visible
  cambia.
- `tests/unit/migrate`: 2782 pruebas pasadas y 2 omitidas (las 2776 de antes más las 6 nuevas).

### Barrido repetido tras el fix: limpio

| Parte | Casos | Diferencias |
|---|---|---|
| A — planificador, entradas reales | 220 | 0 |
| B — transformers sin planificador | 47 | 0 |
| C — `test_transformer*.py` con escritor propio | 375 pruebas | 0 (todas pasan) |

El fix tiene su propio commit: `25833656 fix(migrate): fracción del TIMESTAMP de Oracle en IR sin fractional_precision`.

## Paso 3: puerta G-5 (D-3)

- `tests/unit/migrate/_map_rows.py` guarda los 145 tipos origen de los 12 mapas, escritos a mano (`MAP_TYPES`). Para
  cada uno usa las variantes reales que permite `irreal()`, con las reglas de `scripts/realismo.py`.
- `test_gate_map_rows.py` fija en `tests/fixtures/migrate_gate/map_rows.json` lo que da cada columna en cada par (20
  pares, opciones por defecto): tipo, comentario, `omit`, avisos completos y la huella del plan. Se generó con v2 y,
  antes de retirar v1, pasó también con v1 (que solo comprobaba, sin regenerar).
- `test_every_map_type_has_a_real_variant` comprueba que ningún tipo de los mapas se queda sin columnas.

## Paso 4: retirar v1

- `_types/engine.py`: sin `type_engine()`, `TypeEngine` ni `SUPPORTED`, y `type_writer(source, target, options)`.
  `ENV_VAR` se queda solo para el aviso.
- `planner.py`: si `UTIL_BBDD_TYPE_ENGINE` tiene algún valor, avisa una vez por planificador con un `WARNING`
  («… se ignora: el motor de tipos v1 se retiró en 9.4.0 …») y sigue con v2 (D-1).
- `_base_transformer.py`: `_column_for` usa el escritor del planificador o, si no hay, el propio. Solo MariaDB ↔ MySQL,
  que no tienen escritor, usan su `_transform_column`. Se quitan `_add_mapping_warning`, `_numeric_without_precision`,
  `_type_base`, `_source_label` y `_TYPE_BASE`.
- 12 transformers: se quitan `_transform_column` y sus métodos y constantes de tipo, todo lo que no usa nadie más; lo
  hace `scripts/quitar_v1_transformers.py` en un solo paso. A mano, se quitan `_with_int_width` (Oracle→MariaDB) y
  `_too_long` (PostgreSQL→SQL Server): el script los daba por usados porque los escritores tienen funciones con el
  mismo nombre. Se actualiza la cabecera de cada módulo.
- `_compat`: se borran los 12 `type_map_*.py` y `_type_mapping.py`; `__init__` solo exporta las reglas de
  identificadores.
- `_oracle_strings.py`: se quitan `varchar2_char` y los métodos de tipo de `OracleTextMixin`. Queda
  `configure_oracle_text` con sus dos atributos, que el escritor propio lee.
- `_sqlserver_limits.py` y `_mariadb_limits.py`: se quitan `too_long`, `mark_max`, `text_type` y `binary_type`. Las
  constantes se quedan porque las usan `_mariadb_row_size`, `bulk` y `test_capabilities.py`.
- `_compat/unsigned_ints.py` ya no tenía uso en `src` antes de R-5; se deja porque `test_capabilities.py` lo usa como
  referencia. Si sobra, es para otra sesión.

## Paso 5: pruebas

- **Borradas**:
  - los 7 `test_type_map*.py`;
  - `test_type_maps_reference.py`, con `tests/fixtures/migrate_type_maps.json`;
  - `test_fix_v1_tipos.py`;
  - `types/test_sufficiency.py` (D-4);
  - `tests/unit/migrate/conftest.py`, que solo tenía el fixture `type_engine`.
- **Adaptadas**:
  - Puerta (`_gate.py`, G-1 a G-3): sin parametrizar por motor.
  - `test_cadenas_de_bits.py`: el `_both` propio compara el escritor propio con el del planificador.
  - `types/test_engine.py`: la variable se ignora y avisa con cualquier valor; sin ella, no hay aviso; MariaDB ↔ MySQL
    copian el tipo.
  - `test_number_integer_types.py` y `test_exact_numeric_fallbacks.py`: pasan por los transformers, no por
    `resolve_number_type*`.
  - `test_unsigned_ints.py`: llama a `_column_for`.
  - `test_r0_ola2_warnings.py`: una prueba de extremo a extremo en lugar de las dos de `_add_mapping_warning`.
  - `test_compat_init.py`: ahora comprueba que los mapas ya no existen.
  - `test_warning_codes.py`: mira también los auxiliares de los escritores (`type_warning`, `_length_warning`), que
    son ahora los únicos que usan `COLUMN_OMITTED` y `ORACLE_LENGTH_EXCEEDED`.
- **Fuera del PLAN**: `types/test_writers.py::test_writer_matches_v1` pasa a
  `test_own_writer_matches_the_planner_writer`. Compara el escritor propio, con las opciones del constructor, con el
  del planificador; es la prueba de D-2 que pedía el PLAN. Da 0 diferencias en sus 62 combinaciones.

## Paso 6: documentación

- `CHANGELOG.md` `[Unreleased]`:
  - «Migración»;
  - «Removed», que nombra `MIGRATE_TYPE_ENGINE_INVALID`;
  - «Changed»: transformers sin planificador;
  - «Fixed»: el `TIMESTAMP` del fix.
- `docs/api/error_codes.md`: regenerada con `scripts/gen_error_codes.py` (pierde la fila del código).
- `ddl_migration_guide.md`:
  - la § 5.1 pasa a «Motor de tipos» (el ancla cambia a `#51-motor-de-tipos`);
  - en la tabla de problemas se sustituyen 2 filas.
- `troubleshooting.md`: la fila y el ancla.
- `docs/roadmap.md` y `.ai/architecture.md`.
- **Para VERSION**:
  - el pie de figura de `docs/architecture.md` (428 ficheros en 9.3.0; ahora 415);
  - `.ai/CURRENT_STATE.md` y `.ai/HANDOFF.md`;
  - la versión 9.4.0 en `pyproject.toml`.

## Paso 7: comprobaciones

- `ruff check` y `ruff format --check src tests`: OK.
- `mypy src tests/unit/test_protocol_conformance.py`: solo los 2 errores de antes, en `readers/{sqlserver,postgresql}.py`.
- `gen_arquitectura_capas.py`: pasa. El SVG solo cambiaba el fin de línea y se descartó.
- `zensical build --strict`: sin incidencias.
- `pytest` completo: 8863 pruebas pasadas y 868 omitidas. Las fixtures de la puerta no cambian; solo se añade
  `map_rows.json` y se borra `migrate_type_maps.json`.
- En la web solo hay menciones históricas en sus notas (`UTIL_BBDD_GAPS.md` G59 y una sesión de 2026-11): no hay que
  cambiar nada al fijar 9.4.0.

## Estado

IMPLEMENT terminado, en el árbol de trabajo y sin commit (salvo el del fix). Siguiente: AUDIT_CODE y, cuando el
usuario lo pida, commit y VERSION 9.4.0.

## AUDIT_CODE (2026-12-22)

**Veredicto: APROBADO CON CONDICIONES**: no hay errores, solo dos detalles que conviene arreglar antes del commit.

Lo que se revisó y por qué pasa:

- **Comportamiento.** El planificador da el mismo DDL, los mismos avisos y la misma huella: las fixtures de G-1 a G-4
  no cambian. Las de G-5 se generaron con v2 y v1 dio lo mismo. Los transformers sin planificador dan lo mismo que v1:
  parte B del barrido y los 13 `test_transformer*.py`, que ahora usan el escritor propio por defecto.
- **D-1.** Si `UTIL_BBDD_TYPE_ENGINE` tiene algún valor, aviso `WARNING` una vez por planificador. Sin ella, o vacía,
  nada. Ningún valor lanza error.
- **D-2.** El escritor propio se crea una vez por par y opciones (`functools.cache`; `WriterOptions` es inmutable).
  Cada transformer con opciones las pasa en `_writer_options()`. El diferencial de `test_writers.py` varía los
  fallbacks, `charset`, `int_display_width` y las dos opciones de Oracle: si una opción no llegara al escritor, fallaría.
- **MariaDB ↔ MySQL** no tienen motores (`_SOURCE_ENGINE` es `None`) y siguen copiando el tipo con su
  `_transform_column` (prueba en `test_engine.py`).
- **API.** Solo cambian módulos privados (`_types.engine`, `_compat`, `transformers._*`). El código de error se retira
  sin MAJOR, porque la variable estaba fuera de la API estable y lo dice el CHANGELOG. 9.4.0 es MINOR (D-5).
- **Referencias.** En `src`, `tests`, `scripts`, `docs` y `.github` no queda ninguna a lo borrado, salvo los textos
  históricos (cabeceras de los escritores y `_messages_*`, que cuentan de dónde salieron) y las dos de abajo. La web
  solo nombra los mapas en notas antiguas.
- **Herramientas.** ruff, mypy (solo los 2 errores de antes), `pytest` completo, `zensical build --strict` y el
  diagrama de capas: todos pasan.

Hallazgos:

| # | Severidad | Dónde | Qué | Arreglo |
|---|---|---|---|---|
| A-1 | Menor | `tests/unit/migrate/_gate.py:413-416` | El comentario de `TWINS` dice que las gemelas «dan fuerza» a `test_sufficiency.py`, ya borrada | Decir que las usa `types/test_readers.py` (instantánea `canonical.json`) y que hasta R-5 servían a la prueba de suficiencia |
| A-2 | Menor | `tests/unit/migrate/test_gate_map_rows.py` (docstring) | Dice «opciones por defecto», pero hacia MariaDB/MySQL usa `mariadb_row_size="warn"`: con `"fit"`, una tabla de muchas columnas cambiaría tipos de unas por el tamaño de fila de las otras | Decirlo en el docstring |

Para VERSION (sin cambios): el pie de figura de `docs/architecture.md` (415 ficheros), `.ai/CURRENT_STATE.md`,
`.ai/HANDOFF.md` (fila de R-5) y 9.4.0 en `pyproject.toml`. `tests/fixtures/migrate_gate/map_rows.json` pesa unos 2 MB
(`probes.json`, 1 MB): se acepta, porque es la única referencia que queda de los mapas.

A-1 y A-2 corregidos el 2026-12-22, antes del commit de R-5 (`tests/unit/migrate`: 2364 pruebas pasan).
