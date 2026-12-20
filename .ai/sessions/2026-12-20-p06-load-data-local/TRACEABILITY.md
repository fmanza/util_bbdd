# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-p06-load-data-local
- fecha: 2026-12-20
- rama: develop
- skill: `/security-review` (solo lectura) → spike de B-5 si se aprueba
- fase: AUDIT_CODE de la revisión de seguridad; esperando decisión del usuario

## Resumen de lo ejecutado por la IA

- `SECURITY_REVIEW.md`: 6 hallazgos. S-1 existe hoy: MariaDB Connector/Python anuncia `CLIENT_LOCAL_FILES` y la
  librería no lo desactiva. S-2 a S-4 son condiciones de diseño de B-5. S-5: MySQL 8.4 trae `local_infile=OFF`. S-6:
  error de documentación en `benchmarks.md`.
- Pruebas con un servidor MySQL falso solo local (`scripts/rogue_server.py`), que solo lee un fichero señuelo.
- Sin cambios en `src/`.

## Pendientes

- Decisión del usuario: remediar S-1 (`security:`), y si B-5 sigue (spike con el diseño 1 de S-3) o se cierra.

## Veredicto

S-1: media, remediación recomendada en 9.3.0. B-5: aprobado con condiciones (ver `SECURITY_REVIEW.md` § Veredicto).
