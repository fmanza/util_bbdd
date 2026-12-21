# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-20-h1-dataframe-tuplas
- fecha: 2026-12-20
- rama: develop
- skill: perf (cambio de rendimiento acotado)
- fase solicitada: PLAN + AUDIT_PLAN

## Solicitud original saneada
«Sí, súbelo y abre la sesión de H-1»

## Objetivo operativo de esta sesión
- Construir el DataFrame de `_read_chunks` desde tuplas en lugar de filas `Row` de SQLAlchemy.
- Probar que el DataFrame resultante es idéntico.
- Medir el volcado completo con el código real frente a B-2.

## Restricciones explícitas
- Sin cambio funcional ni de API; `dtype=object` (PD-05) se mantiene.
- Credenciales del banco solo en variables de entorno de la sesión (D-1 = b de la ola 16).
