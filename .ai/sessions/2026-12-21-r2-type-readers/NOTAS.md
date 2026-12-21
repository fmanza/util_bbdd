# Notas de implementación · R-2 de TY-11

Desviaciones del plan y hallazgos durante IMPLEMENT. El plan está en `PLAN_AUDIT_PLAN.md` (D-1 a D-7 aprobadas con la
recomendación).

## Sondas gemelas (`ad888d93`)

- **Tabla aparte**: las gemelas van en una tabla propia (`GEMELAS`, `_gate.TWINS`), no en `SONDAS`. Si se añadieran a
  `SONDAS`, las columnas se renumerarían y cambiarían todos los planes existentes.
- **Comprobación**: con un script se compararon las fixtures antes y después. No se pierde ni cambia ninguno de los
  200 casos de `probes.json` ni de los 3814 de `type_choices.json`; entran 200 y 288 casos nuevos.
  - El plan preveía un test permanente para esto, pero tras regenerar ya no comprobaría nada. Queda constancia aquí y
    en el mensaje del commit.

## Lectores

- **Estructura**: `migrate/_types/readers/` con `_common.py` (saneado de atributos), un módulo por familia y
  `read_column(source_engine, column)`. Cada lector es una tabla de reglas por tipo base; el de Oracle añade antes los
  tipos con parámetros dentro del nombre (`TIMESTAMP(n) …`, `INTERVAL …`).
- **Desviación: fracciones sin declarar**. Al principio, los lectores rellenaban las fracciones por defecto del motor.
  La prueba de suficiencia lo destapó: v1 distingue «no declaradas» de «0» (`DATETIME` → `TIMESTAMP` frente a
  `DATETIME(0)` → `TIMESTAMP(0)`).
  - Ahora un `fractional_precision` ausente da `fsp=None`, que es la regla «lo que el IR no trae no se inventa» de D-1
    y D-2. En la práctica no cambia nada con IR reales, porque el extractor ya rellena los valores por defecto.
  - Solo se conservan los valores fijos por definición del tipo: `DATE` de Oracle (0), `DATETIME` de SQL Server (3) y
    `SMALLDATETIME` (0).
  - Tres entradas de la especificación de R-1 (`DATETIME`, `TIMESTAMP` y `TIME` de MariaDB sin fracciones) pasan de
    `fsp=0` a sin declarar.
- **`TypeKind.INTERVAL`** (D-3): admite `fsp`. La especificación tiene su ejemplo, y `test_spec_kinds_cover_type_kind`
  lo exige.
- **Especificación**: 70 entradas, incluidas D-1, D-4, D-5, D-6 y D-7 y tres gemelas. Cada entrada de MariaDB se lee
  también como MySQL.

## Prueba de suficiencia

- **Qué se agrupa**: sondas, gemelas y columnas de los dorados (estas, solo con las opciones por defecto), por
  `CanonicalType` sin `source_type`, más `auto_increment` y PK.
- **Qué se compara**: el tipo destino y los avisos de categoría `TYPE` (código y nivel). Los de `DEFAULT` y
  `AUTO_INCREMENT` no son del tipo y daban falsos positivos (una columna `UUID` con `gen_random_uuid()`).
- **Resultado**: 15 distinciones, todas entre tipos origen distintos; ninguna es un atributo que le falte al modelo.
  - 4 están cubiertas por J-5, J-7, J-9 y J-11, y 2 por D-6 y D-7.
  - El resto son tipos obsoletos con aviso propio (`LONG`, `TEXT`, `NTEXT`, `IMAGE`), subtipos espaciales o de red,
    `SMALLDATETIME` e `INTEGER` de Oracle (que el catálogo nunca devuelve).
  - Sin motivo J: unas 9, por debajo del umbral de 15 del plan, así que el modelo no necesita atributos nuevos.
- **Incoherencias de v1 halladas** (candidatas a `fix`, no se tocan en un refactor):
  - `TINYBLOB` → `BLOB` en Oracle, mientras `TINYTEXT` → `VARCHAR2(255)` (y `VARBINARY(255)` → `RAW(255)`);
  - `CLOB` de Oracle → `LONGTEXT CHARACTER SET utf8mb4` y `LONG` → `LONGTEXT`, sin juego de caracteres.
- **Tiempo**: 1,5 a 2 s (unos 400 planes). Los tests nuevos de R-2, unos 2,5 s en total.

## Cobertura

- **`canonical.json`**: el `CanonicalType` de 492 columnas (sondas, gemelas y dorados, MySQL incluido). En los
  dorados solo quedan como `UNKNOWN` `SQL_VARIANT`, `ARRAY` y `USER-DEFINED`.
- **Robustez**: cada tipo conocido de cada origen, en mayúsculas, en minúsculas y con atributos vacíos o fuera de
  rango, se lee sin error.
- **Independencia**: un test con `ast` comprueba que ningún lector importa `_compat`, `transformers` ni `planner`.
