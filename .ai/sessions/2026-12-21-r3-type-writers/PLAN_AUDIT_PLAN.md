# R-3 de TY-11 · Escritores de tipos por destino (camino v2)

`/refactor`. Sin cambios funcionales: v2 queda detrás de un interruptor privado, apagado por defecto. Con el
interruptor encendido, v2 tiene que dar lo mismo que v1 en toda la puerta (DDL, avisos completos, huella). Sin entrada
en el CHANGELOG ni release propia; R-4 (v2 por defecto) es la que se publica.

## PLAN

### Objetivo

Un **escritor por motor destino** toma el `CanonicalType` que da el lector de R-2, las `TypeCapabilities` del destino
(R-1) y las opciones del planificador, y decide el tipo de la columna destino. Es lo que hoy hacen los 12
`_transform_column` por par y los 12 mapas `type_map_*` (unas 2500 + 2800 líneas): v2 lo hace con 4 escritores.

### Qué sustituye el escritor (D-4)

Solo la **decisión de tipo** de una columna, el paso 3 de la cadena de R-0 § 1.2:

- `target_type`;
- `ddl_comment`;
- los avisos de categoría `TYPE` de la columna;
- `omit` (`ROWID`).

Lo demás se queda en los transformers y no cambia:

- identificadores;
- PK, identidad y `NEXTVAL` (paso 4);
- `_apply_fractions`, que es idempotente y no cambia nada si el escritor ya pone las fracciones;
- índices, FK, vistas y rutinas.

Los pasos del planificador tampoco cambian: `type_overrides`, `column_overrides`, `TYPE_CHOICE_AVAILABLE` y la
alineación de FK.

`type_choices.py` no se toca en R-1 a R-3. Es API pública y la usa la web; v2 lo consume tal cual.

### Diseño

| Pieza | Dónde | Qué |
|---|---|---|
| Resultado | `migrate/_types/writers/_result.py` | `ColumnType` (frozen): `target_type`, `ddl_comment`, `warnings` (tupla de `MigrationWarning` en orden) y `omit` |
| Opciones | `migrate/_types/writers/_options.py` | `WriterOptions` (frozen): `number_fallback`, `numeric_fallback`, `int_display_width`, `charset`, `oracle_length_semantics`, `oracle_max_string_size`, `target_version`. Las construye el planificador, igual que hoy construye los transformers |
| Escritores | `migrate/_types/writers/{postgresql,sqlserver,mariadb,oracle}.py` | `write(canonical, column, caps, options, *, source_engine, table) -> ColumnType`. Reglas por `TypeKind`, límites desde `caps`; `source_type` solo para los mensajes y para las 15 distinciones de `SOURCE_DISTINCTIONS` (R-2) |
| Mensajes | `migrate/_types/writers/_messages_<destino>.py` | Textos de aviso y comentarios DDL por (familia origen, tipo origen), **generados una vez** desde los mapas de v1 con un script de la sesión y revisados (D-2). Desde entonces son datos de v2 |
| Interruptor | `migrate/_types/engine.py` | `type_engine()`: `"v1"` por defecto, `"v2"` con `UTIL_BBDD_TYPE_ENGINE=v2` (D-1). `V2_TARGETS` dice qué destinos tienen ya escritor; en los demás, v2 cae a v1 |
| Enganche | `transformers/_base_transformer.py` | `_transform_table` llama a `_column_for(table, col)`. Con v2 y un destino de `V2_TARGETS`, hace los identificadores como hoy (mismo orden de avisos), lee con `read_column` y escribe con el escritor; si no, `_transform_column` de v1. Es el único cambio en código de v1 y no hace nada con el interruptor apagado |

### Por etapas (D-3)

El diseño es común; la implementación va **por destino**, en el orden de R-0 § 6. Cada etapa se cierra con la puerta
verde en v2 para todos los pares y opciones de ese destino, y añade el destino a `V2_TARGETS`.

| Etapa | Destino | Orígenes | Por qué en este orden |
|---|---|---|---|
| R-3a | PostgreSQL | Oracle, MariaDB/MySQL, SQL Server | El más simple: sin límites de longitud ni `MAX_STRING_SIZE`, 3 transformers de 108 a 324 líneas. Valida el diseño (incluye la infraestructura: interruptor, enganche, harness y generador de mensajes) |
| R-3b | SQL Server | Oracle, MariaDB/MySQL, PostgreSQL | Límites 4000/8000 y `(MAX)`; `mark_max` |
| R-3c | MariaDB y MySQL | Oracle, SQL Server, PostgreSQL | `number_fallback`, `int_display_width`, `charset`, `BIT(64)`; dos emitters con el mismo escritor |
| R-3d | Oracle | MariaDB/MySQL, SQL Server, PostgreSQL | El último: `OracleTextMixin`, `MAX_STRING_SIZE`, `CHAR`/`BYTE`, claves por desbordamiento y `ORACLE_LENGTH_EXCEEDED` con `proposals` |

Cada etapa lleva un commit `refactor(migrate): escritor de tipos hacia <destino> (R-3x de TY-11)`. La infraestructura
va en un commit propio dentro de R-3a, antes del primer escritor.

### Pruebas

| Prueba | Qué comprueba |
|---|---|
| Puerta en v2 | `test_gate_ir.py`, `test_gate_probes.py` y `test_gate_type_choices.py` se ejecutan también con el interruptor en v2 (fixture parametrizada `type_engine`) **contra las mismas fixtures**. Una diferencia, sea en el DDL, en un aviso (texto, nivel, `proposals`, orden) o en la huella, hace fallar. Las fixtures no se regeneran en R-3 |
| Dorados de integración | `test_migrate_ir_types.py` y `test_migrate_types_e2e.py` contra el banco con `UTIL_BBDD_TYPE_ENGINE=v2`; `test_dump_type_fidelity.py` en verde con v2 (condición de la puerta de la ola 16) |
| Mutación | Por etapa, alterar un límite o una regla del escritor nuevo hace fallar la puerta en v2 |
| Unitarias del escritor | Casos que la puerta no ve: atributos ausentes (`length=None`), `UNKNOWN` con `source_type` raro, `values` de `ENUM` con comillas |
| Interruptor | Sin variable, v1 aunque haya escritores; un valor no válido, error claro al crear el planificador; un destino fuera de `V2_TARGETS`, v1 |
| Independencia | Los escritores no importan `_compat` ni `transformers` (`ast`), igual que los lectores |

### Rutas afectadas

| Ruta | Cambio |
|---|---|
| `src/util_bbdd/migrate/_types/{engine.py,writers/}` | Nuevos, privados |
| `src/util_bbdd/migrate/transformers/_base_transformer.py` | Enganche `_column_for` (sin efecto con v1) |
| `src/util_bbdd/migrate/planner.py` | Pasa `WriterOptions` y el motor origen a los transformers (sin efecto con v1) |
| `tests/unit/migrate/test_gate_*.py`, `tests/unit/migrate/_gate.py` | Fixture `type_engine` (v1 y v2) |
| `tests/unit/migrate/types/test_writers_*.py`, `test_engine.py` | Nuevos |
| `.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py` | Generador de las tablas de mensajes (una vez por destino) |

### Riesgos de regresión

- **Con el interruptor apagado (por defecto) no hay riesgo**: el enganche cae siempre a `_transform_column`. La puerta
  en v1 y la suite lo prueban en cada commit.
- **Con v2**, el riesgo es la equivalencia. Se mitiga con la puerta completa (avisos en orden con texto y huella) y
  con los dorados de integración contra el banco.
- **Mensajes**: son la mayor parte del trabajo (unos 236 textos de aviso y 136 comentarios en los mapas, más los
  `f-string` de los transformers). El generador los copia literalmente, y la puerta compara el texto.
- **Tamaño**: las 4 etapas suman la mayor parte de TY-11. Cada una cierra en verde y puede quedar sola en `develop`;
  si una se atasca, R-4 puede activar v2 solo para los destinos terminados.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Interruptor (D-4 de la ola 16: privado) | a) Variable de entorno `UTIL_BBDD_TYPE_ENGINE` (`v1`/`v2`, por defecto `v1`), leída al crear el planificador, más `V2_TARGETS` por destino; b) solo una constante de módulo | **a)**: permite ejecutar la integración contra el banco con v2 sin tocar código, y R-4 solo cambia el valor por defecto |
| D-2 | Origen de los textos de aviso y comentarios | a) Tablas de v2 generadas una vez desde los mapas de v1 y revisadas; b) v2 lee los mapas de v1 (R-5 no podría retirarlos); c) relajar el texto en la puerta (cambio visible para el usuario) | **a)** |
| D-3 | Alcance de esta sesión | a) Un plan para todo R-3 y la implementación por destino (R-3a a R-3d) en etapas sucesivas, cada una con la puerta verde, sin nuevo PLAN salvo desviación; b) un PLAN y AUDIT_PLAN por destino | **a)**: el diseño es común; las etapas solo cambian de destino |
| D-4 | Qué sustituye el escritor | a) Solo la decisión de tipo de la columna; el resto se queda en los transformers; b) todo el transformer | **a)**: es lo que hace TY-11 (R-0, riesgos). Los transformers hacen más que tipos, y moverlo sería otro refactor |
| D-5 | Incoherencias conocidas de v1 (`TINYBLOB` → `BLOB`, `CLOB` → `LONGTEXT CHARACTER SET`; C-15, C-19 y C-4b) | a) v2 las reproduce y se corrigen después como `fix:` (D-3 de la ola 16); b) corregirlas antes de R-3 | **a)**: la puerta exige v1 = v2; los `fix` pueden ir antes de R-4 en una sesión aparte |

### Verificaciones previstas (por etapa)

- ruff, ruff format, mypy, suite completa: v1 sin cambios.
- La puerta con v1 y con v2. Los tests nuevos, en menos de 10 s en total (la puerta se ejecuta dos veces).
- Integración contra el banco con `UTIL_BBDD_TYPE_ENGINE=v2` para el destino de la etapa: dorados de IR, tipos
  extremo a extremo y fidelidad de volcado.
- Diagrama de capas sin cambios (`_types` cuelga de `migrate`).

### Cumplimiento

- **`/refactor`**: sin cambio funcional, con el interruptor apagado por defecto. No se mezcla con `fix` (D-5).
- **SOLID**:
  - SRP: lector, escritor y enganche separados;
  - OCP: un destino nuevo es un escritor más y una entrada en `V2_TARGETS`;
  - DIP: el escritor depende de `CanonicalType` y `TypeCapabilities`, no del IR crudo ni de los mapas.
- **Documentación**: privada, solo docstrings. En R-4 se documenta el interruptor como respaldo.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT de R-3a cuando se aprueben D-1 a D-5.
