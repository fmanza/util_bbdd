# TRAZABILIDAD

- id: 2026-12-25-plan-perdida-de-datos
- rama: fix/perdida-de-datos-10-1-0, desde `c586f4fa` (PR #65)
- skill: hotfix
- fase: VERSION (publicada en v10.1.0, 2026-12-25)

## Resumen de lo ejecutado

- Lectura del código afectado, sus llamantes y sus pruebas.
- Pruebas en contenedores desechables, ya eliminados: PostgreSQL 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022 y Oracle 23.
- Prototipos sin tocar el código: SAVEPOINT de BK-03, `autocommit` de CON-6, clave como texto de BK-04 y validación de BK-02 (1.639 pruebas de `bulk` correctas).
- Dos hallazgos nuevos: BK-16 y BK-17.
- Cinco commits de corrección y uno de documentación y versión (10.1.0). Revisión independiente con diez hallazgos, corregidos.
- Después, los dos fallos anteriores con `CHAR` (PostgreSQL y `preview` de Oracle): suite completa, 10.460 correctas, 0 fallidas y 1.543 omitidas.

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado, D-1 a D-4 con la opción recomendada |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | GO_CONDICIONAL |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | APROBADO CON CONDICIONES |
| [scripts/](scripts/) | Reproducciones. Leen la contraseña de un `pw.txt` que no se guarda |

## Directrices para Futuras IAs

- **[bulk]**: en PostgreSQL, `CHAR` sin longitud es `CHAR(1)`; para comparar sin recortar hay que usar `BPCHAR`.
- **[bulk]**: un tipo nuevo en `PostgresCopyStrategy._BINARY_SAFE` necesita un conversor binario en psycopg (`test_the_driver_can_write_every_binary_type`); si no lo tiene, va en `_DUMP_AS`.
- **[bulk]**: Oracle solo iguala los espacios de relleno si los dos lados son `CHAR`; una colección `ODCIVARCHAR2LIST` no lo es.
- **[bulk]**: util_bbdd_web llama directamente a `count_matches`, sin `TableCoercer`.
- **[dump]**: `DumpConfig.tables` admite vistas y nombres con otra caja; no se puede validar contra `table_names`.
- **[dump]**: el `Inspector` de SQLAlchemy no da `ON DELETE` en las FK de columna de SQLite; `PRAGMA foreign_key_list`, sí.
- **[connection]**: `mariadb.ConnectionPool` reinicia la sesión y deja `autocommit` en el valor del servidor; hay que fijarlo en cada préstamo, con SQL: `conn.autocommit = False` compara con un estado antiguo y no siempre envía la sentencia.
- **[bulk]**: `_support/key_values.py` es el punto canónico de «qué fila corresponde a una clave»; `None` es «ninguna». `TableCoercer.matching_keys` solo toca columnas de la PK.
- **[bulk]**: el texto con el que se guarda un `float` depende del driver, no solo del motor (`mssql-python` ≠ `pymssql`).
- **[SQLAlchemy 2.1]**: `Float` no hereda de `Numeric`.
- **[dump]**: el orden de tablas sale de las FK del origen; para vaciar cuentan las del destino (`_cleanup.py`, `_children_first`).
- **[PostgreSQL]**: `SAVEPOINT` falla en `AUTOCOMMIT`.
- **[tests]**: `tests/integration` no se puede lanzar para varios motores a la vez: las pruebas entre motores comparten nombres de base. Los dorados de Oracle piden el usuario `bench`; `test_dump_same_server.py`, `system`.

## Veredicto

APROBADO CON CONDICIONES. Nada publicado.
