# Solicitud

- (2026-12-20) «Sí, súbelo y sigue con lo de las PK DATETIME»

Origen: hallazgo de B-4 (`../2026-12-20-p04-mssql-python/NOTAS.md` § 5.3). Con pyodbc y mssql_python, el UPDATE y el
DELETE de `BulkCrud` no encuentran las filas cuya PK `DATETIME` tiene milisegundos que no acaban en 0; con pymssql sí.
Flujo: `fix:` (corrección de un bug previo fuera de `/hotfix`), con PLAN → AUDIT_PLAN → aprobación → IMPLEMENT.
