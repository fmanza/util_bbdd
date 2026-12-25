# AUDIT_CODE

Dos pasadas de una revisión independiente sobre `git diff origin/develop..HEAD`, incluidos los dos commits del bloque 2.

**Resultado: APROBADO.** La primera pasada dio GO_CONDICIONAL, con dos hallazgos que bloqueaban. La segunda dio GO.

## Hallazgos

| Id | Gravedad | Hallazgo | Resuelto en |
|---|---|---|---|
| H1 | Bloqueaba | Una columna `geography` o `hierarchyid` dejaba toda la tabla sin la marca `<expresión>` | `e9f0a4a7` |
| H2 | Bloqueaba | El script comentaba una columna, pero quitaba el índice, el `CHECK` o la FK que la usan | `8b4d727c` |
| R1, R2 | Media | Lo mismo con vistas, rutinas y otras columnas calculadas | `1716c868` |
| H5 | Menor | Tabla nueva que referencia a otra que queda comentada | `8b4d727c` |
| H7 | Menor | `changes.md` daba por cambiadas las vistas y rutinas al conceder el permiso | `6c88fe55` |
| H8 | Menor | Cierre forzado del pool de Oracle: fallaba si el primero acababa tarde | `e02752eb` |
| H10, R5, R6 | Menor | Marca dentro de un literal; prudencia excesiva si solo falta el `DEFAULT` | `8b4d727c`, `1716c868` |
| H3 | Descartado | Índice sobre `GEOMETRY` en MySQL: MySQL 8.4 y MariaDB 11.4 lo admiten | — |

`dd505fde` corrige cuatro pruebas de `test_mysql_engine_registration.py` que daban por bueno el fallo de COR-02. El plan no las listaba.

Se aceptan tres casos que fallan al ejecutar el script sin perder nada, salvo el `DEFAULT` de una columna que se iba a quitar: el
comentario de una columna que ha quedado comentada, un ciclo de tablas nuevas y quitar una columna cuyo índice se conserva.

## Comprobaciones

| Qué | Resultado |
|---|---|
| Suite sin motores | 10.976 pasan, 0 fallan y 1.679 se omiten |
| `mypy` (476 ficheros), `ruff check`, `ruff format --check`, `zensical build --strict` | Sin errores |
| SQL Server 2022 | 106 pasan |
| Oracle 23 | 119 pasan; el cierre del pool, repetido tras H8 |
| MySQL 8.4 y MariaDB 11.4 | 90 pasan |
| PostgreSQL 17 | 161 pasan |
| `characterization` | 23 pasan (SQLite, SQL Server y PostgreSQL) |
| Script de `comparar` sin nada ilegible | Idéntico al anterior en 5000 comparaciones aleatorias, en los siete dialectos |
| Pruebas nuevas con el código de la 10.3.0 | Fallan 36 |

Oracle, MySQL, MariaDB, PostgreSQL y `characterization` se ejecutaron antes de `1716c868`, que solo toca el script de `comparar`.

No comprobado: `characterization` en Oracle, MySQL y MariaDB; un plan con `GEOMETRY` ejecutado en PostGIS.
