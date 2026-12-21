# R-2 de TY-11 · Lectores de tipos: IR → `CanonicalType`

`/refactor`. Sin cambios funcionales: código nuevo y privado que v1 no usa. No cambia el DDL, los avisos,
`type_choices` ni la huella de ningún plan; la puerta de R-1 no se regenera. Va en 9.3.0 sin entrada en el CHANGELOG.

## PLAN

### Objetivo

Un lector por familia de motor origen convierte cada columna del IR (`CanonicalColumn`, lo que dan los extractores) en
un `CanonicalType`. R-3 escribirá el tipo destino a partir de ese `CanonicalType` y de `TypeCapabilities`, y tendrá
que reproducir la puerta.

Dos preguntas que R-2 tiene que dejar resueltas, porque de ellas depende R-3:

1. **¿Qué es cada columna?** La especificación de R-1 (`test_concepts_spec.py`) pasa de comprobar su coherencia a
   comprobar los lectores.
2. **¿Basta con el `CanonicalType` para escribir el destino?** Si dos columnas del mismo origen dan el mismo
   `CanonicalType` y v1 les da tipos destino distintos, el lector ha perdido algo que v1 usa. Puede ser una diferencia
   legítima del origen (J-1 a J-12 de R-0), que R-3 tendrá que resolver con `source_type`, o un atributo que falta en
   el modelo. R-2 lo mide y deja la lista cerrada.

### Lo que trae el IR (medido en los 5 dorados y en el código de los extractores)

| Origen | Particularidades que fijan las reglas del lector |
|---|---|
| Todos | `fractional_precision` llega relleno con el valor por defecto del motor si no se declaró (`_FSP_DEFAULTS` de cada extractor). También llega en `DATE` (0), que no lo admite: el lector lo ignora |
| Oracle | `source_type` sin longitud (`VARCHAR2`) y `char_length` en caracteres. **No llega la semántica** `CHAR`/`BYTE`: el catálogo la lee (`char_used`), pero el extractor la descarta. `TIMESTAMP(n) [WITH [LOCAL] TIME ZONE]` e `INTERVAL DAY(p) TO SECOND(s)` llevan los parámetros dentro del nombre. `NUMBER` con `precision`/`scale` (`None`: sin precisión) |
| MariaDB/MySQL | `BOOLEAN` llega como `TINYINT` con `display_width=1`, y el `JSON` de MariaDB como `LONGTEXT`; el de MySQL, como `JSON`. La familia `TEXT`/`BLOB` trae su máximo en bytes (255, 65535, 16777215, 4294967295). `BIT` trae los bits en `precision`; `ENUM`/`SET`, sus valores en `enum_values`. En MySQL 8, sin `display_width` salvo en `tinyint(1)` |
| SQL Server | `MAX` como `char_length=-1`. `TEXT`/`NTEXT`/`IMAGE` traen su máximo (2147483647 y 1073741823). `TIMESTAMP` es `ROWVERSION`, que no es temporal (`_NOT_TEMPORAL`) |
| PostgreSQL | `precision` de los enteros en **bits** (16/32/64). `CHARACTER VARYING` sin `char_length` es ilimitado. `INTERVAL` sin campos. Además, `ARRAY` y `USER-DEFINED` (enumerados y dominios), sin más detalle |

### Parte 1 · Lectores (`src/util_bbdd/migrate/_types/readers/`)

- **Interfaz**:
  - `read_column(source_engine, column) -> CanonicalType`.
  - Un módulo por familia: `oracle.py`, `mariadb.py` (también MySQL), `sqlserver.py` y `postgresql.py`.
  - Cada lector es una tabla de reglas por tipo base más los casos con parámetros (Oracle). Son funciones puras: no
    modifican el IR.
- **Reglas comunes**:
  - **Describe el origen; no elige el destino.** `NUMBER(p,0)` es `DECIMAL`, `RAW(16)` es `BINARY` y `TINYINT(1)` es
    `INTEGER` con `display_width=1`.
  - Un tipo que el lector no conoce da `UNKNOWN`, nunca un error.
  - Un atributo incoherente del IR (p. ej. `char_length` negativo fuera de `MAX`) se descarta, no se propaga: el
    lector siempre devuelve un `CanonicalType` válido.
  - **No importa v1**: ni `_compat` ni `transformers`. Lo comprueba un test con `ast`.
- **Orden de implementación** (R-0 § 6): SQL Server y PostgreSQL, después MariaDB/MySQL y, por último, Oracle.
- **Cambios en el modelo de R-1**, según las decisiones:
  - D-3 añade `TypeKind.INTERVAL` (intervalo general de PostgreSQL), con su entrada en la especificación;
  - D-1 da `length_unit=None` donde el origen no la declara: no cambia el modelo, solo se documenta.

### Parte 2 · Pruebas

| Prueba | Fichero | Qué comprueba |
|---|---|---|
| Especificación | `tests/unit/migrate/types/test_concepts_spec.py` | `read_column(origen, sonda) == esperado` para cada entrada de `SPEC` (65 hoy), más las de D-3 a D-6 |
| Cobertura total | `tests/unit/migrate/types/test_readers.py` + `tests/fixtures/migrate_gate/canonical.json` | Cada sonda de `_gate.PROBES` (MySQL incluido) y cada columna de los 5 dorados de IR se lee sin error. El resultado queda en una instantánea que se regenera con `UTIL_BBDD_UPDATE_GATE=1`, como el resto de la puerta. Además, robustez: atributos `None`, `-1` y tipos en minúsculas |
| Suficiencia | `tests/unit/migrate/types/test_sufficiency.py` | Para cada par y juego de opciones de la puerta, agrupa las columnas de un mismo origen (sondas y columnas de los dorados) por `CanonicalType` sin `source_type`. Dentro de un grupo, v1 debe dar el mismo tipo destino y los mismos avisos (código y nivel), salvo las diferencias que estén en una lista explícita `SOURCE_DISTINCTIONS`. Cada entrada de esa lista lleva su motivo (J-n de R-0) y dice que R-3 tendrá que mirar `source_type` |
| Independencia | `test_readers.py` | Los lectores no importan `_compat` ni `transformers` |

- **Sondas gemelas**: para que la suficiencia tenga fuerza, se añaden a `_gate.PROBES` columnas que solo se
  distinguen por el nombre del tipo origen (p. ej. `DATETIME(3)` frente a `DATETIME2(3)` de SQL Server, `TEXT` frente
  a `CHARACTER VARYING` sin longitud de PostgreSQL, `MONEY` frente a `DECIMAL(19,4)`).
  - Esto **sí regenera la puerta** (`probes.json` y `type_choices.json`), pero solo con casos nuevos: un test comprueba
    que los casos existentes no cambian.
  - Va en un commit propio, antes de los lectores.

### Rutas afectadas

| Ruta | Cambio |
|---|---|
| `src/util_bbdd/migrate/_types/readers/{__init__,oracle,mariadb,sqlserver,postgresql}.py` | Nuevos, privados |
| `src/util_bbdd/migrate/_types/canonical.py` | `TypeKind.INTERVAL` (D-3) |
| `tests/unit/migrate/_gate.py`, `tests/fixtures/migrate_gate/{probes,type_choices}.json` | Sondas gemelas (solo casos nuevos) |
| `tests/unit/migrate/types/test_concepts_spec.py` | Comprueba los lectores; entradas de D-3 a D-6 |
| `tests/unit/migrate/types/test_readers.py`, `test_sufficiency.py`, `tests/fixtures/migrate_gate/canonical.json` | Nuevos |
| `tests/unit/test_error_codes.py` | Solo si los lectores lanzan algo (el plan es que no) |

### Commits

1. `test(migrate): sondas gemelas en la puerta de tipos`.
2. `refactor(migrate): lectores de tipos por motor origen (R-2 de TY-11)`.
3. `docs(ai): cierre de la sesión de R-2`.

### Riesgos de regresión

Ninguno en el código público: los lectores no se llaman desde v1. Los riesgos son de diseño:

- **Un lector que codifica un error de v1**: la regla «describe el origen» y la especificación lo evitan; la
  suficiencia lo saca a la luz como diferencia que hay que justificar.
- **Una lista `SOURCE_DISTINCTIONS` larga** indicaría que el `CanonicalType` se queda corto y que R-3 dependerá de
  `source_type` como v1. Umbral para revisar el modelo: más de 15 entradas no cubiertas por J-1 a J-12.
- **Sondas gemelas**: cambian la puerta solo con casos nuevos; si un caso existente cambia, el test lo detecta.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | La unidad de longitud que el IR no trae: `VARCHAR2`/`CHAR` de Oracle (el catálogo lee `char_used`, el extractor lo descarta) y `VARCHAR`/`CHAR` de SQL Server (bytes del código de página) | a) `length_unit=None` («no declarada»), como hoy v1, que trata la longitud como caracteres; el hueco queda anotado; b) llevar `char_used` al IR ahora: cambia el extractor y los dorados de IR | **a)**: R-2 no cambia comportamiento, y ningún destino de v1 usa la semántica del origen. b) va a una sesión `fix`/`feat` si un usuario lo necesita |
| D-2 | `JSON` de MariaDB, que llega como `LONGTEXT` | a) `TEXT` ilimitado, lo que dice el IR (como v1); b) reconocerlo por el `CHECK (json_valid(...))`: cambia el extractor | **a)**: mismo motivo que D-1; el aviso de `type_choices` para `LONGTEXT` ya existe |
| D-3 | `INTERVAL` de PostgreSQL (meses y días-segundos juntos) | a) nuevo `TypeKind.INTERVAL`; b) `INTERVAL_DAY_SECOND`; c) `UNKNOWN` | **a)**: b) perdería los meses y c) lo mezclaría con tipos de verdad desconocidos. J-3 de R-0 ya trata el de PostgreSQL distinto del de Oracle |
| D-4 | `FLOAT(p)` de Oracle (subtipo de `NUMBER`, decimal) | a) `FLOAT` de 8 bytes con `precision=p` (bits); b) `DECIMAL` sin escala | **a)**: v1 lo trata como coma flotante (`DOUBLE`, `DOUBLE PRECISION`, `FLOAT`), y cambiarlo sería R-3 o un `fix` aparte |
| D-5 | Familia `TEXT`/`BLOB` de MariaDB/MySQL y `TEXT`/`NTEXT`/`IMAGE` de SQL Server | a) `TINYTEXT`, `TEXT` y `MEDIUMTEXT` con `length` en bytes (`length_unit="BYTE"`); `LONGTEXT` y los de SQL Server, ilimitados; b) todos ilimitados | **a)**: v1 distingue `TINYTEXT` (`VARCHAR2(255)`, `VARCHAR(255)`) de `TEXT` (`CLOB`); con b) la suficiencia fallaría |
| D-6 | `TIMESTAMP`/`ROWVERSION` de SQL Server | a) `BINARY` fijo de 8 bytes; b) `ROWID`; c) `UNKNOWN` | **a)**: es lo que hace v1 hacia los tres destinos (`BINARY(8)`, `RAW(8)`, `BYTEA`) y lo que se copia |
| D-7 | `ARRAY` y `USER-DEFINED` de PostgreSQL | a) `UNKNOWN`, con `source_type` para el mensaje; b) tipos nuevos | **a)**: el IR no trae ni el tipo del elemento ni los valores del enumerado; v1 los trata como desconocidos |

### Verificaciones previstas

- ruff, ruff format y mypy (`src`), la suite completa y los tests nuevos en menos de 5 s.
- La puerta de R-1 sin cambios en los casos existentes; `canonical.json` determinista con varias semillas de hash.
- Sin banco: R-2 no ejecuta nada contra un motor.

### Cumplimiento

- **`/refactor`**: sin cambio funcional, el comportamiento lo fija la puerta. No se mezcla con `fix`: si la
  suficiencia destapa un defecto de v1, se anota para una sesión aparte.
- **Arquitectura**: `_types` cuelga de `migrate`, así que el diagrama de capas no cambia. Los lectores solo importan
  `_types` e `ir.models`.
- **Documentación**: privada, solo docstrings. No hace falta CHANGELOG ni guía.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-7.
