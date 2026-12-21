# Notas: errores «Cannot infer type of lambda» de los lectores

## Decisiones aplicadas (D-1 a D-4, todas a; aprobadas el 2026-12-22)

- **D-1**: mypy del venv local subido de 2.4.1 a 2.5.0 (`pip install "mypy>=2.5,<2.6"`). No cambia el repositorio.
- **D-2**: factoría `_integer(size) -> _Rule` en `readers/sqlserver.py` y `readers/postgresql.py`, en lugar de la
  lambda con argumento por defecto, como en `readers/mariadb.py`.
- **D-3**: `refactor(migrate)` en `develop`, `[Unreleased]` sin entrada de usuario.
- **D-4**: solo la directriz (abajo).

## IMPLEMENT

Cambio: 2 ficheros, +10 −2 (una factoría de dos líneas en cada lector y la línea del `_RULES` que la usa).

| Comprobación | Resultado | Log |
|---|---|---|
| `mypy src tests/unit/test_protocol_conformance.py` con **2.4.1** (antes de subir el venv) | sin errores, 416 ficheros | `build/logs/mypy_lambdas_241.txt` |
| Lo mismo con **2.5.0** | sin errores, 416 ficheros | `build/logs/mypy_lambdas_250.txt` |
| `ruff check src tests` y `ruff format --check src tests` | sin incidencias | — |
| Puerta G-1 a G-5 (`test_gate_*.py`) + `types/test_readers.py`, sin `UTIL_BBDD_UPDATE_GATE` | 67 passed; ninguna fixture cambia (`git status`) | — |
| `pytest` completo | 8863 passed, 868 skipped (209,8 s) | `build/logs/pytest_mypy_lambdas.txt` |

## Directriz para futuras IAs

- **[entorno]**: antes de dar por bueno un error de mypy local, compara la versión del venv con el rango de
  `pyproject.toml` (`mypy>=2.5,<2.6`); el venv tenía 2.4.1 y daba 2 errores que el CI (2.5.0) no ve.
- **[migrate/_types/readers]**: las reglas que dependen de un parámetro se crean con una factoría
  (`_integer(size)`, `_temporal(kind, tz)`), no con lambdas con argumento por defecto: mypy solo infiere estas últimas
  desde 2.5 y dentro de un `**{...}`.
