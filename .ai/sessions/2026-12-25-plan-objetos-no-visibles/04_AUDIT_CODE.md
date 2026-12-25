# AUDIT_CODE

Dos pasadas de una revisión independiente. Lo dudoso se midió después en servidores reales.

**Resultado: APROBADO.** Las dos pasadas dieron GO_CONDICIONAL. Lo que pedían está corregido; esas últimas correcciones están probadas, pero
no han tenido una tercera revisión.

## Hallazgos

| Gravedad | Hallazgo | Estado |
|---|---|---|
| Alta | MySQL y MariaDB: con permiso por columnas, el script quitaba las columnas ocultas y sus índices | Corregido |
| Media-alta | SQL Server: con solo `EXECUTE` no se ven las funciones que devuelven tablas | Corregido |
| Media | SQL Server: `DENY VIEW DEFINITION` en el schema, la base o el servidor | Corregido, salvo usuarios de un grupo de Windows |
| Media | MariaDB con solo `SELECT`: claves foráneas con `ON DELETE` como modificadas, también con URL `mysql+…` | Corregido |
| Media | Claves foráneas ocultas con nombre generado, entre motores distintos | Corregido |
| Media | MySQL: comodines, nombres escapados, mayúsculas y `REVOKE` parcial | Corregido |
| Baja | Tabla nueva con una clave foránea oculta: salía sin ella y sin aviso | Corregido |
| Baja | Oracle: `DROP ANY PROCEDURE` no enseña las rutinas | Corregido |
| Baja | Si `SHOW GRANTS` falla, no se detectan las columnas ocultas | Se acepta: si no, no se compararía ninguna tabla |

## Comprobaciones

| Qué | Resultado |
|---|---|
| Suite sin motores | 10.972 pasan, 0 fallan y 5 se omiten |
| `mypy` (477 ficheros), `ruff check`, `ruff format --check`, `zensical build --strict` | Sin errores |
| Mismo schema con el administrador y con usuarios limitados | Sin diferencias ni `DROP`: 8 usuarios en SQL Server, 5 en MySQL, 5 en MariaDB y 4 en Oracle 23 |
| Permisos calculados frente a lo que ve el usuario (MySQL y MariaDB) | 17 casos: nunca dice que lo ve todo si no es así |
| Integración de `metadata` y `comparar` | SQL Server 2022, MySQL 8.4, MariaDB 11.4, Oracle 23 y PostgreSQL 17: sin fallos |
| Coste por lado | MariaDB con 300 tablas, 42 ms; Oracle, 36 ms con privilegios y 115 ms sin ellos |
| Oracle 11 | Solo el SQL nuevo, ejecutado en `sqlplus` |

La integración de `bulk`, `dump` y `doc` se ejecutó con el primer commit de `bulk`; lo corregido después solo toca `comparar` y
`metadata/visibility.py`. En Oracle, 6 pruebas de `metadata` y `comparar` fallaron con el usuario `system`; repetidas con un usuario
normal, pasan.

No comprobado: Azure SQL, HSQLDB, grupos de Windows, `lower_case_table_names` distinto de 0 en un servidor y la web con esta versión.
