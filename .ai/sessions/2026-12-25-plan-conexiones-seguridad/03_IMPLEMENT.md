# IMPLEMENT

Plan: [01_PLAN.md](01_PLAN.md). Decisiones D-1 a D-9: la opción recomendada. Cada corrección tiene una prueba que falla con el código anterior.

## Cambios

| Commit | Hallazgos |
|---|---|
| `security(connection)`: `dsn` de Oracle y `tls_mode` | CON-2 |
| `fix(connection)`: pool de SQL Server | CON-1 |
| `security(query)`: consultas de solo lectura | COR-04, COR-08 |
| `fix(query)`: limpieza al cancelar | COR-03 |
| `security(connection)`: opciones TLS | CON-3, CON-4, CON-15 |
| `security`: contraseñas y valores de filas | CON-5, COR-15, DC-13, DC-15, N-1 |
| `security(doc)`: nombres del catálogo en las salidas | DC-3/ANA-06, DC-4, DC-16, COR-19, CMP-10, CMP-13 |
| `fix(connection)`: pools y parámetros | CON-7 a CON-14, CON-16 |
| `fix(query)`: número negativo tras un signo | COR-12 |
| `fix(security)`: hallazgos de la revisión independiente | Ver [04_AUDIT_CODE.md](04_AUDIT_CODE.md) |

## Diferencias con el plan

- **COR-08, PostgreSQL**: modo *pipeline* de psycopg en vez de sentencia preparada. También admite una sola sentencia, y no deja nada preparado en la conexión, así que no falla tras un `ALTER TABLE`. Con PgBouncer no está probado.
- **COR-08, MySQL y MariaDB async**: aiomysql admite varias sentencias en un texto. Se desactiva durante la consulta con `COM_SET_OPTION`.
- **CMP-10**: el arreglo está en `SqlSyntax.t()`, que pone los parámetros en una línea, y no en cada llamada. Cubre también el aviso de cambio de tipo de SQLite, que el plan no citaba.
- **COR-12**: está en `query/`, no en `validators/`.

## Tiempos

Mediana, servidor local, 10.1.0 y rama:

| Operación | Antes | Después |
|---|---|---|
| Pool de SQL Server, ida y vuelta: pymssql | 1,79 ms | 2,98 ms |
| Lo mismo con pyodbc | 1,48 ms | 1,85 ms |
| Lo mismo con mssql-python | 2,07 ms | 2,16 ms |
| `read_only`, PostgreSQL | 3,11 ms | 3,04 ms |
| `read_only`, MySQL | 5,15 ms | 6,41 ms |
| `read_only`, MariaDB | 4,02 ms | 5,80 ms |
