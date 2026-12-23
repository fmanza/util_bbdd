# Errores «Cannot infer type of lambda» de los lectores de tipos — PLAN + AUDIT_PLAN

Sesión `2026-12-22-mypy-lambdas-lectores` (librería). Origen: pendiente 1 tras 9.4.0 (`.ai/CURRENT_STATE.md`, «Tras
v9.4.0»). Esta sesión se detiene tras AUDIT_PLAN.

## PLAN

### Medición (2026-12-22)

| Hecho | Evidencia | Consecuencia |
|---|---|---|
| Los 2 errores se reproducen en local: `sqlserver.py:45` y `postgresql.py:35`, `[misc]`, 416 ficheros | `venv/Scripts/python -m mypy src tests/unit/test_protocol_conformance.py` | Confirmado |
| El venv local tiene **mypy 2.4.1**, fuera del rango fijado en `pyproject.toml:112` (`mypy>=2.5,<2.6`) | `pip list` del venv | El venv está desfasado. ruff 0.17.6, pandas-stubs 3.1.2 y pytest 9.2.0 sí están dentro de su rango |
| El CI usa **mypy 2.5.0** y pasa: «Success: no issues found in 416 source files» | run `50922751500` (commit `3d759bce`, R-5), paso «Type check with mypy» | **En el entorno de referencia no hay error.** No es un fallo del producto |
| Reproductor mínimo, fuera del repo, con `--strict`. **Caso 1**, el patrón del código (`**{k: (lambda c, n=v: …) for …}` dentro de un literal `dict[str, _Rule]`): falla con 2.4.1 y pasa con 2.5.0 | `uvx --from mypy==2.4.1` y `uvx --from mypy==2.5.0` sobre el mismo fichero | La causa es la versión de mypy: 2.5 infiere el tipo de una lambda con argumento por defecto desde el contexto del `**`; 2.4 no |
| **Caso 2**, una factoría `def _int(n: int) -> _Rule: return lambda c: mk(c, n)`: pasa con las dos versiones | mismo reproductor | Es la forma que no depende de la versión |
| **Caso 3**, la comprensión anotada sin `**` (`R: dict[str, _Rule] = {k: (lambda c, n=v: …) for …}`): falla con las dos | mismo reproductor | El patrón actual se apoya en una inferencia frágil de mypy |
| `readers/mariadb.py:49` ya usa la factoría `_integer(size)` para el mismo caso, y no da error | código | La corrección de código tiene precedente en el mismo paquete |
| Los dos patrones vienen de R-2 (`0e048776`, 2026-12-21), no de R-5 | `git log -L` | Anteriores a 9.4.0, como decía el pendiente |
| La lambda con `n=size` crea una regla por entero con su tamaño fijado (sin el problema de cierre tardío). Una factoría da el mismo `byte_size` para cada nombre | lectura del código | Cambiarla no cambia el resultado. Lo comprueba la puerta: G-2 (sondas, con `SMALLINT`/`INT`/`INTEGER`/`BIGINT` de los dos motores) y G-5 (filas de los mapas) |

**Diagnóstico**: no hay error en el código para el mypy fijado; el venv local es anterior al rango de `pyproject.toml`.
Aun así, el patrón es frágil (caso 3), y mariadb ya resuelve lo mismo con una factoría.

### Pasos

| # | Qué | Dónde |
|---|---|---|
| 1 | **Venv al rango fijado** (D-1): `venv/Scripts/python -m pip install "mypy>=2.5,<2.6"`. No es un cambio del repositorio | venv local |
| 2 | **Factoría de enteros** (D-2): `_integer(size: int) -> _Rule` con `lambda c: make(TypeKind.INTEGER, c, byte_size=size)` en los dos lectores, en lugar de la lambda con `n=size`. Nada más cambia: ni nombres, ni reglas, ni `__all__` | `migrate/_types/readers/sqlserver.py`, `migrate/_types/readers/postgresql.py` |
| 3 | Comprobaciones (abajo) y commit `refactor(migrate): factoría de enteros en los lectores de SQL Server y PostgreSQL` | — |

### Comprobaciones

- `mypy src tests/unit/test_protocol_conformance.py` sin errores **con 2.4.1 y con 2.5.x**: la factoría no depende de la
  versión. Con 2.4.1 se prueba antes del paso 1, o con `uvx --from mypy==2.4.1`.
- ruff, `ruff format` y el mypy completo.
- La puerta G-1 a G-5 (`tests/unit/migrate/test_gate_*.py`) en verde **sin** `UTIL_BBDD_UPDATE_GATE`: ninguna fixture
  cambia.
- `tests/unit/migrate/types/test_readers.py` y el `pytest` completo.

### Riesgos de regresión

- **Ninguno en el resultado**: la regla de cada nombre da el mismo `byte_size`. Si una fixture de la puerta cambiara,
  se para y se revisa.
- Que el paso 1 se haga y el 2 no: los errores desaparecen en local, pero el patrón sigue frágil. Es una decisión, no
  un riesgo (D-2).

## AUDIT_PLAN

### Decisiones para el usuario

| # | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Venv local | a) subir mypy al rango fijado (`>=2.5,<2.6`); b) dejarlo y corregir solo el código | **a)**: el venv es el que está mal. Con 2.4.1, los recuentos de mypy en local no son comparables con el CI, como avisa `SHARED_INSTRUCTIONS.md` § «Comandos de desarrollo» |
| D-2 | Código | a) cambiar las dos lambdas por una factoría `_integer(size)`, como en mariadb; b) no tocar el código: con mypy 2.5 no hay error | **a)**: cuatro líneas, sin cambio de resultado, iguala los tres lectores y no se apoya en una inferencia que mypy 2.4 no hace y que falla sin el `**` (caso 3). Si prefieres no tocar código sin un fallo real, b) es correcta |
| D-3 | Tipo de cambio | a) `refactor(migrate)` en `develop`, `[Unreleased]` sin entrada de usuario; b) `/hotfix` con release de parche | **a)**: no hay fallo del producto ni del CI: no se cumple el criterio P1/P2 de `/hotfix` |
| D-4 | Evitar otro venv desfasado | a) solo una directriz en el `TRACEABILITY.md` («compara `pip list` con los rangos de `pyproject.toml` antes de dar por bueno un error de mypy local»); b) que `tests/conftest.py` avise si la versión de mypy está fuera del rango | **a)**: b) es una funcionalidad nueva fuera del alcance; se puede proponer aparte |

### Cumplimiento

| Regla | Estado |
|---|---|
| Sin cambio de API pública ni de comportamiento; la puerta lo comprueba | ✅ |
| Verificado contra el código y el CI reales; la versión de mypy del CI sale de su log | ✅ |
| Tipado estricto; sin `# type: ignore` | ✅ |
| Sin refactor fuera de alcance (solo las dos líneas que fallan) | ✅ |
| `.txt` de logs en `build/logs/` | ✅ (si se guardan) |

### Veredicto

**GO**: la causa está medida (venv con mypy 2.4.1, fuera del rango fijado; el CI con 2.5.0 pasa). La corrección mínima
es D-1 a), sin cambios en el repositorio. D-2 a) es un endurecimiento opcional de cuatro líneas, sin cambio de
resultado, con la puerta como red.
