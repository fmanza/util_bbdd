# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-fix-oracle11-clob
- fecha: 2026-12-20
- rama: develop (PLAN en `a9fe315a`)
- skill: `fix:` con PLAN → AUDIT_PLAN → aprobación → IMPLEMENT → AUDIT_CODE → VERSION
- fase: VERSION (commit local; sin push hasta que el usuario lo pida); en `[Unreleased]`, para 9.3.0

## Solicitud recibida

Ver `00_REQUEST.md`. Aprobación: «Sí, apruebo con tus recomendaciones e implementa el fix» (D-1 a, D-2 a).

## Resumen de lo ejecutado por la IA

- RCA en Oracle 11.2 (thick) y Oracle 23 (thick y thin) con oracledb directo y con SQLAlchemy (`scripts/probe*.py`,
  lanzados con `scripts/o11.sh` y `scripts/o23.sh`); arreglo probado antes de tocar `src/` (`scripts/probe_fix.py`).
- IMPLEMENT: `bulk/_support/oracle_lob_order.py` (nuevo) y `bulk/crud.py` (INSERT contra una copia con los LOB al
  final; UPDATE con `ordered_values`). Detalle en `NOTAS.md` § 1.
- Tests:
  - `tests/unit/bulk/test_oracle_lob_order.py` (nuevo, 6), con un caso de SQLite que no cambia.
  - `tests/integration/test_bulk_oracle_lob_order.py` (nuevo): pasa en Oracle 23 y en Oracle 11; con el código
    anterior falla en Oracle 11 con ORA-24816. También pasa ahora en Oracle 11 el test de CLOB de B-3.
- Docs:
  - CHANGELOG `[Unreleased]` «Corregido».
  - `docs/guides/troubleshooting.md`: ORA-24816 y la limitación que queda.
  - Pie de figura de `docs/architecture.md`: 403 ficheros.
- Verificación:
  - ruff y `ruff format` limpios; mypy sin errores (404 ficheros).
  - pytest completo (`build/logs/o11clob_pytest.txt`): 8566 passed, 819 skipped.
  - `zensical build --strict` sin incidencias; diagrama de capas sin cambios de dibujo.
  - Integración de Oracle 23: 127 passed (1 error previo, el contenedor EXTENDED parado).
  - Integración de `bulk`/`dump` en Oracle 11: 60 passed, 7 failed. Los 7 son previos e independientes de los LOB
    (`NOTAS.md` § 3).
- AUDIT_CODE: sin hallazgos. Solo cambia el orden de las columnas en Oracle cuando un LOB va delante de otra columna; la
  copia conserva tipo, identidad, valores por defecto y esquema (test unitario); sin cambios en otros motores.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Solicitud | `00_REQUEST.md` | completado |
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado e implementado |
| Notas | `NOTAS.md` | completado |
| Scripts | `scripts/probe.py`, `probe_raw.py`, `probe_order.py`, `probe_types.py`, `probe_fix.py`, `o11.sh`, `o23.sh` | completado |
| Código | `src/util_bbdd/bulk/_support/oracle_lob_order.py` (nuevo), `src/util_bbdd/bulk/crud.py` | completado |
| Tests | `tests/unit/bulk/test_oracle_lob_order.py`, `tests/integration/test_bulk_oracle_lob_order.py` (nuevos) | completado |

## Pendientes que deja la sesión

- 7 tests de integración de `bulk` no pasan en Oracle 11 (identidad, índices únicos, secuencias, `batcherrors`): previos,
  `NOTAS.md` § 3. Decidir si se admiten esas funciones en Oracle 11 o se documentan como no soportadas.
- Oracle 11: UPDATE de una columna LOB con PK `NVARCHAR2`/`CHAR`/`NCHAR` (D-2 a, documentado).

## Directrices para Futuras IAs

- **[Oracle 11/LOB]**: ORA-24816 = un bind de texto ligado por tipo (`NVARCHAR2`, `CHAR`, `NCHAR`, `VARCHAR2` con
  `setinputsizes`) detrás de un LOB de más de 4000. Números y fechas detrás no molestan. Oracle 12+ no lo tiene. El punto
  canónico es `bulk/_support/oracle_lob_order.py`: cualquier sentencia nueva de `bulk` en Oracle con LOB debe llevarlos
  al final.
- **[Oracle 11/LOB]**: ligar los LOB como `DB_TYPE_CLOB`/`NCLOB` no basta mientras SQLAlchemy ligue por tipo el
  `NVARCHAR2`; quitarle el tipo cambiaría el juego de caracteres nacional. Por eso el arreglo es el orden.
- **[SQLAlchemy]**: el INSERT compila las columnas en el orden de la tabla (no hay `ordered_values` para INSERT); para
  otro orden, compila contra una copia con `Column._copy()`. El UPDATE sí admite `ordered_values`.
- **[banco/Oracle 11]**: la imagen `util_bbdd_oracle11_thick:local` (sesión de B-3) sirve para scripts libres con
  `--entrypoint python` (`scripts/o11.sh`); con el mismo nombre de tabla y otros tipos, la caché de sentencias del modo
  thick dio ORA-01722 en un `SELECT`: usa nombres distintos.

## Veredicto final

GO. Arreglo implementado y verificado en Oracle 11.2 y Oracle 23; en `[Unreleased]` («Corregido») hasta la publicación
conjunta de 9.3.0.
