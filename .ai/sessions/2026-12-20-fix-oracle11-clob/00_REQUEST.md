# Solicitud

- (2026-12-20) «Sí, súbelo y sigue con el ORA-24816 de Oracle 11»

Origen: hallazgo de B-3 (`../2026-12-20-p09-oracle-tuplas/TRACEABILITY.md`, «Pendientes que deja la sesión»). En Oracle
11.2 (python-oracledb en modo thick, Instant Client 19c), el INSERT de `BulkCrud` de una tabla con un `CLOB` de más de
4000 caracteres seguido de otras columnas falla con ORA-24816. Flujo: `fix:` con PLAN → AUDIT_PLAN → aprobación →
IMPLEMENT.
