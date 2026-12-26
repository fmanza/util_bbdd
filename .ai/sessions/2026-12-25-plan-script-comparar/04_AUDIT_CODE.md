# AUDIT_CODE: script SQL y comparación (10.7.0)

**Veredicto: APROBADO CON CONDICIONES.** El revisor aprueba el código. La condición es repetir la suite sobre la versión que se
publique, con el bloque 5 dentro.

## Revisión independiente

Un segundo agente, solo lectura, en varias pasadas.

| # | Gravedad | Hallazgo | Corrección |
|---|---|---|---|
| 1 | Alta | Regresión: tras un rango (`1..ventas.f()`) no se quitaba el schema propio | Los dos puntos de un rango no cuelgan un nombre de otro, en PostgreSQL y Oracle |
| 2 | Media | Una cabecera como `v(a)AS` o `"a""b"` daba dos cabeceras: la vista se eliminaba y no se creaba | En SQL Server y SQLite la sentencia va entera si empieza por `CREATE` |
| 3 | Media | Un `CHECK` o una columna calculada con una función nueva se quitaba y no se podía volver a crear | La función nueva va antes, con las que ella usa |
| 4 | Media | Un apóstrofo en `q'[…]'` o en un comentario dentro de otro descolocaba el resto | Patrones por motor |
| 5 | Media | Regresión: una clave del origen hacia el schema destino salía siempre como modificada | En el origen, el schema destino cuenta como propio |
| 6 | Media | Una clave a `archivo_dev` se quita y la nueva puede fallar | Decisión D-3: documentado en la guía |
| 7 | Baja | `CREATE OR ALTER` podía ir en un `CREATE` del cuerpo; índices que acaban en `--`; expresiones de MySQL 5.7; `_utf8mb4` dentro de un texto | Corregidos |
| 8 | Baja | Un alias llamado como el schema origen | Documentado en la guía |

La segunda pasada encontró cuatro fallos en esas correcciones, también corregidos: tiempo cuadrático al quitar el schema (27 s en
una definición de 304 KB), funciones adelantadas por una coincidencia de texto, funciones nuevas que llaman a otras y `otra..t` de
SQL Server tomado por un rango. La tercera pasada los da por cerrados y aprueba. Su único hallazgo a corregir, el tiempo de generar
el script con cientos de funciones nuevas, también está corregido: 1.500 funciones en cadena, 1,4 s.

Al probar en Oracle 23 salió otro fallo, anterior a este cambio: al cambiar la expresión de una columna calculada, se perdía su tipo.
Corregido. Al revisar esos dos últimos arreglos salieron otros tres fallos, también corregidos:

- Las sobrecargas de PostgreSQL se escribían juntas, aunque una llamara a otra.
- Un cambio de tipo de una columna calculada de Oracle daba ORA-54027 (anterior a este cambio).
- Una llamada dentro de `ARRAY[f(x)]`, o entre corchetes sin saber el motor, dejó de reconocerse al corregir los alias entre comillas.

## Comprobaciones

| Comprobación | Resultado |
|---|---|
| Suite completa sobre la 10.6.0 | 11.314 correctas, 0 fallidas |
| `ruff check`, `ruff format`, `mypy`, `gen_arquitectura_capas.py`, `zensical build --strict` | Limpios |
| Aplicar el script y volver a comparar (`test_comparar_roundtrip.py`) | Correcto en PostgreSQL 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022 y Oracle 23 |
| Casos del plan, en los mismos motores | Correctos, salvo los límites que describe la guía |
| Con el bloque 5 | Fusión de prueba: solo choca `CHANGELOG.md`; unitarias de `migrate`, 3.329 correctas |

## Rendimiento

PostgreSQL, 1.000 tablas con una clave foránea cada una, mediana de 3 pasadas: 0,31 s sin la lectura nueva y 0,37 s con ella.

## No verificado

Oracle 11, SQL Server 2016 a 2019 y Azure, MySQL 5.7, PostgreSQL 18, HSQLDB, una base de SQL Server que distinga mayúsculas y
`util_bbdd_web` con esta versión.
