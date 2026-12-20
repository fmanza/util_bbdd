# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-20-hotfix-921-oracle-tz-interval
- fecha: 2026-12-20
- rama: develop
- skill: hotfix
- fase solicitada: PLAN (RCA) → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION 9.2.1

## Solicitud original saneada
«Sí, haz el hotfix de C-1 y C-3 en 9.2.1».

## Objetivo operativo de esta sesión
- C-1: Oracle `TIMESTAMP WITH [LOCAL] TIME ZONE` usa su entrada del mapa (no pierde la zona en silencio).
- C-3: Oracle `INTERVAL ...` usa su entrada del mapa (no cae en «tipo desconocido»).
- Sin regresión en el volcado de esas columnas.

## Restricciones explícitas
- Fix mínimo, sin refactor (TY-11 va aparte); excepción acotada a D-3 del plan `2026-12-20-ola16-pendientes`.

## Resultado esperado
- util_bbdd 9.2.1 con el fix, tests y dorados actualizados.
