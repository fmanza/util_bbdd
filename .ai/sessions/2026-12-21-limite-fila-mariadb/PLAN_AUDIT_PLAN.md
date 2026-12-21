# Límite por fila de MariaDB/MySQL

Tipo de commit: `fix(migrate)`. Hoy el plan emite `CREATE TABLE` que el destino rechaza con el error 1118. Va en 9.3.0.

Hoy el planificador ajusta cada columna a su límite: `CHAR` > 255 pasa a `VARCHAR`, y un `VARCHAR` que no cabe pasa a
`LONGTEXT` (C-9 de R-0). Lo que no mira es la tabla entera, y MariaDB/MySQL tienen **dos** límites de fila. La sonda
de esta sesión muestra que el segundo, el de la página de InnoDB, es el que se alcanza en tablas normales.

## PLAN

### Hechos medidos (banco, 2026-12-21)

Sonda: `scripts/sonda_fila.py`, contra MariaDB 11.4.14 y MySQL 8.4.13. Los dos servidores tienen `innodb_strict_mode=1`,
`ROW_FORMAT=DYNAMIC` y página de 16 KB. Salida: `build/logs/limite_fila_sonda.txt` y `build/logs/limite_fila_pagina.txt`.

**Límite A: 65535 bytes por fila.** Lo aplica el servidor con cualquier motor de almacenamiento. Es idéntico en
MariaDB y MySQL, y exacto:

```text
Σ coste_A(columna) + ceil(columnas nulables / 8) ≤ 65535
```

| Tipo | `coste_A` (bytes) |
|---|---|
| `VARCHAR(n)`, `VARBINARY(n)` | `L + 1` si `L ≤ 255`; si no, `L + 2`. `L = n × bytes por carácter` (1 en binario) |
| `CHAR(n)`, `BINARY(n)` | `n × bytes por carácter` (1 en binario) |
| `TINYTEXT`/`TEXT`/`MEDIUMTEXT`/`LONGTEXT` y sus `BLOB`; `JSON` | 9 / 10 / 11 / 12; `JSON` = 12 |
| Enteros | `TINYINT` 1, `SMALLINT` 2, `MEDIUMINT` 3, `INT` 4, `BIGINT` 8 |
| `FLOAT` / `DOUBLE` | 4 / 8 |
| `DECIMAL(p,s)` | 4 bytes por cada 9 dígitos, más el resto (`DECIMAL(10,2)` 5, `DECIMAL(38,10)` 18) |
| `DATE` / `YEAR` | 3 / 1 |
| `TIME(f)` / `DATETIME(f)` / `TIMESTAMP(f)` | 3 / 5 / 4, más `ceil(f / 2)` |
| `BIT(n)` / `ENUM` / `UUID` | `ceil(n / 8)` / 1 / 16 |

Comprobación: `id INT` + `v VARCHAR(n) NULL` en latin1 admite como máximo `n = 65528`, porque
`4 + 65528 + 2 + 1 = 65535`. Con `NOT NULL`, `n = 65529`. En utf8mb4 el máximo es 16382.

**Límite B: página de InnoDB.** Con `innodb_strict_mode` (por defecto), `CREATE TABLE` falla con
«1118 Row size too large (> 8126)». Lo que cuenta es el dato que queda **en línea** en la página:

```text
Σ coste_B(columna) + ceil(columnas nulables / 8) ≤ 8107 con PK, 8101 sin PK (identificador de fila oculto, 6 bytes)
```

Aquí MariaDB y MySQL **no** coinciden en las columnas variables:

| Tipo | `coste_B` en MariaDB 11.4 | `coste_B` en MySQL 8.4 |
|---|---|---|
| Tipos de longitud fija; `CHAR`/`BINARY` con charset de 1 byte | su tamaño (como `coste_A`) | igual |
| `VARCHAR`, `VARBINARY` y `CHAR` multibyte, con `L ≤ 255` bytes | `L + 1` | `min(L + 1, 41)` |
| Los mismos con `L > 255` bytes (pueden salir de la página) | 21 | 41 |
| `TEXT`/`BLOB`/`JSON` (todos) | 21 | 41 |

Ejemplos medidos:

| Tabla | MariaDB | MySQL |
|---|---|---|
| `VARCHAR(63)` utf8mb4 (252 bytes) | caben 32 columnas; con 33, error 1118 | caben 197 |
| `VARCHAR(64)` utf8mb4 (256 bytes) | caben 253, por el límite A | caben 197 |
| `CHAR(255)` latin1 | caben 31 | caben 31 |
| `BIGINT` | caben 997 | caben 997 |

Una tabla de Oracle con 40 columnas `VARCHAR2(50 CHAR)` da hoy 40 `VARCHAR(50)` utf8mb4, con un `coste_B` de 201 cada
una: unos 8040 bytes. Está al borde en MariaDB, y algo más ancha ya falla.

Otros hechos (código):

- `_build_plan` (`planner.py`) aplica `type_overrides`/`column_overrides` y `align_fk_types` antes de transformar
  las vistas. Es el punto en el que los tipos destino ya son definitivos para todas las tablas, en v1 y en v2.
- El tipo destino es un texto (`target_type`), y puede llevar ` CHARACTER SET x` si el charset de la columna no es el
  de la tabla (`writers/mariadb.py`, `oracle_to_mariadb.py`). El charset de la tabla es `charset` del planificador.
- `engine` (`ENGINE=`) admite cualquier identificador: InnoDB por defecto, y también Aria, MyISAM o ColumnStore. El
  límite B es solo de InnoDB.
- La tabla de sondas de la puerta (`SONDAS`, una columna por sonda) supera los dos límites hacia MariaDB/MySQL. La
  puerta mide el tipo de cada columna, y un ajuste de la tabla la desvirtuaría.
- El volcado no crea tablas con el planificador. Las de `migrate` que se ejecutan hoy contra el banco caben: si el
  modelo es exacto, no se tocan.

### Cambios

| # | Qué | Dónde |
|---|---|---|
| 1 | Módulo nuevo con el modelo medido: `coste_A`/`coste_B` de un `target_type` (con su ` CHARACTER SET`) según el charset y la familia (MariaDB o MySQL); bytes por carácter de `_mariadb_limits._BYTES_PER_CHAR` | `migrate/transformers/_mariadb_row_size.py` |
| 2 | `fit_row_size(tables, …)`: para cada tabla hacia MariaDB/MySQL, si supera A (o B con `engine=InnoDB`), pasa columnas a `TEXT`/`BLOB` hasta que quepa (D-1, D-4). Cada columna cambiada lleva un aviso `WARNING` `TYPE_ROW_SIZE_TEXT`. Si no hay forma de que quepa, un aviso `ERROR` `TABLE_ROW_TOO_LARGE` con el límite y los bytes que sobran | mismo módulo |
| 3 | Llamada en `_build_plan`, tras `align_fk_types` y antes de las vistas, para que estas vean el tipo final. Opción nueva `mariadb_row_size: Literal["fit", "warn"] = "fit"` (D-3): con `"warn"` no cambia tipos y solo avisa | `migrate/planner.py` |
| 4 | Puerta: los casos hacia MariaDB/MySQL usan `mariadb_row_size="warn"`. Las sondas siguen midiendo el tipo de cada columna, y la tabla `SONDAS` gana el aviso `TABLE_ROW_TOO_LARGE`. Puerta regenerada con v2 y comprobada con v1 | `tests/unit/migrate/_gate.py`, `tests/fixtures/migrate_gate/` |
| 5 | Pruebas unitarias: costes de cada tipo contra la tabla medida; los dos límites en las dos familias; elección de columnas (orden, excluidas); `"warn"`; `ERROR` si no cabe; `engine` distinto de InnoDB solo con el límite A | `tests/unit/migrate/test_row_size.py` (nuevo) |
| 6 | Prueba de integración contra el banco: tablas aleatorias (semilla fija), en MariaDB y MySQL y en latin1 y utf8mb4. El modelo dice «cabe» si y solo si `CREATE TABLE` funciona, y el plan ajustado se crea siempre | `tests/integration/test_migrate_row_size_e2e.py` (nuevo) |
| 7 | Guía: sustituye «eso no se comprueba» por los dos límites, el ajuste y la opción. CHANGELOG: `### Corregido`, y la opción en `### Added`. Docstring de `MigrationPlanner` | `docs/guides/ddl_migration_guide.md`, `CHANGELOG.md`, `planner.py` |

Elección de columnas (D-4):

- **Candidatas:** `VARCHAR`, `CHAR`, `VARBINARY` y `BINARY`. Quedan fuera las columnas que están en la PK, en un índice,
  en un `UNIQUE` o en una FK (propia o referenciada), porque un `TEXT` ahí exige longitud de prefijo. También quedan
  fuera las que tienen `type_overrides`/`column_overrides`, porque el usuario eligió ese tipo. Hacia MySQL quedan
  fuera las que tienen `DEFAULT` literal: MySQL no admite `DEFAULT 'x'` en `TEXT`, y MariaDB sí desde 10.2.
- **Orden:** primero el límite A, pasando la candidata que más bytes libera. Después, con InnoDB, el límite B. En empate
  va primero el ordinal más alto, para dejar las primeras columnas como están. El resultado es determinista.
- **Destino:** `TEXT` para texto y `BLOB` para binario. Caben siempre: un `VARCHAR` válido ocupa como mucho 65532
  bytes, y `TEXT`/`BLOB` admiten 65535. Se mantiene el ` CHARACTER SET` de la columna.
- **Qué se pierde,** y lo dice el aviso: la longitud máxima (`VARCHAR(50)` admite después más de 50) y, en `CHAR`, el
  relleno con espacios. Los datos del origen caben igual.

Hacia MySQL el límite B casi nunca se arregla así, porque `VARCHAR` y `TEXT` cuestan 41 los dos. Solo libera bytes
pasar `CHAR` de 1 byte por carácter, o `BINARY`, de más de 40. Si no basta, sale el `ERROR`.

### Riesgos de regresión

- **Falsos positivos del modelo**: cambiarían el tipo de una tabla que hoy se crea bien. Los cubre el cambio #6 (el
  modelo frente al servidor real en las dos familias y en dos charsets) y las pruebas de `migrate` del banco, que
  deben seguir sin cambios.
- **Otro servidor**: otro tamaño de página (`innodb_page_size` de 4, 8, 32 o 64 KB), `innodb_strict_mode=OFF` u otra
  versión. El modelo es el de una página de 16 KB y modo estricto, los valores por defecto. Con `"warn"` el usuario
  decide. Se documenta.
- **Tipos no reconocidos** (`GEOMETRY`, tipos de un escritor nuevo): se cuentan como `LONGBLOB` (12 bytes en A; 21 o
  41 en B). Es el coste de una columna fuera de la página, y no deja pasar una tabla que no quepa por su culpa.
- **Huella**: solo cambia en las tablas que hoy no se pueden crear.
- **v1 = v2**: el ajuste va después de los escritores y no depende del motor de tipos.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Qué hacer si la tabla no cabe | a) ajustar: pasar columnas a `TEXT`/`BLOB` hasta que quepa, con un `WARNING` por columna y un `ERROR` si no es posible; b) solo avisar (`ERROR` de tabla con las columnas a cambiar en `proposals`) sin tocar el DDL; c) solo documentar | **a)**: sigue la regla de 9.3.0 («el plan ya no emite tipos que el destino rechaza»), como `CHAR` > 255 y `VARCHAR` > límite. Es lo mismo que propone el mensaje de MariaDB |
| D-2 | Qué límites comprobar | a) los dos: A siempre y B con `engine=InnoDB` y el modelo de cada familia; b) solo A | **a)**: B es el que se alcanza en tablas normales (33 `VARCHAR(63)` utf8mb4 en MariaDB). Con solo A el hueco seguiría abierto |
| D-3 | Cómo desactivarlo | a) opción `mariadb_row_size="fit" \| "warn"`, `"fit"` por defecto; la puerta usa `"warn"`; b) sin opción: la puerta registra los tipos ajustados | **a)**: deja decidir a quien tenga otro servidor (otra página, modo no estricto), y la puerta sigue midiendo cada columna |
| D-4 | Columnas candidatas y tipo destino | a) las de la lista de arriba, a `TEXT`/`BLOB`, en el orden de arriba; b) igual, pero a `MEDIUMTEXT`/`MEDIUMBLOB`; c) además, mantener la longitud con `CHECK (CHAR_LENGTH(col) <= n)` | **a)**: `TEXT` basta siempre y es lo que propone MariaDB. c) añade restricciones que el origen no tenía como tales y que compara `SchemaComparator`. Lo que se pierde va en el aviso |
| D-5 | Commit y CHANGELOG | a) un commit `fix(migrate)`, con la corrección en `### Corregido` y la opción en `### Added`; b) dos commits (`feat` la opción, `fix` el ajuste) | **a)**: la opción solo existe para el ajuste y no tiene sentido sola |

### Cumplimiento

- **v1 = v2**: el ajuste se aplica a la salida de los dos motores de tipos, en el planificador. La puerta da lo mismo
  en los dos.
- **`type_choices`**: sin cambios.
- **Códigos de aviso**: dos nuevos (`TYPE_ROW_SIZE_TEXT` y `TABLE_ROW_TOO_LARGE`), y ninguno existente cambia. La web
  los muestra de forma genérica; si traduce códigos, es una tarea suya al fijar 9.3.0.
- **API pública**: `MigrationPlanner(mariadb_row_size=…)` es un argumento nuevo con valor por defecto. Es compatible.
- **ADR-006 (web)**: sin cambios en la web.

### Verificaciones previstas

- ruff, ruff format, mypy completo y la suite completa.
- La puerta con v2 (regenera) y con v1. El diff solo debe añadir `TABLE_ROW_TOO_LARGE` en `SONDAS` hacia
  MariaDB/MySQL.
- Banco:
  - la prueba nueva del modelo, en MariaDB y MySQL;
  - la integración de `migrate` y la fidelidad de volcado con v2 y v1, sin cambios;
  - los dorados de IR, que no deben cambiar.
- `zensical build --strict`.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-5.
