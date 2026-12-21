# H-2 — v0.16.1 frente a `develop` en el mismo entorno (2026-12-20)

Mismo venv (Python 3.15.3, pandas 3.1.2, numpy 2.5.5, SQLAlchemy 2.1.10), mismo banco `large` (3,5M filas), variante
`baseline`, una medición por proceso con el `scripts/bench_dump.py one` de cada versión. `v0.16.1` (la de Q8) desde
un `git worktree` con `PYTHONPATH` a su `src` (`results/*/where_postgresql.txt`); `develop` en `2cdc7da9` (con H-1 y
B-3). Misma tanda, alternado por motor y repetición (`scripts/ab.sh`). Las 20 mediciones verifican COUNT y SUM(PK).

## Resultado (mediana de 2)

| Motor | v0.16.1 | develop | Δ | Repeticiones (v0.16.1 / develop) |
|---|---|---|---|---|
| PostgreSQL | 42,2 s | 28,3 s | **−33 %** | 43,1 · 41,2 / 29,2 · 27,4 |
| MariaDB | 78,2 s | 59,9 s | **−23 %** | 80,6 · 75,8 / 55,2 · 64,5 |
| MySQL | 103,4 s | 83,0 s | **−20 %** | 118,9 · 88,0 / 87,2 · 78,7 |
| SQL Server (pymssql) | 109,4 s | 101,0 s | **−8 %** | 115,4 · 103,3 / 99,0 · 103,0 |
| Oracle | 103,0 s | 79,0 s | **−23 %** | 102,3 · 103,6 / 77,8 · 80,2 |

RSS pico: `develop` 9–15 MB menos en todos los motores. La fase `read` de `develop` es 1,5–2,5× más rápida (H-1); el
desglose de `write` no es comparable entre versiones (la instrumentación del banco cambió).

## Conclusión

**No hay regresión de la librería**: en el mismo entorno, `develop` es más rápida que v0.16.1 en los 5 motores. La
diferencia con Q8 (PostgreSQL 12,6 s con v0.16.1 en 2026-09) es del entorno: la misma v0.16.1 tarda aquí 42,2 s, unas
3,3 veces más (Python 3.12 → 3.15, pandas, SQLAlchemy 2.0 → 2.1 y el estado del host Docker). H-2 cerrada.

Una prueba suelta de v0.16.1 en PostgreSQL, antes de la tanda y sola, dio 73,4 s: el primer volcado tras un rato sin
carga sale mucho más lento. Refuerza la regla de comparar solo dentro de la misma tanda, alternando.
