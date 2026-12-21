# Solicitud

- Instrucción del usuario: «Sigue con el límite por fila de MariaDB/MySQL, PLAN y AUDIT_PLAN».
- Origen: pendiente de la ola 16 (`../2026-12-20-ola16-pendientes/`), anotado en R-0 y en las sesiones posteriores. S-0 de
  `../2026-12-21-r0-contradicciones/NOTAS.md` midió que MariaDB/MySQL limitan la fila a 65535 bytes, y que con una PK
  `INT` ya falla `VARCHAR(16383)` en utf8mb4. La guía dice que «eso no se comprueba».
- Estado de partida: `develop` en `0fa02d5f`, ya subido. D-5, D-6 y la prueba de Oracle `EXTENDED` (D-7 de R-4) están
  cerrados.
- Flujo: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
