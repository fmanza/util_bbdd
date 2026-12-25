# TRAZABILIDAD

- id: 2026-12-25-plan-conexiones-seguridad
- rama: fix/conexiones-seguridad-10-2-0, desde `d5be3efb`
- skill: hotfix y security-review
- fase: PLAN, AUDIT_PLAN, IMPLEMENT, AUDIT_CODE y VERSION

## Resumen de lo ejecutado

- Los 29 hallazgos contrastados con la 10.1.0: 26 reproducidos (9 en servidores reales) y 3 por lectura.
- Plan aprobado con la opción recomendada en D-1 a D-9.
- Nueve commits de corrección, uno de pruebas y uno de documentación.
- Revisión independiente en cuatro rondas, con cuatro commits de corrección y uno de prueba: [04_AUDIT_CODE.md](04_AUDIT_CODE.md).
- Contenedores desechables, ya eliminados: PostgreSQL 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022 y Oracle 23.

## Artefactos

| Artefacto | Estado |
|---|---|
| [01_PLAN.md](01_PLAN.md) | Aprobado |
| [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md) | GO_CONDICIONAL |
| [03_IMPLEMENT.md](03_IMPLEMENT.md) | Hecho |
| [04_AUDIT_CODE.md](04_AUDIT_CODE.md) | Ver veredicto |

## Directrices para Futuras IAs

- **[SQL]**: una expresión regular con `.*?` seguida de más patrón puede alargar un comentario hasta otro cierre posterior y saltarse lo que hay en medio. Para decidir si una sentencia es segura, separa por tokens y rechaza lo que no se reconozca (`executors/_read_only.py`, `_oracle_tokens`).
- **[Oracle]**: un comentario `--` solo acaba en `\n`; un `\r` suelto no lo cierra. `WITH FUNCTION` puede confirmar en una transacción autónoma aunque la transacción sea de solo lectura, y vale en una subconsulta con el hint `WITH_PLSQL`.
- **[aiomysql]**: activa siempre varias sentencias por texto, sin opción para evitarlo. Se cambia después con `COM_SET_OPTION` (`set_multi_statements`).
- **[MySQL y MariaDB]**: el DDL confirma la transacción; para que no se ejecute hace falta la **sesión** en solo lectura.
- **[aiosqlite]**: cancelar la tarea no para la consulta en su hilo; hay que llamar a `interrupt()`. SQLite interrumpe también las sentencias nuevas mientras quede alguna a medias: cierra antes el cursor.
- **[asyncio]**: la limpieza de una conexión va en `run_to_completion` (`_core/async_cleanup.py`), con `CLEANUP_TIMEOUT_SECONDS` en cada paso que habla con el servidor.
- **[pools]**: el pool de SQL Server es propio de la librería. Quien devuelve una conexión tiene que mirar `_closed` después de dejarla en la cola, no solo antes.
- **[secretos]**: `_core/sanitize.py` es el punto canónico. Si el error del driver copia la cadena de conexión, no lo encadenes (`from None`) ni registres su traza.
- **[query]**: en `x-{n}`, ante la duda se separa: un espacio de más en un texto cambia un valor, pero `--` deja sin efecto el `WHERE`.
- **[tests]**: una prueba de seguridad se escribe primero contra el código anterior: comprueba que falla. `pyproject.toml` antepone el `src` de la rama, así que para probar otra versión hay que copiarla entera, con sus pruebas.
- **[tests de integración]**: `UTIL_BBDD_TEST_MARIADB_URL` tiene que empezar por `mariadb+pymysql://`. Con `mysql+pymysql://` se prueba el dialecto de MySQL contra MariaDB y falla la lectura de índices.
- **[Windows]**: Git Bash convierte la `/` de `sqlplus / as sysdba` en una ruta; usa `MSYS_NO_PATHCONV=1` en ese comando.

## Veredicto

Ver [04_AUDIT_CODE.md](04_AUDIT_CODE.md).
