# R-4 de TY-11: motor de tipos v2 por defecto

Tipo de commit: `refactor(migrate)`. `MigrationPlanner` decide el tipo de cada columna con v2 (lector del origen y
escritor del destino) salvo que `UTIL_BBDD_TYPE_ENGINE=v1` pida lo contrario. v1 (mapas `_compat/type_map_*` y un
transformer por par) se mantiene una versión como respaldo y R-5 lo retira. La puerta exige v1 = v2, así que el
resultado no cambia: el DDL, los avisos, `type_choices`, `value_adapters` y `MigrationPlan.fingerprint()` son los mismos.
Va en 9.3.0.

## PLAN

### Hechos comprobados (código, 2026-12-21)

- **Qué decide el motor.** El interruptor solo afecta a `_column_for` de `_base_transformer.py`. Con escritor llama a
  `TypeWriter.column_type`; sin escritor, a `_transform_column` del par. Los 12 transformers usan los mapas solo dentro
  de `_transform_column` y sus ayudantes. Fuera de `migrate/transformers/` y `migrate/_compat/` nada importa un mapa:
  vistas, rutinas, `type_choices`, `value_adapters`, `dump` y la web no dependen del motor.
- **Qué queda en v1 aunque se pida v2.** MariaDB ↔ MySQL (`type_writer` devuelve `None`: copian el tipo completo, fuera
  de TY-11). Con R-4 sigue igual.
- **Puerta.** G-1 a G-3 se ejecutan en v1 y en v2 (fixture `type_engine`) contra las mismas fixtures:
  - dorados de IR;
  - sondas por motor origen y juego de opciones;
  - avisos completos y huella.

  G-4 (`type_choices`) no pasa por el motor. Hoy solo v1 regenera las fixtures (`_gate.check`: `UTIL_BBDD_UPDATE_GATE=1`
  y `type_engine() == "v1"`).
- **Banco.** Con `UTIL_BBDD_TYPE_ENGINE=v2` ya pasaban `test_migrate_ir_types.py`, `test_migrate_types_e2e.py` y
  `test_dump_type_fidelity.py` (82 passed tras F-4). **No** se habían ejecutado con v2 (resultado más abajo):
  - `test_migrate_views_e2e.py`;
  - `test_migrate_table_filter_e2e.py`;
  - `test_migrate_oracle_extended_e2e.py`.

  También usan `MigrationPlanner`.
- **Interruptor.** `_types/engine.py`:
  - `type_engine()` lee la variable al crear el planificador;
  - un valor no válido lanza `ValueError`, que `test_error_codes.py` admite como excepción privada;
  - el valor por defecto es `"v1"` (vacía o ausente).
- **Documentación.** El interruptor solo aparece en docstrings y en sesiones. `.ai/architecture.md` describe
  `_compat/` como «12 mapas de tipos».

### Cambios

| # | Qué | Dónde |
|---|---|---|
| 1 | Sin la variable, o vacía, `type_engine()` devuelve `"v2"`; `v1` y `v2` siguen siendo válidos | `migrate/_types/engine.py` |
| 2 | Valor no válido: `InvalidArgumentError` (sigue siendo `ValueError`) con `code="MIGRATE_TYPE_ENGINE_INVALID"` y `params={"value", "supported"}` (D-4) | `engine.py`, `test_error_codes.py` (sale la excepción privada), `docs/api/error_codes.md` (`scripts/gen_error_codes.py`) |
| 3 | Con `v1` explícito, un `WARNING` en el log del planificador, una vez por instancia: v1 es el respaldo y R-5 lo retira (D-5) | `planner.py` |
| 4 | La puerta se regenera con v2, el motor por defecto, y v1 se compara contra ella (D-1) | `tests/unit/migrate/_gate.py`, docstrings de `conftest.py` |
| 5 | Tests del interruptor: valor por defecto, código de error y aviso de v1 | `tests/unit/migrate/types/test_engine.py` |
| 6 | Docstrings y comentarios que dicen «privado», «v1 por defecto» o «R-4 cambiará» | `engine.py`, `_types/__init__.py`, `planner.py`, `_base_transformer.py` |
| 7 | Documentación del respaldo (D-3): sección «Motor de tipos» con qué es v2, cómo volver a v1 y cuándo se retira | `docs/guides/ddl_migration_guide.md`, `docs/guides/troubleshooting.md` (un plan distinto tras 9.3.0: comparar con `v1` e informar) |
| 8 | CHANGELOG: `### Changed` de `[Unreleased]`, «motor de tipos v2 por defecto; mismo resultado; respaldo `UTIL_BBDD_TYPE_ENGINE=v1` hasta la versión siguiente», y el código de error nuevo | `CHANGELOG.md` |
| 9 | Arquitectura de contexto: `_types/` como motor de tipos y `_compat/type_map_*` como respaldo v1 | `.ai/architecture.md` |

Sin cambios:

- firmas públicas;
- `type_choices` (claves, alternativas, códigos de aviso y orden de `proposals`);
- fixtures (siguen iguales; solo cambia quién las regenera);
- paquetes de primer nivel (no hace falta `gen_arquitectura_capas.py`);
- la web (ADR-006: fija versiones publicadas, y con 9.3.0 el resultado es el mismo).

### Verificaciones antes de cambiar el valor por defecto (hechas al escribir el plan)

Las tres pruebas de banco que aún no habían pasado en v2 se han ejecutado con `UTIL_BBDD_TYPE_ENGINE=v2` y con `v1`:

- `test_migrate_views_e2e.py` y `test_migrate_table_filter_e2e.py`: **51 passed** con v2 (219 s) y 51 passed con v1
  (206 s).
- `test_migrate_oracle_extended_e2e.py`: **no verificado**. El contenedor `EXTENDED` ya no existe, y levantarlo exige
  `UTIL_BBDD_BENCH_PASSWORD` y la conversión irreversible a `MAX_STRING_SIZE=EXTENDED`. La prueba falla igual con v1 y
  con v2 (conexión rechazada). La puerta cubre el caso con sondas `oracle_max_string_size=32767` (D-7).

### Verificaciones del commit

- ruff, ruff format, mypy completo y la suite completa.
- La puerta en v1 y en v2. Después de cambiar a «v2 regenera», una regeneración no debe cambiar ninguna fixture.
- Banco, con el valor por defecto (v2) y con `UTIL_BBDD_TYPE_ENGINE=v1`:
  - todas las pruebas de integración de `migrate`;
  - `test_dump_type_fidelity.py`.
- `zensical build --strict` y `scripts/gen_error_codes.py` sin diferencias pendientes.

### Riesgos de regresión

- **Una diferencia que la puerta no cubre.** Sería un tipo que solo da el catálogo real y que no está en los dorados ni
  en las sondas. Mitigación: el banco en v2 sobre todas las pruebas de `migrate`, incluidas las tres que faltan, y el
  respaldo `v1` documentado para el usuario.
- **Huella de planes guardados.** La puerta compara `fingerprint()` en v1 y v2, así que un plan guardado con 9.2.x
  tiene la misma huella en 9.3.0.
- **Aviso de v1 ruidoso.** Sale una vez por planificador y solo si alguien elige `v1` a mano; sin la variable no hay
  aviso.
- **Tests que dependían del valor por defecto.** Solo `test_engine.py` lo fija; el resto de `tests/unit/migrate` pasará
  a ejecutarse en v2. La suite completa lo comprueba.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Qué motor regenera la puerta | a) el motor por defecto (v2), con v1 comparado contra ella; b) seguir regenerando con v1 | **a)**: v2 pasa a ser la referencia, y R-5 no tendrá que cambiar la puerta, solo quitar la ejecución en v1 |
| D-2 | Correcciones de tipos entre R-4 y R-5 | a) v1 = v2 estricto: cada `fix` toca los dos caminos, como F-1 a F-4; b) solo v2, con una lista de divergencias aceptadas en `_gate.py` | **a)** si R-5 va en la versión siguiente a 9.3.0: el respaldo tiene que dar lo mismo que v2 para que sirva para comparar. b) solo si R-5 se aplaza |
| D-3 | Visibilidad de `UTIL_BBDD_TYPE_ENGINE` | a) documentada como respaldo **temporal**: fuera de la API estable de SemVer, se retira en R-5 sin MAJOR; b) sin documentar; c) parámetro de `MigrationPlanner` | **a)**: el usuario necesita saber cómo volver atrás si un plan cambia, y un parámetro sería API que habría que retirar con MAJOR |
| D-4 | Valor no válido de la variable | a) `InvalidArgumentError` con `code="MIGRATE_TYPE_ENGINE_INVALID"`, que sigue siendo `ValueError`; b) dejar el `ValueError` privado | **a)**: al documentarla, su error sigue la norma de códigos de 6.0.0, y un `except ValueError` existente sigue funcionando |
| D-5 | Aviso al elegir `v1` | a) `WARNING` en el log, una vez por planificador; b) `DeprecationWarning` (Python lo oculta por defecto fuera de `__main__`); c) nada | **a)**: la librería avisa por log (sin `warnings.warn` en `src/`), y el aviso solo sale si alguien lo pide |
| D-6 | Cuándo va R-5 (retirar v1) | a) en la versión siguiente a 9.3.0, en sesión propia; b) sin fecha (la ola 16 lo permite si v1 no estorba) | **a)**: con D-2 a), cada `fix` hasta R-5 cuesta el doble; b) obliga a revisar D-2 |
| D-7 | Prueba de banco de Oracle `EXTENDED` con v2 | a) aceptar R-4 con la puerta (sondas con `oracle_max_string_size=32767` iguales en v1 y v2) y anotarla como pendiente para antes de publicar 9.3.0; b) volver a crear el contenedor `EXTENDED` ahora (contraseña del banco, conversión de unos minutos) | **a)**: el DDL de ese caso ya está en la puerta; la prueba de banco añade la inserción de datos largos, que no depende del motor de tipos |

### Cumplimiento

- **Puerta de la ola 16 (R-3 y R-4)**: DDL, avisos, `type_choices`, `value_adapters` y huella iguales en v1 y v2;
  fidelidad de volcado en verde con los dos motores.
- **`type_choices`**: no cambian claves, alternativas, códigos ni el orden de `proposals`.
- **API pública**: sin cambios de firma. Hay un código de error nuevo y una variable de entorno documentada como
  temporal.
- **ADR-006 (web)**: sin cambios en util_bbdd_web; la web lo recibe al fijar 9.3.0.
- **SOLID**: el interruptor sigue en un solo punto (`type_engine()`), y el planificador solo decide qué camino usa.
- **Commits**: uno, `refactor(migrate): motor de tipos v2 por defecto (R-4 de TY-11)`, y otro `docs(ai)` con las notas
  y el cierre de la sesión.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-7. Vistas y filtro de tablas ya pasan en v2 contra el banco.
