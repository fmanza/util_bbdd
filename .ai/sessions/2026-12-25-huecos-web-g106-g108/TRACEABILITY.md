# TRAZABILIDAD

- id: 2026-12-25-huecos-web-g106-g108
- rama: feat/huecos-web-g106-g108, desde `v10.2.0` (PR #69)
- skill: new-feature
- fase: VERSION (10.3.0)

## Petición

Llevar a la librería los huecos G106 a G108, que util_bbdd_web resolvía por su cuenta
(`docs/plan/UTIL_BBDD_GAPS.md` de la web).

## Decisión

Cambia D-4 de `2026-12-25-plan-conexiones-seguridad` (solo documentar el límite): `validate_read_only` rechaza también las
funciones conocidas que una transacción de solo lectura no frena. La lista no es completa y así se documenta.

## Resumen de lo ejecutado

| Hueco | Cambio | Dónde |
|---|---|---|
| G106 | Orígenes externos de SQL Server y sentencia pegada a un número. El resto (texto sin cerrar, segunda sentencia sin `;`) salió en la 10.2.0 | `validators/read_only.py` |
| G107 | Funciones de PostgreSQL con efectos fuera de la transacción o que ejecutan SQL escrito en un texto. Los comentarios ejecutables de MySQL salieron en la 10.2.0 | `validators/read_only.py` |
| G108 | `BULK_PREVIEW_REPEATED_TARGET` | `bulk/preview.py` |

## Verificación

- SQL Server 2022 y PostgreSQL 17 reales, en contenedores desechables ya eliminados: qué ejecuta cada servidor frente a lo que
  acepta `validate_read_only`. Lectura de comentarios, también en MySQL 8.4 y MariaDB 11.4. Oracle, sin probar.
- PostgreSQL 17 con extensiones: 102 de 2767 funciones del catálogo rechazadas por la lista.
- Suite completa (Windows, Python 3.15.3): 10815 passed, 5 skipped, 0 failed en `tests/` sin `tests/integration`; mypy, ruff y `zensical build --strict` limpios.
- Pruebas de SQL libre y carga de la web 3.18.6 con esta librería: 278 correctas (antes de pasar la rama a la 10.2.0).

## Sigue sin cubrir

- Funciones propias de cada base, de otras extensiones y de los motores distintos de PostgreSQL y SQL Server.
- `BulkCrud` sin `preview`: con dos columnas hacia la misma se queda con la última, sin avisar.

## Directrices para Futuras IAs

- **[validators]**: `_POSTGRESQL_FUNCTIONS` y `_TSQL_EXTERNAL_SOURCES` (`validators/read_only.py`) son el punto canónico de las
  funciones prohibidas. Solo van las que una transacción de solo lectura no frena; `nextval`, `setval` y `lo_create` ya fallan.
- **[validators]**: `pg_notify` se acepta: solo avisa con `commit`, y `read_only=True` termina siempre en `rollback`.
- **[sqlglot]**: en T-SQL, `0x1PRINT` sale como `IDENTIFIER`, igual que `[0x1PRINT]`. Solo se distinguen por lo que ocupa el token en
  el texto.
- **[SQL Server]**: un importe (`$1`, `€1`, incluso `€` solo) o un número acaban donde empieza la palabra siguiente:
  `SELECT €SELECT 2` son dos sentencias.
- **[bulk]**: los destinos repetidos se cuentan sobre las columnas que se envían (`repeated_targets`), después de resolver
  mayúsculas y mapeo.

## Veredicto

GO.
