# Retirar `migrate/_compat/unsigned_ints.py` — PLAN + AUDIT_PLAN

Sesión `2026-12-22-retirar-unsigned-ints` (librería, `refactor`). Origen: pendiente 2 tras 9.4.0
(`.ai/CURRENT_STATE.md`, «Tras v9.4.0»). Esta sesión se detiene tras AUDIT_PLAN.

## PLAN

### Hechos comprobados (grep y código, 2026-12-22, `develop` en `822b2570`)

| Hecho | Dónde | Consecuencia |
|---|---|---|
| La ruta real es `src/util_bbdd/migrate/_compat/unsigned_ints.py` (22 líneas): `_WIDER` (destino → tipo base de MariaDB → tipo mayor) y `unsigned_target()` | el módulo | — |
| **Ningún módulo de `src` lo importa.** La única mención en `src` es el docstring de `migrate/_types/capabilities.py:4`, que lo cita como una de las fuentes de las que salió `TypeCapabilities` en R-1 | `grep -rn unsigned_ints src` | Sin uso en producción desde R-5 (su consumidor era la parte de tipos v1 de los transformers MariaDB → *) |
| `_compat/__init__.py` no lo exporta (solo `identifier_rules`) | `migrate/_compat/__init__.py` | Es privado: no es API pública. Retirarlo no es un cambio incompatible |
| **Único uso en pruebas**: `tests/unit/migrate/types/test_capabilities.py:13` (import) y `:108`, `assert set(unsigned_ints._WIDER) == {"oracle", "postgresql", "sqlserver"}` dentro de `test_unsigned_integers`. Esa prueba compara `TypeCapabilities.unsigned_integers` con la constante de v1 de la que salió | `grep -rn unsigned_ints tests` | Hay que quitar esa aserción (la otra de la misma prueba se queda) |
| Ni `docs/`, ni `scripts/`, ni `CHANGELOG.md` lo citan. Sí `.ai/CURRENT_STATE.md` (como pendiente) y `src/util_bbdd.egg-info/SOURCES.txt` (generado) | grep | Solo el docstring de `capabilities.py` y el estado de `.ai` |
| v2 cubre lo mismo: los escritores tienen su propio `_UNSIGNED_WIDER` por tamaño en bytes: PostgreSQL `{2: INTEGER, 4: BIGINT, 8: NUMERIC(20,0)}` (`writers/postgresql.py:24`), SQL Server `{2: INT, 4: BIGINT, 8: NUMERIC(20,0)}` (`writers/sqlserver.py:39`), Oracle `{3: NUMBER(8,0), 8: NUMBER(20,0)}` (`writers/oracle.py:44`). Coinciden uno a uno con `_WIDER` (`SMALLINT`=2, `INT`/`INTEGER`=4, `MEDIUMINT`=3, `BIGINT`=8) | código | Retirar el módulo no deja ningún caso sin cubrir |
| La cobertura de esos casos está en la puerta y en pruebas propias, no en el módulo: sondas de G-2 con `TINYINT`…`BIGINT` y `DECIMAL` `unsigned` (`_gate.py:284-292`, `:320`), `types/test_writers.py:182-185` y `test_unsigned_ints.py` (transformers MariaDB → PostgreSQL, SQL Server y Oracle, que tras R-5 van por su escritor propio) | `tests/unit/migrate/` | Nada de esto importa el módulo; todo se queda |
| El mismo test (`test_capabilities.py`) aún compara con otras constantes de v1 que siguen vivas: `_oracle_strings`, `_mariadb_limits`, `_sqlserver_limits`, `identifier_rules`, `_MAX_FSP`. `_sqlserver_limits` ya no lo importa ningún módulo de `src`: `capabilities.py:4` solo lo cita en el docstring, y lo importa `test_capabilities.py` | grep de imports | Fuera de alcance: se anota como posible siguiente limpieza (D-3) |

### Pasos

| # | Qué | Dónde |
|---|---|---|
| 1 | Borrar `src/util_bbdd/migrate/_compat/unsigned_ints.py` | `migrate/_compat/` |
| 2 | `test_unsigned_integers`: quitar el import de `unsigned_ints` y la aserción sobre `_WIDER`. Se queda la de `type_capabilities(engine).unsigned_integers`. Opcional (D-2): sustituirla por una que compare con los `_UNSIGNED_WIDER` de los escritores | `tests/unit/migrate/types/test_capabilities.py` |
| 3 | Docstring de `capabilities.py:1-7`: quitar `unsigned_ints.py` de la lista de fuentes, o decir que se retiró en 9.4.x | `migrate/_types/capabilities.py` |
| 4 | `.ai/CURRENT_STATE.md`: el pendiente pasa a hecho. Sin entrada en `CHANGELOG.md` (módulo privado), o una línea en `### Removed` si se prefiere dejar rastro (D-4) | `.ai/`, raíz |
| 5 | Comprobaciones y commit `refactor(migrate): retirar _compat/unsigned_ints.py, sin uso tras R-5` | — |

### Comprobaciones

- `grep -rn "unsigned_ints\|unsigned_target" src tests docs scripts` vacío (salvo, si se elige, la entrada del CHANGELOG).
- ruff, `ruff format`, `mypy src tests/unit/test_protocol_conformance.py` (con mypy 2.5, ver la sesión
  `2026-12-22-mypy-lambdas-lectores`) y el mypy completo.
- `pytest tests/unit/migrate` y el `pytest` completo; la puerta G-1 a G-5 sin `UTIL_BBDD_UPDATE_GATE`.
- `scripts/gen_arquitectura_capas.py`: no cambia (no se toca ningún paquete de primer nivel ni import entre ellos).
- `zensical build --strict` solo si se toca `docs/` (no está previsto).

### Riesgos de regresión

- **Un import oculto** (dinámico o desde fuera del repo): el módulo es privado (`_compat`, sin exportar) y util_bbdd_web
  solo importa la API pública desde `integrations/util_bbdd/`. Comprobado: ningún fichero de la web cita
  `unsigned_ints` ni `_compat`.
- **Perder la red de «v1 y capacidades coinciden»**: con v1 retirado ya no hay nada que pueda divergir; la red útil es
  la de D-2 (capacidades frente a escritores).

## AUDIT_PLAN

### Decisiones para el usuario

| # | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Qué hacer con el módulo | a) retirarlo; b) conservarlo como referencia | **a)**: no lo usa ningún módulo de `src`, es privado, v2 tiene su propia tabla equivalente y solo lo cita una aserción que compara con v1, que ya no existe |
| D-2 | La aserción de `test_capabilities.py:108` | a) quitarla; b) sustituirla por una que compruebe que los destinos con `_UNSIGNED_WIDER` en los escritores son justo los que tienen `unsigned_integers=False` | **b)**: mantiene la intención de la prueba (capacidades y quien las usa no divergen) contra el código vivo, en dos líneas |
| D-3 | Las demás constantes de v1 que compara `test_capabilities.py` (`_oracle_strings`, `_mariadb_limits`, `_sqlserver_limits`) y su docstring («coincide con las constantes de v1») | a) fuera de esta sesión: una revisión `/tech-debt` aparte de lo que quedó de v1; b) incluirlo aquí | **a)**: algunas siguen en uso (`_oracle_strings` por planificador y transformers, `_mariadb_limits` por `_mariadb_row_size`) y otras no (`_sqlserver_limits`, solo en pruebas). Piden su propio inventario |
| D-4 | CHANGELOG | a) sin entrada (módulo privado, sin efecto para el usuario); b) una línea en `[Unreleased]` § `Removed` | **a)**: como el resto de limpiezas internas; el commit y esta sesión dejan el rastro |
| D-5 | Versión | a) `develop`, `[Unreleased]`, sale con la siguiente versión que se publique; b) parche propio | **a)**: no cambia nada para el usuario |

### Cumplimiento

| Regla | Estado |
|---|---|
| Sin cambio de API pública (módulo privado, no exportado) | ✅ |
| Sin cambio de comportamiento; puerta G-1 a G-5 como red | ✅ |
| Sin refactor fuera de alcance (D-3 lo deja aparte) | ✅ |
| Arquitectura: sin cambios de capas ni de imports entre paquetes | ✅ |
| Documentación: solo el docstring de `capabilities.py` y `.ai/CURRENT_STATE.md` | ✅ |

### Veredicto

**GO**: listo para IMPLEMENT al aprobar D-1 a D-5. El grep en util_bbdd_web (`grep -rn "unsigned_ints\|_compat"
backend/app backend/tests`) ya está hecho y sale vacío (2026-12-22).
