# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-20-p09-oracle-tuplas
- fecha: 2026-12-20
- rama: develop
- skill: spike `perf:` → implementación (Fase B, B-3)
- fase solicitada: spike de medición; después PLAN + AUDIT_PLAN de la implementación

## Solicitud original saneada
- «Seguimos con lo pendiente y subiremos todo a una versión»
- «sigue con B-3 cuando acabe el A/B»

## Objetivo operativo de esta sesión
- Medir P-09 (tuplas posicionales y `setinputsizes` en el INSERT de Oracle) con A/B alternado de 1M filas en Oracle 23.
- Comprobar que los datos quedan iguales que con la vía de hoy.
- Si pasa la puerta (−10 %), plan para llevarlo a `src/`.

## Restricciones explícitas
- Todo lo pendiente se publica junto en una sola versión (decisión del usuario, 2026-12-20).
- Credenciales del banco solo en variables de entorno de la sesión.
