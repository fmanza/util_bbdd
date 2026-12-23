# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-22-plan-correcciones-modulos
- fecha: 2026-12-22 a 2026-12-23
- rama: una por módulo (`feat/bulk-9.5.0` …), encadenadas; publicación con `release/X.Y.Z`
- skill: new-feature y version-closure
- fase: VERSION de 9.9.0 (`doc`)

## Solicitud recibida
- «Preparar un plan y audit_plan, por módulo y fasear. Cada módulo una única versión.»
- «Implementar y preguntar para las decisiones»
- «Prepara la publicación»

## Versiones

| Módulo | util_bbdd | Estado |
|---|---|---|
| `bulk` | 9.5.0 | Publicada (2026-12-23); web 3.9.0, publicada |
| `dump` | 9.6.0 | Publicada (2026-12-23) |
| `migrate` | 9.7.0 | Publicada (2026-12-23) |
| `comparar` | 9.8.0 | Publicada (2026-12-23) |
| `doc` | 9.9.0 | Preparada; se publica solo con confirmación expresa |

## Verificación de 9.5.0

- ruff, `ruff format --check`, mypy (420 ficheros) y `zensical build --strict`: limpios.
- Pruebas unitarias: 8934 passed, 7 skipped, 0 failed.
- Integración contra PostgreSQL, MySQL, MariaDB, SQL Server y Oracle 23: 925 passed; 18 no pasaron en la pasada en
  paralelo. Ocho eran choques entre procesos sobre las mismas bases y pasan en serie. Diez son del banco y fallan igual en
  9.4.0: cinco de TLS con CA propia (el MariaDB no la tenía) y cinco dorados de Oracle (esperan el esquema `bench`).
- Sin probar: `mssql_python`, Oracle por TCPS, Oracle `EXTENDED` y Oracle 11.
- El wheel se instala en un entorno limpio y da la versión 9.5.0.

## Verificación de 9.6.0

- ruff, `ruff format --check`, mypy (421 ficheros) y `zensical build --strict`: limpios.
- Pruebas unitarias: 8961 passed, 7 skipped, 0 failed.
- Integración contra los cinco motores, en un solo proceso: 987 passed, 42 skipped y 10 fallos del banco, los mismos que en
  9.5.0 (cinco de TLS con CA propia y cinco dorados de Oracle). En un solo proceso no hay choques.
- Sin probar: `mssql_python`, Oracle por TCPS, Oracle `EXTENDED` y Oracle 11.

## Verificación de 9.7.0

- ruff, `ruff format --check`, mypy (427 ficheros) y `zensical build --strict`: limpios.
- Pruebas unitarias: 9057 passed, 7 skipped, 0 failed.
- Integración contra los cinco motores, en un solo proceso: 1013 passed, 42 skipped y los 10 fallos del banco de 9.6.0. Los
  cinco dorados de Oracle pasan con el usuario `bench`; quedan los cinco de TLS con CA propia de MariaDB.
- Sin probar: `mssql_python`, Oracle por TCPS, Oracle `EXTENDED` y Oracle 11.

## Verificación de 9.8.0

- ruff, `ruff format --check`, mypy (431 ficheros) y `zensical build --strict`: limpios.
- Pruebas unitarias: 9118 passed, 7 skipped, 0 failed.
- Integración contra los cinco motores: 1040 passed y 23 fallos en la primera pasada. Dieciocho eran dorados de metadatos
  sin regenerar tras añadir `IndexMeta.definition` y `ColumnMeta.extra`; se regeneraron, se comprobó que la única diferencia
  son esos dos campos y pasan. Los otros cinco son los de TLS con CA propia de MariaDB (banco).
- Sin probar: `mssql_python`, Oracle por TCPS, Oracle `EXTENDED` y Oracle 11.

## Verificación de 9.9.0

- ruff, `ruff format --check`, mypy (434 ficheros) y `zensical build --strict`: limpios.
- Pruebas unitarias: 9148 passed, 7 skipped, 0 failed.
- Integración contra los cinco motores: 1068 passed y 15 fallos en la primera pasada. Diez eran dorados sin regenerar (cuatro
  de DDL y seis de documentos). Se revisó su diff: el DDL gana claves, índices e identidad, y no se pierde ninguna fila.
  Los otros cinco son los de TLS con CA propia de MariaDB (banco).
- Sin probar: `mssql_python`, Oracle por TCPS, Oracle `EXTENDED` y Oracle 11.

## Directrices para Futuras IAs
- **[doc/dorados]**: `test_doc_matches_golden` coloca en la tabla las filas que el HTML lleva como datos (`_with_rows`); sin
  eso el dorado dejaría de vigilar «Todas las tablas y columnas».
- **[metadata/dorados]**: un campo nuevo en `metadata/model.py`, aunque sea opcional, obliga a regenerar
  `tests/fixtures/metadata_golden` (`UTIL_BBDD_UPDATE_GOLDEN=1`); solo lo detecta la integración, no el CI.
- **[pruebas/oracle]**: los dorados de `tests/integration/metadata/characterization` necesitan que
  `UTIL_BBDD_TEST_ORACLE_URL` conecte con el usuario `bench`; con otro fallan aunque el código esté bien.
- **[bulk/lectura]**: `util_bbdd.bulk.read_tabular` e `iter_tabular` son el punto único para leer CSV y Excel sin deducir
  tipos; la conversión al tipo de la columna la hace `BulkCrud` (`ExecutionOptions.coerce_to_table`).
- **[connection/identidad]**: `target_identity` dice si dos conexiones van a la misma base, sin conectar ni incluir
  usuario ni secretos.
- **[rendimiento]**: el responsable pide que toda mejora de rendimiento se mida y se le consulte antes de aplicarla o
  descartarla.
- **[ramas]**: cada rama de módulo parte de la anterior. Tras publicar una versión hay que llevar `main` a la rama
  siguiente antes de preparar la suya.

## Veredicto final
9.9.0 lista para publicar; con ella termina el plan en la librería.
