# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-r3-type-writers
- fecha: 2026-12-21
- rama: develop
- skill: refactor
- fase: PLAN + AUDIT_PLAN + IMPLEMENT (R-3a a R-3d) + AUDIT_CODE + VERSION (sin release propia)

## Solicitud recibida
«Sí, súbelo y sigue con R-3, PLAN y AUDIT_PLAN» (detalle en `00_REQUEST.md`). Aprobación: «Sí, apruebo con tus
recomendaciones e implementa R-3a»; después, «sigue con R-3b», «sigue con R-3c» y «sigue con R-3d».

## Contexto aportado
- `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3 (R-3, D-3 y D-4 de la ola 16).
- `../2026-12-20-r0-inventario-tipos/INVENTARIO.md` (cadena de decisión de una columna y orden por destino).
- `../2026-12-21-r1-canonical-type/` (puerta y `TypeCapabilities`) y `../2026-12-21-r2-type-readers/` (lectores).

## Resumen de lo ejecutado por la IA
- PLAN + AUDIT_PLAN (`PLAN_AUDIT_PLAN.md`) con D-1 a D-5, aprobados con la recomendación a).
- Infraestructura (`df8cdcb8`):
  - interruptor `UTIL_BBDD_TYPE_ENGINE` y `V2_TARGETS` en `migrate/_types/engine.py`;
  - `TypeWriter`;
  - enganche `use_type_writer`/`_column_for` en `BaseTransformer`;
  - la puerta G-1 a G-3 se ejecuta en v1 y v2.
- R-3a, PostgreSQL (`f616b83c`): escritor, textos generados y prueba diferencial contra v1. Además, alias ANSI de
  Oracle y `BOOL`/`BOOLEAN` de MariaDB en los lectores.
- R-3b, SQL Server (`f970494c`): escritor; `too_long` y `numeric_without_precision` en `_common.py`. La prueba
  diferencial pasa a ser genérica por destino.
- R-3c, MariaDB/MySQL (`82be2e39`): un escritor para los dos; la diferencial varía `charset` e `int_display_width`.
- R-3d, Oracle (`2450458a`): escritor con los límites de `MAX_STRING_SIZE` y la semántica `CHAR`/`BYTE`, y avisos
  `ORACLE_LENGTH_EXCEEDED` con `proposals`; la diferencial varía las dos opciones.
- Verificación en cada etapa:
  - puerta en v1 y v2;
  - mutaciones del escritor (las que no detectaba la diferencial ampliaron sus variantes);
  - integración contra el banco con v2;
  - suite completa, ruff y mypy.
  Detalle por etapa en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-r3-type-writers/PLAN_AUDIT_PLAN.md` | aprobado |
| Notas por etapa | `.ai/sessions/2026-12-21-r3-type-writers/NOTAS.md` | completado |
| Generador de textos | `.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py` | usado una vez por destino |
| Interruptor | `src/util_bbdd/migrate/_types/engine.py` | completado |
| Escritores | `src/util_bbdd/migrate/_types/writers/` | completado (5 destinos) |
| Prueba diferencial | `tests/unit/migrate/types/test_writers.py` | completado |

## Directrices para Futuras IAs
- **[migrate/_types/writers]**: un escritor por familia destino (`postgresql`, `sqlserver`, `mariadb` para MariaDB y
  MySQL, `oracle`), registrado en `WRITERS`, con la firma del Protocol `Writer`. Decide con el `CanonicalType` y
  `TypeCapabilities`. El nombre del tipo origen solo da los textos (`_messages_<destino>.py`) y lo que el
  `CanonicalType` no distingue (`_BY_NAME` y ramas marcadas). No importa `_compat`, `transformers` ni `planner`
  (`test_writers_do_not_import_v1`).
- **[migrate/_types/writers]**: los `_messages_<destino>.py` se generaron una vez desde los mapas de v1 y ya son datos
  de v2. Un texto se edita ahí, y el mapa de v1 solo mientras v1 exista. La presencia de la clave decide si el tipo es
  conocido: sin clave, el escritor usa `unknown()`.
- **[migrate/_types/engine]**: `UTIL_BBDD_TYPE_ENGINE` (`v1` por defecto, `v2`) es privado y se lee al crear el
  `MigrationPlanner`. R-4 solo cambia el valor por defecto. MariaDB ↔ MySQL no tiene escritor (`type_writer` devuelve
  `None`).
- **[migrate/R-3]**: la equivalencia v1 = v2 se exige sobre IR realista (sondas, gemelas, dorados y las variantes de
  `test_writers._variants`), no sobre combinaciones de atributos que ningún extractor produce. Una regla nueva de v1
  necesita su variante en `_variants`, o la diferencial no la ve: tres mutaciones de esta sesión solo se detectaron
  tras añadir fronteras (precisiones de `NUMBER`, longitudes 1000/1001 y 8191/8192).
- **[migrate/_types/writers]**: después del escritor, el transformer sigue ejecutando `_apply_fractions`. Por eso un
  escritor puede devolver la precisión del tipo (`DATETIME(6)`, `TIMESTAMP`) y dejar que la de la columna la ajuste
  v1, como antes.
- **[migrate/_types/writers]**: el «un solo aviso por decisión» (C-18 de R-0) es `with_message`. Un aviso de
  longitud con código `ORACLE_LENGTH_EXCEEDED`, o un `WARNING` de tipo con el mismo destino, suprime el texto del
  mapa y su comentario. El comentario de la longitud se pone después (`replace(result, ddl_comment=...)`).
- **[migrate/v1]**: incoherencias que v2 reproducía y que quedaban para un `fix` antes de R-4 (D-5); corregidas las
  cuatro en `2026-12-21-fix-v1-tipos` (F-1 a F-4):
  - `TINYBLOB` → `BLOB` en Oracle, frente a `TINYTEXT` → `VARCHAR2(255)`;
  - `CLOB` → `LONGTEXT CHARACTER SET`, frente a `LONG` → `LONGTEXT`;
  - `REAL` de 8 bytes de Oracle/MariaDB a un tipo de 4 bytes en todos los destinos;
  - `BIT VARYING(n > 524 256)` de PostgreSQL a `VARBINARY` sin límite hacia MariaDB/MySQL.
  Cada una vive en un `_BY_NAME` o en una rama comentada del escritor; el `fix` cambia el escritor, el transformer de
  v1 y las fixtures de la puerta juntos.
- **[tests/migrate]**: `test_warning_codes` trata cualquier llamada `_warning(...)` como la del transpilador (código en el
  segundo argumento). Un ayudante de avisos en `migrate/` no debe llamarse `_warning`.
- **[herramientas]**: para editar ficheros con mezcla de CRLF/LF, usa un script Python que detecte `\r\n`, aplique
  reemplazos con `count == 1` y conserve el final de línea. Usa rutas absolutas en Bash: un `cd` a un subdirectorio
  cambia el directorio de trabajo de la sesión.

## Veredicto final
Veredicto: GO (R-3 completado; sin release propia, va en 9.3.0)
Pendientes al cierre:
- `fix` de las incoherencias de v1 anotadas (D-5), antes de R-4.
- R-4: v2 por defecto y documentar el interruptor como respaldo.
- Del plan de la ola 16, sin cambios: el límite por fila de MariaDB/MySQL, B-6 y B-7 de la web, los 7 fallos de
  `bulk` en Oracle 11 y la release 9.3.0.
