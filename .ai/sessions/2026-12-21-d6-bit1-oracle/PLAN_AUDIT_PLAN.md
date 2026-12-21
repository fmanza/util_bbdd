# D-6: `BIT(1)` hacia Oracle

Tipo de commit: `feat(migrate)` (claves nuevas en `type_choices`). Va en 9.3.0, en `### Added`.

Hoy `BIT(1)` hacia Oracle da `NUMBER(1,0)` desde MariaDB/MySQL y `CHAR(1)` desde PostgreSQL. Los dos volcados
funcionan desde D-5. La diferencia tiene una razón:

- en MariaDB/MySQL, `BIT(1)` es el booleano habitual (Hibernate y JPA lo usan para `boolean`), y su tipo en Oracle es
  el de los otros booleanos: SQL Server `BIT`, PostgreSQL `BOOLEAN` y `TINYINT(1)` como alternativa;
- en PostgreSQL, `BIT(1)` es una cadena de bits de longitud 1. El booleano es `BOOLEAN`. La regla de D-5 lo lleva a
  texto.

Este plan **no cambia el tipo por defecto de nadie**. Añade la elección `BIT(1)` en los dos pares para que quien lo use
de otra forma pueda pedir el otro tipo con `type_overrides` o `column_overrides`, y para que la web lo ofrezca.

## PLAN

### Hechos comprobados (banco, 2026-12-21)

Sonda: `../2026-12-21-d5-cadenas-de-bits/scripts/sonda_bits.py d6-`, contra Oracle 23. Con el volcado de D-5, sin
cambios:

| Origen | Tipo en Oracle | Valor | Leído en Oracle |
|---|---|---|---|
| MariaDB `BIT(1)` | `BOOLEAN` | `b'1'` | `True` |
| MariaDB `BIT(1)` | `CHAR(1)` | `b'1'` | `'1'` |
| PostgreSQL `BIT(1)` | `NUMBER(1,0)` | `B'1'` | `1` |
| PostgreSQL `BIT(1)` | `BOOLEAN` | `B'0'` | `False` |

De los tipos por defecto, `NUMBER(1,0)` desde MariaDB ya está en la fidelidad de volcado (`mdb-bit1-ora`).
`CHAR(1)` desde PostgreSQL funciona (sonda de D-5) y entra en la fidelidad con esta sesión.

Otros hechos (código):

- `type_choices` no tiene claves de `BIT` desde MariaDB/MySQL ni desde PostgreSQL. Sí tiene `TINYINT(1)` →
  `NUMBER(3,0)` (alternativas `NUMBER(1,0)`, `BOOLEAN` de 23ai y `CHAR(1)`), PostgreSQL `BOOLEAN` → `NUMBER(1,0)`
  (`BOOLEAN`, `CHAR(1)`) y SQL Server `BIT` → `NUMBER(1,0)` (`BOOLEAN`, `CHAR(1)`).
- `column_key()` (`_compat/type_choices.py`) da la clave con parámetros de una columna (`TINYINT(1)`, `RAW(16)`,
  `NVARCHAR(MAX)`). No sabe leer los bits: MariaDB/MySQL los guarda en `precision` y PostgreSQL en `char_length`. La
  llaman `planner.py` (elecciones y `TYPE_CHOICE_AVAILABLE`) y `_column_overrides.py`.
- `resolve_overrides` valida las claves de `type_overrides` contra el catálogo. Una clave nueva se admite sin más
  código.
- La web (`util_bbdd_web`) recorre `type_choices()` de forma genérica: las claves nuevas aparecen sin tocarla cuando
  fije 9.3.0.

### Cambios

| # | Qué | Dónde |
|---|---|---|
| 1 | `column_key(..., precision=None)`: para `BIT`, clave `BIT(n)` con los bits de `char_length` (PostgreSQL) o de `precision` (MariaDB/MySQL). El SQL Server `BIT` no tiene longitud: no da clave y sigue usando la de `BIT` | `migrate/_compat/type_choices.py` |
| 2 | Las dos llamadas pasan `precision` | `migrate/planner.py`, `migrate/_column_overrides.py` |
| 3 | Clave `("mariadb", "oracle")` `"BIT(1)"`: por defecto `NUMBER(1,0)`; alternativas `BOOLEAN` (Oracle 23ai) y `CHAR(1)`; código `TYPE_CHOICE_BOOLEAN`; texto de `TINYINT(1)` adaptado (D-2) | `type_choices.py` |
| 4 | Clave `("postgresql", "oracle")` `"BIT(1)"`: por defecto `CHAR(1)`; alternativas `NUMBER(1,0)` y `BOOLEAN` (23ai); mismo código; texto propio (cadena de bits de un bit) | `type_choices.py` |
| 5 | Sin `value_adapters`: el paso de bits de D-5 ya convierte por la columna destino (booleano → `True`/`False`, número → entero, texto tal cual) | — |
| 6 | Fixture G-4 (`type_choices.json`) y puerta regeneradas con v2: cada columna `BIT(1)` hacia Oracle lleva ahora el aviso `TYPE_CHOICE_AVAILABLE` (INFO). Es lo que pasa con cualquier clave nueva | `tests/fixtures/migrate_gate/` |
| 7 | Pruebas: `column_key` con `BIT` de los tres orígenes; `type_choices` y `choice_for` con las claves nuevas; plan con `type_overrides={"BIT(1)": …}` y con `column_overrides`; fidelidad de volcado de las alternativas (los cuatro casos de la sonda) y de PostgreSQL `BIT(1)` → `CHAR(1)` | `tests/unit/migrate/test_type_choices_with_params.py`, `tests/integration/test_dump_type_fidelity.py` |
| 8 | Guía: filas `BIT(1)` en la tabla de elecciones (§ 3.2) y la lista de claves con parámetros. CHANGELOG `### Added` | `docs/guides/ddl_migration_guide.md`, `CHANGELOG.md` |

Sin cambios:

- el tipo por defecto de cualquier columna (el DDL sin `type_overrides` no cambia);
- los motores de tipos v1 y v2 (`type_choices` es catálogo; las elecciones se aplican después del escritor);
- el volcado;
- las claves, alternativas y orden de `proposals` existentes.

### Riesgos de regresión

- **Avisos nuevos.** Cada `BIT(1)` hacia Oracle lleva un `TYPE_CHOICE_AVAILABLE` (INFO) más, como cuando 9.1.0 y
  9.2.0 añadieron claves. `MigrationPlan.fingerprint()` no cambia, porque es el hash del DDL y el DDL es el mismo. Se
  dice en el CHANGELOG.
- **`column_key` con `precision`.** Solo actúa con `BIT`. `TINYINT(1)` sigue saliendo de `display_width`, y `RAW(16)` y
  `(MAX)`, de `char_length`. La prueba recorre los tipos con clave de hoy y comprueba que su clave no cambia.
- **`BIT(n > 1)`** da la clave `BIT(n)`, que no está en el catálogo, y sigue sin elección. Sale `None`, como hoy.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Qué hacer con la diferencia | a) mantener los dos tipos por defecto y ofrecer el otro como elección `BIT(1)` en cada par; b) unificar en `NUMBER(1,0)`: PostgreSQL `BIT(1)` cambia de `CHAR(1)` a `NUMBER(1,0)`; c) unificar en `CHAR(1)`: MariaDB `BIT(1)` cambia de `NUMBER(1,0)` a `CHAR(1)` | **a)**: los dos tipos por defecto siguen el uso real de cada origen y funcionan, y b) o c) cambian un DDL publicado que funciona. Con a) quien lo quiera distinto lo elige, también en la web |
| D-2 | Alternativas | a) MariaDB/MySQL → `BOOLEAN` (23ai) y `CHAR(1)`; PostgreSQL → `NUMBER(1,0)` y `BOOLEAN` (23ai). Las mismas que los booleanos de hoy (`TINYINT(1)`, `BOOLEAN`, SQL Server `BIT`); b) solo `BOOLEAN` | **a)**: el usuario encuentra las mismas opciones que en el resto de booleanos |
| D-3 | Cómo obtiene `column_key` los bits | a) parámetro `precision`: los bits salen de `char_length` (PostgreSQL) o de `precision` (MariaDB/MySQL) solo con `BIT`; b) que el planificador construya la clave aparte | **a)**: un solo punto para las claves con parámetros, como `TINYINT(1)` y `RAW(16)` |
| D-4 | Tipo de commit y versión | a) `feat(migrate)` en `### Added` de 9.3.0 (ya es MINOR); b) `fix` | **a)**: añade capacidad (claves de elección), no corrige un fallo |

### Cumplimiento

- **`type_choices`**: solo se añaden claves. No cambian las existentes, ni sus alternativas, códigos (se usa
  `TYPE_CHOICE_BOOLEAN`) u orden de `proposals`.
- **v1 = v2**: no se tocan los motores de tipos. La puerta en v1 y en v2 da lo mismo con el aviso nuevo.
- **API pública**: sin cambios de firma pública (`column_key` es privada, en `_compat`). `type_choices()` devuelve dos
  claves más.
- **ADR-006 (web)**: sin cambios; la web las recibe al fijar 9.3.0.

### Verificaciones previstas

- ruff, ruff format, mypy completo y la suite completa.
- Puerta con v2 (regenera) y con v1. El diff de `type_choices.json` y `probes.json` debe mostrar solo las claves y los
  avisos de `BIT(1)` hacia Oracle.
- Banco: fidelidad de volcado con los cuatro casos nuevos y la integración de `migrate`.
- `zensical build --strict`.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-4.
