# R-5 de TY-11: retirar el motor de tipos v1

Tipo de commit: `refactor(migrate)`. Se retiran el motor de tipos v1 y la variable `UTIL_BBDD_TYPE_ENGINE`. v1 son
los mapas `_compat/type_map_*` y la parte de tipos de cada transformer por par. Con v2 por defecto desde 9.3.0, v1 solo
sirve de respaldo, y cada corrección de tipos se hace dos veces (D-2 de R-4). El resultado de `MigrationPlanner` no
cambia: DDL, avisos, `type_choices()`, `value_adapters` y `MigrationPlan.fingerprint()` siguen siendo los mismos. Los
transformers por par siguen siendo públicos y, usados sin el planificador, dan el mismo resultado que hoy (D-2).

## PLAN

### Hechos comprobados (código, 2026-12-21)

| Hecho | Dónde | Consecuencia |
|---|---|---|
| El interruptor solo se lee en un sitio: `type_engine()` al crear el planificador, y `type_writer()` devuelve `None` con v1 | `migrate/_types/engine.py`; `planner.py:263` y `:677` | Quitar v1 en el planificador es pequeño |
| Los escritores de v2 no importan `_compat` ni `transformers` (solo los citan en docstrings); `test_readers.py:108` y `test_writers.py:387` lo comprueban | `migrate/_types/` | Los mapas se pueden borrar sin tocar v2 |
| Solo los 12 transformers por par importan los mapas (`resolve_*`) | `transformers/{oracle,mariadb,postgresql,sqlserver}_to_*.py` | Fuera de `migrate/` nadie usa los mapas |
| Los 12 transformers por par son **API pública** (`util_bbdd.migrate.__all__`). Sin planificador no tienen escritor y van por v1 (`_column_for` → `_transform_column`) | `migrate/__init__.py:175-230`; `_base_transformer.py:83-89`, `:296` | Sin v1, cada transformer necesita su propio escritor de v2 (D-2) |
| Los valores por defecto de los constructores no son los del planificador. Ejemplos: `OracleToPostgreSQLTransformer(number_fallback="DOUBLE PRECISION")`, `OracleToSQLServerTransformer(number_fallback="FLOAT")`, `PostgreSQLToMariaDBTransformer(numeric_fallback=None, charset="utf8mb4")` | `transformers/*_to_*.py` | El escritor propio toma las opciones del constructor y de `configure_oracle_text`, no las del planificador |
| `OracleTextMixin` (`_varchar2`, `_raw`, `_overflow`…) solo lo usa la parte de tipos de v1. `configure_oracle_text` lo llama también el planificador | `transformers/_oracle_strings.py`; `planner.py:680` | Sus métodos de tipo se van con v1; `configure_oracle_text` se queda para dar las opciones de Oracle al escritor propio |
| `_mariadb_limits` lo usan también `_mariadb_row_size` (9.3.0) y `_sqlserver_limits` y `_oracle_strings` solo v1 | `grep` de imports | Se borra lo que quede sin uso, no el módulo entero sin comprobarlo |
| `type_choices()` es catálogo propio, independiente de los mapas (G-4) | `_compat/type_choices.py` | No cambia; sigue en `_compat` (D-7) |
| Las pruebas de la puerta usan sondas y dorados propios, no los mapas: `PROBES` escritas a mano en `_gate.py` y fixtures en `tests/fixtures/migrate_gate/` | `tests/unit/migrate/_gate.py:235`, `:445` | La puerta sobrevive; solo pierde su ejecución con v1 |
| **Ninguna prueba recorre todas las entradas de los mapas con v1 y v2**: `test_type_maps_reference.py` solo fija su contenido y `test_sufficiency.py` planifica con v1 | `tests/unit/migrate/` | Antes de borrar los mapas hace falta un barrido final fila a fila (paso 2, D-3) |
| Pruebas que dependen de v1: 7 ficheros `test_type_map*.py` (unas 340 pruebas), `test_type_maps_reference.py` + `tests/fixtures/migrate_type_maps.json`, `test_fix_v1_tipos.py`, `types/test_sufficiency.py`, `test_compat_init.py` y 3 ficheros con el fixture `type_engine` (`test_gate_ir.py`, `test_gate_probes.py`, `types/test_engine.py`). Además, 5 ficheros llaman a `_transform_column` directamente | `tests/unit/migrate/` | Se borran o se adaptan (paso 5) |
| 13 ficheros `test_transformer*.py` (unas 370 pruebas) prueban los transformers sin planificador, hoy con v1 | `tests/unit/migrate/test_transformer*.py` | Se quedan **sin cambiar lo que esperan**: tras R-5 prueban el escritor propio de cada transformer, una red más |
| Velocidad: planificar los 20 dorados tarda lo mismo con v1 y con v2 (mediana 0,43–0,47 s en los dos, medido hoy). Los 417 s frente a 266 s del banco en R-4 no venían del motor | medición de esta sesión | Sin riesgo de rendimiento |
| Nada fuera de `src/` lee la variable: ni el CI, ni los scripts, ni la web | `grep` en `.github`, `scripts`, `tests/integration`, util_bbdd_web | La web no cambia |

### Pasos

| # | Qué | Dónde |
|---|---|---|
| 1 | **Escritor propio de cada transformer**, aún con v1 presente. Cada transformer por par declara `_SOURCE_ENGINE` y `_TARGET_ENGINE` y arma sus `WriterOptions` con sus opciones de constructor y de `configure_oracle_text`. `_column_for` usa el escritor del planificador o, sin él, el propio. MariaDB ↔ MySQL siguen copiando el tipo, fuera de TY-11 | `transformers/_base_transformer.py`, los 12 `*_to_*.py`, `_types/engine.py` |
| 2 | **Barrido final (condición para seguir)**, con un script de la sesión, no una prueba. Para cada entrada de los 12 mapas (claves y rangos, con atributos representativos), cada par y cada juego de opciones de la puerta, compara v1 con v2 en el planificador, y el transformer sin planificador en v1 con su escritor propio. Compara DDL, avisos (`code`, nivel, texto y `proposals`) y huella. También pasan los 13 `test_transformer*.py` con el escritor propio forzado. Si hay **una sola** diferencia, IMPLEMENT se detiene (D-6) | `.ai/sessions/2026-12-21-r5-retirar-v1/scripts/barrido_v1_v2.py`; log en `build/logs/r5_barrido.txt` |
| 3 | **Las entradas de los mapas pasan a la puerta** (D-3): G-5 nueva, `test_gate_map_rows.py`, con la lista de tipos origen de los mapas escrita en el test (no leída de ellos) y su resultado de v2 en `tests/fixtures/migrate_gate/map_rows.json`. Se regenera con `UTIL_BBDD_UPDATE_GATE=1`, como G-1 a G-4 | `tests/unit/migrate/` |
| 4 | **Retirar v1**: `type_engine()`, `ENV_VAR`, `SUPPORTED` y `TypeEngine`; `type_writer()` sin el argumento del motor; el aviso y la rama v1 del planificador; `_transform_column` de tipos y los imports `resolve_*` de los 12 transformers; `_compat/type_map_*.py` y `_type_mapping.py`, y sus exportaciones en `_compat/__init__.py`; los métodos de tipo de `OracleTextMixin` y lo que quede sin uso en `_sqlserver_limits` y `_mariadb_limits`. Si la variable está definida, se ignora con un `WARNING` (D-1) | `migrate/` |
| 5 | **Pruebas**: se borran `test_type_map*.py`, `test_type_maps_reference.py` con su fixture, `test_fix_v1_tipos.py` (sus casos ya están en las sondas) y `types/test_sufficiency.py` (D-4). La puerta y `test_engine.py` se quedan sin parametrizar por motor. `test_compat_init.py` se ajusta, y los 5 ficheros que llaman a `_transform_column` pasan a `transform()`. Pruebas nuevas: escritor propio con las opciones de cada constructor, y la variable ignorada con su aviso | `tests/unit/migrate/` |
| 6 | **Documentación**: `ddl_migration_guide.md` § 5.1 (variable retirada; para el DDL anterior a 9.3.0, fijar 9.2.1), `troubleshooting.md`, `docs/api/error_codes.md` regenerado con `scripts/gen_error_codes.py` (sale `MIGRATE_TYPE_ENGINE_INVALID`), CHANGELOG `[Unreleased]` § «Removed», `docs/roadmap.md` (R-5 hecho) y `.ai/CURRENT_STATE.md` | `docs/`, raíz |
| 7 | Comprobaciones y commit `refactor(migrate): retirar el motor de tipos v1 (R-5 de TY-11)` | — |

### Comprobaciones del commit

- ruff, ruff format, `mypy src tests/unit/test_protocol_conformance.py` y el mypy completo.
- `pytest` completo; los 13 `test_transformer*.py` pasan sin cambiar lo que esperan.
- La puerta G-1 a G-5 en verde **sin** `UTIL_BBDD_UPDATE_GATE`. G-1 a G-4 no cambian ninguna fixture.
- Banco: IR de `migrate`, tipos extremo a extremo, fidelidad de volcado, vistas y filtro de tablas, con `-rs`.
- `gen_arquitectura_capas.py` (no cambia ningún paquete de primer nivel), `gen_error_codes.py --check` y
  `zensical build --strict`.
- `grep` final: ni `UTIL_BBDD_TYPE_ENGINE` (salvo el aviso y la documentación) ni `type_map_` en `src/`.

### Riesgos de regresión

- **Un tipo real fuera de sondas, dorados y mapas**: sin v1 no hay respaldo. Lo mitigan la G-5 (todas las entradas de
  los mapas), las 370 pruebas de transformers y el banco. Si aparece, el respaldo pasa a ser fijar 9.3.0, que aún
  tiene `UTIL_BBDD_TYPE_ENGINE=v1`.
- **Transformers sin planificador con opciones mal traducidas** (`number_fallback="FLOAT"` frente a
  `"DOUBLE PRECISION"`): lo cubren el barrido del paso 2 y las pruebas de transformers, que ya fijan esas opciones.
- **Alguien con `UTIL_BBDD_TYPE_ENGINE=v1` en su entorno**: con D-1 a) sigue funcionando con v2 y un aviso, sin error.
- **Borrar algo de `_oracle_strings` o de los límites que use otro módulo**: se borra solo lo que `grep` y mypy confirman
  sin uso.

## AUDIT_PLAN

### Decisiones para el usuario

| # | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Qué hace la variable tras R-5 | a) se ignora con un `WARNING` en el log del planificador si está definida (con cualquier valor), una vez por instancia, durante una versión; b) se ignora en silencio; c) error si vale `v1` | **a)**: nadie se queda sin plan por tener la variable puesta, y el aviso explica que ya no hace nada. Desaparece el error `MIGRATE_TYPE_ENGINE_INVALID` |
| D-2 | Transformers por par usados sin el planificador | a) se construyen su escritor de v2 con sus opciones de constructor: mismo resultado, sin cambiar la API; b) exigen el planificador (cambio incompatible, MAJOR) | **a)**: son API pública y el barrido demuestra el mismo resultado |
| D-3 | Cobertura de las entradas de los mapas | a) congelarlas en una puerta G-5 antes de borrar los mapas; b) fiarse de sondas, dorados y pruebas de transformers | **a)**: es la única red que recorre todas las claves y rangos de los 12 mapas, y sin ella el borrado pierde cobertura |
| D-4 | `types/test_sufficiency.py`, que usa v1 como referencia | a) borrarla; b) reescribirla contra v2 | **a)**: comprobaba que el lector no perdía nada que v1 usara. Sin v1 no tiene referencia, y la G-5 cubre el mismo riesgo |
| D-5 | Versión | a) `[Unreleased]` en `develop`, publicada en 9.4.0 (MINOR) cuando lo pidas; b) release 9.4.0 en esta misma sesión | **a)**: como el resto; la variable estaba fuera de la API estable (D-3 de R-4) y no hace falta MAJOR. La web no cambia |
| D-6 | Si el barrido del paso 2 encuentra diferencias | a) parar, informar y corregir v2 en una sesión `fix` antes de seguir; b) aceptarlas y anotarlas en el CHANGELOG | **a)**: R-5 promete el mismo resultado |
| D-7 | `_compat/type_choices.py` y el resto de `_compat` (`identifier_rules`, `default_normalizer`…) | a) se quedan donde están; b) moverlos a otro paquete | **a)**: moverlos es otro refactor sin beneficio para R-5 |

### Cumplimiento

| Regla | Estado |
|---|---|
| Sin cambio de API pública: firmas de `MigrationPlanner`, transformers, `type_choices()` y emitters iguales | ✅ |
| SemVer: la variable estaba fuera de la API estable y anunciada en `### Deprecated` de 9.3.0 → MINOR | ✅ |
| Sin refactor fuera de alcance: no se mueve `_compat` (D-7) ni se reorganizan los transformers | ✅ |
| Logging en el planificador por `self.logger`, f-strings | ✅ |
| Tests deterministas sin BD externa; banco solo como comprobación opcional | ✅ |
| Documentación: guía, troubleshooting, códigos de error y CHANGELOG en el mismo commit | ✅ |
| `.txt` de logs en `build/logs/` | ✅ |
| Arquitectura: `metadata/` intacto; `migrate/_types` sigue sin importar `transformers` ni `_compat` | ✅ |

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-7. El borrado (pasos 4 y 5) solo empieza si el
barrido del paso 2 no encuentra ninguna diferencia.
