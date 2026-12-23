# INSTANTÁNEA DEL CONTEXTO

- **Librería**: `develop` en `35c84cc9` (9.9.2). `migrate/ir`, `emitters` y `extractors` no cambian desde la 9.9.1; la 9.9.2 solo movió código en `migrate/views/`.
- **Web**: `develop` en `c6880e7` (3.13.1, con util_bbdd 9.9.1).
- **En paralelo**: otra sesión implementa la lectura consistente del volcado (9.10.0 y web 3.14.0), en un worktree propio. Después tiene previstos listados (web 3.15.0) y Excel (9.11.0 y web 3.16.0).
- **Leído**: el plan, el modo seco y la aplicación fallida (solo lectura) en la instancia local.
- **Contenedores de prueba**: propios y ya retirados. MariaDB 11.4, MySQL 8.4, PostgreSQL 17, SQL Server 2022 y Oracle 23. No se ha tocado el banco ni la base de destino del usuario.

Control G0: **GO**.
