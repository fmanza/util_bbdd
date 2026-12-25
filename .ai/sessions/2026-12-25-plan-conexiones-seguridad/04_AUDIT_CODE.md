# AUDIT_CODE: conexiones y seguridad (10.2.0)

**Veredicto: APROBADO CON CONDICIONES.** Las condiciones son los límites conocidos y lo no verificado, al final.

## Revisión independiente

Un segundo agente, solo lectura, en cuatro rondas. Todos los hallazgos están corregidos y tienen prueba. Los de Oracle, MySQL y MariaDB se han comprobado además en servidores reales.

| Ronda | Gravedad | Hallazgo | Corrección |
|---|---|---|---|
| 1 | Alta | Oracle, `read_only`: un comentario inicial podía ocultar la sentencia siguiente | La sentencia se separa por tokens y lo que no se reconoce se rechaza |
| 1 | Alta | MySQL y MariaDB async, `read_only`: varias sentencias en un texto quitaban la solo lectura | Se desactivan mientras dura la consulta |
| 1 | Alta | Oracle: el error del driver copia el `dsn` con su contraseña | Se oculta en el error, el log, el `repr` y `get_database_info()` |
| 1 | Media | Regresión: SQLite async podía quedarse en solo lectura tras superar el plazo | La consulta se interrumpe y la sesión se restaura siempre |
| 1 | Media | Regresión: el pool de SQL Server perdía una conexión devuelta mientras se cerraba | Se comprueba el cierre también después de devolverla |
| 1 | Baja | Regresión: `'REF-{n}'` con un negativo cambiaba el texto | Los textos entre comillas no se tocan |
| 1 | Baja | Regresión: varios hosts IPv6 entre corchetes en PostgreSQL | Se quitan los corchetes de cada uno |
| 2 | Alta | Oracle: `WITH FUNCTION` pasaba con el nombre entre comillas, tras un `\r` o en una subconsulta | Se busca en toda la sentencia |
| 2 | Media | Un `dsn` mal escrito seguía mostrando la contraseña | Se oculta todo lo anterior a la última `@` |
| 2 | Media | `x-{n}` sin separar si antes había unas comillas propias de un motor | Ante la duda se separa |
| 2 | Baja | `sanitize_error_message` tardaba un tiempo cuadrático | Longitudes limitadas |
| 3 | Alta | Oracle: `q'a…A'` se cerraba en la mayúscula | Se distinguen mayúsculas |
| 4 | Alta | Oracle: un nombre que empieza por una marca combinante no se reconocía | Todo carácter no ASCII cuenta como parte de un nombre |

En la última ronda, 1,5 millones de sentencias aleatorias comparadas con un segundo analizador: ninguna diferencia peligrosa.

## Comprobaciones

| Comprobación | Resultado |
|---|---|
| Suite unitaria completa | 10.729 correctas, 0 fallidas, 5 omitidas |
| `ruff check`, `ruff format`, `mypy` | Limpios |
| `gen_error_codes.py --check`, `gen_arquitectura_capas.py`, `zensical build --strict` | Correctos |
| Integración: PostgreSQL 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022 y Oracle 23 | 1.608 correctas a la primera. 25 casos fallaron y pasan al repetirlos: ver abajo |

Los 25 casos de integración que fallaron a la primera:

- 17, por ejecutar varias partes a la vez con bases del mismo nombre. En serie pasan.
- 8, porque piden una configuración propia: un usuario con permisos limitados (2) y un MariaDB con la CA de pruebas (6).

## Límites conocidos

- `read_only` y `validate_read_only` son una segunda barrera. Una consulta puede llamar a una función del servidor que escriba: hace falta un usuario sin permisos de escritura. SQL Server no tiene transacciones de solo lectura.
- Pool de SQL Server: si el servidor corta una conexión usada hace menos de 5 s, falla una consulta y la siguiente va bien.
- Oracle, `read_only`: se rechaza alguna consulta válida poco habitual, como una columna sin comillas llamada `function` seguida de otra palabra en `START WITH`.

## No verificado

- Oracle por TCPS con su propio listener (probado a través de un proxy TLS local) y el modo thick.
- HSQLDB con servidor real, PgBouncer y Oracle 11.
- La web (`util_bbdd_web`) con esta versión.
