# Solicitud

- Origen: B-5 de `2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` (P-06 de
  `2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md`).
- Instrucción del usuario: «si» a «¿subo … y sigo con B-5 (`LOAD DATA LOCAL INFILE`), que pide antes un
  `/security-review`?».
- Condición de entrada: `/security-review` aprobado, con `local_infile` solo con opción explícita.
- Áreas: conexión MySQL/MariaDB, estrategia de INSERT de MySQL y drivers. Foco: lectura de ficheros del cliente,
  inyección e integridad del flujo de carga.
