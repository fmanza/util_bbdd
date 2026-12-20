# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-p04-mssql-python
- fecha: 2026-12-20
- rama: develop (`a02a3325`)
- skill: spike (B-4 de la ola 16, P-04)
- fase: spike (sin cambios en `src/`); decisión pendiente del usuario

## Solicitud recibida

Ver `00_REQUEST.md`.

## Resumen de lo ejecutado por la IA

- Venv aparte con `mssql-python` 1.20.0 (el del proyecto no se toca).
- Condición de entrada verificada (`scripts/probe.py`): el dialecto `mssql+mssqlpython` funciona.
- Comprobado que `bulkcopy` usa otra conexión (docstring de 1.20.0).
- A/B de 1M filas, 3 vías × 3 rondas, todas verificadas: OPENJSON sobre `mssql-python` −14 %, `bulkcopy` −21 %
  frente a `pymssql` + OPENJSON (`NOTAS.md` § 3).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Notas del spike | `NOTAS.md` | completado |
| Scripts | `scripts/probe.py`, `scripts/bench_p04.py`, `scripts/ab.sh` | completado |
| Resultados | `results/ab_1m.jsonl` | completado |

## Directrices para Futuras IAs

- **[SQL Server/mssql-python]**: `cursor.bulkcopy` abre otra conexión: no entra en la transacción de SQLAlchemy ni
  admite SAVEPOINT. No lo uses dentro de `BulkCrud` sin una opción explícita que declare la carga no atómica.
- **[SQL Server/mssql-python]**: su `executemany` es ~18× más lento que OPENJSON; si se admite el driver, el resolver
  debe darle OPENJSON.
- **[banco/drivers nuevos]**: prueba drivers nuevos en un venv aparte con `PYTHONPATH=src`, sin tocar el del proyecto.

## Veredicto final

Spike completado. Decisión pendiente: a) cerrar, b) admitir `mssql-python` con OPENJSON (`/new-feature`) o c) b) más
`bulkcopy` opcional.
