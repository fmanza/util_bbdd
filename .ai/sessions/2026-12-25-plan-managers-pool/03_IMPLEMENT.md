# Managers y pool: IMPLEMENT

Los seis hallazgos están corregidos en commits locales, sobre la 10.5.0. La versión y la publicación quedan pendientes.

## Commits

| Commit | Qué corrige |
|---|---|
| `537ecd80` | COR-05: un solo pool y un solo Engine aunque se pidan a la vez |
| `91a0125f` | COR-17: el pool se cierra aunque falle el cierre del Engine |
| `dbfcd1a1` | COR-07: `read_only=True` ya no deshace cambios pendientes |
| `2843c4a1` | COR-09: cada hilo lee el catálogo de MariaDB y MySQL con su conexión |
| `493efc22` | FAC-1: `lock_timeout` en el Engine de SQLite |
| `c79e6916` | COR-16: `connection_status` correcto con pool |
| `57b2413f` | Documentación |
| `04a5f570`, `6cac6a30`, `61218f31` | Primera revisión |
| `661551aa`, `33586a92` | Segunda revisión |
| `be6d5d84`, `dd1173af`, `d5afb88f` | Tercera revisión |
| `9d946c99` | Cuarta revisión |

## Diferencias con el plan

- **Dos turnos en lugar de uno** en el manager async: uno para el pool o la conexión y otro para el Engine. Con uno solo, `close("graceful")` y una tarea con conexión que pedía el Engine se esperaban entre sí.
- **`close()` no espera sin límite** a una apertura. Pasado `close_timeout`, la descarta y deja libre el turno.
- **`connect_timeout` cubre toda la conexión async de MySQL y MariaDB** (al crear un pool, multiplicado por `pool_size`). No estaba en el plan. Al compartir la apertura, un servidor que acepta la conexión y no contesta bloqueaba todas las consultas.
- **El Engine se cierra el último**, para que cancelar `close()` no deje el pool abierto.

## Límites que quedan, documentados

- `read_only=True` no detecta los cambios pendientes en SQL Server ni en MariaDB síncrono; en MySQL y MariaDB, si la escritura devuelve filas (`INSERT … RETURNING`); en PostgreSQL 9.6 síncrono; ni en PostgreSQL síncrono con la transacción ya anulada.
- En Oracle async, si el servidor acepta la conexión de red y no contesta, la espera no tiene límite. `connect_timeout` se aplica a cada dirección, y limitar el total rompería la conmutación por error de un RAC.
- Las claves foráneas del Engine de SQLite se activarán en la próxima MAJOR (D-3).
