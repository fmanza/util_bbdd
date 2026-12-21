# Notas del límite por fila de MariaDB/MySQL

## Commits

| Commit | Qué |
|---|---|
| `a62f3343` | PLAN + AUDIT_PLAN y la sonda `scripts/sonda_fila.py` |
| `0fd3fd84` | `fix(migrate)`: modelo y ajuste (`transformers/_mariadb_row_size.py`), opción `mariadb_row_size`, puerta, pruebas y documentación |

## Decisiones aplicadas (D-1 a D-5, todas a)

- **D-1**: ajustar. Las columnas candidatas pasan a `TEXT`/`BLOB` hasta que cabe (`TYPE_ROW_SIZE_TEXT`, `WARNING`).
  Si no cabe, `TABLE_ROW_TOO_LARGE`.
- **D-2**: los dos límites. El A (65535 bytes) siempre; el B (página) solo con `engine` InnoDB (sin distinguir
  mayúsculas).
- **D-3**: `mariadb_row_size="fit" | "warn"`, `"fit"` por defecto. Un valor no válido da
  `MIGRATE_ROW_SIZE_POLICY_INVALID`.
- **D-4**: `TEXT`/`BLOB`, sin `CHECK`. El ` CHARACTER SET` de la columna se mantiene (`TEXT CHARACTER SET utf8mb4`).
- **D-5**: un commit `fix(migrate)`; la opción va en `### Added` y la corrección en `### Corregido`.

## Detalles de diseño

- **Severidad de `TABLE_ROW_TOO_LARGE`**: `ERROR` si pasa del límite A, que es absoluto. Con el límite B es `ERROR`
  con `"fit"` y `WARNING` con `"warn"`, porque depende de la configuración del servidor (página, modo estricto). Un
  `ERROR` impide `MigrationPlan.execute`, y quien elige `"warn"` puede tener otro servidor.
- **`proposals` con `"warn"`**: las columnas que `"fit"` pasaría a `TEXT`/`BLOB`, por ordinal, para que la web o el
  usuario las elijan con `column_overrides`. Con `"fit"` va vacío.
- **Orden**: primero se cumple A con la candidata que más libera en A; después B con la que más libera en B. Solo
  cuentan las ganancias positivas: hacia MySQL un `VARCHAR` no pasa a `TEXT` por la página (cuestan 41 los dos), y
  un `CHAR(10)` latin1 tampoco en MariaDB (10 frente a 21).
- **Tipos desconocidos** (`GEOMETRY`, `POINT`, `FOO`): cuestan como un `LONGBLOB` (12 en A; 21 o 41 en B).
- **Punto de llamada**: `_build_plan`, tras `align_fk_types` y antes de las vistas. Las columnas de FK y las
  referenciadas no son candidatas, así que la alineación de tipos de FK no se rompe.

## Puerta

- Las sondas hacia MariaDB/MySQL usan `mariadb_row_size="warn"` (`_gate.probe_snapshot`), así que siguen midiendo el
  tipo de cada columna. Los 58 casos de `SONDAS` de Oracle, PostgreSQL y SQL Server ganan un `ERROR`
  `TABLE_ROW_TOO_LARGE`, porque la tabla de sondas pasa de 65535 bytes. Las de MariaDB/MySQL como origen caben.
- El juego nuevo `mariadb_row_size=fit` (40 casos) fija el ajuste: la tabla `SONDAS` cabe pasando 1 columna a `TEXT`
  (3 desde SQL Server).
- `ir_plans.json` y los dorados de IR no cambian: las tablas reales del banco caben.

## Verificación

- `ruff check`, `ruff format` y `mypy src tests/unit/test_protocol_conformance.py` (429 ficheros) sin incidencias.
- Suite completa: 9273 passed, 863 skipped (`build/logs/limite_fila_pytest.txt`).
- Banco con v2 y con v1: 153 passed en cada motor (`build/logs/limite_fila_banco_v{1,2}.txt`). Son las 149 de D-6
  más las 4 combinaciones de `test_migrate_row_size_e2e.py`.
- `test_migrate_row_size_e2e.py`:
  - 160 tablas aleatorias (40 por motor y charset) junto a los dos límites;
  - el modelo coincide con `CREATE TABLE` en todas;
  - todas las tablas ajustadas se crean.
- Con `PAGE_LIMIT` subido a 8150 la prueba falla en MariaDB: detecta un modelo equivocado.
- `zensical build --strict` sin avisos (`build/logs/limite_fila_zensical.txt`).

## Incidencia del banco

La primera ejecución de la integración dio 29 fallos y 19 errores. El contenedor `util_bbdd_bench_mssql` se había
parado con el código 137 hacia las 13:00, cuando se arrancó `util_bbdd_bench_oracle_ext` para la prueba EXTENDED. La
VM de Docker tiene 8 GB y entonces usaba swap. Se volvió a arrancar SQL Server (sano en 30 s) y la ejecución siguiente
pasó entera. Para la próxima vez: arrancar el Oracle EXTENDED solo con memoria libre suficiente, o parar antes otro
contenedor.
