# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-h1-dataframe-tuplas
- fecha: 2026-12-20
- rama: develop (base `9a8526f4`)
- skill: perf (cambio de rendimiento acotado)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE; sin VERSION (D-1 = b: queda en `[Unreleased]`)

## Solicitud recibida

1. (2026-12-20) «Sí, súbelo y abre la sesión de H-1»
2. (2026-12-20) «Sí, apruebo con tus recomendaciones e implementa H-1»

## Contexto aportado

- `../2026-12-20-d06-ruta-sin-pandas/NOTAS.md` § 3 (causa) y `PLAN_AUDIT_PLAN.md` de esta sesión.

## Resumen de lo ejecutado por la IA

- P1: `_read_chunks` construye cada lote con `pd.DataFrame(list(map(tuple, rows)), columns=keys, dtype=object)`.
- P2: `tests/unit/dump/test_source_reader_tuples.py` (4 tests): con filas `Row` reales de SQLite, mismo DataFrame que
  desde las filas tal cual (`equals`, columnas repetidas, `dtype` `object`), mismos valores y tipos de Python que la fila
  del driver y resultado vacío. Es un test de equivalencia: pasa también sin el cambio, como debe.
- P3: CHANGELOG `[Unreleased]` → «Performance».
- P4: `ruff` limpio, `mypy` sin errores (402 ficheros), `pytest` completo 8497 passed, 786 skipped
  (`build/logs/h1_pytest.txt`); `tests/integration/test_dump_type_fidelity.py` contra el banco 47 passed
  (`build/logs/h1_integracion.txt`).
- Medición: la primera tanda con el código real salió mucho más rápida de lo esperado por B-2 (PostgreSQL 22,5 s frente
  a 36,4 s). Al revisarlo se vio que la tanda «con tuplas» de B-2 **no aplicaba el parche**: `bench_dump.py run` lanza un
  subproceso `one` por medición, que no hereda un parche hecho en el proceso de `run`. Se paró el primer A/B (mismo
  defecto) y se rehízo con `scripts/bench_antes.py`, que envuelve `one` y cuenta los lotes que pasan por la función
  parcheada (700 en cada medición «antes»), alternando antes y después por motor y repetición (`scripts/ab.sh`).
- Corregidas las notas de B-2 (ya publicadas con el −17 % falso), el INDEX, la trazabilidad de la ola 16, el docstring
  y el CHANGELOG.

### A/B (banco `large`, 3,5M filas, misma tanda, mediana de 2)

| Motor | Antes | Después | Δ | RSS pico |
|---|---|---|---|---|
| PostgreSQL | 33,8 s | 22,6 s | −33 % | 151 → 163 MB |
| MariaDB | 65,6 s | 52,5 s | −20 % | 136 → 139 MB |
| Oracle | 93,6 s | 78,7 s | −16 % | 147 → 149 MB |
| MySQL | 67,6 s | 61,3 s | −9 % | 137 → 139 MB |
| SQL Server (pymssql) | 91,8 s | 91,2 s | ≈ 0 (ruido) | 136 → 138 MB |

Repeticiones y verificación (COUNT, SUM(PK) e identidad correctas en las 20 mediciones): `results/ab/`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado (D-1 = b) |
| Cambio | `src/util_bbdd/dump/_source_reader.py` | completado |
| Test | `tests/unit/dump/test_source_reader_tuples.py` | completado |
| CHANGELOG | `CHANGELOG.md` `[Unreleased]` | completado |
| Scripts del A/B | `scripts/bench_antes.py`, `scripts/ab.sh` | completado |
| Resultados | `results/ab/` (A/B válido), `results/primera_tanda/` (código real, tanda suelta) | completado |

## Directrices para Futuras IAs

- **[banco/parches]**: para medir una variante sin tocar `src/`, envuelve el subcomando `one` de
  `scripts/bench_dump.py` (no `run`, que lanza subprocesos) y deja un contador que pruebe que el parche se usó.
- **[banco/ruido]**: entre tandas, el mismo código varía hasta un 17 %; mide antes y después alternados en la misma
  tanda.
- **[dump/lectura]**: el DataFrame del lector se construye desde tuplas; no vuelvas a pasarle filas `Row`
  (`tests/unit/dump/test_source_reader_tuples.py` comprueba la equivalencia, no la velocidad).
- **[dump/SQL Server]**: con pymssql + OPENJSON, el volcado a SQL Server no gana con H-1: su límite está en la
  escritura.

## Veredicto final

Veredicto: GO. Cambio de una línea, sin cambio funcional, verificado (unitarios, suite completa, fidelidad contra el
banco y A/B). Queda en `[Unreleased]` para la próxima versión (D-1 = b).
