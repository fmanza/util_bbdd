# Notas de implementación · R-1 de TY-11

Desviaciones del plan y hallazgos durante IMPLEMENT. El plan está en `PLAN_AUDIT_PLAN.md`.

## D-4 · `BIT(n)` de PostgreSQL a MariaDB/MySQL (`08bf9ae2`)

- **Medido en el banco** (MariaDB 11.4 y MySQL 8.4): `BIT(64)` se crea; `BIT(65)` da el error 1439 en los dos.
- **Ampliación del alcance**: al añadir el caso de fidelidad `pg-bit8-mdb` apareció un segundo defecto, previo a R-1.
  El volcado de **cualquier** `BIT(n)` de PostgreSQL a `BIT(n)` de MariaDB/MySQL fallaba con el error 1406.
  - Causa: psycopg devuelve el valor como texto (`'10100101'`), y MariaDB lo toma como 8 bytes de caracteres.
  - Arreglo en `bulk`: una familia nueva `"bits"` en `column_targets` (`sql_helpers.py`) para las columnas
    `mysql.BIT`, y `normalize.py` convierte la cadena de bits en entero. Cualquier otro valor pasa sin cambios.
  - Va en el mismo commit y en la misma entrada del CHANGELOG, porque sin él el `BIT(n ≤ 64)` que conserva D-4 tampoco
    se podía volcar.
- **`BIT(n > 64)`**: pasa a `CHAR(n)`, o a `VARCHAR(n)` por encima de 255 (`text_type` de `_mariadb_limits`), con un
  aviso `WARNING` de categoría `TYPE`.
  - El valor se carga como texto (`'0101…'`); el caso `pg-bit70-mdb` lo verifica en el banco.
  - Sin código de aviso nuevo (como el resto de límites de la ola 1) y sin entrada en `type_choices`.
- **Pruebas**:
  - fidelidad: 53 de 53 (antes 51, más los dos casos nuevos);
  - integración `migrate` + fidelidad: 137 pasan, más el error de siempre (`test_migrate_oracle_extended_e2e`, con el
    contenedor `EXTENDED` parado);
  - suite: 8696 pasan, 0 fallos (sin las URL del banco).

## Puerta de equivalencia (`9cedd5ad`)

- **G-1**: los 20 pares reproducen el DDL de tablas y las claves de aviso del dorado.
  - Las rutinas de Oracle se excluyen, como en el prototipo de R-0: el dorado las guarda por nombre.
  - El DDL completo coincide en los 16 pares restantes.
- **Sondas**: más de las del plan. Además de las de R-0 § B, cubren:
  - los límites de las olas (255, 16383/16384, 4000, 8000, `BIT(64)`/`BIT(70)`);
  - los `UNSIGNED`, el `auto_increment`, `ENUM`/`SET`, `YEAR`;
  - los tipos de red y espaciales.
  - Una tabla por origen: 200 planes (20 pares × 10 juegos de opciones) en unos 0,5 s.
- **Juegos de opciones**: los del plan.
  - `int_display_width=0` sustituye al «`int_display_width`» genérico.
  - `test_every_option_set_changes_something` exige que cada juego cambie al menos un plan, para que ninguno quede como
    relleno.
- **Deduplicación**: activada en `probes.json` y `type_choices.json`.
  - `probes.json`: 200 casos, 52 resultados distintos.
  - `type_choices.json`: 3814 casos, 35 resultados de `type_choices`; `choice_for` y `resolve_overrides` van en línea.
  - Total: 1,6 MB, con `type_choices.json` en 0,54 MB (por debajo de 1 MB).
- **Determinismo**: las fixtures salen iguales con `PYTHONHASHSEED` 1, 2 y 777.
- **Prueba de mutación**: con `BIT_MAX = 63`, la puerta falla y nombra los 20 casos de `postgresql>mariadb`.
- **Tiempo**: 24 tests en unos 3 s (objetivo, menos de 5 s).

## `CanonicalType` y `TypeCapabilities`

- **`byte_size`**: atributo no listado en el plan. Hace falta para distinguir enteros de 1/2/3/4/8 bytes y coma flotante
  de 4/8, que el plan agrupa en un `TypeKind` cada uno.
- **`TypeCapabilities` no importa v1**: tiene sus propios valores, y `test_capabilities.py` los compara con las
  constantes de v1. Con un import la comparación sería trivial (D-2).
- **Capacidades sin constante en v1**: algunas no tienen una constante de la que salir.
  - Medidas: `char_max` 8000 de SQL Server, `nchar_max` 4000.
  - Documentadas: `decimal_max_precision` 1000 de PostgreSQL.
  - En `test_capabilities.py` solo se comparan las que tienen constante.
- **Tipos nativos por versión**: `native_type_since` debe coincidir con los `requires` del catálogo en los dos sentidos.
  Si una alternativa exige versión y no es `JSON`, `BOOLEAN` ni `UUID`, el test falla.
- **`test_concepts_spec.py`**: fija decisiones que R-2 no debe redescubrir; el lector describe el origen, no elige el
  destino. Ejemplos:
  - `NUMBER(9,0)` es decimal;
  - `RAW(16)` es binario;
  - `TINYINT(1)` es entero;
  - `DATE` de Oracle lleva hora;
  - `TINYINT` de SQL Server no tiene signo;
  - `timestamptz` de PostgreSQL es `local`.
- **`ValueError` sin código**: `_types` lanza `ValueError` a secas (1 en `canonical.py`, 7 en `capabilities.py`), y
  quedan en `ALLOWED_BUILTIN_RAISES` de `tests/unit/test_error_codes.py` como errores internos. Si en R-4 pasa a ser
  API, llevarán `InvalidArgumentError` con código.
- **Diagrama de capas**: sin cambios. `_types` cuelga de `migrate`. El generador mide 408 ficheros, pero el pie de
  figura de `docs/architecture.md` («405 ficheros, v9.2.1») se actualiza al cerrar 9.3.0, no aquí.
