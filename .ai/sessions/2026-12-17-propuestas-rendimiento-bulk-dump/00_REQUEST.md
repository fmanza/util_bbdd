# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-17-propuestas-rendimiento-bulk-dump
- fecha: 2026-12-17
- rama: `develop` (HEAD `e6916aa9`, util_bbdd 9.0.1)
- skill: performance_audit (bulk + dump) y revisión de tipos entre motores, en modo propuesta
- fase solicitada: PLAN (propuestas) únicamente; sin IMPLEMENT

## Solicitud original saneada
Obtener mejor rendimiento en `bulk` y `dump` sin olvidar util_bbdd_web; ver además si se puede mejorar la selección de
tipos de datos entre los distintos motores para el dump, sin olvidar tipos especiales como el BLOB de Oracle. Buscar en
internet si hace falta. Solo propuestas de mejora.

## Objetivo operativo de esta sesión
- Revisar el camino de lectura/preparación/escritura de `dump` y las estrategias de escritura de `bulk` por motor.
- Revisar cómo util_bbdd_web invoca `bulk` y `dump` (solo lectura).
- Revisar la selección de tipos entre motores (`migrate/_compat`, transformers) y la conversión de valores en la ruta
  de datos del dump, con los tipos especiales.
- Contrastar con la documentación actual de los drivers (python-oracledb, psycopg, pymssql, pyodbc, mssql-python,
  MariaDB Connector/Python, PyMySQL, ADBC).
- Entregar propuestas priorizadas con evidencia, esfuerzo, riesgo y forma de medirlas.

## Restricciones explícitas
- Solo propuestas: no se modifica `src/` ni util_bbdd_web.
- Sin commits, push ni PR.
- No repetir propuestas ya implementadas o descartadas con medición en sesiones anteriores.

## Resultado esperado
- `PROPUESTAS_MEJORA.md` en esta carpeta, con hoja de ruta por fases.
- `TRACEABILITY.md` con el resumen y las directrices para futuras IAs.
