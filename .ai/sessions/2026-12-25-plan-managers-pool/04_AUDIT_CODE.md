# Managers y pool: AUDIT_CODE

**Veredicto: GO_CONDICIONAL.** El código está listo, sobre la 10.5.0. Falta la PR a `develop` con el CI en verde.

## Revisión independiente

Un revisor distinto del autor hizo cuatro pasadas y demostró con guiones casi todos sus hallazgos.

| Pasada | Hallazgos | Resultado |
|---|---|---|
| 1 | 7: cuatro regresiones (`close()` sin fin, bloqueo entre `close("graceful")` y el Engine, pool perdido al cancelar `close()`, error de catálogo tapado), PostgreSQL 9.6, `RETURNING` y `SAVEPOINT` | 5 corregidos, 2 documentados |
| 2 | 5: el manager quedaba bloqueado tras descartar una apertura, y cuatro casos menores | Corregidos |
| 3 | 2: una apertura colgada bloqueaba las consultas siguientes; pool abierto al cancelar | Corregidos; Oracle async, documentado |
| 4 | 3 menores: error 2003 perdido, plazo del pool mal descrito, `close(inf)` | Corregidos, sin una quinta pasada |

## Pruebas

| Comprobación | Resultado |
|---|---|
| Suite completa sobre la 10.5.0, en dos partes | 5711 y 5394 pasan; 1745 y 3 omitidas |
| PostgreSQL 17, MariaDB 11.4 y MySQL 8.4 reales, sobre la 10.5.0 | 31, 30 y 33 pasan |
| Suite completa, en dos partes (código de `dd1173af`) | 5711 y 5326 pasan; 1687 y 3 omitidas |
| Pruebas que dependen de los ficheros de `9d946c99` | 1707 pasan, 1 omitida |
| PostgreSQL 17 real (código de `33586a92`) | 29 pasan |
| MariaDB 11.4 y MySQL 8.4 reales (código de `dd1173af`) | 30 y 33 pasan |
| MariaDB 11.4 y MySQL 8.4 reales, selección (código de `9d946c99`) | 9 y 11 pasan |
| Oracle 23 real, sobre `develop` con la PR 75 | 29 pasan |
| Estrés de 500 secuencias de apertura, cierre y cancelación (código de `661551aa`) | Ningún pool abierto |

Las pruebas de regresión de cada hallazgo corregido fallan con el código anterior, salvo las de la cuarta pasada, que no se han ejecutado contra él.

## Sin probar

- SQL Server y HSQLDB reales.
- La apertura simultánea y los hilos del catálogo (COR-05 y COR-09) con motores reales: solo con SQLite y drivers simulados.
- `tests/integration/metadata/characterization`, excluida por usar un fichero fijo compartido con otras sesiones.
